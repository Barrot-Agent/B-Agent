"""Fail-closed primary mission registry for Barrot's learning curriculum."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from importlib.resources import files as package_files
from pathlib import Path
from typing import Any


DEFAULT_MISSION_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "missions"
    / "primary_mission.json"
)

XRP_MISSION_ID = "xrp_intelligence_prediction_engine"


class MissionRegistryError(ValueError):
    """Raised when the primary mission manifest is missing or unsafe."""


class MissionRegistry:
    """Load three co-equal primary missions and lower-priority supporting programs."""

    def __init__(self, manifest_path: str | Path | None = None) -> None:
        self.manifest_path = Path(manifest_path or DEFAULT_MISSION_PATH)
        self.manifest = self._load_manifest()

    def _read_manifest_text(self) -> str:
        if self.manifest_path.is_file():
            return self.manifest_path.read_text(encoding="utf-8")

        # Source checkouts keep the operator-facing manifest at the repository
        # root. Installed wheels do not include that root-level directory, so
        # fall back to the explicitly packaged resource without weakening the
        # fail-closed validation below.
        if self.manifest_path == DEFAULT_MISSION_PATH:
            try:
                resource = package_files("barrot_agent").joinpath(
                    "data", "missions", "primary_mission.json"
                )
                if resource.is_file():
                    return resource.read_text(encoding="utf-8")
            except (ModuleNotFoundError, OSError):
                pass

        raise MissionRegistryError(
            f"Primary mission manifest is missing: {self.manifest_path}"
        )

    def _load_manifest(self) -> dict[str, Any]:
        try:
            raw_text = self._read_manifest_text()
            self.manifest_sha256 = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
            self.manifest_source_ref = (
                str(self.manifest_path)
                if self.manifest_path.is_file()
                else "barrot_agent/data/missions/primary_mission.json"
            )
            payload = json.loads(raw_text)
        except MissionRegistryError:
            raise
        except (OSError, json.JSONDecodeError) as exc:
            raise MissionRegistryError(
                f"Primary mission manifest cannot be read: {exc}"
            ) from exc

        if not isinstance(payload, dict):
            raise MissionRegistryError("Primary mission manifest must be an object.")

        if payload.get("schema_version") != "barrot.primary-mission.v1":
            raise MissionRegistryError("Unsupported primary mission schema.")

        updated_at = payload.get("manifest_updated_at_utc")
        if not isinstance(updated_at, str) or not updated_at.strip():
            raise MissionRegistryError("Mission manifest update timestamp is required.")
        try:
            parsed_updated_at = datetime.fromisoformat(
                updated_at[:-1] + "+00:00" if updated_at.endswith("Z") else updated_at
            )
        except ValueError as exc:
            raise MissionRegistryError(
                "Mission manifest update timestamp must be timezone-aware ISO-8601."
            ) from exc
        if parsed_updated_at.tzinfo is None or parsed_updated_at.utcoffset() is None:
            raise MissionRegistryError(
                "Mission manifest update timestamp must be timezone-aware ISO-8601."
            )
        payload["manifest_updated_at_utc"] = (
            parsed_updated_at.astimezone(timezone.utc)
            .isoformat(timespec="microseconds")
            .replace("+00:00", "Z")
        )

        if payload.get("mission_id") != XRP_MISSION_ID:
            raise MissionRegistryError(
                f"The primary mission id must be {XRP_MISSION_ID}."
            )

        if not isinstance(payload.get("title"), str) or not payload["title"].strip():
            raise MissionRegistryError("Primary mission title is required.")

        if type(payload.get("priority")) is not int or payload["priority"] != 1:
            raise MissionRegistryError("The primary mission must have priority 1.")

        if payload.get("status") not in {"active", "paused", "complete"}:
            raise MissionRegistryError("Primary mission status is invalid.")

        foundation = payload.get("foundation")
        if (
            not isinstance(foundation, dict)
            or foundation.get("id") != "barrot_v3"
            or foundation.get("preserve") is not True
        ):
            raise MissionRegistryError(
                "Barrot V3 must remain the preserved execution foundation."
            )

        invariants = foundation.get("invariants")
        if not isinstance(invariants, list) or not all(
            isinstance(item, str) and item.strip() for item in invariants
        ):
            raise MissionRegistryError("Barrot V3 foundation invariants are required.")

        guardrails = payload.get("guardrails")
        if not isinstance(guardrails, list) or not all(
            isinstance(item, str) and item.strip() for item in guardrails
        ):
            raise MissionRegistryError("Primary mission guardrails are required.")

        normalized_guardrails = " ".join(guardrails).lower()
        if "directional forecast" not in normalized_guardrails or "real-money" not in normalized_guardrails:
            raise MissionRegistryError(
                "Forecast and real-money safety guardrails are mandatory."
            )

        workstreams = payload.get("workstreams")
        if not isinstance(workstreams, list) or not workstreams:
            raise MissionRegistryError("At least one primary mission workstream is required.")

        seen_topics: set[str] = set()
        seen_priorities: set[int] = set()
        for workstream in workstreams:
            if not isinstance(workstream, dict):
                raise MissionRegistryError("Every workstream must be an object.")
            topic_id = workstream.get("topic_id")
            priority = workstream.get("priority")
            if not isinstance(topic_id, str) or not topic_id.strip():
                raise MissionRegistryError("Every workstream needs a topic id.")
            if type(priority) is not int or priority < 1:
                raise MissionRegistryError(f"Invalid workstream priority for {topic_id}.")
            if topic_id in seen_topics or priority in seen_priorities:
                raise MissionRegistryError("Workstream topic ids and priorities must be unique.")
            if not isinstance(workstream.get("goal"), str) or not workstream["goal"].strip():
                raise MissionRegistryError(f"Workstream goal is required for {topic_id}.")
            seen_topics.add(topic_id)
            seen_priorities.add(priority)

        acceptance = payload.get("acceptance_criteria")
        if not isinstance(acceptance, list) or not acceptance or not all(
            isinstance(item, str) and item.strip() for item in acceptance
        ):
            raise MissionRegistryError("Primary mission acceptance criteria are required.")

        continuation = payload.get("continuation_goal")
        if (
            not isinstance(continuation, dict)
            or not isinstance(continuation.get("topic_id"), str)
            or not continuation["topic_id"].strip()
            or not isinstance(continuation.get("goal"), str)
            or not continuation["goal"].strip()
        ):
            raise MissionRegistryError("A continuous primary-mission goal is required.")

        portfolio = payload.get("mission_portfolio")
        if (
            not isinstance(portfolio, dict)
            or portfolio.get("schema_version") != "barrot.mission-portfolio.v1"
            or portfolio.get("scheduling_policy") != "priority_tier_round_robin_v1"
        ):
            raise MissionRegistryError(
                "A versioned co-equal mission portfolio with durable round-robin scheduling is required."
            )

        cursor_store = portfolio.get("cursor_store")
        if not isinstance(cursor_store, dict):
            raise MissionRegistryError(
                "An explicit mission portfolio cursor store configuration is required."
            )
        if cursor_store.get("schema_version") != "barrot.cursor-store.v1":
            raise MissionRegistryError(
                "Unsupported mission portfolio cursor store schema."
            )
        if cursor_store.get("backend") != "AutonomousTaskStore":
            raise MissionRegistryError(
                "The mission portfolio cursor store must use AutonomousTaskStore."
            )
        cursor_task_id = cursor_store.get("task_id")
        if (
            not isinstance(cursor_task_id, str)
            or not re.fullmatch(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$", cursor_task_id)
        ):
            raise MissionRegistryError(
                "The mission portfolio cursor task id is invalid."
            )
        if cursor_task_id != "mission_portfolio":
            raise MissionRegistryError(
                "The mission portfolio cursor identity must remain mission_portfolio."
            )
        if cursor_store.get("owner") != "LearningCurriculum":
            raise MissionRegistryError(
                "LearningCurriculum must own the mission portfolio cursor store."
            )
        if cursor_store.get("validation") != "fail_closed_on_load_and_save":
            raise MissionRegistryError(
                "The mission portfolio cursor validation policy is invalid."
            )
        if cursor_store.get("recovery") != "quarantine_and_rebuild":
            raise MissionRegistryError(
                "The mission portfolio cursor recovery policy is invalid."
            )
        if cursor_store.get("migration") != "autonomous_task_store_v1":
            raise MissionRegistryError(
                "The mission portfolio cursor migration policy is invalid."
            )
        declared_path = cursor_store.get("path")
        expected_path = f".barrot/autonomous_tasks/{cursor_task_id}.json"
        if (
            not isinstance(declared_path, str)
            or Path(declared_path).is_absolute()
            or ".." in Path(declared_path).parts
            or Path(declared_path).as_posix() != expected_path
        ):
            raise MissionRegistryError(
                "The mission portfolio cursor path must match its AutonomousTaskStore location."
            )
        cursor_retries = cursor_store.get("max_save_retries")
        if type(cursor_retries) is not int or not 1 <= cursor_retries <= 100:
            raise MissionRegistryError(
                "The mission portfolio cursor retry limit is invalid."
            )

        missions = portfolio.get("missions")
        primary_mission_ids = {
            XRP_MISSION_ID,
            "professional_audio_production",
            "long_horizon_continuity_capability_development",
        }
        supporting_mission_ids = {
            "recursive_self_improvement",
            "transmutation_skill_synthesis",
        }
        expected_priority_by_id = {
            **{mission_id: 1 for mission_id in primary_mission_ids},
            **{mission_id: 2 for mission_id in supporting_mission_ids},
        }
        expected_mission_ids = set(expected_priority_by_id)
        if not isinstance(missions, list) or len(missions) != len(expected_mission_ids):
            raise MissionRegistryError(
                "Exactly three co-equal priority-1 missions and two priority-2 supporting programs are required."
            )

        seen_mission_ids: set[str] = set()
        for mission in missions:
            if not isinstance(mission, dict):
                raise MissionRegistryError("Every portfolio mission must be an object.")
            mission_id = mission.get("mission_id")
            if not isinstance(mission_id, str) or not mission_id.strip():
                raise MissionRegistryError("Every portfolio mission needs an id.")
            if mission_id in seen_mission_ids:
                raise MissionRegistryError("Portfolio mission ids must be unique.")
            expected_priority = expected_priority_by_id.get(mission_id)
            if expected_priority is None:
                raise MissionRegistryError(
                    "The priority-tiered portfolio must contain XRP, audio, long-horizon continuity, recursive self-improvement and transmutation."
                )
            if type(mission.get("priority")) is not int or mission["priority"] != expected_priority:
                raise MissionRegistryError(f"Mission {mission_id} must retain priority {expected_priority}.")
            if mission.get("status") != "active":
                raise MissionRegistryError("Every mission program must remain active.")
            if not isinstance(mission.get("title"), str) or not mission["title"].strip():
                raise MissionRegistryError(f"Mission title is required for {mission_id}.")
            if not isinstance(mission.get("objective"), str) or not mission["objective"].strip():
                raise MissionRegistryError(f"Mission objective is required for {mission_id}.")

            if mission_id == XRP_MISSION_ID:
                if mission.get("workstream_source") != "primary_mission":
                    raise MissionRegistryError("The XRP mission must reuse the primary mission workstreams.")
            else:
                mission_workstreams = mission.get("workstreams")
                if not isinstance(mission_workstreams, list) or not mission_workstreams:
                    raise MissionRegistryError(f"Mission workstreams are required for {mission_id}.")
                topic_ids: set[str] = set()
                priorities: set[int] = set()
                for item in mission_workstreams:
                    if not isinstance(item, dict):
                        raise MissionRegistryError(f"Every workstream must be an object for {mission_id}.")
                    topic_id = item.get("topic_id")
                    priority = item.get("priority")
                    if not isinstance(topic_id, str) or not topic_id.strip():
                        raise MissionRegistryError(f"Every workstream needs a topic id for {mission_id}.")
                    if type(priority) is not int or priority < 1:
                        raise MissionRegistryError(f"Invalid workstream priority for {topic_id}.")
                    if topic_id in topic_ids or priority in priorities:
                        raise MissionRegistryError(f"Workstream ids and priorities must be unique for {mission_id}.")
                    if not isinstance(item.get("goal"), str) or not item["goal"].strip():
                        raise MissionRegistryError(f"Workstream goal is required for {topic_id}.")
                    topic_ids.add(topic_id)
                    priorities.add(priority)

                continuation = mission.get("continuation_goal")
                if (
                    not isinstance(continuation, dict)
                    or not isinstance(continuation.get("topic_id"), str)
                    or not continuation["topic_id"].strip()
                    or not isinstance(continuation.get("goal"), str)
                    or not continuation["goal"].strip()
                ):
                    raise MissionRegistryError(f"A continuation goal is required for {mission_id}.")
                criteria = mission.get("acceptance_criteria")
                if not isinstance(criteria, list) or not criteria or not all(
                    isinstance(item, str) and item.strip() for item in criteria
                ):
                    raise MissionRegistryError(f"Acceptance criteria are required for {mission_id}.")
            seen_mission_ids.add(mission_id)

        if seen_mission_ids != expected_mission_ids:
            raise MissionRegistryError("The priority-tiered portfolio must contain XRP, audio, long-horizon continuity, "
                "recursive self-improvement and transmutation.")

        cross_objectives = portfolio.get("cross_mission_objectives")
        if not isinstance(cross_objectives, list) or not any(
            isinstance(item, dict)
            and item.get("id") == "barrot_only_revenue_customer_acquisition"
            and item.get("not_a_fourth_mission") is True
            and isinstance(item.get("scope"), str)
            and "Barrot technology only" in item["scope"]
            and isinstance(item.get("state"), str)
            for item in cross_objectives
        ):
            raise MissionRegistryError(
                "Barrot-only customer acquisition must remain a cross-mission objective, not an additional mission."
            )

        return payload

    @property
    def mission_id(self) -> str:
        return self.manifest["mission_id"]

    @property
    def workstreams(self) -> list[dict[str, Any]]:
        return sorted(
            self.manifest["workstreams"],
            key=lambda item: item["priority"],
        )

    @property
    def portfolio_missions(self) -> list[dict[str, Any]]:
        """Return all five active mission programs, with priority-1 missions first."""
        return sorted(
            self.manifest["mission_portfolio"]["missions"],
            key=lambda item: item["priority"],
        )

    @property
    def primary_missions(self) -> list[dict[str, Any]]:
        """The three active priority-1 missions eligible for automatic rotation."""
        return [mission for mission in self.portfolio_missions if mission["priority"] == 1]

    @property
    def supporting_missions(self) -> list[dict[str, Any]]:
        """Active priority-2 programs that cannot displace the primary missions."""
        return [mission for mission in self.portfolio_missions if mission["priority"] > 1]

    @property
    def portfolio_cursor_config(self) -> dict[str, Any]:
        """The explicit cursor-store configuration declared by the portfolio."""
        return dict(self.manifest["mission_portfolio"]["cursor_store"])

    def sync_project_state(self, ledger: Any) -> dict[str, Any]:
        """Persist all mission definitions and priority tiers as versioned ledger records."""
        if not callable(getattr(ledger, "load", None)) or not callable(
            getattr(ledger, "add_record", None)
        ):
            raise MissionRegistryError("A compatible project-state ledger is required.")

        state = ledger.load()
        records = state.get("records")
        if not isinstance(records, list):
            raise MissionRegistryError("Project-state ledger records are malformed.")
        superseded_ids = {
            record_id
            for record in records
            for record_id in record.get("supersedes", [])
        }
        updated_at = self.manifest["manifest_updated_at_utc"]
        portfolio = self.manifest["mission_portfolio"]
        record_ids: list[str] = []
        created_count = 0
        unchanged_count = 0

        for mission in self.portfolio_missions:
            mission_id = mission["mission_id"]
            is_primary = mission_id == self.mission_id
            workstreams = self.workstreams if is_primary else mission["workstreams"]
            continuation = (
                self.manifest["continuation_goal"]
                if is_primary
                else mission["continuation_goal"]
            )
            acceptance = (
                self.manifest["acceptance_criteria"]
                if is_primary
                else mission["acceptance_criteria"]
            )
            value = {
                "mission_id": mission_id,
                "title": mission["title"],
                "priority": mission["priority"],
                "status": mission["status"],
                "objective": mission["objective"],
                "workstreams": workstreams,
                "continuation_goal": continuation,
                "acceptance_criteria": acceptance,
                "shared_foundation": self.manifest["foundation"],
                "guardrails": self.manifest["guardrails"],
                "cross_mission_objectives": portfolio.get("cross_mission_objectives", []),
                "manifest_sha256": self.manifest_sha256,
                "manifest_updated_at_utc": updated_at,
            }
            ledger_status = {
                "active": "active",
                "complete": "complete",
                "paused": "blocked",
            }[mission["status"]]
            active = [
                item
                for item in records
                if item.get("record_type") == "mission"
                and item.get("key") == mission_id
                and item.get("record_id") not in superseded_ids
                and item.get("status") != "rejected"
            ]
            unchanged = (
                len(active) == 1
                and active[0].get("value") == value
                and active[0].get("status") == ledger_status
                and active[0].get("observed_at_utc") == updated_at
                and active[0].get("recorded_at_utc") == updated_at
                and active[0].get("provenance", {}).get("source_sha256")
                == self.manifest_sha256
            )
            if unchanged:
                record_ids.append(active[0]["record_id"])
                unchanged_count += 1
                continue

            record = ledger.add_record({
                "record_type": "mission",
                "key": mission_id,
                "value": value,
                "status": ledger_status,
                "observed_at_utc": updated_at,
                "recorded_at_utc": updated_at,
                "confidence": 1.0,
                "provenance": {
                    "source_type": "repository_manifest",
                    "source_ref": self.manifest_source_ref,
                    "source_sha256": self.manifest_sha256,
                },
                "supersedes": [item["record_id"] for item in active],
                "depends_on": [],
                "stale_after_seconds": None,
                "valid_until_utc": None,
            })
            record_ids.append(record["record_id"])
            created_count += 1

        summary = ledger.summary()
        return {
            "manifest_sha256": self.manifest_sha256,
            "mission_count": len(record_ids),
            "created_count": created_count,
            "unchanged_count": unchanged_count,
            "record_ids": record_ids,
            "ledger_revision": summary["revision"],
            "unresolved_conflict_count": summary["unresolved_conflict_count"],
        }

    def goal_for_mission(self, mission_id: str, known_text: str = "") -> str | None:
        """Return the next verified-topic-aware goal for one portfolio mission."""
        if self.manifest["status"] != "active":
            return None
        if mission_id == self.mission_id:
            return self.next_goal(known_text)

        mission = next(
            (item for item in self.portfolio_missions if item["mission_id"] == mission_id),
            None,
        )
        if mission is None:
            raise MissionRegistryError(f"Unknown mission in portfolio: {mission_id}")
        if mission["status"] != "active":
            return None

        known = known_text.lower()
        for workstream in sorted(mission["workstreams"], key=lambda item: item["priority"]):
            marker = f"mission_topic_id: {workstream['topic_id']}".lower()
            if marker not in known:
                return self._render_portfolio_goal(
                    mission=mission,
                    topic_id=workstream["topic_id"],
                    goal=workstream["goal"],
                )

        continuation = mission["continuation_goal"]
        return self._render_portfolio_goal(
            mission=mission,
            topic_id=continuation["topic_id"],
            goal=continuation["goal"],
        )

    def next_goal(self, known_text: str = "") -> str | None:
        """Return the highest-priority uncompleted XRP workstream."""

        if self.manifest["status"] != "active":
            return None

        known = known_text.lower()
        for workstream in self.workstreams:
            marker = f"mission_topic_id: {workstream['topic_id']}".lower()
            if marker not in known:
                return self._render_goal(
                    topic_id=workstream["topic_id"],
                    goal=workstream["goal"],
                )

        continuation = self.manifest["continuation_goal"]
        return self._render_goal(
            topic_id=continuation["topic_id"],
            goal=continuation["goal"],
        )

    def _render_portfolio_goal(
        self,
        *,
        mission: dict[str, Any],
        topic_id: str,
        goal: str,
    ) -> str:
        foundation = self.manifest["foundation"]
        guardrails = "\n".join(f"- {item}" for item in self.manifest["guardrails"])
        invariants = "\n".join(f"- {item}" for item in foundation["invariants"])
        acceptance = "\n".join(f"- {item}" for item in mission["acceptance_criteria"])
        commercial = "\n".join(
            f"- {item['id']}: {item['scope']} State: {item['state']}"
            for item in self.manifest["mission_portfolio"]["cross_mission_objectives"]
        )
        responsibilities = ", ".join(foundation["responsibilities"])

        is_primary = mission["priority"] == 1
        heading = (
            "CO-EQUAL PRIMARY MISSION — HIGHEST PRIORITY"
            if is_primary
            else "SUPPORTING PROGRAM — PRIORITY 2"
        )
        priority_label = (
            "1 (co-equal; durable round-robin among the three primary missions)"
            if is_primary
            else "2 (supporting; cannot displace a priority-1 mission)"
        )
        scheduling_rule = (
            "The next curriculum selection rotates only among the three active priority-1 missions, including when a selected task is blocked or incomplete. Priority-2 supporting programs must not displace or starve them."
            if is_primary
            else "This supporting program is not selected by the automatic curriculum while any priority-1 mission remains active. It must never displace or starve any of the three primary missions."
        )
        return f"""{heading}
{mission["title"]}
MISSION_ID: {mission["mission_id"]}
MISSION_PRIORITY: {priority_label}
MISSION_TOPIC_ID: {topic_id}

OBJECTIVE
{mission["objective"]}

CURRENT WORKSTREAM
{goal}

SHARED BARROT V3 FOUNDATION
{foundation["name"]}: {responsibilities}.
{invariants}

CROSS-MISSION COMMERCIAL OBJECTIVE — NOT A FOURTH MISSION
{commercial}

GLOBAL GUARDRAILS
{guardrails}

MISSION ACCEPTANCE CRITERIA
{acceptance}

Work one bounded objective at a time. {scheduling_rule} Inspect current main, the complete repository tree, open PRs, branch ancestry, overlapping diffs, CI, dependencies and security settings before changing files. Record evidence and test results. A plan or draft is not completion. This mission does not authorize trading, deployment, secret operations, external publication, outbound outreach or bypassing repository controls.
"""

    def _render_goal(self, *, topic_id: str, goal: str) -> str:
        foundation = self.manifest["foundation"]
        guardrails = "\n".join(
            f"- {item}" for item in self.manifest["guardrails"]
        )
        invariants = "\n".join(
            f"- {item}" for item in foundation["invariants"]
        )
        acceptance = "\n".join(
            f"- {item}" for item in self.manifest["acceptance_criteria"]
        )

        return f"""PRIMARY MISSION — HIGHEST PRIORITY
{self.manifest["title"]}
MISSION_ID: {self.mission_id}
MISSION_PRIORITY: 1 (1 is highest)
MISSION_TOPIC_ID: {topic_id}

OBJECTIVE
{self.manifest["objective"]}

CURRENT WORKSTREAM
{goal}

PRESERVED FOUNDATION
{foundation["name"]}: execution, orchestration, safety and verification.
{invariants}

GLOBAL GUARDRAILS
{guardrails}

MISSION ACCEPTANCE CRITERIA
{acceptance}

Work one bounded objective at a time. Inspect existing repository state and overlapping work before changing files. Record evidence and test results. A plan or draft is not completion. This mission does not authorize trading, deployment, secret operations, external publication or bypassing repository controls.
"""
