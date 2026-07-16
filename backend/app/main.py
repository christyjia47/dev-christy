"""FastAPI app: REST API + interview WebSocket + static frontend serving."""
import asyncio
import json
import wave
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile, File, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db, llm, outline, summary as summary_mod
from .aggregate import SentenceAggregator
from .asr import create_asr_session
from .config import CONFIG, ROOT
from .mapping import ENGINES
from .rooms import ROOMS

RECORDINGS = ROOT / "data" / "recordings"

app = FastAPI(title="Agentic Interview Assistant")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)


@app.on_event("startup")
def _startup():
    db.init_db()
    mode = "mock (离线演示模式)" if llm.is_mock() else \
        f"{CONFIG['llm']['provider']} / {CONFIG['llm']['model']}"
    print(f"[llm] provider = {mode}")


# ---------- schemas ----------

class ProjectIn(BaseModel):
    name: str
    client_name: str
    industry: str = ""
    background: str = ""


class InterviewIn(BaseModel):
    title: str
    objective: str = ""
    interviewee_name: str = ""
    interviewee_title: str = ""
    interviewee_role: str = ""
    planned_minutes: int = 0
    language: str = "zh-CN"
    extra_context: str = ""


class QuestionIn(BaseModel):
    id: str | None = None
    parent_id: str | None = None
    text: str
    must_ask: bool = False
    priority: int = 2
    is_new: bool = False


class QuestionsSaveIn(BaseModel):
    questions: list[QuestionIn]


class NoteIn(BaseModel):
    text: str
    question_id: str | None = None


class SummaryIn(BaseModel):
    content_md: str


def _need(entity, name="资源"):
    if entity is None:
        raise HTTPException(404, f"{name}不存在")
    return entity


# ---------- projects ----------

@app.get("/api/projects")
def api_list_projects():
    return db.list_projects()


@app.post("/api/projects")
def api_create_project(body: ProjectIn):
    return db.create_project(body.model_dump())


@app.get("/api/projects/{pid}")
def api_get_project(pid: str):
    p = _need(db.get_project(pid), "项目")
    p["interviews"] = db.list_interviews(pid)
    return p


@app.put("/api/projects/{pid}")
def api_update_project(pid: str, body: ProjectIn):
    _need(db.get_project(pid), "项目")
    return db.update_project(pid, body.model_dump())


@app.delete("/api/projects/{pid}")
def api_delete_project(pid: str):
    db.delete_project(pid)
    return {"ok": True}


# ---------- interviews ----------

@app.post("/api/projects/{pid}/interviews")
def api_create_interview(pid: str, body: InterviewIn):
    _need(db.get_project(pid), "项目")
    return db.create_interview(pid, body.model_dump())


@app.get("/api/interviews/{iid}")
def api_get_interview(iid: str):
    itv = _need(db.get_interview(iid), "访谈")
    itv["project"] = db.get_project(itv["project_id"])
    return itv


@app.put("/api/interviews/{iid}")
def api_update_interview(iid: str, body: InterviewIn):
    _need(db.get_interview(iid), "访谈")
    return db.update_interview(iid, body.model_dump())


@app.delete("/api/interviews/{iid}")
def api_delete_interview(iid: str):
    db.delete_interview(iid)
    return {"ok": True}


# ---------- questions / outline ----------

@app.get("/api/interviews/{iid}/questions")
def api_list_questions(iid: str):
    return db.list_questions(iid)


@app.put("/api/interviews/{iid}/questions")
def api_save_questions(iid: str, body: QuestionsSaveIn):
    _need(db.get_interview(iid), "访谈")
    qs = [q.model_dump() for q in body.questions]
    # resolve temporary section ids (sec-N or editor temp ids) to real ids
    id_map: dict[str, str] = {}
    for q in qs:
        if q.get("id") and (q["id"].startswith("sec-") or q["id"].startswith("tmp-")):
            id_map[q["id"]] = db.new_id()
            q["id"] = id_map[q["id"]]
    for q in qs:
        if q.get("parent_id") in id_map:
            q["parent_id"] = id_map[q["parent_id"]]
    db.replace_questions(iid, qs)
    return db.list_questions(iid)


@app.post("/api/interviews/{iid}/questions/generate")
async def api_generate_outline(iid: str):
    itv = _need(db.get_interview(iid), "访谈")
    project = db.get_project(itv["project_id"])
    try:
        flat = await outline.generate_outline(project, itv)
    except llm.LLMError as e:
        raise HTTPException(502, f"LLM 调用失败：{e}")
    id_map = {}
    for q in flat:
        if q.get("id"):
            id_map[q["id"]] = db.new_id()
            q["id"] = id_map[q["id"]]
    for q in flat:
        if q.get("parent_id") in id_map:
            q["parent_id"] = id_map[q["parent_id"]]
    db.replace_questions(iid, flat)
    return db.list_questions(iid)


@app.post("/api/interviews/{iid}/questions/import")
async def api_import_outline(iid: str, file: UploadFile = File(...)):
    _need(db.get_interview(iid), "访谈")
    data = await file.read()
    name = (file.filename or "").lower()
    try:
        if name.endswith(".docx"):
            flat = outline.parse_docx(data)
        elif name.endswith(".xlsx"):
            flat = outline.parse_xlsx(data)
        else:
            flat = outline.parse_markdown(data.decode("utf-8-sig", errors="replace"))
    except Exception as e:
        raise HTTPException(400, f"文件解析失败：{e}")
    if not flat:
        raise HTTPException(400, "未能从文件中解析出任何问题")
    id_map = {}
    for q in flat:
        if q.get("id"):
            id_map[q["id"]] = db.new_id()
            q["id"] = id_map[q["id"]]
    for q in flat:
        if q.get("parent_id") in id_map:
            q["parent_id"] = id_map[q["parent_id"]]
    db.replace_questions(iid, flat)
    return db.list_questions(iid)


@app.get("/api/interviews/{iid}/questions/export.md")
def api_export_outline(iid: str):
    itv = _need(db.get_interview(iid), "访谈")
    md = outline.export_markdown(itv, db.list_questions(iid))
    return PlainTextResponse(md, media_type="text/markdown; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="outline-{iid}.md"'})


class QuestionPatch(BaseModel):
    status: str | None = None
    answer: str | None = None
    must_ask: bool | None = None
    priority: int | None = None


@app.patch("/api/questions/{qid}")
async def api_patch_question(qid: str, body: QuestionPatch):
    fields = {k: (int(v) if isinstance(v, bool) else v)
              for k, v in body.model_dump().items() if v is not None}
    if fields:
        db.update_question_fields(qid, **fields)
    return {"ok": True}


# ---------- interview lifecycle ----------

@app.post("/api/interviews/{iid}/start")
async def api_start_interview(iid: str):
    itv = _need(db.get_interview(iid), "访谈")
    if itv["status"] == "done":
        raise HTTPException(400, "访谈已结束")
    db.set_interview_status(iid, "live", started=True)
    return db.get_interview(iid)


@app.post("/api/interviews/{iid}/pause")
async def api_pause_interview(iid: str):
    _need(db.get_interview(iid), "访谈")
    db.set_interview_status(iid, "paused")
    eng = ENGINES.peek(iid)
    if eng:
        eng.paused = True
        await eng.push_state()
    return db.get_interview(iid)


@app.post("/api/interviews/{iid}/resume")
async def api_resume_interview(iid: str):
    _need(db.get_interview(iid), "访谈")
    db.set_interview_status(iid, "live")
    eng = ENGINES.peek(iid)
    if eng:
        eng.paused = False
        await eng.push_state()
    return db.get_interview(iid)


@app.post("/api/interviews/{iid}/end")
async def api_end_interview(iid: str):
    _need(db.get_interview(iid), "访谈")
    eng = ENGINES.peek(iid)
    if eng:
        eng.paused = False
        await eng.flush()
        await ENGINES.drop(iid)
    db.set_interview_status(iid, "done", ended=True)
    try:
        _pcm_to_wav(iid)  # finalize recording for download / offline re-run
    except Exception:
        pass
    room = ROOMS.rooms.get(iid)
    if room:
        await room.broadcast({"type": "interview_ended"})
    return db.get_interview(iid)


# ---------- transcript / notes ----------

@app.get("/api/interviews/{iid}/transcript")
def api_transcript(iid: str):
    return db.list_utterances(iid)


@app.get("/api/interviews/{iid}/notes")
def api_list_notes(iid: str):
    return db.list_notes(iid)


@app.post("/api/interviews/{iid}/notes")
def api_add_note(iid: str, body: NoteIn):
    _need(db.get_interview(iid), "访谈")
    return db.add_note(iid, body.text, body.question_id)


# ---------- summary ----------

@app.post("/api/interviews/{iid}/summary/generate")
async def api_generate_summary(iid: str):
    _need(db.get_interview(iid), "访谈")
    try:
        md = await summary_mod.generate_summary(iid)
    except llm.LLMError as e:
        raise HTTPException(502, f"LLM 调用失败：{e}")
    return {"content_md": md}


@app.get("/api/interviews/{iid}/summary")
def api_get_summary(iid: str):
    s = db.get_summary(iid)
    return s or {"content_md": "", "generated_at": None}


@app.put("/api/interviews/{iid}/summary")
def api_save_summary(iid: str, body: SummaryIn):
    db.save_summary(iid, body.content_md)
    return {"ok": True}


@app.get("/api/interviews/{iid}/summary/export.md")
def api_export_summary(iid: str):
    s = db.get_summary(iid)
    if not s:
        raise HTTPException(404, "还没有生成总结")
    return PlainTextResponse(s["content_md"], media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition":
                                      f'attachment; filename="summary-{iid}.md"'})


@app.get("/api/config")
def api_config_info():
    return {"llm_mode": "mock" if llm.is_mock() else CONFIG["llm"]["provider"],
            "model": CONFIG["llm"]["model"] if not llm.is_mock() else None,
            "asr_provider": CONFIG["asr"]["provider"]}


# ---------- WebSocket ----------

@app.websocket("/ws/interviews/{iid}")
async def ws_interview(ws: WebSocket, iid: str, role: str = "consultant", name: str = ""):
    itv = db.get_interview(iid)
    if itv is None:
        await ws.close(code=4404)
        return
    await ws.accept()
    if role not in ("consultant", "client"):
        role = "client"
    room = ROOMS.join(iid, ws, role, name)
    eng = ENGINES.get(iid, room.broadcast)
    eng.start()
    await room.broadcast({"type": "presence", "roles": room.roles_online()})
    await eng.push_state()
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            mtype = msg.get("type")
            if mtype == "utterance":
                text = (msg.get("text") or "").strip()
                if not text:
                    continue
                u_role = msg.get("role") or role
                if msg.get("is_final"):
                    u = db.add_utterance(iid, u_role, text, msg.get("speaker_name") or name)
                    await room.broadcast({"type": "transcript", "utterance": u})
                    if not eng.paused:
                        eng.feed(u)
                else:
                    await room.broadcast({"type": "transcript_interim",
                                          "role": u_role, "text": text},
                                         exclude=None)
            elif mtype == "question_action":
                qid = msg.get("question_id")
                action = msg.get("action")
                if qid and action in ("answered", "skipped", "unanswered"):
                    db.update_question_fields(qid, status=action)
                    await eng.push_state()
            elif mtype == "add_question":
                text = (msg.get("text") or "").strip()
                if text:
                    db.add_question(iid, text, must_ask=bool(msg.get("must_ask")))
                    await eng.push_state()
            elif mtype == "note":
                text = (msg.get("text") or "").strip()
                if text:
                    n = db.add_note(iid, text, msg.get("question_id"))
                    await room.broadcast({"type": "note", "note": n})
            elif mtype == "set_speaker_role":
                label = str(msg.get("speaker_label") or "")
                new_role = msg.get("role")
                if label and new_role in ("consultant", "client"):
                    db.set_speaker_role(iid, label, new_role)
                    eng.set_speaker_role(label, new_role)
                    await room.broadcast({"type": "speaker_roles",
                                          "speaker_roles": eng.speaker_roles})
                    await eng.push_state()
            elif mtype == "request_state":
                await eng.push_state()
    except WebSocketDisconnect:
        pass
    finally:
        ROOMS.leave(iid, ws)
        r = ROOMS.rooms.get(iid)
        if r:
            await r.broadcast({"type": "presence", "roles": r.roles_online()})


# ---------- audio ingest (single-mic mode: browser streams raw PCM) ----------

def _pcm_to_wav(iid: str):
    pcm_path = RECORDINGS / f"{iid}.pcm"
    wav_path = RECORDINGS / f"{iid}.wav"
    if not pcm_path.exists():
        return None
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(pcm_path.read_bytes())
    return wav_path


@app.get("/api/interviews/{iid}/recording.wav")
def api_recording(iid: str):
    wav_path = RECORDINGS / f"{iid}.wav"
    if not wav_path.exists():
        wav_path = _pcm_to_wav(iid)
    if wav_path is None or not wav_path.exists():
        raise HTTPException(404, "没有录音")
    return FileResponse(wav_path, media_type="audio/wav",
                        filename=f"recording-{iid}.wav")


@app.websocket("/ws/audio/{iid}")
async def ws_audio(ws: WebSocket, iid: str):
    """Browser streams 16k/16bit/mono PCM frames; we bridge to the ASR
    provider, persist the raw audio, and turn transcript events into
    utterances fed to the mapping engine."""
    itv = db.get_interview(iid)
    if itv is None or CONFIG["asr"]["provider"] == "webspeech":
        await ws.close(code=4400)
        return
    await ws.accept()
    room = ROOMS.room(iid)
    eng = ENGINES.get(iid, room.broadcast)
    eng.start()

    RECORDINGS.mkdir(parents=True, exist_ok=True)
    rec_file = open(RECORDINGS / f"{iid}.pcm", "ab")

    async def emit_sentence(speaker: str, text: str):
        role = eng.resolve_role(speaker)
        u = db.add_utterance(iid, role, text, speaker_label=speaker)
        await room.broadcast({"type": "transcript", "utterance": u})
        if not eng.paused:
            eng.feed(u)

    agg = SentenceAggregator(emit_sentence)

    async def idle_flusher():
        while True:
            await asyncio.sleep(1.0)
            await agg.idle_check()

    flusher = asyncio.create_task(idle_flusher())

    async def on_asr_event(evt: dict):
        kind = evt.get("kind")
        if kind == "interim":
            await room.broadcast({
                "type": "transcript_interim",
                "role": eng.resolve_role(evt["speaker"]),
                "speaker_label": evt["speaker"],
                "text": agg.buf + evt["text"] if agg.speaker == evt["speaker"] else evt["text"],
            })
        elif kind == "final":
            await agg.add(evt["speaker"], evt["text"])
        elif kind == "error":
            await room.broadcast({"type": "asr_error", "message": evt.get("message", "")})
            await ws.send_text(json.dumps(
                {"type": "asr_error", "message": evt.get("message", "")},
                ensure_ascii=False))

    try:
        asr = create_asr_session(CONFIG["asr"], on_asr_event)
        await asr.connect()
    except Exception as e:
        rec_file.close()
        try:
            await ws.send_text(json.dumps(
                {"type": "asr_error", "message": f"ASR 连接失败：{e}"}, ensure_ascii=False))
        finally:
            await ws.close(code=4502)
        return

    await ws.send_text(json.dumps({"type": "asr_ready"}))
    try:
        while True:
            packet = await ws.receive()
            if packet.get("type") == "websocket.disconnect":
                break
            if packet.get("bytes"):
                pcm = packet["bytes"]
                rec_file.write(pcm)
                await asr.send_audio(pcm)
            elif packet.get("text"):
                try:
                    msg = json.loads(packet["text"])
                except json.JSONDecodeError:
                    continue
                if msg.get("type") == "stop":
                    break
    except WebSocketDisconnect:
        pass
    finally:
        rec_file.close()
        try:
            await asr.finish()
            await asyncio.sleep(1.5)  # let trailing finals arrive
        except Exception:
            pass
        await asr.close()
        flusher.cancel()
        await agg.close()


# ---------- static frontend (production build) ----------

DIST = ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        target = DIST / full_path
        if full_path and target.is_file():
            return FileResponse(target)
        return FileResponse(DIST / "index.html")
