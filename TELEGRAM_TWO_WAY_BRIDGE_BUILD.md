# BARROT TELEGRAM TWO-WAY BRIDGE — IMPLEMENTATION

Implement directly in the existing Barrot V3 architecture.

OBJECTIVE:
Turn @BarrotOmniInnovateBot into a secure two-way interface to Barrot.

REUSE:
- Existing TELEGRAM_BOT_TOKEN.
- Existing TELEGRAM_CHAT_ID.
- Existing GitHub Telegram reporting workflow.
- Existing Barrot orchestration, task execution, memory and state systems.
- Existing safety and approval controls.

IMPLEMENT:
1. Telegram long-polling receiver using getUpdates.
2. Authenticate incoming messages against the configured TELEGRAM_CHAT_ID.
3. Reject unauthorized senders and groups by default.
4. Route authorized commands into Barrot's existing orchestration interface.
5. Return execution results through Telegram sendMessage.
6. Support /start, /help, /status and /report.
7. Persist update offsets to prevent duplicate command execution.
8. Recover from network interruptions and Telegram API rate limits.
9. Keep the bridge running as a manageable background service.
10. Log activity without exposing credentials or private message contents unnecessarily.

SECURITY:
- Never expose tokens in logs or source files.
- Never execute arbitrary shell commands from Telegram.
- Require existing authorization and human approval for sensitive actions.
- No autonomous trading, deployment, publication, financial transfers or external outreach without authorization.

CONSTRAINTS:
- Do not duplicate the scheduler, agent, memory system or reporting workflow.
- Do not change the five equal-priority missions.
- Do not weaken Barrot V3 safety controls.
- Do not merge, deploy or publish without authorization.
- Preserve existing functionality.

TEST:
- Authorized and unauthorized sender handling.
- Command routing.
- Duplicate update prevention.
- Restart and recovery.
- Telegram API failures.
- Approval-gated actions.
- Existing Telegram reporting tests.

IMPLEMENT, RUN TARGETED TESTS, FIX FAILURES, AND REPORT EXACT FILES CHANGED AND TEST RESULTS.
Do not stop at a proposal or another audit.
