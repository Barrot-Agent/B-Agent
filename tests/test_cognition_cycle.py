"""Integration tests for the cognitive cycle (CAC-001)."""
from __future__ import annotations

import pytest

from barrot_agent.cognition import ActionDenied, CognitiveCycle


def _cycle(**kwargs) -> CognitiveCycle:
    return CognitiveCycle(
        actions={"verify": lambda value=1.0: value, "boom": lambda: 1 / 0},
        documents=[("audit", "artifact a was fresh at audit time with fingerprint abc")],
        **kwargs,
    )


def _observation(subject="artifact:a"):
    return {
        "subject": subject,
        "predicate": "size_bytes",
        "value": 100,
        "confidence": 1.0,
        "provenance": "filesystem",
    }


def _prediction(subject="artifact:a", confidence=0.9, value=1.0):
    return {
        "subject": subject,
        "predicate": "fresh",
        "value": value,
        "confidence": confidence,
        "uncertainty": 0.1,
        "provenance": "reasoner",
    }


def test_cycle_acts_resolves_and_writes_memory():
    cycle = _cycle()
    result = cycle.step(
        observation=_observation(),
        prediction=_prediction(value=1.0),
        action="verify",
        action_kwargs={"value": 1.0},
        resolve=lambda outcome: outcome,
    )
    assert result.decision == "act"
    assert result.outcome_id
    assert result.error == 0.0
    assert result.memory_sources == ("audit",)
    assert cycle.history == [(0.9, 1.0)]
    assert cycle.state.outcome_for(result.prediction_id) is not None
    assert any(text.startswith("artifact:a predicted") for _, text in cycle.documents)


def test_unsupported_inference_blocks_the_action():
    calls: list[str] = []
    cycle = CognitiveCycle(actions={"verify": lambda: calls.append("ran") or 1.0})
    result = cycle.step(
        observation=_observation("artifact:a"),
        prediction=_prediction("artifact:b"),
        inference={
            "subject": "artifact:b",
            "predicate": "fresh",
            "value": 1.0,
            "confidence": 0.9,
            "provenance": "reasoner",
        },
        action="verify",
        resolve=lambda outcome: outcome,
    )
    assert result.decision == "abstain"
    assert calls == []
    assert result.outcome_id is None
    assert any(finding.code == "UNSUPPORTED_CONCLUSION" for finding in result.findings)


def test_low_calibrated_confidence_blocks_the_action():
    calls: list[str] = []
    cycle = CognitiveCycle(actions={"verify": lambda: calls.append("ran") or 1.0})
    result = cycle.step(
        observation=_observation(),
        prediction=_prediction(confidence=0.2),
        action="verify",
        resolve=lambda outcome: outcome,
    )
    assert result.decision == "abstain"
    assert calls == []


def test_unknown_action_is_denied():
    cycle = _cycle()
    with pytest.raises(ActionDenied, match="not allowlisted"):
        cycle.act("shell")


def test_action_failure_propagates_and_leaves_no_outcome():
    cycle = _cycle()
    with pytest.raises(ZeroDivisionError):
        cycle.step(
            observation=_observation(),
            prediction=_prediction(),
            action="boom",
            resolve=lambda outcome: outcome,
        )
    assert cycle.state.outcome_for(cycle.state.claims[-1].claim_id) is None


def test_learning_changes_the_next_decision():
    """A fitted model lowers an overconfident prediction below the threshold."""
    cycle = _cycle()
    opposite = _prediction(subject="artifact:c", confidence=0.9, value=1.0)
    for _ in range(6):
        cycle.step(
            observation=_observation("artifact:c"),
            prediction=opposite,
            action="verify",
            action_kwargs={"value": 0.0},
            resolve=lambda outcome: outcome,
        )

    first = cycle.step(
        observation=_observation("artifact:d"),
        prediction=_prediction("artifact:d", confidence=0.9),
        action="verify",
        resolve=lambda outcome: outcome,
    )
    assert first.decision == "act"

    cycle.fit_calibration()
    second = cycle.step(
        observation=_observation("artifact:e"),
        prediction=_prediction("artifact:e", confidence=0.9),
        action="verify",
        resolve=lambda outcome: outcome,
    )
    assert second.calibrated_confidence < 0.5
    assert second.decision == "abstain"


def test_state_version_advances_by_one_per_claim():
    cycle = _cycle()
    before = cycle.state.version
    cycle.step(
        observation=_observation(),
        prediction=_prediction(),
        action="verify",
        resolve=lambda outcome: outcome,
    )
    # observation + prediction + outcome
    assert cycle.state.version == before + 3
