"""Entry point for the B-Agent GPT Actions HTTP server."""
from __future__ import annotations

import sys
from pathlib import Path

# Direct execution puts scripts/ first on sys.path, where scripts/barrot_agent.py
# shadows the package. The repository root must win.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from barrot_agent.gpt_api import run_server  # noqa: E402

if __name__ == "__main__":
    run_server()
