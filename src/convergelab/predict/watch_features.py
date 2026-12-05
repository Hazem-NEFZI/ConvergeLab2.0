"""Features of a run *while it is running*, from the CalculiX ``.sta`` and ``.cvg`` logs.

CalculiX writes one ``.sta`` row per increment attempt and one ``.cvg`` row per
Newton iteration, in order.  The ``.sta`` rows map onto consecutive blocks of
``.cvg`` rows (checked on all 1,285 as-submitted and recovery runs of
experiments 1 and 2: every run aligns; 23 runs end with an unfinished attempt
that has ``.cvg`` rows but no ``.sta`` row yet).  The view of a run after *k*
Newton iterations is therefore the first *k* ``.cvg`` rows plus the ``.sta``
rows whose iterations all lie within them -- exactly what a live watcher sees.

The iteration count *k* is the clock.  Training uses checkpoints
``CHECKPOINTS`` and only runs that are still running at the checkpoint.
"""
from __future__ import annotations

import math
import os
from typing import Dict, List, Optional, Sequence, Tuple

from ..model import IncrementRecord, IterationRecord

CHECKPOINTS: Tuple[int, ...] = (8, 16, 32, 64, 128, 256, 512)

WATCH_FEATURES: Dict[str, str] = {
    "w_log2_iterations": "log2 of the Newton iterations done so far (the clock)",
    "w_progress": "fraction of the analysis completed (converged total time / sum of step periods)",
    "w_progress_per_100_iter": "completed fraction per 100 Newton iterations",
    "w_attempts": "increment attempts finished",
    "w_cutbacks": "cut-backs (unconverged attempts) so far",
    "w_cutback_frac": "cut-backs / attempts",
    "w_cutbacks_last5": "cut-backs among the last 5 attempts",
    "w_mean_iters_conv": "mean Newton iterations per converged increment",
    "w_iters_last3_conv": "mean Newton iterations of the last 3 converged increments",
    "w_log10_inc_last_conv": "log10 of the last converged increment / step period",
    "w_log10_inc_min_conv": "log10 of the smallest converged increment / step period",
    "w_log10_inc_last_attempt": "log10 of the latest attempted increment / step period",
    "w_inc_trend": "slope of log10(increment) over the last 5 attempts (per attempt)",
    "w_iters_current": "Newton iterations in the attempt that is still running",
    "w_resid_log_last": "log10 of the latest CalculiX residual (RESID.FORCE, %)",
    "w_resid_slope_current": "slope of log10(residual) over the last 5 iterations of the current attempt",
    "w_contact_osc": "share of sign changes in the contact-element count over the last 6 iterations",
    "w_no_converged_increment": "1 if no increment has converged yet",
}
WATCH_ORDER: Tuple[str, ...] = tuple(WATCH_FEATURES)


def _slope(ys: Sequence[float]) -> Optional[float]:
    n = len(ys)
    if n < 2:
        return None
    xm = (n - 1) / 2.0
    ym = sum(ys) / n
    den = sum((i - xm) ** 2 for i in range(n))
    return sum((i - xm) * (y - ym) for i, y in enumerate(ys)) / den


def _log10(v: Optional[float], floor: float = 1e-12) -> Optional[float]:
    if v is None or not math.isfinite(v):
        return None
    return math.log10(max(abs(v), floor))


def view(incs: List[IncrementRecord], iters: List[IterationRecord], k: int
         ) -> Tuple[List[IncrementRecord], List[IterationRecord]]:
    """The ``.sta`` rows finished within the first ``k`` iterations, and those iterations."""
    done, used = [], 0
    for r in incs:
        if used + r.iterations > k:
            break
        used += r.iterations
        done.append(r)
    return done, iters[:k]


def features(incs: List[IncrementRecord], iters: List[IterationRecord], k: int,
             periods: Optional[Dict[int, float]] = None) -> Dict[str, Optional[float]]:
    """Watch features after ``k`` Newton iterations (``incs``/``iters`` may be complete logs: they are cut)."""
    periods = periods or {}
    done, its = view(incs, iters, k)
    k_eff = max(len(its), 1)
    steps = sorted({r.step for r in incs} | {r.step for r in iters} | set(periods))
    total_period = sum(periods.get(s, 1.0) for s in steps) or 1.0
    conv = [r for r in done if r.converged]
    per = lambda r: periods.get(r.step, 1.0) or 1.0  # noqa: E731
    used = sum(r.iterations for r in done)
    cur = its[used:]
    if not cur and its:  # checkpoint at an attempt boundary: describe the last finished attempt
        last = its[-1]
        cur = [x for x in its if (x.step, x.increment, x.attempt) == (last.step, last.increment, last.attempt)]
    resid = [x.residual for x in cur if x.residual is not None and math.isfinite(x.residual)]
    ce = [x.contact_elements for x in cur[-6:] if x.contact_elements is not None]
    d = [b - a for a, b in zip(ce, ce[1:]) if b != a]
    att_sizes = [math.log10(max(r.increment_size / per(r), 1e-12)) for r in done[-5:] if r.increment_size > 0]
    out: Dict[str, Optional[float]] = {
        "w_log2_iterations": math.log2(k_eff),
        "w_progress": min(1.0, conv[-1].total_time / total_period) if conv else 0.0,
        "w_attempts": float(len(done)),
        "w_cutbacks": float(sum(not r.converged for r in done)),
        "w_cutbacks_last5": float(sum(not r.converged for r in done[-5:])),
        "w_mean_iters_conv": sum(r.iterations for r in conv) / len(conv) if conv else None,
        "w_iters_last3_conv": sum(r.iterations for r in conv[-3:]) / len(conv[-3:]) if conv else None,
        "w_log10_inc_last_conv": _log10(conv[-1].increment_size / per(conv[-1])) if conv else None,
        "w_log10_inc_min_conv": min(_log10(r.increment_size / per(r)) for r in conv) if conv else None,
        "w_log10_inc_last_attempt": _log10(done[-1].increment_size / per(done[-1])) if done else None,
        "w_inc_trend": _slope(att_sizes),
        "w_iters_current": float(len(its) - used),
        "w_resid_log_last": _log10(resid[-1]) if resid else None,
        "w_resid_slope_current": _slope([_log10(r) for r in resid[-5:]]) if len(resid) >= 2 else None,
        "w_contact_osc": (sum(1 for a, b in zip(d, d[1:]) if (a > 0) != (b > 0)) / max(len(d) - 1, 1))
        if len(ce) >= 3 else None,
        "w_no_converged_increment": float(not conv),
    }
    out["w_cutback_frac"] = out["w_cutbacks"] / out["w_attempts"] if done else 0.0
    out["w_progress_per_100_iter"] = 100.0 * out["w_progress"] / k_eff
    return {n: out.get(n) for n in WATCH_ORDER}


def checkpoints_for(n_iterations: int, checkpoints: Sequence[int] = CHECKPOINTS) -> List[int]:
    """Checkpoints at which a run with ``n_iterations`` in total was still running."""
    return [k for k in checkpoints if k < n_iterations]


def read_run_logs(run_dir: str, job: str = "job"):
    """(increments, iterations, step periods, warnings) from a CalculiX run directory; never raises on bad logs."""
    from ..adapters.calculix.parsers import parse_cvg, parse_deck_steps, parse_sta
    warnings: List[str] = []

    def rd(ext: str) -> str:
        p = os.path.join(run_dir, f"{job}.{ext}")
        if not os.path.exists(p):
            return ""
        with open(p, encoding="latin-1", errors="replace") as fh:
            return fh.read()
    incs = parse_sta(rd("sta"), warnings)
    iters = parse_cvg(rd("cvg"), warnings)
    deck = rd("inp")
    periods = parse_deck_steps(deck)[0] if deck else {}
    if not deck:
        warnings.append("no input deck in the run directory: step periods assumed to be 1")
    return incs, iters, periods, warnings
