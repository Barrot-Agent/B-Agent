"""AMB-003: end-to-end mission runtime over the shared ambiguity layer.

These tests call the real mission code paths through `run_mission`, not mocks of
the bridge. Every fixture is bounded: a temporary workspace, a temporary
palace, a temporary target file, and in-memory XRP/transmutation inputs. No
network, no order, no publish, no change to the audio worktree.
"""
from __future__ import annotations

from pathlib import Path

from barrot_agent.cognition import (
    MISSIONS,
    CognitiveCycle,
    Disposition,
    assess_mission,
    compound_runs,
    resolve_execution,
    run_mission,
)
from barrot_agent.trading.xrp_rotation import RotationPlan

REPO = Path(__file__).resolve().parents[1]


def _plan() -> RotationPlan:
    return RotationPlan(
        rotation_id="AMB-003-RUNTIME-M1",
        timestamp_utc="2026-12-04T00:00:00Z",
        asset="BTC",
        xrp_per_asset=0.00002,
        expected_move_pct=3.0,
        stop_pct=5.0,
        trend="UP",
        ratio_signal="FAVOURS",
        volume_signal="CONFIRMS",
        news="CLEAR",
        xrp_dominance=55.0,
        bars_held=0,
        provenance="SIMULATED_SCENARIO",
    )


def _m4_fixture(tmp_path: Path) -> tuple[Path, list[Path]]:
    target = tmp_path / "target.py"
    target.write_text("def add(a, b):\n    return a + b\n")
    test = tmp_path / "test_target.py"
    test.write_text("from target import add\n\ndef test_add():\n    assert add(1, 2) == 3\n")
    return target, [test]


def test_every_declared_execution_path_resolves():
    for profile in MISSIONS.values():
        assert callable(resolve_execution(profile)), profile.execution_path


def test_vague_instruction_is_withheld_before_any_mission_action():
    run = run_mission("M1", "Review the latest XRP setup and tell me whether to rotate.")
    assert run.executed is False
    assert run.assessment.disposition is Disposition.NEEDS_CLARIFICATION
    assert [item.item for item in run.assessment.missing] == [
        "input_data",
        "proof_or_test",
        "failure_path",
        "cost_or_risk",
        "rollback",
        "verification",
    ]
    assert all(item.source == "inbound_gate" for item in run.assessment.missing)
    assert "withheld" in run.reason


def test_specific_instruction_closes_the_discovered_gaps():
    instruction = (
        "Evaluate data/plan.json with pytest tests/test_xrp_rotation.py, abort on "
        "failure, cost limit 5 USD, revert with git checkout -- ., then verify "
        "the verdict prints approved."
    )
    cycle, assessment = assess_mission("M1", instruction)
    assert assessment.missing == ()
    assert assessment.provenance == "mission:M1:xrp_intelligence"
    assert cycle.state.claims


def test_m1_real_evaluate_path_runs_end_to_end():
    run = run_mission(
        "M1",
        "Evaluate the bounded simulated rotation plan.",
        inputs={"plan": _plan(), "stack_xrp": 1000.0},
        reversible_step="read-only evaluation; place no order",
    )
    assert run.executed is True
    assert type(run.result).__name__ == "RotationVerdict"
    assert run.assets == ("rotation_verdict", "risk_breakdown")
    assert run.outcome_claim_id
    assert run.execution_path.endswith("xrp_rotation.py:evaluate")
    assert run.assessment.provenance == "mission:M1:xrp_intelligence"
    claim = run.assessment.claim_ids
    assert claim


def test_m2_real_production_path_runs_end_to_end(tmp_path):
    run = run_mission(
        "M2",
        "Run the bounded production fixture in the temporary workspace.",
        inputs={"workspace": tmp_path},
        reversible_step="delete the temporary workspace",
    )
    assert run.executed is True
    record = run.result
    assert record.status == "PENDING"
    assert record.completion_gate["satisfied"] is False
    assert run.assets == ("production_checkpoints", "completion_gate")
    assert (tmp_path / ".git" / "barrot_creative").is_dir()


def test_m3_real_memory_path_runs_end_to_end(tmp_path):
    run = run_mission(
        "M3",
        "Store the bounded continuity fixture in the temporary palace.",
        inputs={
            "wing": "AMB003",
            "room": "runtime",
            "hall": "facts",
            "content": "bounded continuity write",
            "root": tmp_path,
        },
        reversible_step="delete the temporary palace",
    )
    assert run.executed is True
    assert Path(run.result).is_file()
    assert run.assets == ("memory_anchor", "provenance_path")
    assert (tmp_path / "hall_facts" / "AMB003_runtime.md").is_file()


def test_m4_is_blocked_pending_paired_snapshot_rsi_evidence(tmp_path):
    target, tests = _m4_fixture(tmp_path)
    run = run_mission(
        "M4",
        "Evaluate the bounded transmute fixture.",
        inputs={"target": target, "tests": tests, "cwd": tmp_path},
        reversible_step="delete the temporary fixture",
    )
    assert run.executed is False
    # The build-off utility is restored, but a build-off is not self-improvement.
    assert "not self-improvement" in run.reason
    assert "paired-snapshot" in run.reason
    assert run.result is None
    assert run.assets == ()
    assert run.execution_path.endswith("transmute.py:transmute")


def test_m5_real_transmutation_path_runs_end_to_end():
    run = run_mission(
        "M5",
        "Transmute the bounded parser request.",
        inputs={"text": "Refactor the parser"},
        reversible_step="discard the in-memory transmutation",
    )
    assert run.executed is True
    assert type(run.result).__name__ == "Transmutation"
    assert run.assets == ("contract_gaps", "acceptance_evidence")
    assert run.execution_path.endswith("gate.py:transmute")


def test_missing_adapter_input_is_reported_not_executed():
    run = run_mission(
        "M2",
        "Run the bounded production fixture.",
        inputs={},
        reversible_step="delete the temporary workspace",
    )
    assert run.executed is False
    assert "input incomplete" in run.reason
    assert run.outcome_claim_id is None


def test_all_five_missions_run_and_compound_real_assets(tmp_path):
    target, tests = _m4_fixture(tmp_path)
    runs = [
        run_mission(
            "M1",
            "Evaluate the bounded simulated rotation plan.",
            inputs={"plan": _plan()},
            reversible_step="read-only evaluation; place no order",
        ),
        run_mission(
            "M2",
            "Run the bounded production fixture.",
            inputs={"workspace": tmp_path / "creative"},
            reversible_step="delete the temporary workspace",
        ),
        run_mission(
            "M3",
            "Store the bounded continuity fixture.",
            inputs={
                "wing": "AMB003",
                "room": "compound",
                "hall": "facts",
                "content": "bounded compound write",
                "root": tmp_path / "palace",
            },
            reversible_step="delete the temporary palace",
        ),
        run_mission(
            "M4",
            "Evaluate the bounded transmute fixture.",
            inputs={"target": target, "tests": tests, "cwd": tmp_path},
            reversible_step="delete the temporary fixture",
        ),
        run_mission(
            "M5",
            "Transmute the bounded parser request.",
            inputs={"text": "Refactor the parser"},
            reversible_step="discard the in-memory transmutation",
        ),
    ]
    assert [run.mission_id for run in runs] == ["M1", "M2", "M3", "M4", "M5"]
    assert [run.executed for run in runs] == [True, True, True, False, True]
    assert "not self-improvement" in runs[3].reason
    assert all(run.outcome_claim_id for run in runs if run.executed)

    record = compound_runs(CognitiveCycle(), runs)
    assert record.missions == ("M1", "M2", "M3", "M4", "M5")
    assert len(record.assets) == 8
    assert {asset for _, asset in record.assets} == {
        "rotation_verdict",
        "risk_breakdown",
        "production_checkpoints",
        "completion_gate",
        "memory_anchor",
        "provenance_path",
        "contract_gaps",
        "acceptance_evidence",
    }
    assert record.blocking_missions == ()


def test_mission_profiles_still_point_at_real_files():
    for profile in MISSIONS.values():
        module_path, _, attribute = profile.execution_path.partition(":")
        assert (REPO / module_path).is_file(), profile.execution_path
        assert attribute
