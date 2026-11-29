"""Allow `python -m barrot_agent.telegram`."""

from .bot import main

if __name__ == "__main__":
    raise SystemExit(main())
