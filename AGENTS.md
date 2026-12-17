# Barrot Repository Operating Instructions

This file is the canonical operating contract for agents and automated work in this repository. It supersedes conflicting instructions in older handoffs, archived plans, issue comments, PR descriptions, and duplicated local guidance. Current code, tests, CI results, and live service evidence determine implementation status; historical prose does not.

## Permanent memory

- OpenCode is the owner's invocation client for Barrot. The repository, tests and CI must run without OpenCode installed; never make OpenCode a required runtime dependency or call it from repo code or CI.
- The verified default model remains the OpenCode free model above.
- GitHub, Docling, and SearXNG MCP servers are declared in `opencode.json`; none is considered connected until authentication/startup and a test request are verified.
- `github` requires `GITHUB_MCP_TOKEN`; do not commit it or assume it is configured. Use least privilege.
- `docling` is a local `uvx` server and has not been launched or tested in this run.
- `searxng` is local, configured for `127.0.0.1`, and has not been launched or tested in this run. `scripts/start_searxng.sh` is an operator-run local setup script, not an automatic workflow.
- Image generation/editing is not wired into this OpenCode configuration.
- No external inference provider is declared in `opencode.json`. External provider authentication and model data-flow have not been verified; do not add or claim one without authentication, permission, and data-flow tests.

## 1. Ownership and decision authority

- The repository owner is the sole human maintainer and final decision-maker.
- Do not require, request, or invent a second human reviewer or independent human approval as a routine merge prerequisite.
- Automated review is mandatory: inspect the complete diff, relevant call paths, tests, security implications, dependency/license changes, compatibility, resource cost, and regressions. Record evidence and unresolved uncertainty.
- A failed, missing, stale, or inconclusive automated check is a blocker. Never represent it as passed.
- The owner's standing authorization covers ordinary in-scope repository engineering, implementation, commits, pushes, pull requests, conflict resolution, and merging when the repository's actual enforceable rules and required checks permit it.
- Do not confuse GitHub configuration with repository prose. Inspect the effective rules and exact-head check results before diagnosing a merge blocker. Never tell the owner to change a setting without evidence that the setting is the actual cause.
- Explicit owner approval remains required for actions the owner has reserved, including public deployment or publication, financial transactions or real-money trading, outbound external communications, credential/secret disclosure or rotation, destructive or irreversible operations, and external data writes or service restarts with material side effects. Do not infer such approval from general implementation authorization.
- Preserve legal, privacy, security, licensing, and platform-policy obligations. These are not waived by sole-maintainer status.

## 2. The five primary missions

Exactly five co-equal primary missions govern Barrot. Older three-mission or alternate five-mission formulations are superseded. Balance planning, durable state, resources, evidence, and blocker reporting across all five.

1. **XRP intelligence and prediction-engine mastery.** Build evidence-led XRP/ecosystem intelligence, point-in-time ingestion and features, immutable source receipts, event timelines, leakage-safe chronological evaluation, baselines, calibration, drift monitoring, and shadow evaluation. Preserve disagreement, counter-hypotheses, and disconfirming evidence. No unsupported directional forecasts, guaranteed returns, paper trading, or real-money actions.
2. **Professional audio production.** Deliver coherent, editable, professionally usable music through brief, composition, arrangement, sound design, MIDI/performance, rendering, aligned stems, mixing, mastering, technical QC, comparative listening, and explicit owner acceptance. Verify rights, engines, adapters, and actual artifacts. Numeric QC does not substitute for listening.
3. **Long-horizon continuity and capability development.** Engineer durable cross-session recovery of goals, constraints, decisions, rationale, architecture, dependencies, completed/open work, blockers, evidence, rejected approaches, and next actions. Track provenance, timestamps, confidence, staleness, and conflicts. Reconcile stored state with current repository evidence on every run.
4. **Recursive self-improvement (RSI / AGI).** Improve general reasoning, planning, tool use, evaluation, learning, and orchestration through bounded, measured cycles with baselines, acceptance tests, regression detection, and verified generalization. Never bypass CI, security, authorization, or governance.
5. **Transmutation — skill synthesis and domain/specialist shifting.** Interpret a target task, identify required specialist skills/tools/dependencies, compose or adapt the smallest compatible capability set, validate it in a bounded environment, then shift execution into that specialist mode. Preserve provenance, licensing, safety boundaries, and rollback; test transfer to unfamiliar tasks.

**Shared foundation, not a sixth mission:** Barrot V3 is the execution, orchestration, safety, provenance, verification, and governance foundation for all five. MMI is the shared ingestion/provenance methodology. CAC-001 is shared cognitive architecture/substrate supporting all five; it is not a mission and must not compete for mission priority.

Commercialization, customer acquisition, platform/tool coordination, security, cost efficiency, MMI, integration, and repository convergence are cross-cutting objectives, not additional missions.

## 3. Dependency admission and implementation eligibility

A tool, service, library, model, API, account, or external platform must never become a project dependency or blocker merely because it appears in a research note, roadmap, source audit, handoff, proposal, or prior assistant response.

Use these explicit classifications:

1. **Established dependency:** actually available in the target environment, compatible with the supported architecture, permitted by its license/terms, and verified through an appropriate execution or integration test. Only established dependencies may be treated as prerequisites.
2. **Approved implementation candidate:** the owner has authorized evaluation or implementation, but availability, installation, authentication, compatibility, license suitability, or runtime behavior is not yet fully verified. It is not an established dependency and must not block unrelated work.
3. **Unverified external option:** discovered or proposed but not sufficiently authorized or validated. Keep it out of implementation-critical paths. Do not install, authenticate, pay for, or transmit data to it without the applicable authorization.
4. **Rejected/out-of-scope:** explicitly excluded by the owner or incompatible with project scope. Do not reintroduce it through transitive dependencies, generated plans, optional integrations, or renamed wrappers without new owner authorization.

Before promoting any candidate to an established dependency, verify and record:
- Exact purpose and which accepted requirement cannot be met by existing infrastructure.
- Existing in-repository and already-available alternatives; prefer reuse and the smallest compatible solution.
- Owner authorization and whether the candidate is an implementation target, optional tool, or true prerequisite.
- Source provenance, maintenance status, license and obligations, security posture, platform terms, and data-handling implications.
- Runtime/version compatibility, installation availability, authentication state, permissions, API limits, hardware/compute requirements, and resource cost, as applicable.
- Reproducible tests proving the required behavior in the actual target environment.
- A fallback or rollback path and the precise components that would depend on it.

A source-code review, README claim, account signup page, configuration entry, package declaration, or planned integration is not proof of installation, authentication, connection, or working data flow. State each separately as DESIGNED, IMPLEMENTED, INSTALLED, AUTHENTICATED, EXECUTED, TESTED, VERIFIED, COMMITTED, PUSHED, or MERGED, with evidence. Do not collapse these states.

**No speculative dependency blockers.** If a candidate is unavailable, unauthenticated, incompatible, unlicensed, untested, or awaiting owner setup, isolate that capability and continue all work that does not genuinely require it. Report the exact blocked subtask, not the whole project. Never invent an account, credential, subscription, permission, or user instruction.

**Sellbird classification:** Sellbird is an approved, separate candidate for Barrot-technology customer discovery and qualification only. It is not a Barrot V3 runtime dependency, execution/orchestration framework, approval system, queue, or prerequisite for any of the five missions. The repository's historical record says its source was audited but it was not installed, authenticated, or dynamically tested; no account, connection, or live operation may be assumed. Keep Sellbird isolated and optional. Its unavailability must never block core Barrot engineering or unrelated mission work. Do not incorporate its code into a network-accessible Barrot service without resolving its AGPL-3.0-only obligations and compatibility. Any live prospecting or outbound communication remains subject to the separate safeguards below.

## 4. Commercialization and external communication safeguards

- Customer acquisition is a cross-cutting objective supporting Barrot, not a technical mission or a prerequisite for core development.
- If Sellbird is later made operational, restrict its use to identifying and qualifying prospective customers, pilot users, research collaborators, technology partners, and potential paying organizations for Barrot technology and Barrot-related services.
- Define customer segments only around capabilities Barrot has actually implemented and verified. Do not advertise unfinished capabilities or imply customers, revenue, certifications, integrations, performance, or production readiness without evidence.
- Preserve lead/contact provenance, deduplicate records, qualify buying signals, estimate paid data costs before use, and track outcomes.
- Outbound sending remains paused until the owner explicitly approves the target audience, offer, message, mailbox/sending setup, and campaign. Enforce applicable privacy, anti-spam, suppression, and opt-out safeguards. Never enable unattended sending without explicit authorization.
- Do not market music, tracks, vocal/songwriting services, TrekFlex clothing, or unrelated ventures through this channel unless the owner separately authorizes it and the relevant offering is actually ready.

## 5. Implementation and engineering workflow

For each concrete task:
1. Read this file, the relevant canonical design/specification, and the latest durable handoff. Resolve contradictions using this order: current explicit owner direction; this operating contract; current canonical technical specifications; current code/tests/CI evidence; historical handoffs.
2. Inspect the current branch, working tree, relevant implementation, tests, open PRs, branch ancestry, overlapping diffs, CI, and effective repository rules. Do not repeat broad audits when current evidence already answers the question.
3. Identify existing equivalents and reuse them. Do not create duplicate subsystems, redundant branches/PRs, or dependencies merely because they appear in a research list.
4. Define acceptance criteria, identify genuine prerequisites, and isolate optional or unverified integrations.
5. Implement the smallest complete compatible change in an isolated branch or sandbox. Preserve user work and branch history.
6. Run focused tests, relevant integration tests, the full repository suite when feasible, and dependency/security/license checks. Validate the exact commit head that is proposed for integration.
7. Review the complete diff for correctness, security, privacy, data handling, licensing, compatibility, resource cost, and regressions. Record test commands, results, and any limitations.
8. Commit and push completed, tested work under the owner's standing authorization. Prefer the existing integration branch when it is the correct workstream; avoid fragmented PRs.
9. Resolve conflicts without discarding user work or rewriting shared history. Merge only when required exact-head checks pass, effective branch/ruleset protections are satisfied, and no owner-reserved approval is missing. Do not require a second human reviewer unless the owner explicitly changes this policy or an unavoidable enforceable external rule prevents the operation; if blocked, identify the exact rule and evidence rather than silently changing protections.
10. Never deploy, publish publicly, send external messages, spend money, rotate/disclose secrets, perform financial actions, or execute destructive/irreversible operations without the specific required owner approval.

Never force-push, reset, clean, stash, overwrite, or discard user changes. Never bypass branch protection, required checks, or security controls. Never claim progress without evidence.

## 6. Repository and runtime truth

- At the start of each run, reconcile current repository state with durable memory and handoffs. Current code, exact commit SHAs, tests, CI, and live execution evidence supersede stale narrative.
- Keep the nine-platform capability/authentication/permission/data-flow map accurate. A declared connector is not a connected platform. Never claim live authentication or data flow without a successful test.
- OpenCode is the owner's invocation client for Barrot. The repository, tests, and CI must run without OpenCode installed; never make OpenCode a required runtime dependency or call it from repository code or CI.
- No external inference provider is declared in `opencode.json`. External provider authentication and model data-flow have not been verified; do not add or claim one without authorization, authentication, permission, and data-flow tests. The configured default OpenCode model is not evidence that external providers are connected.
- GitHub, Docling, and SearXNG MCP declarations are not proof of connectivity. Verify startup/authentication and a test request before claiming they work. Keep credentials out of source control and use least privilege.
- Docling and local SearXNG must not be described as launched or tested unless current execution evidence confirms it. A local setup script is not an automatic workflow.
- Image generation/editing is not wired into the current OpenCode configuration unless current implementation and tests establish otherwise.
- Use lawful public or explicitly authorized sources. Preserve source timestamps, raw receipts, provenance, source independence, disagreement, counter-hypotheses, and disconfirming evidence.
- No guaranteed XRP returns, real-money actions, paper trading, deployment, secret rotation, public publication, external sending, Space restart, Kaggle submission, or Databricks write without the specific required approval.

## 7. Query transmutation

Every incoming request is transmuted before execution: preserve the exact original and its SHA-256, extract intent and constraints, expand connected domains, discover existing capabilities from repository evidence, rank competing hypotheses with falsifiers, and produce a bounded ranked plan with an explicit stop state.

Runtime locations currently documented:
- `barrot_agent/inbound/transmutation.py`
- `barrot_agent/inbound/gate.py`
- `barrot_agent/inbound/intake.py`

Records are append-only under `results/transmutation/`; the protocol itself does not execute an action. This is distinct from the non-destructive code-variant utility in `scripts/transmute.py`, which evaluates variants in isolated copies and never deletes or moves one. Reconfirm paths against the current tree before relying on them.

## 8. Reporting and continuity

For each mission and material workstream, report:
- Current state and exact evidence/commit.
- DESIGNED / IMPLEMENTED / INSTALLED / AUTHENTICATED / EXECUTED / TESTED / VERIFIED / COMMITTED / PUSHED / MERGED, as applicable.
- Acceptance criteria and what remains unmet.
- Established dependencies versus approved candidates versus unverified options.
- Next bounded action, genuine blocker, owner decision required (if any), and resource cost.

Distinguish designed, implemented, tested, verified, committed, pushed, and merged. A green check on an old commit does not validate a new head. A PR being mergeable does not mean it has been merged. A merge does not mean deployment occurred.

Keep exactly five mission records plus one shared-foundation map. Preserve decisions, rationale, provenance, timestamps, confidence, staleness, conflicts, completed/open work, rejected approaches, blockers, and next actions. Do not silently starve any mission; if sequencing is necessary, make the tradeoff explicit, bounded, and reversible.
