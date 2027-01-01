"""Multi-Synchronous Relativistic Perception (MRP) Engine.

Synthesizes asynchronous observations across micro, meso, and macro temporal frames,
weighting each frame by causal-horizon dilation and prediction-error residuals.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Sequence


@dataclass(frozen=True)
class FrameObservation:
    frame_id: str
    scale_seconds: float
    signal: float
    prediction: float
    latency_seconds: float = 0.0
    confidence: float = 1.0


@dataclass
class RelativisticPerceptionState:
    consensus_signal: float
    prediction_error: float
    synchrony_index: float
    frame_weights: dict[str, float] = field(default_factory=dict)


class MultiSynchronousRelativisticPerceptionEngine:
    """Fuses multi-timescale perceptual streams with relativistic causal-horizon discounting."""

    def __init__(self, c_horizon: float = 1.0, error_gain: float = 0.35) -> None:
        self.c_horizon = max(c_horizon, 1e-6)
        self.error_gain = error_gain

    def lorentz_dilation(
        self, latency_seconds: float, scale_seconds: float, max_beta: float = 0.99
    ) -> float:
        beta = min(max_beta, abs(latency_seconds) / (max(scale_seconds, 1e-6) * self.c_horizon + 1e-6))
        return 1.0 / math.sqrt(max(1e-6, 1.0 - beta * beta))

    def synchronize(
        self, observations: Sequence[FrameObservation], synchrony_scale: float = 1.0
    ) -> RelativisticPerceptionState:
        if not observations:
            return RelativisticPerceptionState(0.0, 0.0, 1.0, {})

        weights: dict[str, float] = {}
        weighted_sum = 0.0
        error_sum = 0.0
        total_w = 0.0

        for obs in observations:
            gamma = self.lorentz_dilation(obs.latency_seconds, obs.scale_seconds)
            err = obs.signal - obs.prediction
            salience = 1.0 + self.error_gain * abs(err)
            w = max(1e-6, (obs.confidence * salience) / gamma)
            weights[obs.frame_id] = round(w, 6)
            weighted_sum += w * obs.signal
            error_sum += w * err
            total_w += w

        consensus = weighted_sum / total_w
        mean_err = error_sum / total_w
        variance = sum(weights[o.frame_id] * (o.signal - consensus) ** 2 for o in observations) / total_w
        synchrony = 1.0 / (1.0 + synchrony_scale * math.sqrt(max(0.0, variance)))

        return RelativisticPerceptionState(
            consensus_signal=round(consensus, 6),
            prediction_error=round(mean_err, 6),
            synchrony_index=round(synchrony, 6),
            frame_weights=weights,
        )


__all__ = [
    "FrameObservation",
    "RelativisticPerceptionState",
    "MultiSynchronousRelativisticPerceptionEngine",
]


def synchronize_with_consensus_feedback(
    engine: MultiSynchronousRelativisticPerceptionEngine,
    observations: Sequence[FrameObservation],
    micro_scale_cutoff: float = 0.25,
    synchrony_scale: float = 1.0,
) -> RelativisticPerceptionState:
    """Two-pass synchronization feeding global consensus back into high-latency micro frames."""
    initial = engine.synchronize(observations, synchrony_scale=synchrony_scale)
    refined = [
        FrameObservation(
            frame_id=obs.frame_id,
            scale_seconds=obs.scale_seconds,
            signal=obs.signal,
            prediction=initial.consensus_signal if obs.scale_seconds <= micro_scale_cutoff else obs.prediction,
            latency_seconds=obs.latency_seconds,
            confidence=obs.confidence,
        )
        for obs in observations
    ]
    return engine.synchronize(refined, synchrony_scale=synchrony_scale)


def replay_buffered_frames(
    engine: MultiSynchronousRelativisticPerceptionEngine,
    observations: Sequence[FrameObservation],
    replay_offset_seconds: float = 0.010,
    synchrony_scale: float = 1.0,
) -> RelativisticPerceptionState:
    """Buffer incoming frames and replay with a deterministic 10ms causal offset for BridgeSync alignment."""
    shifted = [
        FrameObservation(
            frame_id=obs.frame_id,
            scale_seconds=obs.scale_seconds,
            signal=obs.signal,
            prediction=obs.prediction,
            latency_seconds=max(0.0, obs.latency_seconds + replay_offset_seconds),
            confidence=obs.confidence,
        )
        for obs in observations
    ]
    return synchronize_with_consensus_feedback(engine, shifted, synchrony_scale=synchrony_scale)
