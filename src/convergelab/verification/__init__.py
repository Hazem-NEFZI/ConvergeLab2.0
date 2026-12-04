"""Verification of completed runs.

States are kept separate: process completed / solver converged / verification
passed / failed / incomplete.  With no benchmark context (e.g. an externally
supplied model) no physical checks are configured, so a converged run is
reported as "converged, verification incomplete" -- it is never counted as a
verified recovery.
"""
from __future__ import annotations

import time
from typing import Any, Dict

from ..diagnostics import is_converged
from ..model import CheckResult, CheckStatus, RunLog, VerificationResult, combine_checks


def verify(run_dir: str, log: RunLog, context: Dict[str, Any]) -> VerificationResult:
    t0 = time.process_time()
    completed = log.return_code == 0 and not log.timed_out
    converged = completed and is_converged(log)
    checks = [CheckResult("solver_reports_convergence", CheckStatus.PASS if converged else CheckStatus.FAIL,
                          required=True, detail="all steps reached their period in .sta")]
    bench = context.get("benchmark") if context else None
    if converged and bench is not None:
        from .compression import compression_checks
        checks.extend(compression_checks(run_dir, log, context))
    elif converged:
        checks.append(CheckResult("physical_checks", CheckStatus.UNAVAILABLE, required=True,
                                  detail="no benchmark-specific checks configured for this model"))
    state = combine_checks(completed, converged, checks)
    return VerificationResult(process_completed=completed, solver_converged=converged, state=state,
                              checks=checks, cost_s=time.process_time() - t0)
