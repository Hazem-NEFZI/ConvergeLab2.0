"""Solver adapters.  See docs/adapter_guide.md for the contract and capability matrix."""
from .base import AdapterCapabilities, SolverAdapter

__all__ = ["AdapterCapabilities", "SolverAdapter", "get_adapter"]


def get_adapter(name: str, **kw) -> SolverAdapter:
    name = name.lower()
    if name == "calculix":
        from .calculix import CalculiXAdapter
        return CalculiXAdapter(**kw)
    if name in ("import", "log_import", "json", "csv"):
        from .log_import import LogImportAdapter
        return LogImportAdapter(**kw)
    if name == "template":
        from .template import TemplateSolverAdapter
        return TemplateSolverAdapter(**kw)
    raise KeyError(f"unknown adapter {name!r}")
