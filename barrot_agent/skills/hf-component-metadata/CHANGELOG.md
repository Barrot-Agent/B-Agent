# CHANGELOG — hf-component-metadata

## v1.0.0 — 2026-12-15

- Created. First skill extracted from the Hugging Face research work; scoped to
  metadata extraction, explicitly not to "reverse engineering".
- Implementation: `barrot_agent/research/hf_component_metadata.py`, a thin facade
  over the existing `hf_math_components` bridge. No second pipeline: the facade
  re-exports `load_snapshot`, `load_snapshots`, `ComponentSnapshot`,
  `BundleProfile`, `build_research_bundle`, `rank_track_candidates` and adds one
  entry point plus a summary helper.
- Boundaries: read-only, no network, no `huggingface_hub` import, no model
  execution. `capability_evidence` is fixed at `UNMEASURED`.
- Integrity: manifest sidecar, per-file size and SHA-256, and path-escape checks
  all fail closed via `ComponentIntegrityError`.
- Security: never writes to the snapshot; licence reported verbatim; no
  credentials read or logged.
- Test: `tests/test_01.md` (real run against `ylfeng/ReF-Decompile`, 8/8 files).
  Contract tests: `tests/test_hf_component_metadata.py` (10 cases, synthetic
  snapshots, no network).
- Status `draft`, not `verified`: per the skill-index rules, only CCS installer
  verification (sandbox + policy + test + audit) may mark a hand-authored skill
  `verified`.
