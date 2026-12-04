"""Budget enforcement, termination, repeated-action refusal, verification-incomplete handling."""
from dataclasses import replace

import pytest

from convergelab.budget import Budget, Ledger
from convergelab.model import (AttemptOutcome, FailureCategory, FailureSignature,
                               FeatureValue, VerificationResult, VerificationState)
from convergelab.orchestrator import CaseInfo, MatrixExecutor, run_recovery
from convergelab.policies import FixedSequencePolicy, RulePolicy
from convergelab.policies.base import Decision, Policy

ACTS = ("inc_conservative", "newton_patience", "inc_conservative_patience", "inc_very_conservative",
        "fixed_increments", "linear_solver_alt")
CASE = CaseInfo("c1", "block", "g1", "calculix", "calculix:x", ACTS)


def sig(cat=FailureCategory.NONLINEAR_SOLVER, **feats):
    return FailureSignature("calculix", "2.21", "block", "calculix:x", cat, ["unit-test signature"], None,
                            {k: FeatureValue(k, v, "unit test") for k, v in feats.items()})


def outcome(action, verified=False, cost=10.0, state=None, converged=None):
    if state is None:
        state = VerificationState.PASSED if verified else VerificationState.NOT_APPLICABLE
    conv = converged if converged is not None else state != VerificationState.NOT_APPLICABLE
    v = VerificationResult(conv, conv, state, [], 0.0)
    return AttemptOutcome(f"c1:{action}", "c1", action, "full_rerun", None, conv, conv, 0 if conv else 201, cost, cost,
                          0.0, None if conv else sig(), v)


BASE = outcome("baseline")


def matrix(**verified):
    return {a: outcome(a, verified.get(a, False), cost=10.0) for a in ACTS}


def test_ledger_rules():
    l = Ledger(Budget(max_attempts=2, max_cost_s=15.0))
    assert l.check("inc_conservative", ACTS)[0]
    assert not l.check("contact_penalty_soften", ACTS + ("contact_penalty_soften",))[0], "not in allowlist"
    assert not l.check("line_search_wide", ACTS)[0], "unsupported"
    l.charge("inc_conservative", 10.0)
    ok, why = l.check("inc_conservative", ACTS)
    assert not ok and "repeated" in why
    l.charge("newton_patience", 10.0)
    assert l.remaining_s == 0.0
    assert not l.check("fixed_increments", ACTS)[0]


def test_stops_on_first_verified():
    r = run_recovery(CASE, BASE, FixedSequencePolicy(), Budget(), MatrixExecutor(matrix(newton_patience=True)))
    assert r.final_state == "recovered_verified"
    assert [d["action_id"] for d in r.decisions] == ["inc_conservative", "newton_patience"]
    assert r.cost_s == pytest.approx(20.0) and r.time_to_verified_s == pytest.approx(20.0)


def test_max_attempts_terminates():
    r = run_recovery(CASE, BASE, FixedSequencePolicy(), Budget(max_attempts=3), MatrixExecutor(matrix()))
    assert r.final_state == "not_recovered" and r.attempts_used == 3
    assert "maximum number" in r.stop_reason


def test_cost_budget_terminates_and_truncates():
    ex = MatrixExecutor({a: outcome(a, True, cost=50.0) for a in ACTS})
    r = run_recovery(CASE, BASE, FixedSequencePolicy(), Budget(max_cost_s=30.0, per_attempt_timeout_s=120.0), ex)
    # the stored attempt needs 50 s but only 30 s remain: it is killed at the limit, so not a recovery
    assert r.final_state == "not_recovered"
    assert r.cost_s == pytest.approx(30.0)
    assert r.attempts[0].extra.get("truncated_by_limit")


def test_per_attempt_limit():
    m = matrix(inc_conservative=True)
    m["inc_conservative"] = outcome("inc_conservative", True, cost=200.0)
    r = run_recovery(CASE, BASE, FixedSequencePolicy(), Budget(per_attempt_timeout_s=60.0, max_cost_s=1000.0),
                     MatrixExecutor(m))
    assert r.decisions[0]["outcome"] == "killed_at_limit"
    assert r.decisions[0]["cost_s"] == pytest.approx(60.0)


class Repeater(Policy):
    name = "bad_repeater"

    def decide(self, state):
        return Decision("run", "inc_conservative", {})


def test_repeated_action_refused():
    r = run_recovery(CASE, BASE, Repeater(), Budget(max_attempts=5), MatrixExecutor(matrix()))
    assert r.attempts_used == 1
    assert r.stop_reason.startswith("refused") and "repeated" in r.stop_reason


class Unsupported(Policy):
    name = "bad_unsupported"

    def decide(self, state):
        return Decision("run", "line_search_wide", {})


def test_unsupported_action_refused_by_orchestrator():
    r = run_recovery(CASE, BASE, Unsupported(), Budget(), MatrixExecutor(matrix()))
    assert r.attempts_used == 0 and "not supported" in r.stop_reason


def test_converged_verification_incomplete_is_not_a_recovery():
    m = matrix()
    m["inc_conservative"] = outcome("inc_conservative", state=VerificationState.INCOMPLETE)
    r = run_recovery(CASE, BASE, FixedSequencePolicy(), Budget(), MatrixExecutor(m))
    assert r.final_state == "converged_verification_incomplete"
    assert not r.verified and r.manual_review


def test_converged_but_rejected_continues():
    m = matrix(newton_patience=True)
    m["inc_conservative"] = outcome("inc_conservative", state=VerificationState.FAILED)
    r = run_recovery(CASE, BASE, FixedSequencePolicy(), Budget(), MatrixExecutor(m))
    assert r.final_state == "recovered_verified" and r.n_converged_unverified == 1


def test_invalid_input_guard_stops_every_policy():
    base = replace(BASE, signature=sig(FailureCategory.INVALID_INPUT))
    for pol in (FixedSequencePolicy(), RulePolicy()):
        r = run_recovery(CASE, base, pol, Budget(), MatrixExecutor(matrix()))
        assert r.final_state == "guarded" and r.attempts_used == 0


def test_baseline_ok_needs_nothing():
    base = outcome("baseline", True)
    r = run_recovery(CASE, base, FixedSequencePolicy(), Budget(), MatrixExecutor(matrix()))
    assert r.final_state == "baseline_ok" and r.cost_s == 0


def test_rules_use_evidence():
    base = replace(BASE, signature=sig(term_too_many_cutbacks=1.0, resid_slope_last5=-0.3, timed_out=0.0))
    r = run_recovery(CASE, base, RulePolicy(), Budget(), MatrixExecutor(matrix(newton_patience=True)))
    assert r.decisions[0]["action_id"] == "newton_patience"
    assert "R5" in r.decisions[0]["rationale"]["why_ranked"]
