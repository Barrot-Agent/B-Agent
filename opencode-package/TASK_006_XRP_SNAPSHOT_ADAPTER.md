# TASK_006 — XRP snapshot adapter

Two new files. Nothing existing modified. Cap: 150 lines production.

## Precondition
1. Read barrot_agent/evolution/walk_forward.py — learn the exact dict shape
   each baseline consumes from records: Iterable[Mapping[str, Any]]. Cite
   the lines where each required field is read.
2. Read 3 files from research/xrp_intelligence/ — one microstructure
   snapshot, one position review, one identity/collateral.
3. Grep for existing adapters:
   grep -rn "research/xrp_intelligence\|artifact_type" barrot_agent/ | grep -v test | grep -v __pycache__
   If any hit → STOP and return file paths.

## Scope
- Create: barrot_agent/evolution/xrp_snapshot_adapter.py (≤150 lines)
- Create: tests/test_xrp_snapshot_adapter.py
- Do NOT modify any other file.

## Build
Function: snapshots_to_records(snapshot_dir: Path, *, handled_artifact_types: tuple[str, ...]) -> tuple[list[dict], list[dict]]
Returns (records, rejected). Rejected entries: {"path": str, "reason": str}.

Behavior:
- Iterate snapshot_dir.glob("*.json"), sort by filename
- Parse failure → rejected
- artifact_type not in handled list → rejected with reason "unhandled_artifact_type: <type>"
- Extract one record per source with numeric fields; captured_at_utc → aware UTC; preserve limitations
- Missing fields → reject that source only, keep siblings
- No disk writes

## Analysis run (inline, paste output)
Import the function, call on Path("research/xrp_intelligence") with handled_artifact_types=("cross_provider_xrp_market_microstructure_snapshot",). Print len(records), len(rejected), rejected-by-reason Counter, and records[0] if any.

## Tests — six
handled_snapshot_produces_record, unhandled_artifact_type_is_rejected,
malformed_json_is_rejected, multi_source_snapshot,
missing_required_field_rejects_source, deterministic_order.
Use tmp_path for fixtures. No pytest.skip.

## Verify — record exact output
1. python3 -c "from barrot_agent.evolution import xrp_snapshot_adapter"
2. python3 -m pytest -q tests/test_xrp_snapshot_adapter.py  (expect 6 passed)
3. python3 -m pytest -q tests/test_forecast_ledger.py tests/test_readiness_evaluator.py  (expect 128 passed)
4. wc -l barrot_agent/evolution/xrp_snapshot_adapter.py  (must be ≤150)
5. git status --porcelain  (only the two new files)

## Commit
feat(evolution): research-snapshot adapter for walk_forward record shape

## Return
1. All five verify outputs
2. Analysis run output (records, rejected by reason, sample)
3. Plain-language paragraph
4. Field coverage: which walk_forward fields does the corpus provide/miss?
5. artifact_type values handled, rest excluded
6. Precondition failure or "none"
7. One line: corpus usable, partial, or not usable?
