"""AMB-003: autonomous gap discovery reuses the inbound gate.

The gate already extracts the six contract categories from free text. These
tests prove the cognition layer consumes that extractor rather than growing a
second NLP path, and that caller-supplied evidence always wins.
"""
from __future__ import annotations

from barrot_agent.cognition import (
    AmbiguitySignal,
    Disposition,
    MissingInformation,
    assess_ambiguity,
)
from barrot_agent.inbound.gate import GAP_CATEGORIES, discover_gaps

VAGUE = "Review the latest XRP setup and tell me whether to rotate."

SPECIFIC = (
    "Run pytest tests/test_x.py with input data/sample.json, abort on failure, "
    "revert with git checkout -- ., cost limit 5 USD, then verify output matches."
)


def test_discovery_is_deterministic():
    first = discover_gaps(VAGUE)
    second = discover_gaps(VAGUE)
    assert first == second


def test_vague_instruction_reports_all_six_categories():
    categories = [finding.category for finding in discover_gaps(VAGUE)]
    assert tuple(categories) == GAP_CATEGORIES


def test_specific_instruction_closes_every_category():
    assert discover_gaps(SPECIFIC) == ()


def test_naming_a_category_does_not_answer_it():
    # A negated clause is a constraint, not evidence that rollback is defined.
    categories = [finding.category for finding in discover_gaps("Do not roll back.")]
    assert "rollback" in categories


def test_gap_finding_carries_question_and_excerpt():
    findings = discover_gaps(VAGUE)
    assert findings
    payload = findings[0].to_dict()
    assert set(payload) == {"category", "question", "bound_clause"}
    assert payload["question"].endswith("?")


def test_named_but_unanswered_category_carries_the_observed_clause():
    findings = discover_gaps("Report the cost")
    cost = next(item for item in findings if item.category == "cost_or_risk")
    assert cost.bound_clause == "Report the cost"
    assert cost.question.endswith("?")


def test_negated_clause_is_kept_as_evidence_not_an_answer():
    findings = discover_gaps("Do not roll back.")
    rollback = next(item for item in findings if item.category == "rollback")
    assert rollback.bound_clause == "Do not roll back."


def test_assess_ambiguity_defaults_to_no_discovery():
    assessment = assess_ambiguity(VAGUE)
    assert assessment.missing == ()


def test_assess_ambiguity_discovers_through_the_gate():
    assessment = assess_ambiguity(VAGUE, discover=True)
    assert [item.item for item in assessment.missing] == list(GAP_CATEGORIES)
    assert all(item.source == "inbound_gate" for item in assessment.missing)
    assert AmbiguitySignal.INSUFFICIENT_INFORMATION in assessment.signals
    assert assessment.disposition is Disposition.NEEDS_CLARIFICATION
    assert assessment.unresolved is True


def test_explicit_missing_information_overrides_discovery():
    explicit = MissingInformation("timestamp", "the snapshot date decides the setup")
    assessment = assess_ambiguity(VAGUE, missing=[explicit], discover=True)
    assert assessment.missing == (explicit,)
    assert assessment.missing[0].source == "caller"


def test_discovery_is_skipped_when_the_caller_supplies_gaps():
    assessment = assess_ambiguity(
        "Refactor the parser",
        missing=[MissingInformation("target module", "the file is unnamed")],
        discover=True,
    )
    assert len(assessment.missing) == 1
    assert assessment.missing[0].source == "caller"
