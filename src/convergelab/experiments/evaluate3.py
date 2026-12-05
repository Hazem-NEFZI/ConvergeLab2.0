"""Held-out evaluation of the frozen models and policy D (experiment 3: 2.0 models; experiment 4: 2.1 models).

Implements ``docs/experiment3_protocol.md`` section 8.  Refuses to run unless the
model files and the feature/scoring/policy code match ``models/FROZEN.json``.

Uncertainty: cluster bootstrap over the test set's base-model groups (2,000
resamples, percentile intervals).  A model is called better than a baseline only
when the 95 % interval of the paired difference excludes zero.
"""
from __future__ import annotations

import json
import math
import os
import random
import statistics
from collections import Counter, defaultdict
from typing import Any, Callable, Dict, List, Optional, Sequence

from ..predict import freeze, metrics
from ..predict.dataset import load_case_data
from ..predict.models import Model, load_bundle
from ..predict.train import (ACTIONS, alarm_stats, case_features, load_task, run_level)

N_BOOT = 2000
# test dataset name -> (title, protocol, version of the models it tests)
EXPERIMENTS = {"exp3": ("Experiment 3", "docs/experiment3_protocol.md", "2.0"),
               "exp4": ("Experiment 4", "docs/experiment4_protocol.md", "2.1")}
BOOT_SEED = 20261206


def _groups_index(groups: Sequence[str]) -> Dict[str, List[int]]:
    out: Dict[str, List[int]] = defaultdict(list)
    for i, g in enumerate(groups):
        out[g].append(i)
    return out


def boot_metric_diff(groups, y, w, p_model, p_base, metric: Callable, higher_is_better: bool,
                     n_boot: int = N_BOOT, seed: int = BOOT_SEED) -> Dict[str, Any]:
    gi = _groups_index(groups)
    gl = sorted(gi)

    def stat(idx):
        a = metric([y[i] for i in idx], [p_model[i] for i in idx], [w[i] for i in idx])
        b = metric([y[i] for i in idx], [p_base[i] for i in idx], [w[i] for i in idx])
        return None if a is None or b is None else a - b
    point = stat(list(range(len(y))))
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        idx = [i for g in (rng.choice(gl) for _ in gl) for i in gi[g]]
        v = stat(idx)
        if v is not None:
            vals.append(v)
    if point is None or not vals:
        return {"point": point, "ci95": None, "n_valid_resamples": len(vals), "claim": "undefined"}
    vals.sort()
    lo, hi = vals[int(0.025 * len(vals))], vals[max(int(0.975 * len(vals)) - 1, 0)]
    better = (lo > 0) if higher_is_better else (hi < 0)
    worse = (hi < 0) if higher_is_better else (lo > 0)
    return {"point": point, "ci95": [lo, hi], "n_valid_resamples": len(vals),
            "claim": "model better" if better else ("baseline better" if worse else "no difference shown")}


def _auc(y, p, w):
    return metrics.auc(y, p, w)


def _brier(y, p, w):
    return metrics.brier(y, p, w)


def score_task(t, models: Dict[str, Model], main: str, baselines: Sequence[str]) -> Dict[str, Any]:
    preds = {n: [models[n].predict(r) for r in t.rows] for n in [main, *baselines]}
    out: Dict[str, Any] = {"n_rows": len(t.y), "n_groups": len(set(t.groups)),
                           "prevalence": sum(a * b for a, b in zip(t.y, t.w)) / sum(t.w) if t.y else None,
                           "metrics": {n: metrics.summary(t.y, p, t.w) for n, p in preds.items()},
                           "paired_vs_baselines": {}}
    oor = [bool(models[main].out_of_range(r)) for r in t.rows]
    out["rows_with_inputs_outside_training_range"] = sum(oor)
    for b in baselines:
        out["paired_vs_baselines"][b] = {
            "brier_diff_model_minus_baseline": boot_metric_diff(t.groups, t.y, t.w, preds[main], preds[b], _brier, False),
            "auc_diff_model_minus_baseline": boot_metric_diff(t.groups, t.y, t.w, preds[main], preds[b], _auc, True)}
    return out, preds


def boot_runs(runs_by_group: Dict[str, List[Dict[str, Any]]], fn: Callable[[List[Dict[str, Any]]], Optional[float]],
              n_boot: int = N_BOOT, seed: int = BOOT_SEED) -> Dict[str, Any]:
    gl = sorted(runs_by_group)
    point = fn([r for g in gl for r in runs_by_group[g]])
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        v = fn([r for g in (rng.choice(gl) for _ in gl) for r in runs_by_group[g]])
        if v is not None:
            vals.append(v)
    if point is None or not vals:
        return {"point": point, "ci95": None}
    vals.sort()
    return {"point": point, "ci95": [vals[int(0.025 * len(vals))], vals[max(int(0.975 * len(vals)) - 1, 0)]]}


def _alarm(runs: List[Dict[str, Any]], key: str, tau: float) -> Dict[str, Any]:
    return alarm_stats({str(i): {**r, "cp": r[key]} for i, r in enumerate(runs)}, tau)


def run_holdout(test_dir: str, train_dirs: Sequence[str], out_dir: str, models_dir: str = freeze.MODELS_DIR,
                allow_unfrozen: bool = False) -> Dict[str, Any]:
    from ..experiments.evaluate import (OraclePolicy, RandomPolicy, cluster_bootstrap, load_budget, metrics as pmetrics,
                                        recovery_cases, score, select_and_fit_c, simulate)
    from ..policies import FixedSequencePolicy, RulePolicy
    from ..policies.learned import LearnedPolicy
    diffs = freeze.check(models_dir)
    if diffs and not allow_unfrozen:
        raise SystemExit("models or frozen code differ from FROZEN.json; refusing to evaluate:\n  " + "\n  ".join(diffs))
    models = load_bundle(models_dir)
    policy_doc = json.load(open(os.path.join(models_dir, "policy_d.json")))
    exp = os.path.basename(os.path.normpath(test_dir))
    exp = exp if exp in EXPERIMENTS else "exp3"
    res: Dict[str, Any] = {"experiment": exp, "protocol": EXPERIMENTS[exp][1], "freeze_check": diffs or "identical",
                           "models_dir": os.path.abspath(models_dir),
                           "train_datasets": [os.path.basename(os.path.normpath(d)) for d in train_dirs],
                           "frozen_manifest": json.load(open(os.path.join(models_dir, "FROZEN.json")))
                           if os.path.exists(os.path.join(models_dir, "FROZEN.json")) else None,
                           "n_boot": N_BOOT}

    # ---- 1. pre-flight risk
    t = load_task("preflight_risk", [test_dir])
    res["preflight_risk"], pf_pred = score_task(t, models, "preflight_risk",
                                                ["baseline_preflight_settings_only", "baseline_preflight_rule_count",
                                                 "baseline_preflight_prevalence"])
    # ---- 2. early warning
    t = load_task("early_warning", [test_dir])
    res["early_warning"], ew_pred = score_task(t, models, "early_warning",
                                               ["baseline_watch_cutbacks", "baseline_watch_prevalence"])
    tau = models["early_warning"].doc["operating_threshold"]
    n_cb = models["baseline_watch_cutbacks"].doc["operating_threshold_cutbacks"]
    runs = run_level(t, ew_pred["early_warning"])
    cb_runs = run_level(t, [r["w_cutbacks"] or 0.0 for r in t.rows])
    grp = {}
    for r, g in zip(t.rows, t.groups):
        grp[r["run"]] = g
    by_group: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for run, d in runs.items():
        by_group[grp[run]].append({"y": d["y"], "n_total": d["n_total"], "model": d["cp"], "cut": cb_runs[run]["cp"]})
    m_stats = _alarm([r for v in by_group.values() for r in v], "model", tau)
    c_stats = _alarm([r for v in by_group.values() for r in v], "cut", n_cb)

    def frac(key, which, thr):
        return lambda rs: _alarm(rs, which, thr)[key]

    def diff(key):
        return lambda rs: (None if _alarm(rs, "model", tau)[key] is None or _alarm(rs, "cut", n_cb)[key] is None
                           else _alarm(rs, "model", tau)[key] - _alarm(rs, "cut", n_cb)[key])
    res["early_warning"]["operating_point"] = {
        "model": {**m_stats, **{f"{k}_ci95": boot_runs(by_group, frac(k, "model", tau))["ci95"]
                                for k in ("failing_flagged_fraction", "iterations_saved_fraction",
                                          "false_alarm_fraction")}},
        "cutback_rule": {**c_stats, "threshold_cutbacks": n_cb},
        "paired_model_minus_cutback_rule": {k: boot_runs(by_group, diff(k)) for k in
                                            ("failing_flagged_fraction", "iterations_saved_fraction",
                                             "false_alarm_fraction")}}
    # ---- 3. action success
    t = load_task("action_success", [test_dir])
    res["action_success"], _ = score_task(t, models, "action_success", ["baseline_action_prior"])
    # ---- 4. recoverability
    t = load_task("recoverability", [test_dir])
    res["recoverability"], _ = score_task(t, models, "recoverability", ["baseline_recoverability_category",
                                                                       "baseline_recoverability_prevalence"])
    # ---- 5. policies
    budget = load_budget()
    test = load_case_data([test_dir])
    train = load_case_data(train_dirs)
    rec = recovery_cases(test)
    group_of = {c: d.info.group_id for c, d in test.items()}
    pol_c, c_sel = select_and_fit_c(train, recovery_cases(train), budget, 11)
    feats = case_features(test)
    d_factory = lambda: LearnedPolicy.from_doc(policy_doc, models["action_success"], feats)  # noqa: E731
    per = {"A_fixed_sequence": simulate(test, rec, FixedSequencePolicy, budget),
           "B_rules": simulate(test, rec, RulePolicy, budget),
           "C_history_knn": simulate(test, rec, lambda: pol_c, budget),
           "D_learned": simulate(test, rec, d_factory, budget),
           "oracle_upper_bound": simulate(test, rec, lambda: OraclePolicy(test), budget)}
    rnd = [score(simulate(test, rec, lambda s=s: RandomPolicy(1000 + s), budget)) for s in range(20)]
    summ = {k: pmetrics(v) for k, v in per.items()}
    summ["random_order_mean_of_20"] = {"verified_recoveries": statistics.mean(v for v, _ in rnd),
                                       "total_cost_s": statistics.mean(c for _, c in rnd)}
    pc = {k: {r.case_id: {"v": float(r.final_state == "recovered_verified"), "c": r.cost_s} for r in v}
          for k, v in per.items()}
    paired = {}
    for a, b in (("D_learned", "A_fixed_sequence"), ("D_learned", "B_rules"), ("D_learned", "C_history_knn"),
                 ("B_rules", "A_fixed_sequence"), ("C_history_knn", "A_fixed_sequence")):
        joint = {c: {"dv": pc[a][c]["v"] - pc[b][c]["v"], "dc": pc[a][c]["c"] - pc[b][c]["c"]} for c in pc[a]}
        if not joint:
            continue
        vd = cluster_bootstrap(joint, group_of, lambda s: sum(x["dv"] for x in s), N_BOOT, BOOT_SEED)
        cd = cluster_bootstrap(joint, group_of, lambda s: sum(x["dc"] for x in s), N_BOOT, BOOT_SEED)
        paired[f"{a}_minus_{b}"] = {
            "verified_count_diff": vd, "total_cost_diff_s": cd,
            "discordant": {"only_first": sum(1 for x in joint.values() if x["dv"] > 0),
                           "only_second": sum(1 for x in joint.values() if x["dv"] < 0)},
            "verified_claim": ("first better" if vd[1] > 0 else "second better" if vd[2] < 0 else
                               "no difference shown"),
            "cost_claim": ("first cheaper" if cd[2] < 0 else "second cheaper" if cd[1] > 0 else
                           "no difference shown")}
    by_num: Dict[str, Dict[str, Counter]] = {}
    for k in ("A_fixed_sequence", "D_learned", "oracle_upper_bound"):
        cnt: Dict[str, Counter] = defaultdict(Counter)
        for r in per[k]:
            lab = test[r.case_id].spec["numerics"]["label"]
            cnt[lab]["n"] += 1
            cnt[lab]["verified"] += int(r.final_state == "recovered_verified")
        by_num[k] = {lab: dict(v) for lab, v in sorted(cnt.items())}
    res["policies"] = {"n_test_cases": len(test), "n_recovery_cases": len(rec), "n_groups": len(set(group_of.values())),
                       "summary": summ, "paired": paired, "by_numerics": by_num,
                       "c_selection": c_sel, "d_parameters": {k: policy_doc[k] for k in ("beta", "p_stop")}}
    res["test_baselines"] = {
        "cases": len(test), "baseline_converged": sum(d.baseline.solver_converged for d in test.values()),
        "baseline_states": dict(Counter(d.baseline.verification.state.value if d.baseline.verification else "none"
                                        for d in test.values()))}
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "holdout_results.json"), "w") as fh:
        json.dump(res, fh, indent=1, default=str)
    with open(os.path.join(out_dir, "holdout_per_case.csv"), "w") as fh:
        fh.write("case_id,group_id,numerics_label,baseline_converged,preflight_risk,policy,final_state,cost_s,"
                 "actions\n")
        tp = load_task("preflight_risk", [test_dir])
        risk = dict(zip(tp.ids, pf_pred["preflight_risk"]))
        for k, v in per.items():
            for r in v:
                d = test[r.case_id]
                acts = "|".join(x.get("action_id") or "" for x in r.decisions if x["kind"] != "stop")
                fh.write(f"{r.case_id},{d.info.group_id},{d.spec['numerics']['label']},"
                         f"{int(d.baseline.solver_converged)},{risk[r.case_id]:.4f},{k},{r.final_state},"
                         f"{r.cost_s:.2f},{acts}\n")
    write_report(res, os.path.join(out_dir, "holdout_report.md"))
    return res


# ---------------------------------------------------------------------------- report
def _f(v, nd=3):
    if v is None:
        return "undefined"
    if isinstance(v, float) and math.isnan(v):
        return "undefined"
    return f"{v:.{nd}f}"


def _ci(c, nd=3):
    return "undefined" if not c else f"[{c[0]:.{nd}f}, {c[1]:.{nd}f}]"


def write_report(r: Dict[str, Any], path: str) -> None:
    exp = r.get("experiment", "exp3")
    name, protocol, version = EXPERIMENTS[exp]
    L: List[str] = [f"# {name}: held-out results of the ConvergeLab {version} models", "",
                    f"Protocol: `{protocol}` (committed before any {name.lower()} run). "
                    f"Freeze check: **{r['freeze_check'] if isinstance(r['freeze_check'], str) else 'DIFFERENT'}**. "
                    f"Intervals: cluster bootstrap over the {name.lower()} base-model groups "
                    f"({r['n_boot']} resamples). A model is called better than a baseline only when the 95 % interval "
                    "of the paired difference excludes zero.", "",
                    "These are results on generated benchmark models (two families, CalculiX 2.21); "
                    "they are **not** results on any industrial model or data.", ""]
    tb = r["test_baselines"]
    L += [f"Test set: {tb['cases']} cases; as-submitted runs converged: {tb['baseline_converged']}; "
          f"verification states of the as-submitted runs: {tb['baseline_states']}.", ""]
    titles = {"preflight_risk": "Pre-flight risk (deck only)", "early_warning": "Early warning (running job)",
              "action_success": "Action success", "recoverability": "Recoverability"}
    for task, title in titles.items():
        t = r[task]
        L += [f"## {title}", "", f"{t['n_rows']} rows, {t['n_groups']} groups, prevalence {_f(t['prevalence'])}; "
              f"rows with inputs outside the training range: {t['rows_with_inputs_outside_training_range']}.", "",
              "| model | Brier | log loss | AUC | ECE |", "|---|---|---|---|---|"]
        for n, s in t["metrics"].items():
            L.append(f"| {n} | {_f(s['brier'])} | {_f(s['log_loss'])} | {_f(s['auc'])} | {_f(s['ece'])} |")
        L += ["", "| paired difference (model - baseline) | point | 95 % interval | claim |", "|---|---|---|---|"]
        for b, d in t["paired_vs_baselines"].items():
            for k, lab in (("brier_diff_model_minus_baseline", "Brier"), ("auc_diff_model_minus_baseline", "AUC")):
                x = d[k]
                L.append(f"| {lab} vs {b} | {_f(x['point'])} | {_ci(x['ci95'])} | {x['claim']} |")
        L += [""]
        if task == "early_warning":
            op = t["operating_point"]
            m, c = op["model"], op["cutback_rule"]
            L += ["**At the frozen operating points** (threshold chosen on training data for at most 5 % false alarms):",
                  "", "| rule | failing runs flagged before their end | iterations of failing runs saved | "
                  "converging runs flagged (false alarms) |", "|---|---|---|---|",
                  f"| early_warning (score >= {m['threshold']:.4f}) | {m['failing_runs_flagged']} / {m['failing_runs']}"
                  f" ({_f(m['failing_flagged_fraction'], 2)}, {_ci(m['failing_flagged_fraction_ci95'], 2)}) | "
                  f"{_f(m['iterations_saved_fraction'], 2)} {_ci(m['iterations_saved_fraction_ci95'], 2)} | "
                  f"{m['false_alarms']} / {m['converging_runs']} ({_f(m['false_alarm_fraction'], 3)}, "
                  f"{_ci(m['false_alarm_fraction_ci95'], 3)}) |",
                  f"| cut-backs so far >= {math.ceil(c['threshold_cutbacks'])} | {c['failing_runs_flagged']} / "
                  f"{c['failing_runs']} ({_f(c['failing_flagged_fraction'], 2)}) | "
                  f"{_f(c['iterations_saved_fraction'], 2)} | {c['false_alarms']} / {c['converging_runs']} "
                  f"({_f(c['false_alarm_fraction'], 3)}) |", ""]
            L += ["| paired difference (model - cut-back rule) | point | 95 % interval |", "|---|---|---|"]
            for k, v in op["paired_model_minus_cutback_rule"].items():
                L.append(f"| {k} | {_f(v['point'], 3)} | {_ci(v['ci95'], 3)} |")
            L += [""]
    p = r["policies"]
    L += ["## Recovery policies", "", f"{p['n_recovery_cases']} recovery cases in {p['n_groups']} groups. "
          f"Policy D parameters (frozen): beta={p['d_parameters']['beta']:g}, p_stop={p['d_parameters']['p_stop']:g}. "
          f"Policy C was refitted on the training datasets "
          f"({', '.join(r.get('train_datasets') or ['exp1', 'exp2'])}; selected {p['c_selection']['selected']}).", "",
          "| policy | verified recoveries | total CPU-s | CPU-s per verified recovery | attempts (mean) |",
          "|---|---|---|---|---|"]
    for k, s in p["summary"].items():
        if "n_cases" in s:
            L.append(f"| {k} | {s['verified_recoveries']} / {s['n_cases']} | {s['total_cost_s']:.0f} | "
                     f"{_f(s['cost_per_verified_recovery_s'], 1)} | {_f(s['mean_attempts'], 2)} |")
        else:
            L.append(f"| {k} | {s['verified_recoveries']:.1f} (mean) | {s['total_cost_s']:.0f} | | |")
    L += ["", "| paired difference | verified (point, 95 %) | claim | total CPU-s (point, 95 %) | claim |",
          "|---|---|---|---|---|"]
    for k, d in p["paired"].items():
        v, c = d["verified_count_diff"], d["total_cost_diff_s"]
        L.append(f"| {k} | {v[0]:+.0f} [{v[1]:+.0f}, {v[2]:+.0f}] | {d['verified_claim']} | "
                 f"{c[0]:+.0f} [{c[1]:+.0f}, {c[2]:+.0f}] | {d['cost_claim']} |")
    L += ["", "Verified recoveries by as-submitted numerical setting (A / D / oracle):", "",
          "| setting | cases | A | D | oracle |", "|---|---|---|---|---|"]
    labs = sorted(set(p["by_numerics"]["A_fixed_sequence"]))
    for lab in labs:
        a = p["by_numerics"]["A_fixed_sequence"][lab]
        d = p["by_numerics"]["D_learned"].get(lab, {})
        o = p["by_numerics"]["oracle_upper_bound"].get(lab, {})
        L.append(f"| {lab} | {a.get('n', 0)} | {a.get('verified', 0)} | {d.get('verified', 0)} | "
                 f"{o.get('verified', 0)} |")
    L += [""]
    with open(path, "w") as fh:
        fh.write("\n".join(L))


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Held-out evaluation of the frozen models")
    ap.add_argument("--test", default="datasets/exp3")
    ap.add_argument("--train", nargs="+", default=["datasets/exp1", "datasets/exp2"])
    ap.add_argument("--out", default="results/exp3")
    a = ap.parse_args(argv)
    r = run_holdout(a.test, a.train, a.out)
    print(open(os.path.join(a.out, "holdout_report.md")).read())
    return 0 if r else 1


if __name__ == "__main__":
    raise SystemExit(main())
