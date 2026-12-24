"""Tests for audited RSI math discovery."""

import json
import sys
from pathlib import Path

from barrot_agent.ingestion.mmi_ledger import MMILedger
from barrot_agent.rsi.budget import Budget
from scripts.rsi_math_discovery import main, run_math_discovery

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

    assert result["outcome"] == "ANALOGY_CANDIDATE"
    assert ledger.verify()
    events = _events(ledger)
    assert len(events) == 1
    assert events[0]["source_id"] == "rsi_math"
    assert events[0]["payload"]["outcome"] == "ANALOGY_CANDIDATE"
    assert events[0]["payload"]["hypothesis"]["status"] == "unverified"
    verification = events[0]["payload"]["verification"]
    assert verification["assertion_passed"] is True
    assert verification["formal_proof"] is False
    assert verification["independent_verification"] is False
    assert len(events[0]["record_hash"]) == 64


def test_qualified_ids_are_verified_not_name_error(tmp_path) -> None:
    corpus = tmp_path / "qualified.json"
    corpus.write_text(
        json.dumps([
            {
                "id": "Mathlib.Alpha",
                "domain": "Algebra",
                "signature": "def f (x : Type u) -> Type v",
                "deps": ["Mathlib.Common"],
            },
            {
                "id": "Mathlib.Beta",
                "domain": "Topology",
                "signature": "def g (y : Type u) -> Type v",
                "deps": ["Mathlib.Common"],
            },
            {
                "id": "Mathlib.Common",
                "domain": "Common",
                "signature": "def c",
                "deps": [],
            },
        ]),
        encoding="utf-8",
    )
    ledger = MMILedger(tmp_path / "execution_ledger.jsonl")

    result = run_math_discovery(
        ledger,
        Budget(max_tokens=1000, max_seconds=10.0),
        str(corpus),
    )

    assert result["outcome"] == "ANALOGY_CANDIDATE"
    assert result["verification"]["assertion_passed"] is True
    assert result["verification"]["error"] is None
    assert ledger.verify()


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


def test_missing_corpus_exits_loudly(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    missing = tmp_path / "does_not_exist.json"
    monkeypatch.setattr(sys, "argv", ["rsi_math_discovery.py", str(missing)])

    code = main()

    assert code == 1
    ledger_path = tmp_path / ".barrot" / "mmi" / "execution_ledger.jsonl"
    events = [r for r in _records(ledger_path) if r["event"] == "RSI_MATH_DISCOVERY"]
    assert len(events) == 1
    assert events[0]["payload"]["outcome"] == "CORPUS_ERROR"
    assert "does_not_exist.json" in events[0]["payload"]["error"]
    captured = capsys.readouterr()
    assert "cannot load corpus" in captured.err
    assert "does_not_exist.json" in captured.err


def test_explicit_corpus_path_is_honored(tmp_path, monkeypatch) -> None:
    import scripts.rsi_math_discovery as module

    seen: dict[str, str] = {}

    def _capture(_ledger, _budget, corpus_path):
        seen["corpus"] = corpus_path
        return {"outcome": "NO_MATCH", "ledger_record": {"record_hash": "0" * 64}}

    monkeypatch.setattr(module, "run_math_discovery", _capture)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["rsi_math_discovery.py", "data/custom.json"])

    assert main() == 0
    assert seen["corpus"] == "data/custom.json"


def test_default_corpus_path(tmp_path, monkeypatch) -> None:
    import scripts.rsi_math_discovery as module

    seen: dict[str, str] = {}

    def _capture(_ledger, _budget, corpus_path):
        seen["corpus"] = corpus_path
        return {"outcome": "NO_MATCH", "ledger_record": {"record_hash": "0" * 64}}

    monkeypatch.setattr(module, "run_math_discovery", _capture)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["rsi_math_discovery.py"])

    assert main() == 0
    assert seen["corpus"] == module.DEFAULT_CORPUS_PATH
    assert seen["corpus"] == "data/math_corpus_sample.json"
