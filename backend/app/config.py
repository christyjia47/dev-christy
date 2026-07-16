"""Load application config from the repo-root config.json, with env overrides."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config.json"
DB_PATH = ROOT / "data" / "interview_assistant.db"

DEFAULTS = {
    "llm": {
        # provider: "mock" | "openai" | "anthropic"
        # "openai" means any OpenAI-compatible chat/completions endpoint
        # (OpenAI, DeepSeek, Moonshot, Qwen/DashScope, Ollama, vLLM, LM Studio ...)
        "provider": "mock",
        "base_url": "https://api.openai.com/v1",
        "api_key": "",
        "model": "gpt-4o-mini",
        # fast_model is used for the realtime mapping loop; falls back to model
        "fast_model": "",
        "temperature": 0.3,
    },
    "server": {"host": "127.0.0.1", "port": 8000},
    "asr": {
        # provider: "iflytek" (server-side realtime ASR + diarization)
        # or "webspeech" (browser-side, single-speaker degraded mode, no server ASR)
        "provider": "webspeech",
        "url": "wss://office-api-ast-dx.iflyaisol.com/ast/communicate/v1",
        "app_id": "",
        "access_key_id": "",       # 讯飞控制台的 APIKey
        "access_key_secret": "",   # 讯飞控制台的 APISecret
        "lang": "autodialect",
        "role_type": 2,            # 2 = 开启实时角色分离（盲分）
    },
    "mapping": {
        # seconds to wait after the last finalized utterance before calling the LLM
        "debounce_seconds": 2.0,
        # max dialogue turns sent to the LLM per mapping call
        "context_window": 14,
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        elif v not in (None, ""):
            out[k] = v
    return out


def load_config() -> dict:
    cfg = DEFAULTS
    if CONFIG_PATH.exists():
        try:
            raw = CONFIG_PATH.read_text(encoding="utf-8-sig").strip()
            if raw:
                cfg = _deep_merge(DEFAULTS, json.loads(raw))
        except Exception as e:  # malformed config should not kill the server
            print(f"[config] failed to parse {CONFIG_PATH}: {e}; using defaults")
    env_key = os.environ.get("LLM_API_KEY")
    if env_key:
        cfg["llm"]["api_key"] = env_key
    env_provider = os.environ.get("LLM_PROVIDER")
    if env_provider:
        cfg["llm"]["provider"] = env_provider
    env_base = os.environ.get("LLM_BASE_URL")
    if env_base:
        cfg["llm"]["base_url"] = env_base
    env_model = os.environ.get("LLM_MODEL")
    if env_model:
        cfg["llm"]["model"] = env_model
    return cfg


CONFIG = load_config()
