"""Repository-grounded capability catalog for CCS.

The catalog is evidence-first. It only reports capabilities that exist on disk
or that import successfully. A missing capability stays missing until the
synthesis engine resolves it.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .models import CapabilityRequirement


class CatalogError(ValueError):
    """Raised when a catalog input is malformed."""


@dataclass(frozen=True)
class CatalogEntry:
    """One discovered or explicitly registered capability."""

    capability_id: str
    kind: str
    location: str
    available: bool
    status: str = "unknown"
    fingerprint: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "kind": self.kind,
            "location": self.location,
            "available": self.available,
            "status": self.status,
            "fingerprint": self.fingerprint,
            "metadata": self.metadata,
        }


@dataclass(frozen=True)
class DependencyProbe:
    dependency_id: str
    kind: str
    satisfied: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "dependency_id": self.dependency_id,
            "kind": self.kind,
            "satisfied": self.satisfied,
            "detail": self.detail,
        }


def _sha256_file(path: Path) -> str:
    try:
        return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


class CapabilityCatalog:
    """Discover installed skills, scripts, modules, and explicit specs."""

    def __init__(
        self,
        *,
        workspace: str | Path = ".",
        skills_root: str | Path | None = None,
        audit_path: str | Path | None = None,
    ):
        self.workspace = Path(workspace).resolve()
        self.skills_root = Path(skills_root or self.workspace / "barrot_agent" / "skills").resolve()
        self.audit_path = Path(audit_path or self.workspace / "barrot_capability_audit.json")
        self._specs: dict[str, CapabilityRequirement] = {}
        self._entries: dict[str, CatalogEntry] = {}
        self.refresh()

    def register(self, spec: CapabilityRequirement) -> None:
        """Register an explicit requirement/recipe for recursive resolution."""
        if not isinstance(spec, CapabilityRequirement):
            raise CatalogError("spec must be a CapabilityRequirement")
        if not spec.capability_id.strip():
            raise CatalogError("capability_id must be non-empty")
        self._specs[spec.capability_id] = spec

    def register_many(self, specs: Iterable[CapabilityRequirement]) -> None:
        for spec in specs:
            self.register(spec)

    def spec(self, capability_id: str) -> CapabilityRequirement | None:
        return self._specs.get(capability_id)

    def refresh(self) -> None:
        """Rebuild discovered entries from the filesystem and audit evidence."""
        self._entries = {}
        self._discover_skills()
        self._discover_scripts()

    def _discover_skills(self) -> None:
        if not self.skills_root.is_dir():
            return
        for metadata_path in sorted(self.skills_root.glob("*/metadata.json")):
            skill_dir = metadata_path.parent
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                metadata = {}
            if not isinstance(metadata, dict):
                metadata = {}
            name = str(metadata.get("name") or skill_dir.name)
            status = str(metadata.get("status") or "unknown")
            skill_md = skill_dir / "SKILL.md"
            fingerprint = _sha256_file(skill_md) if skill_md.is_file() else ""
            self._entries[f"skill:{name}"] = CatalogEntry(
                capability_id=f"skill:{name}",
                kind="skill",
                location=str(skill_dir),
                available=skill_md.is_file(),
                status=status,
                fingerprint=fingerprint,
                metadata={"metadata": metadata, "name": name},
            )

    def _discover_scripts(self) -> None:
        if not self.audit_path.is_file():
            return
        try:
            payload = json.loads(self.audit_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(payload, dict):
            return
        evidence = payload.get("evidence")
        if not isinstance(evidence, dict):
            return
        for name, record in evidence.items():
            if not isinstance(name, str) or not isinstance(record, dict):
                continue
            path = record.get("path")
            if not isinstance(path, str):
                continue
            target = Path(path)
            if not target.is_absolute():
                target = self.workspace / target
            self._entries[f"script:{name}"] = CatalogEntry(
                capability_id=f"script:{name}",
                kind="script",
                location=str(target),
                available=target.is_file(),
                status="available" if target.is_file() else "missing",
                fingerprint=str(record.get("fingerprint") or ""),
                metadata={"name": name, "has_workflow": record.get("has_workflow")},
            )

    def lookup(self, capability_id: str) -> CatalogEntry | None:
        """Look up an exact id, skill name, script name, or importable module."""
        if not isinstance(capability_id, str) or not capability_id.strip():
            return None
        value = capability_id.strip()
        for key in (value, f"skill:{value}", f"script:{value}"):
            entry = self._entries.get(key)
            if entry is not None and entry.available:
                return entry

        spec = self._specs.get(value)
        if spec is not None:
            if spec.skill:
                entry = self._entries.get(f"skill:{spec.skill}")
                return entry if entry is not None and entry.available else None
            if spec.module:
                module_name = spec.module.split(":", 1)[0]
                probe = self.probe_dependency(f"python:{module_name}")
                if not probe.satisfied:
                    return None
                return CatalogEntry(
                    capability_id=value,
                    kind="module",
                    location=spec.module,
                    available=True,
                    status="importable",
                    fingerprint="",
                    metadata={"module": spec.module},
                )
            return None

        entry = self._entries.get(value)
        return entry if entry is not None and entry.available else None

    def entries(self) -> list[CatalogEntry]:
        return sorted(self._entries.values(), key=lambda item: item.capability_id)

    @staticmethod
    def classify_dependency(dependency_id: str) -> tuple[str, str]:
        value = dependency_id.strip()
        if ":" not in value:
            return "capability", value
        prefix, remainder = value.split(":", 1)
        if prefix not in {"capability", "python", "path", "package"}:
            return "capability", value
        return prefix, remainder

    def probe_dependency(self, dependency_id: str) -> DependencyProbe:
        """Check one dependency without installing or importing it."""
        kind, value = self.classify_dependency(dependency_id)
        if not value:
            return DependencyProbe(dependency_id, kind, False, "empty dependency")

        if kind == "capability":
            entry = self.lookup(value)
            return DependencyProbe(
                dependency_id,
                kind,
                entry is not None,
                entry.location if entry else "capability not found",
            )

        if kind in {"python", "package"}:
            module_name = value.split(":", 1)[0]
            try:
                spec = importlib.util.find_spec(module_name)
            except (ImportError, ModuleNotFoundError, ValueError):
                spec = None
            if spec is not None:
                return DependencyProbe(dependency_id, kind, True, "importable")
            local = self._local_module(module_name)
            if local is not None:
                return DependencyProbe(dependency_id, kind, True, str(local))
            return DependencyProbe(dependency_id, kind, False, "module is not installed")

        target = Path(value)
        if not target.is_absolute():
            target = self.workspace / target
        return DependencyProbe(
            dependency_id,
            kind,
            target.exists(),
            str(target),
        )

    def _local_module(self, module_name: str) -> Path | None:
        relative = Path(*module_name.split("."))
        for candidate in (
            self.workspace / relative.with_suffix(".py"),
            self.workspace / relative / "__init__.py",
        ):
            if candidate.is_file():
                return candidate
        return None
