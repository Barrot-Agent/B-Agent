# Cross-Domain Synthesis Pipeline — Design Spec

Status: DESIGN (CD-1/CD-2 deferred to next session).
Register: MMI ledger `cross_domain_pipeline_v1`.
Reference: MCDF / BRIDGE / AutoVerifier (2026).

## Goal
Retrieve, corroborate, and rank mechanisms that recur across distant
domains, and emit falsifiable cross-domain hypotheses into the RSI ledger.
Not "search more domains" — "retrieve by mechanism, reward distance."

## 5-layer pipeline
1. INGEST     paper-research-mcp (OpenAlex/Crossref/arXiv/Unpaywall/CORE)
              -> normalized records with DOI provenance
2. STRUCTURE  claim triples (subject, predicate, object) + mechanism tag
3. RETRIEVE   MAS + semantic_distance -> ISI ranking
4. CORROBORATE dual-model synthesis -> CONVERGED / SINGLE-SOURCE / CONTRADICTED
5. LEDGER     EXPERIMENT_PROPOSED with proposal_hash lock (Rung A.5)

## CD-2 module: `barrot_agent/science/cross_domain.py`
Pure Python, deterministic, no ML deps.

### 10 mechanism classes (universal)
feedback_loop, contagion, selection, threshold_transition, coupling,
flow, homeostasis, cascade, bifurcation, hysteresis.
Each has:
- keyword tuple (surface tokens)
- domain_synonyms dict: domain -> tuple(terms)

### Domain families (for distance)
biology: biology, ecology, epidemiology, medicine, neuroscience
physics: physics, mathematics, chemistry, materials
social:  sociology, psychology, economics, political_science
engineering: engineering, computer_science, control_theory, systems

DOMAIN_DISTANCE (pairwise, 0..1):
(bio, phys) 0.7 | (bio, soc) 0.6 | (bio, eng) 0.7
(phys, soc) 0.8 | (phys, eng) 0.2 | (soc, eng) 0.6
same family -> 0.0 | unknown -> 0.5

### Formulas
mechanism_alignment(a, b) -> MAS in [0,1]
  same_mechanism = 0.6 | same_predicate = 0.15 | keyword_jaccard = 0.25
  if mechanisms differ -> min(mas, 0.35)  # not an isomorphism
semantic_distance(domain_a, domain_b) -> 0..1 symmetric
isi_score(a, b):
  gated_mas = mas if mas >= 0.5 else 0
  rarity = 1.0 + 0.5 * semantic_distance
  isi = semantic_distance * gated_mas * rarity / 1.5

### Extraction
extract_claim_triples(text, domain, source_id) -> [ClaimTriple]
  deterministic regex over predicate verbs:
  causes | leads to | drives | results in | triggers | inhibits |
  suppresses | blocks | prevents | increases | decreases | reduces |
  requires | correlates with | is associated with

### Ranking
rank_cross_domain_pairs(claims, min_isi=0.3) -> list sorted by isi desc

### Hypothesis gate
cross_domain_hypothesis(pair, falsification_test=None) -> dict
  falsification_test is REQUIRED for status='proposed'.
  Otherwise status='draft' — cannot enter the RSI ledger.
  Rationale: prevents unfalsifiable analogies flooding PROPOSED.

## CD-3 (next): MMI wiring
- pair -> EXPERIMENT_PROPOSED with payload:
  {mechanism, source_domains, isi, mas, semantic_distance,
   provenance, falsification_test}
- proposal_hash from payload (Rung A.5)
- dual-pass synthesis (same model, different retrieval slices)
  -> CONVERGED only when both passes produce the same mechanism
- EXPERIMENT_OUTCOME verdict: SUPPORTED / REJECTED / CONTRADICTED
- CONTRADICTED when: falsification_test ran and failed, OR sources conflict

## CD-4 (next): RSI loop wiring
- generate_from_literature() in hypothesis_generator.py
  reads high-ISI pairs from .barrot/cross_domain/ranked.jsonl
- emits Hypothesis(source='cross_domain', iv={mechanism, domains},
  dvs=@falsification_metric)
- run_recurring_cycle picks it up via existing dispatch
- SUPPORTED requires falsification_test outcome (not just novelty)

## Non-goals
- No LLM for extraction (deterministic regex only)
- No embeddings on Termux (ontology lookup only, CD-2)
- No unfalsifiable hypotheses into the ledger (gate above)

## Tests (CD-2) — 13, all passing criteria:
- SIR <-> rumor (contagion): ISI >= 0.3, same_mechanism True
- predator-prey <-> TCP (feedback_loop): MAS >= 0.5, ISI >= 0.3
- phase transition <-> market crash (threshold_transition): ISI >= 0.3
- non-isomorphism (contagion vs threshold_transition): MAS < 0.5, ISI < 0.1
- distant beats adjacent (physics<->econ > physics<->eng at same mech)
- domain distance symmetric; same family = 0.0
- classify_mechanism keyword hits for 5 known phrases
- extract_claim_triples basic (2 sentences -> 2 triples with provenance)
- mechanism_alignment same vs diff
- cross_domain_hypothesis draft vs proposed (falsification gate)
- rank_cross_domain_pairs filters below min_isi

## Dependency notes
- `paper-research-mcp` — 30 connectors, free-first (OpenAlex, Crossref,
  arXiv, Unpaywall, Semantic Scholar, CORE...). CD-1 ingest.
- `collision-mcp` — baseline cross-domain probe (usable as CD-2 sanity).
- `cpu-llm` — CPU-first embeddings if CD-4 needs vector search later.
