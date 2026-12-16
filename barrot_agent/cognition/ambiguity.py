"""Ambiguity assessment over the shared cognitive state.

Reusable handling for incomplete or unclear operational instructions. This is a
view plus a recorder, not a new memory store, engine, or capability registry:
every preserved item becomes a claim in the existing append-only
`CognitiveState` with the existing kinds, confidence, uncertainty, and
provenance.

Two rules keep ambiguity productive instead of fatal:

* Competing interpretations get distinct claim subjects, so `check_state` does
  not misread a deliberately preserved ambiguity as a critical contradiction.
* Missing information is recorded as `ClaimKind.UNKNOWN`, and a vague
  instruction can be advanced only when a reversible step is named.

The assessment keeps the original instruction, the alternatives, the
assumptions, the unresolved conflicts, and the disposition. It never converts
an unresolved question into a fact.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from enum import Enum

from .state import ClaimKind, CognitiveState

_SLUG = re.compile(r"[^a-z0-9]+")


class AmbiguitySignal(str, Enum):
    """What kind of gap the instruction contains."""

    MULTIPLE_INTERPRETATIONS = "multiple_interpretations"
    INSUFFICIENT_INFORMATION = "insufficient_information"
    CONFLICTING_SOURCES = "conflicting_sources"
    REVERSIBLE_PATH = "reversible_path"
    CAPABILITY_OVERLAP = "capability_overlap"


class Disposition(str, Enum):
    """What may safely happen next, without erasing the ambiguity."""

    SAFE_TO_PROCEED = "safe_to_proceed"
    NEEDS_CLARIFICATION = "needs_clarification"
    PRESERVE_AND_COMPARE = "preserve_and_compare"
    REUSE_EXISTING = "reuse_existing"


def _unit(value: float, field: str) -> float:
    number = float(value)
    if not 0.0 <= number <= 1.0:
        raise ValueError(f"{field} outside [0, 1]: {value!r}")
    return number


def _text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} is required")
    return value.strip()


def _slug(value: str) -> str:
    slug = _SLUG.sub("-", value.lower()).strip("-")
    return slug or "item"


@dataclass(frozen=True)
class Interpretation:
    """One plausible reading of an instruction, kept alongside the others."""

    label: str
    statement: str
    confidence: float = 0.5
    assumptions: tuple[str, ...] = ()
    reversible: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "label", _text(self.label, "label"))
        object.__setattr__(self, "statement", _text(self.statement, "statement"))
        object.__setattr__(self, "confidence", _unit(self.confidence, "confidence"))
        object.__setattr__(self, "assumptions", tuple(self.assumptions))

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "statement": self.statement,
            "confidence": self.confidence,
            "assumptions": list(self.assumptions),
            "reversible": self.reversible,
        }


@dataclass(frozen=True)
class MissingInformation:
    """A fact the instruction needs before an irreversible action is safe."""

    item: str
    why: str
    required_for: str = "safe_execution"
    source: str = "caller"

    def __post_init__(self) -> None:
        object.__setattr__(self, "item", _text(self.item, "item"))
        object.__setattr__(self, "why", _text(self.why, "why"))
        object.__setattr__(self, "required_for", _text(self.required_for, "required_for"))
        object.__setattr__(self, "source", _text(self.source, "source"))

    def to_dict(self) -> dict:
        return {
            "item": self.item,
            "why": self.why,
            "required_for": self.required_for,
            "source": self.source,
        }


@dataclass(frozen=True)
class Conflict:
    """Two or more sources that disagree, preserved until evidence resolves them."""

    topic: str
    statements: tuple[tuple[str, str], ...]
    resolved: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "topic", _text(self.topic, "topic"))
        if len(self.statements) < 2:
            raise ValueError("a conflict needs at least two statements")
        sources = set()
        texts = set()
        for source, statement in self.statements:
            sources.add(_text(source, "source"))
            texts.add(_text(statement, "statement"))
        if len(sources) < 2:
            raise ValueError("conflicting statements need distinct sources")
        if len(texts) < 2:
            raise ValueError("conflicting statements need distinct values")

    def to_dict(self) -> dict:
        return {
            "topic": self.topic,
            "statements": [list(item) for item in self.statements],
            "resolved": self.resolved,
        }


@dataclass(frozen=True)
class AmbiguityAssessment:
    """A durable record of one ambiguous instruction and its safe disposition."""

    ambiguity_id: str
    instruction: str
    signals: tuple[AmbiguitySignal, ...]
    interpretations: tuple[Interpretation, ...]
    missing: tuple[MissingInformation, ...]
    conflicts: tuple[Conflict, ...]
    assumptions: tuple[str, ...]
    disposition: Disposition
    confidence: float
    assets: tuple[str, ...] = ()
    provenance: str = "ambiguity:assessment"
    reversible_step: str | None = None
    capability_overlap: str | None = None
    claim_ids: tuple[str, ...] = ()
    unresolved: bool = True

    @property
    def is_blocking(self) -> bool:
        """True only when no safe next action exists without more information."""
        return self.disposition is Disposition.NEEDS_CLARIFICATION

    def to_dict(self) -> dict:
        return {
            "ambiguity_id": self.ambiguity_id,
            "instruction": self.instruction,
            "provenance": self.provenance,
            "signals": [signal.value for signal in self.signals],
            "interpretations": [item.to_dict() for item in self.interpretations],
            "missing": [item.to_dict() for item in self.missing],
            "conflicts": [item.to_dict() for item in self.conflicts],
            "assumptions": list(self.assumptions),
            "disposition": self.disposition.value,
            "confidence": self.confidence,
            "assets": list(self.assets),
            "reversible_step": self.reversible_step,
            "capability_overlap": self.capability_overlap,
            "claim_ids": list(self.claim_ids),
            "unresolved": self.unresolved,
            "is_blocking": self.is_blocking,
        }


def _match_capability(proposed: str | None, known: tuple[str, ...]) -> str | None:
    if proposed is None:
        return None
    wanted = _slug(proposed).replace("-", "_")
    for name in known:
        if _slug(name).replace("-", "_") == wanted:
            return name
    return None


def _discovered_missing(instruction: str) -> tuple[MissingInformation, ...]:
    """Autonomous gap discovery using the existing inbound gate.

    The gate is the only component in the repository that already extracts
    contract gaps from free text. Importing it lazily keeps cognition usable
    when the inbound package is absent.
    """
    try:
        from ..inbound.gate import discover_gaps
    except ImportError:
        return ()
    discovered = []
    for finding in discover_gaps(instruction):
        why = finding.question
        if finding.bound_clause:
            why = f"{why} observed clause: {finding.bound_clause}"
        discovered.append(
            MissingInformation(
                item=finding.category,
                why=why,
                source="inbound_gate",
            )
        )
    return tuple(discovered)


def _disposition(
    *,
    interpretations: tuple[Interpretation, ...],
    missing: tuple[MissingInformation, ...],
    conflicts: tuple[Conflict, ...],
    reversible_step: str | None,
    capability_overlap: str | None,
) -> Disposition:
    open_conflicts = [item for item in conflicts if not item.resolved]
    if capability_overlap and not missing and not open_conflicts:
        return Disposition.REUSE_EXISTING
    if open_conflicts:
        return Disposition.PRESERVE_AND_COMPARE
    if missing and reversible_step is None:
        return Disposition.NEEDS_CLARIFICATION
    if reversible_step is not None:
        return Disposition.SAFE_TO_PROCEED
    if len(interpretations) > 1:
        return Disposition.PRESERVE_AND_COMPARE
    return Disposition.NEEDS_CLARIFICATION


def _confidence(
    *,
    interpretations: tuple[Interpretation, ...],
    missing: tuple[MissingInformation, ...],
    conflicts: tuple[Conflict, ...],
) -> float:
    """Heuristic confidence in the disposition, not in the instruction.

    Each unresolved gap lowers it; the floor keeps a recorded assessment from
    pretending to certainty in either direction.
    """
    open_conflicts = [item for item in conflicts if not item.resolved]
    score = (
        1.0
        - 0.2 * len(missing)
        - 0.2 * len(open_conflicts)
        - 0.1 * max(0, len(interpretations) - 1)
    )
    return round(max(0.05, score), 4)


def assess_ambiguity(
    instruction: str,
    *,
    interpretations: tuple[Interpretation, ...] | list[Interpretation] = (),
    missing: tuple[MissingInformation, ...] | list[MissingInformation] = (),
    conflicts: tuple[Conflict, ...] | list[Conflict] = (),
    assumptions: tuple[str, ...] | list[str] = (),
    assets: tuple[str, ...] | list[str] = (),
    reversible_step: str | None = None,
    known_capabilities: tuple[str, ...] | list[str] = (),
    proposed_capability: str | None = None,
    discover: bool = False,
    provenance: str = "ambiguity:assessment",
    ambiguity_id: str | None = None,
) -> AmbiguityAssessment:
    """Decompose an instruction without deciding which reading is true.

    When `discover` is true and the caller supplied no gaps, the existing
    inbound gate extracts the unanswered contract categories. Explicit gaps win
    over discovery: the caller's evidence is never overwritten.
    """
    instruction = _text(instruction, "instruction")
    provenance = _text(provenance, "provenance")
    interpretations = tuple(interpretations)
    missing = tuple(missing)
    conflicts = tuple(conflicts)
    assumptions = tuple(_text(item, "assumption") for item in assumptions)
    assets = tuple(_text(item, "asset") for item in assets)
    if discover and not missing:
        missing = _discovered_missing(instruction)
    if reversible_step is not None:
        reversible_step = _text(reversible_step, "reversible_step")
    overlap = _match_capability(proposed_capability, tuple(known_capabilities))

    signals: list[AmbiguitySignal] = []
    if len(interpretations) > 1:
        signals.append(AmbiguitySignal.MULTIPLE_INTERPRETATIONS)
    if missing:
        signals.append(AmbiguitySignal.INSUFFICIENT_INFORMATION)
    if conflicts:
        signals.append(AmbiguitySignal.CONFLICTING_SOURCES)
    if reversible_step is not None:
        signals.append(AmbiguitySignal.REVERSIBLE_PATH)
    if overlap is not None:
        signals.append(AmbiguitySignal.CAPABILITY_OVERLAP)

    disposition = _disposition(
        interpretations=interpretations,
        missing=missing,
        conflicts=conflicts,
        reversible_step=reversible_step,
        capability_overlap=overlap,
    )
    resolved_id = ambiguity_id or hashlib.sha256(
        f"{instruction}|{provenance}".encode("utf-8")
    ).hexdigest()[:12]

    return AmbiguityAssessment(
        ambiguity_id=_slug(resolved_id),
        instruction=instruction,
        provenance=provenance,
        signals=tuple(signals),
        interpretations=interpretations,
        missing=missing,
        conflicts=conflicts,
        assumptions=assumptions,
        disposition=disposition,
        confidence=_confidence(
            interpretations=interpretations,
            missing=missing,
            conflicts=conflicts,
        ),
        assets=assets,
        reversible_step=reversible_step,
        capability_overlap=overlap,
        unresolved=bool(
            len(interpretations) > 1
            or missing
            or any(not item.resolved for item in conflicts)
        ),
    )


def record_ambiguity(
    state: CognitiveState,
    assessment: AmbiguityAssessment,
    *,
    provenance: str = "ambiguity:assessment",
) -> tuple[CognitiveState, AmbiguityAssessment]:
    """Write the assessment into the existing state and return its claim ids."""
    base = f"ambiguity:{assessment.ambiguity_id}"
    claim_ids: list[str] = []

    def add(**claim) -> None:
        nonlocal state
        state, written = state.add(**claim)
        claim_ids.append(written.claim_id)

    add(
        kind=ClaimKind.OBSERVED,
        subject=base,
        predicate="instruction",
        value=assessment.instruction,
        confidence=1.0,
        provenance=f"{provenance}:instruction",
    )
    used: set[str] = set()
    for interpretation in assessment.interpretations:
        slug = _slug(interpretation.label)
        if slug in used:
            slug = f"{slug}-{len(used)}"
        used.add(slug)
        add(
            kind=ClaimKind.HYPOTHESIS,
            subject=f"{base}:interpretation:{slug}",
            predicate="states",
            value=interpretation.statement,
            confidence=interpretation.confidence,
            uncertainty=round(1.0 - interpretation.confidence, 4),
            provenance=f"{provenance}:interpretation:{interpretation.label}",
        )
    for item in assessment.missing:
        add(
            kind=ClaimKind.UNKNOWN,
            subject=f"{base}:missing:{_slug(item.item)}",
            predicate="required_for",
            value=item.to_dict(),
            confidence=0.0,
            uncertainty=1.0,
            provenance=f"{provenance}:missing:{item.item}",
        )
    for conflict in assessment.conflicts:
        add(
            kind=ClaimKind.OBSERVED,
            subject=f"{base}:conflict:{_slug(conflict.topic)}",
            predicate="sources_disagree",
            value=conflict.to_dict(),
            confidence=1.0,
            provenance=f"{provenance}:conflict:{conflict.topic}",
        )
    for index, assumption in enumerate(assessment.assumptions, start=1):
        add(
            kind=ClaimKind.HYPOTHESIS,
            subject=f"{base}:assumption:{index}",
            predicate="assumed",
            value=assumption,
            confidence=0.5,
            uncertainty=0.5,
            provenance=f"{provenance}:assumption:{index}",
        )
    if assessment.capability_overlap is not None:
        add(
            kind=ClaimKind.OBSERVED,
            subject=f"{base}:capability",
            predicate="overlaps",
            value=assessment.capability_overlap,
            confidence=1.0,
            provenance=f"{provenance}:capability-match",
        )
    if assessment.assets:
        add(
            kind=ClaimKind.OBSERVED,
            subject=base,
            predicate="assets",
            value=list(assessment.assets),
            confidence=1.0,
            provenance=f"{provenance}:assets",
        )
    add(
        kind=ClaimKind.INFERRED,
        subject=base,
        predicate="disposition",
        value=assessment.disposition.value,
        confidence=assessment.confidence,
        uncertainty=round(1.0 - assessment.confidence, 4),
        provenance=f"{provenance}:disposition",
    )
    return state, replace(assessment, claim_ids=tuple(claim_ids))


@dataclass(frozen=True)
class CompoundRecord:
    """A cross-mission summary of compatible ambiguity assets."""

    missions: tuple[str, ...]
    ambiguity_ids: tuple[str, ...]
    shared_signals: tuple[AmbiguitySignal, ...]
    assets: tuple[tuple[str, str], ...]
    capability_overlaps: tuple[tuple[str, str], ...]
    dispositions: tuple[tuple[str, Disposition], ...]
    unresolved: tuple[str, ...]
    confidence: float
    claim_ids: tuple[str, ...] = ()

    @property
    def blocking_missions(self) -> tuple[str, ...]:
        return tuple(
            mission
            for mission, disposition in self.dispositions
            if disposition is Disposition.NEEDS_CLARIFICATION
        )

    def to_dict(self) -> dict:
        return {
            "missions": list(self.missions),
            "ambiguity_ids": list(self.ambiguity_ids),
            "shared_signals": [signal.value for signal in self.shared_signals],
            "assets": [list(item) for item in self.assets],
            "capability_overlaps": [list(item) for item in self.capability_overlaps],
            "dispositions": [
                [mission, disposition.value]
                for mission, disposition in self.dispositions
            ],
            "unresolved": list(self.unresolved),
            "confidence": self.confidence,
            "blocking_missions": list(self.blocking_missions),
            "claim_ids": list(self.claim_ids),
        }


def compound_assessments(
    pairs: tuple[tuple[str, AmbiguityAssessment], ...]
    | list[tuple[str, AmbiguityAssessment]],
) -> CompoundRecord:
    """Combine compatible assets from several missions without merging them.

    Each mission keeps its own ambiguity id and disposition. The compound record
    only reports what is shared: signals seen in more than one mission, every
    extracted asset with its mission, capability overlaps, and unresolved ids.
    """
    pairs = tuple(pairs)
    if not pairs:
        raise ValueError("at least one mission assessment is required")
    missions: list[str] = []
    for mission, assessment in pairs:
        missions.append(_text(mission, "mission"))
        if not isinstance(assessment, AmbiguityAssessment):
            raise TypeError("assessment must be an AmbiguityAssessment")
    if len(set(missions)) != len(missions):
        raise ValueError("mission names must be unique")

    counts: dict[AmbiguitySignal, int] = {}
    assets: list[tuple[str, str]] = []
    overlaps: list[tuple[str, str]] = []
    dispositions: list[tuple[str, Disposition]] = []
    unresolved: list[str] = []
    seen_assets: set[tuple[str, str]] = set()
    for mission, assessment in pairs:
        for signal in assessment.signals:
            counts[signal] = counts.get(signal, 0) + 1
        for asset in assessment.assets:
            key = (mission, asset)
            if key not in seen_assets:
                seen_assets.add(key)
                assets.append(key)
        if assessment.capability_overlap is not None:
            overlaps.append((mission, assessment.capability_overlap))
        dispositions.append((mission, assessment.disposition))
        if assessment.unresolved:
            unresolved.append(assessment.ambiguity_id)

    shared = tuple(
        signal for signal in AmbiguitySignal if counts.get(signal, 0) > 1
    )
    confidence = round(
        sum(item.confidence for _, item in pairs) / len(pairs), 4
    )
    return CompoundRecord(
        missions=tuple(missions),
        ambiguity_ids=tuple(item.ambiguity_id for _, item in pairs),
        shared_signals=shared,
        assets=tuple(assets),
        capability_overlaps=tuple(overlaps),
        dispositions=tuple(dispositions),
        unresolved=tuple(unresolved),
        confidence=confidence,
    )


def record_compound(
    state: CognitiveState,
    record: CompoundRecord,
    *,
    provenance: str = "ambiguity:compound",
) -> tuple[CognitiveState, CompoundRecord]:
    """Write one computed compound record into the existing state."""
    payload = record.to_dict()
    payload.pop("claim_ids", None)
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:12]
    state, claim = state.add(
        kind=ClaimKind.OBSERVED,
        subject=f"ambiguity:compound:{digest}",
        predicate="compounds",
        value=payload,
        confidence=1.0,
        provenance=provenance,
    )
    return state, replace(record, claim_ids=(claim.claim_id,))
