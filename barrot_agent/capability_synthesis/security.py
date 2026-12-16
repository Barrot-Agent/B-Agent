"""Independent security audit for capability-synthesis verification.

The executor that runs a skill test must not be the only judge of whether the
run was safe. This module re-derives every security property from the recorded
evidence and from the recipe, without trusting the executor's boolean flags.

A skill is verified only when *both* the test process succeeded and this audit
passes. An exit code of zero is never sufficient on its own.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .models import CapabilityRecipe, CommandEvidence, TestCommand
from .sandbox import (
    DEFAULT_EXECUTABLE_ALLOWLIST,
    REQUIRED_CONTROLS,
    SANDBOX_POLICY_VERSION,
    ResourceLimits,
    SandboxPolicyError,
    redact_secrets,
    validate_test_command,
)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class SecurityFinding:
    """One independently checked property."""

    check: str
    passed: bool
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"check": self.check, "passed": self.passed, "detail": self.detail}


@dataclass(frozen=True)
class SecurityAudit:
    """Result of the independent verification audit."""

    policy_version: str
    findings: tuple[SecurityFinding, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return bool(self.findings) and all(item.passed for item in self.findings)

    @property
    def failures(self) -> tuple[SecurityFinding, ...]:
        return tuple(item for item in self.findings if not item.passed)

    def with_finding(self, finding: SecurityFinding) -> "SecurityAudit":
        return SecurityAudit(
            policy_version=self.policy_version,
            findings=(*self.findings, finding),
            metadata=dict(self.metadata),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "policy_version": self.policy_version,
            "passed": self.passed,
            "findings": [item.to_dict() for item in self.findings],
            "failures": [item.check for item in self.failures],
            "metadata": dict(self.metadata),
        }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def audit_verification(
    *,
    recipe: CapabilityRecipe,
    test: CommandEvidence,
    capabilities: Mapping[str, Any],
    skill_hash: str | None = None,
    limits: ResourceLimits | None = None,
) -> SecurityAudit:
    """Re-derive the verification properties from recorded evidence."""
    limits = limits or ResourceLimits()
    findings: list[SecurityFinding] = []

    def record(check: str, passed: bool, detail: str = "") -> None:
        findings.append(SecurityFinding(check=check, passed=bool(passed), detail=detail))

    sandbox = dict(capabilities or {})
    evidence_sandbox = dict(test.sandbox or {})
    controls = dict(sandbox.get("controls") or {})
    evidence_controls = dict(evidence_sandbox.get("controls") or {})

    # 1. A real backend must have demonstrated enforcement, and the executor
    #    must not have been blocked from running.
    missing_declared = list(sandbox.get("missing_controls") or [])
    record(
        "sandbox_enforced",
        sandbox.get("enforced") is True
        and evidence_sandbox.get("enforced") is True
        and not missing_declared,
        f"backend={sandbox.get('backend')!r} enforced={sandbox.get('enforced')!r} "
        f"missing={missing_declared}",
    )
    record("not_blocked", not test.blocked_reason, test.blocked_reason)

    # 2. Every required control must be present and active in both records.
    missing = [
        name
        for name in REQUIRED_CONTROLS
        if controls.get(name) is not True or evidence_controls.get(name) is not True
    ]
    record("controls_complete", not missing, f"missing={missing}")

    # 3. Policy version must match the running policy, not a claimed one.
    record(
        "policy_version",
        sandbox.get("policy_version") == SANDBOX_POLICY_VERSION
        and test.policy_version == SANDBOX_POLICY_VERSION
        and evidence_sandbox.get("policy_version") == SANDBOX_POLICY_VERSION,
        f"expected={SANDBOX_POLICY_VERSION}",
    )

    # 4. No shell is involved anywhere in the contract.
    shell_free = (
        isinstance(recipe.test, TestCommand)
        and isinstance(test.argv, tuple)
        and bool(test.argv)
        and not evidence_sandbox.get("shell")
        and "shell" not in test.to_dict()
    )
    record("no_shell", shell_free, "recipe test must be executable+argv")

    # 5. Re-validate the recipe independently of the executor.
    try:
        resolved = validate_test_command(recipe.test, limits=limits)
    except SandboxPolicyError as error:
        record("policy_validated", False, str(error))
        resolved = None
    else:
        record("policy_validated", True, resolved.executable_path)

    if resolved is not None:
        record(
            "argv_matches_recipe",
            tuple(test.argv) == tuple(resolved.argv),
            f"recorded={len(test.argv)} expected={len(resolved.argv)}",
        )
        record(
            "executable_identity",
            test.executable_sha256 == resolved.executable_sha256
            and bool(_SHA256.fullmatch(test.executable_sha256 or ""))
            and Path(resolved.executable_path).is_file()
            and _sha256_file(Path(resolved.executable_path)) == test.executable_sha256,
            f"sha256={test.executable_sha256[:16]}...",
        )
        record(
            "executable_allowlisted",
            resolved.executable in DEFAULT_EXECUTABLE_ALLOWLIST,
            resolved.executable,
        )

    # 6. Process outcome must be internally consistent.
    expected_pass = (
        test.exit_code == 0 and not test.timed_out and not test.output_truncated
    )
    record(
        "exit_consistent",
        test.passed == expected_pass,
        f"passed={test.passed} exit={test.exit_code} timed_out={test.timed_out}",
    )

    # 7. Output must be bounded and already redacted.
    encoded = test.output.encode("utf-8", "replace")
    record("output_bounded", len(encoded) <= limits.max_output_bytes, f"bytes={len(encoded)}")
    redacted, count = redact_secrets(test.output)
    record("output_redacted", str(redacted) == test.output, f"redactions_pending={count}")

    # 8. Provenance must be complete.
    provenance = {
        "executable": test.executable,
        "executable_path": test.executable_path,
        "executable_sha256": test.executable_sha256,
        "argv": test.argv,
        "policy_version": test.policy_version,
        "sandbox_backend": sandbox.get("backend"),
    }
    incomplete = [key for key, value in provenance.items() if not value]
    record("provenance_complete", not incomplete, f"missing={incomplete}")

    # 9. The hash is optional until the skill file has been written.
    if skill_hash is not None:
        record(
            "skill_hash",
            bool(_SHA256.fullmatch((skill_hash or "").removeprefix("sha256:"))),
            skill_hash,
        )

    return SecurityAudit(
        policy_version=SANDBOX_POLICY_VERSION,
        findings=tuple(findings),
        metadata={"backend": sandbox.get("backend", "")},
    )
