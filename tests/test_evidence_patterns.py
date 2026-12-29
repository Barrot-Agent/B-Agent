import pytest

from barrot_agent.agi.evidence_patterns import (
    identify_anomalies,
    identify_correlations,
    identify_sequences,
    pattern_report,
)


def test_sequences_reports_maximal_monotonic_runs_with_indices():
    assert identify_sequences([1, 2, 3, 2, 1]) == [
        {"start_index": 0, "end_index": 2, "direction": "increasing", "values": [1.0, 2.0, 3.0]},
        {"start_index": 2, "end_index": 4, "direction": "decreasing", "values": [3.0, 2.0, 1.0]},
    ]


def test_sequences_ignore_non_numeric_and_boolean_values():
    assert identify_sequences([1, True, 2, 3, 4]) == [
        {"start_index": 2, "end_index": 4, "direction": "increasing", "values": [2.0, 3.0, 4.0]}
    ]


def test_correlations_are_pearson_and_explicitly_non_causal():
    result = identify_correlations([
        {"x": 1, "y": 2}, {"x": 2, "y": 4}, {"x": 3, "y": 6}
    ])
    assert len(result) == 1
    assert result[0]["pearson_r"] == pytest.approx(1.0)
    assert result[0]["sample_size"] == 3
    assert result[0]["interpretation"] == "association_only; not_causation"


def test_correlations_skip_constant_or_misaligned_columns():
    assert identify_correlations([
        {"x": 1, "constant": 2}, {"x": 2}, {"x": 3, "constant": 2}
    ]) == []


def test_anomalies_use_tukey_iqr_and_retain_original_index():
    result = identify_anomalies([1, 2, 2, 3, 100])
    assert len(result) == 1
    assert result[0]["index"] == 4
    assert result[0]["value"] == 100.0
    assert result[0]["method"] == "Tukey 1.5*IQR"


def test_pattern_report_does_not_fabricate_confidence_or_emergence():
    report = pattern_report([1, 2, 3])
    assert report["confidence"] is None
    assert "No calibrated confidence model" in report["confidence_semantics"]
    assert report["patterns"]["emergent_properties"]["status"] == "not_assessed"
    assert report["patterns"]["correlations"] == []


def test_pattern_report_rejects_string_as_dataset():
    with pytest.raises(TypeError):
        pattern_report("not a dataset")

def test_correlations_pair_values_by_original_row_not_compacted_order():
    result = identify_correlations([
        {"x": 1, "y": 2},
        {"x": 2},
        {"x": 3, "y": 6},
        {"x": 4, "y": 8},
    ])
    assert len(result) == 1
    assert result[0]["row_indices"] == [0, 2, 3]
    assert result[0]["pearson_r"] == pytest.approx(1.0)


def test_agi_engine_exposes_pattern_report_without_fixed_confidence():
    from barrot_agent.agi.agi_reasoning import AGIReasoningEngine

    report = AGIReasoningEngine().advanced_pattern_recognition([1, 2, 3])
    assert report["patterns"]["sequences"][0]["direction"] == "increasing"
    assert report["confidence"] is None
    assert report["timestamp"]
