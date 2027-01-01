# SKILL: video-evidence-intake

**Name:** video-evidence-intake
**Version:** 1.0.0
**Status:** verified

## Description

Idempotently ingest a timestamped video/research claim register into Barrot's v4.1 authenticated `MMILedger`, Clay `ClaimLedger`, and `ResearchClaimLedger` with non-linear evidence-grade guards and 3D/4D Poincaré separation.

## Activation

- When ingesting a structured discovery register (`barrot.video-source-register.v2.1`) from a video or secondary research source.
- When verifying whether repeated ingestion avoids duplicate authoritative records or blocks weaker evidence from overwriting stronger evidence.

## Exclusion

- Do not use this skill to claim a mathematical proof is verified — use `DualTrajectoryVerifier` (or an installed formal prover such as Lean/SymPy).
- Do not use this skill to promote speculative claims directly into `ACCEPTED_RECOGNIZED` memory.
- Do not force non-Millennium claims (biology, astronomy, materials, Langlands) into the seven Clay `problem_id` entries.

## Required inputs

- `register_path` — path to a JSON register matching `barrot.video-source-register.v2.1` (e.g., `brain_corpus/video_singularity_D8x9Fp0j_3g_register.json`).
- `mmi_ledger` — initialized `barrot_agent.ingestion.mmi_ledger.MMILedger` instance (optional env `BARROT_LEDGER_CHECKPOINT_SECRET` enables HMAC-SHA256 checkpoints).
- `millennium_ledger` — `barrot_agent.research.millennium_claim_registry.ClaimLedger`.
- `research_ledger` — `barrot_agent.research.video_claim_intake.ResearchClaimLedger`.

## Execution procedure

1. Verify `MMILedger.verify_detailed(full=False)["ok"]` before ingestion.
2. Call `barrot_agent.research.video_claim_intake.ingest_video_register(register_path, mmi_ledger=..., millennium_ledger=..., research_ledger=...)`.
3. Inspect the returned summary: `millennium_written`, `millennium_skipped`, `research_written`, `research_skipped`, `quarantined_claims`, and `rejected`.
4. Confirm repeated invocation yields `mmi_event_recorded is False` and zero new writes.

## Decision rules

- `rejected` contains a 4D Poincaré entry targeting `poincare_conjecture` -> quarantine and keep separate from Clay 3D baseline.
- `ClaimIntakeError` on weaker overwrite (`CLAIMED` over `FORMALIZED`) -> reject write and preserve stronger record.
- `CHALLENGED` / `REFUTED` transition without `counterevidence` or `reason` -> reject write.
- `ACCEPTED_RECOGNIZED` without `independent_review` -> reject write.
- `SPECULATION` / `CLAIMED` / `UNRESOLVED` -> include in `quarantined_claims`.

## Expected outputs

```
source_id: video:<video_id>:<sha12>
mmi_event_recorded: true | false
millennium_written: <int>
research_written: <int>
quarantined_claims: [<claim_id>, ...]
rejected: []
```

## Failure/recovery

- `MMILedger` chain verification failure -> abort immediately (`append denied`). Do not silently repair ledger.
- Missing verbatim transcript -> preserve `transcript_status: "UNAVAILABLE_METADATA_AND_CHAPTERS_ONLY"` without inventing quotes.

## Tool dependencies

- Python 3.10+ standard library only (plus `MMILedger`, `ClaimLedger`, and `video_claim_intake` inside `barrot_agent/`).

## Security

No arbitrary code execution, no network calls during intake, no credential storage, no writes outside caller-supplied ledger paths.

## Test references

- `tests/test_01.md` — real execution against `brain_corpus/video_singularity_D8x9Fp0j_3g_register.json`
- `tests/test_video_singularity_milestone_a.py` — 6 automated Gate A & Experiment 4 tests
