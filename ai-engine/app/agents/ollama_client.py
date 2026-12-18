"""Local LLM via Ollama (http://127.0.0.1:11434). Runs entirely on this machine: no API key, no usage billing.

Used for the Ask assistant, the committee narrative and research-chat answers when AI_PROVIDER=ollama.
"""
from __future__ import annotations

import json
import logging
import time

import httpx

from ..config import settings

log = logging.getLogger("ollama")

_caps: dict[str, list[str]] = {}
_tags = {"at": 0.0, "models": []}


def _url(path: str) -> str:
    return settings.OLLAMA_URL.rstrip("/") + path


def models() -> list[str]:
    """Installed model names (cached for 30 s); [] when the Ollama server is not running."""
    if time.time() - _tags["at"] < 30:
        return _tags["models"]
    try:
        r = httpx.get(_url("/api/tags"), timeout=3)
        r.raise_for_status()
        names = [m["name"] for m in r.json().get("models", [])]
    except Exception:  # noqa: BLE001
        names = []
    _tags.update(at=time.time(), models=names)
    return names


def capabilities(model: str) -> list[str]:
    if model not in _caps:
        try:
            r = httpx.post(_url("/api/show"), json={"model": model}, timeout=10)
            r.raise_for_status()
            _caps[model] = r.json().get("capabilities") or ["completion"]
        except Exception:  # noqa: BLE001
            return ["completion"]
    return _caps[model]


# Models known to handle tool calling well, best first; used when OLLAMA_MODEL is not set.
PREFERRED = ("qwen3", "qwen2.5", "llama3.3", "llama3.1", "mistral-small", "mistral-nemo", "granite3", "gpt-oss", "gemma3", "llama3.2")


def model() -> str | None:
    installed = [m for m in models() if "embed" not in m]
    if not installed:
        return None
    want = settings.OLLAMA_MODEL
    if want:
        return next((m for m in installed if m == want or m.split(":")[0] == want), want)
    for fam in PREFERRED:  # tool-capable families first
        for m in installed:
            if m.startswith(fam) and "tools" in capabilities(m):
                return m
    for fam in PREFERRED:
        for m in installed:
            if m.startswith(fam):
                return m
    return installed[0]


def available() -> bool:
    return model() is not None


def supports_tools(name: str) -> bool:
    return "tools" in capabilities(name)


def _options() -> dict:
    return {"num_ctx": settings.OLLAMA_NUM_CTX, "temperature": 0.3}


def _think(name: str, want: bool) -> dict:
    """The `think` flag, sent only to models that support reasoning (others reject it)."""
    return {"think": want} if "thinking" in capabilities(name) else {}


def chat_stream(messages: list[dict], tools: list[dict] | None = None, think: bool | None = None):
    """Yield Ollama /api/chat stream chunks (dicts). Raises RuntimeError with Ollama's message on failure.
    `think` overrides OLLAMA_THINK for this call (models without reasoning ignore it)."""
    name = model()
    body = {"model": name, "messages": messages, "stream": True, "options": _options(), "keep_alive": "30m",
            **_think(name, settings.OLLAMA_THINK if think is None else think)}
    if tools:
        body["tools"] = tools
    with httpx.stream("POST", _url("/api/chat"), json=body, timeout=httpx.Timeout(600, connect=5)) as r:
        if r.status_code != 200:
            r.read()
            try:
                msg = r.json().get("error")
            except ValueError:
                msg = r.text[:200]
            raise RuntimeError(msg or f"Ollama returned {r.status_code}")
        for line in r.iter_lines():
            if line.strip():
                chunk = json.loads(line)
                if chunk.get("error"):
                    raise RuntimeError(chunk["error"])
                yield chunk


def structured(system: str, user: str, schema: dict) -> dict | None:
    """JSON output constrained to `schema` (Ollama structured outputs); None on any failure."""
    try:
        name = model()
        r = httpx.post(_url("/api/chat"), timeout=httpx.Timeout(600, connect=5), json={
            "model": name, "stream": False, "format": schema, "options": {**_options(), "temperature": 0.2}, **_think(name, False),
            "keep_alive": "30m", "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        r.raise_for_status()
        data = json.loads(r.json()["message"]["content"])
    except Exception as exc:  # noqa: BLE001
        log.warning("ollama structured output failed: %s", str(exc)[:200])
        return None
    missing = [k for k in schema.get("required", []) if k not in data]
    return None if missing else data
