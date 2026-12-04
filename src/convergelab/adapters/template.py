"""Template for a new solver adapter (for example a commercial solver used in-house).

Copy this file, implement each method against *your* solver installation and
declare honestly what it can do.  Until an integration test in your
environment exercises a method, keep ``tested=False`` and leave the method
raising ``NotImplementedError``: ConvergeLab refuses to execute actions through
an adapter that does not declare them as supported.

Checklist (see docs/adapter_guide.md for details):

1. ``inspect_capabilities``: executable and version; whether a full rerun is
   possible; restart granularity ("none" / "step_boundary" / "increment"); what
   may change after a restart (often only step-level controls); monitoring
   (log polling or API); the residual definition, written precisely enough
   that two histories with the same string are truly comparable.
2. ``prepare_run``: copy the input into a *new* directory (``create_run_dir``),
   apply the action as a minimal, reviewable text edit, write hashes; never
   modify the source input.
3. ``execute_run``: run with a wall-clock limit, record CPU and queue time
   separately, then ``freeze_run_dir``.
4. ``parse_run``: fill :class:`~convergelab.model.RunLog` from the solver's
   status/message files.  Leave fields empty when the solver does not print
   them; do not guess.
5. ``extract_signature``: usually ``convergelab.diagnostics.extract_signature``.
6. ``verify_result``: model-specific checks; if none exist, return
   "converged, verification incomplete" (see ``verification.verify``).
7. ``prepare_recovery``: dry run -- edited input + unified diff, no execution.
8. Physics guard: implement a fingerprint of the model *without* numerical
   controls and assert it is unchanged by every numerical action (see
   ``adapters/calculix/deck.py::assert_physics_frozen``).
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from ..model import FailureSignature, RunLog, VerificationResult
from .base import AdapterCapabilities, ExecutionResult, PreparedRun, RecoveryPlan, SolverAdapter


class TemplateSolverAdapter(SolverAdapter):
    name = "template"

    def __init__(self, executable: Optional[str] = None, **kw):
        self.executable = executable

    def inspect_capabilities(self) -> AdapterCapabilities:
        return AdapterCapabilities(
            adapter=self.name, solver="<your solver>", solver_version=None, executable=self.executable,
            log_only_analysis=False, full_rerun=False, restart_from_checkpoint="none",
            monitoring_during_execution="none", online_intervention=False,
            settings_change_after_restart="unknown -- check the solver documentation", supported_actions=[],
            residual_definition="<solver>:<exact residual norm and normalization>",
            notes=["Template only: nothing is implemented or tested."], tested=False)

    def prepare_run(self, source, run_dir, action_id=None, checkpoint=None, **kw) -> PreparedRun:
        raise NotImplementedError("implement prepare_run for your solver")

    def execute_run(self, prepared, timeout_s=0.0, monitor=None) -> ExecutionResult:
        raise NotImplementedError("implement execute_run for your solver")

    def parse_run(self, run_dir: str, job: str) -> RunLog:
        raise NotImplementedError("implement parse_run for your solver (or export logs to the JSON import format)")

    def extract_signature(self, log: RunLog, family: Optional[str] = None, reaction_history=None) -> FailureSignature:
        from ..diagnostics import extract_signature
        return extract_signature(log, family, reaction_history)

    def verify_result(self, run_dir: str, log: RunLog, context: Dict[str, Any]) -> VerificationResult:
        raise NotImplementedError("implement model-specific verification checks")

    def prepare_recovery(self, source: str, action_id: str, checkpoint: Optional[str] = None) -> RecoveryPlan:
        return RecoveryPlan(action_id, "none", "", "", False, "template adapter: no action is implemented")
