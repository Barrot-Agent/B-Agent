"""Recursive learning ledger for capability synthesis.

Every attempt is preserved, including failures. Successes are additionally
promoted to the existing ``VerifiedLearningStore`` when a deterministic test
passed. Future synthesis runs consult this history before choosing a strategy.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from barrot_agent.orchestration.learning_filter import LearningRecord
from barrot_agent.orchestration.self_bundle import redact_secrets
from barrot_agent.orchestration.verified_learning_store import (
    VERIFIED_LEARNING_REASON,
    VerifiedLearningStore,
)

from .models import ResolutionStrategy, SynthesisReport


def _utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _hash(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


class SynthesisLearningLedger:
    """Append-only JSONL history of successful and failed synthesis attempts."""

    def __init__(self, path: str | Path = "data/capability_synthesis/learning.jsonl"):
        self.path = Path(path)

    def read_all(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        records: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                records.append(payload)
        return records

    def history(self, capability_id: str) -> list[dict[str, Any]]:
        return [
            record
            for record in self.read_all()
            if record.get("capability_id") == capability_id
        ]

    def append_report(
        self,
        report: SynthesisReport,
        *,
        improvement: str = "",
    ) -> dict[str, Any]:
        """Preserve one run, whatever its outcome."""
        resolutions = [item.to_dict() for item in report.resolutions]
        tests = [
            test.to_dict()
            for resolution in report.resolutions
            for test in resolution.tests
        ]
        body = {
            "schema_version": "1.0",
            "recorded_at": _utc(),
            "capability_id": report.root_capability,
            "status": report.status.value,
            "verified": report.verified,
            "strategy": (
                report.resolutions[-1].strategy.value
                if report.resolutions and report.resolutions[-1].strategy
                else ""
            ),
            "request_id": report.request_id,
            "report_hash": report.content_hash(),
            "resolutions": resolutions,
            "tests": tests,
            "unresolved": sorted(
                {
                    action
                    for resolution in report.resolutions
                    for action in resolution.next_actions
                }
            ),
            "next_actions": list(report.next_actions),
            "improvement": improvement,
        }
        body, _ = redact_secrets(body)
        body["entry_id"] = _hash(
            {
                "capability_id": body["capability_id"],
                "recorded_at": body["recorded_at"],
                "report_hash": body["report_hash"],
            }
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(body, sort_keys=True) + "\n")
        return body

    def preferred_strategy(
        self,
        capability_id: str,
        candidates: Iterable[ResolutionStrategy],
    ) -> ResolutionStrategy | None:
        """Choose a strategy from prior evidence, not from a model claim."""
        allowed = {item.value for item in candidates}
        records = self.history(capability_id)
        if not records:
            return None

        successes = [
            record
            for record in records
            if record.get("verified") is True
            and str(record.get("strategy", "")) in allowed
        ]
        if successes:
            return ResolutionStrategy(str(successes[-1]["strategy"]))

        failures = [
            record
            for record in records
            if record.get("status") == "BLOCKED"
            and str(record.get("strategy", "")) in allowed
        ]
        if failures:
            failed = {str(record.get("strategy", "")) for record in failures}
            for candidate in candidates:
                if candidate.value not in failed:
                    return candidate
        return None

    def improvement_for(self, capability_id: str, *, now_verified: bool) -> str:
        """Describe what changed relative to the recorded history."""
        records = self.history(capability_id)
        if not records:
            return ""
        previous_failures = [
            record for record in records if record.get("status") == "BLOCKED"
        ]
        if now_verified and previous_failures:
            last = previous_failures[-1]
            reason = ", ".join(last.get("unresolved", [])) or "prior attempt was blocked"
            return f"Resolved prior blocked attempt: {reason}"
        if now_verified:
            return "Added a newly verified synthesis path."
        if previous_failures:
            return "Repeated failure; preserve the failure and change strategy or inputs."
        return "First observed failure; no improvement evidence yet."

    def record_verified_lesson(
        self,
        report: SynthesisReport,
        *,
        store: VerifiedLearningStore | None = None,
    ) -> bool:
        """Promote only test-backed success into the existing verified store."""
        if not report.verified or not report.resolutions:
            return False
        root = report.resolutions[-1]
        tests = ", ".join(
            f"{item.command} -> exit {item.exit_code}" for item in root.tests
        )
        lesson = (
            f"Capability {report.root_capability} resolved by "
            f"{root.strategy.value if root.strategy else 'unknown'} with verified evidence. "
            f"Evidence: {report.content_hash()}.\n"
            f"Verified findings:\n"
            f"- RUN_TESTS: {tests or 'none'}; every declared test exited 0."
        )
        target = store or VerifiedLearningStore()
        return target.append(
            LearningRecord(
                accepted=True,
                lesson=lesson,
                reason=VERIFIED_LEARNING_REASON,
            )
        )
