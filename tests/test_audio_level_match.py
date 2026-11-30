"""Unit tests for non-destructive, level-matched audio comparisons."""

import json
import math
import sys
import types
import hashlib

import pytest

np = pytest.importorskip("numpy")

from barrot_agent import audio_evaluation


def _fake_wavfile_modules(monkeypatch):
    scipy = types.ModuleType("scipy")
    io_module = types.ModuleType("scipy.io")
    wavfile_module = types.ModuleType("scipy.io.wavfile")
    signal_module = types.ModuleType("scipy.signal")

    def write(target, sample_rate, samples):
        def persist(handle):
            np.savez(handle, sample_rate=int(sample_rate), samples=np.asarray(samples))
        if hasattr(target, "write"):
            persist(target)
        else:
            with open(target, "wb") as handle:
                persist(handle)

    def read(source):
        with open(source, "rb") as handle:
            with np.load(handle, allow_pickle=False) as archive:
                return int(archive["sample_rate"]), archive["samples"]

    wavfile_module.write = write
    wavfile_module.read = read
    signal_module.resample_poly = lambda samples, up, down: samples
    io_module.wavfile = wavfile_module
    scipy.io = io_module
    scipy.signal = signal_module
    monkeypatch.setitem(sys.modules, "scipy", scipy)
    monkeypatch.setitem(sys.modules, "scipy.io", io_module)
    monkeypatch.setitem(sys.modules, "scipy.io.wavfile", wavfile_module)
    monkeypatch.setitem(sys.modules, "scipy.signal", signal_module)
    return wavfile_module


def _fake_measurements(monkeypatch):
    def loudness(samples, _sample_rate):
        rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
        return {"integrated_lufs": 20.0 * math.log10(max(rms, 1e-12))}

    def levels(samples, _resample_poly, *, oversample=4):
        assert oversample == 4
        values = np.asarray(samples, dtype=np.float64)
        peak = float(np.max(np.abs(values)))
        rms = float(np.sqrt(np.mean(np.square(values))))
        return peak, peak, rms

    monkeypatch.setattr(audio_evaluation, "_measure_loudness", loudness)
    monkeypatch.setattr(audio_evaluation, "_measure_audio_levels", levels)


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source_pair(tmp_path, wavfile, *, amplitude=0.1, candidate_scale=0.5, frames=44100):
    time = np.arange(frames, dtype=np.float64) / 44100
    mono = amplitude * np.sin(2.0 * math.pi * 440.0 * time)
    baseline = np.column_stack((mono, mono * 0.8)).astype(np.float32)
    candidate = (baseline * candidate_scale).astype(np.float32)
    baseline_path = tmp_path / "baseline-source.wav"
    candidate_path = tmp_path / "candidate-source.wav"
    wavfile.write(baseline_path, 44100, baseline)
    wavfile.write(candidate_path, 44100, candidate)
    return baseline_path, candidate_path, baseline, candidate


def test_level_matched_comparison_creates_verified_non_destructive_copies(
    tmp_path, monkeypatch
):
    wavfile = _fake_wavfile_modules(monkeypatch)
    _fake_measurements(monkeypatch)
    baseline_path, candidate_path, baseline, _candidate = _source_pair(
        tmp_path, wavfile
    )
    original_hashes = (_sha256(baseline_path), _sha256(candidate_path))
    output = tmp_path / "comparison"

    report = audio_evaluation.create_level_matched_comparison(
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
    assert baseline_rate == candidate_rate == 44100
    assert baseline_copy.dtype == candidate_copy.dtype == np.float32
    assert baseline_copy.shape == candidate_copy.shape == baseline.shape
    assert np.allclose(baseline_copy, baseline, atol=0.0, rtol=0.0)
    assert np.allclose(candidate_copy, baseline, atol=1e-6, rtol=0.0)
    assert (_sha256(baseline_path), _sha256(candidate_path)) == original_hashes
    assert json.loads((output / "comparison_qc.json").read_text()) == report


def test_level_matched_comparison_rejects_peak_ceiling_without_creating_output(
    tmp_path, monkeypatch
):
    wavfile = _fake_wavfile_modules(monkeypatch)
    _fake_measurements(monkeypatch)
    baseline_path, candidate_path, _baseline, _candidate = _source_pair(
        tmp_path, wavfile, amplitude=0.95
    )
    output = tmp_path / "rejected-comparison"
    with pytest.raises(ValueError, match="true-peak ceiling"):
        audio_evaluation.create_level_matched_comparison(
            baseline_path, candidate_path, output, true_peak_ceiling_dbtp=-1.0
        )
    assert not output.exists()


def test_level_matched_comparison_rejects_misaligned_sources(tmp_path, monkeypatch):
    wavfile = _fake_wavfile_modules(monkeypatch)
    _fake_measurements(monkeypatch)
    baseline_path, candidate_path, _baseline, _candidate = _source_pair(
        tmp_path, wavfile, frames=1000
    )
    rate, samples = wavfile.read(candidate_path)
    wavfile.write(candidate_path, rate, samples[:-1])
    output = tmp_path / "misaligned-comparison"
    with pytest.raises(ValueError, match="identical channel and sample alignment"):
        audio_evaluation.create_level_matched_comparison(
            baseline_path, candidate_path, output
        )
    assert not output.exists()


def test_level_matched_comparison_rejects_excessive_gain(tmp_path, monkeypatch):
    wavfile = _fake_wavfile_modules(monkeypatch)
    _fake_measurements(monkeypatch)
    baseline_path, candidate_path, _baseline, _candidate = _source_pair(
        tmp_path, wavfile, candidate_scale=0.01
    )
    output = tmp_path / "excessive-gain"
    with pytest.raises(ValueError, match="exceeds the configured limit"):
        audio_evaluation.create_level_matched_comparison(
            baseline_path, candidate_path, output, max_gain_db=12.0
        )
    assert not output.exists()


def test_level_matched_comparison_refuses_existing_destination(tmp_path, monkeypatch):
    wavfile = _fake_wavfile_modules(monkeypatch)
    _fake_measurements(monkeypatch)
    baseline_path, candidate_path, _baseline, _candidate = _source_pair(
        tmp_path, wavfile
    )
    output = tmp_path / "existing"
    output.mkdir()
    with pytest.raises(FileExistsError, match="already exists"):
        audio_evaluation.create_level_matched_comparison(
            baseline_path, candidate_path, output
        )


def test_level_matched_comparison_rejects_missing_sources(tmp_path, monkeypatch):
    _fake_wavfile_modules(monkeypatch)
    output = tmp_path / "missing"
    with pytest.raises(FileNotFoundError, match="both comparison source mixes"):
        audio_evaluation.create_level_matched_comparison(
            tmp_path / "absent-a.wav", tmp_path / "absent-b.wav", output
        )
    assert not output.exists()
