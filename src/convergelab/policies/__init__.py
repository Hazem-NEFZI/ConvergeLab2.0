"""Recovery policies: A (fixed sequence), B (evidence rules), C (history-guided ranking)."""
from .base import CaseState, Decision, Policy
from .fixed import DEFAULT_ORDER, FixedSequencePolicy
from .history import ActionRecord, HistoryConfig, HistoryPolicy, TrainingExample
from .rules import RulePolicy

__all__ = ["CaseState", "Decision", "Policy", "FixedSequencePolicy", "RulePolicy", "HistoryPolicy", "HistoryConfig",
           "TrainingExample", "ActionRecord", "DEFAULT_ORDER", "make_policy"]


def make_policy(name: str, **kw) -> Policy:
    n = name.upper()
    if n in ("A", "FIXED"):
        return FixedSequencePolicy(**kw)
    if n in ("B", "RULES"):
        return RulePolicy(**kw)
    if n in ("C", "HISTORY"):
        return HistoryPolicy(**kw)
    raise KeyError(name)
