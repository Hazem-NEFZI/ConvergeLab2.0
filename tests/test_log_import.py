"""Documented JSON/CSV import format: valid, malformed, incomplete, round trip from real CalculiX logs."""
import json
import os

import pytest

from conftest import FIX

from convergelab.adapters.calculix import CalculiXAdapter
from convergelab.adapters.log_import import FORMAT, LogImportAdapter, LogImportError, load_import, \
    runlog_from_dict, runlog_to_import_dict
from convergelab.diagnostics import extract_signature
from convergelab.model import FailureCategory, VerificationState


def real_export(name="increment_below_minimum"):
    return runlog_to_import_dict(CalculiXAdapter().parse_run(os.path.join(FIX, name)))


def test_round_trip_preserves_signature():
    ad = CalculiXAdapter()
    log = ad.parse_run(os.path.join(FIX, "increment_below_minimum"))
    log2 = runlog_from_dict(json.loads(json.dumps(runlog_to_import_dict(log))))
    s1, s2 = extract_signature(log, "block"), extract_signature(log2, "block")
    assert s1.category == s2.category
    for n in s1.features:
        if n == "force_drop_before_failure":
            continue  # needs the .dat reaction history, not part of the log format
        assert s1.features[n].value == s2.features[n].value, n


@pytest.mark.parametrize("mutate,where", [
    (lambda d: d.update(format="other"), "format"),
    (lambda d: d.pop("solver"), "solver"),
    (lambda d: d["increments"][0].update(step="one"), "increments[0]"),
    (lambda d: d["increments"][1].pop("converged"), "increments[1]"),
    (lambda d: d["iterations"][2].update(residual="nan%"), "iterations[2]"),
    (lambda d: d.update(step_periods=[1, 2]), "step_periods"),
    (lambda d: d.update(messages=["too_many_cutbacks"]), "messages"),
])
def test_malformed_input_rejected_with_location(mutate, where):
    d = real_export()
    mutate(d)
    with pytest.raises(LogImportError) as e:
        runlog_from_dict(d)
    assert where.split("[")[0] in str(e.value)


def test_incomplete_input_gives_missing_features_and_warnings():
    log = runlog_from_dict({"format": FORMAT, "solver": "unknown-solver", "return_code": 1,
                            "terminal_error": "solver stopped"})
    assert log.parse_warnings
    sig = extract_signature(log)
    assert sig.category == FailureCategory.UNKNOWN
    assert sig.features["resid_slope_last5"].missing
    assert sig.residual_definition == "unknown-solver:unspecified"


def test_unknown_message_kinds_are_ignored_with_warning():
    d = real_export()
    d["messages"]["weird_vendor_message"] = 3
    log = runlog_from_dict(d)
    assert any("weird_vendor_message" in w for w in log.parse_warnings)


def test_csv_variant(tmp_path):
    d = real_export()
    import csv
    meta = {k: v for k, v in d.items() if k not in ("increments", "iterations")}
    meta.update(increments_csv="inc.csv", iterations_csv="it.csv")
    for fn, rows in (("inc.csv", d["increments"]), ("it.csv", d["iterations"])):
        keys = sorted({k for r in rows for k in r})
        with open(tmp_path / fn, "w", newline="") as fh:
            w = csv.DictWriter(fh, keys)
            w.writeheader()
            w.writerows(rows)
    (tmp_path / "meta.json").write_text(json.dumps(meta))
    log = load_import(str(tmp_path / "meta.json"))
    assert len(log.increments) == len(d["increments"]) and len(log.iterations) == len(d["iterations"])


def test_bad_json_file(tmp_path):
    p = tmp_path / "x.json"
    p.write_text("{not json")
    with pytest.raises(LogImportError):
        load_import(str(p))


def test_log_only_adapter_refuses_execution_and_never_verifies(tmp_path):
    ad = LogImportAdapter()
    caps = ad.inspect_capabilities()
    assert caps.log_only_analysis and not caps.full_rerun and caps.supported_actions == []
    with pytest.raises(NotImplementedError):
        ad.prepare_run("x", str(tmp_path / "r"))
    d = real_export("converged_block")
    p = tmp_path / "ok.json"
    p.write_text(json.dumps(d))
    log = ad.parse_run(str(p))
    v = ad.verify_result(str(p), log, {})
    assert v.solver_converged and v.state == VerificationState.INCOMPLETE
    assert not ad.prepare_recovery("x", "inc_conservative").applicable


def test_template_adapter_declares_nothing():
    from convergelab.adapters import get_adapter
    t = get_adapter("template")
    caps = t.inspect_capabilities()
    assert not caps.tested and caps.supported_actions == [] and not caps.full_rerun
    with pytest.raises(NotImplementedError):
        t.execute_run(None)
