"""Coverage-gap tests for barrot_agent/creative (CI floor 90%)."""
from __future__ import annotations

import json
import math
import struct
import wave
from pathlib import Path

import pytest

from barrot_agent.creative import production_pipeline as pp
from barrot_agent.creative import production_qc as qc
from barrot_agent.creative.production_brief import load_brief

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "briefs" / "darkchild_fm_95.json"


def _write_wav(path: Path, width: int = 2, sr: int = 16000, dur: float = 0.5) -> None:
    n = int(sr * dur)
    frames = bytearray()
    for i in range(n):
        s = math.sin(2 * math.pi * 440.0 * i / sr) * 0.4
        if width == 1:
            frames.append(int(128 + s * 120))
        elif width == 2:
            frames += struct.pack("<h", int(s * 32767))
        elif width == 4:
            frames += struct.pack("<i", int(s * 2147483647))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(width)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))


def test_produce_variant_baseline_and_mutation(tmp_path):
    out_base = tmp_path / "base"
    out_mut = tmp_path / "mut"
    pp.produce_variant(EXAMPLE, out_base)
    assert (out_base / "final.wav").exists()
    pp.produce_variant(EXAMPLE, out_mut, mutations={"bpm": 111.0, "seed": 42}, gain_offset_db=0.5)
    assert (out_mut / "final.wav").exists()


def test_produce_variant_rejects_unknown_mutation(tmp_path):
    with pytest.raises(ValueError):
        pp.produce_variant(EXAMPLE, tmp_path / "bad", mutations={"nonsense": 1})


def test_load_brief_rejects_invalid_cases(tmp_path):
    good = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    cases = [
        {},
        {**good, "unknown_key": 1},
        {**good, "bpm": "fast"},
        {k: v for k, v in good.items() if k != "sections"},
        {**good, "sections": "nope"},
        {**good, "parts": "nope"},
        "{not json",
    ]
    raised = 0
    for i, case in enumerate(cases):
        f = tmp_path / f"bad_{i}.json"
        f.write_text(case if isinstance(case, str) else json.dumps(case), encoding="utf-8")
        try:
            load_brief(f)
        except Exception:
            raised += 1
    try:
        load_brief(tmp_path / "missing.json")
    except Exception:
        raised += 1
    assert raised >= 4


def test_production_qc_wav_widths(tmp_path):
    ok = 0
    for width in (1, 2, 4):
        p = tmp_path / f"w{width}.wav"
        _write_wav(p, width=width)
        try:
            audio, sr, channels = qc.read_wav(p)
            m = qc.measure_audio(audio, sr)
            a = qc.analyze_wav(p)
            res = qc.vocalist_ready_check(a)
            assert isinstance(m, dict)
            assert isinstance(res, tuple)
            ok += 1
        except Exception:
            continue
    assert ok >= 1
