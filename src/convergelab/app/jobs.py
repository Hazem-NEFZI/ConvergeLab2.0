"""Background solver jobs started from the local web app.

Three kinds of job, the solver ones only after the user confirmed in the browser:

``run``      run an input deck as written, in a fresh immutable run directory,
             with the early-warning score computed live from its logs;
``recover``  the 1.0 recovery loop (policy A, B or D) for a deck, every attempt
             in its own fresh run directory, physics frozen, budget enforced;
``lab``      one ``convergelab`` command (see :mod:`convergelab.app.lab`), run as
             ``python -m convergelab`` without a shell, its output shown live.

One job runs at a time: a tool running next to a benchmark would slow its solver
runs and could change which of them reach their time limit.

A job can be stopped by the user.  For ``run`` and ``recover`` the solver process
group is killed by the adapter's monitor hook.  For ``lab`` the command and its
worker processes are frozen and killed first, then the solver processes they
started, so a stopped solver run is never recorded as a result (a benchmark
started again with the same work folder re-runs what is missing).  Original
inputs and earlier run directories are never modified.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
import traceback
import uuid
from collections import deque
from typing import Any, Dict, List, Optional

LOG_LINES = 4000  # lines of command output kept per job (the oldest are dropped)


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
        self.uses_solver = kind in ("run", "recover") or bool(params.get("solver"))
        self.output: "deque[str]" = deque(maxlen=LOG_LINES)
        self.output_dropped = 0
        self.proc: Optional[subprocess.Popen] = None
        self.returncode: Optional[int] = None

    def say(self, msg: str) -> None:
        with self.lock:
            self.log.append(time.strftime("%H:%M:%S ") + msg)

    def out(self, line: str) -> None:
        with self.lock:
            if len(self.output) == self.output.maxlen:
                self.output_dropped += 1
            self.output.append(line)

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            return {"id": self.id, "kind": self.kind, "state": self.state, "params": self.params,
                    "elapsed_s": round((self.finished or time.time()) - self.created, 1), "log": list(self.log),
                    "attempts": list(self.attempts), "current_run_dir": self.current_run_dir,
                    "result": self.result, "error": self.error, "stop_requested": self.stop_requested,
                    "output": list(self.output), "output_dropped": self.output_dropped, "returncode": self.returncode}


def _children_map() -> Dict[int, List[int]]:
    """Parent pid -> child pids of every process visible to this user (Linux /proc, else ``ps``)."""
    kids: Dict[int, List[int]] = {}
    if os.path.isdir("/proc/self"):
        for d in os.listdir("/proc"):
            if not d.isdigit():
                continue
            try:
                with open(f"/proc/{d}/stat", "rb") as fh:
                    stat = fh.read().decode("latin-1")
                ppid = int(stat[stat.rindex(")") + 2:].split()[1])
            except (OSError, ValueError, IndexError):
                continue
            kids.setdefault(ppid, []).append(int(d))
        return kids
    try:
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return kids
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            kids.setdefault(int(parts[1]), []).append(int(parts[0]))
    return kids


def descendants(pid: int) -> List[int]:
    kids, out, stack = _children_map(), [], [pid]
    while stack:
        for c in kids.get(stack.pop(), []):
            out.append(c)
            stack.append(c)
    return out


def kill_tree(proc: subprocess.Popen) -> None:
    """Stop a command started in its own session, and every process it started.

    The command's process group (the command and its worker processes) is frozen first, so it cannot start
    new solver runs; the solver processes, which run in their own sessions, are listed; the command's group is
    killed before them, so no stopped solver run is recorded as a result; then the solver processes are killed.
    """
    if not hasattr(os, "killpg"):  # not POSIX
        proc.kill()
        return
    try:
        os.killpg(proc.pid, signal.SIGSTOP)
    except (ProcessLookupError, PermissionError):
        pass
    procs = descendants(proc.pid)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    for p in procs:
        try:
            if os.getpgid(p) == p:
                os.killpg(p, signal.SIGKILL)
            else:
                os.kill(p, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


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
    def __init__(self, runs_root: str, bundle, allow_execute: bool = True, cwd: Optional[str] = None):
        self.runs_root = os.path.abspath(runs_root)
        self.bundle = bundle
        self.allow_execute = allow_execute
        self.cwd = os.path.abspath(cwd or os.getcwd())
        self.jobs: Dict[str, Job] = {}
        self.lock = threading.Lock()

    def busy(self) -> bool:
        return any(j.state in ("queued", "running") for j in self.jobs.values())

    def _admit(self, job: Job) -> None:
        """Register a job, or refuse it while another one runs (checked and registered under one lock)."""
        with self.lock:
            if self.busy():
                raise RuntimeError("another job is still running; stop it or wait for it to finish")
            self.jobs[job.id] = job

    def start(self, kind: str, params: Dict[str, Any]) -> Job:
        if not self.allow_execute:
            raise PermissionError("solver execution is disabled in this app session (--no-execute)")
        deck = params.get("deck")
        if not deck or not os.path.isfile(deck):
            raise FileNotFoundError(f"input deck not found: {deck!r}")
        job = Job(kind, params)
        self._admit(job)
        threading.Thread(target=self._run, args=(job,), daemon=True).start()
        return job

    def start_command(self, spec: Dict[str, Any]) -> Job:
        """Start one checked lab command (``spec`` from :func:`convergelab.app.lab.build`)."""
        if spec.get("solver") and not self.allow_execute:
            raise PermissionError("solver execution is disabled in this app session (--no-execute)")
        job = Job("lab", spec)
        self._admit(job)
        threading.Thread(target=self._run_command, args=(job,), daemon=True).start()
        return job

    def stop(self, job: Job) -> None:
        job.stop_requested = True
        job.say("stop requested")
        proc = job.proc
        if proc is not None and proc.poll() is None:
            kill_tree(proc)

    def get(self, job_id: str) -> Optional[Job]:
        return self.jobs.get(job_id)

    def _run_command(self, job: Job) -> None:
        import convergelab
        spec = job.params
        job.state = "running"
        try:
            for p in spec.get("make_parents") or []:
                os.makedirs(p, exist_ok=True)
            pkg_parent = os.path.dirname(os.path.dirname(os.path.abspath(convergelab.__file__)))
            env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8",
                   "PYTHONPATH": os.pathsep.join([pkg_parent] + [x for x in os.environ.get("PYTHONPATH", "")
                                                                 .split(os.pathsep) if x])}
            cmd = [sys.executable, "-m", "convergelab", *spec["argv"]]
            job.say("convergelab " + " ".join(spec["argv"]))
            with job.lock:
                if job.stop_requested:
                    raise RuntimeError("stopped before it started")
                job.proc = subprocess.Popen(cmd, cwd=self.cwd, env=env, stdin=subprocess.DEVNULL,
                                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                            start_new_session=True)
            self._pump(job, job.proc)
            rc = job.proc.wait()
            job.returncode = rc
            job.result = {"returncode": rc, "outputs": [{"path": p, "exists": os.path.exists(p)}
                                                        for p in spec.get("outputs") or []]}
            if job.stop_requested:
                job.state = "stopped"
                job.say("stopped by you")
            elif rc == 0:
                job.state = "done"
                job.say("finished")
            else:
                last = next((x for x in reversed(job.output) if x.strip()), "")
                job.error = f"the command ended with exit code {rc}" + (f": {last.strip()}" if last else "")
                job.say("ERROR " + job.error)
                job.state = "error"
        except Exception as exc:  # reported to the browser, never swallowed
            job.error = f"{type(exc).__name__}: {exc}"
            job.say("ERROR " + job.error)
            job.state = "stopped" if job.stop_requested else "error"
        finally:
            job.finished = time.time()

    @staticmethod
    def _pump(job: Job, proc: subprocess.Popen) -> None:
        """Copy the command's output into the job, line by line (a carriage return also ends a line)."""
        fd = proc.stdout.fileno()
        buf = b""
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            buf += chunk
            hold = b"\r" if buf.endswith(b"\r") else b""  # may be the first half of a \r\n split across reads
            if hold:
                buf = buf[:-1]
            parts = buf.replace(b"\r\n", b"\n").replace(b"\r", b"\n").split(b"\n")
            buf = parts.pop() + hold
            for line in parts:
                job.out(line.decode("utf-8", "replace"))
        buf = buf.rstrip(b"\r")
        if buf:
            job.out(buf.decode("utf-8", "replace"))
        proc.stdout.close()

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
