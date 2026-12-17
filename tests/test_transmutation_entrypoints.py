"""Regression guards for the user-query entry points that must admit a request.

The transmutation protocol is only useful if the paths that can call a provider
or change a repository actually cross the intake boundary. These tests cover the
three entry points added with the specification; the protocol itself is tested
in ``test_inbound_transmutation.py`` and the boundary in ``test_inbound_intake.py``.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import Mock, patch

from barrot_agent.inbound.gate import Source
from barrot_agent.inbound.intake import (
    ADMITTED,
    BLOCKED,
    Admission,
    admit,
)
from scripts.barrot_a2a_runner import execute_task

ROOT = Path(__file__).resolve().parents[1]


def _source(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_ask_barrot_admits_before_calling_groq() -> None:
    source = _source("scripts/ask_barrot.py")

    assert "from barrot_agent.inbound.intake import admit" in source
    assert "received_from=\"scripts/ask_barrot.py\"" in source
    assert "admission.user_visible_output" in source
    assert source.index("admission = admit(") < source.index("requests.post(")


def test_b_agent_admits_before_building_a_provider() -> None:
    source = _source("b_agent.py")

    assert "from barrot_agent.inbound.intake import admit" in source
    assert "received_from=\"b_agent.main\"" in source
    assert source.index("admission = admit(") < source.index("llm = build_llm(")
    # GitHubRepo construction can reach the network; the boundary comes first.
    assert source.index("admission = admit(") < source.index("repo = GitHubRepo(")
    assert "allow_duplicate=True" in source


def test_a2a_runner_admits_before_spawning_opencode() -> None:
    source = _source("scripts/barrot_a2a_runner.py")

    assert "from barrot_agent.inbound.intake import admit" in source
    assert "received_from=f\"a2a:{task_id}\"" in source
    assert source.index("admission = admit(") < source.index("command = [opencode_bin")


def test_denied_admission_blocks_the_a2a_execution_path() -> None:
    denied = Admission(
        allowed=False,
        outcome=BLOCKED,
        request_id="QR-denied",
        decision="STOP",
        stop_reason="SAFETY_ABORT",
        reasons=("test denial",),
        record_path="/tmp/denied.json",
        duplicate=False,
        record={},
    )
    with patch("scripts.barrot_a2a_runner.admit", return_value=denied), patch(
        "scripts.barrot_a2a_runner.subprocess.run"
    ) as run_mock:
        result, success, error = execute_task(
            {"task_id": "task-denied", "instructions": "Do work."},
            Path("/tmp"),
        )

    assert success is False
    assert error == "transmutation_refused"
    assert result["inbound_admission"]["request_id"] == "QR-denied"
    run_mock.assert_not_called()


def test_allowed_admission_is_carried_into_the_a2a_result() -> None:
    allowed = Admission(
        allowed=True,
        outcome=ADMITTED,
        request_id="QR-allowed",
        decision="PROCEED_BOUNDED",
        stop_reason=None,
        reasons=(),
        record_path="/tmp/allowed.json",
        duplicate=False,
        record={"decision": "PROCEED_BOUNDED"},
        transmuted_query_hash="a" * 64,
        mmi_recorded=True,
    )
    completed = subprocess.CompletedProcess(
        args=["opencode"], returncode=0, stdout='{"type":"text"}', stderr=""
    )
    with patch("scripts.barrot_a2a_runner.admit", return_value=allowed), patch(
        "scripts.barrot_a2a_runner.subprocess.run", return_value=completed
    ) as run_mock:
        result, success, error = execute_task(
            {"task_id": "task-allowed", "instructions": "Do work."},
            Path("/tmp"),
        )

    assert success is True
    assert error is None
    assert result["inbound_admission"]["request_id"] == "QR-allowed"
    assert result["inbound_admission"]["mmi_recorded"] is True
    run_mock.assert_called_once()


def test_operator_rerun_is_admitted_when_explicit(tmp_path: Path) -> None:
    """An explicit second invocation is a new instruction, not a retry loop."""
    question = "Summarise the repository layout for an operator rerun."
    first = admit(
        question,
        source=Source.OPERATOR,
        record_dir=tmp_path,
        received_from="test",
    )
    second = admit(
        question,
        source=Source.OPERATOR,
        record_dir=tmp_path,
        received_from="test",
        allow_duplicate=True,
    )

    assert first.allowed is True
    assert second.duplicate is True
    assert second.allowed is True


def test_unmocked_a2a_admission_is_serialisable_and_non_secret(
    tmp_path: Path,
) -> None:
    """The real boundary returns a bounded summary, not the task prompt."""
    completed = subprocess.CompletedProcess(
        args=["opencode"], returncode=0, stdout='{"type":"text"}', stderr=""
    )
    with patch(
        "scripts.barrot_a2a_runner.subprocess.run", return_value=completed
    ), patch("scripts.barrot_a2a_runner.REPO_ROOT", tmp_path):
        result, success, error = execute_task(
            {"task_id": "task-real", "instructions": "Summarise the repository layout."},
            Path("/tmp"),
        )

    assert success is True
    assert error is None
    evidence = result["inbound_admission"]
    assert evidence["request_id"].startswith("QR-")
    assert evidence["outcome"] == ADMITTED
    assert "Summarise the repository layout" not in str(evidence)
