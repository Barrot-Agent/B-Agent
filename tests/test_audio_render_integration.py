"""Real FluidSynth integration test using the MIT-licensed FluidR3_GM SoundFont."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
pytest.importorskip("pretty_midi")
from scipy.io import wavfile
from scipy.signal import resample_poly

from barrot_agent.creative.audio_render import render_audio
from barrot_agent.creative.composer import CompositionSettings, compose_original
from barrot_agent.creative.musical_dna import MusicalEvent, MusicalManifest, MusicalSection


def _template() -> MusicalManifest:
    return MusicalManifest(
        bpm=110,
        beats_per_bar=4,
        scale="D minor",
        instruments=("kick", "snare", "bass", "keys"),
        events=(MusicalEvent("kick", "pulse", 0.0, 0.25),),
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def test_real_fluidsynth_render_is_stereo_reproducible_and_headroom_safe(tmp_path):
    soundfont_value = os.environ.get("BARROT_TEST_SF2")
    if not soundfont_value:
        pytest.skip("BARROT_TEST_SF2 is not configured outside the dedicated CI job")

    soundfont = Path(soundfont_value)
    license_name = os.environ.get("BARROT_TEST_SF2_LICENSE", "")
    source_name = os.environ.get("BARROT_TEST_SF2_SOURCE", "")
    assert soundfont.is_file()
    assert license_name == "MIT"
    assert "fluid-soundfont-gm" in source_name.lower()

    manifest = compose_original(
        _template(), CompositionSettings(bars=16, seed=20261123)
    )
    first_path = tmp_path / "barrot-render-a.wav"
    second_path = tmp_path / "barrot-render-b.wav"
    first = render_audio(manifest, first_path, soundfont_path=soundfont)
    second = render_audio(manifest, second_path, soundfont_path=soundfont)

    sample_rate, samples = wavfile.read(first_path)
    repeat_rate, repeat_samples = wavfile.read(second_path)
    assert sample_rate == repeat_rate == 44100
    assert samples.dtype == np.float32
    assert samples.ndim == 2 and samples.shape[1] == 2
    assert repeat_samples.shape == samples.shape
    assert _sha256(first_path) == _sha256(second_path)
    assert np.isfinite(samples).all()

    sample_peak = float(np.max(np.abs(samples)))
    oversampled = resample_poly(samples, 4, 1, axis=0)
    true_peak = float(np.max(np.abs(oversampled)))
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    ceiling = 10 ** (-6.0 / 20.0)

    assert first.channels == second.channels == 2
    assert first.duration_seconds > 30.0
    assert first.peak_level <= ceiling + 1e-4
    assert first.true_peak_level <= ceiling + 1e-4
    assert abs(first.peak_level - sample_peak) <= 1e-4
    assert abs(first.true_peak_level - true_peak) <= 2e-3
    assert abs(first.rms_level - rms) <= 1e-5
    assert sample_peak > 0.001 and rms > 0.001
    assert int(np.count_nonzero(np.abs(samples) >= 1.0)) == 0
    assert math.isfinite(first.dc_offset_dbfs)
    assert first.stereo_correlation is None or -1.0 <= first.stereo_correlation <= 1.0
    assert first.mono_fold_down_loss_db is not None

    sf2_hash = _sha256(soundfont)
    qc = {
        "status": "VERIFIED",
        "renderer": "FluidSynth via pyfluidsynth",
        "pyfluidsynth_version": importlib.metadata.version("pyfluidsynth"),
        "soundfont_source": source_name,
        "soundfont_license": license_name,
        "soundfont_sha256": sf2_hash,
        "render_sha256": _sha256(first_path),
        "sample_rate_hz": sample_rate,
        "channels": int(samples.shape[1]),
        "duration_seconds": first.duration_seconds,
        "peak_dbfs": 20.0 * math.log10(max(sample_peak, 1e-12)),
        "true_peak_dbtp": 20.0 * math.log10(max(true_peak, 1e-12)),
        "rms_dbfs": 20.0 * math.log10(max(rms, 1e-12)),
        "clip_sample_count": 0,
        "stereo_integrity": {
            "dc_offset_dbfs": first.dc_offset_dbfs,
            "stereo_correlation": first.stereo_correlation,
            "mono_fold_down_loss_db": first.mono_fold_down_loss_db,
            "warnings": list(first.stereo_warnings),
        },
        "bars": 16,
        "bpm": manifest.bpm,
        "key": manifest.scale,
        "time_signature": "4/4",
        "seed": 20261123,
        "distribution": "Single-render QC only; the full-song test uploads the editable bundle separately",
    }
    qc_output = os.environ.get("BARROT_AUDIO_QC_OUTPUT")
    if qc_output:
        Path(qc_output).write_text(json.dumps(qc, indent=2, sort_keys=True) + "\n")
    print(json.dumps(qc, indent=2, sort_keys=True))


def test_real_fluidsynth_bundle_exports_reproducible_aligned_stems_and_midi(tmp_path):
    from barrot_agent.creative.audio_bundle import render_production_bundle
    import pretty_midi

    soundfont_value = os.environ.get("BARROT_TEST_SF2")
    if not soundfont_value:
        pytest.skip("BARROT_TEST_SF2 is not configured outside the dedicated CI job")

    soundfont = Path(soundfont_value)
    alternate_soundfont = tmp_path / "alternate-test.sf2"
    alternate_soundfont.write_bytes(soundfont.read_bytes())
    license_name = os.environ.get("BARROT_TEST_SF2_LICENSE", "")
    source_name = os.environ.get("BARROT_TEST_SF2_SOURCE", "")
    assert soundfont.is_file()
    assert license_name == "MIT"
    assert "fluid-soundfont-gm" in source_name.lower()

    manifest = compose_original(
        _template(), CompositionSettings(bars=16, seed=20261123)
    )
    soundfont_map = {"snare": alternate_soundfont}
    soundfont_map_metadata = {
        "snare": {"source": source_name, "license": license_name}
    }
    first = render_production_bundle(
        manifest,
        tmp_path / "bundle-a",
        soundfont_path=soundfont,
        soundfont_source=source_name,
        soundfont_license=license_name,
        soundfont_map=soundfont_map,
        soundfont_map_metadata=soundfont_map_metadata,
    )
    second = render_production_bundle(
        manifest,
        tmp_path / "bundle-b",
        soundfont_path=soundfont,
        soundfont_source=source_name,
        soundfont_license=license_name,
        soundfont_map=soundfont_map,
        soundfont_map_metadata=soundfont_map_metadata,
    )

    sample_rate, mix_samples = wavfile.read(first.mix_path)
    repeat_rate, repeat_mix = wavfile.read(second.mix_path)
    assert sample_rate == repeat_rate == 44100
    assert mix_samples.dtype == np.float32
    assert mix_samples.ndim == 2 and mix_samples.shape[1] == 2
    assert repeat_mix.shape == mix_samples.shape
    assert _sha256(first.mix_path) == _sha256(second.mix_path)
    assert _sha256(first.midi_path) == _sha256(second.midi_path)
    assert [ _sha256(path) for path in first.stems ] == [
        _sha256(path) for path in second.stems
    ]

    ceiling = 10 ** (-6.0 / 20.0)
    mix_peak = float(np.max(np.abs(mix_samples)))
    mix_true_peak = float(np.max(np.abs(resample_poly(mix_samples, 4, 1, axis=0))))
    assert first.channels == 2
    assert first.duration_seconds > 30.0
    assert first.peak_level <= ceiling + 1e-4
    assert first.true_peak_level <= ceiling + 1e-4
    assert abs(first.peak_level - mix_peak) <= 1e-4
    assert abs(first.true_peak_level - mix_true_peak) <= 2e-3
    assert int(np.count_nonzero(np.abs(mix_samples) >= 1.0)) == 0

    midi = pretty_midi.PrettyMIDI(str(first.midi_path))
    assert [instrument.name for instrument in midi.instruments] == list(manifest.instruments)
    assert len(first.stems) == len(manifest.instruments)
    for stem_path in first.stems:
        stem_rate, stem_samples = wavfile.read(stem_path)
        assert stem_rate == sample_rate
        assert stem_samples.dtype == np.float32
        assert stem_samples.shape == mix_samples.shape
        assert np.isfinite(stem_samples).all()
        assert float(np.max(np.abs(stem_samples))) <= ceiling + 1e-4
        stem_true_peak = float(
            np.max(np.abs(resample_poly(stem_samples, 4, 1, axis=0)))
        )
        assert stem_true_peak <= ceiling + 2e-3
        assert int(np.count_nonzero(np.abs(stem_samples) >= 1.0)) == 0

    metadata = json.loads(first.metadata_path.read_text(encoding="utf-8"))
    assert metadata["artifact_type"] == "barrot.audio.production_bundle"
    assert metadata["bpm"] == manifest.bpm
    assert metadata["key"] == manifest.scale
    assert metadata["time_signature"] == "4/4"
    assert metadata["stem_alignment"]["aligned"] is True
    assert metadata["stem_alignment"]["sample_count"] == mix_samples.shape[0]
    assert metadata["native_daw_project_available"] is False
    assert metadata["rights"]["status"] == "CALLER_SUPPLIED_UNVERIFIED"
    assert "stereo_integrity" in metadata["mix"]
    assert all("stereo_integrity" in item for item in metadata["stems"])
    assert metadata["dc_offset_correction"]["applied"] is True
    assert metadata["mix"]["stereo_integrity"]["dc_offset_dbfs"] < -60.0
    assert all(item["stereo_integrity"]["dc_offset_dbfs"] < -60.0 for item in metadata["stems"])
    assert metadata["rights"]["soundfont_sha256"] == _sha256(soundfont)
    assets = {item["instrument"]: item for item in metadata["rights"]["soundfont_assets"]}
    assert assets["snare"]["asset_name"] == alternate_soundfont.name
    assert assets["snare"]["sha256"] == _sha256(alternate_soundfont)
    assert assets["keys"]["asset_name"] == soundfont.name
    assert all(item["status"] == "CALLER_SUPPLIED_UNVERIFIED" for item in assets.values())
    assert metadata["stems"][1]["soundfont_sha256"] == _sha256(alternate_soundfont)
    assert metadata["mix"]["sha256"] == _sha256(first.mix_path)
    assert metadata["midi"]["sha256"] == _sha256(first.midi_path)
    assert all(stem["clip_sample_count"] == 0 for stem in metadata["stems"])

    qc = {
        "status": "VERIFIED_TECHNICAL_BUNDLE",
        "render_engine": "FluidSynth via pyfluidsynth",
        "mix_sha256": _sha256(first.mix_path),
        "midi_sha256": _sha256(first.midi_path),
        "stem_sha256s": [_sha256(path) for path in first.stems],
        "metadata_sha256": _sha256(first.metadata_path),
        "soundfont_sha256": _sha256(soundfont),
        "soundfont_source": source_name,
        "soundfont_license": license_name,
        "sample_rate_hz": sample_rate,
        "channels": 2,
        "duration_seconds": first.duration_seconds,
        "stem_count": len(first.stems),
        "sample_count": int(mix_samples.shape[0]),
        "peak_dbfs": 20.0 * math.log10(max(mix_peak, 1e-12)),
        "true_peak_dbtp": 20.0 * math.log10(max(mix_true_peak, 1e-12)),
        "clip_sample_count": 0,
        "stem_alignment": "all WAV stems share the mix sample rate, frame count, and timeline origin",
        "daw_interchange": "Standard MIDI File + aligned WAV stems + JSON metadata; not a native DAW project",
        "rights_metadata_status": metadata["rights"]["status"],
        "stereo_integrity": metadata["mix"]["stereo_integrity"],
        "stereo_integrity_by_stem": {
            item["instrument"]: item["stereo_integrity"]
            for item in metadata["stems"]
        },
        "distribution": "This reproducibility test emits QC only; the full-song test uploads the editable bundle separately",
    }
    qc_output = os.environ.get("BARROT_AUDIO_BUNDLE_QC_OUTPUT")
    assert qc_output, "BARROT_AUDIO_BUNDLE_QC_OUTPUT must be set in the dedicated integration job"
    qc_path = Path(qc_output)
    qc_path.write_text(json.dumps(qc, indent=2, sort_keys=True) + "\n")
    assert qc_path.is_file() and qc_path.stat().st_size > 0
    print(json.dumps(qc, indent=2, sort_keys=True))
    print(json.dumps(qc, indent=2, sort_keys=True))


def test_full_song_fluidsynth_bundle_is_full_length_and_section_marked(tmp_path):
    from barrot_agent.creative.audio_bundle import (
        create_level_matched_comparison,
        render_production_bundle,
    )
    from barrot_agent.creative.composer import compose_full_song
    import pretty_midi

    soundfont_value = os.environ.get("BARROT_TEST_SF2")
    if not soundfont_value:
        pytest.skip("BARROT_TEST_SF2 is not configured outside the dedicated CI job")

    soundfont = Path(soundfont_value)
    license_name = os.environ.get("BARROT_TEST_SF2_LICENSE", "")
    source_name = os.environ.get("BARROT_TEST_SF2_SOURCE", "")
    assert soundfont.is_file()
    assert license_name == "MIT"
    assert "fluid-soundfont-gm" in source_name.lower()

    manifest = compose_full_song(_template(), seed=20261123)
    bundle_output = os.environ.get("BARROT_AUDIO_BUNDLE_OUTPUT")
    bundle_dir = Path(bundle_output) if bundle_output else tmp_path / "full-song-bundle"
    result = render_production_bundle(
        manifest,
        bundle_dir,
        soundfont_path=soundfont,
        sample_rate=44100,
        headroom_dbfs=-6.0,
        soundfont_source=source_name,
        soundfont_license=license_name,
    )
    sample_rate, samples = wavfile.read(result.mix_path)
    assert sample_rate == 44100
    assert samples.dtype == np.float32
    assert samples.ndim == 2 and samples.shape[1] == 2
    assert 170.0 <= result.duration_seconds <= 180.0
    assert len(result.stems) == len(manifest.instruments) == 9
    assert np.isfinite(samples).all()
    ceiling = 10 ** (-6.0 / 20.0)
    assert result.peak_level <= ceiling + 1e-4
    assert result.true_peak_level <= ceiling + 2e-3
    assert int(np.count_nonzero(np.abs(samples) >= 1.0)) == 0

    midi = pretty_midi.PrettyMIDI(str(result.midi_path))
    import mido

    midi_file = mido.MidiFile(str(result.midi_path))
    markers = []
    for track in midi_file.tracks:
        absolute_tick = 0
        for message in track:
            absolute_tick += message.time
            if message.type == "marker":
                markers.append((message.text, absolute_tick))
    assert [name for name, _ in markers] == [
        section.name for section in manifest.sections
    ]
    assert [tick for _, tick in markers] == [
        round(
            (section.start_bar - 1)
            * manifest.beats_per_bar
            * midi_file.ticks_per_beat
        )
        for section in manifest.sections
    ]
    metadata = json.loads(result.metadata_path.read_text(encoding="utf-8"))
    assert metadata["sections"] == [
        {
            "name": section.name,
            "start_bar": section.start_bar,
            "bars": section.bars,
            "energy": section.energy,
        }
        for section in manifest.sections
    ]
    assert metadata["stem_alignment"]["aligned"] is True
    assert metadata["stem_alignment"]["sample_count"] == samples.shape[0]
    assert metadata["audio_quality_benchmark_version"] == "1.1.0"
    mix_loudness = metadata["mix"]["loudness"]
    assert mix_loudness["standard"] == "ITU-R BS.1770-4"
    assert mix_loudness["integrated_lufs"] is not None
    assert mix_loudness["loudness_range_lu"] is not None
    assert mix_loudness["normalization_applied"] is False
    assert mix_loudness["measurement_only"] is True
    assert all("loudness" in item for item in metadata["stems"])
    assert all(item["loudness"]["integrated_lufs"] is not None for item in metadata["stems"])
    reconstruction = metadata["stem_sum_reconstruction"]
    assert reconstruction["measured"] is True
    assert reconstruction["guaranteed"] is False
    assert reconstruction["relative_rms_error"] < 0.03

    # Independently recompute reconstruction metrics from the emitted WAVs.
    # This catches precision errors in the metadata path, including a float32
    # dot-product accumulation that can incorrectly report correlation > 1.
    stem_sum = np.zeros(samples.shape, dtype=np.float64)
    for stem_path in result.stems:
        stem_rate, stem_samples = wavfile.read(stem_path)
        assert stem_rate == sample_rate
        assert stem_samples.shape == samples.shape
        stem_sum += stem_samples.astype(np.float64)
    mix_values = samples.astype(np.float64)
    stem_centered = stem_sum - np.mean(stem_sum, dtype=np.float64)
    mix_centered = mix_values - np.mean(mix_values, dtype=np.float64)
    correlation_denominator = math.sqrt(
        float(np.vdot(stem_centered, stem_centered))
        * float(np.vdot(mix_centered, mix_centered))
    )
    expected_correlation = float(
        np.vdot(stem_centered, mix_centered) / correlation_denominator
    )
    expected_relative_rms_error = float(
        np.sqrt(np.mean(np.square(stem_sum - mix_values)))
        / np.sqrt(np.mean(np.square(mix_values)))
    )
    assert -1.0 <= reconstruction["correlation"] <= 1.0
    assert abs(reconstruction["correlation"] - expected_correlation) <= 1e-6
    assert abs(reconstruction["relative_rms_error"] - expected_relative_rms_error) <= 1e-6
    assert metadata["native_daw_project_available"] is False
    assert metadata["rights"]["status"] == "CALLER_SUPPLIED_UNVERIFIED"
    assert "stereo_integrity" in metadata["mix"]
    assert all("stereo_integrity" in item for item in metadata["stems"])

    qc = {
        "status": "VERIFIED_FULL_SONG_TECHNICAL_BUNDLE",
        "renderer": "FluidSynth via pyfluidsynth",
        "soundfont_source": source_name,
        "soundfont_license": license_name,
        "soundfont_sha256": metadata["rights"]["soundfont_sha256"],
        "mix_sha256": _sha256(result.mix_path),
        "midi_sha256": _sha256(result.midi_path),
        "stem_count": len(result.stems),
        "sample_rate_hz": sample_rate,
        "channels": 2,
        "duration_seconds": result.duration_seconds,
        "bars": sum(section.bars for section in manifest.sections),
        "bpm": manifest.bpm,
        "key": manifest.scale,
        "time_signature": "4/4",
        "section_map": metadata["sections"],
        "midi_markers": [name for name, _ in markers],
        "peak_dbfs": 20.0 * math.log10(max(result.peak_level, 1e-12)),
        "audio_quality_benchmark_version": metadata["audio_quality_benchmark_version"],
        "mix_loudness": metadata["mix"]["loudness"],
        "loudness_by_stem": {item["instrument"]: item["loudness"] for item in metadata["stems"]},
        "true_peak_dbtp": 20.0 * math.log10(max(result.true_peak_level, 1e-12)),
        "clip_sample_count": 0,
        "stem_alignment": metadata["stem_alignment"],
        "stem_sum_reconstruction": metadata["stem_sum_reconstruction"],
        "stereo_integrity": metadata["mix"]["stereo_integrity"],
        "stereo_integrity_by_stem": {
            item["instrument"]: item["stereo_integrity"]
            for item in metadata["stems"]
        },
        "quality_status": metadata["quality_status"],
        "stereo_compatibility_corrections": metadata["stereo_compatibility_corrections"],
        "native_daw_project_available": False,
        "distribution": "WAV mix, nine aligned stems, Standard MIDI File and JSON metadata are uploaded; MIT license notice included; SoundFont binary is not bundled",
    }
    assert metadata["quality_status"] == "PASS"
    assert all(
        item["stereo_integrity"]["mono_compatibility_warning"] is False
        for item in metadata["stems"]
    )
    assert all(
        not warnings
        for warnings in metadata["quality_warnings"]["stems"].values()
    )
    # Render a second full-song bundle with only the keys part routed to the
    # source-claimed CC0 upright piano. Keep the baseline bundle untouched so
    # this is a controlled timbral A/B, not an asserted quality improvement.
    routed_output_value = os.environ.get("BARROT_AUDIO_FULL_SONG_ROUTED_OUTPUT")
    if routed_output_value:
        upright_value = os.environ.get("BARROT_TEST_SF2_ALT_UPRIGHT")
        upright_source = os.environ.get("BARROT_TEST_SF2_ALT_UPRIGHT_SOURCE", "")
        upright_license = os.environ.get("BARROT_TEST_SF2_ALT_UPRIGHT_LICENSE", "")
        routed_qc_output = os.environ.get("BARROT_AUDIO_FULL_SONG_ROUTED_QC_OUTPUT")
        assert upright_value and routed_qc_output, (
            "Routed full-song output requires the upright SoundFont and QC paths"
        )
        upright = Path(upright_value)
        assert upright.is_file()
        assert upright_license == "CC0-1.0"
        assert "freepats.zenvoid.org" in upright_source
        assert "keys" in manifest.instruments

        routed = render_production_bundle(
            manifest,
            Path(routed_output_value),
            soundfont_path=soundfont,
            sample_rate=44100,
            headroom_dbfs=-6.0,
            soundfont_source=source_name,
            soundfont_license=license_name,
            soundfont_map={"keys": upright},
            soundfont_map_metadata={
                "keys": {"source": upright_source, "license": upright_license}
            },
            program_map={"keys": 0},
        )
        routed_rate, routed_samples = wavfile.read(routed.mix_path)
        assert routed_rate == sample_rate
        assert routed_samples.shape == samples.shape
        assert routed.duration_seconds == pytest.approx(result.duration_seconds, abs=1e-6)
        assert len(routed.stems) == len(result.stems) == 9
        routed_midi = pretty_midi.PrettyMIDI(str(routed.midi_path))
        assert [item.name for item in routed_midi.instruments] == [
            item.name for item in midi.instruments
        ]
        for baseline_instrument, routed_instrument in zip(
            midi.instruments, routed_midi.instruments
        ):
            baseline_notes = [
                (note.pitch, note.start, note.end, note.velocity)
                for note in baseline_instrument.notes
            ]
            routed_notes = [
                (note.pitch, note.start, note.end, note.velocity)
                for note in routed_instrument.notes
            ]
            assert routed_notes == baseline_notes
            expected_program = (
                0 if routed_instrument.name == "keys" else baseline_instrument.program
            )
            assert routed_instrument.program == expected_program

        routed_midi_file = mido.MidiFile(str(routed.midi_path))
        routed_markers = []
        for track in routed_midi_file.tracks:
            absolute_tick = 0
            for message in track:
                absolute_tick += message.time
                if message.type == "marker":
                    routed_markers.append((message.text, absolute_tick))
        assert routed_markers == markers
        assert np.isfinite(routed_samples).all()
        assert routed.peak_level <= ceiling + 1e-4
        assert routed.true_peak_level <= ceiling + 2e-3
        assert int(np.count_nonzero(np.abs(routed_samples) >= 1.0)) == 0

        routed_metadata = json.loads(routed.metadata_path.read_text(encoding="utf-8"))
        assert routed_metadata["quality_status"] == "PASS"
        assert routed_metadata["stem_alignment"]["aligned"] is True
        assert routed_metadata["stem_alignment"]["sample_count"] == samples.shape[0]
        baseline_stems = {
            item["instrument"]: result.directory / item["path"]
            for item in metadata["stems"]
        }
        routed_stems = {
            item["instrument"]: routed.directory / item["path"]
            for item in routed_metadata["stems"]
        }
        assert set(baseline_stems) == set(routed_stems) == set(manifest.instruments)
        for stem_path in routed_stems.values():
            stem_rate, stem_samples = wavfile.read(stem_path)
            assert stem_rate == sample_rate
            assert stem_samples.shape == samples.shape
            assert np.isfinite(stem_samples).all()
            assert int(np.count_nonzero(np.abs(stem_samples) >= 1.0)) == 0

        baseline_keys_rate, baseline_keys = wavfile.read(baseline_stems["keys"])
        routed_keys_rate, routed_keys = wavfile.read(routed_stems["keys"])
        assert baseline_keys_rate == routed_keys_rate == sample_rate
        assert baseline_keys.shape == routed_keys.shape == samples.shape
        assert not np.array_equal(baseline_keys, routed_keys)
        assert not np.array_equal(samples, routed_samples)

        routed_assets = {
            item["instrument"]: item
            for item in routed_metadata["rights"]["soundfont_assets"]
        }
        assert routed_assets["keys"]["sha256"] == _sha256(upright)
        assert routed_assets["keys"]["source"] == upright_source
        assert routed_assets["keys"]["license"] == "CC0-1.0"
        assert routed_assets["keys"]["status"] == "CALLER_SUPPLIED_UNVERIFIED"
        assert routed_assets["bass"]["sha256"] == metadata["rights"]["soundfont_sha256"]

        baseline_lufs = float(metadata["mix"]["loudness"]["integrated_lufs"])
        routed_lufs = float(routed_metadata["mix"]["loudness"]["integrated_lufs"])
        keys_difference = routed_keys.astype(np.float64) - baseline_keys.astype(np.float64)
        keys_difference_rms = float(np.sqrt(np.mean(np.square(keys_difference))))
        routed_qc = {
            "status": "VERIFIED_FULL_SONG_TIMBRAL_VARIANT",
            "test": "full_song_keys_routed_to_source_claimed_cc0_upright_piano",
            "renderer": "FluidSynth via pyfluidsynth",
            "sample_rate_hz": sample_rate,
            "duration_seconds": routed.duration_seconds,
            "tempo_bpm": manifest.bpm,
            "key": manifest.scale,
            "time_signature": "4/4",
            "section_count": len(manifest.sections),
            "stem_count": len(routed.stems),
            "baseline_mix_sha256": _sha256(result.mix_path),
            "routed_mix_sha256": _sha256(routed.mix_path),
            "baseline_midi_sha256": _sha256(result.midi_path),
            "routed_midi_sha256": _sha256(routed.midi_path),
            "note_events_match_baseline": True,
            "section_markers_match_baseline": True,
            "midi_program_overrides": routed_metadata["midi"]["program_overrides"],
            "midi_track_programs": routed_metadata["midi"]["track_programs"],
            "baseline_keys_stem_sha256": _sha256(baseline_stems["keys"]),
            "routed_keys_stem_sha256": _sha256(routed_stems["keys"]),
            "keys_stem_difference_rms": keys_difference_rms,
            "baseline_integrated_lufs": baseline_lufs,
            "routed_integrated_lufs": routed_lufs,
            "routed_playback_gain_db_to_match_baseline_loudness": round(
                baseline_lufs - routed_lufs, 6
            ),
            "playback_gain_applied": False,
            "stem_alignment": routed_metadata["stem_alignment"],
            "soundfont_assets": routed_metadata["rights"]["soundfont_assets"],
            "license_evidence": (
                "The FreePats source page states CC0 1.0; source metadata is recorded, "
                "not independently legally audited."
            ),
            "native_daw_project_available": False,
            "listening_evaluation": "NOT_PERFORMED",
            "artistic_quality_improvement_claimed": False,
        }
        comparison_output = os.environ.get(
            "BARROT_AUDIO_LEVEL_MATCHED_COMPARISON_OUTPUT"
        )
        if comparison_output:
            comparison = create_level_matched_comparison(
                result.mix_path,
                routed.mix_path,
                comparison_output,
                true_peak_ceiling_dbtp=-1.0,
            )
            assert comparison["status"] == "PASS"
            routed_qc["level_matched_comparison"] = comparison

        Path(routed_qc_output).write_text(
            json.dumps(routed_qc, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    qc_output = os.environ.get("BARROT_AUDIO_FULL_SONG_QC_OUTPUT")
    assert qc_output, "BARROT_AUDIO_FULL_SONG_QC_OUTPUT must be set in the dedicated CI job"
    Path(qc_output).write_text(json.dumps(qc, indent=2, sort_keys=True) + "\n")
    print(json.dumps(qc, indent=2, sort_keys=True))



def test_per_track_soundfont_map_uses_distinct_cc0_assets(tmp_path):
    """Verify distinct source-claimed CC0 SF2s produce different named-track stems."""
    from barrot_agent.creative.audio_bundle import render_production_bundle

    fluid_value = os.environ.get("BARROT_TEST_SF2")
    upright_value = os.environ.get("BARROT_TEST_SF2_ALT_UPRIGHT")
    old_value = os.environ.get("BARROT_TEST_SF2_ALT_OLD")
    if not fluid_value or not upright_value or not old_value:
        pytest.skip("Distinct CC0 SoundFonts are configured only in the dedicated render CI job")

    fluid = Path(fluid_value)
    upright = Path(upright_value)
    old_piano = Path(old_value)
    upright_source = os.environ.get("BARROT_TEST_SF2_ALT_UPRIGHT_SOURCE", "")
    old_source = os.environ.get("BARROT_TEST_SF2_ALT_OLD_SOURCE", "")
    upright_license = os.environ.get("BARROT_TEST_SF2_ALT_UPRIGHT_LICENSE", "")
    old_license = os.environ.get("BARROT_TEST_SF2_ALT_OLD_LICENSE", "")
    assert fluid.is_file() and upright.is_file() and old_piano.is_file()
    assert upright_license == old_license == "CC0-1.0"
    assert "freepats.zenvoid.org" in upright_source
    assert "freepats.zenvoid.org" in old_source

    fluid_sha = _sha256(fluid)
    upright_sha = _sha256(upright)
    old_sha = _sha256(old_piano)
    assert len({fluid_sha, upright_sha, old_sha}) == 3

    manifest = MusicalManifest(
        bpm=110,
        beats_per_bar=4,
        scale="D minor",
        instruments=("piano_a", "piano_b"),
        events=(
            MusicalEvent("piano_a", "harmony", 0.0, 4.0, 100, 60),
            MusicalEvent("piano_b", "harmony", 0.0, 4.0, 100, 67),
        ),
        sections=(MusicalSection("main", 1, 1, 0.5),),
        provenance="cc0_soundfont_per_track_routing_integration",
    )
    output_value = os.environ.get("BARROT_AUDIO_SOUNDFONT_ROUTING_OUTPUT")
    output_root = Path(output_value) if output_value else tmp_path / "soundfont-routing"
    output_root.mkdir(parents=True, exist_ok=False)

    fluid_source = os.environ.get("BARROT_TEST_SF2_SOURCE", "Debian fluid-soundfont-gm")
    baseline = render_production_bundle(
        manifest,
        output_root / "baseline-fluidr3",
        soundfont_path=fluid,
        sample_rate=44100,
        headroom_dbfs=-6.0,
        soundfont_source=fluid_source,
        soundfont_license="MIT",
    )
    routed = render_production_bundle(
        manifest,
        output_root / "mapped-cc0",
        soundfont_path=fluid,
        sample_rate=44100,
        headroom_dbfs=-6.0,
        soundfont_source=fluid_source,
        soundfont_license="MIT",
        soundfont_map={"piano_a": upright, "piano_b": old_piano},
        soundfont_map_metadata={
            "piano_a": {"source": upright_source, "license": upright_license},
            "piano_b": {"source": old_source, "license": old_license},
        },
    )

    results = {}
    for index, instrument_name in enumerate(manifest.instruments):
        baseline_rate, baseline_samples = wavfile.read(baseline.stems[index])
        mapped_rate, mapped_samples = wavfile.read(routed.stems[index])
        assert baseline_rate == mapped_rate == 44100
        assert baseline_samples.shape == mapped_samples.shape
        assert baseline_samples.ndim == 2 and baseline_samples.shape[1] == 2
        assert np.isfinite(baseline_samples).all()
        assert np.isfinite(mapped_samples).all()
        assert not np.array_equal(baseline_samples, mapped_samples)

        baseline_float = baseline_samples.astype(np.float64)
        mapped_float = mapped_samples.astype(np.float64)
        difference_rms = float(np.sqrt(np.mean(np.square(baseline_float - mapped_float))))
        baseline_mono = np.mean(baseline_float, axis=1)
        mapped_mono = np.mean(mapped_float, axis=1)
        correlation = float(np.corrcoef(baseline_mono, mapped_mono)[0, 1])
        window = np.hanning(len(baseline_mono))
        baseline_spectrum = np.abs(np.fft.rfft(baseline_mono * window))
        mapped_spectrum = np.abs(np.fft.rfft(mapped_mono * window))
        baseline_spectrum /= max(float(np.linalg.norm(baseline_spectrum)), 1e-12)
        mapped_spectrum /= max(float(np.linalg.norm(mapped_spectrum)), 1e-12)
        spectral_distance = float(np.linalg.norm(baseline_spectrum - mapped_spectrum))
        assert difference_rms > 1e-5
        assert spectral_distance > 1e-3
        results[instrument_name] = {
            "baseline_sha256": _sha256(baseline.stems[index]),
            "mapped_sha256": _sha256(routed.stems[index]),
            "difference_rms": difference_rms,
            "waveform_correlation": correlation,
            "normalized_spectral_distance": spectral_distance,
            "sample_count": int(len(mapped_samples)),
        }

    metadata = json.loads(routed.metadata_path.read_text(encoding="utf-8"))
    assets = {item["instrument"]: item for item in metadata["rights"]["soundfont_assets"]}
    assert assets["piano_a"]["sha256"] == upright_sha
    assert assets["piano_b"]["sha256"] == old_sha
    assert assets["piano_a"]["license"] == assets["piano_b"]["license"] == "CC0-1.0"
    assert assets["piano_a"]["status"] == assets["piano_b"]["status"] == "CALLER_SUPPLIED_UNVERIFIED"

    qc = {
        "status": "VERIFIED",
        "test": "per_track_soundfont_map_distinct_cc0_assets",
        "renderer": "FluidSynth via pyfluidsynth",
        "sample_rate_hz": 44100,
        "tempo_bpm": manifest.bpm,
        "time_signature": "4/4",
        "license_evidence": "The official FreePats source pages state CC0 1.0; this records source provenance, not an independent legal audit.",
        "assets": {
            "fluidr3": {"sha256": fluid_sha, "license": "MIT", "source": fluid_source},
            "upright_piano_kw": {
                "sha256": upright_sha,
                "archive_sha256": _sha256(Path(os.environ["BARROT_TEST_SF2_ALT_UPRIGHT_ARCHIVE"])),
                "archive_url": os.environ["BARROT_TEST_SF2_ALT_UPRIGHT_ARCHIVE_URL"],
                "source": upright_source,
                "license": upright_license,
            },
            "old_piano_fb": {
                "sha256": old_sha,
                "archive_sha256": _sha256(Path(os.environ["BARROT_TEST_SF2_ALT_OLD_ARCHIVE"])),
                "archive_url": os.environ["BARROT_TEST_SF2_ALT_OLD_ARCHIVE_URL"],
                "source": old_source,
                "license": old_license,
            },
        },
        "per_track_comparison_against_fluidr3": results,
        "baseline_bundle": str(baseline.directory),
        "mapped_bundle": str(routed.directory),
        "native_daw_project_available": False,
    }
    qc_output = os.environ.get("BARROT_AUDIO_SOUNDFONT_ROUTING_QC_OUTPUT")
    if qc_output:
        Path(qc_output).write_text(json.dumps(qc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(qc, indent=2, sort_keys=True))


def test_level_matched_comparison_creates_verified_non_destructive_copies(
    tmp_path, monkeypatch
):
    from barrot_agent.creative import audio_bundle

    sample_rate = 44100
    time = np.arange(sample_rate, dtype=np.float64) / sample_rate
    mono = 0.1 * np.sin(2.0 * math.pi * 440.0 * time)
    baseline = np.column_stack((mono, mono * 0.8)).astype(np.float32)
    candidate = (baseline * 0.5).astype(np.float32)
    baseline_path = tmp_path / "baseline-source.wav"
    candidate_path = tmp_path / "candidate-source.wav"
    wavfile.write(baseline_path, sample_rate, baseline)
    wavfile.write(candidate_path, sample_rate, candidate)
    original_hashes = (_sha256(baseline_path), _sha256(candidate_path))

    def fake_loudness(samples, rate):
        rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
        return {
            "integrated_lufs": 20.0 * math.log10(max(rms, 1e-12)),
            "status": "MEASURED",
        }

    def fake_levels(samples, _resample_poly, *, oversample=4):
        assert oversample == 4
        values = np.asarray(samples, dtype=np.float64)
        peak = float(np.max(np.abs(values)))
        rms = float(np.sqrt(np.mean(np.square(values))))
        return peak, peak, rms

    monkeypatch.setattr(audio_bundle, "_measure_loudness", fake_loudness)
    monkeypatch.setattr(audio_bundle, "_measure_audio_levels", fake_levels)
    output = tmp_path / "comparison"
    report = audio_bundle.create_level_matched_comparison(
        baseline_path, candidate_path, output
    )

    assert report["status"] == "PASS"
    assert report["method"] == "integrated_loudness_match_by_linear_gain_only"
    assert report["candidate"]["gain_db"] == pytest.approx(6.0206, abs=1e-3)
    assert report["output_loudness_delta_lu"] <= 0.1
    assert report["source_files_modified"] is False
    assert report["limiting_applied"] is False
    assert report["compression_applied"] is False
    assert report["mastering_applied"] is False
    baseline_rate, baseline_copy = wavfile.read(output / "baseline.wav")
    candidate_rate, candidate_copy = wavfile.read(output / "keys_routed.wav")
    assert baseline_rate == candidate_rate == sample_rate
    assert baseline_copy.dtype == candidate_copy.dtype == np.float32
    assert baseline_copy.shape == candidate_copy.shape == baseline.shape
    assert np.allclose(baseline_copy, baseline, atol=0.0, rtol=0.0)
    assert np.allclose(candidate_copy, baseline, atol=1e-6, rtol=0.0)
    assert (_sha256(baseline_path), _sha256(candidate_path)) == original_hashes
    persisted = json.loads((output / "comparison_qc.json").read_text())
    assert persisted == report


def test_level_matched_comparison_rejects_peak_ceiling_without_creating_output(
    tmp_path, monkeypatch
):
    from barrot_agent.creative import audio_bundle

    sample_rate = 44100
    time = np.arange(sample_rate, dtype=np.float64) / sample_rate
    mono = 0.95 * np.sin(2.0 * math.pi * 440.0 * time)
    baseline = np.column_stack((mono, mono)).astype(np.float32)
    candidate = (baseline * 0.5).astype(np.float32)
    baseline_path = tmp_path / "hot-baseline.wav"
    candidate_path = tmp_path / "quiet-candidate.wav"
    wavfile.write(baseline_path, sample_rate, baseline)
    wavfile.write(candidate_path, sample_rate, candidate)

    def fake_loudness(samples, rate):
        rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
        return {"integrated_lufs": 20.0 * math.log10(max(rms, 1e-12))}

    def fake_levels(samples, _resample_poly, *, oversample=4):
        values = np.asarray(samples, dtype=np.float64)
        peak = float(np.max(np.abs(values)))
        rms = float(np.sqrt(np.mean(np.square(values))))
        return peak, peak, rms

    monkeypatch.setattr(audio_bundle, "_measure_loudness", fake_loudness)
    monkeypatch.setattr(audio_bundle, "_measure_audio_levels", fake_levels)
    output = tmp_path / "rejected-comparison"
    with pytest.raises(ValueError, match="true-peak ceiling"):
        audio_bundle.create_level_matched_comparison(
            baseline_path, candidate_path, output, true_peak_ceiling_dbtp=-1.0
        )
    assert not output.exists()


def test_level_matched_comparison_rejects_misaligned_source_mixes(tmp_path):
    from barrot_agent.creative.audio_bundle import create_level_matched_comparison

    baseline_path = tmp_path / "baseline.wav"
    candidate_path = tmp_path / "candidate.wav"
    wavfile.write(baseline_path, 44100, np.zeros((1000, 2), dtype=np.float32))
    wavfile.write(candidate_path, 44100, np.zeros((999, 2), dtype=np.float32))
    output = tmp_path / "misaligned-comparison"
    with pytest.raises(ValueError, match="identical channel and sample alignment"):
        create_level_matched_comparison(baseline_path, candidate_path, output)
    assert not output.exists()
