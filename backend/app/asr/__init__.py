"""ASR provider abstraction.

A provider session receives raw PCM (16k, 16bit, mono) via `send_audio` and
emits transcript events through the `on_event` callback:

    {"kind": "interim", "text": str, "speaker": str}
    {"kind": "final",   "text": str, "speaker": str}
    {"kind": "error",   "message": str}

`speaker` is the diarization label ("1", "2", ...) — identity only, no role.
Role attribution is done downstream by the mapping LLM.
"""
from .iflytek import IflytekRTASRSession


def create_asr_session(asr_config: dict, on_event):
    provider = asr_config.get("provider", "")
    if provider == "iflytek":
        return IflytekRTASRSession(asr_config, on_event)
    raise ValueError(f"未知的 ASR provider: {provider!r}（当前支持: iflytek）")
