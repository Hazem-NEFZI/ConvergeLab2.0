"""Live-versus-replay check: does the offline comparison reproduce what a live recovery does?

For a deterministic random sample of recovery cases, plus every recovery case that the
replay recovers with a verified solution, run the real recovery loop
(``LiveExecutor``: fresh run directories, real CalculiX executions, verification
against the stored reference) and compare it with the replay of the stored
action matrix (``MatrixExecutor``) for the same policy and budget.
Agreement of the action sequence and of the final state supports using the
matrix replay for the policy comparison; CPU costs are expected to differ
slightly (timing noise).
"""
from __future__ import annotations

import json
import os
import random
from typing import Any, Dict

from ..adapters.calculix import CalculiXAdapter
from ..database import Store
from ..orchestrator import LiveExecutor, MatrixExecutor, run_recovery
from ..policies import RulePolicy
from .evaluate import load_budget, load_cases, recovery_cases
from .runner import REACTION_SET, load_tolerances


def _one(args) -> Dict[str, Any]:
    db_path, runs_root, c = args
    st = Store(db_path)
    cases, _ = load_cases(st)
    budget = load_budget()
    tol, _h = load_tolerances()
    d = cases[c]
    row = st.case(c)
    ctx = {"benchmark": d.spec, "reference": st.reference(c), "tolerances": tol}
    replay = run_recovery(d.info, d.baseline, RulePolicy(), budget, MatrixExecutor(d.matrix))
    live = run_recovery(d.info, d.baseline, RulePolicy(), budget,
                        LiveExecutor(CalculiXAdapter(), row["deck_path"], os.path.join(runs_root, c), d.info,
                                     reaction_set=REACTION_SET, verification_context=ctx))
    acts = lambda r: [x.get("action_id") for x in r.decisions if x["kind"] != "stop"]
    outs = lambda r: [x.get("outcome") for x in r.decisions if x["kind"] != "stop"]
    return {"case_id": c, "replay_actions": acts(replay), "live_actions": acts(live),
            "replay_outcomes": outs(replay), "live_outcomes": outs(live),
            "replay_final": replay.final_state, "live_final": live.final_state,
            "replay_cost_s": round(replay.cost_s, 2), "live_cost_s": round(live.cost_s, 2),
            "same_actions": acts(replay) == acts(live), "same_final_state": replay.final_state == live.final_state}


def live_check(db_path: str, runs_root: str, out_json: str, n_cases: int = 8, seed: int = 5,
               workers: int = 4) -> Dict[str, Any]:
    from concurrent.futures import ProcessPoolExecutor
    st = Store(db_path)
    cases, _ = load_cases(st)
    rec = recovery_cases(cases)
    sample = sorted(random.Random(seed).sample(rec, min(n_cases, len(rec))))
    # second, declared stratum: every case that the replay of policy B recovers with a verified solution
    # (a random sample of a set with few recoverable failures may contain none)
    budget = load_budget()
    recovered = sorted(c for c in rec if run_recovery(cases[c].info, cases[c].baseline, RulePolicy(), budget,
                                                     MatrixExecutor(cases[c].matrix)).final_state
                       == "recovered_verified")
    stratum = {c: "random_sample" for c in sample}
    for c in recovered:
        stratum.setdefault(c, "replay_recovered")
    sample = sorted(stratum)
    _tol, tol_hash = load_tolerances()
    with ProcessPoolExecutor(workers) as pool:
        rows = list(pool.map(_one, [(db_path, runs_root, c) for c in sample]))
    for r in rows:
        r["stratum"] = stratum[r["case_id"]]
    res = {"policy": "B_rules", "budget": budget.to_dict(), "tolerances_hash": tol_hash, "seed": seed,
           "strata": {"random_sample": f"{n_cases} recovery cases drawn with seed {seed}",
                      "replay_recovered": "all other recovery cases that the replay of B recovers (verified)"},
           "cases": rows,
           "agreement_actions": sum(r["same_actions"] for r in rows),
           "agreement_final": sum(r["same_final_state"] for r in rows), "n": len(rows)}
    os.makedirs(os.path.dirname(os.path.abspath(out_json)), exist_ok=True)
    with open(out_json, "w") as fh:
        json.dump(res, fh, indent=1)
    return res


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--db", default="work/benchmark/convergelab.sqlite")
    p.add_argument("--runs", default="work/live_check")
    p.add_argument("--out", default="results/live_check.json")
    p.add_argument("--n", type=int, default=8)
    p.add_argument("--workers", type=int, default=4)
    a = p.parse_args()
    r = live_check(a.db, a.runs, a.out, a.n, workers=a.workers)
    print(f"actions agree {r['agreement_actions']}/{r['n']}, final state agrees {r['agreement_final']}/{r['n']}")
