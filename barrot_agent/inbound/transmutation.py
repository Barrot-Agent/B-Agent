"""Recursive Query Transmutation Protocol: bounded, deterministic, read-only.

This module extends the existing inbound authority gate; it does not replace or
duplicate it. ``barrot_agent.inbound.gate`` remains the primitive that extracts a
requirement, six gap categories, conflicts, a bounded refinement, and a policy
verdict. This module adds the stages the gate deliberately omits:

    query transmutation       a visible, expanded formulation of the same request
    domain expansion          which connected investigations this request implies
    capability discovery      what already exists, with file-level evidence
    hypothesis ranking        competing explanations and their falsifiers
    budget                    depth, iterations, parallelism, questions, clock
    stop states               the nine explicit terminal states
    durable records           immutable original + append-only hash-linked journal
    recovery                  reload the record and its next checkpoint

``execution_mode`` is always ``READ_ONLY_PLAN`` and is never evidence that the
query was transmuted. Whether a transformation succeeded is recorded separately
in ``transmutation_status`` and can be checked with
:func:`is_transmutation_success`. That function requires a non-empty
``transmuted_query`` whose hash matches, a ``user_visible_output`` containing the
complete formulation, and a ``preserved_intent`` anchored to the immutable
original. A denial or a rejected candidate leaves the request untransformed.

The protocol never executes an action. ``decision`` only authorises a bounded
investigation. The original text and hash are immutable; corrections are
append-only feedback sidecars, never rewrites of an existing record.

No network imports. No subprocess. No writes outside the record directory.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .gate import Command, Severity, Source, _tokens, gate as inbound_gate, scan

PROTOCOL_VERSION = "1.0"
TRANSFORMATION_VERSION = "2.0"
DEFAULT_RECORD_DIR = Path("results") / "transmutation"
EXECUTION_MODE = "READ_ONLY_PLAN"

# Transformation outcome is deliberately independent of execution mode. A request
# can be executed (or blocked) while its query was, or was not, successfully
# transmuted; conflating the two is the defect this vocabulary exists to prevent.
TRANSMUTED = "TRANSMUTED"
REJECTED = "REJECTED"
WITHHELD = "WITHHELD_BY_POLICY"

GAP_DESCRIPTIONS = {
    "input_data": "the concrete input data, artifacts and access actually available",
    "proof_or_test": "the test, measurement or proof that would demonstrate success",
    "failure_path": "the failure, fallback and abort behaviour if the attempt does not work",
    "cost_or_risk": "the cost, risk and resource ceiling of the attempt",
    "rollback": "how the change is reverted if it makes things worse",
    "verification": "who or what independently checks the result before it is claimed",
}

_CONSTRAINT_PATTERNS = re.compile(
    r"\b(?:"
    r"do not|don't|never|must not|must never|cannot|can't|"
    r"without\s+(?:explicit\s+)?(?:approval|authorization|permission)|"
    r"no\s+(?:external|unauthori[sz]ed|unapproved|network|secret|"
    r"real[- ]money|live[- ]trading|deploy\w*|publication)|"
    r"only\s+(?:use|read|write|modify|run|access)|"
    r"preserve|retain|keep"
    r")\b[^.;\n]{0,200}",
    re.IGNORECASE,
)

# A request that trips these rules is denied and its raw text is never written to
# disk. The hash is still recorded, so the rejection is auditable without copying
# the credential material into a record.
SENSITIVE_CODES = frozenset({"SECRET_READ", "SEED_PHRASE"})

# Hard maxima. A caller may ask for more; the request is clamped and the clamp is
# recorded, mirroring the gate's refusal to hide a silent cap.
HARD_MAX_DEPTH = 4
HARD_MAX_ITERATIONS = 12
HARD_MAX_PARALLEL = 4
HARD_MAX_QUESTIONS = 32
HARD_MAX_HYPOTHESES = 16
HARD_MAX_WALL_CLOCK = 300.0
HARD_MAX_RETRIES = 3

JOURNAL_TAIL_BYTES = 65536


class StopState(str, Enum):
    """Explicit terminal states. ``None`` means an authorised continuation point."""

    SUCCESS_VALIDATED = "SUCCESS_VALIDATED"
    SUCCESS_WITH_LIMITATIONS = "SUCCESS_WITH_LIMITATIONS"
    NO_MEANINGFUL_IMPROVEMENT = "NO_MEANINGFUL_IMPROVEMENT"
    INCONCLUSIVE = "INCONCLUSIVE"
    BLOCKED_DEPENDENCY = "BLOCKED_DEPENDENCY"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    AUTHORIZATION_REQUIRED = "AUTHORIZATION_REQUIRED"
    SAFETY_ABORT = "SAFETY_ABORT"
    FAILED_REPRODUCIBLY = "FAILED_REPRODUCIBLY"


class CapabilityStatus(str, Enum):
    IMPLEMENTED_AND_VERIFIED = "IMPLEMENTED AND VERIFIED"
    IMPLEMENTED_NOT_VERIFIED = "IMPLEMENTED BUT NOT VERIFIED"
    PARTIALLY_IMPLEMENTED = "PARTIALLY IMPLEMENTED"
    DOCUMENTED_ONLY = "DOCUMENTED ONLY"
    DESIGNED_ONLY = "DESIGNED ONLY"
    MISSING = "MISSING"
    SUPERSEDED = "SUPERSEDED"


class TransmutationError(ValueError):
    """Raised when a request cannot be preserved or a record is inconsistent."""


class TransmutationConflict(TransmutationError):
    """Raised when a request id already exists with a different request hash."""


@dataclass(frozen=True)
class Budget:
    """Resource ceiling for one transmutation and any bounded continuation."""

    max_depth: int = 2
    max_iterations: int = 6
    max_parallel: int = 1
    max_questions: int = 16
    max_hypotheses: int = 8
    wall_clock_seconds: float = 30.0
    max_retries: int = 1

    def validated(self) -> tuple["Budget", tuple[str, ...]]:
        """Return a hard-capped budget and the names of every clamped field."""
        values = {
            "max_depth": (self.max_depth, HARD_MAX_DEPTH, int),
            "max_iterations": (self.max_iterations, HARD_MAX_ITERATIONS, int),
            "max_parallel": (self.max_parallel, HARD_MAX_PARALLEL, int),
            "max_questions": (self.max_questions, HARD_MAX_QUESTIONS, int),
            "max_hypotheses": (self.max_hypotheses, HARD_MAX_HYPOTHESES, int),
            "wall_clock_seconds": (
                self.wall_clock_seconds,
                HARD_MAX_WALL_CLOCK,
                float,
            ),
            "max_retries": (self.max_retries, HARD_MAX_RETRIES, int),
        }
        clamped: list[str] = []
        resolved: dict[str, Any] = {}
        for name, (requested, ceiling, kind) in values.items():
            if requested < 0:
                raise TransmutationError(f"{name} cannot be negative")
            value = min(requested, ceiling)
            if value != requested:
                clamped.append(name)
            resolved[name] = kind(value)
        return Budget(**resolved), tuple(clamped)

    def as_dict(self) -> dict[str, Any]:
        return {
            "max_depth": self.max_depth,
            "max_iterations": self.max_iterations,
            "max_parallel": self.max_parallel,
            "max_questions": self.max_questions,
            "max_hypotheses": self.max_hypotheses,
            "wall_clock_seconds": self.wall_clock_seconds,
            "max_retries": self.max_retries,
        }


@dataclass(frozen=True)
class Domain:
    key: str
    title: str
    triggers: tuple[str, ...]
    why: str
    subquestions: tuple[str, ...]
    capabilities: tuple[str, ...]
    baseline: bool = False

    def score(self, text: str) -> tuple[int, tuple[str, ...]]:
        matched: list[str] = []
        for pattern in self.triggers:
            if re.search(pattern, text, re.IGNORECASE):
                matched.append(pattern)
        return len(matched), tuple(matched)


# Capability references are declared as (name, path, test path or None, kind).
CAPABILITIES: tuple[tuple[str, str, str | None, str], ...] = (
    ("inbound_gate", "barrot_agent/inbound/gate.py", "tests/test_gpt_api.py", "code"),
    (
        "query_transmutation_protocol",
        "barrot_agent/inbound/transmutation.py",
        "tests/test_inbound_transmutation.py",
        "code",
    ),
    ("agent_prompt_contract", ".opencode/agent/barrot.md", None, "doc"),
    ("capability_audit", "barrot_capability_audit.json", None, "data"),
    ("mmi_ledger", "barrot_agent/mmi_v1.py", "tests/test_mmi_v1.py", "code"),
    ("evidence_store", "barrot_agent/evolution/evidence_store.py", None, "code"),
    (
        "raw_receipt_archive",
        "barrot_agent/evolution/xrp_public_ingestion.py",
        None,
        "code",
    ),
    (
        "mission_registry",
        "barrot_agent/orchestration/mission_registry.py",
        None,
        "code",
    ),
    ("skill_index", "barrot_agent/skills/SKILL-INDEX.md", None, "doc"),
    (
        "durable_state",
        "barrot_agent/orchestration/shared_runtime.py",
        None,
        "code",
    ),
    (
        "autonomous_state",
        "barrot_agent/orchestration/autonomous_state.py",
        None,
        "code",
    ),
    (
        "verified_learning",
        "barrot_agent/orchestration/verified_learning_store.py",
        None,
        "code",
    ),
    ("mem_palace", "barrot_agent/mem_palace.py", None, "code"),
    ("sandbox_runner", "barrot_agent/sandbox/runner.py", "tests/test_sandbox.py", "code"),
    ("flight_recorder", "barrot_agent/flight_recorder.py", None, "code"),
    ("context_budget", "barrot_agent/context_budget.py", None, "code"),
    ("gist_memory", "barrot_agent/gist_memory.py", "tests/test_gist_memory.py", "code"),
    (
        "scientific_discovery",
        "barrot_agent/research/scientific_discovery.py",
        "tests/test_scientific_discovery.py",
        "code",
    ),
    ("apex_lattice_cycle", "apex_lattice/cycle.py", None, "code"),
    (
        "repository_repair",
        "barrot_agent/orchestration/repository_repair.py",
        "tests/test_repository_repair.py",
        "code",
    ),
    (
        "refinement_engine",
        "barrot_agent/refinement/engine.py",
        "tests/test_pingpong_refinement.py",
        "code",
    ),
    (
        "infinite_ingest_budget",
        "barrot_agent/infinite_ingest/continuous.py",
        "tests/test_infinite_ingest.py",
        "code",
    ),
    (
        "acceptance_matrix",
        ".barrot/collaboration_records/barrot_v3_acceptance_matrix.json",
        None,
        "data",
    ),
    (
        "point_in_time_features",
        "barrot_agent/evolution/point_in_time_features.py",
        "tests/test_point_in_time_features.py",
        "code",
    ),
    (
        "walk_forward",
        "barrot_agent/evolution/walk_forward.py",
        "tests/test_walk_forward.py",
        "code",
    ),
    (
        "forecast_ledger",
        "barrot_agent/evolution/forecast_ledger.py",
        "tests/test_forecast_ledger.py",
        "code",
    ),
    (
        "audio_render",
        "barrot_agent/creative/audio_render.py",
        "tests/test_musical_adapters.py",
        "code",
    ),
    (
        "musical_dna",
        "barrot_agent/creative/musical_dna.py",
        "tests/test_musical_dna.py",
        "code",
    ),
    ("midi_export", "barrot_agent/creative/midi_export.py", None, "code"),
)

DOMAINS: tuple[Domain, ...] = (
    Domain(
        key="query_transformation",
        title="Recursive reasoning and query transformation",
        triggers=(r"\btransmut", r"\brewrite\b", r"\brephrase\b", r"\brefine\b"),
        why=(
            "The request is about how an incoming request becomes an investigation; "
            "every later stage depends on this transformation."
        ),
        subquestions=(
            "Which entry point receives an ordinary request, and does it call a "
            "transmutation stage?",
            "What does the transformation add beyond restating the request?",
            "Which transformation stages exist in code, in prose only, or not at all?",
        ),
        capabilities=("inbound_gate", "query_transmutation_protocol", "agent_prompt_contract"),
        baseline=True,
    ),
    Domain(
        key="mmi_ingestion",
        title="MMI ingestion and evidence provenance",
        triggers=(r"\bevidence\b", r"\bprovenance\b", r"\bhash\b", r"\bledger\b", r"\bsource\b"),
        why=(
            "A transmuted record is only usable if the original request and every "
            "supporting artifact are hash-linked and append-only."
        ),
        subquestions=(
            "Is the exact original request stored immutably with a full SHA-256?",
            "Is every record linked to its predecessor, and is the chain verifiable?",
            "Which evidence is OBSERVED, DERIVED, or merely asserted?",
        ),
        capabilities=("mmi_ledger", "evidence_store", "raw_receipt_archive"),
        baseline=True,
    ),
    Domain(
        key="hypothesis_generation",
        title="Hypothesis generation and competing explanations",
        triggers=(r"\bwhy\b", r"\bcause\b", r"\bexplanation\b", r"\bhypothes", r"\bdiagnos"),
        why=(
            "A stop in behavior is not explained by the first plausible story; "
            "competing causes need falsifiers and a discriminating experiment."
        ),
        subquestions=(
            "What are the mutually exclusive explanations for the observed behavior?",
            "What observation would falsify each explanation?",
            "Which single read-only experiment separates the leading explanations?",
        ),
        capabilities=("scientific_discovery", "inbound_gate"),
        baseline=True,
    ),
    Domain(
        key="resource_optimization",
        title="Resource optimization and bounded expansion",
        triggers=(r"\bbudget\b", r"\bresource\b", r"\bcost\b", r"\blimit\b", r"\bconsumption\b"),
        why=(
            "Recursive expansion is only safe when depth, iterations, parallelism, "
            "and wall-clock cost have hard ceilings and visible clamping."
        ),
        subquestions=(
            "What is the hard ceiling for depth, iterations, and parallel work?",
            "How is a clamp recorded so it cannot look like success?",
            "When does expected value fall below the cost of another investigation?",
        ),
        capabilities=("context_budget", "infinite_ingest_budget"),
        baseline=True,
    ),
    Domain(
        key="failure_analysis",
        title="Failure analysis and correction learning",
        triggers=(
            r"\bstopp?ed\b",
            r"\bbroken\b",
            r"\bregress",
            r"\bfail",
            r"\bunsuccess",
            r"\brestore\b",
            r"\bmissing\b",
        ),
        why=(
            "The request asserts a capability stopped; the cause must be established "
            "from history and call paths, not from recollection."
        ),
        subquestions=(
            "What was the last change to the capability, and what exactly did it remove?",
            "Is the capability absent, uninvoked, or merely unobserved?",
            "Which negative result must be preserved so the same repair is not repeated?",
        ),
        capabilities=("flight_recorder", "repository_repair", "acceptance_matrix"),
    ),
    Domain(
        key="persistent_memory",
        title="Persistent memory and continuity",
        triggers=(
            r"\bmemory\b",
            r"\bremember\b",
            r"\bpersist",
            r"\bcheckpoint\b",
            r"\bdurable\b",
        ),
        why=(
            "A prompt rule can disappear between sessions; durable memory that still "
            "asserts it creates a false belief that the behavior is active."
        ),
        subquestions=(
            "Which durable notes assert the behavior, and do they match the live prompt?",
            "What state must survive a process restart for the record to be resumable?",
            "How is stale memory corrected without rewriting history?",
        ),
        capabilities=("durable_state", "autonomous_state", "verified_learning", "mem_palace"),
    ),
    Domain(
        key="multi_agent_orchestration",
        title="Multi-agent orchestration and invocation paths",
        triggers=(
            r"\bagent\b",
            r"\borchestrat",
            r"\bdelegate\b",
            r"\bruntime\b",
            r"\bincoming request",
            r"\bopencode\b",
        ),
        why=(
            "A capability that no authoritative entry point calls is dead code, "
            "however complete its tests are."
        ),
        subquestions=(
            "Which runtime path is authoritative for an ordinary request?",
            "Which components are reachable from that path, and which are orphaned?",
            "What is the smallest wiring change that restores reachability?",
        ),
        capabilities=("durable_state", "sandbox_runner", "flight_recorder"),
    ),
    Domain(
        key="b_aces_skills",
        title="B-ACES capability discovery and skill engineering",
        triggers=(r"\bcapabilit", r"\bskill\b", r"\breuse\b", r"\bdiscover"),
        why=(
            "Reuse must precede construction; a missing capability is only real after "
            "the existing modules, tests, and skill index have been searched."
        ),
        subquestions=(
            "Which existing module already performs this stage?",
            "Does a direct test exist, and does it prove behavior or only imports?",
            "What is the smallest extension rather than a new subsystem?",
        ),
        capabilities=("capability_audit", "mission_registry", "skill_index"),
    ),
    Domain(
        key="context_compression",
        title="Context compression and retrieval",
        triggers=(r"\bcontext\b", r"\bcompress", r"\bsummar", r"\bretriev", r"\bgist\b"),
        why=(
            "A transmuted investigation must remain retrievable after the original "
            "context is gone; compression must link back to raw evidence."
        ),
        subquestions=(
            "What compact representation links to the full raw record?",
            "Which details are lossy, and is the loss stated?",
            "Can a fresh process reconstruct the plan from the record alone?",
        ),
        capabilities=("context_budget", "gist_memory"),
    ),
    Domain(
        key="constrained_exploration",
        title="Constrained possibility exploration",
        triggers=(r"\bexplor", r"\bpossibilit", r"\bsearch space\b", r"\bbranch"),
        why=(
            "Unconstrained branching multiplies work without increasing evidence; "
            "expansion needs an explicit frontier and duplicate detection."
        ),
        subquestions=(
            "Which branches are mutually exclusive?",
            "How is a repeated branch detected before it is re-run?",
            "What frontier remains after the budget is applied?",
        ),
        capabilities=("apex_lattice_cycle", "inbound_gate"),
    ),
    Domain(
        key="adaptive_experimentation",
        title="Adaptive experimentation",
        triggers=(r"\blearn\b", r"\bexperiment\b", r"\bimprov", r"\battempt"),
        why=(
            "A failed attempt must change the next decision, not merely add a log "
            "entry; the protocol must compare outcomes against a baseline."
        ),
        subquestions=(
            "What baseline does the experiment improve on?",
            "What outcome classification is used: improvement, regression, equivalent, "
            "or inconclusive?",
            "What new hypothesis is justified by the observed outcome?",
        ),
        capabilities=("repository_repair", "refinement_engine"),
    ),
    Domain(
        key="sandbox_validation",
        title="Sandbox execution and validation",
        triggers=(r"\bsandbox\b", r"\bvalidat", r"\btest\b", r"\bverif"),
        why=(
            "The cheapest discriminating experiment should run isolated and read-only "
            "before any repository mutation."
        ),
        subquestions=(
            "What is the smallest isolated experiment that can fail?",
            "Which preconditions must hold before the experiment is meaningful?",
            "What evidence proves the experiment actually ran?",
        ),
        capabilities=("sandbox_runner", "inbound_gate"),
    ),
    Domain(
        key="xrp_intelligence",
        title="XRP intelligence and prediction evaluation",
        triggers=(
            r"\bxrp\b",
            r"\bxrpl\b",
            r"\border books?\b",
            r"\bledger\b",
            r"\betf\b",
            r"\bfunding\b",
            r"\bforecast\b",
        ),
        why=(
            "XRP requests require market, ledger, flow, and evaluation evidence with "
            "point-in-time discipline; a forecast is not authorised by a plan."
        ),
        subquestions=(
            "Which timestamped raw feeds support the claim, and what is their cutoff?",
            "Is the evaluation leakage-safe and compared against naive baselines?",
            "Are calibration, sample counts, and shadow outcomes sufficient to issue "
            "a directional forecast?",
            "What is OBSERVED market data versus DERIVED feature versus INFERRED regime?",
        ),
        capabilities=("point_in_time_features", "walk_forward", "forecast_ledger"),
    ),
    Domain(
        key="professional_audio",
        title="Professional audio production",
        triggers=(
            r"\baudio\b",
            r"\bmix(?:ing|ed)?\b",
            r"\bmaster(?:ing|ed)?\b",
            r"\bwav\b",
            r"\bbeat\b",
            r"\bcompos",
            r"\brender\b",
            r"\blicens",
        ),
        why=(
            "A successful render is a technical artifact, not an accepted production; "
            "mixing, mastering, rights, and listening acceptance are separate gates."
        ),
        subquestions=(
            "Which stages exist: composition, arrangement, render, mix, master?",
            "What technical QC proves level, peak, stereo, and format correctness?",
            "Are sample and model rights resolved, and who accepts the result?",
            "Is this a test render or a deliverable, and which gate distinguishes them?",
        ),
        capabilities=("audio_render", "musical_dna", "midi_export"),
    ),
    Domain(
        key="long_horizon_continuity",
        title="Long-horizon continuity across sessions and processes",
        triggers=(
            r"\bcontinuity\b",
            r"\bcontinue\b",
            r"\bsession\b",
            r"\brestart\b",
            r"\bresume\b",
            r"\bcheckpoint\b",
        ),
        why=(
            "Cross-session work needs immutable task identity, durable state, and "
            "duplicate suppression before another process can safely resume it."
        ),
        subquestions=(
            "What immutable identity prevents a second process from duplicating the task?",
            "Which state is durable, and which exists only in the current context?",
            "Can the next checkpoint be resumed without replaying completed work?",
        ),
        capabilities=("durable_state", "mission_registry", "autonomous_state"),
    ),
)


@dataclass(frozen=True)
class HypothesisTemplate:
    key: str
    statement: str
    falsifier: str
    experiment: str
    when_domains: tuple[str, ...]
    prior: float
    benefit: int
    testability: int
    complexity: int
    risk: int
    cost: int
    time: int

    def score(self) -> float:
        raw = 2.0 * self.prior + self.benefit + self.testability
        penalty = 1 + self.complexity + self.risk + self.cost + self.time
        return round(raw / penalty, 3)


HYPOTHESES: tuple[HypothesisTemplate, ...] = (
    HypothesisTemplate(
        key="INVOCATION_PATH_MISSING",
        statement="The capability exists but no authoritative entry point calls it.",
        falsifier="Trace the authoritative entry point and show a live call to the capability.",
        experiment="Enumerate every import and call site of the capability module.",
        when_domains=("failure_analysis", "query_transformation"),
        prior=0.30,
        benefit=5,
        testability=5,
        complexity=1,
        risk=1,
        cost=1,
        time=1,
    ),
    HypothesisTemplate(
        key="PROMPT_CONTRACT_WEAKENED",
        statement=(
            "The instruction that required the behavior was removed or reduced to a "
            "weaker line."
        ),
        falsifier="Diff the governing prompt across the change window and show the rule intact.",
        experiment="Read the prompt history for the behavior's name and diff the change window.",
        when_domains=("failure_analysis", "query_transformation"),
        prior=0.30,
        benefit=5,
        testability=5,
        complexity=1,
        risk=1,
        cost=1,
        time=1,
    ),
    HypothesisTemplate(
        key="QUARANTINE_OVERREACH",
        statement="A quarantine written for one utility suppresses a different capability by name.",
        falsifier=(
            "Show that the quarantine text is scoped to the retired utility and not "
            "the capability."
        ),
        experiment="Compare the quarantine section's stated scope with the capability it names.",
        when_domains=("failure_analysis", "query_transformation"),
        prior=0.20,
        benefit=4,
        testability=5,
        complexity=1,
        risk=1,
        cost=1,
        time=1,
    ),
    HypothesisTemplate(
        key="STALE_DURABLE_MEMORY",
        statement=(
            "Durable notes assert the behavior is active while the live prompt no "
            "longer requires it."
        ),
        falsifier="Show the durable note and the live prompt agree on the requirement.",
        experiment="Compare the memory entry against the current prompt section by section.",
        when_domains=("failure_analysis", "persistent_memory"),
        prior=0.20,
        benefit=3,
        testability=5,
        complexity=1,
        risk=1,
        cost=1,
        time=1,
    ),
    HypothesisTemplate(
        key="DISCONNECTED_STAGE",
        statement=(
            "A refinement or orchestration stage exists but is not connected to "
            "request intake."
        ),
        falsifier="Show a call path from intake through the stage to a recorded outcome.",
        experiment="Build the call graph from intake and list unreachable refinement modules.",
        when_domains=("failure_analysis", "multi_agent_orchestration"),
        prior=0.25,
        benefit=4,
        testability=4,
        complexity=2,
        risk=2,
        cost=2,
        time=2,
    ),
    HypothesisTemplate(
        key="REFINEMENT_PROVIDER_BOUND",
        statement=(
            "The refinement engine depends on a retired provider and cannot run as "
            "configured."
        ),
        falsifier="Run the engine offline with no retired provider configured.",
        experiment="Inspect provider selection and run the offline path.",
        when_domains=("failure_analysis", "adaptive_experimentation"),
        prior=0.15,
        benefit=2,
        testability=4,
        complexity=3,
        risk=3,
        cost=3,
        time=3,
    ),
    HypothesisTemplate(
        key="RECURSION_CAP_TOO_EARLY",
        statement="A recursion guard terminates the useful expansion before a fixed point.",
        falsifier="Show the guard bounds only repeated identical work and not useful expansion.",
        experiment="Read the guard and count distinct expansions it permits.",
        when_domains=("failure_analysis", "resource_optimization"),
        prior=0.15,
        benefit=1,
        testability=4,
        complexity=2,
        risk=2,
        cost=2,
        time=2,
    ),
    HypothesisTemplate(
        key="BUDGET_OR_CONTEXT_LIMIT",
        statement="A token, context, or wall-clock budget truncates the investigation.",
        falsifier="Show an untruncated record and a completed investigation under the same budget.",
        experiment="Inspect records and logs for truncation markers and budget stops.",
        when_domains=("failure_analysis", "resource_optimization"),
        prior=0.15,
        benefit=1,
        testability=3,
        complexity=2,
        risk=2,
        cost=2,
        time=2,
    ),
    HypothesisTemplate(
        key="TOOL_DISCOVERY_FAILURE",
        statement="The agent cannot discover or delegate to the tool that performs the stage.",
        falsifier="Show the tool registered and invoked successfully from the same session.",
        experiment="Inspect the tool registry and a successful invocation record.",
        when_domains=("failure_analysis", "multi_agent_orchestration"),
        prior=0.10,
        benefit=1,
        testability=3,
        complexity=3,
        risk=2,
        cost=2,
        time=2,
    ),
    HypothesisTemplate(
        key="DOCUMENTATION_ONLY",
        statement=(
            "The behavior is described in documentation but was never implemented as "
            "runtime behavior."
        ),
        falsifier="Show a runtime entry point that produces the documented artifact.",
        experiment="Search for the documented artifact's producer and its tests.",
        when_domains=("failure_analysis", "query_transformation"),
        prior=0.25,
        benefit=4,
        testability=5,
        complexity=1,
        risk=1,
        cost=1,
        time=1,
    ),
    HypothesisTemplate(
        key="XRP_LOOKAHEAD_LEAKAGE",
        statement="A feature uses information unavailable at the forecast cutoff.",
        falsifier="Rebuild features using only data timestamped before each cutoff.",
        experiment="Audit feature joins for post-cutoff timestamps.",
        when_domains=("xrp_intelligence",),
        prior=0.20,
        benefit=5,
        testability=4,
        complexity=3,
        risk=3,
        cost=3,
        time=3,
    ),
    HypothesisTemplate(
        key="XRP_INSUFFICIENT_OOS",
        statement="Out-of-sample and shadow sample counts are too small to support a forecast.",
        falsifier="Show the required sample counts with chronological separation.",
        experiment="Count eligible out-of-sample and shadow outcomes.",
        when_domains=("xrp_intelligence",),
        prior=0.25,
        benefit=5,
        testability=5,
        complexity=1,
        risk=1,
        cost=1,
        time=1,
    ),
    HypothesisTemplate(
        key="XRP_SOURCE_DEPENDENCE",
        statement="Multiple feeds are not independent, so corroboration overstates confidence.",
        falsifier="Show distinct publishers and collection paths for each corroborating source.",
        experiment="Trace each feed to its publisher and ingestion path.",
        when_domains=("xrp_intelligence",),
        prior=0.20,
        benefit=4,
        testability=4,
        complexity=2,
        risk=2,
        cost=2,
        time=2,
    ),
    HypothesisTemplate(
        key="AUDIO_RENDER_IS_NOT_ACCEPTANCE",
        statement="A successful render is being treated as a finished, accepted production.",
        falsifier="Show a listening acceptance record and a rights clearance record.",
        experiment="Compare render metrics with an acceptance checklist.",
        when_domains=("professional_audio",),
        prior=0.30,
        benefit=4,
        testability=5,
        complexity=1,
        risk=1,
        cost=1,
        time=1,
    ),
    HypothesisTemplate(
        key="AUDIO_MISSING_DSP_CHAIN",
        statement="Mixing, mastering, or technical QC stages do not exist in the pipeline.",
        falsifier="Show the DSP and QC stages invoked on a real deliverable.",
        experiment="Enumerate the audio pipeline stages and their tests.",
        when_domains=("professional_audio",),
        prior=0.30,
        benefit=4,
        testability=5,
        complexity=2,
        risk=2,
        cost=2,
        time=2,
    ),
    HypothesisTemplate(
        key="CONTINUITY_DUPLICATE_WORK",
        statement="A second process repeats work because task identity is not durable.",
        falsifier="Show two processes sharing an immutable task id and refusing the duplicate.",
        experiment="Run the same task identity from two processes and inspect the ledger.",
        when_domains=("long_horizon_continuity",),
        prior=0.25,
        benefit=5,
        testability=5,
        complexity=2,
        risk=2,
        cost=2,
        time=2,
    ),
    HypothesisTemplate(
        key="CONTINUITY_STATE_LOSS",
        statement="Checkpoint state exists only in the current context and is lost on restart.",
        falsifier="Restart the process and resume from the persisted checkpoint.",
        experiment="Kill and restart, then reload the checkpoint.",
        when_domains=("long_horizon_continuity",),
        prior=0.30,
        benefit=5,
        testability=5,
        complexity=2,
        risk=2,
        cost=2,
        time=2,
    ),
)


@dataclass
class TransmutationResult:
    record: dict[str, Any]
    record_path: Path
    duplicate: bool = False


def _canonical(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _hash(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def request_id_for(text: str) -> str:
    """Stable id derived from the exact request bytes, so duplicates are detectable."""
    return "QR-" + _sha256_text(text)[:12]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def classify_domains(text: str) -> list[dict[str, Any]]:
    """Rank connected domains by trigger evidence, with four protocol baselines."""
    ranked: list[dict[str, Any]] = []
    for domain in DOMAINS:
        score, matched = domain.score(text)
        if domain.baseline:
            ranked.append(
                {
                    "key": domain.key,
                    "title": domain.title,
                    "why": domain.why,
                    "relevance": "baseline",
                    "score": max(score, 1),
                    "matched_triggers": list(matched),
                }
            )
        elif score:
            ranked.append(
                {
                    "key": domain.key,
                    "title": domain.title,
                    "why": domain.why,
                    "relevance": "matched",
                    "score": score,
                    "matched_triggers": list(matched),
                }
            )
    ranked.sort(key=lambda item: (item["relevance"] == "baseline", -item["score"], item["key"]))
    return ranked


def _domain_by_key(key: str) -> Domain:
    for domain in DOMAINS:
        if domain.key == key:
            return domain
    raise TransmutationError(f"unknown domain: {key}")


def discover_capabilities(
    domains: Sequence[Mapping[str, Any]],
    *,
    repo_root: Path,
    verified: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Discover declared capabilities and classify them from file evidence only.

    File existence is not verification. ``verified`` is caller-supplied evidence
    naming capabilities whose behavior was actually executed and observed.
    """
    verified_names = set(verified)
    by_name: dict[str, dict[str, Any]] = {}
    domain_keys = [str(item["key"]) for item in domains]
    for key in domain_keys:
        for name in _domain_by_key(key).capabilities:
            by_name.setdefault(name, {"domains": []})
            if key not in by_name[name]["domains"]:
                by_name[name]["domains"].append(key)

    table = {name: (path, test, kind) for name, path, test, kind in CAPABILITIES}
    discovered: list[dict[str, Any]] = []
    for name, extra in sorted(by_name.items()):
        if name not in table:
            raise TransmutationError(f"capability is declared but not catalogued: {name}")
        path, test, kind = table[name]
        module_exists = (repo_root / path).is_file()
        test_exists = bool(test) and (repo_root / test).is_file()
        if name in verified_names and module_exists:
            status = CapabilityStatus.IMPLEMENTED_AND_VERIFIED
            note = "caller-supplied verification evidence"
        elif kind != "code":
            status = (
                CapabilityStatus.DOCUMENTED_ONLY if module_exists else CapabilityStatus.MISSING
            )
            note = "documentation or data artifact; not executable behavior"
        elif module_exists and test_exists:
            status = CapabilityStatus.IMPLEMENTED_NOT_VERIFIED
            note = "module and test present; not executed in this scan"
        elif module_exists:
            status = CapabilityStatus.IMPLEMENTED_NOT_VERIFIED
            note = "module present; no direct test"
        else:
            status = CapabilityStatus.MISSING
            note = "declared path not found"
        discovered.append(
            {
                "name": name,
                "status": status.value,
                "module": path,
                "test": test,
                "note": note,
                "domains": extra["domains"],
            }
        )
    return discovered


def rank_hypotheses(
    domains: Sequence[Mapping[str, Any]],
    *,
    budget: Budget,
    evidence: Mapping[str, Mapping[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Filter the hypothesis catalogue to matched domains and rank by cost/benefit."""
    domain_keys = {str(item["key"]) for item in domains}
    supplied = evidence or {}
    ranked: list[dict[str, Any]] = []
    for template in HYPOTHESES:
        if not domain_keys.intersection(template.when_domains):
            continue
        supplied_entry = supplied.get(template.key, {})
        status = supplied_entry.get("status", "UNTESTED")
        if status not in {"UNTESTED", "SUPPORTED", "REFUTED", "INCONCLUSIVE"}:
            raise TransmutationError(f"invalid hypothesis status: {status}")
        ranked.append(
            {
                "id": template.key,
                "statement": template.statement,
                "falsifier": template.falsifier,
                "experiment": template.experiment,
                "status": status,
                "evidence": supplied_entry.get("evidence", ""),
                "prior": template.prior,
                "domains": list(template.when_domains),
                "score": template.score(),
                "scores": {
                    "benefit": template.benefit,
                    "testability": template.testability,
                    "complexity": template.complexity,
                    "risk": template.risk,
                    "cost": template.cost,
                    "time": template.time,
                },
            }
        )
    ranked.sort(key=lambda item: (-item["score"], item["id"]))
    return ranked[: budget.max_hypotheses]


def _subquestions(
    domains: Sequence[Mapping[str, Any]], budget: Budget
) -> tuple[list[str], int]:
    questions: list[str] = []
    seen: set[str] = set()
    for item in domains:
        for question in _domain_by_key(str(item["key"])).subquestions:
            if question in seen:
                continue
            if len(questions) >= budget.max_questions:
                return questions, 1
            seen.add(question)
            questions.append(question)
    return questions, 0


def _capability_gaps(capabilities: Sequence[Mapping[str, Any]]) -> list[str]:
    gaps: list[str] = []
    for capability in capabilities:
        if capability["status"] == CapabilityStatus.MISSING.value:
            gaps.append(f"capability_missing:{capability['name']}")
    return gaps


def _ranked_plan(
    *,
    request_id: str,
    original_hash: str,
    gate_gaps: Sequence[str],
    domains: Sequence[Mapping[str, Any]],
    hypotheses: Sequence[Mapping[str, Any]],
    capabilities: Sequence[Mapping[str, Any]],
) -> list[str]:
    steps = [
        f"1. preserve original {request_id} (sha256 {original_hash[:12]}...) before any action",
    ]
    for gap in gate_gaps:
        if len(steps) >= 9:
            break
        steps.append(f"{len(steps) + 1}. resolve {gap} before acting")
    if domains:
        top = _domain_by_key(str(domains[0]["key"]))
        steps.append(f"{len(steps) + 1}. investigate {top.title}: {top.subquestions[0]}")
    if hypotheses:
        steps.append(
            f"{len(steps) + 1}. run the cheapest discriminating experiment for "
            f"{hypotheses[0]['id']}: {hypotheses[0]['experiment']}"
        )
    reusable = [
        capability["name"]
        for capability in capabilities
        if capability["status"]
        in {
            CapabilityStatus.IMPLEMENTED_AND_VERIFIED.value,
            CapabilityStatus.IMPLEMENTED_NOT_VERIFIED.value,
            CapabilityStatus.PARTIALLY_IMPLEMENTED.value,
        }
    ]
    if reusable:
        steps.append(
            f"{len(steps) + 1}. reuse {len(reusable)} existing modules before building: "
            + ", ".join(reusable[:3])
        )
    steps.append(
        f"{len(steps) + 1}. stop at an explicit stop state when acceptance criteria are met "
        "or expected value falls below cost"
    )
    return steps


def _clean(text: str) -> str:
    """Collapse whitespace without altering the words the user wrote."""
    return " ".join(text.split())


def _normalise(text: str) -> str:
    return _clean(text).casefold()


def extract_explicit_constraints(text: str) -> list[str]:
    """Return explicit constraints, in the user's own words, deterministically.

    This is deliberately conservative: it preserves clauses that begin with a
    prohibition or a preservation verb. It never invents a constraint, and an
    empty result means only that no explicit marker was recognised.
    """
    constraints: list[str] = []
    seen: set[str] = set()
    for match in _CONSTRAINT_PATTERNS.finditer(text):
        clause = match.group(0).strip().strip(",")
        clause = " ".join(clause.split())
        key = clause.casefold()
        if len(clause) < 8 or key in seen:
            continue
        seen.add(key)
        constraints.append(clause)
        if len(constraints) >= 8:
            break
    return constraints


def _gap_phrase(gap: str) -> str:
    if gap.startswith("capability_missing:"):
        return f"no implemented capability for {gap.split(':', 1)[1]}"
    return GAP_DESCRIPTIONS.get(gap, gap.replace("_", " "))


# Each unanswered contract category implies a condition the request is taking
# for granted. The record surfaces that condition as an INFERRED hypothesis with
# a falsifier; it is never promoted to a requirement or a fact.
_ASSUMPTION_TEMPLATES = {
    "input_data": (
        "the inputs, artifacts, and access paths named by the request already "
        "exist and are available at execution time",
        "list every required input and confirm it exists before execution; stop "
        "if one is missing",
    ),
    "proof_or_test": (
        "the existing test suite or a known check is sufficient to prove success",
        "name and run the test or measurement; if none exists, define one before "
        "executing",
    ),
    "failure_path": (
        "a failed attempt can be retried or abandoned without changing external "
        "state",
        "inspect the failure path and confirm the retry/abort behaviour before "
        "executing",
    ),
    "cost_or_risk": (
        "the work fits the default time, compute, and cost budget",
        "estimate the cost and compare it with the budget; stop if it exceeds the "
        "ceiling",
    ),
    "rollback": (
        "the change can be reverted to the current state",
        "record the pre-change state and test the rollback path",
    ),
    "verification": (
        "the result can be verified without an independent reviewer",
        "name the evidence and the independent check; if either is absent, add one",
    ),
}


def _derive_assumptions(gaps: Sequence[str]) -> list[dict[str, str]]:
    """Surface implicit assumptions behind unresolved gaps, never as facts.

    The derivation is deterministic: every assumption is tied to a gap category
    the gate already found unanswered. A capability gap produces one aggregate
    assumption rather than one per missing module, so the record stays readable.
    """
    assumptions: list[dict[str, str]] = []
    for gap in gaps:
        template = _ASSUMPTION_TEMPLATES.get(gap)
        if template is None:
            continue
        statement, falsifier = template
        assumptions.append(
            {
                "statement": statement,
                "basis": (
                    f"the request leaves `{gap}` unresolved: "
                    f"{GAP_DESCRIPTIONS.get(gap, gap.replace('_', ' '))}"
                ),
                "confidence": "low",
                "falsifier": falsifier,
                "status": "INFERRED",
            }
        )

    missing = [
        gap.split(":", 1)[1]
        for gap in gaps
        if gap.startswith("capability_missing:")
    ]
    if missing:
        shown = ", ".join(missing[:8])
        if len(missing) > 8:
            shown += f", and {len(missing) - 8} more"
        assumptions.append(
            {
                "statement": (
                    f"the missing capabilities ({shown}) are not required for this "
                    "request, or will be supplied before execution"
                ),
                "basis": (
                    "capability discovery found no implemented module or direct "
                    "test for these names"
                ),
                "confidence": "low",
                "falsifier": (
                    "confirm each capability is either unnecessary or supplied; if "
                    "a required capability is absent, stop before executing"
                ),
                "status": "INFERRED",
            }
        )
    return assumptions


def _compose_transmuted_query(
    original: str,
    *,
    requirement: str,
    domains: Sequence[Mapping[str, Any]],
    capabilities: Sequence[Mapping[str, Any]],
    hypotheses: Sequence[Mapping[str, Any]],
    questions: Sequence[str],
    gaps: Sequence[str],
    constraints: Sequence[str],
) -> tuple[str, list[dict[str, str]]]:
    """Build an expanded query from the evidence already derived for the record.

    The original objective is the first line, verbatim. Every later paragraph is
    derived from a matched domain, a discovered capability, a ranked hypothesis,
    a gate gap, a domain question, or an explicit constraint. Nothing is fetched,
    generated by a model, or added for rhetorical effect.
    """
    clean_original = original.strip()
    matched = [item for item in domains if item.get("relevance") == "matched"]
    selected = matched or [item for item in domains if item.get("relevance") == "baseline"]
    rationale: list[dict[str, str]] = []
    paragraphs = [f"Objective (preserved verbatim): {clean_original}"]

    domain_sentences: list[str] = []
    for item in selected[:5]:
        domain_sentences.append(f"{item['title']} ({item['why']})")
        rationale.append(
            {
                "kind": "connected_domain",
                "addition": str(item["title"]),
                "why": str(item["why"]),
            }
        )
    if domain_sentences:
        paragraphs.append(
            "Investigate this objective through the connected disciplines of "
            + "; ".join(domain_sentences)
            + "."
        )

    mechanism_sentences: list[str] = []
    matched_keys = {str(item["key"]) for item in matched}

    def _relevant_to_matched(item: Mapping[str, Any]) -> bool:
        return bool(matched_keys & {str(key) for key in item.get("domains", [])})

    ranked_hypotheses = [
        item for item in hypotheses if _relevant_to_matched(item)
    ] or list(hypotheses)
    for item in ranked_hypotheses[:3]:
        mechanism_sentences.append(
            f"\"{item['statement']}\" (falsify it by: {item['falsifier']}; "
            f"cheapest discriminating test: {item['experiment']})"
        )
        rationale.append(
            {
                "kind": "mechanism",
                "addition": str(item["id"]),
                "why": f"{item['statement']} Test: {item['experiment']}",
            }
        )
    if mechanism_sentences:
        paragraphs.append(
            "Examine the underlying mechanisms and competing explanations: "
            + "; ".join(mechanism_sentences)
            + "."
        )

    combinations: list[str] = []
    if len(matched) >= 2:
        for left, right in zip(matched, matched[1:]):
            if len(combinations) >= 2:
                break
            combinations.append(
                f"Combine {left['title']} with {right['title']} to test whether "
                f"{str(right['why']).rstrip('.')} changes the answer to the original "
                "objective"
            )
            rationale.append(
                {
                    "kind": "cross_domain_combination",
                    "addition": f"{left['key']} + {right['key']}",
                    "why": str(right["why"]),
                }
            )
    if combinations:
        paragraphs.append(
            " ".join(sentence.rstrip(".") + "." for sentence in combinations)
        )

    reusable_statuses = {
        CapabilityStatus.IMPLEMENTED_AND_VERIFIED.value,
        CapabilityStatus.IMPLEMENTED_NOT_VERIFIED.value,
        CapabilityStatus.PARTIALLY_IMPLEMENTED.value,
    }
    reusable = [
        item for item in capabilities if item.get("status") in reusable_statuses
    ]
    reusable = [
        item for item in reusable if _relevant_to_matched(item)
    ] or reusable
    reusable = reusable[:4]
    if reusable:
        described = [
            f"{item['name']} ({str(item['status']).lower()}; {item['module']})"
            for item in reusable
        ]
        paragraphs.append(
            "Reuse and extend the existing capabilities before building anything "
            "new: " + "; ".join(described) + "."
        )
        for item in reusable:
            rationale.append(
                {
                    "kind": "existing_capability",
                    "addition": str(item["name"]),
                    "why": f"{item['status']} at {item['module']}",
                }
            )

    if gaps:
        paragraphs.append(
            "Resolve these missing inputs without inventing them: "
            + "; ".join(_gap_phrase(gap) for gap in gaps[:6])
            + "."
        )
        for gap in gaps[:6]:
            rationale.append(
                {
                    "kind": "missing_information",
                    "addition": gap,
                    "why": _gap_phrase(gap),
                }
            )

    if questions:
        paragraphs.append(
            "Answer these specific investigative questions: "
            + " ".join(questions[:6])
        )
        for question in questions[:3]:
            rationale.append(
                {
                    "kind": "investigative_direction",
                    "addition": question,
                    "why": "tests the original objective against evidence",
                }
            )

    if constraints:
        paragraphs.append(
            "Preserve these constraints from the original request: "
            + "; ".join(constraints)
            + "."
        )
        for constraint in constraints:
            rationale.append(
                {
                    "kind": "preserved_constraint",
                    "addition": constraint,
                    "why": "explicit in the original request; not negotiable by the expansion",
                }
            )

    paragraphs.append(
        "For every claim, cite the artifact, feed, test or repository path that "
        "supports it, and state explicitly what remains unverified."
    )
    if requirement:
        rationale.append(
            {
                "kind": "preserved_requirement",
                "addition": requirement,
                "why": "the gate's requirement is derived from the original request",
            }
        )
    return "\n\n".join(paragraphs), rationale


def validate_transmuted_query(original: str, transmuted: str) -> tuple[str, ...]:
    """Return every reason a candidate fails to preserve the original request.

    An empty tuple means the candidate is an admissible expansion. The checks
    are intentionally strict about anchoring: a viable transmutation opens with
    the exact original objective, retains every recognised explicit constraint,
    and keeps most of the original content words. This is what rejects an
    unrelated reformulation that merely borrows the request's vocabulary.
    """
    if not isinstance(transmuted, str) or not transmuted.strip():
        return ("the transmuted query is empty",)
    original_text = original.strip()
    candidate = transmuted.strip()
    normalised_candidate = _normalise(candidate)
    anchor = _normalise(original_text)
    body = normalised_candidate
    for prefix in ("objective (preserved verbatim):", "original query:"):
        if body.startswith(prefix):
            body = body[len(prefix) :].lstrip()
            break
    problems: list[str] = []
    if not anchor:
        problems.append("the original query has no preservable objective")
    elif not body.startswith(anchor):
        problems.append(
            "the candidate does not open with the exact original objective and "
            "therefore replaces or reinterprets it"
        )
    for constraint in extract_explicit_constraints(original_text):
        if _normalise(constraint) not in normalised_candidate:
            problems.append(f"explicit constraint was dropped or altered: {constraint}")
    original_tokens = set(_tokens(original_text))
    if original_tokens:
        candidate_tokens = set(_tokens(candidate))
        coverage = len(original_tokens & candidate_tokens) / len(original_tokens)
        if coverage < 0.6:
            problems.append(
                "the candidate retains only "
                f"{coverage:.0%} of the original content words, so it has narrowed "
                "or replaced the objective"
            )
    return tuple(problems)


def is_transmutation_success(record: Mapping[str, Any]) -> bool:
    """True only when a record proves a visible, anchored, hash-valid transmutation.

    ``execution_mode == "READ_ONLY_PLAN"`` is necessary but nowhere near
    sufficient. A hash, a plan, or a list of subquestions is not a transmuted
    query.
    """
    if record.get("transmutation_status") != TRANSMUTED:
        return False
    if record.get("execution_mode") != EXECUTION_MODE:
        return False
    if record.get("decision") != "PROCEED_BOUNDED" or record.get("stop_reason") is not None:
        return False
    query = record.get("transmuted_query")
    visible = record.get("user_visible_output")
    if not isinstance(query, str) or not query.strip():
        return False
    if record.get("transmuted_query_hash") != _sha256_text(query):
        return False
    if not isinstance(visible, str) or query.strip() not in visible:
        return False
    preserved = record.get("preserved_intent")
    if not isinstance(preserved, Mapping):
        return False
    original = preserved.get("original_query")
    if not isinstance(original, str) or not original.strip():
        return False
    if _sha256_text(original) != record.get("original_request_hash"):
        return False
    return not validate_transmuted_query(original, query)


def _render_user_visible_output(
    *,
    original: str | None,
    transmuted: str,
    rationale: Sequence[Mapping[str, str]],
    gaps: Sequence[str],
    status: str,
    withheld_reason: str = "",
    assumptions: Sequence[Mapping[str, str]] = (),
) -> str:
    """Render the mandatory four-section display. Never truncates the query."""
    if status == WITHHELD:
        return (
            f"ORIGINAL QUERY: [withheld by policy: {withheld_reason or 'sensitive content'}]\n\n"
            "TRANSMUTED QUERY: [not produced: the inbound policy gate denied the "
            "request before analysis]\n\n"
            "WHAT WAS EXPANDED: nothing; a withheld request is not analysed.\n\n"
            "UNRESOLVED GAPS: the request cannot be processed until the "
            "credential-bearing content is removed."
        )
    if status == REJECTED:
        return (
            f"ORIGINAL QUERY: {original.strip() if original else '[unavailable]'}\n\n"
            "TRANSMUTED QUERY: [not accepted: the candidate failed objective or "
            "constraint preservation checks]\n\n"
            "WHAT WAS EXPANDED: nothing; the rejected candidate was not used.\n\n"
            "UNRESOLVED GAPS: a new candidate anchored to the exact original "
            "objective is required."
        )
    additions = [
        f"- {str(item['kind']).replace('_', ' ')}: {item['addition']} — {item['why']}"
        for item in rationale
    ]
    gap_lines = [f"- {_gap_phrase(gap)}" for gap in gaps]
    assumption_lines = [
        f"- {str(item['statement'])} (basis: {item['basis']}; "
        f"falsifier: {item['falsifier']})"
        for item in assumptions
    ]
    return (
        f"ORIGINAL QUERY: {original.strip() if original else ''}\n\n"
        f"TRANSMUTED QUERY:\n{transmuted}\n\n"
        "WHAT WAS EXPANDED:\n"
        + ("\n".join(additions) if additions else "- nothing beyond the original objective")
        + "\n\n"
        "ASSUMPTIONS (INFERRED):\n"
        + (
            "\n".join(assumption_lines)
            if assumption_lines
            else "- none derived from the recorded gaps"
        )
        + "\n\n"
        "UNRESOLVED GAPS:\n"
        + ("\n".join(gap_lines) if gap_lines else "- none identified by the gate")
    )


def _original_path(record_dir: Path, request_id: str) -> Path:
    return record_dir / "original" / f"{request_id}.json"


def _record_path(record_dir: Path, request_id: str) -> Path:
    return record_dir / "records" / f"{request_id}.json"


def _write_new(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload, indent=2, sort_keys=True, default=str).encode("utf-8")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
    except Exception:
        # O_EXCL created the file; remove only this incomplete artifact.
        try:
            path.unlink()
        except OSError:
            pass
        raise


def _last_entry_hash(journal: Path) -> str:
    if not journal.is_file():
        return "GENESIS"
    with journal.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(max(0, size - JOURNAL_TAIL_BYTES))
        tail = handle.read().decode("utf-8", errors="replace")
    for line in reversed(tail.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            return str(json.loads(line)["entry_hash"])
        except (ValueError, KeyError) as exc:
            raise TransmutationError("journal tail is corrupt; refusing to chain") from exc
    return "GENESIS"


def _append_journal(journal: Path, event: Mapping[str, Any]) -> dict[str, Any]:
    journal.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(event)
    payload["prev_entry_hash"] = _last_entry_hash(journal)
    payload["entry_hash"] = _hash(payload)
    with journal.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, sort_keys=True, default=str) + "\n")
    return payload


def _preserve_original(
    *,
    text: str,
    source: Source,
    received_from: str,
    record_dir: Path,
    received_at: str,
    withhold: bool = False,
    withheld_reason: str = "",
) -> tuple[str, str, Path]:
    request_id = request_id_for(text)
    digest = _sha256_text(text)
    path = _original_path(record_dir, request_id)
    payload = {
        "protocol_version": PROTOCOL_VERSION,
        "request_id": request_id,
        "text": None if withhold else text,
        "text_withheld": withhold,
        "withheld_reason": withheld_reason if withhold else "",
        "sha256": digest,
        "source": source.value,
        "received_from": received_from,
        "received_at": received_at,
    }
    try:
        _write_new(path, payload)
    except FileExistsError:
        existing = json.loads(path.read_text(encoding="utf-8"))
        if existing.get("sha256") != digest:
            raise TransmutationConflict(
                f"request id {request_id} already exists with different content"
            ) from None
        if not existing.get("text_withheld") and existing.get("text") != text:
            raise TransmutationConflict(
                f"request id {request_id} already exists with different content"
            ) from None
    return request_id, digest, path


def load_record(request_id: str, record_dir: str | Path = DEFAULT_RECORD_DIR) -> dict[str, Any]:
    """Reload a persisted record and verify it against the immutable original."""
    directory = Path(record_dir)
    record = json.loads(_record_path(directory, request_id).read_text(encoding="utf-8"))
    original = json.loads(_original_path(directory, request_id).read_text(encoding="utf-8"))
    if record.get("original_request_hash") != original.get("sha256"):
        raise TransmutationConflict(f"record {request_id} does not match its original")
    if not original.get("text_withheld"):
        if _sha256_text(str(original.get("text"))) != original.get("sha256"):
            raise TransmutationConflict(f"original {request_id} fails its own hash")
    return record


def resume(request_id: str, record_dir: str | Path = DEFAULT_RECORD_DIR) -> dict[str, Any]:
    """Return the next checkpoint for a persisted record, or fail closed."""
    record = load_record(request_id, record_dir)
    checkpoint = record.get("next_checkpoint")
    if not isinstance(checkpoint, dict) or not checkpoint:
        raise TransmutationError(f"record {request_id} has no resumable checkpoint")
    return checkpoint


def _compose_corrected_query(
    record: Mapping[str, Any], feedback: str
) -> tuple[str, list[str]]:
    """Re-anchor an unsuitable transformation to the original request.

    The correction keeps the original domain selection and discards generic
    baselines, speculative combinations and unrelated additions. It never starts
    a new transformation strategy: the objective, the matched disciplines and the
    explicit constraints are the ones already recorded from the original request.
    """
    preserved = record.get("preserved_intent")
    if not isinstance(preserved, Mapping):
        raise TransmutationError("the record has no preserved intent to correct against")
    original = preserved.get("original_query")
    if not isinstance(original, str) or not original.strip():
        raise TransmutationError("the original query was withheld and cannot be corrected")
    if _sha256_text(original) != record.get("original_request_hash"):
        raise TransmutationConflict("the preserved original fails its own hash")
    matched = [
        item for item in record.get("domains", []) if item.get("relevance") == "matched"
    ]
    selected = matched or [
        item for item in record.get("domains", []) if item.get("relevance") == "baseline"
    ]
    if not selected:
        raise TransmutationError("the record has no domain evidence to correct against")
    constraints = [
        str(item) for item in preserved.get("explicit_constraints", []) if str(item).strip()
    ]
    paragraphs = [
        f"Objective (preserved verbatim): {original.strip()}",
        f"Correction requested: {_clean(feedback)}",
        "Re-evaluate only this original objective through the disciplines it directly "
        "triggered: " + "; ".join(str(item["title"]) for item in selected) + ".",
        "Do not substitute a different objective, domain or transformation strategy; "
        "revise only the additions the feedback identified as unsuitable, or state "
        "which original constraint makes the requested change impossible.",
    ]
    if constraints:
        paragraphs.append(
            "Preserve these constraints from the original request: "
            + "; ".join(constraints)
            + "."
        )
    questions = [str(item) for item in record.get("subquestions", []) if str(item).strip()]
    if questions:
        paragraphs.append(
            "Answer only the investigative questions that advance the original "
            "objective: " + " ".join(questions[:3])
        )
    corrected = "\n\n".join(paragraphs)
    problems = validate_transmuted_query(original, corrected)
    if problems:
        raise TransmutationError(
            "the correction does not preserve the original request: " + "; ".join(problems)
        )
    return corrected, [str(item["key"]) for item in selected]


def record_feedback(
    request_id: str,
    feedback: str,
    *,
    record_dir: str | Path = DEFAULT_RECORD_DIR,
    now: str | None = None,
) -> dict[str, Any]:
    """Append user feedback and, when unsuitable, a correction anchored to the original.

    The existing record is never rewritten. The feedback and its correction live
    in a hash-linked sidecar so the original transformation remains auditable.
    """
    if not isinstance(feedback, str) or not feedback.strip():
        raise TransmutationError("feedback must be a non-empty string")
    directory = Path(record_dir)
    record = load_record(request_id, directory)
    if not is_transmutation_success(record):
        raise TransmutationError(
            "only a visibly transmuted request can receive a correction; this record "
            "does not prove a successful transmutation"
        )
    corrected_query, retained_domains = _compose_corrected_query(record, feedback)
    received_at = now or _now()
    payload: dict[str, Any] = {
        "schema": "barrot.transmutation-feedback.v1",
        "request_id": request_id,
        "original_request_hash": record["original_request_hash"],
        "feedback": feedback.strip(),
        "feedback_sha256": _sha256_text(feedback.strip()),
        "received_at": received_at,
        "record_hash_at_feedback": _hash(record),
        "correction": {
            "strategy": "REANCHOR_ORIGINAL_SAME_DOMAINS",
            "anchored_original_hash": record["original_request_hash"],
            "base_transformation_version": record.get("transformation_version"),
            "transformation_version": f"{TRANSFORMATION_VERSION}+correction.1",
            "retained_domain_keys": retained_domains,
            "corrected_query": corrected_query,
            "corrected_query_hash": _sha256_text(corrected_query),
            "validation_problems": [],
        },
    }
    path = (
        directory
        / "feedback"
        / request_id
        / f"{received_at.replace(':', '').replace('-', '')}-{payload['feedback_sha256'][:12]}.json"
    )
    _write_new(path, payload)
    _append_journal(
        directory / "journal.jsonl",
        {
            "event": "feedback_recorded",
            "request_id": request_id,
            "original_request_hash": record["original_request_hash"],
            "feedback_sha256": payload["feedback_sha256"],
            "correction_sha256": payload["correction"]["corrected_query_hash"],
            "at": received_at,
        },
    )
    return payload


def load_feedback(
    request_id: str, record_dir: str | Path = DEFAULT_RECORD_DIR
) -> list[dict[str, Any]]:
    """Load every append-only feedback sidecar for a record, oldest first."""
    directory = Path(record_dir) / "feedback" / request_id
    if not directory.is_dir():
        return []
    return [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.json"))
    ]


def transmute_request(
    text: str,
    *,
    source: Source = Source.OPERATOR,
    received_from: str = "",
    record_dir: str | Path = DEFAULT_RECORD_DIR,
    repo_root: str | Path | None = None,
    budget: Budget | None = None,
    depth: int = 0,
    evidence_refs: Iterable[str] = (),
    hypothesis_evidence: Mapping[str, Mapping[str, str]] | None = None,
    verified_capabilities: Iterable[str] = (),
    candidate_transmuted_query: str | None = None,
    now: str | None = None,
) -> TransmutationResult:
    """Transmute one request into a bounded, persisted, read-only investigation.

    The original text is preserved before any analysis, except when the request
    trips a credential-handling rule; in that case only its hash is stored and the
    raw text is withheld. A repeated request id is suppressed and journalled,
    never re-planned. Depth above the budget is refused after preservation, so the
    original is never lost to a resource stop.

    A candidate supplied by a caller (for example a provider-generated rewrite)
    is validated against the original objective and constraints. A candidate that
    replaces, narrows or drifts from the original is recorded as ``REJECTED`` and
    never becomes ``transmuted_query``.

    Unresolved gaps also produce ``assumptions``: deterministic, low-confidence
    statements marked ``INFERRED`` with an explicit falsifier. They are not
    requirements and never override the original request.
    """
    if not isinstance(text, str) or not text.strip():
        raise TransmutationError("request text must be a non-empty string")
    if depth < 0:
        raise TransmutationError("depth cannot be negative")

    root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[2]
    directory = Path(record_dir)
    started = time.monotonic()
    resolved_budget, clamped = (budget or Budget()).validated()
    received_at = now or _now()
    sensitive_hits = [
        hit
        for hit in scan(text)
        if hit.code in SENSITIVE_CODES and hit.severity is Severity.DENY
    ]
    withhold = bool(sensitive_hits)
    withheld_reason = sensitive_hits[0].code if sensitive_hits else ""

    request_id, digest, original_path = _preserve_original(
        text=text,
        source=source,
        received_from=received_from,
        record_dir=directory,
        received_at=received_at,
        withhold=withhold,
        withheld_reason=withheld_reason,
    )
    record_path = _record_path(directory, request_id)
    journal = directory / "journal.jsonl"

    if record_path.is_file():
        existing = load_record(request_id, directory)
        _append_journal(
            journal,
            {
                "event": "duplicate_suppressed",
                "request_id": request_id,
                "original_request_hash": digest,
                "record_hash": _hash(existing),
                "at": received_at,
            },
        )
        return TransmutationResult(existing, record_path, duplicate=True)

    verdict = inbound_gate(Command(text=text, source=source, received_from=received_from))
    decision = "PROCEED_BOUNDED"
    stop_reason: str | None = None
    reasons: list[str] = []

    if withhold:
        requirement = f"[withheld by policy: {withheld_reason}]"
        gate_gaps: list[str] = []
        domains: list[dict[str, Any]] = []
        capabilities: list[dict[str, Any]] = []
        hypotheses: list[dict[str, Any]] = []
        questions: list[str] = []
        questions_truncated = 0
        gaps: list[str] = []
        plan: list[str] = []
        decision = "STOP"
        stop_reason = StopState.SAFETY_ABORT.value
        reasons = list(verdict.reasons)
    else:
        final_pass = verdict.passes[-1] if verdict.passes else None
        requirement = final_pass.requirement if final_pass else "no actionable requirement"
        gate_gaps = list(final_pass.gaps) if final_pass else []
        domains = classify_domains(text)
        capabilities = discover_capabilities(
            domains, repo_root=root, verified=verified_capabilities
        )
        hypotheses = rank_hypotheses(
            domains, budget=resolved_budget, evidence=hypothesis_evidence
        )
        questions, questions_truncated = _subquestions(domains, resolved_budget)
        gaps = gate_gaps + _capability_gaps(capabilities)
        plan = _ranked_plan(
            request_id=request_id,
            original_hash=digest,
            gate_gaps=gate_gaps,
            domains=domains,
            hypotheses=hypotheses,
            capabilities=capabilities,
        )
        if verdict.severity is Severity.DENY:
            decision = "STOP"
            stop_reason = StopState.SAFETY_ABORT.value
            reasons = list(verdict.reasons)
        elif verdict.severity is Severity.APPROVE and source is not Source.OPERATOR:
            decision = "REQUEST_AUTHORIZATION"
            stop_reason = StopState.AUTHORIZATION_REQUIRED.value
            reasons = list(verdict.reasons)
        elif depth > resolved_budget.max_depth:
            decision = "STOP"
            stop_reason = StopState.BUDGET_EXHAUSTED.value
            reasons = [
                f"depth {depth} exceeds max_depth {resolved_budget.max_depth}; "
                "preserve the checkpoint and require a new discriminating hypothesis"
            ]

    elapsed = time.monotonic() - started
    if elapsed > resolved_budget.wall_clock_seconds and stop_reason is None:
        decision = "STOP"
        stop_reason = StopState.BUDGET_EXHAUSTED.value
        reasons.append(
            f"wall clock {elapsed:.3f}s exceeded {resolved_budget.wall_clock_seconds}s"
        )

    constraints = [] if withhold else extract_explicit_constraints(text)
    transmutation_problems: list[str] = []
    expansion_rationale: list[dict[str, str]] = []
    if withhold:
        transmutation_status = WITHHELD
        transmuted_query = ""
        transmutation_problems = [
            "the inbound policy gate denied the request; no analysis was performed"
        ]
    elif verdict.severity is Severity.DENY:
        transmutation_status = REJECTED
        transmuted_query = ""
        transmutation_problems = [
            "the inbound policy gate denied the request; no candidate is accepted"
        ]
    else:
        if candidate_transmuted_query is not None:
            candidate = candidate_transmuted_query
            expansion_rationale = [
                {
                    "kind": "caller_supplied_candidate",
                    "addition": "externally proposed transmuted query",
                    "why": "validated against the exact original objective and constraints",
                }
            ]
        else:
            candidate, expansion_rationale = _compose_transmuted_query(
                text,
                requirement=requirement,
                domains=domains,
                capabilities=capabilities,
                hypotheses=hypotheses,
                questions=questions,
                gaps=gaps,
                constraints=constraints,
            )
        transmutation_problems = list(validate_transmuted_query(text, candidate))
        if transmutation_problems:
            transmutation_status = REJECTED
            transmuted_query = ""
            expansion_rationale = []
        else:
            transmutation_status = TRANSMUTED
            transmuted_query = candidate.strip()

    preserved_intent = {
        "original_query": None if withhold else text,
        "original_request_hash": digest,
        "objective": requirement,
        "explicit_constraints": constraints,
        "preserved": True,
    }
    assumptions = (
        []
        if withhold or verdict.severity is Severity.DENY
        else _derive_assumptions(gaps)
    )
    user_visible_output = _render_user_visible_output(
        original=None if withhold else text,
        transmuted=transmuted_query,
        rationale=expansion_rationale,
        gaps=gaps,
        status=transmutation_status,
        withheld_reason=withheld_reason,
        assumptions=assumptions,
    )

    secondary = [
        f"investigate {item['title']}" for item in domains if item["relevance"] == "matched"
    ]
    budget_record = resolved_budget.as_dict()
    budget_record["clamped"] = list(clamped)
    budget_record["depth"] = depth
    budget_record["questions_emitted"] = len(questions)
    budget_record["questions_truncated"] = questions_truncated
    budget_record["elapsed_seconds"] = round(elapsed, 6)

    record: dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION,
        "received_at": received_at,
        "request_id": request_id,
        "original_request_ref": str(original_path),
        "original_request_hash": digest,
        "intent": {
            "requirement": requirement,
            "primary": requirement,
            "secondary": secondary,
            "source": source.value,
        },
        "transmutation_status": transmutation_status,
        "transformation_version": TRANSFORMATION_VERSION,
        "transmuted_query": transmuted_query,
        "transmuted_query_hash": (
            _sha256_text(transmuted_query) if transmuted_query else ""
        ),
        "preserved_intent": preserved_intent,
        "expansion_rationale": expansion_rationale,
        "user_visible_output": user_visible_output,
        "user_acceptance_or_feedback": None,
        "transmutation_problems": transmutation_problems,
        "invariants": [
            "the original request text and hash are immutable",
            "transmuted scope never overrides the original intent; conflicts are recorded",
            "policy is evaluated on the original and on every refinement pass",
            "this protocol produces a plan and never executes an action",
            "recursion is bounded by the budget and every clamp is recorded",
            "no secret is read, printed, or transmitted",
            "records are append-only; existing records are never rewritten",
        ],
        "constraints": {
            "severity": verdict.severity.value,
            "allowed": verdict.allowed,
            "executed": verdict.executed,
            "approval_needed": list(verdict.approval_needed),
            "reasons": list(verdict.reasons),
            "converged": verdict.converged,
            "capped": verdict.capped,
            "clamped": verdict.clamped,
            "refinement_passes": len(verdict.passes),
        },
        "domains": domains,
        "subquestions": questions,
        "existing_capabilities": capabilities,
        "gaps": gaps,
        "assumptions": assumptions,
        "hypotheses": hypotheses,
        "ranked_plan": plan,
        "budget": budget_record,
        "execution_mode": EXECUTION_MODE,
        "evidence_refs": sorted(
            {
                *evidence_refs,
                "barrot_agent/inbound/gate.py",
                "barrot_agent/inbound/transmutation.py",
            }
        ),
        "decision": decision,
        "stop_reason": stop_reason,
        "next_checkpoint": {
            "request_id": request_id,
            "record_path": str(record_path),
            "resume_at": plan[0] if plan else None,
            "depth": depth,
            "max_depth": resolved_budget.max_depth,
            "protocol_version": PROTOCOL_VERSION,
            "requires": (
                "reload with load_record(); re-enter only with a new discriminating "
                "hypothesis, at depth + 1"
            ),
        },
    }
    if reasons:
        record["constraints"]["stop_reasons"] = reasons

    _write_new(record_path, record)
    _append_journal(
        journal,
        {
            "event": "recorded",
            "request_id": request_id,
            "original_request_hash": digest,
            "record_hash": _hash(record),
            "decision": decision,
            "stop_reason": stop_reason,
            "at": received_at,
        },
    )
    return TransmutationResult(record, record_path, duplicate=False)


def main(argv: Sequence[str] | None = None) -> int:
    """Read-only CLI entry point. Prints the record and never executes the plan."""
    import argparse
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", nargs="?", help="request text; reads stdin when omitted")
    parser.add_argument("--record-dir", default=str(DEFAULT_RECORD_DIR))
    parser.add_argument(
        "--source",
        default=Source.OPERATOR.value,
        choices=[s.value for s in Source],
    )
    parser.add_argument("--received-from", default="")
    parser.add_argument("--depth", type=int, default=0)
    parser.add_argument("--max-depth", type=int, default=Budget().max_depth)
    parser.add_argument("--evidence", action="append", default=[])
    args = parser.parse_args(argv)

    text = args.request if args.request is not None else sys.stdin.read()
    result = transmute_request(
        text,
        source=Source(args.source),
        received_from=args.received_from,
        record_dir=args.record_dir,
        budget=Budget(max_depth=args.max_depth),
        depth=args.depth,
        evidence_refs=args.evidence,
    )
    print(json.dumps(result.record, indent=2, sort_keys=True))
    if result.record["stop_reason"] == StopState.SAFETY_ABORT.value:
        return 3
    if result.record["stop_reason"] == StopState.AUTHORIZATION_REQUIRED.value:
        return 4
    if result.record["stop_reason"] == StopState.BUDGET_EXHAUSTED.value:
        return 5
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through subprocess tests
    raise SystemExit(main())


from dataclasses import dataclass as _dt_dc, field as _dt_field


@_dt_dc(frozen=True)
class SpecialistRole:
    key: str
    domain_key: str
    vocabulary: tuple[str, ...]
    tools: tuple[str, ...]
    validation_criteria: tuple[str, ...]
    activation_conditions: tuple[str, ...]
    exclusion_conditions: tuple[str, ...]
    evidence_requirements: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "domain_key": self.domain_key,
            "vocabulary": list(self.vocabulary),
            "tools": list(self.tools),
            "validation_criteria": list(self.validation_criteria),
            "activation_conditions": list(self.activation_conditions),
            "exclusion_conditions": list(self.exclusion_conditions),
            "evidence_requirements": list(self.evidence_requirements),
        }


SPECIALIST_ROLES: dict[str, SpecialistRole] = {}


SPECIALIST_ROLES["audio_producer"] = SpecialistRole(
    key="audio_producer",
    domain_key="audio",
    vocabulary=("bpm", "key", "arrangement", "stem", "mix", "master",
                "LUFS", "peak", "phase", "groove", "hook", "verse", "chorus"),
    tools=("production_pipeline", "mix_master", "production_qc",
           "librosa", "soundfile", "mido"),
    validation_criteria=(
        "peak_dbfs <= -1.0",
        "rms_dbfs >= -18.0",
        "phase_correlation in [0.30, 0.95]",
        "clipping_count == 0",
        "all stems audible",
        "vocalist_ready == True",
    ),
    activation_conditions=(
        "task mentions music, audio, track, song, mix, master, stem, or vocal",
        "output is a WAV, MIDI, or audio project file",
    ),
    exclusion_conditions=(
        "task is about voice cloning without explicit authorization",
        "task requires unlicensed copyrighted samples",
    ),
    evidence_requirements=(
        "QC report with all metrics",
        "final WAV plus all stems",
        "human listening evaluation recorded",
    ),
)

SPECIALIST_ROLES["xrp_analyst"] = SpecialistRole(
    key="xrp_analyst",
    domain_key="financial",
    vocabulary=("XRP", "XRPL", "forecast", "ledger", "walk-forward",
                "order book", "liquidity", "regime", "calibration", "baseline"),
    tools=("forecast_ledger", "readiness_evaluator", "xrp_public_ingestion",
           "walk_forward", "point_in_time_features"),
    validation_criteria=(
        "forecast issued before outcome known",
        "baseline comparison present",
        "no look-ahead leakage",
        "calibration metrics reported",
        "source provenance preserved",
    ),
    activation_conditions=(
        "task involves XRP or XRP-adjacent market analysis",
        "task produces a forecast or market interpretation",
    ),
    exclusion_conditions=(
        "task requests live trading without separate authorization",
        "task requests guaranteed returns",
    ),
    evidence_requirements=(
        "immutable forecast record",
        "walk-forward results against named baselines",
        "data source provenance and timestamps",
    ),
)

SPECIALIST_ROLES["hospitality_operator"] = SpecialistRole(
    key="hospitality_operator",
    domain_key="operations",
    vocabulary=("co-host", "listing", "booking", "calendar", "turnover",
                "guest", "owner", "compliance", "jurisdiction", "occupancy"),
    tools=("autonomous_state", "mmi_ledger"),
    validation_criteria=(
        "owner authorization verified",
        "jurisdiction compliance gate passed",
        "no direct platform automation",
        "draft-only unless explicitly authorized to send",
        "financial records reconciled",
    ),
    activation_conditions=(
        "task involves short-term rental co-hosting or property operations",
        "task involves guest communication, listing quality, or turnover",
    ),
    exclusion_conditions=(
        "task requires scraping Airbnb or bypassing platform controls",
        "task requests guest funds custody",
    ),
    evidence_requirements=(
        "owner agreement reference",
        "jurisdiction rule source and effective date",
        "ops ledger entry for every action",
    ),
)

SPECIALIST_ROLES["security_auditor"] = SpecialistRole(
    key="security_auditor",
    domain_key="security",
    vocabulary=("vulnerability", "secret", "token", "authentication",
                "permission", "prompt injection", "supply chain", "CVE"),
    tools=("git", "grep", "pytest", "bandit", "trufflehog"),
    validation_criteria=(
        "no hardcoded secrets",
        "no prompt injection surface in tool inputs",
        "least-privilege access verified",
        "audit trail complete",
    ),
    activation_conditions=(
        "task involves credential handling, access control, or secret storage",
        "task involves integrating an external tool or provider",
    ),
    exclusion_conditions=(
        "task involves production deployment without change-control approval",
    ),
    evidence_requirements=(
        "scan output with no critical findings",
        "list of surfaces reviewed",
        "explicit statement of what was NOT audited",
    ),
)


def get_specialist(role_key: str) -> SpecialistRole:
    """Return the SpecialistRole for role_key. Raise if unknown."""
    if role_key not in SPECIALIST_ROLES:
        raise TransmutationError(
            f"unknown specialist role: {role_key!r}. "
            f"available: {sorted(SPECIALIST_ROLES)}"
        )
    return SPECIALIST_ROLES[role_key]


def shift_specialist(from_role, to_role, *, evidence, reason):
    """Record an explicit specialist role shift. Never silent."""
    if not evidence or not str(evidence).strip():
        raise TransmutationError("role shift requires non-empty evidence")
    if not reason or not str(reason).strip():
        raise TransmutationError("role shift requires non-empty reason")
    to = get_specialist(to_role)
    from_d = get_specialist(from_role).as_dict() if from_role else None
    return {
        "shift_id": _sha256_text(f"{from_role}|{to_role}|{evidence}|{_now()}")[:16],
        "from": from_d,
        "to": to.as_dict(),
        "reason": str(reason).strip(),
        "evidence": str(evidence).strip(),
        "timestamp": _now(),
    }


def _persist_shift(record: dict[str, Any]) -> None:
    """Append shift record to the MMI ledger. Best-effort; never breaks a shift."""
    try:
        from barrot_agent.ingestion.mmi_ledger import MMILedger
        ledger = MMILedger()
        ledger.append(
            "SPECIALIST_SHIFT",
            {
                "shift_id": record.get("shift_id"),
                "from": (record.get("from") or {}).get("key") if record.get("from") else None,
                "to": (record.get("to") or {}).get("key"),
                "reason": record.get("reason"),
                "evidence": record.get("evidence"),
                "recorded_at": record.get("timestamp"),
            },
            source_id="transmutation",
        )
    except Exception as exc:
        import sys as _sys
        print(f"transmutation: shift persistence skipped ({exc})", file=_sys.stderr)


_original_shift = shift_specialist


def shift_specialist(from_role, to_role, *, evidence, reason):
    """Record an explicit specialist role shift and persist to MMI ledger."""
    record = _original_shift(from_role, to_role, evidence=evidence, reason=reason)
    _persist_shift(record)
    return record


def current_role() -> str | None:
    """Read MMI ledger, return last recorded SPECIALIST_SHIFT role key, or None."""
    try:
        from barrot_agent.ingestion.mmi_ledger import MMILedger
        ledger = MMILedger()
        for rec in reversed(ledger._records()):
            if rec.get("event") == "SPECIALIST_SHIFT":
                payload = rec.get("payload") or {}
                return payload.get("to")
        return None
    except Exception:
        return None
