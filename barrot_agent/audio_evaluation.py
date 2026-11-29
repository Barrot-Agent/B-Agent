"""Non-destructive audio comparison helpers used by the production benchmark."""

from __future__ import annotations

import json
import math
from pathlib import Path

from barrot_agent.creative.audio_bundle import (
    _dbfs,
    _sha256_file,
    _write_float32_wav,
)
from barrot_agent.creative.audio_render import _measure_audio_levels, _measure_loudness


def create_level_matched_comparison(
    baseline_mix_path: str | Path,
    candidate_mix_path: str | Path,
    destination_dir: str | Path,
    *,
    true_peak_ceiling_dbtp: float = -1.0,
    max_gain_db: float = 12.0,
) -> dict[str, object]:
    """Create separate listening copies matched by integrated LUFS.

    Only linear gain is applied to the candidate comparison copy. The original
    production mixes are never modified; no limiter, compressor, EQ or mastering
    is applied. SciPy is imported at runtime so non-audio Barrot installations
    do not acquire the optional audio stack.
    """
    import numpy as np
    from scipy.io import wavfile
    from scipy.signal import resample_poly

    baseline_path = Path(baseline_mix_path)
    candidate_path = Path(candidate_mix_path)
    target = Path(destination_dir)
    if target.exists():
        raise FileExistsError(f"comparison destination already exists: {target}")
    if not baseline_path.is_file() or not candidate_path.is_file():
        raise FileNotFoundError("both comparison source mixes must exist")
    if (
        not math.isfinite(float(true_peak_ceiling_dbtp))
        or not -20.0 <= float(true_peak_ceiling_dbtp) < 0.0
    ):
        raise ValueError("true_peak_ceiling_dbtp must be between -20 and 0 dBTP")
    if not math.isfinite(float(max_gain_db)) or not 0.0 < float(max_gain_db) <= 24.0:
        raise ValueError("max_gain_db must be greater than 0 and at most 24 dB")

    def read_stereo(path: Path):
        sample_rate, raw = wavfile.read(path)
        if not isinstance(sample_rate, (int, np.integer)) or int(sample_rate) < 8000:
            raise ValueError(f"{path.name} has an invalid sample rate")
        samples = np.asarray(raw)
        if samples.ndim != 2 or samples.shape[1] != 2 or samples.shape[0] == 0:
            raise ValueError(f"{path.name} must contain non-empty stereo audio")
        if np.issubdtype(samples.dtype, np.unsignedinteger):
            info = np.iinfo(samples.dtype)
            midpoint = float(info.max + 1) / 2.0
            samples = (samples.astype(np.float64) - midpoint) / midpoint
        elif np.issubdtype(samples.dtype, np.signedinteger):
            info = np.iinfo(samples.dtype)
            scale = float(max(abs(info.min), info.max + 1))
            samples = samples.astype(np.float64) / scale
        elif np.issubdtype(samples.dtype, np.floating):
            samples = samples.astype(np.float64)
        else:
            raise TypeError(f"{path.name} uses an unsupported WAV sample format")
        if not np.isfinite(samples).all() or float(np.max(np.abs(samples))) > 1.0:
            raise ValueError(f"{path.name} contains non-finite or out-of-range samples")
        return int(sample_rate), samples

    baseline_rate, baseline = read_stereo(baseline_path)
    candidate_rate, candidate = read_stereo(candidate_path)
    if baseline_rate != candidate_rate:
        raise ValueError("comparison mixes must use the same sample rate")
    if baseline.shape != candidate.shape:
        raise ValueError("comparison mixes must have identical channel and sample alignment")

    baseline_lufs = _measure_loudness(baseline, baseline_rate).get("integrated_lufs")
    candidate_lufs = _measure_loudness(candidate, candidate_rate).get("integrated_lufs")
    if (
        isinstance(baseline_lufs, bool)
        or not isinstance(baseline_lufs, (int, float))
        or not math.isfinite(float(baseline_lufs))
        or isinstance(candidate_lufs, bool)
        or not isinstance(candidate_lufs, (int, float))
        or not math.isfinite(float(candidate_lufs))
    ):
        raise ValueError("both comparison mixes require measured integrated loudness")

    gain_db = float(baseline_lufs) - float(candidate_lufs)
    if abs(gain_db) > float(max_gain_db):
        raise ValueError(
            f"required comparison gain {gain_db:.3f} dB exceeds the configured limit"
        )
    gain_linear = 10.0 ** (gain_db / 20.0)
    baseline_output = np.asarray(baseline, dtype=np.float32)
    candidate_output = np.asarray(candidate * gain_linear, dtype=np.float32)
    if not np.isfinite(candidate_output).all():
        raise ValueError("level-matched candidate contains non-finite samples")

    def levels(samples, label: str) -> dict[str, float | int]:
        sample_peak, true_peak, rms = _measure_audio_levels(
            samples, resample_poly, oversample=4
        )
        if not all(math.isfinite(float(value)) for value in (sample_peak, true_peak, rms)):
            raise ValueError(f"{label} has invalid peak/RMS measurements")
        true_peak_dbtp = _dbfs(float(true_peak))
        if (
            float(sample_peak) >= 1.0
            or float(true_peak) >= 1.0
            or true_peak_dbtp > float(true_peak_ceiling_dbtp)
        ):
            raise ValueError(
                f"{label} exceeds the requested true-peak ceiling "
                f"({true_peak_dbtp:.3f} dBTP)"
            )
        return {
            "peak_dbfs": _dbfs(float(sample_peak)),
            "true_peak_dbtp": true_peak_dbtp,
            "rms_dbfs": _dbfs(float(rms)),
            "clip_sample_count": int(np.count_nonzero(np.abs(samples) >= 1.0)),
        }

    baseline_levels = levels(baseline_output, "baseline comparison copy")
    candidate_levels = levels(candidate_output, "candidate comparison copy")
    target.mkdir(parents=True, exist_ok=False)
    baseline_output_path = target / "baseline.wav"
    candidate_output_path = target / "keys_routed.wav"
    _write_float32_wav(baseline_output_path, baseline_output, baseline_rate, wavfile)
    _write_float32_wav(candidate_output_path, candidate_output, candidate_rate, wavfile)

    output_baseline_rate, output_baseline = wavfile.read(baseline_output_path)
    output_candidate_rate, output_candidate = wavfile.read(candidate_output_path)
    if (
        output_baseline_rate != baseline_rate
        or output_candidate_rate != candidate_rate
        or output_baseline.shape != baseline.shape
        or output_candidate.shape != candidate.shape
        or output_baseline.dtype != np.float32
        or output_candidate.dtype != np.float32
    ):
        raise RuntimeError("level-matched comparison WAV verification failed")

    output_baseline_lufs = _measure_loudness(
        output_baseline.astype(np.float64), baseline_rate
    ).get("integrated_lufs")
    output_candidate_lufs = _measure_loudness(
        output_candidate.astype(np.float64), candidate_rate
    ).get("integrated_lufs")
    if (
        isinstance(output_baseline_lufs, bool)
        or not isinstance(output_baseline_lufs, (int, float))
        or not math.isfinite(float(output_baseline_lufs))
        or isinstance(output_candidate_lufs, bool)
        or not isinstance(output_candidate_lufs, (int, float))
        or not math.isfinite(float(output_candidate_lufs))
    ):
        raise RuntimeError("level-matched output loudness could not be measured")
    loudness_delta = abs(float(output_baseline_lufs) - float(output_candidate_lufs))
    if loudness_delta > 0.1:
        raise RuntimeError(
            f"level-matched output differs by {loudness_delta:.3f} LU; tolerance is 0.1 LU"
        )

    report: dict[str, object] = {
        "schema_version": "barrot.audio.level-matched-comparison.v1",
        "status": "PASS",
        "method": "integrated_loudness_match_by_linear_gain_only",
        "sample_rate_hz": baseline_rate,
        "sample_count": int(baseline.shape[0]),
        "channels": 2,
        "duration_seconds": float(baseline.shape[0] / baseline_rate),
        "target_integrated_lufs": float(baseline_lufs),
        "output_loudness_tolerance_lu": 0.1,
        "output_loudness_delta_lu": loudness_delta,
        "true_peak_ceiling_dbtp": float(true_peak_ceiling_dbtp),
        "baseline": {
            "source_sha256": _sha256_file(baseline_path),
            "output_path": baseline_output_path.name,
            "output_sha256": _sha256_file(baseline_output_path),
            "input_integrated_lufs": float(baseline_lufs),
            "output_integrated_lufs": float(output_baseline_lufs),
            "gain_db": 0.0,
            **baseline_levels,
        },
        "candidate": {
            "source_sha256": _sha256_file(candidate_path),
            "output_path": candidate_output_path.name,
            "output_sha256": _sha256_file(candidate_output_path),
            "input_integrated_lufs": float(candidate_lufs),
            "output_integrated_lufs": float(output_candidate_lufs),
            "gain_db": gain_db,
            "gain_linear": gain_linear,
            **candidate_levels,
        },
        "limiting_applied": False,
        "compression_applied": False,
        "eq_applied": False,
        "mastering_applied": False,
        "source_files_modified": False,
    }
    with (target / "comparison_qc.json").open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True, allow_nan=False)
        handle.write("\n")
    return report
