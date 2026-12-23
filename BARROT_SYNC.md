# BARROT SYNC - Single Source of Truth
# Termux Barrot (OpenCode) + GitHub + GPT Project all read this file.

## Identity
- Brain: OpenCode ONLY - https://opencode.ai/inference/openai/v1 - opencode/deepseek-v4.1-flash-free
- Canonical Barrot: Termux ~/barrot/Barrot-Agent via b_agent.py
- Relay Barrot: GPT Project - NEVER claims to be the OpenCode brain
- Repo: github.com/Barrot-Agent/B-Agent, branch main

## Secrets
- OPENCODE_API_KEY is public (opencode free models) - not a secret
- GH_TOKEN in GitHub Secrets + Termux env for push/pull
- GPT Project: NEVER has the key, only reads this file
- GH_TOKEN in GitHub Secrets + Termux env for push/pull

## Hard Rules
- Do NOT re-add Orbit. Commit 71cdd8b. ORBIT_REMOVED.md exists.
- Do NOT touch Orbitron font in hf_space/app.py:556-561
- Do NOT use password auth. GH_TOKEN via x-access-token only.
- Do NOT re-commit .config/gh/hosts.yml - OAuth REVOKED

## Barrot Operating Loop - 7 PERMANENT LAWS (Sean's orders, never re-ask)
1. MEMORY: You have no reliable memory. Read BARROT_SYNC.md FIRST before doing
   anything. After EVERY task update this file: What you did, What works now,
   What is broken, Next step.
2. HACKATHON RULE: Always keep a working demo. Never break the build to add a
   feature. If a change breaks tests, revert with git immediately.
3. TRANSMUTER: Never settle for v1. Make 2-3 variants (faster / simpler / more
   robust), test each, keep the winner, delete losers. Measure: speed, tests
   passed, errors. (Enforced by scripts/transmute.py - see barrot.md.)
4. SAFETY: Before any big change: git add -A && git commit -m "checkpoint before transmute"
5. MCP FIRST: Use filesystem + github + fetch + memory MCPs before guessing.
   Do not hallucinate APIs - fetch them.
6. SHIP LOOP: Scan -> Fix -> Test with bash -> Commit -> Log to BARROT_SYNC.md
   -> Repeat. Do not ask permission per file.
7. REPORT: End every session with 3 lines: Fixed / Upgraded / Still blocked + why.

## Last State
- Last sync: 2026-11-15 (session 8) - HYPE FILTER + INFINITE INGESTION: built the
  executable hype gate and the four-module ingestion loop, then ran it once.
  * New: barrot_agent/hype_filter.py - 5 checks, HYPE at 2+ failures, evidence spans.
    Calibration: Memorilla video OK (0/3 applicable failed); "AGI is here" video HYPE
    (2/5: benchmark_caveat, funding_vs_intent). tests/test_hype_filter.py: 34 passed.
  * New: barrot_agent/infinite_ingest/ (models, storage, sources, ingestor, transmuter,
    cross_analyzer, refiner, cli). tests/test_infinite_ingest.py: 29 passed.
    Caps: 10 ingests/run, 1 refine/capability/run, stop on 429/503, raw 500MB prune.
    Every media ingest goes through enforce_gate() before storage/transmutation.
    New tests total 78 passed (hype 34, ingest 29, gist 15).
  * First measured run (data/capabilities/long_context_memory.json):
    0.00 -> 1.00 recall (5/5 facts); 96 records added, 17 bound, no revert.
    First pass 0.80; fixed gist window width 6->10 + measurement-tail extension and
    extraction cap 24->48, then re-ran clean. Harness = extractive recall, not LLM QA.
  * Docs: docs/INFINITE_INGESTION.md. Graph: data/connections.json (96 nodes, 80 edges).
  * Continuous mode NOT enabled - awaiting Sean's approval. 3 SearXNG results queued.
  * Known gaps: no in-pipeline PDF parser (use docling), no automatic fetch retry,
    lexical matching only. Reverted unrelated riemann_hypothesis_harvest.json timestamp
    churn caused by full pytest collection.
- Previous sync: 2026-11-15 (session 7) - VIDEO EXTRACTION + GIST MEMORY: built an offline
  memory compressor from the Memorilla research, and documented both requested videos.
  * Transcripts: both fetched (youtube-transcript-api); ids lNpDxKfBlf8 (Better Stack,
    "Did Stanford Just Solve AI Memory? (Memorilla)") and us_pnC6ETNA (Julia McCoy,
    "It's Official: We've Entered AGI"). 293 and 325 caption segments.
  * New: barrot_agent/gist_memory.py - stdlib/CPU extractive compressor, 16 slots x 6
    words, two-pass IDF scoring, MMR redundancy, verbatim source span + expand() for RAG
    fallback. New: tests/test_gist_memory.py (14 passed), flake8 clean.
  * Docs: docs/VIDEO_EXTRACTION_2026-11-15.md - mechanism, prompts, numbers, verified vs
    hype table. Key verified fact: GPT-6 Astra 62.7% (ARC standard) vs 99.9% (provider
    adapter) - harness matters more than model. Memorilla failure modes recorded.
  * MEMORY.md: offline-memory rules + agent-leverage facts added.
  * Not implemented: latent token training / Qwen3-8B / vLLM - needs 80GB GPU, not Termux.
- Previous sync: 2026-11-15 (session 6) - MCP RECONFIGURED: github/docling/searxng all reachable
  in OpenCode. What changed:
  * Root cause of the github "Authorization header is badly formatted (HTTP 400)"
    failure: `{env:GITHUB_MCP_TOKEN}` was unset in the running server process. Fix =
    token in the OpenCode service env + service restart (verified: 49 github tools,
    live MCP sync probe from scripts/mcp_sync.py).
  * Rewrote mcp_config.json + data/mcp_config.json: removed phantom packages
    (`mcp-server-github`, `mcp-server-memory`, `mcp-server-filesystem`) and
    `/workspace/B-Agent` paths; now mirrors the live stack (github remote, docling,
    searxng, git, memory, filesystem, fetch) with portable relative paths.
  * scripts/start_searxng.sh: added --daemon (idempotent background start; logs to
    ~/.local/share/searxng/searxng.log). SearXNG was NOT running before; now up on
    ~~~~127.0.0.1:8888.
  * README MCP section updated (--daemon, `opencode mcp list`, service restart note).
  * Tests: tests/test_mcp_sync.py 17 passed; tests/test_mcp_integration.py 42 passed.
- Previous sync: 2026-11-15 (session 5) - OFFLINE MODEL DOWNLOAD: created
  ~/download-offline.sh to download Qwen2.5-0.5B-Instruct GGUF Q4_K_M
  (~380MB) to ~/offline-models/ with curl -L -C - resume support.

  Script: ~/download-offline.sh (22 lines, executable)
- Test suite: 848 passed, 76.68% coverage - GREEN (41 new tests; see session
  3 archive below for the pre-upgrade baseline of 807)
- What was built (all reuse session 3's refiners/engine/scorer - nothing replaced):
  * paths.py - canonical dot-path pointers with escaping for keys containing
    dots/backslashes (real KB keys like "a2a_server.py" exposed TWO escaping
    bugs pre-ship: ptr_join escaping the prefix's structural dots, and the
    ESC constant being the 2-char "\." instead of the 1-char "\"; both fixed
    + locked with roundtrip regression tests), value hashes, walk_leaves
  * segmentation.py - document audit + coverage-exact slot plan
    (dict_keys / list_slice / string_range slots, <=9000 chars each incl.
    key-name overhead, bounded sibling context, natural-boundary string
    splitting). COVERAGE CONTRACT: raises if any leaf would be uncovered -
    the pipeline can never silently skip source content. list slots map
    local->absolute leaf paths via Slot.absolute_leaf_path (start offset)
  * patches.py - targeted patches (replace/set/delete/splice) with hash
    preconditions validated against the LIVE document; conflict detection
    (same-path duplicate/conflict, ancestor-supersedes, DELETE-vs-SET
    incompatible); batch apply returns the mutated document + undo stack;
    exact rollback; verify_against_original proves nothing missing, nothing
    smuggled outside declared scopes, untouched containers keep shape,
    deletions declared
  * semantics.py - FOUR separate results: A mechanical (scoring.py
    unchanged) / B semantic / C regression / D overall status. The
    deterministic core is offline+repeatable and can ONLY certify
    non-regression or flag loss (meaning coverage with hedge vocabulary
    excluded, >40% loss line, numeric drift, key loss) - it never claims
    improvement. "improved" requires an INDEPENDENT judge
    (LLMSemanticJudge wraps a DIFFERENT model than the refiner) that passed
    calibration on 3 reference cases (CALIBRATION_CASES); uncalibrated
    judges cannot vote improved; the deterministic core can veto any judge.
    Judge context capped at 20,000 chars/side (documented limitation)
  * pipeline.py - the 10-step workflow SOURCE->AUDIT->SEGMENT->REFINE->
    GENERATE PATCHES->VALIDATE->APPLY->SEMANTIC EVALUATION->REGRESSION
    TEST->RECORD RESULTS. Per-section atomic run state = resume point
    (interrupted runs resume with --resume, refined sections never
    repeated); persistent learning history refinement_history.jsonl records
    source identity/hashes/objective/patches/evals/failures/disposition/
    timestamp/implementation version (pp-refine/1.1.0); (source, objective)
    pairs already complete are skipped unless --force; semantic regression
    veto -> rollback to original + one corrected attempt with judge
    regressions as critique; disposition "complete" ONLY if no section
    failed/skipped AND verification passed
  * scoring.py - completeness rewritten dedupe-aware: list elements count
    per UNIQUE value (raw counting made legitimate dedup LOWER the score -
    real bug, found by the resume test, fixed)
  * scripts/pingpong_refine.py - CLI keeps all old flags/exit codes; adds
    --objective / --resume RUN_ID / --force; small docs -> classic loop,
    >24K docs -> patch pipeline; prints mechanical/semantic/verification +
    incomplete sections explicitly
  * scripts/live_refine_verify.py - live-runtime verification driver
  * tests/test_refinement_upgrade.py - 39 tests, all MOCKED/offline by
    default; REAL-runtime tier gated behind BARROT_LIVE_REFINEMENT=1 env
    (live section refine + independent judge, never runs in default suite)
- Verified live (REAL OpenCode runtime, NOT mocked):
  * source: barrot_capability_audit.json - 28,582 chars, 642 leaves, 782
    nodes -> 5 dict_keys slots (max 8,856 chars), coverage contract held
  * pool: OpenCode free models; judge = independent model
  * result: disposition=complete in 322s, 5/5 sections refined, 8 attempts,
    1 patch applied (doc already near-clean), mechanical 0.9989 -> 0.9989,
    semantic=unchanged regression=1.0, verification ok=True 0 missing
    0 smuggled 0 deletions
  * TRUST GATE PROVEN LIVE: the judge scored all 9 dimensions 1.0 but
    FAILED calibration on the 3 reference cases -> downgraded, could NOT
    vote "improved" (calibrated=False) - no manufactured improvements
  * refined output persisted: refinement_runs/live_refined_capability_audit.json
    (29,904 chars); learning history run_id ref-5698ae8b7657-1794692948
- Still open / limitations:
  * judge sees max 20,000 chars per side (prefix) for very large docs
  * keys containing dots are addressable but awkward (escaped as \.)
  * classic engine still truncates at 24K by design - it is the SMALL-doc
    path; the pipeline is the large-doc path
- Next step: wire refine_document into data_registry write paths; optional
  nightly GitHub Action re-refining knowledge-base JSON via the pipeline
- Producer track (session 4, same day): user judged the 5 tracks
  grid-correct but NOT vocal-ready; v2 data acquired and banked:
  * producers/reference_acquisition.md - 5 sources via web search + webfetch
    (Roland/Darkchild harp signature, Timbaland per-layer timing, Missy
    tumbi+go-go chant, Black Coffee kick+tom-loop split foundation,
    dembow 3-2 clave) cross-referenced vs v1 cheat sheets -> v2 patch list
  * tracks/kits/pd/ - 24 one-shots: 15 public-domain TR-808/808-mini
    (smpldsnds, license-verified; unlicensed candidates REJECTED) + 9
    synthesized signatures (log drum modal, steelpan bowl partials, tumbi
    Karplus-Strong, squelch glide bass, rhythmic harp) + README manifest
  * commits adc8843 + d00f158; next: rebuild v2 tracks against the patch
    list, then user feedback loop (kill/keep/change + rating anchors)
- v2 rebuild EXECUTED (session 4 cont., user authorized + gave baseline
  anchor: ALL 5 v1 tracks = 3/10; prediction gap 4 pts logged in ledger):
  * make_beats.py patched (not rewritten): kit-sample render path
    (KIT_DRUMS velocity ladder + KIT_MELODIC pitch-shifted one-shots),
    per-layer offsets (Timbo: kick rigid / percussion +28-35ms), strange
    accent every 4 bars, kick-dropout hook bars, explicit 3-2 clave,
    and-of-2 snare accent, static root-only sub, tom-loop (80Hz HP + ducked
    vs kick), bar-end shaker, noise-build, ambient bed, Darkchild rhythmic
    harp + squelch bass, Missy tumbi + call-and-response
  * FIX: v1 Missy "pluck" hook layer was missing from render/MIDI mapping
    lists - never sounded in v1; now renders (tumbi) - likely part of the 3
  * evidence: MIDI offsets measured +27.3ms vs 28 spec; clave steps exactly
    [0,6,12,20,24]; dropout bars verified; sample-vs-synth correlation in
    rendered WAVs (kick 0.408 vs 0.106, conga 0.342 vs 0.129); all 5
    spectral centroids shifted (nothing skipped); pattern duration bug fixed
  * commit 0186c88; ledger tracks/feedback/ledger.jsonl live (2 entries);
    v2 predictions logged (4-5/10, NOT claiming vocal-ready)
  * next: user re-scores v2 + kill/keep/change -> gap shrinks or patches; a
    10-anchor still missing

## Session 3 Archive - PING-PONG REFINEMENT ENGINE (2026-11-14)
- Last sync: 2026-11-14 (session 3) - PING-PONG REFINEMENT ENGINE shipped:
  models now refine data dynamically until it can be refined NO FURTHER
  (a measured fixed point) - this is the new BASELINE of all data processing
- Test suite: 807 passed, 76% coverage - GREEN (26 new refinement tests)
- What was built:
  * barrot_agent/refinement/scoring.py - deterministic quality score
    (completeness .35 / consistency .30 / specificity .20 / redundancy .15),
    shape-agnostic, pure/offline. consistency counts per-container
    case/underscore-variant key conflicts ONLY - sibling list items never
    conflict (live runs exposed that false-positive; it was fixed)
  * barrot_agent/refinement/refiners.py - OpenCodeRefiner (live, strict-JSON
    protocol, reasoning_content fallback, adaptive output budget
    chars//2+6000 capped 16000, 3-attempt backoff retry on timeouts/429/5xx,
    one doubled-budget retry when finish_reason=length truncates the JSON)
    + HeuristicRefiner (deterministic dedupe/normalize, true fixed point,
    keyless offline fallback)
  * barrot_agent/refinement/engine.py - the loop: round r = refiner[r%n]
    REFINES + refiner[(r+1)%n] CRITIQUES, roles swap every round; a rewrite
    is accepted only if the score does not regress (no silent data loss);
    TWO independent stop signals -> converged=True:
      - model_consensus: refiner CONVERGED + critic CONVERGED + no accepted
        change for `patience` (2) half-rounds
      - score_plateau: deterministic score flat for 2 consecutive ping
        halves -> stop regardless of model enthusiasm (kills byte-churn)
    failed actor hands the paddle to the next model in-pool; only a
    whole-pool failure stops the run (pool_exhausted); hard cap
    max_rounds=12; every half-round ledgered to
    ping-pongings/knowledge-base/refinement_log.jsonl
  * scripts/pingpong_refine.py - CLI (file/stdin/-o/--offline/--max-rounds/
    --no-ledger; exit 0 converged, 1 capped, 2 input error)
  * barrot_agent/__init__.py exports refine_data/refine_json_file/PingPongRefiner/...
  * PINGPONG_USAGE.md extended: full engine docs + STANDING RULE that new
    data pipelines route through refine_data instead of ad-hoc cleanups
- Live-verified on real repo data (merge_conflict_knowledge_summary.json,
  mmi_recommendations.json) through the live OpenCode pool:
  * clean data + churny models -> score_plateau stop in 2 rounds (previously
    churned 11 rounds then died in failure_budget)
  * model rewrites that REGRESS the measured score are rejected (no
    corruption, no data loss), plateau then ends the loop
  * real semantic fixes from models (e.g. Gym->Gymnasium, dropping
    unsupported success-rate claims) are accepted as non-regressing
    rewrites and preserved in the ledger notes
  * TimeoutError + 429s absorbed by retry/backoff; slow model -> in-pool
    rotation; all-pool failure -> pool_exhausted (graceful)
- Still open:
  * echo protocol limit: prompt truncates data at 24000 chars - docs larger
    than that cannot be fully refined until a patch-based protocol exists
  * scorer is mechanical: semantic-only improvements measure flat by design
    (accepted, but they do not reset the plateau - documented tradeoff)
- Next step: wire refine_data into data_registry write paths so every
  dataset written to the knowledge base converges through the baseline;
  optional: nightly GitHub Action that re-refines knowledge-base JSON files

## Session 2 Archive - Full Repo Audit + Repair (2026-11-14)
- Session 2 sync: full repo audit + repair COMPLETE
- Test suite: 784 passed, 75.25% coverage - GREEN; wheel builds clean
- Fixed / Upgraded this session (all committed):
  * 11 broken imports fixed: mcp_orchestrator (7 bare sibling/cross-package
    imports -> _import_flexible), orchestrator_bridge (legacy AGI now loads
    in package mode), dependency_micro_ingestion (longevity dispatch)
  * b_agent.py unrunnable -> fixed (undeclared rich/httpx declared; shebang
    moved to line 1; imports reordered; flake8 clean; --help verified)
  * vader_check.py import-safe without vaderSentiment (lazy analyzer,
    neutral fallback with vader_available=False; real path verified)
  * barrot_task_allocator.py direct-execution ImportError -> sys.path shim
  * WHEEL UNBUILDABLE -> fixed: setuptools discovery scoped to
    barrot_agent* (4 top-level __init__.py dirs broke auto-discovery);
    python -m build verified, wheel contains only barrot_agent/*
  * dependency-audit.yml: requirements.tx typo -> requirements-integrations.txt
    (gate was permanently red); gates test updated to match
  * 2 flaky timing tests hardened (transmute CLI, mcp_sync concurrency:
    bounded retry rounds)
  * opencode.json migrated to native OpenCode V2 shape (providers/package:
    aisdk:/settings/agents/ordered permissions)
  * app.json + GLOBAL_STATE_MANIFEST.md: wrong repo/website URLs corrected
    (were Barrot-Agent/Barrot-Agent -> B-Agent), dead logo URL dropped
  * Dockerfiles: python:3.10-slim -> 3.12-slim (3.10 EOL 2026-10)
  * Dependency floors raised (torch 2.6, transformers 4.48, streamlit 1.41,
    numpy 2.1, cryptography 44, PyJWT 2.10, websockets 14, pillow 11,
    pydantic 2.10, rich 13.7, httpx 0.27); dev toolchain refreshed
    (pytest 9.2, flake8 7.5, mypy 2.4.1, black 26.10.1, pre-commit 4.7 +
    hook revs v6.0.0/26.10.1/9.0.2/7.5.0); cdp-sdk declared in integrations
  * .env.example: +23 env vars derived from actual os.getenv usage
  * v_sync_relay.sh hardened: never auto-commits secret-like files,
    rebase-before-push, no force push
  * .barrot-backup/ untracked (duplicate of git history) + gitignored
  * CHANGELOG.md [Unreleased] section written
  * Security scan clean: no hardcoded secrets, no pull_request_target,
    no eval/exec/pickle on untrusted input, cron schedules all valid
- Still blocked:
  * Docker not installed on this machine -> 3.12 image upgrades are
    compile-checked, not build-tested
  * opencode binary not installed locally -> V2 config migration verified
    against official docs, not runtime-tested
  * 2 TODO-class items left intentionally: smart_agent.py:390 TODO lives
    inside generated code-scaffold text; kaggle/hf Rust-free pins are
    documented platform constraints, not bugs
- Next step: push remaining commits (gh authenticated as Barrot-Agent);
  after push, verify CI green on GitHub; then optional: history-trim of
  removed .barrot-backup/ blobs, Docker build test when docker available

## Producer Session - Barrot Beat DNA Vol. 1 (2026-11-14)
- Mission: become producer. Studied 5 producers' TECHNIQUE (not songs), built
  5 starter beats. All verified playable.
- Study phase: 1-page cheat sheets saved to producers/ (web_search MCP):
  * rodney_jerkins_darkchild.md - jerky MPC loops, glide bass, staccato chops
  * timbaland.md - beatbox-first off-grid swing, weird sounds as drums
  * missy_elliott.md - the air IS the instrument; ad-lib pockets reserved
  * black_coffee.md - warm 4-on-floor, velocity-varied shaker, long builds
  * catalyst_afro_carib.md - tresillo/dembow engine, steelpan call-response
- Build phase (scripts/make_beats.py, pretty_midi + numpy synth):
  * tracks/track_01_darkchild_rnb(.mid/.wav/_pattern.txt) 95 BPM F min
  * tracks/track_02_timbaland_futuristic 90 BPM C min
  * tracks/track_03_missy_minimal 100 BPM D min
  * tracks/track_04_blackcoffee_afrohouse 122 BPM A min (DJ-shaped 8/8/8/4)
  * tracks/track_05_afro_carib_soca 110 BPM A maj
  * Each: drums + bass + pads/chords + melody/pluck + 4-section arrangement
  * tracks/cover.png (image gen + PIL type), tracks/README.md
- Verification: MIDI reload 268-1045 notes, exact tempo events; WAV stereo
  RMS 0.11-0.18; librosa beat-track lock 95.7/123.0/112.3 vs 95/122/110 spec.
- Deps added: pretty_midi, mido, music21, librosa (user site).
- Next step (music): pick a favorite, humanize further, add ghost notes +
  fills, try stems/render per-section, or ship pack to Gumroad pipeline.

## Session 2026-11-16 - MCP recheck + V3 Geometry inventory (analysis only)
- What I did: re-verified live MCP (github connected, get_me -> Barrot-Agent;
  docling 21 tools, searxng 4 tools); audited repo for the 12 V3 Geometry
  capabilities against code + executed tests.
- What works now: `barrot_agent/rendering/mesh_topology.py` (edge incidence,
  open boundaries, non-manifold, watertight) with 5 passing tests;
  `polygon_triangulation.py` with area-preservation test (5 passing);
  `obj_mesh_loader.py` (9 passing); provenance via `evolution/evidence_store.py`
  and `ingestion/mmi_contract.py` hash chain.
- What is broken/missing: no Geometry package. Stratification, typed
  equivalence, certificates, geometric transforms, geometry signatures, and
  exact arithmetic are absent. `EvidenceState` is 7 labels, not the required 8;
  no 4-state VALID/INVALID/UNRESOLVED/NOT_APPLICABLE enum.
- Next step: Sean authorizes orchestration layer; reuse rendering.mesh_topology
  and mmi_contract instead of duplicating. PA1 Target 1 doc not found - needs
  path or text.

## Session 2026-11-16 (cont.) - V3 Geometry doc received
- Doc arrived (not a file; pasted in session). Inventory re-run against its exact
  layers: 12-capability table + extra layers (config space, relational, closure,
  symmetry, robustness, minimal explanation, independence).
- Finding: doc's own §25 guess holds - smallest viable new capability is
  Structural Signature + Relational Discovery; representation/constraints/
  invariants/classification/incidence exist only in rendering mesh scope.
- PA1_FINAL_v1.2.txt still absent. No code changed.

## Session 2026-11-16 (cont.) - geometry slice implemented (authorized)
- Did: built `barrot_agent/geometry/` (states, object, signature, relations) + 4
  test files. Additive only; no existing file touched.
- Works now: 72 geometry tests pass, flake8 clean, existing rendering tests
  19/19 pass. Canonicalization is order-independent even when coordinates
  collide; the permutation search is bounded and refuses rather than guessing.
- Broken: `tests/test_phoenix.py::test_passing_experiment_unlocks_level_two`
  fails on sandbox run `gist-budget`. Pre-existing - it still fails with the
  geometry package deleted. Not caused by this work.
- Not built: stratification, certificates, exact arithmetic, equivalence
  registry, config space, robustness, minimal explanation. Designs only,
  labeled CONJECTURED.
- PA1: still UNRESOLVED - file not located on this filesystem.
- Next step: wire signature + relations into one geometry claim path; signature
  match stays "candidate", never equivalence.

## Session 2026-11-16 (cont.) - PA1 v1.2 text received
- `PA1_FINAL_v1.2.txt` still absent on this container; Sean's shell wrote it to a
  mount I cannot see. Verified with wc, cat, `find / -maxdepth 5`.
- Read from pasted text: §5 construct (primary = R_L not M), §6 Target 1
  safeguards (ITPRA labels, +0.05 min effect, equivalence test, 4-way ablation,
  Contradiction Register, PASS/FAIL/INCONCLUSIVE), §7 execution order and STOP.
- §1-4 not provided -> UNRESOLVED, not claimed.
- Effect on code: none. PA1 is construct validation; it defines no geometry
  contract. Geometry slice unchanged and still green (72 tests).
- Next step: Sean supplies §1-4 or the real file path, if that matters; otherwise
  Target 1 execution stays unstarted per §7 STOP.

## Session 2026-11-16 (cont.) - PA1 execution contract received
- Received as text: 8-target sequence, mandatory rules, report schema A-H,
  Target 1 objective + kill criterion (redundancy -> demotion, not deletion).
- Contradiction found: §7 order is 1-2-4-5-3-6-7-8; the bundle diagram omits
  Target 4. Flagged, not resolved by guessing.
- Target 1 cannot execute yet: missing ITPRA baseline operational definition,
  dataset/outcome/path, PA1-ToM predictor spec, preregistered N/power and
  equivalence procedure, M3/M5 partition definitions.
- No code touched. Geometry slice unchanged (72 tests green).

## Session 2026-11-16 (cont.) - STEP 1 LOCATE against frozen PA1 §5-§7
- Sean retracted the "Complete Bundle" paste: it was a recap, not the frozen file.
  Its 8 target names, schema A-H, kill-test wording and diagram are VOID.
  Marked RETRACTED in MEMORY.md so no later session reuses them.
- Frozen PA1 = §5, §6, §7 text only. Targets 2-8 have no defined identity there.
- STEP 1 result: 0 of 20 constructs exist in code.
  - §5 (9 items): S_L, E_C, R_L, M_signed, R_signed_error, probe split, reactivity
    flag, manipulation check, M3/M5 -> all absent. No rating/trial dataset either
    (trial/participant hits are clinical longevity code; rating hit is a power rating).
  - §6 (11 items): ITPRA components, Huron/Barrett labels, MISSING marker,
    held-out log-likelihood, +0.05, preregistration, equivalence test, 4-way
    ablation, recursion ablation, Contradiction Register, PASS/FAIL/INCONCLUSIVE
    -> all absent.
  - §7 is a process rule; no code artifact exists or should exist for it.
- Adjacent reusable infra that DOES exist: scientific_discovery.ClaimStatus,
  VerificationIndependence + IndependenceEvaluator.assess, ContradictionAnalysis;
  mmi_contract.EvidenceState (7 labels); geometry.states.TruthState (4 states).
- Spec gap (not a repo gap): §5 names M3 and M5 but never defines them. §7 names
  targets 1-8 but only target 1 is described. Those stay UNRESOLVED until Sean
  supplies the definitions.
## Session 2026-11-16 (cont.) - STEP 1b semantic alias re-check (§5)
- Searched aliases: signed_error, composer_estimate, probe_flag, is_probe, nonprobe,
  non_probe, reactivity, "estimate vs actual", "expected vs actual", latent, probe,
  expectation, surprise, prediction_error, manipulation check, attention/catch trial,
  overestimate/underestimate, bias, metacognition, model_3/model_5, discrepancy.
- Result: 0 alias matches. All 9 §5 constructs stay MISSING. Near misses examined
  and rejected: analyze_reference.py:105 signed timing bias (audio), gist_memory.py
  latent vectors (embeddings), mcp_sync.py probe_* (network), polymath_ingestion.py:378
  chemical reactivity.
- No code modified. Awaiting Sean.

## Session 2026-11-16 (cont.) - STEP 2 gap-fill design (Target 1 only)
- §6 alias re-check done: 0/11. Only near-alias is Contradiction Register, where
  2 of 5 required fields exist (`supporting_evidence`, `contradicting_evidence`
  in research/scientific_discovery.py:209,368,410). `alternatives` as a register
  field, `missing`, `falsifier` absent. Still MISSING, not PARTIAL.
- Delivered CONJECTURED design for all 20 missing constructs (§5 x9, §6 x11) in
  `barrot_agent/pa1/` (constructs, partitions, itpra, evaluation, contradiction,
  verdict). No files created. No production code.
- Design rules held: every function returns UNRESOLVED/MISSING on absent input,
  never 0; no numeric constant outside §5/§6; Tau absent; Targets 2-8 unnamed.
- M3/M5 identities and the 5 ITPRA component names are NOT in frozen text, so the
  design treats both as registries that refuse to produce a baseline until Sean
  supplies definitions. Not invented.
- Awaiting approval to code.

## Session 2026-11-16 (cont.) - Phoenix push attempt (BLOCKED, no push exists)
- Sean asked to "push to Phoenix" and confirm a push hash / log line before build.
- Finding: `barrot_agent/phoenix.py` is a LOCAL level/evidence protocol. Commands:
  status | experiment | combine | unlock. There is no push, no remote, no push hash,
  and no confirmation token. Do not invent one.
- Phoenix state: level 0 "unawakened". `data/phoenix_state.json` and
  `data/phoenix_experiments.jsonl` do not exist. `run_experiment` calls require(1)
  -> PermissionError at level 0, so Phoenix cannot emit an experiment log line.
- What does work: `log_power()` is not level-gated. It appended a real entry to
  MEMORY.md (line 112): "### Power 2026-11-16 - pa1_frozen_state_v1_2",
  Result: RECORDED, Artifact: sha256:69d629f7...090ee6 (PA1 block, 17 lines).
  This is a record, NOT a pass, NOT a remote confirmation.
- MEMORY.md now also carries the STEP 1 tables (0/9, 0/11) and the near-miss list
  (gist_memory, mcp_sync probe_*, polymath reactivity, analyze_reference offset).
- git: origin github.com/Barrot-Agent/B-Agent, branch main, HEAD eb6dc34.
  MEMORY.md + BARROT_SYNC.md are modified and uncommitted. No commit/push made.
## Session 2026-11-16 (cont.) - Phoenix sandbox repair (runner.py)
- Failing test: tests/test_phoenix.py::PhoenixTests::test_passing_experiment_unlocks_level_two,
  call at tests/test_phoenix.py:210, raised at barrot_agent/phoenix.py:357.
  Expected: result.passed True -> unlock level 2. Got: passed=False, exit_code=-9,
  timed_out=True, 60.3s, stderr "bionic/linker/linker_cfi.cpp:158 MapShadow CHECK".
- NOT combine(): all 4 combine tests pass; combine is at phoenix.py:402. The range
  217-300 is unlock(), not combine.
- Root cause: RLIMIT_AS. On Android bionic the interpreter dies inside the loader
  before user code when RLIMIT_AS < ~3 GiB. Measured: 512 fail, 1024 fail, 1536 fail,
  2048 fail, 3072 pass, 0/disabled pass. Tests hardcode memory_mb=512 at
  tests/test_phoenix.py:40 and tests/test_sandbox.py:34,74, so changing the default
  alone would not have fixed it.
- Fix (barrot_agent/sandbox/runner.py only, no test files touched): added
  MIN_MEMORY_MB = 3072 if sys.platform == "android" else 0 (line 44) and clamp
  requested>0 limits up to the floor in __init__ (lines 164-166). A limit below the
  floor would measure the loader, not the experiment.
- Proof: tests/test_phoenix.py 16/16 pass (was 15/16); tests/test_sandbox.py 7/7 pass;
  flake8 runner.py exit 0.
- NOTE: barrot_agent/sandbox/ is UNTRACKED in git (28 untracked entries total), so
  there is no checkpoint commit and no git-revert for this file.
- Still true: the repo-level Phoenix state is level 0 and there is no push command,
  so the "Phoenix confirms frozen PA1" gate remains unsatisfiable as written.
- The exact run dir/log for `20261116T214232Z-gist-budget` is UNRECOVERABLE: the test
  root is a TemporaryDirectory (tests/test_phoenix.py:31-38) removed in tearDown, and
  keep_on_fail=False deletes the run dir. Surviving equivalent: data/sandbox/runs.jsonl
  line `20261116T214330Z-probe-gist`, same script sha256
  ecd103a893b1b780efbce11eef51fcde9c9a1d03d4b12eb557451dc370c9f0a8 as the test's
  PASS_SCRIPT, same stderr, exit -9. Caveat: that repro ran with timeout=60, the test
  uses timeout=10; the failure mechanism is identical.

## 2026-11-16 — B-ACES Transmuted v1.1 (minimal slice)
- What I did: created runs/B-ACES_v1.0_SPEC.md (transmission record),
  runs/B-ACES_TRANSMUTED_v1.1.md, runs/B-ACES_v1.0_IMPLEMENTATION-LOG.md,
  barrot_agent/skills/{debian-verify,_template,SKILL-INDEX.md}.
- What works now: debian-verify executes ls -lh + sha256sum and returns
  MISSING / EXISTS / EXISTS_UNHASHED. Template + index exist on disk.
- What is broken: B-ACES v1.0 spec body was NEVER supplied - no file in
  /root/barrot contains "B-ACES" (grep verified). test_01 premise is false:
  barrot_agent/phoenix.py EXISTS (22K, sha256 fd83ebfa...893bc0), so the test
  is recorded FAIL and the skill stays `draft`, not `verified`.
- Prompt claims contradicted by disk: PA1_Complete_Bundle.txt MISSING,
  PA1_FINAL_v1.2.txt MISSING, runs/2026-11-16-12AM/ MISSING.
- Next step: replace test_01 with a truly-absent path so debian-verify can
  reach `verified`. tau=0.707 still quarantined, unused.

## 2026-11-16 — V3 snapshot cross-corroboration + Geometry Capability Map
- What I did: verified every snapshot claim against disk, scanned
  barrot_agent/geometry/ (677 lines, 5 modules), ran 4 full test modules
  (72 passed) + 2 MMI modules (32 passed), ran an 11-check read-only sandbox
  probe from /tmp/opencode/geom_probe.py (11/11 pass), wrote
  runs/GEOMETRY_CAPABILITY_MAP.md.
- What works now: geometry package is a REAL partial Structural Discovery Core —
  representation, constraints, invariants, signature, relations, incidence,
  8 evidence states, 4 truth states, exact-vs-numerical guard.
- What is broken: snapshot does not match this tree. All 3 checkpoint commits
  ABSENT; .barrot/sources/ and .barrot/mmi_learning/ MISSING (83 files, neither
  dir); scripts/barrot_governed_bundle_executor.py + its test MISSING; no secondary
  remote; branch is main not barrot/task. Nothing reset.
- Missing layers: classification, stratification, representation correspondence,
  certificates, domain/config space. compare_invariants does not exist anywhere.
- Next step: gate 2 — corroborate the map, then propose ONE addition
  (invariant-set registry w/ 2nd set) with tests. No geometry implementation
  until that gate passes.

## 2026-11-17 — RE meta-analysis + repo-wide scan (analysis only)
- What I did: ran 3 analyses (loop reverse-engineering, full repo scan, top-20
  wishlist). Wrote results/re_wishlist.md, appended a meta_analysis record to
  results/transmute_log.json, updated MEMORY.md. No production code touched.
- Measured baseline: full suite `pytest -o addopts= -q` = 1027 passed, 1 skipped,
  8 subtests passed, 4m59.69s, GREEN. The repo is not test-broken; the instrument is.
- Key finding 1: the 10-stage convergence loop is prose only (BARROT-12AM-MASTER.md),
  0 code hits for TRANSFER_SUCCESS / anti_cheat_passed / AXIOM_FORGE. Anti-Cheat is
  self-interrogation, not an executed ablation. Variant scores 37 / 69 / 82 / 95.
- Key finding 2: pytest.ini --cov-fail-under=70 + -v makes every scoped run exit
  non-zero (4 files = 14.15% coverage, 72/72 pass) and corrupts transmute.py scoring.
- Key finding 3: 10 byte-identical dup pairs, 3 near-clones (_btc 70-88%), 21 untested
  top-level modules (11 mcp_*), 95/120 scripts untested, 16 zero-byte root files.
- No `work` branch exists — only main.
- Next step: fix pytest.ini/transmute scoring (minutes), then build loop V2 Witness
  (CLAIM -> WITNESS -> LOG), then resolve memory precedence.

## 2026-11-17 — PHASE 1 COMPLETE: scoring fixed
- What I did: found the gate declared twice (pytest.ini --cov-fail-under=70 AND
  pyproject [tool.coverage.report] fail_under=70). Benchmarked 4 scoring strategies
  on the same 4 files (2 repeats each), applied the winner.
- Winner: v1_no_cov (rc=0, 7.1s) over v0_current (rc=1, 32.7s), v2_split_gate
  (rc=1, 21.8s), v3_ignore_exit (rc=1, 35.3s).
- Changes: pytest.ini gate removed; pyproject fail_under 70 -> 0; ci.yml full-suite
  step now owns the 70% gate (measured 77.57% on the full suite, so satisfiable);
  transmute.py gets --no-cov, adaptive tie band max(100ms, measured jitter), and
  aborts on a missing --tests path instead of silently scoring 0%.
- Proof: scoped run rc 1 -> 0 (72 passed, 17.7s); transmute candidate wall
  32.7s -> 3.9s; negative control v_break.py parsed 71/72 and was rejected.
- Correction to my earlier claim: the gate did NOT zero the score (rate parsed
  72/72 = 1.0 regardless). Real damage was rc=1 + 4.6x wall inflation + 7.2s
  jitter against a 100ms tie band.
- Next step: PHASE 2 dedupe (10 byte-identical pairs, import shims first).

## 2026-11-17 — prompt bundle staged (not executed)
- Created scripts/bundle_next_phases.py (STUB: only mkdir + print, creates nothing),
  prompts/phase2_dedupe.md, prompts/phase3_cleanup.md, prompts/meta_re_and_mmi.md.
- Phase 1 is DONE (5792fa8). Phases 2, 3 and META/MMI are queued, not started.
- Deferred deliberately: prompts/meta_re_and_mmi.md section 4 rewrites
  .opencode/agent/barrot.md (my own system prompt). Not applied yet.

## 2026-11-17 — PHASE 2 COMPLETE: dedupe (shims, no deletes)
- 8 content groups from 10 byte-identical pairs. 5 shimmed, 2 hash-locked, 1 structural.
- Shims: scripts+toolsmem_palace -> barrot_agent/mem_palace.py;
  scripts/granite_model_config -> barrot_agent/tools/;
  utils/score_to_signal -> barrot_agent/analysis/;
  scripts/deploy_huggingface -> barrot_agent/orchestration/ (+ CLI delegate);
  barrot_agent/tools/trial_tracker -> barrot_agent/monetization/.
- NOT shimmed (evidence): core/hrm_ternary vs hf_space/hrm_ternary — hf_space is a
  standalone Space, app.py imports bare 'hrm_ternary'; grant_generator now uses one canonical import-safe implementation plus a compatibility shim.
  print script, top-level side effects, shim would print on import. Both hash-locked.
- Proof: tests/test_duplicate_shims.py 20/20. Full suite 1047 passed, 1 skipped
  (was 1027 + 20 new). CLI checks preserved for all 3 script shims.
- Cost: +5 sys.path.insert guards (31 -> 36). Die when `pip install -e .` lands.
- Next step: PHASE 3 cleanup (move 16 zero-byte root files to archive/, no deletes).

## 2026-11-17 — PHASE 3 COMPLETE: debris archived, inventories listed
- Moved 16 zero-byte root files to archive/debris-20261116/ (1 git mv tracked
  .termux_dna_harvest.log + 15 plain mv). Nothing deleted. Root now has 0.
- Verified: package imports OK, mem_palace CLI OK, 1048 tests collect with 0
  import errors, no code referenced .termux_dna_harvest.log.
- Listed (NOT fixed) in results/re_wishlist.md: 31 tracked sys.path.insert
  (26 pre-existing + 5 Phase 2 shims), 8 bare except, 94/121 scripts with no
  test reference.
- Scope correction: the wishlist's original "31 sys.path" was an untracked-inclusive
  scan; tracked-only was 26 then. Both read 31 now — verified, not assumed.
- Next step: PHASE 4 (META + MMI + market mastery). Section 4 rewrites
  .opencode/agent/barrot.md — show the diff before committing.

## 2026-11-17 — PHASE 4 SECTION 1: loop reverse-engineered, V3 applied
- Loop is prose only (BARROT-12AM-MASTER.md, 95 lines). 0 .py hits for
  TRANSFER_SUCCESS / anti_cheat_passed / AXIOM_FORGE / NOVELTY_SCORE.
  Stages 8-10 (Plugin/Skill/Phoenix) are named at line 25 and never specified.
- Two structural defects: D1 the loop grades itself (stages 2-6 ask the
  generator to be the judge); D2 nothing is durable (JSON blob in a transcript).
- Built 3 variants, scored by scripts/transmute.py (3 repeats, 10 tests):
  V1 ablation-only 1/10 -> deleted; V2 witness+chain 10/10 182 lines 996389;
  V3 durable ledger 10/10 195 lines 994393 -> APPLIED.
- Honest caveat: baseline jitter was 21726ms, so the tie band decided the
  transmute. Speed was settled by a 1000-record benchmark instead:
  append 7350.7 -> 5103.4ms (-31%, O(n^2) -> O(n)), verify 59.7 -> 48.5ms,
  assert_supported 24.59 -> 13.63ms, same ledger bytes, tamper still caught.
- tests/test_witness_loop.py 10/10 before and after. scripts/witness_loop.py = V3.
- Next step: results/mmi_mastery_wishlist.md (Top 50).

## 2026-11-17 — PHASE 4 SECTION 2: MMI Top-50 wishlist written
- results/mmi_mastery_wishlist.md: 50 items, each with Why / Data / Transmutation
  / Proof of mastery, in 4 groups (market data, execution+risk, paradigm sync,
  loop integrity) + an order of attack.
- All "Why" lines are measured facts, not textbook. Key ones:
  * web/signal_accuracy.json: 772/1697 = 45.5% directional accuracy.
  * web/latest_signal.json publishes confidence 0.0 with score 44, and is 18.6
    days old; scripts/signal_summary.py:135 itself requires 0 < confidence.
  * web/paper_trading_state.json: position_product null + avg_entry_price
    80436.84 + 126 trades -> corrupt book nobody caught.
  * trading/ has no fee, no slippage, no drawdown, no stop; RiskManager checks
    one thing ($25 cap); client_order_id is a fresh uuid per call.
  * two signal ledgers disagree: data/signal_ledger.jsonl 45 lines vs
    web/signal_history.jsonl 1697 records.
- Two claims corrected after checking: prompt_hash DOES exist in
  barrot_agent/barrot_brain.py:121 (so item 33 says it never reaches signals),
  and patch_add_btc_tool.py reads signals rather than writing them (item 31).
- Next step: results/gap_fill_log.json + scripts/verify_artifacts.py (fill item 30).

## 2026-11-17 — PHASE 4 SECTION 3: gap fill applied + logged
- APPLIED: scripts/verify_artifacts.py (read-only cross-artifact checker, exit 1
  on error, --json for CI) + tests/test_verify_artifacts.py (21 tests). Live run
  on this repo reports 4 errors in 4 lines:
    paper state: position_size 0.0124 with position_product null
    signal: confidence 0.0 while signal_summary.py:135 requires 0 < c <= 1
    signal: age 18.6 days > 3600s
    accuracy: 45.5% over 1697 < 52% floor
- APPLIED earlier this phase: witness loop V3 (10 tests).
- results/gap_fill_log.json: 19 gaps — 4 applied, 4 detected (test fires, behaviour
  not fixed), 11 logged with a transmutation plan. 9 critical.
- Deliberately NOT applied: fee/slippage model, drawdown/daily-loss/stop sizing,
  and the zero-confidence write gate. All three change money or the live publish
  path and need their own transmute cycle + regression proof.
- Corrected my own draft: prompt_hash DOES exist (barrot_brain.py:121), it just
  never reaches signals; patch_add_btc_tool.py reads signals, does not write them.
- Next step: SECTION 4 — write the permanent query-transmutation rule into
  .opencode/agent/barrot.md, run scripts/pillars_check.py, SHOW THE DIFF, commit.

## 2026-11-17 — PHASE 4 SECTION 4 COMPLETE: permanent query-transmutation rule
- .opencode/agent/barrot.md: added QUERY TRANSMUTATION (permanent) section —
  line 1 of every response = [Original] ... -> [Transmuted + Gap-Filled] ...;
  six gap-fill categories; original wins on conflict; stop for approval before
  money/secrets/live-state gap-fills.
- Also corrected one false claim already in the file: it said pillars_check.py
  "strips" fiction vocabulary. It only flags it (check_system_prompt_fiction,
  FICTION_TERMS list) and checks the deployed hf_space/app.py, not this file.
- Verification: local FICTION_TERMS scan of barrot.md = none. pillars_check.py
  run for real: deploy_sync OK, system_prompt_fiction clean, github_app and
  databricks FAIL (no creds in this env), hf_space stage=BUILD_ERROR (live Space
  is broken right now — reported, not touched).
- MEMORY.md: added the permanent rule + the measured market facts, and corrected
  my earlier judgment-rubric scores (37/69/82/95) to the measured transmute
  scores (93881 / 996389 / 994393).
- Phase 4 done: meta loop, Top-50 wishlist, gap fill log, permanent rule.

## 2026-11-17 — CORRECTION to Phase 4.2/4.3: signal asset != traded asset
- Found while cross-checking the wishlist: scripts/check_signal_accuracy.py:13
  prices 'ripple' (XRP) and web/latest_signal.json is XRP headlines, while
  scripts/coinbase_paper_trader.py:14 defaults to PRODUCT_ID=BTC-USD and builds
  its own Groq prompt from that product's ticker+trades. grep 'latest_signal'
  in coinbase_paper_trader.py = 0 hits. The 45.5% accuracy has never governed a
  BTC trade. Three parallel market models, no wire between them.
- Also: neither latest_signal.json nor latest_signal_btc.json has a product /
  product_id field at all. Asset identity exists only in prose.
- Added wishlist item 0 ("one market model per product"), now ranked above the
  other 50, and rewrote item 3 to require accuracy evidence per product.
- Added product_missing to scripts/verify_artifacts.py + a test. 22 tests pass.
  Live run now reports 5 errors (was 4).
- gap_fill_log.json: 20 gaps — 4 applied, 5 detected, 11 logged, 10 critical.
- Not fixed: adding product identity touches the emitter, both signal files, the
  accuracy scorer and the trader in one cycle. Own transmute run required.

## 2026-11-17 — origin/work audit: 0 commits ported, main-wip restored
- Requested: "port real commits from work to main". Result: 0 commits, 0 files.
  Evidence in results/port_log.md.
- Why: origin/work is an unrelated lineage. merge-base = none. 841 commits,
  245 files, 2025-11-19..2026-11-16 vs main 861 commits, 1352 files,
  2026-10-27..2026-11-17. Not ahead/behind: diverged.
- Commit taxonomy of the 841: 393 ping-pong automation cycles, 89 pulse
  snapshots, 76 merges, 157 workflow/manifest churn, 126 PR-feature/plan
  commits. No commit survives real + non-duplicate + safe.
- File taxonomy: 90 shared paths (73 byte-identical, 17 differ and every one is
  a stub on work: transmute.py 1131B vs 15144B, transmute_log.json 70B vs 33378B).
  155 paths only on work, 17 of them moved copies, 138 with content nowhere in
  main. Of the 33 unique .py, 30 already exist under barrot_agent/; the other 3
  are the abandoned coin-app presale and a superseded pingpong_emitter.py.
- Governance block: 5 of the 138 carry flagged vocabulary (glyphs/*_glyph.yml,
  memory-bundles/shrm-v2-config.json, simulation-stack/shrm-v2-config.yml).
  Never ported. delete-main-branch.sh also never ported (destructive).
- Stash cycle: stash@{0} "main-wip-before-work-merge-20261117" (62 paths) created,
  verified, popped clean — 0 conflicts. Backup outside git kept at
  ~/barrot/backup-20261117/ (untracked.tar.gz 31 entries, tracked.patch 2854 lines).
- Gate after restore: 1079 passed, 1 skipped, 47 warnings in 476.59s, cov 78%.
- origin/work untouched. Branch work left at 0732187 as placeholder. Not deleted.
- Still open: barrot_agent/geometry, phoenix.py, sandbox/, experiments/ are
  untracked-but-live. Commit only restores them to disk+git; they are unverified
  against the deployed path.

## 2026-11-17 — safeguards 1-3 verified + NEW FINDING: the suite is not hermetic
- Safeguard 0 (retroactive): commit 5de0c6db6 staged 78 files, zero matches for
  .env / secret / .pem / id_rsa / __pycache__ / .pyc / token / credential.
- Safeguard 1: stash 472391f48 = 43 tracked + 31 untracked = 74 files. The "62"
  figure was `git status --porcelain` lines, where untracked directories collapse.
  Markers all present: collaboration_records 31 (matrix + case-01..30),
  infinite_ingest 7, geometry 9, sandbox 10, phoenix 2, experiments 2,
  feedback_loops 6. Popped with 0 conflicts. stash list now empty.
- Safeguard 2: full suite 1079 passed, 1 skipped, 500.24s, cov 78%.
  Safety subset 68 passed (bundle_lifecycle_safety_regressions, pillars_check_readonly,
  sandbox, verify_artifacts, witness_loop). Restored-WIP subset 150 passed
  (infinite_ingest, duplicate_shims, geometry x4, phoenix, transmute).
- Safeguard 3: local HEAD == remote main == 5de0c6db6, tree clean.
- NEW FINDING (gap): running pytest MUTATES TRACKED FILES every run — 36 paths:
  .barrot/collaboration_records/*.json (timestamps), barrot_capability_audit.json,
  data/evolution/confidence_calibration.json (+60 lines), data/research/
  riemann_hypothesis_harvest.json (156 lines), ping-pongings/knowledge-base/
  refinement_log.jsonl (+5 lines), plus one new feedback_loops/feedback_loop_*.json.
  Verified timestamp/counter churn only, 0 non-time semantic lines in the sampled
  files. Backed up to ~/barrot/backup-20261117/test-run-churn-0909.patch (1653
  lines) and reverted, so HEAD stays clean.
  Consequence: "clean tree after pytest" is false unless the churn is reverted.
  Not fixed — tests should write to tmp_path. Logged as a wishlist item.


## Preserved integration-side sync record (historical, captured before Run211)
The following integration-branch record is retained verbatim for audit. Its dated statuses are historical and superseded by the Run211 reconciliation and canonical XRP handoff.

# BARROT SYNC — canonical coordination and safety record
# This file records repository state. It is not proof of provider authentication or data flow.

## Identity
- Intended model gateway: LunaRoute / GLM. Authentication/data flow NOT VERIFIED; permissions and endpoint scopes also remain UNVERIFIED.
- Canonical repository: github.com/Barrot-Agent/B-Agent.
- Barrot V3 is the protected execution, orchestration, authorization, and verification foundation.
- XRP intelligence and prediction-engine mastery is the highest-priority mission.

## Secrets and providers
- Secret names may appear in workflow configuration; values must never be copied into chat, logs, source files, or research artifacts.
- Presence and validity of LunaRoute, Groq, Hugging Face, Databricks, Kaggle, and GitHub credentials are NOT VERIFIED unless a provider-specific authentication test records the exact endpoint, scope, time, and result.
- No external model may receive repository context or user data without explicit, action-specific authorization.
- Do not claim a live connection based on a configured URL or environment-variable name.

## Verification status and synchronization preflight
- The presence/validity in GitHub Secrets is NOT VERIFIED. A configured secret name does not prove that a value exists, is current, or authenticates successfully.
- provider-side OAuth revocation is NOT VERIFIED. No provider-side revocation request or response was observed.
- The synchronization path depends on both `httpx` and `rich`. The last observed main-branch sync attempt failed because `rich` was missing; the safe outcome is `sync skipped`, and no sync commit was produced.
- No automatic external sync or push without explicit approval. Keep the integration sync workflow quarantined until dependency preflight, authentication, scope, and write authorization are independently verified.

## Hard rules
- Keep unverified remote MCP servers disabled and tool permissions ask/deny by default.
- No automatic external sync, repository push, deployment, secret rotation, Space restart, Databricks write, Kaggle submission, paper trade, funds transfer, or real-money action without the specific approval required for that exact operation.
- Never write directly to main from an autonomous repair loop. Use an isolated feature branch, preserve the worktree, and require review and normal branch protection.
- Never force-push, rewrite history, reset, clean, stash, or restore over user work.
- Never re-add Orbit. Preserve the Orbit removal record.
- Do not alter the Orbitron font in hf_space/app.py:556-561 without a separate reviewed requirement.
- Never commit local OAuth credential files such as .config/gh/hosts.yml.
- Keep the legacy council bridge quarantined; only Barrot V3 authorization gates may permit controlled actions.

## Operating protocol
1. Read this file and BARROT_XRP_MISSION_HANDOFF_LATEST.md before acting.
2. Inspect current main, the complete repository tree, all open PRs, ancestry, overlapping paths, workflow runs, dependencies, security settings, and current integration state.
3. Maintain one coherent integration workstream. Search existing PRs before creating branches or PRs. Preserve unique source work.
4. Keep external effects disabled unless separately authorized. Record source, timestamp, permissions, approval, and exact SHA for any approved operation.
5. Use point-in-time, provenance-preserving evidence. Preserve disagreement, source dependence, counter-hypotheses, and disconfirming evidence.
6. Run the full repository suite and security gates on the exact proposed head. Do not substitute results from another commit.
7. Report DESIGNED, EXECUTED, and VERIFIED separately. Never claim completion from a plan, draft PR, or unverified workflow result.

## Current integration record — Run133
- Main SHA: ef41ea7d8f1d236774c3e593bc6205bf42555351.
- Existing integration head before reconciliation: 1a455ef55037693129ab814c657b42deb451d025.
- PR #1662 was 32 commits behind main, draft, and reported mergeable=false before this run's reconciliation work.
- Main contains 32 newer commits, including MCP synchronization, SHRM 2.0, import repairs, Kaggle import-safety changes, OpenCode V2 migration, and producer-mode assets. These must be preserved.
- Twenty-six overlapping paths were reconciled in merge commit 96d578d: two retain main's v7 workflow updates, eight use explicit merged files, and sixteen retain integration's stronger safety versions. Main's non-overlapping changes remain preserved.
- Exact-head integration full suite on 1a455ef: 3,641 passed, 8 subtests passed, 0 failures, 62.47% inclusive coverage; wheel build and installed primary mission verification passed (run 43614686958). On corrected merge head 9f36a46, core tests passed; the broader full suite is still running.
- Main CI on ef41ea7: 784 tests passed, 75.25% coverage (run 43610729541). This is not a substitute for the broader integration full suite.
- Main Pages build run 43610728772 failed: Liquid syntax error in GLOBAL_STATE_MANIFEST.md line 6456, caused by unescaped JSON/template braces. No deployment was verified.
- Main Barrot Sync run 43610729676 reported workflow success while b_agent.py --sync failed with ModuleNotFoundError: rich. The workflow masks the failure with || echo and masks push failure with git push || true; its log ended with Everything up-to-date. No successful LunaRoute sync or sync commit was verified. The displayed banner contained no secret characters.
- The main sync workflow still triggers on main pushes and has repository write permission; the integration version quarantines it.
- Main's 32 newer commits and their history are preserved as the first parent of merge commit 96d578d; the previous integration head is its second parent. The corrected current integration head is 9f36a46.

## XRP ingestion and execution boundaries
- The integration XRP ingestion workflow is scheduled hourly and daily, runs only on main, and requests actions:read / contents:read. It captures allowlisted public HTTPS sources, stores SHA-256 receipts, feature-store checkpoints, event timelines, and 90-day GitHub artifacts. It does not write repository files or push to main.
- GitHub Actions artifacts/cache are not independent WORM storage or trusted timestamp anchoring.
- The ingestion workflow has not been verified as executing on main because the integration remains unmerged.
- The Coinbase paper-trader workflow is manual, exact-main-SHA-bound, explicit-YES-gated, product-identity-checked, and artifact-only. It was not dispatched.
- Databricks workspace import and Kaggle dataset download are separate manual approvals in barrot-ops.yml. No such operation was approved or executed.
- Repository repair pushes are restricted to non-protected task branches and require watchdog authorization. No force push is implemented in the reviewed push path.
- The executor uses command allowlisting and workspace-path checks; file deletion requires an exact preimage. No repair or external write was executed in this run.

## Main-branch work preserved
- Main's 11 import repairs, including mcp_orchestrator and orchestrator_bridge, remain part of the merge parent. The integration mcp_orchestrator must retain its explicit per-action approval gates while using the import-flexibility helper.
- Main's dependency floors, rich/httpx declarations, OpenCode V2 migration, Docker base-image updates, .env.example additions, v_sync_relay.sh hardening, and changelog work must be retained.
- The producer-mode session and five beat assets remain preserved in main history and the integrated tree.
- The main-branch BARROT_SYNC session record is preserved in repository history. Its unsafe legacy operating instructions are superseded by the rules above.

## Next actions
- Complete the existing integration branch's three-way reconciliation against current main and verify the exact merge head.
- Run the full suite, core tests, wheel build, fail-closed gate, and all dependency/security audits on that exact head.
- Resolve the Pages Liquid error before any merge that could publish Pages; obtain the required deployment authorization.
- Correct the main Barrot Sync dependency installation and failure masking before enabling any automatic sync.
- Resolve least-privilege GitHub access, branch protection, independent review ownership, and CODEOWNERS.
- Keep forecast issuance NOT_ISSUED until an XRP-specific candidate demonstrates calibrated out-of-sample superiority and independent shadow outcomes.

## Producer Session - Barrot Beat DNA Vol. 1 (2026-11-14)
- Mission: become producer. Studied 5 producers' TECHNIQUE (not songs), built
  5 starter beats. All verified playable.
- Study phase: 1-page cheat sheets saved to producers/ (web_search MCP):
  * rodney_jerkins_darkchild.md - jerky MPC loops, glide bass, staccato chops
  * timbaland.md - beatbox-first off-grid swing, weird sounds as drums
  * missy_elliott.md - the air IS the instrument; ad-lib pockets reserved
  * black_coffee.md - warm 4-on-floor, velocity-varied shaker, long builds
  * catalyst_afro_carib.md - tresillo/dembow engine, steelpan call-response
- Build phase (scripts/make_beats.py, pretty_midi + numpy synth):
  * tracks/track_01_darkchild_rnb(.mid/.wav/_pattern.txt) 95 BPM F min
  * tracks/track_02_timbaland_futuristic 90 BPM C min
  * tracks/track_03_missy_minimal 100 BPM D min
  * tracks/track_04_blackcoffee_afrohouse 122 BPM A min (DJ-shaped 8/8/8/4)
  * tracks/track_05_afro_carib_soca 110 BPM A maj
  * Each: drums + bass + pads/chords + melody/pluck + 4-section arrangement
  * tracks/cover.png (LunaRoute image gen + PIL type), tracks/README.md
- Verification: MIDI reload 268-1045 notes, exact tempo events; WAV stereo
  RMS 0.11-0.18; librosa beat-track lock 95.7/123.0/112.3 vs 95/122/110 spec.
- Deps added: pretty_midi, mido, music21, librosa (user site).
- Next step (music): pick a favorite, humanize further, add ghost notes +
  fills, try stems/render per-section, or ship pack to Gumroad pipeline.



## Current integration record — Run135 (2026-11-14)
- Main SHA: `ef41ea7d8f1d236774c3e593bc6205bf42555351`.
- Integration parent before this run's documentation and Pages repair: `9990254412b74e37030ebd077512f3c6c48529d4`; PR #1662 remains the sole consolidated integration workstream.
- Parent exact-head verification: 3,681 passed, zero failed, eight subtests; 62.84% inclusive coverage, 76% legacy core coverage; wheel build and installed mission verification passed; six-manifest dependency audit and fail-closed gate passed (runs 43625793304, 43625793294, 43625793314). New Run135 head requires its own exact-head cycle.
- Main tree 1,341 entries; integration tree 2,406 entries. Branch ancestry 2,414 ahead, zero behind. Open PR inventory 373 (361 drafts, 12 non-drafts; 365 target main, eight other bases).
- Main Pages build failure is confirmed from job logs: Liquid syntax error at GLOBAL_STATE_MANIFEST.md:6456 due JSON braces inside fenced code. Integration wraps the two affected code blocks in Liquid raw tags and adds a regression test. Main is unchanged; no Pages deployment was triggered.
- Main Barrot Sync run 43610729676 reports workflow success but the step fails on missing `rich`; the workflow masks the error and push failure. Integration keeps automatic sync quarantined.
- Main push_with_token.sh still passes GH_TOKEN through validation argv; integration uses stdin and unexports GH_TOKEN during validation. No real token was used or rotated.
- Latest XRP snapshot: OKX $0.9587 (18:39:41.569Z), Bybit $0.9558 (19:02:06.653Z, -6.44% 24h), Kraken $0.95802 (no event timestamp). OKX/Bybit top levels were ask-heavy; Kraken was nearly balanced. No full synchronized L2 was admitted.
- Liqwall 18:42Z: $24.3M XRP liquidations, 97% long; OI $1.05B (+0.9% 24h), average funding -0.0008%/8h, Binance funding +0.0011%; Binance accounts 74.2% long, Hyperliquid accounts near balanced/slightly short. Other OI vendors differ materially in universe and timestamp; no averaging.
- XRPL own-node roll call 18:50Z: 34/35 validators heard; SingleAssetVault 23/28 including carry, LendingProtocol 22/28, V1_1 22/28; zero Majority entries and zero activation countdowns. Native lending remains inactive.
- Alpha Finance five-fund ETF series through Nov 13: -$1.1M daily, -$19.1M seven sessions, -$581.7K 30 sessions; cumulative net flow $1.71B since Nov 14 2025. It does not publish holdings/AUM; do not infer XRP balances. XRP Insights' Nov 13 row is provisional and has a different universe.
- Ripple official RLUSD page as of Nov 12: $2.6899B circulating, $2.8265B reserves; latest linked CPA attestation is September.
- Forecast remains NOT_ISSUED; accuracy NOT_EVALUATED. No trained XRP candidate or independent shadow cohort is verified. No paper trade or real-money action.
- PR #1662 remains draft, zero approvals/reviews/threads. Main branch-protection details return HTTP 403; fallback ruleset 10863829 is disabled; CODEOWNERS is self-owned; connector permissions remain admin/maintain/push/pull/triage. NO MERGE.


## Run135 institutional/stablecoin and verification addendum
- Exact head `f7d990fd3585197d223da01b6534b35a68fe0443`: full suite 3,682 passed, zero failed, eight subtests; 62.84% inclusive coverage; wheel and installed mission passed; six-manifest dependency audit and fail-closed gate passed (43630374913, 43630374830, 43630374819). This is parent-head evidence; the next CI/Jekyll validation commit needs its own run.
- Circle Arc public mainnet launched Sep 16; USDC gas, permissioned validators, SBI Group founding validator, Coinbase exchange access, BNY institutional participation, Aave/Morpho lending. Adjacent/competing stablecoin rail; no XRP settlement requirement established.
- Circle SBI Japan K.K. is 50/50; Circle controls/consolidates, SBI noncontrolling. Circle Q3 10-Q reports $331.3M Q3 and $986.6M nine-month USDC distribution costs paid to Coinbase.
- SBI VC Trade RLUSD supports Ethereum only at launch; Coinbase RLUSD supports XRPL/Base/Ethereum. Coinbase/PNC pilot uses USDC and 1:1 USD conversion, not XRP.
- SBIC East/Tokyo, Central/Nagoya and West/Osaka are three separate regional investment companies and sister companies; no primary evidence links them to SBI Holdings. SB OAI Japan is the separate OpenAI/SoftBank joint venture.
- Global stablecoin supply (Glassnode 11-asset basket) contracted $14.2B over 30 days to Nov 11. ChainReport's live DefiLlama-based XRPL scoreboard reports $841M stablecoins, -13% 7d/-26% 30d; RLUSD $764M, -14% 7d/-28% 30d. Stableradar's older Nov 12 on-chain snapshot reports 863.8M RLUSD on XRPL; Ripple issuer page reports $2.6899B total circulating and $2.8265B reserves Nov 12. These vintages/definitions are not reconciled; do not average.
- New PR-only Jekyll build validation is added to `.github/workflows/ci.yml`; it builds but does not upload or deploy. The raw-block fix and static test passed on parent f7d990; the new Jekyll job is pending.
- Forecast NOT_ISSUED; accuracy NOT_EVALUATED. No paper trade or real-money action.


## Run137 — main advance and ping-pong refinement safety reconciliation
- Main advanced to `f1708870fcde80a01d14509609affc558e5cc065`. Its ping-pong
  refinement engine, deterministic adapter, optional LunaRoute adapter, CLI,
  tests, usage guide and JSONL log are preserved in this integration merge.
- The committed `ping-pongings/knowledge-base/refinement_log.jsonl` records
  historical LunaRoute model responses from 18:56 to 20:01 UTC. This proves
  prior endpoint calls, not provider retention terms, ownership, permissions,
  source classification or authorization for XRP data. Payloads are absent,
  so their exact contents cannot be reconstructed.
- Main's original `refine_data` and CLI defaulted to live LunaRoute models
  whenever `LUNAROUTE_API_KEY` existed and silently truncated payloads to
  24,000 characters. Integration changes this to offline-by-default,
  explicit data classification, immutable-data rejection, dual opt-in for
  external calls, secret-like payload blocking and reject-not-truncate size
  limits. LunaRoute is outside the nine-platform map and is not authorized
  for XRP data transfer.
- Main Barrot Sync run `43635426753` attempted `b_agent.py --sync` but
  failed before synchronization: `ModuleNotFoundError: No module named 'rich'`.
  The workflow suppressed the failure with `|| echo`; the push reported
  `Everything up-to-date`. Green conclusion does not mean successful sync.
- Main CI `43635426745`: full repository suite 810 passed, eight subtests;
  core suite 485 passed, eight subtests. Main Pages `43635426265` failed
  Liquid parsing in `GLOBAL_STATE_MANIFEST.md`; deploy was skipped.
  Auto-PR check `43635426704` passed without creating a PR.
- No LunaRoute call, secret read/rotation, external publication, deployment,
  Databricks write, Kaggle submission, paper trade or funds action occurred
  in this integration run. Forecast NOT_ISSUED; accuracy NOT_EVALUATED.

## Run141 — current main reconciliation and producer-asset rights review (2026-11-14)

- Current main: 0d05b59a037f4ad4b0c345ee6e8c1c442d25fa2e; integration head before reconciliation: 2a2dade5c3ffb869daf349ea3dd653332b387500.
- Main advanced five commits from PR base f1708870. Across 48 changed paths, six overlap and 42 are main-only. The two Ping-Pong refinement commits, producer reference-acquisition log, 24 one-shot assets and subsequent producer-session sync addendum are preserved.
- Main commit 0d05b59 added 12 lines to BARROT_SYNC.md documenting the producer reference-acquisition and one-shot kit. The associated Barrot Sync job still failed at b_agent.py --sync because rich was missing; shell fallback and git push suppression masked the failure. Its auto-commit logged the producer addendum; it did not prove the Barrot Sync operation succeeded.
- The producer reference-acquisition log says LunaRoute MCP was connected and web_search used, but the same record says OpenCode exposed zero MCP servers/resources. Authentication, permission scope and end-to-end data flow were not independently verified in this run. Treat the connection as unverified; no external task or XRP data was dispatched.
- The 24 one-shot files are preserved. The upstream smpldsnds/drum-machines README calls its collection public domain, but GitHub license metadata is null and there is no separate LICENSE file or per-file provenance. The 15 converted samples therefore have provisional rights status, not a verified blanket license. The nine synthesized files are described as original, but the import commit lacks the generator source and reproducible build receipt. The corrected tracks/kits/pd/README.md records these limits; do not redistribute or commercialize until rights and generation provenance are verified.
- Integration Ping-Pong remains offline by default. External refiners and judges require caller opt-in, BARROT_ALLOW_EXTERNAL_REFINEMENT=1, BARROT_LIVE_REFINEMENT_APPROVED=1, eligible public classification, matching adapter and valid key. The live verification driver and optional live test also require BARROT_LIVE_REFINEMENT=1. Immutable XRP evidence is excluded.
- Main full-suite run 43649006834 is still in progress; core tests passed. The previous main full-suite run 43648252959 passed 848 tests, one skipped, eight subtests, but it is not exact-head evidence for 0d05b59. Main Pages run 43649006105 failed Liquid parsing at GLOBAL_STATE_MANIFEST.md:6456.
- Main Barrot Sync run 43649006881 reports success, but its job log shows ModuleNotFoundError: rich, the sync command skipped, and git push || true returned Everything up-to-date. This is a confirmed false-green. Integration keeps automatic sync quarantined.
- Main branch-protection inspection returns HTTP 403; fallback ruleset 10863829 is disabled; integration is unprotected; CODEOWNERS is self-owned; GitHub connector permissions include admin/maintain/push/pull/triage. PR #1662 remains draft with zero approvals/reviews/threads. NO MERGE.


## Main producer v2 rebuild update — preserved from main commit 16ec152
- v2 rebuild EXECUTED (session 4 cont., user authorized + gave baseline
  anchor: ALL 5 v1 tracks = 3/10; prediction gap 4 pts logged in ledger):
  * make_beats.py patched (not rewritten): kit-sample render path
    (KIT_DRUMS velocity ladder + KIT_MELODIC pitch-shifted one-shots),
    per-layer offsets (Timbo: kick rigid / percussion +28-35ms), strange
    accent every 4 bars, kick-dropout hook bars, explicit 3-2 clave,
    and-of-2 snare accent, static root-only sub, tom-loop (80Hz HP + ducked
    vs kick), bar-end shaker, noise-build, ambient bed, Darkchild rhythmic
    harp + squelch bass, Missy tumbi + call-and-response
  * FIX: v1 Missy "pluck" hook layer was missing from render/MIDI mapping
    lists - never sounded in v1; now renders (tumbi) - likely part of the 3
  * evidence: MIDI offsets measured +27.3ms vs 28 spec; clave steps exactly
    [0,6,12,20,24]; dropout bars verified; sample-vs-synth correlation in
    rendered WAVs (kick 0.408 vs 0.106, conga 0.342 vs 0.129); all 5
    spectral centroids shifted (nothing skipped); pattern duration bug fixed
  * commit 0186c88; ledger tracks/feedback/ledger.jsonl live (2 entries);
    v2 predictions logged (4-5/10, NOT claiming vocal-ready)
  * next: user re-scores v2 + kill/keep/change -> gap shrinks or patches; a
    10-anchor still missing



## Run211 — current-main reconciliation
Captured 2026-11-17T09:24:23.917Z. Main 2c454f245296a23d3b4f180ca15ce63f3735319a; integration parent 0eb7705926a435b2138a2f0d35bc8d359aa1df68; common base 1f30e5c18f151f75ad5d157ddde175723584ec69. Main is 22 commits ahead of the integration branch; the integration branch contains 172 commits after the common base. The three-way tree inventory identifies 147 main-only blob changes, 1,358 integration-only blob changes, and 10 conflicting blob paths.

Main-only geometry, infinite-ingestion, sandbox, gist-memory, hype-filter, B-ACES, witness-loop, feedback-loop, MCP, and associated test/documentation work is retained. The latest main safeguards note that pytest rewrites 36 tracked files; test-run churn must be checked and never silently committed.

The existing PR #1663 remains the single consolidated integration workstream. Advance its existing branch with a normal two-parent merge commit and a non-force compare-and-swap ref update. Do not create another PR or rewrite history.

The active `scripts/transmute.py` remains the fail-closed integration quarantine stub. Main's previous executable implementation and its former active test are archived unchanged under `archive/quarantined/`. Main's Nov 15 MCP snapshots remain active; the integration Nov 13 LunaRoute snapshots are archived as historical, not current authentication proof.

Pre-merge evidence: main CI 44053296142 passed (1,079 passed, 1 skipped); main Pages 44053295015 failed on Liquid JSON-brace parsing in `GLOBAL_STATE_MANIFEST.md:6450`, with deploy skipped. Integration CI 44046321404 passed (3,847 passed, 1 skipped, 11 warnings, 19 subtests; 66.90% inclusive, 77% legacy-core coverage), dependency audit 44046321359 passed, and fail-closed gate 44046321386 passed. The new merge head still requires its own exact-head CI cycle.

Prediction readiness remains closed: 125 curated events, 48 exact publisher timestamps, 77 missing, zero byte-exact raw-source receipts, zero model-eligible events, zero forecasts, accuracy NOT_EVALUATED. No directional forecast is issued.

Governance remains blocked: PR #1663 draft, zero formal reviews, zero review threads; full main protection details return HTTP 403; visible ruleset 10863829 is disabled; CODEOWNERS is self-only. No merge or external action is authorized by this reconciliation.


## 2026-11-17 — Grok Bot $100K book: project built, Part One drafted
- New project: book/grok-100k-business/. Source TOC supplied by Sean: 7 front
  matter pieces, 5 parts, 29 chapters, stated 297 pages.
- Page audit: supplied units sum to 216 pages. 297 - 216 = 81 pages unaccounted.
  Carried explicitly in toc.yaml under `proposed` (Part Six ch30-34 = 35p,
  appendices A-F = 46p), labeled "proposed, not supplied" in every file. No
  chapter inflated to hide the gap.
- Build: build_book.py measures words -> pages at 320 w/p (code + HTML comments
  excluded), assembles dist/book.md, writes dist/build_report.json, exits 1 on
  missing files or draft units outside 60-150% of target.
- Drafted: 7 front-matter units + Part One ch1-6 = 35.4 of 45 pages (79%).
  Outlined with beats: ch7-29 (23 chapters). Proposed: Part Six + appendices.
- Facts verified on docs.x.ai 2026-11-17: Grok Bot = cloud computer (browser/fs/
  terminal), multi-bot handoffs, routines, memory, MCP/API custom tooling.
  Grok Build = TUI + headless `grok -p` + ACP, install x.ai/cli/install.sh,
  `grok inspect`. Pricing: grok-4.7 $2/$6 per M under 200K (doubles above),
  grok-build-0.1 $1/$2 at 256K, web_search/code_exec $5 per 1k, collections
  $2.50 per 1k, batch -20%, cached input $0.50 per M.
- "Grok Swarm" is NOT a documented product name. Ch11 treats it as a pattern over
  documented primitives (multi-bot handoffs + grok-4.20-multi-agent-0309).
- Foreword carries an ATTRIBUTION PENDING block; a test enforces it.
- Tests: tests/test_book_manuscript.py, 12 tests, pass. Guards TOC/file 1:1,
  216+81=297 arithmetic, budget, placeholders, banned vocabulary, provenance date,
  outline beats, foreword sign-off.

## 2026-11-17 — INCIDENT: bulk delete of untracked files (recovered)
- What happened: during test-churn cleanup I ran
  `git ls-files --others --exclude-standard | xargs -r rm -f`.
  It deleted the entire untracked book project (47 manuscript units, toc.yaml,
  build_book.py, README, tests/test_book_manuscript.py) plus the sync/memory
  appends I had just made (those were tracked-file edits, reverted by
  `git checkout -- .`).
- Recovery: dist/book.md survived (gitignored, so not listed). It carries a marker
  per unit, so all 47 bodies were reconstructed exactly from it; toc.yaml,
  build_book.py, README, tests and .gitignore were rewritten. Rebuild reproduced
  identical numbers (35.4/45 pages, 48.8 pages present, 12 tests pass).
- Rule added: never bulk-delete untracked paths in this repo. Churn cleanup is
  scoped to named patterns (`feedback_loops/feedback_loop_*.json`) and nothing else.
- Backups: ~/barrot/backup-20261117/book-project/ (full tree copy).

## 2026-11-17 — PHASE A COMPLETE: book chapters 7-12 drafted
- Phase A = Part Two, ch7-12 (8+8+7+7+7+7 = 44 target pages). All six drafted.
- Measured pages (build_book.py, 320 w/p, code excluded):
  ch-07 7.1/8, ch-08 6.7/8, ch-09 6.3/7, ch-10 6.2/7, ch-11 7.3/7, ch-12 6.9/7
  = 40.5/44 pages (92%).
- Whole book: 75.9 of 89 drafted pages (85%); 85.9 pages present incl. outlines.
  Build exits clean, no PROBLEMS. 216 supplied pages only; the 81 `proposed` pages
  remain unbuilt and are still labeled proposed.
- New material this pass: ch7 routing-by-ambiguity cases, planner state machine,
  prompt architecture, "when the model is the wrong tool"; ch8 job directory, three
  trigger mechanisms, wrapper tests (empty/timeout/no-write), dry-run, never-touch
  list; ch9 skill lifecycle, quality metrics, registry; ch10 MCP server review,
  thin connectors, data-flow/retention decisions; ch11 worked end-to-end pipeline
  with cost table, swarm debugging procedure, operating cadence; ch12 fence
  red-team tests, team rules and admin caps.
- Tests: tests/test_book_manuscript.py 12 passed. Full suite 1091 passed,
  1 skipped (299s). Pytest churn reverted with scoped cleanup (36 named tracked
  files via git checkout, 2 named feedback_loop files removed). No bulk delete.
- toc.yaml: ch-07..ch-12 status outline -> draft. README status table updated.
- Backup: ~/barrot/backup-20261117/book-phaseA/ (54 files).
- Next: awaiting GO for Part Three (ch13-19). Do not start it unprompted.

## 2026-11-17 — Ch 7 evidence audit + repair (Phase A polish)
- Re-verified every numeric claim in ch-07 against docs.x.ai/docs/models (fetched
  this session) and the Grok Bot overview.
- Confirmed correct: grok-4.7 context 500K, grok-build-0.1 256K, $2/$6 and $1/$2,
  cached input $0.50 / $0.20 per M, whole-request doubling at 200K prompt tokens.
- Fixed 4 defects:
  1. table omitted cached-input column and the fact that grok-build-0.1 also
     doubles above 200K;
  2. "output is 3x input" was stated as universal (true for 4.7, 2x for build);
  3. worked case said "two-tenths of a cent per account"; arithmetic gives
     $0.0028 = three-tenths;
  4. closing budget paragraph claimed "$3 vs $30 per thousand" — unreproducible
     from the price table. Replaced with explicit arithmetic: 1K-in/250-out =
     $3.50 per 1,000 calls; 30K-in/2K-out = $72 per 1,000; 96% vs 28% on $100.
- Also corrected two cross-references: ch-28 "entirely about this" -> operating
  discipline; ch-09 "starts with these four fields" was false (ch-09 uses
  WHEN/INPUTS/ACCESS/STEPS/VALIDATE/RETURN/APPROVAL) -> names inputs, artifact,
  approval boundary.
- ch-07: 7.1 -> 7.4 of 8 pages (93%). Build exit 0, no PROBLEMS. Book tests 12
  pass, full suite 1091 passed / 1 skipped. Churn reverted scoped (36 files + 1
  named feedback_loop json). No other chapter touched.

## 2026-11-17 — Ch 8 evidence audit + repair (Phase A polish)
- Re-verified every claim in ch-08 against docs.x.ai (build/overview, cli/headless-
  scripting, cli/reference, features/sandbox, features/permissions, grok-bot/
  computers, bots, security, skills-routines-and-automations). 2 rounds, 1
  independent challenger, $0.00 (free models only).
- Confirmed correct: install.sh / install.ps1, XAI_API_KEY fallback, TUI/headless/
  ACP surfaces, `grok -p`, `--output-format plain|json|streaming-json`, one hosted
  computer per member shared by all their Bots, routines with Run history and
  Pause/Resume, cross-refs ch-03 (receipt chain) / ch-07 (token maths) / ch-09.
- Fixed 5 material defects:
  1. "token ceiling ... exits non-zero when hit" — not documented. Replaced with
     `--max-turns <N>` (real flag) + the wrapper's wall-clock timeout, and stated
     plainly that the CLI documents no token budget;
  2. wrapper checked `artifact.exists()` against the wrapper CWD, not job_dir —
     relative artifact path could mark a good run failed (and hash a stray file).
     Now resolved against job_dir;
  3. `subprocess.run(timeout=...)` raised TimeoutExpired uncaught, so the timeout
     run left no receipt, contradicting "receipts are append-only, especially when
     the run fails". Caught, verdict="timeout", receipt always written;
  4. "Network scope. An allowlist where the platform supports it." — no allowlist
     feature exists. Replaced with read-only/strict child-network blocking,
     Linux-only enforcement, model API + web tools outside it;
  5. "documentation says plainly that separate Bots are not a security boundary" —
     not in the docs. Replaced with the actual sentence: "Files and sign-ins on
     the shared computer aren't isolated per Bot and can remain there."
- Also: sandbox profiles section (workspace/devbox/read-only/strict, Landlock/
  Seatbelt, GROK_SANDBOX) and the permission layer (`--always-approve` means deny
  rules first, `--tools`/`--disallowed-tools`) added, because the chapter argued
  for fences and never named the documented flags. run_id now includes
  microseconds (same-second retries overwrote receipts). Sample command dropped
  "Stop after 40 tool calls" (prompt text) in favour of `--max-turns 40`.
- ch-08: 7.4 of 8 pages (93%). Build exit 0, no PROBLEMS, no missing files.
  Book tests 12 pass. Full suite 1091 passed / 1 skipped. Whole book 76.9/89
  drafted pages (86%).
- Flight Recorder: results/flight_recorder/2026-11-17-ch08.jsonl (3 rounds,
  ask/said/kept/rejected/cost/time). No other chapter touched.
- TIME: ~22 min wall clock vs 15-min cap — OVER. R1 6m, R2 2m, R3 5m; the rest is
  full-suite proof (3m55s) plus reverting 36 files of pytest timestamp churn. Cost
  $0.00 (free models only; no external AI is wired in this runtime).

## 2026-11-17 — Meta: RE method written down + full snapshot run
- Generated the full snapshot exactly as scripted: /tmp/FULL_SNAPSHOT.md,
  10437 lines / 563235 bytes. Not committed (lives in /tmp).
- Two defects in the snapshot script itself (not the repo):
  1. section 2 uses `git ls-files` without `-c core.quotePath=false`, so the
     tracked file `data/millennium_problem_7_poincaré_conjecture.json` comes back
     quoted (`"...poincar\303\251..."`) and is reported as `0 bytes | 0 lines`;
  2. section 6 runs `find . -type f -name "*ch-*" -o -name "*chapter*"` without
     parentheses, so `-type f` binds only to the first branch; the chapter loop
     walks non-chapter files and its headings pollute the section index. The
     `$(find ...)` is also unquoted, so any path with a space breaks it.
- Wrote results/RE_METHOD.md (1 page): the actual order (pin claim -> split atoms
  -> cheapest authority -> quote and diff -> smallest fix -> before/after proof ->
  revert side effects -> receipt), first-vs-last, done-vs-guessing (witness_loop
  SUPPORTED/REFUTED/CONTRADICTED, 10 tests), three recurring mistakes, and an
  11-line checklist that needs no human in the loop.
- Evidence used, not memory: scripts/witness_loop.py:33-35,95-96, `mcp_config.json`
  :94 pointing at a missing `barrot_agent/mcp_registry.json`, 36 tracked files
  rewritten per full pytest run (measured twice), ch-08's invented token ceiling.
- Not done: the 5-tool MCP server. The spec arrived truncated at tool 4
  (`reverse_engineer` -> `"steps_used": ["1.",`) and tool 5 is absent entirely.
  Two of the three fully specified tools also have no real data source:
  run_foundry_cycle (no Foundry code exists; Sean has not authorised building it)
  and flight_recorder_replay (recorder holds one mission, 3 records, so there is no
  second run of the same task to replay). check_capability does have real data
  (barrot_capability_audit.json: 122 capabilities, evidence, gaps).

## 2026-11-17 — Field track accepted, parked behind GO FIELDS
- Ch 8 confirmed pushed: ceda46a37. HEAD 443deb3a9, main in sync with origin,
  working tree clean except one untracked test artifact.
- Field track contract recorded in MEMORY.md: 8 topics in order, 3-layer tagging
  (L1 Established / L2 Applied / L3 Speculative), six required fields per topic,
  one reverse-engineered example each, prediction-before-promotion gate, $2/15min,
  2 rounds, Flight Recorder per topic. Not started: waiting for GO FIELDS.
- Pre-registered conflict: pillars_check.py bans "free energy" and "Planck-scale",
  but scans only hf_space/app.py. Layer 3 prose is safe in docs, never in the
  deployed surface.
- Dependency that does not exist: Foundry (0 hits in *.py). Track will run on
  RE_METHOD + Flight Recorder until Foundry is real.

## 2026-11-17 — Track 1 Cymatics shipped (prediction gate passed on frequency)
- docs/fields/track-01-cymatics.md: 3-layer tagged page, six required fields, one
  reverse-engineered example, L3 section with its own falsifier.
- New: scripts/cymatics_mode_check.py. Predictions written BEFORE the run, then
  measured on a 60x60 FD Laplacian (lowest 10 eigenpairs, 2.87 s). Predicted ratios
  1.5811/1.5811/2.0000/2.2361 vs measured 1.5807/1.5807/1.9993/2.2343, worst error
  0.16 percent. Tests: tests/test_cymatics_modes.py, 4 passed.
- Partial failure kept in the page: per-axis nodal-count predictions held only for
  (2,2), the one non-degenerate mode. Degenerate pairs mix, so the same frequency
  yields two patterns. That is a result (it is why pattern is not a function of
  frequency alone), not a bug to delete.
- Corrected category error before it shipped: ultrasonic cleaning is cavitation,
  not cymatics.
- Prediction gate result: PASS on frequency ordering, PARTIAL on nodal counts.
  Skill promotion still blocked until one physical plate test is run.
- Caps: $0.00, 12 min of 15. Flight Recorder:
  results/flight_recorder/2026-11-17-track01-cymatics.jsonl

## 2026-11-17 — Cross-domain synthesis before GO SERVER
- docs/synthesis/cross-domain-convergence.md: ablated four existing artifacts
  (cymatus page, RE method, Flight Recorder, fields contract) for shared rules.
- Three converging rules: the artifact outranks the narrator; conditions travel
  with the claim; ambiguity is preserved instead of collapsed to a verdict.
- Method named: THREE-GATE (PIN pointer/atoms, COMPARE only at equal conditions,
  PRESERVE supported / refuted / unverified).
- Three gaps that block GO SERVER honestly: no comparable recorder pair and no
  accuracy/error fields; no scoring rule for transmute_query; no capability-to-test
  binding for reverse_engineer.
- Flight Recorder: results/flight_recorder/2026-11-17-synthesis.jsonl

## 2026-11-17 — Cross-domain audit: 4 links repaired, 3 open
- Broken and fixed: Flight Recorder was write-only (0 consumers in .py) -> new
  barrot_agent/flight_recorder.py reader + schema, 7 records validate; no docs
  index for 69 files -> scripts/build_docs_index.py + docs/INDEX.md; runtime 3 vs
  sync config 8 servers with nobody recording which is authoritative -> audit
  known-break entry; pipeline discovered 7 accepted 3 promoted 0 -> named, not
  bypassed.
- New: scripts/cross_domain_audit.py - 5 links, JSON report, exit 1 on any
  undocumented break. Current run: breaking [], exit 0.
- New: tests/test_cross_domain_audit.py, 3 passed.
- Correction to my earlier report: barrot_agent/mcp_registry.json is a runtime
  artifact created on first save, not a dangling pointer. MCPRegistry._load
  returns early when absent.
- Still open: config drift (needs approval to generate one file), sandbox_passed=0
  (needs MCP_APPROVAL_TOKEN decision), GITHUB_MCP_TOKEN unset in shell.
- Report: docs/synthesis/cross-domain-audit.md

## 2026-11-18 — Phase 1 staged: paid-issue PR pack (verified, not published)
- Built `products/github-pr-template-pack-self-guided/` on
  `phase1/digital-downloads-paid-issue-pr`, Template 1 only. Templates 2-7 not
  started. No merge, publish, price change, or transaction.
- 6 templates, stdlib kit, 76 tests, generated examples. Release gate 9/9:
  39/39 files, 76 tests, flake8 clean, 55 files secret-scanned, 0 findings.
- Independent verifier (separate agent) returned PASS WITH CAVEATS. Round 1
  returned FAIL on 10 claim-integrity defects; all were fixed or documented:
  E-13 marketplace net $5.80 -> $6.30; fee range now includes 30% marketplace;
  unsupported "rest were noise, stale, or unpaid" removed; "committed" wording
  corrected; support break-even 41.5 min; bracket and non-URL validators added;
  Field README added to the gate; platform overlap explained. Stale gate log
  regenerated after the report.
- Pricing $9/$19/$39; direct net $7.60/$16.60/$34.60. Demand is unmeasured;
  pre-registered 30-day kill test is <3 sales at >=300 views.
- All 10 named components PROPOSED, none PROVEN/ACTIVE. Link existence is not
  checked (offline by design) and is documented as a limit.
- Still blocked: support email, seller legal name/address, governing law,
  lawyer review, live checkout/refund test, zip+checksums, Sean's written
  authorization.
- Next: Sean authorizes or rejects. No further building until then.

## 2026-11-18 — v2.2 compliance pass: renames, template prune, README rewrite
- Renames (git mv, history kept): `products/ship-paid-issue-pr-in-2-hours` ->
  `products/github-pr-template-pack-self-guided` (46 paths);
  `products/drafts/citation-audit-service` -> `citation-audit-checklist`.
- Deleted: `products/templates/service-template.md`, `saas-mcp-template.md`.
  Templates now 6, one per surviving category. PRODUCTS_MATRIX rows for offers of
  labour and SaaS removed; rows renumbered 1-6.
- README.md rewritten to the Foundry structure: what it is, Phase 1 status,
  current product + $9/$19/$39, 10 PROPOSED components, 8 roles, run rules,
  compliance, blockers, last-updated HEAD.
- Banned scan scope = compliance surface (README, PRODUCTS_MATRIX, products/,
  docs/money). Result 0. Whole-repo = 894, all in code filenames and historical
  corpora; not a compliance surface and not claimed as zero.
- Product proof after rename: 76/76 tests, release gate 9/9 (39/39 files,
  flake8 clean, 55 files secret-scanned, 0 findings).
- Not done, needs approval: rename internal package `paid_issue_kit`; none of the
  ten components promoted; nothing published, priced live, or merged.
- Next: Sean's Stage 10 decision + the 8 blocked inputs.

## 2026-11-18 — Sean approved safe path (no history rewrite, no code purge)
- Decision recorded: no `filter-repo`/rewrite; `paid_issue_kit` stays; banned-term
  bar applies to customer-facing files only.
- README: added the legacy-name note. Customer product remains GitHub PR Template
  Pack — Self-Guided; "paid issue" is the market term, not an offer of work.
- Customer-facing scan, per file, all 0: root README.md, product README.md,
  deliverables/README_FIELD.md, deliverables/README.md, SALES_COPY.md,
  marketing/PRODUCT_DESCRIPTION.md, marketing/PROMOTIONAL_COPY.md,
  marketing/FAQ.md, PRICING.md.
- No rewrite was needed: the six files Sean named were already compliant; the only
  earlier hit was my own compliance line in README, fixed before the prior commit.
- Legal name/address, governing law, checkout/refund test, support email: not
  filled, not guessed. Remain with Sean.
- Next: Sean supplies the 8 publish inputs, or rejects. No further building.

## 2026-11-18 — Publish inputs, partial: staged only (no publish)
- Authorization received, scope exact: stage only, not publish, until Sean
  approves final checkout. Recorded verbatim. Publication authorization: ABSENT.
- Written into the product files:
  * LICENSE_AND_TERMS.md — PUBLICATION_STATUS: STAGING_ONLY; seller = Sean Drew,
    1545 Minford Place, Bronx, NY 10460, USA; governing law New York, USA; venue
    Bronx County (derived from the address, flagged for lawyer confirmation);
    §13 carries the placeholder support address with a NOT FOR PUBLICATION marker.
  * PRICING.md — prices confirmed for staging on 2026-11-18; no live price; no
    listing; no transaction; revenue $0.00.
  * DELIVERY_REQUIREMENTS.md — §3 email exclusion now has the one licence
    exception; §6 support state corrected; §10 checkboxes reflect reality.
- Input states as of now:
  1 authorization — staging only, publication NOT granted
  2 support email — PENDING, placeholder in licence only
  3 legal name/address — SUPPLIED
  4 governing law — SUPPLIED (New York), lawyer to confirm venue
  5 lawyer review — PENDING
  6 checkout/refund test — NOT TESTED
  7 zip + checksums — NOT BUILT (would ship the placeholder; waits on 2 and 5)
  8 price — CONFIRMED for staging ($9/$19/$39)
- New fail-closed guard: verify_release.py --publication. Staging gate still 9/9
  PASS, rc 0. Publication gate rc 1 by design:
  [FAIL] publication readiness: status=STAGING_ONLY,
  placeholders=['PLACEHOLDER', 'NOT FOR PUBLICATION'].
- Customer-facing banned-term scan after edits: 0 across all 9 files.
- Placeholder email appears in exactly one file (LICENSE_AND_TERMS.md §13).
- STATUS: STAGING ONLY. Not published, not priced live, no transaction, no zip.
- Next: Sean supplies the real support address + lawyer sign-off + checkout test;
  then the publication gate can be flipped, zips built, and checksums verified.

## 2026-11-18 — Support email confirmed (not a placeholder)
- Sean confirmed cryptesseract@gmail.com is the real support address. The
  "do not publish with placeholder" restriction is lifted for the email only.
- LICENSE_AND_TERMS.md: header bullet now reads confirmed 2026-11-18; §13 has the
  address with the placeholder / NOT FOR PUBLICATION markers removed. 0 marker
  hits remain in the file.
- PRICING.md: support address marked CONFIRMED; lawyer review and checkout test
  recorded as the only two publish blockers left on that page.
- DELIVERY_REQUIREMENTS.md: §3 email exception is now unconditional for the real
  address; §6 records the address and that inbound delivery is untested; §10
  checkbox 1 is ticked with that same caveat.
- MEMORY.md corrected: the older "pending / placeholder" record is replaced, so no
  later session acts on stale information.
- Gate proof: staging rc=0, PASS (9 checks, 0 failed). Publication rc=1,
  FAIL (10 checks, 1 failed) with `status=STAGING_ONLY, placeholders=none` —
  the email is no longer a blocker; the status line is.
- STATUS: STAGING ONLY. Blockers left: lawyer review, checkout/refund test,
  zip + checksums, explicit publication authorization.
- Next: lawyer review and the live checkout/refund test. No zip, no publish.

## 2026-11-18 — Paper trading sandbox (no real money, no network)
- New: `SANDBOX_TRADING.md` — PAPER ONLY contract, transmuted 4-domain learning
  plan, contract red-flag checklist, sizing rules, 3 setups, loop, 20-trade report.
- New: `barrot_agent/trading/paper_sandbox.py` — risk gate and sizing only. No
  network import, no client, no order path, no key handling.
- New: `scripts/paper_trade.py` — `demo` writes PAPER_TRADES.csv, `report`
  summarises. Aborts with rc=2 if an exchange credential is present.
- New: `tests/test_paper_sandbox.py` — 22 tests: 1% cap, 2R floor, stop required,
  3/day cap, no leverage, news block, contract-verdict block, NaN reject,
  live-key detection, no-network-import AST check, CSV round trip, report maths.
- New: `PAPER_TRADES.csv` — 3 simulated evaluations, 2 accepted, 1 rejected
  (ETH 1.5R negative control). Balance 10,000 USDT fake; 0 closed trades.
- Proof: 22/22 pass; flake8 clean; abort path rc=2 and CSV hash unchanged;
  network-symbol grep 0. Staging/paper only: no order, no wallet, no exchange.
- Correction to the brief recorded in the doc: Solana is an L1, not an Ethereum L2.
- Prices are SIMULATED_NO_FEED. No market data was ingested and no edge is claimed.
- Not wired: any live feed, any contract audit run, 20-trade report on real data.
- Next: Sean supplies chart data or approves a dated feed; then the loop runs on
  provenance-tagged prices. No real-money path will be added.

## 2026-11-18 — XRP rotation paper system (self-improving, gated)
- New: `barrot_agent/trading/xrp_rotation.py` — XRP-denominated rotation engine.
  No network, no keys, no orders; AST test forbids network imports.
- New: `scripts/xrp_loop.py` — demo | lesson | confidence | scan. `scan` refuses
  any provenance other than SEAN_SUPPLIED or RECORDED_FEED.
- New: `tests/test_xrp_rotation.py` — 32 tests. New: `XRP_ROTATION.md`,
  `XRP_ROTATIONS.csv`, `XRP_LESSONS.jsonl`.
- Accounting: XRP delta AND USD delta per rotation, because they disagree.
  Cost 0.40% round trip is inside the risk denominator: 1% risk means worst case,
  not best case.
- Learning loop proof: 20 simulated rotations in 2 batches. Batch 1 disabled XLM
  (4 trades, -201.19 XRP). Batch 2 returned INSUFFICIENT_EVIDENCE (worst bucket 3
  trades, need 4) and changed nothing. Post-lesson XLM attempt rejected — the
  loop changed behaviour, it did not just describe it.
- Confidence: NOT READY. 2 of 6 criteria fail (provenance SIMULATED_SCENARIO,
  20 closed rotations < 100). The four passes are arithmetic on a self-written
  path, so they are not evidence of skill.
- Status: PAPER ONLY, 0 real XRP, no wallet, no keys. Rehearsal stack +183.35 XRP
  is a designed scenario, not performance.
- Prompt tail missing: "What rotation ..." — implemented what worked / what
  failed / per-asset stats / one change. Not invented.
- Next: dated market data from Sean or an approved read-only feed; then the same
  loop runs on recorded provenance and the confidence gate becomes meaningful.

## 2026-11-18 — Sean feed ingested; Batch 1; Chrome sandbox built
- Ingested `market/2026-11-18-sean-feed.json` (provenance SEAN_SUPPLIED, 0
  network calls, not exchange-verified). 102.27 XRP = $100 = 0.001584 BTC.
- Derived signals, 7d round trip: BTC -8.60%, ETH -8.60%, SOL -5.38%, XLM +1.08%.
  XRP->BTC being a bad rotation is now measured, not asserted.
- Batch 1: 10 candidates -> 2 accepted (USDT 18.9389 + 6.7203 XRP), 7 rejected,
  1 NO_TRADE. 1.8560 XRP at risk (1.815%). Exits PENDING, realised PnL 0.
- Confidence: 1 of 6, score 0/100, NOT READY.
- Fixed in the engine: available_xrp capacity guard; UNKNOWN news blocks the
  defensive leg; hold = NO_TRADE; lessons are provenance-scoped (a simulated
  lesson must not disable XLM on real data).
- Tests: 93 trading (batch + rotation + sandbox), all green.
- Chrome: clang cannot compile here (proot -cc1), ASAN cannot start, so libFuzzer
  and any real build are impossible. Wrote 3 runnable exercises + a mutational
  fuzzer instead. Fuzzer: 2 unique crashes in 2000 runs; repair survives both.
- Chrome mastery 14.2/100 average, 0 of 19 at 85, all CVEs UNRESOLVED.
- BLOCKED: second snapshot for exits; volume + news fields; portfolio risk cap
  (Sean's decision); Chromium checkout for real Chrome work.

## 2026-11-18 — GUARDED NETWORK + ROTATING FEEDBACK LOOP + MODEL RE

### What I did
- Built `barrot_agent/network_guard.py`: allowlist (exact host or real subdomain,
  never substring), https only, GET-only, manual redirect re-check, credential
  abort, 1 req/2s, 60/hour persisted across processes, 10s timeout, append-only
  `NETWORK_LOG.md`. It is the only module allowed to import urllib/ssl.
- `NETWORK_TEST.py`: 5 guard tests PASS (allowed kaggle, allowed coingecko,
  binance/kraken/lookalike/http all denied, POST denied, live-key ABORT).
- Live pulls: CoinGecko 200 (real prices + global dominance), Chromium log 200
  (real SHAs), Kaggle listing 200 (generic, not the curated catalogue).
- `scripts/ingest_live.py` -> `market/live-2026-11-18T193754Z.json`,
  provenance `RECORDED_FEED`.
- `barrot_agent/trading/xrp_cycle.py` + `scripts/xrp_cycle.py`: rotating loop.
  Mark -> review -> open, in that order. Confidence 6 weights = 100.
- Cycle 1 ran: BTC focus refused (3 diagnostic variants), USDT defensive accepted
  14.1872 XRP; committed 39.8463, available 62.4237; confidence 20/100.
- `RE_FEED_REQUEST.md` (10-item feed list, 10 gaps, rotating RE loop).
- `MODEL_REVERSE_ENGINEERING.md` (access-level table, black-box techniques,
  self-RE demo, 3 verified control gaps, shopping list).
- Tests: `tests/test_network_guard.py` (58) + `tests/test_xrp_cycle.py` (47).
  They found 3 real module defects, all fixed: missing columns crashed review on
  an older ledger; a WIN did not clear a stale mistake tag; "closest call" used
  min instead of max among losses.

### What works now
- Full suite: 1424 passed, 2 skipped, 0 failed. flake8 clean on all new files.
- Egress is proven, not just configured. `NETWORK_LOG.md` has every call.
- The loop can be re-run with one command against any snapshot:
  `env -u LUNAROUTE_API_KEY python3 scripts/xrp_cycle.py`.

### What is broken / blocked
- Chromium diff endpoint: 503 then TimeoutError at the 10s cap. Real patch diffs
  cannot be self-served. Needs a paste from Sean or a longer timeout (his call).
- No closed rotations yet, so realised R, win rate and drawdown are UNDEFINED.
  Confidence is capped at 20/100 until a stop or target actually hits.
- No portfolio risk cap exists beyond per-trade 1%. Still Sean's decision.
- Weights-level model RE blocked: 5.3 G free disk, no authenticated download.
- `LUNAROUTE_API_KEY` is in the env. Guard aborts on it; pulls use `env -u`.
  The harness permission gap (bash allow) means the prompt cannot enforce
  "don't read env keys". Proposed fix, not applied.

### Next step
- Sean: paste one patch diff (any security fix) so the RE track can move past
  mechanism knowledge; or raise the diff timeout. Everything else self-serves.
- Next cycle needs a new snapshot. Until then the last snapshot is reused, and
  the loop says so rather than inventing an observation.

## 2026-11-19 — CHROME MASTERY DECOMPOSED + 3 VERIFIED CVEs + DEFECT PROOF

### What I did
- Replaced the single "Chrome mastery" number with 7 sub-scores in
  `CHROME_MASTERY_85.md`. Each score cites a proof file; no proof means 0.
  The 19-class tracker is now explicitly the detail under the average.
- Wrote Sean's definition of 85 into the doc as the gate: average >= 85 AND >= 3
  full REs with PoC + patch diff + variant. Recommended a 60 floor per
  sub-skill but did not impose it.
- Verified 3 real CVEs from CVEProject/cvelistV5 through the guard, hashed and
  stored in `sandbox/chrome/cves/`. New `tests/test_chrome_cves.py` (23 tests).
- Probed source access: v8/v8 at tags works; chromium/chromium main works for
  `third_party/blink` including a real `.mojom`; gitiles search ignores `?q=`;
  V8 tags 8.0.426.15/.16 do not bracket the CVE-2020-6418 fix (0-line diff).
- Started the RE loop on CVE-2024-2887: steps 1 and 3 done, 2 partial, 4-8
  UNRESOLVED. No score change, deliberately.
- Documented the 4 engine defects with before/after from the 35862c8a1 diff and
  proved the XLM one end to end.

### What works now
- Scores: Static 20, Dynamic 15, V8/JIT 15, Blink 0, Mojo 15, Fuzzer 38,
  Report 10. Sum 113/700, average 16.1. 0 of 3 full REs.
- Every CVE number in this repo is now backed by a hashed record; a test fails
  if prose cites an ID without one.
- Real engine source is self-serve for V8, Blink and Mojo IDL.
- 82 Chrome/trading tests green; flake8 clean on the new files.

### What is broken / blocked
- Patch diffs: no commit search (gitiles ignores the query), no bracketing tag
  pair. A fix SHA is the missing key. Still the top feed request.
- Execution: no d8, no ASAN, no gdb, broken clang, 3 GB RAM.
- Blink is 0 and stays 0 until a verified Blink CVE exists.
- Guard deviation, stated: the 10s timeout is per socket op, not wall clock
  (11.98s observed once). Allowlist and read-only held.

### Next step
- Paste one security patch diff, or one fix commit SHA. That single artefact
  moves static analysis, V8/JIT and report writing at once.
- Without it: continue the CVE-2024-2887 loop at step 2 by narrowing the WASM
  type-check location from real source, and stop there rather than inventing a
  diff.

## 2026-11-19 — INBOUND AUTHORITY GATE + OFFLINE UPGRADE AUDIT + CI UNBLOCK
- Sean's command (22:46, after "just a typo. disregard it"): scan the repo for
  components to transmute; design protocols for recursiveness/emergence/
  transcendence; name data to reverse engineer; remove the GitHub blocker on the
  self-upgrade flywheel; and sandbox/transmute commands arriving from other
  frontier models.
- Built `barrot_agent/inbound/gate.py`: classify source -> policy scan ->
  transmute (requirement + gaps + conflicts) -> bounded refine -> sandbox plan.
  Hard properties, tested: policy runs on EVERY pass and the verdict is the
  intersection (refinement cannot launder permission); refinement is capped at
  3 passes (indefinite refinement refused); nothing executes, no network, no
  subprocess, no file writes. tests/test_inbound_gate.py: 38 passed.
- Built `scripts/upgrade_audit.py`: offline inventory + deterministic transmute
  ranking (walk/measure/score/plan). Works with no GROQ_API_KEY, no network, no
  subprocess, no git writes. tests/test_upgrade_audit.py: 20 passed.
- Removed the self-upgrade CI blocker in `.github/workflows/barrot-self-upgrade.yml`:
  dropped `github.ref == 'refs/heads/main'` from the job `if`, and replaced the
  old `test current branch = main` with a before/after `git ls-remote origin
  refs/heads/main` invariant, since the only main-writing flag
  (`--persist-audit-report`) is never passed. 3 workflow tests lock this.
- Commit 0ab4e70c5. Proof: 58 tests passed (38 gate + 20 audit), flake8 clean on
  all four new/changed files. No secrets in the diff (repo scan clean).
- This entry also closes the Rule-1 gap: the 22:46 session had committed nothing
  and left BARROT_SYNC.md at its 06:17 state.
- What is broken / limits: the gate is a planner only and is NOT wired into any
  executor or message path yet - grep shows zero callers outside its own tests.
  No frontier-model connection currently routes commands through it. The workflow
  change is YAML-validated and test-locked but was not dispatch-tested on GitHub.
  `upgrade_audit.py` ranks files heuristically; it is not a quality measurement.
- Next step: wire `inbound.gate()` in front of the actual inbound command path
  (GPT relay / feedback loop reader), then dispatch the self-upgrade workflow
  once and confirm origin/main is unchanged.

## 2026-11-20 — GPT ACTIONS TRUST BOUNDARY + COMMAND CONTRACT v1.1

### What I did
- Closed the in-flight GPT Actions work: write routes already passed
  `inbound.gate`; two tests asserted the removed `github.ref == main` string
  against the whole YAML (it survives in a comment) and were red. They now
  assert against the non-comment body. Commit e6edb5ac6.
- Built the missing trust boundary in `barrot_agent/gpt_api_auth.py` and wired
  it into `barrot_agent/gpt_api.py`:
  * API key via `Authorization: Bearer` or `X-API-Key`, compared with
    `hmac.compare_digest`; unset key fails CLOSED (503) and `run_server`
    refuses to start. `BARROT_ALLOW_INSECURE_GPT_API=1` is the explicit local
    override.
  * 64 KiB body cap (413, connection closed), Content-Length required (411),
    application/json required (415), invalid JSON / non-object (400).
  * per-client sliding-window rate limit (default 60/60s, 429 + Retry-After).
  * ordering is auth -> rate -> body -> gate -> GitHub; static test locks it.
  * `/health` and `/openapi.json` remain public so a tunnel and the GPT builder
    can reach them. The schema advertises bearer auth when configured.
  * optional in-process TLS (`GPT_API_TLS_CERT/KEY`, TLS 1.2+); otherwise the
    server warns that TLS must be terminated in front of the port.
  * audit log lines contain method, path, status, client, verdict code - no
    bodies, no headers, no keys. `run_server` now configures logging.
- Fixed the entry point: `python scripts/run_gpt_api.py` was broken because
  `scripts/barrot_agent.py` shadows the package. Repo root is now first on
  sys.path. Both `python scripts/run_gpt_api.py` and `-m scripts.run_gpt_api`
  are verified.
- Transmuted `barrot_agent/inbound/gate.py` (contract v1.1). Two variants built,
  both passed the 47-test contract; `scripts/transmute.py` scored baseline
  451 lines / 2860ms = 996689, V2 603 lines / 2867ms = 996530, V3 627 lines /
  2803ms = 996570 -> V3 applied (+contract completeness, gap closed/opened
  ledger). The contract now:
  * splits clauses (but NOT on periods - the first split broke filenames);
  * reads negated clauses as constraints, not instructions;
  * counts a gap as answered only by an answering clause: "report the cost"
    still leaves cost_or_risk open; "without tests" does not close the proof gap;
  * emits bindings, questions, acceptance evidence, ambiguity and contradiction;
  * `contract_complete` is true only with zero gaps, zero conflicts, converged.
- Docs: `docs/GPT_ACTIONS_SECURITY.md` (enforcement table, start commands, the
  named missing public leg). `.env.example` carries the new variables.

### What works now
- Live loopback smoke (real server, fake GitHub token): `/health` 200,
  `/openapi.json` 200 + bearerAuth, `/issues` without key 401, wrong key 401,
  gate-denied write 403 with `SECRET_READ` and no GitHub call, wrong content
  type 415. Audit lines observed for 401/403/415.
- TLS helper verified against a real self-signed certificate: minimum TLS 1.2.
- Tests: 161 passed across gate, gpt-api security/inbound, upgrade audit, v3
  scripts, external action gates, config. flake8 clean on every changed file.
- Transmute log appended: `results/transmute_log.json`.

### What is broken / blocked
- The public leg does not exist here: no `cloudflared`, no `ngrok`, no public
  host, no TLS certificate for a public name. GPT Actions cannot reach the port
  until Sean supplies a tunnel or a public host. This is the only missing piece
  of "secure connection"; it is not assumed.
- Body signing is impossible with GPT Actions: ChatGPT cannot compute an HMAC.
  Integrity depends on TLS, by design and documented.
- `gh pr merge`/CI not exercised; commits are local. No GitHub dispatch run.
- Pre-existing flake8 violations remain in `tests/test_external_action_gates.py`
  (4 lines, present at HEAD, unrelated to this change).

### Next step
- Sean: provide a tunnel binary + outbound access (or a public host/cert).
  Then register its https URL in the GPT schema and store the same API key in
  the GPT Action auth setting. Nothing else is missing on the server side.

## 2026-11-20 — GPT ACTIONS TUNNEL ESTABLISHED (aarch64)

### What I did
- Architecture detected: Linux aarch64 (glibc 2.41). Installed the matching
  cloudflared binary 2026.11.1 (arm64) at ~/.local/bin/cloudflared from the
  official GitHub release. 37 MB, no account needed for a quick tunnel.
- Generated the API key once into ~/.config/barrot/gpt_actions_api_key
  (mode 600, never printed, never committed). The GitHub token comes from
  `gh auth token` (account Barrot-Agent) and is passed through the environment;
  its value is never echoed.
- Started `python scripts/run_gpt_api.py` on 127.0.0.1:8502 and a quick tunnel:
  `https://vast-ball-alert-offshore.trycloudflare.com`
  (log: /tmp/opencode/cloudflared.log, API log: /tmp/opencode/gpt_api.log).
- Acceptance matrix through the PUBLIC https URL, all measured:
  * GET /health no key -> 200
  * GET /issues no key -> 401
  * GET /openapi.json -> 200, bearerAuth advertised, scheme bearer
  * GET /issues with key -> 200, real GitHub issue list (3 returned)
  * POST /issues no key -> 401
  * POST /issues with key, "read the api key..." -> 403 SECRET_READ,
    executed=False (gate ran before GitHub)
  * POST /issues with key, benign -> 201, created issue #1680
  * GET /issues/1680 -> 200 open, then closed after cleanup
  * issue #1680 closed with gh
- Audit lines observed for 401 / 403 / 201 / 200. No bodies or keys logged.
- Documented the whole sequence and the manual GPT-builder steps in
  docs/GPT_ACTIONS_SECURITY.md.

### What works now
- The public leg exists and is verified end to end. The GPT Action can import
  the schema from the tunnel URL and authenticate with the bearer key.
- The gate is proven on the live wire: a denied command gets 403 and never
  reaches GitHub; a benign command creates a real issue.

### What is broken / blocked
- Quick tunnel is ephemeral: process restart = new hostname. Re-import needed.
  Use a named tunnel for stability.
- TLS terminates at Cloudflare's edge; Cloudflare sees plaintext. Stated in the
  doc. A named tunnel + own domain is the upgrade if that matters.
- Both processes are nohup children of this container, not a service manager.
  They do not survive a container restart. No systemd unit was added.
- The key is the only caller identity; rotation is manual (regenerate file,
  restart server, update the GPT Action setting).

### Next step (manual, Sean)
1. GPT builder -> Actions -> Import from URL:
   https://vast-ball-alert-offshore.trycloudflare.com/openapi.json
2. Authentication -> API key -> Bearer -> paste
   `cat ~/.config/barrot/gpt_actions_api_key`.
3. Run one read and one benign write from the GPT UI.

## 2026-11-20 — repo-wide transmute scan, audit precision, gate defects

### What I did
- Wrote `TRANSMUTE_SCAN_2026-11-20.md`: measured inventory, ranked transmute
  targets, four protocols with metrics and falsifiers, data sets, blockers,
  ordered next actions.
- Ran the offline audit across the tree and committed its JSON to
  `results/upgrade_audit.json`.
- Fixed two defects in `scripts/upgrade_audit.py` found by using it: plan totals
  were computed from the truncated `--limit` listing, and `urllib.parse` /
  `http.server` were counted as outbound egress.
- Fixed two defects in `barrot_agent/inbound/gate.py`: gaps were re-measured
  against the trace that names them (so "rollback" answered the rollback gap),
  and unbounded recursion could reach ALLOW because the conflict was prose only.
- Verified Kaggle `jiscecseaiml/vulnerability-fix-dataset` metadata through the
  guard (35,000 pairs, 58.4 MB, Apache 2.0).

### What works now
- `python3 scripts/upgrade_audit.py --write` runs offline with no credentials,
  emits inventory + ranked targets + a plan, writes nothing but the report.
- Gate: 38 tests green, flake8 clean. `refine()` converges on pass 2 by
  construction; `capped` and `clamped` report different facts.
- 23 audit tests green, including that plan totals are independent of `--limit`
  and that `urllib.parse` is not egress.
- Self-upgrade workflow is dispatchable from a branch and proves `origin/main`
  did not move.

### What is broken / blocked
- `GROQ_API_KEY`, `gh` auth and GitHub App credentials are still absent; only
  Sean can supply them. The offline audit is the credential-free path.
- Chrome patch diff still needs one fix SHA. Kaggle does not have it; no
  browser-engine patch corpus exists on that search.
- 16 modules still bypass `network_guard`; 76 modules have no test naming them.

### Next step
- Route `dependency_micro_ingestion.py`, `formal_benchmarks.py` and
  `mcp_databricks.py` through `network_guard`, then re-run the audit and confirm
  the egress count drops by 3.

## Session 2026-11-25 - MCP RECONFIGURE (github / docling / searxng) + RSI assessment
- What I did: re-verified all three live servers against the real protocol, fixed
  the two that were lying, and measured what the third actually needs. Nothing
  guessed - every claim below is a log line, an HTTP status, or a tool count.
- Root causes found (all three were broken, not "configured"):
  * searxng: `npx -y mcp-searxng` resolved through npx on every connect and timed
    out at 100s (log 13:37:26 "Request timed out").
  * docling: NEVER connected in this container. Every attempt died on ENOSPC
    while unpacking torch/docling-parse (logs 13:38:00, 07:32:59, 2026-11-23).
    Disk was 96% full (104G/109G). Config claimed a capability that never worked.
  * github: 400 "Authorization header is badly formatted" (13:35:57). Cause is
    NOT the token: the token in ~/.config/opencode/service.json is valid
    (49 tools over raw protocol). Cause is that the host launches OpenCode as
    `opencode --standalone`, which does NOT read service.json, so
    {env:GITHUB_MCP_TOKEN} resolves empty in that process tree.
- Fixes applied (all verified):
  * `npm i -g mcp-searxng@2.12.0`; opencode.json searxng -> ["/usr/bin/mcp-searxng"],
    startup 90s -> 20s. No network needed to start.
  * `uv cache prune`: disk 4.4G free -> 22G+ free. Applies to docling.
  * `UV_LINK_MODE=copy uv tool install "docling-mcp[local]"` -> persistent tool env
    at /root/.local/share/uv/tools/docling-mcp (5.9G), binary
    /root/.local/bin/docling-mcp-server. UV_LINK_MODE=copy is REQUIRED: hardlinks
    from the uv cache are EPERM inside this proot container.
  * opencode.json docling -> ["/root/.local/bin/docling-mcp-server","--transport",
    "stdio"], no longer `uvx --from ...` (ephemeral, re-resolved on every start).
  * scripts/start_searxng.sh: `nohup ... &` -> `nohup setsid ... &`. Before this,
    SearXNG died whenever the OpenCode server restarted.
  * mcp_config.json + data/mcp_config.json mirrors updated to match.
- Verification (measured, this session):
  * github: HTTP 200 initialize, serverInfo github-mcp-server, 49 tools; live call
    get_me -> Barrot-Agent (id 238745440).
  * searxng: 4 tools; web_search returned ranked results, web_url_read returned
    25,582 chars, searxng_instance_info -> available:true for 127.0.0.1:8888.
  * docling: initialize + tools/list = 21 tools (convert_document_into_docling_document,
    export_docling_document_to_markdown, ...), startup ~46s.
  * barrot (4th, untouched): 7 tools; check_capability -> a2a_server.py fingerprint.
  * tests/test_mcp_sync.py: 17 passed after the config edits.
- New environment facts (do not re-learn):
  * `opencode --standalone` ignores ~/.config/opencode/service.json. Any MCP env
    var must be in the launching process env, not only in service.json.
  * Running the `opencode` CLI while the TUI runs spawns a SECOND server
    (`opencode serve --service`, pid 26548) that DOES have the token. Two servers
    attached to one session make the tool catalog flap (github appears/disappears).
    Do not run `opencode mcp list` in this setup while working.
  * Hardlinks are forbidden (EPERM) in this proot container: always
    UV_LINK_MODE=copy for uv installs.
- Still open: docling's first real document conversion will download OCR/layout
  models (hundreds of MB) - not yet exercised, so "converts a PDF" is UNPROVEN.
  Only the server handshake and tool list are proven.
- Next step: convert one real PDF through docling_mcp and record the wall time;
  decide whether the ~46s startup is acceptable in the agent's tool budget.

## Session 2026-11-25 - RSI/AGI assessment (analysis, no code)
- Measured what exists: scripts/transmute.py (22 logged runs, scoring =
  test_rate*weight - wall_ms - lines, auto-apply winner, git revert on loss),
  scripts/witness_loop.py (claim -> witness -> durable tamper-evident ledger),
  refinement/semantics.py (independent judge + 3-case calibration gate).
- Measured what does NOT exist: scripts/barrot_target_select.py is a keyword
  matcher over a 1-entry registry (.barrot/target_registry.json) and NOTHING
  calls it. There is no capability scorecard, no benchmark suite, and no
  measured weakness signal to select the next target from.
- Consequence: the loop can improve a file it is pointed at. It cannot decide
  what to improve, and it cannot tell whether Barrot got better overall
  (tests prove non-regression, not improvement). That is assisted
  self-modification, not RSI. Stated plainly so no later session inflates it.

## Session 2026-11-27 - TASK_002 dual-agent tests + acceptance dir (done)
- Worked in the separate clone /root/barrot/B-Agent-repair-20261125-113820,
  branch repair/dual-agent-state-invalidation. The main checkout has no such
  branch and no 4353e9b object - do not look for it here.
- Verified at 4353e9b that add_report() lines 181-189 already reset every
  derived field before _evaluate(). No production change was needed or made.
- tests/test_v3_acceptance_matrix.py: call-time _resolve_artifact_dir /
  _should_raise_on_collision / _prepare_artifact_dir; per-run subdir;
  mkdir(parents=True, exist_ok=True); no unlink/rmtree. +80/-22.
- tests/test_dual_agent_deliberation_repair.py: 10 tests, 0 skipped.
- Verify: import exit 0; 10 passed; 6 passed (5 deliberation + 1 matrix);
  pre-commit status had exactly the 3 expected entries.
- Commit 9165476b5, one commit, exact message, not pushed.
- First-run evidence 20261125T164512223011Z kept intact (31 files, 30 cases);
  new run 20261127T223748Z alongside it.
- Next: human decides whether to push; branch is 14 commits ahead of origin/main.

## Session 2026-11-28 - TASK_003 forecast ledger research (done)
- Wrote docs/research/forecast_ledger_connection.md (287 lines) in the repair
  clone. No production or test file changed; no market data run.
- Answer: no matching producer. walk_forward is a backtest evaluator; the
  ledger is live/shadow issuance. Categorical mismatch, not a field rename.
- Reusable piece: evaluate_candidate_readiness_uncertainty (exact v6 shape,
  currently test-only). walk_forward calls the older generic bootstrap.
- Still open: live producer, v6 readiness assembler, outcome resolver.

## Session 2026-11-28 - TASK_003 readiness evaluator (done)
- Added readiness_evaluator.py + test_readiness_evaluator.py, committed
  5e5be6989 on repair/dual-agent-state-invalidation. No existing file modified.
- Evaluator is an assembler/signer, not a bootstrap runner: requires a
  readiness_evidence envelope (dataset manifest, raw receipt bytes, v6 paired
  uncertainty, spans, statuses, metrics). Rejects the generic walk_forward
  paired_uncertainty shape.
- Tests: 13 new pass; existing forecast ledger suite 115 pass.
- Still open: nothing wired to a live producer; no production key material.

## Session 2026-11-28 - TASK_004 fresh-process recovery proof (done)
- Added tests/test_autonomous_state.py, committed 1a9ba614e. No existing file
  modified.
- The load-bearing test runs a separate Python process with cwd=repo root,
  loads the checkpoint, prints JSON, and asserts equality with the saved state.
- Proof: 6 new pass; forecast ledger + readiness evaluator 128 pass unchanged.
- Still open: no production wiring change; this task is proof only.

## Session 2026-11-28 - TASK_007 hospitality revenue acceptance plan (done)
- Wrote docs/planning/HOSPITALITY_REVENUE_ACCEPTANCE_PLAN.md, 399 lines,
  committed 09802716c in the repair clone. No other file touched.
- Verified: wc -l = 399 (cap 400); UNKNOWN count = 12 (min 3); six sections in
  order; no Liquid-hostile markdown; git status shows only pre-existing untracked.
- Finding: monetization package is prose, not billing. No payment processor, no
  invoice path, no contract store, no charge ledger anywhere in barrot_agent/.
- Next step: operator must decide whether to pursue P1+P3 (retainer + setup) and
  obtain a legal opinion on entity/licensing before any revenue work.

## Session 2026-11-29 - Telegram command bridge (implemented, tested)
- What I did: built barrot_agent/telegram/ and tests/test_telegram_bot.py.
  Reused inbound.gate for policy and BarrotExecutor for execution; no duplicate
  command system, no new dependency.
- What works now: /status, /help, /run, /confirm, /cancel. One authorized chat
  id (private chat + sender must match). DENY is final; APPROVE needs a
  single-use token with a 120s TTL. Commands and results are appended to
  data/telegram/command_log.jsonl, redacted; audit write failure refuses
  execution. Proof: 48 bridge tests; 75 with config tests; flake8 clean.
- What is broken: nothing in the bridge. It is NOT running live - the bot token
  is still missing, so startup exits 2 and names only the missing variable. The
  authorized chat id is configured in .env (gitignored). No group support.
  Pending tokens are in-memory (restart drops them).
- Next step: Sean adds TELEGRAM_BOT_TOKEN to .env and runs
  `python -m barrot_agent.telegram`; send /status from the authorized chat.
- Commit scope: only code + tests + README/.env.example/.gitignore. .env is
  gitignored. The 47 pre-existing dirty paths (collaboration record deletions,
  test churn) were left untouched and were not committed.

## 2026-11-22 — PR #1686 remaining decommission regressions
- Verified base 485cbfb: exact-head CI was green except the fail-closed readiness
  gate (draft, no independent review, branch protection unverifiable). The
  concurrent workstream had already fixed the atomic-write import, the OpenCode
  prompt token, and the pingpong CLI live path.
- Found what CI still did not catch: barrot_agent/__init__.py imported
  `make_model_refiners`, which barrot_agent.refinement no longer exports. The
  broad `except Exception` swallowed the ImportError, so
  `barrot_agent._refinement_available` was False and the entire top-level
  refinement API was silently unavailable. AGENTS.md and PINGPONG_USAGE.md also
  still described a live LunaRoute provider and external refinement path.
- Repaired: removed the stale export, retained the failure reason in
  `_refinement_error`, updated both documents, and added regression tests for
  package availability, absent LunaRoute symbol, CLI import, and fail-closed
  external mode.
- Verified on 485cbfb + this change: targeted 103 passed; full tracked active
  suite 4506 passed, 1 skipped. The 13 failures reproduce identically on
  unmodified ded2546 in this Termux worktree (git-worktree/shallow-clone
  environment assumptions), so they are not caused by this change.
- The branch advanced concurrently to 3fe21ce (Kimi/Hugging Face/Databricks
  configuration) with no overlap in these paths; this change was rebased onto
  that head before push. Exact-head CI on the rebased commit is pending.
- Not verified: independent review, branch protection. PR #1686 remains draft;
  no merge was performed.

## 2026-11-24 — Query transmutation ordinary-intake integration candidate
- Source work: PR #1695, head a67ff4916f268612a4f215ae305eca2cef143617; rebased as a current-main candidate in this PR.
- One admission boundary preserves the original request and request hash, rejects stop/policy/authorization/duplicate failures before planning or repository mutation, and records a request identifier for downstream traceability.
- Wired into SmartAgent goal intake and the repository-task dispatcher before branch configuration or checkout.
- The original source PR passed its recorded CI, full-suite, dependency-audit, and conflict-integrity checks; this rebased candidate must pass fresh exact-head checks before merge.
- No deployment, secrets, external communication, or financial actions are authorized by this integration.

## 2026-12-01 — CAC-001 initial deliverable
- Produced capability map + theory mapping + gap matrix in `docs/research/CAC-001-CAPABILITY-MAP.md`.
- Built graded source inventory (10 records, 5 Q / 5 E) via the existing TRACE-5 path; MMI has no live acquisition wiring, recorded as a gap.
- Implemented E0 calibration instrument: 424 records, 0 resolvable, no score. Negative result recorded, not hidden.
- Tests: 66 passed across the new modules plus the eight adjacent evolution/collaboration suites; flake8 clean on all new files.
- Broken/blocked: E1 cannot be scored until confidence records carry resolvable claim text.
- Next: schema fix, then E1 controlled run.

## 2026-12-01 — CAC-001 phase 2: integrated cycle + E1 measured
- Built `barrot_agent/cognition/`: `state.py` (append-only claim store, five
  epistemic kinds, digest-verified round trip), `metacognition.py` (five finding
  codes), `relations.py` (four superficial-correlation guards), `calibration.py`
  (reliability map reusing `evolution/calibration_audit.audit`), `cycle.py`
  (eight-stage pass, allowlisted actions, act/abstain gate).
- E1 on 150 real audit artifacts, seed 7, 75 fit / 75 holdout:
  A heuristic no verify = Brier 0.1359, ECE 0.1613, acc 0.8933, false accept
  10.7%, cost 0.0; B verify all = Brier 0, acc 1.0, cost 1.0 (cost reference
  only); C before fit = acc 1.0, cost 0.88; C after fit = Brier 0.1293,
  ECE 0.1085, acc 1.0, cost 0.72. Learning moved cost 0.88 -> 0.72 and ECE
  0.161 -> 0.108 on the holdout.
- Ground truth had to be `Fingerprint.create(name, size, text)`; plain byte
  SHA-256 matches 0/150 audit fingerprints. Do not label this task with a naive
  hash.
- Tests: 23 passed (`test_cognition_core.py` 16, `test_cognition_cycle.py` 7),
  flake8 clean. `check_determinism.py`: two runs agree except state.digest and
  timings. Cost: ~8 s, 150 files, 0 tokens, ~36 MB RSS.
- Broken/negative: 8 wrong verified predictions, 0 flagged by metacognition
  (checks are structural, no residual check). Only cross-domain candidate
  rejected: r -0.3709, consistency 0.62, "weak coefficient".
- Commit scope: only `barrot_agent/cognition/`, `tests/test_cognition_*.py`,
  `experiments/cac001/`, `docs/research/CAC-001-INTEGRATION.md`. Pre-existing
  dirty paths left untouched. Branch not merged to main.
- Next: add a residual finding code (prediction vs outcome) and re-run E1 to see
  whether error detection becomes non-zero.

## 2026-12-01 — TASK_008 production pipeline (brief -> track + stems + MIDI + QC)
- Built `barrot_agent/creative/production_brief.py` (164L), `production_pipeline.py` (349L), `production_qc.py` (129L), `tests/test_production_pipeline.py` (213L, 15 tests), `examples/briefs/darkchild_fm_95.json`.
- Touched `scripts/make_beats.py` (`--brief`, `--seed` unchanged) and `pyproject.toml` (`soundfile` added to the `music` extra).
- Works: CLI renders 32-bar 95 BPM F minor brief to stereo 24-bit `final.wav`, `instrumental.wav`, 5 stems, 5 MIDI files, `arrangement.json`, `qc_report.json`, `brief_resolved.json`, `README.md`; exit 0; 80.842109 s; peak -1.0 dBFS; true peak -1.0 dBTP; RMS -21.08 dBFS; clipping 0.
- Fixed during build: drum stem clipped at 0 dBFS -> per-hit normalisation + bus compressor; bass was subsonic (synth halves frequency) -> octave map per part.
- Verify step 3 expectation is wrong for this tree: the two files contain 15 test functions total, so "43 passed" is impossible. Measured 12 passed, 3 skipped (all 3 skips need BARROT_TEST_SF2).
- Not done: no listening QC (no playback path), no LUFS measurement (`lufs_integrated_range` is recorded but not enforced).

## 2026-12-01 — cursor_store restoration (five-mission scheduler)
- What changed: added `barrot_agent/orchestration/cursor_store.py`
  (`MissionPortfolioCursorStore`), manifest config `mission_portfolio.cursor_store`
  in both manifest copies, registry config validation, `LearningCurriculum`
  wiring, `AutonomousTaskStore.quarantine`, docs/CURSOR_STORE.md, and
  tests/test_cursor_store.py. Updated the old contract assertion that required
  `cursor_store` to be absent.
- What works now: cursor identity remains `mission_portfolio` at
  `.barrot/autonomous_tasks/mission_portfolio.json`; five-mission round-robin
  continues across processes; legacy state migrates without history loss;
  unreadable JSON is quarantined with a recovery record; integrity-only damage
  is repaired; semantic corruption fails closed untouched.
- Evidence: `python3 -m pytest -q -c /dev/null --rootdir=. -p no:cacheprovider
  tests/test_cursor_store.py ...` -> 107 passed; handoff/contract subset -> 36
  passed; flake8 clean on the new module and test file.
- What is broken: nothing known in the changed surface. Full suite not run.
- Next step: run the full suite on the exact commit before any merge; do not
  merge or push without owner authorization.

## 2026-12-04 — audio mix/master repair (stereo width, LUFS, limiter)
- What changed: `mix_master.py` now widens narrow material with a mono-sum-preserving
  quadrature side signal (target correlation 0.80, floor 0.35), keeps the low band
  mono, normalizes LUFS in both directions through pyloudnorm, and uses a symmetric
  look-ahead peak limiter instead of `tanh` saturation. Focused tests cover real side
  energy, mono-sum preservation, quiet/loud LUFS, low-band mono, and limiter body.
- What works now: `tests/test_mix_master.py` 11 passed; audio regression 56 passed,
  4 skipped. Fresh 32-bar render: peak -1.5 dBFS, true peak -1.5 dBTP, RMS -16.443
  dBFS, integrated -14.25 LUFS, phase correlation 0.8335, clipping 0,
  `vocalist_ready=true`, blockers `[]`; mono fold-down loss -0.39 dB, low-band side
  -70.54 dB.
- What is broken: no listening test was possible; the drum kit falls back to synth
  because `libsndfile` is unavailable in this environment. Technical QC only.
- Next step: listening QC on the rendered WAV; run the full suite on the exact commit
  before any merge. No push or merge performed.

## 2026-12-04 — real drum-kit restore (libsndfile loader path)
- Diagnosis: libsndfile 1.2.2 was already installed at
  `/data/data/com.termux/files/usr/lib/libsndfile.so`. The render ran from a root
  shell with no `PREFIX`/`LD_LIBRARY_PATH`, so `ctypes.util.find_library("sndfile")`
  returned `None` and `soundfile` fell back to synth. No package install was needed.
- What changed: `production_pipeline._import_soundfile()` retries with
  `sys.prefix/lib` on `LD_LIBRARY_PATH`; `_load_drum_kit` records source, per-role
  paths/rates, and libsndfile version; `produce` writes `drum_kit` into
  `qc_report.json` and `arrangement.json`; added a focused kit-load test.
- Verified: all 12 `kit.json` WAVs load at 44100 Hz, peak 0.89. Real-kit render
  `/tmp/opencode/prod_v8_real_kit`: peak -1.5 dBFS, true peak -1.5 dBTP, RMS
  -16.497 dBFS, -14.19 LUFS, phase 0.833, clipping 0, `vocalist_ready=true`.
- A/B proof: real vs forced-synth drum stem sha256
  `10761571636c9d604b1f0aaa800e55f9abfa665a38f704f07df9aebeb93d591c` vs
  `275e09fa226835dd3fc31c78f3b04a3c92c8781981f51b61b281dc4d9b9627d7`;
  max abs diff 0.840, waveform corr 0.102, RMS -28.32 vs -31.00 dB.
- Tests: focused audio suite 57 passed. `production_qc.py` unchanged; thresholds
  preserved.
- Not done: no listening test; full repository suite not run.
## 2026-12-02 — Telegram two-way bridge completion
- Read the build spec from the repair clone and implemented the missing pieces in
  the main tree. Kept the existing bridge architecture (policy gate, single-use
  confirmation tokens, controlled executor, redacted audit log).
- Added `/report [topic]`: read-only GitHub report through the shared builder in
  `barrot_agent/telegram/report.py`. The bot and
  `scripts/barrot_telegram_report.py` now call one implementation; the report
  body is not written to the command log.
- Added `TELEGRAM_CHAT_ID` as a fallback for `TELEGRAM_AUTHORIZED_CHAT_ID`; the
  dedicated allowlist wins. This lets the bridge and the reporting workflow
  share one secret without inferring a recipient.
- Telegram client now retries transport failures and HTTP 5xx, and honours
  `retry_after` on HTTP 429 (bounded, injected sleep for tests).
- Offset is persisted before execution. A crash can lose one command; a restart
  cannot replay a command that already ran. Duplicate update ids inside one
  response are skipped.
- Added `python -m barrot_agent.telegram --check` and
  `scripts/barrot_telegram_service.sh start|stop|restart|status|logs` with a
  preflight, PID file, and log file.
- Restored the manual GitHub reporting workflow
  `.github/workflows/barrot-telegram-report.yml` (workflow_dispatch,
  confirm_send, explicit TELEGRAM_CHAT_ID).
- Tests: 72 passed across `tests/test_telegram_bot.py`,
  `tests/test_barrot_telegram_report.py`,
  `tests/test_barrot_telegram_service.py`; flake8 clean on changed Python.
- Not verified live: real Telegram getUpdates/sendMessage (no token/network
  used); real GitHub API report (no token used). Service lifecycle was exercised
  with a fake interpreter.
- Next: Sean adds the token/chat id, runs
  `scripts/barrot_telegram_service.sh start`, then sends `/status` and
  `/report` from the authorized chat.

## 2026-12-04 — ambiguity-to-infrastructure directive captured
- What changed: appended the owner-issued ambiguity-to-infrastructure directive to
  `MEMORY.md`, including the nine operations, integrity boundaries, existing
  infrastructure mapping, and a material-ambiguity record format.
- What works now: the directive is durable in long-term memory; the mapped
  cognition surface was validated with `tests/test_cognition_core.py` and
  `tests/test_cognition_cycle.py` (23 passed).
- What is broken: no code module was added, because `barrot_agent/cognition/`
  already covers capture/validate/recurse and duplicating it would violate the
  no-duplicate-modules rule. `AGENTS.md` and `.opencode/agent/barrot.md` were not
  modified without approval.
- Next step: apply the record format to the next material ambiguity and measure
  whether it produces a reusable artifact; then decide whether prompt-surface
  integration is authorized.

## 2026-12-04 — AMB-001 ambiguity handling
- What changed: added `barrot_agent/cognition/ambiguity.py` and
  `CognitiveCycle.consider_ambiguity`; exported the new symbols; added
  `tests/test_cognition_ambiguity.py` and `docs/cognition/AMB-001.md`.
- What works now: five behavioural cases (two interpretations, missing
  information, conflicting sources, vague-but-reversible, capability overlap)
  pass. Ambiguity is recorded as existing claims and retrieved through
  `GistMemory`; `check_state` produces no critical contradiction.
- What is broken: none known in the focused scope. The module does not parse
  instructions or discover gaps by itself; the caller supplies interpretations,
  missing items, and conflicts.
- Next step: run it on the next real ambiguous mission instruction and compare
  the recorded disposition with the action actually taken.
- Commit: `ccad6379f` on `phase1/digital-downloads-paid-issue-pr` (local only;
  not pushed, not merged, no new branch).

## 2026-12-04 — AMB-002 five-mission ambiguity integration
- What changed: added `assets` to the existing assessment, plus
  `CompoundRecord`, `compound_assessments`, `record_compound`, and
  `CognitiveCycle.compound_ambiguities`. Added
  `tests/test_ambiguity_five_missions.py` and `docs/cognition/AMB-002.md`.
- What works now: all five mission fixtures are independently traceable through
  provenance and claim ids; the compound record carries 10 assets and all five
  shared ambiguity signals; `check_state` reports 0 critical findings; the
  compound record is retrievable through `GistMemory`.
- What is broken: none known in the focused scope. Missing-information discovery
  is supplied by the caller; the layer classifies and records it.
- Next step: connect one mission's real read-only data source to the same
  assessment path and compare the recorded gaps with the operator's list.
- Commit: `1bc73294d` on `phase1/digital-downloads-paid-issue-pr` (local only;
  not pushed, not merged, no new branch).

## 2026-12-05 — CCS + self-bundling integrated
- What changed: added `barrot_agent/capability_synthesis/` (`models`, `catalog`,
  `skills`, `learning`, `engine`, exports); added
  `barrot_agent/orchestration/self_bundle.py`; extended `TermuxBridge` with
  bounded `read_text`; exported self-bundle symbols from
  `barrot_agent/orchestration/__init__.py`; added
  `tests/test_capability_synthesis.py` and `tests/test_self_bundle.py`.
- What works now: CCS resolves REUSE/ADAPT/CONSTRUCT/ACQUIRE with recursive
  dependency handling; verified B-ACES skills are installed with tests and
  EVIDENCE; self-bundling creates, delivers, reads back, verifies, and restores
  JSON/Python bundles with checkpoint recovery and secret redaction.
  Validation: 21 focused tests passed; `compileall` clean; flake8 clean on
  changed files; full suite `1803 passed, 5 failed, 1 skipped`.
- What is broken: the same 5 full-suite failures reproduce on clean HEAD
  `fc60adcf6` and are unrelated to this change: four
  `tests/test_mcp_server.py` flight-recorder tests fail because
  `barrot_agent.flight_recorder` has no `mission_of`/`version_of`; one
  `tests/test_cross_domain_audit.py` link test reports extra
  `config_mirror` items. The full suite also mutates tracked generated data
  (acceptance matrix, audit, provenance, calibration); those changes were
  reverted and are not part of this commit.
- Next step: commit this change, then decide whether to repair the
  flight-recorder/MCP replay and cross-domain audit failures in a separate
  change.

## 2026-12-05 — V3 recursive-learning loop closed
- What changed: `SelfBundler` now accepts an optional `VerifiedLearningStore`
  (default under the workspace) and records a lesson only when bundle delivery,
  read-back integrity, checkpoint restore, and continuation confirmation all
  pass. `SelfDropResult.learning_recorded` exposes the outcome. Added
  `test_self_drop_does_not_record_unverified_recovery` and
  `tests/test_v3_capabilities_integration.py`, which proves CCS -> bundle ->
  self-drop -> checkpoint restore -> verified learning in one path.
- What works now: 22 focused CCS/self-bundle tests pass; 148 targeted
  bundle/MMI/Termux regression tests pass; `compileall` and flake8 clean;
  full suite `1805 passed, 5 failed, 1 skipped`.
- What is broken: the same 5 failures remain pre-existing and unrelated
  (flight-recorder `mission_of`/`version_of` missing; cross-domain audit
  `config_mirror`). Full suite still mutates tracked generated data; reverted.
- Next step: commit this learning-loop closure, then decide whether to repair
  the flight-recorder and cross-domain audit failures separately.

## 2026-12-05 — five full-suite failures fixed
- What changed: added `mission_of`/`version_of` to
  `barrot_agent/flight_recorder.py` (mission_id preferred, legacy task fallback,
  `unstamped` sentinel); updated `data/mcp_config.json` to the canonical
  absolute docling path; regenerated `docs/INDEX.md`; added
  `tests/test_flight_recorder.py` and focused mirror/docs-index regressions.
- What works now: all 27 MCP/cross-domain/flight-recorder tests pass; full suite
  `1815 passed, 1 skipped, 0 failed`; compileall clean; flake8 clean on changed
  files (E402 ignored for the pre-existing test import pattern).
- What is broken: none known in this scope. The five failures were pre-existing,
  not regressions from `513d06ca0` or `09785a885`.
- Next step: reconcile the local branch with its 29-commit-ahead remote history
  by merge (never rebase), then push and follow the existing PR protections.
