"""Resumable, budget-bounded parallel research shard runner (Milestone C / v2.1).

Extends existing Barrot infrastructure — ``AutonomousTaskStore`` for crash-safe
atomic checkpoints and v4.1 ``MMILedger`` for HMAC-authenticated, idempotent
event receipts — without introducing a second task database or orchestrator.

Key invariants (Gate C):
- Task-specific ``QuorumPolicy`` (no single hardcoded universal quorum).
- Bounded token/compute budgets per run; unrun shards stay ``pending``.
- Interrupted runs resume from ``AutonomousTaskStore`` without repeating
  completed shards or duplicating ``MMILedger`` records.
- Duplicate shard outputs are detected via canonical SHA-256.
- Contradictory conclusions across shards stay explicitly visible.
- Explicit ``publication_status``: ``provisional`` vs. ``publishable``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from hashlib import sha256
import json
from pathlib import Path
from typing import Any, Callable

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.orchestration.autonomous_state import AutonomousTaskStore


def _canonical_sha256(value: Any) -> str:
    return sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True)
class QuorumPolicy:
    """Task-specific completion and contradiction policy for a shard batch."""

    policy_id: str
    min_completed: int
    allow_partial: bool = False
    fail_on_contradiction: bool = True

    def validate(self, total_shards: int) -> None:
        if total_shards < 1:
            raise ValueError("total_shards must be >= 1")
        if self.min_completed < 1 or self.min_completed > total_shards:
            raise ValueError(
                f"min_completed ({self.min_completed}) must be within [1, {total_shards}]"
            )


@dataclass(frozen=True)
class ResearchShard:
    """One independent bounded research trajectory/subproblem."""

    shard_id: str
    payload: dict[str, Any]
    estimated_cost_units: int = 1

    def __post_init__(self) -> None:
        if not self.shard_id.strip():
            raise ValueError("shard_id is required")
        if self.estimated_cost_units < 0:
            raise ValueError("estimated_cost_units must be >= 0")


@dataclass
class ParallelRunReport:
    """Final/intermediate summary for a parallel research batch."""

    run_id: str
    status: str  # "COMPLETE" | "PARTIAL" | "INTERRUPTED" | "QUORUM_FAILED" | "CONTRADICTED"
    publication_status: str  # "publishable" | "provisional"
    policy_id: str
    total_shards: int
    completed_count: int
    failed_count: int
    pending_count: int
    executed_this_call: int
    reused_from_checkpoint: int
    duplicate_output_shards: list[str]
    contradictions: list[dict[str, Any]]
    total_cost_units: int
    budget_units: int
    mmi_records_written: int
    results_by_shard: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


ShardExecutor = Callable[[ResearchShard], dict[str, Any]]


def _detect_contradictions(results_by_shard: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Group completed shard outputs by ``topic``/``claim_key`` and flag differing ``conclusion`` values."""
    by_topic: dict[str, dict[str, list[str]]] = {}
    for shard_id, entry in sorted(results_by_shard.items()):
        if entry.get("status") != "completed":
            continue
        out = entry.get("output") or {}
        topic = out.get("topic")
        conclusion = out.get("conclusion")
        if topic is None or conclusion is None:
            continue
        key = str(topic)
        val = json.dumps(conclusion, sort_keys=True, separators=(",", ":"), default=str)
        by_topic.setdefault(key, {}).setdefault(val, []).append(shard_id)

    conflicts: list[dict[str, Any]] = []
    for topic, buckets in sorted(by_topic.items()):
        if len(buckets) > 1:
            conflicts.append(
                {
                    "topic": topic,
                    "distinct_conclusions": [
                        {"conclusion": json.loads(k), "shards": v}
                        for k, v in sorted(buckets.items())
                    ],
                }
            )
    return conflicts


class ParallelResearchRunner:
    """Durable, resumable shard orchestrator built on AutonomousTaskStore + MMILedger."""

    def __init__(
        self,
        workspace: str | Path,
        *,
        mmi_ledger: MMILedger | None = None,
    ) -> None:
        self.store = AutonomousTaskStore(workspace)
        self.mmi_ledger = mmi_ledger

    def run(
        self,
        run_id: str,
        shards: list[ResearchShard],
        executor: ShardExecutor,
        *,
        quorum: QuorumPolicy,
        budget_units: int = 100,
        interrupt_after: int | None = None,
    ) -> ParallelRunReport:
        """Execute shards with checkpointing, quorum evaluation, and idempotent MMI receipts.

        ``interrupt_after`` enables deterministic recovery testing (Experiment 2):
        after executing that many new shards in this call, state is saved and
        the runner stops cleanly with ``status="INTERRUPTED"``.
        """
        quorum.validate(len(shards))
        shard_ids = [s.shard_id for s in shards]
        if len(shard_ids) != len(set(shard_ids)):
            raise ValueError("duplicate shard_id in batch")
        if budget_units < 0:
            raise ValueError("budget_units must be >= 0")

        state = self.store.load(run_id)
        if state is None:
            state = {
                "run_id": run_id,
                "policy_id": quorum.policy_id,
                "shards": {},
                "spent_units": 0,
                "history": [],
            }
        shard_states: dict[str, dict[str, Any]] = dict(state.get("shards", {}))
        spent_units = int(state.get("spent_units", 0))

        reused_from_checkpoint = 0
        executed_this_call = 0
        mmi_records_written = 0
        interrupted = False

        for shard in shards:
            prev = shard_states.get(shard.shard_id)
            if prev is not None and prev.get("status") == "completed":
                reused_from_checkpoint += 1
                continue

            if spent_units + shard.estimated_cost_units > budget_units:
                shard_states.setdefault(
                    shard.shard_id,
                    {"status": "pending", "reason": "budget_exhausted"},
                )
                continue

            if interrupt_after is not None and executed_this_call >= interrupt_after:
                interrupted = True
                shard_states.setdefault(
                    shard.shard_id,
                    {"status": "pending", "reason": "interrupted"},
                )
                continue

            executed_this_call += 1
            spent_units += shard.estimated_cost_units
            try:
                output = executor(shard)
                out_hash = _canonical_sha256(output)
                shard_states[shard.shard_id] = {
                    "status": "completed",
                    "output": output,
                    "output_hash": out_hash,
                    "cost_units": shard.estimated_cost_units,
                }
                if self.mmi_ledger is not None:
                    source_id = f"research_run:{run_id}:shard:{shard.shard_id}"
                    if not self.mmi_ledger.has_record(
                        source_id=source_id, event="research_shard_completed"
                    ):
                        self.mmi_ledger.append(
                            "research_shard_completed",
                            {
                                "run_id": run_id,
                                "shard_id": shard.shard_id,
                                "output_hash": out_hash,
                                "cost_units": shard.estimated_cost_units,
                                "policy_id": quorum.policy_id,
                            },
                            source_id=source_id,
                            result_hash=out_hash,
                        )
                        mmi_records_written += 1
            except Exception as exc:
                shard_states[shard.shard_id] = {
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                    "cost_units": shard.estimated_cost_units,
                }

            # Persist after every shard so interruption never loses completed work.
            state["shards"] = shard_states
            state["spent_units"] = spent_units
            state["history"].append(
                {
                    "shard_id": shard.shard_id,
                    "status": shard_states[shard.shard_id]["status"],
                }
            )
            self.store.save(run_id, state)

        # Ensure initial/unchanged runs also persist cleanly if modified
        if executed_this_call == 0 and self.store.load(run_id) is None:
            state["shards"] = shard_states
            state["spent_units"] = spent_units
            self.store.save(run_id, state)

        # Aggregate counts & duplicate output detection
        completed_count = 0
        failed_count = 0
        pending_count = 0
        seen_hashes: dict[str, str] = {}
        duplicate_shards: list[str] = []

        for shard in shards:
            entry = shard_states.get(shard.shard_id, {"status": "pending"})
            st = entry.get("status", "pending")
            if st == "completed":
                completed_count += 1
                h = str(entry.get("output_hash", ""))
                if h and h in seen_hashes:
                    duplicate_shards.append(shard.shard_id)
                elif h:
                    seen_hashes[h] = shard.shard_id
            elif st == "failed":
                failed_count += 1
            else:
                pending_count += 1

        contradictions = _detect_contradictions(shard_states)

        if interrupted:
            status = "INTERRUPTED"
            publication_status = "provisional"
        elif contradictions and quorum.fail_on_contradiction:
            status = "CONTRADICTED"
            publication_status = "provisional"
        elif completed_count == len(shards) and not failed_count:
            status = "COMPLETE"
            publication_status = "publishable" if not contradictions else "provisional"
        elif completed_count >= quorum.min_completed:
            status = "PARTIAL"
            publication_status = (
                "publishable"
                if (quorum.allow_partial and not contradictions)
                else "provisional"
            )
        else:
            status = "QUORUM_FAILED"
            publication_status = "provisional"

        return ParallelRunReport(
            run_id=run_id,
            status=status,
            publication_status=publication_status,
            policy_id=quorum.policy_id,
            total_shards=len(shards),
            completed_count=completed_count,
            failed_count=failed_count,
            pending_count=pending_count,
            executed_this_call=executed_this_call,
            reused_from_checkpoint=reused_from_checkpoint,
            duplicate_output_shards=duplicate_shards,
            contradictions=contradictions,
            total_cost_units=spent_units,
            budget_units=budget_units,
            mmi_records_written=mmi_records_written,
            results_by_shard=shard_states,
        )
