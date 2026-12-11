# Math Data Convergence Report

**Date:** 2026-12-11  
**Repository:** `/root/barrot/B-Agent-repair-20261125-113820`  
**Branch:** `repair/dual-agent-state-invalidation-session-1130`  
**HEAD at run:** `05e91c6f938cf73fcc9c8b5dcbf42a3c132139d0`  
**Source of data:** local Python source only; no network access.

## 1. What was converged

The converter (`scripts/converge_math_data.py`) AST-parses every top-level
function in three real local domains:

| Domain | Directory | Modules scanned |
|---|---|---:|
| `analysis` | `barrot_agent/analysis/` | 13 |
| `evolution` | `barrot_agent/evolution/` | 37 |
| `rsi` | `barrot_agent/rsi/` | 8 |
| **Total** | | **58** |

Only module-level `def` and `async def` functions are extracted. Classes,
methods, nested functions, and non-Python data files are excluded so that each
node is a single callable definition with a stable qualified name.

## 2. Conversion rules

The output follows the exact schema required by
`barrot_agent/analysis/math_corpus_parser.py`: `id`, `domain`, `signature`,
`deps`.

- **`id`** — `{domain}.{module}.{function}`, for example
  `analysis.math_pattern_miner.wl_hash`. Qualified IDs prevent collisions
  across modules.
- **`domain`** — the source directory (`analysis`, `evolution`, or `rsi`).
- **`signature`** — rendered from the function's AST: positional, keyword-only,
  `*args`, and `**kwargs` argument names, plus type annotations where present,
  and the return annotation. Example:
  `(node: MathNode, all_nodes: dict[str, MathNode], depth: int) -> str`.
  Defaults are not included; absent annotations remain bare argument names.
- **`deps`** — every callee name found in an `ast.Call` inside the function,
  resolved in this order:
  1. a function of the same name in the same module;
  2. the unique function of that name across the whole converged corpus;
  3. otherwise the call is omitted (no invented dependency).

  Method calls resolve by the attribute name (`obj.update()` → `update`).
  Self-recursive IDs are discarded. Dependencies are sorted for deterministic
  output.

## 3. Why this is structurally similar to mathematics

A function definition is a graph node with the same three properties a theorem
or definition has in a formal library:

| Code artifact | Mathematical analogue |
|---|---|
| function name | theorem / definition name |
| signature and annotations | statement, type, and hypotheses |
| called functions | lemmas and definitions used in the proof/body |
| module and directory | theory namespace and mathematical domain |
| call graph | dependency graph between results |

The Weisfeiler-Lehman miner ignores identifier text and compares only
signature plus dependency shape. That is the same abstraction used when asking
whether two results from different areas have the same dependency topology.
The convergence is structural only: it does **not** claim that the code
functions are theorems or that their behavior is correct.

## 4. Results

Command:

```bash
cd ~/barrot/B-Agent-repair-20261125-113820
python3 scripts/converge_math_data.py
```

Observed output:

```
Scanned 58 modules
Parse failures: 0
Duplicate definitions skipped: 0
Nodes: 372  Edges: 620
Domains: analysis=36, evolution=318, rsi=18
Wrote data/math_corpus_converged.json
Parser validation: 372 MathNode objects
```

Output file: `data/math_corpus_converged.json` (~108 KB).

Deterministic output: re-running the converter produced an identical file,
SHA-256 `fb26804f4d14a9a8efce8bbc171ded13c5176e73300947bccbe848e560f13c6f`.

Integrity checks:

- 372 records, 372 unique IDs.
- 620 dependency edges; every dependency target exists in the corpus
  (`missing_dep_targets = 0`).
- 181 functions have no resolved in-corpus call dependency.
- Deterministic ordering: nodes sorted by ID, dependencies sorted.

## 5. Pipeline validation

The converged file loads through the existing parser and runs through the
existing miner without modification:

```python
from barrot_agent.analysis.math_corpus_parser import load_math_nodes
from barrot_agent.analysis.math_pattern_miner import mine_patterns

nodes = load_math_nodes("data/math_corpus_converged.json")
links = mine_patterns(nodes)
```

Observed: **3 cross-domain candidate links** across **2 distinct WL shapes**.
Examples:

- `analysis.character_capability_analyzer.create_character_database` ↔
  `rsi.real_proposals._production_produce` — both `()` with no dependencies.
- `analysis.character_figure_search.main` ↔
  `rsi.real_proposals._production_produce` — same shape.
- `evolution.sec_edgar._require_sec_user_agent` ↔
  `rsi.gap_ledger._now` — both `() -> str` with no dependencies.

These are genuine structural matches but mathematically trivial: empty
signatures and empty dependency sets. They demonstrate that the conversion
pipeline works end to end; they are not evidence of a meaningful mathematical
analogy and should not be promoted as a discovery without richer signatures,
dependency depth, or independent review.

## 6. Limits and negative knowledge

- **Static approximation.** Dependencies are names appearing in `ast.Call`.
  Higher-order functions, dynamic dispatch, reflection, callbacks passed as
  values, and calls constructed at runtime are missed.
- **Name-based resolution.** An attribute call is matched by its final name.
  If a method name is unique it can resolve to a function that is not actually
  the runtime target. Ambiguous names are dropped rather than guessed.
- **Sparse annotations.** Many local functions are unannotated, so signatures
  such as `()` or `(value)` carry little type information. This is why most
  WL groups are small and why the observed matches are trivial.
- **Top-level only.** Classes, methods, nested functions, lambdas, imports, and
  module-level constants are not nodes. Class construction calls therefore do
  not resolve to class definitions.
- **No semantic content.** This is not Lean, Mathlib, or proof data. Function
  bodies are used only for call extraction; no statement is proved, checked,
  or executed.
- **Directory-derived domains.** `domain` is the containing folder, not an
  independently verified mathematical classification.
- **Partly self-referential.** The `analysis` domain includes the miner,
  formalizer, and parser themselves, so the corpus contains part of the
  pipeline that consumes it.
- **No corroboration.** The converged corpus is generated from one local
  revision and has not been independently validated as a research dataset.

## 7. Reproduction

```bash
cd ~/barrot/B-Agent-repair-20261125-113820
python3 scripts/converge_math_data.py
python3 -c "from barrot_agent.analysis.math_corpus_parser import load_math_nodes; print(len(load_math_nodes('data/math_corpus_converged.json')))"
```

The converter reads local files only. It does not modify the miner, the
formalizer, the parser, or the RSI loop.
