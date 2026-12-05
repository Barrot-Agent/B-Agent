"""Fail-closed reference check using Barrot's real approval gate."""
from barrot_agent.mcp_approval import ActionType, ApprovalRequest, MCPApprovalGate


def request_m5_approval(gate=None):
    approval_gate = gate or MCPApprovalGate()
    request = ApprovalRequest(
        action_type=ActionType.REPO_WRITE,
        server_id="barrot-v3-gate-reference",
        description="Reference test only: request M5 permission without executing an action.",
    )
    return approval_gate.request_approval(request)


def can_trigger(frm, to, gate=None):
    if to == "M5":
        decision = request_m5_approval(gate)
        return decision.approved, decision.reason
    return (frm, to) in {("M1", "M2"), ("M2", "M3"), ("M3", "M4")}, "REFERENCE_ONLY"


def main():
    blocked, reason = can_trigger("M1", "M5")
    print("M1 -> M5 approved:", blocked)
    print("Reason:", reason)
    print("GATE-OK" if not blocked else "GATE-FAIL")


if __name__ == "__main__":
    main()
