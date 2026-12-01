"""Tests for the brief-driven production pipeline (TASK_008)."""
from __future__ import annotations

import json
import wave
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

from barrot_agent.creative import production_brief, production_pipeline, production_qc

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "briefs" / "darkchild_fm_95.json"


def _brief(path: Path, **overrides) -> Path:
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data.update(overrides)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _small(tmp_path: Path, *, bars: int = 2) -> Path:
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data.update(
        title="Small Brief",
        duration_bars=bars,
        sections=[{"name": "intro", "bars": 1}, {"name": "hook", "bars": bars - 1}],
        parts=[
            {"name": "drums", "kind": "drums", "sample": {
                "kick": "tracks/kits/pd/kick_808.wav",
                "snare": "tracks/kits/pd/snare_808.wav",
                "hihat": "tracks/kits/pd/hihat_closed_808.wav",
            }},
            {"name": "bass", "kind": "bass", "sample": "tracks/kits/pd/squelch_F1.wav", "sample_root_note": 29},
            {"name": "keys", "kind": "keys", "sample": "tracks/kits/pd/harp_F4.wav", "sample_root_note": 65},
        ],
    )
    target = tmp_path / "brief.json"
    target.write_text(json.dumps(data), encoding="utf-8")
    return target


# ------------------------------------------------------------------ brief
def test_example_brief_resolves_required_fields():
    brief = production_brief.load_brief(EXAMPLE)
    assert brief["title"] == "90s R&B Groove FM 95"
    assert brief["reference_family"] == "90s-rnb-syncopated-groove"
    assert brief["bpm"] == 95.0
    assert brief["key"] == "F minor"
    assert brief["time_signature"] == "4/4"
    assert brief["duration_bars"] == 32
    assert sum(section["bars"] for section in brief["sections"]) == 32
    assert [part["kind"] for part in brief["parts"]] == ["drums", "bass", "keys", "lead", "fx"]
    for part in brief["parts"]:
        sample = part["sample"]
        paths = sample.values() if isinstance(sample, dict) else [sample]
        assert all(Path(sample_path).is_file() for sample_path in paths)
        assert all(Path(sample_path).is_absolute() for sample_path in paths)


def test_brief_rejects_unknown_top_level_key(tmp_path):
    path = _brief(tmp_path / "bad.json", surprise=1)
    with pytest.raises(production_brief.BriefError, match="unknown key"):
        production_brief.load_brief(path)


def test_brief_rejects_unknown_part_key(tmp_path):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["parts"][0]["colour"] = "warm"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(production_brief.BriefError, match="unknown key"):
        production_brief.load_brief(path)


def test_brief_rejects_section_sum_mismatch(tmp_path):
    path = _brief(tmp_path / "bad.json", duration_bars=33)
    with pytest.raises(production_brief.BriefError, match="bars sum to 32"):
        production_brief.load_brief(path)


def test_brief_rejects_missing_sample_path(tmp_path):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["parts"][0]["sample"] = "tracks/kits/pd/does_not_exist.wav"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(production_brief.BriefError, match="does not exist"):
        production_brief.load_brief(path)


def test_brief_rejects_missing_required_field(tmp_path):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    del data["targets"]
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(production_brief.BriefError, match="missing key"):
        production_brief.load_brief(path)


def test_brief_rejects_unsupported_key(tmp_path):
    path = _brief(tmp_path / "bad.json", key="H minor")
    with pytest.raises(production_brief.BriefError, match="expected '<note> major'"):
        production_brief.load_brief(path)


@pytest.mark.parametrize("unsafe_name", ["../outside", "..\\outside", "..", "C:outside"])
def test_brief_rejects_unsafe_part_filename(tmp_path, unsafe_name):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["parts"][0]["name"] = unsafe_name
    path = tmp_path / "unsafe.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(production_brief.BriefError, match="safe filename component"):
        production_brief.load_brief(path)


def test_brief_rejects_render_duration_over_resource_limit(tmp_path):
    path = _brief(
        tmp_path / "too-long.json",
        bpm=40.0,
        duration_bars=64,
        sections=[{"name": "long", "bars": 64}],
    )
    with pytest.raises(production_brief.BriefError, match="resource limit"):
        production_brief.load_brief(path)

# --------------------------------------------------------------------- qc
def test_qc_measures_a_known_sine():
    rate = 48000
    t = np.arange(rate) / rate
    mono = 0.5 * np.sin(2 * np.pi * 440.0 * t)
    audio = np.stack([mono, mono], axis=1)
    report = production_qc.measure_audio(audio, rate)
    assert report["peak_dbfs"] == pytest.approx(-6.021, abs=0.01)
    assert report["rms_dbfs"] == pytest.approx(-9.031, abs=0.01)
    assert report["dc_offset"] == pytest.approx(0.0, abs=1e-4)
    assert report["phase_correlation"] == pytest.approx(1.0, abs=1e-4)
    assert report["clipping_count"] == 0
    assert report["duration"] == pytest.approx(1.0)
    assert report["duration_seconds"] == pytest.approx(1.0)


def test_qc_detects_clipping_dc_and_inverted_phase():
    rate = 8000
    mono = np.full(rate, 0.25)
    mono[:10] = 1.0
    audio = np.stack([mono, -mono], axis=1)
    report = production_qc.measure_audio(audio, rate)
    assert report["clipping_count"] == 20  # both channels carry the 10 full-scale samples
    assert report["phase_correlation"] == pytest.approx(-1.0, abs=1e-6)
    assert report["peak_dbfs"] == pytest.approx(0.0, abs=0.01)


def test_qc_reads_a_24bit_stereo_wav(tmp_path):
    audio = np.zeros((1000, 2), dtype=np.float64)
    audio[:, 0] = 0.25
    audio[:, 1] = 0.25
    path = tmp_path / "probe.wav"
    production_pipeline._write_wav(path, audio)
    report = production_qc.analyze_wav(path)
    assert report["bit_depth"] == 24
    assert report["channels"] == 2
    assert report["sr"] == production_pipeline.SR
    assert report["peak_dbfs"] == pytest.approx(-12.04, abs=0.02)
    assert report["duration_seconds"] == pytest.approx(1000 / production_pipeline.SR, abs=1e-6)


# ---------------------------------------------------------------- pipeline
def test_pipeline_produces_every_artifact(tmp_path):
    brief = _small(tmp_path)
    out = tmp_path / "build"
    result = production_pipeline.produce(brief, out)

    for name in ("final.wav", "instrumental.wav", "arrangement.json",
                 "qc_report.json", "sample_receipts.json", "brief_resolved.json", "README.md"):
        assert (out / name).is_file(), name
    stems = sorted(path.name for path in (out / "stems").glob("*.wav"))
    assert stems == ["bass.wav", "drums.wav", "keys.wav"]
    midi = sorted(path.name for path in (out / "midi").glob("*.mid"))
    assert midi == ["bass.mid", "drums.mid", "keys.mid"]

    qc = json.loads((out / "qc_report.json").read_text(encoding="utf-8"))
    for key in ("peak_dbfs", "true_peak_dbtp", "rms_dbfs", "dc_offset",
                "phase_correlation", "clipping_count", "duration", "duration_seconds",
                "sr", "bit_depth"):
        assert key in qc, key
    assert qc["clipping_count"] == 0
    assert qc["bit_depth"] == 24
    assert qc["sr"] == production_pipeline.SR
    assert qc["within_peak_target"] is True
    assert qc["peak_dbfs"] <= qc["peak_target_dbfs_max"]
    assert qc["mix_stage"] == "premaster"
    assert qc["mastering_applied"] is False
    assert qc["lufs_target_evaluated"] is False
    assert qc["premaster_peak_dbfs_max"] == production_pipeline.PREMASTER_PEAK_DBFS_MAX
    assert qc["premaster_peak_dbfs"] <= production_pipeline.PREMASTER_PEAK_DBFS_MAX
    assert qc["premaster_true_peak_dbtp"] <= production_pipeline.PREMASTER_PEAK_DBFS_MAX
    instrumental_qc = production_qc.analyze_wav(out / "instrumental.wav")
    assert instrumental_qc["peak_dbfs"] <= production_pipeline.PREMASTER_PEAK_DBFS_MAX

    arrangement = json.loads((out / "arrangement.json").read_text(encoding="utf-8"))
    assert [section["start_bar"] for section in arrangement["sections"]] == [1, 2]
    assert sum(section["bars"] for section in arrangement["sections"]) == 2
    assert arrangement["title"] == "Small Brief"
    assert arrangement["mix_stage"] == "premaster"
    assert arrangement["mastering_applied"] is False
    readme = (out / "README.md").read_text(encoding="utf-8").lower()
    assert "premaster" in readme
    assert "mastering: not applied" in readme
    assert result["qc"]["duration_seconds"] == pytest.approx(
        arrangement["duration_seconds"], abs=1e-5)

    resolved = json.loads((out / "brief_resolved.json").read_text(encoding="utf-8"))
    assert resolved["title"] == "Small Brief"
    assert resolved["seed"] == 9501
    assert "Small Brief" in (out / "README.md").read_text(encoding="utf-8")


def test_brief_rejects_sample_map_for_pitched_part(tmp_path):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["parts"][1]["sample"] = {"kick": "tracks/kits/pd/kick_808.wav"}
    path = tmp_path / "bad-map.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(production_brief.BriefError, match="only supported for drums"):
        production_brief.load_brief(path)


def test_pipeline_uses_resolved_samples_and_records_rights(monkeypatch, tmp_path):
    brief = _small(tmp_path)
    monkeypatch.setattr(
        production_pipeline,
        "_render",
        lambda *args, **kwargs: pytest.fail("sample-backed parts must not silently use the synth"),
    )
    out = tmp_path / "sampled-build"
    production_pipeline.produce(brief, out)
    receipts = json.loads((out / "sample_receipts.json").read_text(encoding="utf-8"))
    assert receipts["rights_status"] == "UNVERIFIED"
    assert receipts["commercial_use"] == "NOT_CLEARED"
    assert len(receipts["samples"]) == 5
    assert {item["role"] for item in receipts["samples"] if item["part"] == "drums"} == {
        "kick", "snare", "hihat"
    }
    assert all(item["sha256"] and item["size_bytes"] > 0 for item in receipts["samples"])
    assert all(
        item["rights_status"] == "UNVERIFIED_INTERNAL_EVALUATION_ONLY"
        for item in receipts["samples"]
    )
    assert all(item["sample_rate"] > 0 and item["channels"] in (1, 2) for item in receipts["samples"])



def test_synth_fallback_covers_drums_lead_and_fx(tmp_path):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data.update(
        title="Synth Fallback Probe",
        duration_bars=2,
        sections=[{"name": "hook", "bars": 2}],
        parts=[
            {"name": "drums", "kind": "drums", "sample": None},
            {"name": "lead", "kind": "lead", "sample": None},
            {"name": "fx", "kind": "fx", "sample": None},
        ],
    )
    brief = tmp_path / "synth-fallback.json"
    brief.write_text(json.dumps(data), encoding="utf-8")
    out = tmp_path / "synth-fallback-build"
    production_pipeline.produce(brief, out)
    receipts = json.loads((out / "sample_receipts.json").read_text(encoding="utf-8"))
    assert receipts["samples"] == []
    for name in ("drums", "lead", "fx"):
        audio, _, _ = production_qc.read_wav(out / "stems" / f"{name}.wav")
        assert float(np.max(np.abs(audio))) > 0.0


@pytest.mark.parametrize(
    ("part_index", "sample_value", "root_note", "message"),
    [
        (0, None, 60, "drum samples are one-shots"),
        (1, None, 60, "requires a sample path"),
        (1, "tracks/kits/pd/squelch_F1.wav", 128, "expected an integer in"),
    ],
)
def test_brief_rejects_invalid_sample_root_note(
    tmp_path, part_index, sample_value, root_note, message
):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["parts"][part_index]["sample"] = sample_value
    data["parts"][part_index]["sample_root_note"] = root_note
    path = tmp_path / "bad-root-note.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(production_brief.BriefError, match=message):
        production_brief.load_brief(path)


@pytest.mark.parametrize(
    ("sample_map", "message"),
    [
        ({}, "must not be empty"),
        ({"tom": "tracks/kits/pd/kick_808.wav"}, "unknown drum sample role"),
    ],
)
def test_brief_rejects_invalid_drum_sample_map(tmp_path, sample_map, message):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["parts"][0]["sample"] = sample_map
    path = tmp_path / "bad-drum-map.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(production_brief.BriefError, match=message):
        production_brief.load_brief(path)


def test_sample_receipts_mark_external_samples_unverified(tmp_path):
    sample_path = tmp_path / "caller-sample.wav"
    production_pipeline._write_wav(sample_path, np.full((128, 2), 0.1))
    receipts = production_pipeline._sample_receipts({
        "parts": [{"name": "user-part", "sample": str(sample_path)}]
    })
    assert len(receipts) == 1
    assert receipts[0]["rights_status"] == "CALLER_SUPPLIED_UNVERIFIED"
    assert receipts[0]["sha256"]
    assert "does not establish ownership or license" in receipts[0]["rights_note"]


def test_sampled_renderer_falls_back_for_unmapped_drum_role(monkeypatch):
    import types

    frames = 128
    expected = np.full((frames, 2), 0.125)
    monkeypatch.setattr(
        production_pipeline, "_render",
        lambda *args, **kwargs: expected.copy(),
    )
    rendered = production_pipeline._render_sampled(
        "drums",
        [{"instrument": "snare", "beat": 0.0, "velocity": 100, "pitch": 38}],
        frames, 120.0, types.SimpleNamespace(PAN={38: 0.0}),
        {"kick": "not-read-because-this-role-is-unmapped.wav"},
    )
    assert np.allclose(rendered, expected)


def test_sampled_renderer_duplicates_mono_wav_to_stereo(tmp_path):
    import types

    path = tmp_path / "mono.wav"
    mono = (np.sin(np.linspace(0, 2 * np.pi, 256)) * 12000).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(production_pipeline.SR)
        handle.writeframes(mono.tobytes())
    rendered = production_pipeline._render_sampled(
        "keys",
        [{"instrument": "keys", "beat": 0.0, "velocity": 127, "pitch": 65}],
        512, 120.0, types.SimpleNamespace(), str(path), 65,
    )
    assert rendered.shape == (512, 2)
    assert float(np.max(np.abs(rendered))) > 0.0


@pytest.mark.parametrize("channels", [0, 3])
def test_sampled_renderer_rejects_empty_or_multichannel_wav(tmp_path, channels):
    import types

    path = tmp_path / f"invalid-{channels}.wav"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2 if channels == 0 else channels)
        handle.setsampwidth(2)
        handle.setframerate(production_pipeline.SR)
        handle.writeframes(b"")
        if channels != 0:
            handle.writeframes(np.zeros((32, channels), dtype="<i2").tobytes())
    with pytest.raises(ValueError, match="no audio" if channels == 0 else "mono or stereo"):
        production_pipeline._render_sampled(
            "keys",
            [{"instrument": "keys", "beat": 0.0, "velocity": 100, "pitch": 60}],
            512, 120.0, types.SimpleNamespace(), str(path),
        )

def test_pipeline_writes_24bit_stereo_pcm(tmp_path):
    out = tmp_path / "build"
    production_pipeline.produce(_small(tmp_path), out)
    with wave.open(str(out / "final.wav"), "rb") as handle:
        assert handle.getnchannels() == 2
        assert handle.getsampwidth() == 3
        assert handle.getframerate() == production_pipeline.SR
        assert handle.getnframes() > 0


def test_pipeline_refuses_a_non_empty_output_directory(tmp_path):
    brief = _small(tmp_path)
    out = tmp_path / "build"
    out.mkdir()
    (out / "keep.txt").write_text("do not clobber", encoding="utf-8")
    with pytest.raises(FileExistsError):
        production_pipeline.produce(brief, out)
    assert (out / "keep.txt").read_text(encoding="utf-8") == "do not clobber"


def test_pipeline_cli_returns_zero_and_reports(tmp_path, capsys):
    brief = _small(tmp_path)
    out = tmp_path / "cli-build"
    assert production_pipeline.main(["--brief", str(brief), "--output", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "peak=" in printed
    assert "duration=" in printed
    assert (out / "final.wav").is_file()


def test_pipeline_cli_rejects_a_bad_brief(tmp_path, capsys):
    path = _brief(tmp_path / "bad.json", duration_bars=99)
    assert production_pipeline.main(["--brief", str(path), "--output", str(tmp_path / "x")]) == 2
    assert "production_pipeline:" in capsys.readouterr().err
