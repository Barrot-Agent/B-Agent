"""Barrot science package — experimental design and scientific method support."""
from .experimental_design import (
    ExperimentDesignerError,
    ExperimentalDesigner,
    ExperimentProposal,
    Variable,
)

__all__ = [
    "ExperimentDesignerError",
    "ExperimentalDesigner",
    "ExperimentProposal",
    "Variable",
]
