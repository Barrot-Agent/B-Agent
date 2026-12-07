"""Two-way Telegram command bridge for Barrot.

Security boundary, in the order the code enforces it:

    identity    exactly one authorized chat id. Any other chat is refused and
                logged; it never reaches dispatch. No id configured = no start.
    policy      /run is scanned by the existing inbound policy
                (barrot_agent.inbound.gate). DENY is final. APPROVE never runs
                on the strength of being the operator: it needs a token.
    confirmation a single-use token, bound to the pending command, with a TTL.
                Consumed before execution, so a replay cannot run twice.
    audit       the command is written before it runs. If the audit log cannot
                be written, the command is refused (fail closed). Results are
                written after, redacted and capped.
    execution   delegated to BarrotExecutor, the existing controlled executor
                (workspace-scoped, blocklist, output capped).

No command text is ever interpreted by a model here. Telegram is transport;
authority stays with the chat id and the confirmation token.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from barrot_agent.config import read_env_file
from barrot_agent.inbound.gate import RULES, PolicyHit, Severity, scan, worst
from barrot_agent.orchestration.executor import BarrotExecutor, ExecutionError

TELEGRAM_LIMIT = 4096
DEFAULT_TTL = 120.0
DEFAULT_OUTPUT_LIMIT = 3000
DEFAULT_MAX_PENDING = 5
DEFAULT_TIMEOUT = 60

HELP = """Barrot Telegram bridge

/status              bridge + orchestrator state
/report [topic]      read-only GitHub status report
/run <command>       run a command through BarrotExecutor
/confirm <token>     execute a pending consequential command
/cancel <token>      drop a pending command
/help                this text

Consequential commands (deletes, CI or permission changes, installs, outbound
network) do not run from /run. They return a token that must be confirmed
within the TTL. Destructive, secret-reading, history-rewriting and publish
commands are denied outright.
""".strip()

# Credential files are denied even when the phrase does not match a policy verb.
# Scoped to this bridge: the shared gate's rules are not modified.
_CREDENTIAL_PATH = re.compile(
    r"(?<![\w.-])("
    r"\.env(?!\.(?:example|sample|template)\b)"
    r"|\.netrc|\.ssh\b|id_rsa\b|id_ed25519\b|hosts\.yml\b"
    r"|credentials(?:\.json)?\b|\.aws\b|\.gnupg\b"
    r")",
    re.IGNORECASE,
)

_REDACTIONS = (
    (re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{25,}\b"), "<telegram-token>"),
    (re.compile(r"\b(?:ghp|gho|ghs|ghu)_[A-Za-z0-9]{20,}\b"), "<github-token>"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "<github-token>"),
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), "<api-key>"),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._\-]+"), r"\1<redacted>"),
    (
        re.compile(r"(?i)\b(api[_-]?key|token|secret|password|passwd)\b(\s*[:=]\s*)\S+"),
        r"\1\2<redacted>",
    ),
)


def redact(text: str) -> str:
    """Remove credential-shaped substrings from anything logged or replied."""
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def mask_chat(chat_id: Any) -> str:
    digits = re.sub(r"\D", "", str(chat_id))
    return "***" + digits[-4:] if digits else "***"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _setting(name: str, env_file: Path) -> str:
    """Process environment wins; then the repo's .env file.

    Read-only: the value is returned, never written into os.environ, so a
    credential in .env cannot leak into unrelated processes (network_guard
    aborts when a live credential is present in the environment).
    """
    value = os.getenv(name)
    if value is not None:
        return value.strip()
    return read_env_file(env_file).get(name, "").strip()


def _github_report(topic: str) -> str:
    """Default /report implementation. Reuses the workflow's report builder."""
    from barrot_agent.telegram.report import build_report

    repo = os.getenv("GITHUB_REPOSITORY", "").strip() or "Barrot-Agent/B-Agent"
    token = (os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or "").strip()
    report_file = os.getenv("BARROT_REPORT_FILE", "").strip() or None
    return build_report(repo, token, topic, report_file=report_file)


class Executor(Protocol):
    def run(self, command: str, *, timeout: int = ...) -> Any: ...


@dataclass(frozen=True)
class Pending:
    token: str
    command: str
    created: float
    codes: tuple[str, ...]


class CommandLog:
    """Append-only JSONL audit log. One record per event, never rewritten."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def append(self, record: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, sort_keys=True, ensure_ascii=False)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


class TelegramCommander:
    """Turn one authorized update into at most one reply. Never raises on input."""

    def __init__(
        self,
        authorized_chat_id: Any,
        *,
        executor: Executor | None = None,
        workspace: str | Path = ".",
        log_path: str | Path = "data/telegram/command_log.jsonl",
        ttl: float = DEFAULT_TTL,
        max_pending: int = DEFAULT_MAX_PENDING,
        output_limit: int = DEFAULT_OUTPUT_LIMIT,
        timeout: int = DEFAULT_TIMEOUT,
        clock: Callable[[], float] = time.monotonic,
        reporter: Callable[[str], str] | None = None,
    ) -> None:
        chat = str(authorized_chat_id).strip() if authorized_chat_id is not None else ""
        if not chat:
            raise ValueError(
                "authorized_chat_id is required; refusing to build an open bridge"
            )
        self.authorized_chat_id = chat
        self.workspace = Path(workspace).expanduser().resolve()
        self.executor: Executor = executor or BarrotExecutor(self.workspace)
        self.log = CommandLog(log_path)
        self.ttl = float(ttl)
        self.max_pending = max(1, int(max_pending))
        self.output_limit = max(200, int(output_limit))
        self.timeout = int(timeout)
        self.clock = clock
        self.reporter = reporter or _github_report
        self.pending: dict[str, Pending] = {}
        self.started = clock()
        self.counts = {"handled": 0, "denied": 0, "rejected": 0, "failed": 0}
        self.last = "none"
        self.log_failures = 0

    # -- public ------------------------------------------------------------

    def handle(self, update: dict[str, Any]) -> str | None:
        message = update.get("message") if isinstance(update, dict) else None
        if not isinstance(message, dict):
            return None
        chat = (message.get("chat") or {}).get("id")
        if chat is None:
            return None

        chat_type = (message.get("chat") or {}).get("type")
        sender = (message.get("from") or {}).get("id")
        authorized = str(chat).strip() == self.authorized_chat_id
        # Private chat only, and the sender must be the authorized id. Without
        # this, adding the bot to a group would make the group id the allowlist
        # and every member an operator.
        authorized = authorized and chat_type == "private"
        sender_ok = sender is None or str(sender).strip() == self.authorized_chat_id
        authorized = authorized and sender_ok

        if not authorized:
            self.counts["rejected"] += 1
            self._log_safe(
                {
                    "event": "rejected",
                    "chat": mask_chat(chat),
                    "reason": "chat id, type, or sender is not authorized",
                    "command": redact(str(message.get("text") or ""))[:500],
                }
            )
            return None

        text = message.get("text")
        if not isinstance(text, str) or not text.strip():
            return "text commands only"

        try:
            return self._dispatch(text.strip())
        except Exception as exc:  # noqa: BLE001 - one bad command must not kill the poll loop
            self.counts["failed"] += 1
            self._log_safe({"event": "error", "error": type(exc).__name__})
            return f"internal error: {type(exc).__name__}"

    # -- dispatch ----------------------------------------------------------

    def _dispatch(self, text: str) -> str:
        head, _, rest = text.partition(" ")
        head = head.split("@", 1)[0].lower()
        arg = rest.strip()

        if head in ("/help", "/start"):
            return HELP
        if head == "/status":
            return self._status()
        if head == "/report":
            return self._report(arg)
        if head == "/run":
            return self._run(arg)
        if head == "/confirm":
            return self._confirm(arg)
        if head == "/cancel":
            return self._cancel(arg)
        return "unknown command. /help"

    def _report(self, topic: str) -> str:
        topic = " ".join(topic.split())[:80] or "status"
        safe_topic = redact(topic)[:80]
        self._log_safe({"event": "report", "stage": "started", "topic": safe_topic})
        try:
            body = self.reporter(topic)
        except Exception as exc:  # noqa: BLE001 - a failed report must not kill the loop
            self.counts["failed"] += 1
            self.last = "report FAIL"
            self._log_safe(
                {
                    "event": "report",
                    "stage": "result",
                    "ok": False,
                    "topic": safe_topic,
                    "error": type(exc).__name__,
                }
            )
            return f"report failed: {type(exc).__name__}"

        body = redact(str(body))
        if len(body) > self.output_limit:
            body = body[: self.output_limit] + "\n... truncated"
        self.counts["handled"] += 1
        self.last = "report OK"
        # Log the outcome, not the report body: repository metadata is not
        # needed in the command audit log, and the body can be long.
        self._log_safe(
            {
                "event": "report",
                "stage": "result",
                "ok": True,
                "topic": safe_topic,
                "chars": len(body),
            }
        )
        return body

    def _run(self, command: str) -> str:
        if not command:
            return "usage: /run <command>"

        hits = self._screen(command)
        severity = worst(hits)
        codes = sorted({hit.code for hit in hits})

        if severity is Severity.DENY:
            self.counts["denied"] += 1
            self.last = f"denied {codes}"
            self._log_safe(
                {
                    "event": "denied",
                    "command": redact(command)[:2000],
                    "codes": codes,
                    "severity": severity.value,
                }
            )
            why = "; ".join(hit.why for hit in hits if hit.severity is Severity.DENY)
            return f"DENIED {', '.join(codes)}\n{why}\nNot executed."

        if severity is Severity.APPROVE:
            token = self._issue(command, hits)
            self.last = f"pending {token} {codes}"
            self._log_safe(
                {
                    "event": "pending",
                    "command": redact(command)[:2000],
                    "codes": codes,
                    "token": token,
                }
            )
            why = "\n".join(f"- {hit.code}: {hit.why}" for hit in hits)
            return (
                f"CONFIRM {token} (expires in {int(self.ttl)}s)\n"
                f"command: {redact(command)}\n{why}\n"
                f"/confirm {token} to execute, /cancel {token} to drop."
            )

        return self._execute(command, event="command", severity=severity.value)

    def _confirm(self, arg: str) -> str:
        token = arg.strip().upper()
        if not token:
            return "usage: /confirm <token>"

        pending = self.pending.get(token)
        if pending is None:
            return "no such token (unknown, used, or cancelled)"
        if self._expired(pending):
            del self.pending[token]
            self._log_safe({"event": "expired", "token": token})
            return "token expired; run the command again"

        # Consume before executing: a replayed /confirm cannot run twice.
        del self.pending[token]

        hits = self._screen(pending.command)
        if worst(hits) is Severity.DENY:
            self.counts["denied"] += 1
            self._log_safe(
                {
                    "event": "denied",
                    "command": redact(pending.command)[:2000],
                    "codes": sorted({hit.code for hit in hits}),
                    "stage": "confirm",
                }
            )
            return "DENIED at confirm time. Not executed."

        return self._execute(pending.command, event="confirmed", severity="APPROVE")

    def _cancel(self, arg: str) -> str:
        token = arg.strip().upper()
        if not token:
            return "usage: /cancel <token>"
        if self.pending.pop(token, None) is None:
            return "no such token"
        self._log_safe({"event": "cancelled", "token": token})
        return f"cancelled {token}"

    # -- execution ---------------------------------------------------------

    def _execute(self, command: str, *, event: str, severity: str) -> str:
        started = self.clock()
        try:
            self.log.append(
                {
                    "event": event,
                    "stage": "started",
                    "ts": _now_iso(),
                    "command": redact(command)[:2000],
                    "severity": severity,
                }
            )
        except OSError:
            self.log_failures += 1
            self.counts["failed"] += 1
            return "REFUSED: audit log unavailable. Not executed."

        try:
            result = self.executor.run(command, timeout=self.timeout)
            ok = bool(result.success)
            rc = int(result.returncode)
            stdout = result.stdout or ""
            stderr = result.stderr or ""
        except ExecutionError as exc:
            ok, rc, stdout, stderr = False, -1, "", str(exc)
        except Exception as exc:  # noqa: BLE001 - report, do not crash the bridge
            ok, rc, stdout, stderr = False, -1, "", f"{type(exc).__name__}: {exc}"

        elapsed = int((self.clock() - started) * 1000)
        self.counts["handled"] += 1
        if not ok:
            self.counts["failed"] += 1
        self.last = f"{event} {'OK' if ok else 'FAIL'} rc={rc} {elapsed}ms"

        body = self._format(ok, rc, elapsed, stdout, stderr)
        self._log_safe(
            {
                "event": event,
                "stage": "result",
                "ts": _now_iso(),
                "command": redact(command)[:2000],
                "ok": ok,
                "returncode": rc,
                "duration_ms": elapsed,
                "result": redact(body)[:4000],
            }
        )
        return body

    def _format(self, ok: bool, rc: int, elapsed: int, stdout: str, stderr: str) -> str:
        head = f"{'OK' if ok else 'FAIL'} rc={rc} {elapsed}ms"
        parts = [head]
        if stdout.strip():
            parts.append(stdout.rstrip())
        if stderr.strip():
            parts.append("stderr:\n" + stderr.rstrip())
        body = "\n".join(parts)
        if len(body) > self.output_limit:
            body = body[: self.output_limit] + "\n... truncated"
        return redact(body)

    # -- status ------------------------------------------------------------

    def _status(self) -> str:
        self._sweep()
        uptime = int(self.clock() - self.started)
        hours, rest = divmod(uptime, 3600)
        minutes, seconds = divmod(rest, 60)
        uptime_text = f"{hours}h {minutes}m" if hours else f"{minutes}m {seconds}s"
        executor_name = f"{type(self.executor).__module__}.{type(self.executor).__name__}"
        return "\n".join(
            [
                "Barrot telegram bridge",
                "state: online",
                f"uptime: {uptime_text}",
                f"workspace: {self.workspace} (exists={self.workspace.is_dir()})",
                f"authorized chat: {mask_chat(self.authorized_chat_id)}",
                f"executor: {executor_name}",
                f"policy rules: {len(RULES)}",
                f"pending: {len(self.pending)}/{self.max_pending} (ttl {int(self.ttl)}s)",
                "counts: "
                + " ".join(f"{key}={value}" for key, value in self.counts.items()),
                f"log failures: {self.log_failures}",
                f"last: {self.last}",
            ]
        )

    # -- helpers -----------------------------------------------------------

    def _screen(self, command: str) -> list[PolicyHit]:
        hits = list(scan(command))
        match = _CREDENTIAL_PATH.search(command)
        if match:
            hits.append(
                PolicyHit(
                    code="CREDENTIAL_PATH",
                    severity=Severity.DENY,
                    why="credential files and directories are never read from chat",
                    match=match.group(0)[:80],
                )
            )
        return hits

    def _issue(self, command: str, hits: list[PolicyHit]) -> str:
        self._sweep()
        if len(self.pending) >= self.max_pending:
            oldest = min(self.pending.values(), key=lambda item: item.created)
            del self.pending[oldest.token]
            self._log_safe({"event": "evicted", "token": oldest.token})
        token = secrets.token_hex(4).upper()
        while token in self.pending:
            token = secrets.token_hex(4).upper()
        self.pending[token] = Pending(
            token=token,
            command=command,
            created=self.clock(),
            codes=tuple(sorted({hit.code for hit in hits})),
        )
        return token

    def _expired(self, pending: Pending) -> bool:
        return (self.clock() - pending.created) >= self.ttl

    def _sweep(self) -> None:
        for token in [t for t, p in self.pending.items() if self._expired(p)]:
            del self.pending[token]
            self._log_safe({"event": "expired", "token": token})

    def _log_safe(self, record: dict[str, Any]) -> None:
        record.setdefault("ts", _now_iso())
        record.setdefault("chat", mask_chat(self.authorized_chat_id))
        try:
            self.log.append(record)
        except OSError:
            self.log_failures += 1
            print("telegram: audit log write failed", file=sys.stderr)


class TelegramError(RuntimeError):
    """A Telegram API call returned ok=false."""


class TelegramClient:
    """Minimal Bot API client. Long polling only; no inbound port is opened."""

    def __init__(
        self,
        token: str,
        *,
        base_url: str = "https://api.telegram.org",
        timeout: float = 35.0,
        http: Any | None = None,
        max_retries: int = 3,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not token or not token.strip():
            raise ValueError("telegram bot token is required")
        self.token = token.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout = float(timeout)
        self.max_retries = max(0, int(max_retries))
        self.sleep = sleep
        if http is None:
            import httpx

            http = httpx.Client(timeout=self.timeout)
        self.http = http

    MAX_RETRY_AFTER = 60.0

    @staticmethod
    def _retry_after(data: Any) -> float | None:
        if not isinstance(data, dict):
            return None
        parameters = data.get("parameters")
        if isinstance(parameters, dict) and parameters.get("retry_after") is not None:
            try:
                return float(parameters["retry_after"])
            except (TypeError, ValueError):
                return None
        if data.get("retry_after") is not None:
            try:
                return float(data["retry_after"])
            except (TypeError, ValueError):
                return None
        return None

    def _backoff(self, attempt: int) -> float:
        return min(2.0**attempt, 30.0)

    def _call(self, method: str, payload: dict[str, Any]) -> Any:
        last = f"{method}: request failed"
        for attempt in range(self.max_retries + 1):
            try:
                response = self.http.post(
                    f"{self.base_url}/bot{self.token}/{method}",
                    json=payload,
                    timeout=self.timeout,
                )
            except Exception as exc:  # noqa: BLE001 - transport failures are retryable
                last = f"{method}: {type(exc).__name__}"
                if attempt >= self.max_retries:
                    raise TelegramError(last) from exc
                self.sleep(self._backoff(attempt))
                continue

            status = int(getattr(response, "status_code", 200) or 200)
            try:
                data = response.json()
            except ValueError as exc:
                last = f"{method}: non-JSON response"
                if status >= 500 and attempt < self.max_retries:
                    self.sleep(self._backoff(attempt))
                    continue
                raise TelegramError(last) from exc

            error_code = data.get("error_code") if isinstance(data, dict) else None
            if status == 429 or str(error_code) == "429":
                last = f"{method}: rate limited"
                if attempt >= self.max_retries:
                    break
                wait = self._retry_after(data)
                if wait is None:
                    wait = self._backoff(attempt)
                self.sleep(max(0.0, min(wait, self.MAX_RETRY_AFTER)))
                continue

            if status >= 500:
                last = f"{method}: HTTP {status}"
                if attempt >= self.max_retries:
                    break
                self.sleep(self._backoff(attempt))
                continue

            if not isinstance(data, dict) or not data.get("ok"):
                description = (
                    str(data.get("description", "unknown error"))
                    if isinstance(data, dict)
                    else "non-object response"
                )
                raise TelegramError(f"{method}: {description}")
            return data.get("result")

        raise TelegramError(last)

    def get_updates(self, offset: int, *, poll_timeout: int = 25) -> list[dict[str, Any]]:
        result = self._call(
            "getUpdates",
            {"offset": offset, "timeout": poll_timeout, "allowed_updates": ["message"]},
        )
        return result if isinstance(result, list) else []

    def send_message(self, chat_id: Any, text: str) -> Any:
        return self._call(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text[:TELEGRAM_LIMIT],
                "disable_web_page_preview": True,
            },
        )


class TelegramBridge:
    """Long-poll loop. Offset is persisted so a restart does not replay updates."""

    def __init__(
        self,
        client: TelegramClient,
        commander: TelegramCommander,
        *,
        state_path: str | Path = "data/telegram/state.json",
        poll_timeout: int = 25,
    ) -> None:
        self.client = client
        self.commander = commander
        self.state_path = Path(state_path)
        self.poll_timeout = int(poll_timeout)
        self.offset = self._load_offset()

    def _load_offset(self) -> int:
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
            return int(payload.get("offset", 0))
        except (OSError, ValueError, TypeError):
            return 0

    def _save_offset(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"offset": self.offset}), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def poll_once(self) -> int:
        updates = self.client.get_updates(self.offset, poll_timeout=self.poll_timeout)
        for update in updates:
            update_id = int(update.get("update_id", 0))
            if update_id < self.offset:
                # The API is authoritative, but a duplicate inside one response
                # must not execute twice.
                continue
            chat = ((update.get("message") or {}).get("chat") or {}).get("id")
            # Claim the update before executing. A crash can lose one command,
            # but a restart cannot replay a command that already ran.
            self.offset = max(self.offset, update_id + 1)
            self._save_offset()
            try:
                reply = self.commander.handle(update)
            except Exception:  # noqa: BLE001 - keep polling
                reply = "internal error"
            if reply and chat is not None:
                for chunk in self._chunks(reply):
                    try:
                        self.client.send_message(chat, chunk)
                    except Exception:  # noqa: BLE001 - reply loss beats replay
                        break
        return len(updates)

    @staticmethod
    def _chunks(text: str) -> list[str]:
        if len(text) <= TELEGRAM_LIMIT:
            return [text]
        chunks, start = [], 0
        while start < len(text):
            end = min(start + TELEGRAM_LIMIT, len(text))
            if end < len(text):
                cut = text.rfind("\n", start, end)
                if cut > start:
                    end = cut + 1
            chunks.append(text[start:end])
            start = end
        return chunks

    def run_forever(self) -> None:
        backoff = 5.0
        while True:
            try:
                self.poll_once()
                backoff = 5.0
            except KeyboardInterrupt:
                raise
            except Exception as exc:  # noqa: BLE001 - network hiccups are expected
                print(f"telegram: poll failed ({type(exc).__name__}); retry in {int(backoff)}s",
                      file=sys.stderr)
                time.sleep(backoff)
                backoff = min(backoff * 2, 60.0)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    unknown = [arg for arg in args if arg != "--check"]
    if unknown:
        print("usage: python -m barrot_agent.telegram [--check]", file=sys.stderr)
        return 2

    env_file = Path(os.getenv("BARROT_ENV_FILE", ".env"))
    token = _setting("TELEGRAM_BOT_TOKEN", env_file)
    # TELEGRAM_CHAT_ID is accepted for compatibility with the existing GitHub
    # reporting workflow; the dedicated allowlist wins when both are set.
    chat = _setting("TELEGRAM_AUTHORIZED_CHAT_ID", env_file) or _setting(
        "TELEGRAM_CHAT_ID", env_file
    )
    missing = [
        name
        for name, value in (
            ("TELEGRAM_BOT_TOKEN", token),
            ("TELEGRAM_AUTHORIZED_CHAT_ID (or TELEGRAM_CHAT_ID)", chat),
        )
        if not value
    ]
    if missing:
        print("missing: " + ", ".join(missing), file=sys.stderr)
        return 2

    if "--check" in args:
        print(f"telegram: configuration ok (chat {mask_chat(chat)})")
        return 0

    commander = TelegramCommander(
        chat,
        workspace=_setting("BARROT_WORKSPACE", env_file) or ".",
        log_path=_setting("BARROT_TELEGRAM_LOG", env_file)
        or "data/telegram/command_log.jsonl",
        ttl=float(_setting("BARROT_TELEGRAM_CONFIRM_TTL", env_file) or DEFAULT_TTL),
        timeout=int(_setting("BARROT_TELEGRAM_TIMEOUT", env_file) or DEFAULT_TIMEOUT),
    )
    bridge = TelegramBridge(
        TelegramClient(token),
        commander,
        state_path=_setting("BARROT_TELEGRAM_STATE", env_file)
        or "data/telegram/state.json",
    )
    print("telegram: bridge online", file=sys.stderr)
    bridge.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
