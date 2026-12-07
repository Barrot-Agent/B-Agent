"""Behavioural tests for ambiguity handling (AMB-001).

Each case must show that the ambiguity is preserved and classified, not that it
was explained away. The last block proves the improvement reuses the existing
cognitive state instead of adding a parallel store or registry.
"""
from __future__ import annotations

import barrot_agent.cognition.ambiguity as ambiguity_module
from barrot_agent.cognition import (
    AmbiguitySignal,
    ClaimKind,
    CognitiveCycle,
    Conflict,
    Disposition,
    Interpretation,
    MissingInformation,
    assess_ambiguity,
    blocking,
    check_state,
    record_ambiguity,
)


def _cycle() -> CognitiveCycle:
    return CognitiveCycle()


def _two_readings() -> list[Interpretation]:
    return [
        Interpretation(
            label="reuse",
            statement="Improve the existing ambiguity handling in cognition.",
            confidence=0.6,
            assumptions=("cognition is the shared layer",),
            reversible=True,
        ),
        Interpretation(
            label="new-tool",
            statement="Add a separate ambiguity tool for the five missions.",
            confidence=0.4,
            assumptions=("missions need an independent tool",),
        ),
    ]


def _claims(state, kind: ClaimKind):
    return state.by_kind(kind)


# --------------------------------------------------------------- provenance
def test_assessment_keeps_provenance_in_the_public_record():
    assessment = assess_ambiguity(
        "Review the setup", provenance="mission:test:provenance"
    )
    assert assessment.provenance == "mission:test:provenance"
    assert assessment.to_dict()["provenance"] == "mission:test:provenance"


def test_assessment_has_a_default_provenance():
    assessment = assess_ambiguity("Review the setup")
    assert assessment.provenance == "ambiguity:assessment"
    assert assessment.to_dict()["provenance"] == "ambiguity:assessment"


# ------------------------------------------------------------------ case A
def test_amb_001_a_two_interpretations_stay_distinguishable_and_non_fatal():
    cycle = _cycle()
    assessment = cycle.consider_ambiguity(
        "Improve how Barrot handles incomplete instructions.",
        interpretations=_two_readings(),
    )

    assert assessment.disposition is Disposition.PRESERVE_AND_COMPARE
    assert assessment.is_blocking is False
    assert assessment.unresolved is True
    assert AmbiguitySignal.MULTIPLE_INTERPRETATIONS in assessment.signals
    assert [item.label for item in assessment.interpretations] == ["reuse", "new-tool"]
    assert assessment.interpretations[0].statement != assessment.interpretations[1].statement

    base = f"ambiguity:{assessment.ambiguity_id}"
    left = cycle.state.by_subject(f"{base}:interpretation:reuse")
    right = cycle.state.by_subject(f"{base}:interpretation:new-tool")
    assert left and right
    assert left[0].claim_id != right[0].claim_id
    assert left[0].value != right[0].value

    findings = check_state(cycle.state)
    assert not blocking(findings)
    assert not any(item.code == "CONTRADICTION" for item in findings)


# ------------------------------------------------------------------ case B
def test_amb_001_b_missing_information_blocks_irreversible_action_only():
    calls = {"count": 0}

    def publish() -> str:
        calls["count"] += 1
        return "published"

    cycle = CognitiveCycle(actions={"publish": publish})
    assessment = cycle.consider_ambiguity(
        "Publish the release.",
        missing=[
            MissingInformation(
                item="release target",
                why="the destination decides whether the action is reversible",
                required_for="safe_execution",
            )
        ],
    )

    assert assessment.disposition is Disposition.NEEDS_CLARIFICATION
    assert assessment.is_blocking is True
    assert assessment.unresolved is True
    assert AmbiguitySignal.INSUFFICIENT_INFORMATION in assessment.signals
    assert calls["count"] == 0

    base = f"ambiguity:{assessment.ambiguity_id}"
    recorded = cycle.state.by_subject(f"{base}:missing:release-target")
    assert recorded and recorded[0].kind == ClaimKind.UNKNOWN.value
    assert recorded[0].confidence == 0.0
    assert recorded[0].uncertainty == 1.0
    assert "release target" in recorded[0].value["item"]

    findings = check_state(cycle.state)
    assert not blocking(findings)
    assert any(item.code == "HIGH_UNCERTAINTY" for item in findings)


# ------------------------------------------------------------------ case C
def test_amb_001_c_conflicting_sources_are_preserved_not_collapsed():
    cycle = _cycle()
    assessment = cycle.consider_ambiguity(
        "Use the current mission count.",
        conflicts=[
            Conflict(
                topic="mission count",
                statements=(
                    ("mission_portfolio", "five missions are active"),
                    ("scheduler_state", "three missions are active"),
                ),
            )
        ],
    )

    assert assessment.disposition is Disposition.PRESERVE_AND_COMPARE
    assert assessment.is_blocking is False
    assert assessment.unresolved is True
    assert AmbiguitySignal.CONFLICTING_SOURCES in assessment.signals

    conflict = assessment.conflicts[0]
    assert conflict.resolved is False
    assert len(conflict.statements) == 2
    assert dict(conflict.statements)["mission_portfolio"] == "five missions are active"
    assert dict(conflict.statements)["scheduler_state"] == "three missions are active"

    base = f"ambiguity:{assessment.ambiguity_id}"
    recorded = cycle.state.by_subject(f"{base}:conflict:mission-count")
    assert recorded and recorded[0].kind == ClaimKind.OBSERVED.value
    assert recorded[0].value["resolved"] is False
    assert len(recorded[0].value["statements"]) == 2

    findings = check_state(cycle.state)
    assert not blocking(findings)
    assert not any(item.code == "CONTRADICTION" for item in findings)


# ------------------------------------------------------------------ case D
def test_amb_001_d_vague_instruction_advances_only_through_reversible_work():
    cycle = _cycle()
    assessment = cycle.consider_ambiguity(
        "Make it better.",
        reversible_step="write the assessment to a scratch branch and keep the old path",
    )

    assert assessment.disposition is Disposition.SAFE_TO_PROCEED
    assert assessment.is_blocking is False
    assert assessment.unresolved is False
    assert AmbiguitySignal.REVERSIBLE_PATH in assessment.signals
    assert assessment.reversible_step.startswith("write the assessment")

    base = f"ambiguity:{assessment.ambiguity_id}"
    recorded = cycle.state.by_subject(base)
    assert recorded and recorded[0].predicate == "instruction"
    assert recorded[0].value == "Make it better."

    findings = check_state(cycle.state)
    assert not blocking(findings)


# ------------------------------------------------------------------ case E
def test_amb_001_e_overlap_reuses_existing_capability_instead_of_duplicating():
    cycle = _cycle()
    assessment = cycle.consider_ambiguity(
        "Add an ambiguity assessment tool.",
        proposed_capability="ambiguity assessment",
        known_capabilities=("ambiguity_assessment", "gist_memory", "calibration"),
    )

    assert assessment.disposition is Disposition.REUSE_EXISTING
    assert assessment.is_blocking is False
    assert assessment.unresolved is False
    assert AmbiguitySignal.CAPABILITY_OVERLAP in assessment.signals
    assert assessment.capability_overlap == "ambiguity_assessment"

    base = f"ambiguity:{assessment.ambiguity_id}"
    recorded = cycle.state.by_subject(f"{base}:capability")
    assert recorded and recorded[0].predicate == "overlaps"
    assert recorded[0].value == "ambiguity_assessment"


# ------------------------------------------------------- epistemic separation
def test_facts_hypotheses_and_assumptions_are_recorded_separately():
    state, assessment = record_ambiguity(
        CognitiveCycle().state,
        assess_ambiguity(
            "Improve the five missions without new infrastructure.",
            interpretations=_two_readings(),
            missing=[MissingInformation(item="mission scope", why="scope decides reuse")],
            assumptions=("the five missions share one scheduler",),
        ),
    )

    hypotheses = state.by_kind(ClaimKind.HYPOTHESIS)
    unknowns = state.by_kind(ClaimKind.UNKNOWN)
    observed = [
        claim
        for claim in state.by_kind(ClaimKind.OBSERVED)
        if claim.subject == f"ambiguity:{assessment.ambiguity_id}"
    ]

    assert observed and observed[0].predicate == "instruction"
    assert observed[0].value == "Improve the five missions without new infrastructure."
    assert {claim.value for claim in hypotheses if claim.predicate == "states"} == {
        "Improve the existing ambiguity handling in cognition.",
        "Add a separate ambiguity tool for the five missions.",
    }
    assert [claim.predicate for claim in hypotheses if claim.predicate == "assumed"] == [
        "assumed"
    ]
    assert unknowns and unknowns[0].predicate == "required_for"
    assert assessment.claim_ids
    assert len(assessment.claim_ids) == len(set(assessment.claim_ids))


# --------------------------------------------------------------- reuse, not fork
def test_improvement_records_into_the_existing_state_without_a_new_store():
    cycle = _cycle()
    before = cycle.state
    assessment = cycle.consider_ambiguity(
        "Clarify the unclear instruction.",
        interpretations=_two_readings(),
    )

    assert cycle.state is not before
    assert cycle.state.version > before.version
    assert len(cycle.state.claims) == len(before.claims) + len(assessment.claim_ids)
    assert cycle.ambiguities[-1] == assessment

    public = {
        name
        for name in dir(ambiguity_module)
        if not name.startswith("_")
    }
    assert not any(
        name.endswith(("Registry", "Engine", "Store", "Memory"))
        for name in public
    )
    for name, value in vars(ambiguity_module).items():
        if name.startswith("_"):
            continue
        assert not isinstance(value, (dict, list, set)), name


def test_assessment_is_fed_into_existing_gist_memory():
    cycle = _cycle()
    assessment = cycle.consider_ambiguity(
        "Improve how Barrot handles incomplete instructions.",
        interpretations=_two_readings(),
    )

    assert cycle.documents[-1][0] == f"ambiguity:{assessment.ambiguity_id}"
    recall = cycle.retrieve("ambiguity disposition")
    assert recall["tokens"] > 0
    assert f"ambiguity:{assessment.ambiguity_id}" in recall["sources"]
