# Mission Portfolio Cursor Store

## Purpose

`cursor_store` is the explicit persistence contract for the five-mission
round-robin cursor. It restores the configuration field that
`docs/handoffs/BARROT_DIRECTIVE_2026-11-30_v3.md` §1 said had been removed, on
the owner's 2026-12-01 instruction to restore it as an independently validated
component.

It does **not** add a scheduler or a second ledger. `LearningCurriculum` remains
the only selector, and `AutonomousTaskStore` remains the only persistence
backend. The cursor store is a validation, migration and recovery layer around
the existing `mission_portfolio` checkpoint.

## Configuration

Declared in `data/missions/primary_mission.json` and
`barrot_agent/data/missions/primary_mission.json` under
`mission_portfolio.cursor_store`. The two files must stay byte-identical.

```json
"cursor_store": {
  "schema_version": "barrot.cursor-store.v1",
  "component": "barrot_agent.orchestration.cursor_store.MissionPortfolioCursorStore",
  "backend": "AutonomousTaskStore",
  "task_id": "mission_portfolio",
  "path": ".barrot/autonomous_tasks/mission_portfolio.json",
  "owner": "LearningCurriculum",
  "validation": "fail_closed_on_load_and_save",
  "recovery": "quarantine_and_rebuild",
  "migration": "autonomous_task_store_v1",
  "max_save_retries": 16
}
```

`MissionRegistry` rejects a portfolio whose cursor store is missing, uses a
different backend, changes the task id or owner, declares a path that escapes
the workspace or does not match the `AutonomousTaskStore` location, or has an
invalid retry limit.

## Ownership and persistence location

| Item | Owner |
|---|---|
| Selection policy and goal choice | `LearningCurriculum` |
| Manifest/config validation | `MissionRegistry` |
| Cursor schema, migration, recovery | `MissionPortfolioCursorStore` |
| Atomic file I/O and locking | `AutonomousTaskStore` |

Persistence path, relative to the workspace:

```
.barrot/autonomous_tasks/mission_portfolio.json
```

The cursor identity is unchanged: task id `mission_portfolio`, same file the
scheduler already used. Existing rotation and history are not reset.

## Persisted state

```json
{
  "cursor_schema": "barrot.mission-cursor.v1",
  "history": [
    {"mission_id": "xrp_intelligence_prediction_engine", "selection": 1},
    {"mission_id": "professional_audio_production", "selection": 2}
  ],
  "history_archived_count": 0,
  "history_archive_digest": "",
  "selection_count": 2,
  "last_selected_mission_id": "professional_audio_production",
  "cursor_position": 2,
  "integrity": {
    "algorithm": "sha256",
    "history_digest": "<64 hex characters>",
    "selection_count": 2,
    "last_selected_mission_id": "professional_audio_production",
    "cursor_position": 2
  }
}
```

- `history` is the ordered selection history. `AutonomousTaskStore` retains the
  newest 50 entries and archives older entries into
  `history_archived_count` / `history_archive_digest`.
- `selection_count` is the total number of selections, including archived ones.
- `last_selected_mission_id` is the last mission actually selected.
- `cursor_position` is the index of the next mission in manifest order
  (0-4). After the fifth mission it wraps to 0.
- `integrity.history_digest` is a SHA-256 over the cursor schema, retained
  history, archive metadata, selection count, last mission and cursor position.

Integrity metadata detects accidental corruption. It is not a signature and is
not an authorization control; the file is workspace-local.

## Validation

Validation runs on every load and save:

- Cursor schema must be `barrot.mission-cursor.v1`.
- History must be a bounded list of `{mission_id, selection}` objects.
- Every mission id must be one of the five manifest missions.
- Selection numbers must be contiguous and match `history_archived_count`.
- `selection_count` must equal archived count plus retained history length.
- `last_selected_mission_id` must match the final history entry.
- `cursor_position` must be the next index after the last selected mission.
- Archived-history metadata must be a valid SHA-256 digest and count pair.
- The integrity digest and its redundant fields must match the content.

Semantic violations raise `CursorStateError` and leave the file untouched. The
store does not guess a rotation that cannot be proven from retained history.

## Recovery behavior

| Condition | Behavior |
|---|---|
| File missing | Empty cursor (`selection_count: 0`); the next selection starts at mission 1. |
| File unreadable (invalid JSON, not an object) | Move the file to `mission_portfolio.unreadable-<timestamp>-<digest>.json`, write a recovery record, and start from an empty cursor. The original bytes are preserved. |
| Integrity metadata only is inconsistent | Quarantine the original as `mission_portfolio.integrity_mismatch-<timestamp>-<digest>.json`, recompute integrity from the validated history, and continue from the same selection count and position. |
| Semantic history inconsistency | Fail closed with `CursorStateError`. No quarantine, no overwrite. An operator must inspect the file. |
| Store schema/identity mismatch or oversized checkpoint | Fail closed. The file is not moved. |

Recovery is observable, not silent. Each recovery writes:

```
.barrot/autonomous_tasks/mission_portfolio.recovery.json
```

with the reason, timestamp, quarantined path and the recovered cursor values.
`MissionPortfolioCursorStore.status()` reports the path, existence, selection
count, last mission, cursor position, history length, archive count and last
load/recovery report.

## Migration

`MissionPortfolioCursorStore.migrate()` reads the existing
`AutonomousTaskStore` cursor and fills only fields that are absent:

- missing `cursor_schema`
- missing `cursor_position` (derived from `last_selected_mission_id`)
- missing `selection_count` (derived from archived count plus history length)
- missing `last_selected_mission_id` (derived from the final history entry)
- missing per-entry `selection` numbers (derived from archive count and order)
- missing `integrity` metadata (derived from the existing history)

Explicit values are never overwritten. The history list, selection count and
rotation are preserved. Normal scheduler operation also migrates in memory on
load and persists the normalized state with the next selection, so an explicit
`migrate()` call is optional for a healthy legacy cursor.

Archived-history entries cannot be reconstructed if a legacy file contains
`history_archived_count > 0` but no valid `history_archive_digest`; that case
fails closed rather than discarding unverifiable history.

## Concurrency

`AutonomousTaskStore` serializes loads and saves with an advisory `flock` and
an optimistic `updated_at` check. A worker that loses a race gets
`RuntimeError`; `LearningCurriculum` reloads and selects the next mission
instead of overwriting the winner. `max_save_retries` bounds that loop
(default 16). Under concurrent workers, the resulting history is still one
contiguous round-robin sequence because each successful save advances exactly
one position.

## Tests

```bash
python3 -m pytest -q -c /dev/null --rootdir=. -p no:cacheprovider \
  tests/test_cursor_store.py \
  tests/test_mission_portfolio_cross_process.py \
  tests/test_five_mission_portfolio.py \
  tests/test_autonomous_state.py \
  tests/test_xrp_mission_priority.py \
  tests/test_xrp_primary_mission_contract.py
```

`tests/test_cursor_store.py` covers manifest/config validation, five-mission
rotation, fresh-process persistence, concurrent workers, missing/unreadable/
integrity-damaged recovery, fail-closed semantic corruption, migration without
history loss and observable status.
