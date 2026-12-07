#!/usr/bin/env python3
"""
RSS news sentiment for the Barrot MRP sentiment channel.

Pipeline:
  RSS feed -> headlines -> Gemini (gemini-4-hydrogen, thinking_level=low)
           -> score in [-1, +1] -> ternary {-1, 0, +1}

Fallbacks are explicit:
  * Gemini failure or missing GEMINI_API_KEY -> Groq (legacy classifier)
  * both unavailable/failing -> SentimentResult.signal is None

``signal=None`` means the sentiment channel is UNAVAILABLE. Callers must
drop the channel from the MRP resolver instead of passing 0, because a
fabricated neutral vote silently dilutes the order-book and price inputs.

No Streamlit imports: this module runs in the Space and in plain tests.
``hf_space/sentiment.py`` is a byte-identical mirror.
"""

from __future__ import annotations

import html
import math
import os
import re
from dataclasses import dataclass
from typing import Optional

import requests

try:  # repo layout
    from barrot_agent.orchestration import gemini_client
    from barrot_agent.orchestration.gemini_client import GeminiError
except ImportError:  # standalone Space layout (gemini_client.py sits next to this file)
    import gemini_client  # type: ignore[no-redef]
    from gemini_client import GeminiError  # type: ignore[no-redef]

ANCHOR = 0.707106781186548
SIGNAL_THRESHOLD = 0.2

RSS_FEEDS = ("https://cryptonews.com/news/xrp-news/feed/",)
DEFAULT_LIMIT = 5
DEFAULT_TIMEOUT = 6
GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "openai/gpt-oss-120b"

SYSTEM_PROMPT = (
    "You are a financial sentiment classifier for the XRP market. "
    "You only score the headlines you are given. Output JSON only."
)

PROMPT_TEMPLATE = (
    "Classify these XRP news headlines.\n"
    'Return ONLY JSON: {{"score": <number from -1.0 to 1.0>, '
    '"reasoning": "<one sentence>"}}\n'
    "-1.0 = strongly bearish for XRP, 0.0 = neutral or unclear, "
    "+1.0 = strongly bullish.\n"
    "Headlines:\n{headlines}"
)


@dataclass(frozen=True)
class SentimentResult:
    """Outcome of one sentiment classification attempt."""

    signal: Optional[int]  # ternary {-1, 0, +1}; None = unavailable
    score: float  # raw model score in [-1, +1]
    confidence: float  # score x ANCHOR, same scale used by the MRP display
    reasoning: str
    provider: str  # "gemini" | "groq" | "unavailable"
    thinking_level: str = ""
    error: str = ""

    @property
    def available(self) -> bool:
        return self.signal is not None


def signal_from_score(score: float) -> tuple[int, float]:
    """Map a [-1, +1] score to the ternary channel and its confidence."""
    confidence = round(float(score) * ANCHOR, 4)
    if confidence > SIGNAL_THRESHOLD:
        return 1, confidence
    if confidence < -SIGNAL_THRESHOLD:
        return -1, confidence
    return 0, confidence


def _coerce_score(payload: dict) -> float:
    if "score" not in payload:
        raise ValueError("sentiment JSON has no 'score' field")

    raw = payload["score"]
    if isinstance(raw, bool):
        raise ValueError("sentiment score must be a number, not a boolean")

    try:
        score = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"sentiment score is not numeric: {raw!r}") from exc

    if not math.isfinite(score):
        raise ValueError(f"sentiment score is not finite: {raw!r}")

    return max(-1.0, min(1.0, score))


def _reasoning(payload: dict) -> str:
    value = payload.get("reasoning", "")
    return str(value).strip()[:280]


def _build_prompt(headlines: list[str]) -> str:
    return PROMPT_TEMPLATE.format(
        headlines="\n".join(f"- {headline}" for headline in headlines)
    )


def fetch_headlines(
    url: str = RSS_FEEDS[0],
    *,
    timeout: int = DEFAULT_TIMEOUT,
    limit: int = DEFAULT_LIMIT,
) -> list[str]:
    """Fetch and clean headlines from an RSS feed."""
    response = requests.get(
        url,
        timeout=timeout,
        headers={"User-Agent": "BarrotOmega/1.0"},
    )
    response.raise_for_status()
    return parse_headlines(response.text, limit=limit)


def parse_headlines(xml_text: str, *, limit: int = DEFAULT_LIMIT) -> list[str]:
    """Extract ``<title>`` values from RSS, including CDATA feeds."""
    if not isinstance(xml_text, str) or not xml_text.strip():
        return []

    titles = re.findall(r"<title>\s*<!\[CDATA\[(.*?)\]\]>\s*</title>", xml_text, re.S)
    if not titles:
        titles = re.findall(r"<title>(.*?)</title>", xml_text, re.S)
        # The first plain <title> is the channel title, not a headline.
        if len(titles) > 1:
            titles = titles[1:]

    cleaned: list[str] = []
    for title in titles:
        text = html.unescape(re.sub(r"<[^>]+>", " ", title))
        text = re.sub(r"\s+", " ", text).strip()
        if text and text not in cleaned:
            cleaned.append(text)

    return cleaned[: max(1, limit)]


def _classify_with_groq(prompt: str, *, timeout: int = 12) -> str:
    """Legacy Groq classifier, kept as a fallback for Gemini."""
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set")

    response = requests.post(
        GROQ_ENDPOINT,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
        json={
            "model": os.getenv("GROQ_MODEL", "").strip() or GROQ_MODEL,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.1,
            "max_tokens": 256,
        },
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    content = data["choices"][0]["message"]["content"]
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Groq returned an empty sentiment completion")
    return content


def _result_from_response(
    raw: str,
    *,
    provider: str,
    thinking_level: str = "",
) -> SentimentResult:
    payload = gemini_client.parse_json_object(raw)
    score = _coerce_score(payload)
    signal, confidence = signal_from_score(score)
    return SentimentResult(
        signal=signal,
        score=round(score, 4),
        confidence=confidence,
        reasoning=_reasoning(payload),
        provider=provider,
        thinking_level=thinking_level,
    )


def classify_headlines(headlines: list[str]) -> SentimentResult:
    """Classify headlines with Gemini, falling back to Groq.

    Returns ``signal=None`` when no provider produced a usable score; the
    reason is recorded in ``error`` instead of pretending to be neutral.
    """
    if not headlines:
        return SentimentResult(
            signal=None,
            score=0.0,
            confidence=0.0,
            reasoning="",
            provider="unavailable",
            error="no headlines",
        )

    prompt = _build_prompt(headlines)
    errors: list[str] = []

    if gemini_client.is_configured():
        level = (
            os.getenv("GEMINI_SENTIMENT_THINKING_LEVEL", "").strip()
            or gemini_client.SENTIMENT_THINKING_LEVEL
        )
        try:
            raw = gemini_client.generate(
                prompt,
                system=SYSTEM_PROMPT,
                thinking_level=level,
                temperature=0.1,
                max_output_tokens=256,
                timeout=12,
                response_json=True,
            )
            return _result_from_response(
                raw, provider="gemini", thinking_level=level
            )
        except (GeminiError, ValueError, KeyError, TypeError) as exc:
            errors.append(f"gemini: {exc}")
    else:
        errors.append("gemini: GEMINI_API_KEY (or GEMINI_TOKEN) is not set")

    if os.getenv("GROQ_API_KEY", "").strip():
        try:
            raw = _classify_with_groq(prompt)
            return _result_from_response(raw, provider="groq")
        except Exception as exc:  # requests errors, malformed JSON, bad score
            errors.append(f"groq: {exc}")

    return SentimentResult(
        signal=None,
        score=0.0,
        confidence=0.0,
        reasoning="",
        provider="unavailable",
        error="; ".join(errors) or "no sentiment provider configured",
    )


def classify_xrp_sentiment(
    *,
    feeds: tuple[str, ...] = RSS_FEEDS,
    timeout: int = DEFAULT_TIMEOUT,
) -> SentimentResult:
    """Fetch the first usable feed and classify its headlines."""
    errors: list[str] = []

    for url in feeds:
        try:
            headlines = fetch_headlines(url, timeout=timeout)
        except Exception as exc:
            errors.append(f"{url}: {exc}")
            continue

        if not headlines:
            errors.append(f"{url}: no headlines")
            continue

        return classify_headlines(headlines)

    return SentimentResult(
        signal=None,
        score=0.0,
        confidence=0.0,
        reasoning="",
        provider="unavailable",
        error="; ".join(errors) or "no headlines",
    )
