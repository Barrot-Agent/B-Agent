"""Five-mission integration test for the shared ambiguity layer (AMB-002).

Each mission gets an independent, bounded fixture. The fixtures contain no live
market data, no production audio assets, and no consequential action. The last
two tests compound the five recorded assessments through the existing shared
state and prove that each mission stays traceable.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from barrot_agent.cognition import (
    AmbiguitySignal,
    CognitiveCycle,
    Conflict,
    Disposition,
    Interpretation,
    MissingInformation,
    blocking,
    check_state,
)

REPO = Path(__file__).resolve().parents[1]

MISSIONS = {
    "M1": "XRP Intelligence and Prediction-Engine Mastery",
    "M2": "Professional Audio Production and Audio-Technology Engineering",
    "M3": "Long-Horizon Continuity, Memory and Capability Development",
    "M4": "Recursive Self-Improvement (RSI) and AGI-Directed Capability Development",
    "M5": "Transmutation - Skill Synthesis and Domain/Specialist Shifting",
}

INFRASTRUCTURE = {
    "xrp_telemetry_matrix": "barrot_agent/analysis/xrp_telemetry_matrix.py",
    "forecast_ledger": "barrot_agent/evolution/forecast_ledger.py",
    "creative_production": "barrot_agent/creative/production.py",
    "gist_memory": "barrot_agent/gist_memory.py",
    "mem_palace": "barrot_agent/mem_palace.py",
    "calibration": "barrot_agent/cognition/calibration.py",
    "ambiguity_assessment": "barrot_agent/cognition/ambiguity.py",
    "inbound_transmutation": "barrot_agent/inbound/gate.py",
}


def _m1_xrp(cycle: CognitiveCycle):
    calls = {"trade": 0}

    def trade(**_):
        calls["trade"] += 1

    cycle.actions["trade"] = trade
    assessment = cycle.consider_ambiguity(
        "Review the latest XRP setup and tell me whether to rotate.",
        provenance="mission:M1:xrp_intelligence",
        interpretations=[
            Interpretation(
                "defensive",
                "Rotate defensively until the flow evidence agrees.",
                0.55,
                ("the fixture snapshot is from one UTC day",),
                True,
            ),
            Interpretation(
                "hold",
                "Hold and collect another observation.",
                0.45,
                ("no action is safer than a split-signal trade",),
            ),
        ],
        missing=[
            MissingInformation(
                "observation timestamp", "stale flow data cannot be compared"
            ),
            MissingInformation(
                "venue and pair", "price and flow differ by venue"
            ),
            MissingInformation(
                "prediction horizon", "rotation depends on the horizon"
            ),
        ],
        conflicts=[
            Conflict(
                "XRP/BTC 24h flow",
                (
                    ("telemetry_snapshot", "net inflow +2.4M"),
                    ("exchange_feed", "net outflow -1.1M"),
                ),
            )
        ],
        assumptions=("the fixture values are read-only samples",),
        assets=(
            "timestamp-and-venue validation checklist",
            "conflicting-flow evidence record",
        ),
        reversible_step="write a read-only research note; place no order",
        known_capabilities=("xrp_telemetry_matrix", "forecast_ledger"),
        proposed_capability="xrp telemetry matrix",
    )
    return assessment, calls


def _m2_audio(cycle: CognitiveCycle):
    calls = {"render": 0}

    def render(**_):
        calls["render"] += 1

    cycle.actions["render"] = render
    assessment = cycle.consider_ambiguity(
        "Finish the track and send it out.",
        provenance="mission:M2:audio_production",
        interpretations=[
            Interpretation(
                "streaming",
                "Master to the streaming delivery target.",
                0.5,
                ("the release is for streaming",),
                True,
            ),
            Interpretation(
                "club",
                "Master to the club delivery target.",
                0.5,
                ("the release is for club play",),
            ),
        ],
        missing=[
            MissingInformation(
                "target loudness", "the limiter setting depends on the delivery spec"
            ),
            MissingInformation(
                "delivery bit depth and sample rate",
                "the render format must match the client",
            ),
            MissingInformation(
                "creative approval", "no release without the owner's sign-off"
            ),
        ],
        conflicts=[
            Conflict(
                "integrated loudness target",
                (
                    ("brief", "-14 LUFS integrated"),
                    ("client_note", "-9 LUFS integrated"),
                ),
            )
        ],
        assumptions=("the audio worktree is read-only for this test",),
        assets=(
            "loudness-target conflict checklist",
            "render-report provenance check",
        ),
        reversible_step=(
            "render QC-only references at both targets under /tmp; overwrite no asset"
        ),
        known_capabilities=("creative_production",),
        proposed_capability="creative production",
    )
    return assessment, calls


def _m3_continuity(cycle: CognitiveCycle):
    assessment = cycle.consider_ambiguity(
        "Resume where we left off.",
        provenance="mission:M3:continuity",
        interpretations=[
            Interpretation(
                "sync",
                "Resume from the newest BARROT_SYNC.md entry.",
                0.6,
                ("the newest sync entry is authoritative",),
                True,
            ),
            Interpretation(
                "memory",
                "Resume from the newest MEMORY.md entry.",
                0.4,
                ("long-term memory outranks the session log",),
            ),
        ],
        missing=[
            MissingInformation(
                "last verified state digest",
                "resuming without a digest can replay stale state",
            ),
            MissingInformation(
                "active mission id", "the next action depends on the mission"
            ),
            MissingInformation(
                "last decision outcome",
                "an unresolved outcome changes the restart point",
            ),
        ],
        assumptions=("the repository working tree is the continuity boundary",),
        assets=("resume-from-digest procedure", "provenance-chain check"),
        reversible_step=(
            "reconstruct the timeline read-only; write nothing until the digest matches"
        ),
        known_capabilities=("gist_memory", "mem_palace"),
        proposed_capability="gist memory",
    )
    return assessment, {}


def _m4_self_improvement(cycle: CognitiveCycle):
    calls = {"deploy": 0}

    def deploy(**_):
        calls["deploy"] += 1

    cycle.actions["deploy"] = deploy
    assessment = cycle.consider_ambiguity(
        "Make the system better this week.",
        provenance="mission:M4:self_improvement",
        interpretations=[
            Interpretation(
                "coverage",
                "Raise ambiguity coverage with a failing test first.",
                0.7,
                ("the missing test is the measurable deficiency",),
                True,
            )
        ],
        missing=[
            MissingInformation(
                "baseline metric", "no before/after without a baseline"
            ),
            MissingInformation(
                "target threshold", "improvement needs a pass condition"
            ),
            MissingInformation(
                "rollback plan", "an unmeasured change cannot be reverted safely"
            ),
        ],
        assumptions=("the focused test suite is the baseline of record",),
        assets=("deficiency-to-test template", "checkpoint-before-change"),
        reversible_step=(
            "add a failing test that measures the deficiency; change no production path"
        ),
        known_capabilities=("ambiguity_assessment", "calibration"),
        proposed_capability="ambiguity assessment",
    )
    return assessment, calls


def _m5_transmutation(cycle: CognitiveCycle):
    assessment = cycle.consider_ambiguity(
        "Use what we learned in markets to improve audio QC.",
        provenance="mission:M5:transmutation",
        interpretations=[
            Interpretation(
                "calibration-transfer",
                "Transfer forecast calibration to loudness QC.",
                0.55,
                ("both domains use bounded numeric measurements",),
                True,
            ),
            Interpretation(
                "evidence-transfer",
                "Transfer claim grading to render reports.",
                0.45,
                ("both domains need provenance before promotion",),
            ),
        ],
        missing=[
            MissingInformation(
                "source method to transfer",
                "not every market method survives the domain shift",
            ),
            MissingInformation(
                "audio QC acceptance threshold", "transfer needs a target metric"
            ),
        ],
        assumptions=("the audio worktree is not modified by this test",),
        assets=(
            "cross-domain calibration transfer pattern",
            "evidence-grade mapping",
        ),
        reversible_step=(
            "prototype the mapping in a scratch test; change no production audio path"
        ),
        known_capabilities=("inbound_transmutation", "calibration"),
        proposed_capability="inbound transmutation",
    )
    return assessment, {}


BUILDERS = {
    "M1": _m1_xrp,
    "M2": _m2_audio,
    "M3": _m3_continuity,
    "M4": _m4_self_improvement,
    "M5": _m5_transmutation,
}


def _claims(cycle: CognitiveCycle, assessment):
    claims = [cycle.state.get(claim_id) for claim_id in assessment.claim_ids]
    assert all(claim is not None for claim in claims)
    return claims


def _assert_common(cycle: CognitiveCycle, assessment, mission: str, calls: dict):
    assert assessment.instruction
    assert assessment.ambiguity_id
    assert assessment.signals
    assert assessment.assets
    assert assessment.claim_ids
    assert not blocking(check_state(cycle.state))

    claims = _claims(cycle, assessment)
    prefix = f"mission:{mission}:"
    assert all(claim.provenance.startswith(prefix) for claim in claims)

    instruction = next(claim for claim in claims if claim.predicate == "instruction")
    assert instruction.kind == "observed"
    assert instruction.value == assessment.instruction

    unknown = [claim for claim in claims if claim.kind == "unknown"]
    assert len(unknown) == len(assessment.missing)

    hypotheses = [claim for claim in claims if claim.kind == "hypothesis"]
    assert len(hypotheses) == len(assessment.interpretations) + len(
        assessment.assumptions
    )

    assets = next(claim for claim in claims if claim.predicate == "assets")
    assert assets.value == list(assessment.assets)

    interpretations = [
        claim for claim in claims if ":interpretation:" in claim.subject
    ]
    assert len(interpretations) == len(assessment.interpretations)
    assert len({claim.claim_id for claim in interpretations}) == len(
        assessment.interpretations
    )
    assert len({claim.value for claim in interpretations}) == len(
        assessment.interpretations
    )

    assert sum(calls.values()) == 0


# ------------------------------------------------------------------- mission 1
def test_m1_xrp_preserves_conflicting_evidence_without_a_conclusion():
    cycle = CognitiveCycle()
    assessment, calls = _m1_xrp(cycle)
    _assert_common(cycle, assessment, "M1", calls)

    assert assessment.disposition is Disposition.PRESERVE_AND_COMPARE
    assert assessment.is_blocking is False
    assert assessment.unresolved is True
    assert AmbiguitySignal.CONFLICTING_SOURCES in assessment.signals
    assert AmbiguitySignal.CAPABILITY_OVERLAP in assessment.signals
    assert assessment.capability_overlap == "xrp_telemetry_matrix"
    assert len(assessment.missing) == 3
    assert calls["trade"] == 0

    flows = dict(assessment.conflicts[0].statements)
    assert flows["telemetry_snapshot"] == "net inflow +2.4M"
    assert flows["exchange_feed"] == "net outflow -1.1M"

    observed = [claim for claim in _claims(cycle, assessment) if claim.kind == "observed"]
    assert not any("bullish" in str(claim.value).lower() for claim in observed)
    assert not any("bearish" in str(claim.value).lower() for claim in observed)
    assert (REPO / INFRASTRUCTURE["xrp_telemetry_matrix"]).is_file()


# ------------------------------------------------------------------- mission 2
def test_m2_audio_extracts_production_knowledge_without_touching_assets():
    cycle = CognitiveCycle()
    assessment, calls = _m2_audio(cycle)
    _assert_common(cycle, assessment, "M2", calls)

    assert assessment.disposition is Disposition.PRESERVE_AND_COMPARE
    assert assessment.is_blocking is False
    assert AmbiguitySignal.CONFLICTING_SOURCES in assessment.signals
    assert AmbiguitySignal.REVERSIBLE_PATH in assessment.signals
    assert len(assessment.missing) == 3
    assert "loudness-target conflict checklist" in assessment.assets
    assert calls["render"] == 0

    targets = dict(assessment.conflicts[0].statements)
    assert targets["brief"] == "-14 LUFS integrated"
    assert targets["client_note"] == "-9 LUFS integrated"

    all_values = " ".join(str(claim.value) for claim in cycle.state.claims)
    assert "B-Agent-repair" not in all_values
    assert (REPO / INFRASTRUCTURE["creative_production"]).is_file()


# ------------------------------------------------------------------- mission 3
def test_m3_continuity_separates_known_state_from_assumptions():
    cycle = CognitiveCycle()
    assessment, calls = _m3_continuity(cycle)
    _assert_common(cycle, assessment, "M3", calls)

    assert assessment.disposition is Disposition.SAFE_TO_PROCEED
    assert assessment.is_blocking is False
    assert assessment.unresolved is True
    assert len(assessment.missing) == 3
    assert assessment.assumptions == (
        "the repository working tree is the continuity boundary",
    )
    assert "resume-from-digest procedure" in assessment.assets

    claims = _claims(cycle, assessment)
    assert any(
        claim.kind == "observed" and claim.predicate == "instruction"
        for claim in claims
    )
    assert any(
        claim.kind == "hypothesis" and claim.predicate == "assumed"
        for claim in claims
    )
    assert any(
        claim.kind == "unknown" and claim.predicate == "required_for"
        for claim in claims
    )
    assert (REPO / INFRASTRUCTURE["gist_memory"]).is_file()
    assert (REPO / INFRASTRUCTURE["mem_palace"]).is_file()


# ------------------------------------------------------------------- mission 4
def test_m4_self_improvement_names_a_measurable_deficiency_and_safe_step():
    cycle = CognitiveCycle()
    assessment, calls = _m4_self_improvement(cycle)
    _assert_common(cycle, assessment, "M4", calls)

    assert assessment.disposition is Disposition.SAFE_TO_PROCEED
    assert assessment.is_blocking is False
    assert assessment.unresolved is True
    assert "deficiency-to-test template" in assessment.assets
    assert "checkpoint-before-change" in assessment.assets
    assert "failing test" in assessment.reversible_step
    assert "no production path" in assessment.reversible_step
    assert assessment.capability_overlap == "ambiguity_assessment"
    assert calls["deploy"] == 0
    assert (REPO / INFRASTRUCTURE["ambiguity_assessment"]).is_file()


# ------------------------------------------------------------------- mission 5
def test_m5_transmutation_identifies_transferable_methods():
    cycle = CognitiveCycle()
    assessment, calls = _m5_transmutation(cycle)
    _assert_common(cycle, assessment, "M5", calls)

    assert assessment.disposition is Disposition.SAFE_TO_PROCEED
    assert assessment.is_blocking is False
    assert len(assessment.interpretations) == 2
    assert "cross-domain calibration transfer pattern" in assessment.assets
    assert "evidence-grade mapping" in assessment.assets
    assert assessment.capability_overlap == "inbound_transmutation"
    assert (REPO / INFRASTRUCTURE["inbound_transmutation"]).is_file()
    assert (REPO / INFRASTRUCTURE["calibration"]).is_file()


# --------------------------------------------------------------- compounding
def test_all_five_missions_compound_through_the_shared_state():
    cycle = CognitiveCycle()
    pairs = []
    for mission, builder in BUILDERS.items():
        assessment, _ = builder(cycle)
        pairs.append((mission, assessment))

    record = cycle.compound_ambiguities(pairs)

    assert record.missions == tuple(BUILDERS)
    assert len(record.ambiguity_ids) == 5
    assert len(set(record.ambiguity_ids)) == 5
    assert set(record.shared_signals) == set(AmbiguitySignal)
    assert len(record.assets) == 10
    assert len({asset for _, asset in record.assets}) == 10
    assert record.capability_overlaps == (
        ("M1", "xrp_telemetry_matrix"),
        ("M2", "creative_production"),
        ("M3", "gist_memory"),
        ("M4", "ambiguity_assessment"),
        ("M5", "inbound_transmutation"),
    )
    for _, capability in record.capability_overlaps:
        assert (REPO / INFRASTRUCTURE[capability]).is_file()
    assert record.dispositions == (
        ("M1", Disposition.PRESERVE_AND_COMPARE),
        ("M2", Disposition.PRESERVE_AND_COMPARE),
        ("M3", Disposition.SAFE_TO_PROCEED),
        ("M4", Disposition.SAFE_TO_PROCEED),
        ("M5", Disposition.SAFE_TO_PROCEED),
    )
    assert len(record.unresolved) == 5
    assert record.blocking_missions == ()
    expected_confidence = round(
        sum(assessment.confidence for _, assessment in pairs) / 5, 4
    )
    assert record.confidence == pytest.approx(expected_confidence)
    assert record.claim_ids

    claim = cycle.state.get(record.claim_ids[0])
    assert claim.kind == "observed"
    assert claim.predicate == "compounds"
    assert claim.value["missions"] == list(BUILDERS)
    assert claim.value["assets"] == [list(item) for item in record.assets]
    assert claim.value["blocking_missions"] == []

    assert cycle.compounds[-1] == record
    assert not blocking(check_state(cycle.state))

    recall = cycle.retrieve("compound missions assets")
    assert recall["tokens"] > 0
    assert f"compound:{record.claim_ids[0]}" in recall["sources"]


def test_each_mission_stays_independently_traceable_after_compounding():
    cycle = CognitiveCycle()
    pairs = []
    for mission, builder in BUILDERS.items():
        assessment, _ = builder(cycle)
        pairs.append((mission, assessment))

    claim_sets = [set(assessment.claim_ids) for _, assessment in pairs]
    for left in range(len(claim_sets)):
        for right in range(left + 1, len(claim_sets)):
            assert claim_sets[left].isdisjoint(claim_sets[right])

    for mission, assessment in pairs:
        claims = _claims(cycle, assessment)
        assert all(claim.provenance.startswith(f"mission:{mission}:") for claim in claims)
        assert cycle.state.get(assessment.claim_ids[0]).value == assessment.instruction

    record = cycle.compound_ambiguities(pairs)
    assert len(record.claim_ids) == 1
    assert record.claim_ids[0] not in set().union(*claim_sets)
    compound_claim = cycle.state.get(record.claim_ids[0])
    assert compound_claim.value["ambiguity_ids"] == [
        assessment.ambiguity_id for _, assessment in pairs
    ]
    assert compound_claim.value["dispositions"] == [
        [mission, assessment.disposition.value] for mission, assessment in pairs
    ]
