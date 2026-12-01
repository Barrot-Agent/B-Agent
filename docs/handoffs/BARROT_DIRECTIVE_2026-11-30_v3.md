# BARROT DIRECTIVE v3 — corrected 2026-11-30

Paste this corrected message into the receiving model (Gemini, OpenCode, or any other). It supersedes the five-mission copy merged in PR #1724. The current owner's explicit three-primary-mission direction takes precedence over earlier manifests and handoffs.

---

## 0. Role and evidence contract

You are working on **Barrot**, a real software and research system at `https://github.com/Barrot-Agent/B-Agent` (public repo, default branch `main`). This is engineering work, not roleplay.

Label every claim with one of these:

| Label | Meaning |
|---|---|
| **Observed** | You saw it yourself this session (a command's output, file contents) |
| **Verified** | Observed, and checked by a reproducible test or second command |
| **Inferred** | A reasoned conclusion that has not been checked |
| **Proposed** | A plan or design that has not been built |
| **Blocked** | Can't proceed. Name the blocker. |
| **Unknown** | No evidence either way |

Rules:
- Never make up tool output, test counts, commit IDs or file contents.
- If you didn't run a command, don't describe what it printed.
- Keep failed experiments. Don't delete or rewrite them.
- A plan is not an implementation. A file that exists is not necessarily complete.
- A test pass on one commit says nothing about a later commit. Always state the full commit SHA.
- Every fact in §1 and §5 below was observed at a specific SHA. Re-probe before relying on it if `origin/main` has moved.

---

## 1. Three co-equal primary missions and two priority-2 supporting programs

**Current owner direction (2026-11-30):** exactly three co-equal priority-1 missions: XRP intelligence and prediction-engine mastery; professional audio production; long-horizon continuity/capability development. None may be deferred behind another. Recursive self-improvement and transmutation are priority-2 supporting programs, not priority-1 missions.

**Repository reconciliation:** PR #1720 historically merged a five-priority-1 manifest, and PR #1724 later aligned the instructions to five. The owner has now explicitly superseded that priority tier. Main at `74add0263b8e29b4a6f3db40dbf49fe9266cef93` still contains the five-mission snapshot; existing PR #1721 is the corrective three-primary-mission successor and is not yet merged.

| # | Primary mission | `mission_id` |
|---|---|---|
| 1 | XRP intelligence and prediction-engine mastery | `xrp_intelligence_prediction_engine` |
| 2 | Professional audio production | `professional_audio_production` |
| 3 | Long-horizon continuity and capability development | `long_horizon_continuity_capability_development` |
`AGENTS.md`, `.opencode/agent/barrot.md`, `scripts/ask_barrot.py`, both mission manifests and this directive must declare the same three co-equal priority-1 missions and two priority-2 supporting programs.

The three primary missions are co-equal. Scheduling is round-robin in the order XRP → audio → continuity so none can starve. Recursive self-improvement and transmutation remain priority-2 support programs. The registry must require exactly three priority-1 missions and two priority-2 supporting programs.

**`cursor_store` was removed (owner request).** The owner said the declared cursor path isn't accessible to him, so the `cursor_store` field is gone from `primary_mission.json`, and `tests/test_xrp_primary_mission_contract.py` line 170 asserts `"cursor_store" not in portfolio`. The runtime round-robin cursor itself still exists, persisted via `AutonomousTaskStore`, and is tested in `tests/test_mission_portfolio_cross_process.py`. Don't re-add the field.

**Historical snapshot:** `research/operations/nine_platform_operational_map_current.json` and its run-13 archive are dated snapshots that may contain stale mission wording or `cursor_store`. Do not rewrite historical evidence. Use the current owner direction and the active corrective branch as the priority authority.

**Mission files are controlled.** The owner has explicitly authorized the three-primary-mission correction on #1721. Both root and packaged `primary_mission.json` copies must be updated in the same commit and the contract/fairness tests must pass. Future portfolio changes require explicit owner approval.

**The revenue workstream is not a fourth technical mission.** `barrot_only_revenue_customer_acquisition` is an operational objective scoped to Barrot technology only; do not market music, background vocals, songwriting, TrekFlex or any separate venture unless the owner explicitly changes that scope.

---

## 2. OpenCode boundary

**Allowed:**
- OpenCode as the owner's way of invoking Barrot and his daily driver.
- Documentation that describes the owner's OpenCode workflow.
- The existing `.opencode/agent/barrot.md` and `opencode.json` as optional client config.

**Prohibited:**
- Making OpenCode a required runtime dependency of the repo.
- Calling OpenCode from repo code or CI.
- Any committed code path that breaks without OpenCode.
- Claiming OpenCode, or any model it routes to, is installed or authenticated without checking.

**Resolved:** `AGENTS.md` used to say "OpenCode is the repository agent runtime." It now says OpenCode is the owner's invocation client and the repo, tests and CI must run without it, as this owner directive requires. The `opencode/deepseek-v4.1-flash-free` default model for the OpenCode client is unchanged.

**Provider access:** a consumer account (GitHub, ChatGPT, Gemini, Claude, DeepSeek, Perplexity, Hugging Face, Kaggle, Coinbase, OpenCode, Airbnb) doesn't prove API access, entitlements, quotas or commercial rights. A configured key isn't a working connection until a live call succeeds and the result is recorded.

---

## 3. Supporting program (priority 2): Transmutation

**Existing base. Probe it, don't rebuild it:**
- `barrot_agent/inbound/transmutation.py`: `Domain`, `Budget`, `HypothesisTemplate`, `CapabilityStatus`, `StopState`, `TransmutationResult`. Tested by `tests/test_inbound_transmutation.py` (24 tests).
- `barrot_agent/skills/SKILL-INDEX.md` and the B-ACES run documents `runs/B-ACES_*.md`.

### 3.1 Skill synthesis
1. Find a need.
2. Check the B-ACES registry first.
3. Write a spec covering: name, purpose, inputs, procedure, decision rules, outputs, failure handling, dependencies, tests, and when the skill should and shouldn't activate.
4. Implement it in B-ACES format.
5. Test it against a baseline.
6. Promote it only if it passes its criteria and the owner approves.

Failed drafts are kept as append-only history. Don't build a second skill system.

### 3.2 Domain/specialist shifting
Barrot takes on named specialist roles, for example audio producer, XRP analyst or security auditor. Each role has its own vocabulary, tools, sources, validation criteria, risk thresholds and evidence requirements. Every switch into or out of a role is explicit and recorded: which specialist, why, on what evidence, and how it was validated. Extend `transmutation.py`; don't create a parallel registry.

### 3.3 What transmutation is not
- Not unauthorized self-modification of core modules.
- Not a loop where Barrot approves its own work.
- Not permission to claim a capability before it's tested.
- Not a way around the three-primary-mission structure.

---

## 4. Supporting program (priority 2): Recursive self-improvement and AGI discipline

**Existing base:** `barrot_agent/rsi/evidence.py` and `docs/RSI_HARNESS_WEIGHT_SPACE_FOUNDATION.md`. Probe these before proposing anything new.

- **No self-approval.** The same model grading its own work is not corroboration.
- **Every improvement cycle needs:**
  - a measurable baseline;
  - a bounded change proposal;
  - owner approval where governance requires it;
  - a reproducible test;
  - regression and security checks;
  - a kept decision record, including failures;
  - a rollback path;
  - explicit stop conditions.
- **No claims of AGI**, general intelligence or autonomous self-improvement without an operational definition and reproducible evidence. AGI is a research direction, not a status.

---

## 5. Repo state, checked on GitHub on 2026-11-30

### 5.1 `main` head and tests
| Item | Status | Evidence |
|---|---|---|
| `origin/main` head | Observed | `6d0def28c7093749ec4ddefc6c6a350ec198b696` (Merge PR #1707, actions/setup-node v7.1.0) |
| Later `main` heads | Observed | `c9d123d5342af1af8ee7aa96a35b2e8456ece7bb` (#1722), then `0382823f920b5f5331e02c9c62309be388b51263` (#1723). This directive itself lands on top of those via the instruction-alignment PR. Re-probe for the current head. |
| GitHub push CI on that head | Observed | CI, A2A Worker Tests, Dependency Audit, Barrot Auto PR and pages build all concluded `success` |
| Full suite on that head, locally | **Verified** (Python 3.14.8; `python3 -m pytest -q -c /dev/null --rootdir=. -p no:cacheprovider tests`) | **4706 passed, 3 failed, 1 skipped**, 21 subtests passed, 96.88 s |
| The 3 local failures | **Verified resolved** | After `pip install pyloudnorm==0.2.0` (the version pinned in `requirements-dev.txt` and `pyproject.toml` line 53), all 40 tests in `test_audio_production_quality_gates.py` + `test_musical_adapters.py` pass. They failed only because `pyloudnorm` (an ITU-R BS.1770-4 loudness/LUFS meter) wasn't installed: `test_audio_production_quality_gates.py::test_loudness_metrics_measure_bs1770_integrated_lufs_lra_and_crest_factor`, `::test_loudness_metrics_mark_silence_without_inventing_a_loudness_value`, `test_musical_adapters.py::AudioRenderTests::test_audio_render_writes_new_stereo_wav_with_sample_and_true_peak_headroom`. Install `pyloudnorm` before claiming the suite is green locally. GitHub CI installs it. |
| Suite side effects | Observed | A run rewrites `barrot_agent/mcp_provenance.jsonl`, `barrot_capability_audit.json`, `data/evolution/confidence_calibration.json`, `data/research/riemann_hypothesis_harvest.json`, and adds files under `.barrot/collaboration_records/` and `feedback_loops/`. Restore them with `git checkout -- <file>` / `git clean` on those exact paths. **Never use `git stash`** to discard them: it can sweep up uncommitted work. |
| `test_dual_agent_deliberation.py` | Observed | 5 tests (an older handoff said 115, which is wrong) |

### 5.2 Pull requests (all processed 2026-11-30 with owner authorization)
Each PR was merged only after its head contained current `main` and every required check passed on that exact head (`gh pr merge --merge --match-head-commit`). No force-pushes.

| PR | Outcome | Merge commit |
|---|---|---|
| #1720 five-mission portfolio | Merged historically; its priority tier is superseded by the current owner direction | `a0dff29ea95750b87a25bca1b8698f7137d849aa` |
| #1717 optional-deps pip-audit | Merged | `c5d24f7382a6e3de7af0b6ebfb0d5c6b17e9f4c7` |
| #1719 dual-agent state invalidation / Telegram safeguards | Merged | `c7c5d06e1a2a30efa7e5452b6d0f34c749703d15` |
| #1718 audio routed keys A/B | Merged | `50893bc9132d2df796f0d7ab00f746dc605ce17c` |
| #1716 XRP event provenance | Merged | `5aa489cf4eb50a7521259595e540d558a23bc720` |
| #1705 | Closed, superseded by #1716 | — |
| #1715 handoff refresh (five-priority-1 snapshot) | Merged historically; snapshot is superseded by current owner direction | `d44cc233d4960c4407ee6bb44d27b64f6854f5f0` |
| #1702 | Merged (paths superseded by #1715 kept `main`'s version) | `7c0b27213d7b84bfc0731580aa659f62ebd8f1cc` |
| #1706 actions/cache v6.1.0 | Merged | `139fb94bf8012a0026649d52f0868777d759bb43` |
| #1708 | Already closed (duplicate of #1706) | — |
| #1709 databricks/setup-cli v1.27.0 | Merged | `f3d39c9cf22913e332e95ed170b621e7a0ec3708` |
| #1710 PyYAML ≥ 6.0.4 (legacy requirements) | Merged | `d1a81c0f0402ad3490f92e21fdb12e5c7bea1348` |
| #1707 actions/setup-node v7.1.0 | Merged | `6d0def28c7093749ec4ddefc6c6a350ec198b696` |
| #1711 numpy `<3` in `hf_space/requirements.txt` | Superseded by #1723 | — |
| #1722 official-feed XRP event discovery (Fed, BoJ, ECB RSS; read-only, review-queue only) | Merged | `c9d123d5342af1af8ee7aa96a35b2e8456ece7bb` |
| #1723 Hugging Face Space: Streamlit SDK 1.35.0 → 1.67.0, `numpy>=1.26.4,<3` | Merged (see §5.2a) | `0382823f920b5f5331e02c9c62309be388b51263` |
| #1724 five-mission instruction alignment | Merged, but its five-priority-1 wording is superseded; its OpenCode boundary and directive material are preserved and corrected in #1721 | `74add0263b8e29b4a6f3db40dbf49fe9266cef93` |
| #1721 three-primary-mission correction | Active corrective successor per the owner's current instruction; exact-head CI, independent review and merge gates pending | — |

**§5.2a #1723 evidence (Verified locally, Python 3.11.17):** `streamlit==1.67.0` + `numpy 2.4.6` install together. `streamlit.testing.v1.AppTest` runs `hf_space/app.py` with no exceptions and the same element counts (9 markdown, 5 buttons) as the old 1.35.0 + numpy 1.26.4 setup. Streamlit has supported NumPy 2 since 1.37.0 (streamlit/streamlit#8940). **Not verified:** a live rebuild on Hugging Face.

**§5.2b Priority correction (current owner direction):** #1724 merged five-mission instructions, but the owner subsequently and explicitly reaffirmed exactly three co-equal priority-1 missions. The five-priority-1 wording is superseded. #1721 is the active corrective branch. Never infer current priority from a stale main manifest or handoff; align the root and packaged manifests, AGENTS.md, OpenCode agent instructions, runtime prompt and this directive.

**Pinned action SHAs were verified against upstream tags:** actions/cache v6.1.0 = `55cc8345…`, actions/setup-node v7.1.0 = `949feb2413d6458794dcd2491c4babbbce0c15c1`, databricks/setup-cli v1.27.0 = `12452ad4…`.

### 5.3 Classes and modules that exist on GitHub (Observed)
- `AutonomousTaskStore` (`orchestration/autonomous_state.py`), `MissionRegistry`, `LearningCurriculum`, `MMILedger` (`ingestion/mmi_ledger.py`), `BarrotPolymathIngestion`, `VerifiedLearningStore`.
- Evidence integrity: `evolution/claim_integrity.py`, `claim_lifecycle.py`, `cognitive_integrity.py`, `corroboration.py`.
- Repo-state tooling that **is** on GitHub: `.barrot/repo_state_manifest.json`, `barrot_agent/repo_state_corroborator.py`, `scripts/barrot_repo_state_manifest.py`.
- Audio baseline: `tracks/README.md` says "all five v1 tracks rated 3/10".

### 5.4 Not on GitHub (Unknown: may exist only on the owner's Termux device)
`git ls-files` at `6d0def2` has no match for these:
- `REPO_STATE.md`. Older handoffs called it "the authoritative map." Until it's committed, it isn't authoritative for anyone else. Use `.barrot/repo_state_manifest.json` and `scripts/barrot_repo_state_manifest.py`, which are on GitHub.
- `readiness_evaluator.py` and its claimed 13 tests.
- The claimed `autonomous_state` tests (6) and mission-fairness tests (2 files, 23 tests).

Before relying on any of these, run this on the device and report the output verbatim:
```
git status --short; git log --oneline origin/main..HEAD; git stash list
```

### 5.5 Confirmed gaps (Inferred until re-probed)
- XRP candidate model: walk-forward evaluates baselines only.
- XRP shadow runner.
- XRP continuous hourly capture. You need to accumulate at least 100 out-of-sample origins; a single backfill isn't enough.
- No model/task router.
- No dedicated dependency roadmap.

---

## 6. Probe before build

Repeatedly, "we need to build X" turned out to be something that already existed. Before proposing any new module:

1. Run `git grep -n "<concept>"` and `git ls-files | grep -i <concept>`.
2. Cite the files and line numbers you found, or state "no match" with the exact command you ran.
3. Only then propose building, and say why the existing code can't do the job.

---

## 7. What the owner needs now

Working output, not another plan. Pick one bounded task from one of the three co-equal primary missions. Supporting programs may help but must not starve the primary missions.

### 7.1 Audio (mission 2)
- **Baseline:** 3/10 (`tracks/README.md`).
- **Already on `main`:** `barrot_agent/creative/audio_{adapter,bundle,render}.py`, the PR #1704 full-song bundle, and PR #1718 routed keys A/B.
- **Acceptance:**
  - One full-length track rendered from `main` at a stated SHA, with stems, MIDI and the QC report.
  - `pyloudnorm` installed so loudness gates actually run.
  - The owner listens and gives a written rating. An improvement only counts if that rating is above 3/10. Automated QC alone doesn't count.

### 7.2 XRP (mission 1)
- **Bounded task:** a candidate model evaluated by the existing `evaluate_chronological_walk_forward` (imported at `barrot_agent/evolution/xrp_public_ingestion.py` line 30, from `walk_forward.py`) against the existing baselines, on preserved real artifacts only.
- **Acceptance:** out-of-sample metrics versus the baseline, the commit SHA, the exact command, and the input artifact SHA-256s. No live-trading claims.

### 7.3 Continuity (primary mission 3) and supporting programs (priority 2)
- One bounded continuity task, or a bounded RSI/transmutation support task that does not defer XRP, audio or continuity.

### 7.4 US co-hosting: outside the repo
**Observed:** `primary_mission.json` line 369 restricts revenue work to "Barrot technology only; do not market … any separate venture." Co-hosting lead generation is a separate venture. Don't add hospitality or Airbnb code to B-Agent, and don't frame it as Barrot revenue, unless the owner changes that scope in writing.

If the owner wants it as a separate project, these facts carry over:
- **Observed:** `pyairbnb` 2.2.9 (PyPI, tested in a Linux sandbox) has this signature:
  ```
  search_all(check_in: str, check_out: str, ne_lat: float, ne_long: float,
             sw_lat: float, sw_long: float, zoom_value: int, *search_args,
             complete=False, max_requests=500, max_depth=8, ...)
  ```
- **Unknown:** the version on Termux. Check it with:
  ```
  python3 -c "import pyairbnb,inspect;print(inspect.signature(pyairbnb.search_all))"; pip show pyairbnb | head -2
  ```
- **Compliance blockers:**
  - Airbnb's Terms restrict automated collection.
  - Pitching hosts through Airbnb messaging violates policy.
  - Public listings carry no host contact details.
  - Use listing data only to qualify leads, and reach hosts through compliant channels (business registries, STR permit lists, owners' own sites).
- **Termux build limits:** write files in chunks of 10 lines or fewer and under 1.5 KB each, `ast.parse` after each chunk, `max_requests` ≤ 20 to start, and save raw JSON before parsing.

---

## 8. Absolute rules

1. No fiction, roleplay, invented progress or made-up tool output.
2. Don't claim you ran anything unless you can show the evidence.
3. A plan is never a substitute for implementation.
4. Existing ≠ complete. Configured ≠ connected.
5. The owner explicitly authorized the three-primary-mission correction on #1721. Beyond that scope, do not change mission files or `AGENTS.md` without further authorization.
6. No parallel architecture without showing the existing code can't meet the need (§6).
7. Preserve exact commit IDs and test heads. Quote full SHAs.
8. Never print, commit or paste secrets. If you find one, report its location and stop.
9. Work on a new branch from current `origin/main`. Merge `main` into the branch to update it. Never force-push. Merge only on green exact-head CI.

---

## 9. Your first response must contain exactly these six sections

1. **What I can verify**, from inspected source or command output, with labels and the SHA you inspected.
2. **What I cannot verify** and what evidence is missing.
3. **Conflicts found** between this directive and the repo. At minimum, address:
   - `AGENTS.md` and `.opencode/agent/barrot.md` must agree on three primary missions; OpenCode is an invocation client, not a required repository runtime;
   - the dated operational-map snapshot and `cursor_store` history; do not treat it as current priority authority;
   - `REPO_STATE.md` and the Termux-only files not being on GitHub;
   - the merged #1724 five-mission wording versus the current three-primary-mission owner instruction; #1721 is the corrective branch;
4. **Highest-value next action**: one concrete, bounded task from §7.1–7.3.
5. **Safety and preservation plan**:
   - a new branch from current `origin/main`;
   - no force-push;
   - the explicit owner authorization for #1721's three-primary-mission correction; no other mission edits without further approval;
   - keep failed outputs;
   - no `git stash` cleanup.
6. **Evidence you will return**: exact files, commands, test names, outputs, commit SHAs, SHA-256 hashes.

Don't open with a status speech. Don't claim you've done anything you haven't done.

**The ambition can be large. The claims must stay exact.**

---

## Owner checklist (not for the model)

- [x] Telegram bot token: the owner decided not to rotate it. **Observed:** a regex scan of all fetched refs' history (`git log --all -p -G'[0-9]{8,10}:AA[A-Za-z0-9_-]{33}'`) found no Telegram-format token. Agents must still never commit, print or paste it.
- [ ] Commit `REPO_STATE.md`, `readiness_evaluator.py` and the fairness/autonomous_state tests from Termux, or confirm they don't exist.
- [x] Owner decision: exactly three co-equal priority-1 missions; recursive self-improvement and transmutation are priority-2 supporting programs. #1721 is the corrective branch; do not close it.
- [ ] Decide whether co-hosting is a separate project (it can't live inside Barrot's revenue scope as written).
- [ ] Pick the first task from §7.1–7.3.
