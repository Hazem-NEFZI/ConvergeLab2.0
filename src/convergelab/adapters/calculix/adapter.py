"""CalculiX (ccx) adapter -- the one adapter in this repository that executes a real solver."""
from __future__ import annotations

import functools
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from typing import Any, Dict, Iterable, List, Optional

from ...actions import CATALOG, NUMERICAL
from ...diagnostics import extract_signature
from ...model import FailureSignature, RunLog, VerificationResult
from ..base import (AdapterCapabilities, ExecutionResult, Monitor, PreparedRun, RecoveryPlan, SolverAdapter,
                    create_run_dir, freeze_run_dir, sha256_file)
from .actions import UnsupportedActionError, applicability, apply_action
from .deck import Deck, unified_diff
from .parsers import RESIDUAL_DEFINITION, parse_dat, parse_run_dir

JOB = "job"

_PROBE_DECK = """*NODE, NSET=NALL
1,0,0,0
2,1,0,0
3,1,1,0
4,0,1,0
5,0,0,1
6,1,0,1
7,1,1,1
8,0,1,1
*ELEMENT, TYPE=C3D8, ELSET=EALL
1,1,2,3,4,5,6,7,8
*NSET,NSET=FIX
1,2,3,4
*NSET,NSET=TOP
5,6,7,8
*BOUNDARY
FIX,1,3
*MATERIAL,NAME=M
*ELASTIC
1000.,0.3
*SOLID SECTION,ELSET=EALL,MATERIAL=M
*STEP
*STATIC{solver}
*CLOAD
TOP,3,1.
*END STEP
"""


@functools.lru_cache(maxsize=8)
def _probe(executable: str) -> Dict[str, Any]:
    info: Dict[str, Any] = {"version": None, "linear_solvers": []}
    try:
        out = subprocess.run([executable, "-v"], capture_output=True, text=True, timeout=30).stdout
        m = re.search(r"Version\s+([0-9][0-9.]*)", out)
        info["version"] = m.group(1) if m else None
    except (OSError, subprocess.TimeoutExpired):
        return info
    for solver in ("SPOOLES", "PARDISO", "PASTIX", "ITERATIVE SCALING", "ITERATIVE CHOLESKY"):
        with tempfile.TemporaryDirectory(prefix="convergelab_probe_") as d:
            with open(os.path.join(d, "p.inp"), "w") as fh:
                fh.write(_PROBE_DECK.format(solver=f",SOLVER={solver}"))
            try:
                r = subprocess.run([executable, "-i", "p"], cwd=d, capture_output=True, text=True, timeout=60,
                                   env={**os.environ, "OMP_NUM_THREADS": "1"})
            except (OSError, subprocess.TimeoutExpired):
                continue
            if r.returncode == 0 and "not linked" not in r.stdout:
                info["linear_solvers"].append(solver)
    return info


def restart_blockers(checkpoint_deck: str) -> List[str]:
    """Known reasons why ``*RESTART,READ`` from a checkpoint written by this deck fails.

    Observed with CalculiX ccx 2.21 (Ubuntu package 2.21-1): if the run that wrote the restart file
    requested element energy output (``*EL PRINT`` with ``ELSE``), the restarted run is killed by a
    segmentation fault while reading the restart file -- also with a minimal restart deck and with
    ``C3D8`` instead of ``C3D8I``; with stress output (``S``) instead of ``ELSE`` the restart works
    (``tests/test_solver_integration.py``).
    """
    out = []
    lines = checkpoint_deck.splitlines()
    for i, ln in enumerate(lines):
        if ln.strip().upper().startswith("*EL PRINT"):
            j = i + 1
            while j < len(lines) and not lines[j].lstrip().startswith("*"):
                if "ELSE" in [t.strip().upper() for t in lines[j].split(",")]:
                    out.append("the checkpoint run requested *EL PRINT ELSE output; ccx 2.21 crashes "
                               "(SIGSEGV) when restarting from such a restart file")
                    return out
                j += 1
    return out


class CalculiXAdapter(SolverAdapter):
    name = "calculix"

    def __init__(self, executable: str = "ccx", threads: int = 1, min_increment_floor: float = 1e-6):
        self.executable = shutil.which(executable) or executable
        self.threads = threads
        self.min_increment_floor = min_increment_floor

    # ------------------------------------------------------------- capabilities
    def inspect_capabilities(self) -> AdapterCapabilities:
        found = shutil.which(self.executable) is not None
        info = _probe(self.executable) if found else {"version": None, "linear_solvers": []}
        notes = [
            "Restart: *RESTART,WRITE stores results at the end of steps only; a recovery can restart from the last "
            "completed step (*RESTART,READ) with new step-level numerical settings. Restart inside a step is not "
            "possible. Restart is refused when the checkpoint run requested *EL PRINT ELSE output "
            "(ccx 2.21 crashes reading such a restart file; see restart_blockers).",
            "Monitoring: .sta/.cvg are written during the run and can be polled; settings cannot be changed while "
            "the solver runs (no API); the only online intervention is stopping the process.",
            "Residuals are CalculiX-normalized (largest residual force / time-averaged force, in %); they are not "
            "comparable with other solvers' residual norms.",
            "Line search only acts for face-to-face (SURFACE TO SURFACE) penalty contact.",
        ]
        if not found:
            notes.insert(0, f"executable {self.executable!r} not found: only log-only analysis is possible")
        lin = info["linear_solvers"]
        supported = [a for a, s in CATALOG.items() if s.category == NUMERICAL
                     and (a != "linear_solver_alt" or "ITERATIVE CHOLESKY" in lin)]
        return AdapterCapabilities(
            adapter=self.name, solver="CalculiX ccx", solver_version=info["version"],
            executable=self.executable if found else None, log_only_analysis=True, full_rerun=found,
            restart_from_checkpoint="step_boundary" if found else "none",
            monitoring_during_execution="log_polling" if found else "none", online_intervention=False,
            settings_change_after_restart="step-level numerical cards (*STATIC increments/solver, *CONTROLS "
                                          "TIME INCREMENTATION/LINE SEARCH, *STEP INC) of the restarted steps; "
                                          "model-definition data cannot change after restart",
            linear_solvers=lin, supported_actions=supported, residual_definition=RESIDUAL_DEFINITION,
            notes=notes, tested=found)

    # ------------------------------------------------------------- preparation
    def prepare_recovery(self, source: str, action_id: str, checkpoint: Optional[str] = None,
                         allow_physics_changes: bool = False) -> RecoveryPlan:
        text = open(source, encoding="latin-1").read()
        caps_lin = _probe(self.executable)["linear_solvers"] if shutil.which(self.executable) else ["SPOOLES"]
        ok, why = applicability(text, action_id, caps_lin)
        if not ok:
            return RecoveryPlan(action_id, "none", text, "", False, why, checkpoint)
        try:
            edited = apply_action(text, action_id, min_increment_floor=self.min_increment_floor,
                                  allow_physics_changes=allow_physics_changes, linear_solvers=caps_lin)
        except Exception as exc:  # unsupported / physics change / below floor
            return RecoveryPlan(action_id, "none", text, "", False, str(exc), checkpoint)
        mode = "restart" if checkpoint else "full_rerun"
        return RecoveryPlan(action_id, mode, edited, unified_diff(text, edited, os.path.basename(source)), True,
                            why, checkpoint)

    def prepare_run(self, source: str, run_dir: str, action_id: Optional[str] = None,
                    checkpoint: Optional[str] = None, restart_step: Optional[int] = None, **kw) -> PreparedRun:
        """Create an immutable run directory.

        ``checkpoint``: path of a previous run directory containing ``job.rout``;
        ``restart_step``: last completed step to restart from.
        """
        src_text = open(source, encoding="latin-1").read()
        src_sha = sha256_file(source)
        text = src_text
        if action_id and action_id != "baseline":
            lin = _probe(self.executable)["linear_solvers"]
            steps = None
            if checkpoint:
                steps = range(restart_step + 1, Deck(src_text).n_steps + 1)
            text = apply_action(src_text, action_id, steps=steps, min_increment_floor=self.min_increment_floor,
                                linear_solvers=lin)
        mode = "full_rerun"
        if checkpoint:  # all checks before the run directory is created
            if restart_step is None:
                raise UnsupportedActionError("restart requires restart_step (last completed step)")
            rout = os.path.join(checkpoint, f"{JOB}.rout")
            if not os.path.exists(rout):
                raise UnsupportedActionError(f"no restart file {rout}: the original run did not use *RESTART,WRITE")
            ck_inp = os.path.join(checkpoint, f"{JOB}.inp")
            blockers = restart_blockers(open(ck_inp, encoding="latin-1").read()) if os.path.exists(ck_inp) else \
                ["the input deck of the checkpoint run is missing: cannot check restart compatibility"]
            if blockers:
                raise UnsupportedActionError("restart from this checkpoint is not supported: " + "; ".join(blockers))
            d = Deck(text)
            if restart_step >= d.n_steps:
                raise UnsupportedActionError("nothing to restart: all steps completed")
        create_run_dir(run_dir)
        if checkpoint:
            d = Deck(text)
            keep = [b for b in d.blocks if b.step_index is not None and b.step_index > restart_step]
            lines = [f"*RESTART,READ,STEP={restart_step}"]
            for b in keep:
                lines.extend(b.render())
            text = "\n".join(lines) + "\n"
            shutil.copyfile(rout, os.path.join(run_dir, f"{JOB}.rin"))
            mode = "restart"
        inp = os.path.join(run_dir, f"{JOB}.inp")
        with open(inp, "w", encoding="latin-1") as fh:
            fh.write(text)
        with open(os.path.join(run_dir, "source.sha256"), "w") as fh:
            fh.write(f"{src_sha}  {os.path.abspath(source)}\n")
        return PreparedRun(run_dir=run_dir, job=JOB, input_path=inp, command=[self.executable, "-i", JOB],
                           action_id=action_id or "baseline", mode=mode, input_sha256=sha256_file(inp),
                           source_sha256=src_sha, env={"OMP_NUM_THREADS": str(self.threads)})

    # ------------------------------------------------------------- execution
    def execute_run(self, prepared: PreparedRun, timeout_s: float = 600.0,
                    monitor: Optional[Monitor] = None, poll_s: float = 0.2) -> ExecutionResult:
        env = {**os.environ, **prepared.env}
        stdout_path = os.path.join(prepared.run_dir, f"{prepared.job}.stdout")
        t0 = time.monotonic()
        timed_out = stopped = False
        with open(stdout_path, "w") as out:
            proc = subprocess.Popen(prepared.command, cwd=prepared.run_dir, stdout=out, stderr=subprocess.STDOUT,
                                    env=env, start_new_session=True)
            rusage = None
            status = None
            while True:
                pid, status, rusage = os.wait4(proc.pid, os.WNOHANG)
                if pid != 0:
                    break
                elapsed = time.monotonic() - t0
                if elapsed > timeout_s:
                    timed_out = True
                elif monitor is not None and monitor(prepared.run_dir, elapsed):
                    stopped = True
                if timed_out or stopped:
                    os.killpg(proc.pid, signal.SIGKILL)
                    pid, status, rusage = os.wait4(proc.pid, 0)
                    break
                time.sleep(poll_s)
            proc.returncode = os.waitstatus_to_exitcode(status)
        wall = time.monotonic() - t0
        rc = proc.returncode
        sig = -rc if rc is not None and rc < 0 else None
        cpu = (rusage.ru_utime + rusage.ru_stime) if rusage is not None else None
        result = ExecutionResult(return_code=rc, wall_time_s=wall, cpu_time_s=cpu, queue_time_s=0.0,
                                 timed_out=timed_out, killed_by_signal=sig, stopped_by_monitor=stopped)
        freeze_run_dir(prepared.run_dir, {
            "adapter": self.name, "command": prepared.command, "action_id": prepared.action_id,
            "mode": prepared.mode, "source_sha256": prepared.source_sha256, "input_sha256": prepared.input_sha256,
            "return_code": rc, "wall_time_s": wall, "cpu_time_s": cpu, "queue_time_s": 0.0,
            "queue_time_note": "local execution: no scheduler queue", "timed_out": timed_out,
            "stopped_by_monitor": stopped, "env": prepared.env,
        })
        return result

    # ------------------------------------------------------------- analysis
    def parse_run(self, run_dir: str, job: str = JOB, execution: Optional[ExecutionResult] = None) -> RunLog:
        log = parse_run_dir(run_dir, job)
        if execution is not None:
            log.return_code = execution.return_code
            log.timed_out = execution.timed_out or execution.stopped_by_monitor
            log.killed_by_signal = execution.killed_by_signal
            log.wall_time_s, log.cpu_time_s = execution.wall_time_s, execution.cpu_time_s
            log.queue_time_s = execution.queue_time_s
        else:
            man = os.path.join(run_dir, "manifest.json")
            if os.path.exists(man):
                import json
                m = json.load(open(man))
                log.return_code = m.get("return_code")
                log.timed_out = bool(m.get("timed_out") or m.get("stopped_by_monitor"))
                log.wall_time_s, log.cpu_time_s = m.get("wall_time_s"), m.get("cpu_time_s")
                log.queue_time_s = m.get("queue_time_s")
        return log

    def reaction_history(self, run_dir: str, reaction_set: str, component: int = 1, job: str = JOB) -> List[float]:
        p = os.path.join(run_dir, f"{job}.dat")
        if not os.path.exists(p):
            return []
        dat = parse_dat(open(p, encoding="latin-1").read())
        series = dat.get(f"rf_total:{reaction_set.upper()}", {})
        return [series[t][component] for t in sorted(series)]

    def extract_signature(self, log: RunLog, family: Optional[str] = None,
                          reaction_history: Optional[Iterable[float]] = None) -> FailureSignature:
        return extract_signature(log, family, list(reaction_history) if reaction_history is not None else None)

    def verify_result(self, run_dir: str, log: RunLog, context: Dict[str, Any]) -> VerificationResult:
        from ...verification import verify
        return verify(run_dir, log, context)
