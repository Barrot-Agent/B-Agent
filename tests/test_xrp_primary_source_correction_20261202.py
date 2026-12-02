from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = ROOT / "research" / "xrp_intelligence" / "20261202T011011Z-primary-source-capital-and-relationship-correction.json"
PRIOR = ROOT / "research" / "xrp_intelligence" / "20261130T012846Z-sec-capital-circle-coinbase-sbi-correction.json"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_primary_source_correction_preserves_web_capture_limitations() -> None:
    data = load(ARTIFACT)
    assert data["source_capture"]["raw_http_bytes_preserved"] is False
    assert data["source_capture"]["immutable_raw_sha256"] is None
    assert data["research_admission"]["model_eligible"] is False
    assert data["research_admission"]["forecast_issued"] is False
    ids = [source["source_id"] for source in data["source_registry"]]
    assert len(ids) == len(set(ids))
    assert all(source["raw_bytes_captured"] is False for source in data["source_registry"])


def test_evernorth_gross_cash_and_in_kind_xrp_are_primary_source_supported() -> None:
    data = load(ARTIFACT)["capital_reconciliation"]
    cash = data["cash"]
    assert cash["gross_closing_cash_usd_approx"] == "272600000"
    assert cash["private_placement_cash_reported_rounded_usd"] == "224600000"
    assert cash["trust_account_release_usd_approx"] == "48000000"
    assert Decimal(cash["private_placement_cash_reconstructed_usd"]) + Decimal("48000000") == Decimal("272549995")
    assert cash["gross_closing_cash_before_transaction_expenses"] is True
    xrp = data["xrp"]
    components = (
        Decimal(xrp["advance_funding_in_kind"])
        + Decimal(xrp["arrington_series_c_via_rippleworks"])
        + Decimal(xrp["ripple_affiliated_contributor_entity"])
        + Decimal(xrp["ripple_direct_contribution_to_pathfinder"])
        + Decimal(xrp["delayed_funding_in_kind"])
    )
    assert components == Decimal(xrp["aggregate_in_kind_xrp_at_close"]) == Decimal("388910554")
    assert Decimal(xrp["private_placement_xrp_subtotal"]) == Decimal("261919096")


def test_evernorth_holdings_transfer_and_pathfinder_gross_bridge_are_not_double_counted() -> None:
    xrp = load(ARTIFACT)["capital_reconciliation"]["xrp"]
    assert Decimal(xrp["evernorth_holdings_at_2026_09_30"]) == (
        Decimal(xrp["private_placement_xrp_subtotal"]) + Decimal("84365876")
    )
    assert Decimal(xrp["evernorth_transfer_to_pathfinder_at_close"]) == (
        Decimal(xrp["evernorth_holdings_at_2026_09_30"]) + Decimal("200000")
    )
    assert Decimal(xrp["gross_pathfinder_treasury_subtotal"]) == (
        Decimal(xrp["evernorth_transfer_to_pathfinder_at_close"])
        + Decimal(xrp["ripple_direct_contribution_to_pathfinder"])
    )
    assert xrp["pubco_attributable_xrp"] == "NOT_COMPUTED"
    assert Decimal(xrp["in_kind_minus_transfer_xrp"]) == Decimal("42425582")


def test_pathfinder_company_facility_is_distinct_from_evernorth_facility_and_payable() -> None:
    finance = load(ARTIFACT)["capital_reconciliation"]["financing"]
    company = finance["pathfinder_company_facility"]
    evernorth = finance["evernorth_facility"]
    assert company["facility_limit_usd"] == "10000000"
    assert company["drawn_usd_as_of_2026_10_07"] == "9700000"
    assert company["postclose_repayment_status"] == "NOT_DISCLOSED"
    assert company["borrower"] == "Pathfinder Digital Assets LLC"
    assert evernorth["facility_limit_usd"] == "1000000"
    assert evernorth["drawn_usd_as_of_2026_09_30"] == "0"
    assert finance["related_party_payable_as_of_2026_09_30_usd"] == "3968993"
    assert finance["related_party_payable_components_usd"] == {
        "parent": "406875",
        "pathfinder": "3562118",
    }


def test_ripple_coinbase_and_ripple_circle_partnerships_are_direct_but_not_xrp_demand_proofs() -> None:
    data = load(ARTIFACT)
    relationships = {item["relationship"]: item for item in data["relationship_corrections"]}
    coinbase = relationships["Ripple ↔ Coinbase"]
    circle = relationships["Ripple ↔ Circle"]
    assert coinbase["status"] == "DIRECT_PUBLIC_PARTNERSHIP"
    assert coinbase["effective_announcement_date"] == "2026-10-28"
    assert "future phase" in coinbase["launch_limitations"][0]
    assert "Not direct proof of native XRP spot demand" in coinbase["xrp_demand_interpretation"]
    assert circle["status"] == "DIRECT_PUBLIC_PARTNERSHIP"
    assert circle["effective_announcement_date"] == "2025-06-12"
    assert "not equivalent to XRP token demand" in circle["limitations"][1]


def test_circle_coinbase_and_circle_sbi_relationships_keep_financial_scopes_separate() -> None:
    relationships = {
        item["relationship"]: item
        for item in load(ARTIFACT)["relationship_corrections"]
    }
    circle_coinbase = relationships["Circle ↔ Coinbase"]
    assert circle_coinbase["reported_costs_usd"] == {
        "q3_2026": "331300000",
        "nine_months_2026": "986600000",
    }
    assert "not Coinbase revenue" in circle_coinbase["interpretation"]
    circle_sbi = relationships["Circle ↔ SBI Holdings"]
    assert circle_sbi["status"] == "50_PERCENT_JOINT_VENTURE"
    assert "no significant operating results" in circle_sbi["capital_and_status"]


def test_prior_nov30_false_negatives_are_corrected_without_overwriting_history() -> None:
    data = load(ARTIFACT)
    prior = load(PRIOR)
    assert prior["source_capture"]["raw_http_bytes_preserved"] is False
    corrections = {item["prior_claim"]: item for item in data["correction_log"]}
    assert corrections[
        "The Q3 filing does not support $272.6m gross closing cash or 388,910,554 XRP in kind."
    ]["disposition"] == "SUPERSEDED_FALSE_NEGATIVE"
    assert corrections[
        "No direct Ripple-Coinbase commercial agreement established."
    ]["disposition"] == "SUPERSEDED_FALSE_NEGATIVE"
    assert corrections[
        "No direct Circle-Ripple bilateral agreement established."
    ]["disposition"] == "SUPERSEDED_FALSE_NEGATIVE"
    assert corrections[
        "The $9.7m Company Facility draw is not supported by the Q3 10-Q."
    ]["disposition"] == "SCOPED_CLAIM_VALID_BUT_LEDGER_INCOMPLETE"


def test_sbic_identity_and_exact_phrase_status_remain_separate_from_sbi_holdings() -> None:
    status = load(ARTIFACT)["research_status"]
    assert status["sbic_identity"] == "RESOLVED_AT_REGIONAL_ENTITY_LEVEL"
    assert len(status["sbic_entities"]) == 3
    assert "not SBI Holdings subsidiaries" in status["sbic_holdings_distinction"]
    assert "no OpenAI partnership" in status["sbic_chatgpt_phrase"]
    assert "remain unresolved" in status["ask_coin"]


def test_research_correction_is_not_admitted_as_market_feature_or_forecast() -> None:
    data = load(ARTIFACT)
    assert data["research_admission"]["feature_store_admission"] == "NOT_ADMITTED"
    assert data["research_admission"]["directional_features_created"] is False
    assert data["research_admission"]["forecast_status"] == "NOT_ISSUED"


ASK_SBI_IDENTITY_UPDATE = (
    ROOT / "research" / "xrp_intelligence"
    / "20261202T020138Z-primary-source-ask-sbic-creator-identity-update.json"
)
YOUTUBE_LOCATOR_CORRECTION = (
    ROOT / "research" / "xrp_intelligence"
    / "20261202T020800Z-youtube-channel-locator-correction.json"
)


def test_ask_sbic_and_relationship_update_remains_research_only() -> None:
    data = load(ASK_SBI_IDENTITY_UPDATE)
    admission = data["admission"]
    assert admission["raw_http_bytes_preserved"] is False
    assert admission["immutable_raw_sha256"] is None
    assert admission["feature_store_admission"] == "NOT_ADMITTED"
    assert admission["model_eligible"] is False
    assert admission["forecast_issued"] is False

    sources = [item["source_id"] for item in data["source_registry"]]
    assert len(sources) == len(set(sources))

    findings = {item["id"]: item for item in data["findings"]}
    ask = findings["permission_ask_coin_candidate"]
    assert ask["status"] == "CANDIDATE_IDENTIFIED_XRP_LINK_UNRESOLVED"
    assert "0xBB146326778227A8498b105a18f84E0987A684b4" in ask["facts"][1]
    assert "No primary evidence" in ask["facts"][3]

    sbic = findings["sbic_entity_resolution"]
    assert sbic["status"] == "RESOLVED_REGIONAL_ENTITIES_DISTINCT_FROM_SBI_HOLDINGS"
    assert [item["established"] for item in sbic["entities"]] == [
        "1963-11-15", "1963-11-18", "1963-11-20"
    ]
    assert "not SBI Holdings" in sbic["separate_entity"]
    assert "does not evidence an OpenAI partnership" in sbic["chatgpt_phrase"]

    circle_sbi = findings["circle_sbi_japan_not_sbic"]
    assert circle_sbi["status"] == "SEC_CONFIRMED_JOINT_VENTURE"
    assert "no significant operating results to date" in " ".join(circle_sbi["facts"])

    sbi = findings["sbi_ripple_and_xrp_capital"]
    assert sbi["status"] == "PRIMARY_CORPORATE_DISCLOSURE_WITH_SCOPE_LIMITS"
    assert any("Current Ripple equity percentage" in item for item in sbi["unresolved"])

    creator = findings["kamilah_camilla_stevenson_identity_gate"]
    assert creator["status"] == "PARTIAL_SUPPORT_STRICT_IDENTITY_GATE_NOT_MET"
    assert "no direct first-party cross-link" in creator["conclusion"]
    assert "no video inventory" in creator["handling"]

    assert findings["actual_capital_phrase"]["status"] == "UNRESOLVED_CONTEXT_REQUIRED"
    assert findings["sbic_chatgpt_phrase"]["status"] == "NO_PARTNERSHIP_EVIDENCE"


def test_youtube_locator_correction_keeps_creator_identity_gate_closed() -> None:
    data = load(YOUTUBE_LOCATOR_CORRECTION)
    correction = data["correction"]
    assert correction["use_url"] == "https://www.youtube.com/@drkamilahstevenson"
    assert correction["prior_locator_status"] == "UNVERIFIED"
    assert correction["identity_status"] == "PARTIAL_SUPPORT_STRICT_IDENTITY_GATE_NOT_MET"
    assert "Do not attribute or inventory channel videos" in correction["handling"]
    assert data["admission"]["raw_bytes_preserved"] is False
    assert data["admission"]["model_eligible"] is False

YOUTUBE_IDENTITY_INVENTORY = (
    ROOT / "research" / "xrp_intelligence"
    / "20261202T133300Z-youtube-channel-identity-and-public-video-inventory.json"
)


def test_youtube_channel_brand_link_and_public_video_inventory_are_verified_but_bounded() -> None:
    data = load(YOUTUBE_IDENTITY_INVENTORY)
    identity = data["identity_resolution"]
    assert identity["status"] == "VERIFIED_CHANNEL_TO_BRAND_ASSOCIATION"
    assert identity["channel_id"] == "UCqUPJMQdkCN6lsLVDnichPA"
    assert identity["channel_handle"] == "@drkamilahstevenson"
    assert identity["channel_supplied_brand_link"].startswith("https://go.prescribewealth.com/")
    assert identity["civil_identity_status"] == "NOT_VERIFIED"
    assert identity["professional_credentials_status"] == "NOT_INDEPENDENTLY_VERIFIED"

    inventory = data["public_video_inventory"]
    records = inventory["records"]
    assert inventory["category_listing_count"] == 68
    assert inventory["unique_title_count"] == 67
    assert len(records) == 67
    assert inventory["members_only_excluded"] is True
    assert inventory["exhaustive"] is False
    direct = [item for item in records if item["direct_video_url"]]
    assert len(direct) == 1
    assert direct[0]["video_id"] == "qtT2hLeFkM0"
    assert all("members_only" not in item["categories"] for item in records)

    bank_claim = data["claim_reviews"][0]
    assert bank_claim["status"] == "RLUSD_CUSTODY_LIVE_RLUSD_COLLATERAL_PLANNED_NO_XRP_COLLATERAL_EVIDENCE"
    assert "not proof of XRP collateral adoption" in bank_claim["interpretation"]

    flare_claim = data["claim_reviews"][1]
    assert "not permanently removed or burned" in " ".join(flare_claim["findings"])

    admission = data["admission"]
    assert admission["raw_bytes_preserved"] is False
    assert admission["feature_store_admission"] == "NOT_ADMITTED"
    assert admission["model_eligible"] is False
    assert admission["forecast_issued"] is False

