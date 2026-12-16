# Repo transmute scan — 2026-11-20

What this is: a measured inventory of the repository, the ranked list of
components worth transmuting, the protocols that are already running, the
protocols that exist only as policy, the data sets worth decoding, and the
blockers that are real versus the ones that were assumed.

Every number here comes from a command in this document. Re-run them; if a
number disagrees, the number in this file is wrong.

---

## 0. Method

```bash
python3 scripts/upgrade_audit.py --limit 20 --write
python3 -m pytest -q                     # full suite
python3 scripts/pillars_check.py
```

`scripts/upgrade_audit.py` is offline: no network imports, no subprocess, no
git writes, no model calls. Output lands in `results/upgrade_audit.json`. It is
the credential-free entry point to the upgrade loop, because
`scripts/barrot_self_upgrade.py` exits at line 122 when `GROQ_API_KEY` is
absent and that key is not available in this environment.

Scores are a ranking device, not a quality metric:

| component | weight |
|---|---|
| imports an outbound network surface without `network_guard` | +40 |
| no test file names the module | +25 |
| size | +1 per 50 lines, capped at +30 |

---

## 1. Inventory (measured 2026-11-20)

| measure | value |
|---|---|
| Python files | 646 |
| Python lines | 130,794 |
| test files | 149 |
| modules under `barrot_agent/` | 239 |
| modules with no test naming them | 76 |
| modules importing a network surface without `network_guard` | 16 |
| capability gaps, from `barrot_capability_audit.json` | 13 |

Two earlier counts in this repo disagree with these on purpose, and both were
correct for their scope:

- **52 unguarded network importers** was a text grep over `barrot_agent/` *and*
  `scripts/`. This scan covers `barrot_agent/` only, parses the AST instead of
  grepping text, and counts outbound surfaces only: `urllib.parse` and
  `http.server` make no request, and `ssl` is a TLS wrapper whose direction is
  set by the socket, not by the import. 16 is the outbound surface.
- **120 untested modules** used a `git ls-files` glob that misses top-level
  `barrot_agent/*.py`. This scan walks the tree: 239 modules, 76 untested.

---

## 2. Ranked transmute targets

Top 10 by the score above, with the reason strings that produced the rank.

| score | lines | path | why |
|---|---|---|---|
| 85 | 1005 | `barrot_agent/ingestion/dependency_micro_ingestion.py` | unguarded egress, untested, 1005 lines |
| 80 | 784 | `barrot_agent/research/formal_benchmarks.py` | unguarded egress, untested, 784 lines |
| 71 | 347 | `barrot_agent/orchestration/mcp_databricks.py` | unguarded egress, untested |
| 71 | 333 | `barrot_agent/ingestion/docs_ingestion.py` | unguarded egress, untested |
| 70 | 264 | `barrot_agent/barrot_brain.py` | unguarded egress, untested |
| 70 | 250 | `barrot_agent/analysis/vision_pipeline.py` | unguarded egress, untested |
| 67 | 133 | `barrot_agent/orchestration/shared_inference.py` | unguarded egress, untested |
| 67 | 129 | `barrot_agent/tools/free_image_gen.py` | unguarded egress, untested |
| 56 | 810 | `barrot_agent/mcp_sync.py` | unguarded egress, 810 lines |
| 47 | 396 | `barrot_agent/infinite_ingest/sources.py` | unguarded egress |

Largest files regardless of coverage — these are the ones a refactor has to
characterise first, because a 500+ line file with no test cannot be safely
moved:

`repository_repair.py` 2379 · `scientific_discovery.py` 2190 ·
`scripts/barrot_agent.py` 1609 · `legacy/app_legacy.py` 1250 ·
`smart_agent.py` 1223 · `shared_runtime.py` 1175 · `test_repository_repair.py`
1133 · `character_capability_analyzer.py` 1091 · `stupid_sindy/episodes.py`
1037 · `dependency_micro_ingestion.py` 1005.

The plan, in the order the audit emits it:

1. route 16 unguarded network imports through `network_guard` — a second egress
   path is unaudited egress
2. write a characterisation test before touching 32 files of 500+ lines
3. add one test per untested module, 76 of them, highest score first
4. close the 13 capability gaps that have no owning module — a gap with no
   module cannot be fixed by refactoring

---

## 3. Protocols

"Maximum cognition", "recursiveness", "emergence" and "transcendence" are not
measurable as written, and `scripts/pillars_check.py` fails the governance check
on fiction vocabulary in the prompt surface. So each one is defined here as a
mechanism with a metric and a falsifier. If a protocol has no metric, it is a
slogan and is marked as such.

### P1 — Bounded refinement (running)

Where: `barrot_agent/inbound/gate.py`, `refine()`.

The loop re-runs transmutation on its own output and stops at a fixed point or
at `MAX_PASSES = 3`. Three properties are enforced by tests:

- **no laundering**: policy runs on every pass and the verdict is the union, so
  a denied command cannot become allowed by being restated.
- **no self-answer**: gaps are measured against the original request, never
  against the trace that names them. Re-measuring against the trace counted the
  word "rollback" in the gap list as evidence that a rollback existed. That was
  a real defect, fixed 2026-11-20, with a regression test.
- **no silent clamp**: `capped` (hit the limit without converging) and `clamped`
  (caller asked for more than the maximum) are separate flags. Conflating them
  was a second defect caught by a test.

Metric: passes, converged, capped, clamped. Falsifier: two identical inputs
produce different traces — that is non-determinism and is reported as
non-convergence.

"Refine indefinitely" is refused outright: rule `UNBOUNDED_RECURSION`, severity
DENY. A loop with no fixed point either never executes or diverges, and a model
re-reading its own input can amplify an injected instruction.

### P2 — Compounding capability (partially running)

The claim worth measuring is not "the system improves"; it is "an output is
reproducible by a second run, without the first run's state".

Where: `barrot_agent/upgrade_flywheel.py` (observe → reason → act → verify,
`run(max_cycles=3)`) and the transmute protocol in `AGENTS.md`.

This is the measurable version of "emergence": a capability counts only if it
appears in a clean checkout, from committed files, with the tests that prove it.
A behaviour that exists only in one session's context is not a capability.

Metric: number of capabilities with a test that passes from a clean checkout.
Current: 3 verified CVEs, 1 inbound gate, 1 offline audit, 1 upgrade workflow.

### P3 — Ceiling raise (not running)

"A capability above its previous ceiling" needs a before and after on the same
benchmark with the same tooling. Without the baseline number it is a claim, not
a measurement.

Where it would run: `scripts/transmute.py` already runs variants before/after
and keeps the winner; extending it to record a *baseline* row per target is the
missing piece. Until then this protocol is policy, not mechanism.

Metric: delta on a fixed check, with the baseline committed. Falsifier: the
delta disappears when the baseline is re-measured with the same tool.

### P4 — Frontier-model ingress (running, deliberately non-executing)

Where: `barrot_agent/gpt_api.py` → `_inbound_check()` → `gate()`.

Text arriving from ChatGPT is `Source.FRONTIER_MODEL`: it may propose work, it
may not approve it. Every write route passes the gate before any GitHub call.
The gate never executes anything — it returns a verdict and a plan — so the
worst case is a refusal, not an action. Auth fails closed when the API key is
unset, bodies are capped, and every request is audit-logged.

Not built, and stated plainly:

- Gemini has **no ingress**. Only GPT Actions has a route. Wiring a second
  model in means a second authenticated endpoint, not a config change.
- Approved commands are not auto-executed. That is the design: the gate is an
  authority boundary, not a scheduler.

---

## 4. Data sets to decode

Verified means the metadata or the file was fetched through
`barrot_agent/network_guard.py` and is recorded in `NETWORK_LOG.md`.
Unverified means it appeared in a listing only.

| data set | what it buys | status |
|---|---|---|
| `CVEProject/cvelistV5` (GitHub) | authoritative CVE records; already the source of the 3 hashed CVEs in `sandbox/chrome/cves/` | **verified**, 3 records hashed |
| `jiscecseaiml/vulnerability-fix-dataset` (Kaggle) | 35,000 vulnerable→fixed code snippet pairs, 58,418,414 bytes, Apache 2.0, updated 2025-02-04 | **verified metadata** |
| `manavkhambhayata/cve-2024-database-exploits-cvss-os` | CVE 2024 rows with CVSS and exploit fields | listing only |
| `andrewkronser/cve-common-vulnerabilities-and-exposures` | CVE table, 76 votes | listing only |
| `furduisorinoctavian/vulnerable-c-functions-for-security-prediction` | labelled C functions, useful for a classifier baseline | listing only |
| `sudalairajkumar/cryptocurrencypricehistory` | long-history price panel for the XRP cycle's backtests | listing only |
| `chromium.googlesource.com` | the only source of a real Chromium fix diff | **reachable, no patch SHA** |

The honest limit on the Kaggle corpus: it gives before/after *snippets*, not
upstream commits. It can train or test a "does this diff look like a security
fix" classifier. It cannot produce the Chromium fix SHA the Chrome track is
missing, because that artefact lives in Chromium's object database.

One earlier search is worth recording as a negative result: Kaggle's
`browser vulnerability` query returned credit-card fraud, IoT intrusion and
red-teaming data — no browser-engine patch corpus. The data set does not exist
there. Do not keep searching for it.

---

## 5. GitHub self-upgrade: what was blocking, what is left

**Removed** (commit `e6edb5ac6`, asserted by
`tests/test_external_action_gates.py`):

- the job condition `github.ref == 'refs/heads/main'` — dispatch now works from
  a working branch
- the `test "$(git branch --show-current)" = "main"` assertion, which rejected
  a branch run by construction

**Added instead of the removed gate**, so safety is proven rather than assumed:

- `Record origin/main before the run` captures `git ls-remote origin
  refs/heads/main`
- `Verify the run did not write main` re-reads it and fails the job if it moved
- a test asserts the workflow never passes `--persist-audit-report`, the only
  code path in `scripts/barrot_self_upgrade.py` that pushes `HEAD:main`
  (line 368)

So the main-writing capability still exists in the script, is still opt-in by
flag, and is not reachable from the workflow.

**Still blocked, and not removable from inside this repo:**

| blocker | evidence | who can clear it |
|---|---|---|
| `GROQ_API_KEY` absent | `scripts/barrot_self_upgrade.py:38`, hard failure at 122–125 | Sean: add the secret |
| `gh` not authenticated | `gh pr create` at line 282 needs a token | Sean: `gh auth login` |
| GitHub App creds absent | `pillars_check.py`: `github_app` FAIL | Sean: `GITHUB_APP_ID` / `PRIVATE_KEY` / `INSTALLATION_ID` |

The offline audit needs none of the three, which is why it exists.

---

## 6. Ordered next actions

1. Route the top 3 egress offenders through `network_guard` — `dependency_micro_ingestion.py`,
   `formal_benchmarks.py`, `mcp_databricks.py`. Verify with
   `python3 scripts/upgrade_audit.py --limit 5` that the count drops by 3.
2. Characterisation test for `repository_repair.py` (2379 lines, already has a
   1133-line test file — extend, do not replace).
3. Pull `jiscecseaiml/vulnerability-fix-dataset` and measure whether a
   diff-classifier can distinguish security fixes from ordinary refactors. If
   it cannot, that is a result and the data set is dropped.
4. Ask Sean for one Chromium fix SHA. It remains the single artefact that moves
   static analysis, V8/JIT and report writing at once.

---

## 7. Limits of this document

- Scores rank files. They do not measure quality, and a low score is not a
  clean bill of health.
- `has_test` is a name heuristic, not coverage. A false "tested" hides a target;
  a false "untested" wastes an hour.
- Network counts were taken on 2026-11-20 and drift as files are added.
- Real XRP at risk: $0. Paper only.
