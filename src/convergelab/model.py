"""Solver-independent data model.

A *case* is a frozen physical model plus its as-submitted numerical settings.
An *attempt* is one execution (or one imported log) for a case.  Each attempt
is parsed into a :class:`RunLog` (normalized, but residual definitions stay
solver-specific), from which a :class:`FailureSignature` is derived and, for
completed runs, a :class:`VerificationResult`.
"""
from __future__ import annotations

import enum
import math
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


class FailureCategory(str, enum.Enum):
    NONE = "none"  # no failure observed (run converged)
    INFRASTRUCTURE = "infrastructure_or_resource"
    NONLINEAR_SOLVER = "nonlinear_solver_failure"
    INVALID_INPUT = "invalid_input_or_model"
    PHYSICAL_INSTABILITY_SUSPECTED = "physical_instability_suspected"
    UNKNOWN = "unknown"


class VerificationState(str, enum.Enum):
    PASSED = "verification_passed"
    FAILED = "verification_failed"
    INCOMPLETE = "converged_verification_incomplete"
    NOT_APPLICABLE = "not_applicable"  # run did not converge: nothing to verify


class CheckStatus(str, enum.Enum):
    PASS = "pass"
    FAIL = "fail"
    UNAVAILABLE = "unavailable"


@dataclass
class IncrementRecord:
    step: int
    increment: int
    attempt: int
    converged: bool
    iterations: int
    total_time: float
    step_time: float
    increment_size: float


@dataclass
class IterationRecord:
    step: int
    increment: int
    attempt: int
    iteration: int
    residual: Optional[float]  # solver-specific normalized residual (see RunLog.residual_definition)
    correction: Optional[float]  # solver-specific normalized correction
    contact_elements: Optional[int] = None
    # optional absolute quantities (solver units), when the solver prints them
    max_residual_abs: Optional[float] = None
    max_correction_abs: Optional[float] = None
    max_increment_abs: Optional[float] = None


@dataclass
class RunLog:
    """Normalized content of one run's logs.  Missing information stays None/empty."""

    solver: str
    solver_version: Optional[str] = None
    residual_definition: str = "unknown"
    return_code: Optional[int] = None
    timed_out: bool = False
    killed_by_signal: Optional[int] = None
    increments: List[IncrementRecord] = field(default_factory=list)
    iterations: List[IterationRecord] = field(default_factory=list)
    message_counts: Dict[str, int] = field(default_factory=dict)  # normalized message kind -> count
    last_attempt_message_counts: Dict[str, int] = field(default_factory=dict)
    terminal_error: Optional[str] = None
    step_periods: Dict[int, float] = field(default_factory=dict)  # step -> target step time
    n_steps_defined: Optional[int] = None
    characteristic_length: Optional[float] = None  # from the model, for scale-free features
    wall_time_s: Optional[float] = None
    cpu_time_s: Optional[float] = None
    queue_time_s: Optional[float] = None
    files_present: Dict[str, bool] = field(default_factory=dict)
    parse_warnings: List[str] = field(default_factory=list)

    @property
    def converged_increments(self) -> List[IncrementRecord]:
        return [r for r in self.increments if r.converged]

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class FeatureValue:
    name: str
    value: Optional[float]
    source: str  # file/field the value came from
    missing_reason: Optional[str] = None

    @property
    def missing(self) -> bool:
        return self.value is None or (isinstance(self.value, float) and math.isnan(self.value))


@dataclass
class FailureSignature:
    solver: str
    solver_version: Optional[str]
    family: Optional[str]
    residual_definition: str
    category: FailureCategory
    category_evidence: List[str]
    terminal_message: Optional[str]
    features: Dict[str, FeatureValue]

    def vector(self, names: List[str]) -> List[Optional[float]]:
        return [None if self.features.get(n) is None or self.features[n].missing else float(self.features[n].value)
                for n in names]

    def missing_fraction(self, names: List[str]) -> float:
        if not names:
            return 0.0
        return sum(1 for v in self.vector(names) if v is None) / len(names)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["category"] = self.category.value
        return d

    @staticmethod
    def from_dict(d: dict) -> "FailureSignature":
        feats = {k: FeatureValue(**v) for k, v in d["features"].items()}
        return FailureSignature(
            solver=d["solver"], solver_version=d.get("solver_version"), family=d.get("family"),
            residual_definition=d.get("residual_definition", "unknown"),
            category=FailureCategory(d["category"]), category_evidence=list(d.get("category_evidence", [])),
            terminal_message=d.get("terminal_message"), features=feats,
        )


@dataclass
class CheckResult:
    name: str
    status: CheckStatus
    value: Optional[float] = None
    tolerance: Optional[float] = None
    required: bool = True
    detail: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status.value
        return d


@dataclass
class VerificationResult:
    process_completed: bool
    solver_converged: bool
    state: VerificationState
    checks: List[CheckResult] = field(default_factory=list)
    cost_s: float = 0.0  # verification compute cost (post-processing), seconds

    @property
    def verified(self) -> bool:
        return self.state == VerificationState.PASSED

    def to_dict(self) -> dict:
        return {
            "process_completed": self.process_completed,
            "solver_converged": self.solver_converged,
            "state": self.state.value,
            "checks": [c.to_dict() for c in self.checks],
            "cost_s": self.cost_s,
        }

    @staticmethod
    def from_dict(d: dict) -> "VerificationResult":
        return VerificationResult(
            process_completed=d["process_completed"], solver_converged=d["solver_converged"],
            state=VerificationState(d["state"]),
            checks=[CheckResult(name=c["name"], status=CheckStatus(c["status"]), value=c.get("value"),
                                tolerance=c.get("tolerance"), required=c.get("required", True),
                                detail=c.get("detail", "")) for c in d.get("checks", [])],
            cost_s=d.get("cost_s", 0.0),
        )


def combine_checks(process_completed: bool, solver_converged: bool, checks: List[CheckResult]) -> VerificationState:
    """Verification state from individual checks.

    * not converged -> NOT_APPLICABLE (nothing to verify)
    * any required check FAIL -> FAILED
    * else any required check UNAVAILABLE -> INCOMPLETE ("converged, verification incomplete")
    * else PASSED
    """
    if not (process_completed and solver_converged):
        return VerificationState.NOT_APPLICABLE
    req = [c for c in checks if c.required]
    if any(c.status == CheckStatus.FAIL for c in req):
        return VerificationState.FAILED
    if not req or any(c.status == CheckStatus.UNAVAILABLE for c in req):
        return VerificationState.INCOMPLETE
    return VerificationState.PASSED


@dataclass
class AttemptOutcome:
    """Everything recorded about one attempt (stored in the database)."""

    attempt_id: str
    case_id: str
    action_id: str  # "baseline" for the as-submitted run
    mode: str  # "full_rerun" | "restart" | "log_import"
    run_dir: Optional[str]
    process_completed: bool
    solver_converged: bool
    return_code: Optional[int]
    wall_time_s: Optional[float]
    cpu_time_s: Optional[float]
    queue_time_s: Optional[float]
    signature: Optional[FailureSignature]
    verification: Optional[VerificationResult]
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def verified(self) -> bool:
        return self.verification is not None and self.verification.verified

    @property
    def cost_s(self) -> float:
        """Compute cost charged to the recovery budget: solver CPU time + verification cost.

        Queue time is recorded separately and never charged as compute.
        """
        c = self.cpu_time_s if self.cpu_time_s is not None else (self.wall_time_s or 0.0)
        return float(c) + (self.verification.cost_s if self.verification else 0.0)
