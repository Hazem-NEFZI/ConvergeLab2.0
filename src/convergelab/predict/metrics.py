"""Scoring metrics for probabilistic predictions (pure Python, optional sample weights).

Brier score and log loss are proper scoring rules (lower is better).  AUC is the
probability that a random positive gets a higher score than a random negative
(ties count 1/2); it is undefined when only one class is present.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence


def _w(weights: Optional[Sequence[float]], n: int) -> List[float]:
    return [1.0] * n if weights is None else [float(w) for w in weights]


def brier(y: Sequence[int], p: Sequence[float], weights: Optional[Sequence[float]] = None) -> float:
    w = _w(weights, len(y))
    return sum(wi * (pi - yi) ** 2 for yi, pi, wi in zip(y, p, w)) / sum(w)


def log_loss(y: Sequence[int], p: Sequence[float], weights: Optional[Sequence[float]] = None,
             eps: float = 1e-15) -> float:
    w = _w(weights, len(y))
    tot = 0.0
    for yi, pi, wi in zip(y, p, w):
        pi = min(max(pi, eps), 1 - eps)
        tot -= wi * (math.log(pi) if yi else math.log(1 - pi))
    return tot / sum(w)


def auc(y: Sequence[int], s: Sequence[float], weights: Optional[Sequence[float]] = None) -> Optional[float]:
    w = _w(weights, len(y))
    pos = sum(wi for yi, wi in zip(y, w) if yi)
    neg = sum(wi for yi, wi in zip(y, w) if not yi)
    if pos <= 0 or neg <= 0:
        return None
    order = sorted(range(len(y)), key=lambda i: s[i])
    acc, neg_below, i = 0.0, 0.0, 0
    while i < len(order):
        j = i
        while j < len(order) and s[order[j]] == s[order[i]]:
            j += 1
        grp = order[i:j]
        gp = sum(w[k] for k in grp if y[k])
        gn = sum(w[k] for k in grp if not y[k])
        acc += gp * (neg_below + 0.5 * gn)
        neg_below += gn
        i = j
    return acc / (pos * neg)


def reliability(y: Sequence[int], p: Sequence[float], weights: Optional[Sequence[float]] = None,
                bins: int = 5) -> List[Dict[str, float]]:
    """Equal-width bins on [0, 1]: mean predicted score vs observed frequency."""
    w = _w(weights, len(y))
    out = []
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, pi in enumerate(p) if (lo <= pi < hi) or (b == bins - 1 and pi == 1.0)]
        sw = sum(w[i] for i in idx)
        if sw <= 0:
            out.append({"bin": f"{lo:.1f}-{hi:.1f}", "weight": 0.0, "mean_score": None, "observed": None})
            continue
        out.append({"bin": f"{lo:.1f}-{hi:.1f}", "weight": sw, "n": len(idx),
                    "mean_score": sum(w[i] * p[i] for i in idx) / sw,
                    "observed": sum(w[i] * y[i] for i in idx) / sw})
    return out


def ece(y: Sequence[int], p: Sequence[float], weights: Optional[Sequence[float]] = None, bins: int = 5) -> float:
    """Expected calibration error: weighted mean |observed - mean score| over the reliability bins."""
    tab = reliability(y, p, weights, bins)
    tot = sum(r["weight"] for r in tab)
    return sum(r["weight"] * abs(r["observed"] - r["mean_score"]) for r in tab if r["weight"] > 0) / tot


def summary(y: Sequence[int], p: Sequence[float], weights: Optional[Sequence[float]] = None) -> Dict[str, object]:
    w = _w(weights, len(y))
    return {"n": len(y), "weighted_n": sum(w), "prevalence": sum(wi * yi for yi, wi in zip(y, w)) / sum(w),
            "brier": brier(y, p, w), "log_loss": log_loss(y, p, w), "auc": auc(y, p, w), "ece": ece(y, p, w),
            "reliability": reliability(y, p, w)}
