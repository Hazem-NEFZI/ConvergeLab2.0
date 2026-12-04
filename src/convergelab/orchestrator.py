"""Recovery orchestration loop, shared by live execution and offline evaluation.

The *same* :func:`run_recovery` code drives

* a live recovery (``LiveExecutor``: the adapter prepares an immutable run
  directory, executes the solver with the per-attempt time limit, parses,
  extracts a signature and verifies), and
* the policy comparison (``MatrixExecutor``: returns the stored outcome of the
  same action executed from the same initial state, truncated at the time
  limit the live loop would have imposed).

Stopping conditions: verified solution; converged-but-verification-incomplete
(further numerical attempts cannot complete the verification); budget
exhausted; maximum number of attempts; the policy stops (including abstention
to manual review); no runnable action left.  Repeated identical actions are
refused by the ledger.
"""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Protocol, Tuple

from .budget import Budget, Ledger
from .model import AttemptOutcome, FailureCategory, VerificationState
from .policies.base import CaseState, Decision, Policy


@dataclass
class CaseInfo:
    case_id: str
    family: str
    group_id: str
    solver: str
    residual_definition: str
    supported_actions: Tuple[str, ...]


class Executor(Protocol):
    def run(self, action_id: str, timeout_s: float) -> AttemptOutcome: ...


# ---------------------------------------------------------------------------- live execution
def execute_attempt(adapter, source: str, run_dir: str, case_id: str, action_id: str, timeout_s: float,
                    family: Optional[str] = None, reaction_set: Optional[str] = None,
                    verification_context: Optional[Dict[str, Any]] = None,
                    checkpoint: Optional[str] = None, restart_step: Optional[int] = None) -> AttemptOutcome:
    """Prepare an immutable run directory, execute, parse, extract the signature and verify."""
    prep = adapter.prepare_run(source, run_dir, action_id=None if action_id == "baseline" else action_id,
                               checkpoint=checkpoint, restart_step=restart_step)
    ex = adapter.execute_run(prep, timeout_s=timeout_s)
    log = adapter.parse_run(run_dir, prep.job, ex)
    rh = adapter.reaction_history(run_dir, reaction_set) if reaction_set and hasattr(adapter, "reaction_history") \
        else None
    sig = adapter.extract_signature(log, family, rh)
    ver = adapter.verify_result(run_dir, log, verification_context or {})
    return AttemptOutcome(
        attempt_id=f"{case_id}:{action_id}:{uuid.uuid4().hex[:8]}", case_id=case_id, action_id=action_id,
        mode=prep.mode, run_dir=run_dir, process_completed=ver.process_completed,
        solver_converged=ver.solver_converged, return_code=ex.return_code, wall_time_s=ex.wall_time_s,
        cpu_time_s=ex.cpu_time_s, queue_time_s=ex.queue_time_s, signature=sig, verification=ver,
        extra={"timed_out": ex.timed_out, "input_sha256": prep.input_sha256, "source_sha256": prep.source_sha256})


class LiveExecutor:
    """Executes recovery attempts with a real adapter (one fresh run directory per attempt)."""

    def __init__(self, adapter, source: str, runs_root: str, case: CaseInfo, family: Optional[str] = None,
                 reaction_set: Optional[str] = None, verification_context: Optional[Dict[str, Any]] = None):
        self.adapter, self.source, self.runs_root, self.case = adapter, source, runs_root, case
        self.family = family or case.family
        self.reaction_set = reaction_set
        self.ctx = verification_context or {}

    def run(self, action_id: str, timeout_s: float) -> AttemptOutcome:
        run_dir = os.path.join(self.runs_root, f"{self.case.case_id}__{action_id}__{uuid.uuid4().hex[:8]}")
        return execute_attempt(self.adapter, self.source, run_dir, self.case.case_id, action_id, timeout_s,
                               self.family, self.reaction_set, self.ctx)


# ---------------------------------------------------------------------------- offline evaluation
class MatrixExecutor:
    """Replays stored outcomes of actions executed from the same initial state.

    If the stored attempt used more compute than the limit the live loop would
    impose (``timeout_s``), the attempt is treated as killed at that limit:
    no solution, cost = limit, no signature (partial logs of a killed run are
    not reconstructed from the complete run).  CPU time is used as the
    measure of both cost and the limit (runs are single-threaded).
    """

    def __init__(self, outcomes: Dict[str, AttemptOutcome]):
        self.outcomes = outcomes
        self.calls: List[str] = []

    def run(self, action_id: str, timeout_s: float) -> AttemptOutcome:
        self.calls.append(action_id)
        if action_id not in self.outcomes:
            raise KeyError(f"action {action_id!r} not in the evaluated matrix for this case")
        o = self.outcomes[action_id]
        if o.cost_s > timeout_s:
            return replace(o, process_completed=False, solver_converged=False, wall_time_s=timeout_s,
                           cpu_time_s=timeout_s, signature=None, verification=None,
                           extra={**o.extra, "truncated_by_limit": True, "timed_out": True,
                                  "stored_cost_s": o.cost_s})
        return o


# ---------------------------------------------------------------------------- the loop
@dataclass
class RecoveryResult:
    case_id: str
    policy: str
    baseline_state: str
    final_state: str  # baseline_ok | recovered_verified | converged_verification_incomplete | not_recovered | guarded
    stop_reason: str
    cost_s: float
    attempts_used: int
    time_to_verified_s: Optional[float]
    decisions: List[Dict[str, Any]] = field(default_factory=list)
    attempts: List[AttemptOutcome] = field(default_factory=list)
    n_abstentions: int = 0
    n_converged_unverified: int = 0  # attempts that converged but failed verification (false recoveries avoided)
    n_wasted_attempts: int = 0
    manual_review: bool = False

    @property
    def verified(self) -> bool:
        return self.final_state in ("recovered_verified", "baseline_ok")

    def summary(self) -> Dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if k not in ("attempts",)}


def needs_recovery(baseline: AttemptOutcome) -> bool:
    """True if the as-submitted run did not converge, or converged to a result rejected by verification.

    A converged run whose verification is *incomplete* is not a recovery case: no numerical action can
    supply the missing checks; it goes to engineer review.
    """
    if not baseline.solver_converged:
        return True
    return baseline.verification is not None and baseline.verification.state == VerificationState.FAILED


GUARD_CATEGORIES = (FailureCategory.INVALID_INPUT,)


def _guard(baseline: AttemptOutcome) -> Optional[str]:
    sig = baseline.signature
    if sig is None:
        return None
    if sig.category in GUARD_CATEGORIES:
        return f"{sig.category.value}: numerical recovery not indicated; manual review"
    if sig.category == FailureCategory.INFRASTRUCTURE and not baseline.extra.get("timed_out") \
            and not (sig.vector(["timed_out"])[0] or 0):
        return "infrastructure/resource failure: fix the environment, not the numerics"
    return None


def run_recovery(case: CaseInfo, baseline: AttemptOutcome, policy: Policy, budget: Budget, executor: Executor,
                 stop_on_incomplete: bool = True) -> RecoveryResult:
    vs = baseline.verification.state.value if baseline.verification else "none"
    res = RecoveryResult(case.case_id, policy.name, vs, "not_recovered", "", 0.0, 0, None)
    if baseline.verified:
        res.final_state, res.stop_reason = "baseline_ok", "baseline verified: nothing to recover"
        return res
    if baseline.solver_converged and baseline.verification and \
            baseline.verification.state == VerificationState.INCOMPLETE:
        res.final_state = "converged_verification_incomplete"
        res.stop_reason = "baseline converged but required checks are unavailable: engineer review, not recovery"
        res.manual_review = True
        return res
    g = _guard(baseline)
    if g:
        res.final_state, res.stop_reason, res.manual_review = "guarded", g, True
        res.decisions.append({"kind": "stop", "action_id": None, "rationale": {"reason": g, "guard": True}})
        return res
    ledger = Ledger(budget)
    history: List[AttemptOutcome] = [baseline]
    while True:
        state = CaseState(case.case_id, case.family, case.solver, case.residual_definition,
                          case.supported_actions, list(history), ledger)
        dec: Decision = policy.decide(state)
        if dec.abstained:
            res.n_abstentions += 1
        if dec.kind == "stop":
            res.decisions.append({"kind": "stop", "action_id": None, "rationale": dec.rationale})
            res.stop_reason = str(dec.rationale.get("reason", "policy stopped"))
            res.manual_review = bool(dec.rationale.get("manual_review", False))
            break
        a = dec.action_id
        ok, why = ledger.check(a, case.supported_actions)
        if not ok:  # defensive: policies must not propose non-runnable actions
            res.decisions.append({"kind": "stop", "action_id": a, "rationale": {**dec.rationale, "refused": why}})
            res.stop_reason = f"refused: {why}"
            break
        o = executor.run(a, ledger.attempt_timeout())
        ledger.charge(a, o.cost_s)
        history.append(o)
        res.attempts.append(o)
        state_label = o.verification.state.value if o.verification else (
            "killed_at_limit" if o.extra.get("truncated_by_limit") or o.extra.get("timed_out") else "not_converged")
        res.decisions.append({"kind": "abstain" if dec.abstained else "run", "action_id": a,
                              "rationale": dec.rationale, "outcome": state_label, "cost_s": o.cost_s})
        if o.verified:
            res.final_state, res.stop_reason = "recovered_verified", "verified solution"
            res.time_to_verified_s = ledger.spent_s
            break
        if o.solver_converged and o.verification and o.verification.state == VerificationState.FAILED:
            res.n_converged_unverified += 1
        if o.solver_converged and o.verification and o.verification.state == VerificationState.INCOMPLETE \
                and stop_on_incomplete:
            res.final_state = "converged_verification_incomplete"
            res.stop_reason = "converged; required checks unavailable: engineer review"
            res.manual_review = True
            break
        if ledger.remaining_s <= 0:
            res.stop_reason = "compute budget exhausted"
            break
        if ledger.attempts >= budget.max_attempts:
            res.stop_reason = "maximum number of recovery attempts reached"
            break
    res.cost_s = ledger.spent_s
    res.attempts_used = ledger.attempts
    res.n_wasted_attempts = sum(1 for o in res.attempts if not o.verified)
    ledger.stop_reason = res.stop_reason
    return res
