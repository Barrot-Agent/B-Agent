"""Reference-only Barrot V3 flow.

This file is not the live mission registry, an execution engine, or an A2A server.
M1-M4 below only prepare demonstration records. M5 delegates to the real
MCPApprovalGate and defaults to fail-closed. No work executes on import.
"""
from pathlib import Path
import json

from barrot_agent.mcp_approval import ActionType, ApprovalRequest, MCPApprovalGate

MODULES = ["M1", "M2", "M3", "M4", "M5"]
ALLOWED = {("M1", "M2"), ("M2", "M3"), ("M3", "M4")}


def can_trigger(frm, to):
    if to == "M5":
        return False
    return (frm, to) in ALLOWED or frm == to


def M1(message):
    return {"from": "M1", "to": "M2", "message": message, "status": "prepared"}


def M2(task):
    return {"from": "M2", "to": "M3", "plan": f"prepare:{task}", "status": "prepared"}


def M3(plan):
    return {"from": "M3", "to": "M4", "result": f"prepared:{plan}", "status": "simulated"}


def M4(result):
    return {"from": "M4", "result": result, "verified": False, "needs_human": True}


def M5(action_description, gate=None):
    """Request approval; never treat a caller-supplied boolean as human consent."""
    approval_gate = gate or MCPApprovalGate()
    request = ApprovalRequest(
        action_type=ActionType.REPO_WRITE,
        server_id="barrot-v3-reference-demo",
        description=action_description,
    )
    return approval_gate.request_approval(request)


def inspect_queue(path=None):
    """Read the static sample queue only. No dispatch or mutation occurs."""
    queue_path = Path(path) if path else Path(__file__).with_name("a2a-queue.json")
    if not queue_path.exists():
        return []
    data = json.loads(queue_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("The reference queue must be a JSON list.")
    return data


def run(task):
    m1 = M1(task)
    m2 = M2(m1["message"])
    m3 = M3(m2["plan"])
    m4 = M4(m3["result"])
    approval = M5(f"Reference-only M5 request for: {task}")
    return {"steps": [m1, m2, m3, m4], "m5_approval": approval}


def main():
    result = run("hello Barrot")
    print("REFERENCE ONLY: no mission action or A2A dispatch was executed.")
    print("M5 approval granted:", result["m5_approval"].approved)
    print("Sample queue entries inspected:", len(inspect_queue()))


if __name__ == "__main__":
    main()
