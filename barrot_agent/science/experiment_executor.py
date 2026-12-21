"""General experiment executor for pre-registered proposals (Repo-Repair Rung 3)."""
from __future__ import annotations

import hashlib
import inspect
import json
import random
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.rsi.budget import Budget
from barrot_agent.rsi.loop import RSILoop, _TRANSFORM_PARAM, build_proposal

__all__ = ["ExecutionReport", "ExperimentExecutor"]


def _canonical_proposal_hash(proposal: dict[str, Any]) -> str:
    payload = {
        k: v
        for k, v in proposal.items()
        if k not in {"proposal_hash", "record_hash", "previous_hash"}
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _bootstrap_ci(
    a: list[float],
    b: list[float],
    *,
    n_boot: int = 2000,
    seed: int = 42,
) -> tuple[float, float]:
    rng = random.Random(seed)
    n = len(a)
    deltas = []
    for _ in range(n_boot):
        idx = [rng.randint(0, n - 1) for _ in range(n)]
        deltas.append(sum(b[i] for i in idx) / n - sum(a[i] for i in idx) / n)
    deltas.sort()
    return deltas[int(0.025 * n_boot)], deltas[int(0.975 * n_boot)]


def _random_baseline(seed: int) -> dict[str, float | int]:
    rng = random.Random(seed)
    return {
        "rms_dbfs": rng.uniform(-24.0, -14.0),
        "peak_dbfs": rng.uniform(-2.0, -1.0),
        "phase_correlation": rng.uniform(0.55, 0.95),
        "clipping_count": rng.randint(0, 5),
        "duration_seconds": rng.uniform(60.0, 120.0),
    }


@dataclass(frozen=True)
class ExecutionReport:
    """Structured outcome from executing one pre-registered proposal."""

    status: str  # "EXECUTED" | "HASH_MISMATCH" | "UNSUPPORTED_IV"
    verdict: str  # "SUPPORTED" | "REJECTED" | "INCONCLUSIVE" | "UNSUPPORTED_IV" | "REFUSED"
    hypothesis_signature: str
    proposal_hash: str
    delta: float
    ci95: list[float]
    n_trials: int
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ExperimentExecutor:
    """Execute pre-registered IV proposals with SHA-256 lock and bootstrap CI."""

    def __init__(
        self,
        workspace: str | Path = ".",
        *,
        ledger_path: str | Path | None = None,
    ) -> None:
        self.root = Path(workspace).resolve()
        self.ledger_path = (
            Path(ledger_path)
            if ledger_path is not None
            else self.root / ".barrot" / "mmi" / "execution_ledger.jsonl"
        )

    def verify_proposal_hash(self, proposal: dict[str, Any]) -> tuple[bool, str]:
        expected = _canonical_proposal_hash(proposal)
        provided = proposal.get("proposal_hash")
        if not provided:
            return True, expected
        return str(provided) == expected, expected

    def execute(
        self,
        proposal: dict[str, Any],
        *,
        n_trials: int = 20,
        seed: int = 3000,
        log_to_ledger: bool = False,
    ) -> ExecutionReport:
        if isinstance(n_trials, bool) or not isinstance(n_trials, int) or n_trials < 1:
            raise ValueError("n_trials must be a positive integer")

        sig = str(proposal.get("hypothesis_signature") or proposal.get("signature") or "")
        ok_hash, expected_hash = self.verify_proposal_hash(proposal)
        if not ok_hash:
            return ExecutionReport(
                status="HASH_MISMATCH",
                verdict="REFUSED",
                hypothesis_signature=sig,
                proposal_hash=expected_hash,
                delta=0.0,
                ci95=[0.0, 0.0],
                n_trials=0,
                reason="proposal_hash does not match canonical proposal payload",
            )

        iv = proposal.get("iv") or {}
        key = iv.get("name")
        levels = list(iv.get("levels") or [])

        if key == "delta_scale" and len(levels) >= 2:
            base_key = next(iter(_TRANSFORM_PARAM))
            fn, param = _TRANSFORM_PARAM[base_key]
            sig_param = inspect.signature(fn).parameters.get(param)
            default_val = (
                float(sig_param.default)
                if (sig_param and sig_param.default is not inspect.Parameter.empty)
                else 0.15
            )
            t_a = build_proposal(base_key, **{param: default_val * float(levels[0])})
            t_b = build_proposal(base_key, **{param: default_val * float(levels[-1])})
        elif key in _TRANSFORM_PARAM and len(levels) >= 2:
            param = _TRANSFORM_PARAM[key][1]
            t_a = build_proposal(key, **{param: levels[0]})
            t_b = build_proposal(key, **{param: levels[-1]})
        else:
            report = ExecutionReport(
                status="UNSUPPORTED_IV",
                verdict="UNSUPPORTED_IV",
                hypothesis_signature=sig,
                proposal_hash=expected_hash,
                delta=0.0,
                ci95=[0.0, 0.0],
                n_trials=0,
                reason=f"IV {key!r} is not registered in _TRANSFORM_PARAM",
            )
            if log_to_ledger:
                self.log_outcome(proposal, report)
            return report

        a_scores: list[float] = []
        b_scores: list[float] = []
        for i in range(n_trials):
            baseline = _random_baseline(seed + i)
            la = RSILoop(
                baseline,
                Budget(),
                [],
                approval_granted=True,
                proposals_override={"arm_a": t_a},
            )
            out_a = la.run_cycle("arm_a", dict(baseline)).get("outcome", "unknown")
            a_scores.append(1.0 if out_a == "promoted" else 0.0)

            lb = RSILoop(
                baseline,
                Budget(),
                [],
                approval_granted=True,
                proposals_override={"arm_b": t_b},
            )
            out_b = lb.run_cycle("arm_b", dict(baseline)).get("outcome", "unknown")
            b_scores.append(1.0 if out_b == "promoted" else 0.0)

        delta = sum(b_scores) / n_trials - sum(a_scores) / n_trials
        lo, hi = _bootstrap_ci(a_scores, b_scores)
        if lo > 0:
            verdict = "SUPPORTED"
        elif hi < 0:
            verdict = "REJECTED"
        else:
            verdict = "INCONCLUSIVE"

        report = ExecutionReport(
            status="EXECUTED",
            verdict=verdict,
            hypothesis_signature=sig,
            proposal_hash=expected_hash,
            delta=round(delta, 6),
            ci95=[round(lo, 6), round(hi, 6)],
            n_trials=n_trials,
            reason=f"paired bootstrap evaluation complete ({verdict})",
        )
        if log_to_ledger:
            self.log_outcome(proposal, report)
        return report

    def log_outcome(self, proposal: dict[str, Any], report: ExecutionReport) -> dict[str, Any]:
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger = MMILedger(self.ledger_path)
        return ledger.append(
            "EXPERIMENT_OUTCOME",
            {
                "hypothesis_signature": report.hypothesis_signature,
                "proposal_id": proposal.get("proposal_id"),
                "proposal_hash": report.proposal_hash,
                "hypothesis": proposal.get("hypothesis", ""),
                "verdict": report.verdict,
                "delta": report.delta,
                "ci95": report.ci95,
                "n_trials": report.n_trials,
                "iv": proposal.get("iv"),
            },
            source_id="experiment_executor",
        )
