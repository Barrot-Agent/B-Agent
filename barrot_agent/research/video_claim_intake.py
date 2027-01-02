"""Evidence-gated, idempotent intake for cross-domain video/research claims.

Milestone A (v2.1): bridges timestamped discovery registers (such as
``brain_corpus/video_singularity_D8x9Fp0j_3g_register.json``) into Barrot's
existing ``MMILedger`` (v4.1 authenticated/checkpointed implementation on
``feat/v4-1-facilitation-control-plane``) and claim registries without
duplicating authoritative records or forcing non-Millennium claims into the
seven Clay ``problem_id`` entries.

Key invariants (Gate A):
- Repeated ingestion of the same register is idempotent (no duplicate records).
- Weak positive evidence (e.g., ``CLAIMED``, ``PREPRINT_AVAILABLE``) never
  silently overwrites stronger positive evidence (e.g., ``FORMALIZED``,
  ``INDEPENDENTLY_REVIEWED``, ``ACCEPTED_RECOGNIZED``).
- ``CHALLENGED``, ``REFUTED``, and ``UNRESOLVED`` are non-linear states that
  are always preserved alongside full status history and counterevidence.
- ``ACCEPTED_RECOGNIZED`` requires explicit non-empty ``independent_review``.
- 3D historical ``poincare_conjecture`` is never collapsed with 4D smooth
  Poincaré claims.
- Video assertions marked ``SPECULATION`` remain quarantined as discovery leads.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from typing import Any

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.research.millennium_claim_registry import (
    MILLENNIUM_PROBLEMS,
    ClaimLedger,
    ClaimRecord,
    EvidenceGrade,
)

# Positive evidence hierarchy for weak-overwrite protection only.
# CHALLENGED, REFUTED, and UNRESOLVED are intentionally NOT ranked here
# because evidence is non-linear and can contradict/qualify any positive state.
POSITIVE_GRADE_RANK: dict[str, int] = {
    EvidenceGrade.CLAIMED.value: 1,
    EvidenceGrade.PREPRINT_AVAILABLE.value: 2,
    EvidenceGrade.COMPUTATIONALLY_CHECKED.value: 3,
    EvidenceGrade.FORMALIZED.value: 4,
    EvidenceGrade.INDEPENDENTLY_REVIEWED.value: 5,
    EvidenceGrade.ACCEPTED_RECOGNIZED.value: 6,
}

NON_LINEAR_GRADES = frozenset(
    {
        EvidenceGrade.CHALLENGED.value,
        EvidenceGrade.REFUTED.value,
        EvidenceGrade.UNRESOLVED.value,
    }
)


class ClaimIntakeError(ValueError):
    """Raised when a claim intake or transition violates Gate A invariants."""


@dataclass
class GeneralResearchClaim:
    """Domain-general claim record for claims outside the 7 Clay problems."""

    claim_id: str
    domain: str
    statement: str
    source_id: str
    source_url: str
    source_title: str
    source_publisher: str
    timestamp_in_source: str = ""
    speaker_or_actor: str = ""
    publication_date: str = ""
    theorem_or_experiment_scope: str = ""
    assumptions_and_limitations: str = ""
    evidence_grade: str = EvidenceGrade.CLAIMED.value
    primary_source_urls: list[str] = field(default_factory=list)
    independent_review: list[str] = field(default_factory=list)
    counterevidence: list[str] = field(default_factory=list)
    unresolved_obligations: list[str] = field(default_factory=list)
    quarantined_tag: str = ""
    status_history: list[dict[str, Any]] = field(default_factory=list)
    last_reviewed_utc: str = ""
    register_sha256: str = ""

    def validate(self) -> None:
        if not self.claim_id.strip() or not self.statement.strip():
            raise ClaimIntakeError("claim_id and statement are required")
        if not self.domain.strip():
            raise ClaimIntakeError("domain is required")
        if self.domain == "millennium_math":
            raise ClaimIntakeError(
                "Clay Millennium problem claims must use Millennium ClaimLedger, not GeneralResearchClaim"
            )
        if not self.source_url.startswith(("https://", "http://")):
            raise ClaimIntakeError("source_url must be an explicit HTTP(S) URL")
        if self.evidence_grade not in {g.value for g in EvidenceGrade}:
            raise ClaimIntakeError(f"invalid evidence grade: {self.evidence_grade}")
        if (
            self.evidence_grade == EvidenceGrade.ACCEPTED_RECOGNIZED.value
            and not self.independent_review
        ):
            raise ClaimIntakeError(
                "ACCEPTED_RECOGNIZED requires non-empty independent_review"
            )

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return asdict(self)


def _check_transition_allowed(
    existing_grade: str | None,
    new_grade: str,
    *,
    counterevidence: list[str] | None = None,
    reason: str = "",
) -> None:
    """Reject silent overwrites of stronger positive evidence by weaker claims."""
    if existing_grade is None or existing_grade == new_grade:
        return
    if new_grade in NON_LINEAR_GRADES:
        # Challenging, refuting, or marking unresolved is always permitted when
        # recorded with explanation/counterevidence (never silent).
        if new_grade in (EvidenceGrade.CHALLENGED.value, EvidenceGrade.REFUTED.value):
            if not (counterevidence or reason.strip()):
                raise ClaimIntakeError(
                    f"transition {existing_grade} -> {new_grade} requires counterevidence or reason"
                )
        return
    if (
        existing_grade in POSITIVE_GRADE_RANK
        and new_grade in POSITIVE_GRADE_RANK
        and POSITIVE_GRADE_RANK[new_grade] < POSITIVE_GRADE_RANK[existing_grade]
    ):
        raise ClaimIntakeError(
            f"weak evidence ({new_grade}) cannot overwrite stronger evidence ({existing_grade})"
        )


def _atomic_write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    rendered = "".join(
        json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in records
    )
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(rendered)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


class ResearchClaimLedger:
    """Atomic JSONL ledger for non-Millennium claims with transition guards."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def list_claims(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line_no, line in enumerate(
            self.path.read_text(encoding="utf-8").splitlines(), 1
        ):
            if not line.strip():
                continue
            item = json.loads(line)
            if not isinstance(item, dict):
                raise ClaimIntakeError(f"ledger line {line_no} must be a JSON object")
            rows.append(item)
        return rows

    def latest_by_id(self, claim_id: str) -> dict[str, Any] | None:
        matches = [r for r in self.list_claims() if r.get("claim_id") == claim_id]
        return matches[-1] if matches else None

    def record(
        self,
        claim: GeneralResearchClaim,
        *,
        transition_reason: str = "",
        idempotent_key: str | None = None,
    ) -> tuple[bool, dict[str, Any]]:
        """Append a validated claim record. Returns ``(written, record)``."""
        item = claim.to_dict()
        records = self.list_claims()
        existing = [r for r in records if r.get("claim_id") == claim.claim_id]

        if existing:
            prev = existing[-1]
            # Exact duplicate suppression for repeated ingestion of the same source snapshot
            if (
                idempotent_key
                and prev.get("register_sha256") == idempotent_key
                and prev.get("evidence_grade") == item["evidence_grade"]
                and prev.get("statement") == item["statement"]
            ):
                return False, prev
            _check_transition_allowed(
                str(prev.get("evidence_grade")),
                item["evidence_grade"],
                counterevidence=item["counterevidence"],
                reason=transition_reason,
            )
            item["status_history"] = list(prev.get("status_history", []))
        else:
            item["status_history"] = list(item.get("status_history", []))

        now = datetime.now(timezone.utc).isoformat()
        if not item["last_reviewed_utc"]:
            item["last_reviewed_utc"] = now
        if idempotent_key and not item["register_sha256"]:
            item["register_sha256"] = idempotent_key
        item["status_history"].append(
            {
                "grade": item["evidence_grade"],
                "timestamp_utc": now,
                "source_url": item["source_url"],
                "reason": transition_reason or "initial_intake",
            }
        )
        records.append(item)
        _atomic_write_jsonl(self.path, records)
        return True, item


def _guard_poincare_separation(claim_data: dict[str, Any]) -> None:
    """Prevent 4D smooth Poincaré claims from entering Clay 3D poincare_conjecture."""
    problem_id = claim_data.get("problem_id")
    text = " ".join(
        str(claim_data.get(k, ""))
        for k in ("statement", "theorem_scope", "assumptions_and_limitations")
    ).lower()
    if problem_id == "poincare_conjecture" and ("4d" in text or "4-dimensional" in text):
        if "excludes 4d" not in text and "distinct from any 4d" not in text:
            raise ClaimIntakeError(
                "4D smooth Poincaré claim must NOT be registered under Clay 3D poincare_conjecture"
            )


def _sha256_bytes(data: bytes) -> str:
    return sha256(data).hexdigest()


def ingest_video_register(
    register_path: str | Path,
    *,
    mmi_ledger: MMILedger,
    millennium_ledger: ClaimLedger,
    research_ledger: ResearchClaimLedger,
) -> dict[str, Any]:
    """Ingest a timestamped video claim register into MMI + domain ledgers idempotently.

    Returns a summary report with exact counts of written, skipped (duplicate),
    rejected, and quarantined claims.
    """
    reg_file = Path(register_path)
    raw_bytes = reg_file.read_bytes()
    register_sha256 = _sha256_bytes(raw_bytes)
    register = json.loads(raw_bytes.decode("utf-8"))

    source = register["source"]
    video_id = str(source["video_id"])
    source_id = f"video:{video_id}:{register_sha256[:12]}"
    source_url = str(source["url"])
    source_title = str(source["title"])
    source_publisher = f"YouTube ({source.get('channel_handle', source.get('creator', 'unknown'))})"

    primary_lookup = {
        str(ps["source_id"]): str(ps["url"])
        for ps in register.get("primary_sources", [])
        if ps.get("url")
    }

    mmi_event_recorded = False
    if not mmi_ledger.has_record(source_id=source_id, event="video_register_ingested"):
        mmi_ledger.append(
            "video_register_ingested",
            {
                "video_id": video_id,
                "url": source_url,
                "title": source_title,
                "transcript_status": source.get("transcript_status", "UNKNOWN"),
                "claim_count": len(register.get("claims", [])),
                "register_sha256": register_sha256,
            },
            source_id=source_id,
            result_hash=register_sha256,
        )
        mmi_event_recorded = True

    summary: dict[str, Any] = {
        "source_id": source_id,
        "register_sha256": register_sha256,
        "mmi_event_recorded": mmi_event_recorded,
        "millennium_written": 0,
        "millennium_skipped": 0,
        "research_written": 0,
        "research_skipped": 0,
        "quarantined_claims": [],
        "rejected": [],
    }

    existing_millennium: dict[str, dict[str, Any]] = {}
    for row in millennium_ledger.list_claims():
        cid = str(row.get("claim_id", ""))
        if cid:
            existing_millennium[cid] = row

    for claim_data in register.get("claims", []):
        claim_id = str(claim_data.get("claim_id", ""))
        target = str(claim_data.get("registry_target", "research_claim_registry"))
        grade = str(claim_data.get("evidence_grade", EvidenceGrade.CLAIMED.value))
        primary_urls = [
            primary_lookup[pid]
            for pid in claim_data.get("primary_source_ids", [])
            if pid in primary_lookup
        ]
        tag = str(claim_data.get("extraction_layer_tag", ""))
        if tag == "SPECULATION" or grade in (
            EvidenceGrade.CLAIMED.value,
            EvidenceGrade.UNRESOLVED.value,
        ):
            summary["quarantined_claims"].append(claim_id)

        try:
            _guard_poincare_separation(claim_data)

            if target == "millennium_claim_registry":
                problem_id = str(claim_data.get("problem_id", ""))
                if problem_id not in MILLENNIUM_PROBLEMS:
                    raise ClaimIntakeError(
                        f"non-Millennium problem_id {problem_id!r} cannot enter Millennium ClaimLedger"
                    )
                prev = existing_millennium.get(claim_id)
                if (
                    prev is not None
                    and prev.get("source_version_or_commit") == register_sha256
                    and prev.get("evidence_grade") == grade
                ):
                    summary["millennium_skipped"] += 1
                    continue
                if prev is not None:
                    _check_transition_allowed(
                        str(prev.get("evidence_grade")),
                        grade,
                        counterevidence=list(claim_data.get("counterevidence", [])),
                        reason=f"video register {source_id}",
                    )
                notes = [
                    f"video_timestamp={claim_data.get('timestamp', '')}",
                    f"source_id={source_id}",
                    f"extraction_tag={tag}",
                ]
                if problem_id == "poincare_conjecture":
                    notes.append("historical 3D baseline only; excludes 4D smooth Poincare")
                record = ClaimRecord(
                    claim_id=claim_id,
                    problem_id=problem_id,
                    statement=str(claim_data["statement"]),
                    source_url=primary_urls[0] if primary_urls else source_url,
                    source_title=source_title,
                    source_publisher=source_publisher,
                    publication_date=str(source.get("published_date", "")),
                    source_version_or_commit=register_sha256,
                    assumptions=[str(claim_data.get("assumptions_and_limitations", ""))]
                    if claim_data.get("assumptions_and_limitations")
                    else [],
                    theorem_scope=str(claim_data.get("theorem_scope", "")),
                    evidence_grade=grade,
                    independent_review=list(claim_data.get("independent_review", [])),
                    counterevidence=list(claim_data.get("counterevidence", [])),
                    unresolved_obligations=list(claim_data.get("unresolved_obligations", [])),
                    notes=notes,
                )
                millennium_ledger.record(record)
                existing_millennium[claim_id] = record.to_dict()
                summary["millennium_written"] += 1
            else:
                gclaim = GeneralResearchClaim(
                    claim_id=claim_id,
                    domain=str(claim_data.get("domain", "general_research")),
                    statement=str(claim_data["statement"]),
                    source_id=source_id,
                    source_url=primary_urls[0] if primary_urls else source_url,
                    source_title=source_title,
                    source_publisher=source_publisher,
                    timestamp_in_source=str(claim_data.get("timestamp", "")),
                    speaker_or_actor=str(claim_data.get("speaker_or_actor", "")),
                    publication_date=str(source.get("published_date", "")),
                    theorem_or_experiment_scope=str(claim_data.get("theorem_scope", "")),
                    assumptions_and_limitations=str(
                        claim_data.get("assumptions_and_limitations", "")
                    ),
                    evidence_grade=grade,
                    primary_source_urls=primary_urls,
                    independent_review=list(claim_data.get("independent_review", [])),
                    counterevidence=list(claim_data.get("counterevidence", [])),
                    unresolved_obligations=list(claim_data.get("unresolved_obligations", [])),
                    quarantined_tag=tag,
                    register_sha256=register_sha256,
                )
                written, _ = research_ledger.record(
                    gclaim,
                    transition_reason=f"video register {source_id}",
                    idempotent_key=register_sha256,
                )
                if written:
                    summary["research_written"] += 1
                else:
                    summary["research_skipped"] += 1
        except (ClaimIntakeError, ValueError) as exc:
            summary["rejected"].append({"claim_id": claim_id, "error": str(exc)})

    return summary
