"""Predictive models stored as plain JSON, evaluated in pure Python.

No pickle and no compiled dependency at prediction time: a model file is data,
not code, so loading one cannot execute anything.  Training uses scikit-learn
(``pip install convergelab[train]``); :mod:`convergelab.predict.train` checks
that the JSON evaluation reproduces scikit-learn's scores on every training row.

Model kinds:

``logistic``  standardized L2 logistic regression;
``gbt``       gradient-boosted regression trees (log-loss), as scikit-learn's
              ``GradientBoostingClassifier``.  Inputs are rounded to float32
              before each split comparison, as scikit-learn does;
``constant``  one probability (training prevalence);
``table``     a probability per value of one input (e.g. per action), with a
              default for unseen values.

Every probability is passed through a two-parameter Platt calibration fitted on
out-of-fold training scores.  The result is a calibrated *model score*: it is
calibrated on the training distribution only and is not a guarantee for runs
unlike the training runs (see :meth:`Model.out_of_range`).
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
from typing import Any, Dict, List, Mapping, Optional

FORMAT = "convergelab-model/1"


def _f32(v: float) -> float:
    try:
        return struct.unpack("f", struct.pack("f", v))[0]
    except OverflowError:
        return math.copysign(math.inf, v)


def sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _val(x: Mapping[str, Any], name: str) -> Optional[float]:
    v = x.get(name)
    if v is None or v == "":
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


class Model:
    def __init__(self, doc: Dict[str, Any]):
        if doc.get("format") != FORMAT:
            raise ValueError(f"not a ConvergeLab model file (format {doc.get('format')!r}, expected {FORMAT!r})")
        self.doc = doc
        self.name: str = doc["name"]
        self.kind: str = doc["kind"]
        self.inputs: List[str] = list(doc.get("inputs", []))
        self.impute: Dict[str, float] = doc.get("impute", {})
        self.missing_flags: List[str] = list(doc.get("missing_flags", []))
        self.columns: List[str] = self.inputs + [f"{n}__missing" for n in self.missing_flags]
        cal = doc.get("calibration") or {"a": 1.0, "b": 0.0}
        self.cal_a, self.cal_b = float(cal["a"]), float(cal["b"])

    # ------------------------------------------------------------------ io
    @classmethod
    def load(cls, path: str) -> "Model":
        with open(path, encoding="utf-8") as fh:
            return cls(json.load(fh))

    def sha256(self) -> str:
        return hashlib.sha256(json.dumps(self.doc, sort_keys=True).encode()).hexdigest()

    @property
    def card(self) -> Dict[str, Any]:
        return self.doc.get("card", {})

    # ------------------------------------------------------------------ evaluation
    def row(self, x: Mapping[str, Any]) -> List[float]:
        vals = []
        for n in self.inputs:
            v = _val(x, n)
            vals.append(v if v is not None else float(self.impute.get(n, 0.0)))
        for n in self.missing_flags:
            vals.append(1.0 if _val(x, n) is None else 0.0)
        return vals

    def _logistic_terms(self, r: List[float]) -> List[float]:
        """coefficient x standardized input, per column.  Models with ``clip_z`` (2.1 and later) clip the
        standardized input to [-clip_z, clip_z], as in their training; models without it (2.0) are scored with
        exactly the arithmetic they were frozen with."""
        mu, sd, coef = self.doc["scale"]["mean"], self.doc["scale"]["std"], self.doc["coef"]
        cz = self.doc.get("clip_z")
        if cz is None:
            return [c * (v - m) / s for c, v, m, s in zip(coef, r, mu, sd)]
        cz = float(cz)
        return [c * max(-cz, min(cz, (v - m) / s)) for c, v, m, s in zip(coef, r, mu, sd)]

    def raw(self, x: Mapping[str, Any]) -> float:
        """Uncalibrated score (log-odds)."""
        k = self.kind
        if k == "constant":
            p = float(self.doc["p"])
            return math.log(p / (1 - p))
        if k == "table":
            key = x.get(self.doc["key"])
            p = float(self.doc["table"].get(str(key), self.doc["default"]))
            return math.log(p / (1 - p))
        r = self.row(x)
        if k == "logistic":
            return float(self.doc["intercept"]) + sum(self._logistic_terms(r))
        if k == "gbt":
            r32 = [_f32(v) for v in r]
            tot = 0.0
            for t in self.doc["trees"]:
                node = 0
                left, right, feat, thr = t["left"], t["right"], t["feature"], t["threshold"]
                while left[node] != -1:
                    node = left[node] if r32[feat[node]] <= thr[node] else right[node]
                tot += t["value"][node]
            return float(self.doc["init_raw"]) + float(self.doc["learning_rate"]) * tot
        raise ValueError(f"unknown model kind {k!r}")

    def predict(self, x: Mapping[str, Any]) -> float:
        """Calibrated model score in [0, 1]."""
        return sigmoid(self.cal_a * self.raw(x) + self.cal_b)

    # ------------------------------------------------------------------ explanation
    def explain(self, x: Mapping[str, Any], top: int = 6) -> List[Dict[str, Any]]:
        """Per-input contributions to the calibrated log-odds, largest first.

        Logistic: coefficient x standardized value (exact).  Trees: path attribution
        (Saabas): along each tree's decision path, the change of the node value is
        credited to the split input; contributions plus the base value sum exactly to
        the score.  An approximate, local explanation, not a causal statement.
        """
        contrib: Dict[str, float] = {}
        if self.kind in ("logistic", "gbt"):
            r = self.row(x)
            per_col = [0.0] * len(self.columns)
            if self.kind == "logistic":
                per_col = self._logistic_terms(r)
            else:
                r32 = [_f32(v) for v in r]
                lr = float(self.doc["learning_rate"])
                for t in self.doc["trees"]:
                    node = 0
                    left, right, feat, thr, val = t["left"], t["right"], t["feature"], t["threshold"], t["value"]
                    while left[node] != -1:
                        nxt = left[node] if r32[feat[node]] <= thr[node] else right[node]
                        per_col[feat[node]] += lr * (val[nxt] - val[node])
                        node = nxt
            for i, col in enumerate(self.columns):
                base = col[:-len("__missing")] if col.endswith("__missing") else col
                contrib[base] = contrib.get(base, 0.0) + self.cal_a * per_col[i]
        elif self.kind == "table":
            contrib[self.doc["key"]] = self.cal_a * self.raw(x)
        items = [{"feature": k, "value": x.get(k), "contribution": v} for k, v in contrib.items() if abs(v) > 1e-12]
        items.sort(key=lambda d: -abs(d["contribution"]))
        return items[:top]

    def out_of_range(self, x: Mapping[str, Any]) -> List[Dict[str, Any]]:
        """Inputs outside the range seen in training (the score is an extrapolation there)."""
        out = []
        for n, (lo, hi) in (self.doc.get("range") or {}).items():
            v = _val(x, n)
            if v is not None and (v < lo - 1e-9 * max(1.0, abs(lo)) or v > hi + 1e-9 * max(1.0, abs(hi))):
                out.append({"feature": n, "value": v, "training_min": lo, "training_max": hi})
        return out

    def missing(self, x: Mapping[str, Any]) -> List[str]:
        return [n for n in self.inputs if _val(x, n) is None]

    def assess(self, x: Mapping[str, Any], top: int = 6) -> Dict[str, Any]:
        """Score plus everything a user needs to judge it."""
        oor = self.out_of_range(x)
        miss = self.missing(x)
        return {"model": self.name, "score": self.predict(x), "explanation": self.explain(x, top),
                "out_of_training_range": oor, "missing_inputs": miss,
                "reliability": "extrapolation: inputs outside the training range" if oor else
                ("partial: some inputs missing (filled with training medians)" if miss else
                 "inputs within the training range"),
                "label": self.card.get("label"), "model_sha256": self.sha256()[:16]}


def load_bundle(directory: str) -> Dict[str, Model]:
    """All ``*.json`` model files of a directory (except the manifest), by model name."""
    import os
    out = {}
    for f in sorted(os.listdir(directory)):
        if not f.endswith(".json"):
            continue
        with open(os.path.join(directory, f), encoding="utf-8") as fh:
            doc = json.load(fh)
        if isinstance(doc, dict) and doc.get("format") == FORMAT:
            m = Model(doc)
            out[m.name] = m
    return out


def action_inputs(action: str, actions: List[str]) -> Dict[str, Any]:
    """One-hot inputs ``a_<action>`` plus the raw ``action`` key used by table models."""
    d: Dict[str, Any] = {f"a_{a}": (1.0 if a == action else 0.0) for a in actions}
    d["action"] = action
    return d
