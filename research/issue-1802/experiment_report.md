# Controlled Experiment: Non-Vacuous Math-Discovery Verification

## Hypothesis

Baseline `HypothesisFormalizer` (commit `df887f2d5075cb93fa34a2163f2eb00ca20113ac`) emits
`assert <sanitized_a>.type_signature == <sanitized_b>.type_signature`:
1. For qualified node ids (e.g. `Mathlib.Algebra.Group.Defs`) this raises `NameError` because the execution namespace is keyed by raw node ids.
2. For links with identical signatures it passes without checking the miner's recorded `shared_structure` (dependencies/tokens), so corrupting evidence still passes.

Candidate replaces it with `locals()["<raw id>"]` checks of recorded shared dependency ids and structural tokens, and changes the discovery outcome from `PROMOTED` to `ANALOGY_CANDIDATE` with explicit `formal_proof=false` and `independent_verification=false`.

## Method

Script: `research/issue-1802/experiment_math_verification.py`
Command (from repository root):

```
python3 research/issue-1802/experiment_math_verification.py
```

Four read-only repository corpora (SHA-256):

- `data/math_corpus_sample.json` `65274602f0b6e0f7a224ba213f0026a36ed0c2914ed998d4f0538b3a71ee6b8c` (6 nodes)
- `data/math_corpus_real_sample.json` `e31a33d09a950688299dd46a239c546217822d2d18b204b0804ce8418fbaec1d` (185 nodes)
- `data/mathlib_slice.json` `7fe2a0ecd6a1bfd149f9507961445afc480ee02e97b1eba4dad547c8fcc337c8` (8 nodes)
- `data/math_corpus_converged.json` `fb26804f4d14a9a8efce8bbc171ded13c5176e73300947bccbe848e560f13c6f` (372 nodes)

Baseline formalizer is loaded from git commit `df887f2d5`; candidate is the current module. For each mined link, both assertions execute; each is also tested against intentionally corrupted nodes (dependencies emptied and type signature emptied) to detect tautological acceptance.

## Results (`experiment_results.json`)

| Corpus | Nodes | Links | Baseline exec true | Baseline NameError | Baseline accepts corrupted | Candidate exec true | Candidate NameError | Candidate accepts corrupted |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| math_corpus_sample | 6 | 1 | 1 | 0 | 1 | 1 | 0 | 0 |
| math_corpus_real_sample | 185 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| mathlib_slice | 8 | 3 | 0 | 3 | 0 | 3 | 0 | 0 |
| math_corpus_converged | 372 | 2 | 0 | 2 | 0 | 2 | 0 | 0 |
| **Totals** | **571** | **6** | **1** | **5** | **1** | **6** | **0** | **0** |

`barrot_agent.rsi.evidence.assess_improvement` on baseline vs candidate snapshots
(lower-is-better: `qualified_id_name_error_count`, `corrupted_evidence_accept_count`):
`eligible=true`, `improved=true`, `score=2.3333333333333335`, `regressions=[]`,
because `executable_link_count` 1→6, `qualified_id_name_error_count` 5→0,
`corrupted_evidence_accept_count` 1→0.

Discovery script behavior is verified by tests:
- `tests/test_rsi_math_discovery.py`: outcome `ANALOGY_CANDIDATE`, ledger verification flags; new qualified-id regression test passes without NameError.
- `tests/test_math_hypothesis_formalizer.py`: qualified-id assertion executes and fails when shared dependencies are removed.
- `tests/test_math_discovery_demo.py`: demo reports structural consistency, `formal_proof=false`.

## Limitations

- Corpora are repository fixtures, not held-out external benchmarks.
- Passing the shared-structure consistency check is **not** a formal proof, mathematical validation, or independent corroboration.
- The `assess_improvement` call was run by the same agent that proposed the change; it is a measured metric check, not independent approval.
- The RSI outcome-label change is verified by unit tests, not by the metric comparison alone.

## Interpretation

The candidate removes false rejection of qualified ids and removes a tautological acceptance path on the fixture corpora. It does not upgrade structural similarity into proof. The remaining research question is whether richer signatures/depth plus independent formal verification can produce genuinely non-trivial mathematical hypotheses without false promotion.
