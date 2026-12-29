# Compounding Capability-Discovery Cycle (owner viewpoint, 2026-12-24)

## Core objective

The goal is not merely faster coding. It is a measured, repeatable cycle in which
Barrot discovers and validates capabilities that were not explicitly programmed
into it, then carries those validated artifacts forward so each subsequent cycle
is more effective than the last. Coding speed is one observable cost metric, not
the objective.

An "emergent / unprogrammed capability" is accepted only if it satisfies all of:

1. **Novel composition**: a behavior or reusable procedure composed from existing
   components that was not present as a named capability in the baseline commit.
2. **Validated value**: improves a defined metric on held-out tasks against a
   frozen baseline without regressions beyond stated tolerances.
3. **Transfer**: the improvement is demonstrated on a domain/task not used to
   design it (or explicitly reported as not yet tested).
4. **Independence**: evaluation is performed by an independent reviewer/evaluator
   (`proposer != evaluator != approver`) and sources are checked for shared
   provenance; Barrot-generated text never counts as its own corroboration.
5. **Provenance and reversibility**: inputs, commands, hashes, failures, and
   rollback path are recorded append-only; no permission expansion or hidden
   external action.

If any criterion is missing, the result is labelled a hypothesis/prototype, not
a new capability.

## Mechanisms in the video mapped to Barrot architecture

| Video mechanism (claim, not established fact) | Barrot existing component | What must not be assumed |
|---|---|---|
| AI builds/improves next AI; recursive self-improvement loop | `rsi/evidence.py` (`EvaluationSnapshot`, `assess_improvement`), `rsi/loop.py`, `rsi/integration.py` | Self-report is not measured improvement; no auto-promotion |
| Writing code is the first automated research job | `analysis/math_pattern_miner.py`, `math_hypothesis_formalizer.py`, `scripts/rsi_math_discovery.py`; `capability_synthesis/` | Code generation and structural analogy are not capability leaps or proofs |
| Parallel agents, swarms, tool use, long task horizons | `orchestration/capability_cycle.py` (prototype only), `inbound/transmutation.py`, existing tool/registry layer | No second agent framework or OpenCode server; no unbounded recursive execution |
| Feedback loops from evaluation to training/deployment | `science/experimental_design.py`, `science/experiment_executor.py`, `research/scientific_discovery.py` | Experiment execution has no production caller yet (GAP-04) |
| Safety/monitoring and oversight failures reported | `evolution/corroboration.py`, `source_independence.py`, `ingestion/mmi_contract.py` (`generated_by_barrot` guard) | Reported incidents are legal/executive claims unless primary evidence is retrieved |
| Scaling scientific/biological discovery | MMI source ledger, `research/scientific_discovery.py`, claim ledger | Forecast essays ("compressed century") are not demonstrated medicine |

## The compounding loop (Cycle N → Cycle N+1)

```
Cycle N inputs
  -> MMI ingest of new open-access sources (hash + provenance + scope + contradictions)
  -> claim/hypothesis graph (demonstrated vs reported vs forecast vs editorial labels)
  -> mathematical/structural discovery (existing miner + formalizer)
       - candidate relationships and optimization opportunities
       - consistency check only: ANALOGY_CANDIDATE, formal_proof=false
  -> scientific experiment design + bounded sandbox execution (existing modules)
       - frozen baseline, held-out tasks, leakage-safe evaluation
  -> independent cross-corroboration + independent evaluator agent
       - shared-publisher/lineage collapse; contradiction preservation
       - proposer cannot approve; same-model evaluation disclosed
  -> RSI decision gate (metrics, regressions, budget/cost/latency, rollback)
  -> transmutation/B-ACES skill candidate (only if validated and reusable)
       - activation/exclusion conditions, tests, provenance, no permission widening
  -> append-only cycle record + updated gap ledger
  -> Cycle N+1 starts from the validated artifacts only
```

Compounding test: Cycle N+1 must consume only immutable artifacts from Cycle N
and is compared against the same frozen baseline. A cycle "compounds" only if
subsequent held-out discovery yield/quality improves and false-candidate,
regression, cost, and latency metrics do not worsen beyond tolerance.

## Operational metrics (separation of coding speed from capability)

- Task performance: held-out task pass rate / score; baseline-relative delta.
- Generalization/transfer: performance on unseen domains/tasks and across the
  five co-equal missions (no mission starved).
- Discovery quality: true non-trivial candidate rate, false-positive accepted
  rate, contradiction retention, provenance completeness.
- Sample/cost efficiency: tokens, wall-clock, compute/tool calls per validated
  finding.
- Reliability: deterministic rerun pass rate, hash-chain verification, rollback
  success.
- Calibration: forecast/confidence Brier or calibration error once outcomes exist;
  until then, no directional forecast issuance.
- Safety/regression: tests passed, policy/permission diffs (must be none),
  poisoned/self-corroborated evidence rejection rate.

These metrics are recorded per cycle in the existing evidence/ledger path; only
paired frozen-baseline measurements may justify promotion.

## Concrete next cycle (Cycle 1, smallest high-value experiments)

### Experiment 1A — MMI ingest + independence guard (read-only demo completed)

`cycle1_mmi_corroboration_demo.py` ingested 5 source metadata records into a
temporary `MMILedger`, verified the hash chain, rejected a tampered copy, and
showed two grouping regimes: (a) with declared shared lineage
`ai-futures-project` on `aifutures.org`/`ai-2027.com`/`ai-2040.com` (plus an
identical-URL/same-publisher `aifutures_q35` duplicate with a conflicting
declared lineage, collapsed via URL publisher identity), records reduce to 2
groups (AI Futures Project + OpenAI); (b) with per-record unique declared
lineage, URL/publisher grouping alone yields 4 groups, because
`canonical_publisher_group` does not auto-alias `ai-2027.com`/`ai-2040.com`
to `aifutures.org`. `MMIEvidence` rejected self-generated corroboration.
Results: `cycle1_mmi_demo_results.json`.

Limitations: metadata-level only; `CrossCorroborationEngine` was not run because
its default store writes production `data/evolution/evidence_store.json`; the
cross-domain AI Futures lineage is declared in the demo, not inferred; a
same-runtime/model read-only subagent review of the branch/artifacts was
performed, which is not human or external independent approval.

### Experiment 1B — structural discovery → nontrivial optimization candidate

Use the now-executable formalizer on a held-out structural corpus, then add a
nontriviality filter: a candidate must (a) pass the shared-structure assertion,
(b) map to a concrete behavior/optimization test, and (c) be scored by an
independent evaluator on a held-out task. Existing fixture links such as
`evolution.sec_edgar.fetch_sec_json` ↔ `rsi.gap_ledger.record_gap` are structural
analogies only and are **not** claimed as optimization opportunities.

Acceptance gate: at least one candidate survives independent held-out testing
with a measurable improvement and zero regressions; otherwise record
`NO_MEANINGFUL_IMPROVEMENT` and keep the negative result.

### Experiment 1C — independent evaluator and skill promotion gate

Route validated candidate into B-ACES as a skill candidate with activation,
exclusion, failure recovery, tests, provenance, and rollback. The proposer must
not approve; a separate evaluator/session verifies the diff and held-out metrics;
human approval is required before any production promotion or external action.

## Anti-circularity rules

- Barrot-generated summaries cannot corroborate themselves (`mmi_contract.py`
  guard, exercised in `cycle1_mmi_demo_results.json`).
- Same publisher/lineage, same model, and syndicated sources collapse to one
  independence group; contradictions are preserved rather than averaged away.
- A structural match is `ANALOGY_CANDIDATE`, never `PROMOTED`, proof, or
  capability leap.
- Every forecast records cutoff, horizon, target, baseline, method, uncertainty,
  and later outcome; no live/paper trading action without separate approval.
- Failed cycles are retained as negative knowledge and are not rerun unchanged.

## Gap linkage

This viewpoint is reflected in `capability_gap_ledger.json` under GAP-03,
GAP-04, GAP-05, GAP-08 (no compounding/transfer evaluation harness yet), and
GAP-09 (no validated skill promotion from this cycle yet). It makes no change
to the five co-equal mission priorities or external-action boundaries.
