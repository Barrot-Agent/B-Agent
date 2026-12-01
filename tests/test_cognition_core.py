"""Unit tests for the four cognition primitives (CAC-001)."""
from __future__ import annotations

import pytest

from barrot_agent.cognition import (
    CalibrationModel,
    ClaimKind,
    CognitiveState,
    Observation,
    StateError,
    blocking,
    check_state,
    discover,
    holding,
    new_state,
)


# ------------------------------------------------------------------- state
def test_add_increments_version_and_stamps_the_claim():
    state, claim = new_state().add(
        kind=ClaimKind.OBSERVED,
        subject="artifact:a",
        predicate="exists",
        value=True,
        confidence=1.0,
        provenance="test",
    )
    assert state.version == 1
    assert claim.state_version == 1
    assert claim.claim_id
    assert claim.kind == "observed"


def test_state_round_trips_through_json_shape():
    state, _ = new_state().add(
        kind=ClaimKind.PREDICTION,
        subject="artifact:a",
        predicate="fresh",
        value=1,
        confidence=0.7,
        uncertainty=0.2,
        provenance="test",
    )
    payload = state.to_dict()
    restored = CognitiveState.from_dict(payload)
    assert restored.version == state.version
    assert restored.digest == state.digest
    assert restored.claims == state.claims


def test_tampered_state_is_rejected():
    state, _ = new_state().add(
        kind=ClaimKind.OBSERVED, subject="a", predicate="p", value=1,
        confidence=1.0, provenance="test",
    )
    payload = state.to_dict()
    payload["claims"][0]["value"] = 2
    with pytest.raises(StateError, match="digest"):
        CognitiveState.from_dict(payload)


def test_confidence_outside_the_unit_interval_is_rejected():
    with pytest.raises(StateError, match="confidence"):
        new_state().add(
            kind=ClaimKind.OBSERVED, subject="a", predicate="p", value=1,
            confidence=1.5, provenance="test",
        )


def test_missing_provenance_is_rejected():
    with pytest.raises(StateError, match="provenance"):
        new_state().add(
            kind=ClaimKind.OBSERVED, subject="a", predicate="p", value=1,
            confidence=1.0, provenance=" ",
        )


# ------------------------------------------------------------ metacognition
def test_inference_without_observation_is_unsupported():
    state, _ = new_state().add(
        kind=ClaimKind.INFERRED, subject="artifact:a", predicate="fresh",
        value=True, confidence=0.9, provenance="reasoner",
    )
    findings = check_state(state)
    assert [finding.code for finding in findings] == ["UNSUPPORTED_CONCLUSION"]
    assert blocking(findings)


def test_inference_with_observation_is_supported():
    state, _ = new_state().add(
        kind=ClaimKind.OBSERVED, subject="artifact:a", predicate="size",
        value=10, confidence=1.0, provenance="fs",
    )
    state, _ = state.add(
        kind=ClaimKind.INFERRED, subject="artifact:a", predicate="fresh",
        value=True, confidence=0.9, provenance="reasoner",
    )
    assert [finding.code for finding in check_state(state)] == []


def test_conflicting_values_are_a_contradiction():
    state, _ = new_state().add(
        kind=ClaimKind.OBSERVED, subject="artifact:a", predicate="fresh",
        value=True, confidence=1.0, provenance="fs",
    )
    state, _ = state.add(
        kind=ClaimKind.INFERRED, subject="artifact:a", predicate="fresh",
        value=False, confidence=0.8, provenance="reasoner",
    )
    codes = [finding.code for finding in check_state(state)]
    assert "CONTRADICTION" in codes
    assert blocking(check_state(state))


def test_low_confidence_and_unresolved_prediction_are_warnings():
    state, _ = new_state().add(
        kind=ClaimKind.PREDICTION, subject="artifact:a", predicate="fresh",
        value=True, confidence=0.2, uncertainty=0.6, provenance="reasoner",
    )
    findings = check_state(state)
    codes = {finding.code for finding in findings}
    assert "LOW_CONFIDENCE" in codes
    assert "HIGH_UNCERTAINTY" in codes
    assert "UNRESOLVED_PREDICTION" in codes
    assert not blocking(findings)


# ---------------------------------------------------------------- relations
def _series(pairs):
    return [
        Observation(subject=subject, domain=domain, key="size", value=value, source="fixture")
        for subject, domain, value in pairs
    ]


def test_a_real_relation_holds():
    observations = []
    for index in range(10):
        observations.append(Observation(f"s{index}", "files", "size", float(index), "fixture"))
        observations.append(
            Observation(f"s{index}", "tests", "size", float(index) * 2 + 1, "fixture")
        )
    relations = discover(observations)
    assert len(relations) == 1
    assert relations[0].holds
    assert relations[0].support == 10
    assert abs(relations[0].coefficient) > 0.99


def test_constant_series_is_rejected():
    observations = []
    for index in range(10):
        observations.append(Observation(f"s{index}", "files", "size", float(index), "fixture"))
        observations.append(Observation(f"s{index}", "tests", "size", 5.0, "fixture"))
    relations = discover(observations)
    assert relations[0].holds is False
    assert relations[0].reason == "constant series"


def test_insufficient_support_is_rejected():
    observations = []
    for index in range(3):
        observations.append(Observation(f"s{index}", "files", "size", float(index), "fixture"))
        observations.append(Observation(f"s{index}", "tests", "size", float(index) + 1, "fixture"))
    relations = discover(observations)
    assert relations[0].holds is False
    assert relations[0].reason == "insufficient support"


def test_single_point_dependence_is_rejected():
    observations = []
    for index in range(10):
        observations.append(Observation(f"s{index}", "files", "size", float(index), "fixture"))
        value = 0.0 if index == 9 else float(index)
        observations.append(Observation(f"s{index}", "tests", "size", value, "fixture"))
    relations = discover(observations, min_abs_coefficient=0.5, max_single_point_delta=0.3)
    assert relations[0].holds is False
    assert holding(relations) == []


# -------------------------------------------------------------- calibration
def test_unfitted_model_is_the_identity():
    model = CalibrationModel()
    assert model.fitted is False
    assert model.predict(0.73) == 0.73


def test_fitting_improves_brier_on_overconfident_data():
    pairs = [(0.9, 1.0), (0.9, 0.0), (0.9, 1.0), (0.9, 0.0)]
    model = CalibrationModel(bins=5).fit(pairs)
    raw = model.score(pairs)
    adjusted = [(model.predict(confidence), outcome) for confidence, outcome in pairs]
    calibrated = model.score(adjusted)
    assert raw["brier"] == pytest.approx(0.41)
    assert calibrated["brier"] == pytest.approx(0.25)
    assert calibrated["brier"] < raw["brier"]


def test_model_round_trips(tmp_path):
    model = CalibrationModel(bins=5).fit([(0.2, 0.0), (0.2, 0.0), (0.8, 1.0)])
    path = model.save(tmp_path / "model.json")
    restored = CalibrationModel.load(path)
    assert restored.to_dict() == model.to_dict()
    assert restored.predict(0.8) == model.predict(0.8)
