#!/usr/bin/env python3
"""Rank Rung E candidates via assess_audio_improvement."""
import sys, json
from pathlib import Path
sys.path.insert(0, ".")
from barrot_agent.science import audio_quality as AQ

work = Path("results/audio_qc/20261218T173756Z_rung_e_fix")
src = Path("tracks/builds/rsi-20261207T030653Z/final.wav")

if not work.exists():
    print(f"work dir missing: {work}")
    sys.exit(1)

baseline = AQ.analyze_wav(src)
cand_wavs = sorted(work.glob("candidate_*.wav"))
print(f"found {len(cand_wavs)} candidates")

ranked = []
for wav in cand_wavs:
    m = AQ.analyze_wav(wav)
    try:
        imp = AQ.assess_audio_improvement(baseline, m)
    except Exception as e:
        imp = {"error": f"{type(e).__name__}: {e}"}
    print(f"\n{wav.name}:")
    print(f"  rms={m['rms_db']:.3f} peak={m['peak_db']:.3f} phase={m['phase_correlation']:.4f} clip={m['clipping_count']}")
    print(f"  improvement: {imp}")
    ranked.append({"wav": wav.name, "rms_db": m["rms_db"], "peak_db": m["peak_db"],
                   "phase": m["phase_correlation"], "improvement": imp})

def score_of(c):
    imp = c.get("improvement") or {}
    s = imp.get("score", 0)
    return s if isinstance(s, (int, float)) else 0

ranked.sort(key=score_of, reverse=True)
print("\n=== RANKING (by rms delta, then phase preservation) ===")
def _sort_key(c):
    d = (c.get("improvement") or {}).get("deltas") or {}
    return (d.get("rms_db", 0), d.get("phase_correlation", 0))
ranked.sort(key=_sort_key, reverse=True)
for i, c in enumerate(ranked):
    d = (c.get("improvement") or {}).get("deltas") or {}
    print(f"  {i+1}. {c['wav']}  rms_delta={d.get('rms_db','?'):+.2f}  phase_delta={d.get('phase_correlation','?'):+.4f}  passed={(c.get('improvement') or {}).get('passed','?')}")

(work / "ranking.json").write_text(json.dumps({
    "baseline": {k: v for k, v in baseline.items() if isinstance(v, (int, float, str, bool))},
    "ranked": ranked,
}, indent=2, default=str))
print(f"\nranking: {work}/ranking.json")

# F.1: log audio winner to main MMI ledger
if ranked:
    import hashlib as _h
    from barrot_agent.ingestion.mmi_ledger import MMILedger

    def _deltas_of(c):
        return (c.get("improvement") or {}).get("deltas") or {}

    best = max(ranked, key=lambda c: _deltas_of(c).get("rms_db", 0))
    sig = _h.sha256(f"audio_dsp:{best['wav']}".encode()).hexdigest()[:16]
    mmi = MMILedger(Path(".barrot/mmi/execution_ledger.jsonl"))
    mmi.append(
        "EXPERIMENT_PROPOSED",
        {
            "hypothesis_signature": sig,
            "hypothesis": f"Audio DSP: {best['wav']} improves master quality",
            "iv": {"name": "audio_dsp", "levels": ["baseline", best["wav"]]},
            "domain": "audio",
            "source": "rung_e_phase1",
        },
        source_id="rank_rung_e",
    )
    verdict = (
        "SUPPORTED"
        if _deltas_of(best).get("rms_db", 0) > 0
        and (best.get("improvement") or {}).get("passed")
        else "INCONCLUSIVE"
    )
    mmi.append(
        "EXPERIMENT_OUTCOME",
        {
            "hypothesis_signature": sig,
            "verdict": verdict,
            "delta": _deltas_of(best).get("rms_db", 0),
            "n_trials": len(ranked),
        },
        source_id="rank_rung_e",
    )
    print(f"F.1 logged winner={best['wav']} sig={sig} verdict={verdict} ledger_verify={mmi.verify()}")
