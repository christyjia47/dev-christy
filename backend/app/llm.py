"""LLM adapter: Anthropic / OpenAI-compatible / Mock (works fully offline).

All callers use `await chat_json(system, user)` and get a parsed dict back,
or `await chat_text(system, user)` for free-form markdown.
"""
import asyncio
import json
import re

import httpx

from .config import CONFIG

LLM = CONFIG["llm"]


class LLMError(Exception):
    pass


def _extract_json(text: str) -> dict:
    """Pull the first JSON object out of a model reply (handles ```json fences)."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    start = text.find("{")
    if start == -1:
        raise LLMError(f"no JSON object in reply: {text[:200]}")
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start:i + 1])
    raise LLMError("unbalanced JSON in reply")


async def _openai_chat(system: str, user: str, *, model: str, json_mode: bool) -> str:
    url = LLM["base_url"].rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {LLM['api_key']}"}
    body = {
        "model": model,
        "temperature": LLM.get("temperature", 0.3),
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post(url, headers=headers, json=body)
        if r.status_code == 400 and json_mode:
            # some OpenAI-compatible servers don't support response_format
            body.pop("response_format", None)
            r = await client.post(url, headers=headers, json=body)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


async def _anthropic_chat(system: str, user: str, *, model: str) -> str:
    base = LLM.get("base_url") or "https://api.anthropic.com"
    if "anthropic" not in base:
        base = "https://api.anthropic.com"
    url = base.rstrip("/") + "/v1/messages"
    headers = {"x-api-key": LLM["api_key"], "anthropic-version": "2023-06-01"}
    body = {
        "model": model,
        "max_tokens": 4096,
        "system": system,
        "messages": [{"role": "user", "content": user}],
        "temperature": LLM.get("temperature", 0.3),
    }
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post(url, headers=headers, json=body)
        r.raise_for_status()
        return "".join(b.get("text", "") for b in r.json()["content"])


async def _call(system: str, user: str, *, fast: bool, json_mode: bool) -> str:
    provider = LLM["provider"]
    model = (LLM.get("fast_model") or LLM["model"]) if fast else LLM["model"]
    last_err: Exception | None = None
    for attempt in range(2):
        try:
            if provider == "anthropic":
                return await _anthropic_chat(system, user, model=model)
            return await _openai_chat(system, user, model=model, json_mode=json_mode)
        except (httpx.HTTPError, KeyError) as e:
            last_err = e
            await asyncio.sleep(1.5 * (attempt + 1))
    raise LLMError(f"LLM call failed after retries: {last_err}")


def is_mock() -> bool:
    return LLM["provider"] == "mock" or (LLM["provider"] != "mock" and not LLM.get("api_key")
                                         and "ollama" not in (LLM.get("base_url") or "")
                                         and "localhost" not in (LLM.get("base_url") or "")
                                         and "127.0.0.1" not in (LLM.get("base_url") or ""))


async def chat_text(system: str, user: str, *, fast: bool = False) -> str:
    if is_mock():
        raise LLMError("mock provider: caller must use its own fallback")
    return await _call(system, user, fast=fast, json_mode=False)


async def chat_json(system: str, user: str, *, fast: bool = False) -> dict:
    if is_mock():
        raise LLMError("mock provider: caller must use its own fallback")
    reply = await _call(system, user, fast=fast, json_mode=True)
    return _extract_json(reply)
