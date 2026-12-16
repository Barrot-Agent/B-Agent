"""GitHub reporting shared by the Telegram bridge and its CLI.

One implementation, two callers:

    /report in barrot_agent.telegram.bot
    scripts/barrot_telegram_report.py (the workflow entrypoint)

The report is read-only GitHub metadata. It never includes the token, and a
failure is raised rather than replaced with fabricated content.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

GITHUB_API = "https://api.github.com"
TELEGRAM_API = "https://api.telegram.org"
HTTP_TIMEOUT = 15
MAX_TEXT = 4000


class ReportError(RuntimeError):
    """A report could not be fetched or delivered."""


def gh_get(
    path: str,
    token: str,
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,
    timeout: float = HTTP_TIMEOUT,
) -> Any:
    """GET a GitHub API path. The token goes in the header, never the URL."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Barrot-Omega-Telegram-Reporter",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"{GITHUB_API}{path}", headers=headers)
    with opener(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def build_report(
    repo: str,
    gh_token: str,
    command: str,
    *,
    get: Callable[[str, str], Any] = gh_get,
    report_file: str | Path | None = None,
) -> str:
    """Build the report text. Raises if GitHub cannot be read."""
    commits = get(f"/repos/{repo}/commits?per_page=1", gh_token)
    prs = get(f"/repos/{repo}/pulls?state=open&per_page=10", gh_token)
    issues = get(f"/repos/{repo}/issues?state=open&per_page=20", gh_token)
    open_issues = [item for item in issues if "pull_request" not in item]

    topic = " ".join(str(command or "status").split())[:80]
    lines = [f"Barrot Report ({repo}) [{topic}]"]

    if commits:
        sha = str(commits[0]["sha"])[:7]
        message = commits[0]["commit"]["message"].splitlines()[0][:80]
        lines.append(f"HEAD: {sha} - {message}")
    lines.append(f"Open PRs: {len(prs)} | Open Issues: {len(open_issues)}")

    for pr in prs[:3]:
        lines.append(f"  PR #{pr['number']}: {str(pr['title'])[:60]}")

    path = Path(report_file) if report_file else None
    if path is None:
        configured = os.environ.get("BARROT_REPORT_FILE", "")
        path = Path(configured) if configured else None
    if path is not None and path.is_file():
        snippet = path.read_text(encoding="utf-8").strip()[:500]
        if snippet:
            lines.append("Open-Code / Artifact Summary:")
            lines.append(snippet)

    return "\n".join(lines)


def tg_api(
    method: str,
    token: str,
    params: dict[str, Any] | None = None,
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,
    timeout: float = HTTP_TIMEOUT,
) -> Any:
    """Call the Telegram Bot API. The token stays in the path, never the body."""
    url = f"{TELEGRAM_API}/bot{token}/{method}"
    if params:
        data = urllib.parse.urlencode(params).encode("utf-8")
        request = urllib.request.Request(url, data=data, method="POST")
    else:
        request = urllib.request.Request(url, method="GET")

    with opener(request, timeout=timeout) as response:
        body = json.loads(response.read().decode("utf-8"))
    if not body.get("ok"):
        # Never include the request URL: it contains the token.
        raise ReportError(f"Telegram API error on {method}")
    return body.get("result")


def send_telegram(text: str, token: str, chat_id: str) -> None:
    tg_api(
        "sendMessage",
        token,
        {
            "chat_id": chat_id,
            "text": text[:MAX_TEXT],
            "disable_web_page_preview": "true",
        },
    )


def resolve_chat_id(token: str) -> int:
    """Read the latest chat id from getUpdates for first-time setup.

    This is a setup helper only. The bridge itself refuses to start without an
    explicitly configured id and never learns its allowlist from inbound data.
    """
    updates = tg_api("getUpdates", token) or []
    for item in reversed(updates):
        message = item.get("message") or item.get("edited_message") or {}
        chat = message.get("chat") or {}
        if "id" in chat:
            return int(chat["id"])
    raise ReportError(
        "No chat.id found in getUpdates. Send a fresh message (like /start) "
        "to the bot, then run --get-chat-id again."
    )
