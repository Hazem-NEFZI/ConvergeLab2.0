"""ConvergeLab 2.0 prediction layer: deck and watch features, pre-flight rules, model files, policy D."""
import json
import math
import os

import pytest

from convergelab.predict import deck_features as dfeat
from convergelab.predict import freeze, metrics, preflight
from convergelab.predict import watch_features as wfeat
from convergelab.predict.models import Model, action_inputs, load_bundle

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "calculix")
ROOT = os.path.dirname(os.path.dirname(__file__))

ONE_ELEMENT = """*NODE, NSET=NALL
1,0,0,0
2,1,0,0
3,1,1,0
4,0,1,0
5,0,0,2
6,1,0,2
7,1,1,2
8,0,1,2
*ELEMENT, TYPE=C3D8, ELSET=E
1,1,2,3,4,5,6,7,8
*NSET,NSET=BOT
1,2,3,4
*NSET,NSET=TOP
5,6,7,8
*MATERIAL,NAME=M
*ELASTIC
1000,0.3
*SOLID SECTION,ELSET=E,MATERIAL=M
*BOUNDARY
BOT,1,3
*STEP,NLGEOM{inc}
*STATIC{direct}
{static}
{controls}*BOUNDARY
TOP,3,3,-0.5
*END STEP
"""


def deck(static="0.005,1.", direct=",DIRECT", inc="", controls=""):
    return ONE_ELEMENT.format(static=static, direct=direct, inc=inc, controls=controls)


# ---------------------------------------------------------------------------- deck features
def test_deck_features_of_a_benchmark_deck():
    f = dfeat.extract_file(os.path.join(FIX, "increment_below_minimum", "job.inp"))
    v = f.vector()
    assert v["nlgeom"] == 1.0 and v["direct"] == 0.0
    assert v["init_inc_frac"] == pytest.approx(0.2)
    assert v["log10_inc_limit"] == pytest.approx(2.0)
    assert v["friction_coefficient"] == pytest.approx(0.4)
    assert v["has_hyperelastic"] == 1.0 and v["n_contact_pairs"] == 1.0 and v["frac_contact_s2s"] == 0.0
    assert v["log10_stick_over_penalty"] == pytest.approx(math.log10(0.5 / 50.0))
    assert v["log10_bulk_shear_soft"] == pytest.approx(2.0)  # K = 2/D1 = 80, mu = 2 C10 = 0.8
    assert v["frac_elem_c3d8i"] == 1.0
    assert set(v) == set(dfeat.FEATURE_ORDER)


def test_comment_lines_never_reach_the_features():
    text = open(os.path.join(FIX, "increment_below_minimum", "job.inp"), encoding="latin-1").read()
    assert "** spec=" in text
    stripped = "\n".join(line for line in text.splitlines() if not line.startswith("**"))
    assert dfeat.extract(text).vector() == dfeat.extract(stripped).vector()


def test_features_are_unit_free():
    """Scaling all lengths (nodes and prescribed displacement) leaves every feature unchanged."""
    a = dfeat.extract(deck(direct="", static="0.1,1."))
    b_text = deck(direct="", static="0.1,1.").replace("TOP,3,3,-0.5", "TOP,3,3,-500.")
    b_text = b_text.replace(",0,0,2", ",0,0,2000").replace(",1,0,2", ",1000,0,2000")
    b_text = b_text.replace(",1,1,2", ",1000,1000,2000").replace(",0,1,2", ",0,1000,2000")
    b_text = b_text.replace("2,1,0,0", "2,1000,0,0").replace("3,1,1,0", "3,1000,1000,0").replace("4,0,1,0", "4,0,1000,0")
    b = dfeat.extract(b_text)
    assert b.details["model_extent"] == pytest.approx(1000 * a.details["model_extent"])
    assert a.vector()["max_disp_rel"] == pytest.approx(0.25)
    for k, va in a.vector().items():
        vb = b.vector()[k]
        assert (va is None and vb is None) or va == pytest.approx(vb), k


def test_missing_include_is_reported(tmp_path):
    p = tmp_path / "main.inp"
    p.write_text("*INCLUDE,INPUT=mesh.inp\n" + deck())
    f = dfeat.extract_file(str(p))
    assert any("mesh.inp" in w for w in f.warnings)
    (tmp_path / "mesh.inp").write_text("*NODE\n99,5,5,5\n")
    f2 = dfeat.extract_file(str(p))
    assert not f2.warnings and f2.details["n_nodes"] == 9


# ---------------------------------------------------------------------------- pre-flight rules
def ids(text):
    return {r["id"]: r for r in preflight.check(text)["rules"]}


def test_capacity_error_matches_calculix_increment_limit():
    # 0.005 fixed increments, default INC=100: 0.5 of the step at most (a real ccx 2.21 run stops at increment 100)
    r = ids(deck())
    assert r["increment_capacity"]["level"] == "error"
    assert preflight.check(deck())["verdict"]["level"] == "error"
    assert "increment_capacity" not in ids(deck(inc=",INC=200"))


def test_tight_capacity_min_increment_direct_and_controls_rules():
    assert ids(deck(direct="", static="0.05,1.,,0.05", inc=",INC=20"))["increment_capacity_tight"]["level"] == "warning"
    assert "few_cutbacks_before_minimum" in ids(deck(direct="", static="0.25,1.,0.05"))
    assert "few_cutbacks_before_minimum" not in ids(deck(direct="", static="0.25,1."))  # default minimum: no rule
    assert "direct_no_cutback" in ids(deck(static="0.1,1."))
    ctl = "*CONTROLS,PARAMETERS=TIME INCREMENTATION\n4,8,9,10,10,4,12,3,6,3\n"
    assert "newton_controls_below_default" in ids(deck(direct="", static="0.1,1.", controls=ctl))
    clean = ids(deck(direct="", static="0.1,1."))
    assert not [r for r in clean.values() if r["level"] in ("error", "warning")]


def test_rule_count_counts_errors_and_warnings_only():
    rs = preflight.rules(dfeat.extract(deck()))
    assert preflight.rule_count(rs) == sum(r["level"] in ("error", "warning") for r in rs) == 2


# ---------------------------------------------------------------------------- watch features
def _fixture_logs():
    return wfeat.read_run_logs(os.path.join(FIX, "increment_below_minimum"))


def test_watch_view_never_uses_future_iterations():
    incs, its, periods, _ = _fixture_logs()
    assert len(its) > 32
    for k in (8, 16, 32):
        done, cut = wfeat.view(incs, its, k)
        assert len(cut) == k and sum(r.iterations for r in done) <= k
        assert wfeat.features(incs, its, k, periods) == wfeat.features(done, cut, k, periods)
    f = wfeat.features(incs, its, 16, periods)
    assert set(f) == set(wfeat.WATCH_ORDER) and f["w_log2_iterations"] == 4.0
    assert 0.0 <= f["w_progress"] <= 1.0


def test_checkpoints_only_while_running():
    assert wfeat.checkpoints_for(8) == []
    assert wfeat.checkpoints_for(9) == [8]
    assert wfeat.checkpoints_for(600) == [8, 16, 32, 64, 128, 256, 512]


# ---------------------------------------------------------------------------- metrics
def test_metrics_known_values():
    assert metrics.auc([0, 0, 1, 1], [0.1, 0.4, 0.35, 0.8]) == pytest.approx(0.75)
    assert metrics.auc([0, 1], [0.5, 0.5]) == pytest.approx(0.5)
    assert metrics.auc([1, 1], [0.2, 0.3]) is None
    assert metrics.brier([0, 1], [0.0, 0.5]) == pytest.approx(0.125)
    assert metrics.log_loss([1], [math.exp(-1)]) == pytest.approx(1.0)
    assert metrics.auc([0, 0, 1], [0.2, 0.9, 0.5], [1.0, 3.0, 1.0]) == pytest.approx(0.25)


# ---------------------------------------------------------------------------- JSON models
def test_json_models_reproduce_scikit_learn():
    np = pytest.importorskip("numpy")
    pytest.importorskip("sklearn")
    from convergelab.predict import train
    rng = np.random.default_rng(0)
    n = 300
    rows = [{"x1": float(a), "x2": (None if i % 7 == 0 else float(b))} for i, (a, b) in
            enumerate(rng.normal(size=(n, 2)))]
    y = [int((r["x1"] + (r["x2"] or 0.0)) + 0.3 * rng.normal() > 0) for r in rows]
    X = train._matrix(rows, ["x1", "x2"])
    for cand in ({"kind": "logistic", "C": 0.3}, {"kind": "gbt", "max_depth": 3, "n_estimators": 60}):
        f = train.fit_candidate(cand, X, np.asarray(y), np.ones(n), ("x1", "x2"))
        doc = train.export("toy", f, {"a": 1.0, "b": 0.0}, {})
        assert train.check_export(doc, f, rows) < 1e-9
        m = Model(json.loads(json.dumps(doc)))
        x = rows[3]
        expl = m.explain(x, top=10)
        if cand["kind"] == "gbt":  # path attribution: contributions + base value = score
            base = doc["init_raw"] + doc["learning_rate"] * sum(t["value"][0] for t in doc["trees"])
            assert base + sum(e["contribution"] for e in expl) == pytest.approx(m.raw(x), abs=1e-9)
        assert 0.0 <= m.predict(x) <= 1.0


def test_constant_training_input_cannot_dominate_a_logistic_model():
    """Regression test for the experiment-3 defect (results/exp3/NOTES.md): a training input that is constant up
    to floating-point noise must get a zero coefficient, and standardized inputs are clipped."""
    np = pytest.importorskip("numpy")
    pytest.importorskip("sklearn")
    from convergelab.predict import train
    rng = np.random.default_rng(1)
    n = 200
    c0 = 4.943453293896495
    rows = [{"a": float(a), "c": c0 + (4e-15 if i % 2 else 0.0)} for i, a in enumerate(rng.normal(size=n))]
    assert np.std([r["c"] for r in rows]) > 0  # the noise the 2.0 scaler kept
    y = [int(r["a"] + 0.3 * rng.normal() > 0) for r in rows]
    f = train.fit_candidate({"kind": "logistic", "C": 0.3}, train._matrix(rows, ["a", "c"]), np.asarray(y),
                            np.ones(n), ("a", "c"))
    doc = json.loads(json.dumps(train.export("toy", f, {"a": 1.0, "b": 0.0}, {})))
    assert train.check_export(doc, f, rows) < 1e-9
    assert doc["coef"][1] == 0.0 and doc["clip_z"] == 5.0
    m = Model(doc)
    assert m.raw({"a": 0.5, "c": 4.64}) == pytest.approx(m.raw({"a": 0.5, "c": c0}), abs=1e-12)
    bound = abs(doc["intercept"]) + 5.0 * sum(abs(c) for c in doc["coef"])
    assert abs(m.raw({"a": 1e9, "c": -1e9})) <= bound + 1e-9
    assert all(e["feature"] != "c" for e in m.explain({"a": 0.5, "c": 4.64}))


def test_models_without_clip_keep_their_frozen_arithmetic():
    doc = {"format": "convergelab-model/1", "name": "old", "kind": "logistic", "inputs": ["a"], "impute": {"a": 0.0},
           "missing_flags": [], "range": {"a": [0.0, 1.0]}, "scale": {"mean": [0.5], "std": [1e-13]},
           "coef": [-3.5e-7], "intercept": 0.25, "calibration": {"a": 1.0, "b": 0.0}, "card": {}}
    m = Model(doc)
    assert m.raw({"a": 0.2}) == 0.25 + (-3.5e-7) * (0.2 - 0.5) / 1e-13  # no clip: unchanged 2.0 behaviour


def test_model_file_is_data_not_code():
    with pytest.raises(ValueError):
        Model({"format": "something-else"})


# ---------------------------------------------------------------------------- shipped models
def test_shipped_models_match_the_freeze_manifest():
    diffs = freeze.check()
    assert diffs == [], "shipped models or frozen code changed after the freeze:\n" + "\n".join(diffs)


def test_shipped_models_score_a_deck_with_explanation_and_range_check():
    models = load_bundle(freeze.MODELS_DIR)
    for name in ("preflight_risk", "early_warning", "action_success", "recoverability"):
        assert name in models and models[name].card.get("label")
    rep = preflight.check_file(os.path.join(FIX, "increment_below_minimum", "job.inp"), models["preflight_risk"])
    risk = rep["steps"][0]["risk"]
    assert 0.0 <= risk["score"] <= 1.0 and risk["explanation"]
    assert risk["out_of_training_range"] == []
    odd = preflight.check(deck(direct="", static="0.1,1."), None, models["preflight_risk"])
    assert odd["steps"][0]["risk"]["out_of_training_range"], "a one-element linear deck is far from the training decks"


def test_dataset_replay_reproduces_published_experiment2_policy_a():
    from convergelab.experiments.evaluate import load_budget, recovery_cases, score, simulate
    from convergelab.policies import FixedSequencePolicy
    from convergelab.predict.dataset import load_case_data
    cases = load_case_data([os.path.join(ROOT, "datasets", "exp2")])
    rec = recovery_cases(cases)
    v, c = score(simulate(cases, rec, FixedSequencePolicy, load_budget()))
    assert (len(rec), v, round(c)) == (48, 43, 140)  # README / results of experiment 2


def test_policy_d_ranks_actions_and_abstains_without_features():
    from convergelab.budget import Ledger
    from convergelab.experiments.evaluate import load_budget, recovery_cases
    from convergelab.policies.base import CaseState
    from convergelab.policies.learned import LearnedPolicy
    from convergelab.predict.dataset import load_case_data
    from convergelab.predict.train import case_features
    cases = load_case_data([os.path.join(ROOT, "datasets", "exp2")])
    cid = recovery_cases(cases)[0]
    d = cases[cid]
    doc = json.load(open(os.path.join(freeze.MODELS_DIR, "policy_d.json")))
    models = load_bundle(freeze.MODELS_DIR)
    pol = LearnedPolicy.from_doc(doc, models["action_success"], case_features(cases))
    st = CaseState(cid, d.info.family, d.info.solver, d.info.residual_definition, d.info.supported_actions,
                   [d.baseline], Ledger(load_budget()))
    dec = pol.decide(st)
    ranking = dec.rationale["ranking"]
    assert len(ranking) == 7 and all(0.0 <= r["score"] <= 1.0 for r in ranking)
    assert dec.kind in ("run", "stop")
    if dec.kind == "run":
        assert dec.action_id in d.info.supported_actions and "calibrated model score" in dec.rationale["why_ranked"]
    pol2 = LearnedPolicy.from_doc(doc, models["action_success"], {})
    assert pol2.decide(st).rationale.get("abstained")


def test_action_inputs_one_hot():
    d = action_inputs("newton_patience", ["inc_conservative", "newton_patience"])
    assert d == {"a_inc_conservative": 0.0, "a_newton_patience": 1.0, "action": "newton_patience"}
