# CAC-001 — Integrated cognitive architecture: implementation and measurement

Date: 2026-12-01. Repository: `Barrot-Agent/B-Agent`, branch
`phase1/digital-downloads-paid-issue-pr`. Delivered on branch
`cac-001-phase2`, pushed to `origin`. Follows
`docs/research/CAC-001-CAPABILITY-MAP.md` (phase 1: capability map, graded
source inventory, gap matrix, E0 calibration instrument).

Phase 1 found the mechanisms scattered: a working event bus, a forecast ledger,
an extractive memory, a calibration audit, but no shared state, no self-model,
no prediction-error signal, and 424 calibration records with no recorded
outcome. Phase 2 integrates the parts that already work into one cycle and
measures whether the integration does anything.

No claim is made, here or anywhere in this workstream, that Barrot is conscious,
sentient, or has subjective experience. Every number below comes from a
reproducible command in this repository.

## 1. What was integrated

Seven functions, mapped to code. "Reused" means the existing component carries
the function; "new" means no prior implementation existed in this tree.

| Function | Implementation | Status | Evidence in E1 |
|---|---|---|---|
| Global workspace | `cognition/state.py` — one append-only `CognitiveState` every stage reads and writes | new (contract only; storage is the existing JSON/dataclass layer) | 204 claims, version 204, one digest |
| Self-model | `cognition/calibration.py` — reliability map over the system's own past predictions | new, reuses `evolution/calibration_audit.audit` | fitted on 66 outcomes; changed 12 later decisions |
| World-model | observed claims with provenance; `cognition/relations.py` observations over domains | new contract over existing filesystem/audit facts | 129 observed claims, each with source |
| Prediction | `ClaimKind.PREDICTION` claims in the shared state | new record type; no new prediction algorithm | 75 predictions, 54 resolved |
| Metacognition | `cognition/metacognition.py` — five finding codes | new | 72 findings, 30 + 21 + 21 |
| Persistent memory | `gist_memory.GistMemory` for retrieval; state round-trips through JSON | reused, unmodified | top-1 retrieval 0.90 |
| Active inference | `cognition/cycle.py` — act/abstain gate over calibrated confidence | new controller | cost 1.00 → 0.72 at accuracy 1.0 |

Deliberately not duplicated:

- No second prediction ledger. `ForecastLedger` remains the long-horizon
  prediction store; the cognition state is the per-cycle working set, and a
  resolved prediction is written back as an observed outcome claim.
- No second memory. Retrieval delegates to `GistMemory`; nothing re-implements
  tokenisation, scoring, or compression.
- No second orchestrator. `CognitiveCycle` is a library call; it does not start
  agents, loops, or subprocesses.
- No second calibration scorer. Brier and ECE come from
  `evolution/calibration_audit.py`.

## 2. Shared cognitive state contract

`barrot_agent/cognition/state.py`.

A claim is immutable and carries: `claim_id`, `kind`, `subject`, `predicate`,
`value`, `confidence`, `uncertainty`, `provenance`, `observed_at`,
`state_version`. Five kinds make the epistemic status explicit: `observed`,
`inferred`, `prediction`, `hypothesis`, `unknown`.

Rules enforced in code, each covered by a test:

- `confidence` and `uncertainty` must lie in `[0, 1]`; booleans are rejected.
- `subject`, `predicate`, and `provenance` must be non-empty. A claim with no
  source cannot enter the state.
- Versioning is explicit: every `add` increments the state version by one, and
  a claim cannot carry a version above its state's. There is no overwrite path.
- `to_dict` emits a digest over the canonical claim list. `from_dict` recomputes
  it and raises `StateError` when a stored digest disagrees, so a tampered state
  is rejected rather than silently loaded.
- `claim_id` is a truncated SHA-256 over kind, subject, predicate, canonical
  value, timestamp, provenance, and version.

The digest is over content that includes wall-clock timestamps, so it differs
between two runs of the same experiment. That is a property, not a defect: the
digest detects modification of a stored state, it is not a reproducibility
hash. `check_determinism.py` therefore compares everything except `state.digest`
and the timings.

## 3. The cycle

`barrot_agent/cognition/cycle.py`, one pass, eight stages:

| Stage | Call | Effect |
|---|---|---|
| 1 Perception | `observe(**claim)` | observed claim with provenance |
| 2 Memory retrieval | `retrieve(query)` | `GistMemory` gist plus source names |
| 3 Reasoning | `infer(**claim)` | optional inferred claim |
| 4 Prediction | `predict(**claim)` | prediction claim |
| 5 Metacognition | `check()` | findings over the whole state |
| 6 Decision | `step(...)` gate | `act` or `abstain` |
| 7 Authorized action | `act(name, **kwargs)` | allowlisted callable only |
| 8 Outcome evaluation | `resolve(...)`, `fit_calibration()` | observed outcome claim, calibration history, memory write |

The gate, in `step`, refuses to act when any of the following holds:

- a metacognitive finding is `critical` (unsupported conclusion, contradiction);
- the calibrated confidence is below `threshold` (default 0.5);
- the calibrated confidence is at or above `trust_ceiling` (default 1.0), which
  lets a caller skip verification for items the system is already certain about.

Failures are explicit. An action not on the allowlist raises `ActionDenied` and
performs nothing. An action that raises propagates before any outcome claim is
written, so the state never records a result that did not happen. There is no
shell, no network, and no filesystem write inside the package.

## 4. Experiment E1

`experiments/cac001/run_e1.py`, seed 7. Task: predict whether a repository
artifact still matches its audited fingerprint, then verify. This is a real
repository question, not a synthetic label.

- Ground truth: `orchestration.shared_runtime.Fingerprint.create(name, size,
  text)` — the exact function `scripts/barrot_capability_audit.py` used. Plain
  byte SHA-256 matches 0 of 150 recorded fingerprints; the recomputed audit
  fingerprint matches 150 of 150. Using a naive hash would have produced a
  fabricated label and a 0% base rate.
- 150 artifacts copied to `/tmp/opencode/cac001-e1`; every second artifact is
  mutated with one of four seeded mutations (byte flip, truncate, append,
  delete), so label balance is 0.50.
- 75 items fit the calibration map; the other 75 are holdout.
- Arms over the same holdout:

| Arm | Behaviour | Brier | ECE | Accuracy | False accept | Verification cost |
|---|---|---|---|---|---|---|
| A | raw heuristic, never verify | 0.1359 | 0.1613 | 0.8933 | 0.1067 | 0.00 |
| B | verify every item | 0.0000 | 0.0000 | 1.0000 | 0.0000 | 1.00 |
| C before fit | cycle, identity calibration | 0.1359 | 0.1613 | 1.0000 | 0.0000 | 0.88 |
| C after fit | cycle, fitted calibration | 0.1293 | 0.1085 | 1.0000 | 0.0000 | 0.72 |

Arm A is the existing behaviour without the integration: it accepts anything
whose size matches the audit and is wrong on 10.7% of the holdout. Arm B is the
accuracy ceiling at full cost; its reported probability is the verified label,
so its Brier of 0 is a cost reference, not a predictive model, and it is not
used to claim calibration quality. Arm C is the integration under test.

Reading the comparison:

- The gate alone (C before fit) removes every false accept at 88% of the
  verification cost, because existence is checked before acting.
- Fitting the reliability map on the 66 train outcomes cuts cost again, from
  0.88 to 0.72, while accuracy stays at 1.0 and both Brier (-0.0066) and ECE
  (-0.0528) improve. The fitted table maps the 0.40 confidence bin to 0.032, so
  12 same-size mutations are declined instead of verified. The learning changed
  later behaviour; it is not a re-description of the same run.

Limitation, stated plainly: the 0.40 bin means "size matches but the heuristic
is unsure", and in this fixture that bin is always a byte flip, so abstaining is
always correct. The size of the gain depends on the mutation mix. A different
mix would move the fitted value. The mechanism is measured; the magnitude is
fixture-specific.

## 5. Validation

- Per-function tests: `tests/test_cognition_core.py`, 16 tests over state,
  metacognition, relations, and calibration, including tamper rejection,
  contradiction detection, constant-series rejection, single-point dependence,
  and a fitted model that improves Brier on overconfident data.
- Integrated tests: `tests/test_cognition_cycle.py`, 7 tests over one full pass,
  blocked action, low-confidence abstention, allowlist denial, failure
  propagation, learning that changes the next decision, and version advance.
- Determinism: `experiments/cac001/check_determinism.py` runs the experiment
  twice and asserts equality on every field except `state.digest` and timings.
  Last result: `deterministic: 2 runs at seed 7 agree on every field except
  state.digest and timings`.
- Lint: `python3 -m flake8 barrot_agent/cognition experiments/cac001
  tests/test_cognition_core.py tests/test_cognition_cycle.py` exits 0.
- Result: 23 tests pass; the existing calibration-audit tests still pass
  alongside them (33 total when run together).

State consistency: 204 claims, 129 observed (75 perceptions plus 54 verified
outcomes), 75 predictions, version 204, JSON round-trip digest matches. All 21
unresolved predictions are flagged as `UNRESOLVED_PREDICTION`.

Memory retrieval: `GistMemory` returns the correct artifact document first for
36 of 40 sampled queries (0.90 top-1).

## 6. Negative results

1. Metacognition does not detect wrong predictions. Of 8 wrong verified
   predictions in the holdout, 0 were flagged. The five checks reason about
   claim structure — support, contradiction, stated confidence, uncertainty,
   resolution — and none compares a prediction's value with its outcome. The
   experiment measures that comparison separately (`error_detection`), which is
   how the gap was found. The repair is a residual finding code; it was not
   added after the fact, so the reported number stays a negative result.
2. Cross-domain discovery rejected its only candidate. Filesystem size ratio
   against audit mismatch, 150 paired observations: coefficient -0.3709,
   consistency 0.62, split-half signs (-0.3354, -0.3878), verdict
   `holds=false, weak coefficient`. The direction is plausible but the guard
   refused it, which is the guard working. It also shows a cost: with binary
   audit coding and two clusters (unchanged, deleted), a real relation can fall
   under the 0.5 threshold. The threshold was not tuned after seeing this.
3. Global-workspace source evidence remains grade E from phase 1: both candidate
   papers are Elsevier records with no Crossref abstract, so the mechanism claim
   is not verified at source. Nothing in this document depends on that claim.

## 7. Reproducibility

```bash
python3 experiments/cac001/run_e1.py              # ~8 s, writes evidence.json
python3 experiments/cac001/check_determinism.py   # must print "deterministic"
python3 -m pytest -o addopts= -q \
    tests/test_cognition_core.py tests/test_cognition_cycle.py
python3 -m flake8 barrot_agent/cognition experiments/cac001 \
    tests/test_cognition_core.py tests/test_cognition_cycle.py
```

No network, no model calls, no credentials. The mutation directory is recreated
from `scripts/` on every run, so a dirty working tree elsewhere does not change
the result. Fields that are stable across runs are listed in
`evidence.json["determinism"]["stable"]`; timestamps, the state digest, and
elapsed times are not.

Measured on this machine: interpreter startup is slow in this environment —
`import barrot_agent.config` alone measured 20-31 s on two attempts — so pytest
wall time (about 60 s of startup for a 1 s suite) is dominated by imports that
predate this change. The cognition package imports only stdlib plus
`gist_memory` and `calibration_audit`.

## 8. Resource consumption

| Resource | Value |
|---|---|
| Wall time, full experiment | 7.4-7.9 s across three runs |
| Fit half / holdout half | 1.0-1.1 s / 0.8-1.0 s |
| Files materialised | 150 (copied, mutated, discarded) |
| Model tokens | 0 |
| Peak RSS, in-process | 35.9 MB |
| Disk outside `/tmp` | `evidence.json` only |

## 9. Boundaries preserved

- Human authorization: unchanged. Nothing in `cognition/` grants itself
  permission; `act` reaches only handlers passed in by the caller.
- Allowlist: actions are a caller-supplied dict; an unknown name raises
  `ActionDenied`.
- Rollback: no live state and no external writes, so rollback is `git revert`
  of this branch. The experiment writes only under `/tmp/opencode` and its own
  evidence file.
- Limits: one cycle per call; no background loop, no daemon, no scheduler.
- Missions: XRP intelligence, professional audio production, and long-horizon
  continuity are untouched. No mission definition and no `AGENTS.md` was
  modified.

## 10. Files

Added:

- `barrot_agent/cognition/__init__.py`, `state.py`, `metacognition.py`,
  `relations.py`, `calibration.py`, `cycle.py`
- `tests/test_cognition_core.py`, `tests/test_cognition_cycle.py`
- `experiments/cac001/run_e1.py`, `check_determinism.py`, `README.md`,
  `evidence.json`
- `docs/research/CAC-001-INTEGRATION.md` (this file)

Not modified: mission definitions, `AGENTS.md`, `ForecastLedger`, `GistMemory`,
`calibration_audit.py`, event bus, or any script under `scripts/`.
