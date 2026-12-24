"""Cycle 1 read-only MMI ingest + source-independence demonstration.

Uses only existing repository modules and a temporary MMI ledger; it does not
mutate production evidence stores or claim any source as independently verified.

Run from repository root:
    python3 research/issue-1802/cycle1_mmi_corroboration_demo.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from barrot_agent.evolution.source_independence import canonical_independence_groups
from barrot_agent.ingestion.mmi_contract import EvidenceState, MMIEvidence
from barrot_agent.ingestion.mmi_ledger import MMILedger
BIB = json.loads((REPO_ROOT / "research/issue-1802/bibliography.json").read_text(encoding="utf-8"))
PRIMARY = {entry["key"]: entry for entry in BIB["primary_sources_video_cited"]}


def _source_record(key: str, independence_group: str) -> dict:
    entry = PRIMARY[key]
    return {
        "source_key": key,
        "title": entry["title"],
        "uri": entry["url"],
        "publisher": entry["publisher"],
        "published_date": entry["published_date"],
        "artifact_sha256": entry["artifact_sha256"],
        "independence_group": independence_group,
        "access_status": entry["access_status"],
    }


def main() -> int:
    acquired_at = datetime.now(timezone.utc).isoformat()
    ingested = [
        _source_record("aifutures_q35", "ai-futures-project"),
        _source_record("ai2027", "ai-futures-project"),
        _source_record("ai2040", "ai-futures-project"),
        _source_record("openai_oversight_study", "openai"),
    ]
    # A same-publisher duplicate with a different declared lineage must still
    # collapse through the URL-derived publisher group.
    duplicate = _source_record("aifutures_q35", "unrelated-repost")
    duplicate["source_key"] = "aifutures_duplicate_feed"
    duplicate["independence_group"] = "unrelated-repost"
    all_sources = ingested + [duplicate]

    with tempfile.TemporaryDirectory() as tmpdir:
        ledger = MMILedger(Path(tmpdir) / "cycle1_ledger.jsonl")
        for record in all_sources:
            ledger.append(
                "CYCLE1_SOURCE_INGESTED",
                {
                    **record,
                    "acquired_at": acquired_at,
                    "claim_status": "source_metadata_only_not_truth_claim",
                },
                source_id=record["source_key"],
                result_hash=record["artifact_sha256"],
            )
        ledger_valid = ledger.verify()
        tampered = MMILedger(Path(tmpdir) / "tampered_ledger.jsonl")
        tampered.path.write_text(
            ledger.path.read_text(encoding="utf-8").replace(
                "CYCLE1_SOURCE_INGESTED", "TAMPERED_EVENT", 1
            ),
            encoding="utf-8",
        )
        tamper_detected = not tampered.verify()

    declared_groups = sorted(canonical_independence_groups([
        {"source_url": r["uri"], "independence_group": r["independence_group"]}
        for r in all_sources
    ]))
    # With a unique declared lineage per record, only the URL-derived publisher
    # grouping can collapse records. This shows that the three AI Futures
    # Project domains are NOT auto-aliased to each other without declared
    # shared lineage; only the identical-URL/same-publisher duplicate merges.
    publisher_only_groups = sorted(canonical_independence_groups([
        {
            "source_url": r["uri"],
            "independence_group": f"unique-lineage-{index}",
        }
        for index, r in enumerate(all_sources)
    ]))

    self_corroborating = MMIEvidence(
        evidence_id="ev-self",
        source_id="generated-summary",
        component_id=None,
        state=EvidenceState.PARSED,
        statement="Barrot summary cannot corroborate itself",
        independent_sources=["ev-self"],
        generated_by_barrot=True,
    )
    valid_independent = MMIEvidence(
        evidence_id="ev-independent",
        source_id="openai",
        component_id=None,
        state=EvidenceState.PARSED,
        statement="Independent source may be counted once",
        independent_sources=["ev-independent"],
        generated_by_barrot=False,
    )

    output = {
        "demo": "cycle1_mmi_ingest_and_source_independence",
        "modules_used": [
            "barrot_agent/ingestion/mmi_ledger.py",
            "barrot_agent/ingestion/mmi_contract.py",
            "barrot_agent/evolution/source_independence.py",
        ],
        "production_data_mutated": False,
        "sources_ingested": len(all_sources),
        "ledger_verified": ledger_valid,
        "tampered_ledger_rejected": tamper_detected,
        "declared_lineage_groups": declared_groups,
        "declared_lineage_group_count": len(set(declared_groups)),
        "expected_declared_lineage_group_count": 2,
        "url_publisher_only_groups": publisher_only_groups,
        "url_publisher_only_group_count": len(set(publisher_only_groups)),
        "expected_url_publisher_only_group_count": 4,
        "self_corroboration_errors": self_corroborating.validate(),
        "valid_independent_errors": valid_independent.validate(),
        "interpretation": (
            "With per-record unique declared lineage, URL/publisher grouping alone yields 4 groups: "
            "the identical-URL/same-publisher aifutures_q35 duplicate collapses into one publisher "
            "group, while ai2027, ai2040 and openai remain separate (ai-2027.com/ai-2040.com are not "
            "auto-aliased to aifutures.org). With declared shared lineage 'ai-futures-project' for the "
            "three AI Futures Project domains and 'openai' for OpenAI, records collapse to 2 groups "
            "(including the duplicate with a conflicting declared lineage, via URL publisher identity). "
            "This demonstrates declared-lineage collapse plus URL-publisher collapse; source metadata "
            "ingest does not establish truth or validate the claims themselves."
        ),
        "limitations": [
            "Demonstration on metadata records, not full claim corroboration via CrossCorroborationEngine.",
            "CrossCorroborationEngine was not instantiated because its default EvidenceStore writes to production data/evolution/evidence_store.json.",
            "Cross-domain AI Futures Project lineage is declared in this demo, not inferred automatically by canonical_publisher_group.",
            "Independent agent review is not performed by this single-agent demo.",
        ],
    }
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
