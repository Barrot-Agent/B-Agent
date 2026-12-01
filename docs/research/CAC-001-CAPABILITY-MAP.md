# CAC-001 — Consciousness as computation: capability map, source inventory, gap matrix

Date: 2026-12-01. Repository: `Barrot-Agent/B-Agent`, branch
`phase1/digital-downloads-paid-issue-pr`, head `2f2165bcc`.

Scope: research and capability development under long-horizon continuity.
No claim is made, here or anywhere in this workstream, that Barrot is conscious,
sentient, or has subjective experience. The question is whether mechanisms that
theories of consciousness describe have computational analogues that measurably
improve prediction, self-modelling, memory integration, metacognition, or
goal-directed execution.

## 0. Prior work, deliberately not repeated

| Artifact | Question it answered | Status |
|---|---|---|
| `docs/research/CONSCIOUSNESS-BRIDGE.md` | Is consciousness the bridge between GR and QM? | Answered (verdict C). Different question; not re-run. |
| `barrot_capability_audit.json` | Which scripts exist and are fingerprinted? | Verified. Script inventory, not a cognition audit. |
| `runs/GEOMETRY_CAPABILITY_MAP.md` | Signature correspondence in the geometry layer | Unrelated layer. |
| `tests/test_consciousness_trace.py` | Offline re-validation of the GR/QM claims file | Passing; reused pattern. |

CAC-001 starts from the cognition layer, which none of the above covers.

## 1. Targeted capability map (evidence only)

Status legend: **V** = implemented and covered by a passing test; **U** =
implemented, no test in this tree; **M** = absent (zero code hits).

| # | Mechanism | Component | Status | Evidence | Test |
|---|---|---|---|---|---|
| 1 | Global information sharing | `CognitiveEventBus` publish/subscribe | V | `barrot_agent/evolution/event_bus.py` (81 L) | `tests/test_event_bus.py` |
| 1b | Global information sharing | `ReactiveCorroborationObserver` subscribes to the bus | V | `barrot_agent/evolution/reactive_observers.py` (45 L) | `tests/test_reactive_observers.py` |
| 1c | Shared deliberation workspace | `DualAgentDeliberation` evidence packet + two reports + gate | V | `barrot_agent/collaboration/dual_agent_deliberation.py` | `tests/test_dual_agent_deliberation.py` |
| 2 | Persistent self-state | `BARROT_SYNC.md`, `MEMORY.md` | U | Hand-written prose. Not computed, not queryable. | none |
| 2b | Self-state manifest | `GLOBAL_STATE_MANIFEST.md` | — | Concatenation of module source, not a state model. | none |
| 2c | Self-model | — | M | `grep -rIi "self_model\|self-state\|self_state"` over `barrot_agent` = **0 hits** | — |
| 3 | World-state representation | `environment.py` (168 L), `repo_state_corroborator.py` (124 L) | U | Environment snapshot + hash/symbol checks. Repo-local only. | none for the corroborator |
| 3b | World model | — | M | `grep "world_model\|world model"` = **0 hits** | — |
| 4 | Prediction | `ForecastLedger` (SQLite, probabilities, resolution, Brier/log) | V | `barrot_agent/evolution/forecast_ledger.py` (531 L) | `tests/test_forecast_ledger.py` |
| 4b | Prediction error signal | — | M | `grep "prediction_error\|prediction error"` = **0 hits** | — |
| 4c | Uncertainty estimation | `ConfidenceCalibrationEngine` record/resolve/summary | V (code) | `barrot_agent/evolution/confidence_calibration.py` (94 L) | `tests/test_confidence_calibration.py` |
| 5 | Metacognitive evaluation | `CognitiveIntegrityLoop` outcome ledger + integrity score | V | `barrot_agent/evolution/cognitive_integrity.py` (101 L) | `tests/test_cognitive_integrity.py` |
| 5b | Metacognition as a named mechanism | — | M | `grep -i "metacogn"` = **0 hits** | — |
| 6 | Memory retrieval | `gist_memory.py` (450 L) | U | No dedicated test found. | none |
| 6b | Memory store | `mem_palace.py` (32 L) | U | Append-only markdown, **no retrieval API**. | none |
| 7 | Feedback adaptation | `RecursiveFeedbackLoop` iterations + report | V | `barrot_agent/recursive_feedback.py` (472 L) | `tests/test_recursive_feedback.py` |
| 8 | Goal-directed execution | `smart_agent.py` (1223 L), `orchestration/` (35 files) | U | Present, large; no single test for planning quality. | partial |
| 8b | Run recording / replay | `flight_recorder.py` (71 L) | U | Reader only; no writer in this module. | none |

Measured term counts over `barrot_agent/`, `core/`, `utils/` (Python only):

| Term | Hits |
|---|---|
| `self_model` / `self-state` / `self_state` | 0 |
| `metacogn` | 0 |
| `prediction_error` / `prediction error` | 0 |
| `active inference` | 0 |
| `world_model` / `world model` | 0 |
| `goal_state` / `goal state` | 0 |
| `free_energy` / `free energy` | 2 |
| `uncertainty` | 3 |
| `confidence` | 208 |
| `calibrat` | 64 |

The asymmetry is the finding: there is a large confidence-recording surface and
almost no uncertainty-driven control.

### The measured defect that gates everything else

`data/evolution/confidence_calibration.json` holds **424** records. Every record
has `claim_id`, `confidence`, `status`, `outcome`. **Resolved outcomes: 0.**
Status distribution: candidate 174, unverified 129, disputed 43, supported 39,
challenged 39. `outcome` is `null` in all 424.

So the calibration engine has never been calibrated. No Brier score, no expected
calibration error, no reliability diagram can be produced from the existing
store. `ForecastLedger` has the same problem in this tree: no database file
exists (`find . -name "*.db"` returns nothing), so its resolution path has never
run here either.

This is not a philosophical problem. It means "Barrot knows its own accuracy" is
currently false, and no experiment in this directive can be scored until it is
addressed.

## 2. Scientific source inventory

Built by `scripts/cac001_sources.py` into `data/research/cac001_sources.json`
using the existing TRACE-5 retrieval and grading path in `scripts/re_v2.py`.
MMI (`barrot_agent/mmi_v1.py`, `mmi_adapter.py`) has no live acquisition
component wired in this tree — only tests construct `MMIEngine`. Ingestion
therefore used the TRACE-5 fetch path, which stores title, year, venue, DOI,
abstract, and a literal quote check. That substitution is recorded here rather
than hidden.

Result: 10 records, 5 graded Q (a quote in the retrieved abstract matches
verbatim), 5 graded E (existence verified, publisher supplied no abstract).

| Theory | Source | DOI | Grade |
|---|---|---|---|
| GNW | Dehaene & Changeux 2011, *Neuron* | 10.1016/j.neuron.2011.03.018 | E |
| GNW | Mashour et al. 2020, *Neuron* | 10.1016/j.neuron.2020.01.026 | E |
| IIT | Tononi 2004, *BMC Neuroscience* | 10.1186/1471-2202-5-42 | Q |
| IIT | Oizumi et al. 2014, *PLoS Comput Biol* | 10.1371/journal.pcbi.1003588 | E |
| IIT | Albantakis et al. 2023, IIT 4.0, *PLoS Comput Biol* | 10.1371/journal.pcbi.1011465 | Q |
| Predictive processing | Rao & Ballard 1999, *Nat Neurosci* | 10.1038/4580 | E |
| Predictive processing | Clark 2013, *Behav Brain Sci* | 10.1017/S0140525X12000477 | Q |
| HOT | Lau & Rosenthal 2011, *Trends Cogn Sci* | 10.1016/j.tics.2011.05.009 | E |
| HOT | Fleming 2020, *Neurosci Conscious* | 10.1093/nc/niz020 | Q |
| Active inference | Friston et al. 2017, *Neural Computation* | 10.1162/NECO_a_00912 | Q |

Gap in the inventory itself: **GNW has zero verified quotes.** Both primary
sources are Elsevier deposits with no Crossref abstract. Any GNW claim used in
this workstream is therefore held at grade E until a licensed full text or an
open preprint is ingested.

Every record carries a falsifier and a "does not show" field. Competing
interpretations are preserved by keeping the critique sources separate from the
theory sources; no majority vote is taken.

## 3. Theory-to-mechanism mapping

| Theory | Operational analogue in Barrot | Fit | What is missing |
|---|---|---|---|
| **Global Neuronal Workspace** | `CognitiveEventBus` (publish/subscribe), `DualAgentDeliberation` (shared evidence packet, then a gate) | Partial | No competition for a limited capacity, no selection, no guarantee that a broadcast is globally readable. The bus delivers to registered handlers only. |
| **Integrated Information Theory** | None | Absent | No cause-effect structure, no integration measure, no Φ analogue. IIT's axioms concern experience, which this workstream does not claim; only an integration proxy would be operational. |
| **Predictive Processing** | `ForecastLedger` (probabilities, resolution, scoring), `ConfidenceCalibrationEngine` | Partial | Predictions are not connected to perception or action, and no prediction-error signal drives an update. The ledger is write-mostly. |
| **Higher-Order Theories** | `ConfidenceCalibrationEngine` (first-order confidence), `CognitiveIntegrityLoop` (outcome evaluation) | Partial | No second-order model of the system's own reliability. Confidence is recorded, never scored, so it cannot be corrected. |
| **Active Inference** | None | Absent | No expected free energy, no epistemic action selection, no policy comparison. `orchestration/` selects tasks, not by expected information gain. |

## 4. Gap matrix

| ID | Capability | State | Missing piece | Proposed improvement | Test | Cost |
|---|---|---|---|---|---|---|
| G1 | Calibration measurement | Broken | Outcomes never resolved; no scoring path | Resolve predictions mechanically and compute Brier + ECE | unit + offline run on resolved fixtures | ~0 tokens, seconds |
| G2 | Self-model | Missing | No computed representation of own state | Derived snapshot: head SHA, module inventory, test status, open gaps — generated, not hand-written | snapshot matches `git`/pytest facts | ~0 tokens |
| G3 | Prediction-error loop | Missing | No error signal feeds back | Score every forecast, feed residual into the next confidence | replay a synthetic stream | low |
| G4 | Uncertainty-gated compute | Missing | Decisions always pay full cost | Escalate to an expensive check only inside an uncertainty band | accuracy vs deep-check count | low |
| G5 | Workspace selection | Partial | Bus has no capacity limit or competition | Rank broadcasts by expected utility, cap per round | selection quality on fixture events | low |
| G6 | Memory retrieval | Unverified | `mem_palace` has no retrieval API | Add indexed retrieval over the same files | retrieval precision on fixtures | low |
| G7 | Integration measure (IIT proxy) | Missing | No Φ analogue | Only if G1–G4 show benefit; otherwise drop | — | high, defer |

G7 is deliberately deferred. IIT's formalism is expensive and its target is
experience, not computation; building it first would be novelty, not capability.

## 5. First controlled experiment

### E0 — calibration instrument (enabling step, implemented)

Question: can Barrot measure its own calibration today?

Procedure: load the confidence store, classify each record as resolvable or
unresolvable, and score resolvable records with Brier score, expected calibration
error, and a reliability table. Refuse to report a score when nothing resolves.

Measured result on the current store: **424 records, 0 resolvable.** The
instrument returns `resolvable: 0` and no score. That is a negative result and it
is recorded as one: the existing store cannot support calibration because it
stores a hash with no resolvable claim text.

Not a failure of the hypothesis, a failure of the data contract. It sets the
schema requirement for E1.

### E1 — uncertainty-gated verification (designed, not yet run)

Hypothesis: allocating a deep check only where confidence is uncertain preserves
decision accuracy at lower cost than checking everything.

- Task: binary verification of repository self-claims (`path` + `sha256`), half
  of them mutated by a seeded RNG. Ground truth is known by construction, so
  scoring needs no model judgement.
- Baseline A: shallow check only (path exists), decide at p > 0.5.
- Baseline B: deep check every item (full hash). Accuracy ceiling, cost 1.0/item.
- Experimental: shallow check; if p falls inside an uncertainty band, pay for the
  deep check; otherwise decide. Band and threshold fixed before the run.
- Metrics: accuracy, false-accept rate, deep-check count per item, Brier score,
  wall-clock.
- Falsifier: the experimental arm does not beat A on accuracy, or does not beat B
  on cost while matching its accuracy.
- Controls: same claim set, same seed, same machine; arms differ only in the
  gating policy.

### Immutable baseline

`git` head at experiment start, recorded in the run artifact along with the seed,
the claim-set hash, and the policy parameters. The baseline arm is re-run, not
reconstructed from memory.

## 6. What this document does not claim

- It does not claim Barrot is conscious or has experience.
- It does not claim GNW, IIT, HOT, predictive processing, or active inference are
  correct theories of consciousness. Their status is an open scientific question.
- It does not claim any of the five mechanisms improves capability. That is the
  hypothesis under test, and E0 has already produced one negative result.
- GNW evidence in the inventory is grade E; no GNW claim is treated as verified.

## 7. Next steps

1. Build E0 as a runnable instrument with tests (done in this change).
2. Fix the calibration data contract so a record carries resolvable claim text.
3. Build and run E1 on the controlled claim set.
4. Only if E1 shows a measurable gain, extend to a second capability
   (self-state accuracy, G2) with the same baseline discipline.
