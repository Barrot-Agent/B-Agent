"""Test-only sandbox doubles.

These classes deliberately simulate an enforcing backend. They exist so the
CCS -> verification -> self-drop -> learning chain can be exercised on hosts
where no kernel sandbox is available (for example PRoot/Termux, where
``unshare`` is accepted but does not isolate and Landlock returns ENOSYS).

Production code never constructs these. The production default is
``default_sandbox()``, which fails closed. Every record a double produces is
labelled ``backend: "test-double"`` so a reader can tell simulated enforcement
from real enforcement.
"""

from __future__ import annotations

from barrot_agent.capability_synthesis.sandbox import (
    REQUIRED_CONTROLS,
    ResourceLimits,
    SandboxBackend,
    SandboxCapabilities,
    bounded_run,
)


class StrictSandboxDouble(SandboxBackend):
    """Runs commands locally but reports a fully enforced sandbox."""

    name = "test-double"

    def __init__(self, *, enforced: bool = True, limits: ResourceLimits | None = None):
        super().__init__(limits=limits)
        self.enforced = bool(enforced)
        self.detail = (
            "test double: simulated enforcement"
            if self.enforced
            else "test double: simulated unavailable sandbox"
        )

    def _probe(self) -> SandboxCapabilities:
        return SandboxCapabilities(
            backend=self.name,
            enforced=self.enforced,
            controls={name: self.enforced for name in REQUIRED_CONTROLS},
            detail=self.detail,
            evidence={"probe": "test-double", "simulated": True},
        )

    def _execute(self, resolved, *, workspace, environment, tmpdir, timeout_s, limits):
        return bounded_run(
            resolved.argv,
            cwd=workspace,
            env=environment,
            limits=limits,
            timeout_s=timeout_s,
        )
