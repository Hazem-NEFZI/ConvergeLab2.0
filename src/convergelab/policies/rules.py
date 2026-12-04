"""Policy B: evidence rules with fallback to the fixed sequence.

Each rule reads features of the *most recent informative* failure signature
(the latest attempt that was not killed by the per-attempt time limit; the
baseline otherwise) and proposes an ordered list of actions.  Actions that are
not runnable (already tried, unsupported, outside the allowlist) are skipped;
when a rule's list is exhausted the policy falls back to Policy A's order.

The thresholds below are *policy parameters for CalculiX logs*, written down
before the test set was evaluated (see docs/policies.md).  They are not
universal constants and are not transferable to other solvers' residual
definitions.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from ..model import FailureCategory, FailureSignature
from .base import CaseState, Decision, Policy, action_card, evidence_summary
from .fixed import DEFAULT_ORDER

DEFAULT_THRESHOLDS: Dict[str, float] = {
    # residual still decreasing at the end of the abandoned attempt (decades / iteration)
    "converging_slope": -0.05,
    # residual increasing (decades / iteration)
    "diverging_slope": 0.05,
    # fraction of sign changes in the contact-element count over the last iterations
    "contact_oscillation": 0.5,
    # largest displacement correction relative to the model size in the last iteration
    "large_correction_rel": 0.05,
}


def _f(sig: FailureSignature, name: str) -> Optional[float]:
    fv = sig.features.get(name)
    return None if fv is None or fv.missing else float(fv.value)


def match_rules(sig: FailureSignature, th: Dict[str, float]) -> List[Tuple[str, List[str], str]]:
    """Return the list of matching rules as (rule_id, ordered actions, explanation).

    Rules are evaluated in priority order; all matching rules are returned so
    the rationale shows every piece of evidence that fired.
    """
    out: List[Tuple[str, List[str], str]] = []
    cat = sig.category
    if cat == FailureCategory.INVALID_INPUT:
        out.append(("R0_invalid_input", [], "error before the first increment: numerical actions cannot repair "
                                            "an input/model error; manual review"))
        return out
    if cat == FailureCategory.INFRASTRUCTURE and not (_f(sig, "timed_out") or 0) > 0:
        out.append(("R1_infrastructure", [], "environment/resource failure (signal, memory, missing library): fix "
                                             "the environment, not the numerics"))
        return out
    if (_f(sig, "term_abnormal_exit_without_message") or 0) > 0 or (_f(sig, "linear_solver_failure") or 0) > 0 \
            or (_f(sig, "nan_residual") or 0) > 0:
        out.append(("R2_abrupt_or_linear_breakdown", ["inc_conservative", "inc_very_conservative",
                                                      "linear_solver_alt"],
                    "solver aborted without a convergence message, or the linear solve broke down / produced NaN: "
                    "the Newton iterate probably left the admissible region (distortion); first reduce the "
                    "increment, then rule out the linear solver"))
    if (_f(sig, "nonpositive_jacobian_msgs") or 0) > 0 or (_f(sig, "max_correction_rel_last") or 0) > \
            th["large_correction_rel"]:
        out.append(("R3_distortion_in_iterations", ["inc_conservative", "inc_very_conservative",
                                                    "inc_conservative_patience"],
                    "nonpositive Jacobians or very large displacement corrections during the failed iterations: "
                    "smaller increments limit the distortion per Newton step"))
    osc = _f(sig, "contact_oscillation_last5")
    heur = _f(sig, "contact_heuristic_msgs_per_iter")
    if (osc is not None and osc >= th["contact_oscillation"]) or (heur is not None and heur > 0):
        out.append(("R4_contact_chattering", ["newton_patience", "line_search_wide", "inc_conservative_patience"],
                    "contact status oscillates (or CalculiX applied its contact heuristics) in the last attempt: "
                    "more iterations per increment may let the contact set settle; damp corrections where line "
                    "search is available"))
    slope = _f(sig, "resid_slope_last5")
    if (_f(sig, "term_too_many_cutbacks") or 0) > 0 and slope is not None and slope <= th["converging_slope"]:
        out.append(("R5_cut_off_while_converging", ["newton_patience", "inc_conservative_patience"],
                    "the abandoned attempt was still reducing the residual when the iteration limit stopped it"))
    if (slope is not None and slope >= th["diverging_slope"]) or (_f(sig, "term_direct_divergence") or 0) > 0:
        out.append(("R6_diverging", ["inc_conservative", "inc_very_conservative", "fixed_increments"],
                    "residual increasing in the last attempt (divergence): reduce the increment"))
    if (_f(sig, "term_increment_below_minimum") or 0) > 0 or (_f(sig, "term_max_increments") or 0) > 0:
        out.append(("R7_increment_limits", ["inc_very_conservative", "inc_conservative_patience"],
                    "the increment reached its minimum or the increment count its maximum: widen the increment "
                    "range"))
    if cat == FailureCategory.NONE:
        out.append(("R9_converged_but_rejected", ["inc_conservative", "inc_very_conservative", "fixed_increments"],
                    "the run converged but its result was rejected by verification: with frictional contact the "
                    "solution is path dependent, so a finer increment path is tried"))
    if cat == FailureCategory.PHYSICAL_INSTABILITY_SUSPECTED:
        out.append(("R8_instability_suspected", ["inc_very_conservative"],
                    "reaction force dropped before failure: a limit point is suspected; one very conservative "
                    "attempt, then manual review (arc-length, stabilization or dynamics change the analysis and "
                    "are never automatic)"))
    return out


class RulePolicy(Policy):
    name = "B_rules"

    def __init__(self, thresholds: Optional[Dict[str, float]] = None, fallback: Tuple[str, ...] = DEFAULT_ORDER):
        self.th = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
        self.fallback = tuple(fallback)

    @staticmethod
    def informative_signature(state: CaseState) -> Optional[FailureSignature]:
        for o in reversed(state.history):
            sig = o.signature
            if sig is not None and not ((_f(sig, "timed_out") or 0) > 0 and o.action_id != "baseline"):
                return sig
        return state.baseline.signature

    def decide(self, state: CaseState) -> Decision:
        sig = self.informative_signature(state)
        if sig is None:
            return Decision("stop", None, {"reason": "no failure signature available", "abstained": True})
        rules = match_rules(sig, self.th)
        ev = evidence_summary(sig)
        if rules and not rules[0][1] and rules[0][0] in ("R0_invalid_input", "R1_infrastructure"):
            return Decision("stop", None, {"reason": rules[0][2], "rule": rules[0][0], "observed_evidence": ev,
                                           "manual_review": True})
        skipped: Dict[str, str] = {}
        for rid, actions, expl in rules:
            for a in actions:
                ok, why = state.runnable(a)
                if ok:
                    card = action_card(a, state, f"rule {rid}: {expl}")
                    card.update({"rules_fired": [r[0] for r in rules], "observed_evidence": ev, "skipped": skipped})
                    return Decision("run", a, card)
                skipped[a] = why
        if any(r[0] == "R8_instability_suspected" for r in rules) and len(state.history) > 1:
            return Decision("stop", None, {"reason": "instability suspected and the conservative attempt did not "
                                                     "help: manual review", "observed_evidence": ev,
                                           "manual_review": True})
        for pos, a in enumerate(self.fallback, 1):
            ok, why = state.runnable(a)
            if ok:
                card = action_card(a, state, ("no rule matched" if not rules else "rule actions exhausted") +
                                   f"; fallback to fixed sequence position {pos}")
                card.update({"rules_fired": [r[0] for r in rules], "observed_evidence": ev, "fallback": True,
                             "skipped": skipped})
                return Decision("run", a, card)
            skipped[a] = why
        return Decision("stop", None, {"reason": "no runnable action left", "skipped": skipped})

    def describe(self) -> Dict[str, Any]:
        return {"name": self.name, "thresholds": self.th, "fallback": list(self.fallback)}
