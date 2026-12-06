# Hospitality Revenue Acceptance Plan

**Status:** Planning document only. No code, no revenue accepted, nothing implemented.
**Date:** 2026-11-28
**Branch:** `repair/dual-agent-state-invalidation`, HEAD `9467ee4be`
**Question this answers:** what legal structure, payment processor, customer
contract and pricing mechanism would let Barrot lawfully receive payment for
hospitality co-hosting services, given what this repository actually contains.

Every `file:line` citation below was read directly. Nothing is inferred from a filename.

---

## 0. Precondition results

Four of the seven preconditions do not match the repository. Recorded first,
because a plan built on a wrong map is worse than no plan.

| # | Precondition as written | What the repository actually contains |
|---|---|---|
| 1 | `REPO_STATE.md` at repo root | Present, 165 lines, dated 2026-11-27. Read. |
| 2 | `barrot_agent/monetization/` | Present, 6 files, 1,779 lines total. Read in full. |
| 3 | `barrot_agent/evolution/forecast_ledger.py` | Present, 1,449 lines. Receipt validation and Ed25519 attestation read. |
| 4 | `barrot_agent/evolution/verified_learning_store.py` | **Does not exist at that path.** The module is `barrot_agent/orchestration/verified_learning_store.py`, 137 lines. |
| 5 | `barrot_agent/orchestration/autonomous_state.py` | Present, 146 lines. Read. |
| 6 | `cross_mission_objectives` in `primary_mission.json` | **Not in `barrot_agent/data/missions/primary_mission.json`.** It lives in `data/missions/primary_mission.json` under `mission_portfolio.cross_mission_objectives`. |
| 7 | Hospitality proposal JSON | **Not present anywhere in the repository.** A case-insensitive search for "hospitality" across all `.md` and `.json` files returned zero files. `BARROT-V3-HOSPITALITY-COHOST-001` exists only in the task text. |

Consequence: this plan cannot cite the proposal's compliance, operations or
reporting sections. Where a needed fact would have come from it — the ops ledger,
the compliance pack, the fee schedule — the plan names the gap and labels it.

### Precondition grep 1 — payment processors

`grep -rn "stripe\|paypal\|square\|payment_processor\|payout" barrot_agent/ | grep -v test`

Five hits, all false positives:

- `barrot_agent/creative/audio_render.py:201,210,224` — `np.square` in an RMS calculation.
- `barrot_agent/evolution/forecast_ledger.py:1348,1406` — `mean_squared_error` in a scoring-method name.
- `barrot_agent/monetization/monetization_engine.py:344` — the marketing string `"Expand to private programs (higher payouts)"`.

**No payment processor integration exists here.** No second payment layer is proposed.

### Precondition grep 2 — invoice / billing

`grep -rn "invoice\|statement\|billing" barrot_agent/ | grep -v test | grep -v __pycache__`

Approximately 90 hits, all false positives. Every one is either the Python
identifier `statement` (a claim or sentence, used throughout
`barrot_agent/infinite_ingest/`, `barrot_agent/research/`,
`barrot_agent/inbound/`) or prose containing the word "statement".

**No invoice generator, no billing system, no statement renderer.**

---

## 1. Revenue mechanism inventory — what exists today

`barrot_agent/monetization/` exists. It contains zero revenue-processing code.
All six files are analytics, copy generation, or file-walking.

| File | Lines | Public surface | Purpose | Processes revenue? |
|---|---:|---|---|---|
| `__init__.py` | 11 | none | Package docstring only. No imports, no code. | No |
| `grant_generator.py` | 5 | none | Three `print()` calls describing a grant narrative. | No |
| `mmi_compiler.py` | 11 | none | Walks `.` and writes `GLOBAL_STATE_MANIFEST.md`. | No |
| `mmi_data_analyzer.py` | 662 | `AGIPuzzlePiece`, `ImpactLevel`, `DataSource`, `MMIRecommendation`, `MMIDataAnalyzer` | Ranks external data sources by AGI relevance. | No |
| `monetization_engine.py` | 947 | `RevenueStreamType`, `AutomationLevel`, `ImplementationSpeed`, `RevenueStream`, `MonetizationProtocol`, `MonetizationEngine` | Hardcoded catalogue of revenue ideas with prose estimates. | No |
| `trial_tracker.py` | 143 | `TrialMetadata`, `ParticipantCohort`, `EfficacyAnalyzer`, `SafetyMonitor`, `DiscoveryExtractor` | Clinical-trial efficacy analytics. | No |

### Detail on the two substantial files

**`monetization_engine.py`** — `RevenueStream` is a dataclass at line 48. Its
money fields are **strings**, not numbers:

- `monthly_revenue_potential: str` (line 57)
- `expected_monthly_revenue: str` (line 74)

`MonetizationEngine.analyze_revolutionary_opportunities()` (line 88) returns a
hardcoded list of ten streams. Sample values: `"$5,000-50,000"` (line 105),
`"$10,000-100,000"` (line 164). `generate_implementation_protocols()` (line 390)
assembles them into protocols. `export_to_json()` (line 461) and
`generate_markdown_report()` (line 520) serialize them. `main()` at line 896.

This file cannot calculate a fee. It has no amount parser, no `Decimal`, no
arithmetic on money at all. It is a pitch deck in Python form.

**`mmi_data_analyzer.py`** — `MMIDataAnalyzer.analyze_high_impact_datasets()`
(line 103) scores external datasets; `generate_prioritized_recommendations()`
(line 323) ranks them. Nothing monetary.

### Integration surface for a hospitality capability

Nothing in this package is callable as a billing component. The only plausible
call — `MonetizationEngine` — returns prose ranges. A hospitality capability
calling it would get `"$5,000-50,000"` back as a string.

Related honest baseline already in the repo: `docs/money/PRODUCTS.md:3-4` states
"Revenue to date: $0.00. No number on this page is revenue." That is the accurate
starting position. `docs/MONETIZATION_FRAMEWORK.md:4-7` claims "Revenue Generation
Protocols Operational" across "12+ revenue streams"; the inventory above does not
support that claim. This plan follows `docs/money/PRODUCTS.md`.

---

## 2. Hospitality revenue path mapping

Section 1 found **zero** revenue mechanisms. There is therefore nothing existing
to map onto co-hosting. What follows maps four candidate paths to the evidence
the repository can and cannot produce for each.

The proposal's "ops ledger / compliance pack" is the intended evidence source.
**That artifact is not in this repository** (Section 0, precondition 7). Every
"evidence" cell below therefore reads as a requirement on a system that does not
yet exist.

### P1 — Monthly co-host retainer (flat fee)

| Field | Value |
|---|---|
| Customer | Property owner |
| Service | Ongoing co-hosting: listing management, guest communication, calendar, pricing updates |
| Billable event | Monthly, in advance, per property |
| Evidence justifying charge | Monthly ops report: response times, bookings handled, listings maintained |
| Calculation | Fixed amount stated in the signed agreement |
| Repo support | **None.** No ops ledger, no report generator, no amount storage. |

### P2 — Percentage of booking revenue (commission)

| Field | Value |
|---|---|
| Customer | Property owner |
| Service | Same as P1, priced on outcome |
| Billable event | Monthly, in arrears, on settled bookings |
| Evidence justifying charge | Per-booking ledger: booking id, gross amount, platform fee, net, settlement date |
| Calculation | `fee = net_settled_revenue × rate`, rate fixed in the agreement |
| Repo support | **None.** No booking ledger. `Decimal` exists only in `barrot_agent/trading/risk_manager.py:6,19-21`, a different subsystem. |

Note: P2 requires reading the owner's booking revenue. That is the path most
likely to create a money-transmission question (Section 3), because the operator
is handling figures derived from funds that are not theirs.

### P3 — Onboarding / setup fee (one-off)

| Field | Value |
|---|---|
| Customer | Property owner |
| Service | Setup: listing audit, photography brief, pricing baseline, calendar import |
| Billable event | Once, on signature or on completion of setup |
| Evidence justifying charge | Setup checklist with completion timestamps |
| Calculation | Fixed amount in the agreement, optionally split into two payments |
| Repo support | **None.** No checklist store, no deliverable record. |

### P4 — Per-booking fixed fee

| Field | Value |
|---|---|
| Customer | Property owner |
| Service | Per-reservation handling |
| Billable event | Each confirmed booking |
| Evidence justifying charge | Booking ledger row: booking id, handling actions, timestamp |
| Calculation | `fee = confirmed_bookings × per_booking_amount` |
| Repo support | **None.** Same missing ledger as P2. |

### Mechanisms that exist but cannot serve hospitality

- `monetization_engine.py` produces prose, not charges; adapting it means
  replacing its data model, so it is not a revenue path. `trial_tracker.py` is
  clinical-trial domain. `mmi_data_analyzer.py` ranks data sources. Neither is
  related. `grant_generator.py` and `mmi_compiler.py` print and walk files.

**Recommended path for a first lawful dollar: P1 plus P3.** Flat fees need no
access to the owner's money and no booking-level ledger, so they can be invoiced
from a signed agreement and a monthly ops summary that a human writes. P2 and P4
should wait until a booking ledger exists and the money-transmission question is
answered.

---

## 3. Revenue acceptance friction analysis

Classification vocabulary: **RESOLVABLE_NOW** (can be done with no new
permission), **RESOLVABLE_WITH_LEGAL_REVIEW** (needs a professional, then can
proceed), **BLOCKS_REVENUE** (must be answered before any payment is accepted),
**UNKNOWN** (no evidence available; must not be guessed).

### P1 — Monthly retainer

| Friction | Finding | Class |
|---|---|---|
| Legal structure | Whether the operator needs a registered entity, and whether co-hosting constitutes property management requiring a licence, is jurisdiction-specific. No repo evidence. | **UNKNOWN** |
| Payment processor | Recurring service billing is a standard Stripe/Square pattern; both require business identity, a bank account and acceptance of a prohibited-business list. Co-hosting is not on published prohibited lists as far as this plan can verify, but approval is not guaranteed. | **UNKNOWN** (approval) / RESOLVABLE_NOW (application) |
| Customer contract | Must state: scope of services, fee amount, billing cycle, payment terms, termination, dispute process, data handling, and the operator's authority to act on the owner's behalf. | RESOLVABLE_WITH_LEGAL_REVIEW |
| Tax | Registration thresholds, sales/VAT treatment of services, and income reporting are jurisdiction-specific. | **UNKNOWN** |
| Trust | Owner needs a written scope, a sample statement, a refund policy, and a named person accountable. | RESOLVABLE_NOW |

### P2 — Commission on booking revenue

| Friction | Finding | Class |
|---|---|---|
| Legal structure | Commission on rental revenue may bring the operator within property-management or real-estate brokerage regulation. This is the highest-risk structure in the plan. | **BLOCKS_REVENUE** until answered by a lawyer |
| Payment processor | Two distinct models: (a) operator invoices its own commission — ordinary services; (b) operator collects rent and remits to owner — likely money transmission, which requires licensing and is a different business. Model (b) must not be attempted. | **BLOCKS_REVENUE** for model (b); UNKNOWN for model (a) approval |
| Customer contract | Must define gross vs net, platform fees, refunds and cancellations, chargeback allocation, and the audit right of the owner over the numbers. | RESOLVABLE_WITH_LEGAL_REVIEW |
| Tax | Same jurisdiction problem, plus treatment of commission vs rent. | **UNKNOWN** |
| Trust | Owner must be able to reconcile every charged amount to a booking they recognise. Requires the booking ledger that does not exist. | BLOCKS_REVENUE until the ledger exists |

### P3 — Setup fee

| Friction | Finding | Class |
|---|---|---|
| Legal structure | Same entity question as P1. | **UNKNOWN** |
| Payment processor | One-off service charge; the simplest pattern both major processors support. Refund exposure is the main risk. | RESOLVABLE_NOW |
| Customer contract | Must define what "setup complete" means, or the fee is disputable. A checklist with completion criteria is enough. | RESOLVABLE_NOW |
| Tax | Jurisdiction-specific. | **UNKNOWN** |
| Trust | Owner needs a written deliverable list before paying. | RESOLVABLE_NOW |

### P4 — Per-booking fee

| Friction | Finding | Class |
|---|---|---|
| Legal structure | Same as P2 but without revenue-share character; lower regulatory exposure, not zero. | **UNKNOWN** |
| Payment processor | Requires many small charges or monthly aggregation. Aggregation is simpler and cheaper. | RESOLVABLE_NOW |
| Customer contract | Needs a definition of "confirmed booking" and a cancellation rule. | RESOLVABLE_WITH_LEGAL_REVIEW |
| Tax | Jurisdiction-specific. | **UNKNOWN** |
| Trust | Same ledger requirement as P2. | BLOCKS_REVENUE until the ledger exists |

### The one friction that outranks the rest

Model (b) in P2 — collecting the owner's rent and forwarding it — converts a
services business into a payments business. It requires money-transmitter
licensing in most jurisdictions, and no processor will approve it under a
standard services account. **The plan excludes it entirely.** Every path above
invoices only the operator's own fee, paid by the owner directly.

---

## 4. What the repository supports vs what is missing

| Requirement | Existing support (file:line) | Gap |
|---|---|---|
| Fee calculation with decimal safety | `barrot_agent/trading/risk_manager.py:6` imports `Decimal`; `:19-21` parses with `Decimal(str(value))`. Nothing in `monetization/` uses `Decimal`; money fields are `str` at `monetization_engine.py:57,74`. | No fee calculator, no rate table, no amount type. Pattern exists in a different subsystem and can be copied. |
| Invoice generation | None. Grep 2 returned only the identifier `statement` and prose. | No generator, no template, no numbering scheme. |
| Payment processor integration | None. Grep 1 returned only `np.square`, `mean_squared_error`, and one marketing string. | No client, no webhook handler, no idempotency key handling. |
| Contract storage | `barrot_agent/orchestration/autonomous_state.py:20-26` defines `AutonomousTaskStore`: `MAX_HISTORY_ITEMS = 50`, `MAX_CHECKPOINT_BYTES = 5MB`, task-id regex `^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$`. It stores agent checkpoints, not documents. | No document store, no versioned contract record, no signature capture. Do not stretch the checkpoint store into this role. |
| Audit trail for charges | Pattern exists: `forecast_ledger.py:771-790` creates immutable tables with `RAISE(ABORT)` triggers on UPDATE and DELETE; `:800-802` makes `events` append-only; `:152-220` verifies an Ed25519 detached attestation over a SHA-256 payload digest; `:274` derives a canonical id from the payload hash. | No charge ledger. The pattern is reusable; the schema is not. |
| Reconciliation | None. | No matching of charge to evidence, no month-close process. |
| Refund / chargeback handling | None. | No policy, no workflow, no record of a refund. |

Two facts worth stating plainly:

1. The strongest thing the repo has for revenue is not in `monetization/`. It is
   the immutability and attestation discipline in `forecast_ledger.py`, which is
   the template if a charge ledger is ever built.
2. `AutonomousTaskStore` is the wrong home for customer or contract state. It is
   a 5MB-capped agent checkpoint store with a 50-item history limit. Customer
   records outlive agent tasks and have different retention obligations.

---

## 5. The plan — three phases to a first lawful dollar

All time and cost figures below are **ESTIMATES, not researched**. They are ranges for planning, not quotes, and not evidence.

### Phase A — Acceptance readiness (no revenue yet)

Nothing is charged in Phase A. The output is the ability to charge lawfully.

Deliverables:

1. **Legal structure decision.** Consult a lawyer in the operating jurisdiction
   on: entity type, whether co-hosting needs a property-management licence, and
   whether commission-based pricing changes that answer. Output: a written
   decision, not an opinion from a model.
2. **Processor account.** Apply as a services business. Do not describe the
   business as property management or as handling client funds.
3. **Contract template.** Scope, fee basis, billing cycle, payment terms,
   termination, dispute process, data handling, authority to act, limitation of
   liability. Reviewed by the same lawyer.
4. **Fee basis definition.** One paragraph per path, with the arithmetic written
   out and an example. P1 and P3 only at this stage.
5. **Statement template.** A one-page monthly statement showing service
   performed, period, amount, and the evidence line items.
6. **Refund policy.** Written, short, and consistent with the contract.
7. **Data handling note.** What owner data is stored, where, for how long.

Estimated time: 2–6 weeks, dominated by legal turnaround.
Estimated cost: **ESTIMATE** low hundreds to low thousands, jurisdiction
dependent. Not researched.

**Stop conditions — do not proceed to Phase B if any is true:**

- The lawyer says co-hosting requires a licence the operator does not hold.
- No processor will approve the account on honest business descriptions.
- The operator cannot produce a written contract the lawyer will stand behind.
- The fee basis cannot be stated as arithmetic without ambiguity.
- Any step requires handling the owner's funds rather than invoicing a fee.

### Phase B — First paying customer

One owner. One property. One signed agreement. One monthly statement.

Sequence:

1. Sign the agreement before any work. No verbal scope.
2. Deliver the setup, and record completion against the Phase A checklist.
3. Invoice the setup fee (P3). One invoice, one payment method.
4. Deliver one month of co-hosting. Keep a manual ops log — a dated list of what
   was done, in a file, not in memory.
5. Issue the first monthly statement with the ops log attached.
6. Invoice the retainer (P1). Record payment date and amount in the same file.
7. Reconcile by hand: statement line items against the ops log, amount against
   the bank credit.

What Barrot does manually in Phase B: everything. Every number is written by a
human. Barrot may assist by drafting the statement from the ops log, checking
arithmetic, and flagging a missing line item. Barrot must not send an invoice,
touch a payment credential, or assert that a payment arrived.

What the owner sees: the signed agreement, the setup checklist, the monthly ops
log, the statement, the invoice, and a named contact.

**Stop conditions — do not proceed to Phase C if any is true:**

- The first owner disputes the fee basis. Fix the contract before seeking a second.
- Reconciliation does not balance without an unexplained adjustment.
- The operator spends more time on administration than on service, at one
  customer. Automation will not fix a broken process, only make it faster.
- Any charge was issued without a matching evidence line.

### Phase C — Repeatable revenue

Automation becomes worth building only when a manual step is both repetitive and error-prone. The threshold is deliberately concrete:

| Signal | Threshold | What it justifies |
|---|---|---|
| Customers | 3 or more, same fee path | A shared statement and invoice template |
| Line items per statement | 20 or more | A charge ledger with evidence links |
| Reconciliation time | Over 30 minutes per customer per month | Reconciliation tooling |
| Disputes | 2 or more on the same clause | Contract revision, not automation |
| Refunds | Any | A recorded refund workflow before the next invoice |

Order of build, if the thresholds are met:

1. Charge ledger with the immutability pattern from `forecast_ledger.py:771-802`.
2. Statement generator that reads the ledger and refuses to emit a line with no
   evidence reference.
3. Reconciliation check: ledger total against bank credit, reported as a
   difference, never auto-adjusted.
4. Processor integration last. It is the piece most likely to be replaced and the
   piece with the largest security surface.

**Stop conditions — stop growing and fix the base if any is true:**

- Any invoice cannot be traced to evidence.
- Any customer's records live only in an agent checkpoint.
- The ledger and the bank disagree and nobody can explain why.
- Volume grows faster than the ability to reconcile it.
- A processor changes terms in a way the business cannot satisfy.

---

## 6. What this plan does NOT claim

- **No revenue projections.** No number in this document is a forecast. The only
  arithmetic present is formula shape, and no rate is proposed.
- **No assumption that a payment processor will approve this use case.** Both
  major processors are labelled UNKNOWN for approval. An application is not an
  approval.
- **No assumption that owners will pay any particular fee rate.** No rate is
  suggested, because no evidence in this repository supports one.
- **No claim about market size, demand, or competitive pricing.** None was
  researched.
- **No claim that the legal structure is settled.** Entity choice, licensing, and
  the money-transmission question all require a professional. They are marked
  UNKNOWN for that reason.
- **No claim that the hospitality proposal exists as a repository artifact.** It
  does not. Every reference to its compliance, operations or reporting sections
  would be invention, so this plan makes none.
- **No claim that the monetization package is billing infrastructure.** It is a
  catalogue of prose; treating it as a product is the error this plan avoids.
- **No code was written and no file other than this one was modified.**

---

## Appendix — how to re-verify this document

Run from the repository root:

    wc -l barrot_agent/monetization/*.py
    grep -rn "stripe\|paypal\|square\|payment_processor\|payout" barrot_agent/ | grep -v test
    grep -rn "invoice\|statement\|billing" barrot_agent/ | grep -v test | grep -v __pycache__
    grep -rn "customer_id\|invoice_id\|payment_id\|subscription_id" barrot_agent/ --include="*.py"
    grep -rln -i "hospitality" . --include="*.md" --include="*.json"
    sed -n '771,802p' barrot_agent/evolution/forecast_ledger.py
    sed -n '20,26p' barrot_agent/orchestration/autonomous_state.py

If any command returns a hit where this document says there is none, the document
is stale. Update it after seeing the result, not before.
