from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from dataclasses import dataclass, field


MAX_ROUNDS = 5
MAX_QUERIES = 8
MAX_EVIDENCE = 200


@dataclass
class Evidence:
    source: str
    content: str
    query: str
    confidence: float = 0.0
    verified: bool = False
    provenance: dict = field(default_factory=dict)

    @property
    def fingerprint(self):
        return hashlib.sha256(
            f"{self.source}|{self.content}".encode()
        ).hexdigest()


@dataclass
class Assessment:
    satisfied: bool
    gaps: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)


@dataclass
class ResearchResult:
    objective: str
    complete: bool
    rounds: int
    evidence: list[Evidence]
    gaps: list[str]
    contradictions: list[str]
    queries: list[str]
    reason: str


class QueryRefinementEngine:
    def __init__(
        self, planner, retriever, assessor,
        ledger=".barrot/query_refinement.jsonl",
        max_rounds=MAX_ROUNDS
    ):
        self.planner = planner
        self.retriever = retriever
        self.assessor = assessor
        self.ledger = Path(ledger)
        self.max_rounds = max(1, min(max_rounds, 10))

    def log(self, event):
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "timestamp": time.time(), **event
            }, default=str) + "\n")

    def run(self, objective, criteria, initial_queries=None):
        if not objective.strip() or not criteria:
            raise ValueError("Objective and acceptance criteria required")

        evidence = {}
        queries_used = []
        seen_queries = set()
        gaps = list(criteria)
        contradictions = []
        complete = False
        reason = "Maximum rounds reached"
        rounds = 0

        for number in range(1, self.max_rounds + 1):
            rounds = number

            proposed = (
                initial_queries or [objective]
                if number == 1
                else self.planner(
                    objective, gaps, queries_used, number
                )
            )

            queries = []
            for raw in proposed:
                query = " ".join(str(raw).split())
                key = query.casefold()
                if query and key not in seen_queries:
                    seen_queries.add(key)
                    queries.append(query)
                if len(queries) >= MAX_QUERIES:
                    break

            if not queries:
                reason = "No new queries generated"
                break

            self.log({
                "event": "round_started",
                "round": number,
                "queries": queries
            })

            for query in queries:
                queries_used.append(query)
                try:
                    results = self.retriever(query)
                except Exception as exc:
                    self.log({
                        "event": "retrieval_error",
                        "query": query,
                        "error": str(exc)
                    })
                    continue

                for item in results:
                    if isinstance(item, Evidence) and item.content.strip():
                        evidence.setdefault(item.fingerprint, item)
                    if len(evidence) >= MAX_EVIDENCE:
                        break

            try:
                assessment = self.assessor(
                    objective, criteria, list(evidence.values())
                )
            except Exception as exc:
                reason = f"Assessment failed: {exc}"
                break

            gaps = list(dict.fromkeys(assessment.gaps))
            contradictions = list(
                dict.fromkeys(assessment.contradictions)
            )

            self.log({
                "event": "round_assessed",
                "round": number,
                "evidence_count": len(evidence),
                "gaps": gaps,
                "contradictions": contradictions,
                "satisfied": assessment.satisfied
            })

            if assessment.satisfied and not gaps:
                complete = True
                reason = "Acceptance criteria satisfied"
                break

            if not evidence:
                reason = "No usable evidence retrieved"
                break

            if len(evidence) >= MAX_EVIDENCE:
                reason = "Evidence limit reached"
                break

        result = ResearchResult(
            objective=objective,
            complete=complete,
            rounds=rounds,
            evidence=list(evidence.values()),
            gaps=gaps,
            contradictions=contradictions,
            queries=queries_used,
            reason=reason
        )

        self.log({
            "event": "research_completed",
            "objective": objective,
            "complete": complete,
            "rounds": rounds,
            "evidence_count": len(evidence),
            "gaps": gaps,
            "contradictions": contradictions,
            "reason": reason
        })

        return result
