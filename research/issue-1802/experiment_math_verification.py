"""Controlled experiment: non-vacuous math-discovery verification.

Compares the baseline formalizer at commit df887f2d5075cb93fa34a2163f2eb00ca20113ac
with the candidate formalizer in this checkout across four read-only math corpora.

Metrics per mined candidate link:
- generated assertion executes without error
- qualified-id links raise NameError (baseline bug)
- assertion still accepts nodes whose evidence was corrupted to empty
  dependencies and empty type signatures (tautology indicator)

Run from repository root:
    python3 research/issue-1802/experiment_math_verification.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import types
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from barrot_agent.analysis.math_corpus_parser import load_math_nodes
from barrot_agent.analysis.math_hypothesis_formalizer import HypothesisFormalizer
from barrot_agent.analysis.math_pattern_miner import mine_patterns
from barrot_agent.rsi.evidence import EvaluationSnapshot, assess_improvement

BASE_SHA = "df887f2d5075cb93fa34a2163f2eb00ca20113ac"
CORPORA = (
    "data/math_corpus_sample.json",
    "data/math_corpus_real_sample.json",
    "data/mathlib_slice.json",
    "data/math_corpus_converged.json",
)


def _load_baseline_formalizer() -> type:
    source = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "show",
         f"{BASE_SHA}:barrot_agent/analysis/math_hypothesis_formalizer.py"],
        text=True,
    )
    module = types.ModuleType("baseline_math_hypothesis_formalizer")
    exec(compile(source, "<baseline-formalizer>", "exec"), module.__dict__)
    return module.HypothesisFormalizer


def _exec(assertion: str, by_id: dict) -> tuple[bool, str | None]:
    try:
        exec(assertion, {}, dict(by_id))
        return True, None
    except Exception as exc:  # noqa: BLE001 - experiment records failure class
        return False, type(exc).__name__


def _corrupted_accepts(assertion: str, node_a, node_b) -> bool:
    original_a = (list(node_a.dependencies), node_a.type_signature)
    original_b = (list(node_b.dependencies), node_b.type_signature)
    node_a.dependencies = []
    node_b.dependencies = []
    node_a.type_signature = ""
    node_b.type_signature = ""
    try:
        accepted, _ = _exec(assertion, {node_a.node_id: node_a, node_b.node_id: node_b})
        return accepted
    finally:
        node_a.dependencies, node_a.type_signature = original_a
        node_b.dependencies, node_b.type_signature = original_b


def main() -> int:
    baseline_cls = _load_baseline_formalizer()
    candidate_cls = HypothesisFormalizer
    corpus_results: dict[str, dict] = {}
    totals = {
        "links": 0,
        "baseline_exec_true": 0,
        "baseline_name_error": 0,
        "baseline_corrupted_accept": 0,
        "candidate_exec_true": 0,
        "candidate_name_error": 0,
        "candidate_corrupted_accept": 0,
    }

    for rel_path in CORPORA:
        path = REPO_ROOT / rel_path
        nodes = load_math_nodes(str(path))
        links = mine_patterns(nodes)
        by_id = {node.node_id: node for node in nodes}
        stats = {
            "nodes": len(nodes),
            "links": len(links),
            "baseline_exec_true": 0,
            "baseline_name_error": 0,
            "baseline_corrupted_accept": 0,
            "candidate_exec_true": 0,
            "candidate_name_error": 0,
            "candidate_corrupted_accept": 0,
            "candidate_failures": [],
        }
        for link in links:
            node_a = by_id[link["source_a"]]
            node_b = by_id[link["source_b"]]
            baseline_hyp = baseline_cls().formalize(link, node_a, node_b)
            candidate_hyp = candidate_cls().formalize(link, node_a, node_b)

            base_ok, base_err = _exec(baseline_hyp["python_assertion"], by_id)
            cand_ok, cand_err = _exec(candidate_hyp["python_assertion"], by_id)
            if base_ok:
                stats["baseline_exec_true"] += 1
            if base_err == "NameError":
                stats["baseline_name_error"] += 1
            if _corrupted_accepts(baseline_hyp["python_assertion"], node_a, node_b):
                stats["baseline_corrupted_accept"] += 1
            if cand_ok:
                stats["candidate_exec_true"] += 1
            else:
                stats["candidate_failures"].append(
                    {"source_a": link["source_a"], "source_b": link["source_b"], "error": cand_err}
                )
            if cand_err == "NameError":
                stats["candidate_name_error"] += 1
            if _corrupted_accepts(candidate_hyp["python_assertion"], node_a, node_b):
                stats["candidate_corrupted_accept"] += 1

        corpus_results[rel_path] = stats
        totals["links"] += stats["links"]
        totals["baseline_exec_true"] += stats["baseline_exec_true"]
        totals["baseline_name_error"] += stats["baseline_name_error"]
        totals["baseline_corrupted_accept"] += stats["baseline_corrupted_accept"]
        totals["candidate_exec_true"] += stats["candidate_exec_true"]
        totals["candidate_name_error"] += stats["candidate_name_error"]
        totals["candidate_corrupted_accept"] += stats["candidate_corrupted_accept"]

    baseline_snapshot = EvaluationSnapshot(
        run_id="baseline-df887f2d5",
        revision=BASE_SHA,
        metrics={
            "executable_link_count": float(totals["baseline_exec_true"]),
            "qualified_id_name_error_count": float(totals["baseline_name_error"]),
            "corrupted_evidence_accept_count": float(totals["baseline_corrupted_accept"]),
        },
    )
    candidate_snapshot = EvaluationSnapshot(
        run_id="candidate-working-tree",
        revision="uncommitted-candidate",
        metrics={
            "executable_link_count": float(totals["candidate_exec_true"]),
            "qualified_id_name_error_count": float(totals["candidate_name_error"]),
            "corrupted_evidence_accept_count": float(totals["candidate_corrupted_accept"]),
        },
    )
    assessment = assess_improvement(
        baseline_snapshot,
        candidate_snapshot,
        lower_is_better=frozenset({
            "qualified_id_name_error_count",
            "corrupted_evidence_accept_count",
        }),
    )

    output = {
        "experiment": "math_discovery_verification_non_vacuity",
        "baseline_commit": BASE_SHA,
        "candidate_revision_note": (
            "candidate_revision is the uncommitted working tree at experiment time; "
            "the tested candidate code is recorded on branch research/issue-1802-video-rsi "
            "and its exact commit SHA is in handoff.md/PR #1803."
        ),
        "corpora": list(CORPORA),
        "corpus_results": corpus_results,
        "totals": totals,
        "evidence_assessment": assessment.to_dict(),
        "limitations": [
            "Corpora are repository fixtures, not held-out external benchmarks.",
            "Passing the consistency assertion is not a formal proof or independent corroboration.",
            "RSI outcome label change is verified by unit tests, not by this metric comparison.",
        ],
    }
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
