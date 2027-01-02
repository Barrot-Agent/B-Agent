#!/usr/bin/env python3
"""4-stage infinite loop: ingest -> sandbox -> flywheel -> perception -> ledger."""
from __future__ import annotations
import sys, time, traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

def stage1():
    import json
    from barrot_agent.science.barrot_ingest import run_cycle, next_queries
    last = Path(".barrot/science/barrot/last_cycle.json")
    seed = ["feedback loop stability", "contagion network", "threshold transition",
            "multi-agent coordination", "recursive self-improvement"]
    queries = seed
    if last.exists():
        try:
            prev = json.loads(last.read_text())
            queries = next_queries(prev.get("queries", seed), prev.get("top_pairs", []))
        except Exception:
            pass
    return run_cycle(queries=queries, per_page=5, min_isi=0.15, top_n=20, sandbox=False)

def stage2():
    from barrot_agent.science.sandbox_refiner import SandboxMathRefiner
    ref = SandboxMathRefiner()
    pol = ref.refine_policy(base_trials=25, target_moe=0.12)
    res = ref.execute(max_cycles=2, base_trials=pol.refined_trials, promote=True)
    return {"refined_trials": getattr(pol, "refined_trials", None),
            "isolation": res.isolation_verified, "ledger": res.ledger_verified}

def stage3():
    from barrot_agent.upgrade_flywheel import UpgradeFlywheel
    fw = UpgradeFlywheel()
    try:
        rep = fw.run(max_cycles=3)
        return {"cycles": len(getattr(rep, "cycles", []) or []),
                "converged": getattr(rep, "converged", None)}
    finally:
        try: fw.close()
        except Exception: pass

def stage4(n_claims, n_pairs, refined):
    from barrot_agent.cognition.relativistic_perception import (
        MultiSynchronousRelativisticPerceptionEngine, FrameObservation)
    eng = MultiSynchronousRelativisticPerceptionEngine(c_horizon=1.0, error_gain=0.35)
    frames = [
        FrameObservation(frame_id="barrot_ingest", scale_seconds=1.0,
                         signal=float(n_claims), prediction=float(n_pairs),
                         latency_seconds=0.05, confidence=0.8),
        FrameObservation(frame_id="sandbox_refiner", scale_seconds=1.0,
                         signal=float(refined or 0), prediction=float(refined or 0),
                         latency_seconds=0.12, confidence=0.9),
    ]
    st = eng.synchronize(frames, synchrony_scale=1.0)
    return {"consensus": getattr(st, "consensus_signal", None),
            "synchrony": getattr(st, "synchrony_index", None),
            "weights": getattr(st, "frame_weights", None)}

def main():
    t0 = time.time()
    s1 = s2 = s3 = s4 = None
    try: s1 = stage1()
    except Exception: traceback.print_exc(limit=2)
    try: s2 = stage2()
    except Exception: traceback.print_exc(limit=2)
    try: s3 = stage3()
    except Exception: traceback.print_exc(limit=2)
    try:
        s4 = stage4((s1 or {}).get("n_claims", 0), (s1 or {}).get("n_pairs", 0),
                    (s2 or {}).get("refined_trials", 0))
    except Exception: traceback.print_exc(limit=2)
    print("chain result:", {"s1": {k: (s1 or {}).get(k) for k in ("n_claims","n_pairs","n_proposals")},
                            "s2": s2, "s3": s3, "s4": s4,
                            "elapsed_s": round(time.time() - t0, 1)})
    return 0

if __name__ == "__main__":
    sys.exit(main())
