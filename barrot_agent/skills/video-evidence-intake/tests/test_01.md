# TEST 01 — video-evidence-intake

CASE: Idempotently ingest `brain_corpus/video_singularity_D8x9Fp0j_3g_register.json` twice into v4.1 HMAC-authenticated `MMILedger`, Clay `ClaimLedger`, and `ResearchClaimLedger`.
EXPECT:
- Run 1 records 1 MMI event, writes 3 Millennium claims and 10 general research claims, rejects 0, and quarantines 8 speculative/claimed/unresolved entries.
- Run 2 records 0 new MMI events and skips 3 Millennium + 10 research claims.
- `MMILedger.verify_detailed(full=False)` and `(full=True)` both return `ok: True`.
- No network access or arbitrary code execution occurs.

## Result

Run: 2027-01-01 (local exact head on `feat/v4-1-facilitation-control-plane`)

```text
RUN1: {"source_id": "video:D8x9Fp0j_3g:569f278de70e", "register_sha256": "569f278de70e5d1f50154b3c763357bd0b689249b3ed1e4df88909cb6c087bad", "mmi_event_recorded": true, "millennium_written": 3, "millennium_skipped": 0, "research_written": 10, "research_skipped": 0, "rejected": []}
QUARANTINED: ['VS-002', 'VS-004', 'VS-006', 'VS-008', 'VS-010', 'VS-011', 'VS-012', 'VS-013']
RUN2: {"source_id": "video:D8x9Fp0j_3g:569f278de70e", "register_sha256": "569f278de70e5d1f50154b3c763357bd0b689249b3ed1e4df88909cb6c087bad", "mmi_event_recorded": false, "millennium_written": 0, "millennium_skipped": 3, "research_written": 0, "research_skipped": 10, "rejected": []}
MMI_VERIFY_INC: True MMI_VERIFY_FULL: True
```

Automated suite (`tests/test_video_singularity_milestone_a.py` + regression suites): **100 passed in 3.50s**.

VERDICT: Matches EXPECT exactly.
STATUS: **PASS**
