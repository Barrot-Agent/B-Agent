"""
UpgradeFlywheel — iterative Observe → Reason → Act → Verify orchestration.
"""

from __future__ import annotations

import shutil
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from directive_platform import DirectiveType
from directive_platform.platform import DirectivePlatform

from .mcp_targets import CAPABILITY_TARGETS
from .reconfiguration import build_reconfiguration_report
from .smart_agent import SmartAgent

_CONVERGENCE_COVERAGE_THRESHOLD = 0.95  # was 0.999999 -- functionally unreachable; aligned with FeedbackLoopConfig.convergence_threshold


@dataclass
class ObservationResult:
    capability_gaps: int = 0
    proposed_servers: int = 0
    estimated_coverage_gain: float = 0.0
    smart_agent_events: int = 0
    goal_used: str = ""


@dataclass
class ReasoningResult:
    improvements: list[str] = field(default_factory=list)
    directive_session_id: str | None = None
    directive_message_count: int = 0


@dataclass
class ActionResult:
    proposed_improvements: list[str] = field(default_factory=list)
    dispatched_improvements: list[str] = field(default_factory=list)
    applied_improvements: list[str] = field(default_factory=list)
    verified_improvements: list[str] = field(default_factory=list)
    dry_run: bool = True
    notes: list[str] = field(default_factory=list)


@dataclass
class VerificationResult:
    passed: bool = False
    checks: list[str] = field(default_factory=list)
    coverage_after: float = 0.0
    coverage_is_estimate: bool = True


@dataclass
class FlywheelCycleResult:
    cycle_number: int
    started_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    observation: ObservationResult = field(default_factory=ObservationResult)
    reasoning: ReasoningResult = field(default_factory=ReasoningResult)
    action: ActionResult = field(default_factory=ActionResult)
    verification: VerificationResult = field(default_factory=VerificationResult)
    discovery_synthesis: dict | None = None

    def summary(self) -> str:
        verdict = "passed" if self.verification.passed else "needs follow-up"
        return (
            f"Cycle {self.cycle_number}: {verdict} "
            f"(estimated_coverage={self.verification.coverage_after:.1%}, "
            f"proposals={len(self.reasoning.improvements)})"
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class FlywheelReport:
    goal: str
    max_cycles: int
    converged: bool = False
    cycles: list[FlywheelCycleResult] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class UpgradeFlywheel:
    """
    Lightweight flywheel orchestrator across SmartAgent + DirectivePlatform +
    infrastructure reconfiguration reporting.
    """

    def __init__(
        self,
        *,
        goal: str = "Run iterative system refinement until convergence.",
        platform_dir: str | Path | None = None,
        dry_run: bool = True,
        agent_ids: list[str] | None = None,
        workspace: str | Path = ".",
        discovery_trials: int = 20,
    ) -> None:
        if platform_dir is None:
            self._tmp_dir: str | None = tempfile.mkdtemp(prefix="flywheel_platform_")
            self._platform_dir = Path(self._tmp_dir)
        else:
            self._tmp_dir = None
            self._platform_dir = Path(platform_dir)

        self._goal = goal
        self._dry_run = dry_run
        self._workspace = Path(workspace)
        self._discovery_trials = discovery_trials
        self._agent_ids = (
            agent_ids
            if agent_ids is not None
            else ["barrot-agent", "smart-agent", "refinement-agent"]
        )
        self._platform = DirectivePlatform(platform_dir=self._platform_dir)
        self._smart_agent = SmartAgent()
        self._closed = False

    def __enter__(self) -> "UpgradeFlywheel":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._tmp_dir is not None:
            shutil.rmtree(self._tmp_dir, ignore_errors=True)
        self._platform = None
        self._smart_agent = None

    def run(self, max_cycles: int = 3) -> FlywheelReport:
        report = FlywheelReport(goal=self._goal, max_cycles=max_cycles)

        for cycle_number in range(1, max_cycles + 1):
            cycle = FlywheelCycleResult(cycle_number=cycle_number)
            cycle.observation = self._observe()
            cycle.reasoning = self._reason(cycle.observation, cycle_number)
            cycle.action = self._act(cycle.reasoning)
            cycle.discovery_synthesis = self._discover_and_synthesize()
            cycle.verification = self._verify(cycle.observation, cycle.action)
            cycle.ended_at = time.time()
            report.cycles.append(cycle)

            if (
                cycle.verification.passed
                and not cycle.verification.coverage_is_estimate
                and cycle.observation.capability_gaps == 0
                and cycle.verification.coverage_after >= _CONVERGENCE_COVERAGE_THRESHOLD
            ):
                report.converged = True
                break

        return report

    def _discover_and_synthesize(self) -> dict:
        from barrot_agent.science.repo_evaluator import (
            RepoDiscoveryEvaluator,
            run_continuous_discovery_cycle,
        )

        if self._dry_run:
            evaluator = RepoDiscoveryEvaluator(workspace=self._workspace)
            experiments, scanned = evaluator.discover_experiments(exclude_resolved=True)
            score, topics = evaluator.cross_corroborate(experiments)
            return {
                "mode": "dry_run_scan",
                "modules_scanned": scanned,
                "experiments_discovered": len(experiments),
                "corroboration_score": score,
                "cross_corroborated_topics": topics,
                "next_queued_signature": experiments[0].signature if experiments else None,
            }
        return run_continuous_discovery_cycle(
            workspace=self._workspace,
            n_trials=self._discovery_trials,
        )

    def _observe(self) -> ObservationResult:
        # The flywheel re-runs the same observation each cycle. That is an
        # internal repetition, not a new inbound request, so it must not be
        # refused as duplicate work by the intake boundary.
        events = list(self._smart_agent.run(self._goal, admit_request=False))
        infra = build_reconfiguration_report(
            dry_run=self._dry_run,
            registry_path=self._platform_dir / "mcp_registry.json",
        )
        return ObservationResult(
            capability_gaps=len(infra.gaps),
            proposed_servers=len(infra.proposals),
            estimated_coverage_gain=infra.estimated_coverage_gain,
            smart_agent_events=len(events),
            goal_used=self._goal,
        )

    def _reason(self, observation: ObservationResult, cycle_number: int) -> ReasoningResult:
        improvements: list[str] = []

        if observation.capability_gaps > 0:
            improvements.append(
                f"Prioritize closure of {observation.capability_gaps} infrastructure capability gaps."
            )
        if observation.proposed_servers > 0:
            improvements.append(
                f"Evaluate promotion of {observation.proposed_servers} candidate MCP servers."
            )
        if not improvements:
            improvements.append("Maintain current architecture and continue monitoring.")

        directive_session_id: str | None = None
        directive_message_count = 0
        if self._agent_ids:
            directive = self._platform.issue_directive(
                title=f"Upgrade Flywheel Cycle {cycle_number}",
                description="Review observations and suggest highest-impact refinements.",
                directive_type=DirectiveType.REFINE,
                agent_ids=self._agent_ids,
                human_author="Barrot",
            )
            session = self._platform.run_directive(directive.directive_id)
            directive_session_id = session.session_id
            directive_message_count = len(session.messages)
            # Extract actionable recommendations from agent responses so that
            # DirectivePlatform reasoning can actually influence the Act phase.
            agent_improvements = [
                msg.content
                for msg in session.messages
                if getattr(msg, "agent_id", None) and msg.content
            ]
            if agent_improvements:
                improvements = agent_improvements

        return ReasoningResult(
            improvements=improvements,
            directive_session_id=directive_session_id,
            directive_message_count=directive_message_count,
        )

    def _act(self, reasoning: ReasoningResult) -> ActionResult:
        notes: list[str] = []
        dispatched: list[str] = []
        if self._dry_run:
            notes.append("Dry-run mode: recommendations were not dispatched or applied.")
        else:
            for improvement in reasoning.improvements:
                try:
                    directive = self._platform.issue_directive(
                        title="Request improvement execution",
                        description=improvement,
                        directive_type=DirectiveType.REFINE,
                        agent_ids=self._agent_ids,
                        human_author="Barrot",
                    )
                    self._platform.run_directive(directive.directive_id)
                    dispatched.append(improvement)
                except Exception as exc:  # noqa: BLE001
                    notes.append(f"Dispatch failed for proposal: {exc}")
            notes.append(f"{len(dispatched)} of {len(reasoning.improvements)} proposals dispatched; none independently verified.")
        return ActionResult(
            proposed_improvements=list(reasoning.improvements),
            dispatched_improvements=dispatched,
            applied_improvements=[],
            verified_improvements=[],
            dry_run=self._dry_run,
            notes=notes,
        )
    def _verify(self, observation: ObservationResult, action: ActionResult) -> VerificationResult:
        infra = build_reconfiguration_report(
            dry_run=self._dry_run,
            registry_path=self._platform_dir / "mcp_registry.json",
        )
        total_targets = max(1, len(CAPABILITY_TARGETS))
        estimated_coverage = max(0.0, min(1.0, (total_targets - len(infra.gaps)) / total_targets))
        checks = [
            f"{'✅' if observation.smart_agent_events > 0 else '❌'} SmartAgent emitted events.",
            f"{'✅' if action.verified_improvements else '❌'} Independent change verification evidence recorded.",
            "❌ Actual post-change capability coverage is not measured; reported coverage is an estimate.",
        ]
        # A selected or dispatched directive is not proof of a code/configuration change.
        # No independent verifier is wired into this flywheel yet, so it cannot pass.
        return VerificationResult(
            passed=False,
            checks=checks,
            coverage_after=estimated_coverage,
            coverage_is_estimate=True,
        )
