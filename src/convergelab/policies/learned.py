"""Policy D: rank recovery actions by a learned, calibrated success score (ConvergeLab 2.0).

For a recovery case, every runnable action gets the score ``p`` of the
``action_success`` model (inputs: failure signature of the as-submitted run,
features of the as-submitted deck, the action).  Actions are ranked by
``p / c**beta``, where ``c`` is the action's median CPU cost in the training
recovery cases (used only to compare actions with each other).  The policy
stops and hands the case to the engineer when every runnable action scores
below ``p_stop``.  It uses the same guard, budget and ledger as policies A-C.

``p`` is a model score calibrated on the training runs; it is shown with the
inputs that drove it and with the inputs that lie outside the training range.
It is not a guarantee.  When the case's features are unavailable the policy
abstains and hands over to the fixed sequence (Policy A).
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Sequence

from ..actions import CATALOG
from .base import CaseState, Decision, Policy, action_card, evidence_summary
from .fixed import DEFAULT_ORDER, FixedSequencePolicy

POLICY_FORMAT = "convergelab-policy/1"


class LearnedPolicy(Policy):
    name = "D_learned"

    def __init__(self, model, features_by_case: Mapping[str, Mapping[str, Any]], action_costs: Mapping[str, float],
                 beta: float = 1.0, p_stop: float = 0.0, actions: Sequence[str] = DEFAULT_ORDER):
        self.model = model
        self.features_by_case = features_by_case
        self.costs = dict(action_costs)
        self.beta = float(beta)
        self.p_stop = float(p_stop)
        self.actions = tuple(actions)
        self.fallback = FixedSequencePolicy(DEFAULT_ORDER)

    @classmethod
    def from_doc(cls, doc: Dict[str, Any], model, features_by_case: Mapping[str, Mapping[str, Any]]
                 ) -> "LearnedPolicy":
        if doc.get("format") != POLICY_FORMAT:
            raise ValueError("not a ConvergeLab policy file")
        return cls(model, features_by_case, doc["action_costs"], doc["beta"], doc["p_stop"], doc["actions"])

    def score_actions(self, x: Mapping[str, Any], state: Optional[CaseState] = None):
        from ..predict.models import action_inputs
        table = []
        for a in self.actions:
            xa = {**x, **action_inputs(a, list(self.actions))}
            p = self.model.predict(xa)
            c = self.costs.get(a)
            runnable, why = state.runnable(a) if state is not None else (True, "ok")
            table.append({"action": a, "title": CATALOG[a].title, "score": p,
                          "median_cost_s": c, "rank_value": p / (max(c, 1e-3) ** self.beta) if c else p,
                          "runnable": runnable, "not_runnable_reason": None if runnable else why,
                          "explanation": self.model.explain(xa, 4)})
        table.sort(key=lambda r: -r["rank_value"])
        return table

    def decide(self, state: CaseState) -> Decision:
        x = self.features_by_case.get(state.case_id)
        ev = evidence_summary(state.baseline.signature)
        if x is None or state.baseline.signature is None:
            d = self.fallback.decide(state)
            d.rationale = {**d.rationale, "abstained": True, "abstain_reason": "case features unavailable",
                           "why_ranked": "Policy D abstained (case features unavailable); fixed sequence: " +
                                         str(d.rationale.get("why_ranked", d.rationale.get("reason", "")))}
            return d
        table = self.score_actions(x, state)
        oor = self.model.out_of_range({**x, **{f"a_{a}": 0.0 for a in self.actions}})
        run = [r for r in table if r["runnable"]]
        base = {"observed_evidence": ev, "ranking": [{k: v for k, v in r.items() if k != "explanation"}
                                                     for r in table],
                "out_of_training_range": oor, "policy": {"beta": self.beta, "p_stop": self.p_stop}}
        if not run:
            return Decision("stop", None, {**base, "reason": "no runnable action left"})
        best_p = max(r["score"] for r in run)
        if best_p < self.p_stop:
            return Decision("stop", None, {**base, "manual_review": True,
                                           "reason": f"every remaining numerical action scores below {self.p_stop:g} "
                                                     f"(best {best_p:.3f}): numerical recovery unlikely, engineer "
                                                     f"review"})
        best = run[0]
        why = (f"learned success score {best['score']:.2f} (a calibrated model score from the training runs, not a "
               f"guarantee); median cost {best['median_cost_s']:.1f} CPU-s in training; ranked by score / cost^"
               f"{self.beta:g}" if best["median_cost_s"] is not None else
               f"learned success score {best['score']:.2f}; no cost estimate")
        if oor:
            why += f"; {len(oor)} input(s) outside the training range: the score is an extrapolation"
        card = action_card(best["action"], state, why, support={
            "count": None, "note": "learned model (action_success); see the model card"},
            est_cost_s=best["median_cost_s"])
        card.update(base)
        card["drivers"] = best["explanation"]
        return Decision("run", best["action"], card)

    def describe(self) -> Dict[str, Any]:
        return {"name": self.name, "beta": self.beta, "p_stop": self.p_stop, "action_costs": self.costs,
                "model_sha256": self.model.sha256()[:16]}
