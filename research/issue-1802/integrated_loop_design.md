# Integrated Research-to-Capability Loop (issue #1802)

This design reuses existing modules; it does not introduce a parallel ingestion or agent framework.

```
User/OpenCode request
  -> query transmutation (barrot_agent/inbound/transmutation.py; plan only, append-only record)
  -> MMI ingest (ingestion/mmi_contract.py, mmi_execution.py, mmi_ledger.py)
       - canonical source URI, publisher, version/date, retrieval time, artifact hash, parser/version, scope
       - generated_by_barrot content excluded from independent corroboration
       - contradictions and gaps preserved
  -> claim decomposition & hypothesis generation
       - timestamped claim ledger; distinguish demonstrated / reported / forecast / editorial
  -> mathematical discovery (analysis/math_pattern_miner.py + math_hypothesis_formalizer.py)
       - candidate structural analogies; shared_structure consistency check only (ANALOGY_CANDIDATE)
       - NEVER labelled proof or PROMOTED from a structural match
  -> scientific discovery + bounded experiment
       - research/scientific_discovery.py, science/experimental_design.py, science/experiment_executor.py
       - immutable baselines, budgets, sandboxed execution, leak-safe walk-forward where applicable
  -> cross-corroboration & source independence
       - evolution/corroboration.py, evolution/source_independence.py
       - group genuinely independent sources; detect shared provenance/aliases; preserve contradictions
  -> RSI evaluation
       - rsi/evidence.py EvaluationSnapshot + assess_improvement
       - regression/tolerance checks; candidate never auto-promoted; proposer/evaluator/approver distinct
  -> transmutation / skill synthesis gates
       - B-ACES capability_synthesis + capability library tests
       - only validated, reusable findings may be proposed as versioned skills with rollback
  -> measured outcome + gaps -> next research cycle
       - append-only execution record; update gap ledger; no circular self-confirmation
```

## Authority separation

- **Proposer**: generates claims, hypotheses, candidate links, or proposed diffs; cannot approve.
- **Evaluator**: runs tests/experiments on frozen baseline vs candidate, checks regressions and budgets; cannot self-approve production changes.
- **Approver / human owner**: required for merge, deployment, secret change, external communication, publication, financial action, or schema/production migration.
- **Evidence ledger**: append-only hash-linked record (`ingestion/mmi_ledger.py`, `results/transmutation/`); Barrot-generated text is not independent corroboration.

## Stage contracts and gates

| Stage | Input | Output | Hard gate |
|---|---|---|---|
| MMI ingest | URL + raw artifact | hash-linked evidence record with provenance and scope | Missing provenance or partial parse cannot be labelled complete; `generated_by_barrot` cannot corroborate itself |
| Claim ledger | transcript + sources | timestamped claim entries with status/confidence | No claim inferred from title/thumbnail; cited source either fetched/hashed or explicitly UNVERIFIED |
| Math discovery | math corpus | candidate links + executable assertion | Excluded unless assertion checks shared structure; pass = `ANALOGY_CANDIDATE`, `formal_proof=false`, `independent_verification=false` |
| Experiment | falsifiable hypothesis + design | bounded result and error attribution | Budget/time caps; no external side effects; failures preserved |
| Corroboration | multi-source claims | independence groups, contradictions | Same publisher/model/team is not independent; contradictions retained |
| RSI decision | baseline + candidate snapshots | `ImprovementAssessment` | No regression beyond tolerance; improvement must be measured on exact tested revision; approval still separate |
| Transmutation | validated findings | skill candidate + tests + rollback | No permission widening; library overlap check; approval before production |

## Compounding capability-improvement viewpoint (owner direction, 2026-12-24)

The loop's objective is a compounding capability-discovery cycle, not merely
faster coding: validated findings are carried forward into the next cycle so
subsequent discovery, verification, and experimentation become more effective.
Capabilities that were not explicitly programmed must be demonstrated as novel
compositions, validated on held-out tasks against a frozen baseline, shown to
transfer, independently evaluated/corroborated, and reversible with provenance.
See `compound_capability_cycle.md` for the video-mechanism-to-repository mapping,
operational metrics, Cycle 1 experiments, and anti-circularity rules.

The video's mechanisms (AI improving AI, automated research, parallel agents,
feedback and oversight) map to existing `rsi`, `analysis`, `science`,
`evolution`, `ingestion`, `capability_synthesis`, and `orchestration` modules;
none is treated as a proven capability or permission to auto-promote.

## Feedback rule

A stage may request another MMI cycle only when a new discriminating source, hypothesis, or measurement is identified. Failed work is recorded, not repeated unchanged. Forecast issuance remains blocked until the existing forecast gate criteria (point-in-time raw receipts, leakage-safe walk-forward, baselines, calibration, drift, shadow outcomes) are met.
