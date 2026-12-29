#!/usr/bin/env python3
"""Multi-provider deliberation using only already-configured env secrets.

Does not require new GitHub secret names. Providers with missing keys are
skipped and recorded. Never fabricates a stance when a provider fails.
Writes web/deliberation_latest.json for artifact upload.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
OUT_FILE = ROOT / "web" / "deliberation_latest.json"

# Reuse existing secret / env names only — no new names required.
PROVIDER_SPECS: dict[str, dict[str, Any]] = {
    "groq": {
        "key_env": ("GROQ_API_KEY", "BARROT_LLM_API_KEY"),
        "endpoint": "https://api.groq.com/openai/v1/chat/completions",
        "allowed_host": "api.groq.com",
        "default_model": "openai/gpt-oss-120b",
        "model_env": ("BARROT_LLM_MODEL", "BRAIN_MODEL"),
        "lens": (
            "You are the Groq stance. Be concrete, risk-aware, and operational. "
            "State assumptions explicitly. Prefer measurable next steps."
        ),
    },
    "deepseek": {
        "key_env": ("DEEPSEEK_API_KEY", "BARROT_LLM_API_KEY"),
        "endpoint": "https://api.deepseek.com/chat/completions",
        "allowed_host": "api.deepseek.com",
        "default_model": "deepseek-chat",
        "model_env": ("BARROT_LLM_MODEL",),
        "lens": (
            "You are the DeepSeek stance. Be structured, skeptical of unsupported claims, "
            "and precise about gaps. Prefer repository-grounded reasoning."
        ),
    },
}


def _first_env(names: tuple[str, ...]) -> str:
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def _classify_error(error: str) -> str:
    value = str(error).lower()
    if "429" in value or "rate limit" in value or "quota" in value:
        return "quota_exceeded"
    if "timeout" in value or "timed out" in value:
        return "timeout"
    if "401" in value or "403" in value or "unauthorized" in value or "api key" in value:
        return "authentication_or_permission"
    if "json" in value or "decode" in value or "malformed" in value:
        return "malformed_response"
    if "empty" in value:
        return "empty_response"
    return "provider_error"


def _post_chat(
    *,
    endpoint: str,
    allowed_host: str,
    key: str,
    model: str,
    system: str,
    user: str,
    max_tokens: int = 700,
    timeout: int = 90,
) -> tuple[str, str | None]:
    parsed = urlsplit(endpoint)
    if parsed.scheme != "https" or parsed.hostname != allowed_host:
        return "", "endpoint_not_allowlisted"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.2,
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "Barrot-Agent/deliberation",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return "", f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001 — surface category only
        return "", type(exc).__name__

    try:
        body = json.loads(raw)
        content = body["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            return "", "empty_response"
        return content.strip(), None
    except Exception:  # noqa: BLE001
        return "", "malformed_response"


def available_providers(requested: list[str] | None = None) -> list[str]:
    names = list(PROVIDER_SPECS)
    if requested:
        wanted = {item.strip().lower() for item in requested if item.strip()}
        names = [name for name in names if name in wanted]
    ready: list[str] = []
    for name in names:
        if _first_env(PROVIDER_SPECS[name]["key_env"]):
            ready.append(name)
    return ready


def _stance_prompt(topic: str, context: str) -> str:
    parts = [
        f"Topic:\n{topic.strip()}",
        "Produce a stance with:",
        "1) Position (2-4 sentences)",
        "2) Key risks or unknowns",
        "3) Concrete next actions (bullet list, max 5)",
        "Do not invent credentials, secret values, or live system state you cannot know.",
    ]
    if context.strip():
        parts.insert(1, f"Context:\n{context.strip()[:6000]}")
    return "\n\n".join(parts)


def run_stance(provider: str, topic: str, context: str) -> dict[str, Any]:
    spec = PROVIDER_SPECS[provider]
    key = _first_env(spec["key_env"])
    if not key:
        return {
            "provider": provider,
            "status": "skipped",
            "reason": "missing_key",
            "text": "",
        }
    model = _first_env(spec["model_env"]) or spec["default_model"]
    started = time.time()
    text, error = _post_chat(
        endpoint=spec["endpoint"],
        allowed_host=spec["allowed_host"],
        key=key,
        model=model,
        system=spec["lens"],
        user=_stance_prompt(topic, context),
    )
    duration_ms = int((time.time() - started) * 1000)
    if error:
        return {
            "provider": provider,
            "status": "failed",
            "reason": _classify_error(error),
            "model": model,
            "duration_ms": duration_ms,
            "text": "",
        }
    return {
        "provider": provider,
        "status": "ok",
        "reason": "",
        "model": model,
        "duration_ms": duration_ms,
        "text": text,
    }


def synthesize(topic: str, stances: list[dict[str, Any]], synthesizer: str) -> dict[str, Any]:
    ok = [item for item in stances if item.get("status") == "ok" and item.get("text")]
    if not ok:
        return {
            "provider": synthesizer or "",
            "status": "skipped",
            "reason": "no_successful_stances",
            "text": "",
        }
    if synthesizer not in PROVIDER_SPECS or not _first_env(PROVIDER_SPECS[synthesizer]["key_env"]):
        synthesizer = ok[0]["provider"]
    spec = PROVIDER_SPECS[synthesizer]
    key = _first_env(spec["key_env"])
    model = _first_env(spec["model_env"]) or spec["default_model"]
    stance_block = "\n\n".join(
        f"### {item['provider']}\n{item['text']}" for item in ok
    )
    user = (
        f"Topic:\n{topic.strip()}\n\n"
        f"Stances from independent providers:\n{stance_block}\n\n"
        "Write a synthesis with:\n"
        "1) Areas of agreement\n"
        "2) Material disagreements\n"
        "3) Recommended decision or next step\n"
        "4) What remains unknown\n"
        "Do not invent facts absent from the stances."
    )
    started = time.time()
    text, error = _post_chat(
        endpoint=spec["endpoint"],
        allowed_host=spec["allowed_host"],
        key=key,
        model=model,
        system="You are the deliberation synthesizer. Be neutral and explicit about uncertainty.",
        user=user,
        max_tokens=900,
    )
    duration_ms = int((time.time() - started) * 1000)
    if error:
        return {
            "provider": synthesizer,
            "status": "failed",
            "reason": _classify_error(error),
            "model": model,
            "duration_ms": duration_ms,
            "text": "",
        }
    return {
        "provider": synthesizer,
        "status": "ok",
        "reason": "",
        "model": model,
        "duration_ms": duration_ms,
        "text": text,
    }


def deliberate(topic: str, context: str = "", providers: list[str] | None = None) -> dict[str, Any]:
    topic = (topic or "").strip()
    if not topic:
        return {
            "ok": False,
            "error": "empty_topic",
            "stances": [],
            "synthesis": {},
            "providers_considered": [],
            "providers_used": [],
        }

    considered = list(PROVIDER_SPECS) if not providers else [p.strip().lower() for p in providers if p.strip()]
    ready = available_providers(considered)
    skipped = [
        {"provider": name, "status": "skipped", "reason": "missing_key", "text": ""}
        for name in considered
        if name in PROVIDER_SPECS and name not in ready
    ]

    stances: list[dict[str, Any]] = list(skipped)
    if ready:
        with ThreadPoolExecutor(max_workers=max(1, len(ready))) as pool:
            futures = {pool.submit(run_stance, name, topic, context): name for name in ready}
            for future in as_completed(futures):
                stances.append(future.result())

    order = {name: index for index, name in enumerate(PROVIDER_SPECS)}
    stances.sort(key=lambda item: order.get(item.get("provider", ""), 99))

    synthesis_provider = "groq" if "groq" in ready else (ready[0] if ready else "")
    synthesis = synthesize(topic, stances, synthesis_provider)

    return {
        "ok": any(item.get("status") == "ok" for item in stances),
        "topic": topic,
        "context_chars": len(context or ""),
        "providers_considered": considered,
        "providers_used": ready,
        "stances": stances,
        "synthesis": synthesis,
        "generated_at_unix": int(time.time()),
        "notes": [
            "Uses only existing env secret names (GROQ_API_KEY, DEEPSEEK_API_KEY, BARROT_LLM_API_KEY).",
            "Providers without keys are skipped; failures are not fabricated.",
            "Output is deliberation text, not a forecast or trading signal.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    argv = list(argv if argv is not None else sys.argv[1:])
    topic = os.environ.get("DELIBERATION_TOPIC", "").strip()
    context = os.environ.get("DELIBERATION_CONTEXT", "").strip()
    providers_raw = os.environ.get("DELIBERATION_PROVIDERS", "").strip()
    providers = [part.strip() for part in providers_raw.split(",") if part.strip()] if providers_raw else None

    if not topic and argv:
        topic = " ".join(argv).strip()

    result = deliberate(topic=topic, context=context, providers=providers)
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"wrote": str(OUT_FILE), "ok": result.get("ok"), "providers_used": result.get("providers_used")}, sort_keys=True))
    if not result.get("ok"):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
