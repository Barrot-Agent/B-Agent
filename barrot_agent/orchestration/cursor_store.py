"""Explicit, validated persistence for the five-mission round-robin cursor.

The cursor is stored by the existing :class:`AutonomousTaskStore` under the
same ``mission_portfolio`` task id that the scheduler already uses. This module
adds schema validation, integrity metadata, migration and recovery around that
single ledger. It does not introduce a second scheduler or a second state file.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .autonomous_state import AutonomousTaskStore

CURSOR_SCHEMA = "barrot.mission-cursor.v1"
CONFIG_SCHEMA = "barrot.cursor-store.v1"
DEFAULT_TASK_ID = "mission_portfolio"
DEFAULT_PATH = ".barrot/autonomous_tasks/mission_portfolio.json"
DEFAULT_MAX_SAVE_RETRIES = 16
_TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_HEX = set("0123456789abcdef")


class CursorStoreError(ValueError):
    """Base error for mission-portfolio cursor persistence failures."""


class CursorCorruptionError(CursorStoreError):
    """Stored bytes cannot be decoded as a cursor checkpoint."""


class CursorStateError(CursorStoreError):
    """Cursor content is readable but violates a semantic invariant."""


class CursorIntegrityError(CursorStateError):
    """Only the cursor integrity metadata is inconsistent with its content."""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _is_sha256(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in _HEX for character in value.lower())
    )


class MissionPortfolioCursorStore:
    """Validate, migrate and persist the mission-portfolio round-robin cursor.

    Configuration is declared in ``data/missions/primary_mission.json`` under
    ``mission_portfolio.cursor_store``. The declared path is checked against
    the path that :class:`AutonomousTaskStore` actually uses, so the manifest
    cannot silently point at a second ledger.
    """

    def __init__(
        self,
        workspace: str | Path,
        *,
        mission_ids: list[str],
        config: dict[str, Any] | None = None,
        store: AutonomousTaskStore | None = None,
    ) -> None:
        if (
            not isinstance(mission_ids, list)
            or not mission_ids
            or not all(isinstance(item, str) and item for item in mission_ids)
            or len(set(mission_ids)) != len(mission_ids)
        ):
            raise ValueError("cursor store requires a non-empty unique mission id list")
        self.workspace = Path(workspace).resolve()
        self.mission_ids = list(mission_ids)
        self.config = self._normalize_config(config)
        self.task_id = str(self.config["task_id"])
        self.max_save_retries = int(self.config["max_save_retries"])
        self.store = store or AutonomousTaskStore(self.workspace)
        self.last_report: dict[str, Any] = {"status": "unloaded"}

        expected = self.store.path_for(self.task_id).relative_to(self.workspace).as_posix()
        declared = str(self.config["path"])
        if Path(declared).is_absolute() or ".." in Path(declared).parts:
            raise ValueError("cursor store path must be workspace-relative")
        if Path(declared).as_posix() != expected:
            raise ValueError(
                "cursor store path must match the AutonomousTaskStore location "
                f"({expected})"
            )

    @classmethod
    def default_config(cls) -> dict[str, Any]:
        return {
            "schema_version": CONFIG_SCHEMA,
            "component": "barrot_agent.orchestration.cursor_store.MissionPortfolioCursorStore",
            "backend": "AutonomousTaskStore",
            "task_id": DEFAULT_TASK_ID,
            "path": DEFAULT_PATH,
            "owner": "LearningCurriculum",
            "validation": "fail_closed_on_load_and_save",
            "recovery": "quarantine_and_rebuild",
            "migration": "autonomous_task_store_v1",
            "max_save_retries": DEFAULT_MAX_SAVE_RETRIES,
        }

    def _normalize_config(self, config: dict[str, Any] | None) -> dict[str, Any]:
        merged = self.default_config()
        if config is not None:
            if not isinstance(config, dict):
                raise ValueError("cursor store configuration must be an object")
            merged.update(config)
        if merged.get("schema_version") != CONFIG_SCHEMA:
            raise ValueError("unsupported cursor store configuration schema")
        if merged.get("backend") != "AutonomousTaskStore":
            raise ValueError("cursor store backend must be AutonomousTaskStore")
        task_id = merged.get("task_id")
        if not isinstance(task_id, str) or not _TASK_ID.fullmatch(task_id):
            raise ValueError("cursor store task id must be 1-80 safe filename characters")
        if not isinstance(merged.get("owner"), str) or not merged["owner"].strip():
            raise ValueError("cursor store owner is required")
        if not isinstance(merged.get("path"), str) or not merged["path"].strip():
            raise ValueError("cursor store path is required")
        retries = merged.get("max_save_retries")
        if type(retries) is not int or not 1 <= retries <= 100:
            raise ValueError("cursor store max_save_retries must be between 1 and 100")
        return merged

    @property
    def path(self) -> Path:
        return self.store.path_for(self.task_id)

    @property
    def recovery_task_id(self) -> str:
        return f"{self.task_id}.recovery"

    @property
    def recovery_path(self) -> Path:
        return self.store.path_for(self.recovery_task_id)

    def empty_state(self) -> dict[str, Any]:
        state: dict[str, Any] = {
            "cursor_schema": CURSOR_SCHEMA,
            "history": [],
            "history_archived_count": 0,
            "history_archive_digest": "",
            "selection_count": 0,
            "last_selected_mission_id": None,
            "cursor_position": 0,
        }
        state["integrity"] = self._integrity(state)
        return state

    def _position_for(self, mission_id: str | None) -> int:
        if mission_id is None:
            return 0
        try:
            return (self.mission_ids.index(mission_id) + 1) % len(self.mission_ids)
        except ValueError:
            return 0

    def _integrity(self, state: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "schema": CURSOR_SCHEMA,
            "history": [
                {
                    "mission_id": item["mission_id"],
                    "selection": item["selection"],
                }
                for item in state["history"]
            ],
            "history_archived_count": state["history_archived_count"],
            "history_archive_digest": state["history_archive_digest"],
            "selection_count": state["selection_count"],
            "last_selected_mission_id": state["last_selected_mission_id"],
            "cursor_position": state["cursor_position"],
        }
        return {
            "algorithm": "sha256",
            "history_digest": hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest(),
            "selection_count": state["selection_count"],
            "last_selected_mission_id": state["last_selected_mission_id"],
            "cursor_position": state["cursor_position"],
        }

    def _compact(self, payload: dict[str, Any]) -> None:
        """Apply the same archive policy as AutonomousTaskStore before validation."""
        history = payload.get("history")
        if not isinstance(history, list) or len(history) <= AutonomousTaskStore.MAX_HISTORY_ITEMS:
            return
        archived = history[: -AutonomousTaskStore.MAX_HISTORY_ITEMS]
        archived_count = payload.get("history_archived_count", 0)
        if type(archived_count) is not int or archived_count < 0:
            raise CursorStateError(
                "mission portfolio cursor archived history count is invalid"
            )
        digest = payload.get("history_archive_digest") or ""
        if not isinstance(digest, str):
            raise CursorStateError("mission portfolio cursor archive digest is invalid")
        for item in archived:
            digest = hashlib.sha256(
                (digest + _canonical(item)).encode("utf-8")
            ).hexdigest()
        payload["history_archive_digest"] = digest
        payload["history_archived_count"] = archived_count + len(archived)
        del history[: -AutonomousTaskStore.MAX_HISTORY_ITEMS]

    def _normalize(
        self, raw: dict[str, Any]
    ) -> tuple[dict[str, Any], bool, bool]:
        """Fill only absent legacy fields; never overwrite an explicit value."""
        state = dict(raw)
        migrated = False
        had_integrity = "integrity" in state

        if "cursor_schema" not in state:
            state["cursor_schema"] = CURSOR_SCHEMA
            migrated = True
        elif state["cursor_schema"] != CURSOR_SCHEMA:
            raise CursorStateError("mission portfolio cursor schema is unsupported")

        history = state.get("history")
        if not isinstance(history, list):
            raise CursorStateError("mission portfolio cursor history must be a list")
        if len(history) > AutonomousTaskStore.MAX_HISTORY_ITEMS:
            raise CursorStateError("mission portfolio cursor history exceeds its retained limit")

        if "history_archived_count" not in state:
            state["history_archived_count"] = 0
            migrated = True
        archived_count = state["history_archived_count"]
        if type(archived_count) is not int or archived_count < 0:
            raise CursorStateError("mission portfolio cursor archived history count is invalid")

        if "history_archive_digest" not in state or state["history_archive_digest"] is None:
            state["history_archive_digest"] = ""
            migrated = True
        archive_digest = state["history_archive_digest"]
        if not isinstance(archive_digest, str):
            raise CursorStateError("mission portfolio cursor archive digest is invalid")

        normalized_history: list[dict[str, Any]] = []
        for offset, item in enumerate(history):
            if not isinstance(item, dict):
                raise CursorStateError("mission portfolio cursor history entry is malformed")
            mission_id = item.get("mission_id")
            if mission_id not in self.mission_ids:
                raise CursorStateError(
                    "mission portfolio cursor history references an unknown mission"
                )
            selection = item.get("selection")
            if selection is None:
                selection = archived_count + offset + 1
                migrated = True
            elif type(selection) is not int:
                raise CursorStateError(
                    "mission portfolio cursor history selection sequence is invalid"
                )
            if set(item) == {"mission_id", "selection"}:
                normalized_history.append(
                    {"mission_id": mission_id, "selection": selection}
                )
            else:
                entry = dict(item)
                entry["mission_id"] = mission_id
                entry["selection"] = selection
                normalized_history.append(entry)
        state["history"] = normalized_history

        if "selection_count" not in state:
            state["selection_count"] = archived_count + len(normalized_history)
            migrated = True
        if "last_selected_mission_id" not in state:
            state["last_selected_mission_id"] = (
                normalized_history[-1]["mission_id"] if normalized_history else None
            )
            migrated = True
        if "cursor_position" not in state:
            state["cursor_position"] = self._position_for(state["last_selected_mission_id"])
            migrated = True
        if "integrity" not in state:
            state["integrity"] = self._integrity(state)
            migrated = True

        return state, migrated, had_integrity

    def _validate(self, state: dict[str, Any], *, verify_integrity: bool) -> None:
        history = state.get("history")
        if not isinstance(history, list):
            raise CursorStateError("mission portfolio cursor history must be a list")
        if len(history) > AutonomousTaskStore.MAX_HISTORY_ITEMS:
            raise CursorStateError("mission portfolio cursor history exceeds its retained limit")

        archived_count = state.get("history_archived_count", 0)
        if type(archived_count) is not int or archived_count < 0:
            raise CursorStateError("mission portfolio cursor archived history count is invalid")
        archive_digest = state.get("history_archive_digest")
        if archived_count:
            if not _is_sha256(archive_digest):
                raise CursorStateError("mission portfolio cursor archive digest is invalid")
            if not history:
                raise CursorStateError("mission portfolio cursor retained history is missing")
        elif archive_digest not in (None, ""):
            raise CursorStateError(
                "mission portfolio cursor has an archive digest without archived history"
            )

        selection_count = state.get("selection_count", 0)
        if type(selection_count) is not int or selection_count < 0:
            raise CursorStateError("mission portfolio cursor selection count is invalid")
        if selection_count != archived_count + len(history):
            raise CursorStateError(
                "mission portfolio cursor selection count does not match retained history"
            )

        for offset, item in enumerate(history):
            if not isinstance(item, dict):
                raise CursorStateError("mission portfolio cursor history entry is malformed")
            mission_id = item.get("mission_id")
            if mission_id not in self.mission_ids:
                raise CursorStateError(
                    "mission portfolio cursor history references an unknown mission"
                )
            expected_selection = archived_count + offset + 1
            if type(item.get("selection")) is not int or item["selection"] != expected_selection:
                raise CursorStateError(
                    "mission portfolio cursor history selection sequence is invalid"
                )

        last_selected = state.get("last_selected_mission_id")
        if history:
            if last_selected != history[-1]["mission_id"]:
                raise CursorStateError(
                    "mission portfolio cursor last selected mission does not match history"
                )
        elif last_selected is not None or selection_count != 0:
            raise CursorStateError(
                "mission portfolio cursor has selections without retained history"
            )

        position = state.get("cursor_position")
        if type(position) is not int or not 0 <= position < len(self.mission_ids):
            raise CursorStateError("mission portfolio cursor position is invalid")
        expected_position = self._position_for(last_selected) if last_selected is not None else 0
        if position != expected_position:
            raise CursorStateError(
                "mission portfolio cursor position does not match the last selected mission"
            )

        if not verify_integrity:
            return
        integrity = state.get("integrity")
        if not isinstance(integrity, dict):
            raise CursorIntegrityError("mission portfolio cursor integrity metadata is invalid")
        if integrity.get("algorithm") != "sha256":
            raise CursorIntegrityError(
                "mission portfolio cursor integrity algorithm is unsupported"
            )
        digest = integrity.get("history_digest")
        if not _is_sha256(digest):
            raise CursorIntegrityError(
                "mission portfolio cursor integrity digest is invalid"
            )
        expected = self._integrity(state)
        if digest.lower() != expected["history_digest"]:
            raise CursorIntegrityError(
                "mission portfolio cursor integrity digest does not match its content"
            )
        for field in ("selection_count", "last_selected_mission_id", "cursor_position"):
            if integrity.get(field) != state.get(field):
                raise CursorIntegrityError(
                    "mission portfolio cursor integrity metadata does not match its content"
                )

    def load(self) -> dict[str, Any] | None:
        """Load and strictly validate the cursor; ``None`` means no file yet."""
        try:
            raw = self.store.load(self.task_id)
        except ValueError as exc:
            message = str(exc)
            if "unreadable" in message or "must be an object" in message:
                raise CursorCorruptionError(message) from exc
            raise CursorStateError(message) from exc

        if raw is None:
            self.last_report = {
                "status": "missing",
                "task_id": self.task_id,
                "path": self.path.relative_to(self.workspace).as_posix(),
            }
            return None

        state, migrated, had_integrity = self._normalize(raw)
        self._validate(state, verify_integrity=True)
        self.last_report = {
            "status": "ok",
            "task_id": self.task_id,
            "path": self.path.relative_to(self.workspace).as_posix(),
            "migrated": migrated,
            "integrity": "verified" if had_integrity else "derived",
            "selection_count": state["selection_count"],
            "last_selected_mission_id": state["last_selected_mission_id"],
            "cursor_position": state["cursor_position"],
        }
        return state

    def save(self, state: dict[str, Any]) -> dict[str, Any]:
        """Normalize, validate and atomically persist a cursor state."""
        if not isinstance(state, dict):
            raise TypeError("mission portfolio cursor state must be an object")
        payload = dict(state)
        payload["history"] = list(state.get("history", []))
        self._compact(payload)
        payload, _, _ = self._normalize(payload)
        self._validate(payload, verify_integrity=False)
        payload["integrity"] = self._integrity(payload)
        self._validate(payload, verify_integrity=True)
        self.store.save(self.task_id, payload)
        self.last_report = {
            "status": "saved",
            "task_id": self.task_id,
            "path": self.path.relative_to(self.workspace).as_posix(),
            "selection_count": payload["selection_count"],
            "last_selected_mission_id": payload["last_selected_mission_id"],
            "cursor_position": payload["cursor_position"],
        }
        return payload

    def append_selection(self, state: dict[str, Any], mission_id: str) -> dict[str, Any]:
        """Append one selection, preserving rotation and archiving the oldest item."""
        if mission_id not in self.mission_ids:
            raise CursorStateError(
                "mission portfolio cursor history references an unknown mission"
            )
        payload = dict(state)
        payload["history"] = list(state.get("history", []))
        payload, _, _ = self._normalize(payload)
        self._validate(payload, verify_integrity=False)

        next_selection = payload["history_archived_count"] + len(payload["history"]) + 1
        payload["history"].append(
            {"mission_id": mission_id, "selection": next_selection}
        )
        payload["last_selected_mission_id"] = mission_id
        payload["selection_count"] = next_selection
        payload["cursor_position"] = self._position_for(mission_id)
        self._compact(payload)
        payload["integrity"] = self._integrity(payload)
        self._validate(payload, verify_integrity=True)
        self.store.save(self.task_id, payload)
        self.last_report = {
            "status": "saved",
            "task_id": self.task_id,
            "path": self.path.relative_to(self.workspace).as_posix(),
            "selection_count": payload["selection_count"],
            "last_selected_mission_id": payload["last_selected_mission_id"],
            "cursor_position": payload["cursor_position"],
        }
        return payload

    def load_or_recover(self) -> dict[str, Any]:
        """Load, repairing metadata-only damage and quarantining unreadable bytes.

        Semantic inconsistencies still fail closed: the store refuses to invent
        a rotation that cannot be proven from the retained history.
        """
        try:
            state = self.load()
        except CursorIntegrityError as exc:
            return self._repair_integrity(exc)
        except CursorCorruptionError as exc:
            return self._quarantine_and_reset(exc)
        return state if state is not None else self.empty_state()

    def _record_recovery(self, record: dict[str, Any]) -> None:
        payload = {"recovery": record, "history": []}
        try:
            self.store.save(self.recovery_task_id, payload)
        except (OSError, ValueError, RuntimeError) as exc:
            record["record_error"] = str(exc)

    def _repair_integrity(self, error: CursorIntegrityError) -> dict[str, Any]:
        try:
            raw = self.store.load(self.task_id)
        except ValueError as exc:
            return self._quarantine_and_reset(CursorCorruptionError(str(exc)))
        if raw is None:
            return self.empty_state()
        state, _, _ = self._normalize(raw)
        self._validate(state, verify_integrity=False)
        quarantined = self.store.quarantine(self.task_id, "integrity_mismatch")
        state["integrity"] = self._integrity(state)
        self.store.save(self.task_id, state)
        record = {
            "schema_version": "barrot.cursor-recovery.v1",
            "task_id": self.task_id,
            "reason": "integrity_mismatch",
            "recovered_at_utc": _now(),
            "error": str(error),
            "quarantined_path": str(quarantined) if quarantined is not None else None,
            "selection_count": state["selection_count"],
            "last_selected_mission_id": state["last_selected_mission_id"],
            "cursor_position": state["cursor_position"],
        }
        self._record_recovery(record)
        self.last_report = {
            "status": "repaired",
            "task_id": self.task_id,
            "path": self.path.relative_to(self.workspace).as_posix(),
            "reason": "integrity_mismatch",
            "quarantined_path": record["quarantined_path"],
            "selection_count": state["selection_count"],
            "last_selected_mission_id": state["last_selected_mission_id"],
            "cursor_position": state["cursor_position"],
        }
        return state

    def _quarantine_and_reset(self, error: CursorCorruptionError) -> dict[str, Any]:
        quarantined = self.store.quarantine(self.task_id, "unreadable")
        record = {
            "schema_version": "barrot.cursor-recovery.v1",
            "task_id": self.task_id,
            "reason": "unreadable",
            "recovered_at_utc": _now(),
            "error": str(error),
            "quarantined_path": str(quarantined) if quarantined is not None else None,
            "selection_count": 0,
            "last_selected_mission_id": None,
            "cursor_position": 0,
        }
        self._record_recovery(record)
        self.last_report = {
            "status": "quarantined",
            "task_id": self.task_id,
            "path": self.path.relative_to(self.workspace).as_posix(),
            "reason": "unreadable",
            "quarantined_path": record["quarantined_path"],
            "selection_count": 0,
            "last_selected_mission_id": None,
            "cursor_position": 0,
        }
        return self.empty_state()

    def migrate(self) -> dict[str, Any] | None:
        """Persist derived legacy fields without changing rotation or history."""
        state = self.load()
        if state is None:
            return None
        report = dict(self.last_report)
        if not report.get("migrated"):
            return state
        saved = self.save(state)
        self.last_report = {
            **report,
            "status": "migrated",
            "task_id": self.task_id,
            "path": self.path.relative_to(self.workspace).as_posix(),
            "selection_count": saved["selection_count"],
            "last_selected_mission_id": saved["last_selected_mission_id"],
            "cursor_position": saved["cursor_position"],
        }
        return saved

    def status(self) -> dict[str, Any]:
        """Return observable cursor state without raising on corruption."""
        # Status is intentionally read-only: it reports corruption instead of
        # repairing it, so an operator can inspect the original file first.
        result: dict[str, Any] = {
            "task_id": self.task_id,
            "path": self.path.relative_to(self.workspace).as_posix(),
            "exists": self.path.exists(),
            "backend": self.config.get("backend"),
            "owner": self.config.get("owner"),
            "max_save_retries": self.max_save_retries,
        }
        try:
            state = self.load()
        except CursorStoreError as exc:
            result.update(
                {
                    "state": "corrupt",
                    "error": str(exc),
                    "last_report": dict(self.last_report),
                }
            )
            return result
        if state is None:
            result["state"] = "missing"
        else:
            result.update(
                {
                    "state": "ok",
                    "cursor_schema": state["cursor_schema"],
                    "selection_count": state["selection_count"],
                    "last_selected_mission_id": state["last_selected_mission_id"],
                    "cursor_position": state["cursor_position"],
                    "history_length": len(state["history"]),
                    "history_archived_count": state["history_archived_count"],
                    "integrity_algorithm": state["integrity"]["algorithm"],
                }
            )
        result["last_report"] = dict(self.last_report)
        return result


# Short alias for callers that refer to the component by its manifest key.
CursorStore = MissionPortfolioCursorStore
