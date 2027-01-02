from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import multiprocessing
from pathlib import Path

import pytest

from barrot_agent.ingestion import mmi_ledger as mmi_ledger_module
from barrot_agent.ingestion.mmi_execution import (
    EXECUTION_VERSION,
    execute_bytes,
)
from barrot_agent.ingestion.mmi_ledger import (
    CHECKPOINT_SCHEMA,
    CHECKPOINT_SECRET_ENV,
    GENESIS_HASH,
    LedgerLockError,
    MMILedger,
)
from barrot_agent.sources.mmi_adapter import PlannerMMIAdapter
from barrot_agent.sources.source_acquisition import AcquisitionTarget


SECRET = "test-checkpoint-secret-value"
OTHER_SECRET = "another-checkpoint-secret-value"


def _historical_record_hash(record: dict) -> str:
    """Recompute the pre-v4.1 canonical record hash independently."""
    import hashlib

    body = dict(record)
    body.pop("record_hash", None)
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _canonical_bytes(value) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _make_valid_record(
    previous_hash: str,
    *,
    event: str = "MANUAL",
    payload: dict | None = None,
    timestamp: str = "2027-01-01T00:00:00+00:00",
) -> dict:
    body = {
        "timestamp": timestamp,
        "event": event,
        "source_id": None,
        "result_hash": None,
        "payload": payload if payload is not None else {"manual": True},
        "previous_hash": previous_hash,
    }
    return {**body, "record_hash": _historical_record_hash(body)}


def _append_manual_record(ledger: MMILedger, **kwargs) -> dict:
    """Append a valid record to the ledger file without updating checkpoint."""
    records = ledger._records()
    previous = records[-1]["record_hash"] if records else GENESIS_HASH
    record = _make_valid_record(previous, **kwargs)
    with ledger.path.open("ab") as handle:
        handle.write((json.dumps(record, sort_keys=True) + "\n").encode("utf-8"))
    return record


def _read_checkpoint(ledger: MMILedger) -> dict:
    return json.loads(ledger.checkpoint_path.read_text(encoding="utf-8"))


def _sign_checkpoint(body: dict, secret: str = SECRET) -> dict:
    import hashlib
    import hmac

    signature = hmac.new(
        secret.encode("utf-8"),
        _canonical_bytes(body),
        hashlib.sha256,
    ).hexdigest()
    return {**body, "hmac": signature}


def _checkpoint_body(ledger: MMILedger) -> dict:
    checkpoint = _read_checkpoint(ledger)
    checkpoint.pop("hmac", None)
    return checkpoint


@pytest.fixture
def secret_env(monkeypatch):
    monkeypatch.setenv(CHECKPOINT_SECRET_ENV, SECRET)
    return SECRET


# ---------------------------------------------------------------------------
# Full and incremental verification
# ---------------------------------------------------------------------------


def test_valid_full_chain_verification_and_audit(tmp_path: Path):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    assert ledger.verify_full() is True
    assert ledger.verify_detailed(full=True)["count"] == 0

    first = ledger.append("STAGE", {"name": "RECEIVED"}, source_id="source-1")
    second = ledger.append("STAGE", {"name": "DECOMPOSED"}, source_id="source-1")

    assert ledger.verify() is True
    assert ledger.verify_full() is True

    report = ledger.verify_detailed(full=True, refresh=False)
    assert report["ok"] is True
    assert report["mode"] == "full"
    assert report["count"] == 2
    assert report["head"] == second["record_hash"]
    # Historical canonicalization and record format preserved exactly.
    assert set(first) == {
        "timestamp",
        "event",
        "source_id",
        "result_hash",
        "payload",
        "previous_hash",
        "record_hash",
    }
    assert first["previous_hash"] == GENESIS_HASH
    assert second["previous_hash"] == first["record_hash"]
    assert first["record_hash"] == _historical_record_hash(first)
    assert second["record_hash"] == _historical_record_hash(second)
    assert ledger.checkpoint_path.exists() is False


def test_incremental_verification_and_fallback_without_checkpoint(
    tmp_path: Path, secret_env
):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})
    ledger.append("STAGE", {"name": "TWO"})

    assert ledger.checkpoint_path.exists()
    report = ledger.verify_detailed(refresh=False)
    assert report["ok"] is True
    assert report["mode"] == "incremental"
    assert report["checkpoint_status"] == "matched"
    assert report["count"] == 2

    # Incremental append still verifies via authenticated anchor.
    third = ledger.append("STAGE", {"name": "THREE"})
    report = ledger.verify_detailed(refresh=False)
    assert report["ok"] is True
    assert report["mode"] == "incremental"
    assert report["head"] == third["record_hash"]
    assert report["count"] == 3

    # Fallback: no checkpoint -> full genesis-to-EOF verification.
    ledger.checkpoint_path.unlink()
    fallback = ledger.verify_detailed()
    assert fallback["ok"] is True
    assert fallback["mode"] == "full"
    assert fallback["fallback"] is True
    assert fallback["checkpoint_status"] == "created"
    assert fallback["checkpoint_refreshed"] is True
    assert ledger.checkpoint_path.exists()
    # Subsequent verification returns to incremental mode.
    assert ledger.verify_detailed(refresh=False)["mode"] == "incremental"


def test_checkpoint_refresh_after_successful_verify(
    tmp_path: Path, secret_env
):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})
    before = _read_checkpoint(ledger)
    report = ledger.verify_detailed()
    assert report["ok"] is True
    assert report["checkpoint_refreshed"] is True
    after = _read_checkpoint(ledger)
    assert after["checkpoint_seq"] == before["checkpoint_seq"] + 1
    assert after["count"] == before["count"] == 1
    assert after["head_hash"] == before["head_hash"]
    # Atomic temp files are cleaned up.
    leftovers = [
        path.name
        for path in ledger.checkpoint_path.parent.iterdir()
        if path.name.endswith(".tmp")
    ]
    assert leftovers == []


def test_append_and_checkpoint_advancement(tmp_path: Path, secret_env):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    first = ledger.append("STAGE", {"name": "ONE"})
    cp1 = _read_checkpoint(ledger)
    assert cp1["schema"] == CHECKPOINT_SCHEMA
    assert cp1["count"] == 1
    assert cp1["head_hash"] == first["record_hash"]
    assert cp1["checkpoint_seq"] == 1
    assert cp1["byte_offset"] == ledger.path.stat().st_size
    assert cp1["prefix_sha256"] == _sha256_file(ledger.path)
    assert cp1["hmac"]

    second = ledger.append("STAGE", {"name": "TWO"})
    cp2 = _read_checkpoint(ledger)
    assert cp2["count"] == 2
    assert cp2["head_hash"] == second["record_hash"]
    assert cp2["checkpoint_seq"] == cp1["checkpoint_seq"] + 1
    assert cp2["byte_offset"] == ledger.path.stat().st_size
    assert cp2["prefix_sha256"] == _sha256_file(ledger.path)

    # Checkpoint is authenticated, not merely checksummed.
    body = dict(cp2)
    signature = body.pop("hmac")
    assert signature == _sign_checkpoint(body)["hmac"]


def _sha256_file(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Tampering and integrity failures
# ---------------------------------------------------------------------------


def test_record_tampering_is_detected(tmp_path: Path, secret_env):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "RECEIVED"})
    ledger.append("STAGE", {"name": "DECOMPOSED"})

    lines = ledger.path.read_text(encoding="utf-8").splitlines()
    lines[0] = lines[0].replace("RECEIVED", "TAMPERED")
    ledger.path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    assert ledger.verify() is False
    assert ledger.verify_full() is False
    report = ledger.verify_detailed(refresh=False)
    assert report["ok"] is False
    assert report["error"]

    with pytest.raises(RuntimeError):
        ledger.append("AFTER_TAMPER", {}, source_id="source-1")


def test_reserialized_prefix_tampering_detected_after_checkpoint(
    tmp_path: Path, secret_env
):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})
    ledger.append("STAGE", {"name": "TWO"})
    ledger.append("STAGE", {"name": "THREE"})

    # Rewrite a prefix record while keeping its stored hash field untouched so
    # the anchored head hash would still match if the prefix were not bound.
    lines = ledger.path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    record["payload"] = {"name": "REPLACED"}
    lines[0] = json.dumps(record, sort_keys=True)
    ledger.path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    assert ledger.verify() is False
    assert ledger.verify_full() is False
    assert ledger.verify_detailed()["checkpoint_status"] in {
        "rollback",
        "unverified",
    }


def test_suffix_tampering_detected_incrementally(tmp_path: Path, secret_env):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})
    # Append a record with a broken previous_hash directly to the file.
    bad = _make_valid_record(GENESIS_HASH, event="BROKEN")
    with ledger.path.open("ab") as handle:
        handle.write((json.dumps(bad, sort_keys=True) + "\n").encode("utf-8"))

    report = ledger.verify_detailed(refresh=False)
    assert report["ok"] is False
    assert ledger.verify() is False


def test_checkpoint_tampering_detected(tmp_path: Path, secret_env):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})

    checkpoint = _read_checkpoint(ledger)
    checkpoint["count"] = 99
    ledger.checkpoint_path.write_text(
        json.dumps(checkpoint, sort_keys=True) + "\n", encoding="utf-8"
    )

    assert ledger.verify() is False
    assert ledger.verify_full() is False
    report = ledger.verify_detailed(refresh=False)
    assert report["checkpoint_status"] == "invalid"
    assert "signature" in report["error"].lower()

    # Invalid signature must not fall back to trusting or repairing state.
    with pytest.raises(RuntimeError):
        ledger.append("AFTER_TAMPER", {})


def test_malformed_checkpoint_is_rejected(tmp_path: Path, secret_env):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})
    ledger.checkpoint_path.write_text("not-json\n", encoding="utf-8")
    assert ledger.verify() is False
    assert ledger.verify_detailed()["checkpoint_status"] == "invalid"


def test_signed_checkpoint_field_validation(tmp_path: Path, secret_env):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})
    good = _checkpoint_body(ledger)

    invalid_variants = [
        {**good, "schema": "wrong-schema"},
        {**good, "count": -1},
        {**good, "count": True},
        {**good, "byte_offset": -5},
        {**good, "byte_offset": False},
        {**good, "checkpoint_seq": 0},
        {**good, "checkpoint_seq": True},
        {**good, "head_hash": "short"},
        {**good, "head_hash": "z" * 64},
        {**good, "prefix_sha256": "short"},
    ]
    for body in invalid_variants:
        ledger.checkpoint_path.write_text(
            json.dumps(_sign_checkpoint(body), sort_keys=True) + "\n",
            encoding="utf-8",
        )
        assert ledger.verify() is False
        assert ledger.verify_detailed(refresh=False)["checkpoint_status"] == "invalid"


def test_checkpoint_rollback_and_replacement_detected(
    tmp_path: Path, secret_env
):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})
    ledger.append("STAGE", {"name": "TWO"})
    saved_checkpoint = ledger.checkpoint_path.read_bytes()
    saved_seq = _read_checkpoint(ledger)["checkpoint_seq"]

    ledger.append("STAGE", {"name": "THREE"})
    assert _read_checkpoint(ledger)["checkpoint_seq"] > saved_seq

    # Replay of an older valid (correctly HMAC-authenticated) checkpoint.
    ledger.checkpoint_path.write_bytes(saved_checkpoint)
    report = ledger.verify_detailed(refresh=False)
    assert report["ok"] is False
    assert report["checkpoint_status"] == "rollback"
    assert "rollback" in report["error"]
    assert ledger.verify_full() is False

    # Ledger truncation below the authenticated checkpoint.
    other = MMILedger(tmp_path / "other.jsonl")
    other.append("STAGE", {"name": "ONE"})
    other.append("STAGE", {"name": "TWO"})
    other.append("STAGE", {"name": "THREE"})
    lines = other.path.read_text(encoding="utf-8").splitlines()
    other.path.write_text(lines[0] + "\n", encoding="utf-8")
    truncation = other.verify_detailed(refresh=False)
    assert truncation["ok"] is False
    assert truncation["checkpoint_status"] == "rollback"

    # Checkpoint replacement from a different ledger signed with same secret.
    replacement = MMILedger(tmp_path / "replacement.jsonl")
    replacement.append("STAGE", {"name": "OTHER"})
    ledger.checkpoint_path.write_bytes(replacement.checkpoint_path.read_bytes())
    assert ledger.verify() is False


def test_missing_checkpoint_secret_fails_closed(
    tmp_path: Path, secret_env, monkeypatch
):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})
    checkpoint_bytes = ledger.checkpoint_path.read_bytes()

    monkeypatch.delenv(CHECKPOINT_SECRET_ENV)
    report = ledger.verify_detailed(refresh=False)
    assert report["ok"] is False
    assert report["checkpoint_status"] == "missing_secret"
    assert ledger.verify() is False
    assert ledger.verify_full() is False
    with pytest.raises(RuntimeError):
        ledger.append("DENIED", {})
    # Verification must not modify or delete the unauthenticated checkpoint.
    assert ledger.checkpoint_path.read_bytes() == checkpoint_bytes

    # An empty secret is treated the same as a missing secret.
    monkeypatch.setenv(CHECKPOINT_SECRET_ENV, "   ")
    assert ledger.verify() is False


def test_legacy_ledger_without_secret_still_verifies(tmp_path: Path, monkeypatch):
    monkeypatch.delenv(CHECKPOINT_SECRET_ENV, raising=False)
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})
    ledger.append("STAGE", {"name": "TWO"})
    assert ledger.checkpoint_path.exists() is False
    assert ledger.verify() is True
    assert ledger.verify_full() is True


def test_malformed_and_truncated_ledger_files(tmp_path: Path):
    ledger = MMILedger(tmp_path / "ledger.jsonl")

    cases = [
        b"not json\n",
        b"[1, 2, 3]\n",
        json.dumps({"event": "MISSING_HASH"}).encode() + b"\n",
        b'{"event": "TRUNCATED"',
    ]
    for content in cases:
        ledger.path.write_bytes(content)
        assert ledger.verify() is False
        assert ledger.verify_full() is False
        with pytest.raises(RuntimeError):
            ledger.append("DENIED", {})

    # Valid record followed by a truncated partial line.
    good = _make_valid_record(GENESIS_HASH)
    ledger.path.write_bytes(
        (json.dumps(good, sort_keys=True) + "\n").encode("utf-8")
        + b'{"partial":'
    )
    assert ledger.verify() is False
    assert ledger.verify_full() is False
    # Verification must not silently repair the file.
    assert ledger.path.read_bytes().endswith(b'{"partial":')


def test_malformed_suffix_after_checkpoint_is_detected(
    tmp_path: Path, secret_env
):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})
    with ledger.path.open("ab") as handle:
        handle.write(b"{broken-json}\n")
    report = ledger.verify_detailed(refresh=False)
    assert report["ok"] is False
    assert ledger.verify() is False


# ---------------------------------------------------------------------------
# Durability, recovery, concurrency, locking
# ---------------------------------------------------------------------------


def test_crash_recovery_stale_checkpoint_is_verified_and_refreshed(
    tmp_path: Path, secret_env
):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})
    ledger.append("STAGE", {"name": "TWO"})
    before = _read_checkpoint(ledger)

    # Simulate a crash after the durable ledger write but before checkpoint
    # advancement.
    manual = _append_manual_record(ledger, event="CRASH_RECOVERY")

    report = ledger.verify_detailed(refresh=False)
    assert report["ok"] is True
    assert report["checkpoint_status"] == "stale"
    assert report["mode"] == "incremental"
    assert report["count"] == 3
    assert report["head"] == manual["record_hash"]

    # Refresh advances the authenticated checkpoint to the recovered head.
    recovered = ledger.verify_detailed()
    assert recovered["ok"] is True
    assert recovered["checkpoint_refreshed"] is True
    after = _read_checkpoint(ledger)
    assert after["count"] == 3
    assert after["head_hash"] == manual["record_hash"]
    assert after["checkpoint_seq"] == before["checkpoint_seq"] + 1

    # A fresh instance recovers deterministically.
    fresh = MMILedger(ledger.path)
    assert fresh.verify() is True
    fresh.append("STAGE", {"name": "FOUR"})
    assert fresh.verify() is True
    assert _read_checkpoint(fresh)["count"] == 4


def test_concurrent_appends_in_threads(tmp_path: Path, secret_env):
    ledger = MMILedger(tmp_path / "ledger.jsonl")

    def worker(index: int) -> int:
        for step in range(5):
            ledger.append(
                "CONCURRENT",
                {"worker": index, "step": step},
                source_id=f"worker-{index}-{step}",
            )
        return 5

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(worker, range(4)))
    assert sum(results) == 20
    assert ledger.verify() is True
    assert ledger.verify_full() is True
    records = ledger._records()
    assert len(records) == 20
    assert _read_checkpoint(ledger)["count"] == 20
    assert len({record["record_hash"] for record in records}) == 20


def _process_worker(path: str, worker_id: int, secret: str) -> int:
    import os

    os.environ[CHECKPOINT_SECRET_ENV] = secret
    ledger = MMILedger(path)
    for step in range(5):
        ledger.append(
            "PROCESS",
            {"worker": worker_id, "step": step},
            source_id=f"proc-{worker_id}-{step}",
        )
    return 5


def test_concurrent_appends_across_processes(tmp_path: Path, secret_env):
    try:
        context = multiprocessing.get_context("fork")
    except ValueError:  # pragma: no cover - platform dependent
        pytest.skip("fork multiprocessing unavailable")
    ledger_path = str(tmp_path / "ledger.jsonl")
    with context.Pool(2) as pool:
        counts = pool.starmap(
            _process_worker,
            [
                (ledger_path, 0, SECRET),
                (ledger_path, 1, SECRET),
            ],
        )
    assert sum(counts) == 10
    ledger = MMILedger(ledger_path)
    assert ledger.verify() is True
    assert ledger.verify_full() is True
    assert len(ledger._records()) == 10


def test_locking_file_and_fail_closed_when_unavailable(
    tmp_path: Path, secret_env, monkeypatch
):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})
    assert ledger.lock_path.exists()

    monkeypatch.setattr(mmi_ledger_module, "_fcntl", None)
    monkeypatch.setattr(mmi_ledger_module, "_msvcrt", None)
    with pytest.raises(LedgerLockError):
        ledger.append("DENIED", {})
    with pytest.raises(LedgerLockError):
        ledger.verify_detailed()
    with pytest.raises(LedgerLockError):
        ledger.has_record(source_id="x")


def test_windows_style_locking_fallback(
    tmp_path: Path, secret_env, monkeypatch
):
    calls: list[tuple[int, int]] = []

    class FakeMsvcrt:
        LK_NBLCK = 2
        LK_UNLCK = 0

        @staticmethod
        def locking(fd: int, mode: int, length: int) -> None:
            calls.append((mode, length))

    monkeypatch.setattr(mmi_ledger_module, "_fcntl", None)
    monkeypatch.setattr(mmi_ledger_module, "_msvcrt", FakeMsvcrt)

    ledger = MMILedger(tmp_path / "ledger.jsonl")
    ledger.append("STAGE", {"name": "ONE"})
    assert ledger.verify() is True
    assert (FakeMsvcrt.LK_NBLCK, 1) in calls
    assert (FakeMsvcrt.LK_UNLCK, 1) in calls


def test_windows_style_locking_timeout_fails_closed(
    tmp_path: Path, monkeypatch
):
    class AlwaysBusyMsvcrt:
        LK_NBLCK = 2
        LK_UNLCK = 0

        @staticmethod
        def locking(fd: int, mode: int, length: int) -> None:
            raise OSError("busy")

    monkeypatch.setattr(mmi_ledger_module, "_fcntl", None)
    monkeypatch.setattr(mmi_ledger_module, "_msvcrt", AlwaysBusyMsvcrt)
    lock = mmi_ledger_module._LedgerLock(tmp_path / "ledger.lock", timeout=0.0)
    with pytest.raises(LedgerLockError):
        lock.__enter__()


def test_checkpoint_is_portable_and_contains_no_machine_identity(
    tmp_path: Path, secret_env
):
    original = MMILedger(tmp_path / "a" / "ledger.jsonl")
    original.append("STAGE", {"name": "ONE"})
    original.append("STAGE", {"name": "TWO"})

    checkpoint_text = original.checkpoint_path.read_text(encoding="utf-8")
    checkpoint = json.loads(checkpoint_text)
    assert set(checkpoint) == {
        "schema",
        "count",
        "head_hash",
        "byte_offset",
        "prefix_sha256",
        "checkpoint_seq",
        "updated_at",
        "hmac",
    }
    assert SECRET not in checkpoint_text
    assert str(tmp_path) not in checkpoint_text

    # Copy ledger + checkpoint to a different path and device location.
    moved_dir = tmp_path / "moved" / "nested"
    moved_dir.mkdir(parents=True)
    moved_ledger = moved_dir / "renamed.jsonl"
    moved_ledger.write_bytes(original.path.read_bytes())
    MMILedger(moved_ledger).checkpoint_path.write_bytes(
        original.checkpoint_path.read_bytes()
    )

    moved = MMILedger(moved_ledger)
    assert moved.verify() is True
    assert moved.verify_detailed(refresh=False)["mode"] == "incremental"


def test_has_record_and_empty_checkpoint(tmp_path: Path, secret_env):
    ledger = MMILedger(tmp_path / "ledger.jsonl")
    assert ledger.verify() is True
    checkpoint = _read_checkpoint(ledger)
    assert checkpoint["count"] == 0
    assert checkpoint["head_hash"] == GENESIS_HASH
    assert checkpoint["byte_offset"] == 0

    assert ledger.has_record(source_id="source-1") is False
    ledger.append("STAGE", {"name": "ONE"}, source_id="source-1")
    assert ledger.has_record(source_id="source-1") is True
    assert ledger.has_record(source_id="source-1", event="STAGE") is True
    assert ledger.has_record(source_id="other") is False
    assert ledger.has_record(event="OTHER") is False


# ---------------------------------------------------------------------------
# Existing execution API compatibility
# ---------------------------------------------------------------------------


def _make_execution_request():
    target = AcquisitionTarget(
        target_id="v41-execution-target",
        need_id="v41-execution-need",
        source_type="dataset",
        name="v41 Execution Dataset",
        purpose="v4.1 compatibility test",
        discovery_uri="https://example.org/discovery",
        acquisition_uri="https://example.org/data",
        publisher="Example Publisher",
        provenance_requirements=["publisher", "retrieval_timestamp"],
        verification_requirements=["hash"],
        mmi_required=True,
        independent_corroboration_required=True,
    )
    return PlannerMMIAdapter().build_request(target)


def test_execution_api_compatibility_with_authenticated_ledger(
    tmp_path: Path, secret_env
):
    assert EXECUTION_VERSION == "1.0"
    ledger_path = tmp_path / "ledger.jsonl"
    result = execute_bytes(
        _make_execution_request(),
        b"v4.1 execution evidence",
        ledger_path=ledger_path,
        content_type="text/plain",
        source_version="v1",
    )
    assert result.source.content_hash
    assert result.protocol_complete is False
    assert result.knowledge_complete is False

    ledger = MMILedger(ledger_path)
    assert ledger.verify() is True
    assert ledger.verify_full() is True
    records = ledger._records()
    assert [record["event"] for record in records] == [
        "MMI_EXECUTION_RECEIVED",
        "MMI_EXECUTION_RESULT",
    ]
    assert records[1]["previous_hash"] == records[0]["record_hash"]
    assert all(
        record["record_hash"] == _historical_record_hash(record)
        for record in records
    )
    assert _read_checkpoint(ledger)["count"] == 2


def test_execution_api_compatibility_legacy_without_secret(
    tmp_path: Path, monkeypatch
):
    monkeypatch.delenv(CHECKPOINT_SECRET_ENV, raising=False)
    ledger_path = tmp_path / "ledger.jsonl"
    execute_bytes(
        _make_execution_request(),
        b"legacy execution evidence",
        ledger_path=ledger_path,
    )
    ledger = MMILedger(ledger_path)
    assert ledger.checkpoint_path.exists() is False
    assert ledger.verify() is True
    assert ledger.verify_full() is True
