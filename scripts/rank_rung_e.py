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
