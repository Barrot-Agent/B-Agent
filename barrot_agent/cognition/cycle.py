"""The integrated cognitive cycle.

One pass wires eight stages in order: perceive, retrieve, infer, predict,
metacognitive check, decide, authorized action, and outcome evaluation, then
writes the verified outcome back to memory and calibration.

Every stage uses existing components:
  perception/prediction  -> `cognition.state` claims
  retrieval              -> `barrot_agent.gist_memory.GistMemory`
  metacognition          -> `cognition.metacognition`
  calibration            -> `cognition.calibration` over `evolution.calibration_audit`
  authorized action      -> an explicit allowlist; no shell, no network

A blocked step performs no action at all.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from ..gist_memory import GistMemory
from .ambiguity import (
    AmbiguityAssessment,
    CompoundRecord,
    assess_ambiguity,
    compound_assessments,
    record_ambiguity,
    record_compound,
)
from .calibration import CalibrationModel
from .metacognition import Finding, blocking, check_state
from .state import Claim, ClaimKind, CognitiveState, new_state
from barrot_agent.cognition.relativistic_perception import (
    FrameObservation,
    MultiSynchronousRelativisticPerceptionEngine,
    RelativisticPerceptionState,
)


class ActionDenied(PermissionError):
    """An action was requested that is not on the allowlist."""


@dataclass(frozen=True)
class StepResult:
    state_version: int
    observed_id: str
    inference_id: str | None
    prediction_id: str
    findings: tuple[Finding, ...]
    decision: str
    calibrated_confidence: float
    action: str | None
    outcome_id: str | None
    error: float | None
    memory_sources: tuple[str, ...]


class CognitiveCycle:
    """A single, reproducible cognitive cycle over a shared state."""

    def __init__(
        self,
        *,
        state: CognitiveState | None = None,
        documents: list[tuple[str, str]] | None = None,
        actions: dict[str, Callable[..., object]] | None = None,
        model: CalibrationModel | None = None,
    ) -> None:
        self.state = state or new_state()
        self.documents: list[tuple[str, str]] = list(documents or [])
        self.actions = dict(actions or {})
        self.model = model or CalibrationModel()
        self.memory = GistMemory()
        self.history: list[tuple[float, float]] = []
        self.ambiguities: list[AmbiguityAssessment] = []
        self.compounds: list[CompoundRecord] = []

    # ------------------------------------------------------------- stages
    def observe(self, **claim) -> Claim:
        self.state, observed = self.state.add(kind=ClaimKind.OBSERVED, **claim)
        return observed

    def infer(self, **claim) -> Claim:
        self.state, inferred = self.state.add(kind=ClaimKind.INFERRED, **claim)
        return inferred

    def predict(self, **claim) -> Claim:
        self.state, prediction = self.state.add(kind=ClaimKind.PREDICTION, **claim)
        return prediction

    def remember(self, text: str, source: str) -> None:
        if not source.strip() or not text.strip():
            raise ValueError("memory entries need a source and text")
        self.documents.append((source, text))

    def consider_ambiguity(
        self,
        instruction: str,
        *,
        provenance: str = "ambiguity:assessment",
        **kwargs,
    ) -> AmbiguityAssessment:
        """Assess an unclear instruction, record it, and feed it to memory.

        The ambiguity is preserved as claims; it is never silently resolved.
        """
        assessment = assess_ambiguity(
            instruction, provenance=provenance, **kwargs
        )
        self.state, assessment = record_ambiguity(
            self.state, assessment, provenance=provenance
        )
        self.ambiguities.append(assessment)
        signals = ", ".join(signal.value for signal in assessment.signals) or "none"
        self.remember(
            f"ambiguity {assessment.ambiguity_id} disposition "
            f"{assessment.disposition.value} signals {signals} "
            f"interpretations {len(assessment.interpretations)} "
            f"missing {len(assessment.missing)} conflicts "
            f"{len(assessment.conflicts)}",
            source=f"ambiguity:{assessment.ambiguity_id}",
        )
        return assessment

    def compound_ambiguities(
        self,
        pairs: list[tuple[str, AmbiguityAssessment]],
        *,
        provenance: str = "ambiguity:compound",
    ) -> CompoundRecord:
        """Compound several mission assessments through the shared state."""
        record = compound_assessments(pairs)
        self.state, record = record_compound(
            self.state, record, provenance=provenance
        )
        self.compounds.append(record)
        signals = ", ".join(
            signal.value for signal in record.shared_signals
        ) or "none"
        self.remember(
            f"compound {len(record.missions)} missions assets "
            f"{len(record.assets)} shared signals {signals}",
            source=f"compound:{record.claim_ids[0]}",
        )
        return record

    def retrieve(self, query: str) -> dict:
        if not self.documents:
            return {"gist": "", "sources": (), "tokens": 0}
        texts = [text for _, text in self.documents]
        result = self.memory.compress(texts, query)
        sources = tuple(
            sorted({self.documents[token.source_index][0] for token in result.tokens})
        )
        return {"gist": result.render(), "sources": sources, "tokens": len(result.tokens)}

    def check(self) -> list[Finding]:
        return check_state(self.state)

    def act(self, name: str, **kwargs) -> object:
        handler = self.actions.get(name)
        if handler is None:
            raise ActionDenied(f"action is not allowlisted: {name}")
        return handler(**kwargs)

    def resolve(self, prediction_id: str, value: float, provenance: str) -> Claim:
        self.state, outcome = self.state.add(
            kind=ClaimKind.OBSERVED,
            subject=prediction_id,
            predicate="outcome",
            value=value,
            confidence=1.0,
            provenance=provenance,
        )
        return outcome

    def fit_calibration(self) -> CalibrationModel:
        self.model = self.model.fit(self.history)
        return self.model

    # ------------------------------------------------------------- one pass
    def step(
        self,
        *,
        observation: dict,
        prediction: dict,
        action: str,
        resolve: Callable[[object], float],
        inference: dict | None = None,
        action_kwargs: dict | None = None,
        threshold: float = 0.5,
        trust_ceiling: float = 1.0,
    ) -> StepResult:
        observed = self.observe(**observation)
        memory = self.retrieve(f"{observation['subject']} {observation['predicate']}")

        inferred = self.infer(**inference) if inference else None
        stated = self.predict(**prediction)
        findings = self.check()
        calibrated = self.model.predict(float(prediction["confidence"]))

        if blocking(findings) or calibrated < threshold or calibrated >= trust_ceiling:
            return StepResult(
                state_version=self.state.version,
                observed_id=observed.claim_id,
                inference_id=inferred.claim_id if inferred else None,
                prediction_id=stated.claim_id,
                findings=tuple(findings),
                decision="abstain",
                calibrated_confidence=round(calibrated, 4),
                action=None,
                outcome_id=None,
                error=None,
                memory_sources=memory["sources"],
            )

        result = self.act(action, **(action_kwargs or {}))
        value = float(resolve(result))
        outcome = self.resolve(stated.claim_id, value, provenance=action)

        predicted = float(prediction["value"])
        error = abs(predicted - value)
        self.history.append((calibrated, value))
        self.remember(
            f"{observation['subject']} predicted {predicted} observed {value} error {error:.4f}",
            source=f"outcome:{stated.claim_id}",
        )

        return StepResult(
            state_version=self.state.version,
            observed_id=observed.claim_id,
            inference_id=inferred.claim_id if inferred else None,
            prediction_id=stated.claim_id,
            findings=tuple(findings),
            decision="act",
            calibrated_confidence=round(calibrated, 4),
            action=action,
            outcome_id=outcome.claim_id,
            error=round(error, 6),
            memory_sources=memory["sources"],
        )

    # ------------------------------------------------- relativistic perception
    def perceive_relativistic(
        self,
        observations: list[FrameObservation],
        *,
        subject: str = "system.perception",
        provenance: str = "mrp:synchronize",
        c_horizon: float = 1.0,
        error_gain: float = 0.35,
    ) -> tuple[Claim, RelativisticPerceptionState]:
        """Synchronize multi-timescale observations and record the consensus claim."""
        engine = MultiSynchronousRelativisticPerceptionEngine(
            c_horizon=c_horizon, error_gain=error_gain
        )
        mrp_state = engine.synchronize(observations)
        claim = self.observe(
            subject=subject,
            predicate="relativistic_consensus",
            value=mrp_state.consensus_signal,
            confidence=mrp_state.synchrony_index,
            provenance=provenance,
        )
        self.remember(
            f"mrp {subject} consensus {mrp_state.consensus_signal:.4f} "
            f"synchrony {mrp_state.synchrony_index:.4f} "
            f"error {mrp_state.prediction_error:.4f}",
            source=f"mrp:{claim.claim_id}",
        )
        return claim, mrp_state
