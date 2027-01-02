#!/usr/bin/env python3
"""Converge externally retrieved evidence into Barrot's math discovery engines.

This script is the join point between an MCP retrieval session and the existing
components. It does not retrieve anything itself and it is not a second engine:

* ``barrot_agent.research.scientific_discovery.ConvergenceScenarioEngine``
  evaluates whether independent observations converge or contradict.
* ``barrot_agent.analysis.math_pattern_miner`` finds cross-domain structural
  twins.
* ``barrot_agent.analysis.math_hypothesis_formalizer`` turns a link into a
  Lean skeleton and a runnable assertion.

Input is an evidence bundle written by the agent after retrieval. Every source
must carry its URI, publisher, retrieval time, transport, parsed scope, excerpt,
excerpt hash, and a quote for every feature. A tampered excerpt or an unsupported
feature fails closed before any analysis is written.

Evidence levels are explicit: a feature is DERIVED from the quoted source text;
a convergence pattern is a computational classification; the generated Python
assertion checks structural-signature equality only and is never a proof of
mathematical equivalence.

Usage:
    python scripts/math_convergence.py --bundle <path> [--output-dir <dir>]
                                       [--no-mmi] [--deterministic]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from barrot_agent.analysis.math_hypothesis_formalizer import HypothesisFormalizer
from barrot_agent.analysis.math_pattern_miner import MathNode, mine_patterns
from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.research.scientific_discovery import (
    ConvergenceIndependence,
    ConvergenceObservation,
    ConvergenceScenarioEngine,
)

BUNDLE_VERSION = "math-convergence-evidence/1"
REPORT_VERSION = "math-convergence-report/1"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "results" / "math_convergence"
DEFAULT_MMI_LEDGER = REPO_ROOT / ".barrot" / "mmi" / "execution_ledger.jsonl"
MMI_EVENT = "math_convergence_run"

REQUIRED_SOURCE_FIELDS = (
    "source_id",
    "uri",
    "publisher",
    "title",
    "retrieved_at",
    "transport",
    "parsed_scope",
    "excerpt",
    "excerpt_sha256",
    "features",
    "feature_quotes",
    "statement",
)
REQUIRED_CONCEPT_FIELDS = ("concept_id", "domain", "label", "sources")
REQUIRED_PROBLEM_FIELDS = ("problem_id", "domain", "observations")


class ConvergenceError(RuntimeError):
    """Raised when the evidence bundle cannot support a trustworthy run."""


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _require(mapping: Mapping[str, Any], fields: Sequence[str], where: str) -> None:
    missing = [field for field in fields if field not in mapping]
    if missing:
        raise ConvergenceError(f"{where} is missing required field(s): {', '.join(missing)}")


def verify_bundle(bundle: Mapping[str, Any]) -> None:
    """Validate structure and integrity; raise before any analysis on failure."""
    if bundle.get("bundle_version") != BUNDLE_VERSION:
        raise ConvergenceError(
            f"unsupported bundle_version: {bundle.get('bundle_version')!r}"
        )
    sources = bundle.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ConvergenceError("bundle contains no sources")
    seen: set[str] = set()
    for source in sources:
        if not isinstance(source, Mapping):
            raise ConvergenceError("every source must be an object")
        _require(source, REQUIRED_SOURCE_FIELDS, f"source {source.get('source_id', '?')}")
        source_id = str(source["source_id"])
        if source_id in seen:
            raise ConvergenceError(f"duplicate source_id: {source_id}")
        seen.add(source_id)
        excerpt = str(source["excerpt"])
        if not excerpt.strip():
            raise ConvergenceError(f"source {source_id} has an empty excerpt")
        if _sha256(excerpt) != source["excerpt_sha256"]:
            raise ConvergenceError(
                f"source {source_id} excerpt hash mismatch; the excerpt changed after retrieval"
            )
        features = source["features"]
        if not isinstance(features, list) or not features:
            raise ConvergenceError(f"source {source_id} has no features")
        quotes = source["feature_quotes"]
        if not isinstance(quotes, Mapping):
            raise ConvergenceError(f"source {source_id} feature_quotes must be an object")
        for feature in features:
            quote = quotes.get(feature)
            if not isinstance(quote, str) or not quote.strip():
                raise ConvergenceError(
                    f"source {source_id} feature {feature!r} has no supporting quote"
                )
            if quote not in excerpt:
                raise ConvergenceError(
                    f"source {source_id} feature {feature!r} quote is not present in the parsed excerpt"
                )

    concepts = bundle.get("concepts")
    if not isinstance(concepts, list) or not concepts:
        raise ConvergenceError("bundle contains no concepts")
    for concept in concepts:
        if not isinstance(concept, Mapping):
            raise ConvergenceError("every concept must be an object")
        _require(concept, REQUIRED_CONCEPT_FIELDS, f"concept {concept.get('concept_id', '?')}")
        unknown = [item for item in concept["sources"] if item not in seen]
        if unknown:
            raise ConvergenceError(
                f"concept {concept['concept_id']} references unknown source(s): {', '.join(unknown)}"
            )

    for problem in bundle.get("problems") or []:
        if not isinstance(problem, Mapping):
            raise ConvergenceError("every problem must be an object")
        _require(problem, REQUIRED_PROBLEM_FIELDS, f"problem {problem.get('problem_id', '?')}")
        unknown = [item for item in problem["observations"] if item not in seen]
        if unknown:
            raise ConvergenceError(
                f"problem {problem['problem_id']} references unknown source(s): {', '.join(unknown)}"
            )
        if len(problem["observations"]) < 2:
            raise ConvergenceError(
                f"problem {problem['problem_id']} needs at least two observations"
            )


def _provenance_id(source: Mapping[str, Any]) -> str:
    payload = "|".join(
        str(source[field])
        for field in ("uri", "retrieved_at", "excerpt_sha256", "parsed_scope")
    )
    return _sha256(payload)[:32]


def _publisher_slug(publisher: Any) -> str:
    """Return a stable feature-safe token for a publisher name."""
    slug = re.sub(r"[^a-z0-9]+", "_", str(publisher).lower()).strip("_")
    return slug or "unknown"


def _observations_for(
    bundle: Mapping[str, Any],
    problem: Mapping[str, Any],
) -> list[ConvergenceObservation]:
    by_id = {source["source_id"]: source for source in bundle["sources"]}
    observations: list[ConvergenceObservation] = []
    for source_id in problem["observations"]:
        source = by_id[source_id]
        # ``source:`` is the engine's own convention for source identity. Without
        # it every pair is classified INDEPENDENT as soon as it shares a claim,
        # including two pages from the same publisher.
        features = [f"source:{_publisher_slug(source['publisher'])}", *source["features"]]
        observations.append(
            ConvergenceObservation(
                observation_id=_sha256(f"{problem['problem_id']}|{source_id}")[:32],
                track_id=source_id,
                research_problem_id=problem["problem_id"],
                statement=str(source["statement"]),
                features=features,
                source=str(source["uri"]),
                evidence_ids=[source_id],
                provenance_id=_provenance_id(source),
                independence_status=ConvergenceIndependence.UNKNOWN.value,
                confidence=float(source.get("confidence", 0.5)),
                dependencies=[],
                parent_observations=[],
            )
        )
    return observations


def run_convergence(bundle: Mapping[str, Any]) -> dict[str, Any]:
    """Run the convergence engine and the structural miner over a valid bundle."""
    verify_bundle(bundle)
    engine = ConvergenceScenarioEngine()
    analyses: dict[str, Any] = {}
    for problem in bundle.get("problems") or []:
        observations = _observations_for(bundle, problem)
        analysis = engine.analyze_observations(
            research_problem_id=problem["problem_id"],
            domain=problem["domain"],
            observations=observations,
        ).to_dict()
        analyses[problem["problem_id"]] = analysis

    by_id = {source["source_id"]: source for source in bundle["sources"]}
    nodes: list[MathNode] = []
    for concept in bundle["concepts"]:
        feature_sets = {
            tuple(sorted(by_id[source_id]["features"]))
            for source_id in concept["sources"]
        }
        if len(feature_sets) != 1:
            raise ConvergenceError(
                f"concept {concept['concept_id']} has sources that disagree on features; "
                "resolve the disagreement instead of collapsing it"
            )
        features = sorted(feature_sets.pop())
        signature = "|".join(feature.removeprefix("claim:") for feature in features)
        nodes.append(
            MathNode(
                node_id=concept["concept_id"],
                domain=concept["domain"],
                type_signature=signature,
                dependencies=features,
            )
        )

    links = mine_patterns(nodes)
    by_node = {node.node_id: node for node in nodes}
    formalizer = HypothesisFormalizer()
    formalized: list[dict[str, Any]] = []
    for link in links:
        hypothesis = formalizer.formalize(
            link, by_node[link["source_a"]], by_node[link["source_b"]]
        )
        verified = True
        error = ""
        try:
            exec(
                hypothesis["python_assertion"],
                {"__builtins__": {"set": set, "__import__": __import__, "locals": locals}},
                dict(by_node),
            )  # noqa: S102 - generated assertion over local node objects
        except Exception as exc:  # noqa: BLE001 - report, never crash the run
            verified = False
            error = type(exc).__name__
        formalized.append(
            {
                "link": link,
                "hypothesis": hypothesis,
                "assertion_executed": verified,
                "error": error,
            }
        )

    status_counts: dict[str, int] = {}
    contradictions: list[dict[str, Any]] = []
    converging: set[str] = set()
    source_by_id = {source["source_id"]: source for source in bundle["sources"]}
    for analysis in analyses.values():
        analysis["converging_features"] = [
            feature
            for feature in analysis.get("converging_features") or []
            if feature.startswith("claim:")
        ]
        for pattern in analysis.get("patterns") or []:
            evidence_ids = [
                item for item in pattern.get("supporting_evidence") or [] if item in source_by_id
            ]
            publishers = sorted(
                {str(source_by_id[item]["publisher"]) for item in evidence_ids}
            )
            pattern["common_claims"] = [
                feature
                for feature in pattern.get("common_features") or []
                if feature.startswith("claim:")
            ]
            pattern["publishers"] = publishers
            pattern["publisher_independence"] = (
                "PARTIALLY_INDEPENDENT"
                if len(publishers) < len(evidence_ids)
                else "INDEPENDENT"
            )
            status = str(pattern.get("status"))
            status_counts[status] = status_counts.get(status, 0) + 1
        contradictions.extend(analysis.get("contradictions") or [])
        converging.update(
            feature
            for feature in analysis.get("converging_features") or []
            if feature.startswith("claim:")
        )

    return {
        "report_version": REPORT_VERSION,
        "bundle_version": bundle.get("bundle_version"),
        "retrieval": {
            "mcp_servers_used": list(bundle.get("mcp_servers_used") or []),
            "mcp_failures": list(bundle.get("mcp_failures") or []),
            "discovery_queries": list((bundle.get("discovery") or {}).get("queries") or []),
        },
        "sources": [
            {
                "source_id": source["source_id"],
                "uri": source["uri"],
                "publisher": source["publisher"],
                "retrieved_at": source["retrieved_at"],
                "transport": source["transport"],
                "parsed_scope": source["parsed_scope"],
                "excerpt_sha256": source["excerpt_sha256"],
                "features": source["features"],
            }
            for source in bundle["sources"]
        ],
        "analyses": analyses,
        "pattern_status_counts": dict(sorted(status_counts.items())),
        "contradictions": contradictions,
        "converging_features": sorted(converging),
        "miner": {
            "nodes": [
                {
                    "node_id": node.node_id,
                    "domain": node.domain,
                    "type_signature": node.type_signature,
                    "dependencies": node.dependencies,
                }
                for node in nodes
            ],
            "links": links,
            "formalized": formalized,
            "assertions_executed": sum(
                1 for item in formalized if item["assertion_executed"]
            ),
            "assertions_failed": sum(
                1 for item in formalized if not item["assertion_executed"]
            ),
        },
        "limitations": [
            "Features are DERIVED from quoted source text, not extracted by a formal parser.",
            "Convergence is a computational classification of shared features, not mathematical proof.",
            "The generated assertion checks structural-signature equality only; it is not a categorical equivalence proof.",
            "Publisher identity comes from the bundle's publisher field and is passed to the engine as source: features; shared ownership or syndication is not detected.",
            "The engine's confidence formula counts every shared feature, including the source: metadata token, so a same-publisher partial pair can score above a cross-publisher pair.",
            "Wikipedia and nLab are secondary expository sources; they are not peer-reviewed primary literature.",
            "The documented but unimplemented inverse-bearing monoid case (group vs monoid) is out of scope for this bundle.",
        ],
    }


def render_markdown(report: Mapping[str, Any], *, generated_at: str | None) -> str:
    lines: list[str] = []
    add = lines.append
    add("# Math convergence report")
    add("")
    add(f"- Report: `{report['report_version']}`")
    if generated_at:
        add(f"- Generated: `{generated_at}`")
    add(f"- Sources: {len(report['sources'])}")
    add("")
    retrieval = report.get("retrieval") or {}
    add("## Retrieval")
    add(f"- MCP servers used: {', '.join(retrieval.get('mcp_servers_used') or []) or 'none'}")
    add(f"- Discovery queries: {len(retrieval.get('discovery_queries') or [])}")
    for failure in retrieval.get("mcp_failures") or []:
        add(
            f"- MCP failure: `{failure.get('server')}` / `{failure.get('operation')}` "
            f"on `{failure.get('uri')}` — {failure.get('error')}"
        )
    add("")
    add("## Sources")
    add("| ID | Publisher | Retrieved | Transport | Scope | Excerpt SHA-256 |")
    add("|---|---|---|---|---|---|")
    for source in report["sources"]:
        add(
            f"| `{source['source_id']}` | {source['publisher']} | {source['retrieved_at']} | "
            f"`{source['transport']}` | {source['parsed_scope']} | `{source['excerpt_sha256'][:16]}…` |"
        )
    add("")
    add("## Convergence")
    for problem_id, analysis in report["analyses"].items():
        add(f"### `{problem_id}`")
        add(f"- Status: `{analysis.get('evidence_status')}`")
        add(f"- Converging claims: {', '.join(analysis.get('converging_features') or []) or 'none'}")
        add(f"- Patterns: {len(analysis.get('patterns') or [])}; contradictions: {len(analysis.get('contradictions') or [])}")
        for pattern in analysis.get("patterns") or []:
            add(
                f"  - `{pattern.get('status')}` [{', '.join(pattern.get('observations') or [])}] "
                f"common_claims={', '.join(pattern.get('common_claims') or []) or 'none'} "
                f"publisher_independence={pattern.get('publisher_independence')} "
                f"publishers={', '.join(pattern.get('publishers') or []) or 'none'} "
                f"confidence={pattern.get('confidence')}"
            )
        add("")
    add("## Structural miner")
    for node in report["miner"]["nodes"]:
        add(f"- `{node['node_id']}` ({node['domain']}): `{node['type_signature']}`")
    add("")
    for item in report["miner"]["formalized"]:
        link = item["link"]
        add(
            f"- `{link['source_a']}` ↔ `{link['source_b']}`: assertion "
            f"{'executed' if item['assertion_executed'] else 'FAILED'}"
        )
        add(f"  - `{item['hypothesis']['lean_skeleton']}`")
        add(f"  - `{item['hypothesis']['python_assertion']}`")
    add("")
    add("## Limitations")
    for item in report["limitations"]:
        add(f"- {item}")
    add("")
    return "\n".join(lines)


def append_mmi(
    report: Mapping[str, Any],
    *,
    bundle_path: Path,
    report_path: Path,
    ledger_path: Path,
) -> dict[str, Any]:
    ledger = MMILedger(ledger_path)
    report_bytes = report_path.read_bytes()
    payload = {
        "bundle": bundle_path.name,
        "bundle_sha256": _sha256(bundle_path.read_text(encoding="utf-8")),
        "report": report_path.name,
        "report_sha256": hashlib.sha256(report_bytes).hexdigest(),
        "source_count": len(report["sources"]),
        "source_uris": [source["uri"] for source in report["sources"]],
        "source_hashes": [source["excerpt_sha256"] for source in report["sources"]],
        "pattern_status_counts": report["pattern_status_counts"],
        "contradiction_count": len(report["contradictions"]),
        "link_count": len(report["miner"]["links"]),
        "assertions_executed": report["miner"]["assertions_executed"],
        "assertions_failed": report["miner"]["assertions_failed"],
        "research_problem_ids": sorted(report["analyses"]),
    }
    return ledger.append(
        MMI_EVENT,
        payload,
        source_id=payload["bundle_sha256"][:32],
        result_hash=payload["report_sha256"],
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--mmi-ledger", type=Path, default=DEFAULT_MMI_LEDGER)
    parser.add_argument("--no-mmi", action="store_true")
    parser.add_argument("--deterministic", action="store_true")
    args = parser.parse_args(argv)

    bundle_path = args.bundle.expanduser().resolve()
    try:
        bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"cannot read bundle: {exc}", file=sys.stderr)
        return 2

    try:
        report = run_convergence(bundle)
    except ConvergenceError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - never claim success on an unexpected failure
        print(f"refused: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    generated_at = (
        None
        if args.deterministic
        else datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    )
    report["generated_at"] = generated_at

    output_dir = args.output_dir.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = (
        "deterministic"
        if args.deterministic
        else datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    )
    report_path = output_dir / f"report-{stamp}.json"
    markdown_path = output_dir / f"report-{stamp}.md"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    markdown_path.write_text(
        render_markdown(report, generated_at=generated_at), encoding="utf-8"
    )

    if not args.no_mmi:
        try:
            append_mmi(
                report,
                bundle_path=bundle_path,
                report_path=report_path,
                ledger_path=args.mmi_ledger,
            )
        except Exception as exc:  # fail closed: the report exists, the trace does not
            print(f"refused: MMI append failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 3

    print(f"report: {report_path}")
    print(f"markdown: {markdown_path}")
    print(
        "patterns: "
        + ", ".join(
            f"{status}={count}"
            for status, count in report["pattern_status_counts"].items()
        )
    )
    print(
        f"links: {len(report['miner']['links'])}; "
        f"assertions executed: {report['miner']['assertions_executed']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
