#!/usr/bin/env python3
"""CAC-001 source inventory.

Builds a TRACE-5 graded inventory of primary sources for the five theories in
the CAC-001 directive. Reuses the existing retrieval and grading path in
`scripts/re_v2.py`; no second ingestion system is created.

Every stored quote is a literal substring of the retrieved abstract, checked by
`grade()` at build time. When a publisher deposits no abstract, the record is
graded E: existence verified, content not verified.

Usage: python3 scripts/cac001_sources.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.re_v2 import grade, retrieve  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "research" / "cac001_sources.json"
PROBLEM = (
    "CAC-001: which computational mechanisms associated with consciousness "
    "have operational analogues in Barrot?"
)
DATE = "2026-12-01"


def spec(id_, theory, doi, title, claim, falsifier, does_not_show):
    return {
        "id": id_,
        "theory": theory,
        "problem": f"[{theory}] {claim}",
        "claim": claim,
        "request": ["doi", doi],
        "expected_title_fragment": title,
        "falsifier": falsifier,
        "does_not_show": does_not_show,
    }


SPECS = [
    spec(
        "gnw-dehaene-2011", "GNW", "10.1016/j.neuron.2011.03.018",
        "Experimental and Theoretical Approaches to Conscious Processing",
        "Conscious access is modelled as global broadcasting of information "
        "in a distributed cortical workspace.",
        "a reportable conscious content that is not globally available to other processes",
        "which brain events are necessary or sufficient for experience",
    ),
    spec(
        "gnw-mashour-2020", "GNW", "10.1016/j.neuron.2020.01.026",
        "Conscious Processing and the Global Neuronal Workspace Hypothesis",
        "The global neuronal workspace hypothesis is presented as a testable "
        "framework for conscious processing.",
        "a workspace prediction about access that fails under direct cortical recording",
        "that workspace activity is identical to subjective experience",
    ),
    spec(
        "iit-tononi-2004", "IIT", "10.1186/1471-2202-5-42",
        "An information integration theory of consciousness",
        "Consciousness is identified with integrated information generated "
        "by a system's causal structure.",
        "two systems with identical integrated information and different reported experience",
        "how to measure integrated information in a human brain without approximation",
    ),
    spec(
        "iit-oizumi-2014", "IIT", "10.1371/journal.pcbi.1003588",
        "From the Phenomenology to the Mechanisms of Consciousness",
        "IIT 3.0 derives mechanisms of consciousness from phenomenological axioms.",
        "a system satisfying the axioms that reports no experience",
        "that the axioms are the only self-evident starting point",
    ),
    spec(
        "iit-4-2023", "IIT", "10.1371/journal.pcbi.1011465",
        "Integrated information theory (IIT) 4.0",
        "IIT 4.0 formalises the properties of phenomenal existence in operational terms.",
        "a formal IIT 4.0 structure with no corresponding experience",
        "that the formalism is computationally tractable at brain scale",
    ),
    spec(
        "pp-rao-ballard-1999", "PREDICTIVE_PROCESSING", "10.1038/4580",
        "Predictive coding in the visual cortex",
        "Visual cortex is modelled as predictive coding with error signals "
        "between hierarchical levels.",
        "a cortical response that cannot be explained by prediction error",
        "that the whole brain, including action, is predictive",
    ),
    spec(
        "pp-clark-2013", "PREDICTIVE_PROCESSING", "10.1017/S0140525X12000477",
        "Whatever next? Predictive brains, situated agents",
        "Brains are prediction machines that minimise prediction error "
        "through perception and action.",
        "a cognitive capacity that requires no predictive model",
        "that prediction error is the only learning signal",
    ),
    spec(
        "hot-lau-rosenthal-2011", "HOT", "10.1016/j.tics.2011.05.009",
        "Empirical support for higher-order theories of conscious awareness",
        "Higher-order theories claim awareness depends on meta-representation "
        "of first-order states.",
        "awareness with no higher-order representation of the state",
        "which higher-order format the brain actually uses",
    ),
    spec(
        "hot-fleming-2020", "HOT", "10.1093/nc/niz020",
        "Awareness as inference in a higher-order state space",
        "Awareness is modelled as inference in a higher-order state space.",
        "a report of awareness that no higher-order inference could produce",
        "that the model explains phenomenal rather than access consciousness",
    ),
    spec(
        "ai-friston-2017", "ACTIVE_INFERENCE", "10.1162/NECO_a_00912",
        "Active Inference: A Process Theory",
        "Active inference specifies a process theory of belief updating and action selection.",
        "behaviour that minimises expected free energy but is not selected by it",
        "that the brain implements the message passing literally",
    ),
]


def quote(abstract: str) -> str:
    """Return a literal substring of the abstract; empty when there is none."""
    text = abstract.strip()
    if text.lower().startswith("abstract "):
        text = text[9:].strip()
    return text[:120].strip() if len(text) >= 40 else ""


def build() -> int:
    records = []
    for item in SPECS:
        evidence = retrieve(item["request"])
        chosen = quote(evidence.get("abstract", ""))
        graded = grade({**item, "quotes": [chosen] if chosen else []}, evidence)
        graded["theory"] = item["theory"]
        records.append(graded)

    payload = {
        "problem": PROBLEM,
        "method": "reverse-engineering v2 (TRACE-5), CAC-001 build",
        "built_at": DATE,
        "records": records,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    counts: dict[str, int] = {}
    per_theory: dict[str, int] = {}
    for record in records:
        counts[record["status"]] = counts.get(record["status"], 0) + 1
        if record["status"] == "Q":
            per_theory[record["theory"]] = per_theory.get(record["theory"], 0) + 1
    print(json.dumps({
        "file": str(OUT.relative_to(ROOT)),
        "records": len(records),
        "grades": counts,
        "theories_with_a_verified_quote": per_theory,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(build())
