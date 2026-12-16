"""Tests for the RSS sentiment classifier and its fallbacks (no network)."""

from __future__ import annotations

import math

import pytest

from barrot_agent.analysis import news_sentiment as ns
from barrot_agent.orchestration import gemini_client


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in (
        "GEMINI_API_KEY",
        "GEMINI_TOKEN",
        "GEMINI_SENTIMENT_THINKING_LEVEL",
        "GROQ_API_KEY",
        "GROQ_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)


def test_signal_from_score_uses_anchor_threshold():
    assert ns.signal_from_score(0.0) == (0, 0.0)
    # 0.28 * 0.7071 = 0.1980 -> inside the +/-0.2 neutral band
    assert ns.signal_from_score(0.28) == (0, 0.198)
    # 0.29 * 0.7071 = 0.2051 -> BUY
    assert ns.signal_from_score(0.29) == (1, 0.2051)
    assert ns.signal_from_score(-0.29) == (-1, -0.2051)


def test_parse_headlines_handles_cdata_dedupe_and_limit():
    xml = """<?xml version="1.0"?>
    <rss><channel>
      <title>XRP news feed</title>
      <item><title><![CDATA[XRP ETF inflows hit record]]></title></item>
      <item><title><![CDATA[XRP &amp; ETF inflows hit record]]></title></item>
      <item><title>Plain headline</title></item>
      <item><title><![CDATA[Plain headline]]></title></item>
      <item><title><![CDATA[Fourth]]></title></item>
    </channel></rss>"""

    headlines = ns.parse_headlines(xml, limit=3)

    assert headlines == [
        "XRP ETF inflows hit record",
        "XRP & ETF inflows hit record",
        "Plain headline",
    ]


def test_parse_headlines_drops_plain_channel_title():
    xml = "<rss><channel><title>Feed title</title><item><title>Real story</title></item></channel></rss>"
    assert ns.parse_headlines(xml) == ["Real story"]


def test_fetch_headlines_parses_rss(monkeypatch):
    class _Response:
        text = "<rss><channel><title>Feed</title><item><title><![CDATA[Story]]></title></item></channel></rss>"

        def raise_for_status(self):
            return None

    monkeypatch.setattr(ns.requests, "get", lambda *args, **kwargs: _Response())

    assert ns.fetch_headlines("https://example.test/feed") == ["Story"]


def test_classify_headlines_uses_gemini_low_thinking(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    captured: dict = {}

    def fake_generate(prompt, **kwargs):
        captured["prompt"] = prompt
        captured.update(kwargs)
        return '{"score": 0.6285, "reasoning": "ETF inflows are accelerating."}'

    monkeypatch.setattr(gemini_client, "is_configured", lambda: True)
    monkeypatch.setattr(gemini_client, "generate", fake_generate)

    result = ns.classify_headlines(["XRP ETF inflows hit a record"])

    assert result.provider == "gemini"
    assert result.thinking_level == "low"
    assert result.signal == 1
    assert result.score == 0.6285
    assert result.confidence == 0.4444
    assert result.reasoning == "ETF inflows are accelerating."
    assert result.error == ""

    assert captured["thinking_level"] == "low"
    assert captured["response_json"] is True
    assert captured["temperature"] == 0.1
    assert "XRP ETF inflows hit a record" in captured["prompt"]


def test_sentiment_thinking_level_is_configurable(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_SENTIMENT_THINKING_LEVEL", "medium")
    captured: dict = {}

    def fake_generate(prompt, **kwargs):
        captured.update(kwargs)
        return '{"score": 0.0, "reasoning": "quiet"}'

    monkeypatch.setattr(gemini_client, "is_configured", lambda: True)
    monkeypatch.setattr(gemini_client, "generate", fake_generate)

    ns.classify_headlines(["Quiet day"])

    assert captured["thinking_level"] == "medium"


def test_malformed_gemini_json_falls_back_to_groq(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")

    monkeypatch.setattr(gemini_client, "is_configured", lambda: True)
    monkeypatch.setattr(gemini_client, "generate", lambda *a, **k: "definitely not json")
    monkeypatch.setattr(
        ns,
        "_classify_with_groq",
        lambda prompt: '{"score": -0.9, "reasoning": "outflows"}',
    )

    result = ns.classify_headlines(["Exchange outflows spike"])

    assert result.provider == "groq"
    assert result.signal == -1
    assert result.reasoning == "outflows"


def test_groq_used_when_gemini_is_not_configured(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(gemini_client, "is_configured", lambda: False)
    monkeypatch.setattr(
        ns,
        "_classify_with_groq",
        lambda prompt: '{"score": 0.4, "reasoning": "steady"}',
    )

    result = ns.classify_headlines(["XRP holds support"])

    assert result.provider == "groq"
    assert result.signal == 1


def test_both_providers_failing_returns_unavailable_not_neutral(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(gemini_client, "is_configured", lambda: True)

    def boom(*args, **kwargs):
        raise gemini_client.GeminiError("quota exhausted")

    monkeypatch.setattr(gemini_client, "generate", boom)

    result = ns.classify_headlines(["Headline"])

    assert result.signal is None
    assert result.available is False
    assert result.provider == "unavailable"
    assert "gemini: quota exhausted" in result.error
    assert "is not set" not in result.error


def test_no_classifier_configured_is_explicit(monkeypatch):
    monkeypatch.setattr(gemini_client, "is_configured", lambda: False)

    result = ns.classify_headlines(["Headline"])

    assert result.signal is None
    assert result.provider == "unavailable"
    assert "GEMINI_API_KEY" in result.error
    assert "GEMINI_TOKEN" in result.error


def test_empty_headlines_is_unavailable():
    result = ns.classify_headlines([])

    assert result.signal is None
    assert result.error == "no headlines"


def test_classify_xrp_sentiment_fetches_and_classifies(monkeypatch):
    monkeypatch.setattr(ns, "fetch_headlines", lambda url, timeout=6: ["Headline"])
    monkeypatch.setattr(
        ns,
        "classify_headlines",
        lambda headlines: ns.SentimentResult(
            signal=0,
            score=0.1,
            confidence=0.0707,
            reasoning="mixed",
            provider="gemini",
            thinking_level="low",
        ),
    )

    result = ns.classify_xrp_sentiment()

    assert result.signal == 0
    assert result.provider == "gemini"


def test_classify_xrp_sentiment_surfaces_feed_errors(monkeypatch):
    def boom(url, timeout=6):
        raise RuntimeError("feed down")

    monkeypatch.setattr(ns, "fetch_headlines", boom)

    result = ns.classify_xrp_sentiment(feeds=("https://example.test/feed",))

    assert result.signal is None
    assert "feed down" in result.error


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"score": "bullish"},
        {"score": True},
        {"score": float("nan")},
        {"score": math.inf},
    ],
)
def test_coerce_score_rejects_unusable_values(payload):
    with pytest.raises(ValueError):
        ns._coerce_score(payload)


def test_coerce_score_clamps_out_of_range_values():
    assert ns._coerce_score({"score": 1.7}) == 1.0
    assert ns._coerce_score({"score": -1.7}) == -1.0
