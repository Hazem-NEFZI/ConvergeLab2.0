"""Pre-flight check of a CalculiX deck: deterministic rules plus the learned risk score.

Rules have three levels:

``error``    the settings make the step impossible to finish (a provable consequence
             of CalculiX's increment counting, not a prediction);
``warning``  a setting that removes the solver's room to recover from a difficult
             increment (heuristic: such runs *can* still converge);
``info``     context for the engineer, including physics settings that ConvergeLab
             reports but never changes.

A suggested remedy is always a *numerical* action from the catalogue, shown as a
dry-run diff (``convergelab preview``).  Nothing is changed or run by a check.
"""
from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Optional

from . import deck_features as dfeat

LEVELS = ("error", "warning", "info")


def _rule(rid: str, level: str, title: str, evidence: str, why: str, remedy: Optional[str] = None,
          step: Optional[int] = None) -> Dict[str, Any]:
    return {"id": rid, "level": level, "title": title, "evidence": evidence, "why": why,
            "suggested_action": remedy, "step": step}


def rules(feat: dfeat.DeckFeatures) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    m = feat.model
    contact = (m.get("n_contact_pairs") or 0) > 0
    for w in feat.warnings:
        if "INCLUDE" in w:
            out.append(_rule("include_missing", "warning", "Included file not found", w,
                             "the checks and the risk score only see the main deck"))
    if not feat.steps:
        out.append(_rule("no_static_step", "info", "No *STATIC step",
                         "the deck has no *STATIC analysis step",
                         "the rules and the risk model cover static steps only"))
        return out
    if len(feat.steps) > 1:
        out.append(_rule("multi_step", "info", f"{len(feat.steps)} static steps",
                         "the risk model was trained on single-step decks",
                         "each step is scored separately; scores of later steps assume the earlier steps converged"))
    for s, d in zip(feat.steps, feat.details.get("steps", [])):
        sn = d["step"]
        cap = 10 ** s["log10_inc_capacity"]
        largest = d["initial"] if d["direct"] else d["maximum"]
        ev = (f"INC={d['inc']}, {'fixed' if d['direct'] else 'largest allowed'} increment {largest:g}, "
              f"step period {d['period']:g}")
        if cap < 1.0 - 1e-9:
            out.append(_rule("increment_capacity", "error", "The step cannot reach its end",
                             f"{ev}: at most {d['inc'] * largest:g} of {d['period']:g} can be covered",
                             "CalculiX stops with 'max. # of increments reached' before the end of the step "
                             "(checked with a real CalculiX 2.21 run)", "inc_conservative", sn))
        elif cap < 2.0:
            out.append(_rule("increment_capacity_tight", "warning", "Little room for smaller increments",
                             f"{ev}: INC allows only {cap:.2f}x the minimum number of increments",
                             "after any cut-back the following increments are smaller and INC can run out",
                             "inc_conservative", sn))
        if not d["direct"] and d["minimum_explicit"] and s["cutback_room"] < 2.0:
            out.append(_rule("few_cutbacks_before_minimum", "warning", "Minimum increment close to the initial one",
                             f"initial {d['initial']:g}, minimum {d['minimum']:g}: fewer than 2 cut-backs by a factor "
                             f"of 4 before the minimum is reached",
                             "a difficult increment can then end the run with 'increment size smaller than minimum'",
                             "inc_conservative", sn))
        if d["direct"] and (contact or d["nlgeom"]):
            out.append(_rule("direct_no_cutback", "warning", "Fixed increments (DIRECT) in a nonlinear step",
                             f"*STATIC,DIRECT with increments of {d['initial']:g}" +
                             (" and contact" if contact else "") + (" and NLGEOM" if d["nlgeom"] else ""),
                             "with DIRECT there is no automatic cut-back: one non-converging increment ends the run",
                             "inc_conservative", sn))
        ti = d["time_incrementation"]
        low = [f"{k}={ti[k]} (default {dv})" for k, dv in (("IC", 16), ("IA", 5)) if ti[k] < dv]
        if low:
            out.append(_rule("newton_controls_below_default", "warning", "Fewer Newton iterations or cut-backs "
                             "than the CalculiX defaults", "*CONTROLS,PARAMETERS=TIME INCREMENTATION: " +
                             ", ".join(low), "the solver gives up on an increment earlier than by default",
                             "newton_patience", sn))
        if not d["direct"] and s["init_inc_frac"] >= 1.0 and (contact or d["nlgeom"]):
            out.append(_rule("whole_step_first_increment", "info", "First increment = whole step",
                             f"initial increment {d['initial']:g} of a {d['period']:g} step" +
                             (" with contact" if contact else ""),
                             "the first attempt tries the full load at once; expect cut-backs (each costs Newton "
                             "iterations). Not an error: automatic incrementation usually handles it", None, sn))
    if (m.get("log10_stick_over_penalty") or -math.inf) > 0:
        out.append(_rule("stick_slope_above_penalty", "info", "Friction stick slope larger than the normal penalty",
                         f"stick slope / penalty = {10 ** m['log10_stick_over_penalty']:.3g}",
                         "a physics setting: reported only, never changed automatically"))
    return out


def rule_count(rs: List[Dict[str, Any]], step: Optional[int] = None) -> int:
    """Number of error and warning rules (the pre-registered rule baseline), for one step or all."""
    return sum(1 for r in rs if r["level"] in ("error", "warning") and (step is None or r["step"] in (None, step)))


def check(text: str, deck_dir: Optional[str] = None, model=None) -> Dict[str, Any]:
    """Pre-flight report: rules, per-step learned risk (if a model is given) and the features used."""
    feat = dfeat.extract(text, deck_dir)
    rs = rules(feat)
    steps = []
    for i, sn in enumerate(feat.step_numbers):
        x = {f"d_{k}": v for k, v in feat.vector(i).items()}
        entry: Dict[str, Any] = {"step": sn, "rule_count": rule_count(rs, sn),
                                 "features": {k: v for k, v in feat.vector(i).items()}}
        if model is not None:
            entry["risk"] = model.assess(x)
        steps.append(entry)
    worst = max((s["risk"]["score"] for s in steps if "risk" in s), default=None)
    return {"rules": rs, "steps": steps, "worst_step_risk": worst, "warnings": feat.warnings,
            "details": feat.details, "verdict": verdict(rs, worst)}


def verdict(rs: List[Dict[str, Any]], risk: Optional[float]) -> Dict[str, str]:
    if any(r["level"] == "error" for r in rs):
        return {"level": "error", "text": "This deck cannot finish as written: fix the error before running."}
    if any(r["level"] == "warning" for r in rs) or (risk is not None and risk >= 0.5):
        return {"level": "warning", "text": "Risky settings: review the warnings and the risk score before running."}
    return {"level": "ok", "text": "No rule fired." + ("" if risk is None else
                                                        " The learned risk score is below 0.5.")}


def check_file(path: str, model=None) -> Dict[str, Any]:
    with open(path, encoding="latin-1", errors="replace") as fh:
        return check(fh.read(), os.path.dirname(os.path.abspath(path)), model)
