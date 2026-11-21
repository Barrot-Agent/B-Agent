#!/usr/bin/env python3
"""
Minimal Google Gemini client for Barrot.

Two call sites share this module:

  * RSS news sentiment classification in the MRP layer
    (``thinking_level="low"`` — fast, cheap, deterministic-enough)
  * last-resort LLM inference provider
    (``thinking_level="high"`` — full reasoning)

Only the standard library is used so the file can ship standalone to the
HuggingFace Space; ``hf_space/gemini_client.py`` is a byte-identical mirror.

Environment:
  GEMINI_API_KEY              API key (GEMINI_TOKEN is accepted as a legacy alias)
  GEMINI_MODEL                model id (default: gemini-4-hydrogen)
  GEMINI_THINKING_LEVEL       default thinking level (low|medium|high)
"""

from __future__ import annotations

import json
import os
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-4-hydrogen"
DEFAULT_THINKING_LEVEL = "high"
SENTIMENT_THINKING_LEVEL = "low"

_LEVEL_RE = re.compile(r"^[a-z]+$")
_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


class GeminiError(RuntimeError):
    """Raised when Gemini is unconfigured, unreachable, or returns junk."""


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


def api_key() -> str:
    """Return the Gemini key, accepting the legacy GEMINI_TOKEN name."""
    return _env("GEMINI_API_KEY") or _env("GEMINI_TOKEN")


def is_configured() -> bool:
    return bool(api_key())


def model_name(model: str | None = None) -> str:
    return (model or _env("GEMINI_MODEL") or DEFAULT_MODEL).strip()


def resolve_thinking_level(
    thinking_level: str | None = None,
    *,
    default: str | None = None,
) -> str:
    """Normalize a thinking level; a bad value is a configuration error.

    Gemini currently documents ``low`` / ``medium`` / ``high`` (and
    ``minimal`` on some models). Unknown levels are passed through only if
    they look like a level name, so a typo surfaces as an upstream 400
    instead of being silently replaced with a default.
    """
    raw = (
        thinking_level
        or _env("GEMINI_THINKING_LEVEL")
        or default
        or DEFAULT_THINKING_LEVEL
    ).strip().lower()
    if not raw or not _LEVEL_RE.match(raw):
        raise GeminiError(f"invalid thinking level: {raw!r}")
    if raw not in {"minimal", "low", "medium", "high"}:
        raise GeminiError(
            f"unknown thinking level {raw!r}; expected minimal, low, medium or high"
        )
    return raw


def _build_contents(messages: list[dict[str, str]]) -> tuple[list[dict], str | None]:
    system_parts: list[str] = []
    contents: list[dict] = []

    for message in messages:
        if not isinstance(message, dict):
            raise GeminiError("messages must be dictionaries")
        role = str(message.get("role", "")).strip().lower()
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise GeminiError(f"message role {role!r} has no text content")
        if role == "system":
            system_parts.append(content)
        elif role == "user":
            contents.append({"role": "user", "parts": [{"text": content}]})
        elif role in {"assistant", "model"}:
            contents.append({"role": "model", "parts": [{"text": content}]})
        else:
            raise GeminiError(f"unsupported message role: {role!r}")

    if not contents:
        raise GeminiError("messages must include at least one user message")

    system = "\n\n".join(system_parts) if system_parts else None
    return contents, system


def extract_text(data: Any) -> str:
    """Pull the text out of a ``generateContent`` response, or fail loudly."""
    if not isinstance(data, dict):
        raise GeminiError("gemini returned a non-object response")

    feedback = data.get("promptFeedback") or {}
    block_reason = feedback.get("blockReason") if isinstance(feedback, dict) else None
    if block_reason:
        raise GeminiError(f"gemini blocked the prompt: {block_reason}")

    candidates = data.get("candidates") or []
    if not candidates:
        raise GeminiError("gemini returned no candidates")

    candidate = candidates[0] if isinstance(candidates[0], dict) else {}
    finish_reason = candidate.get("finishReason") or "UNKNOWN"
    content = candidate.get("content") or {}
    parts = content.get("parts") if isinstance(content, dict) else None

    text = "".join(
        part["text"]
        for part in (parts or [])
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    ).strip()

    if not text:
        raise GeminiError(
            f"gemini returned an empty completion (finishReason={finish_reason})"
        )
    return text


def parse_json_object(text: str) -> dict:
    """Parse the first JSON object in ``text``, tolerating markdown fences."""
    if not isinstance(text, str) or not text.strip():
        raise GeminiError("cannot parse JSON from an empty response")

    cleaned = _FENCE_RE.sub("", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise GeminiError("gemini response contains no JSON object")

    try:
        value = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise GeminiError(f"gemini returned invalid JSON: {exc.msg}") from exc

    if not isinstance(value, dict):
        raise GeminiError("gemini returned JSON that is not an object")
    return value


def chat(
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    thinking_level: str | None = None,
    temperature: float = 0.3,
    max_output_tokens: int = 1024,
    timeout: int = 30,
    response_json: bool = False,
) -> str:
    """Send an OpenAI-style message list to Gemini and return the text."""
    key = api_key()
    if not key:
        raise GeminiError("GEMINI_API_KEY (or GEMINI_TOKEN) is not set")

    contents, system = _build_contents(messages)
    level = resolve_thinking_level(thinking_level)

    generation: dict[str, Any] = {
        "temperature": temperature,
        "maxOutputTokens": max_output_tokens,
        "thinkingConfig": {"thinkingLevel": level},
    }
    if response_json:
        generation["responseMimeType"] = "application/json"

    payload: dict[str, Any] = {"contents": contents, "generationConfig": generation}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}

    selected_model = model_name(model)
    url = f"{GEMINI_API_BASE}/models/{selected_model}:generateContent"

    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": key,
            "User-Agent": "Barrot/1.0",
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise GeminiError(f"gemini HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise GeminiError(f"gemini request failed: {exc.reason}") from exc
    except Exception as exc:  # timeouts and transport failures
        raise GeminiError(f"gemini request failed: {exc}") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise GeminiError(f"gemini returned non-JSON: {raw[:200]!r}") from exc

    return extract_text(data)


def generate(
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,
    thinking_level: str | None = None,
    temperature: float = 0.3,
    max_output_tokens: int = 1024,
    timeout: int = 30,
    response_json: bool = False,
) -> str:
    """Convenience wrapper for a single-prompt request."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise GeminiError("prompt must be a non-empty string")

    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    return chat(
        messages,
        model=model,
        thinking_level=thinking_level,
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        timeout=timeout,
        response_json=response_json,
    )
