"""Data contracts for Chameleon Capability Synthesis (CCS).

The contracts are deliberately small and JSON-serialisable. CCS produces
evidence, not authority: a resolution is only ``RESOLVED`` when every
dependency is available and every declared acceptance test passed.
"""

from __future__ import annotations

import hashlib
import json
import shlex
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class ResolutionStrategy(str, Enum):
    """How a capability was obtained."""

    REUSE = "REUSE"
    ADAPT = "ADAPT"
    ACQUIRE = "ACQUIRE"
    CONSTRUCT = "CONSTRUCT"


class SynthesisStatus(str, Enum):
    RESOLVED = "RESOLVED"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True)
class TestCommand:
    """An executable plus an argument vector.

    There is deliberately no shell: ``executable`` is a single allowlisted
    program name and ``args`` is passed verbatim to ``execve``. Nothing in
    either field is ever interpreted by a shell.
    """

    __test__ = False  # not a pytest test class despite the name

    executable: str
    args: tuple[str, ...] = ()
    timeout_s: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.executable, str):
            raise TypeError("executable must be a string")
        if isinstance(self.args, str):
            raise TypeError("args must be a sequence of strings, not a string")
        object.__setattr__(self, "args", tuple(self.args))
        for item in self.args:
            if not isinstance(item, str):
                raise TypeError("every argv entry must be a string")

    def display(self) -> str:
        """Human-readable rendering. Never passed to a shell."""
        return shlex.join((self.executable, *self.args))

    def to_dict(self) -> dict[str, Any]:
        return {
            "executable": self.executable,
            "args": list(self.args),
            "timeout_s": self.timeout_s,
        }


@dataclass(frozen=True)
class CommandEvidence:
    """Result of one sandboxed command used as proof.

    ``passed`` only records the process outcome. It is not verification: a
    caller must also consult the ``sandbox`` and audit records.
    """

    command: str
    passed: bool
    exit_code: int
    output: str = ""
    duration_ms: int = 0
    executable: str = ""
    executable_path: str = ""
    executable_sha256: str = ""
    argv: tuple[str, ...] = ()
    policy_version: str = ""
    sandbox: Mapping[str, Any] = field(default_factory=dict)
    timed_out: bool = False
    output_truncated: bool = False
    blocked_reason: str = ""

    @property
    def sandbox_enforced(self) -> bool:
        return bool(self.sandbox.get("enforced")) and not self.blocked_reason

    def to_dict(self) -> dict[str, Any]:
        return {
            "command": self.command,
            "passed": self.passed,
            "exit_code": self.exit_code,
            "output": self.output,
            "duration_ms": self.duration_ms,
            "executable": self.executable,
            "executable_path": self.executable_path,
            "executable_sha256": self.executable_sha256,
            "argv": list(self.argv),
            "policy_version": self.policy_version,
            "sandbox": dict(self.sandbox),
            "timed_out": self.timed_out,
            "output_truncated": self.output_truncated,
            "blocked_reason": self.blocked_reason,
            "sandbox_enforced": self.sandbox_enforced,
        }


@dataclass(frozen=True)
class CapabilityRecipe:
    """A deterministic construction recipe.

    ``files`` and ``test_files`` are written into the new B-ACES skill
    directory. ``test`` is the only accepted proof of success, and it is an
    executable-plus-argv contract rather than a shell string.
    """

    files: Mapping[str, str]
    test_files: Mapping[str, str]
    test: TestCommand
    procedure: tuple[str, ...] = ()
    version: str = "1.0.0"

    def to_dict(self) -> dict[str, Any]:
        return {
            "files": dict(self.files),
            "test_files": dict(self.test_files),
            "test": self.test.to_dict(),
            "procedure": list(self.procedure),
            "version": self.version,
        }


@dataclass(frozen=True)
class CapabilityRequirement:
    """A capability the caller wants Barrot to have."""

    capability_id: str
    description: str = ""
    dependencies: tuple[str, ...] = ()
    module: str | None = None
    skill: str | None = None
    acceptance_tests: tuple[TestCommand, ...] = ()
    strategy: ResolutionStrategy | None = None
    recipe: CapabilityRecipe | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "description": self.description,
            "dependencies": list(self.dependencies),
            "module": self.module,
            "skill": self.skill,
            "acceptance_tests": list(self.acceptance_tests),
            "strategy": self.strategy.value if self.strategy else None,
            "recipe": self.recipe.to_dict() if self.recipe else None,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class DependencyResolution:
    dependency_id: str
    kind: str
    satisfied: bool
    detail: str = ""
    strategy: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "dependency_id": self.dependency_id,
            "kind": self.kind,
            "satisfied": self.satisfied,
            "detail": self.detail,
            "strategy": self.strategy,
        }


@dataclass
class CapabilityResolution:
    """One capability and the evidence behind its resolution."""

    capability_id: str
    status: SynthesisStatus
    strategy: ResolutionStrategy | None
    description: str = ""
    dependencies: list[DependencyResolution] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)
    tests: list[CommandEvidence] = field(default_factory=list)
    skill_path: str = ""
    skill_verified: bool = False
    skill_hash: str = ""
    reason: str = ""
    next_actions: list[str] = field(default_factory=list)

    @property
    def verified(self) -> bool:
        """True only when status, process outcome and sandbox enforcement agree."""
        return (
            self.status is SynthesisStatus.RESOLVED
            and bool(self.tests)
            and all(item.passed and item.sandbox_enforced for item in self.tests)
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "status": self.status.value,
            "strategy": self.strategy.value if self.strategy else None,
            "description": self.description,
            "dependencies": [item.to_dict() for item in self.dependencies],
            "evidence": self.evidence,
            "tests": [item.to_dict() for item in self.tests],
            "skill_path": self.skill_path,
            "skill_verified": self.skill_verified,
            "skill_hash": self.skill_hash,
            "reason": self.reason,
            "next_actions": list(self.next_actions),
            "verified": self.verified,
        }


@dataclass
class SynthesisReport:
    """Complete, hashable result of one CCS run."""

    request_id: str
    root_capability: str
    status: SynthesisStatus
    resolutions: list[CapabilityResolution]
    mmi_result: dict[str, Any]
    learning_entry_id: str = ""
    ledger_record_hash: str = ""
    next_actions: list[str] = field(default_factory=list)

    @property
    def resolved(self) -> bool:
        return self.status is SynthesisStatus.RESOLVED

    @property
    def verified(self) -> bool:
        return bool(self.resolutions) and self.resolutions[-1].verified

    def canonical(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "root_capability": self.root_capability,
            "status": self.status.value,
            "resolutions": [item.to_dict() for item in self.resolutions],
            "mmi_result": self.mmi_result,
            "learning_entry_id": self.learning_entry_id,
            "ledger_record_hash": self.ledger_record_hash,
            "next_actions": list(self.next_actions),
            "resolved": self.resolved,
            "verified": self.verified,
        }

    def to_dict(self) -> dict[str, Any]:
        return self.canonical()

    def content_hash(self) -> str:
        payload = json.dumps(
            self.canonical(),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            default=str,
        ).encode("utf-8")
        return "sha256:" + hashlib.sha256(payload).hexdigest()
