from barrot_agent.cognition.cycle import CognitiveCycle
from barrot_agent.cognition.relativistic_perception import (
    FrameObservation,
    MultiSynchronousRelativisticPerceptionEngine,
)


def test_mrp_synchronizes_multi_timescale_frames():
    engine = MultiSynchronousRelativisticPerceptionEngine(c_horizon=1.0, error_gain=0.35)
    obs = [
        FrameObservation("micro_tick", scale_seconds=1.0, signal=0.80, prediction=0.60, latency_seconds=0.05, confidence=0.95),
        FrameObservation("meso_window", scale_seconds=60.0, signal=0.75, prediction=0.72, latency_seconds=1.0, confidence=0.90),
        FrameObservation("macro_regime", scale_seconds=3600.0, signal=0.70, prediction=0.70, latency_seconds=5.0, confidence=0.85),
    ]
    state = engine.synchronize(obs)
    assert 0.70 <= state.consensus_signal <= 0.80
    assert state.synchrony_index > 0.90
    assert state.frame_weights["micro_tick"] > state.frame_weights["macro_regime"]


def test_cognitive_cycle_perceive_relativistic():
    cycle = CognitiveCycle()
    obs = [
        FrameObservation("fast", scale_seconds=1.0, signal=0.82, prediction=0.70, latency_seconds=0.05, confidence=0.95),
        FrameObservation("slow", scale_seconds=60.0, signal=0.78, prediction=0.75, latency_seconds=1.0, confidence=0.90),
    ]
    claim, mrp_state = cycle.perceive_relativistic(obs, subject="xrp.liquidity")
    assert claim.subject == "xrp.liquidity"
    assert claim.predicate == "relativistic_consensus"
    assert 0.78 <= float(claim.value) <= 0.82
    mem = cycle.retrieve("xrp.liquidity consensus")
    assert mem["tokens"] > 0
