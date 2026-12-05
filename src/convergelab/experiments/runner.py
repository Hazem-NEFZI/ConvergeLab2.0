"""Benchmark runner: cases -> baselines -> full action matrix -> references -> verification.

Every action is executed from the *same initial state* (the as-submitted deck
of the case), each in its own immutable run directory, so policies can later
be compared on identical outcomes.  The runner is idempotent: work already
recorded in the database is skipped; a run directory left without a manifest
by an interrupted run is renamed (never deleted) and the run is repeated.

Stages (``run_pipeline``):

1. ``generate``    write the decks (read-only) and register the cases
2. ``baseline``    run every case as submitted
3. ``matrix``      run every supported numerical action for every case whose
                   baseline is not a verified solution
4. ``reference``   two refined runs for every case with at least one converged
                   attempt; reliability = agreement of the two
5. ``verify``      verify every converged attempt with the frozen tolerances
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml

from ..actions import NUMERICAL_ACTIONS
from ..adapters.calculix import CalculiXAdapter
from ..adapters.calculix.actions import applicability
from ..adapters.calculix.adapter import JOB, _probe
from ..benchmarks.compression import write_deck
from ..database import Store
from ..model import AttemptOutcome, FailureSignature, VerificationResult
from ..orchestrator import needs_recovery
from ..verification import verify
from .cases import CaseDef
from .reference import REFERENCE_SETTINGS, compare_references, reference_data, reference_deck

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
MATRIX_TIMEOUT_S = 300.0
REFERENCE_TIMEOUT_S = 1200.0
REACTION_SET = "PTOP"


def load_tolerances(path: Optional[str] = None) -> Tuple[Dict[str, float], str]:
    path = path or os.path.join(DATA_DIR, "tolerances.yaml")
    raw = open(path, "rb").read()
    return yaml.safe_load(raw), hashlib.sha256(raw).hexdigest()[:16]


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


# ---------------------------------------------------------------------------- (de)serialization
def outcome_to_dict(o: AttemptOutcome) -> Dict[str, Any]:
    d = {k: getattr(o, k) for k in ("attempt_id", "case_id", "action_id", "mode", "run_dir", "process_completed",
                                    "solver_converged", "return_code", "wall_time_s", "cpu_time_s", "queue_time_s",
                                    "extra")}
    d["signature"] = o.signature.to_dict() if o.signature else None
    d["verification"] = o.verification.to_dict() if o.verification else None
    return d


def outcome_from_dict(d: Dict[str, Any]) -> AttemptOutcome:
    d = dict(d)
    d["signature"] = FailureSignature.from_dict(d["signature"]) if d.get("signature") else None
    d["verification"] = VerificationResult.from_dict(d["verification"]) if d.get("verification") else None
    return AttemptOutcome(**d)


# ---------------------------------------------------------------------------- worker
def _job(job: Dict[str, Any]) -> Dict[str, Any]:
    """Run one attempt in a worker process; returns a serialized AttemptOutcome."""
    try:
        ad = CalculiXAdapter()
        rd = job["run_dir"]
        if os.path.isdir(rd) and not os.path.exists(os.path.join(rd, "manifest.json")):
            os.rename(rd, f"{rd}.incomplete-{int(time.time())}")
        if not os.path.isdir(rd):
            action = None if job["action_id"] in ("baseline",) or job["purpose"] == "reference" else job["action_id"]
            prep = ad.prepare_run(job["source"], rd, action_id=action)
            ex = ad.execute_run(prep, timeout_s=job["timeout_s"])
            lg = ad.parse_run(rd, JOB, ex)
            mode, input_sha, timed_out = prep.mode, prep.input_sha256, ex.timed_out
        else:  # completed earlier (manifest present) but not recorded: parse only
            lg = ad.parse_run(rd, JOB)
            man = json.load(open(os.path.join(rd, "manifest.json")))
            mode, input_sha, timed_out = man.get("mode", "full_rerun"), man.get("input_sha256"), man.get("timed_out")
        sig = ad.extract_signature(lg, job["family"], ad.reaction_history(rd, REACTION_SET))
        ver = verify(rd, lg, {})  # preliminary (no reference yet); replaced in the verify stage
        o = AttemptOutcome(attempt_id=f"{job['case_id']}:{job['action_id']}:{job['purpose']}",
                           case_id=job["case_id"], action_id=job["action_id"], mode=mode, run_dir=rd,
                           process_completed=ver.process_completed, solver_converged=ver.solver_converged,
                           return_code=lg.return_code, wall_time_s=lg.wall_time_s, cpu_time_s=lg.cpu_time_s,
                           queue_time_s=lg.queue_time_s, signature=sig, verification=ver,
                           extra={"timed_out": bool(timed_out), "input_sha256": input_sha})
        return {"ok": True, "purpose": job["purpose"], "outcome": outcome_to_dict(o)}
    except Exception as exc:  # recorded, never silently dropped
        return {"ok": False, "job": job, "error": f"{type(exc).__name__}: {exc}", "tb": traceback.format_exc()}


# ---------------------------------------------------------------------------- pipeline
class BenchmarkRunner:
    def __init__(self, work: str, cases: List[CaseDef], workers: int = 4, matrix_timeout_s: float = MATRIX_TIMEOUT_S,
                 reference_timeout_s: float = REFERENCE_TIMEOUT_S, tolerances_path: Optional[str] = None,
                 share_references_by_physics: bool = False):
        self.work = os.path.abspath(work)
        os.makedirs(self.work, exist_ok=True)
        self.cases = {c.case_id: c for c in cases}
        self.workers = workers
        self.matrix_timeout_s = matrix_timeout_s
        self.reference_timeout_s = reference_timeout_s
        self.store = Store(os.path.join(self.work, "convergelab.sqlite"))
        self.tol, self.tol_hash = load_tolerances(tolerances_path)
        self.failures: List[Dict[str, Any]] = []
        # experiment 2: cases that differ only in as-submitted numerics share one reference solution
        self.share_references_by_physics = share_references_by_physics

    # paths
    def deck_path(self, case_id: str, suffix: str = "") -> str:
        return os.path.join(self.work, "cases", f"{case_id}{suffix}.inp")

    def run_dir(self, case_id: str, action_id: str) -> str:
        return os.path.join(self.work, "runs", case_id, action_id)

    # ------------------------------------------------------------------ stages
    def generate(self) -> None:
        os.makedirs(os.path.join(self.work, "cases"), exist_ok=True)
        for c in self.cases.values():
            p = self.deck_path(c.case_id)
            text = write_deck(c.spec, c.case_id)
            if os.path.exists(p):
                if open(p, encoding="latin-1").read() != text:
                    raise RuntimeError(f"deck {p} exists with different content (case definitions changed?)")
            else:
                with open(p, "w", encoding="latin-1") as fh:
                    fh.write(text)
                os.chmod(p, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
            sha = hashlib.sha256(text.encode("latin-1")).hexdigest()
            self.store.add_case(c.case_id, c.family, c.group_id, "calculix", c.spec.to_dict(), p, sha,
                                c.spec.physics_hash(), "generated-benchmark")
        self.store.add_experiment("benchmark-config", "benchmark", {
            "cases": sorted(self.cases), "matrix_timeout_s": self.matrix_timeout_s,
            "reference_timeout_s": self.reference_timeout_s, "reference_settings": REFERENCE_SETTINGS,
            "tolerances": self.tol, "tolerances_sha256_16": self.tol_hash, "actions": list(NUMERICAL_ACTIONS),
            "solver": _probe(CalculiXAdapter().executable)})
        log(f"generated {len(self.cases)} cases in {self.work}")

    def supported_actions(self, case_id: str) -> Tuple[str, ...]:
        text = open(self.deck_path(case_id), encoding="latin-1").read()
        lin = _probe(CalculiXAdapter().executable)["linear_solvers"]
        return tuple(a for a in NUMERICAL_ACTIONS if applicability(text, a, lin)[0])

    def _execute(self, jobs: List[Dict[str, Any]], label: str) -> None:
        jobs = [j for j in jobs if not self.store.has_attempt(j["case_id"], j["action_id"], j["purpose"])]
        if not jobs:
            log(f"{label}: nothing to do")
            return
        log(f"{label}: {len(jobs)} runs on {self.workers} workers")
        t0, done = time.time(), 0
        with ProcessPoolExecutor(self.workers) as pool:
            futs = [pool.submit(_job, j) for j in jobs]
            for f in as_completed(futs):
                r = f.result()
                done += 1
                if not r["ok"]:
                    self.failures.append(r)
                    log(f"  ERROR {r['job']['case_id']} {r['job']['action_id']}: {r['error']}")
                    continue
                o = outcome_from_dict(r["outcome"])
                self.store.add_attempt(o, r["purpose"], o.extra.get("input_sha256"), o.extra.get("timed_out", False))
                if done % 20 == 0 or done == len(jobs):
                    log(f"  {label} {done}/{len(jobs)} ({time.time() - t0:.0f}s)")

    def stage_baseline(self) -> None:
        self._execute([{"case_id": c, "action_id": "baseline", "purpose": "baseline", "source": self.deck_path(c),
                        "run_dir": self.run_dir(c, "baseline"), "timeout_s": self.matrix_timeout_s,
                        "family": self.cases[c].family} for c in sorted(self.cases)], "baseline")

    def _baseline(self, case_id: str):
        rows = self.store.attempts(case_id, "baseline")
        return Store.row_to_outcome(rows[0]) if rows else None

    def cases_needing_recovery(self) -> List[str]:
        out = []
        for c in sorted(self.cases):
            b = self._baseline(c)
            if b is None:
                continue
            if needs_recovery(b):
                out.append(c)
        return out

    def stage_matrix(self) -> None:
        jobs = []
        for c in self.cases_needing_recovery():
            for a in self.supported_actions(c):
                jobs.append({"case_id": c, "action_id": a, "purpose": "matrix", "source": self.deck_path(c),
                             "run_dir": self.run_dir(c, a), "timeout_s": self.matrix_timeout_s,
                             "family": self.cases[c].family})
        self._execute(jobs, "matrix")

    def _reference_groups(self) -> List[List[str]]:
        if not self.share_references_by_physics:
            return [[c] for c in sorted(self.cases)]
        groups: Dict[str, List[str]] = {}
        for c in sorted(self.cases):
            groups.setdefault(self.cases[c].spec.physics_hash(), []).append(c)
        return [sorted(v) for _k, v in sorted(groups.items())]

    def stage_reference(self) -> None:
        """Two refined reference runs per physical model (per case unless references are shared by physics).

        The reference decks override every numerical setting, so a reference depends only on the physics."""
        jobs = []
        groups = self._reference_groups()
        for members in groups:
            if not any(r["solver_converged"] for c in members for r in self.store.attempts(c)
                       if r["purpose"] in ("baseline", "matrix")):
                continue
            c = members[0]
            src = open(self.deck_path(c), encoding="latin-1").read()
            for ref, frac in REFERENCE_SETTINGS.items():
                p = self.deck_path(c, "." + ref)
                if not os.path.exists(p):
                    with open(p, "w", encoding="latin-1") as fh:
                        fh.write(reference_deck(src, frac))
                    os.chmod(p, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
                jobs.append({"case_id": c, "action_id": ref, "purpose": "reference", "source": p,
                             "run_dir": self.run_dir(c, ref), "timeout_s": self.reference_timeout_s,
                             "family": self.cases[c].family})
        self._execute(jobs, "reference")
        for members in groups:
            c = members[0]
            refs = {r["action_id"]: r for r in self.store.attempts(c, "reference")}
            if len(refs) < 2:
                continue
            data = {}
            for name, r in refs.items():
                p = os.path.join(r["run_dir"], f"{JOB}.dat")
                data[name] = reference_data(open(p, encoding="latin-1").read(), self.cases[c].spec) \
                    if r["solver_converged"] and os.path.exists(p) else None
            cmp = compare_references(data.get("reference_fine"), data.get("reference_finer"), self.tol)
            ref = data.get("reference_finer") or {}
            for m in members:
                self.store.set_reference(m, bool(cmp["reliable"]), {**ref, "comparison": cmp,
                                                                     "source": "reference_finer", "reference_case": c})

    def stage_verify(self) -> None:
        ad = CalculiXAdapter()
        n = 0
        for c in sorted(self.cases):
            ref = self.store.reference(c)
            ctx = {"benchmark": self.cases[c].spec.to_dict(), "reference": ref, "tolerances": self.tol}
            for r in self.store.attempts(c):
                if r["purpose"] not in ("baseline", "matrix"):
                    continue
                lg = ad.parse_run(r["run_dir"], JOB)
                v = verify(r["run_dir"], lg, ctx)
                self.store.set_verification(r["attempt_id"], v, self.tol_hash)
                n += 1
        log(f"verify: {n} attempts verified with tolerances {self.tol_hash}")

    def run_pipeline(self, stages: Iterable[str] = ("generate", "baseline", "matrix", "reference", "verify")) -> None:
        stages = list(stages)
        if "generate" in stages:
            self.generate()
        if "baseline" in stages:
            self.stage_baseline()
        prev = -1
        for _ in range(3):  # converged-but-failed baselines need a matrix after the first verification
            if "matrix" in stages:
                self.stage_matrix()
            n = len(self.store.attempts(purpose="matrix"))
            if n == prev:
                break
            prev = n
            if "reference" in stages:
                self.stage_reference()
            if "verify" in stages:
                self.stage_verify()
        if self.failures:
            with open(os.path.join(self.work, "runner_errors.json"), "w") as fh:
                json.dump(self.failures, fh, indent=1, default=str)
            log(f"{len(self.failures)} runner errors written to runner_errors.json")


def select_case_set(name: str, smoke: bool = False) -> List[CaseDef]:
    from .cases import build_case_set, smoke_case_set
    if name == "exp2":
        from .cases2 import build_numerics_case_set
        return build_numerics_case_set()
    if name == "exp3":
        from .cases3 import build_holdout_case_set
        return build_holdout_case_set()
    if name == "exp4":
        from .cases4 import build_holdout4_case_set
        return build_holdout4_case_set()
    return smoke_case_set() if smoke else build_case_set()


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    p = argparse.ArgumentParser(description="Run the ConvergeLab CalculiX benchmark pipeline")
    p.add_argument("--work", default="work/benchmark")
    p.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2)))
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--case-set", choices=("exp1", "exp2", "exp3", "exp4"), default="exp1",
                   help="exp1: 168-case benchmark; exp2: as-submitted numerics experiment (data/exp2_physics.json); "
                        "exp3: held-out test set for the 2.0 models (docs/experiment3_protocol.md); "
                        "exp4: held-out test set for the 2.1 models (docs/experiment4_protocol.md)")
    p.add_argument("--stages", default="generate,baseline,matrix,reference,verify")
    a = p.parse_args(argv)
    cases = select_case_set(a.case_set, a.smoke)
    BenchmarkRunner(a.work, cases, a.workers, share_references_by_physics=a.case_set in ("exp2", "exp3", "exp4")).run_pipeline(
        a.stages.split(","))
    return 0


if __name__ == "__main__":
    sys.exit(main())
