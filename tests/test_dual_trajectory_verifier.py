"""Gate B & Experiment 1 tests for DualTrajectoryVerifier."""

from __future__ import annotations

from pathlib import Path
import pytest

from barrot_agent.collaboration.dual_trajectory_verifier import (
    DualTrajectoryVerifier,
    TrajectoryCandidate,
)
from barrot_agent.ingestion.mmi_ledger import CHECKPOINT_SECRET_ENV, MMILedger


def test_correct_dual_trajectories_verify_and_log_mmi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(CHECKPOINT_SECRET_ENV, "test-secret-for-v41-gate-b")
    mmi = MMILedger(tmp_path / "mmi" / "ledger.jsonl")
    verifier = DualTrajectoryVerifier(mmi_ledger=mmi)

    a = TrajectoryCandidate(
        trajectory_id="t-a",
        agent_or_model="model-1",
        proof_format="poly_identity",
        claim="(x + 1)**2 = x**2 + 2*x + 1",
        expression={"lhs": "(x + 1)**2", "rhs": "x**2 + 2*x + 1", "vars": ["x"]},
        assumptions=("x in Q",),
        reasoning_trace_visible=False,
    )
    b = TrajectoryCandidate(
        trajectory_id="t-b",
        agent_or_model="model-2",
        proof_format="poly_identity",
        claim="(x + 1)**2 = x**2 + 2*x + 1",
        expression={"lhs": "(x + 1)**2", "rhs": "x**2 + 2*x + 1", "vars": ["x"]},
        assumptions=("x in Q",),
        reasoning_trace_visible=True,
    )
    res = verifier.verify_pair(a, b, case_id="EXP1-CORRECT-POLY")
    assert res.status == "VERIFIED"
    assert res.trajectories_agree is True
    assert res.common_mode_failure is False
    assert res.mmi_logged is True
    assert any("opaque reasoning trace" in n for n in res.notes)
    assert mmi.verify_detailed(full=True)["ok"] is True


def test_agreeing_wrong_trajectories_are_rejected_as_common_mode_failure() -> None:
    verifier = DualTrajectoryVerifier()
    # Classic freshman's dream error agreed on by both agents
    expr = {"lhs": "(x + y)**2", "rhs": "x**2 + y**2", "vars": ["x", "y"]}
    a = TrajectoryCandidate("a1", "model-1", "poly_identity", "(x + y)**2 = x**2 + y**2", expr, ("freshman_dream",))
    b = TrajectoryCandidate("b1", "model-2", "poly_identity", "(x + y)**2 = x**2 + y**2", expr, ("freshman_dream",))

    res = verifier.verify_pair(a, b)
    assert res.trajectories_agree is True
    assert res.status == "AGREED_BUT_REJECTED"
    assert res.common_mode_failure is True
    assert res.shared_assumptions == ("freshman_dream",)
    assert res.checker_a.status == "FAIL"
    assert res.checker_b.status == "FAIL"


def test_disagreement_resolved_by_checker_not_vote() -> None:
    verifier = DualTrajectoryVerifier()
    right = TrajectoryCandidate("r", "model-1", "prime_check", "97 is prime", {"n": 97, "is_prime": True})
    wrong = TrajectoryCandidate("w", "model-2", "prime_check", "97 is composite", {"n": 97, "is_prime": False})
    res = verifier.verify_pair(right, wrong)
    assert res.trajectories_agree is False
    assert res.status == "DISPUTED_RESOLVED"
    assert res.checker_a.status == "PASS"
    assert res.checker_b.status == "FAIL"


def test_unsupported_lean_format_stays_unresolved() -> None:
    verifier = DualTrajectoryVerifier()
    a = TrajectoryCandidate("l1", "model-1", "lean4", "RH claim", {"source": "theorem rh : True := by sorry"})
    b = TrajectoryCandidate("l2", "model-2", "lean4", "RH claim", {"source": "theorem rh : True := by sorry"})
    res = verifier.verify_pair(a, b)
    assert res.status == "UNRESOLVED"
    assert res.checker_a.status == "UNRESOLVED"


def test_ast_checker_blocks_code_injection() -> None:
    verifier = DualTrajectoryVerifier()
    bad = TrajectoryCandidate(
        "inj",
        "untrusted",
        "exact_fraction_eq",
        "__import__('os').system('echo pwned') = 1",
        {"lhs": "__import__('os').system('echo pwned')", "rhs": "1"},
    )
    ok = TrajectoryCandidate("ok", "trusted", "exact_fraction_eq", "1=1", {"lhs": "1", "rhs": "1"})
    res = verifier.verify_pair(bad, ok)
    assert res.status == "UNRESOLVED"
    assert res.checker_a.status == "ERROR"


def test_experiment_1_error_injection_matrix() -> None:
    """Measure exact acceptance/rejection across a fixed 6-case corpus."""
    verifier = DualTrajectoryVerifier()
    cases = [
        # (expected_verified, traj_a, traj_b)
        (True, TrajectoryCandidate("c1a", "m1", "exact_fraction_eq", "1/2+1/3=5/6", {"lhs": "1/2 + 1/3", "rhs": "5/6"}),
               TrajectoryCandidate("c1b", "m2", "exact_fraction_eq", "1/2+1/3=5/6", {"lhs": "1/2 + 1/3", "rhs": "5/6"})),
        (False, TrajectoryCandidate("c2a", "m1", "exact_fraction_eq", "1/2+1/3=2/5", {"lhs": "1/2 + 1/3", "rhs": "2/5"}),
                TrajectoryCandidate("c2b", "m2", "exact_fraction_eq", "1/2+1/3=2/5", {"lhs": "1/2 + 1/3", "rhs": "2/5"})),
        (True, TrajectoryCandidate("c3a", "m1", "poly_identity", "(x-y)*(x+y) = x**2-y**2", {"lhs": "(x-y)*(x+y)", "rhs": "x**2-y**2", "vars": ["x", "y"]}),
               TrajectoryCandidate("c3b", "m2", "poly_identity", "(x-y)*(x+y) = x**2-y**2", {"lhs": "(x-y)*(x+y)", "rhs": "x**2-y**2", "vars": ["x", "y"]})),
        (False, TrajectoryCandidate("c4a", "m1", "poly_identity", "(x+1)**3 = x**3+1", {"lhs": "(x+1)**3", "rhs": "x**3+1", "vars": ["x"]}),
                TrajectoryCandidate("c4b", "m2", "poly_identity", "(x+1)**3 = x**3+1", {"lhs": "(x+1)**3", "rhs": "x**3+1", "vars": ["x"]})),
        (True, TrajectoryCandidate("c5a", "m1", "prime_check", "104729 is prime", {"n": 104729, "is_prime": True}),
               TrajectoryCandidate("c5b", "m2", "prime_check", "104729 is prime", {"n": 104729, "is_prime": True})),
        (False, TrajectoryCandidate("c6a", "m1", "prime_check", "91 is prime", {"n": 91, "is_prime": True}),
                TrajectoryCandidate("c6b", "m2", "prime_check", "91 is prime", {"n": 91, "is_prime": True})),
    ]
    tp = fp = tn = fn = 0
    for expected_ok, a, b in cases:
        res = verifier.verify_pair(a, b)
        predicted_ok = res.status == "VERIFIED"
        if expected_ok and predicted_ok:
            tp += 1
        elif not expected_ok and predicted_ok:
            fp += 1
        elif not expected_ok and not predicted_ok:
            tn += 1
        else:
            fn += 1
    assert (tp, fp, tn, fn) == (3, 0, 3, 0)



def test_seven_sample_root_counterexample_is_rejected_exactly() -> None:
    verifier = DualTrajectoryVerifier()
    rhs = "(x-2)*(x-4)*(x-7)*(x-10)*(x-15)*(x-18)*(x-23)"
    claim = f"0 = {rhs}"
    a = TrajectoryCandidate("roots-a", "model-a", "poly_identity", claim, {"lhs": "0", "rhs": rhs, "vars": ["x"]})
    b = TrajectoryCandidate("roots-b", "model-b", "poly_identity", claim, {"lhs": "0", "rhs": rhs, "vars": ["x"]})
    result = verifier.verify_pair(a, b)
    assert result.status == "AGREED_BUT_REJECTED"
    assert result.checker_a.status == "FAIL"
    assert result.checker_b.status == "FAIL"


def test_unrelated_tautology_cannot_verify_natural_language_claim() -> None:
    verifier = DualTrajectoryVerifier()
    a = TrajectoryCandidate("unrelated-a", "model-a", "exact_fraction_eq", "The Riemann hypothesis is true", {"lhs": "1", "rhs": "1"})
    b = TrajectoryCandidate("unrelated-b", "model-b", "exact_fraction_eq", "The Riemann hypothesis is true", {"lhs": "1", "rhs": "1"})
    result = verifier.verify_pair(a, b)
    assert result.status == "UNRESOLVED"
    assert result.checker_a.status == "UNRESOLVED"


def test_polynomial_exact_normalization_accepts_true_and_rejects_false() -> None:
    verifier = DualTrajectoryVerifier()
    good = TrajectoryCandidate("good", "model-a", "poly_identity", "(x+1)**2 = x**2+2*x+1", {"lhs": "(x+1)**2", "rhs": "x**2+2*x+1", "vars": ["x"]})
    good_b = TrajectoryCandidate("good-b", "model-b", "poly_identity", "(x+1)**2 = x**2+2*x+1", {"lhs": "(x+1)**2", "rhs": "x**2+2*x+1", "vars": ["x"]})
    assert verifier.verify_pair(good, good_b).status == "VERIFIED"
    unsupported = TrajectoryCandidate("unknown", "model-a", "poly_identity", "x! = 6", {"lhs": "x!", "rhs": "6", "vars": ["x"]})
    unsupported_b = TrajectoryCandidate("unknown-b", "model-b", "poly_identity", "x! = 6", {"lhs": "x!", "rhs": "6", "vars": ["x"]})
    assert verifier.verify_pair(unsupported, unsupported_b).status == "UNRESOLVED"
