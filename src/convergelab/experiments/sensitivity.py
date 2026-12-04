"""Sensitivity of the results to the verification tolerances (reporting only).

The frozen tolerances (``data/tolerances.yaml``) are benchmark choices, not
universal thresholds.  This analysis asks how much the conclusions depend on
them: every stored baseline and action-matrix attempt is re-verified with all
relative tolerances multiplied by a factor (0.5 = stricter, 2 = looser), the
reliability of each reference is re-decided with the same factor (from the
stored differences between the two refined runs), and the policy comparison is
re-run on the re-verified outcomes.

* No solver run is repeated and the original database is never modified: the
  re-verification is written to a copy.
* ``min_detF`` (an element-validity floor, not an accuracy tolerance) is not
  scaled.
* The frozen tolerances remain the ones used for the reported results; this
  analysis does not select new ones.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from typing import Any, Dict, Sequence

from ..adapters.calculix import CalculiXAdapter
from ..adapters.calculix.adapter import JOB
from ..database import Store
from ..verification import verify
from .reference import REFERENCE_AGREEMENT
from .runner import load_tolerances

SCALED = ("equilibrium_rel", "force_final_rel", "curve_rel", "energy_rel", "analytic_rel", "penetration_rel_elem")


def scaled_tolerances(tol: Dict[str, float], factor: float) -> Dict[str, float]:
    return {k: (v * factor if k in SCALED else v) for k, v in tol.items()}


def _reliable(ref: Dict[str, Any], tol: Dict[str, float]) -> bool:
    c = ref.get("comparison") or {}
    if not all(k in c for k in ("d_force_final", "d_energy", "d_curve")):
        return False
    return (c["d_force_final"] <= tol["force_final_rel"] * REFERENCE_AGREEMENT
            and c["d_energy"] <= tol["energy_rel"] * REFERENCE_AGREEMENT
            and c["d_curve"] <= tol["curve_rel"] * REFERENCE_AGREEMENT)


def reverify_copy(db_path: str, factor: float, out_db: str) -> Dict[str, Any]:
    """Copy the database and re-verify every baseline/matrix attempt with tolerances x ``factor``."""
    shutil.copyfile(db_path, out_db)
    st = Store(out_db)
    base_tol, _h = load_tolerances()
    tol = scaled_tolerances(base_tol, factor)
    tag = f"x{factor:g}"
    ad = CalculiXAdapter()
    n_att, n_rel = 0, 0
    for row in st.cases():
        c = row["case_id"]
        ref = st.reference(c)
        if ref is not None:
            rel = _reliable(ref, tol)
            n_rel += rel
            data = {k: v for k, v in ref.items() if k != "reliable"}
            st.set_reference(c, rel, data)
            ref = st.reference(c)
        ctx = {"benchmark": json.loads(row["spec_json"]), "reference": ref, "tolerances": tol}
        for r in st.attempts(c):
            if r["purpose"] not in ("baseline", "matrix"):
                continue
            lg = ad.parse_run(r["run_dir"], JOB)
            st.set_verification(r["attempt_id"], verify(r["run_dir"], lg, ctx), f"sensitivity-{tag}")
            n_att += 1
    return {"factor": factor, "tolerances": tol, "attempts_reverified": n_att, "reliable_references": n_rel}


def tolerance_sensitivity(db_path: str, out_json: str, factors: Sequence[float] = (0.5, 1.0, 2.0),
                          experiment_id: str = "tolerance-sensitivity") -> Dict[str, Any]:
    from .evaluate import run_comparison
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for f in factors:
            db = os.path.join(tmp, f"x{f:g}.sqlite")
            info = reverify_copy(db_path, f, db)
            res = run_comparison(db, os.path.join(tmp, f"out_x{f:g}"), experiment_id=f"{experiment_id}-x{f:g}",
                                 sweeps=False)
            d, s = res["descriptive"], res["summary"]
            rows.append({**info,
                         "baseline_states": d["baseline_states"],
                         "recovery_cases": d["recovery_cases"],
                         "recoverable_by_some_action": d["recoverable_within_limit_by_some_action"],
                         "verified_recoveries": {k: s[k]["verified_recoveries"] for k in
                                                 ("A_fixed_sequence", "B_rules", "C_history_knn",
                                                  "oracle_upper_bound")},
                         "total_cost_s": {k: round(s[k]["total_cost_s"], 1) for k in
                                          ("A_fixed_sequence", "B_rules", "C_history_knn", "oracle_upper_bound")},
                         "paired_C_minus_A_verified": res["paired_vs_baselines"]["C_history_knn_minus_A"][
                             "verified_count_diff"],
                         "paired_B_minus_A_verified": res["paired_vs_baselines"]["B_rules_minus_A"][
                             "verified_count_diff"]})
    out = {"db": os.path.abspath(db_path), "scaled_keys": list(SCALED), "not_scaled": ["min_detF"],
           "note": "reporting only; the frozen tolerances are unchanged", "rows": rows}
    os.makedirs(os.path.dirname(os.path.abspath(out_json)), exist_ok=True)
    with open(out_json, "w") as fh:
        json.dump(out, fh, indent=1, default=str)
    return out


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="Tolerance sensitivity of the policy comparison (no solver runs)")
    p.add_argument("--db", default="work/benchmark/convergelab.sqlite")
    p.add_argument("--out", default="results/tolerance_sensitivity.json")
    a = p.parse_args()
    r = tolerance_sensitivity(a.db, a.out)
    for row in r["rows"]:
        print(f"x{row['factor']:g}: reliable refs {row['reliable_references']}, baseline {row['baseline_states']}, "
              f"recovery cases {row['recovery_cases']}, recoverable {row['recoverable_by_some_action']}, "
              f"verified {row['verified_recoveries']}")
