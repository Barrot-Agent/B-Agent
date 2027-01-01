# SKILL-INDEX

Single source of truth for B-ACES Transmuted v1.1 skills.
Law: NO FILE = NO SKILL. NO TEST = NO CLAIM. NO HASH = NO TRUTH.

| skill name | version | status | test result | hash |
|---|---|---|---|---|
| debian-verify | 1.0.0 | draft | test_01 FAIL (premise false: path EXISTS, skill behaved correctly) | a002e66e9a47bd09c9ad7803cc0e221936e69d777b7a436b0d8834dafd5a7186 |
| hf-component-metadata | 1.0.0 | draft | test_01 PASS (8/8 files verified, manifest c1dd708d, 0 claims default parser) | 899abe7ee5135a5c4b24adb7d6601b314cf860eb9c548752ed33b991e6b8f44f |
| video-evidence-intake | 1.0.0 | verified | test_01 PASS (3 millennium + 10 research written, 0 dupes on rerun, HMAC ok) | 1eaa1c9eb6457b57f617e13ca64c95afbc73177626c074b0a48a55a49bbcb29d |
| _template | 0.0.0 | placeholder | n/a (no test, not a skill) | see files/ |

Hash = SHA-256 of `skills/<name>/SKILL.md`.

## Rules

- A skill enters this table only after its directory, `SKILL.md`, `metadata.json`,
  `CHANGELOG.md`, and `tests/test_01.md` all exist on disk.
- Status `draft` = files exist, test executed, result recorded verbatim.
- Status `verified` = at least one test PASS.
- No entry may claim `verified` without a listed test result.
