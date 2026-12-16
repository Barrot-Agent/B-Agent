"""Shared, versioned cognitive state for CAC-001.

One append-only store holds every claim the system makes, tagged by epistemic
kind: observed, inferred, prediction, hypothesis, or unknown. Each claim carries
provenance, a timestamp, confidence, uncertainty, and the state version it
entered at. Nothing is overwritten; a new version is a new state.

This is a data contract, not a claim about experience.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable


class ClaimKind(str, Enum):
    OBSERVED = "observed"
    INFERRED = "inferred"
    PREDICTION = "prediction"
    HYPOTHESIS = "hypothesis"
    UNKNOWN = "unknown"


class StateError(ValueError):
    """The state is malformed or internally inconsistent."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    except (TypeError, ValueError) as exc:
        raise StateError(f"value is not JSON-serialisable: {value!r}") from exc


def _unit(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise StateError(f"{field} must be a number, not a bool")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise StateError(f"{field} is not numeric: {value!r}") from exc
    if not 0.0 <= number <= 1.0:
        raise StateError(f"{field} outside [0, 1]: {value!r}")
    return number


@dataclass(frozen=True)
class Claim:
    claim_id: str
    kind: str
    subject: str
    predicate: str
    value: Any
    confidence: float
    uncertainty: float
    provenance: str
    observed_at: str
    state_version: int

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def canonical_value(self) -> str:
        return _canonical(self.value)


def _build(
    *,
    kind: ClaimKind,
    subject: str,
    predicate: str,
    value: Any,
    confidence: float,
    uncertainty: float,
    provenance: str,
    observed_at: str,
    state_version: int,
) -> Claim:
    if not subject.strip():
        raise StateError("subject is required")
    if not predicate.strip():
        raise StateError("predicate is required")
    if not provenance.strip():
        raise StateError("provenance is required")
    canonical = _canonical(value)
    digest = hashlib.sha256(
        f"{kind.value}|{subject}|{predicate}|{canonical}|{observed_at}|"
        f"{provenance}|{state_version}".encode("utf-8")
    ).hexdigest()[:16]
    return Claim(
        claim_id=digest,
        kind=kind.value,
        subject=subject.strip(),
        predicate=predicate.strip(),
        value=value,
        confidence=_unit(confidence, "confidence"),
        uncertainty=_unit(uncertainty, "uncertainty"),
        provenance=provenance.strip(),
        observed_at=observed_at,
        state_version=state_version,
    )


@dataclass(frozen=True)
class CognitiveState:
    version: int
    claims: tuple[Claim, ...] = ()
    created_at: str = ""

    def __post_init__(self) -> None:
        if self.version < 0:
            raise StateError("version must be non-negative")
        if not self.created_at:
            object.__setattr__(self, "created_at", _now())
        highest = max((claim.state_version for claim in self.claims), default=0)
        if highest > self.version:
            raise StateError(f"claim version {highest} exceeds state version {self.version}")

    # ---------------------------------------------------------------- writes
    def add(
        self,
        *,
        kind: ClaimKind,
        subject: str,
        predicate: str,
        value: Any,
        confidence: float,
        provenance: str,
        uncertainty: float = 0.0,
        observed_at: str | None = None,
    ) -> tuple["CognitiveState", Claim]:
        next_version = self.version + 1
        claim = _build(
            kind=kind,
            subject=subject,
            predicate=predicate,
            value=value,
            confidence=confidence,
            uncertainty=uncertainty,
            provenance=provenance,
            observed_at=observed_at or _now(),
            state_version=next_version,
        )
        return replace(self, version=next_version, claims=self.claims + (claim,)), claim

    def extend(self, items: Iterable[dict]) -> "CognitiveState":
        state = self
        for item in items:
            state, _ = state.add(**item)
        return state

    # ---------------------------------------------------------------- reads
    def by_kind(self, kind: ClaimKind) -> tuple[Claim, ...]:
        return tuple(claim for claim in self.claims if claim.kind == kind.value)

    def by_subject(self, subject: str) -> tuple[Claim, ...]:
        return tuple(claim for claim in self.claims if claim.subject == subject)

    def get(self, claim_id: str) -> Claim | None:
        for claim in self.claims:
            if claim.claim_id == claim_id:
                return claim
        return None

    def outcome_for(self, prediction_id: str) -> Claim | None:
        for claim in self.claims:
            if (
                claim.kind == ClaimKind.OBSERVED.value
                and claim.subject == prediction_id
                and claim.predicate == "outcome"
            ):
                return claim
        return None

    @property
    def digest(self) -> str:
        payload = json.dumps(
            [claim.to_dict() for claim in self.claims],
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    # ------------------------------------------------------------ transport
    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "created_at": self.created_at,
            "claims": [claim.to_dict() for claim in self.claims],
            "digest": self.digest,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "CognitiveState":
        if not isinstance(payload, dict):
            raise StateError("state payload must be an object")
        version = payload.get("version")
        if not isinstance(version, int) or isinstance(version, bool) or version < 0:
            raise StateError("state version must be a non-negative integer")
        claims = []
        for item in payload.get("claims", []):
            try:
                claims.append(Claim(**item))
            except TypeError as exc:
                raise StateError(f"claim is malformed: {exc}") from exc
        state = cls(version=version, claims=tuple(claims), created_at=payload.get("created_at", ""))
        stated = payload.get("digest")
        if stated is not None and stated != state.digest:
            raise StateError("state digest does not match its claims")
        return state


def new_state() -> CognitiveState:
    return CognitiveState(version=0)
