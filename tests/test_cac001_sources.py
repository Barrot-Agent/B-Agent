"""Offline validation of the CAC-001 source inventory."""
from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
INVENTORY = REPO / "data" / "research" / "cac001_sources.json"
THEORIES = {"GNW", "IIT", "PREDICTIVE_PROCESSING", "HOT", "ACTIVE_INFERENCE"}


def _payload() -> dict:
    assert INVENTORY.is_file(), "run scripts/cac001_sources.py to build the inventory"
    return json.loads(INVENTORY.read_text(encoding="utf-8"))


def test_inventory_covers_every_directive_theory():
    payload = _payload()
    theories = {record["theory"] for record in payload["records"]}
    assert theories == THEORIES
    assert payload["method"].startswith("reverse-engineering v2")


def test_every_quote_is_a_literal_substring_of_the_stored_abstract():
    for record in _payload()["records"]:
        abstract = record["evidence"]["abstract"]
        for quote in record["quotes"]:
            assert quote in abstract, record["id"]


def test_every_record_carries_provenance_a_falsifier_and_a_limit():
    for record in _payload()["records"]:
        evidence = record["evidence"]
        assert evidence["identifier"]
        assert evidence["title"]
        assert evidence["http_status"] == 200
        assert record["falsifier"].strip()
        assert record["does_not_show"].strip()
        assert record["status"] in {"Q", "E", "X"}


def test_a_verified_record_requires_an_abstract():
    for record in _payload()["records"]:
        if record["status"] == "Q":
            assert record["evidence"]["abstract"]
            assert record["quotes"]


def test_gnw_gap_is_recorded_rather_than_hidden():
    """Both GNW sources are paywalled and deposit no abstract; the grade must say E."""
    gnw = [r for r in _payload()["records"] if r["theory"] == "GNW"]
    assert gnw
    assert all(record["status"] == "E" for record in gnw)
    assert all(record["evidence"]["abstract"] == "" for record in gnw)
