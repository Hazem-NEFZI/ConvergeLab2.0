"""Train, select, calibrate and export the predictive models (needs scikit-learn).

Procedure (fixed in ``docs/experiment3_protocol.md``, section 5):

* candidates: L2 logistic regression (C in {0.03, 0.3, 3}) and gradient-boosted
  trees (depth {2, 3} x {150, 400} trees, learning rate 0.05, subsample 0.8,
  at least 5 samples per leaf);
* missing values: training median + a missing flag per feature with missing values
  (fitted inside each fold for the cross-validation);
* selection: grouped 4-fold cross-validation over base-model groups, out-of-fold
  log loss; refit of the selected configuration on all training rows; Platt
  calibration on its out-of-fold scores;
* export to JSON (:mod:`convergelab.predict.models`); the JSON evaluation must
  reproduce scikit-learn's scores on every training row (difference < 1e-9),
  otherwise training fails.

Policy D's two parameters are chosen by grouped cross-validation over the
training groups, with its action model refitted without the validation groups.
"""
from __future__ import annotations

import json
import math
import os
import statistics
import time
from collections import defaultdict
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ..actions import NUMERICAL_ACTIONS
from . import metrics
from .dataset import DECK_COLS, SIG_COLS, WATCH_COLS, fnum, load_case_data, read_csv
from .models import FORMAT, Model, action_inputs, sigmoid

SEED = 20261205
K_FOLDS = 4
LOGISTIC_C = (0.03, 0.3, 3.0)
GBT_GRID = tuple({"max_depth": d, "n_estimators": n} for d in (2, 3) for n in (150, 400))
FALSE_ALARM_RATE = 0.05
D_GRID = tuple({"beta": b, "p_stop": p} for b in (0.0, 1.0) for p in (0.0, 0.03, 0.1))
ACTIONS = tuple(NUMERICAL_ACTIONS)
ACTION_COLS = tuple(f"a_{a}" for a in ACTIONS)
SETTINGS_COLS = tuple(f"d_{n}" for n in (
    "direct", "init_inc_frac", "log10_init_inc_frac", "min_inc_explicit", "log10_min_inc_frac",
    "log10_max_inc_frac", "log10_inc_limit", "log10_inc_capacity", "cutback_room", "ti_max_iterations",
    "ti_max_cutbacks", "ti_I0", "ti_IR", "line_search_controls", "solver_iterative"))

LABELS = {
    "preflight_risk": "risk that the as-submitted run does not converge (from the input deck only)",
    "early_warning": "risk that a running job ends without convergence (from its .sta/.cvg logs so far)",
    "action_success": "score that a numerical recovery action gives a verified result within the per-attempt limit",
    "recoverability": "score that at least one numerical recovery action gives a verified result",
}


def _require_sklearn():
    try:
        import numpy  # noqa: F401
        import sklearn  # noqa: F401
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("training needs scikit-learn: pip install 'convergelab[train]'") from exc


# ---------------------------------------------------------------------------- task tables
class Table:
    """Rows (dicts of inputs), labels, groups, weights and the family of every group."""

    def __init__(self, rows, y, groups, weights, family_of_group, ids):
        self.rows, self.y, self.groups, self.w = rows, y, groups, weights
        self.family_of_group, self.ids = family_of_group, ids

    def subset(self, idx: Sequence[int]) -> "Table":
        return Table([self.rows[i] for i in idx], [self.y[i] for i in idx], [self.groups[i] for i in idx],
                     [self.w[i] for i in idx], self.family_of_group, [self.ids[i] for i in idx])


def _num_row(r: Dict[str, str], cols: Sequence[str]) -> Dict[str, Any]:
    return {c: fnum(r.get(c)) for c in cols}


def load_task(task: str, dirs: Sequence[str]) -> Table:
    cases = [r for d in dirs for r in read_csv(os.path.join(d, "cases.csv"))]
    by_id = {r["case_id"]: r for r in cases}
    fam = {r["group_id"]: r["family"] for r in cases}
    rows, y, g, w, ids = [], [], [], [], []
    if task == "preflight_risk":
        for r in cases:
            x = _num_row(r, DECK_COLS)
            x["rule_count"] = fnum(r["rule_count"])
            rows.append(x), y.append(int(r["y_not_converged"])), g.append(r["group_id"]), w.append(1.0)
            ids.append(r["case_id"])
    elif task == "recoverability":
        for r in cases:
            if r["needs_recovery"] != "1" or r["y_recoverable"] == "":
                continue
            x = _num_row(r, SIG_COLS + DECK_COLS)
            x["b_category"] = r["b_category"]
            rows.append(x), y.append(int(r["y_recoverable"])), g.append(r["group_id"]), w.append(1.0)
            ids.append(r["case_id"])
    elif task == "action_success":
        for d in dirs:
            for a in read_csv(os.path.join(d, "actions.csv")):
                c = by_id[a["case_id"]]
                x = _num_row(c, SIG_COLS + DECK_COLS)
                x.update(action_inputs(a["action"], list(ACTIONS)))
                rows.append(x), y.append(int(a["y_success"])), g.append(a["group_id"]), w.append(1.0)
                ids.append(f"{a['case_id']}:{a['action']}")
    elif task == "early_warning":
        for d in dirs:
            for r in read_csv(os.path.join(d, "watch.csv")):
                x = _num_row(r, WATCH_COLS)
                x.update(run=r["run"], checkpoint=int(r["checkpoint"]), n_total=int(r["n_iterations_total"]))
                rows.append(x), y.append(int(r["y_not_converged"])), g.append(r["group_id"])
                w.append(float(r["weight"])), ids.append(f"{r['run']}@{r['checkpoint']}")
    else:
        raise ValueError(task)
    return Table(rows, y, g, w, fam, ids)


INPUTS = {
    "preflight_risk": tuple(DECK_COLS),
    "settings_only": SETTINGS_COLS,
    "early_warning": tuple(WATCH_COLS),
    "action_success": tuple(SIG_COLS) + tuple(DECK_COLS) + ACTION_COLS,
    "recoverability": tuple(SIG_COLS) + tuple(DECK_COLS),
}


# ---------------------------------------------------------------------------- folds
def folds(t: Table, k: int = K_FOLDS, seed: int = SEED) -> List[List[int]]:
    """Row indices of k test folds; base-model groups never span two folds (family-balanced)."""
    from ..experiments.evaluate import grouped_folds
    gbf: Dict[str, List[str]] = defaultdict(list)
    for gid in sorted(set(t.groups)):
        gbf[t.family_of_group[gid]].append(gid)
    out = []
    for fg in grouped_folds(gbf, k, seed):
        s = set(fg)
        out.append([i for i, gid in enumerate(t.groups) if gid in s])
    return out


# ---------------------------------------------------------------------------- fitting
def _matrix(rows, inputs):
    import numpy as np
    return np.array([[math.nan if r.get(c) is None else float(r[c]) for c in inputs] for r in rows], dtype=float)


def _prep(X, inputs):
    import numpy as np
    med, flags, rng = {}, [], {}
    for j, c in enumerate(inputs):
        col = X[:, j]
        ok = col[~np.isnan(col)]
        med[c] = float(np.median(ok)) if ok.size else 0.0
        if ok.size < col.size:
            flags.append(c)
        if ok.size:
            rng[c] = [float(ok.min()), float(ok.max())]
    return {"impute": med, "missing_flags": flags, "range": rng}


def _expand(X, inputs, prep):
    import numpy as np
    Xi = X.copy()
    for j, c in enumerate(inputs):
        m = np.isnan(Xi[:, j])
        Xi[m, j] = prep["impute"][c]
    extra = [np.isnan(X[:, inputs.index(c)]).astype(float)[:, None] for c in prep["missing_flags"]]
    return np.hstack([Xi] + extra) if extra else Xi


# Logistic models (2.1): an input whose training values span less than CONST_TOL x max(1, |median|) gets a zero
# coefficient, and standardized inputs are clipped to [-CLIP_Z, CLIP_Z] in training and scoring.  Without the first,
# a constant input with floating-point spread (std 1e-13) kept a 1e-13 scale and new decks drove it to 1e12
# standard deviations (experiment 3, results/exp3/NOTES.md).  Fixed in docs/experiment4_protocol.md before training.
CONST_TOL = 1e-9
CLIP_Z = 5.0


def _standardize(Xe, mu, sd, clip):
    import numpy as np
    Z = (Xe - mu) / sd
    return np.clip(Z, -clip, clip) if clip is not None else Z


class Fitted:
    """A fitted candidate: preprocessing + scikit-learn estimator; raw() gives log-odds."""

    def __init__(self, cand, inputs, prep, est, scale=None, clip=None):
        self.cand, self.inputs, self.prep, self.est, self.scale, self.clip = cand, inputs, prep, est, scale, clip

    def raw(self, X):
        Xe = _expand(X, list(self.inputs), self.prep)
        if self.scale is not None:
            Xe = _standardize(Xe, self.scale[0], self.scale[1], self.clip)
        return self.est.decision_function(Xe)


def constant_columns(Xe):
    """Columns whose values span less than CONST_TOL x max(1, |median|) (no information in this training set)."""
    import numpy as np
    span = Xe.max(axis=0) - Xe.min(axis=0)
    return span <= CONST_TOL * np.maximum(1.0, np.abs(np.median(Xe, axis=0)))


def fit_candidate(cand: Dict[str, Any], X, y, w, inputs, seed: int = SEED) -> Fitted:
    import numpy as np
    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    prep = _prep(X, list(inputs))
    Xe = _expand(X, list(inputs), prep)
    if cand["kind"] == "logistic":
        const = constant_columns(Xe)
        mu = Xe.mean(axis=0)
        sd = Xe.std(axis=0)
        sd[(sd == 0) | const] = 1.0
        Z = _standardize(Xe, mu, sd, CLIP_Z)
        Z[:, const] = 0.0
        est = LogisticRegression(C=cand["C"], max_iter=20000, tol=1e-10)
        est.fit(Z, y, sample_weight=w)
        est.coef_[0, const] = 0.0  # already ~0 (all-zero column); exactly 0 so that new values cannot matter
        return Fitted(cand, inputs, prep, est, (mu, sd), CLIP_Z)
    est = GradientBoostingClassifier(n_estimators=cand["n_estimators"], max_depth=cand["max_depth"],
                                     learning_rate=0.05, subsample=0.8, min_samples_leaf=5, random_state=seed)
    est.fit(Xe, np.asarray(y), sample_weight=np.asarray(w))
    return Fitted(cand, inputs, prep, est)


def candidates(logistic_only: bool = False) -> List[Dict[str, Any]]:
    out = [{"kind": "logistic", "C": c} for c in LOGISTIC_C]
    if not logistic_only:
        out += [{"kind": "gbt", **g} for g in GBT_GRID]
    return out


def _label(c: Dict[str, Any]) -> str:
    return f"logistic C={c['C']:g}" if c["kind"] == "logistic" else \
        f"gbt depth={c['max_depth']} trees={c['n_estimators']}"


def oof_raw(t: Table, inputs, cand, fold_idx: List[List[int]], seed: int = SEED):
    import numpy as np
    X = _matrix(t.rows, list(inputs))
    y = np.asarray(t.y)
    w = np.asarray(t.w)
    out = np.full(len(t.y), np.nan)
    for test in fold_idx:
        tr = np.setdiff1d(np.arange(len(t.y)), test)
        f = fit_candidate(cand, X[tr], y[tr], w[tr], inputs, seed)
        out[test] = f.raw(X[test])
    return out


def platt(raw, y, w) -> Dict[str, float]:
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    lr = LogisticRegression(C=1e10, max_iter=20000, tol=1e-12)
    lr.fit(np.asarray(raw).reshape(-1, 1), np.asarray(y), sample_weight=np.asarray(w))
    return {"a": float(lr.coef_[0, 0]), "b": float(lr.intercept_[0])}


def export(name: str, f: Fitted, calibration: Dict[str, float], card: Dict[str, Any]) -> Dict[str, Any]:
    import numpy as np
    doc: Dict[str, Any] = {"format": FORMAT, "name": name, "kind": f.cand["kind"], "inputs": list(f.inputs),
                           "impute": f.prep["impute"], "missing_flags": f.prep["missing_flags"],
                           "range": f.prep["range"], "calibration": calibration, "card": card}
    if f.cand["kind"] == "logistic":
        doc.update(scale={"mean": f.scale[0].tolist(), "std": f.scale[1].tolist()},
                   coef=f.est.coef_[0].tolist(), intercept=float(f.est.intercept_[0]))
        if f.clip is not None:
            doc["clip_z"] = float(f.clip)
        return doc
    est = f.est
    trees = []
    lr = float(est.learning_rate)
    for t in est.estimators_[:, 0]:
        tr = t.tree_
        left, right = tr.children_left.tolist(), tr.children_right.tolist()
        val = tr.value[:, 0, 0].astype(float).tolist()
        wn = tr.weighted_n_node_samples.tolist()

        def fill(n):  # internal node value = weighted mean of its leaves (for path attribution)
            if left[n] == -1:
                return val[n], wn[n]
            a, wa = fill(left[n])
            b, wb = fill(right[n])
            val[n] = (a * wa + b * wb) / (wa + wb) if wa + wb > 0 else 0.5 * (a + b)
            return val[n], wa + wb
        fill(0)
        trees.append({"left": left, "right": right, "feature": [int(v) for v in tr.feature.tolist()],
                      "threshold": [float(v) for v in tr.threshold.tolist()], "value": val})
    Xe1 = np.zeros((1, len(f.inputs) + len(f.prep["missing_flags"])))
    init = float(est.decision_function(Xe1)[0] - lr * sum(t.predict(Xe1.astype(np.float32))[0]
                                                         for t in est.estimators_[:, 0]))
    doc.update(init_raw=init, learning_rate=lr, trees=trees)
    return doc


def check_export(doc: Dict[str, Any], f: Fitted, rows: List[Dict[str, Any]]) -> float:
    """Largest |JSON score - scikit-learn score| over ``rows``; training fails above 1e-9."""
    m = Model(doc)
    X = _matrix(rows, list(f.inputs))
    ref = f.raw(X)
    diff = max(abs(m.raw(r) - float(v)) for r, v in zip(rows, ref))
    if not diff < 1e-9:
        raise AssertionError(f"exported model {doc['name']} differs from scikit-learn by {diff:g}")
    return diff


def select_fit_export(name: str, t: Table, inputs, cand_list, seed: int = SEED,
                      fold_idx: Optional[List[List[int]]] = None) -> Tuple[Dict[str, Any], Dict[str, Any], Any]:
    """Grouped-CV selection -> refit -> Platt -> JSON (checked). Returns (model doc, report, oof calibrated)."""
    import numpy as np
    fold_idx = fold_idx or folds(t, seed=seed)
    y, w = t.y, t.w
    table, raws = [], {}
    for c in cand_list:
        r = oof_raw(t, inputs, c, fold_idx, seed)
        raws[_label(c)] = r
        p = [sigmoid(v) for v in r]
        s = metrics.summary(y, p, w)
        table.append({"candidate": _label(c), "config": c, "oof_log_loss": s["log_loss"], "oof_brier": s["brier"],
                      "oof_auc": s["auc"]})
    best = sorted(table, key=lambda r: (r["oof_log_loss"], r["candidate"]))[0]
    cand = best["config"]
    X = _matrix(t.rows, list(inputs))
    f = fit_candidate(cand, X, np.asarray(y), np.asarray(w), inputs, seed)
    cal = platt(raws[best["candidate"]], y, w)
    oof_cal = [sigmoid(cal["a"] * v + cal["b"]) for v in raws[best["candidate"]]]
    report = {"n_rows": len(y), "n_groups": len(set(t.groups)), "groups": sorted(set(t.groups)),
              "prevalence": sum(a * b for a, b in zip(y, w)) / sum(w), "candidates": table,
              "selected": best["candidate"], "calibration": cal,
              "oof_selected_uncalibrated": metrics.summary(y, [sigmoid(v) for v in raws[best["candidate"]]], w),
              "oof_selected_calibrated_in_sample": metrics.summary(y, oof_cal, w)}
    card = {"label": LABELS.get(name, name), "selected": best["candidate"], "n_training_rows": len(y),
            "n_training_groups": len(set(t.groups)), "training_prevalence": report["prevalence"]}
    doc = export(name, f, cal, card)
    report["export_max_abs_diff"] = check_export(doc, f, t.rows)
    if cand["kind"] == "gbt":
        imp = sorted(zip(list(inputs) + [f"{c}__missing" for c in f.prep["missing_flags"]],
                         f.est.feature_importances_.tolist()), key=lambda kv: -kv[1])
        report["impurity_importance_top10"] = [[k, round(v, 4)] for k, v in imp[:10]]
    else:
        cols = list(inputs) + [f"{c}__missing" for c in f.prep["missing_flags"]]
        coefs = sorted(zip(cols, f.est.coef_[0].tolist()), key=lambda kv: -abs(kv[1]))
        report["standardized_coefficients_top10"] = [[k, round(v, 4)] for k, v in coefs[:10]]
    return doc, report, oof_cal


def constant_doc(name: str, p: float, card: Dict[str, Any]) -> Dict[str, Any]:
    return {"format": FORMAT, "name": name, "kind": "constant", "p": p, "inputs": [], "card": card,
            "calibration": {"a": 1.0, "b": 0.0}}


def table_doc(name: str, key: str, t: Table, card: Dict[str, Any]) -> Dict[str, Any]:
    """Smoothed rate (s + 1/2) / (n + 1) per value of ``key``; the overall rate for unseen values."""
    agg: Dict[str, List[float]] = defaultdict(lambda: [0.0, 0.0])
    for r, yy, ww in zip(t.rows, t.y, t.w):
        agg[str(r[key])][0] += ww * yy
        agg[str(r[key])][1] += ww
    tot_s, tot_n = sum(v[0] for v in agg.values()), sum(v[1] for v in agg.values())
    return {"format": FORMAT, "name": name, "kind": "table", "key": key, "inputs": [],
            "table": {k: (s + 0.5) / (n + 1.0) for k, (s, n) in sorted(agg.items())},
            "default": (tot_s + 0.5) / (tot_n + 1.0), "card": card, "calibration": {"a": 1.0, "b": 0.0}}


def oof_simple(t: Table, fold_idx, make: Callable[[Table], Dict[str, Any]]) -> List[float]:
    out = [math.nan] * len(t.y)
    for test in fold_idx:
        ts = set(test)
        tr = [i for i in range(len(t.y)) if i not in ts]
        m = Model(make(t.subset(tr)))
        for i in test:
            out[i] = m.predict(t.rows[i])
    return out


def one_feature_logistic(name: str, feature: str, t: Table, card: Dict[str, Any]) -> Tuple[Dict[str, Any], Any]:
    """Platt-style 1-input logistic model (baselines that turn a count into a probability)."""
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    X = _matrix(t.rows, [feature])
    X[np.isnan(X)] = 0.0
    lr = LogisticRegression(C=1e10, max_iter=20000, tol=1e-12).fit(X, np.asarray(t.y), sample_weight=np.asarray(t.w))
    doc = {"format": FORMAT, "name": name, "kind": "logistic", "inputs": [feature], "impute": {feature: 0.0},
           "missing_flags": [], "range": {}, "scale": {"mean": [0.0], "std": [1.0]},
           "coef": [float(lr.coef_[0, 0])], "intercept": float(lr.intercept_[0]),
           "calibration": {"a": 1.0, "b": 0.0}, "card": card}
    return doc, lr


# ---------------------------------------------------------------------------- early-warning operating point
def run_level(t: Table, p: Sequence[float]) -> Dict[str, Dict[str, Any]]:
    runs: Dict[str, Dict[str, Any]] = {}
    for r, yy, pp in zip(t.rows, t.y, p):
        d = runs.setdefault(r["run"], {"y": yy, "n_total": r["n_total"], "cp": [], "group": None})
        d["cp"].append((r["checkpoint"], pp))
    for d in runs.values():
        d["cp"].sort()
    return runs


def alarm_threshold(runs: Dict[str, Dict[str, Any]], rate: float = FALSE_ALARM_RATE) -> float:
    """Smallest threshold with at most ``rate`` of converging runs flagged at any checkpoint."""
    mx = sorted((max(p for _k, p in d["cp"]) for d in runs.values() if not d["y"]), reverse=True)
    if not mx:
        return 0.5
    allowed = int(math.floor(rate * len(mx)))
    return math.nextafter(mx[allowed] if allowed < len(mx) else mx[-1], math.inf)


def alarm_stats(runs: Dict[str, Dict[str, Any]], tau: float) -> Dict[str, Any]:
    fail = [d for d in runs.values() if d["y"]]
    ok = [d for d in runs.values() if not d["y"]]
    flagged, saved, total = 0, 0, 0
    for d in fail:
        total += d["n_total"]
        hit = next((k for k, p in d["cp"] if p >= tau), None)
        if hit is not None:
            flagged += 1
            saved += d["n_total"] - hit
    fa = sum(1 for d in ok if any(p >= tau for _k, p in d["cp"]))
    return {"threshold": tau, "failing_runs": len(fail), "failing_runs_flagged": flagged,
            "failing_flagged_fraction": flagged / len(fail) if fail else None,
            "iterations_saved_fraction": saved / total if total else None,
            "converging_runs": len(ok), "false_alarms": fa, "false_alarm_fraction": fa / len(ok) if ok else None}


# ---------------------------------------------------------------------------- policy D
def action_costs(case_data, ids) -> Dict[str, float]:
    out = {}
    for a in ACTIONS:
        cs = [case_data[c].matrix[a].cost_s for c in ids if a in case_data[c].matrix]
        out[a] = statistics.median(cs) if cs else None
    return out


def case_features(case_data) -> Dict[str, Dict[str, Any]]:
    return {cid: _num_row(cd.row, SIG_COLS + DECK_COLS) for cid, cd in case_data.items()}


def select_policy_d(dirs: Sequence[str], action_cfg: Dict[str, Any], seed: int = SEED) -> Dict[str, Any]:
    import numpy as np
    from ..experiments.evaluate import grouped_folds, load_budget, recovery_cases, score, simulate
    from ..policies.learned import LearnedPolicy
    budget = load_budget()
    cdata = load_case_data(dirs)
    rec = recovery_cases(cdata)
    feats = case_features(cdata)
    at = load_task("action_success", dirs)
    gbf: Dict[str, List[str]] = defaultdict(list)
    for c in rec:
        g = cdata[c].info.group_id
        if g not in gbf[cdata[c].info.family]:
            gbf[cdata[c].info.family].append(g)
    tot = {i: [0, 0.0] for i in range(len(D_GRID))}
    for fg in grouped_folds(gbf, K_FOLDS, seed + 1):
        s = set(fg)
        val = [c for c in rec if cdata[c].info.group_id in s]
        tr_ids = [c for c in rec if cdata[c].info.group_id not in s]
        idx = [i for i, gid in enumerate(at.groups) if gid not in s]
        sub = at.subset(idx)
        X = _matrix(sub.rows, list(INPUTS["action_success"]))
        f = fit_candidate(action_cfg, X, np.asarray(sub.y), np.asarray(sub.w), INPUTS["action_success"], seed)
        raw = oof_raw(sub, INPUTS["action_success"], action_cfg, folds(sub, seed=seed), seed)
        doc = export("action_success", f, platt(raw, sub.y, sub.w), {})
        m = Model(doc)
        costs = action_costs(cdata, tr_ids)
        for i, hp in enumerate(D_GRID):
            v, c = score(simulate(cdata, val, lambda: LearnedPolicy(m, feats, costs, **hp), budget))
            tot[i][0] += v
            tot[i][1] += c
    table = [{**hp, "inner_verified": tot[i][0], "inner_cost_s": round(tot[i][1], 3)} for i, hp in enumerate(D_GRID)]
    best = sorted(table, key=lambda r: (-r["inner_verified"], r["inner_cost_s"], r["p_stop"], r["beta"]))[0]
    return {"beta": best["beta"], "p_stop": best["p_stop"], "inner_table": table,
            "action_costs": action_costs(cdata, rec), "n_recovery_cases": len(rec)}


# ---------------------------------------------------------------------------- everything
def train_all(dirs: Sequence[str], out_dir: str, seed: int = SEED, log: Callable[[str], None] = print
              ) -> Dict[str, Any]:
    _require_sklearn()
    import sklearn
    os.makedirs(out_dir, exist_ok=True)
    t0 = time.time()
    rep: Dict[str, Any] = {"datasets": [os.path.basename(os.path.normpath(d)) for d in dirs], "seed": seed,
                           "sklearn_version": sklearn.__version__, "tasks": {}}
    docs: Dict[str, Dict[str, Any]] = {}

    def done(name, doc, r):
        docs[name] = doc
        rep["tasks"][name] = r
        log(f"  {name}: {r.get('selected', doc['kind'])}  oof log loss "
            f"{r['oof_selected_uncalibrated']['log_loss']:.3f}  AUC {r['oof_selected_uncalibrated']['auc'] or 0:.3f}"
            if "oof_selected_uncalibrated" in r else f"  {name}: {doc['kind']}")

    # 1. pre-flight risk + baselines
    t = load_task("preflight_risk", dirs)
    fi = folds(t, seed=seed)
    log(f"preflight_risk: {len(t.y)} cases, {len(set(t.groups))} groups")
    doc, r, oof = select_fit_export("preflight_risk", t, INPUTS["preflight_risk"], candidates(), seed, fi)
    done("preflight_risk", doc, r)
    doc, r, _ = select_fit_export("baseline_preflight_settings_only", t, INPUTS["settings_only"], candidates(True),
                                  seed, fi)
    doc["card"]["label"] = "baseline: logistic regression on the increment settings alone"
    done("baseline_preflight_settings_only", doc, r)
    rc_doc, _ = one_feature_logistic("baseline_preflight_rule_count", "rule_count", t,
                                     {"label": "baseline: number of pre-flight rule errors and warnings"})
    rc_oof = oof_simple(t, fi, lambda s: one_feature_logistic("x", "rule_count", s, {})[0])
    docs["baseline_preflight_rule_count"] = rc_doc
    rep["tasks"]["baseline_preflight_rule_count"] = {"oof": metrics.summary(t.y, rc_oof, t.w)}
    prev = lambda s: constant_doc("x", (sum(a * b for a, b in zip(s.y, s.w)) + 0.5) / (sum(s.w) + 1.0), {})  # noqa
    docs["baseline_preflight_prevalence"] = {**prev(t), "name": "baseline_preflight_prevalence",
                                             "card": {"label": "baseline: training prevalence"}}
    rep["tasks"]["baseline_preflight_prevalence"] = {"oof": metrics.summary(t.y, oof_simple(t, fi, prev), t.w)}

    # 2. early warning + operating threshold + cut-back baseline
    t = load_task("early_warning", dirs)
    fi = folds(t, seed=seed)
    log(f"early_warning: {len(t.y)} checkpoints of {len({r['run'] for r in t.rows})} runs")
    doc, r, oof = select_fit_export("early_warning", t, INPUTS["early_warning"], candidates(), seed, fi)
    runs = run_level(t, oof)
    tau = alarm_threshold(runs)
    r["operating_point_oof"] = alarm_stats(runs, tau)
    doc["operating_threshold"] = tau
    doc["card"]["operating_threshold"] = tau
    doc["card"]["operating_rule"] = (f"alarm when the score reaches {tau:.4f}: the smallest threshold at which at most "
                                     f"{FALSE_ALARM_RATE:.0%} of converging training runs (out-of-fold) were flagged")
    done("early_warning", doc, r)
    cb_doc, _ = one_feature_logistic("baseline_watch_cutbacks", "w_cutbacks", t,
                                     {"label": "baseline: number of cut-backs so far"})
    cb_runs = run_level(t, [r_["w_cutbacks"] or 0.0 for r_ in t.rows])
    n_cb = alarm_threshold(cb_runs)
    cb_doc["operating_threshold_cutbacks"] = n_cb
    cb_oof = oof_simple(t, fi, lambda s: one_feature_logistic("x", "w_cutbacks", s, {})[0])
    docs["baseline_watch_cutbacks"] = cb_doc
    rep["tasks"]["baseline_watch_cutbacks"] = {"oof": metrics.summary(t.y, cb_oof, t.w),
                                               "operating_point_train": alarm_stats(cb_runs, n_cb)}
    docs["baseline_watch_prevalence"] = {**prev(t), "name": "baseline_watch_prevalence",
                                         "card": {"label": "baseline: training prevalence"}}
    rep["tasks"]["baseline_watch_prevalence"] = {"oof": metrics.summary(t.y, oof_simple(t, fi, prev), t.w)}

    # 3. action success + per-action prior
    t = load_task("action_success", dirs)
    fi = folds(t, seed=seed)
    log(f"action_success: {len(t.y)} (case, action) runs")
    doc, r, _ = select_fit_export("action_success", t, INPUTS["action_success"], candidates(), seed, fi)
    done("action_success", doc, r)
    action_cfg = next(c["config"] for c in r["candidates"] if c["candidate"] == r["selected"])
    mk = lambda s: table_doc("x", "action", s, {})  # noqa: E731
    docs["baseline_action_prior"] = {**mk(t), "name": "baseline_action_prior",
                                     "card": {"label": "baseline: per-action success rate in training"}}
    rep["tasks"]["baseline_action_prior"] = {"oof": metrics.summary(t.y, oof_simple(t, fi, mk), t.w)}

    # 4. recoverability + per-category rate
    t = load_task("recoverability", dirs)
    fi = folds(t, seed=seed)
    log(f"recoverability: {len(t.y)} recovery cases")
    doc, r, _ = select_fit_export("recoverability", t, INPUTS["recoverability"], candidates(), seed, fi)
    done("recoverability", doc, r)
    mk = lambda s: table_doc("x", "b_category", s, {})  # noqa: E731
    docs["baseline_recoverability_category"] = {**mk(t), "name": "baseline_recoverability_category",
                                                "card": {"label": "baseline: recoverable rate per failure category"}}
    rep["tasks"]["baseline_recoverability_category"] = {"oof": metrics.summary(t.y, oof_simple(t, fi, mk), t.w)}
    docs["baseline_recoverability_prevalence"] = {**prev(t), "name": "baseline_recoverability_prevalence",
                                                  "card": {"label": "baseline: training prevalence"}}
    rep["tasks"]["baseline_recoverability_prevalence"] = {"oof": metrics.summary(t.y, oof_simple(t, fi, prev), t.w)}

    # 5. policy D
    log("policy D: inner grouped cross-validation")
    pd = select_policy_d(dirs, action_cfg, seed)
    from ..policies.learned import POLICY_FORMAT
    policy_doc = {"format": POLICY_FORMAT, "name": "policy_d", "model": "action_success", "beta": pd["beta"],
                  "p_stop": pd["p_stop"], "actions": list(ACTIONS), "action_costs": pd["action_costs"],
                  "selection": pd["inner_table"]}
    rep["policy_d"] = pd
    log(f"  policy D: beta={pd['beta']:g} p_stop={pd['p_stop']:g}")

    for name, d in docs.items():
        d["card"].setdefault("trained_on", rep["datasets"])
        with open(os.path.join(out_dir, f"{name}.json"), "w") as fh:
            json.dump(d, fh, sort_keys=True, separators=(",", ":"))
    with open(os.path.join(out_dir, "policy_d.json"), "w") as fh:
        json.dump(policy_doc, fh, indent=1, sort_keys=True)
    rep["seconds"] = round(time.time() - t0, 1)
    with open(os.path.join(out_dir, "training_report.json"), "w") as fh:
        json.dump(rep, fh, indent=1, sort_keys=True, default=str)
    log(f"models written to {out_dir} ({rep['seconds']} s)")
    return rep
