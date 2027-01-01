"""Deterministic, evidence-aware structural descriptors for Barrot V3.

This kernel records observations and computed descriptors. It deliberately does
not treat descriptor similarity as mathematical equivalence or model output as
proof. Domain-specific evaluators must be supplied by a caller.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from hashlib import sha256
from fractions import Fraction
import json
import math
from types import MappingProxyType
from typing import Any, Callable, Iterable, Mapping, Sequence


class EvidenceStage(str, Enum):
    OBSERVED = "observed"
    COMPUTED = "computed"
    DERIVED = "derived"
    INFERRED = "inferred"
    HYPOTHESIZED = "hypothesized"


class VerificationStatus(str, Enum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    FAILED = "failed"
    NOT_APPLICABLE = "not_applicable"


class RelationType(str, Enum):
    EQUAL = "equal"
    ISOMORPHIC = "isomorphic"
    HOMEOMORPHIC = "homeomorphic"
    DIFFEOMORPHIC = "diffeomorphic"
    LINEARLY_EQUIVALENT = "linearly_equivalent"
    COMBINATORIALLY_EQUIVALENT = "combinatorially_equivalent"
    COORDINATE_EQUIVALENT = "coordinate_equivalent"
    APPROXIMATELY_EQUIVALENT = "approximately_equivalent"
    CONTAINED_IN = "contained_in"
    BOUNDARY_OF = "boundary_of"
    ADJACENT_TO = "adjacent_to"
    DERIVED_FROM = "derived_from"
    STRUCTURAL_CORRESPONDENCE = "structural_correspondence"


@dataclass(frozen=True)
class ConstraintResult:
    name: str
    status: str
    evidence_stage: EvidenceStage = EvidenceStage.COMPUTED
    verification: VerificationStatus = VerificationStatus.UNVERIFIED
    detail: str = ""

    def __post_init__(self) -> None:
        if self.status not in {"satisfied", "violated", "unknown"}:
            raise ValueError("constraint status must be satisfied, violated, or unknown")


@dataclass(frozen=True)
class InvariantResult:
    name: str
    value: Any
    definition: str = ""
    method: str = ""
    evidence_stage: EvidenceStage = EvidenceStage.COMPUTED
    verification: VerificationStatus = VerificationStatus.UNVERIFIED
    exact: bool = True
    tolerance: float | None = None

    def __post_init__(self) -> None:
        if self.tolerance is not None and (
            not math.isfinite(self.tolerance) or self.tolerance < 0
        ):
            raise ValueError("tolerance must be finite and non-negative")


@dataclass(frozen=True)
class StructuralRelation:
    source_id: str
    target_id: str
    relation: RelationType
    criterion: str = ""
    witness: str = ""
    evidence_stage: EvidenceStage = EvidenceStage.DERIVED
    verification: VerificationStatus = VerificationStatus.UNVERIFIED
    method: str = ""

    def __post_init__(self) -> None:
        for field_name in ("source_id", "target_id", "method", "criterion", "witness"):
            if not isinstance(getattr(self, field_name), str):
                raise TypeError(f"{field_name} must be a string")
        if not self.source_id.strip() or not self.target_id.strip():
            raise ValueError("source_id and target_id must be non-empty")
        if not isinstance(self.relation, RelationType):
            raise TypeError("relation must be a RelationType")
        if not isinstance(self.evidence_stage, EvidenceStage):
            raise TypeError("evidence_stage must be an EvidenceStage")
        if not isinstance(self.verification, VerificationStatus):
            raise TypeError("verification must be a VerificationStatus")
        if self.verification is VerificationStatus.VERIFIED and not all(
            value.strip() for value in (self.method, self.criterion, self.witness)
        ):
            raise ValueError(
                "verified relations require an independent method, criterion, and witness"
            )


@dataclass(frozen=True)
class StructuralInput:
    representation: Any
    representation_type: str
    provenance: Mapping[str, Any] = field(default_factory=dict)
    constraints: Sequence[ConstraintResult] = field(default_factory=tuple)
    invariants: Sequence[InvariantResult] = field(default_factory=tuple)
    relations: Sequence[StructuralRelation] = field(default_factory=tuple)
    dimension: int | None = None
    codimension: int | None = None
    symmetries: Sequence[str] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not isinstance(self.representation_type, str):
            raise TypeError("representation_type must be a string")
        if not self.representation_type.strip():
            raise ValueError("representation_type must be non-empty")
        if self.dimension is not None and self.dimension < 0:
            raise ValueError("dimension must be non-negative")
        if self.codimension is not None and self.codimension < 0:
            raise ValueError("codimension must be non-negative")


@dataclass(frozen=True)
class StructuralSignature:
    representation_type: str
    constraints: tuple[ConstraintResult, ...]
    invariants: tuple[InvariantResult, ...]
    relations: tuple[StructuralRelation, ...]
    dimension: int | None
    codimension: int | None
    symmetries: tuple[str, ...]
    provenance: Mapping[str, Any]
    valid_region: str
    identity_hash: str

    def to_dict(self) -> dict[str, Any]:
        return json.loads(StructuralAnalyzer._canonical(self))


ConstraintFn = Callable[[Any], ConstraintResult]
InvariantFn = Callable[[Any], InvariantResult]


class StructuralAnalyzer:
    """Deterministic kernel; domain-specific mathematics plugs into it."""

    def __init__(
        self,
        *,
        constraint_evaluators: Iterable[ConstraintFn] = (),
        invariant_evaluators: Iterable[InvariantFn] = (),
        max_evaluations: int = 128,
    ) -> None:
        if max_evaluations <= 0:
            raise ValueError("max_evaluations must be positive")
        self.constraint_evaluators = tuple(constraint_evaluators)
        self.invariant_evaluators = tuple(invariant_evaluators)
        self.max_evaluations = max_evaluations
        if len(self.constraint_evaluators) + len(self.invariant_evaluators) > max_evaluations:
            raise ValueError("configured evaluators exceed max_evaluations")

    def analyze(self, obj: StructuralInput) -> StructuralSignature:
        constraints = list(obj.constraints)
        invariants = list(obj.invariants)
        for fn in self.constraint_evaluators:
            result = fn(obj.representation)
            if not isinstance(result, ConstraintResult):
                raise TypeError("constraint evaluator must return ConstraintResult")
            constraints.append(result)
        for fn in self.invariant_evaluators:
            result = fn(obj.representation)
            if not isinstance(result, InvariantResult):
                raise TypeError("invariant evaluator must return InvariantResult")
            invariants.append(result)

        statuses = {c.status for c in constraints}
        region = (
            "invalid" if "violated" in statuses
            else "unresolved" if not constraints or "unknown" in statuses
            else "valid"
        )
        constraints = sorted(constraints, key=self._canonical)
        invariants = [
            replace(item, value=self._freeze(item.value))
            for item in invariants
        ]
        invariants = sorted(invariants, key=self._canonical)
        relations = sorted(obj.relations, key=self._canonical)
        symmetries = tuple(sorted(obj.symmetries))
        provenance = self._freeze(obj.provenance)
        payload = {
            "representation_type": obj.representation_type,
            "constraints": constraints,
            "invariants": invariants,
            "relations": relations,
            "dimension": obj.dimension,
            "codimension": obj.codimension,
            "symmetries": list(symmetries),
            "provenance": provenance,
            "valid_region": region,
        }
        identity = sha256(self._canonical(payload).encode()).hexdigest()
        return StructuralSignature(
            obj.representation_type, tuple(constraints), tuple(invariants),
            tuple(relations), obj.dimension, obj.codimension, symmetries,
            provenance, region, identity,
        )

    @staticmethod
    def compare_invariants(
        a: StructuralSignature, b: StructuralSignature
    ) -> dict[str, Any]:
        left: dict[str, list[InvariantResult]] = {}
        right: dict[str, list[InvariantResult]] = {}
        for item in a.invariants:
            left.setdefault(item.name, []).append(item)
        for item in b.invariants:
            right.setdefault(item.name, []).append(item)
        common = sorted(set(left) & set(right))

        def matches_invariant(left_item: InvariantResult, right_item: InvariantResult) -> bool:
            left_value, right_value = left_item.value, right_item.value
            if left_item.exact or right_item.exact:
                return left_value == right_value
            numeric = (
                isinstance(left_value, (int, float))
                and not isinstance(left_value, bool)
                and isinstance(right_value, (int, float))
                and not isinstance(right_value, bool)
            )
            if not numeric:
                return left_value == right_value
            tolerances = [
                value for value in (left_item.tolerance, right_item.tolerance)
                if value is not None
            ]
            if not tolerances:
                return left_value == right_value
            # Fraction preserves integer distinctions above 2**53 and avoids
            # narrowing mixed int/float comparisons through float().
            return abs(Fraction(left_value) - Fraction(right_value)) <= Fraction(min(tolerances))

        def group_matches(
            left_items: list[InvariantResult], right_items: list[InvariantResult]
        ) -> bool:
            if len(left_items) != len(right_items):
                return False
            left_items = sorted(left_items, key=StructuralAnalyzer._canonical)
            right_items = sorted(right_items, key=StructuralAnalyzer._canonical)
            matched_right: dict[int, int] = {}

            def augment(left_index: int, seen: set[int]) -> bool:
                for right_index, right_item in enumerate(right_items):
                    if right_index in seen or not matches_invariant(
                        left_items[left_index], right_item
                    ):
                        continue
                    seen.add(right_index)
                    previous = matched_right.get(right_index)
                    if previous is None or augment(previous, seen):
                        matched_right[right_index] = left_index
                        return True
                return False

            return all(augment(index, set()) for index in range(len(left_items)))

        matches = [
            name for name in common
            if group_matches(left[name], right[name])
        ]
        return {
            "common_invariants": common,
            "matching_invariants": matches,
            "same_dimension": a.dimension == b.dimension,
            "descriptor_match": bool(common) and len(matches) == len(common),
            "equivalence_claim": None,
            "evidence_stage": EvidenceStage.DERIVED.value,
            "verification": VerificationStatus.UNVERIFIED.value,
        }

    @staticmethod
    def _freeze(value: Any) -> Any:
        """Snapshot and recursively freeze mutable descriptor inputs."""
        if isinstance(value, Enum):
            return value
        if isinstance(value, Mapping):
            return MappingProxyType({
                key: StructuralAnalyzer._freeze(item)
                for key, item in value.items()
            })
        if isinstance(value, list):
            return tuple(StructuralAnalyzer._freeze(item) for item in value)
        if isinstance(value, tuple):
            return tuple(StructuralAnalyzer._freeze(item) for item in value)
        if isinstance(value, (set, frozenset)):
            return frozenset(StructuralAnalyzer._freeze(item) for item in value)
        if hasattr(value, "__dict__"):
            return MappingProxyType({
                key: StructuralAnalyzer._freeze(item)
                for key, item in vars(value).items()
            })
        return value

    @staticmethod
    def _canonical(value: Any) -> str:
        def normalize(item: Any) -> Any:
            if isinstance(item, Enum):
                return item.value
            if isinstance(item, float):
                if not math.isfinite(item):
                    raise ValueError("non-finite float values are not supported in structural descriptors")
                return item
            if isinstance(item, Mapping):
                return {
                    str(key): normalize(val)
                    for key, val in sorted(item.items(), key=lambda pair: str(pair[0]))
                }
            if isinstance(item, (list, tuple)):
                return [normalize(val) for val in item]
            if isinstance(item, (set, frozenset)):
                normalized = [normalize(val) for val in item]
                return sorted(
                    normalized,
                    key=lambda val: json.dumps(
                        val, sort_keys=True, separators=(",", ":"),
                        ensure_ascii=False,
                    ),
                )
            if hasattr(item, "__dict__"):
                return normalize(vars(item))
            return item

        return json.dumps(
            normalize(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
