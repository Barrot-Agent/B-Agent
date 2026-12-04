from __future__ import annotations

import io
import json
import os
import urllib.error

import pytest

os.environ.setdefault("REPO", "Barrot-Agent/B-Agent")
os.environ.setdefault("BARROT_LLM_PROVIDER", "deepseek")

from scripts import barrot_agent as agent
from barrot_agent.orchestration.bundle_lifecycle import BundleLifecycleStore
from barrot_agent.orchestration.shared_runtime import (
    FailureCode,
    ProviderClient,
    RetryPolicy,
    normalize_provider_failure,
)


def _payload(*, json_mode: bool = False) -> dict:
    payload = {
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": "test request"}],
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    return payload


def _ok_response(content: str = "ok") -> bytes:
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode("utf-8")


def test_request_sender_injection_bypasses_provider_client(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def forbidden_client(*args, **kwargs):
        raise AssertionError("injected request_sender must bypass ProviderClient")

    monkeypatch.setattr(agent, "ProviderClient", forbidden_client)
    brain = agent.ScriptBrain(
        request_sender=lambda payload: calls.append(payload) or {
            "choices": [{"message": {"content": "injected response"}}]
        },
        enable_tools=False,
    )

    assert brain.think("test") == "injected response"
    assert len(calls) == 1


def test_primary_request_uses_provider_client_and_persists_safe_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(agent, "LLM_PROVIDER", "deepseek")
    monkeypatch.setattr(agent, "LLM_ENDPOINT", "https://api.deepseek.com/chat/completions")
    monkeypatch.setattr(agent, "LLM_KEY", "test-secret")
    calls = []

    def fake_urlopen(request, timeout=90):
        calls.append((request.full_url, request.headers, json.loads(request.data)))
        return io.BytesIO(_ok_response("provider-backed"))

    monkeypatch.setattr(agent.urllib.request, "urlopen", fake_urlopen)
    records = []
    result = agent._send_groq_request(_payload(), record_sink=records.append, sleep_fn=lambda _: None)

    assert result["choices"][0]["message"]["content"] == "provider-backed"
    assert len(calls) == 1
    assert calls[0][0] == "https://api.deepseek.com/chat/completions"
    assert records[0]["provider"] == "deepseek"
    assert records[0]["state"] == "COMPLETE"
    assert records[0]["input_fingerprint"]
    assert records[0]["output_fingerprint"]
    assert "request" not in records[0]
    assert "response" not in records[0]
    assert "test-secret" not in json.dumps(records)


def test_json_mode_rejection_is_recorded_then_retried_without_response_format(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(agent, "LLM_PROVIDER", "deepseek")
    monkeypatch.setattr(agent, "LLM_ENDPOINT", "https://api.deepseek.com/chat/completions")
    monkeypatch.setattr(agent, "LLM_KEY", "test-secret")
    calls = []

    def fake_urlopen(request, timeout=90):
        payload = json.loads(request.data)
        calls.append(payload)
        if len(calls) == 1:
            raise urllib.error.HTTPError(
                request.full_url,
                400,
                "Bad Request",
                {},
                io.BytesIO(b'{"error":{"message":"json_validate_failed"}}'),
            )
        return io.BytesIO(_ok_response('{"result":"ok"}'))

    monkeypatch.setattr(agent.urllib.request, "urlopen", fake_urlopen)
    records = []
    result = agent._send_groq_request(
        _payload(json_mode=True),
        record_sink=records.append,
        sleep_fn=lambda _: None,
    )

    assert result["choices"][0]["message"]["content"] == '{"result":"ok"}'
    assert len(calls) == 2
    assert "response_format" in calls[0]
    assert "response_format" not in calls[1]
    assert len(records) == 2
    assert records[0]["failure"]["code"] == FailureCode.PROVIDER_JSON_MODE_UNSUPPORTED.value
    assert records[1]["failure"] is None


def test_daily_quota_failure_aborts_without_retry_or_fabricated_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(agent, "LLM_PROVIDER", "deepseek")
    monkeypatch.setattr(agent, "LLM_ENDPOINT", "https://api.deepseek.com/chat/completions")
    monkeypatch.setattr(agent, "LLM_KEY", "test-secret")
    calls = []

    def fail_daily(request, timeout=90):
        calls.append(request)
        raise urllib.error.HTTPError(
            request.full_url,
            429,
            "Too Many Requests",
            {},
            io.BytesIO(b'{"error":{"message":"TPD limit 200000, used 197838, requested 3116 tokens per day"}}'),
        )

    monkeypatch.setattr(agent.urllib.request, "urlopen", fail_daily)
    records = []
    with pytest.raises(RuntimeError, match="LLM_RATE_LIMITED_DAILY"):
        agent._send_groq_request(_payload(), record_sink=records.append, sleep_fn=lambda _: pytest.fail("daily quota must not retry"))

    assert len(calls) == 1
    assert len(records) == 1
    assert records[0]["failure"]["code"] == FailureCode.PROVIDER_DAILY_QUOTA.value


def test_provider_client_retries_tpm_but_aborts_daily_quota() -> None:
    attempts = []
    delays = []

    def transient_then_success(_payload):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("LLM_RATE_LIMITED_TPM: tokens per minute")
        return {"ok": True}

    client = ProviderClient(
        name="deepseek",
        send=transient_then_success,
        retry_policy=RetryPolicy(max_attempts=2),
        sleep_fn=delays.append,
    )
    response, records, failure = client.request({"model": "deepseek-chat"})
    assert response == {"ok": True}
    assert failure is None
    assert len(records) == 2
    assert len(delays) == 1

    daily_delays = []
    daily = ProviderClient(
        name="deepseek",
        send=lambda _payload: (_ for _ in ()).throw(
            RuntimeError("LLM_DAILY_QUOTA_EXHAUSTED: tokens per day limit")
        ),
        retry_policy=RetryPolicy(max_attempts=3),
        sleep_fn=daily_delays.append,
    )
    response, records, failure = daily.request({"model": "deepseek-chat"})
    assert response is None
    assert failure is not None
    assert failure.code == FailureCode.PROVIDER_DAILY_QUOTA.value
    assert len(records) == 1
    assert daily_delays == []


def test_scriptbrain_tool_calling_loop_and_allowlist_remain_bounded() -> None:
    responses = [
        {
            "choices": [{
                "message": {
                    "content": "",
                    "tool_calls": [{
                        "id": "call-1",
                        "type": "function",
                        "function": {
                            "name": "repo_browser.search",
                            "arguments": json.dumps({"query": "needle", "path": "barrot_agent", "recursive": False, "max_results": 5}),
                        },
                    }],
                }
            }]
        },
        {"choices": [{"message": {"content": "completed", "tool_calls": []}}]},
    ]
    calls = []
    brain = agent.ScriptBrain(
        request_sender=lambda payload: calls.append(payload) or responses.pop(0),
        enable_tools=True,
        max_tool_rounds=2,
    )
    brain.tool_funcs["repo_browser.search"] = lambda _args: "bounded repository result"

    assert brain.think("search repository", use_tools=True) == "completed"
    assert len(calls) == 2
    assert set(brain.tool_funcs) == {
        "repo_browser.print_tree",
        "repo_browser.open_file",
        "repo_browser.search",
    }


def test_bundle_lifecycle_provider_journal_is_append_only_and_redacted(tmp_path) -> None:
    store = BundleLifecycleStore(tmp_path)
    event = {
        "provider": "deepseek",
        "record_id": "record-1",
        "operation": "provider_request",
        "state": "COMPLETE",
        "input_fingerprint": "input-hash",
        "output_fingerprint": "output-hash",
        "retry_attempt": 1,
        "duration_ms": 25,
        "failure": None,
    }
    path = store.record_provider_events("issue-1:branch-a", [event])
    store.record_provider_events("issue-1:branch-a", [{**event, "record_id": "record-2"}])
    loaded = store.load_provider_events("issue-1:branch-a")

    assert path.is_file()
    assert [item["record_id"] for item in loaded] == ["record-1", "record-2"]
    assert all("request" not in item and "response" not in item for item in loaded)
    assert all("recorded_at" in item for item in loaded)


def test_provider_failure_normalizer_distinguishes_daily_quota_and_json_mode() -> None:
    daily = normalize_provider_failure("HTTP 429: tokens per day limit reached")
    json_mode = normalize_provider_failure("json_validate_failed: response format unsupported")

    assert daily.code == FailureCode.PROVIDER_DAILY_QUOTA.value
    assert daily.recovery_decision == "abort"
    assert json_mode.code == FailureCode.PROVIDER_JSON_MODE_UNSUPPORTED.value
    assert json_mode.recovery_decision == "retry_without_json_mode"
