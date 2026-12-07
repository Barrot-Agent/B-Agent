"""B-ACES skill integration for synthesized capabilities.

CCS writes a skill directory only when it has a construction recipe. The skill
is indexed as ``verified`` only when four independent conditions hold:

1. an enforcing sandbox was probed and reported every required control;
2. the recipe's executable-plus-argv command passed static policy validation;
3. the sandboxed test process succeeded; and
4. the independent security audit in :mod:`security` passed.

A zero exit code on its own never verifies anything. When no enforcing sandbox
is available the test is not executed at all and the skill stays ``draft``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .models import CapabilityRecipe, CommandEvidence, TestCommand
from .sandbox import (
    SANDBOX_POLICY_VERSION,
    ResourceLimits,
    SandboxBackend,
    SandboxError,
    SandboxPolicyError,
    default_sandbox,
    validate_test_command,
)
from .security import SecurityAudit, SecurityFinding, audit_verification

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$")


class SkillIntegrationError(ValueError):
    """Raised when a skill cannot be written safely."""


@dataclass
class SkillInstallation:
    name: str
    path: str
    status: str
    skill_hash: str
    evidence: list[CommandEvidence] = field(default_factory=list)
    verified: bool = False
    sandbox_backend: str = ""
    sandbox_enforced: bool = False
    security_audit: dict[str, Any] = field(default_factory=dict)
    verification_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "status": self.status,
            "skill_hash": self.skill_hash,
            "evidence": [item.to_dict() for item in self.evidence],
            "verified": self.verified,
            "sandbox_backend": self.sandbox_backend,
            "sandbox_enforced": self.sandbox_enforced,
            "security_audit": dict(self.security_audit),
            "verification_reason": self.verification_reason,
        }


def _utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _safe_child(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative.strip():
        raise SkillIntegrationError("skill file path must be a non-empty string")
    if "\x00" in relative:
        raise SkillIntegrationError(f"skill file path contains a NUL byte: {relative!r}")
    candidate = Path(relative)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise SkillIntegrationError(f"unsafe skill file path: {relative!r}")
    target = (root / candidate).resolve()
    root_resolved = root.resolve()
    if target != root_resolved and root_resolved not in target.parents:
        raise SkillIntegrationError(f"skill file path escaped skill root: {relative!r}")
    return target


def _atomic_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    parent = path.parent.resolve()
    if path.parent != parent and not parent.is_dir():
        raise SkillIntegrationError(f"skill file parent is not a directory: {path.parent}")
    fd, temporary = tempfile.mkstemp(prefix=".skill-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


class SkillInstaller:
    """Write and verify a B-ACES skill package."""

    def __init__(
        self,
        *,
        skills_root: str | Path,
        index_path: str | Path | None = None,
        command_timeout: int = 120,
        sandbox: SandboxBackend | None = None,
        limits: ResourceLimits | None = None,
    ):
        self.skills_root = Path(skills_root).resolve()
        self.index_path = Path(index_path or self.skills_root / "SKILL-INDEX.md").resolve()
        if int(command_timeout) < 1:
            raise SkillIntegrationError("command_timeout must be positive")
        self.command_timeout = int(command_timeout)
        self.limits = limits or ResourceLimits(wall_timeout_s=self.command_timeout)
        self.sandbox = sandbox or default_sandbox(limits=self.limits)

    def install(
        self,
        *,
        name: str,
        description: str,
        recipe: CapabilityRecipe,
        dependencies: Iterable[str] = (),
        evidence: dict[str, Any] | None = None,
    ) -> SkillInstallation:
        """Create the skill, run its sandboxed test, and index the truthful result."""
        if not _NAME.fullmatch(name):
            raise SkillIntegrationError(f"invalid skill name: {name!r}")
        if not isinstance(recipe, CapabilityRecipe):
            raise SkillIntegrationError("recipe must be a CapabilityRecipe")
        if not isinstance(recipe.test, TestCommand):
            raise SkillIntegrationError(
                "recipe.test must be a TestCommand (executable plus argv), not free-form text"
            )
        try:
            validate_test_command(recipe.test, limits=self.limits)
        except SandboxPolicyError as error:
            raise SkillIntegrationError(f"unsafe skill test: {error}") from error

        root = (self.skills_root / name).resolve()
        if self.skills_root not in root.parents:
            raise SkillIntegrationError("skill path escaped skills root")
        if root.exists():
            raise SkillIntegrationError(f"skill already exists: {name}")

        root.mkdir(parents=True, exist_ok=False)
        evidence_payload = dict(evidence or {})
        evidence_payload["capability"] = name
        evidence_payload["dependencies"] = list(dependencies)
        evidence_payload["installed_at"] = _utc()
        evidence_payload["policy_version"] = SANDBOX_POLICY_VERSION

        for relative, content in recipe.files.items():
            _atomic_text(_safe_child(root, relative), content)
        for relative, content in recipe.test_files.items():
            _atomic_text(_safe_child(root, relative), content)

        try:
            test = self.sandbox.run_test(recipe.test, cwd=root, limits=self.limits)
        except (SandboxError, OSError) as error:
            test = CommandEvidence(
                command=recipe.test.display(),
                passed=False,
                exit_code=-1,
                policy_version=SANDBOX_POLICY_VERSION,
                sandbox={
                    "backend": "unavailable",
                    "enforced": False,
                    "controls": {},
                    "detail": str(error),
                    "policy_version": SANDBOX_POLICY_VERSION,
                },
                blocked_reason=f"sandbox execution failed: {error}",
            )
        capabilities = self.sandbox.probe()
        audit = audit_verification(
            recipe=recipe,
            test=test,
            capabilities=capabilities.to_dict(),
            limits=self.limits,
        )

        verified = test.passed and audit.passed
        status = "verified" if verified else "draft"
        reason = self._verification_reason(test, audit)

        evidence_payload["test"] = test.to_dict()
        evidence_payload["sandbox"] = capabilities.to_dict()
        evidence_payload["security_audit"] = audit.to_dict()
        evidence_payload["verification"] = {"verified": verified, "reason": reason}
        evidence_payload["status"] = status

        skill_doc = self._render_skill(
            name=name,
            description=description,
            recipe=recipe,
            status=status,
            reason=reason,
            dependencies=dependencies,
            evidence=evidence_payload,
        )
        skill_path = root / "SKILL.md"
        _atomic_text(skill_path, skill_doc)
        skill_hash = _sha256(skill_path)

        final_audit = audit.with_finding(
            SecurityFinding(
                check="skill_hash",
                passed=bool(re.fullmatch(r"sha256:[0-9a-f]{64}", skill_hash)),
                detail=skill_hash,
            )
        )
        if not final_audit.passed and verified:  # pragma: no cover - generated hash is valid
            verified = False
            status = "draft"
            reason = self._verification_reason(test, final_audit)
            evidence_payload["verification"] = {"verified": False, "reason": reason}
            evidence_payload["status"] = status
            _atomic_text(
                skill_path,
                self._render_skill(
                    name=name,
                    description=description,
                    recipe=recipe,
                    status=status,
                    reason=reason,
                    dependencies=dependencies,
                    evidence=evidence_payload,
                ),
            )
            skill_hash = _sha256(skill_path)

        _atomic_text(
            root / "metadata.json",
            json.dumps(
                {
                    "name": name,
                    "version": recipe.version,
                    "status": status,
                    "created_date": _utc()[:10],
                    "capability": name,
                    "skill_hash": skill_hash,
                    "test": recipe.test.to_dict(),
                    "policy_version": SANDBOX_POLICY_VERSION,
                    "sandbox_backend": capabilities.backend,
                    "sandbox_enforced": capabilities.enforced,
                    "verified": verified,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
        )
        _atomic_text(
            root / "CHANGELOG.md",
            (
                f"# {name} CHANGELOG\n\n"
                f"## {recipe.version} - {_utc()[:10]}\n"
                f"- Synthesized by Chameleon Capability Synthesis.\n"
                f"- Strategy evidence: {evidence_payload.get('strategy', 'unknown')}.\n"
                f"- Sandbox backend: {capabilities.backend} "
                f"(enforced={capabilities.enforced}).\n"
                f"- Test result: {'PASS' if test.passed else 'FAIL'} "
                f"(exit {test.exit_code}).\n"
                f"- Verification: {status} ({reason}).\n"
            ),
        )
        _atomic_text(
            root / "tests" / "test_01.md",
            (
                f"# Test 01 - {name}\n\n"
                f"Executable: `{recipe.test.executable}`\n\n"
                f"Arguments: `{list(recipe.test.args)}`\n\n"
                f"Result: {'PASS' if test.passed else 'FAIL'}\n\n"
                f"Exit code: {test.exit_code}\n\n"
                f"Sandbox: `{capabilities.backend}` "
                f"(enforced={capabilities.enforced})\n\n"
                f"Evidence file: `EVIDENCE.json`\n"
            ),
        )
        _atomic_text(
            root / "EVIDENCE.json",
            json.dumps(evidence_payload, indent=2, sort_keys=True) + "\n",
        )

        self._update_index(
            name=name,
            version=recipe.version,
            status=status,
            test=test,
            skill_hash=skill_hash,
        )

        return SkillInstallation(
            name=name,
            path=str(root),
            status=status,
            skill_hash=skill_hash,
            evidence=[test],
            verified=verified,
            sandbox_backend=capabilities.backend,
            sandbox_enforced=capabilities.enforced,
            security_audit=final_audit.to_dict(),
            verification_reason=reason,
        )

    @staticmethod
    def _verification_reason(test: CommandEvidence, audit: SecurityAudit) -> str:
        if test.blocked_reason:
            return f"sandbox unavailable: {test.blocked_reason}"
        if test.timed_out:
            return "test timed out inside the sandbox"
        if test.output_truncated:
            return "test exceeded the bounded output limit"
        if not test.passed:
            return f"test failed with exit {test.exit_code}"
        if not audit.passed:
            failures = ", ".join(item.check for item in audit.failures)
            return f"security audit failed: {failures}"
        return "sandbox enforced, policy validated, test passed, audit passed"

    @staticmethod
    def _render_skill(
        *,
        name: str,
        description: str,
        recipe: CapabilityRecipe,
        status: str,
        reason: str,
        dependencies: Iterable[str],
        evidence: dict[str, Any],
    ) -> str:
        procedure = recipe.procedure or (
            "1. Inspect the declared inputs.",
            "2. Run the implementation through the documented entry point.",
            "3. Execute the referenced test inside an enforcing sandbox "
            "before claiming the capability works.",
        )
        dependency_lines = (
            "\n".join(f"- `{item}`" for item in dependencies) or "- none"
        )
        file_lines = "\n".join(
            f"- `{relative}`" for relative in sorted(recipe.files)
        ) or "- none"
        test_lines = "\n".join(
            f"- `{relative}`" for relative in sorted(recipe.test_files)
        ) or "- none"
        evidence_json = json.dumps(evidence, indent=2, sort_keys=True)
        argv_display = json.dumps([recipe.test.executable, *recipe.test.args])
        return (
            f"# SKILL: {name}\n\n"
            f"**Name:** {name}\n"
            f"**Version:** {recipe.version}\n"
            f"**Status:** {status}\n"
            f"**Verification:** {reason}\n\n"
            "## Description\n\n"
            f"{description.strip() or 'Synthesized capability.'}\n\n"
            "## Activation\n\n"
            "- When the named capability is required and no verified implementation is present.\n\n"
            "## Required inputs\n\n"
            f"{dependency_lines}\n\n"
            "## Execution procedure\n\n"
            + "\n".join(procedure)
            + "\n\n"
            "## Implementation files\n\n"
            f"{file_lines}\n\n"
            "## Test files\n\n"
            f"{test_lines}\n\n"
            "## Test executable and arguments\n\n"
            f"Executable: `{recipe.test.executable}` (allowlisted, resolved to a recorded hash)\n\n"
            "Arguments (passed verbatim to execve, never to a shell):\n\n"
            "```json\n"
            f"{argv_display}\n"
            "```\n\n"
            "## Decision rules\n\n"
            "- `Status: verified` requires an enforcing sandbox, a "
            "policy-validated executable-plus-argv test, a zero exit code, "
            "and a passing independent security audit.\n"
            "- A failed, timed out, truncated, blocked, or unsandboxed test "
            "keeps the skill in `draft`.\n"
            "- File existence, exit code zero, and model agreement are not verification.\n\n"
            "## Evidence\n\n"
            "```json\n"
            f"{evidence_json}\n"
            "```\n"
        )

    def _update_index(
        self,
        *,
        name: str,
        version: str,
        status: str,
        test: CommandEvidence,
        skill_hash: str,
    ) -> None:
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        header = (
            "# SKILL-INDEX\n\n"
            "Single source of truth for B-ACES skills.\n"
            "Law: NO FILE = NO SKILL. NO TEST = NO CLAIM. NO HASH = NO TRUTH.\n\n"
            "| skill name | version | status | test result | hash |\n"
            "|---|---|---|---|---|\n"
        )
        existing = (
            self.index_path.read_text(encoding="utf-8")
            if self.index_path.is_file()
            else header
        )
        result = f"{'PASS' if test.passed else 'FAIL'} (exit {test.exit_code})"
        row = f"| {name} | {version} | {status} | {result} | {skill_hash} |"

        lines = existing.splitlines()
        replaced = False
        output: list[str] = []
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("|"):
                cells = [cell.strip() for cell in stripped.strip("|").split("|")]
                if cells and cells[0] == name:
                    output.append(row)
                    replaced = True
                    continue
            output.append(line)

        if not replaced:
            if not any(line.strip().startswith("| skill name |") for line in output):
                output.extend(header.splitlines())
            while output and not output[-1].strip():
                output.pop()
            output.append(row)

        _atomic_text(self.index_path, "\n".join(output) + "\n")
