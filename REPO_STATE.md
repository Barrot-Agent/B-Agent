# Barrot — Repository State

> **Current reconciliation — 2026-12-27; main HEAD `0bdb04cb8630d37b2383535cb920f7a25bd528c7`.**
>
> This current section supersedes the historical inventory below wherever it conflicts. The remainder was last substantively audited on 2026-11-27 and is not a current-main inventory.
>
> **Canonical contract:** Current `AGENTS.md` defines exactly five co-equal priority-1 missions: XRP intelligence/prediction, professional audio, long-horizon continuity, RSI/AGI, and transmutation. V3, MMI and CAC-001 are shared foundations, not additional missions.
>
> **Verified current-main evidence**
>
> - Latest commit visible in main history: `0bdb04cb8630d37b2383535cb920f7a25bd528c7` (2026-12-25).
> - Exact-head push workflows retrieved: CI #8851 (run 51813814452) PASSED; Dependency Audit #6292 (51813814450) PASSED; Barrot Auto PR #629 (51813814460) PASSED. These three workflow results do not prove all mission acceptance criteria or scheduled workflows.
> - New `barrot_agent/science/barrett_ingest.py`: OpenAlex retrieval, claim extraction, mechanism classification, cross-domain scoring and MMI proposal registration. Commit dry-run reported 16 claims, 22 pairs and 4 proposals; it explicitly identified two weak proposals caused by fragment subjects. Treat as initial implementation, not validated scientific discovery or generalizable transfer.
> - Open PR listing retrieved 2026-12-27: #1787 (large draft/non-mergeable research, evidence-ledger and transmutation work) and #1727 (audio sample rendering and rights receipts). Preserve; do not merge wholesale.
> - PR #1785 merged 2026-12-23, then commit `52cc39911e3b4cfc281d8f1258210574c96aebd9` reverted it. Current main again contains `.github/workflows/barrot-pr-automerge.yml` with `contents: write` and `pull-requests: write`, and `.github/workflows/continuous-discovery-flywheel.yml` with `contents: write` and `git push -f`. This conflicts with the owner's no-force-push and governed-merge requirements. Effective branch protection was not inspected; do not claim it was bypassed.
> - `docs/WORKFLOW_AUDIT_2026-12-23.md` is stale where it describes PR #1785 as pending/awaiting merge. Re-audit workflow counts before relying on them.
>
> **Five-mission status and next milestones**
>
> 1. **XRP intelligence:** components and scheduled ingestion exist; no current forecast calibration or shadow-evaluation acceptance was established in this run. Next: inspect latest ingestion receipts, source independence and chronological evaluation artifacts. Cost: repository/data inspection; no external spend.
> 2. **Professional audio:** production/QC implementation exists; #1727 remains open for brief-declared WAV samples and rights receipts. No complete owner-accepted deliverable verified. Next: inspect #1727 against current engine, rights provenance, aligned exports and listening acceptance. Cost: render/analysis compute.
> 3. **Continuity:** current operating contract exists; repository inventory is stale. Next: reconcile state documentation and prove fresh-process recovery using existing tests. Cost: test compute.
> 4. **RSI / AGI:** bounded experiment/verification infrastructure exists; no independent held-out generalization result verified. Next: frozen baseline plus adversarial evaluation. Cost: test compute.
> 5. **Transmutation:** `barrett_ingest.py` is implemented and committed; its first dry run disclosed weak fragment claims. Next: claim-completeness checks, source-level deduplication and unfamiliar-domain transfer tests. Cost: public OpenAlex retrieval and local test compute.
>
> **Shared foundation map:** V3 = execution/orchestration/safety/provenance/verification/governance; MMI = shared ingestion/provenance method; CAC-001 = shared cognitive architecture. No sixth mission.
>
> **Platform map:** `AGENTS.md` states GitHub, Docling and SearXNG declarations do not prove live connectivity; Barrot's own GitHub MCP authentication is unverified; Docling and local SearXNG are not documented as launched/tested. External inference providers are not declared in `opencode.json`. The connected GitHub app used for this run is separate from Barrot's OpenCode credentials.
>
> **Next executable task:** isolate a security correction on a branch: quarantine scheduled auto-merge; make scheduled discovery read-only/artifact-backed; eliminate force-push persistence; retain regression tests. Inspect effective rules and exact-head checks before merge. No direct main edits or shared-history rewrites.
>
> **Completed investigation ledger:** five-mission contract present in current `AGENTS.md`; #1785 merged then reverted; current scheduled workflows retain write-capable behavior; open PRs #1787/#1727; three push workflows passed on latest visible main commit. Repeat only after repository state changes.
>
> ---
>
> ## Historical inventory — last substantive audit 2026-11-27
>
> The sections below are preserved for historical reference. Their module counts, test counts, mission priorities, branch state and absence claims have not been reconciled against current main. Re-run the probes before treating them as current.
>
> ---
> **Reconciled 2026-12-23:** This inventory reflects a Nov 27–28, 2026 audit on
> `repair/dual-agent-state-invalidation`. On `main`, PR #1788 (`d27c2ca`) reconciled
> the runtime and `primary_mission.json` with the five co-equal missions policy in
> `AGENTS.md`, and PR #1797 (`5a25884`) regenerated `docs/INDEX.md` to clear the
> `docs/cross_domain_design.md` CI failure. PR #1785 (quarantining
> `barrot-pr-automerge.yml` and removing `contents: write` from
> `continuous-discovery-flywheel.yml`) has passing tests and is awaiting ready-for-review
> and owner merge. See `docs/WORKFLOW_AUDIT_2026-12-23.md` for workflow status.

**Last updated:** 2026-11-27 (reconciliation note added 2026-12-23)
**Branch:** `repair/dual-agent-state-invalidation` (historical baseline)
**Purpose:** A one-page inventory of what exists, what works, what waits.
Written so that a future operator does not have to re-discover this by grep.

If you are about to build something, read this first.

---

## 1. Verified working (tests passing)

| Module | Lines | Tests | Notes |
|---|---:|---:|---|
| `barrot_agent/collaboration/dual_agent_deliberation.py` | 365 | 115 combined | Directional packet keys (`barrett_report` out / `chatgpt_report` in) are intentional. `add_report()` correctly resets derived state on report change. `can_execute()` means *eligible*, not *accepted*. |
| `barrot_agent/evolution/forecast_ledger.py` | 1,449 | 115 | SQLite-backed. Ed25519 evaluator attestations. Requires OOS readiness certificate before issuance. No production caller yet. |
| `barrot_agent/evolution/confidence_calibration.py` | 94 | 2 | JSON-backed. Wired into `corroboration.py`. |
| `barrot_agent/evolution/readiness_evaluator.py` | 648 | 13 | Signs walk-forward results into `register_readiness_report` input. Production signing key explicitly deferred. |
| `barrot_agent/orchestration/autonomous_state.py` | ~150 | (orchestration tests) | `AutonomousTaskStore` — atomic writes via `os.replace`, `fcntl` locking, schema versioning, 5MB cap, path-escape prevention. Callers: `autonomous_loop.py`, `learning_curriculum.py`. |

**Do not rebuild any of these.** If you think one is broken, run its tests first.

---

## 2. Built but not yet wired to production

- `barrot_agent/evolution/walk_forward.py` — 42KB. Public entry: `evaluate_chronological_walk_forward`. Evaluates baselines only. No candidate model.
- `barrot_agent/evolution/paired_block_bootstrap.py` — 871 lines. Statistical validation, no production caller observed.
- `barrot_agent/evolution/point_in_time_features.py` — 356 lines. Leakage-safe features. No production caller observed.
- `barrot_agent/evolution/feature_store.py` — 40KB. Feature storage. Used by `forecast_ledger`; broader wiring unknown.

---

## 3. Named in `primary_mission.json` but not yet built

Priorities 1–5 (as of the version we read):

1. `continuity_versioned_state_model` — partially covered by `AutonomousTaskStore`; the versioned-state half may still be open.
2. `continuity_cross_run_recovery` — satisfied by `AutonomousTaskStore` (crash-safe checkpoints, corruption detection). Verify before re-implementing.
3. `continuity_dependency_roadmap` — not built.
4. `continuity_balanced_mission_scheduler` — not built. Acknowledged as a real gap: nothing currently rotates mission selection across runs.
5. `continuity_recursive_learning` — not built. Do not attempt without a fixed evaluator (see §5).

There may be more priorities beyond 5 in that file. Read the full file before planning continuity work.

---

## 4. Confirmed absent (do not build until the prerequisite exists)

- **No model/task router.** Only `barrot_agent/tools/drop_router.py` exists — it routes files, not models.
- **No XRP candidate predictor.** The forecast pipeline's middle three stages are missing: candidate model, shadow window runner, dataset receipt collector. The ledger consumes `raw_source_receipts`; nobody produces them.
- **No labeled historical XRP data on disk.** `data/xrp_intelligence/` contains metadata folders only. No `.parquet`, `.sqlite3`, or `.csv` market data files.

The readiness pipeline (`readiness_evaluator` → `register_readiness_report` → `record_forecast`) is complete and tested. It is waiting for a producer, not broken.

---

## 5. Requires a decision (not a task)

- **Production evaluator keypair.** Where does it live? Options: file under `~/.barrot-secrets/` with `chmod 600`; hardware keystore via Termux:API; or defer until the evaluator is invoked in production.
- **XRP candidate model design.** Three shapes: (A) hand-coded rule combiner — buildable now; (B) small trained classifier — requires labeled historical data that does not exist; (C) LLM predictor — not recommended for a statistically-certified pipeline. The choice cannot be made honestly until data availability is settled.
- **Router scope.** Building a provider router before there are ≥2 providers worth choosing between is plumbing without purpose.

---

## 6. Explicitly deferred

- **The V3 transmutation bundle** (three missions, open intelligence ecosystem, commercialization addendum). This is the full backlog. Do not attempt any part of it until §1 is complete and §4's missing pieces are resolved or explicitly declined.
- **Merge of the `repair/dual-agent-state-invalidation` branch.** The branch is ~17 commits ahead of `origin/main`. It contains verified work. It is not urgent to merge.
- **Any live trading.** No production call to `record_forecast` should trigger real execution. The XRP pipeline records forecasts; it does not trade.

---

## 7. How to verify any claim in this file

Run these from the repo root:

    python3 -m pytest --collect-only -q tests/test_forecast_ledger.py | tail -2
    python3 -m pytest -q tests/test_readiness_evaluator.py | tail -1
    python3 -m pytest -q tests/test_dual_agent_deliberation.py tests/test_confidence_calibration.py | tail -1
    wc -l barrot_agent/evolution/forecast_ledger.py barrot_agent/evolution/readiness_evaluator.py barrot_agent/orchestration/autonomous_state.py
    grep -rn "ForecastLedger" barrot_agent/ scripts/ | grep -v test | grep -v __pycache__
    find data/xrp_intelligence -type f 2>/dev/null | head
    sed -n '200,250p' barrot_agent/data/missions/primary_mission.json

If any claim above is stale, update this file. Do not update it speculatively — update it after running the verification command and seeing the current state.

---

## 8. What this file does not cover

Written after a targeted inspection of roughly 1% of the repository (1,704 files, 241 package modules, 1,605 tests). It covers the modules we probed and nothing more.

Specifically not covered:
- The other ~30 files in `barrot_agent/evolution/` — exist, not audited
- `barrot_agent/analysis/`, `agi/`, `creative/`, `rendering/`, `research/`, `refinement/`, `trading/`, `weight_space/`, `infinite_ingest/` — exist, not audited
- `barrot_agent/inbound/transmutation.py` — registers `autonomous_state` and `durable_state`; content not fully read
- The CI workflow changes on this branch — nine workflow files touched; scope not verified
- `xrp_public_ingestion.py` (339KB) — exists; unclear what it does in production

If you are about to touch any of these, probe first:

    grep -rn "from <module> import" barrot_agent/ | grep -v test | grep -v __pycache__
    python3 -m pytest --collect-only -q tests/test_<module>.py | tail -1

If nothing imports it and no test collects, the module is likely orphaned — add it to §2 instead of adding a new module alongside it.

---

## 9. The pattern this session surfaced

Five times an observer — a model, a report, or an operator — concluded "this module is broken or missing" and was about to rebuild it. In every case, probing the source showed the module already existed, worked, and was tested. The failure mode is that the repo outpaces its own documentation.

When you believe something is missing, run the grep before writing the spec.

---

## 10. Recent updates

**2026-11-28** — Session updates:

- **TASK_003 complete:** `readiness_evaluator.py` (648 lines, 13 tests). Signs walk-forward results into `register_readiness_report` input. Production keypair deferred.
- **TASK_004 complete:** `tests/test_autonomous_state.py` (6 tests). Proves `AutonomousTaskStore` survives a fresh process. Priority 2 of `primary_mission.json` (`continuity_cross_run_recovery`) is now **demonstrated**, not inferred.
- **TASK_005 not built — correctly.** Precondition found `MissionRegistry` and `LearningCurriculum` already implement `durable_round_robin_v1` scheduling with blocked-mission skipping. Building a second scheduler would have duplicated working code.
- **Decision 2026-11-27:** Production Ed25519 evaluator keypair = **one key reused across all attestations**, stored at `~/.barrot-secrets/evaluator_ed25519.key` with `chmod 600`. Rotate only on compromise. Not yet created — key generation is deferred until something calls `produce_signed_readiness_report` in production.
- **Jev / System One research note** added at `docs/research/jev-system-one.md`.

**Open gaps proven this session:**
- No test file exists for `MissionRegistry` or `LearningCurriculum`. The round-robin fairness claim ("never starve") is unproven.
- Two MMILedger paths disagree (`.barrot/mmi/execution_ledger.jsonl` vs `.barrot/mmi_execution_ledger.jsonl`). Not urgent.

**Correction 2026-11-28:**

- §10's "Open gaps" line about fairness being unproven was wrong. Five tests already cover it:
  - `test_mission_portfolio_cross_process.py`: `test_mission_round_robin_cursor_recovers_across_fresh_processes`, `test_mission_cursor_accepts_valid_compacted_history_and_continues_round_robin`, `test_mission_cursor_rejects_inconsistent_persisted_history`, `test_mission_cursor_rejects_malformed_archive_digest`
  - `test_xrp_mission_priority.py`: `test_portfolio_round_robin_cursor_persists_across_curriculum_instances`, `test_structurally_verified_xrp_lesson_advances_without_starving_other_missions`
  - Priority 4 of `primary_mission.json` is satisfied by existing tests. No work needed.

**Update 2026-11-28 (post-audio-probe):**

Audio mission verified. Modules: `barrot_agent/creative/audio_adapter.py` (95),
`audio_bundle.py` (319), `audio_render.py` (314). Tests: 46 defined across
`test_audio_production_quality_gates.py` (12), `test_audio_render_integration.py`
(3), `test_musical_adapters.py` (20), `test_musical_dna.py` (11). All collect
cleanly on Termux with librosa/mido/scipy/numpy installed. Priority "professional
audio production" in primary_mission.json is satisfied by existing implementation.

**Correction 2026-11-28 (XRP pipeline — fifth revision):**

The XRP pipeline is not blocked. `xrp_public_ingestion.py` (339KB) is a
full orchestrator: it collects market data, populates
`feature_store.sqlite3` (12.6MB in a 7-day backfill run), runs
`walk_forward`, produces `walk_forward.json`, generates receipt chains
(`receipt_manifest.json`, `receipt_chain_manifest.json`,
`cross_run_receipt_chain.json`), writes a drift report, and emits a
snapshot. A single invocation with `--coinbase-backfill-days 7
--receipt-chain-continuity-status BOOTSTRAP` completed in 28.8 seconds
and produced ~20MB of output.

The three "missing middle stages" from §4 (candidate model, shadow
window runner, receipt collector) do not exist as *separate named
modules*. They exist inside xrp_public_ingestion.py's call graph.
The correct next step is to read walk_forward.json to see what was
evaluated, not to build new stages.
