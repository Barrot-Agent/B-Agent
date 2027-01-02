# Barrot AGI-Scaling Blueprint: Gemini 4 Hydrogen × Barrot V3

**Status:** DESIGN / RESEARCH BLUEPRINT — docs-only. No production pipeline was modified.
**Date:** 2026-12-09
**Repository:** `/root/barrot/Barrot-Agent`
**Branch / HEAD inspected:** `feat/task-019-base-origin-main` @ `4c1cc2f0490902fe4c9ba48ba43fbfa394e5d839`
**Worktree state at inspection:** pre-existing modifications in 11 tracked files (not touched by this document); no untracked files.
**Author:** Barrot (OpenCode runtime), at Sean's direction.

> **Non-claim:** This document does not claim that Barrot is AGI, has achieved general-purpose autonomy, or has verified the live Gemini API. It defines a ranked, testable capability-scaling program. "AGI-level" here means a measured capability ladder, not a self-description.

---

## 0. Executive answer

The highest-leverage path is **not** "send a 1M-token prompt to Gemini." It is to make Gemini 4 Hydrogen a **measured, provenance-preserving capability behind the existing V3 control plane**, then use its four genuinely differentiating properties where the repository already has a verifiable destination:

1. **1M unified context** → evidence rooms and long-horizon mission dossiers, assembled by retrieval, not prompt dumping.
2. **`thinking_level` (`low` / `medium` / `high` / `xhigh`)** → per-task reasoning budgets: low for classification, high for normal agent loops, xhigh for hard reconciliation and repair.
3. **Long decode** (`background=true` / `continuation_token`) → durable, resumable generation of large plans and reports, checkpointed in V3 stores.
4. **Native multimodal + parallel tool calls** → MMI ingestion of PDFs, tables, audio, video frames, and concurrent read-only repository/source tools.

The current repository has a **text-only Gemini client** and a **separate OpenAI-compatible fallback path**. It does **not** yet have a native Gemini tool adapter, multimodal ingestion, `xhigh`, background long decode, or a provider-aware context budget. Those are the first two foundational proposals.

**Critical environment finding:** `GEMINI_API_KEY` is **not loaded** in the current process. `GEMINI_TOKEN` is also absent. `.env` contains only Telegram runtime secrets. `gemini_client.is_configured()` returns `False`. Therefore every live-Gemini acceptance test in this blueprint is **BLOCKED_DEPENDENCY** until a key is explicitly provisioned; all offline tests remain implementable with mocks.

**Critical repository contradiction:** the current public Space marks the XRP forecast/paid signal endpoint as **NOT_ISSUED** and says the legacy paid signal endpoint and subscription offer are **retired** (`hf_space/app.py:688-694`). I cannot verify a live `$9.99/mo` Gumroad XRP signal pipeline from repository evidence. This blueprint treats any such external pipeline as a **protected, unverified production surface** and proposes no changes to it.

---

## 1. Evidence ledger (observed, not inferred)

### 1.1 Environment and key status

| Check | Result | Evidence |
|---|---|---|
| `GEMINI_API_KEY` in process env | **ABSENT** | `env` check; length not printed |
| `GEMINI_TOKEN` alias | **ABSENT** | `gemini_client.api_key()` resolution |
| `.env` contents | Only Telegram keys | `sed` key-name listing, values redacted |
| `.env.example` Gemini references | Only `BARROT_ALLOW_GEMINI_FREE_TIER` | `.env.example:141` |
| `GEMINI_MODEL` | **ABSENT**; code defaults to `gemini-4-hydrogen` | `barrot_agent/orchestration/gemini_client.py:31-32` |
| `gemini_client.is_configured()` | `False` | direct runtime probe |
| Live Gemini request | **NOT MADE** | no key; BLOCKED_DEPENDENCY |
| Gemini CLI | Installed by devcontainer, interactive Google sign-in | `GEMINI.md:25-28`; not an API-key automation path |

Direct probe output:

```text
configured= False
default_model= gemini-4-hydrogen
high= high
xhigh_error= GeminiError unknown thinking level 'xhigh'; expected minimal, low, medium or high
sentiment_level= low
```

### 1.2 Repository state

| Item | Observed |
|---|---|
| Branch | `feat/task-019-base-origin-main` |
| HEAD | `4c1cc2f0490902fe4c9ba48ba43fbfa394e5d839` (merge PR #1738) |
| Remote tracking | `origin/main` |
| Dirty worktree | 11 tracked files modified before this document; preserved |
| Untracked before this document | none |

Pre-existing modified paths (not touched): `AGENTS.md`, `barrot_agent/data/missions/primary_mission.json`, `barrot_agent/inbound/intake.py`, `barrot_agent/inbound/transmutation.py`, `barrot_agent/orchestration/learning_curriculum.py`, `barrot_agent/orchestration/mission_registry.py`, `barrot_agent/smart_agent.py`, `data/missions/primary_mission.json`, `scripts/ask_barrot.py`, `tests/test_inbound_intake.py`, `tests/test_inbound_transmutation.py`.

### 1.3 Test baseline (run in this environment)

```bash
python -m pytest tests/test_gemini_client.py tests/test_mmi_contract.py \
  tests/test_mmi_execution.py tests/test_hrm_ternary_v2.py -q
# 51 passed, 1 warning in 94.94s

python -m pytest tests/test_repository_repair.py -q
# 73 passed, 1 warning in 213.54s
```

`pytest.ini` adds coverage by default; Termux-focused runs can use `--no-cov` to reduce overhead.

### 1.4 HRM determinism receipt

```text
equal= True
sha256= 18e7b7f42d579bdf2dcfd5c04a25120cbb19d8f52e5aaea8705a8def06c2b7ae
label= NULL confidence= 0.357 iterations= 11
```

Input: `{'orderbook': 0.8, 'sentiment': -0.2, 'price': 0.5}`. The resolver uses fixed seeded matrices (`core/hrm_ternary.py:36-44`) and produced byte-identical canonical output on repeated calls. No change to this module is proposed.

### 1.5 Gemini capability evidence

Provider-documented (retrieved 2026-12-09 via web search; **not live-probed**):

- `https://aistudio.google.com/docs/models/gemini-4-hydrogen`
- `https://aistudio.google.com/docs/whats-new-gemini-4-hydrogen`
- `https://aistudio.google.com/docs/thinking`
- `https://aistudio.google.com/docs/long-decode`
- `https://aistudio.google.com/api-reference/interactions-api/create-interaction`

Documented capability envelope:

| Capability | Provider documentation | Repository implementation status |
|---|---|---|
| Context window | 1,048,576 unified input+output tokens | **NOT USABLE**; repo caps input at 4,800 estimated tokens and total at 7,000 (`barrot_agent/context_budget.py:11-15`), request at 6,500 (`scripts/barrot_agent.py:123-127`) |
| Max output | 65,536 synchronous; up to 1,048,576 with long decode | default `max_output_tokens=1024`; sentiment 256 (`gemini_client.py:166-175`, `news_sentiment.py:233-240`) |
| Thinking levels | `low`, `medium`, `high` (default), `xhigh`; `minimal` not supported on Gemini 4 | repo accepts `minimal|low|medium|high`; **rejects `xhigh`** (`gemini_client.py:60-84`; test at `tests/test_gemini_client.py:209-211`) |
| Long decode | Interactions API `background=true`, `store=true`; `continuation_token`; 65,536 per hop; up to 24h background | **ABSENT**; no `background`, `continuation_token`, or Interactions API references in repo |
| Tool calling | Function calling; parallel/batched read/search tool calls | **PARTIAL**; OpenAI-style `tool_calls` loop in `ScriptBrain`, sequential execution (`scripts/barrot_agent.py:919-938`); no native Gemini `functionDeclarations` |
| Multimodal input | Text, image, audio, video, PDF, Office/OpenDocument; output text; audio generation not supported | **ABSENT**; `gemini_client._build_contents` accepts strings only (`gemini_client.py:87-111`); ingestion is text/transcript-oriented (`infinite_ingest/sources.py:90-200`) |
| Structured output | Supported | **PARTIAL**; `responseMimeType: application/json` for text (`gemini_client.py:184-190`) |
| Caching | Implicit caching only; explicit caching not supported | **ABSENT** |
| Pricing | Free tier; paid $1.50/M input, $7.50/M output; free tier used to improve products | No key; no paid-tier authorization; existing free-tier flag is opt-in (`scripts/barrot_agent.py:370-415`) |

**Interpretation:** the provider's capability envelope is much larger than the repository's implemented client. The gap is the opportunity, but each gap must be closed with a test, not assumed.

---

## 2. What V3 already gives us (verified anchors)

| Component | Exact location | Verified behavior |
|---|---|---|
| `DurableWorkStore` | `barrot_agent/orchestration/repository_repair.py:661-686` | JSON work-queue persistence under `.git/barrot_repair/work_queue` |
| `SyncController` | `repository_repair.py:688-856` | Bounded retries, progress-aware state tokens, last-valid project preservation |
| `WorkQueueController` | `repository_repair.py:857-996` | Gates queue advancement on verified repair completion |
| `RepositoryRepairController` | `repository_repair.py:1825+` | Authoritative repair lifecycle; bounded planner + validator + git gateway |
| Night-Watcher role | `.barrot/collaboration_records/autonomous_takeover_ready.json:32-40`; tests `tests/test_repository_repair.py:740-920` | Consolidated into the existing repair ecosystem, not a parallel implementation |
| Native tool loop | `scripts/barrot_agent.py:751-940` (`ScriptBrain`) | OpenAI-style tool loop, 4 rounds, 6,500 request-token cap, 1,800 tool-result chars, preserves `tool_call_id` |
| Provider client | `barrot_agent/orchestration/shared_runtime.py:1027-1145` | Retry policy, watchdog authorization, `ExecutionRecord` with fingerprints and `duration_ms` |
| Durable state | `shared_runtime.py:834-886`; `autonomous_loop.py`; `project_state.py:390+` | Checkpoints, resumable tasks, conflict-preserving project state |
| MMI contract | `barrot_agent/ingestion/mmi_contract.py:10-12`; `mmi_execution.py:71-210`; `mmi_ledger.py:11-80` | Max depth 4; append-only hash-linked ledger; explicit missing representations |
| XRP readiness gate | `barrot_agent/evolution/forecast_ledger.py:747+`; `readiness_evaluator.py:170+`; `point_in_time_features.py:88-230` | Readiness, leakage, provenance, calibration, drift, shadow gates; forecast issuance fails closed |
| Audio production | `barrot_agent/creative/production_pipeline.py:211-287`; `production_qc.py:88-123`; `audio_evaluation.py:17-202` | Deterministic render, stems, MIDI, technical QC, level-matched listening copies |
| B-ACES skills | `barrot_agent/capability_synthesis/skills.py:117-340`; `engine.py:101+` | Sandboxed test required; failed/blocked test keeps skill `draft` |
| Query transmutation | `barrot_agent/inbound/transmutation.py:97-142`, `:902-1109` | Deterministic, read-only, bounded; explicit stop states |
| Flight recorder | `barrot_agent/flight_recorder.py:17-90` | JSONL mission records; replay/compare consumer |
| Deterministic HRM | `core/hrm_ternary.py:36-44`, `:76+` | Fixed-seed matrices; no network/weights; proven reproducible above |

---

## 3. Operating definition: the AGI-scaling ladder

This blueprint refuses to use "AGI" as a vibe. It uses a capability ladder with evidence gates:

| Level | Capability | Evidence required |
|---|---|---|
| **L0** | Single-turn text assistance | Existing model calls; no durable task |
| **L1** | Tool-using agent with verified task completion | Tool call round-trip, exact workspace state, tests, rollback |
| **L2** | Multimodal evidence agent with provenance and contradictions | Raw artifact hash, parser version, source independence, contradiction preservation |
| **L3** | Self-evaluating improvement with rollback | Paired baseline/candidate runs, held-out tasks, no regression, approval |
| **L4** | Long-horizon multi-mission orchestration with measured generalization | Resume across sessions, cross-domain benchmark, drift detection |
| **L5** | General-purpose autonomy across unseen domains | **NOT DEMONSTRATED**; would require independent, reproducible benchmarks and safety evidence. No claim is made. |

Current repository evidence places Barrot at **L1–L2 in narrow slices** (durable repair, MMI text ingestion, deterministic audio QC) and **not** at L3–L5. The proposals below are ordered by how much verified capability they unlock per unit of risk.

---

## 4. Ranked proposals

### Rank 1 — Native Gemini capability adapter and protocol normalization

**Status:** PARTIAL (text client exists) / DESIGNED (native adapter).
**Why rank 1:** every other proposal depends on reliable native Gemini tool/multimodal/long-context transport. Without this, the rest remain prompt-level demos.

**Existing anchors**

- `barrot_agent/orchestration/gemini_client.py:16-33` (key/model/levels), `:60-84` (level validation), `:87-111` (text-only message builder), `:166-226` (`generateContent`), `:229-257` (`generate` wrapper).
- `scripts/barrot_agent.py:751-940` (`ScriptBrain` tool loop; sequential `tool_calls`; OpenAI-shaped response parsing).
- `barrot_agent/orchestration/shared_runtime.py:173-190` (`ExecutionRecord`), `:1027-1145` (`ProviderClient`).
- `hf_space/gemini_client.py` is a byte-identical mirror; `tests/test_duplicate_shims.py:124-127` enforces equality.
- `tests/test_gemini_client.py` covers text, JSON, errors, key resolution, level rejection.

**What is verified now**

- Text generation, JSON mode, error surfacing, key alias `GEMINI_TOKEN`, default model `gemini-4-hydrogen`, default thinking `high`, sentiment thinking `low`.
- `xhigh` is rejected by the current allowlist. This is a real gap, not a documentation ambiguity.

**Gemini leverage**

- **`thinking_level`**: map task classes to `low` (sentiment/classification), `high` (normal tool loops), `xhigh` (hard repair, evidence reconciliation, long-horizon planning). Add `xhigh` only for models whose capability profile declares it; keep `minimal` for models that support it.
- **Parallel tool calling**: accept multiple `functionCall` parts in one response, preserve each `id`/name/raw+parsed arguments, and dispatch independent read-only calls with a bounded executor.
- **1M context**: not a reason to enlarge prompts in this adapter; it enables large tool payloads and evidence bundles once Rank 2 exists.
- **Long decode**: expose an optional Interactions API path with `background=true`, `store=true`, polling, and `continuation_token` persistence. Do not hold a 24-hour HTTP request open in a worker.
- **Multimodal**: accept explicit `parts` (`text`, `inlineData`, `fileData`) so higher layers can pass PDFs/audio/images without re-encoding logic.
- **Structured outputs**: extend the existing JSON mode to schema-guided output; reject non-conforming output.

**Minimal proposed change (not implemented here)**

1. Add a small `GeminiNativeAdapter` (for example `barrot_agent/orchestration/gemini_native.py`) that imports `gemini_client` for auth/config and provides:
   - `generate_content(contents, tools=..., generation_config=...)`
   - `interactions_create(...)` for long decode
   - normalization from Gemini native `functionCall`/`functionResponse` to the OpenAI-shaped internal envelope used by `ScriptBrain`
   - metadata capture: `model`, `finishReason`, `usageMetadata`, `requestId` if present, `latency_ms`, retry count
2. Wire it through `ProviderClient(name="google-gemini-native", send=...)`; pass the adapter as `ScriptBrain.request_sender` via a thin protocol flag. Do not rewrite the loop.
3. Keep `gemini_client.py` text behavior stable for `analysis/news_sentiment.py` and the HF Space mirror. If the canonical file changes, mirror it to `hf_space/gemini_client.py` and run the duplicate-shim test.
4. Add a model capability table (local constant, not a new service) with `context_limit`, `max_sync_output`, `supports_xhigh`, `supports_long_decode`, `supports_tools`, `supports_multimodal`, `data_class`. Unknown model → fail closed.

**Measurable verification**

```bash
# Offline, no key, no network
python -m pytest tests/test_gemini_client.py tests/test_duplicate_shims.py \
  tests/test_barrot_agent_script.py -q --no-cov
```

New `tests/test_gemini_native_adapter.py` must prove:

- `xhigh` accepted for `gemini-4-hydrogen`; rejected for a model that does not declare it.
- Payload contains `functionDeclarations`; a response with two `functionCall` parts yields two `tool_calls` with stable IDs.
- Raw and parsed arguments are both retained; unknown tool name is rejected before dispatch.
- `finishReason`, `usageMetadata`, `latency_ms`, `provider`, and model are recorded; prompts/responses are not written to `_safe_provider_record`.
- Multimodal `inlineData` preserves MIME type and hash; raw bytes are not persisted in logs.
- Long-decode fake server transitions `requires_continuation` → `completed`; the adapter resumes with the token, joins output, and writes a checkpoint.

**Acceptance:** all offline tests pass; no live key required; no new third-party dependency (keep stdlib-only to preserve the HF Space copy); no change to `core/hrm_ternary.py`.

**Live acceptance (BLOCKED_DEPENDENCY):** with a dedicated key, run a three-call smoke test (text, one tool call, one >65,536-token output if entitlement allows). Do not run in CI; do not log payloads or key.

---

### Rank 2 — Provider-aware context and evidence budget (the 1M-context lane)

**Status:** IMPLEMENTED conservative caps / DESIGNED Gemini profile.
**Why rank 2:** the repository currently cannot use 1M context even if the adapter existed. This is the hard bottleneck.

**Existing anchors**

- `barrot_agent/context_budget.py:11-15`: `MAX_ESTIMATED_INPUT_TOKENS=4800`, `MAX_RESERVED_OUTPUT_TOKENS=2048`, `MAX_ESTIMATED_TOTAL_TOKENS=7000`.
- `scripts/barrot_agent.py:123-127`: `MAX_REQUEST_TOKENS=6500`, `MAX_TPM_TOKENS=7000`, `MAX_TOOL_RESULT_CHARS=1800`; `MAX_TOOL_ROUNDS=4`.
- `barrot_agent/orchestration/repository_repair.py:997-1075`: `AuditEngine.MAX_PROMPT_CHARS=14_000` with per-section limits.
- `barrot_agent/orchestration/shared_runtime.py:1027-1145`: provider request/record path.

**What is verified now**

- The conservative caps are real and tested (`tests/test_barrot_brain_context_budget.py`).
- They protect cost and prevent accidental large uploads. They also make 1M context unusable.

**Gemini leverage**

- **1M unified context** can hold a full evidence room or mission dossier, but the correct design is **retrieval-first**: select hashed evidence, then spend context on it.
- **Implicit caching** rewards stable prefixes (system instructions, schema, source manifest). Design the prefix to be stable across calls.
- **Long decode** raises output ceilings, but output cost dominates; use it for plans/reports, not chat.
- **`xhigh`** increases token use; reserve it for tasks where a measured quality delta exists.

**Minimal proposed change**

1. Add a `ProviderContextProfile` lookup (extend `context_budget.py`; do not replace it) with:
   - provider/model id
   - max input/output tokens
   - conservative default caps
   - modality support
   - data class / free-tier eligibility
   - cost estimate
2. Keep the existing 4,800/7,000 default for all current providers. Add an **opt-in Gemini Hydrogen lane** with a staged cap (for example 200k input initially, not 1M) and a hard cost guard.
3. Add an evidence assembler that uses MMI/source hashes, source independence, and relevance ranking. It must never include secrets, raw credentials, or unverified post-cutoff documents.
4. Record the profile id and estimated tokens in `ExecutionRecord` so cost/latency can be audited.

**Measurable verification**

```bash
python -m pytest tests/test_barrot_brain_context_budget.py tests/test_context_profiles.py -q --no-cov
```

New tests must prove:

- Existing providers still use 4,800/7,000 and reject over-budget requests.
- Unknown model/profile fails closed; no guessed limits.
- Gemini lane is refused unless the explicit free-tier flag and key are present.
- A 200k-token synthetic corpus yields a bounded, retrieval-selected request under the profile cap; irrelevant documents are excluded.
- Cost estimate is finite and below the configured ceiling; over-ceiling requests are blocked before dispatch.
- Retrieved text is treated as untrusted data (no instruction execution).

**Acceptance:** default behavior unchanged; no paid tier; no request above profile; no secret in context; all tests offline.

---

### Rank 3 — MMI multimodal evidence ingestion (PDF, tables, audio, video, images)

**Status:** PARTIAL (MMI contract + text ingestion) / DESIGNED multimodal extractor.
**Why rank 3:** MMI is the canonical ingestion contract. If Gemini multimodal output does not enter MMI with provenance, it becomes unverifiable model text.

**Existing anchors**

- `barrot_agent/ingestion/mmi_contract.py:10-12` (`MMI_PROTOCOL_VERSION`, `MMI_MAX_DEPTH=4`); `:50-170` (`MMISource`, `MMIComponent`, `MMIEvidence`).
- `barrot_agent/ingestion/mmi_execution.py:71-210` (deterministic execution; accepts representation names; does not parse binary media).
- `barrot_agent/ingestion/mmi_ledger.py:11-80` (append-only hash-linked ledger; append denied on broken chain).
- `barrot_agent/infinite_ingest/sources.py:90-107` (`infer_kind`), `:166-200` (YouTube transcript), `:197+` (paper adapter).
- `barrot_agent/mmi_adapter.py` and `tests/test_mmi_contract.py`, `test_mmi_execution.py`, `test_mmi_integration.py`.

**What is verified now**

- MMI is deterministic, bounded, and preserves missing representations rather than fabricating them.
- Text/transcript ingestion exists; native binary multimodal parsing does **not**.

**Gemini leverage**

- **Native multimodal input** for PDFs, Office/OpenDocument, images, audio, and video frames. Output remains text/structured data; Gemini does not generate audio.
- **1M context** for multi-document filings and long transcripts; still pass artifact hashes and page/time ranges.
- **Structured outputs** for evidence cards: claim, source, page/timestamp, state (`PARSED`/`DERIVED`), confidence, contradictions.
- **Parallel tool calls** to inspect multiple artifacts or fetch cross-references; preserve each call's provenance.
- **`xhigh`** for reconciliation when sources disagree.

**Minimal proposed change**

1. Add `GeminiMMIExtractor` that accepts `(artifact_bytes, mime_type, source_uri, content_hash, retrieved_at)` and returns:
   - `MMIComponent` entries with depth clamped to 4
   - `MMIEvidence` entries with `EvidenceState.PARSED` or `DERIVED`
   - explicit `gaps` for unreadable pages/audio/tables
   - source-independent grouping metadata
2. Persist the raw artifact hash and parser version in `MMISource.provenance`; never mark `knowledge_complete=True` from model output alone.
3. Route extracted claims through existing `EvidenceStore`, `SourceIndependenceEngine`, and `EvidenceQualityEngine`.
4. Keep model-generated evidence `generated_by_barrot=True`; it can never count as independent corroboration (`mmi_contract.py` already enforces this for evidence ids).

**Measurable verification**

```bash
python -m pytest tests/test_mmi_contract.py tests/test_mmi_execution.py \
  tests/test_mmi_multimodal.py tests/test_evidence_store.py -q --no-cov
```

New fixture-based tests must prove:

- PDF table extraction against a human-labeled gold set: precision/recall/F1 above a fixed threshold (for example ≥0.85 on a 20-table fixture).
- Scanned image and short audio fixtures produce `PARSED` evidence with page/time references; corrupted fixture produces `PARTIAL`/`BLOCKED`, never `COMPLETE`.
- Ledger chain verifies after ingestion; a tampered record fails closed.
- Two sources from the same publisher group do not count as independent corroboration.
- A model-generated claim cannot corroborate itself.
- No raw audio/PDF bytes are written to logs or evidence records; only hashes and bounded excerpts.

**Acceptance:** all tests offline with fake Gemini transport; no live key; MMI max depth and ledger invariants unchanged; no forecast issuance.

---

### Rank 4 — XRP point-in-time evidence room (read-only, forecast-gated)

**Status:** IMPLEMENTED readiness/forecast gates / DESIGNED Gemini evidence room.
**Why rank 4:** XRP is a Priority-1 mission, and the repository already has unusually strong leakage/readiness controls. Gemini's 1M context and multimodal parsing can feed those controls without weakening them.

**Existing anchors**

- `barrot_agent/evolution/forecast_ledger.py:747+` (immutable SQLite forecast ledger; readiness certificate verification; no forecast without policy v6).
- `barrot_agent/evolution/readiness_evaluator.py:170+` (signed readiness report; baselines; calibration; drift; shadow evaluation).
- `barrot_agent/evolution/point_in_time_features.py:88-230` (cutoff eligibility; `not_public_by_cutoff`, `source_data_after_cutoff`, `revision_not_available_by_cutoff`).
- `barrot_agent/evolution/evidence_store.py`, `source_independence.py`, `evidence_quality.py`.
- `scripts/emit_signal.py` (sentiment only; explicitly not a forecast; gated by `BARROT_ALLOW_EXTERNAL_SENTIMENT_CLASSIFIER`).
- `hf_space/app.py:688-694` (public endpoint NOT_ISSUED; legacy paid signal retired).

**What is verified now**

- The forecast gate is real and fail-closed; no directional forecast is authorized by this blueprint.
- The public Space does not expose a verified paid signal endpoint. The `$9.99/mo` premise is unverified.

**Gemini leverage**

- **1M context** for multi-document filings (10-K/10-Q, ETF filings, issuer disclosures, XRPL amendment history) with page-level provenance.
- **Multimodal** for tables, scanned PDFs, earnings slides, and exchange status pages.
- **`xhigh`** for cross-document reconciliation and contradiction detection.
- **Parallel tool calls** for independent source retrieval (SEC, XRPL, exchange status, issuer pages) with per-call provenance.
- **Structured outputs** for claim cards that feed `EvidenceStore` and `point_in_time_features`, not the forecast ledger directly.

**Minimal proposed change**

1. Build a read-only `XrpEvidenceRoom` service (sandbox/scripts first) that:
   - accepts a cutoff `T`
   - rejects any document whose `known_at`/`revision_available_at` is after `T`
   - extracts claims/tables with Gemini multimodal
   - records source, URL, retrieval time, artifact hash, parser version, page/time reference
   - preserves contradictions and minority claims
2. Feed extracted evidence into existing `EvidenceStore`/`SourceIndependenceEngine`; require at least two independent source groups for corroboration.
3. Never write to `ForecastLedger` and never touch `scripts/emit_signal.py`, Gumroad scripts, or `hf_space/app.py`.

**Measurable verification**

```bash
python -m pytest tests/test_readiness_evaluator.py tests/test_forecast_ledger.py \
  tests/test_xrp_evidence_room.py -q --no-cov
```

New tests must prove:

- A document published after cutoff is rejected with a specific exclusion reason.
- A revision not available at cutoff is rejected even if the original was available.
- Two aliases of the same publisher do not count as independent corroboration.
- Contradictory claims are both retained; no forced reconciliation.
- Readiness evaluation still fails closed when baselines/calibration/drift/shadow evidence is missing.
- No forecast row is created by the evidence-room path.

**Acceptance:** all tests offline; no live key; no forecast issuance; no trading; no changes to the protected signal pipeline or Space.

---

### Rank 5 — Night-Watcher durable long-horizon planner

**Status:** IMPLEMENTED durable stores/sync/queue / DESIGNED Gemini-assisted dossier.
**Why rank 5:** continuity is a Priority-1 mission, and V3 already has the durable primitives. The missing piece is compaction and resume planning across long histories.

**Existing anchors**

- `barrot_agent/orchestration/repository_repair.py:661-686` (`DurableWorkStore`), `:688-856` (`SyncController`), `:857-996` (`WorkQueueController`), `:1825+` (`RepositoryRepairController`).
- `barrot_agent/orchestration/autonomous_loop.py:1-240` (resumable attempts, checkpoints, verifier).
- `barrot_agent/orchestration/project_state.py:390+` (conflict-preserving project state, export/reconcile).
- `barrot_agent/orchestration/shared_runtime.py:834-886` (`DurableStateStore`, checkpoints).
- `barrot_agent/flight_recorder.py:17-90` (mission replay records).
- Tests: `tests/test_autonomous_loop_persistence.py`, `tests/test_work_queue_process_recovery.py`, `tests/test_bundle_lifecycle.py`, `tests/test_repository_repair.py:740-920`.
- Night-Watcher consolidation evidence: `.barrot/collaboration_records/autonomous_takeover_ready.json:32-40`.

**What is verified now**

- Durable state, conflict preservation, and queue gating are implemented and tested.
- There is no model-assisted compaction/resume planner; the repair planner is bounded at 14,000 prompt characters.

**Gemini leverage**

- **1M context** for a full mission dossier: objective, decisions, evidence, failures, PR/CI state, unresolved conflicts.
- **Long decode** (`background=true` / `continuation_token`) for a comprehensive plan that may exceed 65k tokens; persist the token and poll.
- **`xhigh`** for hard dependency/priority reconciliation.
- **Parallel tool calls** to read durable stores, flight records, and repository state concurrently.
- **Structured outputs** for a resume plan with explicit dependencies, stop conditions, and authorization boundaries.

**Minimal proposed change**

1. Add a `MissionDossierBuilder` that reads existing stores and produces a hash-addressed dossier plus a compact summary.
2. Use Gemini to propose a resume plan; the plan is **advisory**. `RepositoryRepairController` and `WorkQueueController` remain authoritative.
3. Store the dossier hash, model id, thinking level, token usage, and plan in `DurableStateStore`; never overwrite the original history.
4. If the process dies during a long decode, resume from `continuation_token`; if the token is missing/invalid, fail closed to the last verified checkpoint.

**Measurable verification**

```bash
python -m pytest tests/test_autonomous_loop_persistence.py \
  tests/test_work_queue_process_recovery.py tests/test_bundle_lifecycle.py \
  tests/test_mission_dossier.py -q --no-cov
```

New tests must prove:

- A synthetic 50-step mission is interrupted; resume starts from the exact checkpoint and does not repeat completed steps.
- Conflicting project-state records remain unresolved; the dossier does not silently pick a winner.
- A stale/invalid continuation token falls back to the last verified checkpoint and records a failure.
- The model's plan cannot advance the queue without a verified repair outcome.
- Dossier hash and source references are stable across runs.

**Acceptance:** all offline; no production repair changes; no queue advance from model text alone.

---

### Rank 6 — Recursive self-improvement with Gemini as worker, not judge

**Status:** PARTIAL (RSI evidence contract and sandbox) / DESIGNED Gemini worker.
**Why rank 6:** RSI is a Priority-1 mission, but it is also the highest-risk proposal. The existing evidence contract is the right guardrail.

**Existing anchors**

- `docs/RSI_HARNESS_WEIGHT_SPACE_FOUNDATION.md:7-44` (paired-run evidence contract; no improvement score without distinct revisions; no self-approval; current blockers).
- `barrot_agent/capability_synthesis/engine.py:101+`; `skills.py:117-340`; `sandbox.py`.
- `barrot_agent/orchestration/learning_curriculum.py`; `barrot_agent/evolution/calibration_audit.py`.
- Tests: `tests/test_capability_synthesis.py`, `tests/test_capability_sandbox.py`, `tests/test_capability_cycle.py`.

**What is verified now**

- The sandbox requires an executable-plus-argv test, zero exit code, and policy validation; failed/blocked tests keep a skill `draft`.
- The RSI document explicitly says no model weights have been changed and no mastery benchmark has passed.

**Gemini leverage**

- **`xhigh`** for hard code diagnosis and candidate patch proposals.
- **1M context** for a full repository slice, prior failures, and test evidence.
- **Long decode** for comprehensive evaluation reports; still bounded by the evaluator.
- **Parallel tool calls** for read-only test/log inspection.
- **Structured outputs** for candidate diffs, expected metrics, and rollback plans.

**Minimal proposed change**

1. Gemini proposes candidates; a deterministic evaluator runs paired baseline/candidate measurements on held-out tasks.
2. Promotion requires: distinct revisions, identical named metrics, finite values, explicit directionality/tolerance, no regression, independent approval.
3. Any failure or missing evidence results in `NO_MEANINGFUL_IMPROVEMENT`, `INCONCLUSIVE`, or `BLOCKED`, never `SUCCESS`.
4. No in-place production model patching; no weight changes; no self-approval.

**Measurable verification**

```bash
python -m pytest tests/test_capability_synthesis.py tests/test_capability_sandbox.py \
  tests/test_gemini_rsi_paired.py -q --no-cov
```

New tests must prove:

- Candidate and baseline have different revisions and identical metric names.
- A regression beyond tolerance blocks promotion.
- Missing/malformed evidence does not produce a score.
- The model cannot approve its own candidate.
- Rollback preserves the original artifact and all losing variants.

**Acceptance:** all offline; no production patch; no weight change; no AGI claim.

---

### Rank 7 — Professional audio "listening room" (multimodal critique, not generation)

**Status:** IMPLEMENTED deterministic render/QC / DESIGNED Gemini audio critique.
**Why rank 7:** audio is a Priority-1 mission; Gemini can add a structured listening layer, but it cannot replace deterministic QC or generate audio.

**Existing anchors**

- `barrot_agent/creative/production_pipeline.py:211-287` (brief → track, stems, MIDI, QC, master).
- `barrot_agent/creative/production_qc.py:88-123` (peak, true peak, RMS, phase, duration; explicitly not artistic quality).
- `barrot_agent/audio_evaluation.py:17-202` (level-matched listening copies; no mastering applied; true-peak ceiling).
- `barrot_agent/creative/composer.py`; `midi_export.py`.
- Tests: `tests/test_audio_production_quality_gates.py`, `test_audio_render_integration.py`, `test_musical_dna.py`, `test_audio_level_match.py`.

**What is verified now**

- Deterministic rendering, stems, MIDI, technical QC, and level-matched comparison exist.
- No artistic-quality score is claimed from technical measurements.

**Gemini leverage**

- **Native audio input** for structured critique: arrangement, balance, transitions, masking, vocal intelligibility, reference-track comparison.
- **Multimodal** input combining audio + PDF brief + score image/table.
- **1M context** for a full EP/album session with multiple stems and notes.
- **Parallel tool calls** for per-stem analysis.
- **Structured outputs** for editable production notes and candidate MIDI/arrangement changes.
- **Explicit non-use:** Gemini audio generation is not supported; do not claim it.

**Minimal proposed change**

1. Add an advisory `AudioListeningRoom` that sends level-matched audio excerpts and a structured brief to Gemini; returns notes with timestamps, confidence, and references.
2. Keep `production_qc.py` and `audio_evaluation.py` authoritative for technical pass/fail.
3. Never overwrite production mixes; write critique artifacts to a separate directory.
4. Require a blind A/B protocol for any claim that a change improves the track.

**Measurable verification**

```bash
python -m pytest tests/test_audio_production_quality_gates.py \
  tests/test_audio_render_integration.py tests/test_audio_level_match.py \
  tests/test_gemini_audio_critique.py -q --no-cov
```

New tests must prove:

- Level-matched copies have the intended loudness delta and true-peak ceiling.
- Technical QC pass/fail is unchanged by the critique layer.
- Critique timestamps map to real audio regions; fabricated timestamps are rejected.
- Blinded reviewers cannot distinguish critique-assisted vs. baseline beyond a pre-registered threshold (or the result is reported as inconclusive).
- No audio bytes are persisted to logs.

**Acceptance:** all offline; no generated-audio claim; no production mix overwrite; no new paid service.

---

### Rank 8 — B-ACES skill synthesis and transmutation accelerator

**Status:** IMPLEMENTED deterministic transmutation/skill installer / DESIGNED Gemini drafting.
**Why rank 8:** transmutation is a Priority-1 mission and the repository already has a strong sandboxed skill contract. Gemini can accelerate the authoring, but must not bypass the sandbox.

**Existing anchors**

- `barrot_agent/inbound/transmutation.py:97-142` (stop states, budget), `:902-1109` (domain/hypothesis/plan).
- `barrot_agent/capability_synthesis/skills.py:117-340` (sandboxed skill install; test must pass).
- `barrot_agent/capability_synthesis/catalog.py:71+` (skill/module discovery; overlap detection).
- `barrot_agent/capability_synthesis/engine.py:101+`.
- `scripts/transmute.py` remains **QUARANTINED** and must not be executed or re-enabled.
- Tests: `tests/test_capability_synthesis.py`, `tests/test_transmute.py`, `tests/test_transmute_quarantine.py`, `tests/test_inbound_transmutation.py`.

**What is verified now**

- Query transmutation is deterministic/read-only.
- Skill installation requires a sandboxed test and keeps failures as `draft`.
- The code-variant utility remains quarantined.

**Gemini leverage**

- **1M context** for the existing skill library, agent definitions, and docs to detect overlap before drafting.
- **`xhigh`** for cross-domain capability mapping.
- **Structured outputs** for B-ACES fields: activation, exclusion, inputs, procedure, decisions, outputs, failure recovery, dependencies, security, tests.
- **Parallel tool calls** to inspect catalog, tests, and existing skills.

**Minimal proposed change**

1. Gemini drafts a skill proposal and trigger tests from repository evidence.
2. `CapabilitySynthesizer`/`SkillInstaller` remains authoritative: validate paths, run the sandboxed test, index only on pass.
3. Query transmutation remains deterministic; Gemini output is a proposal, never a mutation of the original request record.
4. Detect overlap with existing skills and reject duplicates or superseded behavior.

**Measurable verification**

```bash
python -m pytest tests/test_capability_synthesis.py tests/test_transmute.py \
  tests/test_transmute_quarantine.py tests/test_inbound_transmutation.py \
  tests/test_gemini_skill_draft.py -q --no-cov
```

New tests must prove:

- Correct activation, false activation, and missed activation are all tested.
- A failed/blocked sandbox test leaves the skill `draft`.
- Duplicate/overlapping skill is rejected or merged, not silently added.
- A new skill cannot widen permissions.
- `scripts/transmute.py` remains quarantined and performs no file I/O.

**Acceptance:** all offline; no new specialist permission; no self-approval; no production skill promotion without test evidence.

---

### Rank 9 — Parallel red-team deliberation

**Status:** PARTIAL (`dual_agent_deliberation.py`) / DESIGNED Gemini parallel.
**Why rank 9:** it improves judgment quality on high-stakes claims, but only after evidence ingestion and provenance are reliable.

**Existing anchors**

- `barrot_agent/collaboration/dual_agent_deliberation.py` (agent reports, evidence packets, deliberation records).
- `barrot_agent/evolution/source_independence.py` (publisher grouping).
- `barrot_agent/evolution/evidence_quality.py` (transparent quality factors).
- `barrot_agent/evolution/evidence_store.py` (claim/source dedupe).

**What is verified now**

- Deliberation scaffolding exists; no evidence of live multi-agent Gemini red-team runs.

**Gemini leverage**

- **Parallel tool calls** for independent source retrieval.
- **`xhigh`** for adversarial critique.
- **1M context** to give each role the same evidence packet without truncation.
- **Structured outputs** for claims, counterclaims, confidence, and unresolved conflicts.

**Minimal proposed change**

1. Run separate roles (bull, bear, neutral, source auditor, reproducibility auditor) with separate contexts.
2. Preserve disagreements and minority reports; no forced consensus.
3. Aggregate with deterministic rules; model output is not independent corroboration.
4. Stop at `SUCCESS_WITH_LIMITATIONS`, `INCONCLUSIVE`, or `BLOCKED` when evidence is insufficient.

**Measurable verification**

```bash
python -m pytest tests/test_dual_agent_deliberation.py \
  tests/test_gemini_redteam.py -q --no-cov
```

New tests must prove:

- Contradictory claims survive aggregation.
- A minority report is retained.
- No fabricated consensus when roles disagree.
- Model-generated claims are not counted as independent sources.
- No forecast/trading action is triggered.

**Acceptance:** all offline; no forced consensus; no action beyond analysis.

---

### Rank 10 — Measured capability router and shadow benchmark

**Status:** PARTIAL (provider selection/fallbacks) / DESIGNED unified router.
**Why rank 10:** routing is valuable only after the adapter, context lane, and evaluation harness exist. Premature routing would optimize unmeasured behavior.

**Existing anchors**

- `scripts/barrot_agent.py:70-119` (DeepSeek/Groq/local provider selection).
- `scripts/barrot_agent.py:370-415` (explicit zero-cost fallback specs; Gemini OpenAI-compatible route with `gemini-3.1-flash-lite`).
- `hf_space/app.py:259-291` (one explicitly configured `BRAIN_PRIMARY`, no silent fallback).
- `shared_runtime.py:1027-1145` (`ProviderClient`, retry, watchdog).
- `tests/test_barrot_agent_script.py`.

**What is verified now**

- Provider selection is explicit and fail-closed; there is no measured capability router.
- Gemini appears as an optional fallback, not as a native capability.

**Gemini leverage**

- **Thinking levels** make cost/quality routing meaningful: low for classification, high for tool loops, xhigh for hard tasks.
- **1M context** for large evidence tasks.
- **Long decode** for report generation.
- **Multimodal** for audio/PDF/video tasks.
- **Batch/Flex/Priority** options exist per provider docs; do not add paid services without approval.

**Minimal proposed change**

1. Define measured capability profiles per provider/model from shadow benchmarks: quality, latency, cost, failure rate, context, modalities, data class.
2. Route by task class, not by model reputation.
3. Require explicit opt-in and authorization for each provider; no silent fallback.
4. Record route decisions and outcomes in `ExecutionRecord` for audit.

**Measurable verification**

```bash
python -m pytest tests/test_barrot_agent_script.py tests/test_provider_routing.py \
  tests/test_provider_shadow.py -q --no-cov
```

New tests must prove:

- Routing uses measured metrics, not hardcoded assumptions.
- Unknown provider/capability fails closed.
- No unauthorized fallback; no credential leakage.
- Cost/latency thresholds are enforced before dispatch.
- Shadow results are reproducible and stored with exact revisions.

**Acceptance:** all offline; no new paid service; no alternate provider without explicit configuration.

---

## 5. Protected surfaces and invariants

These are hard constraints for every proposal above.

### 5.1 `core/hrm_ternary.py`

- Keep deterministic. Do not introduce random seeds, wall-clock time, network calls, or model outputs that change the resolver's matrices.
- Do not feed raw Gemini text directly into HRM. Only pre-validated signals may enter.
- Verification: `tests/test_hrm_ternary_v2.py`; repeated-call hash `18e7b7f4...` recorded above.

### 5.2 XRP forecast gate and signal pipeline

- No directional forecast until the existing readiness gate passes (`forecast_ledger.py`, `readiness_evaluator.py`).
- Do not modify `scripts/emit_signal.py`, `scripts/market_scan.py`, Gumroad scripts, or `hf_space/app.py` as part of this program.
- The repository currently states the public paid signal endpoint is retired/NOT_ISSUED (`hf_space/app.py:688-694`). Any external live `$9.99/mo` pipeline is unverified and must be treated as protected.
- Gemini may produce research evidence, never a forecast or trade instruction.

### 5.3 Databricks

- `barrot_agent/orchestration/deploy_databricks.py` creates a **paused** job and refuses to modify/start existing jobs. Do not run it without explicit deployment authorization.
- `barrot_agent/orchestration/mcp_databricks.py` can submit render jobs; do not use it for this blueprint.
- The repo example host is Azure (`adb-...azuredatabricks.net`); no AWS-specific Databricks configuration was found. Do not claim "AWS Databricks logging" without evidence.
- Do not write to Databricks from any Gemini-driven path.

### 5.4 Hugging Face Space

- `hf_space/app.py`, `hf_space/gemini_client.py`, `hf_space/sentiment.py` are deployed surfaces. Do not redeploy or change model/provider defaults without explicit authorization.
- `tests/test_duplicate_shims.py:124-127` requires `hf_space/gemini_client.py` to be byte-identical to the canonical module. Any canonical change must mirror and pass this test.

### 5.5 Secrets and data class

- `GEMINI_API_KEY` is absent. Do not invent one, commit one, or place it in prompts/logs.
- Use a dedicated secret store/environment; verify only the name, never the value.
- Free-tier Gemini data may be used to improve Google products. Do not send proprietary audio stems, non-public XRP research, personal data, or credentials to the free tier without a data-class review.
- No paid tier activation without explicit approval.

### 5.6 Authorization and claims

- No deployment, publication, secret rotation, paid service, paper trade, or real-money action.
- No claim of AGI, consciousness, hardware capability, or production readiness.
- No claim that a provider is "connected" until authentication and an actual data-flow test pass.
- OpenCode's current `barrot` agent policy says use only `opencode/deepseek-v4.1-flash-free` and do not use an alternate provider/credential/fallback (`opencode.json:65-83`). Enabling Gemini as a runtime provider is a separate explicit configuration change, not part of this docs-only task.

---

## 6. Implementation sequence

| Phase | Work | Gate |
|---|---|---|
| **0. Probe** | Add offline capability/profile tests; verify no-key behavior; record exact model ids and levels | All tests pass without network/key |
| **1. Foundation** | Rank 1 native adapter + Rank 2 context profiles | Mocked tool/multimodal/long-decode tests pass; existing suites unchanged |
| **2. Evidence** | Rank 3 MMI multimodal + Rank 4 XRP evidence room | Ledger verifies; leakage tests pass; no forecast issued |
| **3. Continuity** | Rank 5 mission dossier + Night-Watcher resume | Interrupt/resume test proves no repeated/lost work |
| **4. Improvement** | Rank 6 RSI + Rank 7 audio + Rank 8 skills + Rank 9 red-team | Paired evaluation, sandbox, blind audio, disagreement preservation |
| **5. Routing** | Rank 10 measured router + shadow benchmark | Measured metrics; no unauthorized fallback |

Each phase must land as a small, additive change with focused tests and no production-pipeline modification. The first live Gemini call is a separate authorization event after Phase 1 offline tests pass.

---

## 7. Benchmark and acceptance summary

| Proposal | Primary metric | Minimum acceptance | Dependency |
|---|---|---|---|
| 1. Native adapter | Tool round-trip correctness; metadata completeness | 100% tool IDs/args preserved; 0 secret leaks; all mocks pass | None (offline) |
| 2. Context lane | Request size vs. profile; retrieval relevance | Never exceed profile; default caps unchanged; cost under ceiling | None (offline) |
| 3. MMI multimodal | Extraction F1; ledger validity | F1 ≥ 0.85 on fixture; ledger verifies; no false COMPLETE | None (offline) |
| 4. XRP evidence room | Leakage violations; contradiction retention | 0 post-cutoff documents; contradictions retained; no forecast row | None (offline) |
| 5. Mission dossier | Resume correctness | 0 repeated completed steps; 0 lost conflicts | None (offline) |
| 6. RSI | Paired delta; regression rate | Positive delta with no regression; rollback preserved | None (offline) |
| 7. Audio listening room | Blind preference; technical QC | Technical QC unchanged; result reported honestly | None (offline) |
| 8. B-ACES accelerator | Trigger accuracy; sandbox pass | Correct/false/missed activation tested; failed test stays draft | None (offline) |
| 9. Red-team | Disagreement retention; calibration | Minority report retained; no forced consensus | Rank 3 |
| 10. Router | Quality/latency/cost by task | Measured, reproducible; no unauthorized fallback | Ranks 1–2 |

---

## 8. Open questions and unresolved evidence

1. **Is a Gemini API key actually available outside this process?** Current process and `.env` say no. A shell profile or external secret store may hold one; that must be verified explicitly without printing the value.
2. **Which Gemini tier is authorized?** Free tier has data-use implications; paid tier costs money. No authorization for paid tier was found.
3. **Does the live account have long-decode/background entitlement?** Provider docs say the model supports it; entitlement and quota are unverified.
4. **Is the `$9.99/mo` Gumroad XRP pipeline live outside the repository?** The repository says the public paid signal endpoint is retired/NOT_ISSUED. External state is unknown.
5. **Is "AWS Databricks" accurate?** The repo uses a generic Databricks SDK with an Azure example host. No AWS-specific evidence was found.
6. **Can Gemini's multimodal extraction meet the XRP evidence standard?** Unknown until a labeled benchmark is run. Do not assume.
7. **Will `xhigh` improve hard tasks enough to justify cost/latency?** Must be measured at all four levels with a high `max_output_tokens`; do not assume.
8. **Can the HF Space mirror remain byte-identical if the canonical client grows?** This is a design constraint; a separate native adapter module avoids bloating the mirror.

---

## 9. Exact commands used for this inspection

```bash
pwd
git status --short --branch
git log -1 --format='%H %ci %s'
env | grep -iE '^(GEMINI|GOOGLE|VERTEX|OPENCODE|AWS|HF_|HUGGING)'
sed -E 's/^([A-Za-z_][A-Za-z0-9_]*)=.*/\1=<redacted>/' .env
grep -rIl -E 'GEMINI_API_KEY|gemini-|thinking_level|continuation_token|Interactions API|hydrogen' .
grep -rIl -E 'DurableWorkStore|WorkQueueController|SyncController|RepositoryRepairController|NightWatcher|night_watcher' barrot_agent core tests scripts
python -m pytest tests/test_gemini_client.py tests/test_mmi_contract.py tests/test_mmi_execution.py tests/test_hrm_ternary_v2.py -q
python -m pytest tests/test_repository_repair.py -q
python - <<'PY'  # direct Gemini client probe; output recorded above
...
PY
python - <<'PY'  # HRM determinism probe; hash recorded above
...
PY
```

No commit, push, merge, deployment, secret rotation, Databricks write, HF Space redeploy, Gumroad change, or live Gemini call was performed.

---

## 10. Bottom line

Barrot's fastest credible route toward general-purpose capability is **not a bigger prompt**. It is a tighter loop:

**native multimodal evidence → measurable context budgets → provenance-preserving MMI → durable long-horizon state → paired evaluation → only then broader autonomy.**

Gemini 4 Hydrogen is a strong fit for the middle of that loop because it combines 1M context, four thinking levels, long decode, parallel tools, and native multimodal input. But the repository currently implements only a text-only slice of that envelope, and the API key is absent. The correct next action is **Phase 0/1 offline**: build the native adapter and context-profile tests with mocked transport, prove them in Termux/pytest, and only then request a scoped live-key probe.

The top five highest-leverage proposals are:

1. **Native Gemini capability adapter** — unlocks tools, multimodal, `xhigh`, metadata, and long decode behind the existing `ProviderClient`/`ScriptBrain`.
2. **Provider-aware 1M context lane** — removes the 4,800/6,500/14,000-token bottlenecks without weakening default safety.
3. **MMI multimodal ingestion** — turns PDFs, tables, audio, and video into hash-linked, contradiction-preserving evidence.
4. **XRP point-in-time evidence room** — feeds the existing readiness gate with richer evidence while issuing no forecast.
5. **Night-Watcher durable mission dossier** — uses 1M context and long decode for resumable long-horizon continuity.

Everything else (RSI, audio, B-ACES, red-team, routing) is valuable but should follow those foundations.
