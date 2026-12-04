"""Parsing (valid / malformed / incomplete) and failure classification on real CalculiX outputs."""
import os

import pytest

from convergelab.adapters.calculix import CalculiXAdapter
from convergelab.adapters.calculix.parsers import parse_cvg, parse_dat, parse_sta
from convergelab.diagnostics import extract_signature, is_converged
from convergelab.diagnostics.features import FEATURE_NAMES, FEATURES, compute_features
from convergelab.model import FailureCategory, RunLog

AD = CalculiXAdapter()


def sig_of(d):
    log = AD.parse_run(d)
    return log, AD.extract_signature(log, "block", AD.reaction_history(d, "PTOP"))


@pytest.mark.parametrize("name,category", [
    ("converged_block", FailureCategory.NONE),
    ("converged_nan", FailureCategory.NONE),  # the solver says converged; verification must catch it
    ("increment_below_minimum", FailureCategory.PHYSICAL_INSTABILITY_SUSPECTED),
    ("crash_rc255", FailureCategory.NONLINEAR_SOLVER),
    ("invalid_input_splitline", FailureCategory.INVALID_INPUT),
    ("timed_out_killed", FailureCategory.INFRASTRUCTURE),
])
def test_classification_of_real_runs(fixture_dir, name, category):
    log, sig = sig_of(fixture_dir(name))
    assert sig.category == category, sig.category_evidence
    assert sig.category_evidence, "every category carries its evidence"
    assert log.solver_version == "2.21"
    assert sig.residual_definition.startswith("calculix:")


def test_valid_sta_cvg_parsed(fixture_dir):
    log = AD.parse_run(fixture_dir("increment_below_minimum"))
    assert log.increments and log.iterations
    assert any(not r.converged for r in log.increments), "cutbacks (ATT ... U) recognised"
    assert log.message_counts.get("increment_below_minimum") == 1
    assert log.step_periods == {1: 1.0}
    assert not log.parse_warnings


def test_instability_evidence_is_labelled_suspected(fixture_dir):
    _log, sig = sig_of(fixture_dir("increment_below_minimum"))
    assert any("suspected, not proven" in e for e in sig.category_evidence)


def test_malformed_lines_are_skipped_with_warnings(copy_fixture):
    """Derived fixture: real .sta/.cvg with corrupted lines inserted."""
    d = copy_fixture("increment_below_minimum")
    for fn in ("job.sta", "job.cvg"):
        p = os.path.join(d, fn)
        lines = open(p).read().splitlines()
        lines.insert(len(lines) // 2, "   1   7   2U   xx  garbage-line ###")
        lines.insert(len(lines) // 3, "\x00\x01 binary noise")
        open(p, "w").write("\n".join(lines) + "\n")
    log = AD.parse_run(d)
    assert log.parse_warnings, "malformed lines must be reported"
    assert log.increments and log.iterations


def test_truncated_files(copy_fixture):
    """Derived fixture: files cut in the middle of a line (as when a run is killed while writing)."""
    d = copy_fixture("increment_below_minimum")
    for fn in ("job.sta", "job.cvg", "job.stdout"):
        p = os.path.join(d, fn)
        txt = open(p, encoding="latin-1").read()
        open(p, "w", encoding="latin-1").write(txt[: len(txt) // 2 + 7])
    log = AD.parse_run(d)
    sig = extract_signature(log, "block")
    assert sig.category in set(FailureCategory)
    assert not is_converged(log)


def test_missing_files_give_missing_features_not_errors(copy_fixture):
    d = copy_fixture("increment_below_minimum")
    for fn in ("job.cvg", "job.stdout"):
        os.remove(os.path.join(d, fn))
    log = AD.parse_run(d)
    sig = extract_signature(log, "block")
    f = sig.features
    assert f["resid_slope_last5"].missing and f["resid_slope_last5"].missing_reason
    assert f["nonpositive_jacobian_msgs"].missing
    assert not f["progress_at_failure"].missing, ".sta still present"
    assert sig.category == FailureCategory.UNKNOWN, "no termination evidence without stdout"


def test_empty_runlog_all_features_missing_with_reasons():
    feats = compute_features(RunLog(solver="x"))
    assert set(feats) == set(FEATURE_NAMES)
    for n, fv in feats.items():
        if n not in ("timed_out", "term_abnormal_exit_without_message"):
            assert fv.missing and fv.missing_reason, n


def test_feature_registry_is_documented():
    for n, fd in FEATURES.items():
        assert fd.formula and fd.units and fd.source and fd.missing and fd.comparability, n


def test_parse_dat_nan(fixture_dir):
    dat = parse_dat(open(os.path.join(fixture_dir("converged_nan"), "job.dat")).read())
    import math
    fy = list(dat["rf_total:PTOP"].values())[-1][1]
    assert math.isnan(fy)


def test_parse_sta_cvg_tolerate_garbage():
    warn = []
    rows = parse_sta("SUMMARY OF JOB INFORMATION\n STEP INC ATT\n 1 1 1 4 0.1 0.1 0.1\n 1 2 1U 9 nonsense\n", warn)
    its = parse_cvg(" 1 1 1 1 abc def\n", warn)
    assert len(rows) == 1 and rows[0].converged
    assert its == []
    assert warn
