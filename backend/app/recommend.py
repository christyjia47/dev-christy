"""Deterministic next-question scoring (BRD 7.1).

The LLM only contributes the `current_topic_qid` signal (topic continuity);
the ranking itself is rule-based and reproducible.
"""
import time


def score_questions(questions: list[dict], interview: dict,
                    current_topic_qid: str | None) -> list[dict]:
    """Return askable questions sorted by score desc, each with score+reason."""
    children: dict[str | None, list[dict]] = {}
    for q in questions:
        children.setdefault(q.get("parent_id"), []).append(q)
    is_section = {q["id"] for q in questions if children.get(q["id"])}

    remaining_frac = 1.0
    planned = interview.get("planned_minutes") or 0
    if planned and interview.get("started_at"):
        elapsed_min = (time.time() - interview["started_at"]) / 60
        remaining_frac = max(0.0, 1.0 - elapsed_min / planned)

    current = next((q for q in questions if q["id"] == current_topic_qid), None)
    current_parent = current.get("parent_id") if current else None
    order_of = {q["id"]: q["order_idx"] for q in questions}
    n = max(len(questions), 1)

    scored = []
    for q in questions:
        if q["id"] in is_section:
            continue
        if q["status"] in ("answered", "skipped"):
            continue
        score = 0.0
        reasons = []
        if q["must_ask"]:
            if q["status"] == "unanswered":
                score += 100
                reasons.append("必答题未覆盖")
            elif q["status"] == "partial":
                score += 60
                reasons.append("必答题回答不足")
        pri = q.get("priority", 2)
        score += (4 - pri) * 10
        if pri == 1:
            reasons.append("高优先级")
        if remaining_frac < 0.34:
            if not q["must_ask"]:
                score -= 50
            else:
                reasons.append("时间紧张，优先必答")
        if current is not None:
            if q.get("parent_id") and q.get("parent_id") == current_parent:
                score += 25
                reasons.append("与当前话题同分区")
            if order_of.get(q["id"], 0) == order_of.get(current_topic_qid, -99) + 1:
                score += 15
                reasons.append("大纲中的下一题")
        # small bias toward outline order so ties resolve deterministically
        score += (n - q["order_idx"]) * 0.05
        scored.append({**q, "score": round(score, 2),
                       "reason": "、".join(reasons) or "按大纲顺序推进"})
    scored.sort(key=lambda x: (-x["score"], x["order_idx"]))
    return scored


def build_stats(questions: list[dict], interview: dict) -> dict:
    children: dict[str | None, list[dict]] = {}
    for q in questions:
        children.setdefault(q.get("parent_id"), []).append(q)
    real = [q for q in questions if not children.get(q["id"])]
    must = [q for q in real if q["must_ask"]]
    answered = [q for q in real if q["status"] == "answered"]
    covered = [q for q in real if q["status"] in ("answered", "partial")]
    return {
        "total": len(real),
        "answered": len(answered),
        "covered": len(covered),
        "must_total": len(must),
        "must_answered": len([q for q in must if q["status"] == "answered"]),
        "must_covered": len([q for q in must if q["status"] in ("answered", "partial")]),
        "new_questions": len([q for q in real if q.get("is_new")]),
        "planned_minutes": interview.get("planned_minutes") or 0,
        "started_at": interview.get("started_at"),
    }
