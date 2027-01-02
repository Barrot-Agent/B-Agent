#!/usr/bin/env python3
"""Compatibility shim for the Hugging Face math component puller.

The canonical implementation lives in
``barrot_agent.research.hf_math_puller``. This root-level module is kept so
existing commands and tests that invoke ``python barrot_hf_math_puller.py``
keep working; it contains no independent logic.

Usage:
    python barrot_hf_math_puller.py --discover
    python barrot_hf_math_puller.py --inspect nvidia/OpenMath-Nemotron-14B
    python barrot_hf_math_puller.py --pull nvidia/OpenMath-Nemotron-14B
"""

from __future__ import annotations

from barrot_agent.research.hf_math_puller import (
    BarrotHFMathPuller,
    HFMathPullerError,
    LicenseNotAllowed,
    MMIAppendFailed,
    ModelCandidate,
    PullFailed,
    SizeLimitExceeded,
    main,
)

__all__ = [
    "BarrotHFMathPuller",
    "HFMathPullerError",
    "LicenseNotAllowed",
    "MMIAppendFailed",
    "ModelCandidate",
    "PullFailed",
    "SizeLimitExceeded",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
