"""Metacognitive checks over a cognitive state.

Four failure classes are detected: unsupported conclusions, contradictions,
low-confidence assertions, and excessive uncertainty. A prediction that has no
verified outcome is reported as unresolved, because an unresolved prediction
cannot contribute to calibration.

Findings are evidence, not verdicts: each names the claim ids it depends on.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .state import ClaimKind, CognitiveState

CRITICAL = "critical"
WARNING = "warning"

UNSUPPORTED_CONCLUSION = "UNSUPPORTED_CONCLUSION"
CONTRADICTION = "CONTRADICTION"
LOW_CONFIDENCE = "LOW_CONFIDENCE"
HIGH_UNCERTAINTY = "HIGH_UNCERTAINTY"
UNRESOLVED_PREDICTION = "UNRESOLVED_PREDICTION"

ASSERTIVE = (ClaimKind.INFERRED.value, ClaimKind.PREDICTION.value, ClaimKind.HYPOTHESIS.value)


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    claim_ids: tuple[str, ...]
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


def _supported(state: CognitiveState, subject: str) -> bool:
    return any(claim.kind == ClaimKind.OBSERVED.value for claim in state.by_subject(subject))


def _contradictions(state: CognitiveState, min_confidence: float) -> list[Finding]:
    seen: dict[tuple[str, str], list] = {}
    for claim in state.claims:
        if claim.kind == ClaimKind.UNKNOWN.value or claim.confidence < min_confidence:
            continue
        seen.setdefault((claim.subject, claim.predicate), []).append(claim)

    findings: list[Finding] = []
    for (subject, predicate), group in seen.items():
        values = {claim.canonical_value for claim in group}
        if len(values) < 2:
            continue
        findings.append(Finding(
            code=CONTRADICTION,
            severity=CRITICAL,
            claim_ids=tuple(claim.claim_id for claim in group),
            message=f"{subject} / {predicate} holds {len(values)} conflicting values",
        ))
    return findings


def check_state(
    state: CognitiveState,
    *,
    min_confidence: float = 0.5,
    max_uncertainty: float = 0.35,
) -> list[Finding]:
    """Return every metacognitive finding for one state, ordered by severity."""
    findings: list[Finding] = []
    findings.extend(_contradictions(state, min_confidence))

    for claim in state.claims:
        if claim.kind == ClaimKind.INFERRED.value and not _supported(state, claim.subject):
            findings.append(Finding(
                code=UNSUPPORTED_CONCLUSION,
                severity=CRITICAL,
                claim_ids=(claim.claim_id,),
                message=f"{claim.subject} is inferred with no observed evidence",
            ))
        if claim.kind in ASSERTIVE and claim.confidence < min_confidence:
            findings.append(Finding(
                code=LOW_CONFIDENCE,
                severity=WARNING,
                claim_ids=(claim.claim_id,),
                message=f"{claim.subject} asserts {claim.confidence:.2f} confidence",
            ))
        if claim.uncertainty > max_uncertainty:
            findings.append(Finding(
                code=HIGH_UNCERTAINTY,
                severity=WARNING,
                claim_ids=(claim.claim_id,),
                message=f"{claim.subject} carries uncertainty {claim.uncertainty:.2f}",
            ))
        if claim.kind == ClaimKind.PREDICTION.value and state.outcome_for(claim.claim_id) is None:
            findings.append(Finding(
                code=UNRESOLVED_PREDICTION,
                severity=WARNING,
                claim_ids=(claim.claim_id,),
                message=f"prediction {claim.claim_id} has no verified outcome",
            ))

    order = {CRITICAL: 0, WARNING: 1}
    findings.sort(key=lambda item: order.get(item.severity, 2))
    return findings


def blocking(findings: list[Finding]) -> bool:
    """A critical finding must stop an authorized action."""
    return any(finding.severity == CRITICAL for finding in findings)


def summary(findings: list[Finding]) -> dict:
    counts: dict[str, int] = {}
    for finding in findings:
        counts[finding.code] = counts.get(finding.code, 0) + 1
    return {
        "total": len(findings),
        "critical": sum(1 for item in findings if item.severity == CRITICAL),
        "by_code": counts,
    }
