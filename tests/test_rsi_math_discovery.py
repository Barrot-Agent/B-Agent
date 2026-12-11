"""Tests for audited RSI math discovery."""

import json
from pathlib import Path

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.rsi.budget import Budget
from scripts.rsi_math_discovery import run_math_discovery

SAMPLE_PATH = Path(__file__).resolve().parents[1] / "data" / "math_corpus_sample.json"


def _records(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _events(ledger: MMILedger) -> list[dict]:
    return [r for r in _records(ledger.path) if r["event"] == "RSI_MATH_DISCOVERY"]


def test_math_discovery_logs_to_ledger(tmp_path) -> None:
    ledger = MMILedger(tmp_path / "execution_ledger.jsonl")

    result = run_math_discovery(
        ledger,
        Budget(max_tokens=1000, max_seconds=10.0),
        str(SAMPLE_PATH),
    )

    assert result["outcome"] == "PROMOTED"
    assert ledger.verify()
    events = _events(ledger)
    assert len(events) == 1
    assert events[0]["source_id"] == "rsi_math"
    assert events[0]["payload"]["outcome"] == "PROMOTED"
    assert events[0]["payload"]["hypothesis"]["status"] == "unverified"
    assert len(events[0]["record_hash"]) == 64


def test_budget_exhaustion(tmp_path, monkeypatch) -> None:
    ledger = MMILedger(tmp_path / "execution_ledger.jsonl")
    import scripts.rsi_math_discovery as module

    def _forbidden(_nodes):
        raise AssertionError("miner must not run when the budget is exhausted")

    monkeypatch.setattr(module, "mine_patterns", _forbidden)

    result = run_math_discovery(
        ledger,
        Budget(max_compute_units=1),
        str(SAMPLE_PATH),
    )

    assert result["outcome"] == "BUDGET_EXHAUSTED"
    assert result["ledger_record"]["payload"]["outcome"] == "BUDGET_EXHAUSTED"


def test_corpus_error_handling(tmp_path) -> None:
    ledger = MMILedger(tmp_path / "execution_ledger.jsonl")

    result = run_math_discovery(
        ledger,
        Budget(max_tokens=1000, max_seconds=10.0),
        str(tmp_path / "missing_corpus.json"),
    )

    assert result["outcome"] == "CORPUS_ERROR"
    assert ledger.verify()
    events = _events(ledger)
    assert len(events) == 1
    assert events[0]["payload"]["outcome"] == "CORPUS_ERROR"
    assert "not found" in events[0]["payload"]["error"]
