import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = (
    ROOT
    / "research"
    / "xrp_intelligence"
    / "20261130T020834Z-pathfinder-ripple-credit-facility-reconciliation.json"
)


def test_pathfinder_nine_point_seven_million_facility_is_correctly_attributed():
    data = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    sources = {item["id"]: item for item in data["source_registry"]}
    observations = {item["id"]: item for item in data["observations"]}

    pathfinder = observations["OBS-PATHFINDER-RIPPLE-FACILITY-20261007-01"]
    assert pathfinder["classification"] == "VERIFIED_PRIMARY_ISSUER_DISCLOSURE"
    assert pathfinder["debtor"] == "Pathfinder Digital Assets LLC"
    assert pathfinder["creditor"] == "Ripple Labs Inc."
    assert pathfinder["amount_usd"] == 9_700_000
    assert pathfinder["facility_limit_usd"] == 10_000_000
    assert pathfinder["as_of_date"] == "2026-10-07"
    assert pathfinder["limitations"][-1].startswith(
        "The $9.7 million is a total as of October 7"
    )

    evernorth = observations["OBS-EVERNORTH-RIPPLE-FACILITY-20260930-01"]
    assert evernorth["facility_limit_usd"] == 1_000_000
    assert evernorth["drawn_as_of_2026_09_30_usd"] == 0
    assert evernorth["debtor"] == "Evernorth Holdings Inc."
    assert evernorth["evidence"] == ["evernorth_10q_2026_09_30"]

    assert sources["pathfinder_8ka_exhibit_99_1_2026_11_13"]["form"] == (
        "Exhibit 99.1 to Evernorth Holdings Inc. Form 8-K/A"
    )
    assert sources["evernorth_10q_2026_09_30"]["form"] == (
        "Form 10-Q for the quarter ended 2026-09-30"
    )
    assert sources["pathfinder_8ka_exhibit_99_1_2026_11_13"][
        "source_independence_group"
    ] == sources["evernorth_10q_2026_09_30"]["source_independence_group"]


def test_intercompany_balances_and_successive_draws_are_not_double_counted():
    data = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    observations = {item["id"]: item for item in data["observations"]}

    september = observations["OBS-PATHFINDER-FACILITY-SEP30-2026-01"]
    assert september["note_payable_usd"] == 7_000_000
    assert september["accrued_interest_usd"] == 164_828

    intercompany = observations["OBS-EVERNORTH-PATHFINDER-INTERCOMPANY-20260930-01"]
    assert intercompany["amount_usd"] == 3_562_118
    assert intercompany["components"] == {
        "facility_draw_principal_usd": 1_076_094,
        "facility_draw_interest_usd": 35_297,
        "direct_vendor_payments_usd": 2_450_727,
    }
    assert intercompany["debtor"] == "Evernorth Holdings Inc."
    assert intercompany["creditor"] == "Pathfinder Digital Assets LLC"

    double_count = next(
        item for item in data["competing_hypotheses"]
        if item["id"] == "H3-SUM-ALL-RELATED-PARTY-BALANCES"
    )
    assert double_count["status"] == "REJECTED_DOUBLE_COUNT_RISK"
    assert "Do not sum" in data["data_quality"]["no_double_counting_policy"]


def test_post_close_repayment_is_not_inferred_from_due_date():
    data = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    observation = next(
        item for item in data["observations"]
        if item["id"] == "OBS-PATHFINDER-POSTCLOSE-REPAYMENT-STATUS-20261009-01"
    )
    assert observation["repayment_status"] == "NOT_ESTABLISHED_BY_REVIEWED_FILINGS"
    assert "contractual repayment deadline is not evidence of payment" in (
        observation["limitations"][0]
    )
    assert data["predictions"]["issued"] is False
    assert data["predictions"]["directional_forecast_allowed"] is False
    assert data["data_quality"]["feature_store_eligible"] is False
    assert data["source_capture"]["raw_source_sha256"] is None
