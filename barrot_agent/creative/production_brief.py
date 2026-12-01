"""Strict, offline brief schema for the creative production pipeline.

A brief is JSON. Validation is deterministic: it reads the file, checks every
field, resolves sample paths, and returns a plain dict. It never renders audio,
calls a model, or touches the network. Unknown keys are rejected so a typo
cannot silently change a render.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

PART_KINDS = ("drums", "bass", "keys", "lead", "fx")
MAX_RENDER_DURATION_SECONDS = 360.0
PART_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}$")
TOP_KEYS = {
    "title", "bpm", "key", "time_signature", "duration_bars", "sections",
    "parts", "reference_family", "seed", "targets",
}
SECTION_KEYS = {"name", "bars"}
PART_KEYS = {"name", "kind", "sample"}
TARGET_KEYS = {"peak_dbfs_max", "lufs_integrated_range"}
KEY_RE = re.compile(r"^([A-G](?:#|b)?) (major|minor)$")


class BriefError(ValueError):
    """A brief is missing, malformed, or internally inconsistent."""


def _exact(obj: dict, allowed: set[str], where: str) -> None:
    extra = sorted(set(obj) - allowed)
    if extra:
        raise BriefError(f"{where}: unknown key(s): {', '.join(extra)}")
    missing = sorted(allowed - set(obj))
    if missing:
        raise BriefError(f"{where}: missing key(s): {', '.join(missing)}")


def _int(value, where: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise BriefError(f"{where}: expected an integer in [{low}, {high}]")
    return value


def _num(value, where: str, low: float, high: float) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise BriefError(f"{where}: expected a finite number in [{low}, {high}]")
    return float(value)


def _text(value, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BriefError(f"{where}: expected a non-empty string")
    return value.strip()


def _resolve_sample(value, root: Path, where: str) -> str | None:
    if value is None:
        return None
    raw = _text(value, where)
    path = Path(raw)
    path = path if path.is_absolute() else root / path
    if not path.is_file():
        raise BriefError(f"{where}: sample does not exist: {path}")
    return str(path.resolve())


def load_brief(path: str | Path, *, root: str | Path | None = None) -> dict:
    """Load and validate one brief; return it with sample paths resolved."""
    source = Path(path)
    if not source.is_file():
        raise BriefError(f"brief does not exist: {source}")
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BriefError(f"brief is not readable JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise BriefError("brief: top level must be an object")

    repo = Path(root).resolve() if root is not None else Path(__file__).resolve().parents[2]
    _exact(data, TOP_KEYS, "brief")
    title = _text(data["title"], "title")
    bpm = _num(data["bpm"], "bpm", 40.0, 220.0)
    key = _text(data["key"], "key")
    match = KEY_RE.match(key)
    if not match:
        raise BriefError("key: expected '<note> major' or '<note> minor', e.g. 'F minor'")
    key = f"{match.group(1)} {match.group(2).lower()}"
    if data["time_signature"] != "4/4":
        raise BriefError("time_signature: only '4/4' is supported")
    bars = _int(data["duration_bars"], "duration_bars", 1, 256)
    duration_seconds = bars * 4.0 * 60.0 / bpm
    if duration_seconds > MAX_RENDER_DURATION_SECONDS:
        raise BriefError(
            f"duration_bars: estimated render duration {duration_seconds:.1f}s exceeds "
            f"the {MAX_RENDER_DURATION_SECONDS:.0f}s resource limit"
        )
    seed = _int(data["seed"], "seed", 0, 2**32 - 1)
    family = _text(data["reference_family"], "reference_family")

    sections = data["sections"]
    if not isinstance(sections, list) or not 1 <= len(sections) <= 64:
        raise BriefError("sections: expected a list of 1..64 sections")
    names: set[str] = set()
    total = 0
    for index, section in enumerate(sections):
        where = f"sections[{index}]"
        if not isinstance(section, dict):
            raise BriefError(f"{where}: expected an object")
        _exact(section, SECTION_KEYS, where)
        name = _text(section["name"], f"{where}.name")
        if name in names:
            raise BriefError(f"{where}.name: duplicate section name: {name}")
        names.add(name)
        total += _int(section["bars"], f"{where}.bars", 1, 256)
    if total != bars:
        raise BriefError(f"sections: bars sum to {total}, duration_bars is {bars}")

    parts = data["parts"]
    if not isinstance(parts, list) or not 1 <= len(parts) <= 16:
        raise BriefError("parts: expected a list of 1..16 parts")
    part_names: set[str] = set()
    kinds: set[str] = set()
    samples: dict[str, str | None] = {}
    for index, part in enumerate(parts):
        where = f"parts[{index}]"
        if not isinstance(part, dict):
            raise BriefError(f"{where}: expected an object")
        _exact(part, PART_KEYS, where)
        name = _text(part["name"], f"{where}.name")
        if name in {".", ".."} or not PART_NAME_RE.fullmatch(name):
            raise BriefError(
                f"{where}.name: must be a safe filename component (letters, digits, "
                "spaces, dots, underscores, and hyphens only; 1..64 characters)"
            )
        if name in part_names:
            raise BriefError(f"{where}.name: duplicate part name: {name}")
        part_names.add(name)
        kind = part["kind"]
        if kind not in PART_KINDS:
            raise BriefError(f"{where}.kind: expected one of {', '.join(PART_KINDS)}")
        if kind in kinds:
            raise BriefError(f"{where}.kind: duplicate kind: {kind}")
        kinds.add(kind)
        samples[name] = _resolve_sample(part["sample"], repo, f"{where}.sample")

    targets = data["targets"]
    if not isinstance(targets, dict):
        raise BriefError("targets: expected an object")
    _exact(targets, TARGET_KEYS, "targets")
    peak = _num(targets["peak_dbfs_max"], "targets.peak_dbfs_max", -24.0, 0.0)
    lufs = targets["lufs_integrated_range"]
    if not isinstance(lufs, list) or len(lufs) != 2:
        raise BriefError("targets.lufs_integrated_range: expected [low, high]")
    low = _num(lufs[0], "targets.lufs_integrated_range[0]", -40.0, 0.0)
    high = _num(lufs[1], "targets.lufs_integrated_range[1]", -40.0, 0.0)
    if not low < high:
        raise BriefError("targets.lufs_integrated_range: low must be below high")

    resolved = dict(data)
    resolved.update(
        title=title,
        bpm=bpm,
        key=key,
        duration_bars=bars,
        seed=seed,
        reference_family=family,
        targets={"peak_dbfs_max": peak, "lufs_integrated_range": [low, high]},
        sections=[{"name": s["name"], "bars": s["bars"]} for s in sections],
        parts=[{"name": p["name"], "kind": p["kind"], "sample": samples[p["name"]]}
               for p in parts],
        resolved_samples=samples,
        brief_path=str(source.resolve()),
    )
    return resolved
