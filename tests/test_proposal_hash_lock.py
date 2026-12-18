from __future__ import annotations
import pytest
from barrot_agent.mcp_pingpong import MCPProposal, MCPPingPong

def test_proposal_hash_locks_and_blocks_tampering() -> None:
    prop = MCPProposal(server_id="srv-1", description="Audio master gain proposal", score=0.9, adapter_class="AudioAdapter", rationale="Master gain +1.5dB")
    assert len(prop.proposal_hash) == 64 and prop.verify_hash() is True
    prop.score = 0.99
    assert prop.verify_hash() is False
    with pytest.raises(ValueError, match="proposal_hash mismatch"):
        MCPPingPong().run(prop)
