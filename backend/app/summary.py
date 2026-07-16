"""Post-interview high-quality summary over the full transcript + QA state."""
import time

from . import db, llm

SUMMARY_SYSTEM = """你是一位资深咨询顾问，请基于完整访谈转录和已归档的问题-答案，撰写一份专业、可追溯的访谈总结（Markdown）。

结构要求（使用这些二级标题）：
## 执行摘要
## 关键发现
## 必答问题覆盖情况
## 未回答与待跟进问题
## 风险、假设与不确定性
## 后续行动建议

要求：
- 关键发现要具体、有信息量，每条尽量注明来源发言编号（如 [U12]）；
- 只依据转录内容，不得编造；
- 用访谈语言撰写；
- 不要输出问题与答案明细和完整转录（系统会单独附上）。"""


def _speaker_name(u: dict) -> str:
    return {"consultant": "顾问", "client": "受访者"}.get(
        u.get("role"), f"说话人{u.get('speaker_label') or '?'}")


def _fmt_duration(interview: dict) -> str:
    if interview.get("started_at") and interview.get("ended_at"):
        mins = round((interview["ended_at"] - interview["started_at"]) / 60)
        return f"{mins} 分钟"
    return "未记录"


def _qa_section(questions: list[dict], utt_seq: dict[str, int]) -> str:
    children: dict[str | None, list[dict]] = {}
    for q in questions:
        children.setdefault(q.get("parent_id"), []).append(q)
    status_label = {"answered": "✅ 已回答", "partial": "🟡 回答不足",
                    "skipped": "⏭️ 已跳过", "unanswered": "⬜ 未回答"}
    lines = []

    def emit(q: dict):
        tags = []
        if q["must_ask"]:
            tags.append("**[必答]**")
        if q.get("is_new"):
            tags.append("*[访谈中新增]*")
        lines.append(f"### {q['text']} {' '.join(tags)}")
        lines.append(f"状态：{status_label.get(q['status'], q['status'])}")
        if q.get("answer"):
            lines.append("")
            lines.append(q["answer"])
        ev = sorted(utt_seq[e] for e in q.get("evidence", []) if e in utt_seq)
        if ev:
            lines.append("")
            lines.append("证据发言：" + "、".join(f"[U{s}]" for s in ev))
        lines.append("")

    for top in children.get(None, []):
        kids = children.get(top["id"], [])
        if kids:
            lines.append(f"## {top['text']}")
            lines.append("")
            for q in kids:
                emit(q)
        else:
            emit(top)
    return "\n".join(lines)


def _mock_summary_body(interview: dict, questions: list[dict],
                       utterances: list[dict]) -> str:
    children: dict[str | None, list[dict]] = {}
    for q in questions:
        children.setdefault(q.get("parent_id"), []).append(q)
    real = [q for q in questions if not children.get(q["id"])]
    answered = [q for q in real if q["status"] in ("answered", "partial") and q.get("answer")]
    must = [q for q in real if q["must_ask"]]
    must_open = [q for q in must if q["status"] not in ("answered",)]
    unanswered = [q for q in real if q["status"] in ("unanswered", "skipped")]

    findings = []
    for q in answered[:8]:
        first = (q["answer"] or "").strip().splitlines()[0].lstrip("- ").strip()
        if first:
            findings.append(f"- 关于「{q['text']}」：{first}")
    parts = ["## 执行摘要",
             f"本次访谈围绕“{interview.get('objective') or interview.get('title')}”展开，"
             f"共记录发言 {len(utterances)} 条，覆盖问题 {len(answered)}/{len(real)} 个"
             f"（必答题 {len([q for q in must if q['status'] == 'answered'])}/{len(must)} 已充分回答）。",
             "", "## 关键发现"]
    parts += findings or ["- （暂无已归档回答）"]
    parts += ["", "## 必答问题覆盖情况"]
    for q in must:
        label = {"answered": "已充分回答", "partial": "回答不足",
                 "skipped": "已跳过", "unanswered": "未回答"}[q["status"]]
        parts.append(f"- {q['text']}：{label}")
    parts += ["", "## 未回答与待跟进问题"]
    parts += [f"- {q['text']}" for q in unanswered] or ["- 无"]
    parts += ["", "## 风险、假设与不确定性",
              "- 本总结由离线模式（Mock）生成，未经 LLM 深度归纳，建议人工复核。",
              "", "## 后续行动建议"]
    if must_open:
        parts.append("- 针对未充分回答的必答题安排跟进沟通：" +
                     "；".join(q["text"] for q in must_open[:3]))
    parts.append("- 与项目组同步本次访谈的关键发现，更新访谈计划。")
    return "\n".join(parts)


async def generate_summary(iid: str) -> str:
    interview = db.get_interview(iid)
    questions = db.list_questions(iid)
    utterances = db.list_utterances(iid)
    notes = db.list_notes(iid)
    project = db.get_project(interview["project_id"]) if interview else None
    utt_seq = {u["id"]: u["seq"] for u in utterances}

    if llm.is_mock():
        body = _mock_summary_body(interview, questions, utterances)
    else:
        transcript = "\n".join(
            f"[U{u['seq']}] {_speaker_name(u)}：{u['text']}"
            for u in utterances)
        qa_lines = []
        for q in questions:
            qa_lines.append(f"- 问题：{q['text']}（状态 {q['status']}"
                            + ("，必答" if q['must_ask'] else "") + "）")
            if q.get("answer"):
                qa_lines.append(f"  已归档答案：{q['answer']}")
        notes_s = "\n".join(f"- {n['text']}" for n in notes) or "无"
        user = f"""项目：{project.get('name') if project else ''}（客户：{project.get('client_name') if project else ''}，行业：{project.get('industry') if project else ''}）
访谈：{interview.get('title')}
受访者：{interview.get('interviewee_name')}（{interview.get('interviewee_title')}）
访谈目标：{interview.get('objective')}

## 已归档问题与答案
{chr(10).join(qa_lines)}

## 顾问手工笔记
{notes_s}

## 完整转录
{transcript}

请生成访谈总结。"""
        body = await llm.chat_text(SUMMARY_SYSTEM, user)

    header = [f"# 访谈总结：{interview.get('title')}", "",
              "## 访谈背景与目标",
              f"- 项目：{project.get('name') if project else '—'}（客户：{project.get('client_name') if project else '—'}）",
              f"- 受访者：{interview.get('interviewee_name') or '—'}"
              f"（{interview.get('interviewee_title') or '—'}，项目角色：{interview.get('interviewee_role') or '—'}）",
              f"- 访谈目标：{interview.get('objective') or '—'}",
              f"- 实际时长：{_fmt_duration(interview)}",
              f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M')}", ""]
    qa = ["", "# 问题与答案明细", "", _qa_section(questions, utt_seq)]
    if notes:
        qa += ["", "## 顾问笔记"] + [f"- {n['text']}" for n in notes]
    transcript_md = ["", "# 完整转录", ""]
    transcript_md += [f"- **[U{u['seq']}] {_speaker_name(u)}**"
                      f"（{time.strftime('%H:%M:%S', time.localtime(u['ts']))}）：{u['text']}"
                      for u in utterances]
    md = "\n".join(header) + body + "\n" + "\n".join(qa) + "\n" + "\n".join(transcript_md) + "\n"
    db.save_summary(iid, md)
    return md
