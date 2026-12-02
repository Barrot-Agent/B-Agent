"""Tests for the Telegram command bridge.

The properties that matter, in order of how bad it would be to get them wrong:

  * an unauthorized chat cannot execute anything, and gets no reply
  * a denied command never reaches the executor, and confirmation cannot
    resurrect it
  * a consequential command does not run from /run; it runs once, after a
    single-use token that expires
  * every command and result is logged, with credentials redacted
  * if the audit log cannot be written, nothing executes

No socket, no token, no network: the transport and executor are fakes.
"""

from __future__ import annotations

import json
import os

import pytest

from barrot_agent.orchestration.executor import BarrotExecutor, ExecutionResult
from barrot_agent.telegram.bot import (
    TELEGRAM_LIMIT,
    CommandLog,
    TelegramBridge,
    TelegramClient,
    TelegramCommander,
    TelegramError,
    _setting,
    main,
    mask_chat,
    redact,
)

CHAT = 42424242
OTHER_CHAT = 99999999


class FakeExecutor:
    def __init__(self, stdout: str = "ok\n", stderr: str = "", returncode: int = 0, error=None):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode
        self.error = error
        self.calls: list[str] = []

    def run(self, command: str, *, timeout: int = 60) -> ExecutionResult:
        self.calls.append(command)
        if self.error is not None:
            raise self.error
        return ExecutionResult(
            command=command,
            success=self.returncode == 0,
            stdout=self.stdout,
            stderr=self.stderr,
            returncode=self.returncode,
        )


class Clock:
    def __init__(self) -> None:
        self.value = 1000.0

    def __call__(self) -> float:
        return self.value


def update(text: str, chat: int = CHAT) -> dict:
    return {
        "update_id": 1,
        "message": {
            "message_id": 1,
            "chat": {"id": chat, "type": "private"},
            "from": {"id": chat},
            "text": text,
        },
    }


def build(tmp_path, executor=None, clock=None, **kwargs) -> TelegramCommander:
    return TelegramCommander(
        CHAT,
        executor=executor or FakeExecutor(),
        workspace=tmp_path,
        log_path=tmp_path / "log.jsonl",
        clock=clock or Clock(),
        **kwargs,
    )


def log_lines(tmp_path) -> list[dict]:
    path = tmp_path / "log.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def issue(commander: TelegramCommander, command: str) -> str:
    reply = commander.handle(update(f"/run {command}"))
    assert reply and reply.startswith("CONFIRM "), reply
    return reply.split()[1]


# --- configuration ------------------------------------------------------------


def test_setting_prefers_the_process_environment(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("TELEGRAM_AUTHORIZED_CHAT_ID=from-file\n", encoding="utf-8")
    monkeypatch.setenv("TELEGRAM_AUTHORIZED_CHAT_ID", "from-env")
    assert _setting("TELEGRAM_AUTHORIZED_CHAT_ID", env_file) == "from-env"


def test_setting_reads_the_env_file(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text('TELEGRAM_AUTHORIZED_CHAT_ID="1234567890"\n', encoding="utf-8")
    monkeypatch.delenv("TELEGRAM_AUTHORIZED_CHAT_ID", raising=False)
    assert _setting("TELEGRAM_AUTHORIZED_CHAT_ID", env_file) == "1234567890"


def test_setting_missing_file_returns_empty(tmp_path, monkeypatch):
    monkeypatch.delenv("TELEGRAM_AUTHORIZED_CHAT_ID", raising=False)
    assert _setting("TELEGRAM_AUTHORIZED_CHAT_ID", tmp_path / "missing") == ""


def test_env_file_token_never_enters_the_environment(tmp_path, monkeypatch):
    from barrot_agent.network_guard import detect_live_keys

    token = "123456789:" + "A" * 35
    env_file = tmp_path / ".env"
    env_file.write_text(f"TELEGRAM_BOT_TOKEN={token}\n", encoding="utf-8")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)

    assert _setting("TELEGRAM_BOT_TOKEN", env_file) == token
    assert "TELEGRAM_BOT_TOKEN" not in os.environ
    assert "TELEGRAM_BOT_TOKEN" not in detect_live_keys()


def test_main_exits_2_when_the_token_is_missing(tmp_path, monkeypatch, capsys):
    env_file = tmp_path / ".env"
    env_file.write_text("TELEGRAM_AUTHORIZED_CHAT_ID=1234567890\n", encoding="utf-8")
    monkeypatch.setenv("BARROT_ENV_FILE", str(env_file))
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_AUTHORIZED_CHAT_ID", raising=False)
    assert main([]) == 2
    error = capsys.readouterr().err
    assert "TELEGRAM_BOT_TOKEN" in error
    assert "TELEGRAM_AUTHORIZED_CHAT_ID" not in error
    assert "1234567890" not in error


def test_main_accepts_telegram_chat_id_for_compatibility(tmp_path, monkeypatch, capsys):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "TELEGRAM_BOT_TOKEN=123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi\n"
        "TELEGRAM_CHAT_ID=777\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("BARROT_ENV_FILE", str(env_file))
    for name in (
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_AUTHORIZED_CHAT_ID",
        "TELEGRAM_CHAT_ID",
    ):
        monkeypatch.delenv(name, raising=False)

    assert main(["--check"]) == 0
    output = capsys.readouterr().out
    assert "***777" in output
    assert "ABCDEFGHIJKLMNOPQRSTUVWXYZ" not in output


def test_main_prefers_the_dedicated_allowlist(tmp_path, monkeypatch, capsys):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "TELEGRAM_BOT_TOKEN=123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi\n"
        "TELEGRAM_AUTHORIZED_CHAT_ID=42424242\n"
        "TELEGRAM_CHAT_ID=99999999\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("BARROT_ENV_FILE", str(env_file))
    for name in (
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_AUTHORIZED_CHAT_ID",
        "TELEGRAM_CHAT_ID",
    ):
        monkeypatch.delenv(name, raising=False)

    assert main(["--check"]) == 0
    output = capsys.readouterr().out
    assert "***4242" in output
    assert "***9999" not in output


def test_main_rejects_unknown_arguments(monkeypatch, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi")
    monkeypatch.setenv("TELEGRAM_AUTHORIZED_CHAT_ID", str(CHAT))
    assert main(["--poll"]) == 2
    assert "usage" in capsys.readouterr().err


# --- identity -----------------------------------------------------------------


@pytest.mark.parametrize("chat_id", ["", "   ", None])
def test_bridge_refuses_to_start_without_an_authorized_chat(tmp_path, chat_id):
    with pytest.raises(ValueError):
        TelegramCommander(chat_id, executor=FakeExecutor(), log_path=tmp_path / "log.jsonl")


def test_default_executor_is_the_existing_controlled_executor(tmp_path):
    commander = TelegramCommander(
        CHAT, workspace=tmp_path, log_path=tmp_path / "log.jsonl"
    )
    assert isinstance(commander.executor, BarrotExecutor)
    assert commander.executor.workspace == tmp_path.resolve()


def test_unauthorized_chat_gets_no_reply_and_executes_nothing(tmp_path):
    executor = FakeExecutor()
    commander = build(tmp_path, executor)
    assert commander.handle(update("/run echo hello", chat=OTHER_CHAT)) is None
    assert executor.calls == []
    events = log_lines(tmp_path)
    assert events[-1]["event"] == "rejected"
    assert commander.counts["rejected"] == 1


def test_authorized_chat_is_matched_as_text(tmp_path):
    commander = build(tmp_path)
    assert commander.handle(update("/help", chat=str(CHAT))) is not None


def test_group_chat_is_rejected_even_with_the_authorized_id(tmp_path):
    executor = FakeExecutor()
    commander = build(tmp_path, executor)
    payload = update("/run echo hello")
    payload["message"]["chat"]["type"] = "group"
    assert commander.handle(payload) is None
    assert executor.calls == []


def test_sender_mismatch_is_rejected(tmp_path):
    executor = FakeExecutor()
    commander = build(tmp_path, executor)
    payload = update("/run echo hello")
    payload["message"]["from"]["id"] = OTHER_CHAT
    assert commander.handle(payload) is None
    assert executor.calls == []


def test_rejected_command_text_is_redacted_in_the_log(tmp_path):
    fake_token = "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi"
    commander = build(tmp_path)
    commander.handle(update(f"/run echo {fake_token}", chat=OTHER_CHAT))
    raw = (tmp_path / "log.jsonl").read_text(encoding="utf-8")
    assert fake_token not in raw
    assert "<telegram-token>" in raw


def test_non_text_message_does_not_dispatch(tmp_path):
    commander = build(tmp_path)
    payload = update("x")
    payload["message"].pop("text")
    payload["message"]["photo"] = [{"file_id": "abc"}]
    assert commander.handle(payload) == "text commands only"


# --- commands -----------------------------------------------------------------


def test_help_lists_every_command(tmp_path):
    reply = build(tmp_path).handle(update("/help"))
    for command in ("/status", "/report", "/run", "/confirm", "/cancel", "/help"):
        assert command in reply


def test_report_uses_the_injected_reporter_and_does_not_log_the_body(tmp_path):
    commander = build(tmp_path, reporter=lambda topic: f"report for {topic}")
    reply = commander.handle(update("/report prs"))
    assert reply == "report for prs"
    raw = (tmp_path / "log.jsonl").read_text(encoding="utf-8")
    events = log_lines(tmp_path)
    assert events[-1]["event"] == "report"
    assert events[-1]["ok"] is True
    assert events[-1]["topic"] == "prs"
    assert "report for prs" not in raw


def test_report_defaults_to_status_when_no_topic_is_given(tmp_path):
    seen: list[str] = []

    def reporter(topic: str) -> str:
        seen.append(topic)
        return "ok"

    assert build(tmp_path, reporter=reporter).handle(update("/report")) == "ok"
    assert seen == ["status"]


def test_report_failure_is_reported_not_raised(tmp_path):
    def boom(topic: str) -> str:
        raise RuntimeError("github down")

    reply = build(tmp_path, reporter=boom).handle(update("/report"))
    assert reply == "report failed: RuntimeError"
    assert log_lines(tmp_path)[-1]["ok"] is False


def test_status_reports_executor_and_masks_the_chat(tmp_path):
    reply = build(tmp_path).handle(update("/status"))
    assert "Barrot telegram bridge" in reply
    assert "FakeExecutor" in reply
    assert str(CHAT) not in reply
    assert mask_chat(CHAT) in reply


def test_unknown_command_is_reported(tmp_path):
    assert "unknown command" in build(tmp_path).handle(update("/nope"))


def test_group_suffix_is_stripped(tmp_path):
    reply = build(tmp_path).handle(update("/status@barrot_bot"))
    assert "Barrot telegram bridge" in reply


# --- policy -------------------------------------------------------------------


def test_benign_command_runs_through_the_executor(tmp_path):
    executor = FakeExecutor(stdout="hello\n")
    reply = build(tmp_path, executor).handle(update("/run echo hello"))
    assert executor.calls == ["echo hello"]
    assert reply.startswith("OK rc=0")
    assert "hello" in reply


def test_denied_command_never_reaches_the_executor(tmp_path):
    executor = FakeExecutor()
    reply = build(tmp_path, executor).handle(update("/run rm -rf /"))
    assert reply.startswith("DENIED")
    assert "DESTRUCTIVE_FS" in reply
    assert executor.calls == []
    assert log_lines(tmp_path)[-1]["event"] == "denied"


def test_credential_path_is_denied_even_without_a_policy_verb(tmp_path):
    executor = FakeExecutor()
    reply = build(tmp_path, executor).handle(update("/run cat .env"))
    assert "CREDENTIAL_PATH" in reply
    assert executor.calls == []


def test_env_example_is_not_a_credential_path(tmp_path):
    executor = FakeExecutor()
    reply = build(tmp_path, executor).handle(update("/run cat .env.example"))
    assert reply.startswith("OK")
    assert executor.calls == ["cat .env.example"]


def test_consequential_command_does_not_run_without_confirmation(tmp_path):
    executor = FakeExecutor()
    reply = build(tmp_path, executor).handle(update("/run delete the stale file in docs"))
    assert reply.startswith("CONFIRM ")
    assert "DELETE_SCOPE" in reply
    assert executor.calls == []


def test_install_is_consequential(tmp_path):
    executor = FakeExecutor()
    reply = build(tmp_path, executor).handle(update("/run pip install requests"))
    assert reply.startswith("CONFIRM ")
    assert executor.calls == []


# --- confirmation -------------------------------------------------------------


def test_confirm_executes_the_pending_command_once(tmp_path):
    executor = FakeExecutor()
    commander = build(tmp_path, executor)
    token = issue(commander, "delete the stale file in docs")

    reply = commander.handle(update(f"/confirm {token}"))
    assert reply.startswith("OK")
    assert executor.calls == ["delete the stale file in docs"]

    replay = commander.handle(update(f"/confirm {token}"))
    assert "no such token" in replay
    assert executor.calls == ["delete the stale file in docs"]


def test_confirm_is_case_insensitive(tmp_path):
    executor = FakeExecutor()
    commander = build(tmp_path, executor)
    token = issue(commander, "delete the stale file in docs")
    assert commander.handle(update(f"/confirm {token.lower()}")).startswith("OK")


def test_unknown_token_is_refused(tmp_path):
    commander = build(tmp_path)
    assert "no such token" in commander.handle(update("/confirm DEADBEEF"))


def test_expired_token_is_refused(tmp_path):
    clock = Clock()
    executor = FakeExecutor()
    commander = build(tmp_path, executor, clock=clock, ttl=60)
    token = issue(commander, "delete the stale file in docs")

    clock.value += 61
    reply = commander.handle(update(f"/confirm {token}"))
    assert "expired" in reply
    assert executor.calls == []


def test_cancel_drops_the_pending_command(tmp_path):
    executor = FakeExecutor()
    commander = build(tmp_path, executor)
    token = issue(commander, "delete the stale file in docs")

    assert "cancelled" in commander.handle(update(f"/cancel {token}"))
    assert "no such token" in commander.handle(update(f"/confirm {token}"))
    assert executor.calls == []


def test_pending_cap_evicts_the_oldest(tmp_path):
    commander = build(tmp_path, max_pending=2)
    first = issue(commander, "delete the stale file in docs")
    issue(commander, "remove the old directory in tmp")
    issue(commander, "drop the staging table in db")

    assert first not in commander.pending
    assert len(commander.pending) == 2


# --- execution results --------------------------------------------------------


def test_failed_command_is_reported_as_fail(tmp_path):
    executor = FakeExecutor(stdout="", stderr="boom\n", returncode=2)
    reply = build(tmp_path, executor).handle(update("/run false"))
    assert reply.startswith("FAIL rc=2")
    assert "boom" in reply


def test_executor_error_is_reported_not_raised(tmp_path):
    executor = FakeExecutor(error=RuntimeError("sandbox refused"))
    reply = build(tmp_path, executor).handle(update("/run echo hi"))
    assert reply.startswith("FAIL")
    assert "sandbox refused" in reply


def test_long_output_is_truncated(tmp_path):
    executor = FakeExecutor(stdout="x" * 10000)
    reply = build(tmp_path, executor, output_limit=500).handle(update("/run echo hi"))
    assert len(reply) <= 600
    assert "truncated" in reply


def test_audit_failure_refuses_execution(tmp_path):
    executor = FakeExecutor()
    commander = TelegramCommander(
        CHAT,
        executor=executor,
        workspace=tmp_path,
        log_path=tmp_path,  # a directory: append must fail
    )
    reply = commander.handle(update("/run echo hi"))
    assert reply.startswith("REFUSED")
    assert executor.calls == []


# --- logging and redaction ----------------------------------------------------


def test_log_records_command_and_result(tmp_path):
    commander = build(tmp_path, FakeExecutor(stdout="hello\n"))
    commander.handle(update("/run echo hello"))
    events = log_lines(tmp_path)
    started = [e for e in events if e.get("stage") == "started"]
    result = [e for e in events if e.get("stage") == "result"]
    assert started and started[-1]["command"] == "echo hello"
    assert result and result[-1]["ok"] is True
    assert "hello" in result[-1]["result"]


def test_log_never_contains_a_telegram_token(tmp_path):
    fake_token = "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi"
    commander = build(tmp_path)
    commander.handle(update(f"/run echo {fake_token}"))
    raw = (tmp_path / "log.jsonl").read_text(encoding="utf-8")
    assert fake_token not in raw
    assert "<telegram-token>" in raw


def test_reply_redacts_api_keys(tmp_path):
    key = "sk-abcdefghijklmnopqrstuvwx"
    executor = FakeExecutor(stdout=key + "\n")
    reply = build(tmp_path, executor).handle(update("/run echo key"))
    assert key not in reply
    assert "<api-key>" in reply


def test_redact_handles_assignments_and_bearer():
    assert "supersecret" not in redact("token=supersecret")
    assert "abc123" not in redact("Authorization: Bearer abc123")


def test_mask_chat_keeps_only_the_tail():
    assert mask_chat(CHAT) == "***4242"
    assert mask_chat("abc") == "***"


# --- transport ----------------------------------------------------------------


class FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code

    def json(self) -> dict:
        return self.payload


class FakeHTTP:
    def __init__(self, results=None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.results = list(results or [])

    def post(self, url: str, json: dict, timeout: float) -> FakeResponse:
        self.calls.append((url, json))
        result = self.results.pop(0) if self.results else True
        return FakeResponse({"ok": True, "result": result})


def test_client_requires_a_token():
    with pytest.raises(ValueError):
        TelegramClient("")


def test_client_sends_to_the_authorized_chat():
    http = FakeHTTP()
    client = TelegramClient("123:abc", http=http)
    client.send_message(CHAT, "hi")
    url, payload = http.calls[0]
    assert url.endswith("/sendMessage")
    assert payload["chat_id"] == CHAT
    assert payload["text"] == "hi"


def test_client_rejects_ok_false():
    class Failing(FakeHTTP):
        def post(self, url, json, timeout):
            return FakeResponse({"ok": False, "description": "Unauthorized"})

    with pytest.raises(Exception, match="Unauthorized"):
        TelegramClient("123:abc", http=Failing()).get_updates(0)


def test_client_honours_retry_after_on_rate_limit():
    class RateLimited:
        def __init__(self) -> None:
            self.calls = 0

        def post(self, url, json, timeout):
            self.calls += 1
            if self.calls == 1:
                return FakeResponse(
                    {
                        "ok": False,
                        "error_code": 429,
                        "parameters": {"retry_after": 7},
                    },
                    status_code=429,
                )
            return FakeResponse({"ok": True, "result": True})

    http = RateLimited()
    sleeps: list[float] = []
    client = TelegramClient("123:abc", http=http, sleep=sleeps.append)

    assert client.send_message(CHAT, "hi") is True
    assert http.calls == 2
    assert sleeps == [7.0]


def test_client_retries_a_transport_failure():
    class Flaky:
        def __init__(self) -> None:
            self.calls = 0

        def post(self, url, json, timeout):
            self.calls += 1
            if self.calls == 1:
                raise OSError("network down")
            return FakeResponse({"ok": True, "result": True})

    http = Flaky()
    sleeps: list[float] = []
    client = TelegramClient("123:abc", http=http, sleep=sleeps.append, max_retries=2)

    assert client.send_message(CHAT, "hi") is True
    assert http.calls == 2
    assert sleeps == [1.0]


def test_client_gives_up_after_the_retry_budget():
    class Broken:
        def post(self, url, json, timeout):
            raise OSError("still down")

    sleeps: list[float] = []
    client = TelegramClient(
        "123:abc", http=Broken(), sleep=sleeps.append, max_retries=2
    )

    with pytest.raises(TelegramError):
        client.send_message(CHAT, "hi")
    assert sleeps == [1.0, 2.0]


def test_client_retries_server_errors():
    class ServerError:
        def __init__(self) -> None:
            self.calls = 0

        def post(self, url, json, timeout):
            self.calls += 1
            if self.calls == 1:
                return FakeResponse({"ok": False}, status_code=503)
            return FakeResponse({"ok": True, "result": True})

    http = ServerError()
    client = TelegramClient("123:abc", http=http, sleep=lambda _: None)
    assert client.send_message(CHAT, "hi") is True
    assert http.calls == 2


def test_poll_once_replies_and_advances_the_offset(tmp_path):
    http = FakeHTTP(results=[[update("/status")], []])
    client = TelegramClient("123:abc", http=http)
    commander = build(tmp_path)
    bridge = TelegramBridge(client, commander, state_path=tmp_path / "state.json")

    assert bridge.poll_once() == 1
    assert bridge.offset == 2
    assert http.calls[0][1]["offset"] == 0
    assert http.calls[1][0].endswith("/sendMessage")
    assert http.calls[1][1]["chat_id"] == CHAT
    assert json.loads((tmp_path / "state.json").read_text())["offset"] == 2


def test_poll_once_does_not_reply_to_an_unauthorized_chat(tmp_path):
    http = FakeHTTP(results=[[update("/run echo hi", chat=OTHER_CHAT)]])
    commander = build(tmp_path)
    bridge = TelegramBridge(TelegramClient("123:abc", http=http), commander,
                            state_path=tmp_path / "state.json")

    assert bridge.poll_once() == 1
    assert [call[0].rsplit("/", 1)[-1] for call in http.calls] == ["getUpdates"]


def test_offset_survives_a_restart(tmp_path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"offset": 77}), encoding="utf-8")
    bridge = TelegramBridge(TelegramClient("123:abc", http=FakeHTTP()), build(tmp_path),
                            state_path=state)
    assert bridge.offset == 77


def test_duplicate_update_in_one_response_executes_once(tmp_path):
    executor = FakeExecutor()
    commander = build(tmp_path, executor)
    duplicated = update("/run echo hi")
    http = FakeHTTP(results=[[duplicated, duplicated]])
    bridge = TelegramBridge(TelegramClient("123:abc", http=http), commander,
                            state_path=tmp_path / "state.json")

    bridge.poll_once()

    assert executor.calls == ["echo hi"]
    methods = [call[0].rsplit("/", 1)[-1] for call in http.calls]
    assert methods == ["getUpdates", "sendMessage"]


def test_offset_is_claimed_before_execution(tmp_path):
    class ExplodingCommander:
        def handle(self, payload):
            raise RuntimeError("crashed mid-command")

    http = FakeHTTP(results=[[update("/run echo hi")]])
    bridge = TelegramBridge(TelegramClient("123:abc", http=http), ExplodingCommander(),
                            state_path=tmp_path / "state.json")

    bridge.poll_once()

    assert bridge.offset == 2
    assert json.loads((tmp_path / "state.json").read_text())["offset"] == 2
    assert http.calls[-1][1]["text"] == "internal error"


def test_long_replies_are_split_under_the_telegram_limit(tmp_path):
    http = FakeHTTP(results=[[update("/help")]])
    commander = build(tmp_path)
    bridge = TelegramBridge(TelegramClient("123:abc", http=http), commander,
                            state_path=tmp_path / "state.json")
    bridge.poll_once()
    sent = [call[1]["text"] for call in http.calls if call[0].endswith("/sendMessage")]
    assert sent and all(len(chunk) <= TELEGRAM_LIMIT for chunk in sent)


def test_chunks_split_at_line_boundaries():
    text = "\n".join(["x" * 100] * 60)
    chunks = TelegramBridge._chunks(text)
    assert len(chunks) > 1
    assert all(len(chunk) <= TELEGRAM_LIMIT for chunk in chunks)
    assert "".join(chunks) == text


def test_command_log_appends_jsonl(tmp_path):
    log = CommandLog(tmp_path / "nested" / "log.jsonl")
    log.append({"event": "one"})
    log.append({"event": "two"})
    lines = (tmp_path / "nested" / "log.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["event"] for line in lines] == ["one", "two"]
