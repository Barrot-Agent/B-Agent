# BARROT — CURRENT STATE OF TRUTH
**As of:** 2026-12-03
**Authority:** Supersedes all prior mission-count claims. Reflects user directive of 2026-12-02.

## 1. THE FIVE MISSIONS (LOCKED)

Five co-equal top-level missions. None subordinate. Shared infrastructure supports all five.

**M1 — XRP Intelligence and Prediction-Engine Mastery.** Source-grounded XRPL/market intelligence, walk-forward vs baselines, immutable pre-outcome forecasts, no auto-trading without separate authorization.

**M2 — Professional Audio Production and Audio-Technology Engineering.** Arrangement, MIDI, stems, mix/master prep. User creative direction required. Distinguish previews from verified deliverables. No unverified voice likeness or commercial use without rights.

**M3 — Long-Horizon Continuity, Memory and Capability Development.** Durable state, B-ACES skill lifecycle, MMI canonical ingestion. Commercialization is a workstream under this mission.

**M4 — Recursive Self-Improvement (RSI) and AGI-Directed Capability Development.** Bounded, auditable. No self-approval loops. Baseline + bounded change + reproducible test + human approval + rollback. No AGI claim without operational definition and evidence.

**M5 — Transmutation: Skill Synthesis and Domain/Specialist Shifting.** (a) Skill synthesis in B-ACES format, tested before promotion. (b) Domain shifting across named roles with role-specific vocabulary, tools, validation, recorded transitions. Extends `barrot_agent/inbound/transmutation.py`. No parallel registry.

**Not missions:** Cross-platform orchestration = Shared Architecture Layer 2. Commercialization = workstream under M3. CAC-001 = foundational research (no consciousness claim).

## 2. VERIFIED WORKING (315+ tests passing)

- dual_agent_deliberation.py (115 tests)
- forecast_ledger.py (115 tests)
- readiness_evaluator.py (13 tests)
- autonomous_state.py (6 tests)
- Mission fairness (2 files, 23 tests)
- Audio modules (43 tests, 1 skip)

Do NOT rebuild. If believed broken, run tests first.

## 3. ALREADY EXISTS (do not rebuild)

- AutonomousTaskStore (atomic writes, fcntl locks, wired into autonomous_loop + learning_curriculum)
- MissionRegistry + LearningCurriculum (durable round-robin scheduler)
- MMILedger + BarrotPolymathIngestion
- VerifiedLearningStore
- claim_integrity / claim_lifecycle / cognitive_integrity / corroboration
- xrp_public_ingestion.py (339KB; --coinbase-backfill-days 365 works, ~3min)
- production_pipeline.py (end-to-end audio: brief → final.wav + 5 stems + 5 MIDI + QC)
- 24 WAVs in tracks/kits/pd/ + kit.json (12-role mapping)

## 4. CONFIRMED GAPS

- XRP candidate model (walk_forward evaluates baselines only)
- XRP continuous hourly capture (single backfill gives insufficient_out_of_sample_origins: 0<100)
- No model/task router (only drop_router.py = file router)
- Audio quality 3/10 (pipeline uses np.sin synthesis at production_pipeline.py:147, ignores real samples)

## 5. KEY DECISIONS (settled)

| Decision | Resolution |
|---|---|
| Mission count | Five co-equal (locked 2026-12-02) |
| OpenCode | User channel; not repo runtime dependency |
| Transmutation | Mission 5: skill synthesis + domain shifting |
| Ed25519 keypair | One key, ~/.barrot-secrets/evaluator_ed25519.key, deferred |
| Belize property | Free help for mother; not revenue |
| US co-hosting | Revenue lane; LLC + agreement + state check |
| Audio goal | Vocalist-ready (not radio-ready; unreachable at $0) |

## 6. CURRENT WORK IN PROGRESS

**TASK_009 — Load real drum samples.** Modify `production_pipeline.py` line 147: check kit.json first, fall back to synth. ~100 lines. Baseline before: peak=-1.0 dBFS, rms=-21.08, phase=0.9844, 80.84s, 0 clipping, rating 3/10. After: copy $HOME/prod_test2/final.wav to phone, listen, rate.

## 7. NEXT TASKS (audio quality path)

1. TASK_009 — real drum samples (in progress)
2. TASK_010 — QC gate: vocalist_ready_check refuses to claim ready unless peak≤-1.0, rms≥-18, phase 0.30-0.95, 0 clipping, all stems audible
3. TASK_011 — Gain staging (fix rms=-21 → -14 to -16)
4. TASK_012 — EQ + frequency carving
5. TASK_013 — Compression + glue
6. TASK_014 — Stereo width (fix phase=0.98 → 0.5-0.8)
7. TASK_015 — Reverb + delay
8. TASK_016 — Loudness + limiter (-14 LUFS, -1.0 dBTP)
9. TASK_017 — Arrangement dynamics

Honest ceiling after all nine: 5-6/10. Not radio-ready. Vocalist-ready = you sing over it without fighting.

## 8. DISCIPLINE (proven this project)

**PROBE BEFORE BUILD.** 21+ times "we need to build X" was wrong — grep proved X existed. Every probe-first task clean. Every build-without-probe wrong.

1. grep -rn "X" barrot_agent/ | grep -v test before any spec
2. Cite line numbers in every claim
3. No fabrication; no "done" without test output
4. /tmp not writable on Termux — use $HOME
5. Paste buffer truncates >1.5KB — split into chunks
6. User is not a developer — plain language
7. User is broke — free/local/phone-only by default

## 9. REPOSITORY STATE

**Local:** ~/barrot/B-Agent-repair-20261125-113820
**Local branch:** repair/cursor-store-restoration
**Remote branch:** origin/repair/dual-agent-state-invalidation-session-1130
**Latest commit:** ee4a4133a
**Remote:** https://github.com/Barrot-Agent/B-Agent.git

**Second clone exists:** ~/barrot/Barrot-Agent (branch phase1/digital-downloads-paid-issue-pr). Separate working tree. Work written there does NOT appear in repair checkout.

## 10. WHAT THE USER WANTS

Five missions operational first. Then Barrot self-implements future missions via transmutation + RSI. The five are the training ground; the pattern (probe → build → test → measure → decide) is the RSI loop.

**Do not fabricate. Do not overclaim. Probe before build.**

## 11. Update 2026-12-06 — audio pipeline complete, mix chain working

TASK_009, TASK_010, TASK_011 all landed and verified.

**Audio pipeline now:**
- Loads real WAV samples from tracks/kits/pd/kit.json (TASK_009)
- Mix chain in barrot_agent/creative/mix_master.py (TASK_011): HP filter, gain staging, pan, drum bus compression, mix bus compression, mid/side widening, LUFS normalization, tanh soft-clip limiter
- Vocalist-ready gate in production_qc.py: refuses "ready" unless peak≤-1.0, RMS≥-18, phase 0.30-0.95, 0 clipping, all stems audible (TASK_010)

**Current verified output (Darkchild Fm 95):**
- RMS: -16.497 dBFS (was -21.8)
- Peak: -1.5 dBFS
- Phase: 0.833 (was 0.974)
- LUFS: -14.19 (was -37.4)
- READY: True

**User rating after mix chain:** "genuinely happy with the flow" — improved from 3/10. Remaining weakness: "plinky, generic instruments" (sound design, deferred).

**Next mission focus:** Transmutation (M5). Specialist role registry in barrot_agent/inbound/transmutation.py. Goal: Barrot can shift into named roles (audio_producer, xrp_analyst, etc.) with domain-specific vocabulary, tools, validation criteria. That's the mechanism by which Barrot self-improves future mission work — including fixing the plinky instruments without hand-patching.

## 12. Update 2026-12-06 — Mission 5 transmutation registry live

**TASK_012 complete.** `SPECIALIST_ROLES` in `barrot_agent/inbound/transmutation.py`:
- 4 roles: audio_producer, xrp_analyst, hospitality_operator, security_auditor
- `get_specialist(key)` — lookup with TransmutationError on unknown
- `shift_specialist(from, to, evidence, reason)` — explicit, evidence-required, returns record
- 7 tests passing (`tests/test_specialist_roles.py`)

**Not yet done (TASK_013+):**
- Wire shift_specialist into autonomous_loop.py (scheduler doesn't invoke role shifts yet)
- Persist shift records to a ledger (right now returned but not stored)
- Domain.score integration (specialists reference Domain but don't auto-activate on text)

**Mission status:**
- M1 XRP: pipeline works, needs cron capture (deployment, not code)
- M2 Audio: end-to-end works, all gates pass, remaining issue = sound design (deferred)
- M3 Continuity: 6/7 priorities done
- M4 RSI/AGI: not started (needs spec before build)
- M5 Transmutation: registry live (7 tests), next is wiring to scheduler

## 13. Update 2026-12-06 — TASK_013 persistence live

TASK_013 complete. `_persist_shift()` in transmutation.py appends every role shift to the MMI ledger. 8 tests passing (`test_specialist_roles.py`). Shift records include: shift_id, from, to, reason, evidence, timestamp. Ledger entry is hash-chained.

**What works now (Mission 5):**
- SPECIALIST_ROLES registry (4 roles)
- get_specialist(key) with error on unknown
- shift_specialist(from, to, evidence, reason) — evidence-required, appends to ledger
- Full audit trail of every shift

**TASK_014 (next):** `current_role()` — read ledger, return last recorded role, or None. ~25 lines, one more test.

**TASK_015 (later):** wire shift_specialist into autonomous_loop.py — scheduler uses role to select tools/validation.

## 13. Update 2026-12-06 — TASK_013 persistence live

TASK_013 complete. `_persist_shift()` in transmutation.py appends every role shift to the MMI ledger. 8 tests passing (`test_specialist_roles.py`). Shift records include: shift_id, from, to, reason, evidence, timestamp. Ledger entry is hash-chained.

**What works now (Mission 5):**
- SPECIALIST_ROLES registry (4 roles)
- get_specialist(key) with error on unknown
- shift_specialist(from, to, evidence, reason) — evidence-required, appends to ledger
- Full audit trail of every shift

**TASK_014 (next):** `current_role()` — read ledger, return last recorded role, or None. ~25 lines, one more test.

**TASK_015 (later):** wire shift_specialist into autonomous_loop.py — scheduler uses role to select tools/validation.

## 14. Update 2026-12-07 — Mission 4 RSI PROVEN end-to-end

**APPROVAL GATE WORKS.** Full cycle verified with real pipeline execution:
- Baseline rms=-20, current rms=-20, proposed boost_3db
- Cycle 1 (approval=False): verdict=improved, outcome=needs_approval
- Cycle 2 (approval=True): verdict=improved, outcome=promoted
- production_pipeline ran both times (`mix chain applied`)

**Mission 4 components all live:**
- rsi/budget.py — resource tracker
- rsi/evaluator.py — independent scorer
- rsi/loop.py — propose/test/evaluate/promote machinery
- rsi/real_proposals.py — real callables that re-run pipeline
- rsi/integration.py — autonomous_loop hook
- scripts/rsi_cycle.py — manual full-cycle orchestrator
- Tests: 46 passed, 1 skipped (RSI suite)

**TASK_020 landed.** `produce()` gained `gain_offset_db` kwarg. `mix_master.py` accepts gain offset before LUFS normalization (verified +2.57 dB RMS delta with peak locked at -1.50 — limiter correct).

**What RSI can now do:**
- Observe task outcome, compare to baseline
- Propose one bounded parameter change
- Actually re-run the pipeline with the new parameter
- Measure the new output
- Evaluate improvement independently
- Block promotion until approval granted
- Promote with approval, record to ledger

**What RSI still cannot do:**
- Compose better music (sound design is not parameter search)
- Write new code autonomously (loop only handles numeric metrics, not code diffs)
- Run continuously without autonomous_loop invocation (integration is wired but not yet exercised in production)

**TASK_021 candidates:**
- A: Wire integration so autonomous_loop runs RSI cycles during real task execution (proves production trigger)
- B: Document RSI ceiling honestly and pivot to Mission 1 (XRP) where parameter search has real value (calibration tuning)

## 18. Update 2026-12-07 — Universal Acquirer (three tiers)

Barrot now has multi-tier capability acquisition, all proven end-to-end:

| Tier | Prefix | Command | Proof |
|---|---|---|---|
| Python | (none) | `pip install <module>` | `cowsay` -> RESOLVED |
| System | `pkg:` or `apt:` | `pkg install <name>` | `pkg:jq` -> RESOLVED |
| Git | `git:<url>` | `git clone --depth 1` into `.barrot/vendor/` | `git:github.com/psf/requests` -> RESOLVED |

- `_universal_acquirer` in `autonomous_loop.py` routes by prefix.
- Fallback: pip first, system package manager if pip fails.
- All acquisitions timeout-bounded (120s pip/git, 300s system).
- Fake packages still fail honestly (`xyzzy_nonexistent_zz` -> BLOCKED with real pip error).
- Wired into `_try_ccs_synthesis`, which the loop calls when a command fails with `ModuleNotFoundError`.

**What this unlocks:** the autonomous loop can now self-heal when any dependency tier is missing, not just pip packages. `ImportError: libsndfile` and "binary not found: ffmpeg" are both resolvable now.

**What's still missing toward "Barrot drops his own bundles":**
1. Capability gap ledger — when CCS returns BLOCKED, the gap is lost. It should queue for review/retry.
2. Self-bundling wiring — `self_bundle.py` exists (962 lines) but is unwired.
3. Task discovery — Barrot doesn't proactively scan for gaps, only reacts to runtime failures.
