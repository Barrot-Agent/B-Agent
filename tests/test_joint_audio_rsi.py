from __future__ import annotations

import pathlib
from experiments.math_discovery.run_joint_audio_rsi_trial import (
    _synthesize_and_measure_audio,
    bootstrap_ci,
)


def test_deterministic_snr_gain_without_clipping(tmp_path: pathlib.Path) -> None:
    base_qc = _synthesize_and_measure_audio(tmp_path / "base.wav", delta_scale=1.0)
    cand_qc = _synthesize_and_measure_audio(tmp_path / "cand.wav", delta_scale=1.2)

    assert base_qc["audio_clipping_count"] == 0.0
    assert cand_qc["audio_clipping_count"] == 0.0
    assert round(cand_qc["audio_peak_snr_db"] - base_qc["audio_peak_snr_db"], 3) == 1.583


def test_bootstrap_ci_rejects_noisy_zero_straddling_deltas() -> None:
    noisy = [-300.0, 250.0, -180.0, 310.0, -90.0, 140.0, -210.0, 290.0, -40.0, 120.0] * 2
    low, high = bootstrap_ci(noisy, n_resamples=1000, seed=42)
    assert low < 0.0 < high
