"""Bounded resource tracker for one RSI cycle."""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timezone


class BudgetExhausted(RuntimeError):
    """Raised when a cycle exceeds any of its limits."""


@dataclass
class Budget:
    """Tracks tokens, wall-clock seconds, and compute units for one cycle.

    All limits are hard stops. Callers must check before each expensive step.
    """
    max_tokens: int = 100_000
    max_seconds: float = 300.0
    max_compute_units: int = 100
    tokens_used: int = 0
    compute_units_used: int = 0
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def seconds_used(self) -> float:
        return (datetime.now(timezone.utc) - self.started_at).total_seconds()

    def charge_tokens(self, n: int) -> None:
        if n < 0:
            raise ValueError("charge must be non-negative")
        self.tokens_used += n
        if self.tokens_used > self.max_tokens:
            raise BudgetExhausted(
                f"token budget exhausted: {self.tokens_used} > {self.max_tokens}"
            )

    def charge_compute(self, units: int) -> None:
        if units < 0:
            raise ValueError("charge must be non-negative")
        self.compute_units_used += units
        if self.compute_units_used > self.max_compute_units:
            raise BudgetExhausted(
                f"compute budget exhausted: {self.compute_units_used} > {self.max_compute_units}"
            )

    def check_time(self) -> None:
        secs = self.seconds_used()
        if secs > self.max_seconds:
            raise BudgetExhausted(f"time budget exhausted: {secs:.1f}s > {self.max_seconds}s")

    def remaining(self) -> dict:
        return {
            "tokens": max(0, self.max_tokens - self.tokens_used),
            "seconds": max(0.0, self.max_seconds - self.seconds_used()),
            "compute_units": max(0, self.max_compute_units - self.compute_units_used),
        }
