"""Tests for the external-evidence -> math-discovery conductor.

The conductor is the only join between retrieved sources and the existing
engines, so the tests cover the failure modes that would make a report
untrustworthy: a changed excerpt, a feature without a quote, sources that
disagree on a concept's features, and a missing MMI trace.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from barrot_agent.ingestion.mmi_ledger import MMILedger
from scripts import math_convergence as conductor

GROUP_CLAIMS = {
    "binary_operation": "a binary operation",
    "associativity": "associativity holds",
    "identity": "an identity element",
    "inverse": "inverse elements",
}
MONOID_CLAIMS = {
    "binary_operation": "a binary operation",
    "associativity": "associativity holds",
    "identity": "an identity element",
}


def _source(
    source_id: str,
    publisher: str,
    claims: dict[str, str],
    *,
    statement: str | None = None,
) -> dict:
    quotes = {f"claim:{name}": text for name, text in claims.items()}
    excerpt = "\n…\n".join(quotes.values())
    return {
        "source_id": source_id,
        "uri": f"https://example.org/{source_id}",
        "publisher": publisher,
        "title": source_id,
        "retrieved_at": "2026-12-14T00:00:00+00:00",
        "transport": "test",
        "parsed_scope": "full quoted fragment",
        "excerpt": excerpt,
        "excerpt_sha256": hashlib.sha256(excerpt.encode("utf-8")).hexdigest(),
        "features": list(quotes),
        "feature_quotes": quotes,
        "statement": statement or f"{source_id} defines the structure.",
        "confidence": 0.6,
    }


def _bundle(sources: list[dict], concepts: list[dict], problems: list[dict] | None = None) -> dict:
    return {
        "bundle_version": conductor.BUNDLE_VERSION,
        "sources": sources,
        "concepts": concepts,
        "problems": problems or [],
    }


def _twin_bundle() -> dict:
    group_a = _source("algebra_group", "Wikipedia", GROUP_CLAIMS)
    group_b = _source("category_group", "nLab", GROUP_CLAIMS)
    magma = _source("algebra_magma", "Wikipedia", {"binary_operation": "a binary operation"})
    return _bundle(
        [group_a, group_b, magma],
        [
            {
                "concept_id": "algebra_group",
                "domain": "abstract_algebra",
                "label": "group",
                "sources": ["algebra_group"],
            },
            {
                "concept_id": "category_group",
                "domain": "category_theory",
                "label": "group object",
                "sources": ["category_group"],
            },
            {
                "concept_id": "algebra_magma",
                "domain": "abstract_algebra",
                "label": "magma",
                "sources": ["algebra_magma"],
            },
        ],
    )


def _publisher_bundle() -> dict:
    wiki_a = _source("wiki_a", "Wikipedia", MONOID_CLAIMS)
    wiki_b = _source("wiki_b", "Wikipedia", MONOID_CLAIMS)
    nlab_c = _source("nlab_c", "nLab", MONOID_CLAIMS)
    return _bundle(
        [wiki_a, wiki_b, nlab_c],
        [
            {
                "concept_id": "monoid",
                "domain": "abstract_algebra",
                "label": "monoid",
                "sources": ["wiki_a", "wiki_b", "nlab_c"],
            }
        ],
        [
            {
                "problem_id": "monoid_internalization",
                "domain": "category_theory",
                "observations": ["wiki_a", "wiki_b", "nlab_c"],
            }
        ],
    )


def test_miner_links_cross_domain_twins() -> None:
    report = conductor.run_convergence(_twin_bundle())

    links = {
        frozenset((item["source_a"], item["source_b"]))
        for item in report["miner"]["links"]
    }
    assert links == {frozenset(("algebra_group", "category_group"))}
    assert report["miner"]["assertions_executed"] == 1
    assert report["miner"]["assertions_failed"] == 0


def test_same_publisher_pair_is_partial_convergence() -> None:
    report = conductor.run_convergence(_publisher_bundle())

    analysis = report["analyses"]["monoid_internalization"]
    assert report["pattern_status_counts"] == {
        "CONVERGENCE": 2,
        "PARTIAL_CONVERGENCE": 1,
    }
    assert analysis["converging_features"] == [
        "claim:associativity",
        "claim:binary_operation",
        "claim:identity",
    ]
    assert report["converging_features"] == analysis["converging_features"]

    by_evidence = {
        frozenset(pattern["supporting_evidence"]): pattern
        for pattern in analysis["patterns"]
    }
    same_publisher = by_evidence[frozenset(("wiki_a", "wiki_b"))]
    assert same_publisher["status"] == "PARTIAL_CONVERGENCE"
    assert same_publisher["publisher_independence"] == "PARTIALLY_INDEPENDENT"
    assert same_publisher["publishers"] == ["Wikipedia"]
    assert same_publisher["common_claims"] == [
        "claim:associativity",
        "claim:binary_operation",
        "claim:identity",
    ]

    cross_publisher = by_evidence[frozenset(("wiki_a", "nlab_c"))]
    assert cross_publisher["status"] == "CONVERGENCE"
    assert cross_publisher["publisher_independence"] == "INDEPENDENT"


def test_changed_excerpt_is_refused() -> None:
    bundle = _twin_bundle()
    bundle["sources"][0]["excerpt"] += " tampered"

    with pytest.raises(conductor.ConvergenceError, match="hash mismatch"):
        conductor.run_convergence(bundle)


def test_feature_without_quote_is_refused() -> None:
    source = _source("wiki_a", "Wikipedia", MONOID_CLAIMS)
    source["excerpt"] = "alpha"
    source["excerpt_sha256"] = hashlib.sha256(b"alpha").hexdigest()
    source["feature_quotes"]["claim:identity"] = "beta"
    bundle = _bundle(
        [source, _source("nlab_b", "nLab", MONOID_CLAIMS)],
        [
            {
                "concept_id": "monoid",
                "domain": "abstract_algebra",
                "label": "monoid",
                "sources": ["wiki_a"],
            }
        ],
    )

    with pytest.raises(conductor.ConvergenceError, match="quote is not present"):
        conductor.run_convergence(bundle)


def test_concept_feature_disagreement_is_refused() -> None:
    bundle = _bundle(
        [
            _source("wiki_a", "Wikipedia", GROUP_CLAIMS),
            _source("wiki_b", "Wikipedia", MONOID_CLAIMS),
        ],
        [
            {
                "concept_id": "group",
                "domain": "abstract_algebra",
                "label": "group",
                "sources": ["wiki_a", "wiki_b"],
            }
        ],
    )

    with pytest.raises(conductor.ConvergenceError, match="disagree on features"):
        conductor.run_convergence(bundle)


def test_main_writes_report_and_appends_verifiable_mmi(tmp_path: Path) -> None:
    bundle_path = tmp_path / "evidence.json"
    bundle_path.write_text(json.dumps(_twin_bundle()), encoding="utf-8")
    output_dir = tmp_path / "out"
    ledger_path = tmp_path / "ledger.jsonl"

    code = conductor.main(
        [
            "--bundle",
            str(bundle_path),
            "--output-dir",
            str(output_dir),
            "--mmi-ledger",
            str(ledger_path),
            "--deterministic",
        ]
    )

    assert code == 0
    assert (output_dir / "report-deterministic.json").exists()
    assert (output_dir / "report-deterministic.md").exists()
    ledger = MMILedger(ledger_path)
    assert ledger.verify() is True
    records = ledger._records()
    assert len(records) == 1
    assert records[0]["event"] == conductor.MMI_EVENT
    assert records[0]["payload"]["bundle_sha256"] == hashlib.sha256(
        bundle_path.read_bytes()
    ).hexdigest()
    assert records[0]["payload"]["link_count"] == 1


def test_main_fails_closed_when_mmi_append_fails(tmp_path: Path) -> None:
    bundle_path = tmp_path / "evidence.json"
    bundle_path.write_text(json.dumps(_twin_bundle()), encoding="utf-8")
    output_dir = tmp_path / "out"
    ledger_directory = tmp_path / "ledger_is_a_directory"
    ledger_directory.mkdir()

    code = conductor.main(
        [
            "--bundle",
            str(bundle_path),
            "--output-dir",
            str(output_dir),
            "--mmi-ledger",
            str(ledger_directory),
            "--deterministic",
        ]
    )

    assert code == 3
    assert (output_dir / "report-deterministic.json").exists()
