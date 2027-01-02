# SKILL-INDEX

Single source of truth for the active B-ACES skill library.
Isolated candidates are staged under runs/B-ACES/candidates and are not active until explicitly promoted.
Law: NO FILE = NO SKILL. NO TEST = NO CLAIM. NO HASH = NO TRUTH.

| skill name | version | status | test result | hash |
|---|---|---|---|---|
| debian-verify | 1.0.0 | draft | test_01 FAIL (premise false: path EXISTS, skill behaved correctly) | a002e66e9a47bd09c9ad7803cc0e221936e69d777b7a436b0d8834dafd5a7186 |
| hf-component-metadata | 1.0.0 | draft | test_01 PASS (8/8 files verified, manifest c1dd708d, 0 claims default parser) | 899abe7ee5135a5c4b24adb7d6601b314cf860eb9c548752ed33b991e6b8f44f |
| video-evidence-intake | 1.0.0 | draft | test_01 PASS (3 millennium + 10 research written, 0 dupes on rerun, HMAC ok; runtime trigger tests pending) | ea08f438306e5f4db3d827ee78f99ae9b272e113aba3e767ade5784a2f3c4631 |
| _template | 0.0.0 | placeholder | n/a (no test, not a skill) | see files/ |

Hash = SHA-256 of skills/<name>/SKILL.md.

## Rules

- The active table is the only production skill registry. Do not create a parallel registry.
- A skill enters this table only after its directory, SKILL.md, metadata.json, CHANGELOG.md, and tests/test_01.md all exist on disk.
- Status candidate = isolated under runs/B-ACES/candidates; never active and never loaded as a production skill.
- Status draft = active-library files exist and test results are recorded, but trigger/runtime validation or regression evidence is incomplete.
- Status verified = positive and negative trigger tests pass through the actual Barrot runtime, at least one real-case test passes, and no known regression remains.
- Status promoted = verified, independently reviewed, explicitly approved, and added to the active table.
- No entry may claim verified or promoted without linked evidence and the matching SKILL.md SHA-256.
- The candidate factory is barrot_agent/inbound/skill_factory.py. It stages and validates isolated candidates; it does not activate them or edit this index.
