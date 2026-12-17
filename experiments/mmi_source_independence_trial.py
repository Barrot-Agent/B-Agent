"""Bounded synthetic experiment for MMI source-independence validation."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from barrot_agent.mmi_v1 import (
    MMIEngine,
    ParseState,
    ProvenanceClass,
    SourceRecord,
    EvidenceRecord,
    canonical_claim_id,
)
from barrot_agent.evolution.source_independence import (
    SourceIndependenceEngine,
    canonical_publisher_group,
)

TRIALS_PER_GROUP = 6
OUTPUT = Path("data/experiments/mmi_source_independence_trial.json")


def run_case(index: int, independent: bool) -> dict:
    claim = f"Synthetic corroboration claim {index}"
    claim_id = canonical_claim_id(claim)

    urls = (
        [f"https://publisher-a.example/article-{index}",
         f"https://publisher-b.example/article-{index}"]
        if independent
        else [f"https://publisher-a.example/article-{index}-one",
              f"https://publisher-a.example/article-{index}-two"]
    )

    source_ids = [f"s{index}-1", f"s{index}-2"]
    evidence_ids = [f"e{index}-1", f"e{index}-2"]

    engine = MMIEngine()
    record = engine.create_record(
        f"mmi-independence-{index}",
        {"experiment": "source-independence"},
        {"origin": "synthetic-test-fixture"},
    )

    source_items = []

    for source_id, evidence_id, url in zip(
        source_ids, evidence_ids, urls
    ):
        publisher = canonical_publisher_group(url)

        record.source_graph.append(
            SourceRecord(
                source_id=source_id,
                uri=url,
                provenance_class=ProvenanceClass.EXTERNAL_PRIMARY,
                independence_group=publisher,
            )
        )

        record.evidence.append(
            EvidenceRecord(
                evidence_id=evidence_id,
                claim=claim,
                claim_id=claim_id,
                state=ParseState.OBSERVED,
                source_ids=[source_id],
                supporting=True,
            )
        )

        source_items.append({
            "source": publisher,
            "source_url": url,
        })

    groups = SourceIndependenceEngine().independent_sources(source_items)
    independent_count = len(groups)

    # Baseline: naive counting treats two distinct article URLs as
    # two corroborating sources, regardless of publisher identity.
    baseline_accepts = len(set(urls)) >= 2

    # MMI: actual claim-bound validation, including publisher identity.
    result = {
        "status": "CORROBORATED",
        "claim_id": claim_id,
        "supporting_evidence_ids": evidence_ids,
        "independent_source_ids": source_ids,
        "independent_sources": independent_count,
    }

    mmi_accepts = record._claim_bound_corroboration(result)

    return {
        "case": index,
        "expected_independent": independent,
        "publisher_groups": sorted(groups),
        "baseline_accepts": baseline_accepts,
        "mmi_accepts": mmi_accepts,
        "correct_mmi_decision": mmi_accepts == independent,
    }


def main():
    cases = []

    for index in range(1, TRIALS_PER_GROUP + 1):
        cases.append(run_case(index, independent=False))

    for index in range(
        TRIALS_PER_GROUP + 1,
        (TRIALS_PER_GROUP * 2) + 1,
    ):
        cases.append(run_case(index, independent=True))

    negative = [c for c in cases if not c["expected_independent"]]
    positive = [c for c in cases if c["expected_independent"]]

    def rate(numerator, denominator):
        return numerator / denominator if denominator else 0.0

    baseline_false_positive = rate(
        sum(c["baseline_accepts"] for c in negative),
        len(negative),
    )
    mmi_false_positive = rate(
        sum(c["mmi_accepts"] for c in negative),
        len(negative),
    )
    mmi_true_positive = rate(
        sum(c["mmi_accepts"] for c in positive),
        len(positive),
    )

    report = {
        "experiment": "MMI source-independence filtering",
        "status": "SYNTHETIC_FIXTURE_TEST_NOT_EXTERNAL_VALIDATION",
        "hypothesis": (
            "MMI rejects apparent corroboration when multiple articles "
            "originate from the same publisher."
        ),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "trial_count": len(cases),
        "metrics": {
            "baseline_false_positive_rate": baseline_false_positive,
            "mmi_false_positive_rate": mmi_false_positive,
            "mmi_true_positive_rate": mmi_true_positive,
            "mmi_decision_accuracy": rate(
                sum(c["correct_mmi_decision"] for c in cases),
                len(cases),
            ),
        },
        "acceptance_checks": {
            "same_publisher_rejected": all(
                not c["mmi_accepts"] for c in negative
            ),
            "independent_publishers_accepted": all(
                c["mmi_accepts"] for c in positive
            ),
            "all_decisions_correct": all(
                c["correct_mmi_decision"] for c in cases
            ),
        },
        "cases": cases,
        "promotion": "NOT_AUTHORIZED",
        "limitations": [
            "Synthetic fixtures only; no external research was acquired.",
            "This tests MMI validation, not real-world publisher attribution.",
            "No RSI capability was changed or promoted.",
        ],
    }

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )

    print(json.dumps({
        "status": report["status"],
        "trial_count": report["trial_count"],
        "metrics": report["metrics"],
        "acceptance_checks": report["acceptance_checks"],
        "report": str(OUTPUT),
    }, indent=2))

    if not all(report["acceptance_checks"].values()):
        raise SystemExit("FAIL: MMI source-independence acceptance check failed.")

    print("\nPASS: All synthetic MMI acceptance checks passed.")


if __name__ == "__main__":
    main()
