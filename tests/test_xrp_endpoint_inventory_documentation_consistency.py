from pathlib import Path

from barrot_agent.evolution.xrp_public_ingestion import (
    ENDPOINTS,
    NONCOMMERCIAL_XRPL_NODE_SOURCE_IDS,
    DISABLED_AUTOMATED_SOURCE_IDS,
    SCHEDULED_ENDPOINTS,
    WEEKLY_ENDPOINTS,
)


def test_forecast_contract_endpoint_counts_match_collector_inventory():
    root = Path(__file__).resolve().parents[1]
    contract = (root / "research/xrp_intelligence/forecast-ledger-contract.md").read_text(encoding="utf-8")

    assert len(ENDPOINTS) == 56
    assert len(NONCOMMERCIAL_XRPL_NODE_SOURCE_IDS) == 2
    assert len(SCHEDULED_ENDPOINTS) == 48
    assert len(WEEKLY_ENDPOINTS) == 3
    assert len(SCHEDULED_ENDPOINTS) + len(WEEKLY_ENDPOINTS) == len(ENDPOINTS) - len(NONCOMMERCIAL_XRPL_NODE_SOURCE_IDS) - len(DISABLED_AUTOMATED_SOURCE_IDS)
    assert "56 public endpoint records (48 hourly scheduled, three weekly CFTC sources: Legacy Futures-Only XRP positions, TFF positions and the COT contract-status index; two free non-commercial XRPL nodes and three license-restricted XRP Insights sources excluded from the default schedule)" in contract
    assert "56 public endpoint records, 48 hourly plus 3 weekly CFTC sources and two non-commercial XRPL public-node endpoints plus three license-restricted XRP Insights sources excluded from the default schedule" in contract
    assert "38 public endpoint records" not in contract
