"""Compatibility shim for the canonical monetization grant narrative."""
from __future__ import annotations

from barrot_agent.monetization.grant_generator import *  # noqa: F401,F403
from barrot_agent.monetization.grant_generator import main  # noqa: F401

if __name__ == "__main__":
    main()
