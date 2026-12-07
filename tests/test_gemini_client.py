"""Tests for the native Gemini client (no network)."""

from __future__ import annotations

import io
import json
from urllib.error import HTTPError

import pytest

from barrot_agent.orchestration import gemini_client


class _FakeResponse:
    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _capture(monkeypatch, payload: dict) -> dict:
    captured: dict = {}

    def fake_urlopen(request, timeout=None):
        captured["url"] = request.full_url
        captured["headers"] = {key.lower(): value for key, value in request.headers.items()}
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return _FakeResponse(payload)

    monkeypatch.setattr(gemini_client, "urlopen", fake_urlopen)
    return captured


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in (
        "GEMINI_API_KEY",
        "GEMINI_TOKEN",
        "GEMINI_MODEL",
        "GEMINI_THINKING_LEVEL",
    ):
        monkeypatch.delenv(name, raising=False)


def test_generate_uses_hydrogen_and_requested_thinking_level(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    captured = _capture(
        monkeypatch,
        {"candidates": [{"content": {"parts": [{"text": "  hello  "}]}}]},
    )

    result = gemini_client.generate(
        "Classify these headlines",
        system="system prompt",
        thinking_level="low",
        temperature=0.1,
        max_output_tokens=256,
        timeout=7,
        response_json=True,
    )

    assert result == "hello"
    assert captured["url"].endswith(
        "/models/gemini-4-hydrogen:generateContent"
    )
    assert captured["headers"]["x-goog-api-key"] == "test-key"
    assert captured["timeout"] == 7

    payload = captured["payload"]
    assert payload["systemInstruction"]["parts"][0]["text"] == "system prompt"
    assert payload["contents"] == [
        {"role": "user", "parts": [{"text": "Classify these headlines"}]}
    ]

    generation = payload["generationConfig"]
    assert generation["thinkingConfig"] == {"thinkingLevel": "low"}
    assert generation["responseMimeType"] == "application/json"
    assert generation["maxOutputTokens"] == 256


def test_chat_defaults_to_high_thinking(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    captured = _capture(
        monkeypatch,
        {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]},
    )

    assert gemini_client.chat([{"role": "user", "content": "hi"}]) == "ok"

    assert (
        captured["payload"]["generationConfig"]["thinkingConfig"]["thinkingLevel"]
        == "high"
    )


def test_chat_maps_system_and_assistant_roles(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    captured = _capture(
        monkeypatch,
        {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]},
    )

    gemini_client.chat(
        [
            {"role": "system", "content": "be terse"},
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
            {"role": "user", "content": "again"},
        ]
    )

    assert captured["payload"]["systemInstruction"]["parts"][0]["text"] == "be terse"
    assert [c["role"] for c in captured["payload"]["contents"]] == [
        "user",
        "model",
        "user",
    ]


def test_generate_requires_api_key():
    with pytest.raises(gemini_client.GeminiError, match="GEMINI_API_KEY"):
        gemini_client.generate("hello")


def test_legacy_gemini_token_is_accepted_as_api_key(monkeypatch):
    monkeypatch.setenv("GEMINI_TOKEN", "legacy-key")
    assert gemini_client.api_key() == "legacy-key"
    assert gemini_client.is_configured() is True


def test_generate_surfaces_http_error_body(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    def fake_urlopen(request, timeout=None):
        raise HTTPError(
            request.full_url,
            429,
            "Too Many Requests",
            hdrs=None,
            fp=io.BytesIO(b'{"error": "quota exceeded"}'),
        )

    monkeypatch.setattr(gemini_client, "urlopen", fake_urlopen)

    with pytest.raises(gemini_client.GeminiError, match=r"429.*quota exceeded"):
        gemini_client.generate("hello")


def test_generate_rejects_non_json_response(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    def fake_urlopen(request, timeout=None):
        class _Response:
            def read(self):
                return b"<html>upstream error</html>"

            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                return False

        return _Response()

    monkeypatch.setattr(gemini_client, "urlopen", fake_urlopen)

    with pytest.raises(gemini_client.GeminiError, match="non-JSON"):
        gemini_client.generate("hello")


def test_extract_text_reports_block_reason():
    with pytest.raises(gemini_client.GeminiError, match="blocked the prompt: SAFETY"):
        gemini_client.extract_text({"promptFeedback": {"blockReason": "SAFETY"}})


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"candidates": []},
        {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": []}}]},
    ],
)
def test_extract_text_rejects_unusable_responses(data):
    with pytest.raises(gemini_client.GeminiError):
        gemini_client.extract_text(data)


def test_parse_json_object_tolerates_markdown_fences():
    assert gemini_client.parse_json_object(
        '```json\n{"score": 0.5, "reasoning": "x"}\n```'
    ) == {"score": 0.5, "reasoning": "x"}


@pytest.mark.parametrize("text", ["", "no json here", '{"score": }'])
def test_parse_json_object_rejects_garbage(text):
    with pytest.raises(gemini_client.GeminiError):
        gemini_client.parse_json_object(text)


def test_unknown_thinking_level_is_a_configuration_error():
    with pytest.raises(gemini_client.GeminiError, match="unknown thinking level"):
        gemini_client.resolve_thinking_level("ultra")
