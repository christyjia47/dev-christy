"""Outline generation (LLM or mock), Markdown export, and Markdown/DOCX/XLSX import."""
import io
import re

from . import llm

OUTLINE_SYSTEM = """你是一位资深咨询顾问的访谈设计专家。根据项目背景和访谈目标，设计一份结构化的访谈问题大纲。

要求：
- 输出 4-6 个主题分区（section），每个分区 2-5 个具体问题；
- 问题要开放式、具体、可追问，避免是/否问题；
- 对最关键的问题标记 must_ask=true（全大纲 4-6 个）；
- priority: 1=高 2=中 3=低；
- 用访谈语言输出问题文本。

只输出 JSON，格式：
{"sections": [{"title": "分区标题", "questions": [{"text": "问题", "must_ask": false, "priority": 2}]}]}"""


def _mock_outline(project: dict, interview: dict) -> list[dict]:
    client = project.get("client_name") or "客户"
    objective = interview.get("objective") or "了解业务现状"
    sections = [
        ("开场与背景", [
            (f"请简单介绍一下您在{client}的角色和主要职责？", False, 2),
            ("您所在的团队规模和组织结构是怎样的？", False, 3),
        ]),
        ("现状与流程", [
            ("目前这块业务的整体流程是怎样运转的？", True, 1),
            ("哪些环节您觉得效率最低或最容易出问题？", True, 1),
            ("现在使用哪些系统或工具来支撑这些流程？", False, 2),
        ]),
        ("痛点与挑战", [
            (f"围绕“{objective}”，您认为目前最大的三个挑战是什么？", True, 1),
            ("这些问题对业务结果（收入、成本、客户满意度）有什么具体影响？", True, 1),
            ("过去有没有尝试过解决？效果如何？", False, 2),
        ]),
        ("期望与优先级", [
            ("如果只能优先解决一件事，您会选哪件？为什么？", True, 1),
            ("您对理想状态的画面是什么样的？", False, 2),
            ("未来 6-12 个月内有哪些相关的计划或约束？", False, 2),
        ]),
        ("收尾", [
            ("还有什么我们没有问到、但您觉得重要的信息吗？", False, 2),
            ("您建议我们还应该和谁聊一聊？", False, 3),
        ]),
    ]
    return [{"title": t, "questions": [
        {"text": q, "must_ask": m, "priority": p} for q, m, p in qs
    ]} for t, qs in sections]


async def generate_outline(project: dict, interview: dict) -> list[dict]:
    """Return flat question list: section headers become parent questions."""
    if llm.is_mock():
        sections = _mock_outline(project, interview)
    else:
        user = f"""项目名称：{project.get('name')}
客户名称：{project.get('client_name')}
行业：{project.get('industry') or '未提供'}
项目背景：{project.get('background') or '未提供'}

访谈标题：{interview.get('title')}
访谈目标：{interview.get('objective')}
受访者：{interview.get('interviewee_name') or '未提供'}（{interview.get('interviewee_title') or ''}，项目角色：{interview.get('interviewee_role') or ''}）
预计时长：{interview.get('planned_minutes') or '未提供'} 分钟
访谈语言：{interview.get('language', 'zh-CN')}
补充背景/预设问题：{interview.get('extra_context') or '无'}

请生成访谈问题大纲。如果补充背景中包含预设问题，必须将其纳入大纲。"""
        data = await llm.chat_json(OUTLINE_SYSTEM, user)
        sections = data.get("sections", [])
    return sections_to_flat(sections)


def sections_to_flat(sections: list[dict]) -> list[dict]:
    """Flatten [{title, questions[]}] into ordered rows with parent_id placeholders.

    Parent rows use temporary ids sec-N which the caller resolves on insert.
    """
    flat: list[dict] = []
    for si, sec in enumerate(sections):
        sec_id = f"sec-{si}"
        flat.append({"id": sec_id, "parent_id": None, "text": sec.get("title", f"分区{si+1}"),
                     "must_ask": False, "priority": 2, "is_section": True})
        for q in sec.get("questions", []):
            flat.append({"parent_id": sec_id, "text": q.get("text", ""),
                         "must_ask": bool(q.get("must_ask")), "priority": int(q.get("priority", 2)),
                         "is_section": False})
    return [q for q in flat if q["text"].strip()]


# ---------- Markdown export ----------

def export_markdown(interview: dict, questions: list[dict]) -> str:
    lines = [f"# {interview.get('title', '访谈大纲')}", ""]
    if interview.get("objective"):
        lines += [f"> 访谈目标：{interview['objective']}", ""]
    children: dict[str | None, list[dict]] = {}
    for q in questions:
        children.setdefault(q.get("parent_id"), []).append(q)

    def flags(q: dict) -> str:
        parts = []
        if q.get("must_ask"):
            parts.append("[必答]")
        pr = q.get("priority", 2)
        parts.append({1: "[P1]", 2: "[P2]", 3: "[P3]"}.get(pr, "[P2]"))
        return " ".join(parts)

    for top in children.get(None, []):
        kids = children.get(top["id"], [])
        if kids:  # section header
            lines.append(f"## {top['text']}")
            lines.append("")
            for i, q in enumerate(kids, 1):
                lines.append(f"{i}. {q['text']} {flags(q)}")
            lines.append("")
        else:  # top-level standalone question
            lines.append(f"- {top['text']} {flags(top)}")
    return "\n".join(lines).strip() + "\n"


# ---------- Markdown import ----------

FLAG_MUST = re.compile(r"\[(必答|must|MUST)\]")
FLAG_PRI = re.compile(r"\[P([123])\]", re.IGNORECASE)


def _clean_flags(text: str) -> tuple[str, bool, int]:
    must = bool(FLAG_MUST.search(text))
    pri_m = FLAG_PRI.search(text)
    pri = int(pri_m.group(1)) if pri_m else 2
    text = FLAG_MUST.sub("", text)
    text = FLAG_PRI.sub("", text)
    return text.strip(), must, pri


def parse_markdown(md: str) -> list[dict]:
    sections: list[dict] = []
    current: dict | None = None
    for raw in md.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.startswith("> "):
            continue
        h = re.match(r"^(#{1,6})\s+(.*)", line)
        if h:
            if len(h.group(1)) == 1 and not sections and current is None:
                continue  # document title
            current = {"title": h.group(2).strip(), "questions": []}
            sections.append(current)
            continue
        item = re.match(r"^\s*(?:[-*+]|\d+[.、)])\s+(.*)", line)
        if item:
            text, must, pri = _clean_flags(item.group(1))
            if not text:
                continue
            if current is None:
                current = {"title": "问题", "questions": []}
                sections.append(current)
            current["questions"].append({"text": text, "must_ask": must, "priority": pri})
    return sections_to_flat(sections)


# ---------- DOCX import ----------

def parse_docx(data: bytes) -> list[dict]:
    from docx import Document
    doc = Document(io.BytesIO(data))
    sections: list[dict] = []
    current: dict | None = None
    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style = (para.style.name or "").lower()
        if "heading" in style or "标题" in style:
            current = {"title": FLAG_MUST.sub("", FLAG_PRI.sub("", text)).strip(), "questions": []}
            sections.append(current)
        else:
            body, must, pri = _clean_flags(re.sub(r"^\s*(?:[-*•]|\d+[.、)])\s*", "", text))
            if not body:
                continue
            if current is None:
                current = {"title": "问题", "questions": []}
                sections.append(current)
            current["questions"].append({"text": body, "must_ask": must, "priority": pri})
    return sections_to_flat(sections)


# ---------- XLSX import ----------

def parse_xlsx(data: bytes) -> list[dict]:
    """Expected columns: 分区/section | 问题/question | 必答/must_ask | 优先级/priority.
    Header row optional; falls back to positional columns."""
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb.active
    rows = [[("" if c is None else str(c).strip()) for c in row]
            for row in ws.iter_rows(values_only=True)]
    rows = [r for r in rows if any(r)]
    if not rows:
        return []
    header = [h.lower() for h in rows[0]]

    def find_col(*names) -> int | None:
        for i, h in enumerate(header):
            if any(n in h for n in names):
                return i
        return None

    sec_col = find_col("分区", "section", "主题", "板块")
    q_col = find_col("问题", "question")
    must_col = find_col("必答", "must")
    pri_col = find_col("优先", "priority")
    if q_col is not None:
        data_rows = rows[1:]
    else:  # positional: A=section, B=question, C=must, D=priority
        sec_col, q_col, must_col, pri_col = 0, 1, 2, 3
        data_rows = rows

    sections: list[dict] = []
    by_title: dict[str, dict] = {}
    for r in data_rows:
        def cell(i):
            return r[i] if i is not None and i < len(r) else ""
        text = cell(q_col)
        if not text:
            continue
        title = cell(sec_col) or "问题"
        must = cell(must_col).lower() in ("1", "true", "yes", "y", "是", "必答", "√")
        try:
            pri = int(float(cell(pri_col))) if cell(pri_col) else 2
        except ValueError:
            pri = 2
        sec = by_title.get(title)
        if sec is None:
            sec = {"title": title, "questions": []}
            by_title[title] = sec
            sections.append(sec)
        sec["questions"].append({"text": text, "must_ask": must,
                                 "priority": min(max(pri, 1), 3)})
    return sections_to_flat(sections)
