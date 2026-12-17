"""Select verified learning goals across Barrot's five co-equal missions."""

from __future__ import annotations

from pathlib import Path

from .cursor_store import MissionPortfolioCursorStore
from .mission_registry import MissionRegistry
from .project_state import ProjectStateLedger
from .verified_learning_store import VerifiedLearningStore


class LearningCurriculum:
    """Choose validated goals without starving any co-equal mission."""

    CURSOR_TASK_ID = "mission_portfolio"
    CURSOR_SAVE_RETRIES = 16

    def __init__(
        self,
        workspace: str | Path | None = None,
        learning_store: VerifiedLearningStore | None = None,
        mission_registry: MissionRegistry | None = None,
    ):
        supplied_store = learning_store
        self.learning_store = learning_store or VerifiedLearningStore()
        if workspace is not None:
            self.workspace = Path(workspace).resolve()
        elif supplied_store is not None and getattr(supplied_store, "path", None) is not None:
            self.workspace = Path(supplied_store.path).resolve().parent
        else:
            self.workspace = Path(".").resolve()
        self.mission_registry = mission_registry or MissionRegistry()
        self.project_state_ledger = ProjectStateLedger(self.workspace)
        portfolio = self.mission_registry.manifest.get("mission_portfolio")
        if isinstance(portfolio, dict):
            self.cursor_store: MissionPortfolioCursorStore | None = MissionPortfolioCursorStore(
                self.workspace,
                config=self.mission_registry.portfolio_cursor_config,
                mission_ids=[
                    mission["mission_id"]
                    for mission in self.mission_registry.portfolio_missions
                ],
            )
        else:
            self.cursor_store = None

    def _known_text(self) -> str:
        """Use only records that pass the store's current verification contract."""
        try:
            read_verified = getattr(self.learning_store, "read_verified", None)
            if not callable(read_verified):
                return ""
            records = read_verified()
        except Exception:
            return ""

        return "\n".join(
            record["lesson"]
            for record in records
            if isinstance(record, dict)
            and isinstance(record.get("lesson"), str)
        )

    def _next_portfolio_goal(self, known: str) -> str | None:
        """Advance the configured round-robin cursor; corrupt state fails closed."""
        missions = self.mission_registry.portfolio_missions
        if len(missions) != 5:
            raise ValueError("mission portfolio must expose exactly five co-equal missions")
        mission_ids = [mission["mission_id"] for mission in missions]
        cursor = self.cursor_store
        if not mission_ids or cursor is None:
            return None

        for _ in range(cursor.max_save_retries):
            state = cursor.load_or_recover()
            last_selected = state.get("last_selected_mission_id")
            start = (
                (mission_ids.index(last_selected) + 1) % len(mission_ids)
                if last_selected
                else 0
            )
            selected_goal = None
            selected_mission_id = None
            for offset in range(len(missions)):
                mission = missions[(start + offset) % len(missions)]
                goal = self.mission_registry.goal_for_mission(mission["mission_id"], known)
                if goal:
                    selected_goal = goal
                    selected_mission_id = mission["mission_id"]
                    break

            if selected_goal is None or selected_mission_id is None:
                return None

            try:
                cursor.append_selection(state, selected_mission_id)
            except RuntimeError:
                # Another worker advanced the cursor after our read. Reload
                # and select the next mission; never overwrite its progress.
                continue
            return selected_goal

        raise RuntimeError(
            "mission portfolio cursor changed concurrently; retry the next run"
        )

    def next_goal(self) -> str:
        manifest = self.mission_registry.manifest
        if manifest.get("status") == "active" and manifest.get("mission_portfolio"):
            self.mission_registry.sync_project_state(self.project_state_ledger)
        known = self._known_text().lower()
        if manifest.get("status") == "active" and manifest.get("mission_portfolio"):
            mission_goal = self._next_portfolio_goal(known)
        else:
            mission_goal = self.mission_registry.next_goal(known)
        if mission_goal:
            return mission_goal

        candidates = [
            (
                "autonomous_actions.py",
                (
                    "Read barrot_agent/orchestration/"
                    "autonomous_actions.py and identify how planning, "
                    "action execution, verification, rollback, outcome "
                    "evaluation, and learning are connected. "
                    "Use READ_FILE. Do not modify files."
                ),
            ),
            (
                "action_executor",
                (
                    "Inspect the Barrot action executor implementation "
                    "using READ_FILE and identify which action types can "
                    "change repository state and which are inspection-only. "
                    "Do not modify files."
                ),
            ),
            (
                "verification",
                (
                    "Inspect the Barrot verification implementation using "
                    "READ_FILE or SEARCH_TEXT. Identify what conditions "
                    "must pass before an autonomous attempt is accepted. "
                    "Do not modify files."
                ),
            ),
            (
                "repair_loop",
                (
                    "Read the Barrot repair loop and identify how failures "
                    "are retried or repaired. Use READ_FILE. "
                    "Do not modify files."
                ),
            ),
            (
                "outcome_evaluator",
                (
                    "Read the outcome evaluator and identify the criteria "
                    "used to classify autonomous attempts as successful "
                    "or unsuccessful. Use READ_FILE. "
                    "Do not modify files."
                ),
            ),
            (
                "shared_inference",
                (
                    "Inspect shared inference modules using READ_FILE and "
                    "identify how inference requests move through the "
                    "Barrot architecture. Do not modify files."
                ),
            ),
            (
                "tests",
                (
                    "Inspect repository tests using SEARCH_TEXT or "
                    "READ_FILE and identify one verification area that "
                    "has coverage and one that may need more coverage. "
                    "Do not modify files."
                ),
            ),
        ]

        for topic, goal in candidates:
            if topic.lower() not in known:
                return goal

        return (
            "Use SEARCH_TEXT and READ_FILE to inspect an architectural "
            "area of the repository not represented by the existing "
            "verified lessons. Identify one concrete relationship between "
            "two modules. Do not modify files."
        )
