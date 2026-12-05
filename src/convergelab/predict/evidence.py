"""Held-out evidence for the shipped models (what the app and the CLI say about each score).

``data/holdout_summary.json`` condenses the ``holdout_results.json`` of every held-out
experiment (``results/exp3``, ``results/exp4``).  An experiment counts as evidence for a
model bundle only if the model hashes it was run with (its freeze manifest) are the
hashes of that bundle, so evidence about an earlier version is never shown as evidence
about the current one.

Verdict per model, on the protocol's primary metric (Brier score) and its claim rule:
``better`` when the 95 % interval of the paired difference excludes zero in the model's
favour against every baseline; ``worse`` when it does so against the model for any
baseline; otherwise ``not_shown``.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, List, Optional, Sequence

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUMMARY_PATH = os.path.join(PKG, "data", "holdout_summary.json")
FORMAT = "convergelab-holdout-summary/1"
MODELS = ("preflight_risk", "early_warning", "action_success", "recoverability")
TITLES = {"exp3": ("Experiment 3", "2.0"), "exp4": ("Experiment 4", "2.1")}
BASELINE_NAMES = {
    "baseline_preflight_prevalence": "the constant training failure rate",
    "baseline_preflight_rule_count": "the number of rules fired",
    "baseline_preflight_settings_only": "the numerical-settings-only model",
    "baseline_watch_prevalence": "the constant training failure rate",
    "baseline_watch_cutbacks": "the cut-back count",
    "baseline_action_prior": "the success rate of each action",
    "baseline_recoverability_prevalence": "the constant training recovery rate",
    "baseline_recoverability_category": "the recovery rate per failure category",
}


def _names(bs) -> str:
    n = [BASELINE_NAMES.get(b, b) for b in bs]
    return " and ".join(n) if len(n) <= 2 else ", ".join(n[:-1]) + " and " + n[-1]


def _metric(m: Dict[str, Any]) -> Dict[str, Any]:
    return {k: m.get(k) for k in ("n", "prevalence", "brier", "log_loss", "auc", "ece")}


def verdict(paired: Dict[str, Any], metrics: Dict[str, Any], name: str) -> Dict[str, str]:
    claims = {b: (v.get("brier_diff_model_minus_baseline") or {}).get("claim") for b, v in paired.items()}
    if not claims:
        return {"level": "not_shown", "text": "no baseline comparison available"}
    worse = [b for b, c in claims.items() if c == "baseline better"]
    if worse:
        return {"level": "worse", "text": "worse than " + _names(worse) + " (Brier score, 95 % interval)"}
    if all(c == "model better" for c in claims.values()):
        return {"level": "better", "text": "better than every baseline (Brier score, 95 % interval excludes zero)"}
    own = (metrics.get(name) or {}).get("brier")
    pt_worse = [b for b in claims if own is not None and (metrics.get(b) or {}).get("brier") is not None
                and own > metrics[b]["brier"]]
    text = "not shown better than " + _names(b for b, c in claims.items() if c != "model better")
    if pt_worse:
        text += "; its point estimate is worse than " + _names(pt_worse)
    return {"level": "not_shown", "text": text}


def summarize_experiment(results_path: str) -> Dict[str, Any]:
    r = json.load(open(results_path))
    exp = r.get("experiment", "exp3")
    title, version = TITLES.get(exp, (exp, "?"))
    out: Dict[str, Any] = {"id": exp, "title": title, "models_version": version, "protocol": r.get("protocol"),
                           "freeze_check": r["freeze_check"] if isinstance(r["freeze_check"], str) else "different",
                           "model_hashes": (r.get("frozen_manifest") or {}).get("models", {}),
                           "train_datasets": r.get("train_datasets") or ["exp1", "exp2"],
                           "n_cases": r["test_baselines"]["cases"], "models": {}}
    for name in MODELS:
        t = r.get(name)
        if not t:
            continue
        pv = t.get("paired_vs_baselines", {})
        out["models"][name] = {
            "n": t["n_rows"], "n_groups": t["n_groups"], "prevalence": t["prevalence"],
            "rows_outside_training_range": t.get("rows_with_inputs_outside_training_range"),
            **{k: v for k, v in _metric(t["metrics"][name]).items() if k not in ("n", "prevalence")},
            "baselines": {b: _metric(t["metrics"][b]) for b in t["metrics"] if b != name},
            "paired": {b: {"brier": v.get("brier_diff_model_minus_baseline"), "auc": v.get("auc_diff_model_minus_baseline")}
                       for b, v in pv.items()},
            "verdict": verdict(pv, t["metrics"], name)}
    ew = (r.get("early_warning") or {}).get("operating_point")
    if ew:
        out["early_warning_operating_point"] = ew
    p = r.get("policies")
    if p:
        out["policies"] = {"n_recovery_cases": p["n_recovery_cases"], "summary": p["summary"],
                           "paired": {k: {kk: v.get(kk) for kk in ("verified_count_diff", "total_cost_diff_s",
                                                                    "verified_claim", "cost_claim")}
                                      for k, v in p["paired"].items()},
                           "d_parameters": p.get("d_parameters")}
    return out


def write_summary(results_paths: Sequence[str], out: str = SUMMARY_PATH) -> Dict[str, Any]:
    doc = {"format": FORMAT, "experiments": [summarize_experiment(p) for p in results_paths]}
    with open(out, "w") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True, allow_nan=False)
    return doc


def load_summary(path: str = SUMMARY_PATH) -> Optional[Dict[str, Any]]:
    return json.load(open(path)) if os.path.exists(path) else None


def bundle_hashes(models_dir: str) -> Dict[str, str]:
    """SHA-256 of the bytes of each model file of a bundle (as the freeze manifest records them)."""
    out = {}
    for n in MODELS:
        p = os.path.join(models_dir, f"{n}.json")
        if os.path.exists(p):
            with open(p, "rb") as fh:
                out[f"{n}.json"] = hashlib.sha256(fh.read()).hexdigest()
    return out


def for_bundle(summary: Optional[Dict[str, Any]], model_hashes: Dict[str, str]) -> Dict[str, Any]:
    """Split the experiments into evidence about this bundle and about other versions.

    ``model_hashes``: the ``models`` entry of the bundle's FROZEN.json (file name -> SHA-256)."""
    cur: List[Dict[str, Any]] = []
    other: List[Dict[str, Any]] = []
    for e in (summary or {}).get("experiments", []):
        mh = e.get("model_hashes") or {}
        files = [f"{n}.json" for n in MODELS if f"{n}.json" in mh]
        same = bool(files) and all(model_hashes.get(f) == mh[f] for f in files)
        (cur if same else other).append(e)
    levels = {}
    for n in MODELS:
        ev = [(e["title"], e["models"][n]["verdict"]) for e in cur if n in e.get("models", {})]
        levels[n] = {**ev[-1][1], "experiment": ev[-1][0]} if ev else \
            {"level": "pending", "text": "no held-out test of this model version yet", "experiment": None}
    return {"current": cur, "other": other, "levels": levels}
