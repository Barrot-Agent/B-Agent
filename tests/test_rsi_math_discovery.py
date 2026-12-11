"""Tests for audited RSI math discovery."""

import json

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.rsi.budget import Budget
from scripts.rsi_math_discovery import build_nodes, run_math_discovery


def _records(path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_math_discovery_logs_to_ledger(tmp_path) -> None:
    ledger = MMILedger(tmp_path / "execution_ledger.jsonl")

    result = run_math_discovery(ledger, build_nodes())

    assert result["outcome"] == "PROMOTED"
    assert ledger.verify()
    events = [r for r in _records(ledger.path) if r["event"] == "RSI_MATH_DISCOVERY"]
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
        build_nodes(),
        budget=Budget(max_compute_units=1),
    )

    assert result["outcome"] == "BUDGET_EXHAUSTED"
    assert result["ledger_record"]["payload"]["outcome"] == "BUDGET_EXHAUSTED"
