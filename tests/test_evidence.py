"""Held-out evidence is shown only for the exact model files it was measured with."""
import json
import os
import shutil

import pytest

from convergelab.predict import evidence
from convergelab.predict.freeze import MODELS_DIR

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP3 = os.path.join(ROOT, "results", "exp3", "holdout_results.json")


def _paired(*claims):
    return {f"b{i}": {"brier_diff_model_minus_baseline": {"claim": c}} for i, c in enumerate(claims)}


def test_verdict_levels_follow_the_claim_rule():
    m = {"model": {"brier": 0.2}, "b0": {"brier": 0.1}, "b1": {"brier": 0.3}}
    assert evidence.verdict(_paired("model better", "model better"), m, "model")["level"] == "better"
    assert evidence.verdict(_paired("model better", "baseline better"), m, "model")["level"] == "worse"
    v = evidence.verdict(_paired("model better", "no difference shown"), m, "model")
    assert v["level"] == "not_shown" and "point estimate is worse" in v["text"]
    assert evidence.verdict({}, m, "model")["level"] == "not_shown"


@pytest.mark.skipif(not os.path.exists(EXP3), reason="experiment-3 results not present")
def test_experiment3_verdicts_and_matching(tmp_path):
    e = evidence.summarize_experiment(EXP3)
    assert e["id"] == "exp3" and e["models_version"] == "2.0" and e["freeze_check"] == "identical"
    lv = {n: m["verdict"]["level"] for n, m in e["models"].items()}
    assert lv == {"preflight_risk": "better", "early_warning": "better",
                  "action_success": "not_shown", "recoverability": "not_shown"}
    summary = {"format": evidence.FORMAT, "experiments": [e]}
    # a bundle with exactly the tested model files gets the evidence
    same = {f: h for f, h in e["model_hashes"].items()}
    fb = evidence.for_bundle(summary, same)
    assert len(fb["current"]) == 1 and fb["levels"]["early_warning"]["experiment"] == "Experiment 3"
    # one changed file is enough to lose it
    changed = dict(same, **{"preflight_risk.json": "0" * 64})
    fb = evidence.for_bundle(summary, changed)
    assert not fb["current"] and len(fb["other"]) == 1
    assert {v["level"] for v in fb["levels"].values()} == {"pending"}


def test_bundle_hashes_are_the_file_bytes_recorded_by_the_freeze(tmp_path):
    frozen = json.load(open(os.path.join(MODELS_DIR, "FROZEN.json")))["models"]
    h = evidence.bundle_hashes(MODELS_DIR)
    assert set(h) == {f"{n}.json" for n in evidence.MODELS}
    assert all(frozen[f] == v for f, v in h.items())
    # a custom copy with an edited model is not the shipped bundle
    d = tmp_path / "custom"
    shutil.copytree(MODELS_DIR, d)
    p = d / "action_success.json"
    doc = json.load(open(p))
    doc["intercept_note"] = "edited"
    json.dump(doc, open(p, "w"))
    assert evidence.bundle_hashes(str(d))["action_success.json"] != h["action_success.json"]


def test_shipped_summary_is_consistent():
    s = evidence.load_summary()
    if s is None:
        pytest.skip("no held-out summary shipped")
    assert s["format"] == evidence.FORMAT
    for e in s["experiments"]:
        assert e["freeze_check"] == "identical", "only evaluations with the frozen models are evidence"
        for m in e["models"].values():
            assert m["verdict"]["level"] in ("better", "not_shown", "worse")
