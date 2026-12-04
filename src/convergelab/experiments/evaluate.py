"""Policy comparison on the executed action matrix.

Protocol (fixed before the comparison was run; see docs/experiment_protocol.md):

* Recovery cases: every case whose as-submitted run is not a verified solution.
* Every policy sees the same cases, the same budget and the same stored
  outcomes (each action was executed from the same initial state).
* Policy C is evaluated with grouped K-fold cross-validation over base models
  (groups).  In each outer fold its hyper-parameters are selected by an inner
  grouped cross-validation on the training groups only, it is fitted on the
  training groups, frozen (hash recorded) and only then run on the test
  groups.  Policies A and B have no trainable parameters.
* Uncertainty: cluster bootstrap over groups (cases of one base model are
  resampled together).
"""
from __future__ import annotations

import json
import math
import os
import random
import statistics
from collections import Counter, defaultdict
from dataclasses import replace
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import yaml

from ..actions import NUMERICAL_ACTIONS
from ..adapters.calculix.actions import applicability
from ..adapters.calculix.parsers import RESIDUAL_DEFINITION
from ..budget import Budget
from ..database import Store
from ..diagnostics.features import CONTACT_FEATURES, RESIDUAL_FEATURES
from ..model import AttemptOutcome
from ..orchestrator import CaseInfo, MatrixExecutor, RecoveryResult, needs_recovery, run_recovery
from ..policies import (ActionRecord, FixedSequencePolicy, HistoryConfig, HistoryPolicy, Policy, RulePolicy,
                        TrainingExample)
from ..policies.base import CaseState, Decision
from ..policies.history import DEFAULT_FEATURES

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
HYPER_GRID = [{"k": k, "beta": b} for k in (5, 9) for b in (0.0, 0.5, 1.0)]


def load_budget(path: Optional[str] = None) -> Budget:
    d = yaml.safe_load(open(path or os.path.join(DATA_DIR, "budget_default.yaml")))
    d["allowlist"] = tuple(d["allowlist"])
    return Budget(**d)


# ---------------------------------------------------------------------------- data
class CaseData:
    def __init__(self, info: CaseInfo, baseline: AttemptOutcome, matrix: Dict[str, AttemptOutcome], spec: dict):
        self.info, self.baseline, self.matrix, self.spec = info, baseline, matrix, spec


def load_cases(store: Store) -> Tuple[Dict[str, CaseData], Dict[str, Any]]:
    out: Dict[str, CaseData] = {}
    notes: Dict[str, Any] = {"missing_matrix_entries": []}
    for row in store.cases():
        cid = row["case_id"]
        atts = store.attempts(cid)
        base = [Store.row_to_outcome(r) for r in atts if r["purpose"] == "baseline"]
        if not base:
            continue
        matrix = {r["action_id"]: Store.row_to_outcome(r) for r in atts if r["purpose"] == "matrix"}
        text = open(row["deck_path"], encoding="latin-1").read()
        applicable = [a for a in NUMERICAL_ACTIONS if applicability(text, a, ("SPOOLES", "ITERATIVE SCALING",
                                                                                "ITERATIVE CHOLESKY"))[0]]
        if needs_recovery(base[0]):
            missing = [a for a in applicable if a not in matrix]
            if missing:
                notes["missing_matrix_entries"].append({"case_id": cid, "actions": missing})
        supported = tuple(a for a in applicable if a in matrix)
        info = CaseInfo(cid, row["family"], row["group_id"], row["solver"], RESIDUAL_DEFINITION, supported)
        out[cid] = CaseData(info, base[0], matrix, json.loads(row["spec_json"]) if row["spec_json"] else {})
    return out, notes


FINGERPRINT_FILES = ("policies/base.py", "policies/fixed.py", "policies/rules.py", "policies/history.py",
                     "orchestrator.py", "budget.py", "actions.py", "adapters/calculix/actions.py",
                     "diagnostics/features.py", "diagnostics/classify.py", "data/budget_default.yaml",
                     "data/tolerances.yaml")


def code_fingerprint() -> Dict[str, str]:
    """SHA-256 (16 hex) of the files that define the policies, actions, features, budget and tolerances."""
    import hashlib
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = {}
    for f in FINGERPRINT_FILES:
        p = os.path.join(root, f)
        out[f] = hashlib.sha256(open(p, "rb").read()).hexdigest()[:16] if os.path.exists(p) else "missing"
    out["combined"] = hashlib.sha256("".join(out[f] for f in FINGERPRINT_FILES).encode()).hexdigest()[:16]
    return out


def recovery_cases(cases: Dict[str, CaseData]) -> List[str]:
    """Cases whose as-submitted run did not converge, or converged to a result rejected by verification
    (:func:`convergelab.orchestrator.needs_recovery`). Converged baselines with verification *incomplete*
    are reported separately: no numerical action can complete their verification."""
    return sorted(c for c, d in cases.items() if needs_recovery(d.baseline))


def training_examples(cases: Dict[str, CaseData], ids: Sequence[str]) -> List[TrainingExample]:
    ex = []
    for c in ids:
        d = cases[c]
        if d.baseline.signature is None:
            continue
        ex.append(TrainingExample(c, d.info.group_id, d.info.family, d.info.solver, d.info.residual_definition,
                                  d.baseline.signature,
                                  {a: ActionRecord(o.verified, o.cost_s) for a, o in d.matrix.items()}))
    return ex


# ---------------------------------------------------------------------------- comparators
class RandomPolicy(Policy):
    """Uniformly random runnable action (context only, not a candidate method)."""

    name = "random"

    def __init__(self, seed: int):
        self.rng = random.Random(seed)

    def decide(self, state: CaseState) -> Decision:
        acts = [a for a in NUMERICAL_ACTIONS if state.runnable(a)[0]]
        if not acts:
            return Decision("stop", None, {"reason": "no runnable action left"})
        return Decision("run", self.rng.choice(acts), {"why_ranked": "random"})


class OraclePolicy(Policy):
    """Uses the stored outcomes (future information): cheapest verified action within the limit.

    Not a policy that could exist; it bounds what any single-attempt ranking could achieve.
    """

    name = "oracle_upper_bound"

    def __init__(self, cases: Dict[str, CaseData]):
        self.cases = cases

    def decide(self, state: CaseState) -> Decision:
        d = self.cases[state.case_id]
        lim = state.ledger.attempt_timeout()
        ok = [(o.cost_s, a) for a, o in d.matrix.items() if o.verified and o.cost_s <= lim and state.runnable(a)[0]]
        if not ok:
            return Decision("stop", None, {"reason": "no verified action within the limits (oracle)"})
        return Decision("run", min(ok)[1], {"why_ranked": "oracle: cheapest verified action"})


# ---------------------------------------------------------------------------- simulation
def simulate(cases: Dict[str, CaseData], ids: Sequence[str], policy_factory: Callable[[], Policy],
             budget: Budget) -> List[RecoveryResult]:
    res = []
    for c in ids:
        d = cases[c]
        pol = policy_factory()
        res.append(run_recovery(d.info, d.baseline, pol, budget, MatrixExecutor(d.matrix)))
    return res


def score(results: List[RecoveryResult]) -> Tuple[int, float]:
    return sum(r.final_state == "recovered_verified" for r in results), sum(r.cost_s for r in results)


def grouped_folds(groups_by_family: Dict[str, List[str]], k: int, seed: int) -> List[List[str]]:
    """k folds of groups; each family's groups are spread evenly across folds."""
    rng = random.Random(seed)
    folds: List[List[str]] = [[] for _ in range(k)]
    for fam in sorted(groups_by_family):
        gs = sorted(groups_by_family[fam])
        rng.shuffle(gs)
        for i, g in enumerate(gs):
            folds[i % k].append(g)
    return folds


def select_and_fit_c(cases: Dict[str, CaseData], train_ids: List[str], budget: Budget, seed: int,
                     features: Sequence[str] = DEFAULT_FEATURES, inner_k: int = 3,
                     grid: Sequence[Dict[str, Any]] = HYPER_GRID) -> Tuple[HistoryPolicy, Dict[str, Any]]:
    """Inner grouped CV on the training groups -> best config -> fit on all training groups -> freeze."""
    gbf: Dict[str, List[str]] = defaultdict(list)
    for c in train_ids:
        g = cases[c].info.group_id
        if g not in gbf[cases[c].info.family]:
            gbf[cases[c].info.family].append(g)
    inner = grouped_folds(gbf, inner_k, seed + 1)
    table = []
    for hp in grid:
        cfg = HistoryConfig(features=tuple(features), **hp)
        tot_v, tot_c = 0, 0.0
        for fold in inner:
            val = [c for c in train_ids if cases[c].info.group_id in fold]
            tr = [c for c in train_ids if cases[c].info.group_id not in fold]
            pol = HistoryPolicy(cfg).fit(training_examples(cases, tr), budget.per_attempt_timeout_s)
            pol.freeze()
            v, cst = score(simulate(cases, val, lambda: pol, budget))
            tot_v += v
            tot_c += cst
        table.append({**hp, "inner_verified": tot_v, "inner_cost_s": round(tot_c, 1)})
    best = sorted(table, key=lambda r: (-r["inner_verified"], r["inner_cost_s"], r["k"], r["beta"]))[0]
    cfg = HistoryConfig(features=tuple(features), k=best["k"], beta=best["beta"])
    pol = HistoryPolicy(cfg).fit(training_examples(cases, train_ids), budget.per_attempt_timeout_s)
    h = pol.freeze()
    return pol, {"selected": {"k": best["k"], "beta": best["beta"]}, "inner_table": table, "frozen_hash": h}


# ---------------------------------------------------------------------------- metrics
def metrics(results: List[RecoveryResult]) -> Dict[str, Any]:
    n = len(results)
    rec = [r for r in results if r.final_state == "recovered_verified"]
    costs = [r.cost_s for r in results]
    ttv = [r.time_to_verified_s for r in rec if r.time_to_verified_s is not None]
    return {
        "n_cases": n,
        "verified_recoveries": len(rec),
        "verified_fraction": len(rec) / n if n else None,
        "converged_verification_incomplete": sum(r.final_state == "converged_verification_incomplete"
                                                 for r in results),
        "not_recovered": sum(r.final_state == "not_recovered" for r in results),
        "guarded_manual_review": sum(r.final_state == "guarded" for r in results),
        "total_cost_s": sum(costs),
        "mean_cost_s": statistics.mean(costs) if costs else None,
        "cost_per_verified_recovery_s": sum(costs) / len(rec) if rec else None,
        "median_time_to_verified_s": statistics.median(ttv) if ttv else None,
        "mean_attempts": statistics.mean([r.attempts_used for r in results]) if results else None,
        "wasted_attempts": sum(r.n_wasted_attempts for r in results),
        "converged_but_rejected_attempts": sum(r.n_converged_unverified for r in results),
        "abstentions": sum(r.n_abstentions for r in results),
        "manual_review_flags": sum(r.manual_review for r in results),
        "first_attempt_verified": sum(1 for r in rec if r.attempts_used == 1),
        # cases in which the first recovery attempt that converged was rejected by verification:
        # without verification the loop would have stopped there with a wrong result
        "cases_first_converged_attempt_rejected": sum(1 for r in results if _first_converged_rejected(r)),
        "stop_reasons": dict(Counter(r.stop_reason for r in results)),
        "abstention_reasons": dict(Counter(
            str(d["rationale"].get("abstain_reason")) for r in results for d in r.decisions
            if d.get("rationale", {}).get("abstained"))),
    }


def _first_converged_rejected(r: RecoveryResult) -> bool:
    for o in r.attempts:
        if o.solver_converged:
            return o.verification is not None and o.verification.state.value == "verification_failed"
    return False


def cluster_bootstrap(per_case: Dict[str, Dict[str, float]], group_of: Dict[str, str], stat: Callable[[List[Dict]], float],
                      n_boot: int = 2000, seed: int = 7) -> Tuple[float, float, float]:
    """Point estimate and 95 % percentile interval, resampling base-model groups with replacement."""
    groups: Dict[str, List[str]] = defaultdict(list)
    for c in per_case:
        groups[group_of[c]].append(c)
    gl = sorted(groups)
    if not per_case:
        return (math.nan, math.nan, math.nan)
    rng = random.Random(seed)
    point = stat([per_case[c] for c in per_case])
    vals = []
    for _ in range(n_boot):
        sample = [per_case[c] for g in (rng.choice(gl) for _ in gl) for c in groups[g]]
        vals.append(stat(sample))
    vals.sort()
    return point, vals[int(0.025 * n_boot)], vals[int(0.975 * n_boot) - 1]


# ---------------------------------------------------------------------------- experiment
def run_comparison(db_path: str, out_dir: str, budget: Optional[Budget] = None, k_outer: int = 4, seed: int = 11,
                   experiment_id: str = "policy-comparison-v1", sweeps: bool = True) -> Dict[str, Any]:
    store = Store(db_path)
    budget = budget or load_budget()
    cases, notes = load_cases(store)
    rec_ids = recovery_cases(cases)
    group_of = {c: d.info.group_id for c, d in cases.items()}
    gbf: Dict[str, List[str]] = defaultdict(list)
    for c in rec_ids:
        g = group_of[c]
        if g not in gbf[cases[c].info.family]:
            gbf[cases[c].info.family].append(g)
    folds = grouped_folds(gbf, k_outer, seed)

    # ---- descriptive: baseline outcome distribution and the action matrix
    desc: Dict[str, Any] = {"n_cases": len(cases), "n_groups": len(set(group_of.values())),
                            "baseline_states": dict(Counter(
                                (d.baseline.verification.state.value if d.baseline.verification else "none")
                                for d in cases.values())),
                            "baseline_categories": dict(Counter(
                                d.baseline.signature.category.value for d in cases.values() if d.baseline.signature)),
                            "by_family": {}}
    for fam in sorted({d.info.family for d in cases.values()}):
        fc = [d for d in cases.values() if d.info.family == fam]
        desc["by_family"][fam] = {"cases": len(fc), "baseline_verified": sum(d.baseline.verified for d in fc)}
    lim = budget.per_attempt_timeout_s
    act = {}
    for a in NUMERICAL_ACTIONS:
        outs = [cases[c].matrix[a] for c in rec_ids if a in cases[c].matrix]
        act[a] = {"applicable": len(outs), "verified": sum(o.verified for o in outs),
                  "verified_within_limit": sum(o.verified and o.cost_s <= lim for o in outs),
                  "converged_but_rejected": sum(o.solver_converged and o.verification is not None and
                                                o.verification.state.value == "verification_failed" for o in outs),
                  "converged_incomplete": sum(o.verification is not None and
                                              o.verification.state.value == "converged_verification_incomplete"
                                              for o in outs),
                  "median_cost_s": statistics.median([o.cost_s for o in outs]) if outs else None}
    recoverable = [c for c in rec_ids if any(o.verified and o.cost_s <= lim for o in cases[c].matrix.values())]
    desc.update({"recovery_cases": len(rec_ids), "recoverable_within_limit_by_some_action": len(recoverable),
                 "action_matrix": act, "notes": notes})
    refs = [store.reference(c) for c in cases]
    desc["references"] = {"cases_with_reference": sum(r is not None for r in refs),
                          "reliable": sum(1 for r in refs if r and r["reliable"])}

    # ---- main comparison (outer grouped CV for C)
    per_policy: Dict[str, List[RecoveryResult]] = defaultdict(list)
    fold_info = []
    c_policies: Dict[int, HistoryPolicy] = {}
    for fi, test_groups in enumerate(folds):
        test = [c for c in rec_ids if group_of[c] in test_groups]
        train = [c for c in rec_ids if group_of[c] not in test_groups]
        assert not ({group_of[c] for c in train} & {group_of[c] for c in test}), "group leakage"
        assert not (set(train) & set(test)), "case leakage"
        pol_c, sel = select_and_fit_c(cases, train, budget, seed + fi)
        c_policies[fi] = pol_c
        h_before = pol_c.frozen_hash
        per_policy["A_fixed_sequence"] += simulate(cases, test, FixedSequencePolicy, budget)
        per_policy["B_rules"] += simulate(cases, test, RulePolicy, budget)
        per_policy["C_history_knn"] += simulate(cases, test, lambda: pol_c, budget)
        assert pol_c.frozen_hash == h_before, "policy C changed during test evaluation"
        for ab_name, feats in (("C_without_contact_features",
                                tuple(f for f in DEFAULT_FEATURES if f not in CONTACT_FEATURES)),
                               ("C_without_residual_features",
                                tuple(f for f in DEFAULT_FEATURES if f not in RESIDUAL_FEATURES))):
            cfg = replace(pol_c.cfg, features=feats)
            p = HistoryPolicy(cfg).fit(training_examples(cases, train), budget.per_attempt_timeout_s)
            p.freeze()
            per_policy[ab_name] += simulate(cases, test, lambda p=p: p, budget)
        cfg_manual = replace(pol_c.cfg, on_abstain="manual")
        pm = HistoryPolicy(cfg_manual).fit(training_examples(cases, train), budget.per_attempt_timeout_s)
        pm.freeze()
        per_policy["C_abstain_to_manual"] += simulate(cases, test, lambda: pm, budget)
        per_policy["oracle_upper_bound"] += simulate(cases, test, lambda: OraclePolicy(cases), budget)
        fold_info.append({"fold": fi, "test_groups": sorted(test_groups), "n_train_cases": len(train),
                          "n_test_cases": len(test), "c_selection": sel, "c_frozen_hash": h_before})
    # random order: mean over seeds (context)
    rand_runs = []
    for s in range(20):
        rand_runs.append(score(simulate(cases, rec_ids, lambda s=s: RandomPolicy(1000 + s), budget)))

    summary = {name: metrics(rs) for name, rs in per_policy.items()}
    summary["random_order_mean_of_20"] = {
        "verified_recoveries": statistics.mean(v for v, _ in rand_runs),
        "verified_recoveries_min_max": [min(v for v, _ in rand_runs), max(v for v, _ in rand_runs)],
        "total_cost_s": statistics.mean(c for _, c in rand_runs)}

    # ---- uncertainty (cluster bootstrap over groups) and paired differences vs A
    per_case = {name: {r.case_id: {"v": float(r.final_state == "recovered_verified"), "c": r.cost_s}
                       for r in rs} for name, rs in per_policy.items()}
    unc = {}
    for name in per_case:
        unc[name] = {
            "verified_fraction": cluster_bootstrap(per_case[name], group_of, lambda s: sum(x["v"] for x in s) / len(s)),
            "mean_cost_s": cluster_bootstrap(per_case[name], group_of, lambda s: sum(x["c"] for x in s) / len(s))}
    paired = {}
    for name in ("B_rules", "C_history_knn", "C_without_contact_features", "C_without_residual_features",
                 "C_abstain_to_manual"):
        joint = {c: {"dv": per_case[name][c]["v"] - per_case["A_fixed_sequence"][c]["v"],
                     "dc": per_case[name][c]["c"] - per_case["A_fixed_sequence"][c]["c"]} for c in per_case[name]}
        paired[f"{name}_minus_A"] = {
            "verified_count_diff": cluster_bootstrap(joint, group_of, lambda s: sum(x["dv"] for x in s)),
            "mean_cost_diff_s": cluster_bootstrap(joint, group_of, lambda s: sum(x["dc"] for x in s) / len(s)),
            "discordant": {"only_policy": sum(1 for x in joint.values() if x["dv"] > 0),
                           "only_A": sum(1 for x in joint.values() if x["dv"] < 0)}}
    joint = {c: {"dv": per_case["C_history_knn"][c]["v"] - per_case["B_rules"][c]["v"],
                 "dc": per_case["C_history_knn"][c]["c"] - per_case["B_rules"][c]["c"]} for c in per_case["B_rules"]}
    paired["C_history_knn_minus_B"] = {
        "verified_count_diff": cluster_bootstrap(joint, group_of, lambda s: sum(x["dv"] for x in s)),
        "mean_cost_diff_s": cluster_bootstrap(joint, group_of, lambda s: sum(x["dc"] for x in s) / len(s)),
        "discordant": {"only_C": sum(1 for x in joint.values() if x["dv"] > 0),
                       "only_B": sum(1 for x in joint.values() if x["dv"] < 0)}}

    # ---- breakdowns
    breakdown: Dict[str, Any] = {}
    for name in ("A_fixed_sequence", "B_rules", "C_history_knn", "oracle_upper_bound"):
        by: Dict[str, Dict[str, int]] = defaultdict(lambda: {"n": 0, "verified": 0})
        for r in per_policy[name]:
            d = cases[r.case_id]
            cat = d.baseline.signature.category.value if d.baseline.signature else "none"
            keys = [f"family={d.info.family}", f"baseline_category={cat}"]
            lab = (d.spec.get("numerics") or {}).get("label")
            if lab:
                keys.append(f"numerics={lab}")
            for key in keys:
                by[key]["n"] += 1
                by[key]["verified"] += int(r.final_state == "recovered_verified")
        breakdown[name] = dict(by)

    # ---- budget and attempt sweeps (C refitted per fold with the fold's selected configuration)
    sweep: Dict[str, Any] = {}
    if sweeps:
        def run_with(b: Budget) -> Dict[str, Tuple[int, float]]:
            outp: Dict[str, List[RecoveryResult]] = defaultdict(list)
            for fi, test_groups in enumerate(folds):
                test = [c for c in rec_ids if group_of[c] in test_groups]
                train = [c for c in rec_ids if group_of[c] not in test_groups]
                p = HistoryPolicy(c_policies[fi].cfg).fit(training_examples(cases, train), b.per_attempt_timeout_s)
                p.freeze()
                outp["A"] += simulate(cases, test, FixedSequencePolicy, b)
                outp["B"] += simulate(cases, test, RulePolicy, b)
                outp["C"] += simulate(cases, test, lambda: p, b)
                outp["oracle"] += simulate(cases, test, lambda: OraclePolicy(cases), b)
            return {k: score(v) for k, v in outp.items()}

        sweep["max_cost_s"] = {}
        for mc in (15.0, 30.0, 60.0, 120.0, 300.0, 600.0):
            b = replace(budget, max_cost_s=mc, per_attempt_timeout_s=min(budget.per_attempt_timeout_s, mc))
            sweep["max_cost_s"][str(mc)] = run_with(b)
        sweep["max_attempts"] = {}
        for ma in (1, 2, 3, 4, 7):
            b = replace(budget, max_attempts=ma, max_cost_s=10_000.0)
            sweep["max_attempts"][str(ma)] = run_with(b)

    results = {"experiment_id": experiment_id, "code_fingerprint": code_fingerprint(), "budget": budget.to_dict(), "k_outer": k_outer, "seed": seed,
               "descriptive": desc, "folds": fold_info, "summary": summary, "uncertainty_95ci": unc,
               "paired_vs_baselines": paired, "breakdown": breakdown, "sweeps": sweep,
               "policies": {"A": FixedSequencePolicy().describe(), "B": RulePolicy().describe(),
                            "C_grid": HYPER_GRID}}
    cfg = {"budget": budget.to_dict(), "k_outer": k_outer, "seed": seed, "grid": HYPER_GRID,
           "db": os.path.abspath(db_path)}
    store.add_experiment(experiment_id, "policy_comparison", cfg, {"summary": summary})
    for name in ("A_fixed_sequence", "B_rules", "C_history_knn"):
        for r in per_policy[name]:
            store.add_decisions(experiment_id, name, r.case_id, r.decisions)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "benchmark_results.json"), "w") as fh:
        json.dump(results, fh, indent=1, default=str)
    with open(os.path.join(out_dir, "per_case_outcomes.csv"), "w") as fh:
        fh.write("case_id,group_id,family,baseline_state,baseline_category,policy,final_state,cost_s,attempts,"
                 "actions\n")
        for name, rs in per_policy.items():
            for r in rs:
                d = cases[r.case_id]
                cat = d.baseline.signature.category.value if d.baseline.signature else ""
                acts = "|".join(x.get("action_id") or "" for x in r.decisions if x["kind"] != "stop")
                fh.write(f"{r.case_id},{d.info.group_id},{d.info.family},{r.baseline_state},{cat},{name},"
                         f"{r.final_state},{r.cost_s:.2f},{r.attempts_used},{acts}\n")
    from .report import write_markdown_report
    write_markdown_report(results, os.path.join(out_dir, "benchmark_report.md"))
    return results


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(description="Compare recovery policies on the executed action matrix")
    p.add_argument("--db", default="work/benchmark/convergelab.sqlite")
    p.add_argument("--out", default="results")
    p.add_argument("--no-sweeps", action="store_true")
    a = p.parse_args(argv)
    r = run_comparison(a.db, a.out, sweeps=not a.no_sweeps)
    for k, v in r["summary"].items():
        print(f"{k:32s} {v.get('verified_recoveries')!s:>6} / {v.get('n_cases', '')!s:<4} cost {v.get('total_cost_s'):.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
