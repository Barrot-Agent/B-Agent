"""Chameleon Capability Synthesis and autonomous self-bundling support."""

from .catalog import CapabilityCatalog, CatalogEntry, CatalogError, DependencyProbe
from .engine import AcquisitionResult, CapabilitySynthesizer, SynthesisError
from .learning import SynthesisLearningLedger
from .models import (
    CapabilityRecipe,
    CapabilityRequirement,
    CapabilityResolution,
    CommandEvidence,
    DependencyResolution,
    ResolutionStrategy,
    SynthesisReport,
    SynthesisStatus,
    TestCommand,
)
from .sandbox import (
    DEFAULT_EXECUTABLE_ALLOWLIST,
    REQUIRED_CONTROLS,
    SANDBOX_POLICY_VERSION,
    BubblewrapSandbox,
    LandlockSandbox,
    ResourceLimits,
    SandboxBackend,
    SandboxCapabilities,
    SandboxError,
    SandboxPolicyError,
    SandboxUnavailable,
    UnavailableSandbox,
    clean_environment,
    default_sandbox,
    reset_default_sandbox,
    validate_test_command,
)
from .security import SecurityAudit, SecurityFinding, audit_verification
from .skills import SkillInstallation, SkillInstaller, SkillIntegrationError


def __getattr__(name: str):
    """Lazily expose self-bundling without creating an import cycle."""
    if name in {
        "SelfBundler",
        "SelfBundleError",
        "BundleArtifact",
        "DropReceipt",
        "RecoveryResult",
    }:
        from barrot_agent.orchestration import self_bundle

        return getattr(self_bundle, name)
    raise AttributeError(name)


__all__ = [
    "AcquisitionResult",
    "BundleArtifact",
    "BubblewrapSandbox",
    "CapabilityCatalog",
    "CapabilityRecipe",
    "CapabilityRequirement",
    "CapabilityResolution",
    "CapabilitySynthesizer",
    "CatalogEntry",
    "CatalogError",
    "CommandEvidence",
    "DEFAULT_EXECUTABLE_ALLOWLIST",
    "DependencyProbe",
    "DependencyResolution",
    "DropReceipt",
    "LandlockSandbox",
    "REQUIRED_CONTROLS",
    "RecoveryResult",
    "ResolutionStrategy",
    "ResourceLimits",
    "SANDBOX_POLICY_VERSION",
    "SandboxBackend",
    "SandboxCapabilities",
    "SandboxError",
    "SandboxPolicyError",
    "SandboxUnavailable",
    "SecurityAudit",
    "SecurityFinding",
    "SelfBundleError",
    "SelfBundler",
    "SkillInstallation",
    "SkillInstaller",
    "SkillIntegrationError",
    "SynthesisError",
    "SynthesisLearningLedger",
    "SynthesisReport",
    "SynthesisStatus",
    "TestCommand",
    "UnavailableSandbox",
    "audit_verification",
    "clean_environment",
    "default_sandbox",
    "reset_default_sandbox",
    "validate_test_command",
]
