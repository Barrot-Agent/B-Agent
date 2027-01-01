# Repository Consistency Audit — 2026-12-22

## Scope and baseline

- Repository: Barrot-Agent/B-Agent
- Live main at audit start: f1154d141928d36ad6c8ea131dccc34f5c5331b2
- GitHub recursive tree: 3,366 blobs; tree response was not truncated.
- The uploaded repository archive contained 3,363 files and did not include three later additions on live main: conftest.py, tests/test_rung_g2_extended.py, and tests/test_rung_g2_composition.py. Those files were treated as live-repository additions, not assumed absent.

## Confirmed consistency defects

### 1. Mission contract mismatch

AGENTS.md declares five co-equal missions, but the live mission registry, manifests, runtime prompt, OpenCode agent instructions, and regression tests still encoded three priority-1 missions plus two priority-2 supporting programs.

The reconciliation branch changes:
- Both root and packaged mission manifests to five priority-1 missions.
- Scheduling to the durable round-robin policy across all five missions.
- MissionRegistry validation and rendered role labels.
- Barrot runtime prompt and mission-objective context.
- OpenCode agent instructions.
- Cursor-store, cross-process, XRP contract, and prompt regression tests.
- Commercial acquisition metadata to explicitly state it is not a sixth mission.
- The November 29 commercial pipeline status to be labeled historical and unknown until re-verified.

Root and packaged mission manifests are byte-identical on the reconciliation branch.

### 2. Genuine duplicate implementation

The exact-content scan found 63 duplicate-content groups covering 145 paths on live main. Most are deliberate:
- Hugging Face standalone deployment mirrors.
- Root/package compatibility copies and mirrored data.
- Root-level documentation compatibility paths.
- Immutable backups, experiment outputs, and historical evidence.
- Empty Python package markers.

One actual duplicated implementation was barrot_agent/monetization/grant_generator.py and barrot_agent/tools/grant_generator.py. The cleanup branch makes the monetization module canonical, turns the tools path into a compatibility shim, removes import-time printing, and updates the duplicate-shim tests and active inventory notes.

### 3. Audio test environment and coverage

The development requirements omitted soundfile, although the tracked audio test suite imports it. The full suite previously reported 5,815 passed and one failure caused by ModuleNotFoundError: soundfile.

The creative audio coverage gate also reported 88%, below its required 90%. A deterministic edge-test module now covers musical DNA validation/transmutation/memory, production-brief validation, production QC fail-closed paths, and production-pipeline helpers/rendering. Local validation:
- New creative edge tests: 15 passed.
- Audio-focused suite: 112 passed, 4 skipped.
- Duplicate-shim and legacy coverage tests: 32 passed.
- Combined creative edge, duplicate-shim, and legacy tests: 47 passed.

The full repository suite must still pass on each final PR head.

### 4. Dependency audit blocker

pip-audit reports Pillow 13.0.0 / CVE-2026-137940. The advisory indicates versions before 13.1.0 are affected; no patched release is currently available in the audit result. No vulnerability ignore or gate bypass was added. This blocks merging until an upstream fix is available and the exact-head audit passes.

## Static checks on the uploaded snapshot

- Python files parsed: 1,287 after adding the new test file; the only syntax exception is guard.py, which is a historical plain-text checkpoint request, not Python source.
- JSON files checked: 1,250; the only parse exception is .barrot/orbit/command_schema.json, which contains a historical CLI error capture, not a schema and has no active code caller.
- YAML files parsed: 111, no parse errors.
- TOML files parsed: 1, no parse errors.
- Five requirements/constraints manifests checked: no duplicate package declarations within any individual manifest.

The two misclassified historical artifacts were preserved rather than rewritten or deleted because their contents and paths are referenced by historical evidence.

### Repository-state manifest freshness

The tracked .barrot/repo_state_manifest.json was generated on 2026-09-16, records an older Git head, and contains 13,251 workspace paths. It is a historical workspace snapshot, not a verified manifest of the current 3,366-blob GitHub tree. The supplied archive has no .git metadata, so regenerating an authoritative local-workspace manifest from it would fabricate Git state. Do not treat the September manifest as current; regenerate it from the actual repository checkout before relying on it for current corroboration.

## Open pull-request reconciliation

- Closed #1732 because its head commit is an ancestor of #1728; its work is already contained in that successor.
- Closed #1759 and #1760 after reapplying their two action-version updates on current main in #1790.
- #1788: five-mission contract/runtime/test synchronization, missing audio test dependency, and creative coverage tests.
- #1789: canonical grant-generator implementation and compatibility shim.
- #1790: current-base action-pin refresh and synchronized regression assertion.
- #1785: read-only scheduled discovery and removal/quarantine of unqualified scheduled auto-merge behavior; it also receives the audio test dependency and coverage tests.
- #1727, #1728, #1743, #1756, #1786, and #1787 remain open. Their heads are divergent or substantially behind main, and their unique work was not discarded or merged blindly.

## Merge disposition

No PR was merged to main during this audit. Earlier branch heads passed merge-tree verification; final-head merge-tree checks are rerunning alongside the full suite and dependency audit. The Pillow advisory remains the external merge blocker. Historical and divergent engineering branches remain preserved for controlled follow-up.
