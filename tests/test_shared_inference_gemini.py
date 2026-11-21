"""Tests for provider ordering and Gemini fallback in shared_inference."""

from __future__ import annotations

import json

import pytest

from barrot_agent.orchestration import gemini_client, shared_inference


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in (
        "GROQ_API_KEY",
        "GROQ_MODEL",
        "FIREWORKS_API_KEY",
        "FIREWORKS_MODEL",
        "FIREWORKS_BASE_URL",
        "GEMINI_API_KEY",
        "GEMINI_TOKEN",
        "GEMINI_MODEL",
        "GEMINI_THINKING_LEVEL",
    ):
        monkeypatch.delenv(name, raising=False)


def test_provider_order_is_groq_fireworks_gemini(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    monkeypatch.setenv("FIREWORKS_API_KEY", "fw-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")

    providers = shared_inference.get_providers()

    assert [provider["name"] for provider in providers] == [
        "groq",
        "fireworks",
        "gemini",
    ]
    assert providers[0] == shared_inference.get_provider()
    assert providers[-1]["default_model"] == "gemini-4-hydrogen"


def test_gemini_model_override(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-hydrogen-preview")

    assert shared_inference.get_provider()["default_model"] == "gemini-4-hydrogen-preview"


def test_gemini_is_used_when_it_is_the_only_provider(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")

    provider = shared_inference.get_provider()

    assert provider["name"] == "gemini"
    assert provider["default_model"] == "gemini-4-hydrogen"


def test_legacy_gemini_token_is_a_provider(monkeypatch):
    monkeypatch.setenv("GEMINI_TOKEN", "legacy-key")

    provider = shared_inference.get_provider()

    assert provider["name"] == "gemini"
    assert provider["api_key"] == "legacy-key"


def test_no_provider_error_mentions_gemini():
    with pytest.raises(shared_inference.InferenceError, match="GEMINI_API_KEY"):
        shared_inference.get_provider()


def test_chat_preserves_groq_request_shape(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    captured: dict = {}

    class _Response:
        def read(self):
            return json.dumps(
                {"choices": [{"message": {"content": " groq answer "}}]}
            ).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

    def fake_urlopen(request, timeout=None):
        captured["url"] = request.full_url
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return _Response()

    monkeypatch.setattr(shared_inference.urllib.request, "urlopen", fake_urlopen)

    result = shared_inference.chat(
        [{"role": "user", "content": "hi"}],
        max_tokens=32,
        temperature=0.1,
        timeout=5,
    )

    assert result == "groq answer"
    assert captured["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert captured["payload"]["model"] == "openai/gpt-oss-120b"
    assert captured["payload"]["max_tokens"] == 32
    assert captured["payload"]["temperature"] == 0.1


def test_chat_falls_back_from_groq_to_gemini(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "bad-groq-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setenv("GEMINI_THINKING_LEVEL", "high")

    def failing_openai(*args, **kwargs):
        raise shared_inference.InferenceError("groq HTTP 401: bad key")

    captured: dict = {}

    def fake_gemini_chat(messages, **kwargs):
        captured["messages"] = messages
        captured.update(kwargs)
        return "gemini answer"

    monkeypatch.setattr(shared_inference, "_openai_chat", failing_openai)
    monkeypatch.setattr(gemini_client, "chat", fake_gemini_chat)

    result = shared_inference.chat(
        [{"role": "user", "content": "hi"}], max_tokens=99, temperature=0.2
    )

    assert result == "gemini answer"
    assert captured["messages"] == [{"role": "user", "content": "hi"}]
    assert captured["thinking_level"] == "high"
    assert captured["max_output_tokens"] == 99
    assert captured["temperature"] == 0.2


def test_chat_raises_when_every_provider_fails(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")

    def failing_openai(*args, **kwargs):
        raise shared_inference.InferenceError("groq boom")

    def failing_gemini(*args, **kwargs):
        raise gemini_client.GeminiError("gemini boom")

    monkeypatch.setattr(shared_inference, "_openai_chat", failing_openai)
    monkeypatch.setattr(gemini_client, "chat", failing_gemini)

    with pytest.raises(
        shared_inference.InferenceError,
        match="All inference providers failed.*groq boom.*gemini: gemini boom",
    ):
        shared_inference.chat([{"role": "user", "content": "hi"}])


def test_ask_wraps_chat(monkeypatch):
    captured: dict = {}

    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        captured.update(kwargs)
        return "answer"

    monkeypatch.setattr(shared_inference, "chat", fake_chat)

    assert shared_inference.ask("question", system="be terse") == "answer"
    assert captured["messages"] == [
        {"role": "system", "content": "be terse"},
        {"role": "user", "content": "question"},
    ]
