"""Mission-facing adapter for the shared ambiguity layer.

Five co-equal missions, one assessment path. The bridge does not replace any
mission system and does not create a registry: it names the existing execution
path, asks the shared `CognitiveCycle` for an assessment, resolves the declared
symbol, and withholds a mission action when the disposition is not safe.

Two entry points:

* `guarded_run` runs a caller-supplied callable. It is the thin boundary used
  by tests and by callers that already hold the mission object.
* `run_mission` resolves the mission's declared execution path and runs the
  bounded adapter for that mission. It is the end-to-end path: assess, resolve,
  execute, record the outcome claim, and return the extracted assets.

Nothing here trades, publishes, or writes outside a caller-supplied workspace.
"""
from __future__ import annotations

import importlib
import importlib.util
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from .ambiguity import AmbiguityAssessment, Disposition
from .cycle import CognitiveCycle

REPO_ROOT = Path(__file__).resolve().parents[2]
SAFE_DISPOSITIONS = (Disposition.SAFE_TO_PROCEED, Disposition.REUSE_EXISTING)


class MissionInputError(ValueError):
    """A mission adapter was called without the bounded input it requires."""


@dataclass(frozen=True)
class MissionProfile:
    mission_id: str
    slug: str
    name: str
    execution_path: str
    required_inputs: tuple[str, ...]
    known_capabilities: tuple[str, ...]
    unavailable_reason: str = ""


MISSIONS: dict[str, MissionProfile] = {
    "M1": MissionProfile(
        mission_id="M1",
        slug="xrp_intelligence",
        name="XRP Intelligence and Prediction-Engine Mastery",
        execution_path="barrot_agent/trading/xrp_rotation.py:evaluate",
        required_inputs=("rotation plan", "stack size", "risk config"),
        known_capabilities=("xrp_rotation", "forecast_ledger"),
    ),
    "M2": MissionProfile(
        mission_id="M2",
        slug="audio_production",
        name="Professional Audio Production and Audio-Technology Engineering",
        execution_path="barrot_agent/creative/production.py:ProductionDirector.run",
        required_inputs=("workspace", "artist bible", "song blueprint", "delivery spec"),
        known_capabilities=("creative_production",),
    ),
    "M3": MissionProfile(
        mission_id="M3",
        slug="continuity",
        name="Long-Horizon Continuity, Memory and Capability Development",
        execution_path="barrot_agent/mem_palace.py:store_memory",
        required_inputs=("continuity source", "state digest", "active mission"),
        known_capabilities=("gist_memory", "mem_palace"),
    ),
    "M4": MissionProfile(
        mission_id="M4",
        slug="self_improvement",
        name="Recursive Self-Improvement (RSI) and AGI-Directed Capability Development",
        execution_path="scripts/transmute.py:transmute",
        required_inputs=("baseline metric", "target threshold", "rollback plan"),
        known_capabilities=("ambiguity_assessment", "calibration"),
        unavailable_reason=(
            "scripts/transmute.py now performs a non-destructive variant build-off "
            "(isolated copies, no deletion, write-back only with --apply). A build-off "
            "is not self-improvement: M4 stays blocked until measured improvement is "
            "shown through paired-snapshot evidence in barrot_agent/rsi/evidence.py, "
            "independently verified, and explicitly approved before any production change."
        ),
    ),
    "M5": MissionProfile(
        mission_id="M5",
        slug="transmutation",
        name="Transmutation - Skill Synthesis and Domain/Specialist Shifting",
        execution_path="barrot_agent/inbound/gate.py:transmute",
        required_inputs=("source domain", "target domain", "transfer method"),
        known_capabilities=("inbound_transmutation", "calibration"),
    ),
}


@dataclass(frozen=True)
class MissionOutcome:
    """The real result of one mission adapter plus the assets it produced."""

    result: object
    assets: tuple[str, ...]
    evidence: dict


@dataclass(frozen=True)
class MissionRun:
    """One guarded mission action and the assessment that allowed or withheld it."""

    mission_id: str
    assessment: AmbiguityAssessment
    executed: bool
    reason: str = ""
    result: object | None = None
    assets: tuple[str, ...] = ()
    outcome_claim_id: str | None = None
    execution_path: str = ""

    def to_dict(self) -> dict:
        return {
            "mission_id": self.mission_id,
            "assessment": self.assessment.to_dict(),
            "executed": self.executed,
            "reason": self.reason,
            "result_type": type(self.result).__name__ if self.result is not None else None,
            "assets": list(self.assets),
            "outcome_claim_id": self.outcome_claim_id,
            "execution_path": self.execution_path,
        }


def get_mission(mission_id: str) -> MissionProfile:
    try:
        return MISSIONS[mission_id]
    except KeyError as exc:
        raise KeyError(f"unknown mission: {mission_id}") from exc


def resolve_execution(profile: MissionProfile) -> Callable:
    """Resolve the declared `module:attribute` path, or fail closed.

    A profile that names a missing module or attribute is an implicit
    dependency, not a working integration. This function makes that visible
    before any mission action runs.
    """
    module_path, separator, attribute = profile.execution_path.partition(":")
    if not separator or not attribute:
        raise ValueError(
            f"mission {profile.mission_id} execution path is not module:attribute: "
            f"{profile.execution_path!r}"
        )
    if module_path.startswith("barrot_agent/"):
        module_name = module_path[:-3].replace("/", ".")
        module = importlib.import_module(module_name)
    else:
        path = REPO_ROOT / module_path
        if not path.is_file():
            raise FileNotFoundError(f"mission module not found: {module_path}")
        spec = importlib.util.spec_from_file_location(
            f"barrot_mission_{profile.mission_id}", path
        )
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load mission module: {module_path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    target = module
    for part in attribute.split("."):
        target = getattr(target, part, None)
        if target is None:
            raise AttributeError(
                f"mission {profile.mission_id} attribute not found: "
                f"{module_path}:{attribute}"
            )
    return target


# --------------------------------------------------------------- adapters
# Each adapter calls the mission's real code path with bounded input. No adapter
# starts a network call, places an order, or publishes anything.


def _adapter_m1(inputs: dict) -> MissionOutcome:
    from ..trading.xrp_rotation import RotationPlan, evaluate

    plan = inputs.get("plan")
    if not isinstance(plan, RotationPlan):
        raise MissionInputError("M1 requires a RotationPlan under 'plan'")
    verdict = evaluate(
        plan,
        stack_xrp=float(inputs.get("stack_xrp", 1000.0)),
        trades_today=int(inputs.get("trades_today", 0)),
        available_xrp=inputs.get("available_xrp"),
    )
    return MissionOutcome(
        result=verdict,
        assets=("rotation_verdict", "risk_breakdown"),
        evidence={
            "approved": verdict.approved,
            "reasons": list(verdict.reasons),
            "risk_pct": verdict.risk_pct,
            "xrp_at_risk": verdict.xrp_at_risk,
        },
    )


def _adapter_m2(inputs: dict) -> MissionOutcome:
    from ..creative.production import ProductionDirector

    workspace = inputs.get("workspace")
    if not workspace:
        raise MissionInputError("M2 requires a bounded 'workspace' directory")
    record = ProductionDirector(workspace).run()
    return MissionOutcome(
        result=record,
        assets=("production_checkpoints", "completion_gate"),
        evidence={
            "status": record.status,
            "checkpoints": len(record.checkpoints),
            "completion_satisfied": record.completion_gate.get("satisfied"),
        },
    )


def _adapter_m3(inputs: dict) -> MissionOutcome:
    from .. import mem_palace

    required = ("wing", "room", "hall", "content", "root")
    missing = [name for name in required if not inputs.get(name)]
    if missing:
        raise MissionInputError(f"M3 requires {', '.join(missing)}")
    path = mem_palace.store_memory(
        inputs["wing"],
        inputs["room"],
        inputs["hall"],
        inputs["content"],
        root=inputs["root"],
    )
    return MissionOutcome(
        result=path,
        assets=("memory_anchor", "provenance_path"),
        evidence={"path": str(path), "hall": inputs["hall"]},
    )


def _adapter_m4(inputs: dict) -> MissionOutcome:
    profile = MISSIONS["M4"]
    evaluate = resolve_execution(profile)
    target = inputs.get("target")
    tests = inputs.get("tests")
    if not target or not tests:
        raise MissionInputError("M4 requires 'target' and 'tests' paths")
    result = evaluate(
        Path(target),
        Path(inputs.get("cwd", REPO_ROOT)),
        str(inputs.get("runner", "pytest")),
        [Path(item) for item in tests],
        repeats=int(inputs.get("repeats", 1)),
    )
    return MissionOutcome(
        result=result,
        assets=("transmute_metrics", "test_rate"),
        evidence={
            "compile_ok": result.get("compile_ok"),
            "score": result.get("score"),
            "tests": result.get("tests"),
        },
    )


def _adapter_m5(inputs: dict) -> MissionOutcome:
    from ..inbound import gate

    text = inputs.get("text")
    if not text:
        raise MissionInputError("M5 requires the instruction under 'text'")
    result = gate.transmute(str(text))
    return MissionOutcome(
        result=result,
        assets=("contract_gaps", "acceptance_evidence"),
        evidence={
            "requirement": result.requirement,
            "gaps": list(result.gaps),
            "conflicts": list(result.conflicts),
        },
    )


ADAPTERS: dict[str, Callable[[dict], MissionOutcome]] = {
    "M1": _adapter_m1,
    "M2": _adapter_m2,
    "M3": _adapter_m3,
    "M4": _adapter_m4,
    "M5": _adapter_m5,
}


# --------------------------------------------------------------- assessment


def assess_mission(
    mission_id: str,
    instruction: str,
    *,
    cycle: CognitiveCycle | None = None,
    discover: bool = True,
    **kwargs,
) -> tuple[CognitiveCycle, AmbiguityAssessment]:
    """Assess one mission instruction through the shared cycle.

    Explicit gaps, interpretations, conflicts, and assets supplied by the caller
    are preserved. Discovery fills gaps only when the caller supplied none.
    """
    profile = get_mission(mission_id)
    cycle = cycle or CognitiveCycle()
    kwargs.setdefault("known_capabilities", profile.known_capabilities)
    assessment = cycle.consider_ambiguity(
        instruction,
        provenance=f"mission:{profile.mission_id}:{profile.slug}",
        discover=discover,
        **kwargs,
    )
    return cycle, assessment


def guarded_run(
    mission_id: str,
    instruction: str,
    action: Callable[[], object],
    *,
    cycle: CognitiveCycle | None = None,
    discover: bool = True,
    require_safe: bool = True,
    **kwargs,
) -> MissionRun:
    """Run a caller-supplied mission action only when the disposition is safe.

    `preserve_and_compare` and `needs_clarification` withhold the action when
    `require_safe` is true. The assessment is always recorded.
    """
    cycle, assessment = assess_mission(
        mission_id, instruction, cycle=cycle, discover=discover, **kwargs
    )
    if require_safe and assessment.disposition not in SAFE_DISPOSITIONS:
        return MissionRun(
            mission_id=mission_id,
            assessment=assessment,
            executed=False,
            reason=(
                f"withheld: disposition {assessment.disposition.value} "
                "is not safe for an irreversible action"
            ),
            execution_path=get_mission(mission_id).execution_path,
        )
    result = action()
    return MissionRun(
        mission_id=mission_id,
        assessment=assessment,
        executed=True,
        result=result,
        execution_path=get_mission(mission_id).execution_path,
    )


def run_mission(
    mission_id: str,
    instruction: str,
    *,
    inputs: dict | None = None,
    cycle: CognitiveCycle | None = None,
    discover: bool = True,
    require_safe: bool = True,
    **kwargs,
) -> MissionRun:
    """Assess, resolve, execute, and record one bounded mission action.

    The declared execution path is resolved before the adapter runs, so a
    missing symbol is reported instead of silently skipped. A withheld or
    input-incomplete action is returned with `executed=False` and a reason.
    """
    profile = get_mission(mission_id)
    cycle, assessment = assess_mission(
        mission_id, instruction, cycle=cycle, discover=discover, **kwargs
    )
    if require_safe and assessment.disposition not in SAFE_DISPOSITIONS:
        return MissionRun(
            mission_id=mission_id,
            assessment=assessment,
            executed=False,
            reason=(
                f"withheld: disposition {assessment.disposition.value} "
                "is not safe for an irreversible action"
            ),
            execution_path=profile.execution_path,
        )
    try:
        resolve_execution(profile)
    except (FileNotFoundError, ImportError, AttributeError, ValueError) as exc:
        return MissionRun(
            mission_id=mission_id,
            assessment=assessment,
            executed=False,
            reason=f"execution path unresolved: {exc}",
            execution_path=profile.execution_path,
        )
    if profile.unavailable_reason:
        return MissionRun(
            mission_id=mission_id,
            assessment=assessment,
            executed=False,
            reason=profile.unavailable_reason,
            execution_path=profile.execution_path,
        )
    try:
        outcome = ADAPTERS[mission_id](dict(inputs or {}))
    except MissionInputError as exc:
        return MissionRun(
            mission_id=mission_id,
            assessment=assessment,
            executed=False,
            reason=f"input incomplete: {exc}",
            execution_path=profile.execution_path,
        )
    claim = cycle.observe(
        subject=f"mission:{mission_id}:run",
        predicate="executed",
        value={
            "execution_path": profile.execution_path,
            "result_type": type(outcome.result).__name__,
            "assets": list(outcome.assets),
            "evidence": outcome.evidence,
        },
        confidence=1.0,
        provenance=f"mission:{mission_id}:{profile.slug}:runtime",
    )
    return MissionRun(
        mission_id=mission_id,
        assessment=assessment,
        executed=True,
        result=outcome.result,
        assets=outcome.assets,
        outcome_claim_id=claim.claim_id,
        execution_path=profile.execution_path,
    )


def compound_runs(
    cycle: CognitiveCycle,
    runs: list[MissionRun],
    *,
    provenance: str = "mission:compound",
):
    """Compound the assessments and the assets extracted by real runs.

    The existing `compound_assessments` path is reused. Each assessment keeps
    its own ambiguity id; only the asset list is extended with what the run
    actually produced.
    """
    pairs = []
    for run in runs:
        merged = replace(
            run.assessment,
            assets=tuple(dict.fromkeys(run.assessment.assets + run.assets)),
        )
        pairs.append((run.mission_id, merged))
    return cycle.compound_ambiguities(pairs, provenance=provenance)
