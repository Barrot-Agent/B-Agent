from __future__ import annotations

import sys
from pathlib import Path

import pytest

from barrot_agent.telegram import report as report_module
from scripts import barrot_telegram_report


def fake_github(commits, prs, issues):
    payloads = {
        "/repos/o/r/commits?per_page=1": commits,
        "/repos/o/r/pulls?state=open&per_page=10": prs,
        "/repos/o/r/issues?state=open&per_page=20": issues,
    }

    def get(path: str, token: str):
        return payloads[path]

    return get


def test_build_report_formats_head_prs_and_issues():
    text = report_module.build_report(
        "o/r",
        "secret-token",
        "status",
        get=fake_github(
            [{"sha": "abcdef123456", "commit": {"message": "head line\nbody"}}],
            [{"number": 7, "title": "A change"}],
            [
                {"number": 9, "title": "An issue"},
                {"number": 8, "title": "A pull request", "pull_request": {}},
            ],
        ),
    )

    assert text.splitlines()[0] == "Barrot Report (o/r) [status]"
    assert "HEAD: abcdef1 - head line" in text
    assert "Open PRs: 1 | Open Issues: 1" in text
    assert "PR #7: A change" in text
    assert "secret-token" not in text


def test_build_report_includes_a_bounded_artifact_snippet(tmp_path):
    artifact = tmp_path / "report.md"
    artifact.write_text("x" * 900, encoding="utf-8")

    text = report_module.build_report(
        "o/r",
        "",
        "review",
        get=fake_github([], [], []),
        report_file=artifact,
    )

    assert "Open-Code / Artifact Summary:" in text
    assert text.count("x") == 500


def test_build_report_sanitizes_the_topic():
    text = report_module.build_report(
        "o/r",
        "",
        "line one\nline two",
        get=fake_github([], [], []),
    )
    assert text.splitlines()[0] == "Barrot Report (o/r) [line one line two]"


def test_report_refuses_to_infer_telegram_recipient(monkeypatch, capsys) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    monkeypatch.setattr(sys, "argv", ["barrot_telegram_report.py"])
    monkeypatch.setattr(
        barrot_telegram_report,
        "build_report",
        lambda *args, **kwargs: pytest.fail(
            "report must not be built without an explicit recipient"
        ),
    )
    monkeypatch.setattr(
        barrot_telegram_report,
        "send_telegram",
        lambda *args, **kwargs: pytest.fail(
            "no Telegram message may be sent without an explicit recipient"
        ),
    )

    assert barrot_telegram_report.main() == 1
    assert "TELEGRAM_CHAT_ID" in capsys.readouterr().err


def test_report_requires_a_token(monkeypatch, capsys) -> None:
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TOKEN", raising=False)
    monkeypatch.setattr(sys, "argv", ["barrot_telegram_report.py"])
    assert barrot_telegram_report.main() == 1
    assert "TELEGRAM_BOT_TOKEN" in capsys.readouterr().err


def test_telegram_workflow_is_manual_and_requires_confirmation() -> None:
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github"
        / "workflows"
        / "barrot-telegram-report.yml"
    )
    text = workflow.read_text(encoding="utf-8")
    assert "schedule:" not in text
    assert "confirm_send:" in text
    assert "if: ${{ inputs.confirm_send == true }}" in text
    assert "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1" in text
    assert "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0" in text
