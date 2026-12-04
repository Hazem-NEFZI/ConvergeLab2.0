"""Adapter contract.

An adapter translates between ConvergeLab and one solver.  Solvers differ in
what they expose, so every adapter declares its capabilities explicitly and
must refuse what it cannot do instead of pretending.

Contract (all paths are local; nothing is sent anywhere):

``inspect_capabilities()``  -> :class:`AdapterCapabilities`
``prepare_run(source, run_dir, action_id=None, ...)``  -> :class:`PreparedRun`
    Copy the input into a fresh, immutable run directory, optionally applying
    a recovery action.  Never modifies ``source``.
``execute_run(prepared, timeout_s, monitor=None)``  -> :class:`ExecutionResult`
``parse_run(run_dir, job)``  -> :class:`~convergelab.model.RunLog`
``extract_signature(log, family, reaction_history)``  -> :class:`~convergelab.model.FailureSignature`
``verify_result(run_dir, log, context)``  -> :class:`~convergelab.model.VerificationResult`
``prepare_recovery(source, action_id, checkpoint=None)``  -> :class:`RecoveryPlan`
    Dry run: the edited input text, a unified diff and the execution mode,
    without executing anything.
"""
from __future__ import annotations

import abc
import hashlib
import json
import os
import shutil
import stat
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional

from ..model import FailureSignature, RunLog, VerificationResult


@dataclass
class AdapterCapabilities:
    adapter: str
    solver: str
    solver_version: Optional[str]
    executable: Optional[str]
    log_only_analysis: bool
    full_rerun: bool
    restart_from_checkpoint: str  # "none" | "step_boundary" | "increment"
    monitoring_during_execution: str  # "none" | "log_polling" | "api"
    online_intervention: bool  # change settings while the solver runs
    settings_change_after_restart: str
    linear_solvers: List[str] = field(default_factory=list)
    supported_actions: List[str] = field(default_factory=list)
    residual_definition: str = "unknown"
    notes: List[str] = field(default_factory=list)
    tested: bool = False  # True only if covered by this repository's integration tests

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PreparedRun:
    run_dir: str
    job: str
    input_path: str
    command: List[str]
    action_id: str
    mode: str  # "full_rerun" | "restart"
    input_sha256: str
    source_sha256: str
    env: Dict[str, str] = field(default_factory=dict)


@dataclass
class ExecutionResult:
    return_code: Optional[int]
    wall_time_s: float
    cpu_time_s: Optional[float]
    queue_time_s: float
    timed_out: bool
    killed_by_signal: Optional[int]
    stopped_by_monitor: bool = False


@dataclass
class RecoveryPlan:
    action_id: str
    mode: str
    edited_input: str
    diff: str
    applicable: bool
    reason: str
    checkpoint: Optional[str] = None


Monitor = Callable[[str, float], bool]  # (run_dir, elapsed_s) -> True to stop the run


class ImmutableRunDirError(RuntimeError):
    pass


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def create_run_dir(run_dir: str) -> None:
    """Create a fresh run directory; refuse to reuse an existing one."""
    if os.path.exists(run_dir):
        raise ImmutableRunDirError(f"run directory already exists (runs are immutable): {run_dir}")
    os.makedirs(run_dir)


def freeze_run_dir(run_dir: str, manifest: Dict[str, Any]) -> None:
    """Write a manifest with file hashes and remove write permissions from all files."""
    files = {}
    for name in sorted(os.listdir(run_dir)):
        p = os.path.join(run_dir, name)
        if os.path.isfile(p) and name != "manifest.json":
            files[name] = sha256_file(p)
    manifest = dict(manifest)
    manifest["files_sha256"] = files
    manifest["frozen_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    with open(os.path.join(run_dir, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=2, sort_keys=True)
    for name in os.listdir(run_dir):
        p = os.path.join(run_dir, name)
        if os.path.isfile(p):
            mode = os.stat(p).st_mode
            os.chmod(p, mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def remove_run_dir(run_dir: str) -> None:
    """Delete a frozen run directory (explicit cleanup only)."""
    for root, _dirs, files in os.walk(run_dir):
        for f in files:
            os.chmod(os.path.join(root, f), stat.S_IRUSR | stat.S_IWUSR)
    shutil.rmtree(run_dir)


class SolverAdapter(abc.ABC):
    name: str = "abstract"

    @abc.abstractmethod
    def inspect_capabilities(self) -> AdapterCapabilities: ...

    @abc.abstractmethod
    def prepare_run(self, source: str, run_dir: str, action_id: Optional[str] = None,
                    checkpoint: Optional[str] = None, **kw) -> PreparedRun: ...

    @abc.abstractmethod
    def execute_run(self, prepared: PreparedRun, timeout_s: float,
                    monitor: Optional[Monitor] = None) -> ExecutionResult: ...

    @abc.abstractmethod
    def parse_run(self, run_dir: str, job: str) -> RunLog: ...

    @abc.abstractmethod
    def extract_signature(self, log: RunLog, family: Optional[str] = None,
                          reaction_history=None) -> FailureSignature: ...

    @abc.abstractmethod
    def verify_result(self, run_dir: str, log: RunLog, context: Dict[str, Any]) -> VerificationResult: ...

    @abc.abstractmethod
    def prepare_recovery(self, source: str, action_id: str, checkpoint: Optional[str] = None) -> RecoveryPlan: ...
