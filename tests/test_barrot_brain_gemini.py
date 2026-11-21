"""Tests for the Gemini last-resort tier in BarrotBrain (no network)."""

from __future__ import annotations

import pytest

from barrot_agent import barrot_brain
from barrot_agent.orchestration import gemini_client


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in (
        "GITHUB_APP_ID",
        "GITHUB_APP_PRIVATE_KEY",
        "GITHUB_INSTALLATION_ID",
        "GROQ_API_KEY",
        "FIREWORKS_API_KEY",
        "GEMINI_API_KEY",
        "GEMINI_TOKEN",
        "GEMINI_THINKING_LEVEL",
    ):
        monkeypatch.delenv(name, raising=False)


def test_gemini_configured_detects_legacy_token(monkeypatch):
    monkeypatch.setenv("GEMINI_TOKEN", "legacy-key")

    assert barrot_brain._gemini_configured() is True


def test_brain_falls_back_to_gemini(monkeypatch):
    monkeypatch.setenv("GEMINI_TOKEN", "legacy-key")
    captured: dict = {}

    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        captured.update(kwargs)
        return "gemini answer"

    monkeypatch.setattr(gemini_client, "chat", fake_chat)

    brain = barrot_brain.BarrotBrain()
    monkeypatch.setattr(
        brain,
        "_record_reasoning",
        lambda backend, prompt, response: response,
    )

    assert brain.think("hello") == "gemini answer"
    assert captured["thinking_level"] == "high"
    assert captured["messages"][-1] == {"role": "user", "content": "hello"}

    assert brain.backend_name.startswith("Gemini ")


def test_brain_returns_failure_text_when_gemini_fails(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    def boom(*args, **kwargs):
        raise gemini_client.GeminiError("quota exhausted")

    monkeypatch.setattr(gemini_client, "chat", boom)

    brain = barrot_brain.BarrotBrain()

    assert brain.think("hello") == "[BARROT] All backends failed."
