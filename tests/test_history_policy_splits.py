"""Policy C: abstention, conditioning, freezing; grouped splits without leakage.

The signatures in this file are *synthetic unit-test inputs* used to exercise
the decision logic; they are not experimental results.
"""
import pytest

from convergelab.budget import Budget, Ledger
from convergelab.experiments.evaluate import grouped_folds
from convergelab.model import AttemptOutcome, FailureCategory, FailureSignature, FeatureValue
from convergelab.policies import ActionRecord, HistoryConfig, HistoryPolicy, TrainingExample
from convergelab.policies.base import CaseState

FEATS = ("progress_at_failure", "resid_slope_last5", "contact_oscillation_last5")
ACTS = ("inc_conservative", "newton_patience", "fixed_increments")


def sig(p, s, o, cat=FailureCategory.NONLINEAR_SOLVER, solver="calculix", resdef="calculix:x"):
    vals = dict(zip(FEATS, (p, s, o)))
    return FailureSignature(solver, "2.21", "block", resdef, cat, ["synthetic"], None,
                            {k: FeatureValue(k, v, "synthetic", None if v is not None else "missing")
                             for k, v in vals.items()})


def examples():
    ex = []
    for i in range(12):  # cluster 1: newton_patience works
        ex.append(TrainingExample(f"a{i}", f"gA{i % 4}", "block", "calculix", "calculix:x",
                                  sig(0.5 + 0.01 * i, -0.3, 0.1),
                                  {"inc_conservative": ActionRecord(False, 10), "newton_patience": ActionRecord(True, 12),
                                   "fixed_increments": ActionRecord(False, 5)}))
    for i in range(12):  # cluster 2: inc_conservative works
        ex.append(TrainingExample(f"b{i}", f"gB{i % 4}", "block", "calculix", "calculix:x",
                                  sig(0.1 + 0.01 * i, 0.4, 0.9),
                                  {"inc_conservative": ActionRecord(True, 20), "newton_patience": ActionRecord(False, 8),
                                   "fixed_increments": ActionRecord(i < 6, 30)}))
    return ex


def state(s, history_extra=(), budget=Budget()):
    base = AttemptOutcome("q", "q", "baseline", "full_rerun", None, False, False, 201, 1, 1, 0, s, None)
    return CaseState("q", "block", "calculix", "calculix:x", ACTS, [base, *history_extra], Ledger(budget))


def fitted(**kw):
    p = HistoryPolicy(HistoryConfig(features=FEATS, k=5, min_support=3, **kw)).fit(examples(), 120.0)
    p.freeze()
    return p


def test_ranking_follows_similar_cases():
    p = fitted()
    d = p.decide(state(sig(0.55, -0.3, 0.1)))
    assert d.kind == "run" and d.action_id == "newton_patience" and not d.abstained
    assert "not a calibrated probability" in d.rationale["why_ranked"]
    assert d.rationale["supporting_experiments"]["count"] >= 3
    d2 = p.decide(state(sig(0.15, 0.4, 0.9)))
    assert d2.action_id == "inc_conservative"


def test_abstains_out_of_distribution():
    d = fitted().decide(state(sig(50.0, 30.0, -20.0)))
    assert d.abstained and "out of distribution" in d.rationale["abstain_reason"]
    assert d.action_id == "inc_conservative", "falls back to the fixed sequence"


def test_abstains_when_diagnostics_missing():
    d = fitted().decide(state(sig(0.5, None, None)))
    assert d.abstained and "diagnostics missing" in d.rationale["abstain_reason"]


def test_never_pools_other_solver_or_residual_definition():
    p = fitted()
    s = sig(0.55, -0.3, 0.1, resdef="othersolver:l2norm")
    st = state(s)
    st.residual_definition = "othersolver:l2norm"
    d = p.decide(st)
    assert d.abstained and "no comparable history" in d.rationale["abstain_reason"]


def test_abstain_to_manual_review_stops():
    d = fitted(on_abstain="manual").decide(state(sig(50.0, 30.0, -20.0)))
    assert d.kind == "stop" and d.rationale["manual_review"]


def test_budget_insufficient_abstains():
    d = fitted().decide(state(sig(0.55, -0.3, 0.1), budget=Budget(max_cost_s=3.0)))
    assert d.abstained and "budget" in d.rationale["abstain_reason"]


def test_conditioning_on_observed_failure():
    p = fitted()
    failed = AttemptOutcome("q2", "q", "newton_patience", "full_rerun", None, False, False, 201, 10, 10, 0, None, None)
    st = state(sig(0.55, -0.3, 0.1), (failed,))
    st.ledger.charge("newton_patience", 10)
    d = p.decide(st)
    assert d.action_id != "newton_patience"
    assert d.rationale.get("similarity", {}).get("conditioned_on_failed_actions") == ["newton_patience"] or d.abstained


def test_frozen_policy_cannot_be_refit():
    p = fitted()
    with pytest.raises(RuntimeError):
        p.fit(examples())


def test_frozen_hash_is_deterministic():
    assert fitted().frozen_hash == fitted().frozen_hash


def test_grouped_folds_disjoint_and_complete():
    groups = {"block": [f"b{i}" for i in range(8)], "ring": [f"r{i}" for i in range(8)]}
    folds = grouped_folds(groups, 4, seed=3)
    flat = [g for f in folds for g in f]
    assert sorted(flat) == sorted(groups["block"] + groups["ring"]) and len(flat) == len(set(flat))
    assert all(sum(g.startswith("b") for g in f) == 2 for f in folds), "families spread over folds"
    assert folds == grouped_folds(groups, 4, seed=3)


def test_policy_only_sees_training_cases():
    ex = examples()
    test_groups = {"gA0", "gB0"}
    train = [e for e in ex if e.group_id not in test_groups]
    p = HistoryPolicy(HistoryConfig(features=FEATS)).fit(train, 120.0)
    assert not {e.group_id for e in p.examples} & test_groups
