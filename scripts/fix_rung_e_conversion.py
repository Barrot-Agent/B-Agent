#!/usr/bin/env python3
"""Rung E fix: diagnose 24→16 scale, retry pipeline, write MEASUREMENT_GATE events."""
import sys, json, time
from pathlib import Path
import numpy as np
sys.path.insert(0, ".")
from barrot_agent.science import audio_quality as AQ
from barrot_agent.science import audio_adapter as AA
from barrot_agent.science import audio_ledger as AL

src = Path("tracks/builds/rsi-20261207T030653Z/final.wav")
samples, sr = AQ.read_wav(src)
absmax = float(np.abs(samples).max())
rms_native = float(np.sqrt(np.mean(samples**2)))
print(f"read_wav: dtype={samples.dtype} shape={samples.shape} absmax={absmax:.3f} rms={rms_native:.4f}")

baseline = AQ.analyze_wav(src)
expected_rms = baseline["rms_db"]
print(f"baseline rms={expected_rms} peak={baseline['peak_db']} phase={baseline['phase_correlation']:.3f}")

ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
work = Path(f"results/audio_qc/{ts}_rung_e_fix")
work.mkdir(parents=True, exist_ok=True)

variants = {
    "raw": samples,
    "norm_2p23": samples / (2**23),
    "norm_absmax": samples / max(absmax, 1e-9),
    "int16_mul32767": (samples * 32767).clip(-32768, 32767).astype(np.int16),
    "int16_div256": (samples / 256).clip(-32768, 32767).astype(np.int16),
}

scored = []
for name, arr in variants.items():
    p = work / f"{name}.wav"
    try:
        AQ.write_wav(p, arr, sr)
        a = AQ.analyze_wav(p)
        rms, peak = a["rms_db"], a["peak_db"]
        err = abs(rms - expected_rms)
        in_band = -24 < rms < -8
        print(f"  {name}: rms={rms:.2f} peak={peak:.2f} err={err:.2f} {'✓IN-BAND' if in_band else '✗'}")
        if in_band:
            scored.append((err, name, p))
    except Exception as e:
        print(f"  {name}: FAIL {type(e).__name__}: {str(e)[:60]}")

if not scored:
    print("no working variant — manual inspection needed"); sys.exit(1)

scored.sort()
_, best_name, best_path = scored[0]
print(f"\nbest variant: {best_name} (err={scored[0][0]:.3f} dB from baseline)")

print(f"\n=== PIPELINE ===")
cands = AA.propose_dsp_candidates(best_path, work)
for i, c in enumerate(cands):
    print(f"  [{i}] transform={c.transform}")
    print(f"      rms={c.rms_db} peak={c.peak_db} phase={c.phase_correlation} passed={c.passed} reasons={c.reasons}")

print("\n=== LEDGER ===")
ledger = AL.AudioQualityLedger(work / "ledger.jsonl")
for c in cands:
    ledger.append(AL.AudioLedgerEvent(
        stream="MEASUREMENT_GATE",
        proposal_hash=c.proposal.proposal_hash,
        proposal_id=c.proposal.proposal_id,
        passed=c.passed,
        metrics={"rms_db": c.rms_db, "peak_db": c.peak_db,
                 "phase_correlation": c.phase_correlation,
                 "clipping_count": c.clipping_count},
        notes="; ".join(c.reasons) if c.reasons else "",
    ))
mg = ledger.read_stream("MEASUREMENT_GATE")
hv = ledger.read_stream("HUMAN_VERDICT")
lj = ledger.read_stream("LLM_JUDGE")
print(f"streams: MG={len(mg)} HV={len(hv)} LJ={len(lj)}")
print(f"isolation: {'✓' if len(hv)==0 and len(lj)==0 and len(mg)>0 else '✗'}")

winners = [c for c in cands if c.passed]
if winners:
    winners.sort(key=lambda c: -(c.phase_correlation or 0))
    print(f"\nWINNERS: {len(winners)} passed. Best phase_corr={winners[0].phase_correlation}")

summary = {
    "ts": ts, "best_variant": best_name, "n_candidates": len(cands),
    "n_passed": sum(1 for c in cands if c.passed),
    "n_ledger_events": len(mg),
    "candidates": [{"transform": str(c.transform), "rms_db": c.rms_db, "peak_db": c.peak_db,
                    "phase": c.phase_correlation, "passed": c.passed, "reasons": c.reasons,
                    "proposal_hash": c.proposal.proposal_hash} for c in cands],
}
(work / "summary.json").write_text(json.dumps(summary, indent=2))
print(f"\nsummary: {work}/summary.json")
