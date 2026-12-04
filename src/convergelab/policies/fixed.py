"""Policy A: fixed recovery sequence (agreed before evaluation).

Order and reasons (documented in docs/policies.md, frozen before the test set
was evaluated):

1. inc_conservative           -- the most common first remedy: smaller increments
2. newton_patience            -- allow more iterations/cutbacks per increment
3. inc_conservative_patience  -- both
4. inc_very_conservative      -- last-resort increment refinement (expensive)
5. fixed_increments           -- uniform predetermined increment path
6. line_search_wide           -- only for face-to-face contact
7. linear_solver_alt          -- rule out a linear-solver breakdown
"""
from __future__ import annotations

from typing import Sequence

from .base import CaseState, Decision, Policy, action_card, evidence_summary

DEFAULT_ORDER = ("inc_conservative", "newton_patience", "inc_conservative_patience", "inc_very_conservative",
                 "fixed_increments", "line_search_wide", "linear_solver_alt")


class FixedSequencePolicy(Policy):
    name = "A_fixed_sequence"

    def __init__(self, order: Sequence[str] = DEFAULT_ORDER):
        self.order = tuple(order)

    def decide(self, state: CaseState) -> Decision:
        refused = {}
        for pos, a in enumerate(self.order, 1):
            ok, why = state.runnable(a)
            if ok:
                card = action_card(a, state, f"position {pos} of the fixed sequence {list(self.order)}")
                card["observed_evidence"] = evidence_summary(state.latest_signature)
                card["skipped"] = refused
                return Decision("run", a, card)
            refused[a] = why
        return Decision("stop", None, {"reason": "fixed sequence exhausted or budget/limits reached",
                                       "skipped": refused})

    def describe(self):
        return {"name": self.name, "order": list(self.order)}
