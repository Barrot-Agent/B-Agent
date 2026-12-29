"""Deterministic, LLM-free hypothesis generation for the RSI loop.

The loop can evaluate a proposal and record whether it was promoted, but it had
no way to ask its own next question. This closes that gap: it reads recorded
outcomes and the existing proposal definitions and emits candidate hypotheses
that ``ExperimentalDesigner.propose`` turns into structured experiments.

  failure_analysis  non-promoted outcomes reframed as claims about conditions.
  mutation          numeric proposal parameters rescaled by 0.5x and 2.0x.

Every hypothesis carries a 16-char sha256 signature of its normalized text, so
duplicates are detectable and stable across runs and machines.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field

__all__ = [
    "Hypothesis",
    "generate_from_failures",
    "generate_from_mutations",
    "generate_from_audio_mutations",
    "score_hypothesis",
    "generate_all",
]

NON_PROMOTED = frozenset({"reverted", "rejected_neutral"})
_NUMBER = re.compile(r"([+-]?\d+\.?\d*)")
_DELTA_LEVELS = [0.5, 1.0, 2.0]
_PROMOTE_RATE_DV = [{"name": "promote_rate", "unit": "%"}]
_FAILURE_FRAMING = {
    "reverted": "the proposal's delta may be too large for the current baseline range",
    "rejected_neutral": "the proposal's effect may be too small to clear baseline noise",
}


def _signature(text: str) -> str:
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _fmt(value: float) -> str:
    return f"{value:g}"


@dataclass
class Hypothesis:
    """One candidate claim, ready for ``ExperimentalDesigner.propose``."""

    hypothesis: str
    rationale: str
    source: str
    signature: str
    parent: str = ""
    suggested_iv: dict | None = None
    suggested_dvs: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _make(hypothesis, rationale, source, parent="", iv=None, dvs=None):
    return Hypothesis(
        hypothesis, rationale, source, _signature(hypothesis), parent, iv,
        [dict(d) for d in dvs] if dvs else [],
    )


def _labels(trial_history) -> list[str]:
    """Normalize str / dict / results.json inputs into ordered outcome labels."""
    if isinstance(trial_history, dict):
        items = [i for v in trial_history.values() if isinstance(v, list) for i in v]
    elif isinstance(trial_history, (list, tuple)):
        items = list(trial_history)
    else:
        return []
    out = []
    for item in items:
        if isinstance(item, str):
            label = item
        elif isinstance(item, dict):
            label = item.get("outcome")
        else:
            label = None
        if isinstance(label, str) and label.strip():
            out.append(label.strip())
    return out


def generate_from_failures(trial_history) -> list[Hypothesis]:
    """Turn non-promoted outcomes into claims about the conditions that failed."""
    labels = _labels(trial_history)
    failures = [label for label in labels if label in NON_PROMOTED]
    if not failures:
        return []
    out = []
    for label in sorted(set(failures)):
        count = failures.count(label)
        claim = _FAILURE_FRAMING.get(label, "the proposal may not match the current baseline range")
        out.append(
            _make(
                hypothesis=f"When outcome is {label}, {claim}",
                rationale=(
                    f"{count} of {len(labels)} recorded outcomes were {label}; "
                    "scaling delta_scale is the cheapest discriminating test."
                ),
                source="failure_analysis",
                iv={"name": "delta_scale", "levels": list(_DELTA_LEVELS)},
                dvs=_PROMOTE_RATE_DV,
            )
        )
    return out


def generate_from_mutations(proposals: dict | None = None) -> list[Hypothesis]:
    """Rescale every numeric proposal parameter by 0.5x and 2.0x."""
    if proposals is None:
        from barrot_agent.rsi.loop import PROPOSALS

        proposals = PROPOSALS
    if not isinstance(proposals, dict):
        raise TypeError("proposals must be a mapping of key -> proposal")

    out = []
    for key in sorted(proposals):
        prop = proposals[key]
        description = (
            prop.get("description") if isinstance(prop, dict)
            else getattr(prop, "description", None)
        )
        if not isinstance(description, str):
            continue
        match = _NUMBER.search(description)
        if match is None:
            continue
        value = float(match.group(1))
        for scale in (0.5, 2.0):
            variant = value * scale
            out.append(
                _make(
                    hypothesis=(
                        f"Scaling {key} from {_fmt(value)} to {_fmt(variant)} "
                        "improves promote rate"
                    ),
                    rationale=(
                        f"{key} is {_fmt(value)} per its description "
                        f"({description!r}); a {_fmt(scale)}x step tests whether "
                        "the promote rate is sensitive to step size."
                    ),
                    source="mutation",
                    parent=key,
                    iv={"name": key, "levels": [value, variant]},
                    dvs=_PROMOTE_RATE_DV,
                )
            )
    return out


def score_hypothesis(h: Hypothesis, prior_evidence) -> float:
    """Rank a candidate in [0, 1] by novelty (60%) and parent evidence (40%)."""
    prior = list(prior_evidence or [])
    signatures: set[str] = set()
    parents: list[str] = []
    for entry in prior:
        if isinstance(entry, Hypothesis):
            signatures.add(entry.signature)
            parents.append(entry.parent)
        elif isinstance(entry, str):
            signatures.add(entry)
        elif isinstance(entry, dict):
            sig = entry.get("signature") or entry.get("hypothesis_signature")
            if isinstance(sig, str):
                signatures.add(sig)
            parent = entry.get("parent")
            parents.append(parent if isinstance(parent, str) else "")

    novelty = 0.0 if h.signature in signatures else 1.0
    # A parentless hypothesis has no proposal lineage to accumulate evidence for.
    evidence = 0.0
    if h.parent:
        evidence = min(1.0, sum(1 for p in parents if p == h.parent) / 5.0)
    return round(0.6 * novelty + 0.4 * evidence, 3)



_AUDIO_DSP_VARIANTS = (
    ("gain_db", 0.0, (-1.5, 1.5, 3.0)),
    ("stereo_width", 1.0, (0.85, 1.15, 1.3)),
    ("limiter_ceiling_db", -1.0, (-1.5, -0.75, -0.5)),
    ("fade_seconds", 0.0, (0.25, 0.5, 1.0)),
)
_AUDIO_SCORE_DV = [{"name": "audio_qc_score", "unit": "score"}]


def generate_from_audio_mutations() -> list[Hypothesis]:
    """Generate bounded audio DSP parameter variants validated against DspTransform."""
    from dataclasses import replace
    from barrot_agent.science.audio_adapter import DspTransform

    base = DspTransform()
    out: list[Hypothesis] = []
    for param, default_val, levels in _AUDIO_DSP_VARIANTS:
        for target in levels:
            if target == default_val:
                continue
            # Validate candidate against DspTransform bounds via replace()
            replace(base, **{param: target})
            out.append(
                _make(
                    hypothesis=(
                        f"Adjusting audio DSP {param} from {_fmt(default_val)} "
                        f"to {_fmt(target)} improves master audio QC score"
                    ),
                    rationale=(
                        f"Bounded audio mastering mutation on {param} within "
                        "DspTransform limits; evaluated via AudioQualityLedger."
                    ),
                    source="audio_mutation",
                    parent=f"audio_dsp:{param}",
                    iv={"name": param, "levels": [default_val, target]},
                    dvs=_AUDIO_SCORE_DV,
                )
            )
    return out


def generate_all(
    trial_history=None,
    proposals=None,
    prior_evidence=None,
    exclude_signatures=None,
) -> list[Hypothesis]:
    """Generate, deduplicate by signature (first wins), and rank descending."""
    excluded = set(exclude_signatures or ())
    candidates = generate_from_failures(trial_history or [])
    candidates.extend(generate_from_mutations(proposals))
    candidates.extend(generate_from_audio_mutations())
    candidates.extend(generate_from_composition_mutations())

    unique: dict[str, Hypothesis] = {}
    for candidate in candidates:
        if candidate.signature in excluded:
            continue
        unique.setdefault(candidate.signature, candidate)

    prior = list(prior_evidence or [])
    return sorted(
        unique.values(),
        key=lambda h: (-score_hypothesis(h, prior), h.signature),
    )

def generate_from_composition_mutations() -> list[Hypothesis]:
    """One-shot composition hypotheses from REAL_PROPOSALS entries with mutation_fn."""
    from barrot_agent.rsi.real_proposals import REAL_PROPOSALS
    out = []
    for key, prop in sorted(REAL_PROPOSALS.items()):
        if not isinstance(prop, dict) or "mutation_fn" not in prop:
            continue
        desc = prop.get("description", "")
        out.append(
            _make(
                hypothesis=f"Composition mutation {key}: {desc}",
                rationale="proposes a composition-level change to the brief",
                source="composition_mutation",
                parent=key,
                iv={"name": key, "kind": "composition", "levels": [0, 1]},
                dvs=_PROMOTE_RATE_DV,
            )
        )
    return out

