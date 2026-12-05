"""Background solver jobs started from the local web app.

Two kinds of job, both only after the user confirmed in the browser:

``run``      run an input deck as written, in a fresh immutable run directory,
             with the early-warning score computed live from its logs;
``recover``  the 1.0 recovery loop (policy A, B or D) for a deck, every attempt
             in its own fresh run directory, physics frozen, budget enforced.

A job can be stopped by the user; the solver process group is then killed by
the adapter's monitor hook.  Original inputs and earlier run directories are
never modified.
"""
from __future__ import annotations

import os
import threading
import time
import traceback
import uuid
from typing import Any, Dict, List, Optional


class Job:
    def __init__(self, kind: str, params: Dict[str, Any]):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.params = params
        self.state = "queued"
        self.created = time.time()
        self.finished: Optional[float] = None
        self.log: List[str] = []
        self.attempts: List[Dict[str, Any]] = []
        self.current_run_dir: Optional[str] = None
        self.result: Optional[Dict[str, Any]] = None
        self.error: Optional[str] = None
        self.stop_requested = False
        self.lock = threading.Lock()

    def say(self, msg: str) -> None:
        with self.lock:
            self.log.append(time.strftime("%H:%M:%S ") + msg)

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            return {"id": self.id, "kind": self.kind, "state": self.state, "params": self.params,
                    "elapsed_s": round((self.finished or time.time()) - self.created, 1), "log": list(self.log),
                    "attempts": list(self.attempts), "current_run_dir": self.current_run_dir,
                    "result": self.result, "error": self.error, "stop_requested": self.stop_requested}


class MonitoredExecutor:
    """Executor for :func:`convergelab.orchestrator.run_recovery` that records the live run directory and can be
    stopped from the app."""

    def __init__(self, job: Job, adapter, source: str, runs_root: str, case_id: str):
        self.job, self.ad, self.source, self.runs_root, self.case_id = job, adapter, source, runs_root, case_id

    def run(self, action_id: str, timeout_s: float):
        return run_attempt(self.job, self.ad, self.source, self.runs_root, self.case_id, action_id, timeout_s)


def run_attempt(job: Job, ad, source: str, runs_root: str, case_id: str, action_id: str, timeout_s: float):
    from ..model import AttemptOutcome
    run_dir = os.path.join(runs_root, f"{case_id}__{action_id}__{uuid.uuid4().hex[:8]}")
    prep = ad.prepare_run(source, run_dir, action_id=None if action_id == "baseline" else action_id)
    with job.lock:
        job.current_run_dir = run_dir
    job.say(f"started {action_id} in {run_dir}")
    ex = ad.execute_run(prep, timeout_s=timeout_s, monitor=lambda _rd, _el: job.stop_requested)
    log = ad.parse_run(run_dir, prep.job, ex)
    sig = ad.extract_signature(log, None, None)
    ver = ad.verify_result(run_dir, log, {})
    o = AttemptOutcome(f"{case_id}:{action_id}:{uuid.uuid4().hex[:8]}", case_id, action_id, prep.mode, run_dir,
                       ver.process_completed, ver.solver_converged, ex.return_code, ex.wall_time_s, ex.cpu_time_s,
                       ex.queue_time_s, sig, ver, {"timed_out": ex.timed_out, "input_sha256": prep.input_sha256,
                                                   "stopped_by_user": ex.stopped_by_monitor})
    entry = {"action": action_id, "run_dir": run_dir, "converged": o.solver_converged,
             "verification": ver.state.value, "category": sig.category.value, "cpu_s": ex.cpu_time_s,
             "wall_s": round(ex.wall_time_s, 2), "stopped_by_user": ex.stopped_by_monitor,
             "timed_out": ex.timed_out, "terminal_message": sig.terminal_message}
    with job.lock:
        job.attempts.append(entry)
    job.say(f"{action_id}: {'converged' if o.solver_converged else 'did not converge'} "
            f"({ver.state.value}; {ex.cpu_time_s or 0:.1f} CPU-s)" + (" - stopped by you" if ex.stopped_by_monitor else ""))
    return o


class JobManager:
    def __init__(self, runs_root: str, bundle, allow_execute: bool = True):
        self.runs_root = os.path.abspath(runs_root)
        self.bundle = bundle
        self.allow_execute = allow_execute
        self.jobs: Dict[str, Job] = {}
        self.lock = threading.Lock()

    def busy(self) -> bool:
        return any(j.state in ("queued", "running") for j in self.jobs.values())

    def start(self, kind: str, params: Dict[str, Any]) -> Job:
        if not self.allow_execute:
            raise PermissionError("solver execution is disabled in this app session (--no-execute)")
        if self.busy():
            raise RuntimeError("another job is still running; stop it or wait for it to finish")
        deck = params.get("deck")
        if not deck or not os.path.isfile(deck):
            raise FileNotFoundError(f"input deck not found: {deck!r}")
        job = Job(kind, params)
        with self.lock:
            self.jobs[job.id] = job
        threading.Thread(target=self._run, args=(job,), daemon=True).start()
        return job

    def get(self, job_id: str) -> Optional[Job]:
        return self.jobs.get(job_id)

    def _run(self, job: Job) -> None:
        from ..adapters.calculix import CalculiXAdapter
        job.state = "running"
        try:
            os.makedirs(self.runs_root, exist_ok=True)
            ad = CalculiXAdapter()
            p = job.params
            cid = os.path.splitext(os.path.basename(p["deck"]))[0]
            timeout = float(p.get("timeout_s") or 600.0)
            if job.kind == "run":
                o = run_attempt(job, ad, p["deck"], self.runs_root, cid, "baseline", timeout)
                job.result = {"converged": o.solver_converged, "run_dir": o.run_dir,
                              "verification": o.verification.state.value if o.verification else None}
            elif job.kind == "recover":
                job.result = self._recover(job, ad, cid)
            else:
                raise ValueError(job.kind)
            job.state = "stopped" if job.stop_requested else "done"
        except Exception as exc:  # reported to the browser, never swallowed
            job.error = f"{type(exc).__name__}: {exc}"
            job.say("ERROR " + job.error)
            job.say(traceback.format_exc().strip().splitlines()[-1])
            job.state = "error"
        finally:
            job.finished = time.time()

    def _recover(self, job: Job, ad, cid: str) -> Dict[str, Any]:
        from ..adapters.calculix.parsers import RESIDUAL_DEFINITION
        from ..experiments.evaluate import load_budget
        from ..orchestrator import CaseInfo, run_recovery
        from ..policies import FixedSequencePolicy, RulePolicy
        from ..policies.learned import LearnedPolicy
        from ..predict.service import case_inputs, supported_actions
        p = job.params
        budget = load_budget()
        text = open(p["deck"], encoding="latin-1").read()
        case = CaseInfo(cid, "unknown", cid, "calculix", RESIDUAL_DEFINITION, supported_actions(text))
        if p.get("baseline_run"):
            from ..model import AttemptOutcome
            from ..predict.service import _baseline_outcome, detect_job
            _log, _sig, base = _baseline_outcome(p["baseline_run"], detect_job(p["baseline_run"]))
            base = AttemptOutcome(f"{cid}:baseline", cid, "baseline", "full_rerun", p["baseline_run"],
                                  base.process_completed, base.solver_converged, base.return_code, base.wall_time_s,
                                  base.cpu_time_s, base.queue_time_s, base.signature, base.verification, base.extra)
            job.say(f"failed run taken from {p['baseline_run']}")
        else:
            base = run_attempt(job, ad, p["deck"], self.runs_root, cid, "baseline", budget.per_attempt_timeout_s)
        if job.stop_requested:
            return {"final_state": "stopped by user"}
        name = (p.get("policy") or "B").upper()
        if name == "A":
            pol = FixedSequencePolicy()
        elif name == "B":
            pol = RulePolicy()
        elif name == "D":
            pol = LearnedPolicy.from_doc(self.bundle.policy_doc, self.bundle.get("action_success"),
                                         {cid: case_inputs(base.signature, text, os.path.dirname(p["deck"]))})
        else:
            raise ValueError("policy must be A, B or D in the app (C needs a history database: use the CLI)")
        job.say(f"recovery with policy {pol.name}; budget {budget.max_attempts} attempts, {budget.max_cost_s:g} CPU-s")
        res = run_recovery(case, base, pol, budget, MonitoredExecutor(job, ad, p["deck"], self.runs_root, cid))
        job.say(f"final state: {res.final_state} ({res.stop_reason})")
        return {"final_state": res.final_state, "stop_reason": res.stop_reason, "cost_s": res.cost_s,
                "attempts_used": res.attempts_used, "manual_review": res.manual_review,
                "decisions": [{"kind": d["kind"], "action_id": d.get("action_id"), "outcome": d.get("outcome"),
                               "why": (d.get("rationale") or {}).get("why_ranked") or
                               (d.get("rationale") or {}).get("reason")} for d in res.decisions]}
