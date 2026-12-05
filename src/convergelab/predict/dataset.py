"""Training/test tables for the predictive models, and their reconstruction for policy simulation.

``build(db, out_dir, dataset)`` reads a ConvergeLab experiment database (cases, attempts,
signatures, verifications) and the run directories it points to, and writes three CSV files:

``cases.csv``
    one row per case: as-submitted outcome, failure signature (``s_*``), deck features of
    the as-submitted deck (``d_*``), the actions that were executed for it.
``actions.csv``
    one row per (recovery case, executed numerical action): convergence, verification
    state, cost.
``watch.csv``
    one row per (as-submitted or recovery run, checkpoint): watch features (``w_*``), the
    run's final outcome and length.

The CSV files carry everything the policies need, so the policy comparison can be replayed
from them without the multi-gigabyte run directories (:func:`load_case_data`).  Floats are
written with ``repr`` and read back exactly.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..diagnostics.features import FEATURE_NAMES
from ..model import (AttemptOutcome, FailureCategory, FailureSignature, FeatureValue, VerificationResult,
                     VerificationState)
from . import deck_features as dfeat
from . import preflight
from . import watch_features as wfeat

SIG_COLS = tuple(f"s_{n}" for n in FEATURE_NAMES)
DECK_COLS = tuple(f"d_{n}" for n in dfeat.FEATURE_ORDER)
WATCH_COLS = tuple(wfeat.WATCH_ORDER)
CASE_META = ("dataset", "case_id", "group_id", "family", "numerics_label", "physics_hash", "solver",
             "solver_version", "residual_definition", "b_converged", "b_process_completed", "b_timed_out",
             "b_return_code", "b_ver_state", "b_cpu_time_s", "b_wall_time_s", "b_ver_cost_s", "b_category",
             "b_terminal_message", "supported_actions", "needs_recovery", "y_not_converged", "y_recoverable",
             "rule_count", "deck_sha256")
ACTION_META = ("dataset", "case_id", "group_id", "action", "converged", "process_completed", "timed_out",
               "return_code", "ver_state", "cpu_time_s", "wall_time_s", "ver_cost_s", "category",
               "terminal_message", "y_success")
WATCH_META = ("dataset", "case_id", "group_id", "run", "purpose", "action", "checkpoint", "weight",
              "n_iterations_total", "converged", "y_not_converged")


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, float):
        return "" if math.isnan(v) else repr(v)
    return str(v)


def _write(path: str, header: Iterable[str], rows: Iterable[Dict[str, Any]]) -> int:
    header = list(header)
    n = 0
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for r in rows:
            w.writerow([_cell(r.get(h)) for h in header])
            n += 1
    return n


def read_csv(path: str) -> List[Dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def fnum(s: Optional[str]) -> Optional[float]:
    """CSV cell -> float or None (empty = missing)."""
    if s is None or s == "":
        return None
    return float(s)


def success(o: AttemptOutcome, per_attempt_limit_s: float) -> bool:
    """Label of the action-success model: verified, within the per-attempt compute limit."""
    return bool(o.verified and o.cost_s <= per_attempt_limit_s)


def _sig_cells(sig: Optional[FailureSignature]) -> Dict[str, Any]:
    if sig is None:
        return {c: None for c in SIG_COLS}
    return {f"s_{n}": (None if sig.features.get(n) is None or sig.features[n].missing else float(sig.features[n].value))
            for n in FEATURE_NAMES}


def _numerics_label(spec: Dict[str, Any]) -> str:
    num = spec.get("numerics") or {}
    if num.get("label"):
        return str(num["label"])
    return f"initial_{num.get('initial_increment', 1.0):g}"


def build(db_path: str, out_dir: str, dataset: str, per_attempt_limit_s: float = 120.0,
          case_filter: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    from ..database import Store
    from ..orchestrator import needs_recovery
    st = Store(db_path)
    os.makedirs(out_dir, exist_ok=True)
    wanted = set(case_filter) if case_filter is not None else None
    cases, actions, watch = [], [], []
    for row in st.cases():
        cid = row["case_id"]
        if wanted is not None and cid not in wanted:
            continue
        atts = st.attempts(cid)
        base_rows = [r for r in atts if r["purpose"] == "baseline"]
        if not base_rows:
            continue
        base = Store.row_to_outcome(base_rows[0])
        matrix = {r["action_id"]: (r, Store.row_to_outcome(r)) for r in atts if r["purpose"] == "matrix"}
        spec = json.loads(row["spec_json"]) if row["spec_json"] else {}
        df = dfeat.extract_file(row["deck_path"])
        sig = base.signature
        nr = needs_recovery(base)
        rec = {
            "dataset": dataset, "case_id": cid, "group_id": row["group_id"], "family": row["family"],
            "numerics_label": _numerics_label(spec), "physics_hash": row["physics_hash"], "solver": row["solver"],
            "solver_version": sig.solver_version if sig else None,
            "residual_definition": sig.residual_definition if sig else None,
            "b_converged": base.solver_converged, "b_process_completed": base.process_completed,
            "b_timed_out": bool(base.extra.get("timed_out")), "b_return_code": base.return_code,
            "b_ver_state": base.verification.state.value if base.verification else None,
            "b_cpu_time_s": base.cpu_time_s, "b_wall_time_s": base.wall_time_s,
            "b_ver_cost_s": base.verification.cost_s if base.verification else None,
            "b_category": sig.category.value if sig else None,
            "b_terminal_message": sig.terminal_message if sig else None,
            "supported_actions": "|".join(sorted(matrix)), "needs_recovery": nr,
            "y_not_converged": not base.solver_converged,
            "y_recoverable": (any(success(o, per_attempt_limit_s) for _r, o in matrix.values()) if nr else None),
            "rule_count": preflight.rule_count(preflight.rules(df), df.step_numbers[0] if df.step_numbers else None),
            "deck_sha256": row["deck_sha256"],
        }
        rec.update(_sig_cells(sig))
        rec.update({f"d_{k}": v for k, v in df.vector().items()})
        cases.append(rec)
        if nr:
            for a, (r, o) in sorted(matrix.items()):
                actions.append({
                    "dataset": dataset, "case_id": cid, "group_id": row["group_id"], "action": a,
                    "converged": o.solver_converged, "process_completed": o.process_completed,
                    "timed_out": bool(o.extra.get("timed_out")), "return_code": o.return_code,
                    "ver_state": o.verification.state.value if o.verification else None,
                    "cpu_time_s": o.cpu_time_s, "wall_time_s": o.wall_time_s,
                    "ver_cost_s": o.verification.cost_s if o.verification else None,
                    "category": o.signature.category.value if o.signature else None,
                    "terminal_message": o.signature.terminal_message if o.signature else None,
                    "y_success": success(o, per_attempt_limit_s), **_sig_cells(o.signature)})
        for o in [base] + [o for _r, o in matrix.values()]:
            if not o.run_dir or not os.path.isdir(o.run_dir):
                continue
            incs, its, periods, _w = wfeat.read_run_logs(o.run_dir)
            ks = wfeat.checkpoints_for(len(its))
            for k in ks:
                wr = {"dataset": dataset, "case_id": cid, "group_id": row["group_id"], "run": o.attempt_id,
                      "purpose": o.extra.get("purpose"), "action": o.action_id, "checkpoint": k,
                      "weight": 1.0 / len(ks), "n_iterations_total": len(its), "converged": o.solver_converged,
                      "y_not_converged": not o.solver_converged}
                wr.update(wfeat.features(incs, its, k, periods))
                watch.append(wr)
    n_c = _write(os.path.join(out_dir, "cases.csv"), CASE_META + SIG_COLS + DECK_COLS, cases)
    n_a = _write(os.path.join(out_dir, "actions.csv"), ACTION_META + SIG_COLS, actions)
    n_w = _write(os.path.join(out_dir, "watch.csv"), WATCH_META + WATCH_COLS, watch)
    man = {"dataset": dataset, "source_db": os.path.basename(os.path.dirname(os.path.abspath(db_path))),
           "per_attempt_limit_s": per_attempt_limit_s, "rows": {"cases": n_c, "actions": n_a, "watch": n_w},
           "sha256": {f: hashlib.sha256(open(os.path.join(out_dir, f), "rb").read()).hexdigest()
                      for f in ("cases.csv", "actions.csv", "watch.csv")}}
    with open(os.path.join(out_dir, "manifest.json"), "w") as fh:
        json.dump(man, fh, indent=1, sort_keys=True)
    return man


# ---------------------------------------------------------------------------- reconstruction
def _bool(s: str) -> bool:
    return s == "1"


def _sig_from_row(r: Dict[str, str], prefix: str = "b_") -> Optional[FailureSignature]:
    cat = r.get(f"{prefix}category")
    if not cat:
        return None
    feats = {}
    for n in FEATURE_NAMES:
        v = fnum(r.get(f"s_{n}"))
        feats[n] = FeatureValue(n, v, "dataset", None if v is not None else "missing in the source run")
    return FailureSignature(solver=r["solver"], solver_version=r.get("solver_version") or None, family=r["family"],
                            residual_definition=r.get("residual_definition") or "unknown",
                            category=FailureCategory(cat), category_evidence=[],
                            terminal_message=r.get(f"{prefix}terminal_message") or None, features=feats)


def _ver(state: str, converged: bool, completed: bool, cost: Optional[float]) -> Optional[VerificationResult]:
    if not state:
        return None
    return VerificationResult(process_completed=completed, solver_converged=converged,
                              state=VerificationState(state), checks=[], cost_s=cost or 0.0)


def load_tables(dirs: Iterable[str]) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    cases, actions = [], []
    for d in dirs:
        cases += read_csv(os.path.join(d, "cases.csv"))
        actions += read_csv(os.path.join(d, "actions.csv"))
    return cases, actions


def load_case_data(dirs: Iterable[str]):
    """Rebuild :class:`convergelab.experiments.evaluate.CaseData` objects from dataset CSV files."""
    from ..adapters.calculix.parsers import RESIDUAL_DEFINITION
    from ..experiments.evaluate import CaseData
    from ..orchestrator import CaseInfo
    cases, actions = load_tables(dirs)
    meta = {r["case_id"]: {k: r[k] for k in ("solver", "solver_version", "family", "residual_definition")}
            for r in cases}
    by_case: Dict[str, Dict[str, AttemptOutcome]] = {}
    for a in actions:
        conv, comp = _bool(a["converged"]), _bool(a["process_completed"])
        o = AttemptOutcome(f"{a['case_id']}:{a['action']}:matrix", a["case_id"], a["action"], "full_rerun", None,
                           comp, conv, int(a["return_code"]) if a["return_code"] else None, fnum(a["wall_time_s"]),
                           fnum(a["cpu_time_s"]), None, _sig_from_row({**a, **meta[a["case_id"]]}, prefix=""),
                           _ver(a["ver_state"], conv, comp, fnum(a["ver_cost_s"])),
                           {"purpose": "matrix", "timed_out": _bool(a["timed_out"])})
        by_case.setdefault(a["case_id"], {})[a["action"]] = o
    out = {}
    for r in cases:
        cid = r["case_id"]
        if cid in out:
            raise ValueError(f"duplicate case id {cid!r} across datasets")
        conv, comp = _bool(r["b_converged"]), _bool(r["b_process_completed"])
        base = AttemptOutcome(f"{cid}:baseline:baseline", cid, "baseline", "full_rerun", None, comp, conv,
                              int(r["b_return_code"]) if r["b_return_code"] else None, fnum(r["b_wall_time_s"]),
                              fnum(r["b_cpu_time_s"]), None, _sig_from_row(r),
                              _ver(r["b_ver_state"], conv, comp, fnum(r["b_ver_cost_s"])),
                              {"purpose": "baseline", "timed_out": _bool(r["b_timed_out"])})
        matrix = by_case.get(cid, {})
        supported = tuple(a for a in r["supported_actions"].split("|") if a)
        from ..actions import NUMERICAL_ACTIONS
        supported = tuple(a for a in NUMERICAL_ACTIONS if a in supported)  # catalogue order, as load_cases
        info = CaseInfo(cid, r["family"], r["group_id"], r["solver"], r.get("residual_definition") or
                        RESIDUAL_DEFINITION, supported)
        cd = CaseData(info, base, matrix, {"numerics": {"label": r["numerics_label"]}})
        cd.row = r  # the dataset row (signature and deck features) for the learned models
        out[cid] = cd
    return out
