"""B-ACES skill integration for synthesized capabilities.

CCS writes a skill directory only when it has a construction recipe. The skill
is indexed as ``verified`` only when its declared test command actually exits
zero. A failed test leaves a ``draft`` skill and the failure evidence.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from barrot_agent.orchestration.self_bundle import redact_secrets

from .models import CapabilityRecipe, CommandEvidence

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

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "status": self.status,
            "skill_hash": self.skill_hash,
            "evidence": [item.to_dict() for item in self.evidence],
            "verified": self.verified,
        }


def _utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _safe_child(root: Path, relative: str) -> Path:
    candidate = Path(relative)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise SkillIntegrationError(f"unsafe skill file path: {relative!r}")
    target = (root / candidate).resolve()
    if root.resolve() not in target.parents:
        raise SkillIntegrationError(f"skill file path escaped skill root: {relative!r}")
    return target


def _atomic_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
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
    ):
        self.skills_root = Path(skills_root).resolve()
        self.index_path = Path(index_path or self.skills_root / "SKILL-INDEX.md").resolve()
        self.command_timeout = int(command_timeout)
        if self.command_timeout < 1:
            raise SkillIntegrationError("command_timeout must be positive")

    def install(
        self,
        *,
        name: str,
        description: str,
        recipe: CapabilityRecipe,
        dependencies: Iterable[str] = (),
        evidence: dict[str, Any] | None = None,
    ) -> SkillInstallation:
        """Create the skill, execute its test, and index the truthful result."""
        if not _NAME.fullmatch(name):
            raise SkillIntegrationError(f"invalid skill name: {name!r}")
        if not isinstance(recipe, CapabilityRecipe):
            raise SkillIntegrationError("recipe must be a CapabilityRecipe")
        if not recipe.test_command.strip():
            raise SkillIntegrationError("a test command is required before a skill can be written")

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

        for relative, content in recipe.files.items():
            target = _safe_child(root, relative)
            _atomic_text(target, content)
        for relative, content in recipe.test_files.items():
            target = _safe_child(root, relative)
            _atomic_text(target, content)

        test_started = time.monotonic()
        try:
            completed = subprocess.run(
                recipe.test_command,
                shell=True,
                cwd=root,
                capture_output=True,
                text=True,
                timeout=self.command_timeout,
            )
            duration_ms = int((time.monotonic() - test_started) * 1000)
            output = (completed.stdout or "") + (completed.stderr or "")
            safe_output, _ = redact_secrets(output[-4000:])
            test = CommandEvidence(
                command=recipe.test_command,
                passed=completed.returncode == 0,
                exit_code=completed.returncode,
                output=str(safe_output),
                duration_ms=duration_ms,
            )
        except subprocess.TimeoutExpired as exc:
            duration_ms = int((time.monotonic() - test_started) * 1000)
            test = CommandEvidence(
                command=recipe.test_command,
                passed=False,
                exit_code=-1,
                output=f"timed out after {self.command_timeout}s: {exc}",
                duration_ms=duration_ms,
            )
        except OSError as exc:
            duration_ms = int((time.monotonic() - test_started) * 1000)
            test = CommandEvidence(
                command=recipe.test_command,
                passed=False,
                exit_code=-1,
                output=f"{type(exc).__name__}: {exc}",
                duration_ms=duration_ms,
            )

        status = "verified" if test.passed else "draft"
        evidence_payload["test"] = test.to_dict()
        evidence_payload["status"] = status

        skill_doc = self._render_skill(
            name=name,
            description=description,
            recipe=recipe,
            status=status,
            dependencies=dependencies,
            evidence=evidence_payload,
        )
        skill_path = root / "SKILL.md"
        _atomic_text(skill_path, skill_doc)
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
                    "test_command": recipe.test_command,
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
                f"- Test result: {'PASS' if test.passed else 'FAIL'} "
                f"(exit {test.exit_code}).\n"
            ),
        )
        _atomic_text(
            root / "tests" / "test_01.md",
            (
                f"# Test 01 - {name}\n\n"
                f"Command: `{recipe.test_command}`\n\n"
                f"Result: {'PASS' if test.passed else 'FAIL'}\n\n"
                f"Exit code: {test.exit_code}\n\n"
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
            verified=test.passed,
        )

    @staticmethod
    def _render_skill(
        *,
        name: str,
        description: str,
        recipe: CapabilityRecipe,
        status: str,
        dependencies: Iterable[str],
        evidence: dict[str, Any],
    ) -> str:
        procedure = recipe.procedure or (
            "1. Inspect the declared inputs.",
            "2. Run the implementation through the documented entry point.",
            "3. Execute the referenced test before claiming the capability works.",
        )
        dependency_lines = "\n".join(f"- `{item}`" for item in dependencies) or "- none"
        file_lines = "\n".join(
            f"- `{relative}`" for relative in sorted(recipe.files)
        ) or "- none"
        test_lines = "\n".join(
            f"- `{relative}`" for relative in sorted(recipe.test_files)
        ) or "- none"
        evidence_json = json.dumps(evidence, indent=2, sort_keys=True)
        return (
            f"# SKILL: {name}\n\n"
            f"**Name:** {name}\n"
            f"**Version:** {recipe.version}\n"
            f"**Status:** {status}\n\n"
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
            "## Test command\n\n"
            f"`{recipe.test_command}`\n\n"
            "## Decision rules\n\n"
            "- `Status: verified` requires a zero exit code from the test command.\n"
            "- A failed, timed out, or missing test keeps the skill in `draft`.\n"
            "- File existence and model agreement are not verification.\n\n"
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
