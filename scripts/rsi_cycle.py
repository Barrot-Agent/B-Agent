#!/usr/bin/env python3
"""RSI cycle — one real observe→measure→compare→record cycle.

Not autonomous. Run manually:
    python3 scripts/rsi_cycle.py --task audio

Writes to .barrot/mmi/execution_ledger.jsonl (append-only).
First run establishes baseline. Subsequent runs compare to it.
"""
from __future__ import annotations
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from barrot_agent.rsi.budget import Budget, BudgetExhausted
from barrot_agent.ingestion.mmi_ledger import MMILedger

BASELINE_PATH = REPO / ".barrot" / "rsi" / "baseline.json"


def _now():
    return datetime.now(timezone.utc).isoformat()


def load_baseline() -> dict | None:
    if not BASELINE_PATH.exists():
        return None
    try:
        return json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_baseline(qc: dict) -> None:
    BASELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
    BASELINE_PATH.write_text(json.dumps(qc, indent=2, sort_keys=True), encoding="utf-8")


def compare_audio(baseline: dict, current: dict) -> dict:
    """Compare two QC dicts. Returns {outcome, deltas, reason}."""
    deltas = {}
    for k in ("rms_dbfs", "peak_dbfs", "phase_correlation", "clipping_count", "duration_seconds"):
        b, c = baseline.get(k), current.get(k)
        if b is not None and c is not None:
            deltas[k] = round(c - b, 4)

    b_ready = bool(baseline.get("vocalist_ready"))
    c_ready = bool(current.get("vocalist_ready"))

    if not b_ready and c_ready:
        return {"outcome": "improved", "deltas": deltas, "reason": "vocalist_ready False→True"}
    if b_ready and not c_ready:
        return {"outcome": "regressed", "deltas": deltas, "reason": "vocalist_ready True→False"}

    if (current.get("clipping_count", 0) > baseline.get("clipping_count", 0)):
        return {"outcome": "regressed", "deltas": deltas, "reason": "clipping introduced"}

    rms_b, rms_c = baseline.get("rms_dbfs", -30), current.get("rms_dbfs", -30)
    phase_b, phase_c = baseline.get("phase_correlation", 1.0), current.get("phase_correlation", 1.0)
    rms_moved = abs(rms_c - (-16.0)) < abs(rms_b - (-16.0)) - 0.5
    phase_moved = abs(phase_c - 0.65) < abs(phase_b - 0.65) - 0.05
    if rms_moved or phase_moved:
        return {"outcome": "improved", "deltas": deltas, "reason": "rms or phase moved toward target"}

    return {"outcome": "neutral", "deltas": deltas, "reason": "no meaningful change"}


def run_audio_cycle(brief_path: Path) -> dict:
    from barrot_agent.creative.production_pipeline import produce
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = REPO / "tracks" / "builds" / f"rsi-{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    produce(brief_path, out)
    qc = json.loads((out / "qc_report.json").read_text(encoding="utf-8"))
    return {"out_dir": str(out), "qc": qc}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=["audio"], default="audio")
    ap.add_argument("--brief", default="examples/briefs/darkchild_fm_95.json")
    args = ap.parse_args()

    cycle_id = datetime.now(timezone.utc).strftime("cycle-%Y%m%dT%H%M%SZ")
    budget = Budget(max_tokens=100_000, max_seconds=600.0, max_compute_units=100)
    ledger = MMILedger()
    baseline = load_baseline()

    print(f"[{cycle_id}] baseline: {'loaded' if baseline else 'NONE — establishing'}")
    try:
        if args.task == "audio":
            result = run_audio_cycle(REPO / args.brief)
    except BudgetExhausted as e:
        ledger.append("RSI_CYCLE", {"cycle_id": cycle_id, "outcome": "budget_exhausted", "error": str(e)}, source_id="rsi")
        print(f"[{cycle_id}] BUDGET EXHAUSTED: {e}")
        return 1
    except Exception as e:
        ledger.append("RSI_CYCLE", {"cycle_id": cycle_id, "outcome": "error", "error": f"{type(e).__name__}: {e}"}, source_id="rsi")
        print(f"[{cycle_id}] ERROR: {type(e).__name__}: {e}")
        return 1

    qc = result["qc"]
    from barrot_agent.creative.production_qc import vocalist_ready_check
    ready, blockers = vocalist_ready_check(qc)
    qc["vocalist_ready"] = ready
    qc["blockers"] = blockers

    if baseline is None:
        save_baseline(qc)
        ledger.append("RSI_CYCLE", {"cycle_id": cycle_id, "task": args.task, "outcome": "baseline_established", "qc": qc}, source_id="rsi")
        print(f"[{cycle_id}] baseline established. ready={ready}, blockers={len(blockers)}")
        return 0

    comparison = compare_audio(baseline, qc)
    ledger.append("RSI_CYCLE", {"cycle_id": cycle_id, "task": args.task, "outcome": comparison["outcome"], "reason": comparison["reason"], "baseline": baseline, "current": qc, "deltas": comparison["deltas"]}, source_id="rsi")

    print(f"[{cycle_id}] outcome={comparison['outcome']} reason={comparison['reason']}")
    print(f"[{cycle_id}] deltas={comparison['deltas']}")
    print(f"[{cycle_id}] ready={ready} blockers={blockers}")

    if comparison["outcome"] == "improved":
        save_baseline(qc)
        print(f"[{cycle_id}] baseline UPDATED")
    return 0 if comparison["outcome"] != "regressed" else 2


if __name__ == "__main__":
    sys.exit(main())
