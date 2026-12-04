"""Failure signatures: features + evidence-based category."""
from __future__ import annotations

from typing import Optional, Sequence

from ..model import FailureSignature, RunLog
from .classify import classify, is_converged
from .features import CONTACT_FEATURES, FEATURE_NAMES, FEATURES, RESIDUAL_FEATURES, compute_features

__all__ = ["extract_signature", "is_converged", "FEATURES", "FEATURE_NAMES", "CONTACT_FEATURES",
           "RESIDUAL_FEATURES"]


def extract_signature(log: RunLog, family: Optional[str] = None,
                      reaction_history: Optional[Sequence[float]] = None) -> FailureSignature:
    feats = compute_features(log, reaction_history)
    cat, ev = classify(log, feats)
    return FailureSignature(solver=log.solver, solver_version=log.solver_version, family=family,
                            residual_definition=log.residual_definition, category=cat, category_evidence=ev,
                            terminal_message=log.terminal_error, features=feats)
