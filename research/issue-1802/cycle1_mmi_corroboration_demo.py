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

    groups = canonical_independence_groups([
        {"source_url": r["uri"], "independence_group": r["independence_group"]}
        for r in all_sources
    ])
    grouped = sorted(groups)
    independent_group_count = len(set(grouped))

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
        "independence_groups": grouped,
        "independent_group_count": independent_group_count,
        "expected_independent_group_count": 2,
        "self_corroboration_errors": self_corroborating.validate(),
        "valid_independent_errors": valid_independent.validate(),
        "interpretation": (
            "AI Futures Project domains (aifutures.org, ai-2027.com, ai-2040.com) and a same-domain "
            "duplicate collapse to one group; OpenAI is a second group. Source metadata ingest does "
            "not establish truth or validate the claims themselves."
        ),
        "limitations": [
            "Demonstration on metadata records, not full claim corroboration via CrossCorroborationEngine.",
            "CrossCorroborationEngine was not instantiated because its default EvidenceStore writes to production data/evolution/evidence_store.json.",
            "Independent agent review is not performed by this single-agent demo.",
        ],
    }
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
