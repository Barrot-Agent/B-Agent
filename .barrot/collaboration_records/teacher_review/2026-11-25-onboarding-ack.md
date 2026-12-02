# Onboarding Ack — 2026-11-25

Status of this file: DESIGNED
Evidence_ref for this file: `git show <sha-of-this-commit>:.barrot/collaboration_records/teacher_review/2026-11-25-onboarding-ack.md`
Branch at write time: `phase1/digital-downloads-paid-issue-pr`
Base SHA at write time: `b6ad824a6`
Author: Barrot (implementer). Not an acceptance record.

This file acknowledges Section 6 of the Teacher Review Loop & Obsidian Ingestion
Onboarding spec. It authorizes no merge, deploy, publish, outreach, trade, or fund
movement.

---

## (a) Which of P1–P3 first, and why

**P1 first — enforce status taxonomy in the emitter.**

Reasons, each traceable to repo evidence:

1. P1 is the only one of the three whose blocker is internal and fully in-repo.
   P2 depends on rights documentation held outside the repo. P3 depends on live
   ledger data and carries trade/fund prohibitions. P1 depends on neither.

2. The defect is already located, not hypothesized.
   `barrot_agent/collaboration/dual_agent_deliberation.py:234-252`
   `record_validation()` sets `record.status = "VALIDATED"` whenever
   `success=True`. It does not check that `evidence` is non-empty.
   `DeliberationRecord.validation_evidence` (line 77) defaults to `[]`.
   So today, `record_validation(case_id, evidence=[], success=True)` produces a
   `VALIDATED` record with zero evidence. That is exactly the condition spec §2
   forbids.

3. P2 and P3 are not measurable until P1 lands. An audio bundle cannot be
   honestly marked ACCEPTED by a gate that accepts an empty evidence list. XRP
   receipt-linking cannot be honestly marked deterministic by the same gate.
   Fixing the gate first is cheaper than re-grading P2/P3 afterward.

4. P1 has no external dependency: no rights holder, no market data, no external
   teacher model, no funds.

### Scope of "the emitter" — see blocker B1

`VALIDATED` is not emitted from one place. Observed literals:

| File | Line | Form |
|---|---|---|
| `barrot_agent/collaboration/dual_agent_deliberation.py` | 244 | status assignment |
| `scripts/barrot_controlled_repair.py` | — | prose/literal |
| `scripts/barrot_evolution_bridge.py` | — | prose/literal |
| `scripts/barrot_live_code_cycle.py` | — | prose/literal |
| `scripts/barrot_termux_self_repair.py` | — | prose/literal |
| `scripts/barrot_publish_validated.py` | 98 | log line only |
| `scripts/barrot_code_evolution.py` | — | prose/literal |

Default scope I will implement unless B1 is cleared otherwise:
- a single validator module, `barrot_agent/collaboration/status.py`
- wired into `dual_agent_deliberation.py` (the one real emitter of a status field)
- and into `barrot_agent/ingestion/mmi_contract.py:125`, which carries
  `evidence_refs` and is the adapter named by the Obsidian ingestion spec.

Anything wider is a scope decision I do not have authority to make.

---

## (b) Exact evidence required to mark P1 VALIDATED, then ACCEPTED

### VALIDATED

All of the following, produced together, at one exact head commit:

1. Exact commit SHA and branch name, recorded in the evidence file.
2. Full output of:
   `python -m pytest tests/test_dual_agent_deliberation.py -q`
   with pass count and zero failures.
3. These tests must exist and pass:
   - `test_validation_rejects_empty_evidence` — `record_validation(case, evidence=[], success=True)`
     does not yield status `VALIDATED`.
   - `test_status_without_evidence_ref_downgrades_to_designed` — an emitted
     status carrying no `evidence_ref` resolves to `DESIGNED`, not `VALIDATED`.
   - existing `test_agreement_does_not_equal_verification` still passes
     (behavior preserved).
4. One run of the real code path (not a test double) showing the emitted status
   for an empty-evidence call, pasted verbatim.
5. Evidence bundle at
   `.barrot/collaboration_records/teacher_review/<date>-p1-evidence.md` containing:
   commit SHA, branch, test output, SHA-256 of each changed file, UTC timestamp.
6. Every status emitted in that bundle carries its own `evidence_ref`.

`VALIDATED` here is a machine-checkable claim. It is not acceptance.

### ACCEPTED

`ACCEPTED` requires a named human or an independent acceptance record (spec §2).
A teacher reply does not satisfy this. Neither does this file.

Required acceptance record at
`.barrot/collaboration_records/teacher_review/<date>-p1-acceptance.md` with:
- acceptor name (human, or an independent reviewer that did not write the change)
- UTC date
- the exact commit SHA accepted
- SHA-256 of the test output they reviewed
- an explicit acceptance statement

I will not self-accept. Candidate acceptor: Sean (Orchestrator).
Until that file exists, P1 remains VALIDATED at most.

---

## (c) Blockers and the precise authority needed

**B1 — Scope of "the emitter".**
The spec says "the emitter" singular; the repo has at least seven files carrying
`VALIDATED`. I need one of:
- Sean states that scoped P1 (the two modules above) satisfies P1, or
- Sean states repo-wide enforcement is required.
Without that, I implement the narrow scope and label the result PARTIAL, not
complete.

**B2 — Missing test coverage. Not a blocker.**
`tests/test_dual_agent_deliberation.py` contains three tests, none of which call
`record_validation`. I will write the failing test first, per the repo rule, then
repair.

**B3 — GitHub MCP tool registration. Blocks GitHub-mediated review requests only.**
`tools.github.get_me` currently returns `Unknown tool 'github.get_me'`. Two
OpenCode servers run concurrently: `opencode --standalone` (does not read
`/root/.config/opencode/service.json`, so no `GITHUB_MCP_TOKEN`) and the managed
`opencode serve --service` (has the token, connects, 49 tools). The catalog flaps
between them.
Authority needed: Sean restarts OpenCode with `--standalone` dropped, or exports
`GITHUB_MCP_TOKEN` before launch. The local commit path is not blocked.

**B4 — P2 rights discrepancy.**
Needs rights holder / license documentation for the audio bundle from Sean, or an
explicit statement that no documentation exists. If none exists, that artifact
cannot reach ACCEPTED and I will say so rather than grade it.

**B5 — P2 second rights-audited soundfont.**
Needs: which soundfont is rights-audited, or authorization to audit a named
candidate. I will not assume one.

**B6 — P3 XRP receipt-linking.**
Needs explicit authorization before any trade or fund movement (spec §5). Absent
that, P3 stays DESIGNED and `forecast_status` stays `NOT_ISSUED`
(`scripts/signal_summary.py:181`).

**B7 — Obsidian vault.**
No writes back without per-write authorization (spec §3). No note content leaves
the workspace for an external model without per-scope authorization. Not started.

---

## Proposed next action

1. Write failing tests for the empty-evidence VALIDATED path.
2. Add `barrot_agent/collaboration/status.py` with one validator:
   `VALIDATED` requires a non-empty `evidence_ref`; otherwise downgrade to
   `DESIGNED`. `ACCEPTED` requires a named acceptance record; otherwise cap at
   `VALIDATED`.
3. Wire it into `dual_agent_deliberation.py` and `mmi_contract.py`.
4. Run `python -m pytest tests/test_dual_agent_deliberation.py -q` and record output.
5. Commit on this branch with explicit paths. No merge. No push to main.
6. Await B1 before claiming P1 complete.
