"""Tests for the append-only evidence ledger and gate evaluation."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from barrot_agent.evidencelocker import (
    GENESIS_HASH,
    RESERVED_FIELDS,
    EvidenceLedger,
    GateInputs,
    IntegrityError,
    ValidationError,
    canonical_bytes,
    compute_record_hash,
    evaluate_gates,
    main,
    repair_torn_tail,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_record(seq, prev_hash, kind, *, run_id="test-run", ts=1, **extra):
    record = {
        "schema_version": 1,
        "seq": seq,
        "timestamp_ns": ts,
        "run_id": run_id,
        "kind": kind,
        "prev_hash": prev_hash,
    }
    record.update(extra)
    record["record_hash"] = compute_record_hash(record)
    return record


def write_records(path, records):
    path.write_bytes(b"".join(canonical_bytes(r) + b"\n" for r in records))


def propose_n(ledger, n):
    return [ledger.propose({"i": i}) for i in range(n)]


# ---------------------------------------------------------------------------
# Basics
# ---------------------------------------------------------------------------


def test_empty_ledger_verifies(tmp_path):
    ledger = EvidenceLedger(tmp_path / "ledger.jsonl")
    summary = ledger.verify()
    assert summary == {"ok": True, "count": 0, "head": GENESIS_HASH}


def test_first_record_uses_genesis(tmp_path):
    ledger = EvidenceLedger(tmp_path / "ledger.jsonl")
    record = ledger.propose({"claim": "first"})
    assert record["seq"] == 0
    assert record["prev_hash"] == GENESIS_HASH
    assert record["kind"] == "PROPOSAL"


def test_seq_increments(tmp_path):
    ledger = EvidenceLedger(tmp_path / "ledger.jsonl")
    records = propose_n(ledger, 3)
    assert [r["seq"] for r in records] == [0, 1, 2]
    assert ledger.verify()["count"] == 3


def test_hash_chain_links(tmp_path):
    ledger = EvidenceLedger(tmp_path / "ledger.jsonl")
    records = propose_n(ledger, 3)
    assert records[0]["prev_hash"] == GENESIS_HASH
    for previous, current in zip(records, records[1:]):
        assert current["prev_hash"] == previous["record_hash"]
        assert current["record_hash"] == compute_record_hash(current)


def test_verify_summary_shape(tmp_path):
    ledger = EvidenceLedger(tmp_path / "ledger.jsonl")
    propose_n(ledger, 2)
    summary = ledger.verify()
    assert summary["ok"] is True
    assert summary["count"] == 2
    assert summary["head"] == ledger.records()[-1]["record_hash"]


def test_records_returns_all(tmp_path):
    ledger = EvidenceLedger(tmp_path / "ledger.jsonl")
    propose_n(ledger, 3)
    assert [r["i"] for r in ledger.records()] == [0, 1, 2]


# ---------------------------------------------------------------------------
# Reserved fields and canonical encoding
# ---------------------------------------------------------------------------


def test_propose_rejects_reserved_fields(tmp_path):
    ledger = EvidenceLedger(tmp_path / "ledger.jsonl")
    for field in sorted(RESERVED_FIELDS):
        with pytest.raises(ValidationError):
            ledger.propose({"ok": 1, field: "nope"})
    assert ledger.verify()["count"] == 0


def test_propose_rejects_non_string_payload_key(tmp_path):
    ledger = EvidenceLedger(tmp_path / "ledger.jsonl")
    with pytest.raises(ValidationError):
        ledger.propose({1: "value"})


def test_appends_are_canonical_jsonl(tmp_path):
    path = tmp_path / "ledger.jsonl"
    ledger = EvidenceLedger(path)
    propose_n(ledger, 3)
    lines = path.read_bytes().split(b"\n")[:-1]
    assert len(lines) == 3
    for line in lines:
        assert line == canonical_bytes(json.loads(line))


# ---------------------------------------------------------------------------
# verify() rejection cases
# ---------------------------------------------------------------------------


def test_verify_rejects_bad_json(tmp_path):
    path = tmp_path / "ledger.jsonl"
    path.write_bytes(b"{not json}\n")
    with pytest.raises(IntegrityError):
        EvidenceLedger(path).verify()


def test_verify_rejects_non_canonical_bytes(tmp_path):
    path = tmp_path / "ledger.jsonl"
    record = make_record(0, GENESIS_HASH, "PROPOSAL")
    spaced = json.dumps(record, sort_keys=True).encode("utf-8") + b"\n"
    path.write_bytes(spaced)
    with pytest.raises(IntegrityError):
        EvidenceLedger(path).verify()


def test_verify_rejects_wrong_seq(tmp_path):
    path = tmp_path / "ledger.jsonl"
    write_records(path, [make_record(1, GENESIS_HASH, "PROPOSAL")])
    with pytest.raises(IntegrityError):
        EvidenceLedger(path).verify()


def test_verify_rejects_broken_chain(tmp_path):
    path = tmp_path / "ledger.jsonl"
    first = make_record(0, GENESIS_HASH, "PROPOSAL")
    second = make_record(1, GENESIS_HASH, "PROPOSAL")  # wrong prev_hash
    write_records(path, [first, second])
    with pytest.raises(IntegrityError):
        EvidenceLedger(path).verify()


def test_verify_rejects_missing_trailing_newline(tmp_path):
    path = tmp_path / "ledger.jsonl"
    record = make_record(0, GENESIS_HASH, "PROPOSAL")
    path.write_bytes(canonical_bytes(record))  # no newline
    with pytest.raises(IntegrityError):
        EvidenceLedger(path).verify()


def test_verify_rejects_orphan_outcome(tmp_path):
    path = tmp_path / "ledger.jsonl"
    orphan = make_record(
        0, GENESIS_HASH, "OUTCOME", proposal_seq=0, proposal_hash="x", verdict="PASS"
    )
    write_records(path, [orphan])
    with pytest.raises(IntegrityError):
        EvidenceLedger(path).verify()


def test_verify_rejects_duplicate_outcome(tmp_path):
    path = tmp_path / "ledger.jsonl"
    proposal = make_record(0, GENESIS_HASH, "PROPOSAL")
    outcome = make_record(
        1,
        proposal["record_hash"],
        "OUTCOME",
        proposal_seq=0,
        proposal_hash=proposal["record_hash"],
        verdict="PASS",
    )
    duplicate = make_record(
        2,
        outcome["record_hash"],
        "OUTCOME",
        proposal_seq=0,
        proposal_hash=proposal["record_hash"],
        verdict="FAIL",
    )
    write_records(path, [proposal, outcome, duplicate])
    with pytest.raises(IntegrityError):
        EvidenceLedger(path).verify()


def test_verify_rejects_invalid_verdict(tmp_path):
    path = tmp_path / "ledger.jsonl"
    proposal = make_record(0, GENESIS_HASH, "PROPOSAL")
    outcome = make_record(
        1,
        proposal["record_hash"],
        "OUTCOME",
        proposal_seq=0,
        proposal_hash=proposal["record_hash"],
        verdict="MAYBE",
    )
    write_records(path, [proposal, outcome])
    with pytest.raises(IntegrityError):
        EvidenceLedger(path).verify()


# ---------------------------------------------------------------------------
# Outcomes
# ---------------------------------------------------------------------------


def test_record_outcome_computes_verdict(tmp_path):
    ledger = EvidenceLedger(tmp_path / "ledger.jsonl")
    ledger.propose({"claim": "effect"})
    inputs = GateInputs(effect=1.0, ci_low=0.5, ci_high=1.5, direction="positive")
    outcome = ledger.record_outcome(0, inputs)
    assert outcome["kind"] == "OUTCOME"
    assert outcome["verdict"] == evaluate_gates(inputs) == "PASS"
    assert outcome["proposal_hash"] == ledger.records()[0]["record_hash"]
    assert ledger.verify()["count"] == 2


def test_record_outcome_rejects_unknown_proposal(tmp_path):
    ledger = EvidenceLedger(tmp_path / "ledger.jsonl")
    with pytest.raises(ValidationError):
        ledger.record_outcome(5, GateInputs(1.0, 0.5, 1.5))


def test_record_outcome_rejects_duplicate(tmp_path):
    ledger = EvidenceLedger(tmp_path / "ledger.jsonl")
    ledger.propose({"claim": "effect"})
    ledger.record_outcome(0, GateInputs(1.0, 0.5, 1.5))
    with pytest.raises(ValidationError):
        ledger.record_outcome(0, GateInputs(1.0, 0.5, 1.5))
    assert ledger.verify()["count"] == 2


# ---------------------------------------------------------------------------
# Torn-tail repair (explicit opt-in)
# ---------------------------------------------------------------------------


def test_repair_torn_tail_is_opt_in(tmp_path):
    path = tmp_path / "ledger.jsonl"
    ledger = EvidenceLedger(path)
    ledger.propose({"a": 1})
    path.write_bytes(path.read_bytes() + b'{"torn":')
    before = path.read_bytes()

    with pytest.raises(ValidationError):
        repair_torn_tail(path)
    with pytest.raises(ValidationError):
        ledger.repair_tail()
    assert path.read_bytes() == before
    with pytest.raises(IntegrityError):
        ledger.verify()


def test_repair_torn_tail_truncates_partial(tmp_path):
    path = tmp_path / "ledger.jsonl"
    ledger = EvidenceLedger(path)
    ledger.propose({"a": 1})
    ledger.propose({"a": 2})
    partial = b'{"seq":2,"torn":'
    path.write_bytes(path.read_bytes() + partial)

    with pytest.raises(IntegrityError):
        ledger.verify()

    result = repair_torn_tail(path, allow_truncate=True)
    assert result == {
        "repaired": True,
        "action": "truncated",
        "bytes_removed": len(partial),
    }
    assert ledger.verify()["count"] == 2
    assert path.read_bytes().endswith(b"\n")


def test_repair_torn_tail_restores_missing_newline(tmp_path):
    path = tmp_path / "ledger.jsonl"
    ledger = EvidenceLedger(path)
    ledger.propose({"a": 1})
    first = ledger.records()[0]
    second = make_record(
        1, first["record_hash"], "PROPOSAL", run_id=first["run_id"], ts=2, note="second"
    )
    path.write_bytes(canonical_bytes(first) + b"\n" + canonical_bytes(second))

    with pytest.raises(IntegrityError):
        ledger.verify()

    result = repair_torn_tail(path, allow_truncate=True)
    assert result == {"repaired": True, "action": "completed", "bytes_removed": 0}
    summary = ledger.verify()
    assert summary["count"] == 2
    assert ledger.records()[1]["note"] == "second"


def test_repair_torn_tail_refuses_corrupt_prefix(tmp_path):
    path = tmp_path / "ledger.jsonl"
    ledger = EvidenceLedger(path)
    ledger.propose({"a": 1})
    data = bytearray(path.read_bytes())
    marker = b'"record_hash":"'
    head = data.find(marker) + len(marker)
    data[head] = ord("0") if data[head] != ord("0") else ord("1")
    path.write_bytes(bytes(data) + b'{"torn":')
    before = path.read_bytes()

    with pytest.raises(IntegrityError):
        repair_torn_tail(path, allow_truncate=True)
    assert path.read_bytes() == before


# ---------------------------------------------------------------------------
# Gate evaluation and concurrency
# ---------------------------------------------------------------------------


def test_evaluate_gates_pass_and_fail():
    assert evaluate_gates(GateInputs(1.0, 0.5, 1.5, direction="positive")) == "PASS"
    assert evaluate_gates(GateInputs(-1.0, -1.5, -0.5, direction="negative")) == "PASS"
    assert evaluate_gates(GateInputs(0.1, -0.5, 0.7, direction="positive")) == "FAIL"
    assert evaluate_gates(GateInputs(1.0, 0.5, 1.5, direction="either")) == "PASS"


def test_gate_effect_equals_minimum_effect_passes():
    inputs = GateInputs(
        effect=0.5, ci_low=0.5, ci_high=1.0, minimum_effect=0.5, direction="positive"
    )
    assert evaluate_gates(inputs) == "PASS"


def test_gate_zero_effect_with_zero_minimum_passes():
    inputs = GateInputs(
        effect=0.0, ci_low=0.0, ci_high=1.0, minimum_effect=0.0, direction="positive"
    )
    assert evaluate_gates(inputs) == "PASS"


def test_gate_either_straddling_zero_fails():
    inputs = GateInputs(
        effect=0.1, ci_low=-0.2, ci_high=0.4, minimum_effect=0.0, direction="either"
    )
    assert evaluate_gates(inputs) == "FAIL"


def test_gate_rejects_bool_and_non_finite_inputs():
    base = {
        "effect": 1.0,
        "ci_low": 0.5,
        "ci_high": 1.5,
        "minimum_effect": 0.0,
        "direction": "positive",
    }
    for bad in (
        {"effect": True},
        {"ci_low": False},
        {"ci_high": float("nan")},
        {"minimum_effect": float("inf")},
        {"effect": float("-inf")},
    ):
        kwargs = dict(base)
        kwargs.update(bad)
        with pytest.raises(ValidationError):
            evaluate_gates(GateInputs(**kwargs))


def test_ledger_rejects_non_string_run_id(tmp_path):
    for bad in (123, None, b"bytes"):
        with pytest.raises(ValidationError):
            EvidenceLedger(tmp_path / "ledger.jsonl", run_id=bad)


def test_threaded_appends_serialized(tmp_path):
    ledger = EvidenceLedger(tmp_path / "ledger.jsonl")

    def worker(worker_id):
        return [ledger.propose({"worker": worker_id, "n": n})["seq"] for n in range(5)]

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(worker, range(4)))

    seqs = sorted(seq for batch in results for seq in batch)
    assert seqs == list(range(20))
    assert ledger.verify()["count"] == 20


# ---------------------------------------------------------------------------
# Command-line interface
# ---------------------------------------------------------------------------


def test_cli_verify_checkpoint_check_roundtrip(tmp_path):
    ledger_path = tmp_path / "ledger.jsonl"
    checkpoint_path = tmp_path / "checkpoint.json"
    EvidenceLedger(ledger_path).propose({"x": 1})

    assert main(["verify", str(ledger_path)]) == 0
    assert main(["checkpoint", str(ledger_path), str(checkpoint_path)]) == 0
    assert main(["check", str(ledger_path), str(checkpoint_path)]) == 0

    # Advancing the ledger must make the old checkpoint fail.
    EvidenceLedger(ledger_path).propose({"x": 2})
    assert main(["check", str(ledger_path), str(checkpoint_path)]) != 0


def test_cli_nonzero_on_integrity_error(tmp_path):
    bad = tmp_path / "bad.jsonl"
    bad.write_bytes(b"{not json}\n")
    assert main(["verify", str(bad)]) != 0


def test_cli_module_entrypoint(tmp_path, monkeypatch):
    import runpy
    import sys

    from barrot_agent import evidencelocker as module

    ledger_path = tmp_path / "ledger.jsonl"
    EvidenceLedger(ledger_path).propose({"x": 1})
    monkeypatch.setattr(
        sys, "argv", ["evidencelocker", "verify", str(ledger_path)]
    )
    with pytest.raises(SystemExit) as excinfo:
        runpy.run_path(module.__file__, run_name="__main__")
    assert excinfo.value.code == 0
