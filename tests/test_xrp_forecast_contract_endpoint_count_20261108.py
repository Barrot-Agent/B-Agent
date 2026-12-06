from pathlib import Path

from barrot_agent.evolution.xrp_public_ingestion import ENDPOINTS, SCHEDULED_ENDPOINTS, WEEKLY_ENDPOINTS


def test_forecast_ledger_contract_endpoint_counts_match_collector():
    contract_path = (
        Path(__file__).resolve().parents[1]
        / "research"
        / "xrp_intelligence"
        / "forecast-ledger-contract.md"
    )
    contract = contract_path.read_text(encoding="utf-8")

    assert len(ENDPOINTS) == 56
    assert len(SCHEDULED_ENDPOINTS) == 48
    assert len(WEEKLY_ENDPOINTS) == 3
    # The contract repeats the current registry total in its status,
    # arithmetic, and not-implemented sections. Additional explanatory
    # mentions must not make this consistency test fail.
    assert contract.count("56 public endpoint records") >= 2
    assert "38 public endpoint records" not in contract
    assert "23 public endpoint records" not in contract
