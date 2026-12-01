"""Scheduled public XRP market-data capture with content-addressed receipts.

This collector is ingestion-only. It does not issue forecasts, trade signals,
or recommendations. Historical backfills are marked known only at capture
time, so they cannot leak into earlier point-in-time cutoffs.
"""
from __future__ import annotations

import argparse
import csv
from decimal import Decimal
import hashlib
import io
from email.utils import parsedate_to_datetime
import json
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from html.parser import HTMLParser
import unicodedata

from .feature_store import FeatureStoreError, HistoricalFeatureStore
from .point_in_time_features import FeatureSnapshotError, build_feature_snapshot
from .walk_forward import WalkForwardEvaluationError, evaluate_chronological_walk_forward
from .feature_drift import DRIFT_REPORT_RETENTION_DAYS, MONITOR_VERSION as DRIFT_MONITOR_VERSION, monitor_feature_drift
from .cftc_tff import parse_cftc_contract_status, parse_cftc_tff_report
from .cftc_legacy import parse_cftc_legacy_futures_only_report
from .event_timeline import EventTimelineError, build_event_timeline
from .sec_edgar import SEC_ISSUERS, capture_sec_edgar, fetch_sec_document, fetch_sec_json

MAX_RESPONSE_BYTES = 10 * 1024 * 1024
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
ALLOWED_HOSTS = {"api.binance.com", "api.bybit.com", "us.okx.com", "fapi.binance.com", "api.kraken.com", "api.exchange.coinbase.com", "public.bitbank.cc", "www.bitstamp.net", "xrp-insights.com", "www.rexshares.com", "www.bitwiseetfs.com", "etfs.grayscale.com", "www.franklintempleton.com", "canaryetfs.com", "www.21shares.com", "xrplcluster.com", "honeycluster.io", "ripple.com", "xrpldashboard.com", "www.circle.com", "circle.com", "www.cftc.gov", "api.morpho.org", "www.coinbase.com", "www.sbivc.co.jp", "www.remit.co.jp", "www.deribit.com", "apps.occ.gov", "pnc.mediaroom.com", "www.dbs.com", "www.sbigroup.co.jp"}
ADAPTER_VERSION = "xrp-public-market-v3.36"
PARSER_VERSION = "xrp-public-market-v3.32"
MAX_LIVE_AGE_SECONDS = 300
MAX_ORDERBOOK_AGE_SECONDS = 60
OKX_QUOTE_BASIS_MAX_SKEW_SECONDS = 60
HTTP_PROVENANCE_HEADER_NAMES = frozenset({
    "age", "cache-control", "content-type", "content-encoding",
    "etag", "expires", "last-modified", "cf-cache-status", "x-cache",
})
LIVE_HTTP_CACHE_AGE_LIMITS = {
    "binance_spot_ticker": MAX_LIVE_AGE_SECONDS,
    "coinbase_spot_ticker": MAX_LIVE_AGE_SECONDS,
    "kraken_spot_ticker": MAX_LIVE_AGE_SECONDS,
    "bitstamp_spot_ticker": MAX_LIVE_AGE_SECONDS,
    "bitbank_spot_ticker": MAX_LIVE_AGE_SECONDS,
    "okx_spot_ticker": MAX_LIVE_AGE_SECONDS,
    "okx_usdt_usd_ticker": MAX_LIVE_AGE_SECONDS,
    "bybit_spot_ticker": MAX_LIVE_AGE_SECONDS,
    "binance_perp_premium": MAX_LIVE_AGE_SECONDS,
    "binance_perp_open_interest": MAX_LIVE_AGE_SECONDS,
    "bybit_linear_ticker": MAX_LIVE_AGE_SECONDS,
    "bybit_linear_open_interest": MAX_LIVE_AGE_SECONDS,
    "deribit_xrp_usdc_perpetual_ticker": MAX_LIVE_AGE_SECONDS,
    "coinbase_spot_book": MAX_ORDERBOOK_AGE_SECONDS,
    "binance_spot_depth": MAX_ORDERBOOK_AGE_SECONDS,
    "kraken_spot_depth": MAX_ORDERBOOK_AGE_SECONDS,
    "bitstamp_spot_depth": MAX_ORDERBOOK_AGE_SECONDS,
    "bitbank_spot_depth": MAX_ORDERBOOK_AGE_SECONDS,
    "okx_spot_depth": MAX_ORDERBOOK_AGE_SECONDS,
    "bybit_spot_depth": MAX_ORDERBOOK_AGE_SECONDS,
    "deribit_xrp_usdc_perpetual_order_book": MAX_ORDERBOOK_AGE_SECONDS,
    "morpho_cbxrp_market_parameters": 3_600,
    "morpho_cbxrp_market_state": 300,
    "morpho_cbxrp_market_liquidity": 300,
    "morpho_cbxrp_market_state_history": 3_600,
    "morpho_cbxrp_oracle_state": 300,
    "morpho_cbxrp_token_metadata": 3_600,
    "morpho_usdc_token_metadata": 3_600,
    "morpho_base_chain_indexer_tip": 300,
    "coinbase_cbxrp_proof_of_reserves": 3_600,
}
COINBASE_CANDLE_GRANULARITY_SECONDS = 3600
COINBASE_CANDLES_PER_REQUEST = 300
MAX_COINBASE_BACKFILL_DAYS = 365
MAX_COINBASE_BACKFILL_PAGES = 30
COINBASE_BACKFILL_PAGE_DELAY_SECONDS = 0.5

MORPHO_CBXRP_CHAIN_ID = 8453
MORPHO_CBXRP_MARKET_ID = "0xd4a903dc6d949519060c7707f9604fdc9772c046e05c2e3a8fce0bd7196e4109"
MORPHO_CBXRP_MARKET_SELECTOR = f"{MORPHO_CBXRP_CHAIN_ID}:{MORPHO_CBXRP_MARKET_ID}"
MORPHO_CBXRP_LOAN_TOKEN_ADDRESS = "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"
MORPHO_CBXRP_COLLATERAL_TOKEN_ADDRESS = "0xcb585250f852c6c6bf90434ab21a00f02833a4af"
MORPHO_CBXRP_ORACLE_ADDRESS = "0x031b2efc8d70042ac8d9f5c793c4149ec4b60fde"
MORPHO_TOKEN_METADATA_EXPECTED = {
    "morpho_cbxrp_token_metadata": (
        MORPHO_CBXRP_CHAIN_ID,
        MORPHO_CBXRP_COLLATERAL_TOKEN_ADDRESS,
        "cbxrp",
    ),
    "morpho_usdc_token_metadata": (
        MORPHO_CBXRP_CHAIN_ID,
        MORPHO_CBXRP_LOAN_TOKEN_ADDRESS,
        "usdc",
    ),
}
MORPHO_CBXRP_NORMALIZER_VERSION = "morpho-cbxrp-research-normalizer-v1"
MORPHO_CBXRP_SOURCE_IDS = frozenset({
    "morpho_cbxrp_market_parameters",
    "morpho_cbxrp_market_state",
    "morpho_cbxrp_market_liquidity",
    "morpho_cbxrp_market_state_history",
    "morpho_cbxrp_oracle_state",
    "morpho_cbxrp_token_metadata",
    "morpho_usdc_token_metadata",
    "morpho_base_chain_indexer_tip",
})

WALK_FORWARD_HORIZON_SECONDS = {
    "1h": 3_600,
    "4h": 14_400,
    "24h": 86_400,
    "7d": 604_800,
    "30d": 2_592_000,
}
DEFAULT_WALK_FORWARD_HORIZONS = ("1h",)
FULL_WALK_FORWARD_HORIZONS = tuple(WALK_FORWARD_HORIZON_SECONDS)
WALK_FORWARD_REPORT_VERSION = "xrp-walk-forward-matrix-v1"
WALK_FORWARD_FEATURE_CADENCE_SECONDS = 3600

ENDPOINTS = (
    ("binance_spot_ticker", "https://api.binance.com/api/v3/ticker/24hr?symbol=XRPUSDT"),
    ("binance_spot_klines", "https://api.binance.com/api/v3/klines?symbol=XRPUSDT&interval=1h&limit=1000"),
    ("binance_perp_premium", "https://fapi.binance.com/fapi/v1/premiumIndex?symbol=XRPUSDT"),
    ("binance_perp_open_interest", "https://fapi.binance.com/fapi/v1/openInterest?symbol=XRPUSDT"),
    ("binance_perp_funding_history", "https://fapi.binance.com/fapi/v1/fundingRate?symbol=XRPUSDT&limit=1000"),
    ("binance_perp_open_interest_history", "https://fapi.binance.com/futures/data/openInterestHist?symbol=XRPUSDT&period=1h&limit=500"),
    ("binance_perp_global_long_short_ratio", "https://fapi.binance.com/futures/data/globalLongShortAccountRatio?symbol=XRPUSDT&period=1h&limit=500"),
    ("coinbase_spot_ticker", "https://api.exchange.coinbase.com/products/XRP-USD/ticker"),
    ("kraken_spot_ticker", "https://api.kraken.com/0/public/Ticker?pair=XRPUSD"),
    ("bitstamp_spot_ticker", "https://www.bitstamp.net/api/v2/ticker/xrpusd/"),
    ("bitstamp_spot_depth", "https://www.bitstamp.net/api/v2/order_book/xrpusd/?group=1"),
    ("bitbank_spot_circuit_break", "https://public.bitbank.cc/xrp_jpy/circuit_break_info"),
    ("bitbank_spot_transactions", "https://public.bitbank.cc/xrp_jpy/transactions"),
    ("bitbank_spot_ticker", "https://public.bitbank.cc/xrp_jpy/ticker"),
    ("bitbank_spot_depth", "https://public.bitbank.cc/xrp_jpy/depth"),
    ("okx_spot_ticker", "https://us.okx.com/api/v5/market/ticker?instId=XRP-USDT"),
    ("okx_usdt_usd_ticker", "https://us.okx.com/api/v5/market/ticker?instId=USDT-USD"),
    ("okx_spot_depth", "https://us.okx.com/api/v5/market/books?instId=XRP-USDT&sz=100"),
    ("bybit_spot_ticker", "https://api.bybit.com/v5/market/tickers?category=spot&symbol=XRPUSDT"),
    ("bybit_spot_depth", "https://api.bybit.com/v5/market/orderbook?category=spot&symbol=XRPUSDT&limit=100"),
    ("bybit_linear_ticker", "https://api.bybit.com/v5/market/tickers?category=linear&symbol=XRPUSDT"),
    ("bybit_linear_open_interest", "https://api.bybit.com/v5/market/open-interest?category=linear&symbol=XRPUSDT&intervalTime=1h&limit=200"),
    ("bybit_linear_funding_history", "https://api.bybit.com/v5/market/funding/history?category=linear&symbol=XRPUSDT&limit=200"),
    ("deribit_xrp_usdc_perpetual_ticker", "https://www.deribit.com/api/v2/public/ticker?instrument_name=XRP_USDC-PERPETUAL"),
    ("deribit_xrp_usdc_perpetual_order_book", "https://www.deribit.com/api/v2/public/get_order_book?instrument_name=XRP_USDC-PERPETUAL&depth=50"),
    ("coinbase_spot_candles", "https://api.exchange.coinbase.com/products/XRP-USD/candles?granularity=3600"),
    ("coinbase_spot_book", "https://api.exchange.coinbase.com/products/XRP-USD/book?level=2"),
    ("kraken_spot_depth", "https://api.kraken.com/0/public/Depth?pair=XRPUSD&count=100"),
    ("binance_spot_depth", "https://api.binance.com/api/v3/depth?symbol=XRPUSDT&limit=100"),
    ("xrp_etf_flows_aggregator", "https://xrp-insights.com/data/xrp-etf-flows.json"),
    ("xrp_exchange_balances_json", "https://xrp-insights.com/exchange-balances/data.json"),
    ("xrp_etf_flows_csv", "https://xrp-insights.com/data/xrp-etf-flows.csv"),
    ("xrp_etf_xrpr_issuer_page", "https://www.rexshares.com/xrpr/"),
    ("xrp_etf_bitwise_issuer_page", "https://www.bitwiseetfs.com/single-asset/xrp"),
    ("xrp_etf_grayscale_gxrp_issuer_page", "https://etfs.grayscale.com/gxrp"),
    ("xrp_etf_franklin_xrpz_issuer_page", "https://www.franklintempleton.com/investments/options/exchange-traded-funds/products/47318/SINGLCLASS/franklin-xrp-etf/XRPZ"),
    ("xrp_etf_canary_xrpc_issuer_page", "https://canaryetfs.com/xrpc/"),
    ("xrp_etf_21shares_toxr_issuer_page", "https://www.21shares.com/en-us/products-us/toxr"),
    ("ripple_rlusd_transparency_dashboard", "https://ripple.com/products/stablecoin/transparency/"),
    ("xrpldashboard_rlusd_cross_chain_supply", "https://xrpldashboard.com/rlusd"),
    ("circle_usdc_transparency_dashboard", "https://www.circle.com/transparency"),
    ("sbi_vc_trade_lending_page", "https://www.sbivc.co.jp/services/lending"),
    ("morpho_cbxrp_market_parameters", "https://api.morpho.org/v0/blue/markets/8453:0xd4a903dc6d949519060c7707f9604fdc9772c046e05c2e3a8fce0bd7196e4109"),
    ("morpho_cbxrp_market_state", "https://api.morpho.org/v0/blue/markets/8453:0xd4a903dc6d949519060c7707f9604fdc9772c046e05c2e3a8fce0bd7196e4109/state"),
    ("morpho_cbxrp_market_liquidity", "https://api.morpho.org/v0/blue/markets/8453:0xd4a903dc6d949519060c7707f9604fdc9772c046e05c2e3a8fce0bd7196e4109/liquidity"),
    ("morpho_cbxrp_market_state_history", "https://api.morpho.org/v0/blue/markets/8453:0xd4a903dc6d949519060c7707f9604fdc9772c046e05c2e3a8fce0bd7196e4109/state/history?lookback=thirty_days"),
    ("morpho_cbxrp_oracle_state", "https://api.morpho.org/v0/oracles/8453:0x031b2efc8d70042ac8d9f5c793c4149ec4b60fde/state"),
    ("morpho_cbxrp_token_metadata", f"https://api.morpho.org/v0/tokens/{MORPHO_CBXRP_CHAIN_ID}:{MORPHO_CBXRP_COLLATERAL_TOKEN_ADDRESS}"),
    ("morpho_usdc_token_metadata", f"https://api.morpho.org/v0/tokens/{MORPHO_CBXRP_CHAIN_ID}:{MORPHO_CBXRP_LOAN_TOKEN_ADDRESS}"),
    ("morpho_base_chain_indexer_tip", "https://api.morpho.org/v0/chains"),
    ("coinbase_cbxrp_proof_of_reserves", "https://www.coinbase.com/en-gb/cbxrp/proof-of-reserves"),
    ("cftc_contract_status_index", "https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm"),
    ("cftc_tff_financial_futures", "https://www.cftc.gov/dea/futures/financial_lf.htm"),
    ("cftc_legacy_futures_only", "https://www.cftc.gov/dea/futures/deacmelf.htm"),
    ("xrpl_inftf_server_info", "https://xrplcluster.com/"),
    ("xrpl_honeycluster_server_info", "https://honeycluster.io/"),
)


DIGEST_ONLY_RAW_SOURCE_REASONS = {
    "xrp_etf_flows_aggregator": (
        "Publisher terms permit use and citation with attribution but require written permission "
        "for commercial redistribution; this JSON contains the same row-level dataset as the CSV, "
        "so retain its SHA-256 receipt only in public artifacts. Its metadata remains available "
        "in memory to validate the separately hash-only CSV."
    ),
    "xrp_etf_flows_csv": (
        "Publisher terms allow use and citation with attribution but require written permission "
        "for commercial redistribution; full CSV bytes are not retained in public artifacts."
    ),
    "xrp_exchange_balances_json": (
        "Publisher permits citation with attribution but does not expressly grant redistribution "
        "of the raw exchange-balance JSON; retain its SHA-256 receipt only."
    ),
    "xrp_etf_franklin_xrpz_issuer_page": (
        "Public issuer page is cited for research; raw HTML redistribution terms have not been reviewed, "
        "so retain the SHA-256 receipt only until permission is established."
    ),
    "xrp_etf_canary_xrpc_issuer_page": (
        "Public issuer page is cited for research; raw HTML redistribution terms have not been reviewed, "
        "so retain the SHA-256 receipt only until permission is established."
    ),
    "xrp_etf_21shares_toxr_issuer_page": (
        "Public issuer page is cited for research; raw HTML redistribution terms have not been reviewed, "
        "so retain the SHA-256 receipt only until permission is established."
    ),
    "morpho_cbxrp_market_parameters": (
        "Public Morpho API response is used for research; raw-response redistribution terms have not been reviewed, "
        "so retain the SHA-256 receipt only until permission is established."
    ),
    "morpho_cbxrp_market_state": (
        "Public Morpho API response is used for research; raw-response redistribution terms have not been reviewed, "
        "so retain the SHA-256 receipt only until permission is established."
    ),
    "morpho_cbxrp_market_liquidity": (
        "Public Morpho API response is used for research; raw-response redistribution terms have not been reviewed, "
        "so retain the SHA-256 receipt only until permission is established."
    ),
    "morpho_cbxrp_market_state_history": (
        "Public Morpho API response is used for research; raw-response redistribution terms have not been reviewed, "
        "so retain the SHA-256 receipt only until permission is established."
    ),
    "morpho_cbxrp_oracle_state": (
        "Public Morpho API response is used for research; raw-response redistribution terms have not been reviewed, "
        "so retain the SHA-256 receipt only until permission is established."
    ),
    "morpho_cbxrp_token_metadata": (
        "Public Morpho token metadata is used for research; raw-response redistribution terms have not been reviewed, "
        "so retain the SHA-256 receipt only and publish only the minimal identity/decimals observation."
    ),
    "morpho_usdc_token_metadata": (
        "Public Morpho token metadata is used for research; raw-response redistribution terms have not been reviewed, "
        "so retain the SHA-256 receipt only and publish only the minimal identity/decimals observation."
    ),
    "morpho_base_chain_indexer_tip": (
        "Public Morpho chain-indexer metadata is used for research; raw-response redistribution terms have not been reviewed, "
        "so retain the SHA-256 receipt only and publish only the Base indexer-tip observation."
    ),
    "coinbase_cbxrp_proof_of_reserves": (
        "Public issuer page is cited for research; raw HTML redistribution terms have not been reviewed, "
        "so retain the SHA-256 receipt only until permission is established."
    ),
    "coinbase_rlusd_listing_20261028": (
        "Public dated publisher announcement is captured for point-in-time event provenance; "
        "HTML redistribution terms have not been reviewed, so retain only the SHA-256 receipt."
    ),
    "circle_usdc_xrpl_native_launch_20250612": (
        "Public dated publisher announcement is captured for point-in-time event provenance; "
        "HTML redistribution terms have not been reviewed, so retain only the SHA-256 receipt."
    ),
    "sbi_remit_xrp_odl_corridor_expansion_20230906": (
        "SBI Remit's public dated XRP remittance announcement is captured for point-in-time event provenance; "
        "HTML redistribution terms have not been reviewed, so retain only the SHA-256 receipt."
    ),
    "ripple_xrp_holdings_20260930": (
        "Ripple's official XRP page is captured for point-in-time supply provenance; raw HTML redistribution "
        "terms have not been reviewed, so retain only the SHA-256 receipt."
    ),
    "sbi_vc_trade_lending_page": (
        "SBI VC Trade's public lending terms are captured for source-change detection; raw HTML redistribution "
        "rights have not been reviewed, so retain only the SHA-256 receipt and do not publish the page bytes."
    ),
    "ripple_coinbase_rlusd_partnership_20261028": (
        "Public Ripple press release is captured for research; raw HTML redistribution terms have not been reviewed, "
        "so retain the SHA-256 receipt only."
    ),
    "occ_ripple_national_trust_bank_cas_20261026": (
        "Public OCC regulatory filing detail is captured for point-in-time event provenance; retain only its SHA-256 receipt."
    ),
    "occ_coinbase_national_trust_bank_20261106": (
        "Public OCC regulatory filing detail is captured for point-in-time event provenance; retain only its SHA-256 receipt."
    ),
    "pnc_coinbase_usdc_pilot_20261109": (
        "Public PNC corporate announcement is captured for point-in-time event provenance; raw HTML redistribution terms have not been reviewed, so retain only its SHA-256 receipt."
    ),
    "dbs_circle_usdc_access_20261118": (
        "Public DBS/Circle joint announcement is captured for point-in-time event provenance; raw HTML redistribution terms have not been reviewed, so retain only its SHA-256 receipt."
    ),
    "sbi_holdings_circle_investment_release_20250609": (
        "Public SBI Holdings corporate disclosure is captured for point-in-time relationship provenance; raw HTML redistribution terms have not been reviewed, so retain only its SHA-256 receipt."
    ),
    "sbi_circle_holdings_jv_establishment_20250822": (
        "Public SBI Holdings corporate disclosure is captured for point-in-time relationship provenance; raw HTML redistribution terms have not been reviewed, so retain only its SHA-256 receipt."
    ),
    "sbi_startale_open_standard_jpysc_ousd_20261016": (
        "Public SBI Holdings corporate announcement is captured for point-in-time stablecoin interoperability provenance; raw HTML redistribution terms have not been reviewed, so retain only its SHA-256 receipt."
    ),
    "sbi_vc_trade_ripple_rlusd_japan_launch_2026_06_24": (
        "Public SBI VC Trade/Ripple corporate announcement is captured for point-in-time RLUSD distribution provenance; raw HTML redistribution terms have not been reviewed, so retain only its SHA-256 receipt."
    ),
}

BITBANK_SOURCE_IDS = frozenset({
    "bitbank_spot_circuit_break",
    "bitbank_spot_transactions",
    "bitbank_spot_ticker",
    "bitbank_spot_depth",
})
BITBANK_CIRCUIT_MODES = frozenset({"NONE", "CIRCUIT_BREAK", "FULL_RANGE_CIRCUIT_BREAK", "RESUMPTION", "LISTING"})
BITSTAMP_SOURCE_IDS = frozenset({"bitstamp_spot_ticker", "bitstamp_spot_depth"})

XRPL_NODE_SOURCES = {
    "xrpl_inftf_server_info": {
        "url": "https://xrplcluster.com/",
        "host": "xrplcluster.com",
        "operator": "InFTF",
    },
    "xrpl_honeycluster_server_info": {
        "url": "https://honeycluster.io/",
        "host": "honeycluster.io",
        "operator": "Honeycluster",
    },
}

# The official XRPL public-server directory classifies these free endpoints as
# non-commercial. Keep them available for explicitly requested one-off research,
# but never include them in the default/scheduled collection set.
NONCOMMERCIAL_XRPL_NODE_SOURCE_IDS = frozenset(XRPL_NODE_SOURCES)
WEEKLY_ENDPOINTS = (
    ("cftc_contract_status_index", "https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm"),
    ("cftc_legacy_futures_only", "https://www.cftc.gov/dea/futures/deacmelf.htm"),
    ("cftc_tff_financial_futures", "https://www.cftc.gov/dea/futures/financial_lf.htm"),
)
WEEKLY_SOURCE_IDS = frozenset(source_id for source_id, _url in WEEKLY_ENDPOINTS)
# CFTC currently lists these delayed 2026 release dates. Its announced semiweekly plan has no confirmed effective date yet.
CFTC_DELAYED_RELEASE_DATES_2026 = frozenset({"2026-11-16", "2026-11-30", "2026-12-28"})
CFTC_SEMIWEEKLY_EFFECTIVE_DATE: str | None = None
DISABLED_AUTOMATED_SOURCE_POLICIES = {
    "xrp_etf_flows_aggregator": {
        "reason": "XRP Insights terms restrict use to personal research/education and require written permission for commercial redistribution; scheduled automated collection is disabled pending permission.",
        "terms_url": "https://xrp-insights.com/terms",
    },
    "xrp_etf_flows_csv": {
        "reason": "XRP Insights terms restrict use to personal research/education and require written permission for commercial redistribution; scheduled automated collection is disabled pending permission.",
        "terms_url": "https://xrp-insights.com/terms",
    },
    "xrp_exchange_balances_json": {
        "reason": "XRP Insights terms restrict use to personal research/education and require written permission for commercial redistribution; scheduled automated collection is disabled pending permission.",
        "terms_url": "https://xrp-insights.com/terms",
    },
}
DISABLED_AUTOMATED_SOURCE_IDS = frozenset(DISABLED_AUTOMATED_SOURCE_POLICIES)

SCHEDULED_ENDPOINTS = tuple(
    (source_id, url)
    for source_id, url in ENDPOINTS
    if source_id not in NONCOMMERCIAL_XRPL_NODE_SOURCE_IDS
    and source_id not in WEEKLY_SOURCE_IDS
    and source_id not in DISABLED_AUTOMATED_SOURCE_IDS
)

# Capture a bounded set of exact, curated first-party disclosures once daily.
# HTML is marker-checked in memory and retained as a digest-only receipt because
# publisher-page redistribution terms have not been reviewed.
EVENT_SOURCE_CAPTURE_SPECS = (
    {
        "event_id": "coinbase-rlusd-coinbase-distribution-20261028",
        "source_id": "coinbase_rlusd_listing_20261028",
        "source_uri": "https://www.coinbase.com/blog/rlusd-is-now-available-on-coinbase",
        "required_markers": ("RLUSD is now available on Coinbase", "Oct 28, 2026", "XRP Ledger"),
    },
    {
        "event_id": "ripple-coinbase-rlusd-partnership-2026-10-28",
        "source_id": "ripple_coinbase_rlusd_partnership_20261028",
        "source_uri": "https://ripple.com/ripple-press/ripple-and-coinbase-partner-to-expand-access-to-rlusd/",
        "required_markers": (
            "Ripple and Coinbase Partner to Expand Access to Ripple USD",
            "Oct 28, 2026",
            "Availability for Coinbase Global Exchange customers, including leveraging RLUSD as collateral, will follow.",
            "On Base, Ripple will provide liquidity to support the growth of RLUSD.",
        ),
    },
    {
        "event_id": "circle-usdc-xrpl-native-2025-06-12",
        "source_id": "circle_usdc_xrpl_native_launch_20250612",
        "source_uri": "https://www.circle.com/blog/now-available-usdc-on-the-xrpl",
        "required_markers": ("Now Available: USDC on the XRPL", "June 12, 2025", "XRP Ledger"),
    },
    {
        "event_id": "sbi-remit-xrp-odl-corridors-2023-09-06",
        "source_id": "sbi_remit_xrp_odl_corridor_expansion_20230906",
        "source_uri": "https://www.remit.co.jp/en/kaigaisoukin/information/release20230906/",
        "required_markers": (
            "XRP-based International Money Transfer Service",
            "2023/09/06",
            "SBI Remit Co., Ltd.",
        ),
    },
    {
        "event_id": "ripple-xrp-holdings-2026-09-30",
        "source_id": "ripple_xrp_holdings_20260930",
        "source_uri": "https://ripple.com/xrp/",
        "required_markers": (
            "TOTAL XRP HELD BY RIPPLE: 36,809,481,946",
            "TOTAL XRP DISTRIBUTED: 63,176,123,712",
            "TOTAL XRP PLACED IN ESCROW: 31,700,000,000",
            "As of 09/30/26",
        ),
    },
    {
        "event_id": "ripple-national-trust-bank-occ-effective-2026-10-26",
        "source_id": "occ_ripple_national_trust_bank_cas_20261026",
        "source_uri": "https://apps.occ.gov/CAS/home/details?FilingID=RjzoD2gxmYOv&FilingSubtypeID=1093&FilingTypeID=2",
        "required_markers": ("2025-Charter-342347", "Ripple National Trust Bank", "Approved", "Consummated/Effective", "10/26/2026"),
    },
    {
        "event_id": "coinbase-national-trust-bank-occ-effective-2026-11-06",
        "source_id": "occ_coinbase_national_trust_bank_20261106",
        "source_uri": "https://apps.occ.gov/CAS/home/details?FilingID=3RAoRRek6o4j&FilingSubtypeID=1093&FilingTypeID=2",
        "required_markers": ("2025-Charter-343449", "Coinbase National Trust Company", "Approved", "Consummated/Effective", "11/06/2026"),
    },
    {
        "event_id": "pnc-coinbase-usdc-incoming-pilot-2026-11-09",
        "source_id": "pnc_coinbase_usdc_pilot_20261109",
        "source_uri": "https://pnc.mediaroom.com/2026-11-09-PNC-Bank-Launches-Incoming-Stablecoin-Payments-for-Corporate-and-Institutional-Banking-Clients",
        "required_markers": (
            "PNC Bank Launches Incoming Stablecoin Payments for Corporate and Institutional Banking Clients",
            "Nov. 9, 2026",
            "USDC",
            "Ethereum blockchain",
            "Coinbase Payment products",
            "limited basis to eligible clients as part of a pilot program",
        ),
    },
    {
        "event_id": "dbs-circle-usdc-institutional-access-2026-11-18",
        "source_id": "dbs_circle_usdc_access_20261118",
        "source_uri": "https://www.dbs.com/newsroom/DBS_and_Circle_expand_institutional_access_to_USDC_in_Asia",
        "required_markers": (
            "DBS and Circle expand institutional access to USDC in Asia",
            "Singapore, 18 Nov 2026",
            "eligible institutional clients can directly mint and redeem USDC through DBS",
            "24/7 USD-USDC settlement",
            "Project BLOOM",
        ),
    },
    {
        "event_id": "sbi-circle-investment-and-ripple-equity-stake-20250605",
        "source_id": "sbi_holdings_circle_investment_release_20250609",
        "source_uri": "https://www.sbigroup.co.jp/news/2025/0609_15491.html",
        "required_markers": (
            "米Circle社への出資に関するお知らせ",
            "2025年6月9日",
            "5,000万ドル",
            "SBIホールディングス：2,500万ドル",
            "SBI新生銀行：2,500万ドル",
            "約9%の株式を保有",
        ),
    },
    {
        "event_id": "sbi-circle-holdings-jv-established-20250822",
        "source_id": "sbi_circle_holdings_jv_establishment_20250822",
        "source_uri": "https://www.sbigroup.co.jp/news/2025/0822_15679.html",
        "required_markers": (
            "Circle Internet Holdings, Inc.との合弁会社設立に関するお知らせ",
            "2025年8月22日",
            "Circle Internet Holdings, Inc.",
            "合弁会社を設立",
            "USDC",
        ),
    },
    {
        "event_id": "sbi-startale-open-standard-jpysc-ousd-20261016",
        "source_id": "sbi_startale_open_standard_jpysc_ousd_20261016",
        "source_uri": "https://www.sbigroup.co.jp/news/2026/1016_16665.html",
        "required_markers": (
            "SBIホールディングスとスターテイル、Open Standardに参画",
            "2026年10月16日",
            "Open Standard",
            "JPYSC",
            "Open USD（OUSD）",
            "実証実験を検討",
        ),
    },
    {
        "event_id": "sbi-vc-trade-rlusd-japan-availability-2026-06-24",
        "source_id": "sbi_vc_trade_ripple_rlusd_japan_launch_2026_06_24",
        "source_uri": "https://www.sbigroup.co.jp/news/pr/2026/0624_16424.html",
        "required_markers": (
            "国内初の4号電子決済手段",
            "2026年6月24日",
            "RLUSD",
            "Ripple Labs Inc.",
            "イーサリアムチェーンのみの対応となります",
        ),
    },
)
EVENT_SOURCE_CAPTURE_BY_ID = {
    spec["source_id"]: spec for spec in EVENT_SOURCE_CAPTURE_SPECS
}


def _weekly_endpoints_for_capture(captured: datetime) -> tuple[tuple[str, str], ...]:
    """Select CFTC weekly reports after scheduled publication, including listed holiday delays."""
    if captured.tzinfo is None:
        return ()
    utc = captured.astimezone(timezone.utc)
    if CFTC_SEMIWEEKLY_EFFECTIVE_DATE is not None:
        if (
            utc.strftime("%Y-%m-%d") >= CFTC_SEMIWEEKLY_EFFECTIVE_DATE
            and utc.weekday() in {2, 4}
            and utc.hour == 21
            and utc.minute >= 3
        ):
            return WEEKLY_ENDPOINTS
        return ()
    if utc.weekday() == 5 and utc.hour in {0, 1} and utc.minute >= 10:
        return WEEKLY_ENDPOINTS
    if (
        utc.strftime("%Y-%m-%d") in CFTC_DELAYED_RELEASE_DATES_2026
        and utc.weekday() == 0
        and utc.hour == 21
        and utc.minute >= 3
    ):
        return WEEKLY_ENDPOINTS
    return ()

class XRPIngestionError(ValueError):
    """A public market-data response cannot be safely ingested."""


class XRPSourceHTTPError(XRPIngestionError):
    """An HTTP response failure with a preserved provider status code."""

    def __init__(self, source_id: str, status_code: int, reason: str = "") -> None:
        self.source_id = source_id
        self.status_code = int(status_code)
        self.reason = str(reason)[:160]
        super().__init__(f"public fetch failed for {source_id} (HTTP {self.status_code})")


BYBIT_SOURCE_IDS = frozenset({"bybit_spot_ticker", "bybit_spot_depth", "bybit_linear_ticker", "bybit_linear_open_interest", "bybit_linear_funding_history"})
BYBIT_ACCESS_DOCUMENTATION_URL = "https://bybit-exchange.github.io/docs/v5/guide"


def _public_fetch_error(source_id: str, exc: Exception) -> XRPIngestionError:
    status_code = getattr(exc, "code", None)
    if not isinstance(status_code, int):
        status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int) and 400 <= status_code <= 599:
        return XRPSourceHTTPError(source_id, status_code, str(getattr(exc, "reason", "")))
    return XRPIngestionError(f"public fetch failed for {source_id}")


def _source_failure_record(
    source_id: str,
    source_uri: str,
    captured_at_utc: str,
    exc: Exception,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "source_id": source_id,
        "source_uri": source_uri,
        "captured_at_utc": captured_at_utc,
        "error_type": type(exc).__name__,
        "error_category": "source_processing_error",
        "model_eligible": False,
        "retryable": False,
    }
    if isinstance(exc, XRPSourceHTTPError):
        status = exc.status_code
        record["http_status_code"] = status
        record["provider_reason"] = exc.reason
        if status == 403:
            record["error_category"] = "provider_http_forbidden"
        elif status == 429:
            record["error_category"] = "provider_rate_limited"
            record["retryable"] = True
        elif status in (408, 504):
            record["error_category"] = "provider_timeout"
            record["retryable"] = True
        elif status >= 500:
            record["error_category"] = "provider_server_error"
            record["retryable"] = True
        elif 400 <= status < 500:
            record["error_category"] = "provider_client_error"
        else:
            record["error_category"] = "provider_http_error"
        if source_id in BYBIT_SOURCE_IDS and status == 403:
            record["provider_access_documentation_url"] = BYBIT_ACCESS_DOCUMENTATION_URL
            record["access_restriction_hint"] = (
                "Bybit documentation states that U.S. and Mainland China IP addresses are restricted "
                "and may receive HTTP 403. The runner region is unverified; do not proxy or bypass "
                "the restriction. Keep this source unavailable until lawful regional access is verified."
            )
    else:
        record["retryable"] = not isinstance(exc, XRPIngestionError)
        if isinstance(exc, XRPIngestionError):
            detail = " ".join(str(exc).split())
            if detail:
                record["failure_detail"] = detail[:240]
    return record


class _RejectPublicRedirectHandler(HTTPRedirectHandler):
    """Reject redirects before urllib sends a request to the redirect target."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise XRPIngestionError("public fetch redirects are disabled")


def _open_public_request(request: Request, *, timeout: int = 15):
    """Open a request with redirects disabled at the transport layer."""
    return build_opener(_RejectPublicRedirectHandler()).open(request, timeout=timeout)


def _canonical(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise XRPIngestionError("capture clock must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _from_ms(value: Any, field: str) -> datetime:
    if isinstance(value, bool):
        raise XRPIngestionError(f"{field} must be an epoch-millisecond timestamp")
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        raise XRPIngestionError(f"{field} must be an epoch-millisecond timestamp") from None
    if number <= 0:
        raise XRPIngestionError(f"{field} must be positive")
    try:
        return datetime.fromtimestamp(number / 1000.0, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        raise XRPIngestionError(f"{field} is outside the supported timestamp range") from None


def _from_seconds(value: Any, field: str) -> datetime:
    if isinstance(value, bool):
        raise XRPIngestionError(f"{field} must be an epoch-second timestamp")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise XRPIngestionError(f"{field} must be an epoch-second timestamp") from None
    if not math.isfinite(number) or number <= 0:
        raise XRPIngestionError(f"{field} must be finite and positive")
    try:
        return datetime.fromtimestamp(number, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        raise XRPIngestionError(f"{field} is outside the supported timestamp range") from None


def _from_iso8601(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise XRPIngestionError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise XRPIngestionError(f"{field} must be an ISO-8601 timestamp") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise XRPIngestionError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _from_http_date(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _capture_http_headers(headers: Any) -> dict[str, str]:
    """Retain only bounded, non-sensitive HTTP cache/validator metadata."""
    if headers is None or not hasattr(headers, "items"):
        return {}
    captured: dict[str, str] = {}
    try:
        items = headers.items()
    except Exception:
        return {}
    for raw_name, raw_value in items:
        name = str(raw_name).strip().lower()
        if name not in HTTP_PROVENANCE_HEADER_NAMES:
            continue
        value = str(raw_value).strip()
        if not value or len(value) > 512 or any(ord(character) < 32 or ord(character) == 127 for character in value):
            continue
        captured[name] = value
    return dict(sorted(captured.items()))


def _http_cache_age_exclusion_reason(source_id: str, headers: Mapping[str, Any] | None) -> str:
    """Fail closed when a live snapshot is served from an over-age or malformed cache."""
    maximum_age = LIVE_HTTP_CACHE_AGE_LIMITS.get(source_id)
    if maximum_age is None:
        return ""
    age = _capture_http_headers(headers).get("age")
    if age is None:
        return ""
    if not re.fullmatch(r"[0-9]{1,10}", age):
        return "invalid_http_cache_age_header"
    if int(age) > maximum_age:
        return f"http_cache_age_exceeds_{maximum_age}_seconds"
    return ""


def _apply_http_cache_age_gate(
    source_id: str,
    headers: Mapping[str, Any] | None,
    records: list[dict[str, Any]],
) -> str:
    """Mark parsed live features ineligible when their HTTP cache age exceeds policy."""
    reason = _http_cache_age_exclusion_reason(source_id, headers)
    if not reason:
        return ""
    quality = "stale" if reason.startswith("http_cache_age_exceeds_") else "unverified"
    for record in records:
        record["model_eligible"] = False
        record["eligibility_reason"] = reason
        record["quality_status"] = quality
    return reason


def _number(value: Any, field: str, *, allow_zero: bool = True) -> float:
    if isinstance(value, bool):
        raise XRPIngestionError(f"{field} must be numeric")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise XRPIngestionError(f"{field} must be numeric") from None
    if not math.isfinite(number) or (number < 0 if allow_zero else number <= 0):
        raise XRPIngestionError(f"{field} must be finite and in range")
    return number


def _signed_number(value: Any, field: str) -> float:
    """Parse a finite signed market value such as a negative funding rate."""
    if isinstance(value, bool):
        raise XRPIngestionError(f"{field} must be numeric")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise XRPIngestionError(f"{field} must be numeric") from None
    if not math.isfinite(number):
        raise XRPIngestionError(f"{field} must be finite")
    return number


def fetch_public_json(source_id: str, url: str) -> dict[str, Any]:
    """Fetch only allowlisted HTTPS public endpoints; no credentials are used."""
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise XRPIngestionError("source URL is not an allowlisted public HTTPS endpoint")
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "Barrot-XRP-Public-Ingestion/1.0",
            "Cache-Control": "no-cache",
        },
    )
    try:
        with _open_public_request(request, timeout=15) as response:
            final_url = urlsplit(response.geturl())
            if final_url.scheme != "https" or final_url.hostname not in ALLOWED_HOSTS:
                raise XRPIngestionError("public fetch redirected outside allowlisted HTTPS hosts")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            http_date = response.headers.get("Date")
            http_headers = _capture_http_headers(response.headers)
    except XRPIngestionError:
        raise
    except Exception as exc:
        raise _public_fetch_error(source_id, exc) from None
    if not raw or len(raw) > MAX_RESPONSE_BYTES:
        raise XRPIngestionError(f"response size is invalid for {source_id}")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise XRPIngestionError(f"response is not valid JSON for {source_id}") from None
    return {"raw_bytes": raw, "payload": payload, "http_date": http_date, "http_headers": http_headers}


def fetch_public_csv(source_id: str, url: str) -> dict[str, Any]:
    """Capture an allowlisted public CSV response without credentials or redirects."""
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise XRPIngestionError("source URL is not an allowlisted public HTTPS endpoint")
    request = Request(
        url,
        headers={
            "Accept": "text/csv",
            "User-Agent": "Barrot-XRP-Public-Ingestion/1.0",
            "Cache-Control": "no-cache",
        },
    )
    try:
        with _open_public_request(request, timeout=15) as response:
            final_url = urlsplit(response.geturl())
            if final_url.scheme != "https" or final_url.hostname not in ALLOWED_HOSTS:
                raise XRPIngestionError("public fetch redirected outside allowlisted HTTPS hosts")
            content_type = response.headers.get("Content-Type", "").lower()
            if not content_type.startswith("text/csv"):
                raise XRPIngestionError(f"response is not CSV for {source_id}")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            http_date = response.headers.get("Date")
            http_headers = _capture_http_headers(response.headers)
    except XRPIngestionError:
        raise
    except Exception as exc:
        raise _public_fetch_error(source_id, exc) from None
    if not raw or len(raw) > MAX_RESPONSE_BYTES:
        raise XRPIngestionError(f"response size is invalid for {source_id}")
    try:
        csv_text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise XRPIngestionError(f"response is not valid UTF-8 CSV for {source_id}") from None
    if not csv_text.strip():
        raise XRPIngestionError(f"CSV response is empty for {source_id}")
    return {"raw_bytes": raw, "payload": {"csv_text": csv_text}, "http_date": http_date, "http_headers": http_headers}



def fetch_public_html(source_id: str, url: str) -> dict[str, Any]:
    """Capture allowlisted public HTML as bytes; no credentials are used."""
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise XRPIngestionError("source URL is not an allowlisted public HTTPS endpoint")
    request = Request(
        url,
        headers={
            "Accept": "text/html,application/xhtml+xml",
            "User-Agent": "Barrot-XRP-Public-Ingestion/1.0",
            "Cache-Control": "no-cache",
            **({"Accept-Language": "ja,en;q=0.8"} if parsed.hostname == "www.sbigroup.co.jp" else {}),
        },
    )
    try:
        with _open_public_request(request, timeout=15) as response:
            final_url = urlsplit(response.geturl())
            if final_url.scheme != "https" or final_url.hostname not in ALLOWED_HOSTS:
                raise XRPIngestionError("public fetch redirected outside allowlisted HTTPS hosts")
            content_type = response.headers.get("Content-Type", "").lower()
            if not content_type.startswith(("text/html", "application/xhtml+xml")):
                raise XRPIngestionError(f"response is not HTML for {source_id}")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            http_date = response.headers.get("Date")
            http_headers = _capture_http_headers(response.headers)
    except XRPIngestionError:
        raise
    except Exception as exc:
        raise _public_fetch_error(source_id, exc) from None
    if not raw or len(raw) > MAX_RESPONSE_BYTES:
        raise XRPIngestionError(f"response size is invalid for {source_id}")
    try:
        html_text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise XRPIngestionError(f"response is not valid UTF-8 HTML for {source_id}") from None
    return {"raw_bytes": raw, "payload": {"html_text": html_text}, "http_date": http_date, "http_headers": http_headers}


def fetch_public_rpc(source_id: str, url: str) -> dict[str, Any]:
    """Fetch only the fixed, read-only XRPL server_info method from a registered public node."""
    config = XRPL_NODE_SOURCES.get(source_id)
    if config is None or url != config["url"]:
        raise XRPIngestionError("XRPL RPC source is not registered")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != config["host"] or parsed.hostname not in ALLOWED_HOSTS:
        raise XRPIngestionError("XRPL RPC URL is not an allowlisted public HTTPS endpoint")

    body = _canonical({"method": "server_info", "params": [{"api_version": 2}]}).encode("utf-8")
    request = Request(
        url,
        data=body,
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "Barrot-XRP-Public-Ingestion/1.0",
            "Cache-Control": "no-cache",
        },
    )
    try:
        with _open_public_request(request, timeout=15) as response:
            final_url = urlsplit(response.geturl())
            if final_url.scheme != "https" or final_url.hostname != config["host"]:
                raise XRPIngestionError("XRPL RPC redirected outside its registered operator host")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            http_date = response.headers.get("Date")
            http_headers = _capture_http_headers(response.headers)
    except XRPIngestionError:
        raise
    except Exception:
        raise XRPIngestionError(f"public XRPL RPC fetch failed for {source_id}") from None
    if not raw or len(raw) > MAX_RESPONSE_BYTES:
        raise XRPIngestionError(f"XRPL RPC response size is invalid for {source_id}")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise XRPIngestionError(f"XRPL RPC response is not valid JSON for {source_id}") from None
    if (
        not isinstance(payload, Mapping)
        or not isinstance(payload.get("result"), Mapping)
        or payload.get("error")
        or payload.get("status") not in (None, "success")
    ):
        raise XRPIngestionError(f"XRPL RPC response is not a successful server_info result for {source_id}")
    return {"raw_bytes": raw, "payload": payload, "http_date": http_date, "http_headers": http_headers}


class RawReceiptArchive:
    """Write-once raw payloads with canonical receipts and a verifiable per-run hash chain."""

    _CHAIN_ZERO = "0" * 64

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.raw_root = self.root / "sha256"
        self.raw_root.mkdir(parents=True, exist_ok=True)
        self.receipts_path = self.root / "receipts.jsonl"
        self.chain_path = self.root / "receipt_chain.jsonl"
        self.receipts: list[dict[str, Any]] = []
        self._chain_head = self._CHAIN_ZERO
        self._chain_count = 0
        self._legacy_chain_bootstrap = False
        self.cross_run_manifest: dict[str, Any] | None = None

        if self.chain_path.exists() and not self.receipts_path.exists():
            raise XRPIngestionError("receipt chain exists without its canonical receipt log")
        if self.receipts_path.exists():
            existing = self._read_receipts()
            if self.chain_path.exists():
                verification = self.verify()
            elif existing:
                # Preserve valid pre-chain archives. Their current bytes are
                # verified before a chain is added; the bootstrap itself is
                # explicitly recorded and is not represented as a prior anchor.
                self._legacy_chain_bootstrap = True
                for receipt in existing:
                    self._verify_receipt(receipt)
                    self._append_chain_record(receipt)
                verification = self.verify()
            else:
                verification = self.verify()
            self.receipts = existing
            self._chain_head = verification["chain_head_sha256"]
            self._chain_count = verification["receipt_count"]

    def _read_receipts(self) -> list[dict[str, Any]]:
        if not self.receipts_path.exists():
            return []
        content = self.receipts_path.read_text(encoding="utf-8")
        if not content:
            return []
        receipts = []
        for line_number, line in enumerate(content.splitlines(), start=1):
            if not line.strip():
                raise XRPIngestionError(f"receipt log contains an empty line at {line_number}")
            try:
                receipt = json.loads(line)
            except json.JSONDecodeError as exc:
                raise XRPIngestionError(f"receipt log contains invalid JSON at line {line_number}") from exc
            if not isinstance(receipt, dict):
                raise XRPIngestionError(f"receipt log line {line_number} must be an object")
            receipts.append(receipt)
        return receipts

    def _verify_receipt(self, receipt: Mapping[str, Any]) -> bool:
        required = {
            "source_id",
            "source_uri",
            "captured_at_utc",
            "source_data_as_of_utc",
            "source_http_date",
            "raw_content_sha256",
            "payload_size_bytes",
            "raw_payload_path",
            "raw_bytes_retained",
            "raw_retention_reason",
            "model_eligible_source",
            "raw_only_reason",
            "receipt_id",
        }
        required_v2 = required | {"source_http_headers"}
        if set(receipt) not in (required, required_v2):
            raise XRPIngestionError("raw receipt does not match the canonical receipt schema")
        for field in ("source_id", "source_uri", "captured_at_utc"):
            if not isinstance(receipt.get(field), str) or not receipt[field].strip():
                raise XRPIngestionError(f"raw receipt {field} must be a non-empty string")
        if receipt.get("source_data_as_of_utc") is not None and not isinstance(receipt.get("source_data_as_of_utc"), str):
            raise XRPIngestionError("raw receipt source_data_as_of_utc must be a string or None")
        if receipt.get("source_http_date") is not None and not isinstance(receipt.get("source_http_date"), str):
            raise XRPIngestionError("raw receipt source_http_date must be a string or None")
        source_http_headers = receipt.get("source_http_headers", {})
        if not isinstance(source_http_headers, Mapping):
            raise XRPIngestionError("raw receipt source_http_headers must be an object")
        for name, value in source_http_headers.items():
            if (
                name not in HTTP_PROVENANCE_HEADER_NAMES
                or not isinstance(value, str)
                or not value
                or len(value) > 512
                or any(ord(character) < 32 or ord(character) == 127 for character in value)
            ):
                raise XRPIngestionError("raw receipt contains invalid or unapproved HTTP provenance headers")
        if not isinstance(receipt.get("raw_retention_reason"), str) or not isinstance(receipt.get("raw_only_reason"), str):
            raise XRPIngestionError("raw receipt retention and raw-only reasons must be strings")
        if not isinstance(receipt.get("raw_bytes_retained"), bool) or not isinstance(receipt.get("model_eligible_source"), bool):
            raise XRPIngestionError("raw receipt retention and eligibility flags must be boolean")
        digest = receipt.get("raw_content_sha256")
        receipt_id = receipt.get("receipt_id")
        if not isinstance(digest, str) or len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            raise XRPIngestionError("raw receipt content digest must be lowercase SHA-256 hex")
        if not isinstance(receipt_id, str) or len(receipt_id) != 64 or any(ch not in "0123456789abcdef" for ch in receipt_id):
            raise XRPIngestionError("raw receipt ID must be lowercase SHA-256 hex")
        size = receipt.get("payload_size_bytes")
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
            raise XRPIngestionError("raw receipt payload size must be a positive integer")
        canonical_payload = {key: value for key, value in receipt.items() if key != "receipt_id"}
        expected_id = hashlib.sha256(_canonical(canonical_payload).encode("utf-8")).hexdigest()
        if receipt_id != expected_id:
            raise XRPIngestionError("raw receipt ID does not match canonical receipt metadata")

        if receipt["raw_bytes_retained"]:
            raw_path_value = receipt.get("raw_payload_path")
            if not isinstance(raw_path_value, str) or not raw_path_value.strip() or "\\" in raw_path_value:
                raise XRPIngestionError("retained raw receipt path is invalid")
            relative = Path(raw_path_value)
            if relative.is_absolute() or ".." in relative.parts or relative.parts[-2:] != ("sha256", f"{digest}.json"):
                raise XRPIngestionError("retained raw receipt path is not bound to its SHA-256 digest")
            payload_path = self.root.parent / relative
            if payload_path.is_symlink():
                raise XRPIngestionError("retained raw receipt path cannot be a symbolic link")
            resolved_path = payload_path.resolve()
            if not resolved_path.is_relative_to(self.raw_root.resolve()):
                raise XRPIngestionError("retained raw receipt resolves outside the raw archive")
            try:
                raw_bytes = payload_path.read_bytes()
            except OSError as exc:
                raise XRPIngestionError("retained raw receipt payload is missing or unreadable") from exc
            if len(raw_bytes) != size or hashlib.sha256(raw_bytes).hexdigest() != digest:
                raise XRPIngestionError("retained raw receipt bytes do not match canonical size and SHA-256")
            if receipt["raw_retention_reason"]:
                raise XRPIngestionError("retained raw receipts cannot declare a retention exception")
            if receipt.get("source_data_as_of_utc") is None and receipt["model_eligible_source"]:
                raise XRPIngestionError("model-eligible raw receipts require a source data as-of timestamp")
            return True

        if receipt.get("raw_payload_path") is not None or not receipt["raw_retention_reason"].strip():
            raise XRPIngestionError("digest-only receipts need no payload path and a retention reason")
        return False

    def _append_chain_record(self, receipt: Mapping[str, Any]) -> dict[str, Any]:
        payload = {
            "sequence": self._chain_count + 1,
            "receipt_id": receipt["receipt_id"],
            "previous_chain_sha256": self._chain_head,
        }
        chain_hash = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
        record = {**payload, "chain_sha256": chain_hash}
        with self.chain_path.open("a", encoding="utf-8") as handle:
            handle.write(_canonical(record) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._chain_head = chain_hash
        self._chain_count += 1
        return record

    def verify(self) -> dict[str, Any]:
        """Verify receipt IDs, retained payload bytes and every per-run chain link."""
        receipts = self._read_receipts()
        chain_text = self.chain_path.read_text(encoding="utf-8") if self.chain_path.exists() else ""
        chain_lines = chain_text.splitlines() if chain_text else []
        if len(receipts) != len(chain_lines):
            raise XRPIngestionError("receipt log and receipt-chain entry counts do not match")

        previous = self._CHAIN_ZERO
        retained_count = 0
        digest_only_count = 0
        for index, (receipt, line) in enumerate(zip(receipts, chain_lines), start=1):
            retained = self._verify_receipt(receipt)
            retained_count += int(retained)
            digest_only_count += int(not retained)
            try:
                chain_record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise XRPIngestionError(f"receipt chain contains invalid JSON at entry {index}") from exc
            required_chain_fields = {"sequence", "receipt_id", "previous_chain_sha256", "chain_sha256"}
            if not isinstance(chain_record, dict) or set(chain_record) != required_chain_fields:
                raise XRPIngestionError(f"receipt chain entry {index} has an invalid schema")
            if isinstance(chain_record.get("sequence"), bool) or chain_record.get("sequence") != index:
                raise XRPIngestionError(f"receipt chain sequence is invalid at entry {index}")
            if chain_record.get("receipt_id") != receipt.get("receipt_id"):
                raise XRPIngestionError(f"receipt chain identity mismatch at entry {index}")
            if chain_record.get("previous_chain_sha256") != previous:
                raise XRPIngestionError(f"receipt chain predecessor mismatch at entry {index}")
            chain_payload = {key: value for key, value in chain_record.items() if key != "chain_sha256"}
            expected_chain_hash = hashlib.sha256(_canonical(chain_payload).encode("utf-8")).hexdigest()
            if chain_record.get("chain_sha256") != expected_chain_hash:
                raise XRPIngestionError(f"receipt chain hash mismatch at entry {index}")
            previous = expected_chain_hash

        receipt_bytes = self.receipts_path.read_bytes() if self.receipts_path.exists() else b""
        chain_bytes = self.chain_path.read_bytes() if self.chain_path.exists() else b""
        return {
            "verified": True,
            "receipt_count": len(receipts),
            "retained_raw_payload_count": retained_count,
            "digest_only_receipt_count": digest_only_count,
            "chain_head_sha256": previous,
            "receipt_log_sha256": hashlib.sha256(receipt_bytes).hexdigest(),
            "chain_log_sha256": hashlib.sha256(chain_bytes).hexdigest(),
        }

    def write_manifest(
        self,
        path: str | Path,
        *,
        previous_manifest_path: str | Path | None = None,
        continuity_status: str | None = None,
        cross_run_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Write the per-run receipt manifest and an append-only cross-run chain index."""
        verification = self.verify()
        github_context = {
            "repository": os.getenv("GITHUB_REPOSITORY") or None,
            "run_id": os.getenv("GITHUB_RUN_ID") or None,
            "run_attempt": os.getenv("GITHUB_RUN_ATTEMPT") or None,
            "sha": os.getenv("GITHUB_SHA") or None,
            "workflow_ref": os.getenv("GITHUB_WORKFLOW_REF") or None,
            "event_name": os.getenv("GITHUB_EVENT_NAME") or None,
        }
        manifest = {
            "schema_version": "barrot.xrp.raw-receipt-chain.v1",
            "verification_status": "PASS",
            **verification,
            "legacy_chain_bootstrap": self._legacy_chain_bootstrap,
            "github_actions_context": github_context,
            "github_run_context_available": bool(github_context["run_id"] and github_context["sha"]),
            "per_source_independent_timestamp_anchor": False,
            "limitations": [
                "The hash chain is tamper-evident only relative to its final head; an immutable external anchor is still required to prove the artifact was not wholly rewritten.",
                "GitHub run identity binds the artifact to a repository commit and workflow run, but does not independently timestamp each provider observation.",
                "Per-run raw artifacts remain subject to the configured GitHub Actions retention period.",
            ],
        }
        manifest_path = Path(path)
        _write_json(manifest_path, manifest)
        cross_path = Path(cross_run_path) if cross_run_path is not None else manifest_path.with_name("cross_run_receipt_chain.json")
        self.cross_run_manifest = self._write_cross_run_manifest(
            receipt_manifest_path=manifest_path,
            output_path=cross_path,
            verification=verification,
            github_context=github_context,
            previous_manifest_path=previous_manifest_path,
            continuity_status=continuity_status,
        )
        return manifest

    def _write_cross_run_manifest(
        self,
        *,
        receipt_manifest_path: Path,
        output_path: Path,
        verification: Mapping[str, Any],
        github_context: Mapping[str, Any],
        previous_manifest_path: str | Path | None,
        continuity_status: str | None,
    ) -> dict[str, Any]:
        """Link run-level receipt manifests without re-downloading prior raw payload artifacts."""
        previous_path = Path(previous_manifest_path) if previous_manifest_path is not None else None
        status = continuity_status or ("CONTINUED" if previous_path is not None else "BOOTSTRAP")
        if status not in {"BOOTSTRAP", "CONTINUED", "MISSING_PREDECESSOR_ARTIFACT"}:
            raise XRPIngestionError("cross-run receipt continuity status is invalid")
        if previous_path is not None and status != "CONTINUED":
            raise XRPIngestionError("a restored predecessor manifest requires CONTINUED status")
        if previous_path is None and status == "CONTINUED":
            raise XRPIngestionError("CONTINUED receipt status requires a predecessor manifest")

        previous = None
        previous_manifest_sha256 = None
        previous_chain_sha256 = None
        previous_run_id = None
        sequence: int | None = 1 if status == "BOOTSTRAP" else None
        continuity_verified = status == "BOOTSTRAP"
        if previous_path is not None:
            try:
                previous_bytes = previous_path.read_bytes()
                previous_payload = json.loads(previous_bytes.decode("utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise XRPIngestionError("previous cross-run receipt manifest is missing or invalid JSON") from exc
            if not isinstance(previous_payload, dict) or previous_payload.get("schema_version") != "barrot.xrp.cross-run-receipt-chain.v1":
                raise XRPIngestionError("previous cross-run receipt manifest schema is invalid")
            stored_chain_hash = previous_payload.get("cross_run_chain_sha256")
            if not isinstance(stored_chain_hash, str) or len(stored_chain_hash) != 64:
                raise XRPIngestionError("previous cross-run receipt manifest has no valid chain hash")
            previous_chain_payload = {
                key: value for key, value in previous_payload.items() if key != "cross_run_chain_sha256"
            }
            expected_chain_hash = hashlib.sha256(_canonical(previous_chain_payload).encode("utf-8")).hexdigest()
            if stored_chain_hash != expected_chain_hash:
                raise XRPIngestionError("previous cross-run receipt manifest hash verification failed")
            previous_sequence = previous_payload.get("sequence")
            if previous_sequence is not None and (
                isinstance(previous_sequence, bool) or not isinstance(previous_sequence, int) or previous_sequence < 1
            ):
                raise XRPIngestionError("previous cross-run receipt sequence is invalid")
            previous_verified = previous_payload.get("continuity_verified")
            previous_run = previous_payload.get("current_run")
            if not isinstance(previous_verified, bool) or not isinstance(previous_run, Mapping):
                raise XRPIngestionError("previous cross-run receipt manifest is missing continuity or run identity")
            previous_run_id = previous_run.get("run_id")
            if not isinstance(previous_run_id, str) or not previous_run_id:
                raise XRPIngestionError("previous cross-run receipt manifest has no run ID")
            sequence = previous_sequence + 1 if previous_sequence is not None else None
            continuity_verified = previous_verified and sequence is not None
            status = "CONTINUED" if continuity_verified else "CONTINUED_AFTER_GAP"
            previous_manifest_sha256 = hashlib.sha256(previous_bytes).hexdigest()
            previous_chain_sha256 = stored_chain_hash
            previous = {
                "manifest_sha256": previous_manifest_sha256,
                "run_id": previous_run_id,
                "sequence": previous_sequence,
                "cross_run_chain_sha256": previous_chain_sha256,
            }

        run_id = github_context.get("run_id")
        receipt_manifest_bytes = receipt_manifest_path.read_bytes()
        payload = {
            "schema_version": "barrot.xrp.cross-run-receipt-chain.v1",
            "sequence": sequence,
            "continuity_status": status,
            "continuity_verified": continuity_verified,
            "previous": previous,
            "previous_manifest_sha256": previous_manifest_sha256,
            "previous_cross_run_chain_sha256": previous_chain_sha256,
            "current_run": {
                "repository": github_context.get("repository"),
                "run_id": run_id,
                "run_attempt": github_context.get("run_attempt"),
                "sha": github_context.get("sha"),
                "workflow_ref": github_context.get("workflow_ref"),
                "event_name": github_context.get("event_name"),
            },
            "current_receipt_chain": {
                "manifest_sha256": hashlib.sha256(receipt_manifest_bytes).hexdigest(),
                "chain_head_sha256": verification.get("chain_head_sha256"),
                "receipt_log_sha256": verification.get("receipt_log_sha256"),
                "chain_log_sha256": verification.get("chain_log_sha256"),
                "receipt_count": verification.get("receipt_count"),
            },
            "raw_artifact": {
                "run_id": run_id,
                "artifact_name": f"xrp-public-raw-{run_id}" if run_id else None,
                "retention_days": 90,
            },
            "external_anchor_status": "NOT_ANCHORED",
            "limitations": [
                "This index links per-run receipt manifests without rehydrating historical raw payloads; each raw payload remains in its run-specific artifact.",
                "GitHub Actions artifacts are retention-limited and are not independent WORM storage or a trusted timestamp authority.",
                "A structurally continuous hash chain is not a market-data quality or forecast-readiness certificate.",
            ],
        }
        payload["cross_run_chain_sha256"] = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
        _write_json(output_path, payload)
        return payload

    def store(
        self,
        *,
        source_id: str,
        source_uri: str,
        captured_at_utc: str,
        raw_bytes: bytes,
        source_data_as_of_utc: str | None,
        model_eligible: bool,
        raw_only_reason: str = "",
        source_http_date: str | None = None,
        source_http_headers: Mapping[str, Any] | None = None,
        retain_raw_bytes: bool = True,
        raw_retention_reason: str = "",
    ) -> dict[str, Any]:
        if not isinstance(raw_bytes, bytes) or not raw_bytes or len(raw_bytes) > MAX_RESPONSE_BYTES:
            raise XRPIngestionError("raw source payload must be non-empty bytes within the size limit")
        if not isinstance(retain_raw_bytes, bool):
            raise XRPIngestionError("retain_raw_bytes must be a boolean")
        if not retain_raw_bytes and (
            not isinstance(raw_retention_reason, str) or not raw_retention_reason.strip()
        ):
            raise XRPIngestionError("digest-only receipts require a raw retention reason")
        if source_http_date is not None and (
            not isinstance(source_http_date, str)
            or len(source_http_date) > 128
            or any(ord(character) < 32 for character in source_http_date)
        ):
            raise XRPIngestionError("source HTTP Date header must be a bounded printable string or None")
        normalized_http_headers: dict[str, str] = {}
        if source_http_headers is not None:
            if not isinstance(source_http_headers, Mapping):
                raise XRPIngestionError("source_http_headers must be a mapping or None")
            for raw_name, raw_value in source_http_headers.items():
                if not isinstance(raw_name, str):
                    raise XRPIngestionError("source HTTP provenance header names must be strings")
                name = raw_name.strip().lower()
                if name not in HTTP_PROVENANCE_HEADER_NAMES:
                    raise XRPIngestionError("source HTTP provenance header is not allowlisted")
                if not isinstance(raw_value, str):
                    raise XRPIngestionError("source HTTP provenance header values must be strings")
                value = raw_value.strip()
                if not value:
                    continue
                if len(value) > 512 or any(ord(character) < 32 or ord(character) == 127 for character in value):
                    raise XRPIngestionError("source HTTP provenance header value is not bounded printable text")
                normalized_http_headers[name] = value
        normalized_http_headers = dict(sorted(normalized_http_headers.items()))
        digest = hashlib.sha256(raw_bytes).hexdigest()
        raw_payload_path = None
        if retain_raw_bytes:
            path = self.raw_root / f"{digest}.json"
            if path.exists():
                existing = path.read_bytes()
                if hashlib.sha256(existing).hexdigest() != digest or existing != raw_bytes:
                    raise XRPIngestionError("content-addressed raw receipt collision or tampering detected")
            else:
                try:
                    with path.open("xb") as handle:
                        handle.write(raw_bytes)
                        handle.flush()
                        os.fsync(handle.fileno())
                except FileExistsError:
                    existing = path.read_bytes()
                    if hashlib.sha256(existing).hexdigest() != digest or existing != raw_bytes:
                        raise XRPIngestionError("content-addressed raw receipt collision or tampering detected")
            raw_payload_path = str(path.relative_to(self.root.parent))

        receipt = {
            "source_id": source_id,
            "source_uri": source_uri,
            "captured_at_utc": captured_at_utc,
            "source_data_as_of_utc": source_data_as_of_utc,
            "source_http_date": source_http_date,
            "source_http_headers": normalized_http_headers,
            "raw_content_sha256": digest,
            "payload_size_bytes": len(raw_bytes),
            "raw_payload_path": raw_payload_path,
            "raw_bytes_retained": retain_raw_bytes,
            "raw_retention_reason": raw_retention_reason,
            "model_eligible_source": bool(model_eligible),
            "raw_only_reason": raw_only_reason,
        }
        receipt["receipt_id"] = hashlib.sha256(_canonical(receipt).encode("utf-8")).hexdigest()
        self._verify_receipt(receipt)
        with self.receipts_path.open("a", encoding="utf-8") as handle:
            handle.write(_canonical(receipt) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._append_chain_record(receipt)
        self.receipts.append(receipt)
        return receipt


def _feature_record(
    *,
    feature_id: str,
    value: float,
    unit: str,
    event_time_utc: str,
    source_data_as_of_utc: str,
    captured_at_utc: str,
    source_id: str,
    source_uri: str,
    raw_sha256: str,
    independence_group: str,
    venue: str,
    instrument: str,
    currency_pair: str,
    market_type: str,
    aggregation_window: str | None = None,
    model_eligible: bool = True,
    eligibility_reason: str = "",
    quality_status: str = "verified",
    limitations: list[str] | None = None,
) -> dict[str, Any]:
    record = {
        "record_id": f"{feature_id}:{event_time_utc}:{source_id}",
        "feature_id": feature_id,
        "feature_version": 1,
        "asset": "XRP",
        "feature_name": feature_id.rsplit(".", 1)[-1],
        "value": value,
        "unit": unit,
        "event_time_utc": event_time_utc,
        "known_at_utc": captured_at_utc,
        "source_data_as_of_utc": source_data_as_of_utc,
        "ingested_at_utc": captured_at_utc,
        "revision_available_at_utc": captured_at_utc,
        "sources": [
            {
                "source_id": source_id,
                "independence_group": independence_group,
                "source_uri": source_uri,
                "raw_content_sha256": raw_sha256,
            }
        ],
        "quality_status": quality_status,
        "model_eligible": model_eligible,
        "eligibility_reason": "" if model_eligible else (eligibility_reason or "source_not_verified"),
        "revision_status": "original",
        "supersedes_record_id": None,
        "adapter_version": ADAPTER_VERSION,
        "parser_version": PARSER_VERSION,
        "limitations": limitations or [],
        "disconfirming_evidence_ids": [],
        "venue": venue,
        "instrument": instrument,
        "currency_pair": currency_pair,
        "market_type": market_type,
    }
    if aggregation_window:
        record["aggregation_window"] = aggregation_window
    return record


def _live_eligibility(source_time: datetime, captured: datetime, max_age: int) -> tuple[bool, str, str]:
    age = (captured - source_time).total_seconds()
    if age < 0:
        return False, "source_timestamp_in_future", "unverified"
    if age > max_age:
        return False, f"source_timestamp_older_than_{max_age}_seconds", "stale"
    return True, "", "verified"


def _parse_binance_ticker(payload: Any, *, source_id: str, url: str, digest: str, captured: datetime):
    if not isinstance(payload, Mapping) or payload.get("symbol") != "XRPUSDT":
        raise XRPIngestionError("Binance spot ticker symbol or response shape mismatch")
    source_time = _from_ms(payload.get("closeTime"), "Binance ticker closeTime")
    if source_time > captured:
        raise XRPIngestionError("Binance ticker closeTime is later than capture time")
    eligible, reason, quality = _live_eligibility(source_time, captured, MAX_LIVE_AGE_SECONDS)
    event_s = _iso(source_time)
    captured_s = _iso(captured)
    limitations = ["Single Binance spot venue; USDT quote is not converted to USD."]
    fields = (
        ("lastPrice", "last_price", "USDT/XRP"),
        ("bidPrice", "bid_price", "USDT/XRP"),
        ("askPrice", "ask_price", "USDT/XRP"),
        ("bidQty", "bid_quantity", "XRP"),
        ("askQty", "ask_quantity", "XRP"),
        ("volume", "base_volume_24h", "XRP/24h"),
        ("quoteVolume", "quote_volume_24h", "USDT/24h"),
        ("weightedAvgPrice", "weighted_average_price_24h", "USDT/XRP"),
    )
    records = []
    for field, name, unit in fields:
        value = _number(payload.get(field), f"Binance ticker {field}", allow_zero=name.endswith("quantity") or "volume" in name)
        records.append(
            _feature_record(
                feature_id=f"xrp.spot.binance.{name}",
                value=value,
                unit=unit,
                event_time_utc=event_s,
                source_data_as_of_utc=event_s,
                captured_at_utc=captured_s,
                source_id=source_id,
                source_uri=url,
                raw_sha256=digest,
                independence_group="binance",
                venue="Binance",
                instrument="XRPUSDT spot",
                currency_pair="XRP/USDT",
                market_type="spot",
                aggregation_window="24h" if "24h" in name else "",
                model_eligible=eligible,
                eligibility_reason=reason,
                quality_status=quality,
                limitations=limitations,
            )
        )
    return records, event_s, eligible, reason


def _parse_binance_klines(payload: Any, *, source_id: str, url: str, digest: str, captured: datetime):
    if not isinstance(payload, list) or not payload:
        raise XRPIngestionError("Binance kline response must be a non-empty array")
    captured_s = _iso(captured)
    records = []
    latest_close = None
    incomplete = 0
    limitations = [
        "Historical candles were first observed at this capture time; they are not known at their historical event times.",
        "Single Binance spot venue; USDT quote is not converted to USD.",
    ]
    metrics = (
        (1, "open_price", "USDT/XRP"),
        (2, "high_price", "USDT/XRP"),
        (3, "low_price", "USDT/XRP"),
        (4, "close_price", "USDT/XRP"),
        (5, "base_volume", "XRP"),
        (7, "quote_volume", "USDT"),
        (8, "trade_count", "trades"),
        (9, "taker_buy_base_volume", "XRP"),
        (10, "taker_buy_quote_volume", "USDT"),
    )
    for row in payload:
        if not isinstance(row, list) or len(row) < 11:
            raise XRPIngestionError("Binance kline row does not match the documented schema")
        open_time = _from_ms(row[0], "Binance kline open time")
        close_time = _from_ms(row[6], "Binance kline close time")
        if close_time > captured:
            incomplete += 1
            continue
        open_s, close_s = _iso(open_time), _iso(close_time)
        latest_close = close_s if latest_close is None or close_s > latest_close else latest_close
        for index, name, unit in metrics:
            value = _number(row[index], f"Binance kline {name}", allow_zero=name not in {"open_price", "high_price", "low_price", "close_price"})
            records.append(
                _feature_record(
                    feature_id=f"xrp.spot.binance.1h.{name}",
                    value=value,
                    unit=unit,
                    event_time_utc=open_s,
                    source_data_as_of_utc=close_s,
                    captured_at_utc=captured_s,
                    source_id=source_id,
                    source_uri=url,
                    raw_sha256=digest,
                    independence_group="binance",
                    venue="Binance",
                    instrument="XRPUSDT spot",
                    currency_pair="XRP/USDT",
                    market_type="spot",
                    aggregation_window="1h",
                    limitations=limitations,
                )
            )
    if not records:
        raise XRPIngestionError("Binance kline response contains no completed candles")
    return records, latest_close, True, f"incomplete_current_candles_skipped:{incomplete}" if incomplete else ""


def _parse_binance_premium(payload: Any, *, source_id: str, url: str, digest: str, captured: datetime):
    if not isinstance(payload, Mapping) or payload.get("symbol") != "XRPUSDT":
        raise XRPIngestionError("Binance perpetual premium response shape mismatch")
    source_time = _from_ms(payload.get("time"), "Binance premium time")
    if source_time > captured:
        raise XRPIngestionError("Binance premium time is later than capture time")
    eligible, reason, quality = _live_eligibility(source_time, captured, MAX_LIVE_AGE_SECONDS)
    event_s, captured_s = _iso(source_time), _iso(captured)
    fields = (
        ("markPrice", "mark_price", "USDT/XRP", False),
        ("indexPrice", "index_price", "USDT/XRP", False),
        ("lastFundingRate", "funding_rate", "fraction/8h", True),
    )
    records = []
    for field, name, unit, allow_zero in fields:
        value = _number(payload.get(field), f"Binance premium {field}", allow_zero=allow_zero)
        records.append(
            _feature_record(
                feature_id=f"xrp.perpetual.binance.{name}",
                value=value,
                unit=unit,
                event_time_utc=event_s,
                source_data_as_of_utc=event_s,
                captured_at_utc=captured_s,
                source_id=source_id,
                source_uri=url,
                raw_sha256=digest,
                independence_group="binance",
                venue="Binance",
                instrument="XRPUSDT perpetual",
                currency_pair="XRP/USDT",
                market_type="perpetual",
                aggregation_window="8h" if name == "funding_rate" else "",
                model_eligible=eligible,
                eligibility_reason=reason,
                quality_status=quality,
                limitations=["Single derivatives venue; funding rate is the reported 8-hour rate, not annualized."],
            )
        )
    return records, event_s, eligible, reason


def _parse_binance_open_interest(payload: Any, *, source_id: str, url: str, digest: str, captured: datetime):
    if not isinstance(payload, Mapping) or payload.get("symbol") != "XRPUSDT":
        raise XRPIngestionError("Binance open-interest response shape mismatch")
    source_time = _from_ms(payload.get("time"), "Binance open-interest time")
    if source_time > captured:
        raise XRPIngestionError("Binance open-interest time is later than capture time")
    eligible, reason, quality = _live_eligibility(source_time, captured, MAX_LIVE_AGE_SECONDS)
    event_s, captured_s = _iso(source_time), _iso(captured)
    value = _number(payload.get("openInterest"), "Binance openInterest", allow_zero=False)
    record = _feature_record(
        feature_id="xrp.perpetual.binance.open_interest_contracts",
        value=value,
        unit="contracts",
        event_time_utc=event_s,
        source_data_as_of_utc=event_s,
        captured_at_utc=captured_s,
        source_id=source_id,
        source_uri=url,
        raw_sha256=digest,
        independence_group="binance",
        venue="Binance",
        instrument="XRPUSDT perpetual",
        currency_pair="XRP/USDT",
        market_type="perpetual",
        model_eligible=eligible,
        eligibility_reason=reason,
        quality_status=quality,
        limitations=["Reported open interest is in contracts; no notional or XRP conversion is inferred."],
    )
    return [record], event_s, eligible, reason


def _parse_binance_funding_history(payload: Any, *, source_id: str, url: str, digest: str, captured: datetime):
    """Capture Binance USD-M funding settlements with their actual event times."""
    if not isinstance(payload, list) or not payload:
        raise XRPIngestionError("Binance funding history must be a non-empty array")
    captured_s = _iso(captured)
    records = []
    seen = set()
    previous_time = None
    latest_time = None
    limitations = [
        "Single Binance USD-M XRPUSDT perpetual contract.",
        "Funding is a signed fraction per actual settlement event; settlement intervals are not assumed fixed or annualized.",
        "Historical rows are first known to this collector at captured_at_utc and cannot be used at earlier point-in-time origins.",
    ]
    for row in payload:
        if not isinstance(row, Mapping) or row.get("symbol") != "XRPUSDT":
            raise XRPIngestionError("Binance funding history symbol or row shape mismatch")
        event_time = _from_ms(row.get("fundingTime"), "Binance fundingTime")
        if event_time > captured:
            raise XRPIngestionError("Binance fundingTime is later than capture time")
        event_s = _iso(event_time)
        if event_s in seen:
            raise XRPIngestionError("Binance funding history contains a duplicate settlement timestamp")
        if previous_time is not None and event_time < previous_time:
            raise XRPIngestionError("Binance funding history is not in ascending event-time order")
        seen.add(event_s)
        previous_time = event_time
        latest_time = event_time if latest_time is None or event_time > latest_time else latest_time
        rate = _signed_number(row.get("fundingRate"), "Binance fundingRate")
        records.append(
            _feature_record(
                feature_id="xrp.perpetual.binance.funding_rate",
                value=rate,
                unit="fraction_per_settlement",
                event_time_utc=event_s,
                source_data_as_of_utc=event_s,
                captured_at_utc=captured_s,
                source_id=source_id,
                source_uri=url,
                raw_sha256=digest,
                independence_group="binance",
                venue="Binance",
                instrument="XRPUSDT USD-M perpetual",
                currency_pair="XRP/USDT",
                market_type="perpetual",
                aggregation_window="funding_event",
                model_eligible=True,
                quality_status="verified",
                limitations=limitations,
            )
        )
        mark_price = row.get("markPrice")
        if mark_price not in (None, ""):
            records.append(
                _feature_record(
                    feature_id="xrp.perpetual.binance.funding_mark_price",
                    value=_number(mark_price, "Binance funding markPrice", allow_zero=False),
                    unit="USDT/XRP",
                    event_time_utc=event_s,
                    source_data_as_of_utc=event_s,
                    captured_at_utc=captured_s,
                    source_id=source_id,
                    source_uri=url,
                    raw_sha256=digest,
                    independence_group="binance",
                    venue="Binance",
                    instrument="XRPUSDT USD-M perpetual",
                    currency_pair="XRP/USDT",
                    market_type="perpetual",
                    aggregation_window="funding_event",
                    model_eligible=True,
                    quality_status="verified",
                    limitations=limitations,
                )
            )
    if not records or latest_time is None:
        raise XRPIngestionError("Binance funding history contains no usable settlements")
    return records, _iso(latest_time), True, ""


def _parse_binance_open_interest_history(payload: Any, *, source_id: str, url: str, digest: str, captured: datetime):
    """Capture Binance's one-hour open-interest history without inventing gaps."""
    if not isinstance(payload, list) or not payload:
        raise XRPIngestionError("Binance open-interest history must be a non-empty array")
    captured_s = _iso(captured)
    records = []
    seen = set()
    previous_time = None
    latest_time = None
    limitations = [
        "Single Binance USD-M XRPUSDT perpetual contract; endpoint history is limited to the latest 30 days and no-trade periods may be omitted.",
        "Historical rows are first known to this collector at captured_at_utc and cannot be used at earlier point-in-time origins.",
        "Open-interest contracts and Binance-reported USDT value are retained separately; no USD conversion or cross-venue aggregation is inferred.",
    ]
    for row in payload:
        if not isinstance(row, Mapping) or row.get("symbol") != "XRPUSDT":
            raise XRPIngestionError("Binance open-interest history symbol or row shape mismatch")
        event_time = _from_ms(row.get("timestamp"), "Binance open-interest history timestamp")
        if event_time > captured:
            raise XRPIngestionError("Binance open-interest history timestamp is later than capture time")
        event_s = _iso(event_time)
        if event_s in seen:
            raise XRPIngestionError("Binance open-interest history contains a duplicate timestamp")
        if previous_time is not None and event_time < previous_time:
            raise XRPIngestionError("Binance open-interest history is not in ascending event-time order")
        seen.add(event_s)
        previous_time = event_time
        latest_time = event_time if latest_time is None or event_time > latest_time else latest_time
        metrics = (
            ("sumOpenInterest", "xrp.perpetual.binance.1h.open_interest_contracts", "contracts"),
            ("sumOpenInterestValue", "xrp.perpetual.binance.1h.open_interest_value", "USDT"),
        )
        for field, feature_id, unit in metrics:
            records.append(
                _feature_record(
                    feature_id=feature_id,
                    value=_number(row.get(field), f"Binance open-interest history {field}", allow_zero=False),
                    unit=unit,
                    event_time_utc=event_s,
                    source_data_as_of_utc=event_s,
                    captured_at_utc=captured_s,
                    source_id=source_id,
                    source_uri=url,
                    raw_sha256=digest,
                    independence_group="binance",
                    venue="Binance",
                    instrument="XRPUSDT USD-M perpetual",
                    currency_pair="XRP/USDT",
                    market_type="perpetual",
                    aggregation_window="1h",
                    model_eligible=True,
                    quality_status="verified",
                    limitations=limitations,
                )
            )
    if not records or latest_time is None:
        raise XRPIngestionError("Binance open-interest history contains no usable observations")
    return records, _iso(latest_time), True, ""


def _parse_binance_global_long_short_ratio(payload: Any, *, source_id: str, url: str, digest: str, captured: datetime):
    """Capture global account ratios without treating account counts as notional."""
    if not isinstance(payload, list) or not payload:
        raise XRPIngestionError("Binance global long/short history must be a non-empty array")
    captured_s = _iso(captured)
    records = []
    seen = set()
    previous_time = None
    latest_time = None
    limitations = [
        "Global long/short values are account-count ratios and fractions, not position size, notional exposure or trader capital.",
        "Single Binance USD-M XRPUSDT perpetual contract; endpoint history is limited to the latest 30 days and no-trade periods may be omitted.",
        "Historical rows are first known to this collector at captured_at_utc and cannot be used at earlier point-in-time origins.",
    ]
    for row in payload:
        if not isinstance(row, Mapping) or row.get("symbol") != "XRPUSDT":
            raise XRPIngestionError("Binance global long/short history symbol or row shape mismatch")
        event_time = _from_ms(row.get("timestamp"), "Binance global long/short timestamp")
        if event_time > captured:
            raise XRPIngestionError("Binance global long/short timestamp is later than capture time")
        event_s = _iso(event_time)
        if event_s in seen:
            raise XRPIngestionError("Binance global long/short history contains a duplicate timestamp")
        if previous_time is not None and event_time < previous_time:
            raise XRPIngestionError("Binance global long/short history is not in ascending event-time order")
        seen.add(event_s)
        previous_time = event_time
        latest_time = event_time if latest_time is None or event_time > latest_time else latest_time
        ratio = _number(row.get("longShortRatio"), "Binance longShortRatio", allow_zero=False)
        long_fraction = _number(row.get("longAccount"), "Binance longAccount", allow_zero=False)
        short_fraction = _number(row.get("shortAccount"), "Binance shortAccount", allow_zero=False)
        if long_fraction > 1 or short_fraction > 1 or abs((long_fraction + short_fraction) - 1.0) > 0.02:
            raise XRPIngestionError("Binance long/short account fractions must sum to one")
        implied_ratio = long_fraction / short_fraction
        ratio_consistent = math.isclose(ratio, implied_ratio, rel_tol=0.05, abs_tol=0.02)
        limitations_with_reconciliation = limitations + [
            "The exchange-reported ratio is preserved as reported; if it conflicts with the accompanying account fractions, only the ratio feature is excluded and the fractions remain separate. No corrected ratio is inferred."
        ]
        metrics = (
            (
                "xrp.perpetual.binance.1h.global_long_short_account_ratio",
                ratio,
                "ratio",
                ratio_consistent,
                "" if ratio_consistent else "reported_ratio_conflicts_with_account_fractions",
                "verified" if ratio_consistent else "unverified",
            ),
            ("xrp.perpetual.binance.1h.global_long_account_fraction", long_fraction, "fraction_of_accounts", True, "", "verified"),
            ("xrp.perpetual.binance.1h.global_short_account_fraction", short_fraction, "fraction_of_accounts", True, "", "verified"),
        )
        for feature_id, value, unit, feature_eligible, eligibility_reason, quality_status in metrics:
            records.append(
                _feature_record(
                    feature_id=feature_id,
                    value=value,
                    unit=unit,
                    event_time_utc=event_s,
                    source_data_as_of_utc=event_s,
                    captured_at_utc=captured_s,
                    source_id=source_id,
                    source_uri=url,
                    raw_sha256=digest,
                    independence_group="binance",
                    venue="Binance",
                    instrument="XRPUSDT USD-M perpetual",
                    currency_pair="XRP/USDT",
                    market_type="perpetual",
                    aggregation_window="1h",
                    model_eligible=feature_eligible,
                    eligibility_reason=eligibility_reason,
                    quality_status=quality_status,
                    limitations=limitations_with_reconciliation,
                )
            )
    if not records or latest_time is None:
        raise XRPIngestionError("Binance global long/short history contains no usable observations")
    return records, _iso(latest_time), True, ""


def _parse_xrpl_server_info(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    http_date: str | None = None,
):
    """Parse one node's validated-ledger status; cross-node agreement is checked separately."""
    config = XRPL_NODE_SOURCES.get(source_id)
    if config is None:
        raise XRPIngestionError("XRPL server-info source is not registered")
    if not isinstance(payload, Mapping) or not isinstance(payload.get("result"), Mapping):
        raise XRPIngestionError("XRPL server_info response shape mismatch")
    info = payload["result"].get("info")
    if not isinstance(info, Mapping):
        raise XRPIngestionError("XRPL server_info response has no info object")
    validated = info.get("validated_ledger")
    if not isinstance(validated, Mapping):
        return [], None, False, "validated_ledger_missing_from_public_node"

    sequence = validated.get("seq")
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence <= 0:
        raise XRPIngestionError("XRPL validated ledger sequence is invalid")
    ledger_hash = validated.get("hash")
    if not isinstance(ledger_hash, str) or not re.fullmatch(r"[0-9A-Fa-f]{64}", ledger_hash):
        raise XRPIngestionError("XRPL validated ledger hash is invalid")

    age = _number(validated.get("age"), "XRPL validated ledger age")
    base_fee = _number(validated.get("base_fee_xrp"), "XRPL base fee", allow_zero=False)
    reserve_base = _number(validated.get("reserve_base_xrp"), "XRPL base reserve", allow_zero=False)
    reserve_increment = _number(validated.get("reserve_inc_xrp"), "XRPL owner reserve increment", allow_zero=False)
    server_date = _from_http_date(http_date)
    if server_date is None:
        return [], None, False, "missing_or_invalid_http_date_for_xrpl_server_info"
    if server_date > captured + timedelta(seconds=60):
        raise XRPIngestionError("XRPL server HTTP Date is later than the capture clock")
    source_time = server_date
    if source_time > captured + timedelta(seconds=60):
        raise XRPIngestionError("XRPL server response time is later than the capture clock")
    fresh, freshness_reason, quality = _live_eligibility(source_time, captured, MAX_LIVE_AGE_SECONDS)
    if age > MAX_LIVE_AGE_SECONDS:
        eligible, reason, quality = False, "validated_ledger_age_exceeds_300_seconds", "stale"
    elif not fresh:
        eligible, reason = False, freshness_reason
    else:
        # Network server_info is an integrity/operations observation, not an
        # economic XRP feature. Agreement between nodes cannot make it model data.
        eligible, reason = False, "xrpl_node_state_is_integrity_only_not_an_economic_feature"
    event_s, captured_s = _iso(source_time), _iso(captured)
    limitations = [
        f"Public non-commercial XRPL node operated by {config['operator']}; source_id preserves operator identity.",
        "HTTP Date timestamps the server-info response to whole seconds; validated_ledger_age_seconds separately reports ledger lag. This is not the exact ledger close time and server/proxy clock skew may remain.",
        "Validated-ledger index, fee and reserve metrics are network state, not exchange volume, payment volume, XRP collateral or circulating supply.",
        "The two node operators report the same public ledger; their agreement is a node-integrity check, not independent economic evidence.",
    ]
    fields = (
        ("validated_ledger_index", float(sequence), "ledger_index"),
        ("validated_ledger_age_seconds", age, "seconds"),
        ("base_fee_xrp", base_fee, "XRP"),
        ("reserve_base_xrp", reserve_base, "XRP"),
        ("reserve_increment_xrp", reserve_increment, "XRP"),
    )
    records = [
        _feature_record(
            feature_id=f"xrp.network.xrpl.{name}",
            value=value,
            unit=unit,
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="xrpl_public_ledger",
            venue="XRPL",
            instrument="XRPL mainnet validated server state",
            currency_pair="XRP/network",
            market_type="network",
            model_eligible=eligible,
            eligibility_reason=reason,
            quality_status=quality,
            limitations=limitations,
        )
        for name, value, unit in fields
    ]
    return records, event_s, eligible, reason


def _reconcile_xrpl_node_records(
    records: list[dict[str, Any]],
    payloads: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Require two registered operators to report the same validated ledger before admission."""
    observations: dict[str, dict[str, Any]] = {}
    for source_id, config in XRPL_NODE_SOURCES.items():
        payload = payloads.get(source_id)
        if not isinstance(payload, Mapping):
            continue
        result = payload.get("result")
        info = result.get("info") if isinstance(result, Mapping) else None
        validated = info.get("validated_ledger") if isinstance(info, Mapping) else None
        if not isinstance(validated, Mapping):
            continue
        sequence = validated.get("seq")
        ledger_hash = validated.get("hash")
        if (
            isinstance(sequence, bool)
            or not isinstance(sequence, int)
            or sequence <= 0
            or not isinstance(ledger_hash, str)
            or not re.fullmatch(r"[0-9A-Fa-f]{64}", ledger_hash)
        ):
            continue
        observations[source_id] = {
            "operator": config["operator"],
            "ledger_index": sequence,
            "ledger_hash": ledger_hash.upper(),
        }

    identities = {(item["ledger_index"], item["ledger_hash"]) for item in observations.values()}
    if len(observations) == len(XRPL_NODE_SOURCES) and len(identities) == 1:
        status = "AGREED"
        reason = ""
    elif len(observations) == len(XRPL_NODE_SOURCES):
        status = "DISAGREEMENT"
        reason = "xrpl_public_nodes_report_different_validated_ledgers"
    else:
        status = "INSUFFICIENT_NODE_CONFIRMATION"
        reason = "xrpl_public_node_independent_confirmation_missing"

    node_records = []
    for record in records:
        source_ids = {
            source.get("source_id")
            for source in record.get("sources", [])
            if isinstance(source, Mapping)
        }
        if source_ids.intersection(XRPL_NODE_SOURCES):
            node_records.append(record)
            if status != "AGREED":
                record["model_eligible"] = False
                record["eligibility_reason"] = reason
                record["quality_status"] = "unverified"

    return {
        "status": status,
        "reason": reason,
        "required_source_count": len(XRPL_NODE_SOURCES),
        "observed_source_count": len(observations),
        "observed_source_ids": sorted(observations),
        "observations": observations,
        "integrity_check_only": True,
        "model_admission_allowed": False,
        "model_admission_reason": "xrpl_node_agreement_is_not_independent_economic_corroboration_or_a_model_feature",
    }


def _parse_coinbase_ticker(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    http_date: str | None = None,
):
    if not isinstance(payload, Mapping):
        raise XRPIngestionError("Coinbase ticker response must be an object")
    trade_time = _from_iso8601(payload.get("time"), "Coinbase ticker trade time")
    if trade_time > captured:
        raise XRPIngestionError("Coinbase ticker trade time is later than capture time")
    server_time = _from_http_date(http_date)
    trade_eligible, trade_reason, trade_quality = _live_eligibility(
        trade_time, captured, MAX_LIVE_AGE_SECONDS
    )
    quote_time = server_time or captured
    quote_eligible, quote_reason, quote_quality = (
        _live_eligibility(quote_time, captured, MAX_LIVE_AGE_SECONDS)
        if server_time is not None
        else (False, "missing_or_invalid_http_date_snapshot_time", "unverified")
    )
    price = _number(payload.get("price"), "Coinbase ticker price", allow_zero=False)
    size = _number(payload.get("size"), "Coinbase ticker size", allow_zero=False)
    bid = _number(payload.get("bid"), "Coinbase ticker bid", allow_zero=False)
    ask = _number(payload.get("ask"), "Coinbase ticker ask", allow_zero=False)
    volume = _number(payload.get("volume"), "Coinbase ticker 24h volume")
    if ask <= bid:
        raise XRPIngestionError("Coinbase ticker bid/ask is crossed or locked")
    trade_s, quote_s, captured_s = _iso(trade_time), _iso(quote_time), _iso(captured)
    mid = (bid + ask) / 2.0
    spread_bps = (ask - bid) / mid * 10000.0
    limitations = [
        "Single Coinbase Exchange XRP/USD spot venue; not consolidated liquidity.",
        "Ticker trade time timestamps the last trade; bid/ask snapshot time uses the HTTP Date response header.",
        "The HTTP Date header is server response time, not an exchange matching-engine sequence timestamp.",
    ]
    records = [
        _feature_record(
            feature_id="xrp.spot.coinbase.last_price",
            value=price,
            unit="USD/XRP",
            event_time_utc=trade_s,
            source_data_as_of_utc=trade_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="coinbase",
            venue="Coinbase",
            instrument="XRP-USD spot",
            currency_pair="XRP/USD",
            market_type="spot",
            model_eligible=trade_eligible,
            eligibility_reason=trade_reason,
            quality_status=trade_quality,
            limitations=limitations,
        ),
        _feature_record(
            feature_id="xrp.spot.coinbase.last_trade_size",
            value=size,
            unit="XRP",
            event_time_utc=trade_s,
            source_data_as_of_utc=trade_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="coinbase",
            venue="Coinbase",
            instrument="XRP-USD spot",
            currency_pair="XRP/USD",
            market_type="spot",
            model_eligible=trade_eligible,
            eligibility_reason=trade_reason,
            quality_status=trade_quality,
            limitations=limitations,
        ),
    ]
    for name, value, unit in (
        ("best_bid", bid, "USD/XRP"),
        ("best_ask", ask, "USD/XRP"),
        ("mid_price", mid, "USD/XRP"),
        ("spread_bps", spread_bps, "bps"),
        ("base_volume_24h", volume, "XRP/24h"),
    ):
        records.append(
            _feature_record(
                feature_id=f"xrp.spot.coinbase.{name}",
                value=value,
                unit=unit,
                event_time_utc=quote_s,
                source_data_as_of_utc=quote_s,
                captured_at_utc=captured_s,
                source_id=source_id,
                source_uri=url,
                raw_sha256=digest,
                independence_group="coinbase",
                venue="Coinbase",
                instrument="XRP-USD spot",
                currency_pair="XRP/USD",
                market_type="spot",
                aggregation_window="24h" if name == "base_volume_24h" else "",
                model_eligible=quote_eligible,
                eligibility_reason=quote_reason,
                quality_status=quote_quality,
                limitations=limitations,
            )
        )
    source_time = max(trade_time, server_time) if server_time is not None else trade_time
    source_eligible = trade_eligible or quote_eligible
    source_reason = "" if source_eligible else "coinbase_ticker_has_no_fresh_timestamp"
    return records, _iso(source_time), source_eligible, source_reason


def _parse_coinbase_candles(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    page_start_utc: str | None = None,
    page_end_utc: str | None = None,
):
    if not isinstance(payload, list):
        raise XRPIngestionError("Coinbase candle response must be an array")
    if (page_start_utc is None) != (page_end_utc is None):
        raise XRPIngestionError("Coinbase backfill page requires both start and end boundaries")
    page_start = _from_iso8601(page_start_utc, "Coinbase backfill page start") if page_start_utc is not None else None
    page_end = _from_iso8601(page_end_utc, "Coinbase backfill page end") if page_end_utc is not None else None
    if page_start is not None and page_end is not None and page_start >= page_end:
        raise XRPIngestionError("Coinbase backfill page start must precede its end")
    if not payload and page_start is None:
        raise XRPIngestionError("Coinbase candle response must be a non-empty array")

    captured_s = _iso(captured)
    records = []
    latest_close = None
    incomplete = 0
    seen_open_times = set()
    in_range_rows = []
    limitations = [
        "Historical Coinbase candles were first observed at this capture time; they are not known at historical event times.",
        "The public Coinbase endpoint returns at most 300 candles per request; extended history is acquired only by an explicit manual backfill.",
        "Coinbase omits intervals with no ticks; missing hours are not synthesized as zero-volume candles.",
    ]
    metrics = (
        (1, "low_price", "USD/XRP"),
        (2, "high_price", "USD/XRP"),
        (3, "open_price", "USD/XRP"),
        (4, "close_price", "USD/XRP"),
        (5, "base_volume", "XRP"),
    )
    for row in payload:
        if not isinstance(row, list) or len(row) < 6:
            raise XRPIngestionError("Coinbase candle row does not match the documented schema")
        open_time = _from_seconds(row[0], "Coinbase candle open time")
        if page_start is not None and int(open_time.timestamp()) % COINBASE_CANDLE_GRANULARITY_SECONDS != 0:
            raise XRPIngestionError("Coinbase backfill candle open time is not aligned to its hourly granularity")
        if page_start is not None and page_end is not None and (open_time < page_start or open_time >= page_end):
            continue
        if open_time in seen_open_times:
            raise XRPIngestionError("Coinbase candle response contains a duplicate timestamp")
        seen_open_times.add(open_time)
        in_range_rows.append((open_time, row))

    for open_time, row in sorted(in_range_rows, key=lambda item: item[0]):
        close_time = open_time + timedelta(seconds=COINBASE_CANDLE_GRANULARITY_SECONDS)
        if close_time > captured:
            incomplete += 1
            continue
        open_s, close_s = _iso(open_time), _iso(close_time)
        latest_close = close_s if latest_close is None or close_s > latest_close else latest_close
        for index, name, unit in metrics:
            value = _number(
                row[index],
                f"Coinbase candle {name}",
                allow_zero=name == "base_volume",
            )
            records.append(
                _feature_record(
                    feature_id=f"xrp.spot.coinbase.1h.{name}",
                    value=value,
                    unit=unit,
                    event_time_utc=open_s,
                    source_data_as_of_utc=close_s,
                    captured_at_utc=captured_s,
                    source_id=source_id,
                    source_uri=url,
                    raw_sha256=digest,
                    independence_group="coinbase",
                    venue="Coinbase",
                    instrument="XRP-USD spot",
                    currency_pair="XRP/USD",
                    market_type="spot",
                    aggregation_window="1h",
                    limitations=limitations,
                )
            )
    if not records:
        if page_start is not None:
            return [], None, False, "coinbase_backfill_page_has_no_in_range_completed_candles"
        raise XRPIngestionError("Coinbase candle response contains no completed hourly candles")
    reason = f"incomplete_current_candles_skipped:{incomplete}" if incomplete else ""
    return records, latest_close, True, reason


def _coinbase_candle_backfill_ranges(oldest_open: datetime, days: int) -> list[tuple[datetime, datetime]]:
    """Build contiguous, non-overlapping Coinbase hourly windows of at most 300 candles."""
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_COINBASE_BACKFILL_DAYS:
        raise XRPIngestionError(f"Coinbase backfill days must be an integer from 1 to {MAX_COINBASE_BACKFILL_DAYS}")
    if not isinstance(oldest_open, datetime) or oldest_open.tzinfo is None or oldest_open.utcoffset() is None:
        raise XRPIngestionError("Coinbase backfill boundary must be timezone-aware")
    end = oldest_open.astimezone(timezone.utc)
    if end.minute or end.second or end.microsecond:
        raise XRPIngestionError("Coinbase backfill boundary must align to the hourly candle granularity")
    start = end - timedelta(days=days)
    ranges = []
    cursor = start
    page_width = timedelta(hours=COINBASE_CANDLES_PER_REQUEST)
    while cursor < end:
        page_end = min(cursor + page_width, end)
        ranges.append((cursor, page_end))
        cursor = page_end
    if not ranges or len(ranges) > MAX_COINBASE_BACKFILL_PAGES:
        raise XRPIngestionError("Coinbase backfill page count exceeds its bounded limit")
    return ranges


def _coinbase_candle_page_url(start: datetime, end: datetime) -> str:
    base_url = dict(ENDPOINTS)["coinbase_spot_candles"]
    parts = urlsplit(base_url)
    query = urlencode(
        {
            "granularity": str(COINBASE_CANDLE_GRANULARITY_SECONDS),
            "start": _iso(start),
            "end": _iso(end),
        }
    )
    return f"{parts.scheme}://{parts.netloc}{parts.path}?{query}"

def _apply_orderbook_band_coverage_gate(
    records: list[dict[str, Any]],
    bids: list[Any],
    asks: list[Any],
    mid: float,
) -> list[dict[str, Any]]:
    """Exclude depth features when the captured side does not reach its named band."""
    if not bids or not asks or not math.isfinite(mid) or mid <= 0:
        raise XRPIngestionError("order-book band coverage requires non-empty sides and a positive midpoint")
    bid_edge = min(float(level[0]) for level in bids)
    ask_edge = max(float(level[0]) for level in asks)
    for record in records:
        feature_id = record.get("feature_id")
        match = re.search(r"\.(bid_depth|ask_depth|depth_imbalance)_(\d+)bps$", str(feature_id or ""))
        if match is None or record.get("model_eligible") is not True:
            continue
        feature_side, band_text = match.groups()
        band = int(band_text)
        lower_boundary = mid * (1 - band / 10000.0)
        upper_boundary = mid * (1 + band / 10000.0)
        bid_complete = bid_edge <= lower_boundary
        ask_complete = ask_edge >= upper_boundary
        missing_sides = []
        if feature_side in {"bid_depth", "depth_imbalance"} and not bid_complete:
            missing_sides.append("bid")
        if feature_side in {"ask_depth", "depth_imbalance"} and not ask_complete:
            missing_sides.append("ask")
        if not missing_sides:
            continue
        record["model_eligible"] = False
        record["eligibility_reason"] = "orderbook_band_incomplete_coverage"
        record["quality_status"] = "unverified"
        limitations = record.get("limitations")
        if not isinstance(limitations, list):
            limitations = [] if limitations is None else [str(limitations)]
        record["limitations"] = [
            *limitations,
            (
                f"Captured {', '.join(missing_sides)} side does not reach the ±{band} bp boundary "
                f"(bid edge {((mid - bid_edge) / mid * 10000.0):.2f} bp, "
                f"ask edge {((ask_edge - mid) / mid * 10000.0):.2f} bp); "
                "the displayed depth is truncated and excluded from model use."
            ),
        ]
    return records


def _parse_rest_depth_snapshot(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    http_date: str | None,
    venue: str,
    instrument: str,
    currency_pair: str,
    quote_unit: str,
    feature_prefix: str,
    sequence_field: str,
    sequence_minimum: int,
):
    """Parse a timestamped REST L2 snapshot without claiming WebSocket continuity."""
    if not isinstance(payload, Mapping):
        raise XRPIngestionError(f"{venue} order-book response must be an object")
    sequence = payload.get(sequence_field)
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < sequence_minimum:
        raise XRPIngestionError(f"{venue} order-book sequence is invalid")
    bids_raw, asks_raw = payload.get("bids"), payload.get("asks")
    if not isinstance(bids_raw, list) or not bids_raw or not isinstance(asks_raw, list) or not asks_raw:
        raise XRPIngestionError(f"{venue} order book must contain non-empty bids and asks")

    def parse_levels(rows: list[Any], side: str) -> list[tuple[float, float]]:
        levels = []
        for row in rows:
            if not isinstance(row, list) or len(row) < 2:
                raise XRPIngestionError(f"{venue} {side} level schema mismatch")
            price = _number(row[0], f"{venue} {side} price", allow_zero=False)
            quantity = _number(row[1], f"{venue} {side} quantity", allow_zero=False)
            levels.append((price, quantity))
        return levels

    bids, asks = parse_levels(bids_raw, "bid"), parse_levels(asks_raw, "ask")
    if any(bids[i][0] < bids[i + 1][0] for i in range(len(bids) - 1)):
        raise XRPIngestionError(f"{venue} bid levels are not sorted in descending price order")
    if any(asks[i][0] > asks[i + 1][0] for i in range(len(asks) - 1)):
        raise XRPIngestionError(f"{venue} ask levels are not sorted in ascending price order")
    best_bid, best_ask = bids[0][0], asks[0][0]
    if best_ask <= best_bid:
        raise XRPIngestionError(f"{venue} order book is crossed or locked")

    source_time = _from_http_date(http_date)
    if source_time is None:
        source_time = captured
        eligible, reason, quality = False, "missing_or_invalid_http_date_snapshot_time", "unverified"
    else:
        if source_time > captured:
            raise XRPIngestionError(f"{venue} HTTP Date is later than capture time")
        eligible, reason, quality = _live_eligibility(source_time, captured, MAX_ORDERBOOK_AGE_SECONDS)

    event_s, captured_s = _iso(source_time), _iso(captured)
    mid = (best_bid + best_ask) / 2.0
    spread_bps = (best_ask - best_bid) / mid * 10000.0
    features = [
        ("best_bid", best_bid, f"{quote_unit}/XRP"),
        ("best_ask", best_ask, f"{quote_unit}/XRP"),
        ("mid_price", mid, f"{quote_unit}/XRP"),
        ("spread_bps", spread_bps, "bps"),
    ]
    for band in (10, 50, 100):
        bid_depth = sum(price * quantity for price, quantity in bids if price >= mid * (1 - band / 10000.0))
        ask_depth = sum(price * quantity for price, quantity in asks if price <= mid * (1 + band / 10000.0))
        total = bid_depth + ask_depth
        imbalance = (bid_depth - ask_depth) / total if total > 0 else 0.0
        features.extend([
            (f"bid_depth_{band}bps", bid_depth, quote_unit),
            (f"ask_depth_{band}bps", ask_depth, quote_unit),
            (f"depth_imbalance_{band}bps", imbalance, "ratio"),
        ])

    limitations = [
        f"Single {venue} {instrument} REST order-book snapshot; not global or consolidated liquidity.",
        f"{venue} {sequence_field} is retained in the raw receipt, but no WebSocket sequence bridge is maintained; this is a point-in-time snapshot, not continuous book reconstruction.",
        f"HTTP Date is a server response timestamp, not an exchange matching-engine timestamp; {quote_unit} depth is not converted to USD where applicable.",
    ]
    records = [
        _feature_record(
            feature_id=f"xrp.spot.{feature_prefix}.orderbook.{name}",
            value=value,
            unit=unit,
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group=feature_prefix,
            venue=venue,
            instrument=instrument,
            currency_pair=currency_pair,
            market_type="spot",
            model_eligible=eligible,
            eligibility_reason=reason,
            quality_status=quality,
            limitations=limitations,
        )
        for name, value, unit in features
    ]
    _apply_orderbook_band_coverage_gate(records, bids, asks, mid)
    return records, event_s, eligible, reason


def _parse_coinbase_book(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    http_date: str | None = None,
):
    return _parse_rest_depth_snapshot(
        payload,
        source_id=source_id,
        url=url,
        digest=digest,
        captured=captured,
        http_date=http_date,
        venue="Coinbase",
        instrument="XRP-USD spot",
        currency_pair="XRP/USD",
        quote_unit="USD",
        feature_prefix="coinbase",
        sequence_field="sequence",
        sequence_minimum=1,
    )







def _bitbank_data(payload: Any, source_name: str) -> Mapping[str, Any]:
    if (
        not isinstance(payload, Mapping)
        or payload.get("success") != 1
        or not isinstance(payload.get("data"), Mapping)
    ):
        raise XRPIngestionError(f"Bitbank {source_name} response shape or success code mismatch")
    return payload["data"]


def _bitbank_circuit_context(
    payload: Any,
    captured: datetime,
) -> tuple[str | None, datetime | None, bool, str]:
    if not isinstance(payload, Mapping):
        return None, None, False, "missing_bitbank_circuit_break_state"
    try:
        data = _bitbank_data(payload, "circuit-break context")
        mode = data.get("mode")
        if mode not in BITBANK_CIRCUIT_MODES:
            raise XRPIngestionError("Bitbank circuit-break mode is unknown")
        source_time = _from_ms(data.get("timestamp"), "Bitbank circuit-break timestamp")
        if source_time > captured:
            raise XRPIngestionError("Bitbank circuit-break timestamp is later than capture time")
        estimated = data.get("estimated_itayose_price")
        if estimated is not None:
            _number(estimated, "Bitbank estimated itayose price", allow_zero=False)
        if mode == "NONE" and estimated is not None:
            raise XRPIngestionError("Bitbank NONE circuit mode cannot carry an estimated itayose price")
        eligible, reason, _quality = _live_eligibility(source_time, captured, MAX_LIVE_AGE_SECONDS)
        return mode, source_time, eligible, reason
    except XRPIngestionError:
        return None, None, False, "missing_or_invalid_bitbank_circuit_break_state"


def _parse_bitbank_circuit_break(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    http_date: str | None = None,
):
    data = _bitbank_data(payload, "circuit-break info")
    mode = data.get("mode")
    if mode not in BITBANK_CIRCUIT_MODES:
        raise XRPIngestionError("Bitbank circuit-break mode is unknown")
    source_time = _from_ms(data.get("timestamp"), "Bitbank circuit-break timestamp")
    if source_time > captured:
        raise XRPIngestionError("Bitbank circuit-break timestamp is later than capture time")
    estimated = data.get("estimated_itayose_price")
    if estimated is not None:
        _number(estimated, "Bitbank estimated itayose price", allow_zero=False)
    if mode == "NONE" and estimated is not None:
        raise XRPIngestionError("Bitbank NONE circuit mode cannot carry an estimated itayose price")
    return [], _iso(source_time), False, "market_state_context_only_not_numeric_feature"


def _parse_bitbank_ticker(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    circuit_break_info: Any = None,
    http_date: str | None = None,
):
    data = _bitbank_data(payload, "XRP/JPY ticker")
    source_time = _from_ms(data.get("timestamp"), "Bitbank ticker timestamp")
    if source_time > captured:
        raise XRPIngestionError("Bitbank ticker timestamp is later than capture time")
    fresh, stale_reason, stale_quality = _live_eligibility(
        source_time, captured, MAX_LIVE_AGE_SECONDS
    )
    mode, mode_time, mode_fresh, mode_reason = _bitbank_circuit_context(
        circuit_break_info, captured
    )
    mode_synchronized = (
        mode_time is not None
        and abs((source_time - mode_time).total_seconds()) <= 60
    )
    continuous = mode == "NONE" and mode_fresh and mode_synchronized
    bid = _number(data.get("buy"), "Bitbank ticker best bid", allow_zero=False)
    ask = _number(data.get("sell"), "Bitbank ticker best ask", allow_zero=False)
    quote_valid = ask > bid
    quote_eligible = fresh and continuous and quote_valid
    if not fresh:
        quote_reason = stale_reason
    elif not mode_synchronized or not mode_fresh or mode is None:
        quote_reason = "bitbank_circuit_break_state_missing_stale_or_unsynchronized"
    elif mode != "NONE":
        quote_reason = f"bitbank_market_mode_{mode.lower()}_not_continuous"
    elif not quote_valid:
        quote_reason = "bitbank_ticker_quote_crossed_or_locked"
    else:
        quote_reason = ""
    event_s, captured_s = _iso(source_time), _iso(captured)
    mid = (bid + ask) / 2.0
    spread_bps = (ask - bid) / mid * 10000.0
    limitations = [
        "Single Bitbank XRP/JPY spot venue; JPY is not converted to USD or USDT.",
        "Bitbank ticker timestamp is the ticker update time, not an individual last-trade execution timestamp.",
        "Bitbank documents that sell may be less than or equal to buy outside continuous trading mode; quote features require a synchronized NONE circuit-break state and a positive spread.",
        "24-hour ticker aggregates are not consolidated exchange flows.",
    ]
    last_price = _number(data.get("last"), "Bitbank ticker last price", allow_zero=False)
    volume = _number(data.get("vol"), "Bitbank ticker 24h volume", allow_zero=True)
    high = _number(data.get("high"), "Bitbank ticker 24h high", allow_zero=False)
    low = _number(data.get("low"), "Bitbank ticker 24h low", allow_zero=False)
    open_price = _number(data.get("open"), "Bitbank ticker 24h open", allow_zero=False)
    metrics = [
        ("last_price_snapshot", last_price, "JPY/XRP", False, "ticker_snapshot_not_trade_event"),
        ("base_volume_24h", volume, "XRP/24h", fresh, stale_reason),
        ("high_24h", high, "JPY/XRP", fresh, stale_reason),
        ("low_24h", low, "JPY/XRP", fresh, stale_reason),
        ("open_24h", open_price, "JPY/XRP", fresh, stale_reason),
        ("best_bid", bid, "JPY/XRP", quote_eligible, quote_reason),
        ("best_ask", ask, "JPY/XRP", quote_eligible, quote_reason),
        ("mid_price", mid, "JPY/XRP", quote_eligible, quote_reason),
        ("spread_bps", spread_bps, "bps", quote_eligible, quote_reason),
    ]
    records = []
    for name, value, unit, eligible, reason in metrics:
        quality = "verified" if eligible else ("stale" if not fresh else "unverified")
        records.append(
            _feature_record(
                feature_id=f"xrp.spot.bitbank.{name}",
                value=value,
                unit=unit,
                event_time_utc=event_s,
                source_data_as_of_utc=event_s,
                captured_at_utc=captured_s,
                source_id=source_id,
                source_uri=url,
                raw_sha256=digest,
                independence_group="bitbank",
                venue="Bitbank",
                instrument="XRP/JPY spot",
                currency_pair="XRP/JPY",
                market_type="spot",
                aggregation_window="24h" if name.endswith("_24h") else "",
                model_eligible=eligible,
                eligibility_reason=reason,
                quality_status=quality,
                limitations=limitations,
            )
        )
    # The last field is the latest executed price, but the ticker's timestamp is
    # only a ticker-update time. Keep it visible as a snapshot and fail it closed
    # as a trade-event feature until a trade-time source is used.
    return records, event_s, fresh, stale_reason


def _parse_bitbank_depth(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    circuit_break_info: Any = None,
    http_date: str | None = None,
):
    data = _bitbank_data(payload, "XRP/JPY order book")
    source_time = _from_ms(data.get("timestamp"), "Bitbank order-book timestamp")
    if source_time > captured:
        raise XRPIngestionError("Bitbank order-book timestamp is later than capture time")
    fresh, stale_reason, _quality = _live_eligibility(
        source_time, captured, MAX_ORDERBOOK_AGE_SECONDS
    )
    mode, mode_time, mode_fresh, mode_reason = _bitbank_circuit_context(
        circuit_break_info, captured
    )
    mode_synchronized = (
        mode_time is not None
        and abs((source_time - mode_time).total_seconds()) <= 60
    )
    continuous = mode == "NONE" and mode_fresh and mode_synchronized
    bids_raw, asks_raw = data.get("bids"), data.get("asks")
    if (
        not isinstance(bids_raw, list)
        or not bids_raw
        or len(bids_raw) > 400
        or not isinstance(asks_raw, list)
        or not asks_raw
        or len(asks_raw) > 400
    ):
        raise XRPIngestionError("Bitbank order book must contain 1–400 bids and asks")
    def parse_levels(rows: list[Any], side: str) -> list[tuple[float, float]]:
        levels = []
        for row in rows:
            if not isinstance(row, list) or len(row) < 2:
                raise XRPIngestionError(f"Bitbank {side} level schema mismatch")
            price = _number(row[0], f"Bitbank {side} price", allow_zero=False)
            quantity = _number(row[1], f"Bitbank {side} quantity", allow_zero=False)
            levels.append((price, quantity))
        return levels
    bids, asks = parse_levels(bids_raw, "bid"), parse_levels(asks_raw, "ask")
    best_bid = max(price for price, _quantity in bids)
    best_ask = min(price for price, _quantity in asks)
    book_valid = best_ask > best_bid
    if mode == "NONE" and not book_valid:
        raise XRPIngestionError("Bitbank continuous order book is crossed or locked")
    eligible = fresh and continuous and book_valid
    if not fresh:
        reason = stale_reason
    elif not mode_synchronized or not mode_fresh or mode is None:
        reason = "bitbank_circuit_break_state_missing_stale_or_unsynchronized"
    elif mode != "NONE":
        reason = f"bitbank_market_mode_{mode.lower()}_not_continuous"
    elif not book_valid:
        reason = "bitbank_order_book_crossed_or_locked"
    else:
        reason = ""
    mid = (best_bid + best_ask) / 2.0
    spread_bps = (best_ask - best_bid) / mid * 10000.0
    features = [
        ("best_bid", best_bid, "JPY/XRP"),
        ("best_ask", best_ask, "JPY/XRP"),
        ("mid_price", mid, "JPY/XRP"),
        ("spread_bps", spread_bps, "bps"),
    ]
    for band in (10, 50, 100):
        bid_depth = sum(
            price * quantity for price, quantity in bids
            if price >= mid * (1 - band / 10000.0)
        )
        ask_depth = sum(
            price * quantity for price, quantity in asks
            if price <= mid * (1 + band / 10000.0)
        )
        total = bid_depth + ask_depth
        imbalance = (bid_depth - ask_depth) / total if total > 0 else 0.0
        features.extend([
            (f"bid_depth_{band}bps", bid_depth, "JPY"),
            (f"ask_depth_{band}bps", ask_depth, "JPY"),
            (f"depth_imbalance_{band}bps", imbalance, "ratio"),
        ])
    limitations = [
        "Single Bitbank XRP/JPY spot order-book snapshot; not global or consolidated liquidity.",
        "Depth is denominated in JPY and is not converted to USD or USDT.",
        "Bitbank documents that circuit-break books may be centered on an estimated auction price and may cross; depth is admitted only in synchronized NONE mode.",
        "Sequence IDs are retained in the raw receipt but no sequence bridge or continuity claim is made.",
        "asks_over, bids_under, asks_under, bids_over, ask_market and bid_market are retained in raw data but not included in the depth sums.",
    ]
    event_s, captured_s = _iso(source_time), _iso(captured)
    records = [
        _feature_record(
            feature_id=f"xrp.spot.bitbank.orderbook.{name}",
            value=value,
            unit=unit,
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="bitbank",
            venue="Bitbank",
            instrument="XRP/JPY spot",
            currency_pair="XRP/JPY",
            market_type="spot",
            model_eligible=eligible,
            eligibility_reason=reason,
            quality_status="verified" if eligible else ("stale" if not fresh else "unverified"),
            limitations=limitations,
        )
        for name, value, unit in features
    ]
    # Preserve the provider sequence id in the raw receipt; it is not treated as
    # a complete sequence bridge because Bitbank says it is not always consecutive.
    _apply_orderbook_band_coverage_gate(records, bids, asks, mid)
    return records, event_s, fresh, stale_reason


def _parse_bitbank_transactions(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    http_date: str | None = None,
):
    data = _bitbank_data(payload, "XRP/JPY transactions")
    rows = data.get("transactions")
    if not isinstance(rows, list) or len(rows) > 60:
        raise XRPIngestionError("Bitbank latest-transactions response must contain at most 60 rows")
    if not rows:
        return [], None, False, "no_recent_transactions_raw_only"
    parsed = []
    seen_ids = set()
    for row in rows:
        if not isinstance(row, Mapping):
            raise XRPIngestionError("Bitbank transaction row must be an object")
        transaction_id = row.get("transaction_id")
        if isinstance(transaction_id, bool):
            raise XRPIngestionError("Bitbank transaction id must be a positive integer")
        try:
            transaction_id = int(transaction_id)
        except (TypeError, ValueError, OverflowError):
            raise XRPIngestionError("Bitbank transaction id must be a positive integer") from None
        if transaction_id <= 0 or transaction_id in seen_ids:
            raise XRPIngestionError("Bitbank transaction ids must be positive and unique")
        seen_ids.add(transaction_id)
        side = row.get("side")
        if side not in {"buy", "sell"}:
            raise XRPIngestionError("Bitbank transaction taker side must be buy or sell")
        price = _number(row.get("price"), "Bitbank transaction price", allow_zero=False)
        amount = _number(row.get("amount"), "Bitbank transaction amount", allow_zero=False)
        executed = _from_ms(row.get("executed_at"), "Bitbank transaction executed_at")
        if executed > captured:
            raise XRPIngestionError("Bitbank transaction executed_at is later than capture time")
        parsed.append((transaction_id, side, price, amount, executed))
    parsed.sort(key=lambda item: (item[4], item[0]))
    captured_s = _iso(captured)
    limitations = [
        "Bitbank public endpoint returns only the latest 60 transactions when no date is supplied.",
        "Snapshots overlap; transaction ids are appended to record ids so repeated trades can be deduplicated.",
        "The latest-60 sample is not a fixed-duration or complete 24-hour exchange-flow measure.",
        "Trade events are known to this collector only at captured_at_utc; they are never backdated into earlier point-in-time cutoffs.",
        "Taker side is the exchange-reported transaction side; buy is positive and sell is negative for signed-flow features.",
    ]
    records = []
    for transaction_id, side, price, amount, executed in parsed:
        event_s = _iso(executed)
        signed_amount = amount if side == "buy" else -amount
        notional = price * amount
        signed_notional = notional if side == "buy" else -notional
        features = [
            ("price", price, "JPY/XRP"),
            ("amount", amount, "XRP"),
            ("signed_amount", signed_amount, "XRP"),
            ("notional", notional, "JPY"),
            ("signed_notional", signed_notional, "JPY"),
            ("side_is_buy", 1.0 if side == "buy" else 0.0, "ratio"),
        ]
        for name, value, unit in features:
            record = _feature_record(
                feature_id=f"xrp.spot.bitbank.trade.{name}",
                value=value,
                unit=unit,
                event_time_utc=event_s,
                source_data_as_of_utc=event_s,
                captured_at_utc=captured_s,
                source_id=source_id,
                source_uri=url,
                raw_sha256=digest,
                independence_group="bitbank",
                venue="Bitbank",
                instrument=f"XRP/JPY spot trade {transaction_id}",
                currency_pair="XRP/JPY",
                market_type="spot",
                model_eligible=False,
                eligibility_reason="latest_60_trade_sample_incomplete_coverage",
                quality_status="unverified",
                limitations=limitations,
            )
            record["record_id"] = f"{record['record_id']}:{transaction_id}"
            record["transaction_id"] = transaction_id
            record["taker_side"] = side
            records.append(record)
    return (
        records,
        _iso(max(item[4] for item in parsed)),
        False,
        "latest_60_trade_sample_incomplete_coverage",
    )


def _bitbank_transactions_research_summary(payload: Any) -> dict[str, Any] | None:
    data = _bitbank_data(payload, "XRP/JPY transactions summary")
    rows = data.get("transactions")
    if not isinstance(rows, list) or not rows:
        return None
    parsed = []
    for row in rows:
        side = row["side"]
        price = float(row["price"])
        amount = float(row["amount"])
        executed = _from_ms(row["executed_at"], "Bitbank transaction executed_at")
        parsed.append((side, price, amount, executed))
    earliest = min(item[3] for item in parsed)
    latest = max(item[3] for item in parsed)
    buy_amount = sum(item[2] for item in parsed if item[0] == "buy")
    sell_amount = sum(item[2] for item in parsed if item[0] == "sell")
    buy_notional = sum(item[1] * item[2] for item in parsed if item[0] == "buy")
    sell_notional = sum(item[1] * item[2] for item in parsed if item[0] == "sell")
    return {
        "observation_type": "bitbank_latest_60_trade_sample",
        "currency_pair": "XRP/JPY",
        "window_kind": "latest_60_trades_variable_duration",
        "trade_count": len(parsed),
        "first_trade_at_utc": _iso(earliest),
        "last_trade_at_utc": _iso(latest),
        "sample_window_seconds": (latest - earliest).total_seconds(),
        "buy_taker_volume_xrp": round(buy_amount, 12),
        "sell_taker_volume_xrp": round(sell_amount, 12),
        "net_taker_flow_xrp": round(buy_amount - sell_amount, 12),
        "buy_taker_notional_jpy": round(buy_notional, 8),
        "sell_taker_notional_jpy": round(sell_notional, 8),
        "net_taker_flow_jpy": round(buy_notional - sell_notional, 8),
        "model_eligible": False,
        "reason": "Variable latest-60-trade window; not a fixed-duration or complete 24-hour flow metric.",
    }



def _parse_bitstamp_ticker(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    http_date: str | None = None,
):
    """Parse the public Bitstamp XRP/USD ticker using its provider timestamp."""
    if url != "https://www.bitstamp.net/api/v2/ticker/xrpusd/":
        raise XRPIngestionError("Bitstamp ticker endpoint URL mismatch")
    if not isinstance(payload, Mapping):
        raise XRPIngestionError("Bitstamp ticker response must be an object")
    market_type = payload.get("market_type")
    if market_type is not None and str(market_type).upper() != "SPOT":
        raise XRPIngestionError("Bitstamp ticker market type is not spot")
    for field in ("pair", "market"):
        identity = payload.get(field)
        if identity is not None and str(identity).replace(" ", "").upper() not in {"XRP/USD", "XRPUSD"}:
            raise XRPIngestionError(f"Bitstamp ticker {field} identity mismatch")

    source_time = _from_seconds(payload.get("timestamp"), "Bitstamp ticker timestamp")
    if source_time > captured:
        raise XRPIngestionError("Bitstamp ticker timestamp is later than capture time")
    eligible, reason, quality = _live_eligibility(source_time, captured, MAX_LIVE_AGE_SECONDS)

    last = _number(payload.get("last"), "Bitstamp ticker last", allow_zero=False)
    bid = _number(payload.get("bid"), "Bitstamp ticker bid", allow_zero=False)
    ask = _number(payload.get("ask"), "Bitstamp ticker ask", allow_zero=False)
    high = _number(payload.get("high"), "Bitstamp ticker high", allow_zero=False)
    low = _number(payload.get("low"), "Bitstamp ticker low", allow_zero=False)
    if ask <= bid:
        raise XRPIngestionError("Bitstamp ticker bid/ask is crossed or locked")
    if high < low or not low <= last <= high:
        raise XRPIngestionError("Bitstamp ticker last/high/low relationship is invalid")

    mid = (bid + ask) / 2.0
    spread_bps = (ask - bid) / mid * 10000.0
    captured_s, event_s = _iso(captured), _iso(source_time)
    fields = [
        ("last_price", last, "USD/XRP"),
        ("best_bid", bid, "USD/XRP"),
        ("best_ask", ask, "USD/XRP"),
        ("mid_price", mid, "USD/XRP"),
        ("spread_bps", spread_bps, "bps"),
        ("high_24h", high, "USD/XRP"),
        ("low_24h", low, "USD/XRP"),
        ("open_price", _number(payload.get("open"), "Bitstamp ticker open", allow_zero=False), "USD/XRP"),
        ("open_24h", _number(payload.get("open_24"), "Bitstamp ticker open_24", allow_zero=False), "USD/XRP"),
        ("vwap_24h", _number(payload.get("vwap"), "Bitstamp ticker vwap", allow_zero=False), "USD/XRP"),
        ("base_volume_24h", _number(payload.get("volume"), "Bitstamp ticker volume", allow_zero=True), "XRP/24h"),
        ("percent_change_24h", _signed_number(payload.get("percent_change_24"), "Bitstamp ticker percent_change_24"), "percent"),
    ]
    limitations = [
        "Single Bitstamp XRP/USD spot ticker; not consolidated or global spot liquidity.",
        "The provider timestamp is treated as a ticker snapshot time, not an independently verified last-trade execution timestamp.",
        "The reported 24-hour base volume and VWAP are venue-specific and are not cross-venue totals.",
    ]
    records = [
        _feature_record(
            feature_id=f"xrp.spot.bitstamp.{name}",
            value=value,
            unit=unit,
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="bitstamp",
            venue="Bitstamp",
            instrument="XRP/USD spot",
            currency_pair="XRP/USD",
            market_type="spot",
            model_eligible=eligible,
            eligibility_reason=reason,
            quality_status=quality,
            limitations=limitations,
        )
        for name, value, unit in fields
    ]
    return records, event_s, eligible, reason


def _parse_bitstamp_depth(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    http_date: str | None = None,
):
    """Parse a timestamped, price-grouped Bitstamp XRP/USD order-book snapshot."""
    if url != "https://www.bitstamp.net/api/v2/order_book/xrpusd/?group=1":
        raise XRPIngestionError("Bitstamp order-book endpoint URL mismatch")
    if not isinstance(payload, Mapping):
        raise XRPIngestionError("Bitstamp order book response must be an object")
    try:
        coarse_seconds = int(payload.get("timestamp"))
        microseconds = int(payload.get("microtimestamp"))
    except (TypeError, ValueError, OverflowError):
        raise XRPIngestionError("Bitstamp order-book timestamps must be integer epoch values") from None
    if isinstance(payload.get("timestamp"), bool) or isinstance(payload.get("microtimestamp"), bool):
        raise XRPIngestionError("Bitstamp order-book timestamps must be integer epoch values")
    if coarse_seconds <= 0 or microseconds <= 0:
        raise XRPIngestionError("Bitstamp order-book timestamps must be positive")
    if microseconds // 1_000_000 != coarse_seconds:
        raise XRPIngestionError("Bitstamp order-book timestamps disagree: timestamp and microtimestamp differ")
    try:
        source_time = datetime.fromtimestamp(
            microseconds // 1_000_000, tz=timezone.utc
        ).replace(microsecond=microseconds % 1_000_000)
    except (OverflowError, OSError, ValueError):
        raise XRPIngestionError("Bitstamp order-book microtimestamp is outside the supported range") from None
    if source_time > captured:
        raise XRPIngestionError("Bitstamp order-book timestamp is later than capture time")
    eligible, reason, quality = _live_eligibility(
        source_time, captured, MAX_ORDERBOOK_AGE_SECONDS
    )

    bids_raw, asks_raw = payload.get("bids"), payload.get("asks")
    if (
        not isinstance(bids_raw, list) or not bids_raw or len(bids_raw) > 5000
        or not isinstance(asks_raw, list) or not asks_raw or len(asks_raw) > 5000
    ):
        raise XRPIngestionError("Bitstamp order book must contain 1–5000 bids and asks")

    def parse_levels(rows: list[Any], side: str) -> list[tuple[float, float]]:
        levels = []
        seen_prices = set()
        for row in rows:
            if not isinstance(row, list) or len(row) < 2:
                raise XRPIngestionError(f"Bitstamp {side} level schema mismatch")
            price = _number(row[0], f"Bitstamp {side} price", allow_zero=False)
            quantity = _number(row[1], f"Bitstamp {side} quantity", allow_zero=False)
            if price in seen_prices:
                raise XRPIngestionError(f"Bitstamp {side} order book contains duplicate grouped prices")
            seen_prices.add(price)
            levels.append((price, quantity))
        return levels

    bids, asks = parse_levels(bids_raw, "bid"), parse_levels(asks_raw, "ask")
    best_bid = max(price for price, _quantity in bids)
    best_ask = min(price for price, _quantity in asks)
    if best_ask <= best_bid:
        raise XRPIngestionError("Bitstamp order book is crossed or locked")

    mid = (best_bid + best_ask) / 2.0
    spread_bps = (best_ask - best_bid) / mid * 10000.0
    features = [
        ("best_bid", best_bid, "USD/XRP"),
        ("best_ask", best_ask, "USD/XRP"),
        ("mid_price", mid, "USD/XRP"),
        ("spread_bps", spread_bps, "bps"),
    ]
    for band in (10, 50, 100):
        bid_depth = sum(
            price * quantity for price, quantity in bids
            if price >= mid * (1 - band / 10000.0)
        )
        ask_depth = sum(
            price * quantity for price, quantity in asks
            if price <= mid * (1 + band / 10000.0)
        )
        total = bid_depth + ask_depth
        imbalance = (bid_depth - ask_depth) / total if total > 0 else 0.0
        features.extend([
            (f"bid_depth_{band}bps", bid_depth, "USD"),
            (f"ask_depth_{band}bps", ask_depth, "USD"),
            (f"depth_imbalance_{band}bps", imbalance, "ratio"),
        ])

    event_s, captured_s = _iso(source_time), _iso(captured)
    limitations = [
        "Single Bitstamp XRP/USD spot order-book snapshot; not consolidated or global liquidity.",
        "The endpoint returns a price-grouped snapshot; no incremental sequence bridge or continuity claim is maintained.",
        "The exchange microtimestamp is used as the snapshot as-of time; the coarse timestamp must agree to its whole second.",
        "Depth values are quote notional in USD at the displayed levels and are not executable-liquidity guarantees.",
    ]
    records = [
        _feature_record(
            feature_id=f"xrp.spot.bitstamp.orderbook.{name}",
            value=value,
            unit=unit,
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="bitstamp",
            venue="Bitstamp",
            instrument="XRP/USD spot",
            currency_pair="XRP/USD",
            market_type="spot",
            model_eligible=eligible,
            eligibility_reason=reason,
            quality_status=quality,
            limitations=limitations,
        )
        for name, value, unit in features
    ]
    _apply_orderbook_band_coverage_gate(records, bids, asks, mid)
    return records, event_s, eligible, reason


def _parse_kraken_ticker(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    http_date: str | None = None,
):
    """Parse Kraken ticker values as a server-timestamped snapshot, not trade events."""
    if not isinstance(payload, Mapping) or payload.get("error") not in ([], None):
        raise XRPIngestionError("Kraken ticker response contains an API error")
    result = payload.get("result")
    if not isinstance(result, Mapping):
        raise XRPIngestionError("Kraken ticker response has no result mapping")
    ticker = next((value for value in result.values() if isinstance(value, Mapping)), None)
    if not isinstance(ticker, Mapping):
        raise XRPIngestionError("Kraken ticker response has no pair data")

    def pair(key: str, field: str) -> list[Any]:
        value = ticker.get(key)
        if not isinstance(value, list) or len(value) < 2:
            raise XRPIngestionError(f"Kraken ticker {field} array schema mismatch")
        return value

    ask_row = pair("a", "ask")
    bid_row = pair("b", "bid")
    last_row = pair("c", "last trade")
    volume_row = pair("v", "volume")
    vwap_row = pair("p", "VWAP")
    trade_count_row = pair("t", "trade count")
    low_row = pair("l", "low")
    high_row = pair("h", "high")

    ask = _number(ask_row[0], "Kraken ticker best ask", allow_zero=False)
    bid = _number(bid_row[0], "Kraken ticker best bid", allow_zero=False)
    last = _number(last_row[0], "Kraken ticker last trade price", allow_zero=False)
    last_size = _number(last_row[1], "Kraken ticker last trade size", allow_zero=False)
    if ask <= bid:
        raise XRPIngestionError("Kraken ticker bid/ask is crossed or locked")

    # Kraken's ticker payload does not include a last-trade event timestamp.
    # The HTTP Date header timestamps the returned snapshot only.
    source_time = _from_http_date(http_date)
    if source_time is None:
        return [], None, False, "missing_or_invalid_http_date_snapshot_time"
    if source_time > captured:
        raise XRPIngestionError("Kraken HTTP Date is later than capture time")
    eligible, reason, quality = _live_eligibility(source_time, captured, MAX_LIVE_AGE_SECONDS)
    event_s, captured_s = _iso(source_time), _iso(captured)
    mid = (bid + ask) / 2.0
    spread_bps = (ask - bid) / mid * 10000.0
    limitations = [
        "Single Kraken XRP/USD spot venue; not consolidated liquidity.",
        "Kraken ticker does not expose an individual last-trade timestamp; HTTP Date timestamps the returned snapshot, not the matching-engine trade event.",
        "The HTTP Date header is server response time, not an exchange matching-engine sequence timestamp.",
        "24-hour and UTC-day aggregates are distinct windows and must not be substituted for one another.",
    ]
    metrics = (
        ("last_trade_price_snapshot", last, "USD/XRP", ""),
        ("last_trade_size", last_size, "XRP", ""),
        ("best_bid", bid, "USD/XRP", ""),
        ("best_ask", ask, "USD/XRP", ""),
        ("mid_price", mid, "USD/XRP", ""),
        ("spread_bps", spread_bps, "bps", ""),
        ("base_volume_24h", _number(volume_row[1], "Kraken ticker 24h volume", allow_zero=True), "XRP", "24h"),
        ("vwap_24h", _number(vwap_row[1], "Kraken ticker 24h VWAP", allow_zero=False), "USD/XRP", "24h"),
        ("high_24h", _number(high_row[1], "Kraken ticker 24h high", allow_zero=False), "USD/XRP", "24h"),
        ("low_24h", _number(low_row[1], "Kraken ticker 24h low", allow_zero=False), "USD/XRP", "24h"),
        ("utc_day_open", _number(ticker.get("o"), "Kraken ticker UTC-day open", allow_zero=False), "USD/XRP", "utc_day"),
        ("base_volume_utc_day", _number(volume_row[0], "Kraken ticker UTC-day volume", allow_zero=True), "XRP", "utc_day"),
        ("vwap_utc_day", _number(vwap_row[0], "Kraken ticker UTC-day VWAP", allow_zero=False), "USD/XRP", "utc_day"),
        ("trade_count_24h", _number(trade_count_row[1], "Kraken ticker 24h trade count", allow_zero=True), "trades", "24h"),
    )
    records = [
        _feature_record(
            feature_id=f"xrp.spot.kraken.{name}",
            value=value,
            unit=unit,
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="kraken",
            venue="Kraken",
            instrument="XRPUSD spot",
            currency_pair="XRP/USD",
            market_type="spot",
            aggregation_window=window,
            model_eligible=eligible,
            eligibility_reason=reason,
            quality_status=quality,
            limitations=limitations,
        )
        for name, value, unit, window in metrics
    ]
    return records, event_s, eligible, reason


def _parse_kraken_depth(payload: Any, *, source_id: str, url: str, digest: str, captured: datetime, http_date: str | None = None):
    if not isinstance(payload, Mapping) or payload.get("error") not in ([], None):
        raise XRPIngestionError("Kraken depth response contains an API error")
    result = payload.get("result")
    if not isinstance(result, Mapping):
        raise XRPIngestionError("Kraken depth response has no result mapping")
    book = next((value for value in result.values() if isinstance(value, Mapping)), None)
    if not isinstance(book, Mapping):
        raise XRPIngestionError("Kraken depth response has no order book")
    bids_raw, asks_raw = book.get("bids"), book.get("asks")
    if not isinstance(bids_raw, list) or not bids_raw or not isinstance(asks_raw, list) or not asks_raw:
        raise XRPIngestionError("Kraken order book must contain bids and asks")

    def parse_levels(rows: list[Any], side: str):
        levels = []
        for row in rows:
            if not isinstance(row, list) or len(row) < 3:
                raise XRPIngestionError(f"Kraken {side} level schema mismatch")
            price = _number(row[0], f"Kraken {side} price", allow_zero=False)
            quantity = _number(row[1], f"Kraken {side} quantity", allow_zero=False)
            timestamp = _from_seconds(row[2], f"Kraken {side} timestamp")
            levels.append((price, quantity, timestamp))
        return levels

    bids, asks = parse_levels(bids_raw, "bid"), parse_levels(asks_raw, "ask")
    best_bid = max(level[0] for level in bids)
    best_ask = min(level[0] for level in asks)
    if best_ask <= best_bid:
        raise XRPIngestionError("Kraken order book is crossed or locked")
    # Level timestamps describe when each price level last changed, not when this
    # complete REST snapshot was produced. Use the server HTTP Date for snapshot time.
    # Without it, retain the raw receipt but do not admit the depth features.
    source_time = _from_http_date(http_date)
    if source_time is None:
        source_time = captured
        eligible, reason, quality = (
            False,
            "missing_or_invalid_http_date_snapshot_time",
            "unverified",
        )
    else:
        if source_time > captured:
            raise XRPIngestionError("Kraken HTTP Date is later than capture time")
        eligible, reason, quality = _live_eligibility(
            source_time, captured, MAX_ORDERBOOK_AGE_SECONDS
        )
    event_s, captured_s = _iso(source_time), _iso(captured)
    mid = (best_bid + best_ask) / 2.0
    spread_bps = (best_ask - best_bid) / mid * 10000.0
    features = [
        ("best_bid", best_bid, "USD/XRP"),
        ("best_ask", best_ask, "USD/XRP"),
        ("mid_price", mid, "USD/XRP"),
        ("spread_bps", spread_bps, "bps"),
    ]
    for band in (10, 50, 100):
        bid_depth = sum(price * quantity for price, quantity, _ in bids if price >= mid * (1 - band / 10000.0))
        ask_depth = sum(price * quantity for price, quantity, _ in asks if price <= mid * (1 + band / 10000.0))
        total = bid_depth + ask_depth
        imbalance = (bid_depth - ask_depth) / total if total > 0 else 0.0
        features.extend(
            [
                (f"bid_depth_{band}bps", bid_depth, "USD"),
                (f"ask_depth_{band}bps", ask_depth, "USD"),
                (f"depth_imbalance_{band}bps", imbalance, "ratio"),
            ]
        )
    limitations = [
        "Single Kraken spot order-book snapshot; not global or consolidated liquidity.",
        "Snapshot continuity is not established by a sequence bridge; use only as a timestamped observation.",
        "Per-level timestamps are last-update times, not snapshot time; snapshot freshness uses the HTTP Date header.",
    ]
    records = [
        _feature_record(
            feature_id=f"xrp.spot.kraken.orderbook.{name}",
            value=value,
            unit=unit,
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="kraken",
            venue="Kraken",
            instrument="XRP/USD spot",
            currency_pair="XRP/USD",
            market_type="spot",
            model_eligible=eligible,
            eligibility_reason=reason,
            quality_status=quality,
            limitations=limitations,
        )
        for name, value, unit in features
    ]
    _apply_orderbook_band_coverage_gate(records, bids, asks, mid)
    return records, event_s, eligible, reason


def _okx_market_row(
    payload: Any,
    source_name: str,
    *,
    require_instrument: bool = True,
) -> Mapping[str, Any]:
    if (
        not isinstance(payload, Mapping)
        or payload.get("code") != "0"
        or payload.get("msg") not in ("", None)
    ):
        raise XRPIngestionError(f"OKX {source_name} response contains an API error")
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], Mapping):
        raise XRPIngestionError(f"OKX {source_name} response must contain exactly one data row")
    row = data[0]
    instrument = row.get("instId")
    if instrument is not None and instrument != "XRP-USDT":
        raise XRPIngestionError(f"OKX {source_name} instrument mismatch")
    if require_instrument and instrument != "XRP-USDT":
        raise XRPIngestionError(f"OKX {source_name} response does not identify XRP-USDT")
    return row


def _parse_okx_ticker(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
):
    """Parse an OKX XRP-USDT ticker using the provider's snapshot-generation timestamp."""
    row = _okx_market_row(payload, "spot ticker")
    source_time = _from_ms(row.get("ts"), "OKX ticker ts")
    if source_time > captured:
        raise XRPIngestionError("OKX ticker timestamp is later than capture time")
    eligible, reason, quality = _live_eligibility(source_time, captured, MAX_LIVE_AGE_SECONDS)
    event_s, captured_s = _iso(source_time), _iso(captured)

    bid = _number(row.get("bidPx"), "OKX ticker best bid", allow_zero=False)
    ask = _number(row.get("askPx"), "OKX ticker best ask", allow_zero=False)
    if ask <= bid:
        raise XRPIngestionError("OKX ticker bid/ask is crossed or locked")

    fields = (
        ("last", "last_price", "USDT/XRP", False),
        ("bidPx", "bid_price", "USDT/XRP", False),
        ("askPx", "ask_price", "USDT/XRP", False),
        ("bidSz", "bid_quantity", "XRP", True),
        ("askSz", "ask_quantity", "XRP", True),
        ("vol24h", "base_volume_24h", "XRP/24h", True),
        ("volCcy24h", "quote_volume_24h", "USDT/24h", True),
        ("open24h", "open_24h", "USDT/XRP", False),
        ("high24h", "high_24h", "USDT/XRP", False),
        ("low24h", "low_24h", "USDT/XRP", False),
    )
    limitations = [
        "Single OKX XRP-USDT spot venue; USDT is not converted to USD.",
        "The OKX ts field timestamps ticker snapshot generation, not the individual last-trade event.",
    ]
    records = [
        _feature_record(
            feature_id=f"xrp.spot.okx.{name}",
            value=_number(row.get(field), f"OKX ticker {field}", allow_zero=allow_zero),
            unit=unit,
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="okx",
            venue="OKX",
            instrument="XRP-USDT spot",
            currency_pair="XRP/USDT",
            market_type="spot",
            aggregation_window="24h" if name.endswith("_24h") else "",
            model_eligible=eligible,
            eligibility_reason=reason,
            quality_status=quality,
            limitations=limitations,
        )
        for field, name, unit, allow_zero in fields
    ]
    return records, event_s, eligible, reason


def _parse_okx_depth(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
):
    """Parse a timestamped OKX order-book snapshot without claiming sequence continuity."""
    row = _okx_market_row(payload, "spot order book", require_instrument=False)
    source_time = _from_ms(row.get("ts"), "OKX order-book ts")
    if source_time > captured:
        raise XRPIngestionError("OKX order-book timestamp is later than capture time")
    eligible, reason, quality = _live_eligibility(
        source_time, captured, MAX_ORDERBOOK_AGE_SECONDS
    )
    bids_raw, asks_raw = row.get("bids"), row.get("asks")
    if not isinstance(bids_raw, list) or not bids_raw or not isinstance(asks_raw, list) or not asks_raw:
        raise XRPIngestionError("OKX order book must contain non-empty bids and asks")

    def parse_levels(level_rows: list[Any], side: str) -> list[tuple[float, float]]:
        levels = []
        for level in level_rows:
            if not isinstance(level, list) or len(level) < 2:
                raise XRPIngestionError(f"OKX {side} level schema mismatch")
            price = _number(level[0], f"OKX {side} price", allow_zero=False)
            quantity = _number(level[1], f"OKX {side} quantity", allow_zero=False)
            levels.append((price, quantity))
        return levels

    bids = parse_levels(bids_raw, "bid")
    asks = parse_levels(asks_raw, "ask")
    best_bid = max(price for price, _quantity in bids)
    best_ask = min(price for price, _quantity in asks)
    if best_ask <= best_bid:
        raise XRPIngestionError("OKX order book is crossed or locked")

    event_s, captured_s = _iso(source_time), _iso(captured)
    mid = (best_bid + best_ask) / 2.0
    spread_bps = (best_ask - best_bid) / mid * 10000.0
    features = [
        ("best_bid", best_bid, "USDT/XRP"),
        ("best_ask", best_ask, "USDT/XRP"),
        ("mid_price", mid, "USDT/XRP"),
        ("spread_bps", spread_bps, "bps"),
    ]
    for band in (10, 50, 100):
        bid_depth = sum(
            price * quantity
            for price, quantity in bids
            if price >= mid * (1 - band / 10000.0)
        )
        ask_depth = sum(
            price * quantity
            for price, quantity in asks
            if price <= mid * (1 + band / 10000.0)
        )
        total = bid_depth + ask_depth
        imbalance = (bid_depth - ask_depth) / total if total > 0 else 0.0
        features.extend(
            [
                (f"bid_depth_{band}bps", bid_depth, "USDT"),
                (f"ask_depth_{band}bps", ask_depth, "USDT"),
                (f"depth_imbalance_{band}bps", imbalance, "ratio"),
            ]
        )

    limitations = [
        "Single OKX XRP-USDT spot order-book snapshot; not global or consolidated liquidity.",
        "USDT quote depth is not converted to USD.",
        "The exchange-provided ts timestamps the REST snapshot; seqId is retained in the raw receipt but no sequence bridge is maintained.",
    ]
    records = [
        _feature_record(
            feature_id=f"xrp.spot.okx.orderbook.{name}",
            value=value,
            unit=unit,
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="okx",
            venue="OKX",
            instrument="XRP-USDT spot",
            currency_pair="XRP/USDT",
            market_type="spot",
            model_eligible=eligible,
            eligibility_reason=reason,
            quality_status=quality,
            limitations=limitations,
        )
        for name, value, unit in features
    ]
    _apply_orderbook_band_coverage_gate(records, bids, asks, mid)
    return records, event_s, eligible, reason



def _bybit_result(payload: Any, source_name: str) -> Mapping[str, Any]:
    """Validate the unauthenticated Bybit V5 public-market response envelope."""
    if not isinstance(payload, Mapping):
        raise XRPIngestionError(f"Bybit {source_name} response must be an object")
    ret_code = payload.get("retCode")
    if isinstance(ret_code, bool) or ret_code not in (0, "0") or payload.get("retMsg") not in ("OK", "", None):
        raise XRPIngestionError(f"Bybit {source_name} response contains an API error")
    result = payload.get("result")
    if not isinstance(result, Mapping):
        raise XRPIngestionError(f"Bybit {source_name} response has no result object")
    return result


def _parse_bybit_ticker(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
):
    """Parse Bybit XRPUSDT spot ticker; top-level time is response time, not trade time."""
    result = _bybit_result(payload, "spot ticker")
    if result.get("category") != "spot":
        raise XRPIngestionError("Bybit ticker category is not spot")
    rows = result.get("list")
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], Mapping):
        raise XRPIngestionError("Bybit spot ticker must contain exactly one row")
    row = rows[0]
    if row.get("symbol") != "XRPUSDT":
        raise XRPIngestionError("Bybit spot ticker symbol mismatch")

    source_time = _from_ms(payload.get("time"), "Bybit ticker response time")
    if source_time > captured:
        raise XRPIngestionError("Bybit ticker response time is later than capture time")
    eligible, reason, quality = _live_eligibility(source_time, captured, MAX_LIVE_AGE_SECONDS)
    event_s, captured_s = _iso(source_time), _iso(captured)

    bid = _number(row.get("bid1Price"), "Bybit ticker best bid", allow_zero=False)
    ask = _number(row.get("ask1Price"), "Bybit ticker best ask", allow_zero=False)
    if ask <= bid:
        raise XRPIngestionError("Bybit ticker bid/ask is crossed or locked")

    fields = (
        ("lastPrice", "last_price", "USDT/XRP", False, ""),
        ("bid1Price", "best_bid", "USDT/XRP", False, ""),
        ("ask1Price", "best_ask", "USDT/XRP", False, ""),
        ("bid1Size", "best_bid_size", "XRP", True, ""),
        ("ask1Size", "best_ask_size", "XRP", True, ""),
        ("volume24h", "base_volume_24h", "XRP/24h", True, "24h"),
        ("turnover24h", "quote_volume_24h", "USDT/24h", True, "24h"),
        ("prevPrice24h", "previous_price_24h", "USDT/XRP", False, "24h"),
        ("highPrice24h", "high_24h", "USDT/XRP", False, "24h"),
        ("lowPrice24h", "low_24h", "USDT/XRP", False, "24h"),
    )
    limitations = [
        "Single Bybit XRP-USDT spot venue; USDT is not converted to USD.",
        "The top-level Bybit time field timestamps the REST response, not the individual last-trade event.",
    ]
    records = [
        _feature_record(
            feature_id=f"xrp.spot.bybit.{name}",
            value=_number(row.get(field), f"Bybit ticker {field}", allow_zero=allow_zero),
            unit=unit,
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="bybit",
            venue="Bybit",
            instrument="XRPUSDT spot",
            currency_pair="XRP/USDT",
            market_type="spot",
            aggregation_window=window,
            model_eligible=eligible,
            eligibility_reason=reason,
            quality_status=quality,
            limitations=limitations,
        )
        for field, name, unit, allow_zero, window in fields
    ]
    return records, event_s, eligible, reason


def _parse_bybit_depth(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
):
    """Parse a Bybit REST order-book snapshot using cts, the matching-engine timestamp."""
    row = _bybit_result(payload, "spot order book")
    if row.get("s") != "XRPUSDT":
        raise XRPIngestionError("Bybit spot order-book symbol mismatch")
    snapshot_time = _from_ms(row.get("ts"), "Bybit order-book system timestamp")
    source_time = _from_ms(row.get("cts"), "Bybit order-book matching-engine timestamp")
    if snapshot_time > captured or source_time > captured:
        raise XRPIngestionError("Bybit order-book timestamp is later than capture time")
    eligible, reason, quality = _live_eligibility(source_time, captured, MAX_ORDERBOOK_AGE_SECONDS)

    bids_raw, asks_raw = row.get("b"), row.get("a")
    if not isinstance(bids_raw, list) or not bids_raw or not isinstance(asks_raw, list) or not asks_raw:
        raise XRPIngestionError("Bybit order book must contain non-empty bids and asks")

    def parse_levels(level_rows: list[Any], side: str) -> list[tuple[float, float]]:
        levels = []
        for level in level_rows:
            if not isinstance(level, list) or len(level) < 2:
                raise XRPIngestionError(f"Bybit {side} level schema mismatch")
            price = _number(level[0], f"Bybit {side} price", allow_zero=False)
            quantity = _number(level[1], f"Bybit {side} quantity", allow_zero=False)
            levels.append((price, quantity))
        return levels

    bids = parse_levels(bids_raw, "bid")
    asks = parse_levels(asks_raw, "ask")
    if any(bids[i][0] < bids[i + 1][0] for i in range(len(bids) - 1)):
        raise XRPIngestionError("Bybit bid levels are not sorted in descending price order")
    if any(asks[i][0] > asks[i + 1][0] for i in range(len(asks) - 1)):
        raise XRPIngestionError("Bybit ask levels are not sorted in ascending price order")

    best_bid = bids[0][0]
    best_ask = asks[0][0]
    if best_ask <= best_bid:
        raise XRPIngestionError("Bybit order book is crossed or locked")

    event_s, captured_s = _iso(source_time), _iso(captured)
    mid = (best_bid + best_ask) / 2.0
    spread_bps = (best_ask - best_bid) / mid * 10000.0
    features = [
        ("best_bid", best_bid, "USDT/XRP"),
        ("best_ask", best_ask, "USDT/XRP"),
        ("mid_price", mid, "USDT/XRP"),
        ("spread_bps", spread_bps, "bps"),
    ]
    for band in (10, 50, 100):
        bid_depth = sum(
            price * quantity
            for price, quantity in bids
            if price >= mid * (1 - band / 10000.0)
        )
        ask_depth = sum(
            price * quantity
            for price, quantity in asks
            if price <= mid * (1 + band / 10000.0)
        )
        total = bid_depth + ask_depth
        imbalance = (bid_depth - ask_depth) / total if total > 0 else 0.0
        features.extend(
            [
                (f"bid_depth_{band}bps", bid_depth, "USDT"),
                (f"ask_depth_{band}bps", ask_depth, "USDT"),
                (f"depth_imbalance_{band}bps", imbalance, "ratio"),
            ]
        )

    limitations = [
        "Single Bybit XRP-USDT REST order-book snapshot; no WebSocket sequence continuity is maintained.",
        "Bybit documents that Retail Price Improvement (RPI) orders are excluded from the REST order-book response.",
        "USDT quote depth is not converted to USD; displayed depth is not a fill or slippage guarantee.",
        "The cts field is the matching-engine timestamp; ts is the system-generated snapshot timestamp.",
    ]
    records = [
        _feature_record(
            feature_id=f"xrp.spot.bybit.orderbook.{name}",
            value=value,
            unit=unit,
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="bybit",
            venue="Bybit",
            instrument="XRPUSDT spot",
            currency_pair="XRP/USDT",
            market_type="spot",
            model_eligible=eligible,
            eligibility_reason=reason,
            quality_status=quality,
            limitations=limitations,
        )
        for name, value, unit in features
    ]
    _apply_orderbook_band_coverage_gate(records, bids, asks, mid)
    return records, event_s, eligible, reason


def _parse_binance_depth(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    http_date: str | None = None,
):
    return _parse_rest_depth_snapshot(
        payload,
        source_id=source_id,
        url=url,
        digest=digest,
        captured=captured,
        http_date=http_date,
        venue="Binance",
        instrument="XRPUSDT spot",
        currency_pair="XRP/USDT",
        quote_unit="USDT",
        feature_prefix="binance",
        sequence_field="lastUpdateId",
        sequence_minimum=0,
    )


def _raw_only_xrp_insights_etf_flows(payload: Any, *, captured: datetime, **_kwargs):
    """Validate the aggregator envelope but retain its rows as raw-only evidence."""
    if not isinstance(payload, Mapping):
        raise XRPIngestionError("XRP Insights ETF response must be an object")
    metadata = payload.get("metadata")
    if (
        not isinstance(metadata, Mapping)
        or metadata.get("dataset") != "XRP ETF Daily Holdings & Flows by Fund"
        or metadata.get("publisher") != "XRP Insights"
    ):
        raise XRPIngestionError("XRP Insights ETF metadata identity mismatch")
    generated_at = _from_iso8601(metadata.get("generated_at"), "XRP Insights generated_at")
    if generated_at > captured + timedelta(seconds=60):
        raise XRPIngestionError("XRP Insights generated_at is later than the capture clock")
    data_as_of = metadata.get("data_as_of")
    if not isinstance(data_as_of, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", data_as_of):
        raise XRPIngestionError("XRP Insights data_as_of must be a date-only value")
    try:
        datetime.strptime(data_as_of, "%Y-%m-%d")
    except ValueError:
        raise XRPIngestionError("XRP Insights data_as_of is not a valid calendar date") from None
    coverage = metadata.get("coverage")
    if not isinstance(coverage, Mapping):
        raise XRPIngestionError("XRP Insights coverage metadata is missing")
    row_count = coverage.get("rows")
    if isinstance(row_count, bool) or not isinstance(row_count, int) or row_count <= 0:
        raise XRPIngestionError("XRP Insights row count must be a positive integer")
    funds = metadata.get("funds", payload.get("funds"))
    columns = metadata.get("columns", payload.get("columns"))
    if not isinstance(funds, list) or not funds or not isinstance(columns, list) or not columns:
        raise XRPIngestionError("XRP Insights fund and column registries are required")
    if not any(isinstance(item, Mapping) and item.get("ticker") == "XRP" for item in funds):
        raise XRPIngestionError("XRP Insights fund registry does not contain the spot XRP fund")
    if not any(isinstance(item, Mapping) and item.get("name") == "xrp_flow" for item in columns):
        raise XRPIngestionError("XRP Insights column registry does not define xrp_flow")
    return (
        [],
        None,
        False,
        "third_party_issuer_holdings_aggregator_retained_raw_only_until_fund_row_vintages_and_primary_receipts_are_verified",
    )



def _raw_only_xrp_exchange_balances(payload: Any, *, captured: datetime, **_kwargs):
    """Validate XRP Insights exchange-wallet dataset identity without promoting its totals."""
    if not isinstance(payload, Mapping):
        raise XRPIngestionError("XRP Insights exchange-balance response must be an object")
    expected = {
        "dataset": "XRP Exchange Balances (attributed exchange wallets)",
        "publisher": "XRP Insights",
        "url": "https://xrp-insights.com/exchange-balances",
    }
    for field, value in expected.items():
        if payload.get(field) != value:
            raise XRPIngestionError(f"XRP Insights exchange-balance {field} identity mismatch")
    definition = payload.get("definition")
    if not isinstance(definition, str) or "Not an estimate of tradable float" not in definition:
        raise XRPIngestionError("XRP Insights exchange-balance definition is missing its tradable-float limitation")
    methodology = payload.get("methodology")
    if (
        not isinstance(methodology, str)
        or "rippled account_info" not in methodology
        or "XRPSCAN public labels" not in methodology
    ):
        raise XRPIngestionError("XRP Insights exchange-balance methodology identity mismatch")
    license_text = payload.get("license")
    if not isinstance(license_text, str) or "cite with attribution" not in license_text.lower():
        raise XRPIngestionError("XRP Insights exchange-balance citation terms are missing")
    return (
        [],
        None,
        False,
        "xrp_insights_exchange_wallet_attribution_retained_hash_only_raw_only_until_daily_snapshot_and_same_wallet_schema_are_validated",
    )


def _raw_only_xrp_insights_etf_csv(
    payload: Any,
    *,
    captured: datetime,
    metadata_payload: Any = None,
    **_kwargs,
):
    """Validate a licensed CSV in memory but never persist its numeric values."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("csv_text"), str):
        raise XRPIngestionError("XRP Insights ETF CSV response must contain csv_text")
    if not isinstance(metadata_payload, Mapping):
        raise XRPIngestionError("XRP Insights CSV metadata envelope is unavailable")
    _raw_only_xrp_insights_etf_flows(metadata_payload, captured=captured)
    metadata = metadata_payload["metadata"]
    expected_columns = [
        item.get("name") for item in metadata.get("columns", metadata_payload.get("columns", []))
        if isinstance(item, Mapping)
    ]
    if "flow_usd" not in expected_columns:
        raise XRPIngestionError("XRP Insights CSV metadata is missing flow_usd")
    try:
        reader = csv.DictReader(io.StringIO(payload["csv_text"], newline=""))
        if reader.fieldnames != expected_columns:
            raise XRPIngestionError("XRP Insights CSV header does not match its metadata column registry")
        rows = list(reader)
    except csv.Error:
        raise XRPIngestionError("XRP Insights CSV could not be parsed") from None
    coverage = metadata.get("coverage", {})
    if len(rows) != coverage.get("rows"):
        raise XRPIngestionError("XRP Insights CSV row count does not match metadata coverage")
    if not rows or len(rows) > 10000:
        raise XRPIngestionError("XRP Insights CSV row count is outside the supported range")

    fund_registry = {
        item["ticker"]: item["issuer"]
        for item in metadata.get("funds", metadata_payload.get("funds", []))
        if isinstance(item, Mapping)
        and isinstance(item.get("ticker"), str)
        and isinstance(item.get("issuer"), str)
    }
    if not fund_registry:
        raise XRPIngestionError("XRP Insights CSV fund registry is empty")

    direct_spot_tickers = {"XRPC", "XRP", "XRPZ", "TOXR", "GXRP"}
    valid_flow_statuses = {"computed", "initial", "excluded"}
    valid_row_statuses = {"settled", "provisional", "reconstructed"}
    seen = set()
    normalized_rows = []
    row_dates = []
    settled_dates = []
    provisional_dates = []
    flow_status_counts = {status: 0 for status in valid_flow_statuses}
    row_status_counts = {status: 0 for status in valid_row_statuses}
    capture_date = captured.astimezone(timezone.utc).date()

    for row in rows:
        if None in row or any(value is None for value in row.values()):
            raise XRPIngestionError("XRP Insights CSV contains an incomplete or over-wide row")
        date_text = row.get("date", "")
        try:
            row_date = datetime.strptime(date_text, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            raise XRPIngestionError("XRP Insights CSV row date is invalid") from None
        if row_date > capture_date:
            raise XRPIngestionError("XRP Insights CSV contains a row dated after capture time")
        ticker = row.get("ticker", "")
        if ticker not in fund_registry or row.get("issuer") != fund_registry[ticker]:
            raise XRPIngestionError("XRP Insights CSV ticker/issuer does not match the fund registry")
        identity = (date_text, ticker)
        if identity in seen:
            raise XRPIngestionError("XRP Insights CSV contains a duplicate date/ticker row")
        seen.add(identity)

        flow_status = row.get("flow_status", "")
        row_status = row.get("row_status", "")
        if flow_status not in valid_flow_statuses or row_status not in valid_row_statuses:
            raise XRPIngestionError("XRP Insights CSV contains an unknown flow or row status")
        flow_status_counts[flow_status] += 1
        row_status_counts[row_status] += 1

        holdings = _number(row.get("xrp_holdings"), "XRP Insights xrp_holdings")
        aum_usd = _number(row.get("aum_usd"), "XRP Insights aum_usd")
        close_price_text = row.get("close_price_usd", "").strip()
        shares_text = row.get("volume_shares", "").strip()
        volume_usd_text = row.get("volume_usd", "").strip()
        market_fields = (close_price_text, shares_text, volume_usd_text)
        if not any(market_fields):
            # XRP Insights leaves ETF share-price/volume fields blank for some
            # settled history rows when those market observations are unavailable.
            # Preserve that missingness; do not convert it to zero.
            close_price_usd = volume_shares = volume_usd = None
        elif any(not value for value in market_fields):
            raise XRPIngestionError("XRP Insights price and volume fields must be all present or all blank")
        else:
            close_price_usd = _number(
                close_price_text, "XRP Insights close_price_usd", allow_zero=False
            )
            volume_usd = _number(volume_usd_text, "XRP Insights volume_usd")
            try:
                volume_shares = int(shares_text)
            except (TypeError, ValueError, OverflowError):
                raise XRPIngestionError("XRP Insights volume_shares must be a non-negative integer") from None
            if volume_shares < 0 or str(volume_shares) != shares_text:
                raise XRPIngestionError("XRP Insights volume_shares must be a non-negative integer")
            expected_volume_usd = volume_shares * close_price_usd
            if abs(volume_usd - expected_volume_usd) > max(0.02, expected_volume_usd * 1e-6):
                raise XRPIngestionError("XRP Insights volume_usd does not reconcile to shares times close")

        flow_text = row.get("xrp_flow", "").strip()
        flow_usd_text = row.get("flow_usd", "").strip()
        if flow_status == "computed":
            if not flow_text or not flow_usd_text:
                raise XRPIngestionError("XRP Insights computed flow is blank")
            xrp_flow = _signed_number(flow_text, "XRP Insights xrp_flow")
            flow_usd = _signed_number(flow_usd_text, "XRP Insights flow_usd")
            if xrp_flow and flow_usd and (xrp_flow < 0) != (flow_usd < 0):
                raise XRPIngestionError("XRP Insights XRP and USD flow signs disagree")
        else:
            if flow_text or flow_usd_text:
                raise XRPIngestionError("XRP Insights non-computed flow must be blank")
            xrp_flow = None
            flow_usd = None

        if ticker == "BITW":
            fund_class = "multi_asset_index_sleeve"
        elif ticker == "XRPR":
            fund_class = "mixed_direct_and_indirect_etp_exposure"
        else:
            fund_class = "spot_xrp_fund"

        normalized_rows.append(
            {
                "date": date_text,
                "ticker": ticker,
                "fund_class": fund_class,
                "xrp_holdings": holdings,
                "xrp_flow": xrp_flow,
                "flow_usd": flow_usd,
                "flow_status": flow_status,
                "row_status": row_status,
            }
        )
        row_dates.append(row_date)
        if row_status == "settled":
            settled_dates.append(row_date)
        elif row_status == "provisional":
            provisional_dates.append(row_date)

    if not settled_dates or max(settled_dates).isoformat() != metadata.get("data_as_of"):
        raise XRPIngestionError("XRP Insights data_as_of does not match the latest settled CSV row")
    if max(row_dates).isoformat() != metadata.get("latest_row_date"):
        raise XRPIngestionError("XRP Insights latest_row_date does not match the CSV rows")
    expected_provisional = max(provisional_dates).isoformat() if provisional_dates else None
    if metadata.get("provisional_row_date") != expected_provisional:
        raise XRPIngestionError("XRP Insights provisional_row_date does not match the CSV rows")

    latest_date = metadata["data_as_of"]
    latest_rows = [
        row for row in normalized_rows
        if row["date"] == latest_date and row["row_status"] == "settled"
    ]
    if not latest_rows:
        raise XRPIngestionError("XRP Insights latest settled date has no settled fund rows")

    # The publisher permits personal research/citation but requires written
    # permission for commercial redistribution. This public repository supports
    # a commercial product, so no numeric aggregate, holdings value, flow value,
    # row count or fund count may be persisted.
    return (
        [],
        None,
        False,
        "written_permission_required_for_commercial_redistribution;"
        "scheduled_automated_collection_disabled;numeric_values_not_persisted",
    )


def _raw_only_xrpr_issuer_page(payload: Any, *, captured: datetime, **_kwargs):
    """Validate REX issuer-page identity while retaining the original HTML raw-only."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("html_text"), str):
        raise XRPIngestionError("XRPR issuer page response must contain HTML text")
    html_text = payload["html_text"]
    required_markers = ("XRPR", "REX-Osprey", "As of")
    has_coinshares_exposure = any(
        marker in html_text
        for marker in ("CoinShares Physical XRP", "CoinShares XRP ETP")
    )
    if any(marker not in html_text for marker in required_markers) or not has_coinshares_exposure:
        raise XRPIngestionError("XRPR issuer page identity or holdings-table markers are missing")
    return (
        [],
        None,
        False,
        "primary_issuer_html_retained_raw_only_until_holdings_parser_and_source_vintage_are_verified",
    )


def _raw_only_bitwise_xrp_etf_page(payload: Any, *, captured: datetime, **_kwargs):
    """Validate Bitwise's official XRP ETF page while retaining exact HTML bytes raw-only."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("html_text"), str):
        raise XRPIngestionError("Bitwise XRP ETF page response must contain HTML text")
    html_text = payload["html_text"]
    normalized = html_text.casefold()
    required_markers = ("bitwise xrp etf", "xrp in trust", "digital asset custodian", "data as of")
    if any(marker not in normalized for marker in required_markers):
        raise XRPIngestionError("Bitwise issuer-page identity or holdings markers are missing")
    return (
        [],
        None,
        False,
        "primary_issuer_html_retained_raw_only_until_holdings_parser_and_source_vintage_are_verified",
    )


def _raw_only_grayscale_gxrp_issuer_page(payload: Any, *, captured: datetime, **_kwargs):
    """Validate Grayscale's official GXRP page while retaining exact HTML bytes raw-only."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("html_text"), str):
        raise XRPIngestionError("Grayscale GXRP page response must contain HTML text")
    html_text = payload["html_text"]
    normalized = html_text.casefold()
    required_markers = ("grayscale xrp trust etf", "total xrp in fund", "digital asset custodian", "as of")
    if any(marker not in normalized for marker in required_markers):
        raise XRPIngestionError("Grayscale GXRP issuer-page identity or holdings markers are missing")
    return (
        [],
        None,
        False,
        "primary_issuer_html_retained_raw_only_until_holdings_parser_and_source_vintage_are_verified",
    )



def _raw_only_franklin_xrpz_issuer_page(payload: Any, *, captured: datetime, **_kwargs):
    """Validate Franklin XRPZ issuer-page identity; retain only a digest receipt."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("html_text"), str):
        raise XRPIngestionError("Franklin XRPZ issuer page response must contain HTML text")
    normalized = payload["html_text"].casefold()
    required_markers = ("franklin xrp etf", "xrpz", "xrp in fund", "as of")
    missing_markers = tuple(marker for marker in required_markers if marker not in normalized)
    if missing_markers:
        raise XRPIngestionError(
            "Franklin XRPZ issuer-page missing required markers: " + ", ".join(missing_markers)
        )
    return (
        [],
        None,
        False,
        "primary_issuer_html_hash_only_until_holdings_parser_source_vintage_and_redistribution_terms_are_verified",
    )


def _raw_only_canary_xrpc_issuer_page(payload: Any, *, captured: datetime, **_kwargs):
    """Validate Canary XRPC issuer-page identity; retain only a digest receipt."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("html_text"), str):
        raise XRPIngestionError("Canary XRPC issuer page response must contain HTML text")
    normalized = payload["html_text"].casefold()
    required_markers = ("canary xrp etf", "xrpc", "holdings", "as of")
    if any(marker not in normalized for marker in required_markers):
        raise XRPIngestionError("Canary XRPC issuer-page identity or holdings markers are missing")
    return (
        [],
        None,
        False,
        "primary_issuer_html_hash_only_until_holdings_parser_source_vintage_and_redistribution_terms_are_verified",
    )


def _raw_only_21shares_toxr_issuer_page(payload: Any, *, captured: datetime, **_kwargs):
    """Validate 21Shares TOXR issuer-page identity; retain only a digest receipt."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("html_text"), str):
        raise XRPIngestionError("21Shares TOXR issuer page response must contain HTML text")
    normalized = payload["html_text"].casefold()
    required_markers = ("21shares xrp etf", "toxr", "holdings", "as of")
    if any(marker not in normalized for marker in required_markers):
        raise XRPIngestionError("21Shares TOXR issuer-page identity or holdings markers are missing")
    return (
        [],
        None,
        False,
        "primary_issuer_html_hash_only_until_holdings_parser_source_vintage_and_redistribution_terms_are_verified",
    )


def _raw_only_ripple_rlusd_transparency_page(payload: Any, *, captured: datetime, **_kwargs):
    """Retain Ripple's issuer transparency dashboard without promoting dashboard values to features."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("html_text"), str):
        raise XRPIngestionError("Ripple RLUSD transparency page response must contain HTML text")
    normalized = payload["html_text"].casefold()
    required_markers = ("ripple usd", "rlusd", "total circulating rlusd", "rlusd reserve funds")
    if any(marker not in normalized for marker in required_markers):
        raise XRPIngestionError("Ripple RLUSD issuer-transparency identity or reserve markers are missing")
    return (
        [],
        None,
        False,
        "primary_issuer_transparency_html_retained_raw_only_until_supply_and_attestation_vintages_are_normalized",
    )


def _raw_only_xrpldashboard_rlusd_page(payload: Any, *, captured: datetime, **_kwargs):
    """Retain the cross-chain RLUSD dashboard as a secondary, non-feature research receipt."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("html_text"), str):
        raise XRPIngestionError("XRPL Dashboard RLUSD page response must contain HTML text")
    normalized = payload["html_text"].casefold()
    required_markers = ("rlusd", "ethereum", "xrp ledger")
    if any(marker not in normalized for marker in required_markers):
        raise XRPIngestionError("XRPL Dashboard RLUSD cross-chain identity markers are missing")
    return (
        [],
        None,
        False,
        "secondary_cross_chain_supply_html_retained_raw_only_until_chain_supply_and_timestamp_are_reconciled",
    )


def _raw_only_circle_transparency_page(payload: Any, *, captured: datetime, **_kwargs):
    """Retain Circle's issuer transparency page without parsing dynamic values into features."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("html_text"), str):
        raise XRPIngestionError("Circle transparency page response must contain HTML text")
    normalized = payload["html_text"].casefold()
    required_markers = ("transparency", "usdc", "eurc", "reserves")
    if any(marker not in normalized for marker in required_markers):
        raise XRPIngestionError("Circle stablecoin-transparency identity or reserve markers are missing")
    return (
        [],
        None,
        False,
        "primary_issuer_transparency_html_retained_raw_only_until_dynamic_supply_and_reserve_fields_are_normalized",
    )


def _raw_only_sbi_vc_trade_lending_page(payload: Any, *, captured: datetime, **_kwargs):
    """Validate SBI VC Trade's lending-page identity; keep it digest-only and model-ineligible."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("html_text"), str):
        raise XRPIngestionError("SBI VC Trade lending page response must contain HTML text")
    normalized = payload["html_text"].casefold()
    required_markers = ("sbi vcトレード", "貸コイン", "usdc", "xrp")
    if any(marker not in normalized for marker in required_markers):
        raise XRPIngestionError("SBI VC Trade lending-page identity or asset markers are missing")
    return (
        [],
        None,
        False,
        "sbi_vc_trade_lending_page_digest_only_until_offer_terms_are_versioned_and_actual_lending_balances_are_disclosed",
    )



def _ordered_bybit_history_rows(
    rows: Any,
    *,
    timestamp_key: str,
    source_name: str,
    captured: datetime,
) -> list[tuple[datetime, Mapping[str, Any]]]:
    if not isinstance(rows, list) or not rows:
        raise XRPIngestionError(f"Bybit {source_name} history must be a non-empty array")
    parsed: list[tuple[datetime, Mapping[str, Any]]] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, Mapping):
            raise XRPIngestionError(f"Bybit {source_name} history row shape mismatch")
        event_time = _from_ms(row.get(timestamp_key), f"Bybit {source_name} {timestamp_key}")
        if event_time > captured:
            raise XRPIngestionError(f"Bybit {source_name} event time is later than capture time")
        event_s = _iso(event_time)
        if event_s in seen:
            raise XRPIngestionError(f"Bybit {source_name} history contains a duplicate event timestamp")
        seen.add(event_s)
        parsed.append((event_time, row))
    if len(parsed) > 1:
        ascending = all(parsed[i][0] < parsed[i + 1][0] for i in range(len(parsed) - 1))
        descending = all(parsed[i][0] > parsed[i + 1][0] for i in range(len(parsed) - 1))
        if descending:
            parsed.reverse()
        elif not ascending:
            raise XRPIngestionError(f"Bybit {source_name} history is not strictly monotonic")
    return parsed


def _parse_bybit_linear_ticker(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
):
    """Parse Bybit XRPUSDT linear-perpetual ticker without normalizing venue units."""
    result = _bybit_result(payload, "linear ticker")
    if result.get("category") != "linear":
        raise XRPIngestionError("Bybit ticker category is not linear")
    rows = result.get("list")
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], Mapping):
        raise XRPIngestionError("Bybit linear ticker must contain exactly one row")
    row = rows[0]
    if row.get("symbol") != "XRPUSDT":
        raise XRPIngestionError("Bybit linear ticker symbol mismatch")

    source_time = _from_ms(payload.get("time"), "Bybit linear ticker response time")
    if source_time > captured:
        raise XRPIngestionError("Bybit linear ticker response time is later than capture time")
    eligible, reason, quality = _live_eligibility(source_time, captured, MAX_LIVE_AGE_SECONDS)
    event_s, captured_s = _iso(source_time), _iso(captured)

    bid = _number(row.get("bid1Price"), "Bybit linear best bid", allow_zero=False)
    ask = _number(row.get("ask1Price"), "Bybit linear best ask", allow_zero=False)
    if ask <= bid:
        raise XRPIngestionError("Bybit linear ticker bid/ask is crossed or locked")

    interval_hours = None
    interval_raw = row.get("fundingIntervalHour")
    if interval_raw not in (None, ""):
        interval_value = _number(interval_raw, "Bybit fundingIntervalHour", allow_zero=False)
        if not interval_value.is_integer() or not 1 <= interval_value <= 24:
            raise XRPIngestionError("Bybit fundingIntervalHour must be a whole number from 1 to 24")
        interval_hours = int(interval_value)

    limitations = [
        "Single Bybit XRPUSDT linear-perpetual venue; USDT is not converted to USD.",
        "The top-level Bybit time field is REST response/server time, not an individual trade or funding-settlement event time.",
        "Bybit documents openInterest and openInterestValue as both-sides totals and the singleOpenInterest fields as single-side values; preserve both conventions separately.",
        "The ticker fundingRate is a current snapshot, not a settled historical funding event; use the funding-history endpoint for settlement events.",
    ]
    fields = (
        ("lastPrice", "last_price", "USDT/XRP", False, ""),
        ("markPrice", "mark_price", "USDT/XRP", False, ""),
        ("indexPrice", "index_price", "USDT/XRP", False, ""),
        ("bid1Price", "best_bid", "USDT/XRP", False, ""),
        ("ask1Price", "best_ask", "USDT/XRP", False, ""),
        ("openInterest", "open_interest_xrp_both_sides", "XRP (venue-reported both sides)", False, ""),
        ("singleOpenInterest", "open_interest_xrp_single_side", "XRP (venue-reported single side)", False, ""),
        ("openInterestValue", "open_interest_value_usdt_both_sides", "USDT (venue-reported both sides)", False, ""),
        ("singleOpenInterestValue", "open_interest_value_usdt_single_side", "USDT (venue-reported single side)", False, ""),
        ("volume24h", "base_volume_24h", "XRP/24h", True, "24h"),
        ("turnover24h", "quote_volume_24h", "USDT/24h", True, "24h"),
    )
    records = []
    for field, name, unit, allow_zero, window in fields:
        records.append(
            _feature_record(
                feature_id=f"xrp.perpetual.bybit.{name}",
                value=_number(row.get(field), f"Bybit linear ticker {field}", allow_zero=allow_zero),
                unit=unit,
                event_time_utc=event_s,
                source_data_as_of_utc=event_s,
                captured_at_utc=captured_s,
                source_id=source_id,
                source_uri=url,
                raw_sha256=digest,
                independence_group="bybit",
                venue="Bybit",
                instrument="XRPUSDT linear perpetual",
                currency_pair="XRP/USDT",
                market_type="perpetual",
                aggregation_window=window,
                model_eligible=eligible,
                eligibility_reason=reason,
                quality_status=quality,
                limitations=limitations,
            )
        )

    funding_rate = _signed_number(row.get("fundingRate"), "Bybit current fundingRate")
    funding_eligible = eligible and interval_hours is not None
    funding_reason = reason if not eligible else ("" if interval_hours is not None else "funding_interval_missing")
    funding_quality = quality if interval_hours is not None else "unverified"
    records.append(
        _feature_record(
            feature_id="xrp.perpetual.bybit.current_funding_rate",
            value=funding_rate,
            unit="fraction_per_funding_interval",
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="bybit",
            venue="Bybit",
            instrument="XRPUSDT linear perpetual",
            currency_pair="XRP/USDT",
            market_type="perpetual",
            aggregation_window="current_rate",
            model_eligible=funding_eligible,
            eligibility_reason=funding_reason,
            quality_status=funding_quality,
            limitations=limitations + [
                "The current funding rate is not annualized and is not assumed to be an eight-hour rate; its reported interval is stored separately."
            ],
        )
    )
    if interval_hours is not None:
        records.append(
            _feature_record(
                feature_id="xrp.perpetual.bybit.funding_interval_hours",
                value=float(interval_hours),
                unit="hours",
                event_time_utc=event_s,
                source_data_as_of_utc=event_s,
                captured_at_utc=captured_s,
                source_id=source_id,
                source_uri=url,
                raw_sha256=digest,
                independence_group="bybit",
                venue="Bybit",
                instrument="XRPUSDT linear perpetual",
                currency_pair="XRP/USDT",
                market_type="perpetual",
                model_eligible=eligible,
                eligibility_reason=reason,
                quality_status=quality,
                limitations=limitations,
            )
        )
    return records, event_s, eligible, reason


def _parse_bybit_linear_open_interest_history(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
):
    result = _bybit_result(payload, "linear open-interest history")
    if result.get("category") != "linear" or result.get("symbol") != "XRPUSDT":
        raise XRPIngestionError("Bybit linear open-interest history identity mismatch")
    ordered = _ordered_bybit_history_rows(
        result.get("list"),
        timestamp_key="timestamp",
        source_name="linear open-interest",
        captured=captured,
    )
    captured_s = _iso(captured)
    limitations = [
        "Single Bybit XRPUSDT linear-perpetual venue; linear open-interest size is retained in the base asset (XRP), with no USD or contract-count conversion.",
        "Bybit openInterest is the venue-reported sum of both sides; singleOpenInterest is the venue-reported single-side value. They are retained as separate features.",
        "Historical rows are first known to this collector at captured_at_utc and cannot be used at earlier point-in-time origins.",
        "The public endpoint returns at most 200 rows per request; this collector captures one page and does not claim a complete lifetime history.",
    ]
    if any(row.get("singleOpenInterest") in (None, "") for _event_time, row in ordered):
        limitations.append("At least one Bybit history row omitted singleOpenInterest; no single-side value is inferred from the both-sides total.")
    if result.get("nextPageCursor"):
        limitations.append("Bybit returned a nextPageCursor; additional historical pages exist and were not fetched by this one-page adapter.")
    records = []
    for event_time, row in ordered:
        if row.get("symbol") not in (None, "XRPUSDT"):
            raise XRPIngestionError("Bybit linear open-interest history row symbol mismatch")
        event_s = _iso(event_time)
        records.append(
            _feature_record(
                feature_id="xrp.perpetual.bybit.1h.open_interest_xrp_both_sides",
                value=_number(row.get("openInterest"), "Bybit historical openInterest", allow_zero=False),
                unit="XRP (venue-reported both-sides open-interest size)",
                event_time_utc=event_s,
                source_data_as_of_utc=event_s,
                captured_at_utc=captured_s,
                source_id=source_id,
                source_uri=url,
                raw_sha256=digest,
                independence_group="bybit",
                venue="Bybit",
                instrument="XRPUSDT linear perpetual",
                currency_pair="XRP/USDT",
                market_type="perpetual",
                aggregation_window="1h",
                model_eligible=True,
                quality_status="verified",
                limitations=limitations,
            )
        )
        single_value = row.get("singleOpenInterest")
        if single_value not in (None, ""):
            records.append(
                _feature_record(
                    feature_id="xrp.perpetual.bybit.1h.open_interest_xrp_single_side",
                    value=_number(single_value, "Bybit historical singleOpenInterest", allow_zero=False),
                    unit="XRP (venue-reported single-side open-interest size)",
                    event_time_utc=event_s,
                    source_data_as_of_utc=event_s,
                    captured_at_utc=captured_s,
                    source_id=source_id,
                    source_uri=url,
                    raw_sha256=digest,
                    independence_group="bybit",
                    venue="Bybit",
                    instrument="XRPUSDT linear perpetual",
                    currency_pair="XRP/USDT",
                    market_type="perpetual",
                    aggregation_window="1h",
                    model_eligible=True,
                    quality_status="verified",
                    limitations=limitations,
                )
            )
    return records, _iso(ordered[-1][0]), True, ""


def _parse_bybit_linear_funding_history(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
):
    result = _bybit_result(payload, "linear funding history")
    if result.get("category") != "linear":
        raise XRPIngestionError("Bybit funding-history category is not linear")
    ordered = _ordered_bybit_history_rows(
        result.get("list"),
        timestamp_key="fundingRateTimestamp",
        source_name="linear funding",
        captured=captured,
    )
    captured_s = _iso(captured)
    limitations = [
        "Single Bybit XRPUSDT linear-perpetual venue.",
        "Funding is a signed fraction per actual settlement event; interval length is not assumed to be eight hours or annualized.",
        "Historical rows are first known to this collector at captured_at_utc and cannot be used at earlier point-in-time origins.",
        "The public endpoint returns at most 200 settlement events per request; this collector captures one page and does not claim a complete lifetime history.",
    ]
    records = []
    for event_time, row in ordered:
        if row.get("symbol") != "XRPUSDT":
            raise XRPIngestionError("Bybit funding-history symbol mismatch")
        event_s = _iso(event_time)
        records.append(
            _feature_record(
                feature_id="xrp.perpetual.bybit.funding_rate",
                value=_signed_number(row.get("fundingRate"), "Bybit historical fundingRate"),
                unit="fraction_per_settlement",
                event_time_utc=event_s,
                source_data_as_of_utc=event_s,
                captured_at_utc=captured_s,
                source_id=source_id,
                source_uri=url,
                raw_sha256=digest,
                independence_group="bybit",
                venue="Bybit",
                instrument="XRPUSDT linear perpetual",
                currency_pair="XRP/USDT",
                market_type="perpetual",
                aggregation_window="funding_event",
                model_eligible=True,
                quality_status="verified",
                limitations=limitations,
            )
        )
    return records, _iso(ordered[-1][0]), True, ""


def _parse_cftc_contract_status_index(
    payload: Any, *, source_id: str, url: str, digest: str, captured: datetime
):
    html_text = payload.get("html_text") if isinstance(payload, Mapping) else None
    status = parse_cftc_contract_status(html_text)
    if not status.get("reports_dated"):
        raise XRPIngestionError("CFTC contract-status index has no report date")
    report_date = datetime.strptime(
        status["reports_dated"], "%Y-%m-%d"
    ).replace(tzinfo=timezone.utc)
    if report_date.date() > captured.astimezone(timezone.utc).date():
        raise XRPIngestionError("CFTC contract-status report date is later than capture time")
    return (
        [],
        _iso(report_date),
        False,
        "official_cftc_weekly_added_dropped_contract_index_research_only",
    )


def _parse_cftc_tff(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    contract_status_html: str | None = None,
):
    html_text = payload.get("html_text") if isinstance(payload, Mapping) else None
    parsed = parse_cftc_tff_report(
        html_text, contract_status_html=contract_status_html
    )
    report_date = datetime.strptime(parsed["positions_as_of_date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    if report_date.date() > captured.astimezone(timezone.utc).date():
        raise XRPIngestionError("CFTC TFF positions-as-of date is later than capture time")
    event_s = _iso(report_date)
    captured_s = _iso(captured)
    limitations_base = [
        "The CFTC TFF report is futures-only positioning, not spot holdings, exchange flows, cash capital, or collateral utilization.",
        "The report provides a date-only positions-as-of field; event_time_utc is a date anchor, while captured_at_utc is the first verified availability time.",
        "CFTC trader categories are based on predominant business purpose and do not disclose individual trader identities or the specific reason for a position.",
        "Spreading positions are preserved in the raw report and are not included in long-minus-short net features.",
        "Optional historical contracts absent from the current report are never zero-filled; the same-date CFTC added/dropped index is retained separately.",
    ]
    category_metrics = (
        ("dealer_intermediary_net_contracts", "dealer_intermediary"),
        ("asset_manager_institutional_net_contracts", "asset_manager_institutional"),
        ("leveraged_funds_net_contracts", "leveraged_funds"),
        ("other_reportables_net_contracts", "other_reportables"),
        ("nonreportable_net_contracts", "nonreportable"),
    )
    records = []
    for contract in parsed["contracts"]:
        if contract["reporting_status"] != "reported":
            continue
        instrument = (
            f"{contract['name']} ({contract['code']}; "
            f"{contract['contract_multiplier_xrp']} XRP per contract)"
        )
        metrics = [
            ("open_interest_contracts", contract["open_interest_contracts"], "contracts"),
            ("open_interest_change_contracts", contract["open_interest_change_contracts"], "contracts"),
            (
                "open_interest_xrp_equivalent",
                contract["open_interest_xrp_equivalent"],
                "xrp_equivalent_contracts",
            ),
        ]
        if contract["open_interest_change_contracts"] is not None:
            metrics.append(
                (
                    "open_interest_change_xrp_equivalent",
                    contract["open_interest_change_contracts"] * contract["contract_multiplier_xrp"],
                    "xrp_equivalent_contracts",
                )
            )
        if contract["total_traders"] is not None:
            metrics.append(("total_traders", contract["total_traders"], "traders"))
        metrics.extend(
            (
                metric_name,
                contract["positions"][category_slug]["net_long_short_contracts"],
                "contracts",
            )
            for metric_name, category_slug in category_metrics
        )
        limitations = [
            *limitations_base,
            f"Contract multiplier is {contract['contract_multiplier_xrp']} XRP per contract; contract counts are not USD notional.",
            f"Positions changed from {contract['change_from_date']} to {parsed['positions_as_of_date']}; weekly deltas are not intraday flows.",
        ]
        for metric_name, value, unit in metrics:
            records.append(
                _feature_record(
                    feature_id=f"xrp.derivatives.cftc.tff.{contract['slug']}.{metric_name}",
                    value=value,
                    unit=unit,
                    event_time_utc=event_s,
                    source_data_as_of_utc=event_s,
                    captured_at_utc=captured_s,
                    source_id=source_id,
                    source_uri=url,
                    raw_sha256=digest,
                    independence_group="cftc",
                    venue=contract["venue"],
                    instrument=instrument,
                    currency_pair="XRP/USD",
                    market_type="futures",
                    aggregation_window="weekly_tff",
                    model_eligible=False,
                    eligibility_reason=(
                        "CFTC TFF positions are date-only weekly futures positioning; "
                        "retained for research, not admitted to directional XRP forecasts."
                    ),
                    quality_status="unverified",
                    limitations=limitations,
                )
            )
    reason = (
        "official_cftc_tff_futures_only_positions_as_of_"
        f"{parsed['positions_as_of_date']}_parsed_research_only_date_only_not_model_admitted"
    )
    return records, event_s, False, reason



def _parse_cftc_legacy_futures_only(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
    contract_status_html: str | None = None,
):
    html_text = payload.get("html_text") if isinstance(payload, Mapping) else None
    parsed = parse_cftc_legacy_futures_only_report(
        html_text, contract_status_html=contract_status_html
    )
    report_date = datetime.strptime(
        parsed["positions_as_of_date"], "%Y-%m-%d"
    ).replace(tzinfo=timezone.utc)
    if report_date.date() > captured.astimezone(timezone.utc).date():
        raise XRPIngestionError(
            "CFTC Legacy Futures-Only positions-as-of date is later than capture time"
        )
    event_s = _iso(report_date)
    captured_s = _iso(captured)
    contract = parsed["contract"]
    if contract["reporting_status"] != "reported":
        return (
            [],
            event_s,
            False,
            "official_cftc_legacy_futures_only_xrp_contract_"
            f"{contract['reporting_status']}_no_zero_fill",
        )

    positions = contract["positions"]
    traders = contract["trader_counts"]
    concentration = contract["concentration"]
    metrics = [
        ("open_interest_contracts", contract["open_interest_contracts"], "contracts"),
        ("open_interest_change_contracts", contract["open_interest_change_contracts"], "contracts"),
        ("open_interest_xrp_equivalent", contract["open_interest_xrp_equivalent"], "xrp_equivalent_contracts"),
        ("open_interest_change_xrp_equivalent", contract["open_interest_change_xrp_equivalent"], "xrp_equivalent_contracts"),
        ("total_traders", contract["total_traders"], "traders"),
        ("noncommercial_long_contracts", positions["non_commercial"]["long_contracts"], "contracts"),
        ("noncommercial_short_contracts", positions["non_commercial"]["short_contracts"], "contracts"),
        ("noncommercial_spreading_contracts", positions["non_commercial"]["spreading_contracts"], "contracts"),
        ("noncommercial_net_contracts", positions["non_commercial"]["net_long_short_contracts"], "contracts"),
        ("noncommercial_net_change_contracts", positions["non_commercial"]["net_long_short_change_contracts"], "contracts"),
        ("noncommercial_spreading_change_contracts", positions["non_commercial"]["spreading_change_contracts"], "contracts"),
        ("commercial_long_contracts", positions["commercial"]["long_contracts"], "contracts"),
        ("commercial_short_contracts", positions["commercial"]["short_contracts"], "contracts"),
        ("commercial_net_contracts", positions["commercial"]["net_long_short_contracts"], "contracts"),
        ("commercial_net_change_contracts", positions["commercial"]["net_long_short_change_contracts"], "contracts"),
        ("nonreportable_long_contracts", positions["nonreportable"]["long_contracts"], "contracts"),
        ("nonreportable_short_contracts", positions["nonreportable"]["short_contracts"], "contracts"),
        ("nonreportable_net_contracts", positions["nonreportable"]["net_long_short_contracts"], "contracts"),
        ("nonreportable_net_change_contracts", positions["nonreportable"]["net_long_short_change_contracts"], "contracts"),
        ("reportable_long_contracts", positions["reportable_total"]["long_contracts"], "contracts"),
        ("reportable_short_contracts", positions["reportable_total"]["short_contracts"], "contracts"),
        ("noncommercial_long_traders", traders["non_commercial_long_traders"], "traders"),
        ("noncommercial_short_traders", traders["non_commercial_short_traders"], "traders"),
        ("noncommercial_spreading_traders", traders["non_commercial_spreading_traders"], "traders"),
        ("commercial_long_traders", traders["commercial_long_traders"], "traders"),
        ("commercial_short_traders", traders["commercial_short_traders"], "traders"),
        ("reportable_long_traders", traders["reportable_long_traders"], "traders"),
        ("reportable_short_traders", traders["reportable_short_traders"], "traders"),
        ("top4_gross_long_pct", concentration["gross_4_or_less_long_pct"], "percent"),
        ("top4_gross_short_pct", concentration["gross_4_or_less_short_pct"], "percent"),
        ("top8_gross_long_pct", concentration["gross_8_or_less_long_pct"], "percent"),
        ("top8_gross_short_pct", concentration["gross_8_or_less_short_pct"], "percent"),
        ("top4_net_long_pct", concentration["net_4_or_less_long_pct"], "percent"),
        ("top4_net_short_pct", concentration["net_4_or_less_short_pct"], "percent"),
        ("top8_net_long_pct", concentration["net_8_or_less_long_pct"], "percent"),
        ("top8_net_short_pct", concentration["net_8_or_less_short_pct"], "percent"),
    ]
    limitations = [
        "Legacy Futures-Only categories are non-commercial, commercial and nonreportable; they are not TFF categories and must not be mapped to TFF dealer, asset-manager or leveraged-fund labels.",
        "The report is a weekly Tuesday positions snapshot with a date-only event time; captured_at_utc is the first verified time Barrot observed the report.",
        "Contract-equivalent XRP is not spot holdings, cash capital, exchange flow, collateral utilization or proof of XRP purchased.",
        "Spreading positions contribute to both long and short open-interest totals but are excluded from long-minus-short net positions.",
        "The report does not identify individual traders or disclose the reason for a position.",
        "A missing contract may be dropped from reporting; absent positions are never zero-filled.",
        "Concentration percentages are aggregate, rounded and may be suppressed; they are not trader identities.",
    ]
    instrument = (
        f"{contract['name']} ({contract['code']}; "
        f"{contract['contract_multiplier_xrp']} XRP per contract)"
    )
    records = []
    for metric_name, value, unit in metrics:
        if value is None:
            continue
        records.append(
            _feature_record(
                feature_id=f"xrp.derivatives.cftc.legacy_futures_only.{contract['slug']}.{metric_name}",
                value=value,
                unit=unit,
                event_time_utc=event_s,
                source_data_as_of_utc=event_s,
                captured_at_utc=captured_s,
                source_id=source_id,
                source_uri=url,
                raw_sha256=digest,
                independence_group="cftc",
                venue=contract["venue"],
                instrument=instrument,
                currency_pair="XRP/USD",
                market_type="futures",
                aggregation_window="weekly_legacy_futures_only",
                model_eligible=False,
                eligibility_reason=(
                    "CFTC Legacy Futures-Only positioning is date-only weekly data; "
                    "retained for research, not admitted to directional XRP forecasts."
                ),
                quality_status="unverified",
                limitations=limitations,
            )
        )
    reason = (
        "official_cftc_legacy_futures_only_xrp_positions_as_of_"
        f"{parsed['positions_as_of_date']}_parsed_research_only_date_only_not_model_admitted"
    )
    return records, event_s, False, reason



def _morpho_data(payload: Any, source_id: str) -> Mapping[str, Any]:
    if not isinstance(payload, Mapping) or not isinstance(payload.get("data"), Mapping):
        raise XRPIngestionError(f"Morpho {source_id} response must contain a data object")
    return payload["data"]


def _morpho_uint(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise XRPIngestionError(f"Morpho {field} must be an unsigned integer")
    if isinstance(value, int) and value >= 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        return int(value.strip())
    raise XRPIngestionError(f"Morpho {field} must be an unsigned integer")


def _morpho_address(value: Any, field: str) -> str:
    if isinstance(value, Mapping):
        value = value.get("address")
    if not isinstance(value, str) or not re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
        raise XRPIngestionError(f"Morpho {field} address is invalid")
    return value.lower()


def _morpho_market_identity(data: Mapping[str, Any], source_id: str, *, require: bool = True) -> None:
    chain_value = data.get("chain_id", data.get("chainId"))
    market_value = data.get("market_id", data.get("marketId", data.get("unique_key", data.get("id"))))
    if chain_value is None and market_value is None:
        if require:
            raise XRPIngestionError(f"Morpho {source_id} market identity is incomplete")
        return
    if chain_value is not None and _morpho_uint(chain_value, f"{source_id} chain_id") != MORPHO_CBXRP_CHAIN_ID:
        raise XRPIngestionError(f"Morpho {source_id} chain ID does not match Base")
    if market_value is not None and (
        not isinstance(market_value, str) or market_value.lower() != MORPHO_CBXRP_MARKET_ID
    ):
        raise XRPIngestionError(f"Morpho {source_id} market ID does not match cbXRP/USDC")
    if require and (chain_value is None or market_value is None):
        raise XRPIngestionError(f"Morpho {source_id} market identity is incomplete")


def _raw_only_morpho_cbxrp_market_parameters(
    payload: Any, *, source_id: str, captured: datetime, **_kwargs
):
    """Validate the immutable Base cbXRP/USDC market identity; retain only its digest receipt."""
    data = _morpho_data(payload, source_id)
    _morpho_market_identity(data, source_id, require=False)
    loan_address = _morpho_address(data.get("loan_token", data.get("loanToken")), "loan token")
    collateral_address = _morpho_address(data.get("collateral_token", data.get("collateralToken")), "collateral token")
    oracle_address = _morpho_address(data.get("oracle_address", data.get("oracleAddress")), "oracle")
    if loan_address != MORPHO_CBXRP_LOAN_TOKEN_ADDRESS:
        raise XRPIngestionError("Morpho cbXRP market loan token is not Base USDC")
    if collateral_address != MORPHO_CBXRP_COLLATERAL_TOKEN_ADDRESS:
        raise XRPIngestionError("Morpho market collateral token is not Coinbase cbXRP")
    if oracle_address != MORPHO_CBXRP_ORACLE_ADDRESS:
        raise XRPIngestionError("Morpho cbXRP market oracle address changed")
    lltv = _morpho_uint(data.get("lltv_wad", data.get("lltvWad")), "LLTV")
    if lltv != 625_000_000_000_000_000:
        raise XRPIngestionError("Morpho cbXRP market LLTV is not the expected 62.5%")
    return [], None, False, "morpho_immutable_market_parameters_raw_only_until_token_decimals_and_market_lineage_are_normalized"


def _morpho_token_metadata_data(payload: Any, source_id: str) -> Mapping[str, Any]:
    """Validate a Morpho token metadata response against the configured Base asset identity."""
    expected = MORPHO_TOKEN_METADATA_EXPECTED.get(source_id)
    if expected is None:
        raise XRPIngestionError("Morpho token metadata source ID is not configured")
    data = _morpho_data(payload, source_id)
    chain_id = _morpho_uint(data.get("chain_id"), "token chain_id")
    address = _morpho_address(data.get("address"), "token address")
    symbol = data.get("symbol")
    decimals = _morpho_uint(data.get("decimals"), "token decimals")
    expected_chain, expected_address, expected_symbol = expected
    if chain_id != expected_chain:
        raise XRPIngestionError("Morpho token metadata chain ID mismatch")
    if address != expected_address:
        raise XRPIngestionError("Morpho token metadata contract address mismatch")
    if not isinstance(symbol, str) or symbol.casefold() != expected_symbol:
        raise XRPIngestionError("Morpho token metadata symbol mismatch")
    if decimals > 36:
        raise XRPIngestionError("Morpho token decimals exceed the supported ERC-20 bound")
    name = data.get("name")
    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise XRPIngestionError("Morpho token metadata name must be a non-empty string when present")
    return data


def _morpho_base_chain_tip_data(payload: Any, source_id: str) -> Mapping[str, Any]:
    """Select and validate the unique Base indexer row from Morpho's chain registry."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("data"), list):
        raise XRPIngestionError("Morpho chain registry must contain a data array")
    matches = [
        row for row in payload["data"]
        if isinstance(row, Mapping) and row.get("chain_id") == MORPHO_CBXRP_CHAIN_ID
    ]
    if len(matches) != 1:
        raise XRPIngestionError("Morpho chain registry must contain exactly one Base row")
    row = matches[0]
    if row.get("name") != "Base":
        raise XRPIngestionError("Morpho chain registry Base name mismatch")
    _morpho_uint(row.get("last_indexed_block"), "Base last_indexed_block")
    protocols = row.get("supported_protocols")
    if not isinstance(protocols, list) or "blue" not in protocols:
        raise XRPIngestionError("Morpho Base chain registry does not confirm Blue support")
    return row


def _raw_only_morpho_token_metadata(
    payload: Any, *, source_id: str, captured: datetime, **_kwargs
):
    """Validate token identity/decimals but keep metadata research-only and digest-backed."""
    _morpho_token_metadata_data(payload, source_id)
    return [], None, False, "morpho_token_metadata_research_only_until_market_units_and_indexer_freshness_are_reconciled"


def _raw_only_morpho_base_chain_indexer_tip(
    payload: Any, *, source_id: str, captured: datetime, **_kwargs
):
    """Validate Base's last fully processed Morpho block without treating it as chain head."""
    _morpho_base_chain_tip_data(payload, source_id)
    return [], None, False, "morpho_base_indexer_tip_research_only_until_market_block_lag_is_reconciled"


def _raw_only_morpho_cbxrp_market_state(
    payload: Any, *, source_id: str, captured: datetime, **_kwargs
):
    """Validate current raw-unit supply/borrow state without promoting it to USD or XRP features."""
    data = _morpho_data(payload, source_id)
    _morpho_market_identity(data, source_id)
    for field in (
        "total_supply_assets", "total_borrow_assets",
        "total_supply_shares", "total_borrow_shares",
        "fee_wad", "last_indexed_block", "last_accrual_timestamp",
    ):
        _morpho_uint(data.get(field), field)
    return [], None, False, "morpho_current_market_state_raw_only_until_token_units_and_indexer_block_time_are_normalized"



def _raw_only_morpho_cbxrp_market_liquidity(
    payload: Any, *, source_id: str, url: str, captured: datetime, **_kwargs
):
    """Validate current market and allocator liquidity without promoting raw token units to USD."""
    parsed_url = urlsplit(url)
    expected_path = f"/v0/blue/markets/{MORPHO_CBXRP_MARKET_SELECTOR}/liquidity"
    if (
        parsed_url.scheme != "https"
        or parsed_url.hostname != "api.morpho.org"
        or parsed_url.path != expected_path
        or parsed_url.query
        or parsed_url.fragment
    ):
        raise XRPIngestionError("Morpho liquidity endpoint URL does not match the configured Base cbXRP/USDC market")
    data = _morpho_data(payload, source_id)
    # The documented liquidity response omits chain_id and market_id; the exact
    # allowlisted endpoint path supplies identity. Validate any echoed identity,
    # but do not require fields the public API does not return.
    _morpho_market_identity(data, source_id, require=False)
    for field in (
        "market_liquidity",
        "reallocatable_liquidity",
        "borrow_amount_to_target_utilization",
        "last_indexed_block",
    ):
        _morpho_uint(data.get(field), field)
    return [], None, False, "morpho_market_liquidity_raw_only_until_token_units_and_indexer_block_alignment_are_normalized"


def _raw_only_morpho_cbxrp_market_state_history(
    payload: Any, *, source_id: str, captured: datetime, **_kwargs
):
    """Validate historical collateral totals and preserve the latest provider event timestamp."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("data"), list) or not payload["data"]:
        raise XRPIngestionError("Morpho cbXRP market-state history must contain a non-empty data array")
    params = payload.get("params")
    if isinstance(params, Mapping):
        _morpho_market_identity(params, source_id)
    previous_timestamp = 0
    latest_event = None
    if payload.get("last_indexed_block") is not None:
        _morpho_uint(payload["last_indexed_block"], "last_indexed_block")
    for row in payload["data"]:
        if not isinstance(row, Mapping):
            raise XRPIngestionError("Morpho cbXRP market-state history row is invalid")
        timestamp = _morpho_uint(row.get("timestamp"), "history timestamp")
        if timestamp <= previous_timestamp:
            raise XRPIngestionError("Morpho cbXRP market-state history timestamps are not strictly increasing")
        if timestamp > int(captured.timestamp()) + 60:
            raise XRPIngestionError("Morpho cbXRP market-state history contains a future event")
        for field in (
            "total_supply_assets", "total_borrow_assets",
            "total_supply_shares", "total_borrow_shares",
            "total_collateral_assets",
        ):
            _morpho_uint(row.get(field), field)
        previous_timestamp = timestamp
        latest_event = datetime.fromtimestamp(timestamp, tz=timezone.utc)
    source_as_of = latest_event.isoformat().replace("+00:00", "Z") if latest_event else None
    return [], source_as_of, False, "morpho_market_state_history_raw_only_until_token_decimals_and_indexer_vintage_are_normalized"


def _raw_only_morpho_cbxrp_oracle_state(
    payload: Any, *, source_id: str, captured: datetime, **_kwargs
):
    """Validate the market oracle identity and retain its raw quote without assuming quote scale."""
    data = _morpho_data(payload, source_id)
    chain_value = data.get("chain_id", data.get("chainId"))
    if chain_value is not None and _morpho_uint(chain_value, "oracle chain_id") != MORPHO_CBXRP_CHAIN_ID:
        raise XRPIngestionError("Morpho cbXRP oracle chain ID does not match Base")
    oracle_value = data.get("oracle_address", data.get("oracleAddress", data.get("address")))
    if oracle_value is not None and _morpho_address(oracle_value, "oracle") != MORPHO_CBXRP_ORACLE_ADDRESS:
        raise XRPIngestionError("Morpho cbXRP oracle address does not match the market configuration")
    price = data.get("price")
    if price is not None:
        _morpho_uint(price, "oracle price")
    indexed_block = data.get("last_indexed_block")
    if indexed_block is not None:
        _morpho_uint(indexed_block, "oracle last_indexed_block")
    updated = data.get("last_updated_at", data.get("lastUpdatedAt"))
    source_as_of = None
    if updated is not None:
        if isinstance(updated, bool):
            raise XRPIngestionError("Morpho oracle update timestamp is invalid")
        if isinstance(updated, (int, float)) or (isinstance(updated, str) and updated.isdigit()):
            source_as_of = datetime.fromtimestamp(int(updated), tz=timezone.utc)
        elif isinstance(updated, str):
            try:
                parsed = datetime.fromisoformat(updated.replace("Z", "+00:00"))
            except ValueError:
                raise XRPIngestionError("Morpho oracle update timestamp is invalid") from None
            if parsed.tzinfo is None:
                raise XRPIngestionError("Morpho oracle update timestamp must include a timezone")
            source_as_of = parsed.astimezone(timezone.utc)
        else:
            raise XRPIngestionError("Morpho oracle update timestamp is invalid")
        if source_as_of > captured + timedelta(seconds=60):
            raise XRPIngestionError("Morpho oracle update timestamp is later than capture time")
    source_as_of_text = source_as_of.isoformat().replace("+00:00", "Z") if source_as_of else None
    return [], source_as_of_text, False, "morpho_oracle_state_raw_only_until_quote_scale_and_update_timestamp_semantics_are_normalized"



def _morpho_scaled_amount(value: Any, decimals: int, field: str) -> str:
    raw = _morpho_uint(value, field)
    return format(Decimal(raw) / (Decimal(10) ** decimals), "f")


def _build_morpho_cbxrp_research_snapshot(
    payloads: Mapping[str, Any],
    receipts: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Normalize Morpho token units for research while keeping the snapshot model-ineligible."""
    required = MORPHO_CBXRP_SOURCE_IDS - {"morpho_cbxrp_oracle_state"}
    missing = sorted(source_id for source_id in required if source_id not in payloads or source_id not in receipts)
    source_receipts = {
        source_id: {
            "receipt_id": receipt.get("receipt_id"),
            "raw_content_sha256": receipt.get("raw_content_sha256"),
            "captured_at_utc": receipt.get("captured_at_utc"),
            "raw_bytes_retained": receipt.get("raw_bytes_retained", False),
        }
        for source_id, receipt in receipts.items()
        if source_id in MORPHO_CBXRP_SOURCE_IDS
    }
    base: dict[str, Any] = {
        "observation_type": "morpho_cbxrp_normalized_market_snapshot",
        "normalizer_version": MORPHO_CBXRP_NORMALIZER_VERSION,
        "source_ids": sorted(source_receipts),
        "source_receipts": source_receipts,
        "publisher_independence_group": "morpho_protocol_api",
        "model_eligible": False,
        "feature_store_admitted": False,
        "block_timestamp_verified": False,
        "limitations": [
            "All market, token-metadata and indexer observations come from the Morpho API and are one publisher group, not independent corroboration.",
            "The Base indexer tip is Morpho's last indexed block, not the canonical Base chain head.",
            "No canonical Base block timestamp is captured for the market-state block; last_accrual_timestamp is not substituted for a block timestamp.",
            "This normalized snapshot is research-only and is not admitted to the point-in-time feature store or directional forecasts.",
            "No borrower identity, Coinbase ownership of the permissionless market, native XRP redemption, or native XRP spot flow is inferred.",
        ],
    }
    if missing:
        return {
            **base,
            "status": "INCOMPLETE",
            "missing_source_ids": missing,
            "reason": "Required Morpho market, token metadata or indexer-tip receipts are absent; no normalized values emitted.",
        }

    try:
        parameters = _morpho_data(payloads["morpho_cbxrp_market_parameters"], "morpho_cbxrp_market_parameters")
        state = _morpho_data(payloads["morpho_cbxrp_market_state"], "morpho_cbxrp_market_state")
        liquidity = _morpho_data(payloads["morpho_cbxrp_market_liquidity"], "morpho_cbxrp_market_liquidity")
        cbxrp = _morpho_token_metadata_data(payloads["morpho_cbxrp_token_metadata"], "morpho_cbxrp_token_metadata")
        usdc = _morpho_token_metadata_data(payloads["morpho_usdc_token_metadata"], "morpho_usdc_token_metadata")
        chain_tip = _morpho_base_chain_tip_data(payloads["morpho_base_chain_indexer_tip"], "morpho_base_chain_indexer_tip")
        history_payload = payloads["morpho_cbxrp_market_state_history"]
        if not isinstance(history_payload, Mapping) or not isinstance(history_payload.get("data"), list) or not history_payload["data"]:
            raise XRPIngestionError("Morpho market history is unavailable for collateral normalization")
        _morpho_market_identity(parameters, "morpho_cbxrp_market_parameters", require=False)
        _morpho_market_identity(state, "morpho_cbxrp_market_state")
        _morpho_market_identity(liquidity, "morpho_cbxrp_market_liquidity", require=False)

        state_block = _morpho_uint(state.get("last_indexed_block"), "market state last_indexed_block")
        liquidity_block = _morpho_uint(liquidity.get("last_indexed_block"), "market liquidity last_indexed_block")
        history_block = _morpho_uint(history_payload.get("last_indexed_block"), "market history last_indexed_block")
        tip_block = _morpho_uint(chain_tip.get("last_indexed_block"), "Base indexer last_indexed_block")
        if state_block > tip_block or liquidity_block > tip_block or history_block > tip_block:
            return {
                **base,
                "status": "BLOCKED_INDEXER_BLOCK_MISMATCH",
                "reason": "A market observation is ahead of Morpho's Base indexer tip; normalization is withheld.",
                "block_numbers": {
                    "market_state": state_block,
                    "market_liquidity": liquidity_block,
                    "market_history": history_block,
                    "indexer_tip": tip_block,
                },
            }
        if state_block != liquidity_block or history_block != state_block:
            return {
                **base,
                "status": "BLOCKED_CROSS_SOURCE_BLOCK_MISMATCH",
                "reason": "Market state, liquidity and history do not share one indexed block; combined amounts are withheld.",
                "block_numbers": {
                    "market_state": state_block,
                    "market_liquidity": liquidity_block,
                    "market_history": history_block,
                    "indexer_tip": tip_block,
                },
            }

        state_capture = _from_iso8601(receipts["morpho_cbxrp_market_state"]["captured_at_utc"], "Morpho market-state receipt capture")
        liquidity_capture = _from_iso8601(receipts["morpho_cbxrp_market_liquidity"]["captured_at_utc"], "Morpho market-liquidity receipt capture")
        capture_skew = abs((state_capture - liquidity_capture).total_seconds())
        if capture_skew > MAX_ORDERBOOK_AGE_SECONDS:
            return {
                **base,
                "status": "BLOCKED_CAPTURE_SKEW",
                "reason": "Market state and liquidity captures are more than 60 seconds apart; combined amounts are withheld.",
                "market_state_liquidity_capture_skew_seconds": round(capture_skew, 3),
            }

        last_accrual = _morpho_uint(state.get("last_accrual_timestamp"), "market state last_accrual_timestamp")
        last_accrual_age = state_capture.timestamp() - last_accrual
        if last_accrual_age < -60:
            return {
                **base,
                "status": "BLOCKED_FUTURE_ACCRUAL_TIMESTAMP",
                "reason": "Morpho last_accrual_timestamp is later than the market-state receipt capture.",
            }

        latest_history = history_payload["data"][-1]
        if not isinstance(latest_history, Mapping):
            raise XRPIngestionError("Morpho latest history row is invalid")
        history_timestamp = _morpho_uint(latest_history.get("timestamp"), "latest history timestamp")
        history_as_of = datetime.fromtimestamp(history_timestamp, tz=timezone.utc)
        if history_as_of > state_capture + timedelta(seconds=60):
            raise XRPIngestionError("Morpho latest history timestamp is later than market-state capture")

        usdc_decimals = _morpho_uint(usdc.get("decimals"), "USDC decimals")
        cbxrp_decimals = _morpho_uint(cbxrp.get("decimals"), "cbXRP decimals")
        supply_raw = _morpho_uint(state.get("total_supply_assets"), "total_supply_assets")
        borrow_raw = _morpho_uint(state.get("total_borrow_assets"), "total_borrow_assets")
        if supply_raw <= 0:
            raise XRPIngestionError("Morpho total supply must be positive before utilization is calculated")
        utilization = Decimal(borrow_raw) / Decimal(supply_raw)
        lltv_raw = _morpho_uint(parameters.get("lltv_wad", parameters.get("lltvWad")), "LLTV")
        lltv_percent = (Decimal(lltv_raw) / Decimal(10**18) * Decimal(100)).quantize(Decimal("0.0001"))
        tip_capture = _from_iso8601(receipts["morpho_base_chain_indexer_tip"]["captured_at_utc"], "Morpho indexer-tip receipt capture")
        state_to_tip_capture_skew = abs((state_capture - tip_capture).total_seconds())
        source_cutoff = max(
            _from_iso8601(receipt["captured_at_utc"], f"{source_id} receipt capture")
            for source_id, receipt in receipts.items()
            if source_id in required
        )
        return {
            **base,
            "status": "RESEARCH_ONLY_NORMALIZED",
            "reason": "Token decimals and same-provider block numbers are reconciled; exact Base block timestamp and independent source anchoring remain unverified.",
            "captured_at_utc": _iso(source_cutoff),
            "data_as_of_utc": _iso(history_as_of),
            "market_identity": {
                "chain_id": MORPHO_CBXRP_CHAIN_ID,
                "chain_name": "Base",
                "market_id": MORPHO_CBXRP_MARKET_ID,
                "loan_token_address": MORPHO_CBXRP_LOAN_TOKEN_ADDRESS,
                "loan_token_symbol": usdc["symbol"],
                "loan_token_decimals": usdc_decimals,
                "collateral_token_address": MORPHO_CBXRP_COLLATERAL_TOKEN_ADDRESS,
                "collateral_token_symbol": cbxrp["symbol"],
                "collateral_token_decimals": cbxrp_decimals,
                "oracle_address": MORPHO_CBXRP_ORACLE_ADDRESS,
            },
            "normalized_values": {
                "total_supply_assets_usdc": _morpho_scaled_amount(supply_raw, usdc_decimals, "total_supply_assets"),
                "total_borrow_assets_usdc": _morpho_scaled_amount(borrow_raw, usdc_decimals, "total_borrow_assets"),
                "market_liquidity_usdc": _morpho_scaled_amount(liquidity.get("market_liquidity"), usdc_decimals, "market_liquidity"),
                "reallocatable_liquidity_usdc": _morpho_scaled_amount(liquidity.get("reallocatable_liquidity"), usdc_decimals, "reallocatable_liquidity"),
                "borrow_amount_to_target_utilization_usdc": _morpho_scaled_amount(liquidity.get("borrow_amount_to_target_utilization"), usdc_decimals, "borrow_amount_to_target_utilization"),
                "latest_history_total_collateral_cbxrp": _morpho_scaled_amount(latest_history.get("total_collateral_assets"), cbxrp_decimals, "total_collateral_assets"),
                "utilization_ratio": format(utilization.quantize(Decimal("0.000001")), "f"),
                "utilization_percent": format((utilization * Decimal(100)).quantize(Decimal("0.0001")), "f"),
                "lltv_percent": format(lltv_percent, "f"),
            },
            "block_numbers": {
                "market_state": state_block,
                "market_liquidity": liquidity_block,
                "market_history": history_block,
                "indexer_tip": tip_block,
                "market_state_lag_to_indexer_tip_blocks": tip_block - state_block,
            },
            "timestamp_quality": {
                "market_state_last_accrual_age_seconds": round(last_accrual_age, 3),
                "market_state_liquidity_capture_skew_seconds": round(capture_skew, 3),
                "market_state_to_indexer_tip_capture_skew_seconds": round(state_to_tip_capture_skew, 3),
                "history_latest_timestamp_utc": _iso(history_as_of),
                "block_timestamp_verified": False,
                "external_timestamp_anchor_status": "NOT_ANCHORED",
            },
            "market_parameters": {
                "lltv_wad": str(lltv_raw),
                "fee_wad": str(_morpho_uint(state.get("fee_wad"), "fee_wad")),
            },
            "oracle": {
                "status": "RAW_ONLY_UNNORMALIZED",
                "price_raw": (
                    _morpho_data(payloads["morpho_cbxrp_oracle_state"], "morpho_cbxrp_oracle_state").get("price")
                    if "morpho_cbxrp_oracle_state" in payloads
                    else None
                ),
                "quote_scale": "UNKNOWN",
            },
        }
    except (KeyError, TypeError, ValueError, XRPIngestionError) as exc:
        return {
            **base,
            "status": "BLOCKED_VALIDATION_ERROR",
            "reason": f"Morpho research normalization failed closed: {type(exc).__name__}: {exc}",
        }

def _raw_only_coinbase_cbxrp_proof_of_reserves(
    payload: Any, *, source_id: str, captured: datetime, **_kwargs
):
    """Validate Coinbase's cbXRP 1:1 reserve page; never infer a UTC event time from locale labels."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("html_text"), str):
        raise XRPIngestionError("Coinbase cbXRP proof-of-reserves response must contain HTML text")
    normalized = payload["html_text"].casefold()
    required_markers = (
        "cbxrp proof of reserves",
        "backed 1:1 by xrp held by coinbase",
        "total reserve",
        "total supply",
        "supply by network",
    )
    if any(marker not in normalized for marker in required_markers):
        raise XRPIngestionError("Coinbase cbXRP proof-of-reserves identity or reserve markers are missing")
    return [], None, False, "coinbase_cbxrp_proof_of_reserves_raw_only_until_locale_refresh_timezone_and_cache_semantics_are_verified"



def _deribit_xrp_usdc_result(payload: Any, context: str) -> Mapping[str, Any]:
    if not isinstance(payload, Mapping) or payload.get("jsonrpc") != "2.0":
        raise XRPIngestionError(f"Deribit {context} response must be a JSON-RPC 2.0 object")
    if payload.get("error") is not None:
        raise XRPIngestionError(f"Deribit {context} response contains a provider error")
    result = payload.get("result")
    if not isinstance(result, Mapping):
        raise XRPIngestionError(f"Deribit {context} result must be an object")
    if result.get("instrument_name") != "XRP_USDC-PERPETUAL":
        raise XRPIngestionError(f"Deribit {context} instrument identity mismatch")
    return result


def _parse_deribit_xrp_usdc_perpetual_ticker(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
):
    """Retain a timestamped Deribit XRP-USDC perpetual ticker as raw-only evidence.

    Open-interest, funding and volume units are deliberately not promoted to
    features until their instrument-specific semantics are independently
    reconciled with Deribit's contract specifications.
    """
    row = _deribit_xrp_usdc_result(payload, "ticker")
    source_time = _from_ms(row.get("timestamp"), "Deribit ticker timestamp")
    if source_time > captured:
        raise XRPIngestionError("Deribit ticker timestamp is later than capture time")
    bid = _number(row.get("best_bid_price"), "Deribit best bid", allow_zero=False)
    ask = _number(row.get("best_ask_price"), "Deribit best ask", allow_zero=False)
    _number(row.get("last_price"), "Deribit last price", allow_zero=False)
    if ask <= bid:
        raise XRPIngestionError("Deribit XRP-USDC ticker bid/ask is crossed or locked")
    for field in ("mark_price", "index_price", "open_interest", "volume", "volume_usd"):
        if row.get(field) is not None:
            _number(row[field], f"Deribit ticker {field}")
    _fresh, freshness_reason, _quality = _live_eligibility(
        source_time, captured, MAX_LIVE_AGE_SECONDS
    )
    reason = (
        "deribit_xrp_usdc_perpetual_ticker_raw_only_until_open_interest_funding_"
        "and_contract_quantity_semantics_are_independently_validated"
    )
    if freshness_reason:
        reason = f"{reason};{freshness_reason}"
    return [], _iso(source_time), False, reason


def _parse_deribit_xrp_usdc_perpetual_order_book(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
):
    """Retain a timestamped Deribit XRP-USDC L2 snapshot as raw-only evidence."""
    row = _deribit_xrp_usdc_result(payload, "order book")
    source_time = _from_ms(row.get("timestamp"), "Deribit order-book timestamp")
    if source_time > captured:
        raise XRPIngestionError("Deribit order-book timestamp is later than capture time")
    bids_raw, asks_raw = row.get("bids"), row.get("asks")
    if not isinstance(bids_raw, list) or not bids_raw or not isinstance(asks_raw, list) or not asks_raw:
        raise XRPIngestionError("Deribit order book must contain non-empty bids and asks")

    def parse_levels(level_rows: list[Any], side: str) -> list[tuple[float, float]]:
        levels = []
        for level in level_rows:
            if not isinstance(level, list) or len(level) < 2:
                raise XRPIngestionError(f"Deribit {side} level schema mismatch")
            price = _number(level[0], f"Deribit {side} price", allow_zero=False)
            amount = _number(level[1], f"Deribit {side} amount", allow_zero=False)
            levels.append((price, amount))
        return levels

    bids = parse_levels(bids_raw, "bid")
    asks = parse_levels(asks_raw, "ask")
    best_bid = max(price for price, _amount in bids)
    best_ask = min(price for price, _amount in asks)
    if best_ask <= best_bid:
        raise XRPIngestionError("Deribit XRP-USDC order book is crossed or locked")
    for field in ("change_id", "prev_change_id"):
        value = row.get(field)
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or value <= 0
        ):
            raise XRPIngestionError(f"Deribit order-book {field} is invalid")
    _fresh, freshness_reason, _quality = _live_eligibility(
        source_time, captured, MAX_ORDERBOOK_AGE_SECONDS
    )
    reason = (
        "deribit_xrp_usdc_perpetual_order_book_raw_only_until_contract_amount_"
        "units_depth_and_sequence_semantics_are_independently_validated"
    )
    if freshness_reason:
        reason = f"{reason};{freshness_reason}"
    return [], _iso(source_time), False, reason



def _parse_okx_usdt_usd_ticker(
    payload: Any,
    *,
    source_id: str,
    url: str,
    digest: str,
    captured: datetime,
):
    """Parse OKX USDT-USD top-of-book as a market-derived quote basis, never a fixed peg."""
    if not isinstance(payload, Mapping) or payload.get("code") != "0":
        raise XRPIngestionError("OKX USDT-USD ticker response code or shape mismatch")
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], Mapping):
        raise XRPIngestionError("OKX USDT-USD ticker response must contain exactly one data row")
    row = data[0]
    if row.get("instId") != "USDT-USD":
        raise XRPIngestionError("OKX USDT-USD ticker instrument mismatch")
    source_time = _from_ms(row.get("ts"), "OKX USDT-USD ticker ts")
    if source_time > captured:
        raise XRPIngestionError("OKX USDT-USD ticker timestamp is later than capture time")
    eligible, reason, quality = _live_eligibility(source_time, captured, MAX_LIVE_AGE_SECONDS)
    bid = _number(row.get("bidPx"), "OKX USDT-USD best bid", allow_zero=False)
    ask = _number(row.get("askPx"), "OKX USDT-USD best ask", allow_zero=False)
    if ask <= bid:
        raise XRPIngestionError("OKX USDT-USD ticker bid/ask is crossed or locked")
    mid = (bid + ask) / 2.0
    spread_bps = (ask - bid) / mid * 10000.0
    event_s, captured_s = _iso(source_time), _iso(captured)
    limitations = [
        "USDT/USD is observed as an exchange-traded basis; no fixed 1:1 peg is assumed.",
        "OKX ts timestamps ticker snapshot generation, not the individual last-trade event.",
        "This is a top-of-book quote basis, not full-depth USD-normalized liquidity.",
    ]
    metrics = (
        ("best_bid", bid, "USD/USDT"),
        ("best_ask", ask, "USD/USDT"),
        ("mid_price", mid, "USD/USDT"),
        ("spread_bps", spread_bps, "bps"),
    )
    records = [
        _feature_record(
            feature_id=f"xrp.quote_basis.okx.usdt_usd.{name}",
            value=value,
            unit=unit,
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id=source_id,
            source_uri=url,
            raw_sha256=digest,
            independence_group="okx",
            venue="OKX",
            instrument="USDT-USD spot",
            currency_pair="USDT/USD",
            market_type="spot",
            model_eligible=eligible,
            eligibility_reason=reason,
            quality_status=quality,
            limitations=limitations,
        )
        for name, value, unit in metrics
    ]
    return records, event_s, eligible, reason


def _derive_okx_usd_normalized_features(
    records: list[dict[str, Any]],
    captured: datetime,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Normalize only OKX top-of-book quotes using a fresh, same-venue USDT/USD snapshot."""
    source_features = {
        "xrp_bid": ("xrp.spot.okx.bid_price", "okx_spot_ticker"),
        "xrp_ask": ("xrp.spot.okx.ask_price", "okx_spot_ticker"),
        "basis_bid": ("xrp.quote_basis.okx.usdt_usd.best_bid", "okx_usdt_usd_ticker"),
        "basis_ask": ("xrp.quote_basis.okx.usdt_usd.best_ask", "okx_usdt_usd_ticker"),
        "basis_mid": ("xrp.quote_basis.okx.usdt_usd.mid_price", "okx_usdt_usd_ticker"),
    }

    def find_record(feature_id: str, source_id: str) -> dict[str, Any] | None:
        matches = [
            record for record in records
            if record.get("feature_id") == feature_id
            and any(
                isinstance(source, Mapping) and source.get("source_id") == source_id
                for source in record.get("sources", [])
            )
        ]
        return matches[0] if len(matches) == 1 else None

    components = {
        key: find_record(feature_id, source_id)
        for key, (feature_id, source_id) in source_features.items()
    }
    missing = sorted(key for key, record in components.items() if record is None)
    if missing:
        return [], {
            "schema_version": 1,
            "status": "NOT_AVAILABLE",
            "reason": "required_same_venue_quote_components_missing_or_ambiguous",
            "missing_components": missing,
            "model_eligible": False,
            "normalized_feature_count": 0,
        }

    ineligible = sorted(
        key for key, record in components.items()
        if record.get("model_eligible") is not True or record.get("quality_status") != "verified"
    )
    if ineligible:
        return [], {
            "schema_version": 1,
            "status": "NOT_ELIGIBLE",
            "reason": "one_or_more_quote_components_failed_source_freshness_or_quality_gates",
            "ineligible_components": ineligible,
            "component_eligibility_reasons": {
                key: record.get("eligibility_reason", "")
                for key, record in components.items()
                if key in ineligible
            },
            "model_eligible": False,
            "normalized_feature_count": 0,
        }

    event_times = {
        key: _from_iso8601(record["event_time_utc"], f"{key} event time")
        for key, record in components.items()
    }
    ages = {
        key: (captured - event_time).total_seconds()
        for key, event_time in event_times.items()
    }
    if any(age < 0 or age > MAX_LIVE_AGE_SECONDS for age in ages.values()):
        return [], {
            "schema_version": 1,
            "status": "NOT_FRESH",
            "reason": "quote_component_age_outside_live_limit",
            "component_ages_seconds": ages,
            "max_component_age_seconds": MAX_LIVE_AGE_SECONDS,
            "model_eligible": False,
            "normalized_feature_count": 0,
        }

    xrp_time = max(event_times["xrp_bid"], event_times["xrp_ask"])
    basis_time = max(event_times["basis_bid"], event_times["basis_ask"], event_times["basis_mid"])
    skew = abs((xrp_time - basis_time).total_seconds())
    if skew > OKX_QUOTE_BASIS_MAX_SKEW_SECONDS:
        return [], {
            "schema_version": 1,
            "status": "NOT_SYNCHRONIZED",
            "reason": "same_venue_xrp_usdt_and_usdt_usd_snapshot_skew_exceeds_limit",
            "component_event_times_utc": {key: _iso(value) for key, value in event_times.items()},
            "snapshot_skew_seconds": skew,
            "max_snapshot_skew_seconds": OKX_QUOTE_BASIS_MAX_SKEW_SECONDS,
            "component_ages_seconds": ages,
            "model_eligible": False,
            "normalized_feature_count": 0,
        }

    xrp_bid = _number(components["xrp_bid"]["value"], "OKX XRP-USDT bid", allow_zero=False)
    xrp_ask = _number(components["xrp_ask"]["value"], "OKX XRP-USDT ask", allow_zero=False)
    basis_bid = _number(components["basis_bid"]["value"], "OKX USDT-USD bid", allow_zero=False)
    basis_ask = _number(components["basis_ask"]["value"], "OKX USDT-USD ask", allow_zero=False)
    basis_mid = _number(components["basis_mid"]["value"], "OKX USDT-USD mid", allow_zero=False)
    if xrp_ask <= xrp_bid or basis_ask <= basis_bid or not basis_bid <= basis_mid <= basis_ask:
        return [], {
            "schema_version": 1,
            "status": "INVALID_QUOTE",
            "reason": "crossed_or_inconsistent_same_venue_quote_components",
            "model_eligible": False,
            "normalized_feature_count": 0,
        }

    normalized_bid = xrp_bid * basis_bid
    normalized_ask = xrp_ask * basis_ask
    normalized_mid = (normalized_bid + normalized_ask) / 2.0
    if not all(math.isfinite(value) and value > 0 for value in (normalized_bid, normalized_ask, normalized_mid)) or normalized_ask <= normalized_bid:
        return [], {
            "schema_version": 1,
            "status": "INVALID_DERIVED_QUOTE",
            "reason": "normalized_bid_ask_is_nonfinite_nonpositive_or_crossed",
            "model_eligible": False,
            "normalized_feature_count": 0,
        }
    spread_bps = (normalized_ask - normalized_bid) / normalized_mid * 10000.0

    xrp_source = next(source for source in components["xrp_bid"]["sources"] if source.get("source_id") == "okx_spot_ticker")
    basis_source = next(source for source in components["basis_mid"]["sources"] if source.get("source_id") == "okx_usdt_usd_ticker")
    combined_sources = [xrp_source, basis_source]
    event_s = _iso(max(xrp_time, basis_time))
    captured_s = _iso(captured)
    limitations = [
        "Derived from same-venue OKX XRP-USDT and USDT-USD top-of-book snapshots.",
        "Both provider snapshot timestamps must be no more than 60 seconds apart and each no more than 300 seconds old.",
        "The USD conversion uses observed USDT/USD bid and ask; no fixed 1:1 peg is assumed.",
        "The two source receipts share one OKX publisher-independence group and are not independent corroboration.",
        "Only top-of-book prices are normalized; depth levels and sequence continuity are not converted or admitted by this derivation.",
    ]
    values = {
        "best_bid": (normalized_bid, "USD/XRP"),
        "best_ask": (normalized_ask, "USD/XRP"),
        "mid_price": (normalized_mid, "USD/XRP"),
        "spread_bps": (spread_bps, "bps"),
    }
    derived = []
    for name, (value, unit) in values.items():
        feature_id = f"xrp.spot.okx.usd_normalized.{name}"
        record = _feature_record(
            feature_id=feature_id,
            value=value,
            unit=unit,
            event_time_utc=event_s,
            source_data_as_of_utc=event_s,
            captured_at_utc=captured_s,
            source_id="okx_spot_ticker+okx_usdt_usd_ticker",
            source_uri=xrp_source["source_uri"],
            raw_sha256=xrp_source["raw_content_sha256"],
            independence_group="okx",
            venue="OKX",
            instrument="XRP-USDT spot normalized with same-venue USDT-USD",
            currency_pair="XRP/USD",
            market_type="spot",
            model_eligible=True,
            quality_status="verified",
            limitations=limitations,
        )
        record["record_id"] = f"{feature_id}:{event_s}:okx_spot_ticker+okx_usdt_usd_ticker"
        record["sources"] = combined_sources
        derived.append(record)

    return derived, {
        "schema_version": 1,
        "status": "VERIFIED",
        "method": "same_venue_synchronized_top_of_book_product",
        "venue": "OKX",
        "component_event_times_utc": {key: _iso(value) for key, value in event_times.items()},
        "component_record_ids": {key: record["record_id"] for key, record in components.items()},
        "component_raw_sha256": {
            "okx_spot_ticker": xrp_source["raw_content_sha256"],
            "okx_usdt_usd_ticker": basis_source["raw_content_sha256"],
        },
        "component_ages_seconds": ages,
        "max_component_age_seconds": max(ages.values()),
        "snapshot_skew_seconds": skew,
        "max_snapshot_skew_seconds": OKX_QUOTE_BASIS_MAX_SKEW_SECONDS,
        "publisher_independence_groups": ["okx"],
        "publisher_independence_group_count": 1,
        "normalized_values": {
            "best_bid_usd": normalized_bid,
            "best_ask_usd": normalized_ask,
            "mid_price_usd": normalized_mid,
            "spread_bps": spread_bps,
        },
        "normalized_feature_count": len(derived),
        "model_eligible": True,
        "limitations": limitations,
    }


PARSERS = {
    "xrpl_inftf_server_info": _parse_xrpl_server_info,
    "xrpl_honeycluster_server_info": _parse_xrpl_server_info,
    "binance_spot_ticker": _parse_binance_ticker,
    "binance_spot_klines": _parse_binance_klines,
    "binance_perp_premium": _parse_binance_premium,
    "binance_perp_open_interest": _parse_binance_open_interest,
    "binance_perp_funding_history": _parse_binance_funding_history,
    "binance_perp_open_interest_history": _parse_binance_open_interest_history,
    "binance_perp_global_long_short_ratio": _parse_binance_global_long_short_ratio,
    "coinbase_spot_ticker": _parse_coinbase_ticker,
    "coinbase_spot_candles": _parse_coinbase_candles,
    "coinbase_spot_book": _parse_coinbase_book,
    "bitbank_spot_circuit_break": _parse_bitbank_circuit_break,
    "bitbank_spot_transactions": _parse_bitbank_transactions,
    "bitbank_spot_ticker": _parse_bitbank_ticker,
    "bitbank_spot_depth": _parse_bitbank_depth,
    "kraken_spot_ticker": _parse_kraken_ticker,
    "bitstamp_spot_ticker": _parse_bitstamp_ticker,
    "bitstamp_spot_depth": _parse_bitstamp_depth,
    "kraken_spot_depth": _parse_kraken_depth,
    "okx_spot_ticker": _parse_okx_ticker,
    "okx_usdt_usd_ticker": _parse_okx_usdt_usd_ticker,
    "okx_spot_depth": _parse_okx_depth,
    "bybit_spot_ticker": _parse_bybit_ticker,
    "bybit_spot_depth": _parse_bybit_depth,
    "bybit_linear_ticker": _parse_bybit_linear_ticker,
    "bybit_linear_open_interest": _parse_bybit_linear_open_interest_history,
    "bybit_linear_funding_history": _parse_bybit_linear_funding_history,
    "deribit_xrp_usdc_perpetual_ticker": _parse_deribit_xrp_usdc_perpetual_ticker,
    "deribit_xrp_usdc_perpetual_order_book": _parse_deribit_xrp_usdc_perpetual_order_book,
    "binance_spot_depth": _parse_binance_depth,
    "xrp_etf_flows_aggregator": _raw_only_xrp_insights_etf_flows,
    "xrp_exchange_balances_json": _raw_only_xrp_exchange_balances,
    "xrp_etf_flows_csv": _raw_only_xrp_insights_etf_csv,
    "xrp_etf_xrpr_issuer_page": _raw_only_xrpr_issuer_page,
    "xrp_etf_bitwise_issuer_page": _raw_only_bitwise_xrp_etf_page,
    "xrp_etf_grayscale_gxrp_issuer_page": _raw_only_grayscale_gxrp_issuer_page,
    "xrp_etf_franklin_xrpz_issuer_page": _raw_only_franklin_xrpz_issuer_page,
    "xrp_etf_canary_xrpc_issuer_page": _raw_only_canary_xrpc_issuer_page,
    "xrp_etf_21shares_toxr_issuer_page": _raw_only_21shares_toxr_issuer_page,
    "ripple_rlusd_transparency_dashboard": _raw_only_ripple_rlusd_transparency_page,
    "xrpldashboard_rlusd_cross_chain_supply": _raw_only_xrpldashboard_rlusd_page,
    "circle_usdc_transparency_dashboard": _raw_only_circle_transparency_page,
    "sbi_vc_trade_lending_page": _raw_only_sbi_vc_trade_lending_page,
    "morpho_cbxrp_market_parameters": _raw_only_morpho_cbxrp_market_parameters,
    "morpho_cbxrp_market_state": _raw_only_morpho_cbxrp_market_state,
    "morpho_cbxrp_market_liquidity": _raw_only_morpho_cbxrp_market_liquidity,
    "morpho_cbxrp_market_state_history": _raw_only_morpho_cbxrp_market_state_history,
    "morpho_cbxrp_oracle_state": _raw_only_morpho_cbxrp_oracle_state,
    "morpho_cbxrp_token_metadata": _raw_only_morpho_token_metadata,
    "morpho_usdc_token_metadata": _raw_only_morpho_token_metadata,
    "morpho_base_chain_indexer_tip": _raw_only_morpho_base_chain_indexer_tip,
    "coinbase_cbxrp_proof_of_reserves": _raw_only_coinbase_cbxrp_proof_of_reserves,
    "cftc_contract_status_index": _parse_cftc_contract_status_index,
    "cftc_tff_financial_futures": _parse_cftc_tff,
    "cftc_legacy_futures_only": _parse_cftc_legacy_futures_only,
}


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        handle.write(_canonical(value))
        handle.write("\n")


def _feature_identity(record: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        record["asset"],
        record["feature_id"],
        record["event_time_utc"],
        record.get("venue"),
        record.get("instrument"),
        record.get("currency_pair"),
        record.get("market_type"),
        tuple(sorted(source["source_id"] for source in record["sources"])),
    )


def _feature_semantics(record: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        record["value"],
        record["unit"],
        record["source_data_as_of_utc"],
        record["quality_status"],
        record["model_eligible"],
    )


def _base_feature_record_id(record_id: str) -> str:
    return re.sub(r":v[0-9]+$", "", record_id)


def _prepare_feature_delta(
    history: list[dict[str, Any]],
    current_records: list[dict[str, Any]],
    *,
    captured_at_utc: str,
    store_cutoff_utc: str,
) -> list[dict[str, Any]]:
    """Persist only new or revised features; raw receipts remain per-run."""
    latest_by_identity: dict[tuple[Any, ...], dict[str, Any]] = {}
    for record in history:
        identity = _feature_identity(record)
        previous = latest_by_identity.get(identity)
        if previous is None or record["feature_version"] > previous["feature_version"]:
            latest_by_identity[identity] = record

    delta: list[dict[str, Any]] = []
    for raw_record in current_records:
        candidate = dict(raw_record)
        candidate["ingested_at_utc"] = store_cutoff_utc
        candidate["revision_available_at_utc"] = store_cutoff_utc
        if not candidate.get("model_eligible", False):
            candidate["record_id"] = f"{candidate['record_id']}:excluded:{captured_at_utc}"
            delta.append(candidate)
            continue

        identity = _feature_identity(candidate)
        previous = latest_by_identity.get(identity)
        if previous is None:
            candidate["feature_version"] = 1
            candidate["revision_status"] = "original"
            candidate["supersedes_record_id"] = None
            delta.append(candidate)
            latest_by_identity[identity] = candidate
            continue
        if _feature_semantics(previous) == _feature_semantics(candidate):
            continue
        if candidate["unit"] != previous["unit"]:
            raise XRPIngestionError("feature unit changed across point-in-time snapshots")

        version = previous["feature_version"] + 1
        candidate["record_id"] = f"{_base_feature_record_id(candidate['record_id'])}:v{version}"
        candidate["feature_version"] = version
        candidate["revision_status"] = "revised"
        candidate["supersedes_record_id"] = previous["record_id"]
        delta.append(candidate)
        latest_by_identity[identity] = candidate
    return delta


def _normalize_walk_forward_horizons(value: str | tuple[str, ...] | list[str]) -> tuple[str, ...]:
    if isinstance(value, str):
        parts = value.split(",")
    elif isinstance(value, (tuple, list)):
        parts = list(value)
    else:
        raise XRPIngestionError("walk_forward_horizons must be a comma-separated string, tuple or list")
    if not parts or all(isinstance(part, str) and not part.strip() for part in parts):
        raise XRPIngestionError("walk_forward_horizons must contain at least one supported horizon")
    normalized: list[str] = []
    for part in parts:
        if not isinstance(part, str) or not part.strip():
            raise XRPIngestionError("walk_forward_horizons must contain non-empty horizon labels")
        label = part.strip().lower()
        if label not in WALK_FORWARD_HORIZON_SECONDS:
            raise XRPIngestionError(f"unsupported walk-forward horizon: {label}")
        if label in normalized:
            raise XRPIngestionError(f"duplicate walk-forward horizon: {label}")
        normalized.append(label)
    return tuple(normalized)


def _walk_forward_report(
    store: HistoricalFeatureStore,
    *,
    evaluation_as_of_utc: str,
    horizons: tuple[str, ...] | list[str] | str = DEFAULT_WALK_FORWARD_HORIZONS,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    horizon_labels = _normalize_walk_forward_horizons(horizons)
    history = store.records_through("XRP", evaluation_as_of_utc)
    evaluations: dict[str, Any] = {}
    configurations = (
        {
            "key": "binance_xrpusdt",
            "feature_id": "xrp.spot.binance.1h.close_price",
            "venue": "binance",
            "currency_pair": "XRP/USDT",
        },
        {
            "key": "coinbase_xrpusd",
            "feature_id": "xrp.spot.coinbase.1h.close_price",
            "venue": "coinbase",
            "currency_pair": "XRP/USD",
        },
    )
    for config in configurations:
        for horizon_label in horizon_labels:
            horizon_seconds = WALK_FORWARD_HORIZON_SECONDS[horizon_label]
            evaluation_key = f"{config['key']}_{horizon_label}"
            try:
                result = evaluate_chronological_walk_forward(
                    history,
                    feature_id=config["feature_id"],
                    evaluation_as_of_utc=evaluation_as_of_utc,
                    horizon_seconds=horizon_seconds,
                    embargo_seconds=horizon_seconds,
                    min_train_samples=100,
                    min_out_of_sample_samples=100,
                    target_tolerance_seconds=300,
                    max_origin_age_seconds=3600,
                    expected_cadence_seconds=WALK_FORWARD_FEATURE_CADENCE_SECONDS,
                    venue=config["venue"],
                    currency_pair=config["currency_pair"],
                )
                result = dict(result)
                result["horizon_label"] = horizon_label
                evaluations[evaluation_key] = result
            except WalkForwardEvaluationError as exc:
                evaluations[evaluation_key] = {
                    "status": "BLOCKED",
                    "reason": str(exc),
                    "venue": config["venue"],
                    "currency_pair": config["currency_pair"],
                    "feature_id": config["feature_id"],
                    "horizon_label": horizon_label,
                    "horizon_seconds": horizon_seconds,
                    "embargo_seconds": horizon_seconds,
                    "forecast_count": 0,
                    "forecasts": [],
                    "live_forecast_issued": False,
                    "paper_trade_executed": False,
                }
    forecast_count = sum(
        int(result.get("forecast_count", 0))
        for result in evaluations.values()
    )
    statuses = {result.get("status", "UNKNOWN") for result in evaluations.values()}
    all_venue_horizon_pairs_scored = (
        len(evaluations) == len(configurations) * len(horizon_labels)
        and bool(evaluations)
        and all(result.get("status") == "SCORED" for result in evaluations.values())
    )
    all_horizons_scored = all(
        all(
            evaluations.get(f"{config['key']}_{horizon_label}", {}).get("status") == "SCORED"
            for config in configurations
        )
        for horizon_label in horizon_labels
    )
    if all_venue_horizon_pairs_scored:
        overall_status = "SCORED"
    elif "SCORED" in statuses or "BLOCKED" in statuses:
        overall_status = "PARTIAL_OR_BLOCKED"
    else:
        overall_status = "INSUFFICIENT_HISTORY"
    report = {
        "schema_version": 1,
        "artifact_type": "xrp_historical_walk_forward_evaluation",
        "evaluation_matrix_version": WALK_FORWARD_REPORT_VERSION,
        "evaluation_as_of_utc": evaluation_as_of_utc,
        "history_record_count": len(history),
        "feature_store_snapshot_count": store.snapshot_count(),
        "requested_horizons": list(horizon_labels),
        "requested_horizons_seconds": [WALK_FORWARD_HORIZON_SECONDS[label] for label in horizon_labels],
        "evaluation_count": len(evaluations),
        "overall_status": overall_status,
        "all_venues_scored": all_venue_horizon_pairs_scored,
        "all_venue_horizon_pairs_scored": all_venue_horizon_pairs_scored,
        "all_horizons_scored": all_horizons_scored,
        "forecast_count": forecast_count,
        "evaluations": evaluations,
        "historical_backtest_only": True,
        "live_forecast_issued": False,
        "paper_trade_executed": False,
        "model_eligible": False,
        "oos_dependence_policy": (
            "Origins remain hourly. For horizons longer than one hour, target windows overlap and "
            "out-of-sample scores are dependent. The evaluator emits a greedy non-overlapping-target "
            "effective-sample-size measure and paired temporal/source-clustered moving-block bootstrap "
            "diagnostics for deterministic-baseline comparisons against the naive class-prior baseline. "
            "These diagnostics are not policy-v6 candidate-versus-four-baseline uncertainty evidence: "
            "no trained XRP candidate exists; each current single-venue target lineage yields only one "
            "source cluster; source-cluster cadence is inferred rather than declared; and the defaults "
            "use 1,000 resamples, 30 paired origins and 95% confidence rather than policy v6's 10,000 "
            "resamples, 100 paired origins and 99.375% individual confidence. Multi-publisher target "
            "aggregates remain unclustered. Residual serial dependence and shared-source correlation "
            "remain unresolved. Results remain descriptive and model-ineligible."
        ),
        "limitations": [
            "These are chronological historical baseline evaluations, not live directional forecasts.",
            "The evaluator uses Binance XRP/USDT and Coinbase XRP/USD hourly close features across the configured horizon matrix.",
            "The hourly schedule evaluates only 1h; the daily 00:15 UTC schedule and manual dispatch evaluate 1h, 4h, 24h, 7d and 30d.",
            "Every horizon uses an embargo equal to its horizon and requires at least 100 point-in-time training examples and 100 out-of-sample origins; insufficient history is reported, never relaxed.",
            "Origins remain hourly and target windows overlap for horizons longer than one hour. The evaluator reports a greedy non-overlapping-target effective sample size and paired temporal/source-clustered moving-block bootstrap diagnostics for deterministic-baseline-versus-naive comparisons, but these are not policy-v6 candidate-readiness evidence: there is no trained XRP candidate, each single-venue target lineage yields one source cluster, source-cluster cadence is inferred rather than declared, and the defaults are 1,000 resamples, 30 paired origins and 95% confidence. Policy v6 requires candidate comparisons against all four baselines in both out-of-sample and independent shadow cohorts, 10,000 resamples, at least 100 paired origins, at least five independently receipted source clusters with a full block per cluster, declared source cadence and 99.375% individual confidence for 95% familywise coverage.",
            "The feature store cache is derived and evictable; raw per-run artifacts are the source receipts.",
            "Rolling temporal temperature scaling is applied only to deterministic baseline probabilities using earlier resolved out-of-sample outcomes; this is not a trained model or independent shadow evaluation.",
            "Shadow evaluation remains unimplemented. A separate univariate PSI drift report is generated by the scheduled collector but does not measure label/concept drift or authorize forecasts.",
        ],
    }
    return report, history

def _response_received_at(response: Mapping[str, Any], fallback: datetime) -> datetime:
    """Use the local response-completion time; deterministic fetchers fall back to run start."""
    received_at = response.get("received_at_utc")
    if received_at is None:
        return fallback
    parsed = _from_iso8601(received_at, "fetcher received_at_utc")
    return max(fallback, parsed)


def _default_public_fetcher(source_id: str, url: str) -> Mapping[str, Any]:
    if source_id.startswith("sec_edgar_document_"):
        response = fetch_sec_document(source_id, url)
    elif source_id.startswith("sec_edgar_"):
        response = fetch_sec_json(source_id, url)
    elif source_id in XRPL_NODE_SOURCES:
        response = fetch_public_rpc(source_id, url)
    elif source_id in {"xrp_etf_xrpr_issuer_page", "xrp_etf_bitwise_issuer_page", "xrp_etf_grayscale_gxrp_issuer_page", "xrp_etf_franklin_xrpz_issuer_page", "xrp_etf_canary_xrpc_issuer_page", "xrp_etf_21shares_toxr_issuer_page", "ripple_rlusd_transparency_dashboard", "xrpldashboard_rlusd_cross_chain_supply", "circle_usdc_transparency_dashboard", "sbi_vc_trade_lending_page", "coinbase_cbxrp_proof_of_reserves", "cftc_contract_status_index", "cftc_tff_financial_futures", "cftc_legacy_futures_only"} or source_id in EVENT_SOURCE_CAPTURE_BY_ID:
        response = fetch_public_html(source_id, url)
    elif source_id == "xrp_etf_flows_csv":
        response = fetch_public_csv(source_id, url)
    else:
        response = fetch_public_json(source_id, url)
    return {**response, "received_at_utc": _iso(datetime.now(timezone.utc))}


def _run_coinbase_candle_backfill(
    *,
    fetcher: Callable[[str, str], Mapping[str, Any]],
    archive: RawReceiptArchive,
    captured: datetime,
    captured_s: str,
    oldest_open: datetime,
    days: int,
    receipts: list[dict[str, Any]],
    records: list[dict[str, Any]],
    failures: list[dict[str, Any]],
    raw_only: list[dict[str, Any]],
) -> dict[str, Any]:
    ranges = _coinbase_candle_backfill_ranges(oldest_open, days)
    state = {
        "status": "RUNNING",
        "mode": "MANUAL_ONLY_ADDITIONAL_HISTORY",
        "requested_days_before_oldest_latest_page_candle": days,
        "baseline_oldest_candle_open_utc": _iso(oldest_open),
        "range_start_utc": _iso(ranges[0][0]),
        "range_end_utc": _iso(ranges[-1][1]),
        "pages_requested": len(ranges),
        "pages_completed": 0,
        "pages_failed": 0,
        "empty_pages": 0,
        "candles_ingested": 0,
        "max_candles_per_request": COINBASE_CANDLES_PER_REQUEST,
        "max_days_per_invocation": MAX_COINBASE_BACKFILL_DAYS,
        "page_delay_seconds": COINBASE_BACKFILL_PAGE_DELAY_SECONDS,
    }
    observed_candles = set()
    latest_source_capture = captured
    parser = PARSERS["coinbase_spot_candles"]
    for page_index, (page_start, page_end) in enumerate(ranges, start=1):
        page_source_id = f"coinbase_spot_candles_backfill_page_{page_index:03d}"
        page_url = _coinbase_candle_page_url(page_start, page_end)
        response: Mapping[str, Any] | None = None
        raw_bytes: bytes | None = None
        parsed_records = []
        source_as_of = None
        source_eligible = False
        reason = ""
        source_captured = captured
        source_captured_s = captured_s
        try:
            response = fetcher("coinbase_spot_candles", page_url)
            if not isinstance(response, Mapping):
                raise XRPIngestionError("Coinbase backfill fetcher response must be a mapping")
            source_captured = _response_received_at(response, captured)
            source_captured_s = _iso(source_captured)
            latest_source_capture = max(latest_source_capture, source_captured)
            raw_bytes = response.get("raw_bytes")
            payload = response.get("payload")
            if not isinstance(raw_bytes, bytes) or not raw_bytes:
                raise XRPIngestionError("Coinbase backfill raw response must be non-empty bytes")
            digest = hashlib.sha256(raw_bytes).hexdigest()
            parsed_records, source_as_of, source_eligible, reason = parser(
                payload,
                source_id=page_source_id,
                url=page_url,
                digest=digest,
                captured=source_captured,
                page_start_utc=_iso(page_start),
                page_end_utc=_iso(page_end),
            )
        except Exception as exc:
            failure = _source_failure_record(page_source_id, page_url, source_captured_s, exc)
            failure.update({
                "source_family_id": "coinbase_spot_candles",
                "page_index": page_index,
            })
            if isinstance(response, Mapping) and isinstance(raw_bytes, bytes) and raw_bytes:
                raw_reason = f"source_processing_failure:{type(exc).__name__}"
                receipt = archive.store(
                    source_id=page_source_id,
                    source_uri=page_url,
                    captured_at_utc=source_captured_s,
                    raw_bytes=raw_bytes,
                    source_data_as_of_utc=None,
                    model_eligible=False,
                    raw_only_reason=raw_reason,
                    source_http_date=response.get("http_date"),
                    source_http_headers=response.get("http_headers"),
                )
                receipts.append(receipt)
                raw_only.append(
                    {
                        "source_id": page_source_id,
                        "reason": raw_reason,
                        "receipt_id": receipt["receipt_id"],
                    }
                )
                failure["raw_receipt_id"] = receipt["receipt_id"]
                failure["raw_content_sha256"] = receipt["raw_content_sha256"]
            failures.append(failure)
            state["pages_failed"] += 1
        else:
            receipt_reason = reason or ("" if source_eligible else "coinbase_backfill_page_not_model_eligible")
            receipt = archive.store(
                source_id=page_source_id,
                source_uri=page_url,
                captured_at_utc=source_captured_s,
                raw_bytes=raw_bytes,
                source_data_as_of_utc=source_as_of,
                model_eligible=source_eligible,
                raw_only_reason=receipt_reason,
                source_http_date=response.get("http_date"),
                    source_http_headers=response.get("http_headers"),
            )
            receipts.append(receipt)
            records.extend(parsed_records)
            state["pages_completed"] += 1
            if not parsed_records:
                state["empty_pages"] += 1
            for item in parsed_records:
                observed_candles.add(item["event_time_utc"])
            if reason:
                raw_only.append(
                    {
                        "source_id": page_source_id,
                        "reason": reason,
                        "receipt_id": receipt["receipt_id"],
                    }
                )
        if page_index < len(ranges):
            time.sleep(COINBASE_BACKFILL_PAGE_DELAY_SECONDS)

    state["candles_ingested"] = len(observed_candles)
    state["latest_source_capture_at_utc"] = _iso(latest_source_capture)
    if state["pages_failed"]:
        state["status"] = "PARTIAL" if state["pages_completed"] else "FAILED"
    else:
        state["status"] = "COMPLETED"
    return state



def _is_immutable_sec_accession_document(source_id: Any, source_uri: Any) -> bool:
    """Accept only exact SEC accession documents, not mutable issuer pages or search endpoints."""
    if not isinstance(source_id, str) or not isinstance(source_uri, str):
        return False
    match = re.fullmatch(
        r"sec_edgar_document_([a-z0-9]+)_([0-9]{10}-[0-9]{2}-[0-9]{6})",
        source_id,
    )
    if match is None:
        return False
    entity_id, accession = match.groups()
    issuer = next((item for item in SEC_ISSUERS if item["entity_id"] == entity_id), None)
    if issuer is None:
        return False
    try:
        parsed = urlsplit(source_uri)
    except ValueError:
        return False
    if (
        parsed.scheme != "https"
        or parsed.hostname != "www.sec.gov"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port is not None
        or parsed.query
        or parsed.fragment
        or "%" in parsed.path
    ):
        return False
    path_match = re.fullmatch(
        r"/Archives/edgar/data/([0-9]+)/([0-9]{18})/([^/]+)",
        parsed.path,
    )
    if path_match is None:
        return False
    cik, compact_accession, document_name = path_match.groups()
    return (
        int(cik) == int(issuer["cik"])
        and compact_accession == accession.replace("-", "")
        and document_name not in {"", ".", ".."}
        and ".." not in document_name
    )


def _attach_immutable_sec_event_receipts(
    event_records: Sequence[Mapping[str, Any]],
    raw_receipts: Sequence[Mapping[str, Any]] | None,
    data_cutoff_utc: str,
) -> tuple[list[Any], dict[str, Any]]:
    """Attach only exact, cutoff-visible SEC accession-document receipts to event versions.

    A recapture is a new known-at time. The old unreceipted registry timestamp is
    preserved as history and is never reused as the receipt capture time.
    """
    summary = {
        "status": "NOT_PROVIDED" if raw_receipts is None else "NO_MATCHING_IMMUTABLE_SEC_RECEIPTS",
        "candidate_receipt_count": 0,
        "linked_event_count": 0,
        "unique_receipt_count": 0,
        "ambiguous_event_count": 0,
        "future_receipt_count": 0,
        "cutoff_utc": data_cutoff_utc,
    }
    if raw_receipts is None:
        return [dict(record) if isinstance(record, Mapping) else record for record in event_records], summary
    if not isinstance(raw_receipts, Sequence) or isinstance(raw_receipts, (str, bytes)):
        raise XRPIngestionError("raw_receipts must be a sequence before SEC event receipt linkage")
    cutoff = _from_iso8601(data_cutoff_utc, "event receipt data cutoff")
    by_url: dict[str, list[tuple[datetime, Mapping[str, Any]]]] = {}
    for index, receipt in enumerate(raw_receipts):
        if not isinstance(receipt, Mapping):
            continue
        source_id = receipt.get("source_id")
        source_uri = receipt.get("source_uri")
        if not _is_immutable_sec_accession_document(source_id, source_uri):
            continue
        summary["candidate_receipt_count"] += 1
        captured_at = _from_iso8601(
            receipt.get("captured_at_utc"),
            f"raw_receipts[{index}].captured_at_utc",
        )
        if captured_at > cutoff:
            summary["future_receipt_count"] += 1
            continue
        by_url.setdefault(source_uri, []).append((captured_at, receipt))

    output: list[Any] = []
    linked_receipt_ids: set[str] = set()
    for index, record in enumerate(event_records):
        if not isinstance(record, Mapping):
            output.append(record)
            continue
        item = dict(record)
        source_url = item.get("source_url")
        if not isinstance(source_url, str) or not source_url.startswith(
            "https://www.sec.gov/Archives/edgar/data/"
        ):
            output.append(item)
            continue
        candidates = by_url.get(source_url, [])
        if not candidates:
            output.append(item)
            continue
        latest_capture = max(captured_at for captured_at, _ in candidates)
        latest = [receipt for captured_at, receipt in candidates if captured_at == latest_capture]
        if len(latest) != 1:
            summary["ambiguous_event_count"] += 1
            output.append(item)
            continue
        receipt = latest[0]
        receipt_hash = receipt.get("raw_content_sha256")
        receipt_id = receipt.get("receipt_id")
        receipt_source_id = receipt.get("source_id")
        receipt_capture = receipt.get("captured_at_utc")
        raw_retained = receipt.get("raw_bytes_retained")
        if (
            not isinstance(receipt_hash, str)
            or not _SHA256_RE.fullmatch(receipt_hash)
            or not isinstance(receipt_id, str)
            or not _SHA256_RE.fullmatch(receipt_id)
            or not isinstance(receipt_capture, str)
            or not isinstance(receipt_source_id, str)
            or not isinstance(raw_retained, bool)
        ):
            raise XRPIngestionError("SEC event receipt does not match the canonical receipt identity fields")
        canonical_receipt_payload = {
            key: value for key, value in receipt.items() if key != "receipt_id"
        }
        expected_receipt_id = hashlib.sha256(
            _canonical(canonical_receipt_payload).encode("utf-8")
        ).hexdigest()
        if receipt_id != expected_receipt_id:
            raise XRPIngestionError(
                "SEC event receipt ID does not match canonical receipt metadata"
            )
        history = item.get("source_capture_history", [])
        if not isinstance(history, list):
            raise XRPIngestionError(f"event_records[{index}].source_capture_history must be a list")
        previous = {
            "capture_method": "legacy_registry_capture_without_canonical_receipt",
            "source_id": item.get("source_id"),
            "captured_at_utc": item.get("captured_at_utc"),
            "available_at_utc": item.get("available_at_utc"),
            "raw_source_sha256": item.get("raw_source_sha256"),
            "receipt_id": None,
            "raw_bytes_retained": None,
        }
        if (
            isinstance(previous["source_id"], str)
            and isinstance(previous["captured_at_utc"], str)
            and isinstance(previous["available_at_utc"], str)
            and previous not in history
        ):
            history = [*history, previous]
        current = {
            "capture_method": "immutable_sec_accession_document_recapture",
            "source_id": receipt_source_id,
            "captured_at_utc": receipt_capture,
            "available_at_utc": receipt_capture,
            "raw_source_sha256": receipt_hash,
            "receipt_id": receipt_id,
            "raw_bytes_retained": raw_retained,
        }
        history = [entry for entry in history if entry != current]
        history.append(current)
        item["source_capture_history"] = history
        item["receipt_linkage_method"] = "immutable_sec_accession_document_recapture"
        item["captured_at_utc"] = receipt_capture
        item["available_at_utc"] = receipt_capture
        item["raw_source_sha256"] = receipt_hash
        summary["linked_event_count"] += 1
        linked_receipt_ids.add(receipt_id)
        output.append(item)
    summary["unique_receipt_count"] = len(linked_receipt_ids)
    if summary["linked_event_count"]:
        summary["status"] = "LINKED"
    return output, summary


def _event_source_capture_due(
    run_started_at: datetime,
    requested: bool | None,
) -> bool:
    """Capture curated event pages daily at the 00:15 UTC run, or on explicit request."""
    if requested is not None:
        if not isinstance(requested, bool):
            raise XRPIngestionError("capture_event_sources must be a boolean or None")
        return requested
    if run_started_at.tzinfo is None:
        return False
    utc = run_started_at.astimezone(timezone.utc)
    return utc.hour == 0 and utc.minute >= 15


class _VisibleHTMLTextParser(HTMLParser):
    """Extract visible text plus safe, non-executable page metadata and JSON-LD."""

    _BLOCK_TAGS = frozenset({
        "address", "article", "aside", "blockquote", "body", "br", "caption",
        "dd", "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer",
        "form", "h1", "h2", "h3", "h4", "h5", "h6", "head", "header", "hr",
        "html", "li", "main", "nav", "ol", "p", "pre", "section", "table",
        "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
    })
    _IGNORED_TAGS = frozenset({"script", "style", "noscript", "template"})
    _METADATA_FIELDS = frozenset({
        "description", "og:title", "og:description", "twitter:title",
        "twitter:description", "article:published_time", "article:modified_time",
    })
    _JSON_DATA_SCRIPT_IDS = frozenset({"__next_data__", "__nuxt_data__", "__initial_state__"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._ignored_stack: list[str] = []
        self._json_data_buffer: list[str] | None = None

    @staticmethod
    def _json_string_values(value: Any) -> list[str]:
        if isinstance(value, str):
            return [value]
        if isinstance(value, list):
            return [item for child in value for item in _VisibleHTMLTextParser._json_string_values(child)]
        if isinstance(value, dict):
            return [item for child in value.values() for item in _VisibleHTMLTextParser._json_string_values(child)]
        return []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        normalized_tag = tag.casefold()
        attr_map = {key.casefold(): value or "" for key, value in attrs}
        if normalized_tag == "meta" and not self._ignored_stack:
            field = (attr_map.get("property") or attr_map.get("name") or "").casefold()
            content = attr_map.get("content", "")
            if field in self._METADATA_FIELDS and content:
                self.parts.extend((" ", content, " "))
        if normalized_tag == "script":
            script_type = attr_map.get("type", "").split(";", 1)[0].strip().casefold()
            script_id = attr_map.get("id", "").casefold()
            json_script = (
                script_type == "application/ld+json"
                or (script_type == "application/json" and script_id in self._JSON_DATA_SCRIPT_IDS)
            )
            self._ignored_stack.append("script")
            if json_script and len(self._ignored_stack) == 1:
                self._json_data_buffer = []
            return
        if normalized_tag in self._IGNORED_TAGS:
            self._ignored_stack.append(normalized_tag)
        elif not self._ignored_stack and normalized_tag in self._BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        normalized_tag = tag.casefold()
        if normalized_tag == "script" and self._json_data_buffer is not None:
            raw_json = "".join(self._json_data_buffer)
            try:
                parsed_json = json.loads(raw_json)
            except (TypeError, ValueError):
                parsed_json = None
            if parsed_json is not None:
                self.parts.extend((" ", " ".join(self._json_string_values(parsed_json)), " "))
            self._json_data_buffer = None
        if self._ignored_stack:
            for index in range(len(self._ignored_stack) - 1, -1, -1):
                if self._ignored_stack[index] == normalized_tag:
                    del self._ignored_stack[index:]
                    return
        if not self._ignored_stack and normalized_tag in self._BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self._json_data_buffer is not None:
            self._json_data_buffer.append(data)
        elif not self._ignored_stack:
            self.parts.append(data)


def _normalize_event_marker_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value)
    return re.sub(r"\s+", " ", normalized).strip().casefold()


def _normalized_event_source_html_text(raw_bytes: bytes) -> str:
    """Normalize visible HTML text for exact marker checks without changing receipt hashes."""
    if not isinstance(raw_bytes, bytes) or not raw_bytes:
        raise XRPIngestionError("event source HTML must be non-empty bytes")
    parser = _VisibleHTMLTextParser()
    parser.feed(raw_bytes.decode("utf-8", errors="replace"))
    parser.close()
    return _normalize_event_marker_text("".join(parser.parts))


def _capture_public_event_sources(
    registry_path: str | Path | None,
    *,
    fetcher: Callable[[str, str], Mapping[str, Any]],
    archive: RawReceiptArchive,
    captured: datetime,
    receipts: list[dict[str, Any]],
    failures: list[dict[str, Any]],
    raw_only: list[dict[str, Any]],
) -> dict[str, Any]:
    """Capture a bounded set of dated primary pages as digest-only event receipts."""
    path = (
        Path(registry_path)
        if registry_path is not None
        else Path(__file__).resolve().parents[2]
        / "research"
        / "xrp_intelligence"
        / "event_registry_current.json"
    )
    summary: dict[str, Any] = {
        "status": "NOT_SCHEDULED",
        "requested_event_count": len(EVENT_SOURCE_CAPTURE_SPECS),
        "captured_event_count": 0,
        "marker_mismatch_count": 0,
        "failed_event_count": 0,
        "registry_event_mismatch_count": 0,
        "digest_only_receipt_count": 0,
        "receipt_ids": [],
        "latest_source_capture_utc": _iso(captured),
        "model_eligible": False,
        "event_discovery_implemented": False,
    }
    if not path.is_file():
        summary["status"] = "REGISTRY_MISSING"
        return summary
    try:
        registry = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise XRPIngestionError(f"event registry cannot be read for primary-source capture: {exc}") from exc
    if (
        not isinstance(registry, Mapping)
        or registry.get("artifact_type") != "barrot.xrp.event_registry"
        or not isinstance(registry.get("events"), list)
    ):
        raise XRPIngestionError("event registry schema is invalid for primary-source capture")

    event_records = registry["events"]
    latest_capture = captured
    for spec in EVENT_SOURCE_CAPTURE_SPECS:
        matches = [
            item for item in event_records
            if isinstance(item, Mapping)
            and item.get("event_id") == spec["event_id"]
            and item.get("source_id") == spec["source_id"]
            and item.get("source_url") == spec["source_uri"]
            and item.get("source_status") == "verified"
        ]
        if len(matches) != 1:
            summary["registry_event_mismatch_count"] += 1
            continue

        response: Mapping[str, Any] | None = None
        raw_bytes: bytes | None = None
        source_captured = captured
        source_captured_s = _iso(captured)
        try:
            response = fetcher(spec["source_id"], spec["source_uri"])
            if not isinstance(response, Mapping):
                raise XRPIngestionError("event source fetcher response must be a mapping")
            source_captured = _response_received_at(response, captured)
            source_captured_s = _iso(source_captured)
            raw_bytes = response.get("raw_bytes")
            if not isinstance(raw_bytes, bytes) or not raw_bytes:
                raise XRPIngestionError("event source response must contain non-empty raw bytes")
            if len(raw_bytes) > MAX_RESPONSE_BYTES:
                raise XRPIngestionError("event source response exceeds the public capture size limit")
            normalized_html_text = _normalized_event_source_html_text(raw_bytes)
            missing_markers = [
                marker for marker in spec["required_markers"]
                if _normalize_event_marker_text(marker) not in normalized_html_text
            ]
            if missing_markers:
                receipt_reason = "event_source_marker_validation_failed"
                retention_reason = (
                    "Marker validation failed; retain only the SHA-256 receipt and do not link this capture to the event."
                )
            else:
                receipt_reason = DIGEST_ONLY_RAW_SOURCE_REASONS[spec["source_id"]]
                retention_reason = receipt_reason
        except Exception as exc:
            failure = _source_failure_record(
                spec["source_id"], spec["source_uri"], source_captured_s, exc
            )
            failure.update({
                "event_id": spec["event_id"],
                "capture_family": "curated_primary_event_source",
            })
            if isinstance(response, Mapping) and isinstance(raw_bytes, bytes) and raw_bytes:
                receipt = archive.store(
                    source_id=spec["source_id"],
                    source_uri=spec["source_uri"],
                    captured_at_utc=source_captured_s,
                    raw_bytes=raw_bytes,
                    source_data_as_of_utc=None,
                    model_eligible=False,
                    raw_only_reason=f"source_processing_failure:{type(exc).__name__}",
                    source_http_date=response.get("http_date"),
                    source_http_headers=response.get("http_headers"),
                    retain_raw_bytes=False,
                    raw_retention_reason="Source processing failed; retain only the SHA-256 receipt.",
                )
                receipts.append(receipt)
                failure["raw_receipt_id"] = receipt["receipt_id"]
                failure["raw_content_sha256"] = receipt["raw_content_sha256"]
            failures.append(failure)
            summary["failed_event_count"] += 1
            continue

        # Archive writes remain outside the fetch/validation exception handler:
        # receipt-store corruption must fail the ingestion run closed.
        receipt = archive.store(
            source_id=spec["source_id"],
            source_uri=spec["source_uri"],
            captured_at_utc=source_captured_s,
            raw_bytes=raw_bytes,
            source_data_as_of_utc=None,
            model_eligible=False,
            raw_only_reason=receipt_reason,
            source_http_date=response.get("http_date"),
            source_http_headers=response.get("http_headers"),
            retain_raw_bytes=False,
            raw_retention_reason=retention_reason,
        )
        receipts.append(receipt)
        raw_only.append({
            "source_id": spec["source_id"],
            "reason": receipt_reason,
            "receipt_id": receipt["receipt_id"],
        })
        summary["receipt_ids"].append(receipt["receipt_id"])
        summary["digest_only_receipt_count"] += 1
        latest_capture = max(latest_capture, source_captured)
        summary["latest_source_capture_utc"] = _iso(latest_capture)
        if missing_markers:
            failure = _source_failure_record(
                spec["source_id"],
                spec["source_uri"],
                source_captured_s,
                XRPIngestionError(
                    "event source page did not contain all expected event identity markers"
                ),
            )
            failure.update({
                "event_id": spec["event_id"],
                "capture_family": "curated_primary_event_source",
                "missing_markers": missing_markers,
                "raw_receipt_id": receipt["receipt_id"],
                "raw_content_sha256": receipt["raw_content_sha256"],
            })
            failures.append(failure)
            summary["marker_mismatch_count"] += 1
        else:
            summary["captured_event_count"] += 1

    if summary["captured_event_count"]:
        summary["status"] = (
            "CAPTURED"
            if summary["captured_event_count"] == summary["requested_event_count"]
            and not summary["failed_event_count"]
            and not summary["marker_mismatch_count"]
            and not summary["registry_event_mismatch_count"]
            else "PARTIAL"
        )
    elif summary["failed_event_count"] or summary["marker_mismatch_count"] or summary["registry_event_mismatch_count"]:
        summary["status"] = "BLOCKED_OR_FAILED"
    else:
        summary["status"] = "NO_CAPTURED_EVENTS"
    return summary


def _attach_public_event_source_receipts(
    event_records: Sequence[Mapping[str, Any]],
    raw_receipts: Sequence[Mapping[str, Any]] | None,
    data_cutoff_utc: str,
) -> tuple[list[Any], dict[str, Any]]:
    """Link only marker-verified, exact-ID, exact-URL public event receipts."""
    summary: dict[str, Any] = {
        "status": "NOT_PROVIDED" if raw_receipts is None else "NO_MATCHING_PRIMARY_EVENT_RECEIPTS",
        "candidate_receipt_count": 0,
        "linked_event_count": 0,
        "unique_receipt_count": 0,
        "ambiguous_event_count": 0,
        "future_receipt_count": 0,
        "cutoff_utc": data_cutoff_utc,
    }
    if raw_receipts is None:
        return [dict(record) if isinstance(record, Mapping) else record for record in event_records], summary
    if not isinstance(raw_receipts, Sequence) or isinstance(raw_receipts, (str, bytes)):
        raise XRPIngestionError("raw_receipts must be a sequence before primary event receipt linkage")
    cutoff = _from_iso8601(data_cutoff_utc, "primary event receipt data cutoff")
    spec_by_event = {spec["event_id"]: spec for spec in EVENT_SOURCE_CAPTURE_SPECS}
    by_source: dict[tuple[str, str], list[tuple[datetime, Mapping[str, Any]]]] = {}
    for index, receipt in enumerate(raw_receipts):
        if not isinstance(receipt, Mapping):
            continue
        source_id = receipt.get("source_id")
        source_uri = receipt.get("source_uri")
        spec = EVENT_SOURCE_CAPTURE_BY_ID.get(source_id) if isinstance(source_id, str) else None
        if not spec or source_uri != spec["source_uri"]:
            continue
        summary["candidate_receipt_count"] += 1
        if receipt.get("raw_only_reason") != DIGEST_ONLY_RAW_SOURCE_REASONS[source_id]:
            continue
        captured_at = _from_iso8601(
            receipt.get("captured_at_utc"),
            f"raw_receipts[{index}].captured_at_utc",
        )
        if captured_at > cutoff:
            summary["future_receipt_count"] += 1
            continue
        by_source.setdefault((source_id, source_uri), []).append((captured_at, receipt))

    output: list[Any] = []
    linked_receipt_ids: set[str] = set()
    for index, record in enumerate(event_records):
        if not isinstance(record, Mapping):
            output.append(record)
            continue
        item = dict(record)
        spec = spec_by_event.get(item.get("event_id"))
        if (
            spec is None
            or item.get("source_id") != spec["source_id"]
            or item.get("source_url") != spec["source_uri"]
        ):
            output.append(item)
            continue
        candidates = by_source.get((spec["source_id"], spec["source_uri"]), [])
        if not candidates:
            output.append(item)
            continue
        latest_capture = max(captured_at for captured_at, _ in candidates)
        latest = [receipt for captured_at, receipt in candidates if captured_at == latest_capture]
        if len(latest) != 1:
            summary["ambiguous_event_count"] += 1
            output.append(item)
            continue
        receipt = latest[0]
        receipt_hash = receipt.get("raw_content_sha256")
        receipt_id = receipt.get("receipt_id")
        receipt_source_id = receipt.get("source_id")
        receipt_capture = receipt.get("captured_at_utc")
        raw_retained = receipt.get("raw_bytes_retained")
        if (
            not isinstance(receipt_hash, str)
            or not _SHA256_RE.fullmatch(receipt_hash)
            or not isinstance(receipt_id, str)
            or not _SHA256_RE.fullmatch(receipt_id)
            or not isinstance(receipt_capture, str)
            or receipt_source_id != spec["source_id"]
            or raw_retained is not False
        ):
            raise XRPIngestionError("primary event receipt does not match canonical identity fields")
        canonical_payload = {key: value for key, value in receipt.items() if key != "receipt_id"}
        expected_receipt_id = hashlib.sha256(_canonical(canonical_payload).encode("utf-8")).hexdigest()
        if receipt_id != expected_receipt_id:
            raise XRPIngestionError("primary event receipt ID does not match canonical receipt metadata")
        history = item.get("source_capture_history", [])
        if not isinstance(history, list):
            raise XRPIngestionError(f"event_records[{index}].source_capture_history must be a list")
        previous = {
            "capture_method": "legacy_registry_capture_without_canonical_receipt",
            "source_id": item.get("source_id"),
            "captured_at_utc": item.get("captured_at_utc"),
            "available_at_utc": item.get("available_at_utc"),
            "raw_source_sha256": item.get("raw_source_sha256"),
            "receipt_id": None,
            "raw_bytes_retained": None,
        }
        if (
            isinstance(previous["source_id"], str)
            and isinstance(previous["captured_at_utc"], str)
            and isinstance(previous["available_at_utc"], str)
            and previous not in history
        ):
            history = [*history, previous]
        current = {
            "capture_method": "scheduled_primary_event_source_recapture",
            "source_id": receipt_source_id,
            "captured_at_utc": receipt_capture,
            "available_at_utc": receipt_capture,
            "raw_source_sha256": receipt_hash,
            "receipt_id": receipt_id,
            "raw_bytes_retained": raw_retained,
        }
        history = [entry for entry in history if entry != current]
        history.append(current)
        item["source_capture_history"] = history
        item["receipt_linkage_method"] = "scheduled_primary_event_source_recapture"
        item["captured_at_utc"] = receipt_capture
        item["available_at_utc"] = receipt_capture
        item["raw_source_sha256"] = receipt_hash
        summary["linked_event_count"] += 1
        linked_receipt_ids.add(receipt_id)
        output.append(item)
    summary["unique_receipt_count"] = len(linked_receipt_ids)
    if summary["linked_event_count"]:
        summary["status"] = "LINKED"
    return output, summary


def _validate_event_source_receipt_archive_entry(entry: Mapping[str, Any], index: int) -> dict[str, Any]:
    """Validate one digest-only event receipt plus the run/chain that first recorded it."""
    if not isinstance(entry, Mapping):
        raise XRPIngestionError(f"event receipt archive entries[{index}] must be an object")
    source_run_id = entry.get("source_run_id")
    source_chain_sha256 = entry.get("source_cross_run_chain_sha256")
    receipt = entry.get("receipt")
    if not isinstance(source_run_id, str) or not source_run_id.isdigit():
        raise XRPIngestionError(f"event receipt archive entries[{index}].source_run_id is invalid")
    if not isinstance(source_chain_sha256, str) or not _SHA256_RE.fullmatch(source_chain_sha256):
        raise XRPIngestionError(f"event receipt archive entries[{index}].source_cross_run_chain_sha256 is invalid")
    if not isinstance(receipt, Mapping):
        raise XRPIngestionError(f"event receipt archive entries[{index}].receipt must be an object")
    source_id = receipt.get("source_id")
    spec = EVENT_SOURCE_CAPTURE_BY_ID.get(source_id) if isinstance(source_id, str) else None
    if spec is None or receipt.get("source_uri") != spec["source_uri"]:
        raise XRPIngestionError(f"event receipt archive entries[{index}] has an unapproved source identity")
    if (
        receipt.get("raw_bytes_retained") is not False
        or receipt.get("raw_payload_path") is not None
        or receipt.get("model_eligible_source") is not False
        or receipt.get("raw_only_reason") != DIGEST_ONLY_RAW_SOURCE_REASONS[source_id]
    ):
        raise XRPIngestionError(f"event receipt archive entries[{index}] violates digest-only retention policy")
    raw_hash = receipt.get("raw_content_sha256")
    receipt_id = receipt.get("receipt_id")
    if not isinstance(raw_hash, str) or not _SHA256_RE.fullmatch(raw_hash):
        raise XRPIngestionError(f"event receipt archive entries[{index}] has an invalid raw content hash")
    if not isinstance(receipt_id, str) or not _SHA256_RE.fullmatch(receipt_id):
        raise XRPIngestionError(f"event receipt archive entries[{index}] has an invalid receipt ID")
    _from_iso8601(receipt.get("captured_at_utc"), f"event receipt archive entries[{index}].captured_at_utc")
    expected_receipt_id = hashlib.sha256(
        _canonical({key: value for key, value in receipt.items() if key != "receipt_id"}).encode("utf-8")
    ).hexdigest()
    if receipt_id != expected_receipt_id:
        raise XRPIngestionError(f"event receipt archive entries[{index}] receipt ID does not match canonical metadata")
    return {
        "source_run_id": source_run_id,
        "source_cross_run_chain_sha256": source_chain_sha256,
        "receipt": dict(receipt),
    }


def _load_previous_event_source_receipt_archive(
    archive_path: str | Path | None,
    *,
    expected_run_id: str | None,
    previous_manifest_path: str | Path | None,
    expected_branch: str | None = None,
    expected_repository: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Load only a same-branch archive bound to the immediately preceding verified run."""
    status = {
        "status": "NOT_PROVIDED",
        "source_run_id": None,
        "entry_count": 0,
        "archive_sha256": None,
    }
    if archive_path is None:
        if expected_run_id is not None:
            raise XRPIngestionError("previous event receipt run ID was supplied without an archive path")
        return [], status
    if not isinstance(expected_run_id, str) or not expected_run_id.isdigit():
        raise XRPIngestionError("previous event receipt archive requires its exact numeric predecessor run ID")
    if previous_manifest_path is None:
        raise XRPIngestionError("previous event receipt archive requires the verified predecessor chain index")
    try:
        raw_archive = Path(archive_path).read_bytes()
        archive = json.loads(raw_archive.decode("utf-8"))
        raw_chain = Path(previous_manifest_path).read_bytes()
        previous_chain = json.loads(raw_chain.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise XRPIngestionError("previous event receipt archive or predecessor chain index is missing/invalid") from exc
    if (
        not isinstance(archive, dict)
        or archive.get("artifact_type") != "barrot.xrp.event_source_receipt_archive"
        or archive.get("schema_version") != "1.0.0"
    ):
        raise XRPIngestionError("previous event receipt archive schema is invalid")
    if not isinstance(previous_chain, dict) or previous_chain.get("schema_version") != "barrot.xrp.cross-run-receipt-chain.v1":
        raise XRPIngestionError("previous event receipt predecessor chain schema is invalid")
    stored_archive_sha256 = archive.get("artifact_sha256")
    expected_archive_sha256 = hashlib.sha256(
        _canonical({key: value for key, value in archive.items() if key != "artifact_sha256"}).encode("utf-8")
    ).hexdigest()
    if stored_archive_sha256 != expected_archive_sha256:
        raise XRPIngestionError("previous event receipt archive SHA-256 does not match its contents")
    source_run_id = archive.get("source_run_id")
    if source_run_id != expected_run_id:
        raise XRPIngestionError("previous event receipt archive run ID does not match the restored predecessor")
    current_run = previous_chain.get("current_run")
    if not isinstance(current_run, Mapping) or str(current_run.get("run_id")) != expected_run_id:
        raise XRPIngestionError("previous event receipt archive is not bound to the predecessor chain run")
    source_chain_sha256 = archive.get("source_cross_run_chain_sha256")
    if source_chain_sha256 != previous_chain.get("cross_run_chain_sha256"):
        raise XRPIngestionError("previous event receipt archive does not match the predecessor cross-run chain hash")
    source_repository = archive.get("source_repository")
    if source_repository != current_run.get("repository"):
        raise XRPIngestionError("previous event receipt archive repository does not match the predecessor chain")
    if expected_repository is not None and source_repository != expected_repository:
        raise XRPIngestionError("previous event receipt archive belongs to a different repository")
    source_branch = archive.get("source_branch")
    if not isinstance(source_branch, str) or not source_branch:
        raise XRPIngestionError("previous event receipt archive branch identity is missing")
    if expected_branch is not None and source_branch != expected_branch:
        raise XRPIngestionError("previous event receipt archive belongs to a different branch")
    source_commit = archive.get("source_commit")
    if source_commit != current_run.get("sha"):
        raise XRPIngestionError("previous event receipt archive commit does not match the predecessor chain")
    entries = archive.get("entries")
    if not isinstance(entries, list) or len(entries) > 5000:
        raise XRPIngestionError("previous event receipt archive entries are invalid or exceed the safety limit")
    if archive.get("entry_count") != len(entries):
        raise XRPIngestionError("previous event receipt archive entry count does not match")
    entries_sha256 = hashlib.sha256(_canonical(entries).encode("utf-8")).hexdigest()
    if archive.get("entries_sha256") != entries_sha256:
        raise XRPIngestionError("previous event receipt archive entries hash does not match")
    validated: list[dict[str, Any]] = []
    seen: dict[str, str] = {}
    for index, entry in enumerate(entries):
        item = _validate_event_source_receipt_archive_entry(entry, index)
        receipt_id = item["receipt"]["receipt_id"]
        canonical_entry = _canonical(item)
        if receipt_id in seen and seen[receipt_id] != canonical_entry:
            raise XRPIngestionError("previous event receipt archive contains conflicting duplicate receipt IDs")
        if receipt_id not in seen:
            seen[receipt_id] = canonical_entry
            validated.append(item)
    status.update({
        "status": "VERIFIED",
        "source_run_id": source_run_id,
        "entry_count": len(validated),
        "archive_sha256": stored_archive_sha256,
    })
    return validated, status



_LEGACY_EVENT_SOURCE_RECEIPT_SEED_EXPECTED = {
    "artifact_sha256": "166e5be4a15df69f97bf2d6089a454a3e49ae078b2463023dcfc3d71985c26bb",
    "source_run_id": "46548912497",
    "source_repository": "Barrot-Agent/B-Agent",
    "source_branch": "main",
    "source_commit": "74add0263b8e29b4a6f3db40dbf49fe9266cef93",
    "source_cross_run_chain_sha256": "e0ba413701b083600cc6e1371805f8cb1c95b9952ef915d4b8a3c99fcad8a314",
    "source_cross_run_sequence": 251,
    "source_event_timeline_artifact_sha256": "8002fcc4be335755b006b56ac48dd9e4371e8c3d67a3e83c6a02210059796099",
    "source_event_receipt_linkage": {
        "digest_only_verified_count": 7,
        "event_count": 159,
        "raw_bytes_retained_verified_count": 0,
        "receipt_complete": False,
        "status": "INCOMPLETE",
        "verified_receipt_count": 7,
    },
    "source_receipt_chain_manifest": {
        "chain_head_sha256": "f892d5cec27d6e312ddc630240e27b51fdc7586f59a0f1c9759224454820da7e",
        "chain_log_sha256": "d433a5e45b2aee0cdddcbbd635ffb1466ff57e3f6311602388fc6df157cabcbc",
        "digest_only_receipt_count": 24,
        "receipt_count": 45,
        "receipt_log_sha256": "7a098b5ab60f4ede302bdb139a1293c5576077fefd2ddb48b515340312397f7c",
        "retained_raw_payload_count": 21,
        "verification_status": "PASS",
        "verified": True,
    },
    "source_artifacts": {
        "events": {"id": 15440143254, "name": "xrp-public-events-46548912497"},
        "raw": {"id": 15439733544, "name": "xrp-public-raw-46548912497"},
        "receipt_index": {"id": 15440332042, "name": "xrp-public-receipt-index-46548912497"},
    },
    "entry_count": 7,
    "entries_sha256": "0a9cc1cb343f9b3d04ece7db99c2d096edfea627485290f75dd4627e71dfa1d8",
}

_LEGACY_EVENT_SOURCE_RECEIPT_SEED_EXPECTED_RECEIPT_IDS_BY_SOURCE = {
    "sbi_remit_xrp_odl_corridor_expansion_20230906": "6ee54af46c7345992bd3133319359d57f2e495b7fa7e736f0574bc37bd3615ed",
    "circle_usdc_xrpl_native_launch_20250612": "c12c17906cf98706603ccfc70fb31b2fe7079715c047ce5d93ae45709715c2f7",
    "ripple_xrp_holdings_20260930": "efadf971f25352310a98d0ebfac5f3ab6635e0d2acb1302608cba9d80f38a081",
    "occ_ripple_national_trust_bank_cas_20261026": "effaf6fdff0423c7c08a71893c75cf1e3550db2cba7da39943060f1f443e2d6a",
    "ripple_coinbase_rlusd_partnership_20261028": "1a2f9c559da50e903a6a51bfc432ea1d867895ea002b074a39eff1c0d3fd71f0",
    "occ_coinbase_national_trust_bank_20261106": "a7742ec06d3cd6761c985abe5788ca8cce54a80a1aac4de2e8764fb7e2109d2d",
    "dbs_circle_usdc_access_20261118": "6810b1fa9ca977472965238d4e0b227a75128a86f5e129d2420712d0e73fd5d7",
}


def _load_legacy_event_source_receipt_seed(seed_path: str | Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Load the pinned one-time recovery seed for seven previously verified digest-only event receipts."""
    try:
        seed = json.loads(Path(seed_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise XRPIngestionError("legacy event receipt seed is missing or invalid JSON") from exc
    if (
        not isinstance(seed, dict)
        or seed.get("schema_version") != "1.0.0"
        or seed.get("artifact_type") != "barrot.xrp.legacy_event_source_receipt_seed"
    ):
        raise XRPIngestionError("legacy event receipt seed schema is invalid")

    expected = _LEGACY_EVENT_SOURCE_RECEIPT_SEED_EXPECTED
    for key, value in expected.items():
        if seed.get(key) != value:
            raise XRPIngestionError(f"legacy event receipt seed has unexpected {key}")
    entries = seed.get("entries")
    if not isinstance(entries, list) or len(entries) != expected["entry_count"]:
        raise XRPIngestionError("legacy event receipt seed entries are invalid")
    entries_sha256 = hashlib.sha256(_canonical(entries).encode("utf-8")).hexdigest()
    if entries_sha256 != expected["entries_sha256"]:
        raise XRPIngestionError("legacy event receipt seed entries SHA-256 does not match")
    artifact_sha256 = hashlib.sha256(
        _canonical({key: value for key, value in seed.items() if key != "artifact_sha256"}).encode("utf-8")
    ).hexdigest()
    if artifact_sha256 != expected["artifact_sha256"]:
        raise XRPIngestionError("legacy event receipt seed artifact SHA-256 does not match")

    validated: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        item = _validate_event_source_receipt_archive_entry(entry, index)
        receipt = item["receipt"]
        receipt_id = receipt["receipt_id"]
        if (
            item["source_run_id"] != expected["source_run_id"]
            or item["source_cross_run_chain_sha256"] != expected["source_cross_run_chain_sha256"]
            or _LEGACY_EVENT_SOURCE_RECEIPT_SEED_EXPECTED_RECEIPT_IDS_BY_SOURCE.get(receipt["source_id"]) != receipt_id
            or receipt_id in seen
        ):
            raise XRPIngestionError("legacy event receipt seed entry provenance or identity is invalid")
        seen.add(receipt_id)
        validated.append(item)
    if seen != set(_LEGACY_EVENT_SOURCE_RECEIPT_SEED_EXPECTED_RECEIPT_IDS_BY_SOURCE.values()):
        raise XRPIngestionError("legacy event receipt seed does not contain the exact verified receipt set")
    return validated, {
        "status": "VERIFIED",
        "source_run_id": expected["source_run_id"],
        "entry_count": len(validated),
        "artifact_sha256": expected["artifact_sha256"],
        "source_cross_run_chain_sha256": expected["source_cross_run_chain_sha256"],
        "source_event_timeline_artifact_sha256": expected["source_event_timeline_artifact_sha256"],
    }


def _build_event_source_receipt_archive(
    previous_entries: Sequence[Mapping[str, Any]],
    current_receipts: Sequence[Mapping[str, Any]],
    cross_run_manifest: Mapping[str, Any],
    *,
    branch: str | None,
    repository: str | None,
) -> tuple[dict[str, Any], int]:
    """Carry forward digest-only curated event receipts with per-receipt run provenance."""
    current_run = cross_run_manifest.get("current_run") if isinstance(cross_run_manifest, Mapping) else None
    if not isinstance(current_run, Mapping):
        current_run = {}
    source_run_id_value = current_run.get("run_id")
    source_run_id = str(source_run_id_value) if source_run_id_value is not None else None
    source_chain_sha256 = cross_run_manifest.get("cross_run_chain_sha256") if isinstance(cross_run_manifest, Mapping) else None
    source_repository = current_run.get("repository") or repository
    source_branch = branch or os.getenv("GITHUB_REF_NAME")
    source_commit = current_run.get("sha") or os.getenv("GITHUB_SHA")
    can_bind_current = (
        isinstance(source_run_id, str)
        and source_run_id.isdigit()
        and isinstance(source_chain_sha256, str)
        and _SHA256_RE.fullmatch(source_chain_sha256) is not None
        and isinstance(source_repository, str)
        and bool(source_repository)
        and isinstance(source_branch, str)
        and bool(source_branch)
        and isinstance(source_commit, str)
        and bool(source_commit)
    )
    entries_by_id: dict[str, dict[str, Any]] = {}
    for index, entry in enumerate(previous_entries):
        validated = _validate_event_source_receipt_archive_entry(entry, index)
        receipt_id = validated["receipt"]["receipt_id"]
        entries_by_id[receipt_id] = validated
    current_count = 0
    if can_bind_current:
        for index, receipt in enumerate(current_receipts):
            if not isinstance(receipt, Mapping):
                continue
            source_id = receipt.get("source_id")
            if source_id not in EVENT_SOURCE_CAPTURE_BY_ID:
                continue
            # Marker failures are recorded in the normal raw receipt log, but they
            # are not successful publisher captures and must not enter this archive.
            if (
                receipt.get("raw_bytes_retained") is not False
                or receipt.get("raw_payload_path") is not None
                or receipt.get("model_eligible_source") is not False
                or receipt.get("raw_only_reason") != DIGEST_ONLY_RAW_SOURCE_REASONS[source_id]
            ):
                continue
            entry = _validate_event_source_receipt_archive_entry(
                {
                    "source_run_id": source_run_id,
                    "source_cross_run_chain_sha256": source_chain_sha256,
                    "receipt": receipt,
                },
                index,
            )
            receipt_id = entry["receipt"]["receipt_id"]
            existing = entries_by_id.get(receipt_id)
            if existing is not None and _canonical(existing) != _canonical(entry):
                raise XRPIngestionError("current event receipt conflicts with a carried-forward receipt ID")
            if existing is None:
                current_count += 1
            entries_by_id[receipt_id] = entry
    entries = sorted(
        entries_by_id.values(),
        key=lambda item: (
            item["receipt"]["source_id"],
            item["receipt"]["captured_at_utc"],
            item["receipt"]["receipt_id"],
        ),
    )
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "artifact_type": "barrot.xrp.event_source_receipt_archive",
        "source_run_id": source_run_id,
        "source_repository": source_repository,
        "source_branch": source_branch,
        "source_commit": source_commit,
        "source_cross_run_chain_sha256": source_chain_sha256,
        "entry_count": len(entries),
        "entries_sha256": hashlib.sha256(_canonical(entries).encode("utf-8")).hexdigest(),
        "entries": entries,
        "storage_policy": "same-branch GitHub Actions artifact; 90-day retention; digest-only event receipts; not WORM",
    }
    payload["artifact_sha256"] = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    return payload, current_count


def _capture_event_timeline_registry(
    registry_path: str | Path | None,
    data_cutoff_utc: str,
    raw_receipts: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a cutoff-safe research-only timeline from a curated event registry."""
    default_path = Path(__file__).resolve().parents[2] / "research" / "xrp_intelligence" / "event_registry_current.json"
    path = Path(registry_path) if registry_path is not None else default_path
    display_path = path.as_posix()
    try:
        display_path = path.resolve().relative_to(Path(__file__).resolve().parents[2]).as_posix()
    except (OSError, ValueError):
        pass

    receipt_relinkage = {
        "status": "NOT_APPLICABLE",
        "candidate_receipt_count": 0,
        "linked_event_count": 0,
        "unique_receipt_count": 0,
        "ambiguous_event_count": 0,
        "future_receipt_count": 0,
        "cutoff_utc": data_cutoff_utc,
    }
    public_receipt_relinkage = {
        "status": "NOT_APPLICABLE",
        "candidate_receipt_count": 0,
        "linked_event_count": 0,
        "unique_receipt_count": 0,
        "ambiguous_event_count": 0,
        "future_receipt_count": 0,
        "cutoff_utc": data_cutoff_utc,
    }
    if not path.exists():
        timeline = build_event_timeline(
            asset="XRP",
            data_cutoff_utc=data_cutoff_utc,
            horizon_seconds=30 * 24 * 60 * 60,
            event_records=[],
            raw_receipts=raw_receipts,
        )
        payload = {
            "schema_version": "1.0.0",
            "artifact_type": "barrot.xrp.scheduled_event_timeline_capture",
            "registry_status": "MISSING",
            "registry_path": display_path,
            "registry_sha256": None,
            "data_cutoff_utc": data_cutoff_utc,
            "event_count": 0,
            "scenario_count": 0,
            "receipt_complete": timeline["receipt_complete"],
            "receipt_linkage": timeline["receipt_linkage"],
            "receipt_relinkage": receipt_relinkage,
            "public_receipt_relinkage": public_receipt_relinkage,
            "forecast_status": "NOT_ISSUED",
            "directional_forecast": False,
            "probabilities": None,
            "model_eligible": False,
            "timeline": timeline,
            "warnings": ["Curated event registry missing; emitted an explicit empty timeline. No forecast is authorized."],
        }
    else:
        try:
            raw_registry = path.read_bytes()
            registry = json.loads(raw_registry.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise XRPIngestionError(f"Unable to read XRP event registry: {exc}") from exc
        if not isinstance(registry, dict):
            raise XRPIngestionError("XRP event registry must be a JSON object")
        if registry.get("artifact_type") != "barrot.xrp.event_registry":
            raise XRPIngestionError("XRP event registry artifact_type is invalid")
        if registry.get("schema_version") != "1.0.0":
            raise XRPIngestionError("XRP event registry schema_version is unsupported")
        records = registry.get("events")
        if not isinstance(records, list):
            raise XRPIngestionError("XRP event registry events must be a list")
        recaptured_records, receipt_relinkage = _attach_immutable_sec_event_receipts(
            records,
            raw_receipts,
            data_cutoff_utc,
        )
        recaptured_records, public_receipt_relinkage = _attach_public_event_source_receipts(
            recaptured_records,
            raw_receipts,
            data_cutoff_utc,
        )
        try:
            timeline = build_event_timeline(
                asset="XRP",
                data_cutoff_utc=data_cutoff_utc,
                horizon_seconds=30 * 24 * 60 * 60,
                event_records=recaptured_records,
                raw_receipts=raw_receipts,
            )
        except EventTimelineError as exc:
            raise XRPIngestionError(f"XRP event registry failed validation: {exc}") from exc
        payload = {
            "schema_version": "1.0.0",
            "artifact_type": "barrot.xrp.scheduled_event_timeline_capture",
            "registry_status": "LOADED",
            "registry_path": display_path,
            "registry_version": registry.get("registry_version"),
            "registry_captured_at_utc": registry.get("captured_at_utc"),
            "registry_sha256": hashlib.sha256(raw_registry).hexdigest(),
            "data_cutoff_utc": data_cutoff_utc,
            "event_count": timeline["event_count"],
            "excluded_event_count": len(timeline["excluded_events"]),
            "scenario_count": timeline["scenario_set"]["scenario_count"],
            "receipt_complete": timeline["receipt_complete"],
            "receipt_linkage": timeline["receipt_linkage"],
            "receipt_relinkage": receipt_relinkage,
            "public_receipt_relinkage": public_receipt_relinkage,
            "forecast_status": "NOT_ISSUED",
            "directional_forecast": False,
            "probabilities": None,
            "model_eligible": False,
            "timeline": timeline,
            "warnings": [
                "registry_sha256 authenticates only the curated registry file, not publisher payloads.",
                "Events without raw_source_sha256 remain receipt-incomplete and model-ineligible.",
                "Only exact SEC accession-document URLs and three marker-checked dated primary announcements receive new capture versions; mutable company pages and secondary sources are not relinked automatically.",
                "A recaptured source becomes known at its new receipt capture time; its legacy unreceipted timestamp is preserved only as history.",
                "Hypotheses and counter-hypotheses are authored inputs; no causal inference or forecast probabilities are produced.",
                "The registry is curated, not an automatically discovered event feed.",
            ],
        }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    payload["artifact_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return payload


def run_ingestion(
    output_dir: str | Path,
    *,
    fetcher: Callable[[str, str], Mapping[str, Any]] = _default_public_fetcher,
    now: datetime | None = None,
    include_noncommercial_xrpl_nodes: bool = False,
    include_sec_filings: bool = False,
    include_sec_companyfacts: bool = False,
    coinbase_backfill_days: int = 0,
    walk_forward_horizons: tuple[str, ...] | list[str] | str = DEFAULT_WALK_FORWARD_HORIZONS,
    event_registry_path: str | Path | None = None,
    previous_receipt_chain_manifest_path: str | Path | None = None,
    receipt_chain_continuity_status: str | None = None,
    capture_event_sources: bool | None = None,
    previous_event_source_receipts_path: str | Path | None = None,
    previous_event_source_receipts_run_id: str | None = None,
    legacy_event_source_receipt_seed_path: str | Path | None = None,
) -> dict[str, Any]:
    """Capture public XRP data; scheduled hourly runs use 1h and daily runs may evaluate the full horizon matrix."""
    if not isinstance(include_noncommercial_xrpl_nodes, bool):
        raise XRPIngestionError("include_noncommercial_xrpl_nodes must be a boolean")
    if not isinstance(include_sec_filings, bool) or not isinstance(include_sec_companyfacts, bool):
        raise XRPIngestionError("SEC ingestion flags must be booleans")
    if capture_event_sources is not None and not isinstance(capture_event_sources, bool):
        raise XRPIngestionError("capture_event_sources must be a boolean or None")
    if previous_event_source_receipts_path is None and previous_event_source_receipts_run_id is not None:
        raise XRPIngestionError("previous event receipt run ID requires an archive path")
    if previous_event_source_receipts_path is not None and previous_event_source_receipts_run_id is None:
        raise XRPIngestionError("previous event receipt archive requires its exact predecessor run ID")
    if include_sec_companyfacts:
        include_sec_filings = True
    if isinstance(coinbase_backfill_days, bool) or not isinstance(coinbase_backfill_days, int) or not 0 <= coinbase_backfill_days <= MAX_COINBASE_BACKFILL_DAYS:
        raise XRPIngestionError(f"coinbase_backfill_days must be an integer from 0 to {MAX_COINBASE_BACKFILL_DAYS}")
    normalized_walk_forward_horizons = _normalize_walk_forward_horizons(walk_forward_horizons)
    captured = now or datetime.now(timezone.utc)
    run_started_at = captured
    run_started_s = _iso(run_started_at)
    captured_s = run_started_s
    latest_source_capture = captured
    selected_endpoints = list(SCHEDULED_ENDPOINTS)
    if include_noncommercial_xrpl_nodes:
        selected_endpoints.extend(
            (source_id, url)
            for source_id, url in ENDPOINTS
            if source_id in NONCOMMERCIAL_XRPL_NODE_SOURCE_IDS
        )
    weekly_endpoints = _weekly_endpoints_for_capture(captured)
    selected_endpoints.extend(weekly_endpoints)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    archive = RawReceiptArchive(output / "raw")
    receipts = []
    records = []
    failures = []
    raw_only = []
    research_only_observations = []
    parsed_weekly_source_ids = []
    xrp_insights_metadata_payload: Mapping[str, Any] | None = None
    bitbank_circuit_break_payload: Mapping[str, Any] | None = None
    cftc_contract_status_payload: Mapping[str, Any] | None = None
    xrpl_node_payloads: dict[str, Mapping[str, Any]] = {}
    morpho_payloads: dict[str, Any] = {}
    morpho_receipts: dict[str, Mapping[str, Any]] = {}
    sec_capture: dict[str, Any] = {
        "summary": {"status": "NOT_REQUESTED", "issuer_count": len(SEC_ISSUERS),
                    "submissions_source_count": 0, "companyfacts_source_count": 0,
                    "companyfacts_requested": False, "primary_document_capture_requested": False,
                    "primary_document_candidate_count": 0, "primary_document_capture_count": 0,
                    "filing_event_count": 0, "capital_fact_count": 0,
                    "source_failure_count": 0, "raw_receipt_count": 0},
        "receipts": [], "failures": [], "raw_only": [],
        "filing_events": [], "primary_document_events": [], "capital_facts": [],
        "latest_source_capture_at_utc": captured_s,
    }

    for source_id, url in selected_endpoints:
        response: Mapping[str, Any] | None = None
        raw_bytes: bytes | None = None
        source_captured = captured
        source_captured_s = captured_s
        try:
            response = fetcher(source_id, url)
            source_captured = _response_received_at(response, captured)
            source_captured_s = _iso(source_captured)
            latest_source_capture = max(latest_source_capture, source_captured)
            raw_bytes = response["raw_bytes"]
            payload = response["payload"]
            if not isinstance(raw_bytes, bytes):
                raise XRPIngestionError("fetcher raw_bytes must be bytes")
            digest = hashlib.sha256(raw_bytes).hexdigest()
            parser = PARSERS[source_id]
            parser_kwargs = {
                "source_id": source_id,
                "url": url,
                "digest": digest,
                "captured": source_captured,
            }
            if source_id in {"coinbase_spot_ticker", "coinbase_spot_book", "binance_spot_depth", "kraken_spot_ticker", "kraken_spot_depth"} or source_id in XRPL_NODE_SOURCES or source_id in BITBANK_SOURCE_IDS or source_id in BITSTAMP_SOURCE_IDS:
                parser_kwargs["http_date"] = response.get("http_date")
            if source_id in {"bitbank_spot_ticker", "bitbank_spot_depth"}:
                parser_kwargs["circuit_break_info"] = bitbank_circuit_break_payload
            if source_id == "xrp_etf_flows_csv":
                parser_kwargs["metadata_payload"] = xrp_insights_metadata_payload
            if source_id in {"cftc_tff_financial_futures", "cftc_legacy_futures_only"}:
                parser_kwargs["contract_status_html"] = (
                    cftc_contract_status_payload.get("html_text")
                    if isinstance(cftc_contract_status_payload, Mapping)
                    else None
                )
            parsed_records, source_as_of, source_eligible, reason = parser(
                payload,
                **parser_kwargs,
            )
            cache_age_reason = _apply_http_cache_age_gate(
                source_id,
                response.get("http_headers"),
                parsed_records,
            )
            if cache_age_reason:
                source_eligible = False
                reason = cache_age_reason
            if source_id in WEEKLY_SOURCE_IDS and parsed_records:
                parsed_weekly_source_ids.append(source_id)
            if source_id == "xrp_etf_flows_aggregator":
                xrp_insights_metadata_payload = payload
            if source_id == "cftc_contract_status_index":
                cftc_contract_status_payload = payload
            if source_id == "bitbank_spot_circuit_break":
                bitbank_circuit_break_payload = payload
            if source_id in XRPL_NODE_SOURCES and source_as_of is not None:
                xrpl_node_payloads[source_id] = payload
        except Exception as exc:
            failure = _source_failure_record(source_id, url, source_captured_s, exc)
            # A successfully captured response remains evidence even when its
            # parser or schema validation fails. Preserve the exact bytes as a
            # raw-only receipt; never infer a data-as-of time from failed parsing.
            if isinstance(response, Mapping) and isinstance(raw_bytes, bytes) and raw_bytes:
                raw_reason = f"source_processing_failure:{type(exc).__name__}"
                receipt = archive.store(
                    source_id=source_id,
                    source_uri=url,
                    captured_at_utc=source_captured_s,
                    raw_bytes=raw_bytes,
                    source_data_as_of_utc=None,
                    model_eligible=False,
                    raw_only_reason=raw_reason,
                    source_http_date=response.get("http_date"),
                    source_http_headers=response.get("http_headers"),
                    retain_raw_bytes=source_id not in DIGEST_ONLY_RAW_SOURCE_REASONS,
                    raw_retention_reason=DIGEST_ONLY_RAW_SOURCE_REASONS.get(source_id, ""),
                )
                receipts.append(receipt)
                raw_only.append(
                    {
                        "source_id": source_id,
                        "reason": raw_reason,
                        "receipt_id": receipt["receipt_id"],
                    }
                )
                failure["raw_receipt_id"] = receipt["receipt_id"]
                failure["raw_content_sha256"] = receipt["raw_content_sha256"]
            failures.append(failure)
            continue

        # Receipt writes are outside the source-error handler. Archive corruption
        # or a content-address collision must fail the run closed.
        receipt = archive.store(
            source_id=source_id,
            source_uri=url,
            captured_at_utc=source_captured_s,
            raw_bytes=raw_bytes,
            source_data_as_of_utc=source_as_of,
            model_eligible=source_eligible,
            raw_only_reason=reason,
            source_http_date=response.get("http_date"),
                    source_http_headers=response.get("http_headers"),
            retain_raw_bytes=source_id not in DIGEST_ONLY_RAW_SOURCE_REASONS,
            raw_retention_reason=DIGEST_ONLY_RAW_SOURCE_REASONS.get(source_id, ""),
        )
        receipts.append(receipt)
        if source_id in MORPHO_CBXRP_SOURCE_IDS:
            morpho_payloads[source_id] = payload
            morpho_receipts[source_id] = receipt
        if source_id in MORPHO_TOKEN_METADATA_EXPECTED:
            token_data = _morpho_token_metadata_data(payload, source_id)
            research_only_observations.append(
                {
                    "observation_type": "morpho_token_metadata",
                    "source_id": source_id,
                    "source_uri": url,
                    "raw_content_sha256": receipt["raw_content_sha256"],
                    "receipt_id": receipt["receipt_id"],
                    "raw_bytes_retained": receipt["raw_bytes_retained"],
                    "captured_at_utc": source_captured_s,
                    "chain_id": token_data["chain_id"],
                    "address": token_data["address"],
                    "name": token_data.get("name"),
                    "symbol": token_data["symbol"],
                    "decimals": token_data["decimals"],
                    "model_eligible": False,
                }
            )
        elif source_id == "morpho_base_chain_indexer_tip":
            chain_row = _morpho_base_chain_tip_data(payload, source_id)
            research_only_observations.append(
                {
                    "observation_type": "morpho_chain_indexer_tip",
                    "source_id": source_id,
                    "source_uri": url,
                    "raw_content_sha256": receipt["raw_content_sha256"],
                    "receipt_id": receipt["receipt_id"],
                    "raw_bytes_retained": receipt["raw_bytes_retained"],
                    "captured_at_utc": source_captured_s,
                    "chain_id": chain_row["chain_id"],
                    "chain_name": chain_row["name"],
                    "last_indexed_block": chain_row["last_indexed_block"],
                    "supported_protocols": chain_row["supported_protocols"],
                    "model_eligible": False,
                }
            )
        elif source_id == "bitbank_spot_transactions":
            observation = _bitbank_transactions_research_summary(payload)
            if observation is not None:
                research_only_observations.append(
                    {
                        **observation,
                        "source_id": source_id,
                        "source_uri": url,
                        "raw_content_sha256": receipt["raw_content_sha256"],
                        "receipt_id": receipt["receipt_id"],
                        "raw_bytes_retained": receipt["raw_bytes_retained"],
                        "captured_at_utc": source_captured_s,
                    }
                )
            records.extend(parsed_records)
        elif source_id == "xrp_etf_flows_csv":
            metadata_payload = xrp_insights_metadata_payload or {}
            metadata = metadata_payload.get("metadata", metadata_payload)
            license_info = metadata.get("license", metadata_payload.get("license", {}))
            research_only_observations.append(
                {
                    "observation_type": "restricted_source_license_receipt",
                    "source_id": source_id,
                    "source_uri": url,
                    "publisher": metadata.get("publisher"),
                    "dataset": metadata.get("dataset"),
                    "citation": metadata.get("citation"),
                    "data_as_of": metadata.get("data_as_of"),
                    "metadata_generated_at_utc": metadata.get("generated_at"),
                    "license_name": license_info.get("name"),
                    "license_url": license_info.get("url"),
                    "license_compliance": (
                        "no_numeric_values_or_aggregates_persisted;"
                        "written_permission_required_for_commercial_redistribution"
                    ),
                    "raw_content_sha256": receipt["raw_content_sha256"],
                    "receipt_id": receipt["receipt_id"],
                    "raw_bytes_retained": receipt["raw_bytes_retained"],
                    "captured_at_utc": source_captured_s,
                    "data_values_persisted": False,
                    "research_eligible": False,
                    "model_eligible": False,
                    "status": "EXCLUDED_PENDING_WRITTEN_PERMISSION",
                    "reason": (
                        "written_permission_required_for_commercial_redistribution;"
                        "scheduled_automated_collection_disabled;numeric_values_not_persisted"
                    ),
                }
            )
        elif source_id == "cftc_contract_status_index":
            status = parse_cftc_contract_status(payload.get("html_text", ""))
            research_only_observations.append(
                {
                    "observation_type": "cftc_weekly_contract_reporting_status",
                    "source_id": source_id,
                    "source_uri": url,
                    "raw_content_sha256": receipt["raw_content_sha256"],
                    "receipt_id": receipt["receipt_id"],
                    "raw_bytes_retained": receipt["raw_bytes_retained"],
                    "captured_at_utc": source_captured_s,
                    "source_data_as_of_utc": source_as_of,
                    "reports_dated": status["reports_dated"],
                    "futures_only_added": status["futures_only_added"],
                    "futures_only_dropped": status["futures_only_dropped"],
                    "futures_and_options_combined_added": status["futures_and_options_combined_added"],
                    "futures_and_options_combined_dropped": status["futures_and_options_combined_dropped"],
                    "model_eligible": False,
                    "interpretation_limits": [
                        "This is a reporting-universe status index, not open interest or position data.",
                        "A dropped contract is missing from the current report; its positions must not be interpreted as zero or as proof that positions were closed.",
                    ],
                }
            )
        elif source_id == "cftc_tff_financial_futures":
            research_only_observations.append(
                {
                    "observation_type": "cftc_tff_xrp_futures_only_position_features",
                    "source_id": source_id,
                    "source_uri": url,
                    "raw_content_sha256": receipt["raw_content_sha256"],
                    "receipt_id": receipt["receipt_id"],
                    "raw_bytes_retained": receipt["raw_bytes_retained"],
                    "captured_at_utc": source_captured_s,
                    "source_data_as_of_utc": source_as_of,
                    "timestamp_precision": "date_only",
                    "model_eligible": False,
                    "feature_count": len(parsed_records),
                    "features": [
                        {
                            "feature_id": record["feature_id"],
                            "value": record["value"],
                            "unit": record["unit"],
                            "instrument": record["instrument"],
                        }
                        for record in parsed_records
                    ],
                    "interpretation_limits": [
                        "Futures-only positions are not spot holdings, net exchange flows, cash subscriptions, collateral utilization, or actual capital deployed.",
                        "The as-of date has no intraday timestamp; captured_at_utc is the known-at time.",
                        "CFTC categories do not identify individual traders or disclose position intent.",
                        "The three contract families have different multipliers and should not be summed as raw contract counts.",
                    ],
                }
            )
            records.extend(parsed_records)
        elif source_id == "cftc_legacy_futures_only":
            legacy = parse_cftc_legacy_futures_only_report(
                payload.get("html_text", ""),
                contract_status_html=(
                    cftc_contract_status_payload.get("html_text")
                    if isinstance(cftc_contract_status_payload, Mapping)
                    else None
                ),
            )
            contract = legacy["contract"]
            research_only_observations.append(
                {
                    "observation_type": "cftc_legacy_xrp_futures_only_position_features",
                    "source_id": source_id,
                    "source_uri": url,
                    "raw_content_sha256": receipt["raw_content_sha256"],
                    "receipt_id": receipt["receipt_id"],
                    "raw_bytes_retained": receipt["raw_bytes_retained"],
                    "captured_at_utc": source_captured_s,
                    "source_data_as_of_utc": source_as_of,
                    "timestamp_precision": "date_only",
                    "reporting_status": contract["reporting_status"],
                    "contract_code": contract["code"],
                    "contract_multiplier_xrp": contract["contract_multiplier_xrp"],
                    "positions_as_of_date": contract["positions_as_of_date"],
                    "change_from_date": contract["change_from_date"],
                    "open_interest_contracts": contract["open_interest_contracts"],
                    "open_interest_xrp_equivalent": contract["open_interest_xrp_equivalent"],
                    "open_interest_change_contracts": contract["open_interest_change_contracts"],
                    "total_traders": contract["total_traders"],
                    "positions": contract["positions"],
                    "percent_of_open_interest": contract["percent_of_open_interest"],
                    "trader_counts": contract["trader_counts"],
                    "concentration": contract["concentration"],
                    "position_reconciliation_status": contract["position_reconciliation_status"],
                    "change_reconciliation_status": contract["change_reconciliation_status"],
                    "contract_status": legacy["contract_status"],
                    "model_eligible": False,
                    "feature_count": len(parsed_records),
                    "features": [
                        {
                            "feature_id": record["feature_id"],
                            "value": record["value"],
                            "unit": record["unit"],
                            "instrument": record["instrument"],
                        }
                        for record in parsed_records
                    ],
                    "interpretation_limits": [
                        "Legacy Futures-Only categories are non-commercial, commercial and nonreportable; they are not TFF categories and must not be mapped to TFF dealer, asset-manager or leveraged-fund labels.",
                        "The report is a weekly Tuesday positions snapshot with a date-only event time; captured_at_utc is the first verified time Barrot observed the report.",
                        "Contract-equivalent XRP is not spot holdings, cash capital, exchange flow, collateral utilization or proof of XRP purchased.",
                        "Spreading positions contribute to both long and short open-interest totals but are excluded from long-minus-short net positions.",
                        "The report does not identify individual traders or disclose the reason for a position.",
                        "A missing contract may be dropped from reporting; absent positions are never zero-filled.",
                        "Concentration percentages are aggregate, rounded and may be suppressed; they are not trader identities.",
                    ],
                }
            )
            records.extend(parsed_records)
        else:
            records.extend(parsed_records)
        if reason and not source_eligible and source_id not in {
            "cftc_tff_financial_futures",
            "cftc_legacy_futures_only",
        }:
            raw_only.append({"source_id": source_id, "reason": reason})
        elif reason and source_id in {"binance_spot_klines", "coinbase_spot_candles"}:
            raw_only.append({"source_id": source_id, "reason": reason})

    if include_sec_filings:
        sec_capture = capture_sec_edgar(
            fetcher=fetcher,
            archive=archive,
            captured_at=captured,
            include_companyfacts=include_sec_companyfacts,
        )
        receipts.extend(sec_capture["receipts"])
        failures.extend(sec_capture["failures"])
        raw_only.extend(sec_capture["raw_only"])
        latest_source_capture = max(
            latest_source_capture,
            _from_iso8601(sec_capture["latest_source_capture_at_utc"], "SEC latest capture"),
        )

    morpho_cbxrp_normalization = _build_morpho_cbxrp_research_snapshot(
        morpho_payloads,
        morpho_receipts,
    )
    research_only_observations.append(morpho_cbxrp_normalization)

    captured = latest_source_capture
    captured_s = _iso(captured)
    quote_basis_records, quote_basis_diagnostics = _derive_okx_usd_normalized_features(records, captured)
    records.extend(quote_basis_records)

    coinbase_backfill = {
        "status": "NOT_REQUESTED",
        "mode": "MANUAL_ONLY_ADDITIONAL_HISTORY",
        "requested_days_before_oldest_latest_page_candle": coinbase_backfill_days,
        "pages_requested": 0,
        "pages_completed": 0,
        "pages_failed": 0,
        "empty_pages": 0,
        "candles_ingested": 0,
        "max_days_per_invocation": MAX_COINBASE_BACKFILL_DAYS,
    }
    if coinbase_backfill_days:
        latest_coinbase_close_times = [
            record["event_time_utc"]
            for record in records
            if record.get("feature_id") == "xrp.spot.coinbase.1h.close_price"
            and any(
                source.get("source_id") == "coinbase_spot_candles"
                for source in record.get("sources", [])
                if isinstance(source, Mapping)
            )
        ]
        if not latest_coinbase_close_times:
            coinbase_backfill["status"] = "BLOCKED_NO_BASELINE_CANDLE_BOUNDARY"
            coinbase_backfill["reason"] = "the latest Coinbase candle page produced no usable completed candle boundary"
        else:
            oldest_open = _from_iso8601(min(latest_coinbase_close_times), "oldest Coinbase candle open time")
            coinbase_backfill = _run_coinbase_candle_backfill(
                fetcher=fetcher,
                archive=archive,
                captured=captured,
                captured_s=captured_s,
                oldest_open=oldest_open,
                days=coinbase_backfill_days,
                receipts=receipts,
                records=records,
                failures=failures,
                raw_only=raw_only,
            )
            if coinbase_backfill.get("latest_source_capture_at_utc"):
                backfill_capture = _from_iso8601(
                    coinbase_backfill["latest_source_capture_at_utc"],
                    "Coinbase backfill capture time",
                )
                captured = max(captured, backfill_capture)
                captured_s = _iso(captured)

    event_source_capture = {
        "status": "NOT_SCHEDULED",
        "requested_event_count": len(EVENT_SOURCE_CAPTURE_SPECS),
        "captured_event_count": 0,
        "marker_mismatch_count": 0,
        "failed_event_count": 0,
        "registry_event_mismatch_count": 0,
        "digest_only_receipt_count": 0,
        "receipt_ids": [],
        "latest_source_capture_utc": captured_s,
        "model_eligible": False,
        "event_discovery_implemented": False,
    }
    if _event_source_capture_due(run_started_at, capture_event_sources):
        event_source_capture = _capture_public_event_sources(
            event_registry_path,
            fetcher=fetcher,
            archive=archive,
            captured=captured,
            receipts=receipts,
            failures=failures,
            raw_only=raw_only,
        )
        latest_source_capture = max(
            latest_source_capture,
            _from_iso8601(
                event_source_capture["latest_source_capture_utc"],
                "primary event source latest capture",
            ),
        )
        captured = latest_source_capture
        captured_s = _iso(captured)

    receipt_chain_verification = archive.write_manifest(
        output / "receipt_chain_manifest.json",
        previous_manifest_path=previous_receipt_chain_manifest_path,
        continuity_status=receipt_chain_continuity_status,
        cross_run_path=output / "cross_run_receipt_chain.json",
    )
    cross_run_receipt_chain = archive.cross_run_manifest or {}

    previous_event_source_entries: list[dict[str, Any]] = []
    previous_event_source_receipt_status = os.getenv(
        "BARROT_PREVIOUS_EVENT_SOURCE_RECEIPTS_STATUS",
        "NOT_PROVIDED",
    )
    if previous_event_source_receipts_path is not None:
        previous_event_source_entries, previous_event_source_receipt_state = _load_previous_event_source_receipt_archive(
            previous_event_source_receipts_path,
            expected_run_id=previous_event_source_receipts_run_id,
            previous_manifest_path=previous_receipt_chain_manifest_path,
            expected_branch=os.getenv("GITHUB_REF_NAME"),
            expected_repository=os.getenv("GITHUB_REPOSITORY"),
        )
        previous_event_source_receipt_status = previous_event_source_receipt_state["status"]
    previous_event_source_archive_entry_count = len(previous_event_source_entries)

    legacy_event_source_seed_entries: list[dict[str, Any]] = []
    legacy_event_source_seed_status: dict[str, Any] = {
        "status": "NOT_PROVIDED",
        "source_run_id": None,
        "entry_count": 0,
        "artifact_sha256": None,
    }
    if legacy_event_source_receipt_seed_path is not None:
        legacy_event_source_seed_entries, legacy_event_source_seed_status = _load_legacy_event_source_receipt_seed(
            legacy_event_source_receipt_seed_path
        )

    merged_event_source_entries: dict[str, dict[str, Any]] = {}
    for index, entry in enumerate([*previous_event_source_entries, *legacy_event_source_seed_entries]):
        validated_entry = _validate_event_source_receipt_archive_entry(entry, index)
        receipt_id = validated_entry["receipt"]["receipt_id"]
        existing = merged_event_source_entries.get(receipt_id)
        if existing is not None and _canonical(existing) != _canonical(validated_entry):
            raise XRPIngestionError("previous and legacy event receipt sources contain a conflicting receipt ID")
        merged_event_source_entries[receipt_id] = validated_entry
    previous_event_source_entries = list(merged_event_source_entries.values())

    current_event_source_receipts = [
        dict(receipt)
        for receipt in receipts
        if isinstance(receipt, Mapping)
        and receipt.get("source_id") in EVENT_SOURCE_CAPTURE_BY_ID
    ]
    event_source_receipt_archive, current_event_source_receipt_count = _build_event_source_receipt_archive(
        previous_event_source_entries,
        current_event_source_receipts,
        cross_run_receipt_chain,
        branch=os.getenv("GITHUB_REF_NAME"),
        repository=os.getenv("GITHUB_REPOSITORY"),
    )
    _write_json(output / "event_source_receipts.json", event_source_receipt_archive)

    timeline_receipt_by_id: dict[str, Mapping[str, Any]] = {}
    for receipt in [*receipts, *(entry["receipt"] for entry in previous_event_source_entries)]:
        if not isinstance(receipt, Mapping):
            continue
        receipt_id = receipt.get("receipt_id")
        if not isinstance(receipt_id, str):
            continue
        existing = timeline_receipt_by_id.get(receipt_id)
        if existing is not None and _canonical(existing) != _canonical(receipt):
            raise XRPIngestionError("current and carried-forward event receipts contain a conflicting receipt ID")
        timeline_receipt_by_id[receipt_id] = receipt
    timeline_receipts = list(timeline_receipt_by_id.values())


    if include_noncommercial_xrpl_nodes:
        xrpl_node_reconciliation = _reconcile_xrpl_node_records(records, xrpl_node_payloads)
    else:
        xrpl_node_reconciliation = {
            "status": "NOT_COLLECTED_PROVIDER_TERMS_POLICY",
            "reason": "free_noncommercial_xrpl_nodes_are_excluded_from_default_and_scheduled_collection",
            "required_source_count": len(XRPL_NODE_SOURCES),
            "observed_source_count": 0,
            "observed_source_ids": [],
            "observations": {},
            "integrity_check_only": True,
            "model_admission_allowed": False,
            "model_admission_reason": "provider_terms_policy_blocks_scheduled_use",
        }
    if xrpl_node_reconciliation["status"] != "AGREED":
        for source_id in xrpl_node_reconciliation["observed_source_ids"]:
            raw_only.append(
                {
                    "source_id": source_id,
                    "reason": xrpl_node_reconciliation["reason"],
                }
            )

    database = output / "feature_store.sqlite3"
    store = HistoricalFeatureStore(database)
    store_cutoff = datetime.now(timezone.utc)
    store_cutoff_s = _iso(store_cutoff)
    prior_history = store.records_through("XRP", store_cutoff_s)
    previous_snapshot = store.snapshot_as_of("XRP", store_cutoff_s)
    previous_snapshot_id = previous_snapshot.get("snapshot_id") if previous_snapshot else None
    delta_records = _prepare_feature_delta(
        prior_history,
        records,
        captured_at_utc=captured_s,
        store_cutoff_utc=store_cutoff_s,
    )

    snapshot = None
    stored = None
    store_verification = {"valid": True, "status": "no_new_snapshot"}
    snapshot_status = "no_new_eligible_features"
    snapshot_blocked_path = output / "snapshot_blocked.json"
    if any(record.get("model_eligible") is True for record in delta_records):
        snapshot = build_feature_snapshot(
            delta_records,
            cutoff_utc=store_cutoff_s,
            captured_at_utc=store_cutoff_s,
            asset_scope=["XRP"],
        )
        stored = store.append_snapshot(snapshot)
        store_verification = store.verify_snapshot(snapshot["snapshot_id"])
        if not store_verification.get("valid"):
            raise FeatureStoreError("newly appended XRP delta snapshot failed verification")
        snapshot_status = "verified"
        snapshot_blocked_path.unlink(missing_ok=True)
        _write_json(output / "snapshot.json", snapshot)
    else:
        snapshot_blocked_path.unlink(missing_ok=True)
        _write_json(
            output / "snapshot.json",
            {
                "schema_version": 1,
                "artifact_type": "xrp_feature_store_run_delta",
                "status": snapshot_status,
                "captured_at_utc": captured_s,
                "feature_store_cutoff_utc": store_cutoff_s,
                "previous_snapshot_id": previous_snapshot_id,
                "delta_record_count": 0,
                "snapshot_id": None,
            },
        )

    evaluation_as_of = datetime.now(timezone.utc)
    evaluation_as_of_s = _iso(evaluation_as_of)
    walk_forward, history_records = _walk_forward_report(
        store,
        evaluation_as_of_utc=evaluation_as_of_s,
        horizons=normalized_walk_forward_horizons,
    )
    drift_report = monitor_feature_drift(
        history_records,
        cutoff_utc=evaluation_as_of_s,
        reference_days=30,
        current_days=7,
        min_samples_per_window=30,
    )
    _write_json(output / "drift_report.json", drift_report)
    checkpoint = store.checkpoint()
    _write_json(output / "walk_forward.json", walk_forward)

    sec_capital_events_payload = {
        "schema_version": 2,
        "artifact_type": "barrot.xrp.sec_edgar_capital_event_capture",
        "captured_at_utc": captured_s,
        "data_cutoff_utc": captured_s,
        "status": sec_capture["summary"]["status"],
        "issuer_registry": list(SEC_ISSUERS),
        "filing_events": sec_capture["filing_events"],
        "primary_document_events": sec_capture["primary_document_events"],
        "capital_facts": sec_capture["capital_facts"],
        "summary": sec_capture["summary"],
        "model_eligible": False,
        "forecast_status": "NOT_ISSUED",
        "limitations": [
            "Submissions and companyfacts are captured as primary regulatory records; up to four latest primary documents across 8-K, 10-Q, 10-K, registration and foreign-issuer form families are raw-retained during daily/manual companyfacts captures.",
            "Primary filing documents are preserved as research-only bytes; narrative extraction, custom inline-XBRL extensions and exhibit indexing are not automated and still require filing-text review.",
            "Gross/net basis is populated only when explicitly stated in an XBRL fact label.",
            "No XRP purchase, sale, collateral deployment or use of proceeds is inferred from financing facts.",
            "SEC observations remain research-only and model-ineligible; issuer financing is not XRP spot demand.",
        ],
    }
    _write_json(output / "sec_capital_events.json", sec_capital_events_payload)
    _write_json(output / "receipt_manifest.json", receipts)
    _write_json(output / "source_failures.json", failures)
    _write_json(output / "raw_only_sources.json", raw_only)
    _write_json(
        output / "research_only_observations.json",
        {
            "schema_version": 1,
            "artifact_type": "xrp_research_only_observations",
            "captured_at_utc": captured_s,
            "observation_count": len(research_only_observations),
            "model_eligible": False,
            "observations": research_only_observations,
        },
    )
    raw_only_source_ids = sorted({
        item["source_id"]
        for item in raw_only
        if isinstance(item, Mapping)
        and isinstance(item.get("source_id"), str)
        and item["source_id"].strip()
    })
    raw_only_entries_without_source_id_count = sum(
        1
        for item in raw_only
        if not isinstance(item, Mapping)
        or not isinstance(item.get("source_id"), str)
        or not item["source_id"].strip()
    )
    endpoint_url_by_id = dict(ENDPOINTS)
    disabled_source_records = [
        {
            "source_id": source_id,
            "source_uri": endpoint_url_by_id.get(source_id),
            "status": "DISABLED_AUTOMATED_INGESTION",
            "reason": policy["reason"],
            "terms_url": policy["terms_url"],
            "data_collected": False,
            "numeric_values_persisted": False,
            "model_eligible": False,
        }
        for source_id, policy in sorted(DISABLED_AUTOMATED_SOURCE_POLICIES.items())
    ]
    _write_json(
        output / "disabled_sources.json",
        {
            "schema_version": 1,
            "artifact_type": "xrp_ingestion_disabled_sources",
            "captured_at_utc": captured_s,
            "source_count": len(disabled_source_records),
            "sources": disabled_source_records,
        },
    )
    summary = {
        "schema_version": 1,
        "artifact_type": "xrp_public_market_ingestion_run",
        "adapter_version": ADAPTER_VERSION,
        "parser_version": PARSER_VERSION,
        "run_started_at_utc": run_started_s,
        "captured_at_utc": captured_s,
        "data_cutoff_utc": captured_s,
        "feature_store_cutoff_utc": store_cutoff_s,
        "evaluation_as_of_utc": evaluation_as_of_s,
        "source_receipt_count": len(receipts),
        "disabled_source_count": len(disabled_source_records),
        "disabled_source_ids": sorted(DISABLED_AUTOMATED_SOURCE_IDS),
        "disabled_sources": disabled_source_records,
        "disabled_sources_path": "disabled_sources.json",
        "event_source_capture": event_source_capture,
        "event_timeline_data_cutoff_utc": captured_s,
        "coinbase_backfill": coinbase_backfill,
        "quote_basis": quote_basis_diagnostics,
        "quote_basis_path": "quote_basis.json",
        "quote_basis_feature_count": len(quote_basis_records),
        "receipt_chain_manifest_path": "receipt_chain_manifest.json",
        "receipt_chain_verification": receipt_chain_verification,
        "cross_run_receipt_chain_path": "cross_run_receipt_chain.json",
        "cross_run_continuity_status": cross_run_receipt_chain.get("continuity_status", "UNKNOWN"),
        "cross_run_continuity_verified": cross_run_receipt_chain.get("continuity_verified", False),
        "cross_run_sequence": cross_run_receipt_chain.get("sequence"),
        "cross_run_chain_sha256": cross_run_receipt_chain.get("cross_run_chain_sha256"),
        "external_receipt_anchor_status": cross_run_receipt_chain.get("external_anchor_status", "NOT_ANCHORED"),
        "source_failure_count": len(failures),
        "raw_only_source_count": len(raw_only),
        "raw_only_unique_source_count": len(raw_only_source_ids),
        "raw_only_source_ids": raw_only_source_ids,
        "raw_only_entries_without_source_id_count": raw_only_entries_without_source_id_count,
        "sec_edgar": sec_capture["summary"],
        "sec_capital_events_path": "sec_capital_events.json",
        "research_only_observation_count": len(research_only_observations),
        "research_only_observations_path": "research_only_observations.json",
        "morpho_cbxrp_normalization": morpho_cbxrp_normalization,
        "collection_policy": {
            "noncommercial_xrpl_nodes_included": include_noncommercial_xrpl_nodes,
            "disabled_automated_source_ids": sorted(DISABLED_AUTOMATED_SOURCE_IDS),
            "disabled_automated_source_policy": "license_restricted_sources_not_requested_until_written_permission_is_obtained",
            "default_scheduled_endpoints_exclude_noncommercial_xrpl_nodes": True,
            "excluded_noncommercial_xrpl_node_source_ids": (
                [] if include_noncommercial_xrpl_nodes else sorted(NONCOMMERCIAL_XRPL_NODE_SOURCE_IDS)
            ),
            "reason": (
                "The official XRPL public-server directory classifies the free InFTF and Honeycluster endpoints as non-commercial. "
                "Scheduled collection requires a self-hosted or contracted commercial endpoint."
            ),
        },
        "weekly_source_policy": {
            "source_ids": sorted(WEEKLY_SOURCE_IDS),
            "capture_window_utc": (
                "Saturday 00:10-01:59 UTC after standard Friday releases; "
                "21:03-21:59 UTC on official delayed Monday dates; "
                "Wednesday/Friday 21:03-21:59 UTC only after a confirmed semiweekly effective date"
            ),
            "captured_source_ids": [source_id for source_id, _url in weekly_endpoints],
            "parsed_source_ids": parsed_weekly_source_ids,
            "raw_only_source_ids": [
                source_id for source_id, _url in weekly_endpoints
                if source_id not in parsed_weekly_source_ids
            ],
            "scheduled_delayed_release_dates_utc": sorted(CFTC_DELAYED_RELEASE_DATES_2026),
            "semiweekly_effective_date_confirmed": CFTC_SEMIWEEKLY_EFFECTIVE_DATE,
            "planned_semiweekly_release_days": ["Wednesday", "Friday"],
            "skipped_source_ids": sorted(
                WEEKLY_SOURCE_IDS - {source_id for source_id, _url in weekly_endpoints}
            ),
            "reason": (
                "The CFTC COT added/dropped-contract index, Legacy Futures-Only report, and Traders in Financial Futures report are captured together after the official release. "
                "The Legacy Futures-Only and TFF reports are parsed into separate date-only research features with their distinct trader taxonomies and contract units; "
                "the added/dropped index is stored as a separate research-only reporting-universe observation. "
                "All CFTC features remain model-ineligible, and missing or dropped contracts are never zero-filled. "
                "The official release schedule lists delayed 2026 dates on November 16, November 30, and December 28; "
                "the adapter captures the listed Monday releases after 15:30 America/New_York. CFTC announced on "
                "October 27 a plan to publish Monday data on Wednesday and Wednesday data on Friday, but no effective "
                "date has been confirmed; the semiweekly capture path remains disabled until that date is set."
            ),
        },
        "xrpl_node_reconciliation": xrpl_node_reconciliation,
        "input_feature_record_count": len(records),
        "delta_feature_record_count": len(delta_records),
        "snapshot_status": snapshot_status,
        "snapshot_id": snapshot.get("snapshot_id") if snapshot else None,
        "eligible_feature_record_count": snapshot.get("eligible_record_count", 0) if snapshot else 0,
        "excluded_feature_record_count": snapshot.get("excluded_record_count", 0) if snapshot else 0,
        "previous_snapshot_id": previous_snapshot_id,
        "store_receipt": stored,
        "store_verification": store_verification,
        "feature_store_checkpoint": checkpoint,
        "feature_store_snapshot_count": store.snapshot_count(),
        "feature_store_history_record_count": len(history_records),
        "feature_store_restore_source": os.getenv("BARROT_FEATURE_STORE_RESTORE_SOURCE", "unknown"),
        "walk_forward_status": walk_forward["overall_status"],
        "walk_forward_forecast_count": walk_forward["forecast_count"],
        "walk_forward_report_version": WALK_FORWARD_REPORT_VERSION,
        "walk_forward_horizon_labels": list(normalized_walk_forward_horizons),
        "walk_forward_horizons_seconds": [WALK_FORWARD_HORIZON_SECONDS[label] for label in normalized_walk_forward_horizons],
        "drift_monitor_version": DRIFT_MONITOR_VERSION,
        "drift_status": drift_report["status"],
        "drift_report_path": "drift_report.json",
        "drift_report_retention_days": DRIFT_REPORT_RETENTION_DAYS,
        "drift_report_sha256": drift_report["report_sha256"],
        "drift_feature_count": drift_report["feature_count"],
        "drift_evaluated_feature_count": drift_report["evaluated_feature_count"],
        "drift_forecast_issuance_allowed": drift_report["forecast_issuance_allowed"],
        "forecast_status": "NOT_ISSUED",
        "forecast_model_eligible": False,
        "paper_trade_executed": False,
        "storage_scope": (
            "append-only SQLite feature history restored from an exact-key GitHub Actions cache; "
            "when no exact cache key exists, the latest successful per-run feature-store checkpoint "
            "(7-day retention) is restored, with the daily/manual feature-store archive "
            "(90-day retention) as fallback; per-run raw-source artifacts are retained 90 days; "
            "cache is derived and evictable, not an immutable source of truth"
        ),
        "artifact_retention_days": 90,
        "feature_store_backup_retention_days": 90,
        "feature_store_backup_frequency": "daily_plus_manual_dispatch",
        "feature_store_checkpoint_retention_days": 7,
        "feature_store_checkpoint_frequency": "every_ingestion_run",
        "feature_store_restore_strategy": "exact_cache_key_then_latest_per_run_checkpoint_then_daily_archive",
        "feature_store_restore_search_max_pages": 30,
        "feature_store_rebuild_from_raw_artifacts_implemented": False,
        "limitations": [
            "Spot coverage includes Binance XRP/USDT, Bitstamp, Coinbase and Kraken XRP/USD, Bitbank XRP/JPY, and OKX XRP/USDT; same-venue OKX USDT/USD can produce top-of-book USD-normalized features only when timestamp-skew and freshness gates pass. Deribit XRP-USDC perpetual ticker and L2 snapshots remain raw-only, while derivatives history/features remain Binance USD-M XRPUSDT only.",
            "Only OKX top-of-book XRP-USDT quotes are converted to USD, and only with a same-venue USDT-USD snapshot no more than 60 seconds apart and both snapshots no more than 300 seconds old; Binance and Bybit XRP-USDT quotes and Binance-reported open-interest value remain unconverted, while open-interest contracts, quote value, funding fractions and account ratios remain separate units.",
            "The normalized OKX USD features are top-of-book only, share one OKX publisher-independence group, and do not establish independent corroboration, full-depth USD liquidity, or a synchronized cross-venue market.",
            "Historical Binance funding settlements are timestamped per event; the actual funding interval is not assumed fixed. Binance open-interest and global long/short history are one-hour observations limited to the latest 30 days, with no-trade gaps preserved as missing.",
            "Binance, Coinbase and Bybit order-book features are point-in-time snapshots, not continuous book reconstructions; sequence identifiers are retained where supplied but no WebSocket sequence bridge is maintained. Provider HTTP failures exclude the affected venue from that run's snapshot. Kraken depth requires a fresh HTTP Date header; OKX depth is admitted only with a fresh exchange-provided snapshot timestamp and does not establish sequence continuity; Deribit XRP-USDC perpetual L2 remains raw-only until contract amount units, depth semantics and sequence continuity are independently validated.",
            "Historical Binance and Coinbase candles are known to this collector only at captured_at_utc; they cannot be used at earlier historical cutoffs. Coinbase history beyond the latest endpoint page is manual-only, bounded to 365 additional days, paged at no more than 300 hourly candles per request, and never polled by the scheduled workflow.",
            "Raw source bytes and receipts are retained in per-run artifacts for 90 days; independent external timestamp anchoring and long-term immutable object storage are not configured.",
            "The cumulative SQLite feature store uses an exact-key cache when available, otherwise the latest successful per-run checkpoint (7-day retention), with the daily/manual archive (90-day retention) as fallback. Cache remains derived and evictable; if no checkpoint or daily archive is available, continuity can still fall back to bootstrap. Automatic rebuild from raw receipts is not yet implemented.",
            "The historical evaluator covers Binance XRP/USDT and Coinbase XRP/USD hourly closes across the configured 1h, 4h, 24h, 7d and 30d horizon matrix; hourly scheduled runs evaluate 1h, while daily/manual runs evaluate the full matrix with horizon-sized embargoes. Multi-day target windows overlap. The evaluator implements paired temporal and source-clustered moving-block bootstrap diagnostics: the routine walk-forward report uses 1,000 resamples at 95% confidence by default, while the separate policy-v6 candidate-readiness evaluator requires at least 10,000 resamples and Bonferroni-adjusted 99.375% individual confidence across four baselines and two loss metrics in both out-of-sample and later shadow windows, with at least 100 paired origins, five receipt-backed source clusters and five origins per cluster. These checks are implemented but have not been demonstrated on real XRP candidate/shadow cohorts because no trained XRP-specific candidate or independent shadow cohort exists. The reported effective sample size remains the count of non-overlapping target intervals; it does not remove residual serial dependence or source correlation. All results remain descriptive and model-ineligible.",
            "XRP Insights attributed exchange-wallet balances are scheduled for hash-only raw capture; they are not promoted to exchange-flow features until date, wallet-set, same-wallet and coverage-change semantics are parsed and independently checked.",
            "XRP Insights ETF metadata is retained with a raw receipt; its CSV is schema-validated in memory, recorded as a hash-only receipt under the publisher redistribution terms, and reduced to one attributed latest-date aggregate that is never promoted to model features.",
            "Bitwise XRP ETF, Grayscale GXRP and REX XRPR primary issuer pages are captured as SHA-256-receipted raw-only HTML; holdings are not parsed into features until page-vintage and parser validation are implemented.",
            "The historical evaluator uses naive, momentum, mean-reversion and volatility baselines. Rolling temporal temperature scaling is applied only to deterministic baseline probabilities using earlier resolved out-of-sample outcomes; this is not a trained predictive model or independent shadow evaluation.",
            "A univariate PSI feature-distribution drift report is generated on every scheduled ingestion. It does not measure label/concept drift, uses provisional thresholds, and never authorizes forecast issuance.",
            "The default scheduled collector excludes the free InFTF and Honeycluster XRPL public-node endpoints because the official directory classifies them as non-commercial. A self-hosted or contracted commercial endpoint is required for sustained collection.",
            "An explicit one-off non-commercial research capture may compare the two nodes' validated-ledger index/hash, but node agreement is integrity-only, never model-eligible, and never independent economic corroboration.",
            "This collector does not issue directional forecasts, trading signals, recommendations or paper trades.",
        ],
    }
    event_timeline_capture = _capture_event_timeline_registry(
        event_registry_path,
        captured_s,
        raw_receipts=timeline_receipts,
    )
    _write_json(output / "event_timeline.json", event_timeline_capture)
    summary["event_source_receipt_archive"] = {
        "status": "WRITTEN",
        "previous_archive_status": previous_event_source_receipt_status,
        "previous_archive_entry_count": previous_event_source_archive_entry_count,
        "legacy_seed_status": legacy_event_source_seed_status["status"],
        "legacy_seed_source_run_id": legacy_event_source_seed_status["source_run_id"],
        "legacy_seed_entry_count": legacy_event_source_seed_status["entry_count"],
        "legacy_seed_artifact_sha256": legacy_event_source_seed_status["artifact_sha256"],
        "carried_forward_entry_count": len(previous_event_source_entries),
        "current_capture_receipt_count": current_event_source_receipt_count,
        "entry_count": event_source_receipt_archive["entry_count"],
        "source_run_id": event_source_receipt_archive["source_run_id"],
        "artifact_sha256": event_source_receipt_archive["artifact_sha256"],
        "storage_policy": event_source_receipt_archive["storage_policy"],
    }
    summary.update({
        "event_timeline_path": "event_timeline.json",
        "event_timeline_status": event_timeline_capture["registry_status"],
        "event_timeline_sha256": event_timeline_capture["artifact_sha256"],
        "event_registry_sha256": event_timeline_capture.get("registry_sha256"),
        "event_count": event_timeline_capture["event_count"],
        "event_excluded_count": event_timeline_capture.get("excluded_event_count", 0),
        "scenario_count": event_timeline_capture["scenario_count"],
        "event_timeline_receipt_complete": event_timeline_capture["receipt_complete"],
        "event_receipt_linkage": event_timeline_capture.get("receipt_linkage"),
        "event_timeline_model_eligible": False,
        "event_timeline_forecast_status": "NOT_ISSUED",
    })
    _write_json(output / "quote_basis.json", quote_basis_diagnostics)
    _write_json(output / "summary.json", summary)
    return summary

def main() -> None:
    parser = argparse.ArgumentParser(description="Capture public XRP spot, order-book, funding, open-interest and positioning data.")
    parser.add_argument("--output-dir", default="artifacts/xrp_ingestion")
    parser.add_argument("--event-registry", default=None, help="Curated XRP event registry JSON; defaults to research/xrp_intelligence/event_registry_current.json.")
    parser.add_argument(
        "--previous-receipt-chain-manifest",
        default=None,
        help="Restored cross-run receipt-chain index from the latest successful same-branch ingestion run.",
    )
    parser.add_argument(
        "--receipt-chain-continuity-status",
        choices=("BOOTSTRAP", "CONTINUED", "MISSING_PREDECESSOR_ARTIFACT"),
        default=os.getenv("BARROT_RECEIPT_CHAIN_CONTINUITY_STATUS", "BOOTSTRAP"),
        help="Explicit predecessor state; a missing predecessor keeps continuity unverified.",
    )
    parser.add_argument(
        "--capture-event-sources",
        action="store_true",
        help="Capture the bounded, marker-checked primary event-source pages now; scheduled runs do this once daily at 00:15 UTC.",
    )
    parser.add_argument(
        "--previous-event-source-receipts",
        default=None,
        help="Verified cumulative digest-only primary event receipt archive from the immediately preceding same-branch run.",
    )
    parser.add_argument(
        "--previous-event-source-receipts-run-id",
        default=None,
        help="Exact GitHub run ID that produced the restored event receipt archive.",
    )
    parser.add_argument(
        "--legacy-event-source-receipt-seed",
        default=None,
        help="Pinned, verified recovery seed for seven digest-only primary event receipts from run 46548912497.",
    )
    parser.add_argument(
        "--include-sec-filings",
        action="store_true",
        help="Capture read-only SEC EDGAR submissions for Evernorth, Coinbase and Circle.",
    )
    parser.add_argument(
        "--include-sec-companyfacts",
        action="store_true",
        help="Also capture SEC companyfacts on daily/manual runs; facts remain research-only.",
    )
    parser.add_argument(
        "--coinbase-backfill-days",
        type=int,
        default=0,
        help="Manual-only additional Coinbase XRP-USD hourly history before the latest candle page (0 disables; maximum 365 days).",
    )
    parser.add_argument(
        "--walk-forward-horizons",
        default="1h",
        help="Comma-separated historical evaluation horizons: 1h,4h,24h,7d,30d. The scheduled workflow selects 1h hourly and the full matrix daily.",
    )
    args = parser.parse_args()
    horizons = _normalize_walk_forward_horizons(args.walk_forward_horizons)
    summary = run_ingestion(
        args.output_dir,
        include_sec_filings=args.include_sec_filings or args.include_sec_companyfacts,
        include_sec_companyfacts=args.include_sec_companyfacts,
        coinbase_backfill_days=args.coinbase_backfill_days,
        walk_forward_horizons=horizons,
        event_registry_path=args.event_registry,
        previous_receipt_chain_manifest_path=args.previous_receipt_chain_manifest,
        receipt_chain_continuity_status=args.receipt_chain_continuity_status,
        capture_event_sources=True if args.capture_event_sources else None,
        previous_event_source_receipts_path=args.previous_event_source_receipts,
        previous_event_source_receipts_run_id=args.previous_event_source_receipts_run_id,
        legacy_event_source_receipt_seed_path=args.legacy_event_source_receipt_seed,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
