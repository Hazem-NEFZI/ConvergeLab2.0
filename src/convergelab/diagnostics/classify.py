"""Failure categories from log evidence.

The categories describe *what the logs show*, not the physical cause:
a numerical signature is not proof of a physical cause.  Each decision
records the evidence that triggered it.

Order of precedence:
1. converged run                        -> NONE
2. infrastructure/resource evidence      -> INFRASTRUCTURE
3. error before the first increment     -> INVALID_INPUT
4. nonlinear-solver termination message -> NONLINEAR_SOLVER, upgraded to
   PHYSICAL_INSTABILITY_SUSPECTED only if the monitored reaction force dropped
   by more than ``force_drop_threshold`` along a displacement-controlled path
   (a negative tangent stiffness: limit point / buckling / snap-through suspected)
5. anything else                         -> UNKNOWN
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from ..model import FailureCategory, FeatureValue, RunLog

NONLINEAR_KINDS = ("too_many_cutbacks", "increment_below_minimum", "max_increments_reached", "direct_divergence")
INFRA_RETURN_CODES = {127: "executable not found", 126: "executable not runnable", 137: "killed (SIGKILL)",
                      143: "terminated (SIGTERM)"}


def is_converged(log: RunLog) -> bool:
    """All defined steps reached their period according to .sta (and the process exited 0)."""
    if log.return_code not in (0, None) or log.timed_out:
        return False
    conv = log.converged_increments
    if not conv or not log.step_periods:
        return False
    last = conv[-1]
    n_steps = max(log.step_periods)
    period = log.step_periods.get(last.step)
    return last.step == n_steps and period is not None and abs(last.step_time - period) <= 1e-6 * max(1.0, period)


def classify(log: RunLog, features: Dict[str, FeatureValue],
             force_drop_threshold: float = 0.05) -> Tuple[FailureCategory, List[str]]:
    ev: List[str] = []
    mc = log.message_counts
    if is_converged(log):
        return FailureCategory.NONE, ["all steps reached their period (.sta)"]
    # 2. infrastructure / resources
    if log.timed_out:
        ev.append("wall-clock limit reached; process killed")
    if log.killed_by_signal:
        ev.append(f"process killed by signal {log.killed_by_signal}")
    if log.return_code in INFRA_RETURN_CODES:
        ev.append(f"return code {log.return_code}: {INFRA_RETURN_CODES[log.return_code]}")
    if mc.get("memory_error"):
        ev.append("memory allocation error message")
    if mc.get("library_not_linked"):
        ev.append("requested solver library not linked in this build (environment/configuration)")
    if ev:
        return FailureCategory.INFRASTRUCTURE, ev
    # 3. invalid input / model
    if mc.get("error_before_first_increment"):
        ev.append(f"error before the first increment: {log.terminal_error!r}")
        return FailureCategory.INVALID_INPUT, ev
    # 4. nonlinear solver
    kinds = [k for k in NONLINEAR_KINDS if mc.get(k)]
    lin = mc.get("singular_system") or mc.get("iterative_solver_no_convergence")
    if kinds or lin:
        ev.extend(f"message: {k}" for k in kinds)
        if lin:
            ev.append("linear solver breakdown message (singular matrix / PCG)")
        if mc.get("nonpositive_jacobian"):
            ev.append(f"{mc['nonpositive_jacobian']} nonpositive-Jacobian messages (element distortion)")
        fd: Optional[FeatureValue] = features.get("force_drop_before_failure")
        if fd is not None and not fd.missing and fd.value > force_drop_threshold:
            ev.append(f"reaction force dropped by {fd.value:.1%} before failure under displacement control "
                      f"(negative tangent stiffness): physical instability suspected, not proven")
            return FailureCategory.PHYSICAL_INSTABILITY_SUSPECTED, ev
        return FailureCategory.NONLINEAR_SOLVER, ev
    if log.terminal_error:
        ev.append(f"unrecognized error: {log.terminal_error!r}")
    if not log.files_present.get("sta", False):
        ev.append("no .sta file")
    if log.return_code not in (0, None):
        ev.append(f"return code {log.return_code}")
    ev.append("no recognized termination evidence")
    return FailureCategory.UNKNOWN, ev


def summarize_counts(counts: Dict[str, int]) -> str:
    return ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
