"""Autonomous self-bundling, self-drop, and checkpoint recovery.

This module deliberately reuses the existing delivery path:

* ``BundleDelivery`` / ``deliver_bundle`` (the ``TERMUX_DROP`` action),
* ``verify_bundle_delivery`` for the delivered hash,
* ``Checkpoint`` / ``DurableStateStore`` for recovery.

A bundle is a JSON document. It packages mission state, progress, artifact
hashes (and bounded text snapshots), dependencies, test evidence, unresolved
issues, next actions, and a restorable checkpoint. Content that looks like a
credential is withheld or redacted before serialisation.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from barrot_agent.orchestration.action_executor import ActionResult, BarrotActionExecutor
from barrot_agent.orchestration.actions import Action
from barrot_agent.orchestration.bundle_delivery import BundleDelivery, deliver_bundle
from barrot_agent.orchestration.bundle_evidence import (
    content_sha256,
    file_sha256,
    verify_bundle_delivery,
)
from barrot_agent.orchestration.learning_filter import LearningRecord
from barrot_agent.orchestration.shared_runtime import (
    Checkpoint,
    DurableStateStore,
    Fingerprint,
    TaskState,
)
from barrot_agent.orchestration.verified_learning_store import (
    VERIFIED_LEARNING_REASON,
    VerifiedLearningStore,
)
from barrot_agent.termux import TermuxBridge


BUNDLE_SCHEMA_VERSION = "1.0"
DEFAULT_MAX_EMBED_BYTES = 64 * 1024
DEFAULT_MAX_TOTAL_EMBED_BYTES = 1024 * 1024
DEFAULT_MAX_BUNDLE_BYTES = 4 * 1024 * 1024

_SENSITIVE_KEY = re.compile(
    r"(?i)(^|[._-])("
    r"api[_-]?key|token|secret|password|passwd|private[_-]?key|access[_-]?key|"
    r"authorization|cookie|credential|session[_-]?id"
    r")([._-]|$)"
)
_SENSITIVE_LINE = re.compile(
    r"(?i)^(\s*[A-Za-z0-9_.-]*("
    r"api[_-]?key|token|secret|password|passwd|private[_-]?key|access[_-]?key|"
    r"authorization|cookie|credential|session[_-]?id"
    r")[A-Za-z0-9_.-]*\s*[:=]\s*)(.+)$"
)
_JSON_SECRET_PAIR = re.compile(
    r'(?i)("(?:[^"\\]|\\.)*?(?:'
    r'api[_-]?key|token|secret|password|passwd|private[_-]?key|access[_-]?key|'
    r'authorization|cookie|credential|session[_-]?id'
    r')[^"]*"\s*:\s*")([^"]*)(")'
)
_SECRET_VALUE_PATTERNS = (
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "github_token"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "github_pat"),
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "api_key"),
    (re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"), "slack_token"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "aws_access_key"),
    (
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
            re.DOTALL,
        ),
        "private_key",
    ),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}"), "bearer_token"),
)
_SENSITIVE_PATH_PARTS = {
    ".ssh",
    ".gnupg",
    "secrets",
    "credentials",
}
_SENSITIVE_PATH_NAMES = {
    ".netrc",
    "hosts.yml",
    "service.json",
    "id_rsa",
    "id_ed25519",
}
_SENSITIVE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".kdbx"}


class SelfBundleError(ValueError):
    """Raised when a bundle cannot be created, delivered, or restored safely."""


def _utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _redact_text(text: str) -> tuple[str, int]:
    """Redact known credential shapes and key/value secret lines."""
    redactions = 0
    text, count = _JSON_SECRET_PAIR.subn(r"\1[REDACTED]\3", text)
    redactions += count
    for pattern, label in _SECRET_VALUE_PATTERNS:
        text, count = pattern.subn(f"[REDACTED:{label}]", text)
        redactions += count

    lines = text.splitlines(keepends=True)
    redacted_lines: list[str] = []
    for line in lines:
        body = line.rstrip("\r\n")
        ending = line[len(body) :]
        match = _SENSITIVE_LINE.match(body)
        if match:
            redacted_lines.append(match.group(1) + "[REDACTED]" + ending)
            redactions += 1
        else:
            redacted_lines.append(line)
    return "".join(redacted_lines), redactions


def redact_secrets(value: Any, *, key: str | None = None) -> tuple[Any, int]:
    """Recursively redact sensitive keys and credential-shaped values."""
    if key is not None and _SENSITIVE_KEY.search(key):
        return "[REDACTED]", 1
    if isinstance(value, dict):
        count = 0
        output: dict[str, Any] = {}
        for item_key, item in value.items():
            redacted, item_count = redact_secrets(item, key=str(item_key))
            output[str(item_key)] = redacted
            count += item_count
        return output, count
    if isinstance(value, (list, tuple)):
        count = 0
        output: list[Any] = []
        for item in value:
            redacted, item_count = redact_secrets(item)
            output.append(redacted)
            count += item_count
        return output, count
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value, 0
    return str(value), 0


def is_sensitive_path(path: str | Path) -> bool:
    target = Path(path)
    lower_parts = {part.lower() for part in target.parts}
    if lower_parts & _SENSITIVE_PATH_PARTS:
        return True
    name = target.name.lower()
    if name in _SENSITIVE_PATH_NAMES or name.startswith(".env"):
        return True
    if target.suffix.lower() in _SENSITIVE_SUFFIXES:
        return True
    return bool(
        re.search(
            r"(^|[._-])(secret|token|password|passwd|credential|apikey|api-key)([._-]|$)",
            name,
        )
    )


def checkpoint_fingerprint(checkpoint: Mapping[str, Any]) -> str:
    """Recompute the fingerprint used by :class:`Checkpoint`."""
    return Fingerprint.create(
        str(checkpoint.get("task_id", "")),
        str(checkpoint.get("state", "")),
        str(checkpoint.get("summary", "")),
        _jsonable(checkpoint.get("payload", {})),
    ).value


@dataclass(frozen=True)
class BundleArtifact:
    path: str
    kind: str
    sha256: str
    size: int
    embedded: bool
    content: str = ""
    embedded_sha256: str = ""
    redacted: bool = False
    withheld_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "kind": self.kind,
            "sha256": self.sha256,
            "size": self.size,
            "embedded": self.embedded,
            "content": self.content,
            "embedded_sha256": self.embedded_sha256,
            "redacted": self.redacted,
            "withheld_reason": self.withheld_reason,
        }


@dataclass(frozen=True)
class BundleTestEvidence:
    command: str
    passed: bool
    exit_code: int
    output: str = ""
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "command": self.command,
            "passed": self.passed,
            "exit_code": self.exit_code,
            "output": self.output,
            "duration_ms": self.duration_ms,
        }


@dataclass(frozen=True)
class MissionBundle:
    schema_version: str
    bundle_id: str
    mission_id: str
    created_at: str
    status: str
    progress: dict[str, Any]
    state: dict[str, Any]
    artifacts: tuple[BundleArtifact, ...]
    dependencies: tuple[str, ...]
    tests: tuple[BundleTestEvidence, ...]
    unresolved_issues: tuple[str, ...]
    next_actions: tuple[str, ...]
    checkpoint: dict[str, Any]
    manifest: dict[str, Any]
    bundle_hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "bundle_id": self.bundle_id,
            "mission_id": self.mission_id,
            "created_at": self.created_at,
            "status": self.status,
            "progress": self.progress,
            "state": self.state,
            "artifacts": [item.to_dict() for item in self.artifacts],
            "dependencies": list(self.dependencies),
            "tests": [item.to_dict() for item in self.tests],
            "unresolved_issues": list(self.unresolved_issues),
            "next_actions": list(self.next_actions),
            "checkpoint": self.checkpoint,
            "manifest": self.manifest,
            "bundle_hash": self.bundle_hash,
        }

    def serialized(self) -> str:
        return json.dumps(self.to_dict(), indent=2, sort_keys=True, ensure_ascii=False)


@dataclass(frozen=True)
class IntegrityResult:
    verified: bool
    reason: str = ""
    bundle: dict[str, Any] | None = None
    content_hash: str = ""
    readback_hash: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "verified": self.verified,
            "reason": self.reason,
            "content_hash": self.content_hash,
            "readback_hash": self.readback_hash,
        }


@dataclass(frozen=True)
class DropReceipt:
    bundle_id: str
    path: str
    content_hash: str
    delivered_hash: str
    readback_hash: str
    integrity_verified: bool
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "bundle_id": self.bundle_id,
            "path": self.path,
            "content_hash": self.content_hash,
            "delivered_hash": self.delivered_hash,
            "readback_hash": self.readback_hash,
            "integrity_verified": self.integrity_verified,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class RecoveryResult:
    bundle_id: str
    restored: bool
    continuation_confirmed: bool
    checkpoint_path: str
    resume_checkpoint_path: str
    checkpoint_fingerprint: str
    next_actions: tuple[str, ...]
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "bundle_id": self.bundle_id,
            "restored": self.restored,
            "continuation_confirmed": self.continuation_confirmed,
            "checkpoint_path": self.checkpoint_path,
            "resume_checkpoint_path": self.resume_checkpoint_path,
            "checkpoint_fingerprint": self.checkpoint_fingerprint,
            "next_actions": list(self.next_actions),
            "reason": self.reason,
        }


@dataclass(frozen=True)
class SelfDropResult:
    bundle: MissionBundle
    drop: DropReceipt
    recovery: RecoveryResult | None
    learning_recorded: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "bundle_id": self.bundle.bundle_id,
            "bundle_hash": self.bundle.bundle_hash,
            "drop": self.drop.to_dict(),
            "recovery": self.recovery.to_dict() if self.recovery else None,
            "learning_recorded": self.learning_recorded,
        }


class SelfBundler:
    """Package, deliver, read back, and restore Barrot mission state."""

    def __init__(
        self,
        *,
        workspace: str | Path = ".",
        executor: BarrotActionExecutor | None = None,
        bridge: TermuxBridge | None = None,
        learning_store: VerifiedLearningStore | None = None,
        max_embed_bytes: int = DEFAULT_MAX_EMBED_BYTES,
        max_total_embed_bytes: int = DEFAULT_MAX_TOTAL_EMBED_BYTES,
        max_bundle_bytes: int = DEFAULT_MAX_BUNDLE_BYTES,
    ):
        self.workspace = Path(workspace).resolve()
        self.executor = executor or BarrotActionExecutor(workspace=self.workspace)
        self.bridge = bridge or self.executor.termux
        self.learning_store = learning_store or VerifiedLearningStore(
            self.workspace / "data" / "evolution" / "verified_lessons.jsonl"
        )
        self.max_embed_bytes = int(max_embed_bytes)
        self.max_total_embed_bytes = int(max_total_embed_bytes)
        self.max_bundle_bytes = int(max_bundle_bytes)
        if min(self.max_embed_bytes, self.max_total_embed_bytes, self.max_bundle_bytes) < 1:
            raise SelfBundleError("bundle size limits must be positive")
        self._embedded_bytes = 0

    # ------------------------------------------------------------------ packaging

    def collect_artifact(self, path: str | Path, *, kind: str = "file") -> BundleArtifact:
        target = Path(path).expanduser()
        if not target.is_absolute():
            target = self.workspace / target
        target = target.resolve()
        if target != self.workspace and self.workspace not in target.parents:
            raise SelfBundleError(f"artifact escapes workspace: {target}")
        if not target.is_file():
            raise SelfBundleError(f"artifact is not a file: {target}")

        relative = target.relative_to(self.workspace).as_posix()
        size = target.stat().st_size
        digest = file_sha256(target)

        if is_sensitive_path(target):
            return BundleArtifact(
                path=relative,
                kind=kind,
                sha256="",
                size=0,
                embedded=False,
                withheld_reason="sensitive path withheld; no content or hash recorded",
            )

        remaining = self.max_total_embed_bytes - self._embedded_bytes
        if size > self.max_embed_bytes or size > remaining:
            return BundleArtifact(
                path=relative,
                kind=kind,
                sha256=digest,
                size=size,
                embedded=False,
                withheld_reason=(
                    "binary or exceeds embed budget; hash recorded only"
                ),
            )

        data = target.read_bytes()
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return BundleArtifact(
                path=relative,
                kind=kind,
                sha256=digest,
                size=size,
                embedded=False,
                withheld_reason="binary content; hash recorded only",
            )

        redacted, count = _redact_text(text)
        self._embedded_bytes += len(redacted.encode("utf-8"))
        return BundleArtifact(
            path=relative,
            kind=kind,
            sha256=digest,
            size=size,
            embedded=True,
            content=redacted,
            embedded_sha256=content_sha256(redacted),
            redacted=count > 0,
            withheld_reason="" if count == 0 else "credential-shaped text redacted",
        )

    def _make_checkpoint(
        self,
        *,
        mission_id: str,
        state: Mapping[str, Any],
        progress: Mapping[str, Any],
        status: str,
        next_actions: Iterable[str],
    ) -> dict[str, Any]:
        payload = {
            "progress": _jsonable(progress),
            "state": _jsonable(state),
            "next_actions": [str(item) for item in next_actions],
        }
        checkpoint = {
            "checkpoint_id": f"bundle:{mission_id}",
            "task_id": mission_id,
            "state": status,
            "summary": f"Self-bundle checkpoint for {mission_id}",
            "payload": payload,
            "timestamp": time.time(),
        }
        checkpoint["fingerprint"] = checkpoint_fingerprint(checkpoint)
        return checkpoint

    def _normalize_checkpoint(
        self,
        checkpoint: Mapping[str, Any] | None,
        *,
        mission_id: str,
        state: Mapping[str, Any],
        progress: Mapping[str, Any],
        status: str,
        next_actions: Iterable[str],
    ) -> dict[str, Any]:
        if checkpoint is None:
            return self._make_checkpoint(
                mission_id=mission_id,
                state=state,
                progress=progress,
                status=status,
                next_actions=next_actions,
            )
        if not isinstance(checkpoint, Mapping):
            raise SelfBundleError("checkpoint must be a mapping")
        required = {"checkpoint_id", "task_id", "state", "summary", "payload"}
        missing = sorted(required - set(checkpoint))
        if missing:
            raise SelfBundleError(f"checkpoint is missing fields: {', '.join(missing)}")
        payload = _jsonable(checkpoint.get("payload", {}))
        if not isinstance(payload, dict):
            raise SelfBundleError("checkpoint payload must be a mapping")
        normalized = {
            "checkpoint_id": str(checkpoint["checkpoint_id"]),
            "task_id": str(checkpoint["task_id"]),
            "state": str(checkpoint["state"]),
            "summary": str(checkpoint["summary"]),
            "payload": payload,
            "timestamp": float(checkpoint.get("timestamp", time.time())),
        }
        expected = checkpoint_fingerprint(normalized)
        supplied = checkpoint.get("fingerprint")
        if supplied is not None and str(supplied) != expected:
            raise SelfBundleError("checkpoint fingerprint does not match its content")
        normalized["fingerprint"] = expected
        return normalized

    def create_bundle(
        self,
        *,
        mission_id: str,
        state: Mapping[str, Any] | None = None,
        progress: Mapping[str, Any] | None = None,
        artifacts: Iterable[str | Path | BundleArtifact] = (),
        dependencies: Iterable[str] = (),
        tests: Iterable[BundleTestEvidence | Mapping[str, Any]] = (),
        unresolved_issues: Iterable[str] = (),
        next_actions: Iterable[str] = (),
        status: str = "IN_PROGRESS",
        checkpoint: Mapping[str, Any] | None = None,
        bundle_id: str | None = None,
    ) -> MissionBundle:
        """Build a self-contained bundle without delivering it."""
        if not isinstance(mission_id, str) or not mission_id.strip():
            raise SelfBundleError("mission_id must be non-empty")
        if not isinstance(status, str) or not status.strip():
            raise SelfBundleError("status must be non-empty")

        self._embedded_bytes = 0
        safe_state, state_redactions = redact_secrets(dict(state or {}))
        safe_progress, progress_redactions = redact_secrets(dict(progress or {}))
        safe_issues, issue_redactions = redact_secrets(list(unresolved_issues))
        safe_actions, action_redactions = redact_secrets(list(next_actions))
        created_at = _utc()

        normalized_checkpoint = self._normalize_checkpoint(
            checkpoint,
            mission_id=mission_id,
            state=safe_state,
            progress=safe_progress,
            status=status,
            next_actions=safe_actions,
        )

        collected: list[BundleArtifact] = []
        for item in artifacts:
            if isinstance(item, BundleArtifact):
                collected.append(item)
            else:
                collected.append(self.collect_artifact(item))

        normalized_tests: list[BundleTestEvidence] = []
        for item in tests:
            if isinstance(item, BundleTestEvidence):
                normalized_tests.append(item)
            elif isinstance(item, Mapping):
                normalized_tests.append(
                    BundleTestEvidence(
                        command=str(item.get("command", "")),
                        passed=bool(item.get("passed", False)),
                        exit_code=int(item.get("exit_code", -1)),
                        output=str(item.get("output", ""))[-4000:],
                        duration_ms=int(item.get("duration_ms", 0)),
                    )
                )
            else:
                raise SelfBundleError("tests must be BundleTestEvidence or mappings")

        safe_dependencies, dependency_redactions = redact_secrets(
            [str(item) for item in dependencies]
        )
        embedded = [item for item in collected if item.embedded]
        manifest = {
            "created_at": created_at,
            "artifact_count": len(collected),
            "embedded_artifact_count": len(embedded),
            "embedded_bytes": sum(len(item.content.encode("utf-8")) for item in embedded),
            "dependency_count": len(safe_dependencies),
            "test_count": len(normalized_tests),
            "passed_test_count": sum(1 for item in normalized_tests if item.passed),
            "unresolved_count": len(safe_issues),
            "next_action_count": len(safe_actions),
            "redactions": (
                state_redactions
                + progress_redactions
                + issue_redactions
                + action_redactions
                + dependency_redactions
                + sum(1 for item in collected if item.redacted)
            ),
        }

        if bundle_id is None:
            seed = content_sha256(
                json.dumps(
                    {
                        "mission_id": mission_id,
                        "created_at": created_at,
                        "state": safe_state,
                        "progress": safe_progress,
                    },
                    sort_keys=True,
                    default=str,
                )
            )
            bundle_id = f"{mission_id}-{seed.removeprefix('sha256:')[:12]}"

        body = {
            "schema_version": BUNDLE_SCHEMA_VERSION,
            "bundle_id": str(bundle_id),
            "mission_id": mission_id,
            "created_at": created_at,
            "status": status,
            "progress": safe_progress,
            "state": safe_state,
            "artifacts": [item.to_dict() for item in collected],
            "dependencies": safe_dependencies,
            "tests": [item.to_dict() for item in normalized_tests],
            "unresolved_issues": safe_issues,
            "next_actions": safe_actions,
            "checkpoint": normalized_checkpoint,
            "manifest": manifest,
        }
        bundle_hash = content_sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        )
        body["bundle_hash"] = bundle_hash
        serialized = json.dumps(body, indent=2, sort_keys=True, ensure_ascii=False)
        if len(serialized.encode("utf-8")) > self.max_bundle_bytes:
            raise SelfBundleError(
                f"bundle exceeds {self.max_bundle_bytes} bytes; reduce artifacts or state"
            )
        return MissionBundle(
            schema_version=BUNDLE_SCHEMA_VERSION,
            bundle_id=str(bundle_id),
            mission_id=mission_id,
            created_at=created_at,
            status=status,
            progress=safe_progress,
            state=safe_state,
            artifacts=tuple(collected),
            dependencies=tuple(safe_dependencies),
            tests=tuple(normalized_tests),
            unresolved_issues=tuple(safe_issues),
            next_actions=tuple(safe_actions),
            checkpoint=normalized_checkpoint,
            manifest=manifest,
            bundle_hash=bundle_hash,
        )

    def lifecycle_state(self, lifecycle_store: Any, work_id: str) -> dict[str, Any]:
        """Read mission state from the existing ``BundleLifecycleStore``.

        The store is duck-typed so CCS does not create a second lifecycle
        store. A missing lifecycle is a missing checkpoint, not an empty one.
        """
        payload = lifecycle_store.load(work_id)
        if payload is None:
            raise SelfBundleError(f"lifecycle not found for work_id: {work_id}")
        return {
            "work_id": work_id,
            "lifecycle_status": payload.get("status"),
            "bundle_fingerprint": payload.get("bundle_fingerprint"),
            "execution_status": payload.get("execution_status"),
            "task_states": lifecycle_store.latest_task_states(work_id),
            "execution_evidence": payload.get("execution_evidence", []),
        }

    # ------------------------------------------------------------------ delivery

    def _target_path(self, path: str | Path) -> Path:
        target = Path(path).expanduser()
        if not target.is_absolute():
            target = self.workspace / target
        return target

    def verify_serialized(self, content: str) -> IntegrityResult:
        """Verify the internal hash chain of a serialised bundle."""
        try:
            payload = json.loads(content)
        except json.JSONDecodeError as exc:
            return IntegrityResult(False, f"invalid bundle JSON: {exc}")
        if not isinstance(payload, dict):
            return IntegrityResult(False, "bundle JSON must be an object")
        return self._verify_dict(payload)

    def _verify_dict(self, payload: dict[str, Any]) -> IntegrityResult:
        stored_hash = payload.get("bundle_hash")
        if not isinstance(stored_hash, str) or not stored_hash.startswith("sha256:"):
            return IntegrityResult(False, "bundle_hash is missing or malformed", payload)
        body = dict(payload)
        body.pop("bundle_hash", None)
        expected = content_sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        )
        if stored_hash != expected:
            return IntegrityResult(False, "bundle_hash does not match bundle content", payload)

        checkpoint = payload.get("checkpoint")
        if not isinstance(checkpoint, dict):
            return IntegrityResult(False, "checkpoint is missing", payload)
        if checkpoint.get("fingerprint") != checkpoint_fingerprint(checkpoint):
            return IntegrityResult(False, "checkpoint fingerprint mismatch", payload)

        artifacts = payload.get("artifacts")
        if not isinstance(artifacts, list):
            return IntegrityResult(False, "artifacts must be a list", payload)
        for artifact in artifacts:
            if not isinstance(artifact, dict):
                return IntegrityResult(False, "artifact entry is malformed", payload)
            if artifact.get("embedded") is not True:
                continue
            content = artifact.get("content")
            if not isinstance(content, str):
                return IntegrityResult(False, "embedded artifact content is missing", payload)
            actual = content_sha256(content)
            if actual != artifact.get("embedded_sha256"):
                return IntegrityResult(
                    False,
                    f"embedded artifact hash mismatch: {artifact.get('path')}",
                    payload,
                )
        return IntegrityResult(
            True,
            "bundle hash, checkpoint, and embedded artifacts verified",
            payload,
        )

    def verify_bundle_file(self, path: str | Path) -> IntegrityResult:
        target = self._target_path(path)
        read = self.bridge.read_text(path=str(target))
        if not read.success:
            return IntegrityResult(False, f"read-back failed: {read.reason}")
        result = self.verify_serialized(read.content)
        if not result.verified:
            return result
        return IntegrityResult(
            True,
            result.reason,
            result.bundle,
            content_sha256(read.content),
            content_sha256(read.content),
        )

    def drop_python_artifact(self, *, path: str | Path, content: str) -> ActionResult:
        """Reuse the existing DELIVER_BUNDLE action for a Python artifact.

        JSON mission bundles use TERMUX_DROP because DELIVER_BUNDLE requires
        Python syntax. Python payloads use the validated action path.
        """
        target = self._target_path(path)
        return self.executor.execute(
            Action(
                type="DELIVER_BUNDLE",
                args={"path": str(target), "content": content},
            )
        )

    def write_bundle(self, bundle: MissionBundle, path: str | Path) -> DropReceipt:
        """Deliver through BundleDelivery/TERMUX_DROP and read the file back."""
        if not isinstance(bundle, MissionBundle):
            raise SelfBundleError("bundle must be a MissionBundle")
        target = self._target_path(path)
        content = bundle.serialized()
        result = deliver_bundle(
            self.executor,
            BundleDelivery(path=str(target), content=content),
        )
        if not result.success:
            raise SelfBundleError(f"bundle delivery failed: {result.error}")
        evidence = verify_bundle_delivery(path=str(target), content=content)
        if not evidence.verified:
            raise SelfBundleError(f"bundle delivery verification failed: {evidence.reason}")

        read = self.bridge.read_text(path=str(target))
        if not read.success:
            return DropReceipt(
                bundle_id=bundle.bundle_id,
                path=str(target),
                content_hash=content_sha256(content),
                delivered_hash=evidence.delivered_hash,
                readback_hash="",
                integrity_verified=False,
                reason=f"read-back failed: {read.reason}",
            )
        integrity = self.verify_serialized(read.content)
        return DropReceipt(
            bundle_id=bundle.bundle_id,
            path=str(target),
            content_hash=content_sha256(content),
            delivered_hash=evidence.delivered_hash,
            readback_hash=content_sha256(read.content),
            integrity_verified=integrity.verified,
            reason=integrity.reason,
        )

    # ------------------------------------------------------------------ recovery

    def restore(
        self,
        bundle: MissionBundle | str | Path | Mapping[str, Any],
        *,
        state_store: DurableStateStore | None = None,
    ) -> RecoveryResult:
        """Restore a bundle checkpoint and persist a continuation marker.

        ``continuation_confirmed`` means the mission state was restored and a
        resume checkpoint was written and read back. It does not mean the
        mission itself completed.
        """
        if isinstance(bundle, MissionBundle):
            payload = bundle.to_dict()
            check = self._verify_dict(dict(payload))
            if not check.verified or check.bundle is None:
                return RecoveryResult(
                    bundle_id=bundle.bundle_id,
                    restored=False,
                    continuation_confirmed=False,
                    checkpoint_path="",
                    resume_checkpoint_path="",
                    checkpoint_fingerprint="",
                    next_actions=(),
                    reason=check.reason,
                )
            payload = check.bundle
        elif isinstance(bundle, (str, Path)):
            integrity = self.verify_bundle_file(bundle)
            if not integrity.verified or integrity.bundle is None:
                return RecoveryResult(
                    bundle_id="",
                    restored=False,
                    continuation_confirmed=False,
                    checkpoint_path="",
                    resume_checkpoint_path="",
                    checkpoint_fingerprint="",
                    next_actions=(),
                    reason=integrity.reason,
                )
            payload = integrity.bundle
        elif isinstance(bundle, Mapping):
            check = self._verify_dict(dict(bundle))
            if not check.verified or check.bundle is None:
                return RecoveryResult(
                    bundle_id="",
                    restored=False,
                    continuation_confirmed=False,
                    checkpoint_path="",
                    resume_checkpoint_path="",
                    checkpoint_fingerprint="",
                    next_actions=(),
                    reason=check.reason,
                )
            payload = check.bundle
        else:
            raise SelfBundleError("bundle must be MissionBundle, path, or mapping")

        bundle_id = str(payload.get("bundle_id", ""))
        checkpoint_payload = payload.get("checkpoint")
        if not isinstance(checkpoint_payload, dict):
            raise SelfBundleError("bundle checkpoint is missing")
        if checkpoint_payload.get("fingerprint") != checkpoint_fingerprint(checkpoint_payload):
            return RecoveryResult(
                bundle_id=bundle_id,
                restored=False,
                continuation_confirmed=False,
                checkpoint_path="",
                resume_checkpoint_path="",
                checkpoint_fingerprint="",
                next_actions=(),
                reason="checkpoint fingerprint mismatch",
            )

        store = state_store or DurableStateStore(self.workspace, "barrot_self_bundle")
        checkpoint = Checkpoint(
            checkpoint_id=str(checkpoint_payload["checkpoint_id"]),
            task_id=str(checkpoint_payload["task_id"]),
            state=str(checkpoint_payload["state"]),
            summary=str(checkpoint_payload["summary"]),
            fingerprint=str(checkpoint_payload["fingerprint"]),
            payload=dict(checkpoint_payload.get("payload", {})),
            timestamp=float(checkpoint_payload.get("timestamp", time.time())),
        )
        checkpoint_path = store.write_checkpoint(checkpoint)
        if not checkpoint_path.is_file():
            return RecoveryResult(
                bundle_id=bundle_id,
                restored=False,
                continuation_confirmed=False,
                checkpoint_path=str(checkpoint_path),
                resume_checkpoint_path="",
                checkpoint_fingerprint=checkpoint.fingerprint,
                next_actions=(),
                reason="checkpoint write did not produce a file",
            )
        saved = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if saved.get("fingerprint") != checkpoint.fingerprint:
            return RecoveryResult(
                bundle_id=bundle_id,
                restored=False,
                continuation_confirmed=False,
                checkpoint_path=str(checkpoint_path),
                resume_checkpoint_path="",
                checkpoint_fingerprint=checkpoint.fingerprint,
                next_actions=(),
                reason="checkpoint read-back fingerprint mismatch",
            )

        resume_payload = {
            "restored_from_bundle": bundle_id,
            "source_checkpoint": checkpoint.checkpoint_id,
            "source_fingerprint": checkpoint.fingerprint,
            "bundle_hash": payload.get("bundle_hash"),
            "next_actions": payload.get("next_actions", []),
        }
        resume = Checkpoint(
            checkpoint_id=f"resume:{bundle_id}",
            task_id=checkpoint.task_id,
            state=TaskState.CHECKPOINTED.value,
            summary="Bundle restored; continuation armed",
            fingerprint=Fingerprint.create(
                checkpoint.task_id,
                TaskState.CHECKPOINTED.value,
                "Bundle restored; continuation armed",
                resume_payload,
            ).value,
            payload=resume_payload,
        )
        resume_path = store.write_checkpoint(resume)
        resume_saved = json.loads(resume_path.read_text(encoding="utf-8"))
        confirmed = resume_saved.get("fingerprint") == resume.fingerprint
        return RecoveryResult(
            bundle_id=bundle_id,
            restored=True,
            continuation_confirmed=confirmed,
            checkpoint_path=str(checkpoint_path),
            resume_checkpoint_path=str(resume_path),
            checkpoint_fingerprint=checkpoint.fingerprint,
            next_actions=tuple(str(item) for item in payload.get("next_actions", [])),
            reason=(
                "state restored and resume checkpoint verified"
                if confirmed
                else "state restored but resume checkpoint read-back failed"
            ),
        )

    def _record_learning(
        self,
        bundle: MissionBundle,
        drop: DropReceipt,
        recovery: RecoveryResult | None,
    ) -> bool:
        """Feed only a fully verified self-drop into the verified learning store."""
        if (
            not drop.integrity_verified
            or recovery is None
            or not recovery.restored
            or not recovery.continuation_confirmed
        ):
            return False
        passed = sum(1 for item in bundle.tests if item.passed)
        lesson = (
            f"Self-bundle {bundle.bundle_id} for mission {bundle.mission_id} was "
            f"delivered, read back, and restored. Bundle hash: {bundle.bundle_hash}.\n"
            f"Verified findings:\n"
            f"- READ_FILE: bundle readback hash {drop.readback_hash} matched the "
            f"delivered hash {drop.delivered_hash}.\n"
            f"- RUN_TESTS: {passed}/{len(bundle.tests)} embedded mission tests passed."
        )
        return self.learning_store.append(
            LearningRecord(
                accepted=True,
                lesson=lesson,
                reason=VERIFIED_LEARNING_REASON,
            )
        )

    def self_drop(
        self,
        *,
        target: str | Path,
        state_store: DurableStateStore | None = None,
        **bundle_kwargs: Any,
    ) -> SelfDropResult:
        """Create, deliver, read back, verify, restore, and record one bundle."""
        bundle = self.create_bundle(**bundle_kwargs)
        receipt = self.write_bundle(bundle, target)
        recovery = None
        if receipt.integrity_verified:
            recovery = self.restore(bundle, state_store=state_store)
        learning_recorded = self._record_learning(bundle, receipt, recovery)
        return SelfDropResult(
            bundle=bundle,
            drop=receipt,
            recovery=recovery,
            learning_recorded=learning_recorded,
        )
