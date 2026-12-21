"""Real audio proposals for the RSI loop (TASK_020).

A real proposal renders the brief through the production pipeline with a gain
offset and returns the resulting QC report. It does not evaluate and does not
record; the RSI loop owns those steps.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

__all__ = ["REAL_PROPOSALS", "propose_gain_offset"]

RealCallable = Callable[[dict, Path, Path], dict]


def _production_produce():
    """Import lazily so this module never pulls in the audio stack on import."""
    from barrot_agent.creative.production_pipeline import produce
    return produce


def propose_gain_offset(current_qc: dict, delta_db: float, brief_path: Path,
                        workspace: Path) -> dict:
    """Render ``brief_path`` at ``delta_db`` and return the new QC report.

    ``current_qc`` is accepted for the uniform real-callable signature; the
    render is driven by the brief and the offset only. No evaluation or ledger
    write happens here.
    """
    root = Path(workspace)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    label = f"{delta_db:+g}db".replace("+", "plus").replace("-", "minus")
    out = root / "tracks" / "builds" / (
        f"rsi-proposal-{stamp}-{label}-{uuid.uuid4().hex[:8]}")
    _production_produce()(Path(brief_path), out, gain_offset_db=float(delta_db))
    return json.loads((out / "qc_report.json").read_text(encoding="utf-8"))


def _offset(delta_db: float) -> RealCallable:
    def call(current_qc: dict, brief_path: Path, workspace: Path) -> dict:
        return propose_gain_offset(current_qc, delta_db, brief_path, workspace)
    return call


REAL_PROPOSALS: dict[str, dict] = {
    "boost_3db": {
        "delta_db": 3.0,
        "description": "increase mix gain by 3 dB",
        "real_callable": _offset(3.0),
    },
    "boost_1_5db": {
        "delta_db": 1.5,
        "description": "increase mix gain by 1.5 dB",
        "real_callable": _offset(1.5),
    },
    "cut_3db": {
        "delta_db": -3.0,
        "description": "decrease mix gain by 3 dB",
        "real_callable": _offset(-3.0),
    },
    "gain_db": {
        "delta_db": 1.5,
        "description": "adjust master gain_db by +1.5 dB",
        "real_callable": _offset(1.5),
    },
    "cut_1_5db": {
        "delta_db": -1.5,
        "description": "adjust master gain_db by -1.5 dB",
        "real_callable": _offset(-1.5),
    },
}


def _transpose_key(key: str, semitones: int) -> str:
    """Transpose a key name like 'C', 'F#', 'Bb' by N semitones."""
    names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    flat_map = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}
    k = flat_map.get(key, key)
    if k not in names:
        raise ValueError(f"unrecognized key: {key}")
    idx = (names.index(k) + semitones) % 12
    return names[idx]


def _mutation(desc: str, fn):
    return {"description": desc, "mutation_fn": fn, "delta_db": 0.0,
            "real_callable": lambda *a, **kw: None}


REAL_PROPOSALS.update({
    "bpm_up_10pct": _mutation(
        "increase tempo by 10%",
        lambda brief: {"bpm": brief["bpm"] * 1.10},
    ),
    "bpm_down_10pct": _mutation(
        "decrease tempo by 10%",
        lambda brief: {"bpm": brief["bpm"] * 0.90},
    ),
    "key_up_fifth": _mutation(
        "transpose to the dominant (+7 semitones)",
        lambda brief: {"key": _transpose_key(brief["key"], +7)},
    ),
    "seed_variation": _mutation(
        "change the RNG seed for a different melodic realization",
        lambda brief: {"seed": brief["seed"] + 1},
    ),
})

def latest_brief_path(root: Path) -> Path:
    """Latest non-variant tracks/builds/*/brief_resolved.json by mtime."""
    all_builds = list((Path(root) / "tracks" / "builds").glob("*/brief_resolved.json"))
    base_builds = [p for p in all_builds if not p.parent.name.startswith("composition-")]
    pool = base_builds or all_builds
    if not pool:
        raise FileNotFoundError("no tracks/builds/*/brief_resolved.json found")
    return max(pool, key=lambda p: p.stat().st_mtime)

