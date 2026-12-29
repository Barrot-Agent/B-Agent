# Staged Execution Plan with Gates and Rollback (issue #1802)

## Stage 0 — Research, mapping, and two smallest fixes (this run)

Actions: retrieved transcript/metadata and primary sources; built 39-claim ledger, 43-entry bibliography (35 discovery records + 8 primary sources), capability map, gap ledger, controlled experiment; fixed main CI contradiction in `production_brief.py` and vacuous/non-executable verification in math formalizer and discovery outcome.

Measurable gates:
- Source URLs and local artifact SHA-256 recorded; blocked retrieval explicitly marked (Piers interview HTTP 429). **Met.**
- Focused tests pass on exact working tree: 35 focused tests + 249 relevant suite tests. **Met.**
- Experiment: baseline executable links 1/6, qualified-id NameError 5, corrupted-evidence accepts 1; candidate executable 6/6, NameError 0, corrupted-evidence accepts 0; `assess_improvement` eligible/improved with zero regressions. **Met**, with fixture/self-run limitations noted.
- No production data mutation remains in diff (`data/evolution/confidence_calibration.json` test side-effect reverted; logged as GAP-07). **Met.**

Stop conditions: fabricated source/claim, failed experiment reproduction, regression in tests, or unapproved external action.

## Stage 1 — Exact-head verification and integration review

Actions: commit only intended files on a branch; push; open/update PR; wait for exact-head CI (full suite, audits, dependency/security, merge-tree check); independent review.

Gates:
- Exact-head full suite and required protection checks pass; no hidden deployment/secret/data-write changes.
- Branch protection requirements and independent approval satisfied before any merge.
- Rollback: close PR or revert commit; no history rewrite, no force push.

## Stage 2 — Wire one bounded read-only capability-cycle adapter

Actions: implement the smallest adapter connecting existing `mine_patterns`/formalizer/MMI ledger into `CapabilityCycleController` (or documented existing route) without creating a second subsystem.

Gates:
- One bounded run on a repository fixture records an append-only hash-linked record.
- Proposer/evaluator/approver remain distinct; no auto-promotion; budget/time clamps recorded.
- Regression tests cover budget exhaustion, corpus error, and failed assertion.

Rollback: disable adapter flag/path; retain ledger record and failed artifacts; no deletion.

## Stage 3 — Connect `ExperimentExecutor` under sandbox/budget

Actions: add a bounded call path from an approved experimental design; record results and failure classes through MMI/evidence ledger.

Gates:
- Temp-workspace execution only; no network/external side effects by default.
- Budget exhaustion and execution failure tested; result hash recorded; no self-approval.
- Stop if execution escapes sandbox or writes production data.

## Stage 4 — Wire cross-corroboration into ingestion/discovery path

Actions: invoke existing `CrossCorroborationEngine` / `IndependenceEvaluator` on multi-source claims; preserve contradictions.

Gates:
- Tests show same-source/same-model/team relationships are not independent.
- `generated_by_barrot` evidence cannot corroborate itself end-to-end.
- Contradiction/minority entries retained in ledger.
- Rollback: disable wiring; keep existing records; never delete contradictory evidence.

## Stage 5 — Transmutation and skill promotion gate

Actions: only after Stages 2–4 produce validated, reusable results, propose a B-ACES skill version with overlap check, exclusive activation conditions, tests, provenance, and rollback.

Gates:
- Skill tests pass; false-activation/missed-activation checked; no permission widening; independent approval recorded.
- Stop if skill duplicates existing component without documented reason or if evidence chain is self-referential.

## Stage 6 — Compounding capability-discovery and transfer gate

Actions: once Stages 2–5 exist, run Cycle N and Cycle N+1 with only validated
artifacts carried forward; evaluate on frozen baselines and held-out tasks with
an independent evaluator/session.

Gates (from `compound_capability_cycle.md`):
- Cycle N+1 held-out performance/quality improves over Cycle N without
  regression beyond tolerance; false-candidate, cost, latency, and safety
  metrics do not worsen beyond tolerance.
- Novel composition is documented as not present in baseline; transfer is
  tested or explicitly reported as not tested.
- All five co-equal missions receive fair evaluation; no mission starved.
- Any self-generated corroboration is rejected; contradictions preserved.
- Stop/rollback if improvements vanish under independent evaluation, if
  provenance is incomplete, or if permissions/external actions expand.

## Governance invariants across all stages

- No merge, deployment, secret rotation, publication, Kaggle/Databricks write, paper trade, or real-money action without explicit required approval.
- Preserve contradicting sources and failed attempts; never rewrite history or discard user work.
- Reports must distinguish DESIGNED, DISPATCHED, EXECUTING, RESEARCHED, IMPLEMENTED, TESTED, VERIFIED, COMMITTED, PUSHED, MERGED with evidence.
