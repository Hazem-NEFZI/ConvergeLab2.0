"""Log-only import adapter: documented JSON / CSV format for solvers without an adapter.

This adapter never executes anything.  It lets an engineer export the
convergence history of *any* solver (with their own script) into a neutral
format so that ConvergeLab can compute a failure signature, classify it and
show which (unexecuted) recovery actions the history suggests.  It makes no
compatibility claim about any particular solver.

JSON format ``convergelab-log-v1`` (all fields except ``format`` and
``solver`` are optional; missing fields become missing features)::

    {
      "format": "convergelab-log-v1",
      "solver": "name of the solver",
      "solver_version": "x.y",
      "residual_definition": "how the solver normalizes the residual (free text, used to keep histories apart)",
      "return_code": 1,
      "timed_out": false,
      "step_periods": {"1": 1.0},                 # target step time per step
      "characteristic_length": 100.0,             # model size, same length unit as corrections
      "increments": [                             # one row per increment *attempt*
        {"step": 1, "increment": 3, "attempt": 2, "converged": false, "iterations": 12,
         "total_time": 0.3, "step_time": 0.3, "increment_size": 0.05}
      ],
      "iterations": [                             # one row per Newton iteration
        {"step": 1, "increment": 3, "attempt": 2, "iteration": 5,
         "residual": 0.12, "correction": 0.03, "contact_elements": 140, "max_correction_abs": 0.4}
      ],
      "messages": {"too_many_cutbacks": 1, "nonpositive_jacobian": 0},   # normalized kinds, see MESSAGE_KINDS
      "last_attempt_messages": {"contact_stabilized_allowed": 2},
      "terminal_error": "text of the final error message",
      "wall_time_s": 12.0, "cpu_time_s": 11.5, "queue_time_s": 300.0
    }

CSV format: a JSON *meta* file with the scalar fields above plus
``increments.csv`` (columns step, increment, attempt, converged, iterations,
total_time, step_time, increment_size) and optionally ``iterations.csv``
(columns step, increment, attempt, iteration, residual, correction,
contact_elements, max_correction_abs).
"""
from __future__ import annotations

import csv
import json
import os
from typing import Any, Dict, List, Optional

from ..diagnostics import extract_signature
from ..model import (CheckResult, CheckStatus, FailureSignature, IncrementRecord, IterationRecord, RunLog,
                     VerificationResult, combine_checks)
from .base import AdapterCapabilities, ExecutionResult, PreparedRun, RecoveryPlan, SolverAdapter

FORMAT = "convergelab-log-v1"
MESSAGE_KINDS = ("too_many_cutbacks", "increment_below_minimum", "max_increments_reached", "direct_divergence",
                 "nonpositive_jacobian", "singular_system", "iterative_solver_no_convergence", "memory_error",
                 "library_not_linked", "error_before_first_increment", "nan_residual", "contact_stabilized_allowed",
                 "contact_residual_too_large_allowed", "contact_repetitive_pattern", "divergence_cutback",
                 "slow_convergence_cutback", "warning", "error")


class LogImportError(ValueError):
    """The imported file violates the documented format (message says where)."""


def _num(row: Dict[str, Any], key: str, kind, where: str, required: bool = True):
    v = row.get(key)
    if v is None or v == "":
        if required:
            raise LogImportError(f"{where}: missing field {key!r}")
        return None
    try:
        if kind is bool:
            if isinstance(v, str):
                s = v.strip().lower()
                if s in ("1", "true", "yes", "y"):
                    return True
                if s in ("0", "false", "no", "n"):
                    return False
                raise ValueError(v)
            return bool(v)
        if kind is int:
            f = float(v)
            if f != int(f):
                raise ValueError(v)
            return int(f)
        return float(v)
    except (TypeError, ValueError):
        raise LogImportError(f"{where}: field {key!r} has invalid value {v!r}") from None


def runlog_from_dict(d: Dict[str, Any]) -> RunLog:
    if not isinstance(d, dict):
        raise LogImportError("top level must be a JSON object")
    if d.get("format") != FORMAT:
        raise LogImportError(f"'format' must be {FORMAT!r} (got {d.get('format')!r})")
    if not d.get("solver"):
        raise LogImportError("missing field 'solver'")
    log = RunLog(solver=str(d["solver"]), solver_version=d.get("solver_version"),
                 residual_definition=str(d.get("residual_definition") or f"{d['solver']}:unspecified"))
    if not d.get("residual_definition"):
        log.parse_warnings.append("residual_definition missing: residual features are kept apart under "
                                  f"'{log.residual_definition}'")
    rc = d.get("return_code")
    log.return_code = _num(d, "return_code", int, "top level", required=False) if rc is not None else None
    log.timed_out = bool(d.get("timed_out", False))
    sp = d.get("step_periods") or {}
    try:
        log.step_periods = {int(k): float(v) for k, v in sp.items()}
    except (TypeError, ValueError, AttributeError):
        raise LogImportError("step_periods must map step numbers to target step times") from None
    log.n_steps_defined = max(log.step_periods) if log.step_periods else None
    if d.get("characteristic_length") is not None:
        log.characteristic_length = _num(d, "characteristic_length", float, "top level")
    for i, r in enumerate(d.get("increments") or []):
        w = f"increments[{i}]"
        if not isinstance(r, dict):
            raise LogImportError(f"{w}: must be an object")
        log.increments.append(IncrementRecord(
            step=_num(r, "step", int, w), increment=_num(r, "increment", int, w), attempt=_num(r, "attempt", int, w),
            converged=_num(r, "converged", bool, w), iterations=_num(r, "iterations", int, w),
            total_time=_num(r, "total_time", float, w), step_time=_num(r, "step_time", float, w),
            increment_size=_num(r, "increment_size", float, w)))
    for i, r in enumerate(d.get("iterations") or []):
        w = f"iterations[{i}]"
        if not isinstance(r, dict):
            raise LogImportError(f"{w}: must be an object")
        ce = _num(r, "contact_elements", int, w, required=False)
        log.iterations.append(IterationRecord(
            step=_num(r, "step", int, w), increment=_num(r, "increment", int, w), attempt=_num(r, "attempt", int, w),
            iteration=_num(r, "iteration", int, w), residual=_num(r, "residual", float, w, required=False),
            correction=_num(r, "correction", float, w, required=False), contact_elements=ce,
            max_correction_abs=_num(r, "max_correction_abs", float, w, required=False)))
    msgs = d.get("messages")
    if msgs is not None:
        if not isinstance(msgs, dict):
            raise LogImportError("messages must map message kinds to counts")
        for k, v in msgs.items():
            if k not in MESSAGE_KINDS:
                log.parse_warnings.append(f"unknown message kind {k!r} ignored")
                continue
            log.message_counts[k] = _num(msgs, k, int, "messages")
    lam = d.get("last_attempt_messages") or {}
    for k, v in lam.items():
        if k in MESSAGE_KINDS:
            log.last_attempt_message_counts[k] = _num(lam, k, int, "last_attempt_messages")
    log.terminal_error = d.get("terminal_error")
    for k in ("wall_time_s", "cpu_time_s", "queue_time_s"):
        if d.get(k) is not None:
            setattr(log, k, _num(d, k, float, "top level"))
    log.files_present = {"sta": bool(d.get("increments")) or "increments" in d,
                         "cvg": bool(d.get("iterations")), "stdout": msgs is not None}
    if not log.increments:
        log.parse_warnings.append("no increment history: progress and increment features are missing")
    if not log.iterations:
        log.parse_warnings.append("no iteration history: residual and contact features are missing")
    if msgs is None:
        log.parse_warnings.append("no message counts: termination and distortion features are missing")
    return log


def _read_csv(path: str) -> List[Dict[str, str]]:
    with open(path, newline="") as fh:
        rows = list(csv.DictReader(fh))
    return rows


def load_import(path: str) -> RunLog:
    """Load a JSON log, or a CSV meta file (JSON) with increments.csv / iterations.csv next to it."""
    try:
        with open(path) as fh:
            d = json.load(fh)
    except json.JSONDecodeError as exc:
        raise LogImportError(f"{path}: not valid JSON ({exc})") from None
    base = os.path.dirname(os.path.abspath(path))
    if isinstance(d, dict) and d.get("increments_csv"):
        d = dict(d)
        d["increments"] = _read_csv(os.path.join(base, d["increments_csv"]))
        if d.get("iterations_csv"):
            d["iterations"] = _read_csv(os.path.join(base, d["iterations_csv"]))
    return runlog_from_dict(d)


def runlog_to_import_dict(log: RunLog) -> Dict[str, Any]:
    """Export a parsed RunLog (e.g. from CalculiX) to the neutral format (round-trip tested)."""
    from dataclasses import asdict
    return {
        "format": FORMAT, "solver": log.solver, "solver_version": log.solver_version,
        "residual_definition": log.residual_definition, "return_code": log.return_code, "timed_out": log.timed_out,
        "step_periods": {str(k): v for k, v in log.step_periods.items()},
        "characteristic_length": log.characteristic_length,
        "increments": [asdict(r) for r in log.increments],
        "iterations": [{k: v for k, v in asdict(r).items() if v is not None} for r in log.iterations],
        "messages": {k: v for k, v in log.message_counts.items() if k in MESSAGE_KINDS},
        "last_attempt_messages": {k: v for k, v in log.last_attempt_message_counts.items() if k in MESSAGE_KINDS},
        "terminal_error": log.terminal_error, "wall_time_s": log.wall_time_s, "cpu_time_s": log.cpu_time_s,
        "queue_time_s": log.queue_time_s,
    }


class LogImportAdapter(SolverAdapter):
    """Log-only: analysis and recommendation, never execution."""

    name = "log_import"

    def inspect_capabilities(self) -> AdapterCapabilities:
        return AdapterCapabilities(
            adapter=self.name, solver="any (imported logs)", solver_version=None, executable=None,
            log_only_analysis=True, full_rerun=False, restart_from_checkpoint="none",
            monitoring_during_execution="none", online_intervention=False,
            settings_change_after_restart="not applicable (no execution)", linear_solvers=[], supported_actions=[],
            residual_definition="as declared in each imported file",
            notes=["Recommendations are advisory: no action can be executed or verified through this adapter.",
                   "Histories are only compared with others that declare the same solver and residual definition."],
            tested=True)

    def prepare_run(self, source, run_dir, action_id=None, checkpoint=None, **kw) -> PreparedRun:
        raise NotImplementedError("log-only adapter: execution is not supported")

    def execute_run(self, prepared, timeout_s=0.0, monitor=None) -> ExecutionResult:
        raise NotImplementedError("log-only adapter: execution is not supported")

    def parse_run(self, run_dir: str, job: str = "") -> RunLog:
        return load_import(run_dir if os.path.isfile(run_dir) else os.path.join(run_dir, job))

    def extract_signature(self, log: RunLog, family: Optional[str] = None, reaction_history=None) -> FailureSignature:
        return extract_signature(log, family, reaction_history)

    def verify_result(self, run_dir: str, log: RunLog, context: Dict[str, Any]) -> VerificationResult:
        from ..diagnostics import is_converged
        completed = log.return_code == 0 and not log.timed_out
        conv = completed and is_converged(log)
        checks = [CheckResult("solver_reports_convergence", CheckStatus.PASS if conv else CheckStatus.FAIL),
                  CheckResult("physical_checks", CheckStatus.UNAVAILABLE,
                              detail="imported log: results are not available to ConvergeLab")]
        return VerificationResult(completed, conv, combine_checks(completed, conv, checks), checks, 0.0)

    def prepare_recovery(self, source: str, action_id: str, checkpoint: Optional[str] = None) -> RecoveryPlan:
        return RecoveryPlan(action_id, "none", "", "", False,
                            "log-only adapter: write a solver adapter (see adapters/template.py) to execute actions")
