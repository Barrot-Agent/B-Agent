"""Admission boundary for ordinary agent requests.

``barrot_agent.inbound.transmutation`` is the protocol. This module is the
boundary an ordinary request crosses before the agent plans or executes
anything. It resolves the record directory, invokes the protocol exactly once,
turns the persisted record into an admission decision, and appends an
idempotent, hash-linked entry to the MMI execution ledger for each distinct
outcome: admitted, refused, or duplicate.

The boundary adds one rule of its own: a request may continue only when the
protocol produced ``PROCEED_BOUNDED``, no stop reason, a gate verdict that
allowed it, a read-only execution mode, and a validated transmuted query that is
visible to the operator and anchored to the immutable original. Everything else
fails closed, including an unknown decision from a future protocol version.

Duplicates are refused at this boundary. The protocol already suppresses the
record and journals the duplicate; refusing here prevents the agent from
repeating work that is already recorded. A caller that is running an internal
repetition (for example an observation loop), rather than receiving a new
inbound request, must opt out explicitly at its own call site.

No network imports. No subprocess. The protocol writes only inside the record
directory; this boundary adds one append per distinct outcome to the MMI
ledger. A failed ledger
append refuses an otherwise allowed admission rather than losing traceability.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping

from barrot_agent.ingestion.mmi_ledger import MMILedger

from .gate import Source
from .transmutation import (
    EXECUTION_MODE,
    Budget,
    TransmutationError,
    is_transmutation_success,
    transmute_request,
)

RECORD_DIR_ENV = "BARROT_TRANSMUTATION_DIR"
MMI_LEDGER_ENV = "BARROT_MMI_LEDGER"
_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RECORD_DIR = _REPO_ROOT / "results" / "transmutation"
DEFAULT_MMI_LEDGER = _REPO_ROOT / ".barrot" / "mmi" / "execution_ledger.jsonl"

MMI_EVENT_ADMITTED = "transmutation_admitted"
MMI_EVENT_REFUSED = "transmutation_refused"
MMI_EVENT_DUPLICATE = "transmutation_duplicate"

PROCEED = "PROCEED_BOUNDED"

ADMITTED = "ADMITTED"
BLOCKED = "BLOCKED"
DUPLICATE_SUPPRESSED = "DUPLICATE_SUPPRESSED"
TRANSMUTATION_REJECTED = "TRANSMUTATION_REJECTED"
INTAKE_ERROR = "INTAKE_ERROR"


@dataclass(frozen=True)
class Admission:
    """The result of passing one request through the intake boundary."""

    allowed: bool
    outcome: str
    request_id: str
    decision: str
    stop_reason: str | None
    reasons: tuple[str, ...]
    record_path: str
    duplicate: bool
    record: Mapping[str, Any]
    transmutation_status: str = ""
    transmuted_query: str = ""
    transmuted_query_hash: str = ""
    user_visible_output: str = ""
    mmi_recorded: bool = False
    mmi_error: str = ""
    mmi_ledger_path: str = ""

    def as_dict(self) -> dict[str, Any]:
        """Serialise the decision and the user-visible transmuted query.

        The raw request body and the internal record body are still withheld.
        ``user_visible_output`` is exactly what the operator is shown; it never
        contains credential material because a sensitive request is withheld
        before analysis.
        """
        return {
            "allowed": self.allowed,
            "outcome": self.outcome,
            "request_id": self.request_id,
            "decision": self.decision,
            "stop_reason": self.stop_reason,
            "reasons": list(self.reasons),
            "record_path": self.record_path,
            "duplicate": self.duplicate,
            "transmutation_status": self.transmutation_status,
            "transmuted_query": self.transmuted_query,
            "transmuted_query_hash": self.transmuted_query_hash,
            "user_visible_output": self.user_visible_output,
            "mmi_recorded": self.mmi_recorded,
            "mmi_error": self.mmi_error,
            "mmi_ledger_path": self.mmi_ledger_path,
        }

    def refusal(self) -> str:
        """A safe, human-readable refusal that never repeats the request body."""
        reason = self.stop_reason or self.outcome
        detail = "; ".join(self.reasons) if self.reasons else "no reason recorded"
        if self.record_path:
            return (
                f"Request {self.request_id} was not admitted ({reason}): {detail}. "
                f"Record: {self.record_path}"
            )
        return f"Request was not admitted ({reason}): {detail}."


def resolve_record_dir(record_dir: str | Path | None = None) -> Path:
    """Resolve an explicit directory, then the environment override, then the default."""
    if record_dir is not None:
        return Path(record_dir)
    override = os.environ.get(RECORD_DIR_ENV, "").strip()
    if override:
        return Path(override)
    return DEFAULT_RECORD_DIR


def resolve_mmi_path(
    record_dir: str | Path,
    mmi_ledger_path: str | Path | None = None,
) -> Path:
    """Resolve the MMI ledger beside the repository, not inside the record dir.

    An explicit path wins, then the environment override, then the repository
    root inferred from the record directory. For the default record directory
    this is ``<repo>/.barrot/mmi/execution_ledger.jsonl``. Tests that pass a
    temporary record directory keep their ledger under that temporary root.
    """
    if mmi_ledger_path is not None:
        return Path(mmi_ledger_path)
    override = os.environ.get(MMI_LEDGER_ENV, "").strip()
    if override:
        return Path(override)
    resolved = Path(record_dir).expanduser().resolve()
    if resolved == DEFAULT_RECORD_DIR.resolve():
        return DEFAULT_MMI_LEDGER
    if resolved.name == "transmutation" and resolved.parent.name == "results":
        return resolved.parent.parent / ".barrot" / "mmi" / "execution_ledger.jsonl"
    return resolved.parent / ".barrot" / "mmi" / "execution_ledger.jsonl"


def _reasons(record: Mapping[str, Any]) -> tuple[str, ...]:
    constraints = record.get("constraints")
    if not isinstance(constraints, Mapping):
        return ()
    stop_reasons = constraints.get("stop_reasons")
    if isinstance(stop_reasons, (list, tuple)) and stop_reasons:
        return tuple(str(item) for item in stop_reasons)
    reasons = constraints.get("reasons")
    if isinstance(reasons, (list, tuple)):
        return tuple(str(item) for item in reasons)
    return ()


def _admission_from_record(
    record: Mapping[str, Any],
    *,
    record_path: Path,
    duplicate: bool,
    allow_duplicate: bool,
) -> Admission:
    decision = str(record.get("decision", "UNKNOWN"))
    stop_reason = record.get("stop_reason")
    constraints = record.get("constraints")
    if not isinstance(constraints, Mapping):
        constraints = {}
    allowed = (
        decision == PROCEED
        and stop_reason is None
        and constraints.get("allowed") is True
        and constraints.get("executed") is False
        and record.get("execution_mode") == EXECUTION_MODE
    )
    if duplicate and not allow_duplicate:
        allowed = False
        outcome = DUPLICATE_SUPPRESSED
        reasons = (
            "an identical request is already recorded; reload the record instead of "
            "re-planning or repeating the work",
        )
    elif allowed and not is_transmutation_success(record):
        allowed = False
        outcome = TRANSMUTATION_REJECTED
        reasons = _reasons(record) + (
            "the request has no validated, user-visible transmuted query anchored to "
            "the original; READ_ONLY_PLAN is an execution mode, not proof of "
            "transmutation",
        )
    elif allowed:
        outcome = ADMITTED
        reasons = _reasons(record)
    else:
        outcome = BLOCKED
        reasons = _reasons(record)
    return Admission(
        allowed=allowed,
        outcome=outcome,
        request_id=str(record.get("request_id", "")),
        decision=decision,
        stop_reason=stop_reason,
        reasons=reasons,
        record_path=str(record_path),
        duplicate=duplicate,
        record=record,
        transmutation_status=str(record.get("transmutation_status", "")),
        transmuted_query=str(record.get("transmuted_query", "")),
        transmuted_query_hash=str(record.get("transmuted_query_hash", "")),
        user_visible_output=str(record.get("user_visible_output", "")),
    )


def _record_hash(record: Mapping[str, Any]) -> str:
    payload = json.dumps(
        record,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _mmi_payload(
    record: Mapping[str, Any],
    record_path: str,
    received_from: str,
) -> dict[str, Any]:
    """Return the traceable summary; never the request body or a secret."""
    intent = record.get("intent")
    if not isinstance(intent, Mapping):
        intent = {}
    budget = record.get("budget")
    if not isinstance(budget, Mapping):
        budget = {}
    return {
        "protocol_version": record.get("protocol_version"),
        "transformation_version": record.get("transformation_version"),
        "request_id": record.get("request_id"),
        "received_at": record.get("received_at"),
        "source": intent.get("source"),
        "received_from": received_from,
        "original_request_hash": record.get("original_request_hash"),
        "transmuted_query_hash": record.get("transmuted_query_hash"),
        "decision": record.get("decision"),
        "stop_reason": record.get("stop_reason"),
        "transmutation_status": record.get("transmutation_status"),
        "gap_count": len(record.get("gaps") or []),
        "assumption_count": len(record.get("assumptions") or []),
        "clamp_count": len(budget.get("clamped") or []),
        "record_path": record_path,
    }


def _record_mmi(
    admission: Admission,
    *,
    record_dir: Path,
    received_from: str,
    mmi_ledger_path: str | Path | None,
) -> Admission:
    """Ensure one idempotent MMI entry exists per request and event.

    The transmutation record is written first. If the MMI append then fails, an
    allowed admission is refused rather than continuing without traceability;
    the record remains on disk, so a retry can append the missing entry instead
    of re-planning. A refusal keeps its original outcome and gains the ledger
    error as an additional reason. A duplicate request is logged as its own
    event once, so repeated retries cannot grow the ledger without bound.
    """
    record = admission.record
    if not admission.request_id or not isinstance(record, Mapping) or not record:
        return admission

    path = resolve_mmi_path(record_dir, mmi_ledger_path)
    constraints = record.get("constraints")
    if not isinstance(constraints, Mapping):
        constraints = {}
    admitted = (
        record.get("decision") == PROCEED
        and record.get("stop_reason") is None
        and constraints.get("allowed") is True
        and constraints.get("executed") is False
    )
    if admission.duplicate:
        # A repeat is traceable as a repeat, not conflated with a policy refusal.
        event = MMI_EVENT_DUPLICATE
    else:
        event = MMI_EVENT_ADMITTED if admitted else MMI_EVENT_REFUSED

    try:
        ledger = MMILedger(path)
        if not ledger.has_record(admission.request_id, event):
            ledger.append(
                event,
                _mmi_payload(record, admission.record_path, received_from),
                source_id=admission.request_id,
                result_hash=_record_hash(record),
            )
    except Exception as exc:  # fail closed; the record remains reloadable
        reason = (
            "MMI traceability write failed; "
            f"{type(exc).__name__} was raised before the ledger entry was confirmed"
        )
        if admission.allowed:
            return replace(
                admission,
                allowed=False,
                outcome=INTAKE_ERROR,
                reasons=admission.reasons + (reason,),
                mmi_recorded=False,
                mmi_error=type(exc).__name__,
                mmi_ledger_path=str(path),
            )
        return replace(
            admission,
            reasons=admission.reasons + (reason,),
            mmi_recorded=False,
            mmi_error=type(exc).__name__,
            mmi_ledger_path=str(path),
        )

    return replace(
        admission,
        mmi_recorded=True,
        mmi_ledger_path=str(path),
    )


def admit(
    text: str,
    *,
    source: Source = Source.OPERATOR,
    received_from: str = "",
    record_dir: str | Path | None = None,
    repo_root: str | Path | None = None,
    budget: Budget | None = None,
    allow_duplicate: bool = False,
    mmi_ledger_path: str | Path | None = None,
) -> Admission:
    """Transmute one ordinary request and decide whether it may continue.

    The original is preserved by the protocol before this function decides
    anything. A preservation or record-integrity failure is converted into a
    refused admission rather than an exception, so a caller cannot accidentally
    treat a broken record as authority to proceed.

    ``allow_duplicate`` is for a caller that owns its own durable resume and
    deduplication, such as the production task dispatcher. The protocol still
    detects and journals the duplicate; the caller decides whether its own
    recovery state makes continuation legitimate.

    Every record also gets an idempotent entry in the append-only, hash-linked
    MMI ledger. The entry carries hashes and counts, never the request body. If
    the append fails, an otherwise allowed admission is refused; retrying is
    safe because the transmutation record already exists and the ledger append
    is retried rather than the analysis.
    """
    directory = resolve_record_dir(record_dir)
    try:
        result = transmute_request(
            text,
            source=source,
            received_from=received_from,
            record_dir=directory,
            repo_root=repo_root,
            budget=budget,
        )
    except (TransmutationError, OSError, json.JSONDecodeError) as exc:
        # The protocol never includes the request body in these messages.
        return Admission(
            allowed=False,
            outcome=INTAKE_ERROR,
            request_id="",
            decision=INTAKE_ERROR,
            stop_reason=INTAKE_ERROR,
            reasons=(str(exc),),
            record_path="",
            duplicate=False,
            record={},
        )
    admission = _admission_from_record(
        result.record,
        record_path=result.record_path,
        duplicate=result.duplicate,
        allow_duplicate=allow_duplicate,
    )
    return _record_mmi(
        admission,
        record_dir=directory,
        received_from=received_from,
        mmi_ledger_path=mmi_ledger_path,
    )
