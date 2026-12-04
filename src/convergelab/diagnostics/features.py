"""Failure-signature features: definitions (formula, units, source, missing handling,
comparability) and their computation from a :class:`~convergelab.model.RunLog`.

Only quantities actually present in the logs are computed.  A feature that
cannot be computed is stored as missing with a reason; it is never imputed
here.  (Policy C decides how to treat missing features, see
:mod:`convergelab.policies.history`.)
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence

from ..model import FeatureValue, IterationRecord, RunLog


@dataclass(frozen=True)
class FeatureDef:
    name: str
    group: str  # "progress" | "increment" | "residual" | "contact" | "distortion" | "linear_solver" | "resource" | "load_path"
    formula: str
    units: str
    source: str
    missing: str
    comparability: str


SAME_SOLVER = "Comparable across runs of the same solver; across solvers only if the quantity has the same definition."
SAME_RESID = ("Comparable only between runs with the same residual definition (RunLog.residual_definition) and the "
              "same convergence controls; never pooled across solvers.")
SAME_FAMILY = "Comparable within a calculation family (same model topology / loading type); scale-free by construction."

FEATURES: Dict[str, FeatureDef] = {f.name: f for f in [
    FeatureDef("progress_at_failure", "progress",
               "(sum of periods of completed steps + step time of last converged increment) / total target period",
               "dimensionless, [0, 1]", ".sta + step periods from input deck",
               "missing if no .sta or no step period", SAME_FAMILY),
    FeatureDef("n_converged_increments", "increment", "count of converged increments", "count", ".sta",
               "missing if no .sta", SAME_FAMILY),
    FeatureDef("n_cutbacks_total", "increment", "count of unconverged attempts (ATT suffix 'U')", "count", ".sta",
               "missing if no .sta", SAME_SOLVER),
    FeatureDef("cutbacks_at_last_increment", "increment",
               "number of unconverged attempts recorded for the last increment number in .sta", "count", ".sta",
               "missing if no .sta", SAME_SOLVER),
    FeatureDef("log10_last_increment_size", "increment",
               "log10(increment size of last attempt / step period)", "decades", ".sta",
               "missing if no .sta rows", SAME_FAMILY),
    FeatureDef("log10_min_converged_increment", "increment",
               "log10(min converged increment size / step period)", "decades", ".sta",
               "missing if no converged increment", SAME_FAMILY),
    FeatureDef("mean_iterations_per_increment", "increment",
               "mean Newton iterations over converged increments", "iterations", ".sta",
               "missing if no converged increment", SAME_SOLVER),
    FeatureDef("iterations_last_attempt", "residual",
               "number of iterations in the last attempted increment", "iterations", ".cvg (fallback stdout)",
               "missing if no iteration history", SAME_SOLVER),
    FeatureDef("resid_last_log10", "residual",
               "log10(residual at last iteration of last attempt)", "decades of the solver's normalized residual",
               ".cvg RESID.FORCE(%)", "missing if no .cvg or residual <= 0", SAME_RESID),
    FeatureDef("resid_slope_last5", "residual",
               "least-squares slope of log10(residual) vs iteration over the last <=5 iterations of last attempt",
               "decades/iteration (negative = converging)", ".cvg RESID.FORCE(%)",
               "missing if fewer than 3 positive residuals", SAME_RESID),
    FeatureDef("resid_oscillation_last5", "residual",
               "fraction of sign changes of successive differences of log10(residual) over last <=5 iterations",
               "dimensionless, [0, 1]", ".cvg RESID.FORCE(%)", "missing if fewer than 3 positive residuals",
               SAME_RESID),
    FeatureDef("resid_best_reduction_last_attempt", "residual",
               "log10(min residual in last attempt / first residual in last attempt)", "decades (<= 0)",
               ".cvg RESID.FORCE(%)", "missing if fewer than 2 positive residuals", SAME_RESID),
    FeatureDef("corr_last_log10", "residual",
               "log10(correction at last iteration of last attempt)", "decades of solver's normalized correction",
               ".cvg CORR.DISP(%)", "missing if no .cvg or correction <= 0", SAME_RESID),
    FeatureDef("max_correction_rel_last", "residual",
               "largest absolute displacement correction at last iteration / characteristic model length",
               "dimensionless", "stdout 'largest correction to disp' + deck bounding box",
               "missing if not printed or no characteristic length", SAME_FAMILY),
    FeatureDef("contact_change_rate_last5", "contact",
               "mean |delta contact element count| / max(1, mean count) over last <=5 iterations of last attempt",
               "dimensionless", ".cvg CONT.EL (fallback stdout)",
               "missing if no contact count history (also missing for models without contact)", SAME_FAMILY),
    FeatureDef("contact_oscillation_last5", "contact",
               "fraction of sign changes of successive contact-count differences over last <=5 iterations",
               "dimensionless, [0, 1]", ".cvg CONT.EL", "missing if fewer than 3 contact counts", SAME_FAMILY),
    FeatureDef("contact_heuristic_msgs_per_iter", "contact",
               "(# 'divergence allowed: ...' contact messages in last attempt) / iterations in last attempt",
               "messages/iteration", "stdout", "missing if no stdout or no iterations", SAME_SOLVER),
    FeatureDef("nonpositive_jacobian_msgs", "distortion",
               "count of 'nonpositive jacobian' messages", "count", "stdout",
               "missing if no stdout", SAME_SOLVER),
    FeatureDef("linear_solver_failure", "linear_solver",
               "1 if singular-matrix or iterative-solver non-convergence messages were found, else 0",
               "indicator", "stdout + spooles.out", "missing if no stdout", SAME_SOLVER),
    FeatureDef("nan_residual", "residual", "1 if a NaN residual was printed, else 0", "indicator", "stdout",
               "missing if no stdout", SAME_SOLVER),
    FeatureDef("force_drop_before_failure", "load_path",
               "(max |F| - |F_last|) / max |F| over converged increments of the monitored reaction",
               "dimensionless, [0, 1]", ".dat reaction totals (set given by the case context)",
               "missing if no reaction set given or fewer than 3 converged increments", SAME_FAMILY),
    FeatureDef("term_too_many_cutbacks", "termination", "1 if the run ended with 'too many cutbacks', else 0",
               "indicator", "stdout", "missing if no stdout", SAME_SOLVER),
    FeatureDef("term_increment_below_minimum", "termination",
               "1 if the run ended with 'increment size smaller than minimum', else 0", "indicator", "stdout",
               "missing if no stdout", SAME_SOLVER),
    FeatureDef("term_max_increments", "termination", "1 if the maximum number of increments was reached, else 0",
               "indicator", "stdout", "missing if no stdout", SAME_SOLVER),
    FeatureDef("term_direct_divergence", "termination",
               "1 if a fixed-increment (DIRECT) run stopped on divergence, else 0", "indicator", "stdout",
               "missing if no stdout", SAME_SOLVER),
    FeatureDef("term_abnormal_exit_without_message", "termination",
               "1 if the process exited non-zero without any *ERROR message and was not timed out (crash), else 0",
               "indicator", "return code + stdout", "missing if return code unknown", SAME_SOLVER),
    FeatureDef("timed_out", "resource", "1 if the run was stopped by the wall-clock limit", "indicator",
               "executor", "never missing for executed runs; missing for imported logs without the field",
               SAME_SOLVER),
]}

# Feature groups used by the ablations.
CONTACT_FEATURES = [n for n, f in FEATURES.items() if f.group == "contact"]
RESIDUAL_FEATURES = [n for n, f in FEATURES.items() if f.group == "residual"]


def _log10(x: Optional[float]) -> Optional[float]:
    if x is None or not isinstance(x, (int, float)) or math.isnan(x) or x <= 0:
        return None
    return math.log10(x)


def _slope(ys: Sequence[float]) -> float:
    n = len(ys)
    xs = list(range(n))
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def _sign_changes(ys: Sequence[float]) -> Optional[float]:
    d = [b - a for a, b in zip(ys, ys[1:])]
    d = [x for x in d if x != 0]
    if len(d) < 2:
        return 0.0 if len(ys) >= 3 else None
    return sum(1 for a, b in zip(d, d[1:]) if (a > 0) != (b > 0)) / (len(d) - 1)


def _last_attempt(iters: List[IterationRecord]) -> List[IterationRecord]:
    if not iters:
        return []
    k = (iters[-1].step, iters[-1].increment, iters[-1].attempt)
    return [r for r in iters if (r.step, r.increment, r.attempt) == k]


def compute_features(log: RunLog, reaction_history: Optional[Sequence[float]] = None) -> Dict[str, FeatureValue]:
    F: Dict[str, FeatureValue] = {}

    def put(name, value, source, reason=None):
        if value is not None and isinstance(value, float) and math.isnan(value):
            value = None
        F[name] = FeatureValue(name, value, source, None if value is not None else (reason or "not available"))

    has_sta = log.files_present.get("sta", bool(log.increments))
    conv = log.converged_increments
    # ---- progress
    prog = None
    if log.increments and log.step_periods:
        total = sum(log.step_periods.values())
        if conv:
            last = conv[-1]
            done = sum(p for s, p in log.step_periods.items() if s < last.step)
            prog = (done + last.step_time) / total if total > 0 else None
        else:
            prog = 0.0
    elif has_sta and log.step_periods and not log.increments:
        prog = 0.0
    put("progress_at_failure", prog, ".sta", "no .sta or step period")
    put("n_converged_increments", float(len(conv)) if has_sta else None, ".sta", "no .sta")
    put("n_cutbacks_total", float(sum(1 for r in log.increments if not r.converged)) if has_sta else None, ".sta",
        "no .sta")
    if log.increments:
        li = log.increments[-1]
        same = [r for r in log.increments if (r.step, r.increment) == (li.step, li.increment)]
        put("cutbacks_at_last_increment", float(sum(1 for r in same if not r.converged)), ".sta")
        period = log.step_periods.get(li.step, 1.0) or 1.0
        put("log10_last_increment_size", _log10(li.increment_size / period), ".sta")
    else:
        put("cutbacks_at_last_increment", 0.0 if has_sta else None, ".sta", "no .sta")
        put("log10_last_increment_size", None, ".sta", "no increment rows")
    if conv:
        put("log10_min_converged_increment",
            _log10(min(r.increment_size / (log.step_periods.get(r.step, 1.0) or 1.0) for r in conv)), ".sta")
        put("mean_iterations_per_increment", sum(r.iterations for r in conv) / len(conv), ".sta")
    else:
        put("log10_min_converged_increment", None, ".sta", "no converged increment")
        put("mean_iterations_per_increment", None, ".sta", "no converged increment")
    # ---- residual history (last attempt)
    last = _last_attempt(log.iterations)
    src = ".cvg" if log.files_present.get("cvg") else "stdout"
    put("iterations_last_attempt", float(len(last)) if last else None, src, "no iteration history")
    res = [_log10(r.residual) for r in last]
    res = [x for x in res if x is not None]
    put("resid_last_log10", _log10(last[-1].residual) if last else None, src, "no residual")
    tail = res[-5:]
    put("resid_slope_last5", _slope(tail) if len(tail) >= 3 else None, src, "fewer than 3 residuals")
    put("resid_oscillation_last5", _sign_changes(tail) if len(tail) >= 3 else None, src, "fewer than 3 residuals")
    put("resid_best_reduction_last_attempt", (min(res) - res[0]) if len(res) >= 2 else None, src,
        "fewer than 2 residuals")
    put("corr_last_log10", _log10(last[-1].correction) if last else None, src, "no correction")
    mc = last[-1].max_correction_abs if last else None
    put("max_correction_rel_last",
        (abs(mc) / log.characteristic_length) if (mc is not None and log.characteristic_length) else None,
        "stdout", "not printed or no characteristic length")
    # ---- contact
    cc = [r.contact_elements for r in last if r.contact_elements is not None][-5:]
    if len(cc) >= 2:
        mean_c = sum(cc) / len(cc)
        rate = sum(abs(b - a) for a, b in zip(cc, cc[1:])) / (len(cc) - 1) / max(1.0, mean_c)
        put("contact_change_rate_last5", rate, src)
    else:
        put("contact_change_rate_last5", None, src, "no contact count history")
    put("contact_oscillation_last5", _sign_changes([float(c) for c in cc]) if len(cc) >= 3 else None, src,
        "fewer than 3 contact counts")
    has_stdout = log.files_present.get("stdout", bool(log.message_counts))
    lam = log.last_attempt_message_counts
    nmsg = sum(lam.get(k, 0) for k in ("contact_stabilized_allowed", "contact_residual_too_large_allowed",
                                       "contact_repetitive_pattern"))
    put("contact_heuristic_msgs_per_iter", (nmsg / len(last)) if (has_stdout and last) else None, "stdout",
        "no stdout or no iterations")
    mcnt = log.message_counts
    put("nonpositive_jacobian_msgs", float(mcnt.get("nonpositive_jacobian", 0)) if has_stdout else None, "stdout",
        "no stdout")
    put("linear_solver_failure",
        float(bool(mcnt.get("singular_system") or mcnt.get("iterative_solver_no_convergence"))) if has_stdout
        else None, "stdout+spooles.out", "no stdout")
    put("nan_residual", float(bool(mcnt.get("nan_residual"))) if has_stdout else None, "stdout", "no stdout")
    # ---- load path
    if reaction_history is not None and len(reaction_history) >= 3:
        mags = [abs(x) for x in reaction_history]
        mx = max(mags)
        put("force_drop_before_failure", (mx - mags[-1]) / mx if mx > 0 else 0.0, ".dat")
    else:
        put("force_drop_before_failure", None, ".dat", "no reaction history (set not given or < 3 increments)")
    for name, kind in (("term_too_many_cutbacks", "too_many_cutbacks"),
                       ("term_increment_below_minimum", "increment_below_minimum"),
                       ("term_max_increments", "max_increments_reached"),
                       ("term_direct_divergence", "direct_divergence")):
        put(name, float(bool(mcnt.get(kind))) if has_stdout else None, "stdout", "no stdout")
    if log.return_code is None:
        put("term_abnormal_exit_without_message", None, "return code", "return code unknown")
    else:
        crash = log.return_code != 0 and not log.timed_out and not mcnt.get("error")
        put("term_abnormal_exit_without_message", float(crash), "return code + stdout")
    put("timed_out", 1.0 if log.timed_out else 0.0, "executor")
    return F


FEATURE_NAMES: List[str] = list(FEATURES)


def feature_table_markdown() -> str:
    """Documentation table generated from the registry (used by docs)."""
    rows = ["| feature | group | formula | units | source | missing values | cross-run comparability |",
            "|---|---|---|---|---|---|---|"]
    for f in FEATURES.values():
        rows.append(f"| `{f.name}` | {f.group} | {f.formula} | {f.units} | {f.source} | {f.missing} | "
                    f"{f.comparability} |")
    return "\n".join(rows)


Extractor = Callable[[RunLog], Dict[str, FeatureValue]]
