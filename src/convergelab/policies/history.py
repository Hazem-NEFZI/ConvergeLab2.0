"""Policy C: history-guided ranking of recovery actions (experimental).

An interpretable nearest-neighbour method, deliberately simple:

1. **Comparable history only.**  Training examples are restricted to the same
   solver and the same residual definition as the query.  Residual-based
   features of different solvers are never pooled.
2. **Similarity.**  Each feature is robustly standardized with the training
   median and inter-quartile range.  The distance between two signatures is
   the root-mean-square difference over the features present in *both*
   (missing values are never imputed), plus a fixed penalty when the failure
   category or the calculation family differs.
3. **Neighbours.**  The ``k`` nearest training cases within the
   out-of-distribution radius are kept.  If earlier recovery attempts for the
   current case failed, neighbours on which those same actions *succeeded* are
   dropped (they evidently behave differently) -- conditioning on what has been
   observed, never on future information.
4. **Ranking.**  For every runnable action: ``s`` = neighbours where the
   action produced a verified solution within the per-attempt limit, ``n`` =
   neighbours where the action was applicable.  The *smoothed neighbour success
   frequency* is ``(s + 1/2) / (n + 1)`` (Jeffreys prior).  It is a frequency
   among similar past cases, **not a calibrated probability**.  The expected
   cost ``c`` is the median CPU cost of the action on those neighbours.  Actions
   are ranked by ``f / c**beta`` (``beta = 1`` is the classic order for
   sequential search with independent alternatives: success per unit cost;
   ``beta = 0`` ignores cost).
5. **Abstention.**  The policy abstains -- and, by default, hands over to the
   fixed sequence (Policy A) or to manual review -- when diagnostics are
   missing, the case is out of distribution, the history is thin, no action
   has enough support, the best action is unsupported, or its expected cost
   exceeds the remaining budget.
"""
from __future__ import annotations

import hashlib
import json
import math
import statistics
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..diagnostics.features import FEATURE_NAMES
from ..model import FailureCategory, FailureSignature
from .base import CaseState, Decision, Policy, action_card, evidence_summary
from .fixed import DEFAULT_ORDER, FixedSequencePolicy

# Features used by default: all registered features except the executor flag.
DEFAULT_FEATURES: Tuple[str, ...] = tuple(n for n in FEATURE_NAMES if n != "timed_out")


@dataclass
class ActionRecord:
    verified: bool
    cost_s: float
    applicable: bool = True


@dataclass
class TrainingExample:
    case_id: str
    group_id: str
    family: str
    solver: str
    residual_definition: str
    signature: FailureSignature
    outcomes: Dict[str, ActionRecord] = field(default_factory=dict)


@dataclass
class HistoryConfig:
    k: int = 7
    beta: float = 1.0
    min_support: int = 3  # neighbours with an outcome for the action
    min_frequency: float = 0.2  # smoothed neighbour success frequency below this: not proposed
    max_missing_fraction: float = 0.5
    ood_quantile: float = 0.95
    category_penalty: float = 1.0
    family_penalty: float = 1.0
    condition_on_failures: bool = True
    on_abstain: str = "fixed"  # "fixed" -> Policy A's next action, "manual" -> stop for manual review
    features: Tuple[str, ...] = DEFAULT_FEATURES

    def to_dict(self) -> Dict[str, Any]:
        d = dict(self.__dict__)
        d["features"] = list(self.features)
        return d


def _robust_scale(values: List[float]) -> Tuple[float, float]:
    med = statistics.median(values)
    if len(values) >= 4:
        q = statistics.quantiles(values, n=4)
        iqr = q[2] - q[0]
    else:
        iqr = 0.0
    if iqr <= 0:
        sd = statistics.pstdev(values) if len(values) > 1 else 0.0
        iqr = sd if sd > 0 else 1.0
    return med, iqr


class HistoryPolicy(Policy):
    name = "C_history_knn"

    def __init__(self, config: Optional[HistoryConfig] = None, fallback_order: Sequence[str] = DEFAULT_ORDER):
        self.cfg = config or HistoryConfig()
        self.fallback = FixedSequencePolicy(fallback_order)
        self.examples: List[TrainingExample] = []
        self.scale: Dict[str, Tuple[float, float]] = {}
        self.ood_radius: Dict[Tuple[str, str], float] = {}
        self._frozen: Optional[str] = None
        self.per_attempt_limit_s: Optional[float] = None

    # ------------------------------------------------------------------ fitting
    def fit(self, examples: List[TrainingExample], per_attempt_limit_s: Optional[float] = None) -> "HistoryPolicy":
        if self._frozen:
            raise RuntimeError("policy is frozen; create a new instance to refit")
        self.examples = list(examples)
        self.per_attempt_limit_s = per_attempt_limit_s
        self.scale = {}
        for n in self.cfg.features:
            vals = [v for e in self.examples for v in [e.signature.vector([n])[0]] if v is not None]
            if vals:
                self.scale[n] = _robust_scale(vals)
        # out-of-distribution radius per (solver, residual definition): a high quantile of the distance from each
        # training example to its nearest neighbour in a *different* group (test cases come from unseen groups)
        self.ood_radius = {}
        keys = {(e.solver, e.residual_definition) for e in self.examples}
        for key in keys:
            pool = [e for e in self.examples if (e.solver, e.residual_definition) == key]
            nn = []
            for e in pool:
                ds = [self.distance(e.signature, o.signature, e.family, o.family) for o in pool
                      if o.group_id != e.group_id]
                ds = [d for d in ds if d is not None]
                if ds:
                    nn.append(min(ds))
            if len(nn) >= 2:
                nn.sort()
                idx = min(len(nn) - 1, int(math.ceil(self.cfg.ood_quantile * len(nn))) - 1)
                self.ood_radius[key] = nn[idx]
            elif nn:
                self.ood_radius[key] = nn[0]
        return self

    def freeze(self) -> str:
        """Freeze the fitted policy; returns a hash of configuration + training data used."""
        payload = {"config": self.cfg.to_dict(), "per_attempt_limit_s": self.per_attempt_limit_s,
                   "examples": sorted([e.case_id for e in self.examples]),
                   "scale": {k: list(v) for k, v in sorted(self.scale.items())},
                   "ood_radius": {f"{k[0]}|{k[1]}": v for k, v in sorted(self.ood_radius.items())}}
        self._frozen = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]
        return self._frozen

    @property
    def frozen_hash(self) -> Optional[str]:
        return self._frozen

    # ------------------------------------------------------------------ similarity
    def _z(self, sig: FailureSignature) -> Dict[str, float]:
        out = {}
        for n in self.cfg.features:
            if n not in self.scale:
                continue
            v = sig.vector([n])[0]
            if v is not None:
                med, iqr = self.scale[n]
                out[n] = (v - med) / iqr
        return out

    def distance(self, a: FailureSignature, b: FailureSignature, fam_a: Optional[str] = None,
                 fam_b: Optional[str] = None) -> Optional[float]:
        za, zb = self._z(a), self._z(b)
        common = [n for n in za if n in zb]
        if not common:
            return None
        d = math.sqrt(sum((za[n] - zb[n]) ** 2 for n in common) / len(common))
        if a.category != b.category:
            d += self.cfg.category_penalty
        if (fam_a or a.family) != (fam_b or b.family):
            d += self.cfg.family_penalty
        return d

    # ------------------------------------------------------------------ decision
    def _abstain(self, state: CaseState, reason: str, details: Dict[str, Any]) -> Decision:
        details = {**details, "abstained": True, "abstain_reason": reason}
        if self.cfg.on_abstain == "manual":
            return Decision("stop", None, {**details, "reason": f"abstained ({reason}): manual review",
                                           "manual_review": True})
        d = self.fallback.decide(state)
        d.rationale = {**d.rationale, **details,
                       "why_ranked": f"Policy C abstained ({reason}); fallback to the fixed sequence: "
                                     + str(d.rationale.get("why_ranked", d.rationale.get("reason", "")))}
        return d

    def rank(self, state: CaseState) -> Tuple[Optional[str], List[Dict[str, Any]], Dict[str, Any]]:
        """Return (abstain_reason or None, ranked action table, diagnostics)."""
        sig = state.baseline.signature
        info: Dict[str, Any] = {}
        if sig is None:
            return "no failure signature", [], info
        if sig.category in (FailureCategory.INVALID_INPUT,) or (
                sig.category == FailureCategory.INFRASTRUCTURE and not sig.vector(["timed_out"])[0]):
            return f"category {sig.category.value}: numerical recovery not indicated", [], info
        miss = sig.missing_fraction(list(self.cfg.features))
        info["missing_fraction"] = round(miss, 3)
        if miss > self.cfg.max_missing_fraction:
            return "diagnostics missing", [], info
        key = (state.solver, state.residual_definition)
        pool = [e for e in self.examples if (e.solver, e.residual_definition) == key]
        if not pool:
            return "no comparable history (same solver and residual definition)", [], info
        dists = []
        for e in pool:
            d = self.distance(sig, e.signature, state.family, e.family)
            if d is not None:
                dists.append((d, e))
        dists.sort(key=lambda t: t[0])
        radius = self.ood_radius.get(key, float("inf"))
        info["nearest_distance"] = round(dists[0][0], 3) if dists else None
        info["ood_radius"] = round(radius, 3) if math.isfinite(radius) else None
        if not dists or dists[0][0] > radius:
            return "out of distribution (nearest training case beyond the radius)", [], info
        within = [(d, e) for d, e in dists if d <= radius]
        failed = [o.action_id for o in state.history[1:] if not o.verified]
        if self.cfg.condition_on_failures and failed:
            # keep only neighbours consistent with the failures observed so far on this case
            consistent = [(d, e) for d, e in within
                          if not any(e.outcomes.get(a) is not None and e.outcomes[a].verified for a in failed)]
            info["conditioned_on_failed_actions"] = failed
            info["dropped_inconsistent_neighbours"] = len(within) - len(consistent)
            within = consistent
        neigh = within[: self.cfg.k]
        info["neighbours"] = [{"case_id": e.case_id, "group": e.group_id, "distance": round(d, 3)} for d, e in neigh]
        if len(neigh) < self.cfg.min_support:
            return "history thin (too few comparable neighbours)", [], info
        lim = self.per_attempt_limit_s
        table = []
        for a in self.fallback.order:
            recs = [e.outcomes[a] for _, e in neigh if a in e.outcomes and e.outcomes[a].applicable]
            n = len(recs)
            s = sum(1 for r in recs if r.verified and (lim is None or r.cost_s <= lim))
            freq = (s + 0.5) / (n + 1)
            sd = math.sqrt(freq * (1 - freq) / (n + 2))
            costs = [min(r.cost_s, lim) if lim else r.cost_s for r in recs]
            cost = statistics.median(costs) if costs else None
            runnable, why = state.runnable(a)
            score = freq / (max(cost, 1e-3) ** self.cfg.beta) if (cost is not None and n) else 0.0
            table.append({"action": a, "supported_in_neighbours": n, "verified_in_neighbours": s,
                          "smoothed_frequency": round(freq, 3), "frequency_sd": round(sd, 3),
                          "median_cost_s": round(cost, 2) if cost is not None else None, "score": score,
                          "runnable": runnable, "not_runnable_reason": None if runnable else why})
        table.sort(key=lambda r: -r["score"])
        return None, table, info

    def decide(self, state: CaseState) -> Decision:
        reason, table, info = self.rank(state)
        ev = evidence_summary(state.baseline.signature)
        base = {"observed_evidence": ev, "similarity": info, "ranking": table}
        if reason:
            return self._abstain(state, reason, base)
        remaining = state.ledger.remaining_s
        cands = [r for r in table if r["supported_in_neighbours"] >= self.cfg.min_support
                 and r["smoothed_frequency"] >= self.cfg.min_frequency]
        if not cands:
            return self._abstain(state, "no action with sufficient support among neighbours", base)
        runnable = [r for r in cands if r["runnable"]]
        if not runnable:
            return self._abstain(state, "the supported actions are not runnable (tried, unsupported or limits)", base)
        affordable = [r for r in runnable if r["median_cost_s"] is None or r["median_cost_s"] <= remaining]
        if not affordable:
            return self._abstain(state, "budget insufficient for the expected cost of the supported actions", base)
        best = affordable[0]
        a = best["action"]
        why = (f"{best['verified_in_neighbours']} of {best['supported_in_neighbours']} most similar training cases "
               f"were recovered (verified) by this action; smoothed neighbour success frequency "
               f"{best['smoothed_frequency']:.2f} (sd {best['frequency_sd']:.2f}; a frequency, not a calibrated "
               f"probability); median cost {best['median_cost_s']} CPU-s; ranked by frequency / cost^"
               f"{self.cfg.beta:g}")
        card = action_card(a, state, why, support={
            "count": best["supported_in_neighbours"], "verified": best["verified_in_neighbours"],
            "neighbours": info.get("neighbours")}, est_cost_s=best["median_cost_s"])
        card.update(base)
        return Decision("run", a, card)

    def describe(self) -> Dict[str, Any]:
        return {"name": self.name, "config": self.cfg.to_dict(), "n_training_examples": len(self.examples),
                "frozen_hash": self._frozen, "ood_radius": {f"{k[0]}|{k[1]}": v for k, v in self.ood_radius.items()},
                "per_attempt_limit_s": self.per_attempt_limit_s}
