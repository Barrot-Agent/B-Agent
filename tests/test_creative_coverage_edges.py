"""Deterministic edge coverage for creative subsystems and their fail-closed paths."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
np = pytest.importorskip("numpy")

from barrot_agent.creative import musical_dna, production_brief, production_pipeline, production_qc

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "briefs" / "darkchild_fm_95.json"


def _manifest(events=None, instruments=("keys", "pad")):
    if events is None:
        events = (
            musical_dna.MusicalEvent("keys", "harmony", 0.5, 0.25, 120, 60),
            musical_dna.MusicalEvent("pad", "texture", 1.0, 0.5, 80, 48),
        )
    return musical_dna.MusicalManifest(
        bpm=120.0,
        beats_per_bar=4,
        scale="C minor",
        instruments=tuple(instruments),
        events=tuple(events),
        sections=(musical_dna.MusicalSection("intro", 1, 2, 0.3),),
    )


def test_musical_dna_validation_edges():
    with pytest.raises(ValueError, match="instrument and role"):
        musical_dna.MusicalEvent("", "kick", 0, 1)
    with pytest.raises(ValueError, match="beat"):
        musical_dna.MusicalEvent("keys", "pad", float("nan"), 1)
    with pytest.raises(ValueError, match="duration"):
        musical_dna.MusicalEvent("keys", "pad", 0, 0)
    with pytest.raises(ValueError, match="velocity"):
        musical_dna.MusicalEvent("keys", "pad", 0, 1, 0)
    with pytest.raises(ValueError, match="MIDI note"):
        musical_dna.MusicalEvent("keys", "pad", 0, 1, 90, 128)
    with pytest.raises(ValueError, match="section name"):
        musical_dna.MusicalSection("", 1, 1)
    with pytest.raises(ValueError, match="energy"):
        musical_dna.MusicalSection("intro", 1, 1, 1.5)
    with pytest.raises(ValueError, match="bpm"):
        musical_dna.MusicalManifest(10, 4, "C minor", ("keys",), (), ())
    with pytest.raises(ValueError, match="beats_per_bar"):
        musical_dna.MusicalManifest(120, 0, "C minor", ("keys",), (), ())
    with pytest.raises(ValueError, match="scale"):
        musical_dna.MusicalManifest(120, 4, " ", ("keys",), (), ())
    with pytest.raises(ValueError, match="at least one instrument"):
        musical_dna.MusicalManifest(120, 4, "C minor", (), (), ())
    with pytest.raises(ValueError, match="every event instrument"):
        musical_dna.MusicalManifest(120, 4, "C minor", ("keys",), (musical_dna.MusicalEvent("pad", "texture", 0, 1),), ())
    with pytest.raises(ValueError, match="phase shift"):
        musical_dna.Transmutation(phase_shift_beats=float("inf"))
    with pytest.raises(ValueError, match="duration_scale"):
        musical_dna.Transmutation(duration_scale=5)
    with pytest.raises(ValueError, match="swing"):
        musical_dna.Transmutation(swing=0.5)
    with pytest.raises(ValueError, match="velocity_scale"):
        musical_dna.Transmutation(velocity_scale=2)


def test_transmute_and_evaluate_transmutation_branches():
    source = _manifest()
    changed = musical_dna.transmute(
        source,
        musical_dna.Transmutation(
            phase_shift_beats=0.0,
            duration_scale=2.0,
            swing=0.1,
            velocity_scale=1.5,
        ),
    )
    assert changed.provenance == "abstract_transmutation"
    assert changed.events[0].beat == pytest.approx(0.6)
    assert changed.events[0].duration == pytest.approx(0.5)
    assert changed.events[0].velocity == 127
    assert len(changed.events) == len(source.events)
    passed = musical_dna.evaluate_transmutation(source, changed)
    assert passed.passed is True
    unchanged = musical_dna.evaluate_transmutation(source, source)
    assert unchanged.passed is False
    assert "minimum novelty" in unchanged.reasons[0]
    empty = _manifest(events=())
    rejected_empty = musical_dna.evaluate_transmutation(source, empty)
    assert rejected_empty.passed is False
    assert "Candidate contains no events" in rejected_empty.reasons
    wrong_inventory = _manifest(instruments=("keys", "pad", "bass"))
    rejected_inventory = musical_dna.evaluate_transmutation(source, wrong_inventory)
    assert rejected_inventory.passed is False
    assert "Musical inventory" in rejected_inventory.reasons[0]
    assert musical_dna.transmute(empty, musical_dna.Transmutation()) is empty


def test_recursive_creative_memory_retains_and_promotes_evidence(tmp_path):
    path = tmp_path / "memory" / "attempts.jsonl"
    memory = musical_dna.RecursiveCreativeMemory(path)
    assert memory.read_all() == []
    assert memory.verified_lessons() == []
    assert memory.recommend_settings() == musical_dna.Transmutation()
    path.parent.mkdir(parents=True)
    path.write_text("not-json\n[]\n", encoding="utf-8")
    assert memory.read_all() == []
    settings = musical_dna.Transmutation(phase_shift_beats=0.125)
    good = musical_dna.Evaluation(True, 0.9, 0.8, 1.0)
    bad = musical_dna.Evaluation(False, 0.2, 0.0, 0.0, ("failed",))
    promoted = memory.record_attempt(
        source_fingerprint="source", output_fingerprint="out1", settings=settings,
        evaluation=good, user_feedback="approved", lesson="Keep the swung offbeat.",
    )
    rejected = memory.record_attempt(
        source_fingerprint="source", output_fingerprint="out2", settings=settings,
        evaluation=bad, user_feedback="approved", lesson="Do not promote this.",
    )
    assert promoted["lesson_promoted"] is True
    assert rejected["lesson_promoted"] is False
    assert len(memory.verified_lessons()) == 1
    assert memory.recommend_settings() == settings
    composition = memory.record_composition_attempt(
        source_fingerprint="source", output_fingerprint="composition",
        settings={"swing": 0.1}, evaluation=good,
    )
    with pytest.raises(KeyError, match="unknown composition attempt"):
        memory.record_composition_feedback("missing", feedback="approved")
    feedback = memory.record_composition_feedback(
        composition["attempt_id"], feedback="approved", lesson="Retain the groove."
    )
    assert feedback["lesson_promoted"] is True
    assert memory.recommend_composition_settings() == {"swing": 0.1}
    assert memory.verified_composition_lessons()[0]["lesson"] == "Retain the groove."


def _brief_data():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def _write_brief(tmp_path, data, name="brief.json"):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "mutation, message",
    [
        (lambda d: d.update(title=" "), "non-empty string"),
        (lambda d: d.update(bpm=float("nan")), "finite number"),
        (lambda d: d.update(seed=True), "integer"),
        (lambda d: d.update(time_signature="3/4"), "only '4/4'"),
        (lambda d: d.update(sections="bad"), "list of 1..64"),
        (lambda d: d.update(parts="bad"), "list of 1..16"),
        (lambda d: d["targets"].update(peak_dbfs_max=-30), "finite number"),
    ],
)
def test_brief_rejects_invalid_types_and_ranges(tmp_path, mutation, message):
    data = _brief_data()
    mutation(data)
    with pytest.raises(production_brief.BriefError, match=message):
        production_brief.load_brief(_write_brief(tmp_path, data))


def test_brief_handles_null_samples_and_malformed_files(tmp_path):
    data = _brief_data()
    for part in data["parts"]:
        part["sample"] = None
        part.pop("sample_root_note", None)
    loaded = production_brief.load_brief(_write_brief(tmp_path, data), root=tmp_path)
    assert all(value is None for value in loaded["resolved_samples"].values())
    with pytest.raises(production_brief.BriefError, match="does not exist"):
        production_brief.load_brief(tmp_path / "missing.json")
    malformed = tmp_path / "malformed.json"
    malformed.write_text("{bad", encoding="utf-8")
    with pytest.raises(production_brief.BriefError, match="not readable JSON"):
        production_brief.load_brief(malformed)
    non_object = _write_brief(tmp_path, [], "list.json")
    with pytest.raises(production_brief.BriefError, match="top level must be an object"):
        production_brief.load_brief(non_object)


def test_production_qc_pcm_and_validation_edges():
    four_byte = np.asarray([-2147483648, 0, 2147483647], dtype="<i4").tobytes()
    decoded = production_qc._decode(four_byte, 4)
    assert decoded[0] == pytest.approx(-1.0)
    assert decoded[-1] < 1.0
    with pytest.raises(ValueError, match="unsupported PCM width"):
        production_qc._decode(b"x", 1)
    with pytest.raises(ValueError, match="shaped"):
        production_qc.measure_audio(np.asarray([1.0]), 48000)
    with pytest.raises(ValueError, match="sample_rate"):
        production_qc.measure_audio(np.zeros((2, 2)), 0)
    empty = production_qc.measure_audio(np.zeros((0, 2)), 48000)
    assert empty["duration_seconds"] == 0.0
    assert empty["peak_dbfs"] == production_qc.SILENCE_DBFS
    assert production_qc._phase_correlation(np.ones((4, 1))) == 1.0
    assert production_qc._phase_correlation(np.ones((4, 2))) == 1.0
    ready, blockers = production_qc.vocalist_ready_check({
        "peak_dbfs": 0.0,
        "true_peak_dbtp": 0.0,
        "clipping_count": 2,
        "phase_correlation": -1.0,
        "rms_dbfs": -30.0,
        "dc_offset": 0.1,
        "duration_seconds": 10.0,
        "stem_peak_dbfs": {"silent": -90.0},
    })
    assert ready is False
    assert len(blockers) == 8


def test_read_wav_rejects_invalid_channel_and_frame_layout(tmp_path):
    class FakeWave:
        def __init__(self, channels, width, raw):
            self.channels, self.width, self.raw = channels, width, raw
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def getnchannels(self): return self.channels
        def getsampwidth(self): return self.width
        def getframerate(self): return 44100
        def getnframes(self): return 1
        def readframes(self, count): return self.raw

    with patch.object(production_qc.wave, "open", return_value=FakeWave(0, 2, b"")):
        with pytest.raises(ValueError, match="no channels"):
            production_qc.read_wav(tmp_path / "none.wav")
    with patch.object(production_qc.wave, "open", return_value=FakeWave(2, 2, b"\x00\x00")):
        with pytest.raises(ValueError, match="whole number of frames"):
            production_qc.read_wav(tmp_path / "partial.wav")


def test_production_pipeline_helper_edges(capsys):
    assert production_pipeline._energy("intro") == 0.30
    assert production_pipeline._energy("chorus") == 0.85
    assert production_pipeline._energy("drop") == 0.60
    assert production_pipeline._energy("verse") == 0.55
    assert production_pipeline._energy("unknown") == 0.50
    sections = production_pipeline._sections({"sections": [
        {"name": "intro", "bars": 2}, {"name": "hook", "bars": 1}
    ]})
    assert [item["start_bar"] for item in sections] == [1, 3]
    assert production_pipeline._gm_to_role(36) == "kick"
    assert production_pipeline._gm_to_role(127) is None
    engine = SimpleNamespace(PAN={36: -0.5})
    assert production_pipeline._pan("drums", 36, engine) == -0.5
    assert production_pipeline._pan("keys", 60, engine) == -0.2
    loud = np.ones((600, 2), dtype=np.float64)
    compressed = production_pipeline._compress(loud)
    assert np.max(np.abs(compressed)) < 1.0
    brief = {"bpm": 120.0, "key": "C minor"}
    fake_engine = SimpleNamespace(
        MAJOR=(0, 2, 4, 5, 7, 9, 11), MINOR=(0, 2, 3, 5, 7, 8, 10),
        midi_of=lambda note, octave: 60,
        deg=lambda root, scale, degree: root + degree,
    )
    rng = np.random.default_rng(1)
    for kind in ("keys", "bass", "lead", "fx"):
        events = production_pipeline._pitched_events(brief, fake_engine, sections, kind, rng)
        assert events
    drum_events = production_pipeline._drum_events(sections)
    assert drum_events
    assert production_pipeline._manifest(
        brief, {"name": "keys"},
        [production_pipeline._ev("keys", "pad", 0.0, 1.0, 90, 60)], sections
    ).provenance == "brief_driven_production_pipeline"
    assert "Technical QC only" in production_pipeline._readme(
        {"title": "x", "bpm": 120, "key": "C minor", "time_signature": "4/4",
         "duration_bars": 2, "reference_family": "test", "seed": 1, "brief_path": "brief.json"},
        {"duration_seconds": 4.0},
        {"peak_dbfs": -6, "peak_target_dbfs_max": -1, "true_peak_dbtp": -5,
         "rms_dbfs": -10, "dc_offset": 0, "phase_correlation": 1,
         "clipping_count": 0, "duration_seconds": 4, "sr": 44100, "bit_depth": 24},
    )
    assert "production_pipeline" not in capsys.readouterr().out


def test_drum_kit_fallback_and_render_paths(monkeypatch, capsys):
    monkeypatch.setattr(production_pipeline, "_KIT_LOADED", False)
    monkeypatch.setattr(production_pipeline, "_KIT_CACHE", None)
    monkeypatch.setattr(
        production_pipeline, "_import_soundfile",
        lambda: (_ for _ in ()).throw(OSError("missing libsndfile")),
    )
    assert production_pipeline._load_drum_kit() is None
    assert production_pipeline._drum_kit_source()["status"] == "synth_fallback"
    assert "using synth" in capsys.readouterr().err
    monkeypatch.setattr(production_pipeline, "_load_drum_kit", lambda: None)
    engine = SimpleNamespace(
        synth_drum=lambda pitch, velocity, seconds, rng: np.ones(32, dtype=np.float64) * 2.0,
        synth_mel=lambda pitch, velocity, seconds, kind: np.ones(32, dtype=np.float64) * 0.5,
        PAN={36: 0.0},
    )
    drums = production_pipeline._render("drums", [
        {"pitch": 36, "velocity": 100, "duration": 0.2, "beat": 0.0},
        {"pitch": 127, "velocity": 100, "duration": 0.2, "beat": 99.0},
    ], 100, 120.0, engine)
    assert drums.shape == (100, 2)
    assert np.max(np.abs(drums)) <= 1.0
    lead = production_pipeline._render("lead", [
        {"pitch": 60, "velocity": 90, "duration": 0.2, "beat": 0.0},
    ], 100, 120.0, engine)
    assert lead.shape == (100, 2)
