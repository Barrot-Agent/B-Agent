"""Real audio proposals for the RSI loop (TASK_020).

A real proposal renders the brief through the production pipeline with a gain
offset and returns the resulting QC report. It does not evaluate and does not
record; the RSI loop owns those steps.
"""
from __future__ import annotations

import copy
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


def _transpose_note(note: str, semitones: int) -> str:
    names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    flat_map = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}
    k = flat_map.get(note, note)
    if k not in names:
        raise ValueError(f"unrecognized key: {note}")
    return names[(names.index(k) + semitones) % 12]


def _transpose_key(key: str, semitones: int) -> str:
    """Transpose a key like 'C', 'F#', 'Bb', or 'F minor' by N semitones."""
    parts = key.split()
    if len(parts) == 1:
        return _transpose_note(parts[0], semitones)
    if len(parts) == 2:
        note, mode = parts
        return f"{_transpose_note(note, semitones)} {mode}"
    raise ValueError(f"unrecognized key: {key}")


def _mutation(desc: str, fn):
    return {"description": desc, "mutation_fn": fn, "delta_db": 0.0,
            "real_callable": lambda *a, **kw: None}


_KIT_DIR = (Path(__file__).resolve().parents[2]
            / "tracks" / "kits" / "pd")


def _section_extend(brief: dict) -> dict:
    sections = copy.deepcopy(brief["sections"])
    index = 1 if len(sections) >= 3 else 0
    sections[index]["bars"] = int(sections[index]["bars"]) + 4
    return {
        "sections": sections,
        "duration_bars": sum(int(s["bars"]) for s in sections),
    }


def _section_swap(brief: dict) -> dict:
    sections = copy.deepcopy(brief["sections"])
    if len(sections) >= 3:
        sections[1], sections[-2] = sections[-2], sections[1]
    return {"sections": sections}


def _duration_shift(brief: dict, delta: int) -> dict:
    sections = copy.deepcopy(brief["sections"])
    if delta > 0:
        sections[-1]["bars"] = int(sections[-1]["bars"]) + delta
    else:
        remaining = -delta
        for section in reversed(sections):
            room = int(section["bars"]) - 1
            take = min(room, remaining)
            section["bars"] = int(section["bars"]) - take
            remaining -= take
            if remaining == 0:
                break
        if remaining:
            raise ValueError(
                f"cannot remove {-delta} bars without emptying a section")
    return {
        "sections": sections,
        "duration_bars": sum(int(s["bars"]) for s in sections),
    }


def _swap_part_sample(brief: dict, kind: str, filename: str) -> dict:
    parts = copy.deepcopy(brief["parts"])
    target = str(_KIT_DIR / filename)
    for part in parts:
        if part.get("kind") == kind or part.get("name") == kind:
            part["sample"] = target
    return {"parts": parts}


def _bpm_scale(factor: float):
    def mutate(brief: dict) -> dict:
        return {"bpm": brief["bpm"] * factor}
    return mutate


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
    "section_extend": _mutation(
        "extend the first body section by +4 bars",
        _section_extend,
    ),
    "section_swap": _mutation(
        "swap the first and last body sections",
        _section_swap,
    ),
    "duration_plus_8": _mutation(
        "extend total arrangement duration by +8 bars",
        lambda brief: _duration_shift(brief, +8),
    ),
    "duration_minus_8": _mutation(
        "shorten total arrangement duration by -8 bars",
        lambda brief: _duration_shift(brief, -8),
    ),
    "drums_to_conga": _mutation(
        "swap the drums sample to conga_hi_808.wav",
        lambda brief: _swap_part_sample(brief, "drums", "conga_hi_808.wav"),
    ),
    "bass_to_logdrum": _mutation(
        "swap the bass sample to logdrum_G.wav",
        lambda brief: _swap_part_sample(brief, "bass", "logdrum_G.wav"),
    ),
    "keys_to_steelpan": _mutation(
        "swap the keys sample to steelpan_C5.wav",
        lambda brief: _swap_part_sample(brief, "keys", "steelpan_C5.wav"),
    ),
    "lead_to_harp": _mutation(
        "swap the lead sample to harp_F4.wav",
        lambda brief: _swap_part_sample(brief, "lead", "harp_F4.wav"),
    ),
    "fx_to_maraca": _mutation(
        "swap the fx sample to maraca_808.wav",
        lambda brief: _swap_part_sample(brief, "fx", "maraca_808.wav"),
    ),
    "key_up_second": _mutation(
        "transpose key up a major second (+2 semitones)",
        lambda brief: {"key": _transpose_key(brief["key"], +2)},
    ),
    "key_down_fifth": _mutation(
        "transpose key down a perfect fifth (-7 semitones)",
        lambda brief: {"key": _transpose_key(brief["key"], -7)},
    ),
    "bpm_plus_5pct": _mutation(
        "increase tempo by 5%",
        _bpm_scale(1.05),
    ),
    "bpm_minus_5pct": _mutation(
        "decrease tempo by 5%",
        _bpm_scale(0.95),
    ),
    "bpm_plus_20pct": _mutation(
        "increase tempo by 20%",
        _bpm_scale(1.20),
    ),
    "bpm_minus_20pct": _mutation(
        "decrease tempo by 20%",
        _bpm_scale(0.80),
    ),
    "bpm_plus_1pct": _mutation(
        "increase tempo by 1%",
        _bpm_scale(1.01),
    ),
    "bpm_minus_1pct": _mutation(
        "decrease tempo by 1%",
        _bpm_scale(0.99),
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

