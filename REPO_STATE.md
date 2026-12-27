# Barrot — Repository State

> **Current reconciliation — 2026-12-27 (main: 0bdb04cb8630d37b2383535cb920f7a25bd528c7).**
>
> This section supersedes the historical inventory below wherever it conflicts. The remainder of this file was last substantively audited on 2026-11-27 and is not a current-main inventory.
>
> **Canonical mission contract:** `AGENTS.md` on current main defines exactly five co-equal priority-1 missions: (1) XRP intelligence and prediction-engine mastery, (2) professional audio production, (3) long-horizon continuity and capability development, (4) recursive self-improvement (RSI/AGI), and (5) transmutation. Barrot V3, MMI and CAC-001 are shared foundations, not additional missions.
>
> **Current main evidence**
>
> - Main HEAD: `0bdb04cb8630d37b2383535cb920f7a25bd528c7` (latest commit visible in GitHub's main commit history, 2026-12-25).
> - Exact-head push workflows retrieved for that SHA: CI run `51813814452` PASSED; Dependency Audit `51813814450` PASSED; Barrot Auto PR `51813814460` PASSED. These results validate those three workflows only; they do not prove every scheduled workflow or mission acceptance criterion.
> - New cross-domain ingestion implementation: `barrot_agent/science/barrett_ingest.py`, introduced by the 2026-12-25 commit. It retrieves OpenAlex works, extracts claims, classifies mechanisms, scores cross-domain pairs and writes proposal events to the MMI ledger. Its own commit records 16 claims, 22 pairs and 4 proposals in a dry run; two proposals were explicitly described as weak due to fragment subjects. This is an initial implementation, not validated scientific discovery or generalizable transmutation.
> - Current open PR listing retrieved 2026-12-27: #1787 (draft/non-mergeable evidence-ledger and research/transmutation work) and #1727 (audio sample rendering and rights receipts). Preserve both; do not merge wholesale. PR #1787 has substantial divergence/conflicts according to its PR record.
> - Security history: PR #1785 was merged on 2026-12-23, then commit `52cc39911e3b4cfc281d8f1258210574c96aebd9` reverted that merge. Current main therefore again contains the scheduled `barrot-pr-automerge.yml` workflow with `contents: write` and `pull-requests: write`, and `continuous-discovery-flywheel.yml` with `contents: write` and `git push -f`. This conflicts with the owner's no-force-push and governed-merge requirements. The actual workflow files were fetched from current main on 2026-12-27. Effective branch protection was not inspected in this run; do not claim it was bypassed.
> - Workflow audit `docs/WORKFLOW_AUDIT_2026-12-23.md` and the historical sections below are stale where they say PR #1785 is pending/awaiting merge or describe the pre-December 25 state. Re-audit before relying on workflow counts or classifications.
>
> **Mission evidence / next milestones**
>
> 1. **XRP intelligence:** ingestion and forecast-readiness components exist, but this run did not validate a current forecast, point-in-time leakage controls, calibration or a shadow evaluation. Next: inspect latest XRP ingestion artifact and receipt chain; establish source independence and chronological test evidence. Resource: repository/data inspection; no external spend authorized.
> 2. **Professional audio:** production and QC code/tests exist; PR #1727 remains open for brief-declared WAV samples and rights receipts. No complete owner-accepted professional deliverable was verified in this run. Next: inspect PR #1727 against current audio engine, tests, rights provenance and aligned-export requirements. Resource: audio rendering/analysis compute.
> 3. **Long-horizon continuity:** canonical operating contract exists, but this inventory was stale. Next: reconcile this file and the workflow audit with current main, then prove independent-process state recovery using existing tests rather than building a duplicate store. Resource: local CI/test compute.
> 4. **RSI / AGI:** bounded experiment and verification infrastructure exists; no independent held-out generalization result was verified in this run. Next: validate a frozen baseline and adversarial fixtures for the existing research/experiment cycle. Resource: test compute.
> 5. **Transmutation:** `barrett_ingest.py` is implemented and committed; its own first dry run disclosed weak fragment claims. Next: improve claim completeness and source-level deduplication, and test unfamiliar-domain transfer before promoting proposals. Resource: OpenAlex public retrieval and local test compute.
>
> **Shared foundation map:** Barrot V3 = execution/orchestration/safety/provenance/verification/governance; MMI = shared ingestion and provenance method; CAC-001 = shared cognitive architecture/substrate. None is a sixth mission.
>
> **Platform capability map:** The repository's `AGENTS.md` says GitHub, Docling and SearXNG declarations are not proof of live connectivity; GitHub MCP authentication is unverified, Docling and local SearXNG have not been launched/tested in the documented state. External inference providers are not declared in `opencode.json`. Do not claim Claude, Grok, Gemini, Copilot, Codex, Hugging Face, Kaggle or Databricks live connectivity without fresh authentication and data-flow tests. The connected GitHub app used for this run is separate from Barrot's own OpenCode MCP credentials.
>
> **Exact next executable task:** prepare a narrowly scoped security correction on an isolated branch: quarantine scheduled auto-merge; remove scheduled discovery write permission and force-push persistence in favor of versioned artifacts; add/retain regression tests. Inspect effective branch rules and exact-head checks before merge. Do not change main directly or rewrite shared history. The owner has authorized ordinary tested repository engineering, but deployment, external publication, outbound communication, financial action and destructive/irreversible operations remain separately gated.
>
> **Completed investigation ledger:** (a) five-mission charter exists in current `AGENTS.md`; (b) current `REPO_STATE.md` historical body is stale; (c) PR #1785 merged then reverted; (d) current two scheduled workflow files retain write-capable behavior; (e) current open PR list contains #1787 and #1727; (f) latest visible main commit's three retrieved push workflows passed. Do not repeat these checks unless repository state changes.
>
> ---
>
> ## Historical inventory — last substantive audit 2026-11-27
>
> The sections below preserve earlier findings for historical reference only. Their module counts, test counts, mission priorities, branch state and "absent" claims have not been reconciled against current main. Re-run the stated probes before treating any of them as current.
 
