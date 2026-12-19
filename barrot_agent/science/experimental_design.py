"""Structured experimental design for Barrot.

Given a hypothesis, produce a controlled-experiment proposal containing:
independent variable (with levels), dependent variables (with units), control
condition, held-constant list, sample size, statistical test, expected effect
size (from prior evidence), failure modes, and cost estimate.

The capability is designed to be invoked from two places:
  - Direct user query (propose, inspect, then run the experiment)
  - The RSI loop's propose phase (structured proposal before a test is run)

MMI integration: query_prior searches the ledger for prior EXPERIMENT_PROPOSED
events matching the hypothesis signature or domain. log_proposal and
record_outcome append to the ledger so every proposal and its outcome is
traceable.

No third-party dependencies. Optional brain callable for variable inference
when the caller does not supply iv/dvs directly.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


@dataclass
class Variable:
    """One experimental variable.

    For an independent variable, ``levels`` holds the discrete values to test.
    For a dependent variable, ``unit`` names the measurement unit (e.g. "%",
    "seconds", "count"). Neither field is required to be populated, but an IV
    without levels produces a proposal that needs human input.
    """

    name: str
    description: str = ""
    levels: list = field(default_factory=list)
    unit: str = ""


@dataclass
class ExperimentProposal:
    """One structured proposal for a controlled experiment."""

    hypothesis: str
    hypothesis_signature: str
    proposal_id: str
    created_at: str

    status: str = "PROPOSED"
    iv: Variable | None = None
    dvs: list[Variable] = field(default_factory=list)
    control_condition: str = ""
    held_constant: list[str] = field(default_factory=list)
    sample_size_per_condition: int = 30
    statistical_test: str = "paired_block_bootstrap"
    expected_effect_size: float | None = None
    prior_evidence: list[dict] = field(default_factory=list)
    failure_modes: list[str] = field(default_factory=list)
    cost_estimate: dict = field(default_factory=dict)
    needs_human_input: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class ExperimentDesignerError(ValueError):
    """Raised when a proposal cannot be built from the supplied inputs."""


class ExperimentalDesigner:
    """Design controlled experiments for hypotheses."""

    def __init__(
        self,
        ledger=None,
        *,
        brain: Callable[[str], str] | None = None,
        workspace: str | Path = ".",
    ):
        self.ledger = ledger
        self.brain = brain
        self.workspace = Path(workspace)

    def propose(
        self,
        hypothesis: str,
        *,
        domain: str | None = None,
        iv: Variable | None = None,
        dvs: list[Variable] | None = None,
        held_constant: list[str] | None = None,
        failure_modes: list[str] | None = None,
        control_condition: str | None = None,
        sample_size: int | None = None,
        context: dict | None = None,
    ) -> ExperimentProposal:
        if not hypothesis or not hypothesis.strip():
            raise ExperimentDesignerError("hypothesis cannot be empty")

        hypothesis = hypothesis.strip()
        signature = hashlib.sha256(
            hypothesis.lower().encode("utf-8")
        ).hexdigest()[:16]

        if iv is None or not dvs:
            inferred = self._infer_from_brain(hypothesis, context)
            if inferred:
                iv = iv or inferred.get("iv")
                dvs = dvs or inferred.get("dvs")

        if iv is None:
            iv = self._infer_from_text(hypothesis)
        if not dvs:
            dvs = self._infer_dvs_from_text(hypothesis)

        proposal = ExperimentProposal(
            hypothesis=hypothesis,
            hypothesis_signature=signature,
            proposal_id=uuid.uuid4().hex[:12],
            created_at=datetime.now(timezone.utc).isoformat(),
            iv=iv,
            dvs=list(dvs) if dvs else [],
            prior_evidence=self.query_prior(hypothesis, domain),
        )

        if control_condition is not None:
            proposal.control_condition = control_condition
        if held_constant is not None:
            proposal.held_constant = list(held_constant)
        if failure_modes is not None:
            proposal.failure_modes = list(failure_modes)
        if sample_size is not None:
            proposal.sample_size_per_condition = sample_size

        self._fill_defaults(proposal, domain=domain)

        if proposal.iv is None:
            proposal.needs_human_input = True
            proposal.warnings.append(
                "IV could not be inferred; supply iv= explicitly"
            )
        if not proposal.dvs:
            proposal.needs_human_input = True
            proposal.warnings.append(
                "DV could not be inferred; supply dvs= explicitly"
            )

        return proposal

    def _fill_defaults(self, proposal: ExperimentProposal, *, domain=None):
        if not proposal.control_condition:
            proposal.control_condition = "Unmodified baseline configuration"
        if not proposal.held_constant:
            proposal.held_constant = [
                "random seed",
                "model/version identifiers",
                "input dataset slice",
                "hardware/environment",
                "token/time caps",
            ]
        if proposal.expected_effect_size is None and proposal.prior_evidence:
            effects = [
                p.get("effect_size")
                for p in proposal.prior_evidence
                if p.get("effect_size") is not None
            ]
            if effects:
                proposal.expected_effect_size = sum(effects) / len(effects)
        if proposal.iv and len(proposal.iv.levels) > 2:
            proposal.statistical_test = "block_anova_or_kruskal"
        if not proposal.failure_modes:
            proposal.failure_modes = [
                "selection bias in sample construction",
                "order/randomization effects if conditions not randomized",
                "multiple comparisons if >2 conditions without correction",
                "non-stationarity if data is time-varying",
            ]
            if domain:
                proposal.failure_modes.append(f"domain-specific: {domain}")
        if not proposal.cost_estimate:
            n = len(proposal.iv.levels) if proposal.iv else 2
            proposal.cost_estimate = {
                "n_conditions": n,
                "n_trials_per_condition": proposal.sample_size_per_condition,
                "total_trials": n * proposal.sample_size_per_condition,
                "estimated_wall_seconds": (
                    n * proposal.sample_size_per_condition * 60
                ),
                "estimated_llm_calls": 0,
                "notes": "heuristic; refine from observed per-trial duration",
            }

    def _infer_from_brain(self, hypothesis, context):
        if self.brain is None:
            return None
        prompt = (
            f"Hypothesis: {hypothesis}\n\n"
            "Design a controlled experiment. Return JSON with keys:\n"
            "  iv: {name, description, levels: [...]}\n"
            "  dvs: [{name, description, unit}]\n"
            "Return only JSON, no commentary."
        )
        try:
            response = self.brain(prompt)
            data = json.loads(response)
        except Exception:
            return None
        if not isinstance(data, dict) or "iv" not in data:
            return None
        try:
            iv_raw = data["iv"]
            iv = Variable(
                name=str(iv_raw["name"]),
                description=str(iv_raw.get("description", "")),
                levels=list(iv_raw.get("levels", [])),
            )
            dvs_raw = data.get("dvs", [])
            dvs = [
                Variable(
                    name=str(d["name"]),
                    description=str(d.get("description", "")),
                    unit=str(d.get("unit", "")),
                )
                for d in dvs_raw
            ]
            return {"iv": iv, "dvs": dvs}
        except Exception:
            return None

    def _infer_from_text(self, hypothesis):
        low = hypothesis.lower()
        # IV: "increasing/increase X from A to B"
        m = re.search(
            r"(?:increas(?:e|ing)|decreas(?:e|ing)|vary|var(?:y|ying)|chang(?:e|ing))"
            r"\s+(?:the\s+)?([\w.]+)\s+from\s+(\S+)\s+to\s+(\S+)",
            low,
        )
        if m:
            return Variable(
                name=m.group(1),
                description=f"inferred from hypothesis: {hypothesis[:60]}",
                levels=[m.group(2), m.group(3)],
            )
        return None

    def _infer_dvs_from_text(self, hypothesis):
        """DV inference: "improves / increases / reduces X" -> X is DV."""
        low = hypothesis.lower()
        m = re.search(
            r"(?:improv(?:e|es|ing)|increas(?:e|es|ing)|reduc(?:e|es|ing)|"
            r"decreas(?:e|es|ing)|rais(?:e|es|ing)|lower(?:s|ing)|"
            r"hurt(?:s|ing)?|worsen(?:s|ing)?)"
            r"\s+([a-z][\w \-]{2,40}?)"
            r"(?:\s+on\s+|\s+for\s+|\s+in\s+|\s+with\s+|\s+across\s+|$|\.)",
            low,
        )
        if m:
            dv_name = m.group(1).strip().rstrip(".,;:")
            return [Variable(name=dv_name, description=f"inferred DV: {dv_name}")]
        return []

    def query_prior(self, hypothesis, domain=None):
        if self.ledger is None:
            return []
        try:
            records = self.ledger._records()
        except Exception:
            return []
        signature = hashlib.sha256(
            hypothesis.strip().lower().encode("utf-8")
        ).hexdigest()[:16]
        out = []
        for r in reversed(records):
            if r.get("event") != "EXPERIMENT_PROPOSED":
                continue
            payload = r.get("payload") or {}
            if payload.get("hypothesis_signature") == signature:
                out.append(payload)
            elif domain and payload.get("domain") == domain:
                out.append(payload)
            if len(out) >= 10:
                break
        return out

    def log_proposal(self, proposal: ExperimentProposal) -> str | None:
        if self.ledger is None:
            return None
        record = self.ledger.append(
            "EXPERIMENT_PROPOSED",
            proposal.to_dict(),
            source_id="experimental_design",
            result_hash=proposal.hypothesis_signature,
        )
        return (
            record.get("record_hash", "")
            if isinstance(record, dict)
            else str(record)
        )

    def record_outcome(self, proposal_id: str, outcome: dict) -> str | None:
        if self.ledger is None:
            return None
        payload = {
            "proposal_id": proposal_id,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            **outcome,
        }
        record = self.ledger.append(
            "EXPERIMENT_OUTCOME",
            payload,
            source_id="experimental_design",
        )
        return (
            record.get("record_hash", "")
            if isinstance(record, dict)
            else str(record)
        )
