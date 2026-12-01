# Forecast Ledger Connection — Research

**Date:** 2026-11-28
**Repository:** `/root/barrot/B-Agent-repair-20261125-113820`
**Commit:** `9165476b5` (branch `repair/dual-agent-state-invalidation`)
**Question:** Does `walk_forward.py` — or anything it calls — produce forecast
objects that satisfy `ForecastLedger`'s issuance contract?

**Basis.** Read in full: `barrot_agent/evolution/forecast_ledger.py` (1,449
lines), `barrot_agent/evolution/walk_forward.py` (881 lines), and
`tests/test_forecast_ledger.py` (1,861 lines). Also read
`barrot_agent/evolution/paired_block_bootstrap.py` lines 244–864 and
`research/xrp_intelligence/forecast-ledger-contract.md`. No code was changed
and no market data was run.

One discrepancy with the brief: `pytest --collect-only` reports **115** tests
in `tests/test_forecast_ledger.py`, not 117. It does not affect the finding,
but the count should not be repeated as 117 without re-checking.

## 1. The ledger's actual issuance API

The public issuance method is `ForecastLedger.record_forecast`, defined at
`forecast_ledger.py:1142`:

```python
def record_forecast(self, record: Mapping[str, Any]) -> str:   # line 1142
```

It takes one mapping and returns a `forecast_id` (the SHA-256 of the normalized
payload). It does not accept a dataclass, a walk-forward record, or a file path.

Its preconditions, in order:

1. `_normalize(record)` — line 1144. The required fields are the tuple at
   lines 941–949.
2. `_verify_readiness_certificate(payload)` — line 1145. The certificate must
   point at a readiness report already registered in the ledger database; an
   unregistered report is rejected at line 900.
3. `_verify_feature_snapshots(payload, readiness_report)` — line 1146. This
   requires a `HistoricalFeatureStore` (lines 1036–1040), and every snapshot
   must be verified, asset-scoped, and captured and stored by the cutoff.
4. Live-window checks — lines 1167–1172: `issued_at <= recorded_at`,
   `target_time > recorded_at`, and `recorded_at - issued_at <= 300` seconds.
5. Insert into `forecasts` and `events` with `recording_mode: "live_shadow"` —
   lines 1174–1188.

**Exact required fields** (25 names, from lines 941–949):

```
asset, venue, target_definition, reference_price_usd,
reference_price_timestamp_utc, reference_price_source_id,
reference_price_max_age_seconds, data_cutoff_utc, issued_at_utc,
target_time_utc, horizon_seconds, model_version, baseline_model_version,
probabilities, baseline_probabilities, flat_band_bps,
outcome_tolerance_seconds, feature_max_timestamp_utc,
feature_snapshot_ids, source_ids, assumptions, alternatives,
fee_bps, slippage_bps, readiness_certificate
```

`point_target_price_usd` is optional (lines 1026–1029).

Hard constraints beyond field presence:

- `horizon_seconds` must be one of `(3600, 14400, 86400, 604800, 2592000)` —
  line 22, enforced at line 954.
- `target_time_utc` must equal `data_cutoff_utc + horizon_seconds` exactly —
  line 972.
- `probabilities` and `baseline_probabilities` must each be exactly
  `{down, flat, up}`, in `[0, 1]`, summing to 1 — lines 74–80.
- `assumptions` and `alternatives` must be non-empty `list[str]` — lines 83–86.
- `source_ids` must exactly match the feature snapshot lineage — lines
  1129–1134.
- `feature_max_timestamp_utc` must equal the maximum feature
  information-availability timestamp — lines 1135–1138.
- `reference_price_timestamp_utc` must not exceed the cutoff, and the price
  must be no older than the declared maximum age — lines 961–967.

The other public write path is the readiness registration:

```python
def register_readiness_report(
    self,
    report_bytes: bytes,
    *,
    receipt_id: str,
    raw_receipt_bytes: Mapping[str, bytes],
) -> str:                                                       # lines 823–829
```

That report must be canonical JSON, schema `barrot.xrp.model-readiness.v6`,
status `PASS`, signed by an Ed25519 evaluator key loaded from
`BARROT_XRP_EVALUATOR_PUBLIC_KEYS_JSON`, and include a dataset manifest with
raw byte-addressed receipts. `record_forecast` cannot succeed before this
registration.

There is no automatic outcome recording. `resolve_forecast` (line 1197) is a
separate call.

## 2. What walk_forward produces

`evaluate_chronological_walk_forward(...) -> dict[str, Any]` is defined at
`walk_forward.py:325` (return annotation at line 352). It is a pure evaluation
function: it reads records, builds point-in-time snapshots, and returns a dict.
It writes no files and never calls the ledger.

The return dict starts at line 825. The relevant top-level keys:

- `schema_version: "barrot.xrp.walk-forward.v1"` — line 826
- `evaluation_type: "chronological_walk_forward"` — line 827
- `status: "SCORED" | "INSUFFICIENT_HISTORY" | "INSUFFICIENT_EFFECTIVE_HISTORY"`
  — lines 807–820
- `forecasts: list[dict]` — line 861
- `metrics: dict[model_id, ...]` — line 852
- `paired_uncertainty` — line 853
- `live_forecast_issued: False` — line 873
- `prediction_boundary` — lines 875–880: "Backtest results only. No live
  directional forecast or paper trade is issued."

Each forecast item is appended at lines 713–788. A trimmed example of the
shape:

```python
{
    "forecast_id": "<sha256>",
    "forecast_type": "historical_backtest_only",      # line 716
    "model_id": "momentum_sign",                      # line 717
    "model_version": "deterministic-baselines-v1",    # line 718
    "asset": "XRP",
    "feature_id": "xrp.spot.mid_price.1h.close_price",
    "venue": "kraken:XRP/USD",
    "currency_pair": "XRP/USD",
    "data_cutoff_utc": "2026-11-03T16:00:00.000000Z",
    "training_cutoff_utc": "...",
    "embargo_seconds": 3600,
    "horizon_seconds": 3600,
    "target_anchor": "latest_available_completed_bar_close_time",
    "origin_event_time_utc": "...",
    "origin_bar_open_time_utc": "...",
    "origin_bar_close_time_utc": "...",              # line 730
    "target_time_utc": "...",                        # line 734
    "observed_target_event_time_utc": "...",         # line 735
    "origin_record_id": "...",
    "target_record_id": "...",
    "raw_probabilities": {"down": 0.2, "flat": 0.3, "up": 0.5},
    "probabilities": {"down": 0.2, "flat": 0.3, "up": 0.5},
    "calibration": {...},
    "alternative_scenarios": [{"class": "up", "probability": 0.5}],  # line 744
    "assumptions": {...},                            # line 752, a dict
    "outcome": {                                     # line 774
        "actual_class": "up",
        "realized_return": 0.0079,
        "target_price": 1.28,
        "outcome_event_time_utc": "...",
        "outcome_available_at_utc": "...",
    },
    "scoring": {...},
    "raw_scoring": {...},
    "live_forecast_issued": False,                   # line 785
    "paper_trade_executed": False,                   # line 786
}
```

Four forecasts are emitted per origin, one for each baseline
(`for model_id in _BASELINES`, line 674). The outcome is already attached. This
is a backtest record, not an issuance.

One structural detail matters for any future connection:
`walk_forward.py:791` calls `evaluate_paired_block_bootstrap`, the older
generic comparison function. That function returns `benchmark_model_id` and a
flat `comparisons` dict (lines 509–532), not the policy-v6 `paired_uncertainty`
shape. The repository also contains
`evaluate_candidate_readiness_uncertainty`
(`paired_block_bootstrap.py:543`), which does return the exact v6 shape
(lines 840–861), but no production code calls it — only tests
(`tests/test_paired_block_bootstrap.py:211, 250`).

## 3. Whether the two shapes match

**No.** They are not the same subsystem.

The categorical mismatch comes first. `walk_forward` emits
`forecast_type: "historical_backtest_only"` (line 716), attaches an outcome
(line 774), and sets `live_forecast_issued: False` (line 785).
`ForecastLedger.record_forecast` records only live/shadow forecasts — its
docstring says "historical backtests use separate artifacts" (line 1143) — and
it rejects any target that is not in the future at recording time (line 1169).
The contract document says the same: historical backtests "must not be inserted
as live forecasts" (`research/xrp_intelligence/forecast-ledger-contract.md`,
Status).

Field by field, against the 25 required names:

| Ledger field | In walk_forward? | Detail |
|---|---|---|
| `asset` | yes | line 719 |
| `venue` | conditional | line 721; passes through producer casing, and the ledger requires an exact match with the readiness report |
| `target_definition` | **no** | no equivalent; `target_anchor` (line 727) and `horizon_semantics` (line 846) are report-level, not a target definition |
| `reference_price_usd` | **no** | `_price(current)` is computed internally but not emitted |
| `reference_price_timestamp_utc` | partial | `origin_bar_close_time_utc` (line 730) is the same instant under a different name |
| `reference_price_source_id` | **no** | origin sources exist in the input record, but no single source ID is emitted |
| `reference_price_max_age_seconds` | **no** | only the `max_origin_age_seconds` parameter and the `origin_bar_age_seconds` output (line 731) |
| `data_cutoff_utc` | yes | line 723 |
| `issued_at_utc` | **no** | a backtest has no issue time; `data_cutoff_utc` is the availability cutoff |
| `target_time_utc` | partial | line 734, but computed as `current_event + horizon` (line 543), not `cutoff + horizon`; the ledger rejects the difference at line 972 |
| `horizon_seconds` | conditional | line 726; the ledger accepts only the five `HORIZONS` values |
| `model_version` | partial | line 718 is the constant `"deterministic-baselines-v1"` for all four baselines; there is no candidate model version |
| `baseline_model_version` | **no** | no single baseline version; four `model_id`s instead |
| `probabilities` | yes | line 740 (calibrated; `raw_probabilities` is also present) |
| `baseline_probabilities` | **no** | each item carries one model's probabilities; the paired baseline is a separate item at the same origin |
| `flat_band_bps` | partial | nested at `assumptions.flat_band_bps` (line 759), not top-level |
| `outcome_tolerance_seconds` | partial | nested as `assumptions.target_tolerance_seconds` (line 760), different name |
| `feature_max_timestamp_utc` | **no** | `_available_at` is used internally but never emitted per forecast |
| `feature_snapshot_ids` | **no** | a snapshot is built at line 516, but its `snapshot_id` is not included in the forecast item |
| `source_ids` | **no** | only `assumptions.source_independence_groups` (line 761), a different concept |
| `assumptions` | **type mismatch** | line 752 is a `dict`; the ledger requires a non-empty `list[str]` (lines 83–86) |
| `alternatives` | **no** | `alternative_scenarios` (line 744) is a `list[dict]`, not a `list[str]` |
| `fee_bps` | **no** | absent |
| `slippage_bps` | **no** | absent |
| `readiness_certificate` | **no** | walk_forward produces metrics, not a signed v6 readiness report or certificate |

In total: 14 of the 25 names are absent outright or exist only under a
different name/type, 5 are partial, 1 is a type mismatch, and 5 match by name —
but 2 of those 5 are conditional (venue casing and the horizon allow-list), and
the exact target equation is counted among the partial matches.

The gate-level requirements are also absent: no registered readiness report, no
persisted feature snapshot in a `HistoricalFeatureStore`, and no possible live
issue window. Renaming fields cannot fix any of those.

## 4. The minimum connection

Because the mismatch is categorical, no adapter over `walk_forward` alone can
satisfy the contract. The live-window check (lines 1167–1172) makes a backtest
record unrecordable even if every field were renamed. Four pieces would have to
exist:

1. **A live/shadow forecast producer** (new module; roughly 200–400 lines). It
   must run at an actual cutoff, build a point-in-time snapshot and persist it
   to `HistoricalFeatureStore` so `verified_snapshot` works, compute
   `probabilities` for a candidate model and `baseline_probabilities` for one
   baseline, and emit all 25 fields — including `issued_at_utc`,
   `reference_price_*`, `feature_snapshot_ids`, `source_ids`,
   `feature_max_timestamp_utc`, `fee_bps`, `slippage_bps`, and
   `target_definition`.

2. **A readiness-report assembler** (roughly 300–600 lines). It must produce
   `barrot.xrp.model-readiness.v6` with `status: "PASS"`,
   `evaluation_type: "chronological_walk_forward_model_evaluation"`, a dataset
   manifest with raw byte-addressed receipts, and an Ed25519
   `evaluator_attestation`. The uncertainty math already exists:
   `evaluate_candidate_readiness_uncertainty` (`paired_block_bootstrap.py:543`)
   returns the exact `paired_uncertainty` shape, but it is currently only
   called by tests. It needs a **candidate model's** out-of-sample and shadow
   observations compared against all four baselines. `walk_forward` supplies
   the four baselines, not a candidate.

3. **An outcome resolver** (roughly 100 lines). `resolve_forecast` (line 1197)
   is never called automatically. A scheduled job must record the outcome after
   `target_time + outcome_tolerance_seconds`, or mark it unscorable. Without
   this, the ledger accumulates unresolved rows and `summary()` never scores
   anything.

4. **Registration and trust configuration.** The readiness report must be
   registered before the forecast is issued, the feature store must be
   populated, and the evaluator public key must be present in
   `BARROT_XRP_EVALUATOR_PUBLIC_KEYS_JSON` (or passed to the constructor).
   This is configuration, but it is a hard prerequisite.

What `walk_forward` is actually good for is the **evaluation evidence** a
readiness report needs: out-of-sample metrics, calibration diagnostics, and
baseline comparisons. It is the benchmark side of the gate, not the issuance
side. Reusing it means extracting its metrics into the v6 report schema and
adding the missing shadow-window, dataset-manifest, and attestation pieces; it
does not require changing `walk_forward` itself.

## 5. Recommendation

**"These are not the same subsystem, my assumption was wrong."**

`walk_forward` is a historical backtest evaluator. `ForecastLedger` is a
live/shadow issuance ledger that explicitly refuses historical backtests. The
code already says so: `forecast_type: "historical_backtest_only"`
(`walk_forward.py:716`), `live_forecast_issued: False` (line 785), and
"historical backtests use separate artifacts" (`forecast_ledger.py:1143`).
Connecting them is not a small or medium wiring change; it requires a live
producer and a readiness-report assembler. The reusable asset is
`evaluate_candidate_readiness_uncertainty`, not `walk_forward`'s output.
