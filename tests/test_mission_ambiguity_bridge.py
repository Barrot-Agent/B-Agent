"""AMB-003: the five missions share one ambiguity boundary.

Each mission keeps its own execution path. The bridge only asks the shared
cognitive cycle for an assessment and withholds an irreversible action when the
disposition is not safe. These tests call the real mission callables, not mocks
of the bridge itself.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import barrot_agent.mem_palace as mem_palace
from barrot_agent.cognition import (
    MISSIONS,
    AmbiguitySignal,
    CognitiveCycle,
    MissionRun,
    assess_mission,
    get_mission,
    guarded_run,
)
from barrot_agent.cognition.ambiguity import Disposition
from barrot_agent.creative.production import ProductionDirector
from barrot_agent.inbound import gate
from barrot_agent.trading.xrp_rotation import RotationPlan, evaluate

REPO_ROOT = Path(__file__).resolve().parents[1]


def _plan() -> RotationPlan:
    return RotationPlan(
        rotation_id="AMB-003-M1",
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


def _transmute_score():
    path = REPO_ROOT / "scripts" / "transmute.py"
    spec = importlib.util.spec_from_file_location("amb003_transmute", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.score


# --------------------------------------------------------------- profiles
def test_five_missions_are_named_co_equally():
    assert tuple(MISSIONS) == ("M1", "M2", "M3", "M4", "M5")
    names = [profile.name for profile in MISSIONS.values()]
    slugs = [profile.slug for profile in MISSIONS.values()]
    assert len(set(names)) == 5
    assert len(set(slugs)) == 5
    assert all(profile.required_inputs for profile in MISSIONS.values())


def test_every_declared_execution_path_exists():
    for profile in MISSIONS.values():
        module_path, _, attribute = profile.execution_path.partition(":")
        assert (REPO_ROOT / module_path).is_file(), profile.execution_path
        assert attribute, profile.execution_path


def test_unknown_mission_is_rejected():
    try:
        get_mission("M9")
    except KeyError as exc:
        assert "unknown mission" in str(exc)
    else:  # pragma: no cover - the assertion above must fire
        raise AssertionError("unknown mission was accepted")


# --------------------------------------------------------------- assessment
def test_assess_mission_uses_shared_cycle_and_provenance():
    cycle, assessment = assess_mission("M1", "Review the latest XRP setup")
    assert assessment.provenance == "mission:M1:xrp_intelligence"
    assert assessment.missing
    assert all(item.source == "inbound_gate" for item in assessment.missing)
    assert cycle is not None
    # The capability list comes from the profile, not a second registry.
    assert "xrp_rotation" in MISSIONS["M1"].known_capabilities


def test_guarded_run_withholds_a_vague_irreversible_action():
    calls: list[str] = []
    cycle = CognitiveCycle()

    def action() -> str:
        calls.append("ran")
        return "ran"

    run = guarded_run("M1", "Review the latest XRP setup", action, cycle=cycle)
    assert run.executed is False
    assert calls == []
    assert run.assessment.disposition is Disposition.NEEDS_CLARIFICATION
    assert "withheld" in run.reason
    # Withholding still records the assessment in the shared cycle.
    assert cycle.ambiguities == [run.assessment]


def test_two_missions_compound_through_one_cycle():
    cycle = CognitiveCycle()
    _, m1 = assess_mission(
        "M1",
        "Review the latest XRP setup",
        cycle=cycle,
        assets=["risk_bound"],
    )
    _, m2 = assess_mission(
        "M2",
        "Produce the next track",
        cycle=cycle,
        assets=["delivery_spec"],
    )
    record = cycle.compound_ambiguities([("M1", m1), ("M2", m2)])

    assert record.missions == ("M1", "M2")
    assert ("M1", "risk_bound") in record.assets
    assert ("M2", "delivery_spec") in record.assets
    assert AmbiguitySignal.INSUFFICIENT_INFORMATION in record.shared_signals
    assert set(record.unresolved) == {m1.ambiguity_id, m2.ambiguity_id}
    assert record.claim_ids
    assert cycle.compounds == [record]


def test_guarded_run_opt_out_is_explicit():
    calls: list[str] = []
    run = guarded_run(
        "M1",
        "Review the latest XRP setup",
        lambda: calls.append("ran") or "ran",
        require_safe=False,
    )
    assert run.executed is True
    assert calls == ["ran"]


# --------------------------------------------------------------- real paths
def test_m1_real_evaluate_path_runs_under_the_bridge():
    run = guarded_run(
        "M1",
        "Evaluate the bounded simulated rotation plan",
        lambda: evaluate(_plan()),
        discover=False,
        reversible_step="git checkout -- barrot_agent/trading/xrp_rotation.py",
    )
    assert run.executed is True
    assert type(run.result).__name__ == "RotationVerdict"


def test_m2_real_production_path_runs_under_the_bridge(tmp_path):
    run = guarded_run(
        "M2",
        "Run the bounded production fixture in the temporary workspace",
        lambda: ProductionDirector(tmp_path).run(),
        discover=False,
        reversible_step="delete the temporary workspace",
    )
    assert run.executed is True
    record = run.result
    assert record.status == "PENDING"
    assert record.completion_gate["satisfied"] is False


def test_m3_real_memory_path_runs_under_the_bridge(tmp_path, monkeypatch):
    monkeypatch.setattr(mem_palace, "PALACE_ROOT", str(tmp_path))
    (tmp_path / "hall_facts").mkdir()

    run = guarded_run(
        "M3",
        "Store the bounded continuity fixture in the temporary palace",
        lambda: mem_palace.store_memory(
            "AMB003", "bridge", "facts", "guarded mission write"
        ),
        discover=False,
        reversible_step="delete the temporary palace",
    )
    assert run.executed is True
    assert (tmp_path / "hall_facts" / "AMB003_bridge.md").is_file()


def test_m4_real_scoring_path_runs_under_the_bridge():
    score = _transmute_score()
    run = guarded_run(
        "M4",
        "Score the bounded baseline and variant metrics",
        lambda: score(1.0, 100, 10),
        discover=False,
        reversible_step="delete the temporary variants",
    )
    assert run.executed is True
    assert isinstance(run.result, float)


def test_m5_real_transmutation_path_runs_under_the_bridge():
    run = guarded_run(
        "M5",
        "Transmute the bounded parser request",
        lambda: gate.transmute("Refactor the parser"),
        discover=False,
        reversible_step="discard the in-memory transmutation",
    )
    assert run.executed is True
    assert type(run.result).__name__ == "Transmutation"


def test_mission_run_serialises_without_the_callable_result():
    run = MissionRun(
        mission_id="M1",
        assessment=assess_mission("M1", "Review the setup")[1],
        executed=False,
        reason="withheld",
    )
    payload = run.to_dict()
    assert payload["mission_id"] == "M1"
    assert payload["executed"] is False
    assert payload["result_type"] is None
    assert payload["assessment"]["provenance"] == "mission:M1:xrp_intelligence"
