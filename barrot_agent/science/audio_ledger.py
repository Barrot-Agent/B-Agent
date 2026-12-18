"""Isolated multi-stream MMI ledger for audio mastering verdicts (Rung D)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

StreamType = Literal["MEASUREMENT_GATE", "HUMAN_VERDICT", "LLM_JUDGE"]
ALLOWED_STREAMS: frozenset[str] = frozenset({"MEASUREMENT_GATE", "HUMAN_VERDICT", "LLM_JUDGE"})

@dataclass(frozen=True)
class AudioLedgerEvent:
    """One immutable event in the audio mastering provenance ledger."""

    stream: StreamType
    proposal_hash: str
    proposal_id: str
    passed: bool
    metrics: dict[str, Any]
    notes: str = ""
    recorded_at: str = ""

    def __post_init__(self) -> None:
        if self.stream not in ALLOWED_STREAMS:
            raise ValueError(f"Unsupported stream {self.stream!r}; expected one of {sorted(ALLOWED_STREAMS)}")
        if len(self.proposal_hash) != 64:
            raise ValueError("proposal_hash must be a 64-character SHA-256 hex digest")
        if not self.recorded_at:
            object.__setattr__(self, "recorded_at", datetime.now(timezone.utc).isoformat())

class AudioQualityLedger:
    """Append-only JSONL ledger keeping objective gates separate from human/LLM annotations."""

    def __init__(self, ledger_path: Path) -> None:
        self.ledger_path = ledger_path

    def append(self, event: AudioLedgerEvent) -> AudioLedgerEvent:
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(event), sort_keys=True) + "\n")
        return event

    def read_stream(self, stream: StreamType) -> list[AudioLedgerEvent]:
        if stream not in ALLOWED_STREAMS:
            raise ValueError(f"Unsupported stream {stream!r}")
        if not self.ledger_path.exists():
            return []
        events: list[AudioLedgerEvent] = []
        for line in self.ledger_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("stream") == stream:
                events.append(AudioLedgerEvent(**row))
        return events

    def can_promote_candidate(self, proposal_hash: str) -> bool:
        """Promote ONLY when a matching MEASUREMENT_GATE event passed; ignore HUMAN_VERDICT and LLM_JUDGE."""
        gate_events = [e for e in self.read_stream("MEASUREMENT_GATE") if e.proposal_hash == proposal_hash]
        return bool(gate_events) and all(e.passed for e in gate_events)
