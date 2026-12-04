"""Policy interface.

A policy sees a :class:`CaseState` that contains *only information available at
decision time*: the case metadata, the supported-action list, the budget
ledger and the attempts already made for this case (baseline first).  It never
sees outcomes of attempts that have not been made yet.
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ..actions import CATALOG
from ..budget import Ledger
from ..model import AttemptOutcome, FailureSignature

VERIFICATION_REQUIREMENTS = [
    "solver reports convergence for every step",
    "target platen displacement reached",
    "global equilibrium (reaction balance) within tolerance",
    "force-displacement curve and final force within tolerance of the refined reference",
    "strain energy within tolerance of the refined reference",
    "all element Gauss-point det(F) above threshold",
    "contact penetration below threshold",
]


@dataclass
class CaseState:
    case_id: str
    family: str
    solver: str
    residual_definition: str
    supported_actions: Tuple[str, ...]
    history: List[AttemptOutcome]
    ledger: Ledger
    verification_requirements: List[str] = field(default_factory=lambda: list(VERIFICATION_REQUIREMENTS))

    @property
    def baseline(self) -> AttemptOutcome:
        return self.history[0]

    @property
    def latest(self) -> AttemptOutcome:
        return self.history[-1]

    @property
    def latest_signature(self) -> Optional[FailureSignature]:
        return self.latest.signature

    def runnable(self, action_id: str) -> Tuple[bool, str]:
        return self.ledger.check(action_id, self.supported_actions)


@dataclass
class Decision:
    kind: str  # "run" | "stop"
    action_id: Optional[str]
    rationale: Dict[str, Any]

    @property
    def abstained(self) -> bool:
        return bool(self.rationale.get("abstained"))


def evidence_summary(sig: Optional[FailureSignature], names: Optional[List[str]] = None) -> Dict[str, Any]:
    if sig is None:
        return {"note": "no signature"}
    names = names or ["progress_at_failure", "n_cutbacks_total", "log10_last_increment_size",
                      "iterations_last_attempt", "resid_slope_last5", "contact_oscillation_last5",
                      "contact_heuristic_msgs_per_iter", "max_correction_rel_last", "nonpositive_jacobian_msgs",
                      "linear_solver_failure"]
    feats = {n: (None if sig.features.get(n) is None or sig.features[n].missing else round(sig.features[n].value, 4))
             for n in names}
    return {"category": sig.category.value, "category_evidence": sig.category_evidence,
            "terminal_message": sig.terminal_message, "features": feats}


def action_card(action_id: str, state: CaseState, why: str, support: Optional[Dict[str, Any]] = None,
                est_cost_s: Optional[float] = None) -> Dict[str, Any]:
    spec = CATALOG[action_id]
    return {
        "proposed_action": action_id,
        "action_title": spec.title,
        "action_description": spec.description,
        "why_ranked": why,
        "supporting_experiments": support or {"count": 0, "note": "no history used by this policy"},
        "known_limitations": list(spec.limitations),
        "estimated_cost_s": est_cost_s,
        "cost_basis": "median CPU-s of this action in comparable training cases" if est_cost_s is not None
        else f"no measurement; documented prior factor x{spec.prior_cost_factor} of the baseline run",
        "verification_requirements": state.verification_requirements,
    }


class Policy(abc.ABC):
    name: str = "policy"

    @abc.abstractmethod
    def decide(self, state: CaseState) -> Decision: ...

    def describe(self) -> Dict[str, Any]:
        return {"name": self.name}
