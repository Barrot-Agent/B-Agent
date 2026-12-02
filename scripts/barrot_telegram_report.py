"""Send the Barrot GitHub report to the configured Telegram chat.

The report builder lives in barrot_agent.telegram.report so the bridge's
/report command and this workflow entrypoint share one implementation.

Refuses to send without an explicit TELEGRAM_CHAT_ID. Never infers a recipient
from getUpdates during a send.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from barrot_agent.telegram import report as _report  # noqa: E402


def build_report(repo: str, gh_token: str, command: str) -> str:
    """Compatibility wrapper: tests and callers patch this name."""
    return _report.build_report(repo, gh_token, command)


def send_telegram(text: str, token: str, chat_id: str) -> None:
    """Compatibility wrapper: tests and callers patch this name."""
    _report.send_telegram(text, token, chat_id)


def resolve_chat_id(token: str) -> int:
    return _report.resolve_chat_id(token)


def main() -> int:
    parser = argparse.ArgumentParser(description="Barrot Telegram Reporter & Chat ID Resolver")
    parser.add_argument(
        "--get-chat-id",
        action="store_true",
        help="Fetch and print the latest Telegram chat.id using TELEGRAM_BOT_TOKEN",
    )
    args = parser.parse_args()

    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN") or os.environ.get("TOKEN", "")
    if not tg_token:
        print("Error: set TELEGRAM_BOT_TOKEN (or TOKEN) in your environment.", file=sys.stderr)
        return 1

    if args.get_chat_id:
        chat_id = resolve_chat_id(tg_token)
        print(chat_id)
        return 0

    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not chat_id:
        print(
            "Error: set TELEGRAM_CHAT_ID explicitly; refusing to infer a Telegram recipient.",
            file=sys.stderr,
        )
        return 1

    repo = os.environ.get("GITHUB_REPOSITORY", "Barrot-Agent/B-Agent")
    gh_token = os.environ.get("GITHUB_TOKEN", "")
    command = os.environ.get("BARROT_COMMAND", "manual")
    send_telegram(build_report(repo, gh_token, command), tg_token, chat_id)
    print("Reply sent to Telegram.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
