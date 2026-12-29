"""B-ACES candidate-skill staging with fail-closed validation and promotion evidence.

This module stages isolated candidates only. It never activates a skill, edits the
active SKILL-INDEX, executes candidate procedures, or changes production behavior.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any


class SkillFactoryError(ValueError):
    """Raised when a candidate cannot be staged safely."""


_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SEMVER = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
_REQUIRED_SECTIONS = (
    "## Description",
    "## Activation conditions",
    "## Exclusion conditions",
    "## Required inputs",
    "## Execution procedure",
    "## Decision rules",
    "## Expected outputs",
    "## Failure and recovery",
    "## Tool dependencies",
    "## Security requirements",
    "## Test references",
    "## Positive examples",
    "## Negative example",
    "## Performance measurement",
)


def _nonempty(values: tuple[str, ...], label: str, minimum: int = 1) -> None:
    if len(values) < minimum or any(not isinstance(v, str) or not v.strip() for v in values):
        raise SkillFactoryError(f"{label} requires at least {minimum} non-empty item(s)")


def _version_tuple(value: str) -> tuple[int, int, int]:
    match = _SEMVER.fullmatch(value)
    if not match:
        raise SkillFactoryError(f"invalid semantic version: {value!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


@dataclass(frozen=True)
class SkillDraft:
    name: str
    version: str
    description: str
    activation_conditions: tuple[str, ...]
    exclusion_conditions: tuple[str, ...]
    required_inputs: tuple[str, ...]
    procedure: tuple[str, ...]
    decision_rules: tuple[str, ...]
    expected_outputs: tuple[str, ...]
    failure_recovery: tuple[str, ...]
    tool_dependencies: tuple[str, ...]
    security_requirements: tuple[str, ...]
    positive_examples: tuple[str, ...]
    negative_examples: tuple[str, ...]
    test_references: tuple[str, ...]
    replaced_task: str
    frequency_per_week: float
    estimated_hours_saved_per_week: float
    expected_failure_modes: tuple[str, ...]
    dependencies: tuple[str, ...] = ()
    overlap_candidates: tuple[str, ...] = ()
    source_refs: tuple[str, ...] = ()
    base_version: str | None = None

    def validate(self) -> None:
        if not _SLUG.fullmatch(self.name) or self.name == "_template":
            raise SkillFactoryError("skill name must be a lowercase hyphenated slug")
        version = _version_tuple(self.version)
        if self.base_version is not None:
            base = _version_tuple(self.base_version)
            if version <= base:
                raise SkillFactoryError("candidate version must be greater than base_version")
        if not self.description.strip() or not self.replaced_task.strip():
            raise SkillFactoryError("description and replaced_task are required")
        _nonempty(self.activation_conditions, "activation_conditions")
        _nonempty(self.exclusion_conditions, "exclusion_conditions")
        _nonempty(self.required_inputs, "required_inputs")
        _nonempty(self.procedure, "procedure")
        _nonempty(self.decision_rules, "decision_rules", minimum=2)
        _nonempty(self.expected_outputs, "expected_outputs")
        _nonempty(self.failure_recovery, "failure_recovery")
        _nonempty(self.security_requirements, "security_requirements")
        _nonempty(self.positive_examples, "positive_examples", minimum=2)
        _nonempty(self.negative_examples, "negative_examples")
        _nonempty(self.test_references, "test_references")
        _nonempty(self.expected_failure_modes, "expected_failure_modes")
        for label, value in (
            ("frequency_per_week", self.frequency_per_week),
            ("estimated_hours_saved_per_week", self.estimated_hours_saved_per_week),
        ):
            if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise SkillFactoryError(f"{label} must be a finite non-negative number")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _active_skill_versions(index_text: str) -> dict[str, str]:
    active: dict[str, str] = {}
    for line in index_text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or set(stripped) <= {"|", "-", " ", ":"}:
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) >= 3 and cells[0].lower() != "skill name":
            active[cells[0]] = cells[1]
    return active


def _render_skill(draft: SkillDraft) -> str:
    def bullets(items: tuple[str, ...]) -> str:
        return "\n".join(f"- {item}" for item in items)

    steps = "\n".join(f"{i}. {step}" for i, step in enumerate(draft.procedure, 1))
    positives = "\n\n".join(f"{i}. {example}" for i, example in enumerate(draft.positive_examples, 1))
    negatives = "\n\n".join(f"{i}. {example}" for i, example in enumerate(draft.negative_examples, 1))
    return f"""# SKILL: {draft.name}

**Name:** {draft.name}
**Version:** {draft.version}
**Status:** candidate — not active

## Description

{draft.description}

## Activation conditions

{bullets(draft.activation_conditions)}

## Exclusion conditions

{bullets(draft.exclusion_conditions)}

## Required inputs

{bullets(draft.required_inputs)}

## Execution procedure

{steps}

## Decision rules

{bullets(draft.decision_rules)}

## Expected outputs

{bullets(draft.expected_outputs)}

## Failure and recovery

{bullets(draft.failure_recovery)}

## Tool dependencies

{bullets(draft.tool_dependencies) if draft.tool_dependencies else "- None beyond the standard runtime."}

## Security requirements

{bullets(draft.security_requirements)}

## Test references

{bullets(draft.test_references)}

## Positive examples

{positives}

## Negative example

{negatives}

## Performance measurement

- Replaced task: {draft.replaced_task}
- Frequency per week: {draft.frequency_per_week}
- Estimated hours saved per week: {draft.estimated_hours_saved_per_week}
- Expected failure modes: {", ".join(draft.expected_failure_modes)}
- Dependencies: {", ".join(draft.dependencies) if draft.dependencies else "None recorded"}
- Potential overlap: {", ".join(draft.overlap_candidates) if draft.overlap_candidates else "Not yet assessed"}

## Candidate boundary

This file is staged for evaluation only. It is not active, and it must not be promoted without passing trigger, real-case, regression, independent-review, and explicit-approval gates.
"""


def _write_new(path: Path, content: str) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(content)


@dataclass(frozen=True)
class CandidateReceipt:
    name: str
    version: str
    path: str
    candidate_sha256: str
    artifact_sha256: dict[str, str]
    status: str = "CANDIDATE_NOT_ACTIVE"


@dataclass(frozen=True)
class CandidateValidation:
    valid: bool
    errors: tuple[str, ...]
    name: str | None = None
    version: str | None = None
    candidate_sha256: str | None = None


@dataclass(frozen=True)
class PromotionEvidence:
    test_status: str
    activation_status: str
    exclusion_status: str
    real_case_status: str
    regression_status: str
    approved_by: str | None
    approval_ref: str | None
    independent_review_ref: str | None
    candidate_sha256: str


@dataclass(frozen=True)
class PromotionDecision:
    eligible: bool
    blockers: tuple[str, ...]
    candidate_sha256: str | None


def stage_candidate(draft: SkillDraft, repo_root: str | Path) -> CandidateReceipt:
    """Create a non-active B-ACES candidate under runs/B-ACES/candidates/.

    The active skill index is read for collision/version checks and is never changed.
    """
    draft.validate()
    root = Path(repo_root).resolve(strict=True)
    index_path = root / "barrot_agent" / "skills" / "SKILL-INDEX.md"
    if not index_path.is_file():
        raise SkillFactoryError(f"active skill index missing: {index_path}")
    active = _active_skill_versions(index_path.read_text(encoding="utf-8"))
    current_version = active.get(draft.name)
    if current_version is None and draft.base_version is not None:
        raise SkillFactoryError("base_version supplied for a skill not present in the active index")
    if current_version is not None:
        if draft.base_version != current_version:
            raise SkillFactoryError(
                f"active skill {draft.name!r} is {current_version}; base_version must match"
            )
        if _version_tuple(draft.version) <= _version_tuple(current_version):
            raise SkillFactoryError("candidate update must increase the active skill version")

    candidate_root = root / "runs" / "B-ACES" / "candidates"
    for component in (root / "runs", root / "runs" / "B-ACES", candidate_root):
        if component.is_symlink():
            raise SkillFactoryError(f"candidate path contains symlink: {component}")
    candidate_root.mkdir(parents=True, exist_ok=True)
    candidate_root_resolved = candidate_root.resolve(strict=True)
    if not candidate_root_resolved.is_relative_to(root):
        raise SkillFactoryError("candidate root escapes repository root")

    final_dir = candidate_root_resolved / draft.name / draft.version
    if final_dir.exists() or final_dir.is_symlink():
        raise SkillFactoryError(f"candidate already exists: {final_dir}")
    final_dir.parent.mkdir(parents=True, exist_ok=True)
    if final_dir.parent.is_symlink() or not final_dir.parent.resolve().is_relative_to(candidate_root_resolved):
        raise SkillFactoryError("candidate parent escapes candidate root")

    skill_text = _render_skill(draft)
    changelog = (
        f"# {draft.name} changelog\n\n"
        f"## {draft.version} — candidate\n\n"
        "- Initial isolated B-ACES candidate.\n"
        "- Not active; promotion requires independent evidence and explicit approval.\n"
    )
    test_plan = (
        f"# {draft.name} candidate test plan\n\n"
        "Status: NOT RUN. This plan is not evidence of a passing test.\n\n"
        "## Positive trigger cases\n\n"
        + "\n".join(f"- {x}" for x in draft.positive_examples)
        + "\n\n## Negative trigger cases\n\n"
        + "\n".join(f"- {x}" for x in draft.negative_examples)
        + "\n\n## Real-case tests\n\n"
        + "\n".join(f"- {x}" for x in draft.test_references)
        + "\n\nRuntime activation/exclusion checks must be run through the actual Barrot runtime.\n"
    )
    artifacts = {
        "SKILL.md": skill_text.encode("utf-8"),
        "CHANGELOG.md": changelog.encode("utf-8"),
        "tests/test_01.md": test_plan.encode("utf-8"),
    }
    hashes = {name: _sha256(data) for name, data in artifacts.items()}
    metadata: dict[str, Any] = {
        "name": draft.name,
        "version": draft.version,
        "base_version": draft.base_version,
        "status": "candidate",
        "active": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "candidate_sha256": hashes["SKILL.md"],
        "artifact_sha256": hashes,
        "positive_example_count": len(draft.positive_examples),
        "negative_example_count": len(draft.negative_examples),
        "activation_test_status": "NOT_RUN",
        "exclusion_test_status": "NOT_RUN",
        "real_case_test_status": "NOT_RUN",
        "regression_test_status": "NOT_RUN",
        "approval_status": "REQUIRED",
        "source_refs": list(draft.source_refs),
        "dependencies": list(draft.dependencies),
        "overlap_candidates": list(draft.overlap_candidates),
        "performance": {
            "replaced_task": draft.replaced_task,
            "frequency_per_week": draft.frequency_per_week,
            "estimated_hours_saved_per_week": draft.estimated_hours_saved_per_week,
            "actual_hours_saved_per_week": None,
            "expected_failure_modes": list(draft.expected_failure_modes),
        },
    }
    metadata_text = json.dumps(metadata, indent=2, sort_keys=True) + "\n"

    temp_dir = Path(tempfile.mkdtemp(prefix=".baces-stage-", dir=str(candidate_root_resolved)))
    try:
        (temp_dir / "tests").mkdir()
        _write_new(temp_dir / "SKILL.md", skill_text)
        _write_new(temp_dir / "CHANGELOG.md", changelog)
        _write_new(temp_dir / "tests" / "test_01.md", test_plan)
        _write_new(temp_dir / "metadata.json", metadata_text)
        if final_dir.exists() or final_dir.is_symlink():
            raise SkillFactoryError(f"candidate appeared during staging: {final_dir}")
        os.rename(temp_dir, final_dir)
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise

    return CandidateReceipt(
        name=draft.name,
        version=draft.version,
        path=str(final_dir.relative_to(root)),
        candidate_sha256=hashes["SKILL.md"],
        artifact_sha256=hashes,
    )


def validate_candidate(candidate_path: str | Path, repo_root: str | Path) -> CandidateValidation:
    """Verify candidate containment, required files, B-ACES sections and hashes."""
    root = Path(repo_root).resolve(strict=True)
    candidate_root_raw = root / "runs" / "B-ACES" / "candidates"
    for component in (root / "runs", root / "runs" / "B-ACES", candidate_root_raw):
        if component.is_symlink():
            return CandidateValidation(False, (f"candidate root contains symlink: {component}",))
    candidate_root = candidate_root_raw.resolve(strict=False)
    if not candidate_root.is_relative_to(root):
        return CandidateValidation(False, ("candidate root escapes repository root",))
    supplied = Path(candidate_path)
    if not supplied.is_absolute():
        supplied = root / supplied
    cursor = supplied
    while True:
        if cursor.is_symlink():
            return CandidateValidation(False, (f"candidate path contains symlink: {cursor}",))
        if cursor == root or cursor.parent == cursor:
            break
        cursor = cursor.parent
    try:
        path = supplied.resolve(strict=True)
    except OSError as exc:
        return CandidateValidation(False, (f"candidate path unavailable: {exc}",))
    if not path.is_relative_to(candidate_root):
        return CandidateValidation(False, ("candidate path is outside B-ACES candidate root",))

    errors: list[str] = []
    required = ("SKILL.md", "metadata.json", "CHANGELOG.md", "tests/test_01.md")
    for relative in required:
        artifact = path / relative
        if artifact.is_symlink():
            errors.append(f"symlink is not allowed: {relative}")
        elif not artifact.is_file():
            errors.append(f"missing required file: {relative}")
    if errors:
        return CandidateValidation(False, tuple(errors))

    try:
        metadata = json.loads((path / "metadata.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return CandidateValidation(False, (f"invalid metadata.json: {exc}",))
    relative_parts = path.relative_to(candidate_root).parts
    if len(relative_parts) != 2 or relative_parts[0] != metadata.get("name") or relative_parts[1] != metadata.get("version"):
        errors.append("candidate directory does not match metadata name/version")
    expected_hashes = {"SKILL.md", "CHANGELOG.md", "tests/test_01.md"}
    if set(metadata.get("artifact_sha256", {})) != expected_hashes:
        errors.append("artifact_sha256 must cover SKILL.md, CHANGELOG.md, and tests/test_01.md")
    if metadata.get("positive_example_count", 0) < 2:
        errors.append("candidate requires at least two positive examples")
    if metadata.get("negative_example_count", 0) < 1:
        errors.append("candidate requires at least one negative example")

    skill_bytes = (path / "SKILL.md").read_bytes()
    skill_text = skill_bytes.decode("utf-8")
    for section in _REQUIRED_SECTIONS:
        if section not in skill_text:
            errors.append(f"missing skill section: {section}")
    if metadata.get("status") != "candidate" or metadata.get("active") is not False:
        errors.append("candidate metadata must remain non-active")
    for relative, expected in metadata.get("artifact_sha256", {}).items():
        artifact = path / relative
        if not artifact.is_file() or _sha256(artifact.read_bytes()) != expected:
            errors.append(f"artifact hash mismatch: {relative}")
    if metadata.get("candidate_sha256") != _sha256(skill_bytes):
        errors.append("candidate SHA-256 mismatch")
    return CandidateValidation(
        valid=not errors,
        errors=tuple(errors),
        name=metadata.get("name"),
        version=metadata.get("version"),
        candidate_sha256=_sha256(skill_bytes),
    )


def check_promotion_eligibility(
    candidate_path: str | Path,
    repo_root: str | Path,
    evidence: PromotionEvidence,
) -> PromotionDecision:
    """Fail-closed promotion check; returns a decision and performs no promotion."""
    validation = validate_candidate(candidate_path, repo_root)
    blockers = list(validation.errors)
    if not validation.valid:
        return PromotionDecision(False, tuple(blockers), validation.candidate_sha256)
    if evidence.candidate_sha256 != validation.candidate_sha256:
        blockers.append("approval evidence is not bound to the current candidate hash")
    for label, value in (
        ("test", evidence.test_status),
        ("activation", evidence.activation_status),
        ("exclusion", evidence.exclusion_status),
        ("real-case", evidence.real_case_status),
        ("regression", evidence.regression_status),
    ):
        if value.upper() != "PASS":
            blockers.append(f"{label} validation is not PASS")
    for label, value in (
        ("approved_by", evidence.approved_by),
        ("approval_ref", evidence.approval_ref),
        ("independent_review_ref", evidence.independent_review_ref),
    ):
        if not value or not value.strip():
            blockers.append(f"{label} is required")
    return PromotionDecision(not blockers, tuple(blockers), validation.candidate_sha256)
