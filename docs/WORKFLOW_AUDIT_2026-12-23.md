# GitHub Actions Workflow Audit (2026-12-23)

Inventory of `.github/workflows/` on `main` (`90e7d77`): **93 active `.yml` files** and **8 `.disabled` files**.

## Summary

| Category | Count | Notes |
|---|---:|---|
| Active `.yml` files | 93 | Total workflow definitions parsed by GitHub |
| Already disabled/stubbed | 48 | Inert stubs (`if: false` or disabled header); **kept intentionally** because governance tests assert their containment |
| Scheduled (`cron:`) | 11 | Automated recurring workflows (see table below) |
| Write permissions (`contents: write` or `pull-requests: write`) | 5 | High-privilege surface requiring scrutiny |
| Unreferenced manual-only | 6 | No schedule, no push/PR trigger, no code/test references |
| `.disabled` files | 8 | Already renamed out of `.yml` |

> **Important correction:** Earlier summaries described all 93 `.yml` files as "active." In fact, 48 of them are already disabled stubs referenced by containment tests (`tests/test_automation_containment.py`, `tests/test_external_action_gates.py`, `tests/test_paper_trader_workflow_safety.py`, `tests/test_upgrade_audit.py`, `tests/test_defensive_self_test.py`). Do **not** delete those stubs without updating the corresponding governance tests.

## Highest-priority security finding

- **`barrot-pr-automerge.yml`** runs every 30 minutes (`*/30 * * * *`) with `contents: write` and `pull-requests: write`, attempting to squash-merge **every open PR** without checking CI results, draft state, labels, or owner approval.
- **Remediation status:** Open draft PR **#1785** (`security/read-only-discovery-disable-unqualified-automerge-20261218`) already quarantines `barrot-pr-automerge.yml`, downgrades `continuous-discovery-flywheel.yml` to `contents: read`, and adds `tests/test_scheduled_workflow_governance.py`. All automated checks on #1785 passed; its only `Merge readiness` blocker is `PR must be marked ready for review`. Do not duplicate this PR—mark it ready and merge once approved by the owner.

## Write-permission workflows (5)

| Workflow | Risk / Purpose |
|---|---|
| `barrot-pr-automerge.yml` | Scheduled every 30 min; merges all open PRs (**quarantined by PR #1785**) |
| `continuous-discovery-flywheel.yml` | Scheduled every 6h; pushes to `science/discovery-state` (**downgraded to `contents: read` by PR #1785**) |
| `barrot-pr-resolver.yml` | Automated PR repair proposal/apply workflow |
| `barrot-approve-pr.yml` | PR approval workflow |
| `release.yml` | Release publishing workflow |

## Scheduled workflows (11)

- `barrot-pr-automerge.yml` (`*/30 * * * *`) — **quarantine via PR #1785**
- `xrp-public-ingestion.yml` (`3 * * * *`, `15 0 * * *`) — hourly/daily public XRP capture
- `cross-analysis.yml` (`50 * * * *`) — hourly cross-analysis
- `continuous-discovery-flywheel.yml` (`0 */6 * * *`) — **read-only via PR #1785**
- `paid-issue-hunter.yml` (`17 */6 * * *`) — read-only evidence commit (ignored by `ci.yml`)
- `pillars-check.yml` (`0 13 * * *`) — daily check
- `dependency-audit.yml` (`17 7 * * 1`) — weekly audit
- `barrot-transparency-audit.yml` (`0 8 * * 1`) — weekly audit
- `money-bounty-scan.yml` (`0 6 * * 1`) — weekly scan
- `hover_bike_updates.yml` (`0 6 * * 1`) — weekly updates (candidate to retire if unused)
- `riemann-harvest.yml` (`17 3 * * 1`) — weekly harvest

## Unreferenced manual-only candidates for review (6)

These have no schedule, no push/PR/workflow trigger, and no references in `barrot_agent/`, `scripts/`, or `tests/`:

- `audio-ingest.yml` (stub)
- `barrot-controlled-feature-validation.yml`
- `barrot-speak.yml` (stub)
- `free-image-gen.yml` (stub)
- `knowledge-signal-cycle-btc.yml` (stub)
- `make-track.yml` (stub)

## Recommended follow-up

1. Owner marks PR **#1785** ready for review and merges it.
2. Decide whether `hover_bike_updates.yml`, `money-bounty-scan.yml`, and `riemann-harvest.yml` still justify weekly scheduled runs.
3. Keep the 48 containment stubs unless you explicitly want to retire the corresponding assertions in `tests/test_automation_containment.py` and related governance tests.
