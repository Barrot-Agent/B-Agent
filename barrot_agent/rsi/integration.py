"""RSI integration hook for the autonomous loop.

The hook is transport-only: it accepts an already-produced QC mapping, records
a baseline or one bounded cycle, and never raises into the caller. It imports no
audio pipeline or QC implementation.
"""
from __future__ import annotations

import json
import os
import random
from pathlib import Path

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.rsi.budget import Budget, BudgetExhausted
from barrot_agent.rsi.evaluator import evaluate
from barrot_agent.rsi.loop import PROPOSALS, RSILoop

__all__ = ["maybe_run_rsi_cycle", "run_recurring_cycle"]

_REASONS = {
    "promoted": "improved and approved",
    "needs_approval": "improved; approval required",
    "reverted": "regressed; reverted",
    "rejected_neutral": "neutral; rejected",
    "no_proposal": "no proposal for deficiency key",
}


def _result(ran: bool, outcome: str, proposal_key: str | None, reason: str) -> dict:
    return {
        "ran": ran,
        "outcome": outcome,
        "proposal_key": proposal_key,
        "reason": reason,
    }


def _unchanged(baseline: dict, current: dict) -> bool:
    verdict = evaluate(baseline, current)
    return verdict["outcome"] == "neutral" and all(
        value == 0.0 for value in verdict["deltas"].values()
    )


def maybe_run_rsi_cycle(
    *,
    workspace: Path,
    baseline: dict | None,
    current: dict,
    deficiency_key: str,
    approval_granted: bool = False,
) -> dict:
    """Record a baseline or run one bounded RSI cycle; never raise.

    Returns {ran, outcome, proposal_key, reason}. A budget stop or any other
    failure is reported as an outcome, never propagated to the task loop.
    """
    _disabled = os.environ.get("BARROT_RSI_DISABLED", "").strip().lower()
    if _disabled in ("1", "true", "yes"):
        return _result(False, "disabled", None, "BARROT_RSI_DISABLED set")
    key = (deficiency_key
           if isinstance(deficiency_key, str) and deficiency_key in PROPOSALS
           else None)
    try:
        root = Path(workspace)
        if not isinstance(current, dict):
            return _result(True, "error", key, "current metrics must be a mapping")

        baseline_path = root / ".barrot" / "rsi" / "baseline.json"
        if baseline is None:
            baseline_path.parent.mkdir(parents=True, exist_ok=True)
            baseline_path.write_text(
                json.dumps(current, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            _bl = MMILedger(root / ".barrot" / "mmi" / "execution_ledger.jsonl")
            _bl.append(
                "RSI_CYCLE",
                {"outcome": "baseline_established",
                 "baseline_path": str(baseline_path),
                 "current": current},
                source_id="rsi",
            )
            return _result(True, "baseline_established", None,
                           "baseline established at .barrot/rsi/baseline.json")

        if not isinstance(baseline, dict):
            return _result(True, "error", key, "baseline must be a mapping")
        if _unchanged(baseline, current):
            return _result(False, "no_change", None,
                           "deterministic output, no variance")

        ledger = MMILedger(root / ".barrot" / "mmi" / "execution_ledger.jsonl")
        loop = RSILoop(baseline, Budget(), ledger,
                       approval_granted=approval_granted)
        result = loop.run_cycle(deficiency_key, current)
        outcome = str(result.get("outcome", "error"))
        reason = _REASONS.get(
            outcome,
            str(result.get("verdict", {}).get("reason", outcome)),
        )
        return _result(True, outcome, result.get("proposal_key"), reason)
    except BudgetExhausted as exc:
        return _result(True, "budget_exhausted", key, str(exc))
    except Exception as exc:
        return _result(True, "error", key, f"{type(exc).__name__}: {exc}")


def propose_experiment(
    hypothesis: str,
    *,
    domain: str | None = None,
    iv=None,
    dvs=None,
    workspace=".",
) -> dict:
    """Design a controlled experiment for a hypothesis; log it to MMI; return it.

    Parallel to ``maybe_run_rsi_cycle``: that one tunes audio metrics by applying
    a mock transform. This one answers "what experiment would test H?" and does
    not run anything. The proposal is logged as an EXPERIMENT_PROPOSED event so
    every proposal has a durable, hash-chained record.
    """
    from pathlib import Path as _Path
    from barrot_agent.ingestion.mmi_ledger import MMILedger
    from barrot_agent.science.experimental_design import ExperimentalDesigner

    ws = _Path(workspace)
    ledger_path = ws / ".barrot" / "mmi" / "execution_ledger.jsonl"
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger = MMILedger(ledger_path)
    designer = ExperimentalDesigner(ledger=ledger, workspace=ws)
    proposal = designer.propose(hypothesis, domain=domain, iv=iv, dvs=dvs)
    record_hash = designer.log_proposal(proposal)
    return {
        "ran": True,
        "outcome": "PROPOSAL_LOGGED",
        "proposal": proposal.to_dict(),
        "ledger_record_hash": record_hash,
    }


_SEVERITY = {
    "promoted": 5,
    "needs_approval": 4,
    "rejected_neutral": 2,
    "no_proposal": 1,
    "reverted": 0,
}


def _random_baseline(seed: int) -> dict:
    r = random.Random(seed)
    return {
        "rms_dbfs": r.uniform(-24, -14),
        "peak_dbfs": r.uniform(-2.0, -1.0),
        "phase_correlation": r.uniform(0.55, 0.95),
        "clipping_count": r.randint(0, 5),
        "duration_seconds": r.uniform(60, 120),
    }


def _selection_trial(baseline: dict, strategy: str, ledger_path: Path) -> str:
    loop = RSILoop(baseline, Budget(), MMILedger(ledger_path), approval_granted=True)
    current = dict(baseline)
    if strategy == "single_first":
        return loop.run_cycle("increase_gain", current).get("outcome", "unknown")
    best_outcome, best_sev = "no_proposal", -1
    for key in PROPOSALS:
        outcome = loop.run_cycle(key, dict(current)).get("outcome", "unknown")
        sev = _SEVERITY.get(outcome, 0)
        if sev > best_sev:
            best_sev, best_outcome = sev, outcome
    return best_outcome


def _bootstrap_delta(a, b, *, n_boot: int = 10000, seed: int = 42):
    rng = random.Random(seed)
    n = len(a)
    deltas = []
    for _ in range(n_boot):
        idx = [rng.randint(0, n - 1) for _ in range(n)]
        deltas.append(sum(b[i] for i in idx) / n - sum(a[i] for i in idx) / n)
    deltas.sort()
    return deltas[int(0.025 * n_boot)], deltas[int(0.975 * n_boot)]


def _verdict(lo: float, hi: float) -> str:
    if lo > 0:
        return "SUPPORTED"
    if hi < 0:
        return "REJECTED"
    return "INCONCLUSIVE"


def run_recurring_cycle(workspace=".", n_trials: int = 30) -> dict:
    """Run one recurring RSI cycle: measure, verdict, then next hypothesis.

    Runs ``n_trials`` paired selection trials (single_first vs
    try_all_pick_best), appends them to any existing results.json, derives the
    verdict from the 95% bootstrap CI (SUPPORTED if ci95[0] > 0, REJECTED if
    ci95[1] < 0, else INCONCLUSIVE), then generates the next hypothesis from
    the accumulated history and logs its experiment proposal.
    """
    from barrot_agent.science.experimental_design import (
        ExperimentalDesigner,
        Variable,
    )
    from barrot_agent.science.hypothesis_generator import generate_all

    if isinstance(n_trials, bool) or not isinstance(n_trials, int) or n_trials < 1:
        raise ValueError("n_trials must be a positive integer")

    root = Path(workspace)
    exp_dir = root / ".barrot" / "experiment_rsi_selection"
    exp_dir.mkdir(parents=True, exist_ok=True)
    results_path = exp_dir / "results.json"
    trials_path = exp_dir / "trials.jsonl"
    ledger_path = root / ".barrot" / "mmi" / "execution_ledger.jsonl"
    pending = find_pending_hypothesis(ledger_path)
    if pending is not None:
        try:
            prior = json.loads(results_path.read_text(encoding="utf-8")) if results_path.exists() else {}
        except json.JSONDecodeError:
            prior = {}
        if not isinstance(prior, dict):
            prior = {}
        tested_sig = pending.get("hypothesis_signature") or pending.get("signature")
        tested_text = pending.get("hypothesis", "")
        outcome = run_pending_hypothesis(pending, n_trials=n_trials, root=root)
        history = {"single_first": prior.get("single_first") or [],
                   "try_all_pick_best": prior.get("try_all_pick_best") or []}
        hypotheses = generate_all(trial_history=history, proposals=PROPOSALS, exclude_signatures=resolved_signatures(ledger_path))
        top = hypotheses[0] if hypotheses else None
        if top is not None:
            ledger = MMILedger(ledger_path)
            designer = ExperimentalDesigner(ledger=ledger, workspace=root)
            iv_data = top.suggested_iv or {}
            iv_var = Variable(name=str(iv_data["name"]),
                              levels=list(iv_data.get("levels", []))) \
                     if isinstance(iv_data, dict) and iv_data.get("name") else None
            dvs = [Variable(name=str(d.get("name", "")), unit=str(d.get("unit", "")))
                   for d in top.suggested_dvs if isinstance(d, dict)]
            designer.log_proposal(designer.propose(top.hypothesis, domain="rsi",
                                                   iv=iv_var, dvs=dvs))
        return {
            "status": "ok",
            "experiment": "pending_hypothesis",
            "hypothesis_tested": tested_text,
            "hypothesis_signature": tested_sig,
            "verdict": outcome["verdict"],
            "delta_promote": outcome["delta"],
            "ci95": outcome["ci95"],
            "n_trials": outcome["n_trials"],
            "hypothesis_source": top.source if top else None,
            "hypothesis": top.hypothesis if top else "",
        }

    prior = {}
    if results_path.exists():
        try:
            prior = json.loads(results_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            prior = {}
        if not isinstance(prior, dict):
            prior = {}

    single = list(prior.get("single_first") or [])
    try_all = list(prior.get("try_all_pick_best") or [])
    offset = max(len(single), len(try_all))
    for i in range(n_trials):
        baseline = _random_baseline(1000 + offset + i)
        single.append(_selection_trial(baseline, "single_first", trials_path))
        try_all.append(_selection_trial(baseline, "try_all_pick_best", trials_path))

    a = [1 if o == "promoted" else 0 for o in single]
    b = [1 if o == "promoted" else 0 for o in try_all]
    total = len(a)
    delta = sum(b) / total - sum(a) / total
    lo, hi = _bootstrap_delta(a, b)
    verdict = _verdict(lo, hi)

    results_path.write_text(
        json.dumps(
            {
                "n": total,
                "single_first": single,
                "try_all_pick_best": try_all,
                "delta_promote": delta,
                "ci95": [lo, hi],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    history = {"single_first": single, "try_all_pick_best": try_all}
    hypotheses = generate_all(trial_history=history, proposals=PROPOSALS, exclude_signatures=resolved_signatures(ledger_path))
    if not hypotheses:
        return {
            "status": "no_hypothesis",
            "hypothesis_source": None,
            "hypothesis": "",
            "verdict": verdict,
            "delta_promote": delta,
            "ci95": [lo, hi],
            "n_trials": total,
        }
    top = hypotheses[0]

    ledger = MMILedger(root / ".barrot" / "mmi" / "execution_ledger.jsonl")
    designer = ExperimentalDesigner(ledger=ledger, workspace=root)
    iv_data = top.suggested_iv or {}
    iv = (
        Variable(
            name=str(iv_data["name"]),
            levels=list(iv_data.get("levels", [])),
        )
        if isinstance(iv_data, dict) and iv_data.get("name")
        else None
    )
    dvs = [
        Variable(name=str(d.get("name", "")), unit=str(d.get("unit", "")))
        for d in top.suggested_dvs
        if isinstance(d, dict)
    ]
    proposal = designer.propose(top.hypothesis, domain="rsi", iv=iv, dvs=dvs)
    designer.log_proposal(proposal)

    return {
        "status": "ok",
        "hypothesis_source": top.source,
        "hypothesis": top.hypothesis,
        "hypothesis_signature": top.signature,
        "proposal_id": proposal.proposal_id,
        "verdict": verdict,
        "delta_promote": delta,
        "ci95": [lo, hi],
        "n_trials": total,
    }


def resolved_signatures(ledger_path) -> set[str]:
    """Return all hypothesis signatures that have a logged EXPERIMENT_OUTCOME."""
    from pathlib import Path as _P
    lp = _P(ledger_path)
    if not lp.exists():
        return set()
    resolved: set[str] = set()
    for line in lp.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("event") == "EXPERIMENT_OUTCOME":
            payload = e.get("payload") or {}
            sig = payload.get("hypothesis_signature") or payload.get("signature")
            if sig:
                resolved.add(sig)
    return resolved


def find_pending_hypothesis(ledger_path) -> dict | None:
    """Return the most-recent EXPERIMENT_PROPOSED whose
    payload.hypothesis_signature has no matching EXPERIMENT_OUTCOME.
    None if none pending or ledger missing.
    """
    from pathlib import Path as _P
    lp = _P(ledger_path)
    if not lp.exists():
        return None
    proposed: dict[str, dict] = {}
    order: list[str] = []
    resolved = resolved_signatures(lp)
    for line in lp.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("event") == "EXPERIMENT_PROPOSED":
            payload = e.get("payload") or {}
            sig = payload.get("hypothesis_signature") or payload.get("signature")
            if sig:
                if sig not in proposed:
                    order.append(sig)
                proposed[sig] = payload
    for sig in reversed(order):
        if sig not in resolved:
            return proposed[sig]
    return None


def run_pending_hypothesis(pending: dict, n_trials: int, root) -> dict:
    """Run the pending IV's two levels as paired trials; log EXPERIMENT_OUTCOME."""
    from pathlib import Path as _P
    from barrot_agent.rsi.loop import build_proposal, _TRANSFORM_PARAM, RSILoop
    from barrot_agent.rsi.budget import Budget

    root = _P(root)
    iv = pending.get("iv") or {}
    key = iv.get("name")
    levels = list(iv.get("levels") or [])

    from barrot_agent.rsi.real_proposals import REAL_PROPOSALS as _RP
    if iv.get("kind") == "composition" or (key in _RP and "mutation_fn" in _RP.get(key, {})):
        return _run_composition_hypothesis(pending, key, iv, root)

    if key == "delta_scale" and len(levels) >= 2:
        base_key = next(iter(_TRANSFORM_PARAM))
        import inspect as _inspect
        fn, param = _TRANSFORM_PARAM[base_key]
        sig_param = _inspect.signature(fn).parameters.get(param)
        default_val = float(sig_param.default) if (sig_param and sig_param.default is not _inspect.Parameter.empty) else 0.15
        t_a = build_proposal(base_key, **{param: default_val * float(levels[0])})
        t_b = build_proposal(base_key, **{param: default_val * float(levels[-1])})
    elif key in _TRANSFORM_PARAM and len(levels) >= 2:
        param = _TRANSFORM_PARAM[key][1]
        t_a = build_proposal(key, **{param: levels[0]})
        t_b = build_proposal(key, **{param: levels[1]})
    else:
        ledger_path = root / ".barrot" / "mmi" / "execution_ledger.jsonl"
        MMILedger(ledger_path).append("EXPERIMENT_OUTCOME", {
            "hypothesis_signature": pending.get("hypothesis_signature") or pending.get("signature"),
            "proposal_id": pending.get("proposal_id"),
            "hypothesis": pending.get("hypothesis"),
            "verdict": "UNSUPPORTED_IV",
            "delta": 0.0,
            "ci95": [0.0, 0.0],
            "n_trials": 0,
            "iv": iv,
            "delta_promote": 0.0,
        })
        return {"verdict": "UNSUPPORTED_IV", "delta": 0.0, "ci95": [0.0, 0.0],
                "n_trials": 0, "delta_promote": 0.0}

    exp_dir = root / ".barrot" / "experiment_rsi_selection"
    exp_dir.mkdir(parents=True, exist_ok=True)
    results_path = exp_dir / "results.json"
    trials_path = exp_dir / "trials.jsonl"

    offset = 1000
    if results_path.exists():
        try:
            prior = json.loads(results_path.read_text(encoding="utf-8")) or {}
            counts = [len(v) for v in prior.values() if isinstance(v, list)]
            offset = max(counts) if counts else 1000
        except json.JSONDecodeError:
            pass

    a_outcomes, b_outcomes = [], []
    for i in range(n_trials):
        baseline = _random_baseline(2000 + offset + i)
        la = RSILoop(baseline, Budget(), MMILedger(trials_path),
                     approval_granted=True, proposals_override={"pending_iv": t_a})
        a_outcomes.append(la.run_cycle("pending_iv", dict(baseline)).get("outcome", "unknown"))
        lb = RSILoop(baseline, Budget(), MMILedger(trials_path),
                     approval_granted=True, proposals_override={"pending_iv": t_b})
        b_outcomes.append(lb.run_cycle("pending_iv", dict(baseline)).get("outcome", "unknown"))

    a = [1 if o == "promoted" else 0 for o in a_outcomes]
    b = [1 if o == "promoted" else 0 for o in b_outcomes]
    delta = sum(b) / len(b) - sum(a) / len(a)
    lo, hi = _bootstrap_delta(a, b)
    verdict = _verdict(lo, hi)

    ledger_path = root / ".barrot" / "mmi" / "execution_ledger.jsonl"
    MMILedger(ledger_path).append("EXPERIMENT_OUTCOME", {
        "hypothesis_signature": pending.get("hypothesis_signature") or pending.get("signature"),
        "proposal_id": pending.get("proposal_id"),
        "hypothesis": pending.get("hypothesis"),
        "verdict": verdict,
        "delta": delta,
        "ci95": [lo, hi],
        "n_trials": len(a),
        "iv": iv,
        "delta_promote": delta,
    })

    return {"verdict": verdict, "delta": delta, "ci95": [lo, hi],
            "n_trials": len(a), "delta_promote": delta}

def _run_composition_hypothesis(pending: dict, key: str, iv: dict, root) -> dict:
    """Rung G.2: apply a composition mutation, gate on assess AND novelty."""
    from pathlib import Path as _P
    from barrot_agent.rsi.real_proposals import REAL_PROPOSALS, latest_brief_path
    from barrot_agent.creative.production_pipeline import produce_variant
    from barrot_agent.science.audio_quality import novelty_score, analyze_wav, assess_audio_improvement
    import json as _json, time as _t, uuid as _u

    root = _P(root)
    brief = latest_brief_path(root)
    mutation = REAL_PROPOSALS[key]["mutation_fn"](_json.loads(brief.read_text()))

    stamp = _t.strftime("%Y%m%dT%H%M%S", _t.gmtime())
    base_out = root / "tracks" / "builds" / f"composition-baseline-{stamp}-{_u.uuid4().hex[:6]}"
    cand_out = root / "tracks" / "builds" / f"composition-{key}-{stamp}-{_u.uuid4().hex[:6]}"

    produce_variant(brief, base_out)
    produce_variant(brief, cand_out, mutations=mutation)

    base_qc = analyze_wav(base_out / "final.wav")
    cand_qc = analyze_wav(cand_out / "final.wav")
    nov = novelty_score(base_out / "final.wav", cand_out / "final.wav")
    imp = assess_audio_improvement(base_qc, cand_qc)

    assess_ok = bool(imp.get("passed"))
    novelty_ok = bool(nov.get("novelty_ok"))
    passed = assess_ok and novelty_ok
    verdict = "SUPPORTED" if passed else "REJECTED"
    reject_reason = None if passed else ("assess_failed" if not assess_ok else "novelty_failed")

    ledger_path = root / ".barrot" / "mmi" / "execution_ledger.jsonl"
    payload = {
        "hypothesis_signature": pending.get("hypothesis_signature") or pending.get("signature"),
        "proposal_id": pending.get("proposal_id"),
        "hypothesis": pending.get("hypothesis"),
        "verdict": verdict,
        "delta": imp.get("deltas", {}).get("rms_db", 0),
        "ci95": [0.0, 0.0],
        "n_trials": 1,
        "iv": iv,
        "delta_promote": imp.get("deltas", {}).get("rms_db", 0),
        "novelty": nov,
        "assess": imp,
    }
    if reject_reason:
        payload["reject_reason"] = reject_reason
    MMILedger(ledger_path).append("EXPERIMENT_OUTCOME", payload)

    return {
        "verdict": verdict,
        "delta": imp.get("deltas", {}).get("rms_db", 0),
        "ci95": [0.0, 0.0],
        "n_trials": 1,
        "delta_promote": imp.get("deltas", {}).get("rms_db", 0),
    }

