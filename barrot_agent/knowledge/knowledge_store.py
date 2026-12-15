"""Persistent deduplicated knowledge storage for Barrot."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class KnowledgeStore:
    """Append-only JSONL knowledge store with deterministic deduplication."""

    def __init__(
        self,
        path: str | Path = "data/knowledge/knowledge.jsonl",
    ):
        self.path = Path(path)

    @staticmethod
    def fingerprint(
        *,
        kind: str,
        subject: str,
        content: str,
        source: str,
    ) -> str:
        payload = {
            "kind": kind.strip(),
            "subject": subject.strip(),
            "content": content.strip(),
            "source": source.strip(),
        }

        encoded = json.dumps(
            payload,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")

        return hashlib.sha256(encoded).hexdigest()

    def read_all(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []

        records: list[dict[str, Any]] = []

        with self.path.open(
            "r",
            encoding="utf-8",
        ) as handle:
            for line in handle:
                line = line.strip()

                if not line:
                    continue

                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if isinstance(record, dict):
                    records.append(record)

        return records

    def search(self, query: str, *, limit: int = 5, kinds: set[str] | None = None) -> list[dict[str, Any]]:
        """Return provenance-preserving knowledge records ranked by lexical overlap."""
        if not isinstance(query, str) or not query.strip():
            return []
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")

        import re

        terms = {term for term in re.findall(r"[a-z0-9_]{3,}", query.lower())}
        if not terms:
            return []
        ranked = []
        for record in self.read_all():
            if kinds is not None and record.get("kind") not in kinds:
                continue
            required = (record.get("kind"), record.get("subject"), record.get("content"), record.get("source"))
            if not all(isinstance(value, str) and value.strip() for value in required):
                continue
            expected = self.fingerprint(kind=required[0], subject=required[1], content=required[2], source=required[3])
            if record.get("fingerprint") != expected:
                continue
            words = set(re.findall(r"[a-z0-9_]{3,}", " ".join(required).lower()))
            overlap = terms & words
            if not overlap:
                continue
            ranked.append((len(overlap) / len(terms), len(overlap), record.get("recorded_at", ""), record))
        ranked.sort(key=lambda item: (-item[0], -item[1], item[2], item[3]["fingerprint"]))
        return [item[3] for item in ranked[:limit]]

    def add(
        self,
        *,
        kind: str,
        subject: str,
        content: str,
        source: str,
        confidence: float = 1.0,
        metadata: dict[str, Any] | None = None,
    ) -> bool:
        if not all(
            isinstance(value, str) and value.strip()
            for value in (
                kind,
                subject,
                content,
                source,
            )
        ):
            raise ValueError(
                "kind, subject, content, and source must be non-empty strings"
            )

        if not 0.0 <= confidence <= 1.0:
            raise ValueError(
                "confidence must be between 0.0 and 1.0"
            )

        fingerprint = self.fingerprint(
            kind=kind,
            subject=subject,
            content=content,
            source=source,
        )

        existing = {
            record.get("fingerprint")
            for record in self.read_all()
        }

        if fingerprint in existing:
            return False

        record = {
            "kind": kind,
            "subject": subject,
            "content": content,
            "source": source,
            "confidence": confidence,
            "metadata": metadata or {},
            "fingerprint": fingerprint,
            "recorded_at": datetime.now(
                timezone.utc
            ).isoformat(),
        }

        self.path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        with self.path.open(
            "a",
            encoding="utf-8",
        ) as handle:
            handle.write(
                json.dumps(
                    record,
                    sort_keys=True,
                    ensure_ascii=False,
                )
                + "\n"
            )

        return True
