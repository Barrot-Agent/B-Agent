"""Cross-domain validation transfer harness (Milestone D / Experiment 5).

Demonstrates that the v2.1 claim-grading and provenance workflow transfers to
non-mathematical repository datasets using **domain-appropriate** validation
rules rather than forcing mathematical proof checkers onto empirical domains.

Crucially, empty template datasets (``_meta.template == true`` with zero
measurements/trials) stay ``UNRESOLVED`` and are never promoted to
``COMPUTATIONALLY_CHECKED`` or ``ACCEPTED_RECOGNIZED``.
"""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from typing import Any

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.research.millennium_claim_registry import EvidenceGrade
from barrot_agent.research.video_claim_intake import (
    GeneralResearchClaim,
    ResearchClaimLedger,
)


def _file_sha256(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def evaluate_longevity_dataset(
    dataset_path: str | Path,
    *,
    research_ledger: ResearchClaimLedger,
    mmi_ledger: MMILedger | None = None,
    claim_id: str = "CD-LONGEVITY-001",
    source_url: str = "https://github.com/Barrot-Agent/B-Agent/blob/feat/v4-1-facilitation-control-plane/data/longevity_unified.json",
) -> dict[str, Any]:
    """Validate a longevity/biomarker dataset with domain-appropriate empirical gates."""
    path = Path(dataset_path)
    digest = _file_sha256(path)
    data = json.loads(path.read_text(encoding="utf-8"))

    required_keys = {"research_domain", "aging_mechanisms", "trial_outcomes", "biomarker_timelines"}
    missing_keys = sorted(required_keys - set(data.keys()))
    is_template = bool((data.get("_meta") or {}).get("template", False))
    trial_count = len(data.get("trial_outcomes", []))
    timeline_count = len(data.get("biomarker_timelines", []))
    mechanism_count = len(data.get("aging_mechanisms", []))
    has_empirical_evidence = (trial_count + timeline_count) > 0 and not is_template

    obligations: list[str] = []
    if missing_keys:
        obligations.append(f"missing required schema keys: {missing_keys}")
    if is_template:
        obligations.append("dataset is flagged _meta.template=true; replace with sourced records")
    if trial_count == 0:
        obligations.append("zero trial_outcomes recorded; clinical/longevity efficacy cannot be claimed")
    if timeline_count == 0:
        obligations.append("zero biomarker_timelines recorded; longitudinal trend cannot be evaluated")

    if not missing_keys and has_empirical_evidence:
        grade = EvidenceGrade.COMPUTATIONALLY_CHECKED.value
        validation_verdict = "SCHEMA_AND_EMPIRICAL_RECORDS_PRESENT"
    else:
        grade = EvidenceGrade.UNRESOLVED.value
        validation_verdict = "TEMPLATE_OR_INSUFFICIENT_EMPIRICAL_DATA"

    claim = GeneralResearchClaim(
        claim_id=claim_id,
        domain="biology",
        statement=(
            f"Longevity dataset '{path.name}' validation: domain={data.get('research_domain')}, "
            f"template={is_template}, mechanisms={mechanism_count}, trials={trial_count}, "
            f"timelines={timeline_count}."
        ),
        source_id=f"dataset:{path.name}:{digest[:12]}",
        source_url=source_url,
        source_title=path.name,
        source_publisher="Barrot-Agent/B-Agent (local repository dataset)",
        theorem_or_experiment_scope="Domain-specific schema & empirical-completeness check (NOT a math proof).",
        assumptions_and_limitations="No clinical efficacy claim is permitted without peer-reviewed trials and replicated biomarkers.",
        evidence_grade=grade,
        unresolved_obligations=obligations,
        quarantined_tag="TEMPLATE_NO_EMPIRICAL_DATA" if is_template else "",
        register_sha256=digest,
    )
    written, rec = research_ledger.record(
        claim,
        transition_reason=f"cross_domain_transfer:{validation_verdict}",
        idempotent_key=digest,
    )

    mmi_logged = False
    if mmi_ledger is not None:
        sid = f"cross_domain:{path.name}:{digest[:12]}"
        if not mmi_ledger.has_record(source_id=sid, event="cross_domain_validation"):
            mmi_ledger.append(
                "cross_domain_validation",
                {
                    "dataset": str(path.name),
                    "domain": "biology",
                    "dataset_sha256": digest,
                    "validation_verdict": validation_verdict,
                    "evidence_grade": grade,
                    "is_template": is_template,
                    "trial_count": trial_count,
                    "timeline_count": timeline_count,
                    "missing_keys": missing_keys,
                },
                source_id=sid,
                result_hash=digest,
            )
            mmi_logged = True

    return {
        "claim_id": claim_id,
        "dataset": path.name,
        "dataset_sha256": digest,
        "domain": "biology",
        "validation_verdict": validation_verdict,
        "evidence_grade": grade,
        "written": written,
        "mmi_logged": mmi_logged,
        "unresolved_obligations": obligations,
        "record": rec,
    }


def evaluate_populated_non_math_dataset(
    dataset_path: str | Path,
    *,
    research_ledger: ResearchClaimLedger,
    mmi_ledger: MMILedger | None = None,
    claim_id: str = "CD-ENGINEERING-001",
    domain: str = "software_engineering",
    source_url: str = "https://github.com/Barrot-Agent/B-Agent/blob/feat/v4-1-facilitation-control-plane/data/merge_conflict_unified.json",
) -> dict[str, Any]:
    """Validate a populated non-math repository dataset using structural + coverage checks."""
    path = Path(dataset_path)
    digest = _file_sha256(path)
    data = json.loads(path.read_text(encoding="utf-8"))

    non_empty_sections = {
        k: len(v)
        for k, v in data.items()
        if isinstance(v, (list, dict)) and not k.startswith("_") and len(v) > 0
    }
    total_items = sum(non_empty_sections.values())
    ok = len(non_empty_sections) >= 2 and total_items > 0
    grade = (
        EvidenceGrade.COMPUTATIONALLY_CHECKED.value
        if ok
        else EvidenceGrade.UNRESOLVED.value
    )
    verdict = "STRUCTURED_NON_MATH_DATA_PRESENT" if ok else "INSUFFICIENT_DATA"

    claim = GeneralResearchClaim(
        claim_id=claim_id,
        domain=domain,
        statement=(
            f"Populated non-math dataset '{path.name}' validation: "
            f"{len(non_empty_sections)} populated section(s), {total_items} item(s)."
        ),
        source_id=f"dataset:{path.name}:{digest[:12]}",
        source_url=source_url,
        source_title=path.name,
        source_publisher="Barrot-Agent/B-Agent (local repository dataset)",
        theorem_or_experiment_scope="Structural completeness validation for non-mathematical knowledge dataset.",
        assumptions_and_limitations="Presence of structured records does not independently verify external factual claims inside those records.",
        evidence_grade=grade,
        unresolved_obligations=(
            ["Spot-check source citations independently before promoting above COMPUTATIONALLY_CHECKED"]
            if ok
            else ["Dataset lacks populated sections"]
        ),
        register_sha256=digest,
    )
    written, rec = research_ledger.record(
        claim,
        transition_reason=f"cross_domain_transfer:{verdict}",
        idempotent_key=digest,
    )

    mmi_logged = False
    if mmi_ledger is not None:
        sid = f"cross_domain:{path.name}:{digest[:12]}"
        if not mmi_ledger.has_record(source_id=sid, event="cross_domain_validation"):
            mmi_ledger.append(
                "cross_domain_validation",
                {
                    "dataset": path.name,
                    "domain": domain,
                    "dataset_sha256": digest,
                    "validation_verdict": verdict,
                    "evidence_grade": grade,
                    "populated_sections": non_empty_sections,
                    "total_items": total_items,
                },
                source_id=sid,
                result_hash=digest,
            )
            mmi_logged = True

    return {
        "claim_id": claim_id,
        "dataset": path.name,
        "dataset_sha256": digest,
        "domain": domain,
        "validation_verdict": verdict,
        "evidence_grade": grade,
        "written": written,
        "mmi_logged": mmi_logged,
        "populated_sections": non_empty_sections,
        "total_items": total_items,
        "record": rec,
    }
