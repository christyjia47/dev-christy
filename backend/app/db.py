"""SQLite storage layer. Plain sqlite3 with row dicts — no ORM, demo-friendly."""
import sqlite3
import time
import uuid
from contextlib import contextmanager

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    client_name TEXT NOT NULL,
    industry TEXT DEFAULT '',
    background TEXT DEFAULT '',
    archived INTEGER DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS interviews (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    title TEXT NOT NULL,
    objective TEXT DEFAULT '',
    interviewee_name TEXT DEFAULT '',
    interviewee_title TEXT DEFAULT '',
    interviewee_role TEXT DEFAULT '',
    planned_minutes INTEGER DEFAULT 0,
    language TEXT DEFAULT 'zh-CN',
    extra_context TEXT DEFAULT '',
    status TEXT DEFAULT 'draft',
    started_at REAL,
    ended_at REAL,
    created_at REAL NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id)
);
CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY,
    interview_id TEXT NOT NULL,
    parent_id TEXT,
    order_idx INTEGER DEFAULT 0,
    text TEXT NOT NULL,
    must_ask INTEGER DEFAULT 0,
    priority INTEGER DEFAULT 2,
    status TEXT DEFAULT 'unanswered',
    answer TEXT DEFAULT '',
    is_new INTEGER DEFAULT 0,
    created_at REAL NOT NULL,
    FOREIGN KEY (interview_id) REFERENCES interviews(id)
);
CREATE TABLE IF NOT EXISTS utterances (
    id TEXT PRIMARY KEY,
    interview_id TEXT NOT NULL,
    role TEXT NOT NULL,
    speaker_name TEXT DEFAULT '',
    speaker_label TEXT DEFAULT '',
    text TEXT NOT NULL,
    ts REAL NOT NULL,
    seq INTEGER NOT NULL,
    FOREIGN KEY (interview_id) REFERENCES interviews(id)
);
CREATE TABLE IF NOT EXISTS notes (
    id TEXT PRIMARY KEY,
    interview_id TEXT NOT NULL,
    question_id TEXT,
    text TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence (
    question_id TEXT NOT NULL,
    utterance_id TEXT NOT NULL,
    PRIMARY KEY (question_id, utterance_id)
);
CREATE TABLE IF NOT EXISTS summaries (
    interview_id TEXT PRIMARY KEY,
    content_md TEXT NOT NULL,
    generated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_interviews_project ON interviews(project_id);
CREATE INDEX IF NOT EXISTS idx_questions_interview ON questions(interview_id);
CREATE INDEX IF NOT EXISTS idx_utterances_interview ON utterances(interview_id, seq);
"""


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)
        # lightweight migration for databases created before speaker_label existed
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(utterances)")}
        if "speaker_label" not in cols:
            conn.execute("ALTER TABLE utterances ADD COLUMN speaker_label TEXT DEFAULT ''")


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def now() -> float:
    return time.time()


def rows_to_dicts(rows) -> list[dict]:
    return [dict(r) for r in rows]


# ---------- projects ----------

def list_projects() -> list[dict]:
    with connect() as c:
        rows = c.execute(
            """SELECT p.*, (
                    SELECT MAX(COALESCE(i.started_at, i.created_at))
                    FROM interviews i WHERE i.project_id = p.id
               ) AS last_interview_at,
               (SELECT COUNT(*) FROM interviews i WHERE i.project_id = p.id) AS interview_count
               FROM projects p WHERE p.archived = 0 ORDER BY p.created_at DESC"""
        ).fetchall()
        return rows_to_dicts(rows)


def get_project(pid: str) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
        return dict(row) if row else None


def create_project(data: dict) -> dict:
    pid = new_id()
    with connect() as c:
        c.execute(
            "INSERT INTO projects (id,name,client_name,industry,background,created_at) VALUES (?,?,?,?,?,?)",
            (pid, data["name"], data["client_name"], data.get("industry", ""),
             data.get("background", ""), now()),
        )
    return get_project(pid)


def update_project(pid: str, data: dict) -> dict | None:
    with connect() as c:
        c.execute(
            "UPDATE projects SET name=?, client_name=?, industry=?, background=? WHERE id=?",
            (data["name"], data["client_name"], data.get("industry", ""),
             data.get("background", ""), pid),
        )
    return get_project(pid)


def delete_project(pid: str):
    with connect() as c:
        iids = [r["id"] for r in c.execute("SELECT id FROM interviews WHERE project_id=?", (pid,))]
        for iid in iids:
            _delete_interview_children(c, iid)
        c.execute("DELETE FROM interviews WHERE project_id=?", (pid,))
        c.execute("DELETE FROM projects WHERE id=?", (pid,))


# ---------- interviews ----------

def list_interviews(pid: str) -> list[dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM interviews WHERE project_id=? ORDER BY created_at DESC", (pid,)
        ).fetchall()
        return rows_to_dicts(rows)


def get_interview(iid: str) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM interviews WHERE id=?", (iid,)).fetchone()
        return dict(row) if row else None


def create_interview(pid: str, data: dict) -> dict:
    iid = new_id()
    with connect() as c:
        c.execute(
            """INSERT INTO interviews
               (id,project_id,title,objective,interviewee_name,interviewee_title,
                interviewee_role,planned_minutes,language,extra_context,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (iid, pid, data["title"], data.get("objective", ""),
             data.get("interviewee_name", ""), data.get("interviewee_title", ""),
             data.get("interviewee_role", ""), data.get("planned_minutes", 0) or 0,
             data.get("language", "zh-CN"), data.get("extra_context", ""), now()),
        )
    return get_interview(iid)


def update_interview(iid: str, data: dict) -> dict | None:
    with connect() as c:
        c.execute(
            """UPDATE interviews SET title=?, objective=?, interviewee_name=?,
               interviewee_title=?, interviewee_role=?, planned_minutes=?,
               language=?, extra_context=? WHERE id=?""",
            (data["title"], data.get("objective", ""), data.get("interviewee_name", ""),
             data.get("interviewee_title", ""), data.get("interviewee_role", ""),
             data.get("planned_minutes", 0) or 0, data.get("language", "zh-CN"),
             data.get("extra_context", ""), iid),
        )
    return get_interview(iid)


def set_interview_status(iid: str, status: str, *, started: bool = False, ended: bool = False):
    with connect() as c:
        if started:
            c.execute("UPDATE interviews SET status=?, started_at=COALESCE(started_at, ?) WHERE id=?",
                      (status, now(), iid))
        elif ended:
            c.execute("UPDATE interviews SET status=?, ended_at=? WHERE id=?", (status, now(), iid))
        else:
            c.execute("UPDATE interviews SET status=? WHERE id=?", (status, iid))


def _delete_interview_children(c, iid: str):
    qids = [r["id"] for r in c.execute("SELECT id FROM questions WHERE interview_id=?", (iid,))]
    if qids:
        marks = ",".join("?" * len(qids))
        c.execute(f"DELETE FROM evidence WHERE question_id IN ({marks})", qids)
    c.execute("DELETE FROM questions WHERE interview_id=?", (iid,))
    c.execute("DELETE FROM utterances WHERE interview_id=?", (iid,))
    c.execute("DELETE FROM notes WHERE interview_id=?", (iid,))
    c.execute("DELETE FROM summaries WHERE interview_id=?", (iid,))


def delete_interview(iid: str):
    with connect() as c:
        _delete_interview_children(c, iid)
        c.execute("DELETE FROM interviews WHERE id=?", (iid,))


# ---------- questions ----------

def list_questions(iid: str) -> list[dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM questions WHERE interview_id=? ORDER BY order_idx", (iid,)
        ).fetchall()
        qs = rows_to_dicts(rows)
        ev = c.execute(
            """SELECT e.question_id, e.utterance_id FROM evidence e
               JOIN questions q ON q.id = e.question_id WHERE q.interview_id=?""",
            (iid,),
        ).fetchall()
        ev_map: dict[str, list[str]] = {}
        for r in ev:
            ev_map.setdefault(r["question_id"], []).append(r["utterance_id"])
        for q in qs:
            q["evidence"] = ev_map.get(q["id"], [])
        return qs


def replace_questions(iid: str, questions: list[dict]):
    """Bulk save from the outline editor. Keeps answers/evidence of surviving ids."""
    with connect() as c:
        existing = {r["id"] for r in c.execute(
            "SELECT id FROM questions WHERE interview_id=?", (iid,))}
        incoming_ids = set()
        for idx, q in enumerate(questions):
            qid = q.get("id") or new_id()
            incoming_ids.add(qid)
            if qid in existing:
                c.execute(
                    """UPDATE questions SET parent_id=?, order_idx=?, text=?, must_ask=?,
                       priority=?, is_new=? WHERE id=?""",
                    (q.get("parent_id"), idx, q["text"], int(q.get("must_ask", 0)),
                     int(q.get("priority", 2)), int(q.get("is_new", 0)), qid),
                )
            else:
                c.execute(
                    """INSERT INTO questions
                       (id,interview_id,parent_id,order_idx,text,must_ask,priority,is_new,created_at)
                       VALUES (?,?,?,?,?,?,?,?,?)""",
                    (qid, iid, q.get("parent_id"), idx, q["text"], int(q.get("must_ask", 0)),
                     int(q.get("priority", 2)), int(q.get("is_new", 0)), now()),
                )
        stale = existing - incoming_ids
        if stale:
            marks = ",".join("?" * len(stale))
            c.execute(f"DELETE FROM evidence WHERE question_id IN ({marks})", list(stale))
            c.execute(f"DELETE FROM questions WHERE id IN ({marks})", list(stale))


def add_question(iid: str, text: str, *, parent_id: str | None = None,
                 must_ask: bool = False, priority: int = 2, is_new: bool = False,
                 answer: str = "", status: str = "unanswered") -> dict:
    qid = new_id()
    with connect() as c:
        max_idx = c.execute(
            "SELECT COALESCE(MAX(order_idx), -1) AS m FROM questions WHERE interview_id=?", (iid,)
        ).fetchone()["m"]
        c.execute(
            """INSERT INTO questions
               (id,interview_id,parent_id,order_idx,text,must_ask,priority,is_new,answer,status,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (qid, iid, parent_id, max_idx + 1, text, int(must_ask), priority,
             int(is_new), answer, status, now()),
        )
        row = c.execute("SELECT * FROM questions WHERE id=?", (qid,)).fetchone()
        return dict(row)


def update_question_fields(qid: str, **fields):
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    with connect() as c:
        c.execute(f"UPDATE questions SET {cols} WHERE id=?", (*fields.values(), qid))


def add_evidence(qid: str, utterance_ids: list[str]):
    with connect() as c:
        for uid in utterance_ids:
            c.execute("INSERT OR IGNORE INTO evidence (question_id, utterance_id) VALUES (?,?)",
                      (qid, uid))


# ---------- utterances ----------

def add_utterance(iid: str, role: str, text: str, speaker_name: str = "",
                  speaker_label: str = "") -> dict:
    uid = new_id()
    with connect() as c:
        seq = c.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 AS s FROM utterances WHERE interview_id=?", (iid,)
        ).fetchone()["s"]
        ts = now()
        c.execute(
            """INSERT INTO utterances (id,interview_id,role,speaker_name,speaker_label,text,ts,seq)
               VALUES (?,?,?,?,?,?,?,?)""",
            (uid, iid, role, speaker_name, speaker_label, text, ts, seq),
        )
        return {"id": uid, "interview_id": iid, "role": role, "speaker_name": speaker_name,
                "speaker_label": speaker_label, "text": text, "ts": ts, "seq": seq}


def set_speaker_role(iid: str, speaker_label: str, role: str) -> int:
    """Assign a role to every utterance of a diarization speaker label."""
    with connect() as c:
        cur = c.execute(
            "UPDATE utterances SET role=? WHERE interview_id=? AND speaker_label=?",
            (role, iid, speaker_label),
        )
        return cur.rowcount


def set_utterance_roles(iid: str, role_by_label: dict[str, str]) -> int:
    changed = 0
    with connect() as c:
        for label, role in role_by_label.items():
            cur = c.execute(
                "UPDATE utterances SET role=? WHERE interview_id=? AND speaker_label=? AND role<>?",
                (role, iid, label, role),
            )
            changed += cur.rowcount
    return changed


def list_utterances(iid: str) -> list[dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM utterances WHERE interview_id=? ORDER BY seq", (iid,)
        ).fetchall()
        return rows_to_dicts(rows)


# ---------- notes ----------

def add_note(iid: str, text: str, question_id: str | None = None) -> dict:
    nid = new_id()
    with connect() as c:
        c.execute(
            "INSERT INTO notes (id,interview_id,question_id,text,created_at) VALUES (?,?,?,?,?)",
            (nid, iid, question_id, text, now()),
        )
        return dict(c.execute("SELECT * FROM notes WHERE id=?", (nid,)).fetchone())


def list_notes(iid: str) -> list[dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM notes WHERE interview_id=? ORDER BY created_at", (iid,)
        ).fetchall()
        return rows_to_dicts(rows)


# ---------- summaries ----------

def save_summary(iid: str, content_md: str):
    with connect() as c:
        c.execute(
            """INSERT INTO summaries (interview_id, content_md, generated_at) VALUES (?,?,?)
               ON CONFLICT(interview_id) DO UPDATE SET content_md=excluded.content_md,
               generated_at=excluded.generated_at""",
            (iid, content_md, now()),
        )


def get_summary(iid: str) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM summaries WHERE interview_id=?", (iid,)).fetchone()
        return dict(row) if row else None
