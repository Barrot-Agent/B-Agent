"""Regression tests for dual-agent state invalidation and acceptance run dirs.

Production is not modified by this file. The tests lock in behaviour that
already exists in `DualAgentDeliberation.add_report()` at this commit:

- every derived field is reset before `_evaluate()` runs, and
- the acceptance matrix writes into a per-run directory instead of
  deleting or overwriting the previous run's `case-*.json` evidence.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from barrot_agent.collaboration.dual_agent_deliberation import (
    AgentReport,
    DeliberationRecord,
    DualAgentDeliberation,
)
from tests.test_v3_acceptance_matrix import (
    _prepare_artifact_dir,
    _should_raise_on_collision,
)


def _init_git_repo(root: Path) -> str:
    root.mkdir(parents=True, exist_ok=True)

    def run(*args: str) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()

    run("init", "-b", "main")
    run("config", "user.email", "barrot-tests@example.com")
    run("config", "user.name", "Barrot Test Fixture")
    (root / "README.md").write_text("deliberation fixture\n", encoding="utf-8")
    run("add", "README.md")
    run("commit", "-m", "initialize deliberation fixture")
    return run("rev-parse", "HEAD")


def _engine(tmp_path: Path) -> DualAgentDeliberation:
    return DualAgentDeliberation(storage_root=tmp_path / "records")


def _new_case(
    tmp_path: Path,
    case_id: str = "case",
) -> tuple[DualAgentDeliberation, str]:
    repo_root = tmp_path / "repo"
    commit = _init_git_repo(repo_root)
    engine = _engine(tmp_path)
    record = engine.create_case(
        case_id=case_id,
        repo_root=repo_root,
        ref="main",
        commit=commit,
    )
    return engine, record.case_id


def _report(
    agent: str,
    action: str,
    interpretation: str,
    evidence_refs: list[str] | None = None,
) -> AgentReport:
    return AgentReport(
        agent=agent,
        status="COMPLETE",
        proposed_action=action,
        interpretation=interpretation,
        evidence_refs=evidence_refs or [],
    )


def test_disputed_pair_becomes_agreed_clears_disputed_claims(tmp_path):
    engine, case_id = _new_case(tmp_path, "case_disputed_then_agreed")

    engine.add_report(case_id, _report("BARRETT", "keep_path", "path is portable"))
    disputed = engine.add_report(
        case_id, _report("CHATGPT", "change_path", "path is not portable")
    )
    assert disputed.status == "DISPUTED"
    assert disputed.disputed_claims == ["proposed_action", "interpretation"]

    agreed = engine.add_report(
        case_id, _report("CHATGPT", "keep_path", "path is portable")
    )
    assert agreed.status == "AGREED_AWAITING_VALIDATION"
    assert agreed.disputed_claims == []


def test_changed_report_clears_validation_evidence(tmp_path):
    engine, case_id = _new_case(tmp_path, "case_validation_evidence_reset")
    engine.add_report(case_id, _report("BARRETT", "keep", "same"))
    engine.add_report(case_id, _report("CHATGPT", "keep", "same"))

    validated = engine.record_validation(case_id, ["298 tests passed"], True)
    assert validated.status == "VALIDATED"
    assert validated.validation_evidence == ["298 tests passed"]

    changed = engine.add_report(case_id, _report("BARRETT", "change", "different"))
    assert changed.validation_evidence == []


def test_changed_report_clears_final_decision(tmp_path):
    engine, case_id = _new_case(tmp_path, "case_final_decision_reset")
    engine.add_report(case_id, _report("BARRETT", "keep", "same"))
    engine.add_report(case_id, _report("CHATGPT", "keep", "same"))

    validated = engine.record_validation(case_id, ["proof"], True)
    assert validated.final_decision == "VALIDATED_BY_DETERMINISTIC_EVIDENCE"

    changed = engine.add_report(case_id, _report("BARRETT", "change", "different"))
    assert changed.final_decision == ""


def test_reload_without_mutation_preserves_validated_state(tmp_path):
    engine, case_id = _new_case(tmp_path, "case_reload_preserves_state")
    engine.add_report(case_id, _report("BARRETT", "keep", "same"))
    engine.add_report(case_id, _report("CHATGPT", "keep", "same"))
    engine.record_validation(case_id, ["proof"], True)

    first = engine.load(case_id)
    second = engine.load(case_id)

    assert first.status == "VALIDATED"
    assert second.status == "VALIDATED"
    assert second.validation_evidence == ["proof"]
    assert second.final_decision == "VALIDATED_BY_DETERMINISTIC_EVIDENCE"


def test_export_emits_barrett_report_and_import_reads_chatgpt_report(tmp_path):
    engine, case_id = _new_case(tmp_path, "case_packet_keys")
    engine.add_report(
        case_id, _report("BARRETT", "keep", "same", ["barrett-evidence"])
    )

    packet_path = engine.export_chatgpt_packet(case_id)
    payload = json.loads(packet_path.read_text(encoding="utf-8"))

    assert "barrett_report" in payload
    assert "chatgpt_report" not in payload
    assert payload["barrett_report"]["proposed_action"] == "keep"

    import_path = tmp_path / "chatgpt_reply.json"
    import_path.write_text(
        json.dumps(
            {
                "agent": "CHATGPT",
                "case_id": case_id,
                "chatgpt_report": {
                    "status": "COMPLETE",
                    "proposed_action": "keep",
                    "interpretation": "same",
                },
            }
        ),
        encoding="utf-8",
    )

    imported = engine.import_chatgpt_packet(case_id, import_path)
    assert imported.chatgpt["proposed_action"] == "keep"
    assert imported.status == "AGREED_AWAITING_VALIDATION"


def test_can_execute_matrix(tmp_path):
    engine, case_id = _new_case(tmp_path, "case_can_execute")

    engine.add_report(case_id, _report("BARRETT", "keep", "same"))
    assert engine.can_execute(case_id) is False

    engine.add_report(case_id, _report("CHATGPT", "change", "different"))
    assert engine.can_execute(case_id) is False

    engine.add_report(case_id, _report("CHATGPT", "keep", "same"))
    assert engine.can_execute(case_id) is True

    engine.record_validation(case_id, ["proof"], True)
    assert engine.can_execute(case_id) is False


def test_validation_evidence_is_a_list_and_extend_does_not_raise(tmp_path):
    record = DeliberationRecord(case_id="direct", evidence={})

    assert isinstance(record.validation_evidence, list)
    assert record.validation_evidence == []

    record.validation_evidence.extend(["one", "two"])
    assert record.validation_evidence == ["one", "two"]


def test_evaluate_on_directly_constructed_record_does_not_raise(tmp_path):
    engine = _engine(tmp_path)
    record = DeliberationRecord(case_id="direct", evidence={})

    engine._evaluate(record)
    assert record.status == "AWAITING_EXTERNAL_AGENT_INPUT"
    assert record.disputed_claims == []

    record.barrett = {"proposed_action": "keep", "interpretation": "same"}
    record.chatgpt = {"proposed_action": "keep", "interpretation": "same"}
    engine._evaluate(record)
    assert record.status == "AGREED_AWAITING_VALIDATION"


def test_acceptance_run_a_survives_run_b(tmp_path, monkeypatch):
    root = tmp_path / "acceptance_runs"
    monkeypatch.setenv("BARROT_ACCEPTANCE_ROOT", str(root))
    monkeypatch.delenv("BARROT_ACCEPTANCE_RUN_ID_ALLOW_OVERWRITE", raising=False)

    monkeypatch.setenv("BARROT_ACCEPTANCE_RUN_ID", "A")
    dir_a = _prepare_artifact_dir()
    (dir_a / "case-001.json").write_text('{"run": "A"}', encoding="utf-8")

    monkeypatch.setenv("BARROT_ACCEPTANCE_RUN_ID", "B")
    dir_b = _prepare_artifact_dir()

    assert dir_a == root / "A"
    assert dir_b == root / "B"
    assert (dir_a / "case-001.json").read_text(encoding="utf-8") == '{"run": "A"}'


def test_should_raise_on_collision_only_for_explicit_run_id(tmp_path, monkeypatch):
    artifact_dir = tmp_path / "explicit"
    artifact_dir.mkdir()
    (artifact_dir / "case-001.json").write_text("{}", encoding="utf-8")

    monkeypatch.setenv("BARROT_ACCEPTANCE_RUN_ID", "explicit")
    monkeypatch.delenv("BARROT_ACCEPTANCE_RUN_ID_ALLOW_OVERWRITE", raising=False)
    assert _should_raise_on_collision(artifact_dir) is True

    monkeypatch.setenv("BARROT_ACCEPTANCE_RUN_ID_ALLOW_OVERWRITE", "1")
    assert _should_raise_on_collision(artifact_dir) is False
