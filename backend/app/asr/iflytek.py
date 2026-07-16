"""iFlytek 实时语音转写大模型 (RTASR LLM) websocket client.

Docs: https://www.xfyun.cn/doc/spark/asr_llm/rtasr_llm.html

Protocol summary:
- Handshake: wss://office-api-ast-dx.iflyaisol.com/ast/communicate/v1?<params>
  where params include appId / accessKeyId / utc / uuid / lang / audio_encode /
  samplerate / role_type, plus `signature` = Base64(HmacSHA1(query, accessKeySecret))
  computed over the ascending-sorted, URL-encoded parameter string.
- Audio: binary frames, PCM s16le 16k mono, 1280 bytes / 40ms.
- End: text frame {"end": true, "sessionId": ...}.
- Results: JSON; sentence words at data.cn.st.rt[].ws[].cw[], word text in `w`,
  speaker switch in `rl` (0 = same speaker as before, N = switch to speaker N),
  st.type "1" = interim, "0" = finalized sentence.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import time
import traceback
import uuid as uuid_mod
from urllib.parse import quote

import websockets

DEFAULT_URL = "wss://office-api-ast-dx.iflyaisol.com/ast/communicate/v1"


def _utc_now() -> str:
    s = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    if not s.endswith(("0", "1", "2", "3", "4", "5", "6", "7", "8", "9")) or len(s) < 24:
        s = time.strftime("%Y-%m-%dT%H:%M:%S") + "+0800"
    return s


def _build_url(cfg: dict) -> str:
    params = {
        "appId": cfg["app_id"],
        "accessKeyId": cfg["access_key_id"],
        "utc": _utc_now(),
        "uuid": uuid_mod.uuid4().hex,
        "lang": cfg.get("lang", "autodialect"),
        "audio_encode": "pcm_s16le",
        "samplerate": "16000",
        "role_type": str(cfg.get("role_type", 2)),
    }
    if cfg.get("pd"):
        params["pd"] = cfg["pd"]
    # signature: ascending sort -> url-encoded k=v join -> HmacSHA1 -> Base64
    base = "&".join(
        f"{quote(k, safe='')}={quote(str(v), safe='')}"
        for k, v in sorted(params.items())
    )
    sig = base64.b64encode(
        hmac.new(cfg["access_key_secret"].encode(), base.encode(), hashlib.sha1).digest()
    ).decode()
    url = cfg.get("url") or DEFAULT_URL
    return f"{url}?{base}&signature={quote(sig, safe='')}"


class IflytekRTASRSession:
    """One live transcription session (one websocket to iFlytek)."""

    def __init__(self, cfg: dict, on_event):
        self.cfg = cfg
        self.on_event = on_event  # async fn(dict)
        self.ws = None
        self.session_id: str | None = None
        self._recv_task: asyncio.Task | None = None
        self._closed = False
        # diarization state: rl=0 means "same speaker as previous word"
        self._current_speaker = "1"

    async def connect(self):
        url = _build_url(self.cfg)
        self.ws = await websockets.connect(url, max_size=10 * 1024 * 1024)
        self._recv_task = asyncio.create_task(self._recv_loop())

    async def send_audio(self, pcm: bytes):
        if self.ws is not None and not self._closed:
            await self.ws.send(pcm)

    async def finish(self):
        """Signal end-of-audio; server flushes remaining results then closes."""
        if self.ws is None or self._closed:
            return
        try:
            end_msg: dict = {"end": True}
            if self.session_id:
                end_msg["sessionId"] = self.session_id
            await self.ws.send(json.dumps(end_msg))
        except websockets.exceptions.ConnectionClosed:
            pass

    async def close(self):
        self._closed = True
        if self.ws is not None:
            try:
                await self.ws.close()
            except Exception:
                pass
        if self._recv_task:
            try:
                await asyncio.wait_for(self._recv_task, timeout=5)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._recv_task.cancel()

    # ---------- receiving ----------

    async def _recv_loop(self):
        try:
            async for raw in self.ws:
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", errors="replace")
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                await self._handle(msg)
        except websockets.exceptions.ConnectionClosed:
            pass
        except Exception:
            traceback.print_exc()
            await self._emit({"kind": "error", "message": "ASR 连接异常中断"})

    async def _handle(self, msg: dict):
        action = msg.get("action")
        if action == "started":
            self.session_id = msg.get("sid") or msg.get("sessionId") or msg.get("data")
            return
        if action == "error" or msg.get("code") not in (None, 0, "0"):
            desc = msg.get("desc") or msg.get("message") or str(msg)
            code = msg.get("code")
            # 37009 = last frame already sent; not an error for us
            if str(code) == "37009":
                return
            await self._emit({"kind": "error", "message": f"讯飞 ASR 错误 {code}: {desc}"})
            return
        data = msg.get("data")
        if data is None and action == "result":
            data = msg
        if not isinstance(data, dict):
            # some deployments wrap the payload as a JSON string
            if isinstance(data, str):
                try:
                    data = json.loads(data)
                except json.JSONDecodeError:
                    return
            else:
                return
        cn = data.get("cn")
        if not cn:
            return
        st = cn.get("st") or {}
        segments = self._extract_segments(st)
        is_final = str(st.get("type", "1")) == "0"
        for speaker, text in segments:
            if not text.strip():
                continue
            await self._emit({
                "kind": "final" if is_final else "interim",
                "text": text.strip(),
                "speaker": speaker,
            })

    def _extract_segments(self, st: dict) -> list[tuple[str, str]]:
        """Walk rt[].ws[].cw[], splitting text runs on speaker switches (rl)."""
        segments: list[tuple[str, str]] = []
        buf = ""
        speaker = self._current_speaker
        for rt in st.get("rt", []):
            for ws_item in rt.get("ws", []):
                cws = ws_item.get("cw", [])
                if not cws:
                    continue
                cw = cws[0]
                rl = str(cw.get("rl", "0"))
                if rl not in ("0", "", "None") and rl != speaker:
                    if buf:
                        segments.append((speaker, buf))
                        buf = ""
                    speaker = rl
                w = cw.get("w", "")
                buf += w
        if buf:
            segments.append((speaker, buf))
        # only advance persistent speaker state on finalized sentences
        if str(st.get("type", "1")) == "0":
            self._current_speaker = speaker
        return segments

    async def _emit(self, event: dict):
        try:
            await self.on_event(event)
        except Exception:
            traceback.print_exc()
