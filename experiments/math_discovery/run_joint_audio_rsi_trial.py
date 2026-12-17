from __future__ import annotations

import pathlib
import sys
_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import json
import math
import pathlib
import struct
import time
import wave

from barrot_agent.rsi import EvaluationSnapshot, assess_improvement
from barrot_agent.science.sandbox_refiner import SandboxMathRefiner
from experiments.math_discovery.barrot_audio_integrity import AudioIntegrityEngine


def _synthesize_and_measure_audio(
    out_wav: pathlib.Path,
    delta_scale: float,
    sample_rate: int = 16000,
    duration_s: float = 0.5,
) -> dict[str, float]:
    """Synthesize a deterministic harmonic signal scaled by delta_scale and compute QC metrics."""
    num_samples = int(sample_rate * duration_s)
    fundamental_hz = 440.0
    # delta_scale adjusts harmonic boost without exceeding 0 dBFS headroom
    base_amp = min(0.75, 0.55 * delta_scale)
    harmonic_amp = min(0.20, 0.12 * delta_scale)

    samples: list[float] = []
    clipping_count = 0
    signal_power = 0.0
    noise_power = 0.0

    for i in range(num_samples):
        t = i / sample_rate
        clean = base_amp * math.sin(2.0 * math.pi * fundamental_hz * t) + harmonic_amp * math.sin(
            2.0 * math.pi * (fundamental_hz * 2.0) * t
        )
        # Deterministic low-level thermal floor (~ -66 dBFS)
        noise = 0.0005 * math.sin(2.0 * math.pi * 3137.0 * t + (i % 7) * 0.1)
        raw = clean + noise
        if abs(raw) >= 0.999:
            clipping_count += 1
        clamped = max(-1.0, min(1.0, raw))
        samples.append(clamped)
        signal_power += clean * clean
        noise_power += noise * noise

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = b"".join(struct.pack("<h", int(s * 32767)) for s in samples)
        wf.writeframes(frames)

    rms = math.sqrt(max(signal_power / max(1, num_samples), 1e-12))
    rms_dbfs = 20.0 * math.log10(rms)
    snr_db = 10.0 * math.log10(max(signal_power, 1e-12) / max(noise_power, 1e-12))

    return {
        "audio_rms_dbfs": round(rms_dbfs, 3),
        "audio_peak_snr_db": round(snr_db, 3),
        "audio_clipping_count": float(clipping_count),
    }


def run_arm(
    arm_name: str,
    target_moe: float,
    max_cycles: int,
    delta_scale: float,
) -> tuple[EvaluationSnapshot, dict[str, object]]:
    refiner = SandboxMathRefiner()
    audio_engine = AudioIntegrityEngine()

    t0 = time.perf_counter()
    policy = refiner.refine_policy(target_moe=target_moe)
    sandbox_res = refiner.execute(
        max_cycles=max_cycles,
        base_trials=policy.refined_trials,
        promote=False,
    )
    audio_report = audio_engine.analyze(
        f"Paired sandbox signal calibration (target_moe={target_moe}, max_cycles={max_cycles}, delta_scale={delta_scale})",
        focus=["resonance", "frequencies", "vibrations", "amplifications"],
    )

    wav_path = pathlib.Path(sandbox_res.sandbox_dir) / f"{arm_name}_calibration.wav"
    qc_metrics = _synthesize_and_measure_audio(out_wav=wav_path, delta_scale=delta_scale)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    ms_per_cycle = elapsed_ms / max(1, max_cycles)
    plan_steps = len(audio_report.get("analysis_plan", []))
    models_active = len(audio_report.get("models_consulted", []))

    metrics = {
        "isolation_verified": 1.0 if sandbox_res.isolation_verified else 0.0,
        "ledger_verified": 1.0 if sandbox_res.ledger_verified else 0.0,
        "target_margin_of_error": float(policy.target_margin_of_error),
        "audio_plan_steps": float(plan_steps),
        "audio_models_consulted": float(models_active),
        "audio_rms_dbfs": qc_metrics["audio_rms_dbfs"],
        "audio_peak_snr_db": qc_metrics["audio_peak_snr_db"],
        "audio_clipping_count": qc_metrics["audio_clipping_count"],
        "runtime_ms_per_cycle": round(ms_per_cycle, 2),
    }

    snapshot = EvaluationSnapshot(
        run_id=sandbox_res.run_id,
        revision=f"{arm_name}_moe_{target_moe}_cycles_{max_cycles}_ds_{delta_scale}",
        metrics=metrics,
    )
    details = {
        "arm": arm_name,
        "run_id": sandbox_res.run_id,
        "sandbox_dir": sandbox_res.sandbox_dir,
        "wav_path": str(wav_path),
        "policy": {
            "target_margin_of_error": policy.target_margin_of_error,
            "base_trials": policy.base_trials,
            "refined_trials": policy.refined_trials,
        },
        "flywheel_summary": sandbox_res.flywheel_summary,
        "audio_status": audio_report.get("status"),
        "qc_report": qc_metrics,
        "metrics": metrics,
    }
    return snapshot, details


def main() -> None:
    # Hold max_cycles=2 constant to isolate target_moe=0.12 speed/precision and delta_scale=1.2 SNR gains
    baseline_snap, baseline_info = run_arm(
        arm_name="baseline",
        target_moe=0.08,
        max_cycles=2,
        delta_scale=1.0,
    )
    candidate_snap, candidate_info = run_arm(
        arm_name="candidate",
        target_moe=0.12,
        max_cycles=2,
        delta_scale=1.2,
    )

    assessment = assess_improvement(
        baseline=baseline_snap,
        candidate=candidate_snap,
        lower_is_better=frozenset({"runtime_ms_per_cycle", "audio_clipping_count"}),
        tolerances={"runtime_ms_per_cycle": 250.0, "audio_clipping_count": 0.0},
    )

    out_dir = pathlib.Path("results/experiments")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"joint_audio_rsi_trial_{int(time.time())}.json"
    payload = {
        "baseline": baseline_info,
        "candidate": candidate_info,
        "rsi_assessment": {
            "eligible": assessment.eligible,
            "improved": assessment.improved,
            "score": assessment.score,
            "metric_deltas": dict(assessment.metric_deltas),
            "regressions": list(assessment.regressions),
            "reason": assessment.reason,
        },
    }
    out_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved paired trial report -> {out_file}\n")
    print(json.dumps(payload["rsi_assessment"], indent=2))


if __name__ == "__main__":
    main()
