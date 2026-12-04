"""Per-case recovery budget and stopping rules.

Every case has: a maximum additional compute cost (CPU seconds, counting failed
attempts, restarts, repeated initialization and verification post-processing),
a maximum number of recovery attempts, a per-attempt wall-clock limit, a
minimum permitted increment and an allowlist of supported actions.  Queue time
is recorded but never charged as compute.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import List, Optional, Tuple

from .actions import NUMERICAL_ACTIONS


@dataclass(frozen=True)
class Budget:
    max_attempts: int = 4
    max_cost_s: float = 300.0
    per_attempt_timeout_s: float = 120.0
    min_increment: float = 1e-6  # relative to the step period
    allowlist: Tuple[str, ...] = NUMERICAL_ACTIONS

    def to_dict(self) -> dict:
        d = asdict(self)
        d["allowlist"] = list(self.allowlist)
        return d


@dataclass
class Ledger:
    budget: Budget
    spent_s: float = 0.0
    attempts: int = 0
    tried: List[str] = field(default_factory=list)
    stop_reason: Optional[str] = None

    @property
    def remaining_s(self) -> float:
        return max(0.0, self.budget.max_cost_s - self.spent_s)

    def check(self, action_id: str, supported: Tuple[str, ...]) -> Tuple[bool, str]:
        """Whether ``action_id`` may run now; the reason is recorded when it may not."""
        if action_id in self.tried:
            return False, "repeated identical action refused"
        if action_id not in self.budget.allowlist:
            return False, "action not in this case's allowlist"
        if action_id not in supported:
            return False, "action not supported by the adapter for this input"
        if self.attempts >= self.budget.max_attempts:
            return False, "maximum number of recovery attempts reached"
        if self.remaining_s <= 0.0:
            return False, "compute budget exhausted"
        return True, "ok"

    def attempt_timeout(self) -> float:
        return min(self.budget.per_attempt_timeout_s, self.remaining_s)

    def charge(self, action_id: str, cost_s: float) -> None:
        self.tried.append(action_id)
        self.attempts += 1
        self.spent_s += max(0.0, cost_s)
