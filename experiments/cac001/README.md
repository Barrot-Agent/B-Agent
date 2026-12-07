# CAC-001 experiments

Controlled measurement for the integrated cognitive cycle described in
`docs/research/CAC-001-INTEGRATION.md`. Delivered on branch `cac-001-phase2`.

## Files

| File | Purpose |
|---|---|
| `run_e1.py` | Builds 150 artifact copies with seeded mutations, runs four arms, writes `evidence.json` |
| `check_determinism.py` | Runs E1 twice and fails if any non-clock field differs |
| `evidence.json` | Last measured result (one run; timestamps and digest are per-run) |

## Run

```bash
# from the repository root
python3 experiments/cac001/run_e1.py
python3 experiments/cac001/check_determinism.py
python3 -m pytest -o addopts= -q tests/test_cognition_core.py tests/test_cognition_cycle.py
```

Exit codes are meaningful: `check_determinism.py` returns 1 and prints the
differing paths if a run is not reproducible, and `run_e1.py` returns non-zero
if the ground-truth fingerprint function is missing.

Requirements: Python 3.11+, no network, no API keys. Artifacts are copied to
`/tmp/opencode/cac001-e1` and recreated on every run.

## E1 design

Predict whether an artifact still matches its audited fingerprint, then verify.

- Ground truth is `Fingerprint.create(name, size, text)`, the function the
  capability audit used. A plain byte SHA-256 does not match the recorded
  fingerprints (0/150); the recomputed audit fingerprint matches 150/150.
- Half the items are mutated with one of four seeded mutations: byte flip,
  truncate, append, delete. Label balance 0.50.
- 75 items fit the calibration map, 75 are holdout. Arms run on the holdout.

## E1 results (seed 7)

| Arm | Behaviour | Brier | ECE | Accuracy | False accept | Verify cost |
|---|---|---|---|---|---|---|
| A | raw heuristic, no verification | 0.1359 | 0.1613 | 0.8933 | 0.1067 | 0.00 |
| B | verify everything | 0.0000 | 0.0000 | 1.0000 | 0.0000 | 1.00 |
| C before fit | cycle, identity calibration | 0.1359 | 0.1613 | 1.0000 | 0.0000 | 0.88 |
| C after fit | cycle, fitted calibration | 0.1293 | 0.1085 | 1.0000 | 0.0000 | 0.72 |

What the numbers support:

- The integration removes the 10.7% false-accept rate of the existing
  heuristic, at 72% of the cost of verifying everything.
- Fitting on 66 verified train outcomes changes subsequent behaviour: cost
  0.88 → 0.72, Brier 0.1359 → 0.1293, ECE 0.1613 → 0.1085, accuracy unchanged
  at 1.0.
- All 21 unresolved predictions are flagged; state round-trips (204 claims,
  version 204); `GistMemory` top-1 retrieval is 0.90 over 40 queries.
- Negative: 8 wrong verified predictions, 0 flagged by metacognition. The checks
  are structural and never compare a prediction with its outcome.
- Negative: the only cross-domain candidate was rejected (coefficient -0.3709,
  consistency 0.62, reason `weak coefficient`).

Arm B reports the verified label as its probability, so its Brier of 0 is a
cost reference, not evidence of calibration.

## Reproducibility and cost

Two runs at the same seed agree on every field except `state.digest`,
timestamps, and elapsed times; `check_determinism.py` enforces that. The
experiment takes about 8 s, copies 150 files, uses no model tokens, and peaks at
about 36 MB RSS.
