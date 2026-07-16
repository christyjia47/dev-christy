"""Realtime mapping engine.

One asyncio task per live interview. Finalized utterances land in a pending
buffer; after a short debounce the engine sends (compact outline state +
recent dialogue window) to the fast LLM and applies the returned assignments:
answer updates, coverage status, evidence links, and out-of-outline new
questions. Latency is kept low by only ever sending the incremental window,
never the full transcript.

Single-mic mode: utterances arrive with a diarization speaker label
("说话人1/2") and role="unknown". The same LLM call attributes roles
semantically (who is asking vs answering) and returns a speaker_roles map;
diarization only provides segmentation and provisional identity.
"""
import asyncio
import re
import time
import traceback

from . import db, llm, recommend
from .config import CONFIG

MAPPING_SYSTEM = """你是咨询访谈的实时记录助手。对话来自单麦克风采集+说话人盲分（说话人1、说话人2……），盲分标签只代表声学上的区分，可能偶有错分。给定问题大纲的当前状态和最近的对话片段，你要：
1. 根据对话语义判断每个说话人的角色：顾问（主导提问、追问、确认的一方）是 consultant，受访者（回答、介绍自己业务的一方）是 client；
2. 判断受访者的发言在回答大纲中的哪个问题，把回答要点整理进该问题（保留已有要点，增量合并，用简洁的要点式中文书写）；
3. 判断该问题的覆盖程度：partial（回答不足）或 answered（已充分回答）；
4. 如果对话讨论了大纲外的、有信息价值的新话题，生成一个新增问题并附上回答要点；寒暄、确认、闲聊不算；
5. 指出当前正在讨论的问题 id。

规则：
- 只依据对话内容，不要编造；
- speaker_roles 只包含对话片段中实际出现的说话人标签；
- 如果某个说话人的发言同时明显包含提问和回答（盲分可能把两个人合并了），不要在 speaker_roles 中输出该说话人；
- 判断"哪些内容是回答"以语义为准：即使某句话的说话人标签疑似错分，只要内容明显是受访者在回答，就照常归档；
- answer_update 是该问题的完整最新答案（合并旧答案与新信息后的版本）；
- 保持简洁：每个答案最多 5 个要点，每个要点一句话；输出的 JSON 尽量短，不要输出任何解释文字；
- evidence_utterance_ids 必须来自本次提供的对话片段的 id；
- 如果没有可归档的内容，assignments 和 new_questions 返回空数组。

只输出 JSON：
{"speaker_roles": {"1": "consultant|client", "2": "consultant|client"},
 "assignments": [{"question_id": "...", "answer_update": "...", "coverage": "partial|answered", "evidence_utterance_ids": ["..."]}],
 "new_questions": [{"text": "问题文本", "answer": "回答要点", "evidence_utterance_ids": ["..."]}],
 "current_topic_question_id": "... 或 null"}"""

STOPWORDS = set("的了呢吗吧啊呀嘛么是在有和与就都也很还请您你我他她它们这那个一些什么怎么如何哪些为吗对于关于以及但是所以因为如果可以能不能会不会")


def _tokens(text: str) -> set[str]:
    text = re.sub(r"[^\w一-鿿]", "", text)
    grams = set()
    for i in range(len(text) - 1):
        g = text[i:i + 2]
        if g[0] not in STOPWORDS or g[1] not in STOPWORDS:
            grams.add(g)
    return grams


def _display_speaker(u: dict, speaker_roles: dict[str, str]) -> str:
    role = u.get("role")
    if role in ("consultant", "client"):
        return "顾问" if role == "consultant" else "受访者"
    label = u.get("speaker_label") or "?"
    mapped = speaker_roles.get(label)
    if mapped in ("consultant", "client"):
        return "顾问" if mapped == "consultant" else "受访者"
    return f"说话人{label}"


class MappingEngine:
    """Per-interview realtime mapper."""

    def __init__(self, interview_id: str, broadcast):
        self.iid = interview_id
        self.broadcast = broadcast  # async fn(dict) -> None
        self.pending: list[dict] = []
        self.processed_tail: list[dict] = []  # recent already-mapped turns for context
        self.current_topic_qid: str | None = None
        self.speaker_roles: dict[str, str] = {}  # diarization label -> consultant/client
        self.last_final_at = 0.0
        self.paused = False
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    def start(self):
        if self._task is None or self._task.done():
            self._stop.clear()
            self._task = asyncio.create_task(self._loop())

    async def stop(self):
        self._stop.set()
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=10)
            except asyncio.TimeoutError:
                self._task.cancel()
        self._task = None

    def feed(self, utterance: dict):
        self.pending.append(utterance)
        self.last_final_at = time.time()

    def resolve_role(self, speaker_label: str) -> str:
        """Provisional role for a new utterance based on what we've learned."""
        return self.speaker_roles.get(speaker_label, "unknown")

    def set_speaker_role(self, speaker_label: str, role: str):
        if role in ("consultant", "client"):
            self.speaker_roles[speaker_label] = role

    async def flush(self):
        """Process whatever is pending right now (used on interview end)."""
        if self.pending:
            await self._process_batch()

    async def _loop(self):
        debounce = CONFIG["mapping"]["debounce_seconds"]
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=0.5)
                break
            except asyncio.TimeoutError:
                pass
            if self.paused or not self.pending:
                continue
            if time.time() - self.last_final_at < debounce:
                continue
            try:
                await self._process_batch()
            except Exception:
                traceback.print_exc()
                await asyncio.sleep(2)

    async def _process_batch(self):
        batch, self.pending = self.pending, []
        interview = db.get_interview(self.iid)
        questions = db.list_questions(self.iid)
        if not interview:
            return
        try:
            if llm.is_mock():
                result = self._mock_map(batch, questions)
            else:
                result = await self._llm_map(batch, questions, interview)
            self._apply(result, questions, batch)
        finally:
            self.processed_tail = (self.processed_tail + batch)[-8:]
        await self.push_state()

    # ---------- LLM path ----------

    async def _llm_map(self, batch: list[dict], questions: list[dict],
                       interview: dict) -> dict:
        children: dict[str | None, list[dict]] = {}
        for q in questions:
            children.setdefault(q.get("parent_id"), []).append(q)
        lines = []
        for q in questions:
            if children.get(q["id"]):
                lines.append(f"# 分区：{q['text']}")
                continue
            ans = (q.get("answer") or "").replace("\n", " ")
            if len(ans) > 120:
                ans = ans[:120] + "…"
            tags = []
            if q["must_ask"]:
                tags.append("必答")
            if q.get("is_new"):
                tags.append("新增")
            tag_s = f"[{'/'.join(tags)}]" if tags else ""
            lines.append(f"- id={q['id']} {tag_s} 状态={q['status']} 问题：{q['text']}"
                         + (f" 已记录答案：{ans}" if ans else ""))
        outline_s = "\n".join(lines)

        window = self.processed_tail[-4:] + batch
        window = window[-CONFIG["mapping"]["context_window"]:]

        def spk(u: dict) -> str:
            label = u.get("speaker_label")
            if label:
                known = self.speaker_roles.get(label)
                suffix = f"（此前判定为{'顾问' if known == 'consultant' else '受访者'}）" if known else ""
                return f"说话人{label}{suffix}"
            return _display_speaker(u, self.speaker_roles)

        dial = "\n".join(f"[id={u['id']}] {spk(u)}：{u['text']}" for u in window)
        user = f"""访谈目标：{interview.get('objective')}

## 问题大纲当前状态
{outline_s}

## 最近对话（新内容为主，含少量上文）
{dial}

请判定说话人角色，并归档受访者的回答。本次新增的发言是最后 {len(batch)} 条。"""
        return await llm.chat_json(MAPPING_SYSTEM, user, fast=True)

    # ---------- mock path (offline demo) ----------

    def _mock_map(self, batch: list[dict], questions: list[dict]) -> dict:
        context = self.processed_tail[-4:] + batch
        # role heuristic: the diarization label that asks more questions = consultant
        speaker_roles = dict(self.speaker_roles)
        labels = {u.get("speaker_label") for u in context if u.get("speaker_label")}
        if labels:
            q_score: dict[str, int] = {}
            for u in context:
                lb = u.get("speaker_label")
                if not lb:
                    continue
                q_score.setdefault(lb, 0)
                if "？" in u["text"] or "?" in u["text"] or "请" in u["text"][:6]:
                    q_score[lb] += 1
            if q_score and len(q_score) >= 2:
                asker = max(q_score, key=lambda k: q_score[k])
                for lb in q_score:
                    speaker_roles[lb] = "consultant" if lb == asker else "client"
            elif len(q_score) == 1:
                lb = next(iter(q_score))
                speaker_roles.setdefault(lb, "consultant" if q_score[lb] else "client")

        def role_of(u: dict) -> str:
            if u.get("role") in ("consultant", "client"):
                return u["role"]
            return speaker_roles.get(u.get("speaker_label") or "", "client")

        children: dict[str | None, list[dict]] = {}
        for q in questions:
            children.setdefault(q.get("parent_id"), []).append(q)
        askable = [q for q in questions if not children.get(q["id"])]
        assignments: dict[str, dict] = {}
        new_questions = []
        last_consultant_q = None
        for u in context:
            if role_of(u) == "consultant" and ("？" in u["text"] or "?" in u["text"]
                                               or len(u["text"]) > 6):
                last_consultant_q = u
        for u in batch:
            if role_of(u) != "client":
                continue
            if len(u["text"].strip()) < 4:
                continue
            best, best_score = None, 0.0
            ut = _tokens(u["text"])
            qt_ref = _tokens(last_consultant_q["text"]) if last_consultant_q else set()
            for q in askable:
                qt = _tokens(q["text"])
                if not qt:
                    continue
                s = len(ut & qt) / max(len(qt), 1)
                s += 0.6 * (len(qt_ref & qt) / max(len(qt), 1))
                if q["id"] == self.current_topic_qid:
                    s += 0.15
                if s > best_score:
                    best, best_score = q, s
            if best is not None and best_score >= 0.18:
                a = assignments.setdefault(best["id"], {
                    "question_id": best["id"], "answer_update": best.get("answer") or "",
                    "coverage": "partial", "evidence_utterance_ids": []})
                a["answer_update"] = (a["answer_update"] + "\n" if a["answer_update"] else "") \
                    + "- " + u["text"].strip()
                a["evidence_utterance_ids"].append(u["id"])
                if len(a["answer_update"]) > 60:
                    a["coverage"] = "answered"
                self.current_topic_qid = best["id"]
            elif len(u["text"].strip()) >= 12:
                topic = (last_consultant_q["text"].strip() if last_consultant_q
                         else u["text"].strip()[:24] + "……的相关情况？")
                new_questions.append({"text": topic, "answer": "- " + u["text"].strip(),
                                      "evidence_utterance_ids": [u["id"]]})
                last_consultant_q = None
        return {"speaker_roles": speaker_roles,
                "assignments": list(assignments.values()),
                "new_questions": new_questions,
                "current_topic_question_id": self.current_topic_qid}

    # ---------- apply + broadcast ----------

    def _apply(self, result: dict, questions: list[dict], batch: list[dict]):
        # 1. speaker role attribution (semantic, from LLM)
        roles = result.get("speaker_roles") or {}
        seen_labels = {u.get("speaker_label") for u in (self.processed_tail + batch)}
        seen_labels.discard(None)
        seen_labels.discard("")
        accepted = {str(k): v for k, v in roles.items()
                    if v in ("consultant", "client") and str(k) in seen_labels}
        if accepted:
            self.speaker_roles.update(accepted)
            db.set_utterance_roles(self.iid, self.speaker_roles)

        # 2. answer assignments
        by_id = {q["id"]: q for q in questions}
        for a in result.get("assignments", []):
            qid = a.get("question_id")
            if qid not in by_id:
                continue
            q = by_id[qid]
            fields = {}
            if a.get("answer_update"):
                fields["answer"] = a["answer_update"]
            cov = a.get("coverage")
            # never demote an answered question, and never touch skipped ones
            if cov in ("partial", "answered") and q["status"] != "skipped":
                if not (q["status"] == "answered" and cov == "partial"):
                    fields["status"] = cov
            if fields:
                db.update_question_fields(qid, **fields)
            ev = [e for e in a.get("evidence_utterance_ids", []) if isinstance(e, str)]
            if ev:
                db.add_evidence(qid, ev)
        for nq in result.get("new_questions", []):
            text = (nq.get("text") or "").strip()
            if not text:
                continue
            row = db.add_question(self.iid, text, is_new=True,
                                  answer=nq.get("answer") or "", status="partial")
            ev = [e for e in nq.get("evidence_utterance_ids", []) if isinstance(e, str)]
            if ev:
                db.add_evidence(row["id"], ev)
        topic = result.get("current_topic_question_id")
        if topic and topic in by_id:
            self.current_topic_qid = topic

    async def push_state(self):
        interview = db.get_interview(self.iid)
        questions = db.list_questions(self.iid)
        if not interview:
            return
        ranked = recommend.score_questions(questions, interview, self.current_topic_qid)
        await self.broadcast({
            "type": "state",
            "questions": questions,
            "stats": recommend.build_stats(questions, interview),
            "recommendations": ranked[:3],
            "current_topic_qid": self.current_topic_qid,
            "speaker_roles": self.speaker_roles,
            "interview_status": interview["status"],
        })


class EngineRegistry:
    def __init__(self):
        self._engines: dict[str, MappingEngine] = {}

    def get(self, iid: str, broadcast) -> MappingEngine:
        eng = self._engines.get(iid)
        if eng is None:
            eng = MappingEngine(iid, broadcast)
            self._engines[iid] = eng
        else:
            eng.broadcast = broadcast
        return eng

    def peek(self, iid: str) -> MappingEngine | None:
        return self._engines.get(iid)

    async def drop(self, iid: str):
        eng = self._engines.pop(iid, None)
        if eng:
            await eng.stop()


ENGINES = EngineRegistry()
