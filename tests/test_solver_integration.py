"""Integration tests with the real CalculiX executable (marker: solver).

Immutable run directories, restart from a checkpoint, live recovery loop,
stage-1 solver checks.
"""
import hashlib
import json
import os
import stat

import pytest

from conftest import FIX

from convergelab.adapters.base import ImmutableRunDirError, create_run_dir, freeze_run_dir
from convergelab.adapters.calculix import CalculiXAdapter
from convergelab.adapters.calculix.actions import UnsupportedActionError
from convergelab.adapters.calculix.parsers import parse_dat
from convergelab.benchmarks.compression import CaseSpec, write_deck
from convergelab.budget import Budget
from convergelab.diagnostics import is_converged
from convergelab.orchestrator import CaseInfo, LiveExecutor, execute_attempt, run_recovery
from convergelab.policies import RulePolicy

pytestmark = pytest.mark.solver
AD = CalculiXAdapter()


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def test_run_dirs_are_fresh_and_frozen(tmp_path):
    rd = tmp_path / "r"
    create_run_dir(str(rd))
    with pytest.raises(ImmutableRunDirError):
        create_run_dir(str(rd))
    (rd / "a.txt").write_text("x")
    freeze_run_dir(str(rd), {"k": 1})
    assert not os.stat(rd / "a.txt").st_mode & stat.S_IWUSR
    man = json.load(open(rd / "manifest.json"))
    assert man["files_sha256"]["a.txt"] == sha(rd / "a.txt")


def test_prepare_run_never_modifies_source_and_refuses_reuse(tmp_path):
    src = tmp_path / "src.inp"
    src.write_text(open(os.path.join(FIX, "increment_below_minimum", "job.inp")).read())
    h = sha(src)
    pr = AD.prepare_run(str(src), str(tmp_path / "run1"), action_id="inc_conservative")
    assert sha(src) == h
    assert open(pr.input_path).read() != src.read_text()
    with pytest.raises(ImmutableRunDirError):
        AD.prepare_run(str(src), str(tmp_path / "run1"), action_id="inc_conservative")
    with pytest.raises(UnsupportedActionError):
        AD.prepare_run(str(src), str(tmp_path / "run2"), action_id="line_search_wide")  # node-to-surface model


def two_step_deck(energy_output: bool = False):
    spec = CaseSpec.from_dict({"family": "block", "geometry": {"a": 20.0, "b": 10.0}, "mesh": {"nx": 4, "ny": 2},
                               "compression": 0.3, "contact": {"friction": 0.0, "ctype": "NODE TO SURFACE"},
                               "numerics": {"initial_increment": 0.25}})
    t = write_deck(spec, "two-step")
    head, step = t[: t.index("*STEP")], t[t.index("*STEP"):]
    s1 = step.replace("PTOP,2,2,-3", "PTOP,2,2,-1.5").replace("*END STEP", "*RESTART,WRITE\n*END STEP")
    s2 = step.replace("*END STEP", "*RESTART,WRITE\n*END STEP")
    deck = head + s1 + s2
    if not energy_output:  # ccx 2.21 cannot restart from a run that requested *EL PRINT ELSE (see below)
        deck = deck.replace("*EL PRINT,ELSET=BODY,TOTALS=ONLY\nELSE", "*EL PRINT,ELSET=BODY\nS")
    return deck


def test_restart_from_checkpoint_matches_full_run(tmp_path):
    src = tmp_path / "two.inp"
    src.write_text(two_step_deck())
    full = AD.prepare_run(str(src), str(tmp_path / "full"))
    ex = AD.execute_run(full, timeout_s=300)
    assert ex.return_code == 0
    assert os.path.exists(tmp_path / "full" / "job.rout")
    # restart after step 1, with a numerical action applied to step 2 only
    rs = AD.prepare_run(str(src), str(tmp_path / "restart"), action_id="inc_conservative",
                        checkpoint=str(tmp_path / "full"), restart_step=1)
    assert rs.mode == "restart"
    text = open(rs.input_path).read()
    assert text.startswith("*RESTART,READ,STEP=1") and text.count("*STEP") == 1
    ex2 = AD.execute_run(rs, timeout_s=300)
    assert ex2.return_code == 0
    log = AD.parse_run(rs.run_dir, execution=ex2)
    assert is_converged(log)
    f_full = parse_dat(open(tmp_path / "full" / "job.dat").read())["rf_total:PTOP"]
    f_rst = parse_dat(open(tmp_path / "restart" / "job.dat").read())["rf_total:PTOP"]
    a, b = f_full[max(f_full)][1], f_rst[max(f_rst)][1]
    assert abs(a - b) <= 1e-3 * abs(a), (a, b)  # frictionless: path independent


def test_restart_refused_after_energy_output_and_ccx_crash_documented(tmp_path):
    """ccx 2.21 segfaults restarting from a run that requested *EL PRINT ELSE; the adapter refuses it."""
    src = tmp_path / "two.inp"
    src.write_text(two_step_deck(energy_output=True))
    full = AD.prepare_run(str(src), str(tmp_path / "full"))
    assert AD.execute_run(full, timeout_s=300).return_code == 0
    with pytest.raises(UnsupportedActionError, match="ELSE"):
        AD.prepare_run(str(src), str(tmp_path / "restart"), action_id="inc_conservative",
                       checkpoint=str(tmp_path / "full"), restart_step=1)
    assert not os.path.exists(tmp_path / "restart")  # refused before any run directory is created
    # the observation behind the guard, with a minimal restart deck run directly (outside the adapter)
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "job.inp").write_text("*RESTART,READ,STEP=1\n*STEP,NLGEOM\n*STATIC\n0.25,1.0\n*BOUNDARY\n"
                                 "PTOP,2,2,-3\n*END STEP\n")
    (raw / "job.rin").write_bytes((tmp_path / "full" / "job.rout").read_bytes())
    import subprocess
    rc = subprocess.run([AD.executable, "-i", "job"], cwd=raw, capture_output=True, timeout=120,
                        env={**os.environ, "OMP_NUM_THREADS": "1"}).returncode
    assert rc < 0, f"ccx no longer crashes here (rc={rc}): the restart guard may be relaxed for this version"


def test_restart_requires_checkpoint_file(tmp_path):
    src = tmp_path / "two.inp"
    src.write_text(two_step_deck())
    os.makedirs(tmp_path / "empty")
    with pytest.raises(UnsupportedActionError):
        AD.prepare_run(str(src), str(tmp_path / "r"), checkpoint=str(tmp_path / "empty"), restart_step=1)


def test_live_recovery_loop_terminates_within_budget(tmp_path):
    src = tmp_path / "case.inp"
    src.write_text(open(os.path.join(FIX, "increment_below_minimum", "job.inp")).read())
    h = sha(src)
    spec = json.load(open(os.path.join(FIX, "increment_below_minimum", "case_spec.json")))["benchmark"]
    case = CaseInfo("live", "block", "live", "calculix", "calculix:max_residual_force/time_avg_force[%]",
                    ("inc_conservative", "inc_very_conservative", "newton_patience", "inc_conservative_patience",
                     "fixed_increments", "linear_solver_alt"))
    ctx = {"benchmark": spec, "reference": None, "tolerances": {}}
    base = execute_attempt(AD, str(src), str(tmp_path / "runs" / "baseline"), "live", "baseline", 120, "block",
                           "PTOP", ctx)
    assert not base.solver_converged and base.signature.category.value == "physical_instability_suspected"
    budget = Budget(max_attempts=2, max_cost_s=200.0, per_attempt_timeout_s=60.0)
    res = run_recovery(case, base, RulePolicy(), budget, LiveExecutor(AD, str(src), str(tmp_path / "runs"), case,
                                                                          reaction_set="PTOP",
                                                                          verification_context=ctx))
    assert res.attempts_used <= 2 and res.cost_s <= 200.0 + 1.0
    assert res.final_state in ("not_recovered", "converged_verification_incomplete")  # no reference: never verified
    assert sha(src) == h
    for o in res.attempts:
        assert os.path.exists(os.path.join(o.run_dir, "manifest.json"))
        assert not os.stat(os.path.join(o.run_dir, "job.inp")).st_mode & stat.S_IWUSR


def test_stage1_official_example_and_analytic_block(tmp_path):
    from convergelab.benchmarks.stage1 import block_homogeneous, official_contact1
    r = official_contact1(str(tmp_path), AD)
    if r["status"] == "skipped":
        pytest.skip(r["reason"])
    assert r["status"] == "pass", r
    b = block_homogeneous(str(tmp_path), AD)
    assert b["status"] == "pass", b
