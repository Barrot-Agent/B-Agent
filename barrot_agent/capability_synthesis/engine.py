"""Chameleon Capability Synthesis engine.

The engine resolves one requested capability recursively:

1. REUSE an installed B-ACES skill / repository script / importable module.
2. ADAPT an existing capability through a declared adapter recipe.
3. ACQUIRE through an explicitly supplied acquirer. CCS never installs a
   package on its own.
4. CONSTRUCT a new B-ACES skill from a deterministic recipe and its test.

Every path is validated by command evidence. A blocked dependency blocks the
parent. No model output is accepted as proof.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from barrot_agent.ingestion.mmi_contract import (
    EvidenceState,
    MMIComponent,
    MMIEvidence,
    MMIOutcome,
    MMIResult,
    MMISource,
    MMIStage,
    MMIState,
    StageStatus,
)
from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.orchestration.self_bundle import redact_secrets
from barrot_agent.orchestration.verified_learning_store import VerifiedLearningStore

from .catalog import CapabilityCatalog, CatalogEntry, DependencyProbe
from .learning import SynthesisLearningLedger
from .models import (
    CapabilityRequirement,
    CapabilityResolution,
    CommandEvidence,
    DependencyResolution,
    ResolutionStrategy,
    SynthesisReport,
    SynthesisStatus,
)
from .skills import SkillInstallation, SkillInstaller, SkillIntegrationError


class SynthesisError(RuntimeError):
    """Raised when CCS cannot produce a trustworthy report."""


@dataclass(frozen=True)
class AcquisitionResult:
    """Result returned by an explicitly supplied capability acquirer."""

    acquired: bool
    detail: str = ""
    module: str = ""
    path: str = ""
    verified: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "acquired": self.acquired,
            "detail": self.detail,
            "module": self.module,
            "path": self.path,
            "verified": self.verified,
        }


def _utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _canonical_hash(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _skill_name(capability_id: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", capability_id).strip("-")
    if not name:
        name = "capability"
    return name[:64]


class CapabilitySynthesizer:
    """Resolve capability gaps through reuse, adaptation, acquisition, or construction."""

    def __init__(
        self,
        *,
        catalog: CapabilityCatalog,
        skills_root: str | Path | None = None,
        workspace: str | Path = ".",
        learning: SynthesisLearningLedger | None = None,
        verified_learning: VerifiedLearningStore | None = None,
        mmi_ledger_path: str | Path | None = None,
        acquirer: Callable[[CapabilityRequirement], AcquisitionResult] | None = None,
        allow_acquisition: bool = False,
        max_depth: int = 4,
        command_timeout: int = 120,
    ):
        self.catalog = catalog
        self.workspace = Path(workspace).resolve()
        self.skills_root = Path(skills_root or self.workspace / "barrot_agent" / "skills").resolve()
        self.learning = learning or SynthesisLearningLedger(
            self.workspace / "data" / "capability_synthesis" / "learning.jsonl"
        )
        self.verified_learning = verified_learning or VerifiedLearningStore(
            self.workspace / "data" / "evolution" / "verified_lessons.jsonl"
        )
        self.mmi_ledger = MMILedger(
            mmi_ledger_path
            or self.workspace / "data" / "capability_synthesis" / "mmi_ledger.jsonl"
        )
        self.acquirer = acquirer
        self.allow_acquisition = bool(allow_acquisition)
        self.max_depth = int(max_depth)
        if self.max_depth < 1:
            raise SynthesisError("max_depth must be at least 1")
        self.command_timeout = int(command_timeout)
        if self.command_timeout < 1:
            raise SynthesisError("command_timeout must be positive")
        self.skill_installer = SkillInstaller(
            skills_root=self.skills_root,
            command_timeout=self.command_timeout,
        )
        self._resolved: dict[str, CapabilityResolution] = {}
        self._order: list[CapabilityResolution] = []
        self._visiting: set[str] = set()

    def synthesize(self, requirement: CapabilityRequirement) -> SynthesisReport:
        """Resolve the requirement and return a hashable evidence report."""
        if not isinstance(requirement, CapabilityRequirement):
            raise SynthesisError("requirement must be a CapabilityRequirement")
        if not requirement.capability_id.strip():
            raise SynthesisError("capability_id must be non-empty")

        self.catalog.refresh()
        self._resolved = {}
        self._order = []
        self._visiting = set()

        root = self._resolve(requirement, depth=0)
        resolutions = list(self._order)
        if not resolutions or resolutions[-1].capability_id != root.capability_id:
            resolutions.append(root)

        request_id = _canonical_hash(requirement.to_dict())
        mmi_result = self._build_mmi_result(requirement, resolutions)
        report = SynthesisReport(
            request_id=request_id,
            root_capability=requirement.capability_id,
            status=root.status,
            resolutions=resolutions,
            mmi_result=mmi_result,
        )

        evidence_hash = report.content_hash()
        ledger_record = self.mmi_ledger.append(
            "CAPABILITY_SYNTHESIS",
            redact_secrets({
                "capability_id": requirement.capability_id,
                "status": root.status.value,
                "evidence_hash": evidence_hash,
                "resolutions": [
                    {
                        "capability_id": item.capability_id,
                        "status": item.status.value,
                        "strategy": item.strategy.value if item.strategy else None,
                        "verified": item.verified,
                    }
                    for item in resolutions
                ],
                "dependencies": list(requirement.dependencies),
            })[0],
            source_id=str(mmi_result["source"]["source_id"]),
            result_hash=evidence_hash,
        )
        report.ledger_record_hash = str(ledger_record.get("record_hash", ""))

        improvement = self.learning.improvement_for(
            requirement.capability_id,
            now_verified=root.verified,
        )
        entry = self.learning.append_report(report, improvement=improvement)
        report.learning_entry_id = str(entry.get("entry_id", ""))
        if report.verified:
            self.learning.record_verified_lesson(report, store=self.verified_learning)
        return report

    # ------------------------------------------------------------------ resolve

    def _resolve(
        self,
        requirement: CapabilityRequirement,
        *,
        depth: int,
    ) -> CapabilityResolution:
        capability_id = requirement.capability_id
        existing = self._resolved.get(capability_id)
        if existing is not None:
            return existing

        if depth > self.max_depth:
            return self._blocked(
                requirement,
                reason=f"maximum dependency depth {self.max_depth} exceeded",
                next_action="Flatten the dependency graph or raise max_depth with evidence.",
            )
        if capability_id in self._visiting:
            return self._blocked(
                requirement,
                reason=f"dependency cycle detected at {capability_id}",
                next_action="Remove the cycle before synthesis can proceed.",
            )

        self._visiting.add(capability_id)
        try:
            dependencies: list[DependencyResolution] = []
            for dependency_id in requirement.dependencies:
                dependencies.append(self._resolve_dependency(dependency_id, depth=depth + 1))

            failed = [item for item in dependencies if not item.satisfied]
            if failed:
                resolution = self._blocked(
                    requirement,
                    reason=(
                        "unsatisfied dependencies: "
                        + ", ".join(item.dependency_id for item in failed)
                    ),
                    next_action=(
                        "Resolve the dependencies listed in this report, then rerun synthesis."
                    ),
                    dependencies=dependencies,
                )
                return self._remember(resolution)

            strategy = self._choose_strategy(requirement)
            if strategy is ResolutionStrategy.REUSE:
                resolution = self._resolve_reuse(requirement, dependencies)
            elif strategy is ResolutionStrategy.CONSTRUCT:
                resolution = self._resolve_construct(requirement, dependencies)
            elif strategy is ResolutionStrategy.ADAPT:
                resolution = self._resolve_adapt(requirement, dependencies, depth=depth)
            elif strategy is ResolutionStrategy.ACQUIRE:
                resolution = self._resolve_acquire(requirement, dependencies)
            else:
                resolution = self._blocked(
                    requirement,
                    reason="no viable resolution strategy",
                    next_action=(
                        "Register a recipe, point at an existing skill/module, "
                        "or supply an explicit acquirer."
                    ),
                    dependencies=dependencies,
                )
            return self._remember(resolution)
        finally:
            self._visiting.discard(capability_id)

    def _remember(self, resolution: CapabilityResolution) -> CapabilityResolution:
        if resolution.capability_id in self._resolved:
            return self._resolved[resolution.capability_id]
        self._resolved[resolution.capability_id] = resolution
        self._order.append(resolution)
        return resolution

    def _resolve_dependency(self, dependency_id: str, *, depth: int) -> DependencyResolution:
        kind, value = self.catalog.classify_dependency(dependency_id)
        if kind == "capability":
            entry = self.catalog.lookup(value)
            if entry is not None:
                return DependencyResolution(
                    dependency_id=dependency_id,
                    kind="capability",
                    satisfied=True,
                    detail=entry.location,
                    strategy=ResolutionStrategy.REUSE.value,
                )
            spec = self.catalog.spec(value)
            if spec is not None:
                resolution = self._resolve(spec, depth=depth)
                return DependencyResolution(
                    dependency_id=dependency_id,
                    kind="capability",
                    satisfied=resolution.status is SynthesisStatus.RESOLVED,
                    detail=resolution.reason or resolution.skill_path,
                    strategy=resolution.strategy.value if resolution.strategy else "",
                )
            return DependencyResolution(
                dependency_id=dependency_id,
                kind="capability",
                satisfied=False,
                detail="capability not found",
            )

        probe = self.catalog.probe_dependency(dependency_id)
        if probe.satisfied:
            return self._probe_resolution(dependency_id, probe)
        if self.acquirer is not None and self.allow_acquisition:
            acquired = self.acquirer(
                CapabilityRequirement(
                    capability_id=value,
                    description=f"dependency requested as {dependency_id}",
                    metadata={"dependency_id": dependency_id, "kind": kind},
                )
            )
            if acquired.acquired:
                self.catalog.refresh()
                probe = self.catalog.probe_dependency(dependency_id)
                if probe.satisfied or acquired.verified:
                    return DependencyResolution(
                        dependency_id=dependency_id,
                        kind=kind,
                        satisfied=True,
                        detail=acquired.detail or probe.detail,
                        strategy=ResolutionStrategy.ACQUIRE.value,
                    )
        return self._probe_resolution(dependency_id, probe)

    @staticmethod
    def _probe_resolution(dependency_id: str, probe: DependencyProbe) -> DependencyResolution:
        return DependencyResolution(
            dependency_id=dependency_id,
            kind=probe.kind,
            satisfied=probe.satisfied,
            detail=probe.detail,
            strategy=ResolutionStrategy.REUSE.value if probe.satisfied else "",
        )

    def _choose_strategy(self, requirement: CapabilityRequirement) -> ResolutionStrategy | None:
        if requirement.strategy is not None:
            if self._strategy_viable(requirement, requirement.strategy):
                return requirement.strategy
            return None

        candidates: list[ResolutionStrategy] = []
        if self._existing_entry(requirement) is not None:
            candidates.append(ResolutionStrategy.REUSE)
        if requirement.recipe is not None and requirement.metadata.get("adapt_from"):
            candidates.append(ResolutionStrategy.ADAPT)
        if requirement.recipe is not None:
            candidates.append(ResolutionStrategy.CONSTRUCT)
        if self.acquirer is not None and self.allow_acquisition:
            candidates.append(ResolutionStrategy.ACQUIRE)

        preferred = self.learning.preferred_strategy(requirement.capability_id, candidates)
        if preferred is not None:
            return preferred
        return candidates[0] if candidates else None

    def _strategy_viable(
        self,
        requirement: CapabilityRequirement,
        strategy: ResolutionStrategy,
    ) -> bool:
        if strategy is ResolutionStrategy.REUSE:
            return self._existing_entry(requirement) is not None
        if strategy is ResolutionStrategy.CONSTRUCT:
            return requirement.recipe is not None
        if strategy is ResolutionStrategy.ADAPT:
            return (
                requirement.recipe is not None
                and isinstance(requirement.metadata.get("adapt_from"), str)
                and bool(str(requirement.metadata["adapt_from"]).strip())
            )
        if strategy is ResolutionStrategy.ACQUIRE:
            return self.acquirer is not None and self.allow_acquisition
        return False

    def _existing_entry(self, requirement: CapabilityRequirement) -> CatalogEntry | None:
        for candidate in (requirement.capability_id, requirement.skill, requirement.module):
            if not candidate:
                continue
            entry = self.catalog.lookup(candidate)
            if entry is not None:
                return entry
        return None

    # ------------------------------------------------------------------ strategies

    def _resolve_reuse(
        self,
        requirement: CapabilityRequirement,
        dependencies: list[DependencyResolution],
    ) -> CapabilityResolution:
        entry = self._existing_entry(requirement)
        if entry is None:
            return self._blocked(
                requirement,
                reason="reuse requested but no existing capability was found",
                next_action="Provide a recipe or an acquirer.",
                dependencies=dependencies,
            )
        if entry.kind == "skill" and entry.status != "verified":
            return self._blocked(
                requirement,
                reason=f"existing skill is not verified (status={entry.status})",
                next_action=(
                    f"Inspect {entry.location}/EVIDENCE.json, repair or remove the draft "
                    "skill, then rerun synthesis."
                ),
                dependencies=dependencies,
                evidence={"catalog_entry": entry.to_dict()},
            )
        tests = self._run_acceptance_tests(requirement.acceptance_tests)
        if tests and not all(item.passed for item in tests):
            return self._blocked(
                requirement,
                reason="existing capability failed its acceptance tests",
                next_action="Repair the existing capability or provide a construction recipe.",
                dependencies=dependencies,
                tests=tests,
                evidence={"catalog_entry": entry.to_dict()},
            )
        return CapabilityResolution(
            capability_id=requirement.capability_id,
            status=SynthesisStatus.RESOLVED,
            strategy=ResolutionStrategy.REUSE,
            description=requirement.description,
            dependencies=dependencies,
            tests=tests,
            evidence={
                "catalog_entry": entry.to_dict(),
                "reuse": "existing capability accepted; no new files written",
                "existing_status": entry.status,
            },
            skill_path=entry.location if entry.kind == "skill" else "",
            skill_verified=entry.kind == "skill" and entry.status == "verified",
            skill_hash=entry.fingerprint,
            reason=f"reused {entry.kind} at {entry.location}",
        )

    def _resolve_construct(
        self,
        requirement: CapabilityRequirement,
        dependencies: list[DependencyResolution],
    ) -> CapabilityResolution:
        return self._construct_skill(
            requirement,
            dependencies,
            strategy=ResolutionStrategy.CONSTRUCT,
        )

    def _resolve_adapt(
        self,
        requirement: CapabilityRequirement,
        dependencies: list[DependencyResolution],
        *,
        depth: int,
    ) -> CapabilityResolution:
        base_id = str(requirement.metadata.get("adapt_from", "")).strip()
        if not base_id:
            return self._blocked(
                requirement,
                reason="adapt strategy requires metadata.adapt_from",
                next_action="Name the existing capability to adapt.",
                dependencies=dependencies,
                strategy=ResolutionStrategy.ADAPT,
            )
        base = self._resolve_dependency(f"capability:{base_id}", depth=depth + 1)
        dependencies = dependencies + [base]
        if not base.satisfied:
            return self._blocked(
                requirement,
                reason=f"adapt base capability is unavailable: {base_id}",
                next_action="Resolve the adapt base first.",
                dependencies=dependencies,
                strategy=ResolutionStrategy.ADAPT,
            )
        return self._construct_skill(
            requirement,
            dependencies,
            strategy=ResolutionStrategy.ADAPT,
        )

    def _construct_skill(
        self,
        requirement: CapabilityRequirement,
        dependencies: list[DependencyResolution],
        *,
        strategy: ResolutionStrategy,
    ) -> CapabilityResolution:
        recipe = requirement.recipe
        if recipe is None:
            return self._blocked(
                requirement,
                reason="construction requires a recipe",
                next_action="Provide files, test_files, and a test command.",
                dependencies=dependencies,
                strategy=strategy,
            )

        name = str(requirement.metadata.get("skill_name") or _skill_name(requirement.capability_id))
        existing = self.catalog.lookup(f"skill:{name}")
        if existing is not None:
            if existing.status != "verified":
                return self._blocked(
                    requirement,
                    reason=f"existing skill {name} is not verified (status={existing.status})",
                    next_action=(
                        f"Inspect {existing.location}/EVIDENCE.json, repair or remove the draft "
                        "skill, then rerun synthesis."
                    ),
                    dependencies=dependencies,
                    evidence={"catalog_entry": existing.to_dict()},
                    strategy=strategy,
                )
            tests = self._run_acceptance_tests(requirement.acceptance_tests)
            if tests and not all(item.passed for item in tests):
                return self._blocked(
                    requirement,
                    reason="existing constructed skill failed acceptance tests",
                    next_action="Repair the existing skill or remove it before reconstruction.",
                    dependencies=dependencies,
                    tests=tests,
                    evidence={"catalog_entry": existing.to_dict()},
                    strategy=strategy,
                )
            return CapabilityResolution(
                capability_id=requirement.capability_id,
                status=SynthesisStatus.RESOLVED,
                strategy=strategy,
                description=requirement.description,
                dependencies=dependencies,
                tests=tests,
                evidence={
                    "catalog_entry": existing.to_dict(),
                    "reuse": "a previously constructed verified skill already exists",
                },
                skill_path=existing.location,
                skill_verified=True,
                skill_hash=existing.fingerprint,
                reason=f"reused existing verified skill {name}",
            )

        try:
            installation: SkillInstallation = self.skill_installer.install(
                name=name,
                description=requirement.description,
                recipe=recipe,
                dependencies=[item.dependency_id for item in dependencies],
                evidence={
                    "strategy": strategy.value,
                    "capability_id": requirement.capability_id,
                    "dependencies": [item.dependency_id for item in dependencies],
                },
            )
        except SkillIntegrationError as exc:
            return self._blocked(
                requirement,
                reason=f"skill integration failed: {exc}",
                next_action="Inspect the skill directory and repair the recipe or test.",
                dependencies=dependencies,
            )

        tests = list(installation.evidence) + self._run_acceptance_tests(
            requirement.acceptance_tests
        )
        passed = installation.verified and all(item.passed for item in tests)
        evidence = {
            "installation": installation.to_dict(),
            "strategy_evidence": strategy.value,
        }
        if not passed:
            return CapabilityResolution(
                capability_id=requirement.capability_id,
                status=SynthesisStatus.BLOCKED,
                strategy=strategy,
                description=requirement.description,
                dependencies=dependencies,
                tests=tests,
                evidence=evidence,
                skill_path=installation.path,
                skill_verified=False,
                skill_hash=installation.skill_hash,
                reason="constructed skill failed its declared test",
                next_actions=[
                    f"Inspect {installation.path}/EVIDENCE.json and fix the recipe or test.",
                    "Rerun synthesis only after the test command exits zero.",
                ],
            )
        return CapabilityResolution(
            capability_id=requirement.capability_id,
            status=SynthesisStatus.RESOLVED,
            strategy=strategy,
            description=requirement.description,
            dependencies=dependencies,
            tests=tests,
            evidence=evidence,
            skill_path=installation.path,
            skill_verified=True,
            skill_hash=installation.skill_hash,
            reason=f"constructed and verified B-ACES skill {name}",
        )

    def _resolve_acquire(
        self,
        requirement: CapabilityRequirement,
        dependencies: list[DependencyResolution],
    ) -> CapabilityResolution:
        if self.acquirer is None or not self.allow_acquisition:
            return self._blocked(
                requirement,
                reason="acquisition is disabled",
                next_action="Provide an explicit acquirer and set allow_acquisition=True.",
                dependencies=dependencies,
            )
        acquired = self.acquirer(requirement)
        if not acquired.acquired:
            return self._blocked(
                requirement,
                reason=f"acquirer did not acquire the capability: {acquired.detail}",
                next_action="Inspect the acquirer result and provide a local fallback.",
                dependencies=dependencies,
                evidence={"acquisition": acquired.to_dict()},
            )
        tests = self._run_acceptance_tests(requirement.acceptance_tests)
        if tests and not all(item.passed for item in tests):
            return self._blocked(
                requirement,
                reason="acquired capability failed its acceptance tests",
                next_action="Repair the acquired capability or reject it.",
                dependencies=dependencies,
                tests=tests,
                evidence={"acquisition": acquired.to_dict()},
            )
        return CapabilityResolution(
            capability_id=requirement.capability_id,
            status=SynthesisStatus.RESOLVED,
            strategy=ResolutionStrategy.ACQUIRE,
            description=requirement.description,
            dependencies=dependencies,
            tests=tests,
            evidence={"acquisition": acquired.to_dict()},
            reason=acquired.detail or "capability acquired through the supplied acquirer",
        )

    # ------------------------------------------------------------------ evidence

    def _run_acceptance_tests(self, commands: Iterable[str]) -> list[CommandEvidence]:
        evidence: list[CommandEvidence] = []
        for command in commands:
            if not isinstance(command, str) or not command.strip():
                continue
            started = time.monotonic()
            try:
                completed = subprocess.run(
                    command,
                    shell=True,
                    cwd=self.workspace,
                    capture_output=True,
                    text=True,
                    timeout=self.command_timeout,
                )
                duration_ms = int((time.monotonic() - started) * 1000)
                output = (completed.stdout or "") + (completed.stderr or "")
                evidence.append(
                    CommandEvidence(
                        command=command,
                        passed=completed.returncode == 0,
                        exit_code=completed.returncode,
                        output=output[-4000:],
                        duration_ms=duration_ms,
                    )
                )
            except subprocess.TimeoutExpired as exc:
                evidence.append(
                    CommandEvidence(
                        command=command,
                        passed=False,
                        exit_code=-1,
                        output=f"timed out after {self.command_timeout}s: {exc}",
                        duration_ms=int((time.monotonic() - started) * 1000),
                    )
                )
            except OSError as exc:
                evidence.append(
                    CommandEvidence(
                        command=command,
                        passed=False,
                        exit_code=-1,
                        output=f"{type(exc).__name__}: {exc}",
                        duration_ms=int((time.monotonic() - started) * 1000),
                    )
                )
        return evidence

    def _blocked(
        self,
        requirement: CapabilityRequirement,
        *,
        reason: str,
        next_action: str,
        dependencies: list[DependencyResolution] | None = None,
        tests: list[CommandEvidence] | None = None,
        evidence: dict[str, Any] | None = None,
        strategy: ResolutionStrategy | None = None,
    ) -> CapabilityResolution:
        return CapabilityResolution(
            capability_id=requirement.capability_id,
            status=SynthesisStatus.BLOCKED,
            strategy=strategy,
            description=requirement.description,
            dependencies=list(dependencies or []),
            tests=list(tests or []),
            evidence=dict(evidence or {}),
            reason=reason,
            next_actions=[next_action],
        )

    def _build_mmi_result(
        self,
        requirement: CapabilityRequirement,
        resolutions: list[CapabilityResolution],
    ) -> dict[str, Any]:
        request_hash = _canonical_hash(requirement.to_dict())
        source = MMISource(
            source_id=request_hash.removeprefix("sha256:"),
            source_type="capability_request",
            uri=f"capability://{requirement.capability_id}",
            version="1",
            content_hash=request_hash.removeprefix("sha256:"),
            acquired_at=_utc(),
            provenance={
                "producer": "Barrot Chameleon Capability Synthesis",
                "capability_id": requirement.capability_id,
            },
        )

        components: list[MMIComponent] = []
        evidence: list[MMIEvidence] = []
        gaps: list[dict[str, Any]] = []
        targets: list[dict[str, Any]] = []
        for index, resolution in enumerate(resolutions):
            components.append(
                MMIComponent(
                    component_id=resolution.capability_id,
                    parent_id=None if index == 0 else resolutions[index - 1].capability_id,
                    name=resolution.capability_id,
                    component_depth=min(index, 4),
                    provenance_depth=0,
                    state=(
                        EvidenceState.PARSED
                        if resolution.status is SynthesisStatus.RESOLVED
                        else EvidenceState.UNKNOWN
                    ),
                    source_id=source.source_id,
                )
            )
            for dependency in resolution.dependencies:
                if dependency.satisfied:
                    continue
                gaps.append(
                    {
                        "capability_id": resolution.capability_id,
                        "dependency": dependency.dependency_id,
                        "kind": dependency.kind,
                        "detail": dependency.detail,
                    }
                )
                targets.append(
                    {
                        "dependency_id": dependency.dependency_id,
                        "kind": dependency.kind,
                        "reason": "dependency is not available",
                    }
                )
            evidence.append(
                MMIEvidence(
                    evidence_id=_canonical_hash(
                        {
                            "capability_id": resolution.capability_id,
                            "strategy": resolution.strategy.value if resolution.strategy else None,
                            "status": resolution.status.value,
                            "tests": [item.to_dict() for item in resolution.tests],
                        }
                    ).removeprefix("sha256:"),
                    source_id=source.source_id,
                    component_id=resolution.capability_id,
                    state=(
                        EvidenceState.OBSERVED
                        if resolution.verified
                        else EvidenceState.INFERRED
                    ),
                    statement=(
                        f"{resolution.capability_id}: {resolution.status.value} via "
                        f"{resolution.strategy.value if resolution.strategy else 'none'}; "
                        f"{resolution.reason}"
                    ),
                    support_refs=[
                        item.command for item in resolution.tests if item.passed
                    ],
                    quality=None,
                    confidence=None,
                    generated_by_barrot=True,
                )
            )

        verification_passed = bool(resolutions) and resolutions[-1].verified
        stage_status = {
            MMIState.RECEIVED.value: StageStatus.COMPLETE,
            MMIState.PROVENANCE_CAPTURED.value: StageStatus.COMPLETE,
            MMIState.DECOMPOSED.value: StageStatus.COMPLETE,
            MMIState.EVIDENCE_NORMALIZED.value: StageStatus.COMPLETE,
            MMIState.GAP_ANALYSIS.value: StageStatus.COMPLETE,
            MMIState.CAPABILITY_ANALYZED.value: StageStatus.COMPLETE,
            MMIState.ACQUISITION_TARGETS_GENERATED.value: StageStatus.COMPLETE,
            MMIState.VERIFICATION.value: (
                StageStatus.COMPLETE if verification_passed else StageStatus.BLOCKED
            ),
            MMIState.LEARNING_EXTRACTED.value: StageStatus.COMPLETE,
        }
        stages = [
            MMIStage(name=name, status=status)
            for name, status in stage_status.items()
        ]

        evidence_errors = [
            error
            for item in evidence
            for error in item.validate()
        ]
        result = MMIResult(
            source=source,
            stages=stages,
            components=components,
            evidence=evidence,
            gaps=gaps,
            acquisition_targets=targets,
            outcome=MMIOutcome.NEW_DATASET,
            scope_boundary={
                "rule": (
                    "capability resolution only; no package installation without an explicit "
                    "acquirer"
                ),
                "workspace": str(self.workspace),
            },
            termination={
                "reason": (
                    "verified resolution"
                    if verification_passed
                    else "blocked resolution preserved with next actions"
                ),
                "validation_errors": evidence_errors,
            },
            knowledge_complete=False,
            protocol_complete=False,
        )
        canonical = result.canonical()
        canonical["content_hash"] = result.content_hash()
        return canonical
