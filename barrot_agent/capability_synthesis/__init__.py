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
)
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
    "CapabilityCatalog",
    "CapabilityRecipe",
    "CapabilityRequirement",
    "CapabilityResolution",
    "CapabilitySynthesizer",
    "CatalogEntry",
    "CatalogError",
    "CommandEvidence",
    "DependencyProbe",
    "DependencyResolution",
    "DropReceipt",
    "RecoveryResult",
    "ResolutionStrategy",
    "SelfBundleError",
    "SelfBundler",
    "SkillInstallation",
    "SkillInstaller",
    "SkillIntegrationError",
    "SynthesisError",
    "SynthesisLearningLedger",
    "SynthesisReport",
    "SynthesisStatus",
]
