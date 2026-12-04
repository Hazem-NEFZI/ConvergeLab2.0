"""Verification states on real outputs: passed, failed (NaN 'converged' run), incomplete, not applicable."""
import json
import os

from conftest import FIX, load_ctx

from convergelab.adapters.calculix import CalculiXAdapter
from convergelab.model import CheckResult, CheckStatus, VerificationState, combine_checks
from convergelab.verification import verify

AD = CalculiXAdapter()
TOL = {"equilibrium_rel": 0.01, "force_final_rel": 0.02, "curve_rel": 0.03, "energy_rel": 0.03,
       "analytic_rel": 0.01, "min_detF": 0.2, "penetration_rel_elem": 0.1}


def run(name, ctx):
    d = os.path.join(FIX, name)
    return verify(d, AD.parse_run(d), ctx)


def test_converged_block_passes_all_required_checks():
    ctx = {**load_ctx("converged_block"), "tolerances": TOL}
    v = run("converged_block", ctx)
    failed = [(c.name, c.status.value) for c in v.checks if c.required and c.status != CheckStatus.PASS]
    assert v.state == VerificationState.PASSED, failed
    names = {c.name for c in v.checks}
    assert {"target_displacement_reached", "global_equilibrium", "final_force_vs_reference",
            "analytic_homogeneous_compression", "element_validity_min_detF", "contact_penetration",
            "strain_energy_vs_reference", "finite_results"} <= names


def test_nan_results_fail_verification_although_solver_converged():
    ctx = {**load_ctx("converged_block"), "tolerances": TOL}  # same model, same reference
    v = run("converged_nan", ctx)
    assert v.solver_converged
    assert v.state == VerificationState.FAILED
    assert any(c.name == "finite_results" and c.status == CheckStatus.FAIL for c in v.checks)


def test_no_context_means_incomplete_never_passed():
    v = run("converged_block", {})
    assert v.solver_converged and v.state == VerificationState.INCOMPLETE
    assert not v.verified


def test_missing_reference_means_incomplete():
    ctx = {"benchmark": load_ctx("converged_block")["benchmark"], "reference": None, "tolerances": TOL}
    v = run("converged_block", ctx)
    assert v.state == VerificationState.INCOMPLETE
    assert any(c.status == CheckStatus.UNAVAILABLE and "reference" in c.detail for c in v.checks)


def test_unreliable_reference_means_incomplete():
    c = load_ctx("converged_block")
    c["reference"]["reliable"] = False
    v = run("converged_block", {**c, "tolerances": TOL})
    assert v.state == VerificationState.INCOMPLETE


def test_failed_run_not_applicable():
    v = run("increment_below_minimum", {"benchmark": json.load(open(os.path.join(
        FIX, "increment_below_minimum", "case_spec.json")))["benchmark"], "tolerances": TOL})
    assert not v.solver_converged and v.state == VerificationState.NOT_APPLICABLE


def test_tight_tolerance_turns_pass_into_fail():
    ctx = {**load_ctx("converged_block"), "tolerances": {**TOL, "analytic_rel": 1e-9}}
    assert run("converged_block", ctx).state == VerificationState.FAILED


def test_combine_checks_logic():
    P, F, U = CheckStatus.PASS, CheckStatus.FAIL, CheckStatus.UNAVAILABLE
    mk = lambda *s: [CheckResult(f"c{i}", x) for i, x in enumerate(s)]
    assert combine_checks(True, True, mk(P, P)) == VerificationState.PASSED
    assert combine_checks(True, True, mk(P, U)) == VerificationState.INCOMPLETE
    assert combine_checks(True, True, mk(F, U)) == VerificationState.FAILED
    assert combine_checks(True, True, []) == VerificationState.INCOMPLETE
    assert combine_checks(True, False, mk(P)) == VerificationState.NOT_APPLICABLE
    opt = [CheckResult("info", F, required=False), CheckResult("req", P)]
    assert combine_checks(True, True, opt) == VerificationState.PASSED
