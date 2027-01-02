"""Gate C, Experiment 2 (recovery/continuity), and Experiment 3 (baseline vs dual-trajectory) tests."""

from __future__ import annotations

from pathlib import Path
import time
import pytest

from barrot_agent.collaboration.dual_trajectory_verifier import (
    DualTrajectoryVerifier,
    TrajectoryCandidate,
)
from barrot_agent.ingestion.mmi_ledger import CHECKPOINT_SECRET_ENV, MMILedger
from barrot_agent.orchestration.parallel_research import (
    ParallelResearchRunner,
    QuorumPolicy,
    ResearchShard,
)


def _runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[ParallelResearchRunner, MMILedger]:
    monkeypatch.setenv(CHECKPOINT_SECRET_ENV, "test-secret-for-v41-gate-c")
    mmi = MMILedger(tmp_path / "mmi" / "execution_ledger.jsonl")
    return ParallelResearchRunner(tmp_path, mmi_ledger=mmi), mmi


def test_experiment_2_interrupted_run_resumes_without_duplicating_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, mmi = _runner(tmp_path, monkeypatch)
    calls: list[str] = []

    def executor(shard: ResearchShard) -> dict:
        calls.append(shard.shard_id)
        return {"topic": f"t-{shard.shard_id}", "conclusion": shard.payload["val"]}

    shards = [ResearchShard(f"s{i}", {"val": i}, estimated_cost_units=2) for i in range(1, 5)]
    quorum = QuorumPolicy(policy_id="all-4", min_completed=4, allow_partial=False)

    # First pass stops cleanly after 2 shards
    part1 = runner.run("exp2-run", shards, executor, quorum=quorum, budget_units=20, interrupt_after=2)
    assert part1.status == "INTERRUPTED"
    assert part1.publication_status == "provisional"
    assert part1.completed_count == 2
    assert part1.pending_count == 2
    assert part1.executed_this_call == 2
    assert part1.mmi_records_written == 2
    assert calls == ["s1", "s2"]
    assert mmi.verify_detailed(full=False)["ok"] is True

    # Resume from a fresh runner instance simulating process restart
    runner2 = ParallelResearchRunner(tmp_path, mmi_ledger=mmi)
    part2 = runner2.run("exp2-run", shards, executor, quorum=quorum, budget_units=20)
    assert part2.status == "COMPLETE"
    assert part2.publication_status == "publishable"
    assert part2.completed_count == 4
    assert part2.reused_from_checkpoint == 2
    assert part2.executed_this_call == 2
    assert part2.mmi_records_written == 2
    assert calls == ["s1", "s2", "s3", "s4"]  # completed shards NOT re-executed
    assert mmi.verify_detailed(full=True)["ok"] is True
    assert len(mmi._records()) == 4

    # Re-running after completion is completely idempotent
    part3 = runner2.run("exp2-run", shards, executor, quorum=quorum, budget_units=20)
    assert part3.executed_this_call == 0
    assert part3.reused_from_checkpoint == 4
    assert part3.mmi_records_written == 0
    assert len(mmi._records()) == 4


def test_quorum_partial_failed_contradicted_and_duplicates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, _ = _runner(tmp_path, monkeypatch)

    # Contradiction stays visible and blocks publishable status
    shards_conflict = [
        ResearchShard("a", {"topic": "rh", "conclusion": "true"}),
        ResearchShard("b", {"topic": "rh", "conclusion": "false"}),
    ]
    res_conflict = runner.run(
        "conflict-run",
        shards_conflict,
        lambda s: s.payload,
        quorum=QuorumPolicy("strict", min_completed=2, fail_on_contradiction=True),
    )
    assert res_conflict.status == "CONTRADICTED"
    assert res_conflict.publication_status == "provisional"
    assert len(res_conflict.contradictions) == 1

    # Partial quorum allowed vs disallowed
    def flaky(s: ResearchShard) -> dict:
        if s.shard_id == "fail":
            raise RuntimeError("transient error")
        return {"topic": "shared", "conclusion": "same"}

    shards_partial = [ResearchShard("ok1", {}), ResearchShard("ok2", {}), ResearchShard("fail", {})]
    res_partial = runner.run(
        "partial-run",
        shards_partial,
        flaky,
        quorum=QuorumPolicy("two-of-three", min_completed=2, allow_partial=True),
    )
    assert res_partial.status == "PARTIAL"
    assert res_partial.publication_status == "publishable"
    assert res_partial.duplicate_output_shards == ["ok2"]

    # Budget exhaustion keeps remaining shards pending
    res_budget = runner.run(
        "budget-run",
        [ResearchShard("b1", {"topic": "x", "conclusion": 1}, 6), ResearchShard("b2", {"topic": "y", "conclusion": 2}, 6)],
        lambda s: s.payload,
        quorum=QuorumPolicy("need-2", min_completed=2),
        budget_units=8,
    )
    assert res_budget.status == "QUORUM_FAILED"
    assert res_budget.completed_count == 1
    assert res_budget.pending_count == 1
    assert res_budget.total_cost_units == 6


def test_experiment_3_single_pass_vs_dual_trajectory_baseline() -> None:
    """Measure deterministic quality/error-detection/runtime/cost trade-off."""
    verifier = DualTrajectoryVerifier()
    corpus = [
        # (is_actually_true, traj_a, traj_b)
        (True, TrajectoryCandidate("p1a", "m1", "exact_fraction_eq", "1/2+1/3=5/6", {"lhs": "1/2+1/3", "rhs": "5/6"}),
               TrajectoryCandidate("p1b", "m2", "exact_fraction_eq", "1/2+1/3=5/6", {"lhs": "1/2+1/3", "rhs": "5/6"})),
        (False, TrajectoryCandidate("p2a", "m1", "poly_identity", "(x+y)**2 = x**2+y**2", {"lhs": "(x+y)**2", "rhs": "x**2+y**2", "vars": ["x", "y"]}),
                TrajectoryCandidate("p2b", "m2", "poly_identity", "(x+y)**2 = x**2+y**2", {"lhs": "(x+y)**2", "rhs": "x**2+y**2", "vars": ["x", "y"]})),
        (False, TrajectoryCandidate("p3a", "m1", "prime_check", "91 is prime", {"n": 91, "is_prime": True}),
                TrajectoryCandidate("p3b", "m2", "prime_check", "91 is prime", {"n": 91, "is_prime": True})),
        (True, TrajectoryCandidate("p4a", "m1", "poly_identity", "(x-y)*(x+y) = x**2-y**2", {"lhs": "(x-y)*(x+y)", "rhs": "x**2-y**2", "vars": ["x", "y"]}),
               TrajectoryCandidate("p4b", "m2", "poly_identity", "(x-y)*(x+y) = x**2-y**2", {"lhs": "(x-y)*(x+y)", "rhs": "x**2-y**2", "vars": ["x", "y"]})),
    ]

    # Baseline: naive single-pass unverified acceptance (trusts candidate A without checker)
    t0 = time.perf_counter()
    baseline_fp = sum(1 for truth, _, _ in corpus if not truth)  # accepts every claim
    baseline_ms = (time.perf_counter() - t0) * 1000
    baseline_cost_units = len(corpus) * 1

    # Dual-trajectory + deterministic checker
    t1 = time.perf_counter()
    dtv_fp = 0
    dtv_tp = 0
    dtv_tn = 0
    for truth, a, b in corpus:
        res = verifier.verify_pair(a, b)
        accepted = res.status == "VERIFIED"
        if truth and accepted:
            dtv_tp += 1
        elif not truth and accepted:
            dtv_fp += 1
        elif not truth and not accepted:
            dtv_tn += 1
    dtv_ms = (time.perf_counter() - t1) * 1000
    dtv_cost_units = len(corpus) * 2  # 2 trajectories per case

    assert baseline_fp == 2
    assert dtv_fp == 0
    assert (dtv_tp, dtv_tn) == (2, 2)
    assert dtv_cost_units == 2 * baseline_cost_units
    assert dtv_ms >= baseline_ms
