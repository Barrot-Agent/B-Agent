# Issue #1802 Research Artifacts

Video: https://www.youtube.com/watch?v=PoBEzmx1O_4 — "AI Is Now Building Itself... What Happens To YOU, Year By Year" (AI Revolution, published 2026-12-23, 47:37).

All claims are treated as claims, not established facts. Forecasts/scenarios are labelled as such.

| File | Deliverable |
|---|---|
| `claim_ledger.json` | A. 39 timestamped video claims with speaker/source links, status/confidence labels, and notes |
| `bibliography.json` | B. 12-area OpenAlex/arXiv metadata bibliography (35 discovery records) plus 8 cited primary sources (7 fetched HTTP 200, 1 blocked HTTP 429); provenance and limitations |
| `source_ledger.json` | Provenance hashes/retrieval times for video metadata, transcript artifacts, primary sources, and raw bibliography responses |
| `capability_map.md` | C. Repository capability map: implemented/tested/prototype/pending and exact module/test evidence |
| `integrated_loop_design.md` | D. MMI → discovery → experiment → corroboration → RSI → verification → transmutation → learning loop with authority separation |
| `capability_gap_ledger.json` | E. Prioritized gaps with impact, dependency, cost, risk, acceptance criteria, smallest next experiment |
| `staged_execution_plan.md` | F. Staged plan with measurable gates, stop and rollback conditions |
| `experiment_math_verification.py`, `experiment_results.json`, `experiment_report.md` | Controlled baseline-vs-candidate experiment and results |
| `compound_capability_cycle.md` | Owner viewpoint: compounding capability-discovery cycle, video-mechanism map, metrics, anti-circularity rules, Cycle 1 experiments |
| `cycle1_mmi_corroboration_demo.py`, `cycle1_mmi_demo_results.json` | Read-only MMI ingest + source-independence/self-corroboration guard demonstration |
| `handoff.md` | G. Concise handoff of inspected, tested, changed, not changed, and status evidence |

Format/readability: JSON files are deterministic dumps from the session generator scripts; markdown files are human-readable summaries. No raw third-party transcript or article bodies are committed; hashes and URLs are recorded instead.
