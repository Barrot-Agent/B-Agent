"""Contract tests for the bounded query-refinement research loop."""

from __future__ import annotations

import json

import pytest

from barrot_agent.query_refinement import (
    MAX_EVIDENCE,
    MAX_QUERIES,
    Assessment,
    Evidence,
    QueryRefinementEngine,
)


def _evidence(query: str, index: int = 0) -> Evidence:
    return Evidence(
        source="unit-test-source",
        content=f"content for {query} #{index}",
        query=query,
    )


class _Recorder:
    """Deterministic planner/retriever/assessor triple."""

    def __init__(self, satisfied_after_evidence: int = 1):
        self.satisfied_after_evidence = satisfied_after_evidence
        self.planned: list[list[str]] = []
        self.retrieved: list[str] = []
        self.per_query_results = 1

    def planner(self, objective, gaps, queries_used, number):
        proposed = [f"round-{number}-gap-{index}" for index, _ in enumerate(gaps)]
        if not proposed:
            proposed = [f"round-{number}-objective"]
        self.planned.append(list(proposed))
        return proposed

    def retriever(self, query):
        self.retrieved.append(query)
        return [
            _evidence(query, index)
            for index in range(self.per_query_results)
        ]

    def assessor(self, objective, criteria, evidence):
        satisfied = len(evidence) >= self.satisfied_after_evidence
        gaps = [] if satisfied else list(criteria)
        return Assessment(satisfied=satisfied, gaps=gaps, contradictions=[])


def _ledger_rows(path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_requires_objective_and_criteria(tmp_path):
    recorder = _Recorder()
    engine = QueryRefinementEngine(
        recorder.planner,
        recorder.retriever,
        recorder.assessor,
        ledger=tmp_path / "refinement.jsonl",
    )

    with pytest.raises(ValueError):
        engine.run("   ", ["criterion"])
    with pytest.raises(ValueError):
        engine.run("objective", [])


def test_completes_when_acceptance_criteria_are_satisfied(tmp_path):
    recorder = _Recorder(satisfied_after_evidence=2)
    engine = QueryRefinementEngine(
        recorder.planner,
        recorder.retriever,
        recorder.assessor,
        ledger=tmp_path / "refinement.jsonl",
        max_rounds=4,
    )

    result = engine.run("objective", ["criterion"], initial_queries=["seed query"])

    assert result.complete is True
    assert result.reason == "Acceptance criteria satisfied"
    assert result.gaps == []
    assert result.evidence
    # Round 1 used the initial query, no planner proposal needed.
    assert recorder.retrieved[0] == "seed query"
    assert result.rounds >= 1
    events = [row["event"] for row in _ledger_rows(tmp_path / "refinement.jsonl")]
    assert events[0] == "round_started"
    assert events[-1] == "research_completed"


def test_stops_at_max_rounds_without_satisfaction(tmp_path):
    recorder = _Recorder(satisfied_after_evidence=10_000)
    engine = QueryRefinementEngine(
        recorder.planner,
        recorder.retriever,
        recorder.assessor,
        ledger=tmp_path / "refinement.jsonl",
        max_rounds=2,
    )

    result = engine.run("objective", ["criterion"])

    assert result.complete is False
    assert result.rounds == 2
    assert result.reason == "Maximum rounds reached"
    assert result.gaps == ["criterion"]


def test_max_rounds_is_clamped(tmp_path):
    recorder = _Recorder()
    engine = QueryRefinementEngine(
        recorder.planner,
        recorder.retriever,
        recorder.assessor,
        ledger=tmp_path / "refinement.jsonl",
        max_rounds=999,
    )

    assert engine.max_rounds == 10


def test_duplicate_queries_are_not_reissued(tmp_path):
    recorder = _Recorder(satisfied_after_evidence=10_000)

    def planner(objective, gaps, queries_used, number):
        return ["same query"] + [f"round-{number}"]

    engine = QueryRefinementEngine(
        planner,
        recorder.retriever,
        recorder.assessor,
        ledger=tmp_path / "refinement.jsonl",
        max_rounds=3,
    )

    result = engine.run("objective", ["criterion"], initial_queries=["same query"])

    assert result.queries.count("same query") == 1
    assert "round-2" in result.queries and "round-3" in result.queries


def test_query_batch_is_bounded(tmp_path):
    recorder = _Recorder(satisfied_after_evidence=10_000)
    engine = QueryRefinementEngine(
        recorder.planner,
        recorder.retriever,
        recorder.assessor,
        ledger=tmp_path / "refinement.jsonl",
        max_rounds=1,
    )

    result = engine.run(
        "objective",
        ["criterion"],
        initial_queries=[f"query-{index}" for index in range(MAX_QUERIES + 5)],
    )

    assert len(result.queries) == MAX_QUERIES


def test_evidence_is_deduplicated_by_content_fingerprint(tmp_path):
    recorder = _Recorder(satisfied_after_evidence=10_000)
    shared = Evidence(source="source-a", content="identical body", query="q")

    def retriever(query):
        return [shared, Evidence(source="source-a", content="identical body", query=query)]

    engine = QueryRefinementEngine(
        recorder.planner,
        retriever,
        recorder.assessor,
        ledger=tmp_path / "refinement.jsonl",
        max_rounds=2,
    )

    result = engine.run("objective", ["criterion"])

    assert len(result.evidence) == 1


def test_empty_evidence_stops_the_loop(tmp_path):
    recorder = _Recorder()

    def retriever(query):
        return []

    engine = QueryRefinementEngine(
        recorder.planner,
        retriever,
        recorder.assessor,
        ledger=tmp_path / "refinement.jsonl",
        max_rounds=4,
    )

    result = engine.run("objective", ["criterion"])

    assert result.complete is False
    assert result.reason == "No usable evidence retrieved"
    assert result.rounds == 1


def test_retrieval_error_is_logged_and_skipped(tmp_path):
    recorder = _Recorder(satisfied_after_evidence=1)

    def retriever(query):
        raise RuntimeError("upstream unavailable")

    engine = QueryRefinementEngine(
        recorder.planner,
        retriever,
        recorder.assessor,
        ledger=tmp_path / "refinement.jsonl",
        max_rounds=2,
    )

    result = engine.run("objective", ["criterion"])

    assert result.complete is False
    events = [row["event"] for row in _ledger_rows(tmp_path / "refinement.jsonl")]
    assert "retrieval_error" in events


def test_assessment_error_stops_the_loop(tmp_path):
    recorder = _Recorder()

    def assessor(objective, criteria, evidence):
        raise ValueError("assessor offline")

    engine = QueryRefinementEngine(
        recorder.planner,
        recorder.retriever,
        assessor,
        ledger=tmp_path / "refinement.jsonl",
        max_rounds=3,
    )

    result = engine.run("objective", ["criterion"])

    assert result.complete is False
    assert "Assessment failed" in result.reason


def test_evidence_limit_bounds_collection(tmp_path):
    recorder = _Recorder(satisfied_after_evidence=10_000)
    recorder.per_query_results = MAX_EVIDENCE

    engine = QueryRefinementEngine(
        recorder.planner,
        recorder.retriever,
        recorder.assessor,
        ledger=tmp_path / "refinement.jsonl",
        max_rounds=3,
    )

    result = engine.run("objective", ["criterion"])

    assert len(result.evidence) == MAX_EVIDENCE
    assert result.reason == "Evidence limit reached"
