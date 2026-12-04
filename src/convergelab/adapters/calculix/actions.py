"""CalculiX implementation of the recovery actions.

Every numerical action is applied to the *original* deck and must pass
:func:`~.deck.assert_physics_frozen`.  Physics-altering actions can only be
rendered for preview (``allow_physics_changes=True``); the orchestrator never
executes them.
"""
from __future__ import annotations

from typing import Iterable, Optional, Tuple

from ...actions import CATALOG, NUMERICAL, PHYSICS_ALTERING
from .deck import Deck, PhysicsChangeError, assert_physics_frozen

PATIENCE_TIME_INCREMENTATION = ["8,12,9,30,12,4,12,10,6,3"]
LINE_SEARCH_WIDE = [",1.01,0.05"]


class UnsupportedActionError(ValueError):
    """The action is unknown, not implemented for this adapter or not applicable to this deck."""


def _cur_inc(d: Deck, step: int) -> int:
    v = d.find("STEP", step)[0].params.get("INC")
    try:
        return int(v) if v is not None else 100
    except ValueError:
        return 100


def applicability(deck_text: str, action_id: str, linear_solvers: Iterable[str] = ("SPOOLES",)) -> Tuple[bool, str]:
    """Whether the action can be applied to this deck by this adapter (and why not)."""
    if action_id not in CATALOG:
        return False, f"unknown action {action_id!r}"
    spec = CATALOG[action_id]
    d = Deck(deck_text)
    if d.n_steps == 0:
        return False, "deck has no *STEP"
    if not all(d.find("STATIC", s) for s in range(1, d.n_steps + 1)):
        return False, "only *STATIC steps are supported by the CalculiX recovery actions"
    if spec.category == NUMERICAL:
        if action_id == "line_search_wide" and "SURFACE TO SURFACE" not in d.contact_types():
            return False, "CalculiX line search only acts for SURFACE TO SURFACE (face-to-face) penalty contact"
        if action_id == "linear_solver_alt" and "ITERATIVE CHOLESKY" not in {s.upper() for s in linear_solvers}:
            return False, "ITERATIVE CHOLESKY not available in this ccx build"
        return True, "ok"
    if action_id == "remove_friction" and not d.has_friction():
        return False, "deck has no friction"
    if action_id == "contact_node_to_surface" and "SURFACE TO SURFACE" not in d.contact_types():
        return False, "contact is already node-to-surface"
    if action_id == "contact_penalty_soften" and not d.find("SURFACE BEHAVIOR"):
        return False, "no *SURFACE BEHAVIOR card"
    return True, "ok (physics-altering: preview only)"


def apply_action(deck_text: str, action_id: str, steps: Optional[Iterable[int]] = None,
                 min_increment_floor: float = 1e-6, allow_physics_changes: bool = False,
                 linear_solvers: Iterable[str] = ("SPOOLES",)) -> str:
    """Return the edited deck text.  ``steps``: steps to modify (default: all)."""
    ok, why = applicability(deck_text, action_id, linear_solvers)
    if not ok:
        raise UnsupportedActionError(f"{action_id}: {why}")
    spec = CATALOG[action_id]
    if spec.category == PHYSICS_ALTERING and not allow_physics_changes:
        raise PhysicsChangeError(f"{action_id} changes the physical model; preview only (manual review)")
    d = Deck(deck_text)
    steps = list(steps) if steps is not None else list(range(1, d.n_steps + 1))

    def check_min(v: float) -> float:
        if v < min_increment_floor:
            raise UnsupportedActionError(
                f"{action_id}: minimum increment {v:g} below the permitted floor {min_increment_floor:g}")
        return v

    for s in steps:
        period = float(d.static_fields(s)[1]) if len(d.static_fields(s)) > 1 and d.static_fields(s)[1] else 1.0
        f0 = d.static_fields(s)[0] if d.static_fields(s) else ""
        dt0 = float(f0) if f0 else period
        if action_id == "inc_conservative":
            d.set_static(s, initial=min(dt0, 0.02 * period), minimum=check_min(1e-5 * period),
                         maximum=0.05 * period, direct=False)
            d.set_step_inc(s, max(_cur_inc(d, s), 1000))
        elif action_id == "inc_very_conservative":
            d.set_static(s, initial=min(dt0, 0.005 * period), minimum=check_min(1e-6 * period),
                         maximum=0.01 * period, direct=False)
            d.set_step_inc(s, max(_cur_inc(d, s), 3000))
        elif action_id == "newton_patience":
            d.set_controls(s, "TIME INCREMENTATION", PATIENCE_TIME_INCREMENTATION)
            d.set_step_inc(s, max(_cur_inc(d, s), 500))
        elif action_id == "inc_conservative_patience":
            d.set_static(s, initial=min(dt0, 0.02 * period), minimum=check_min(1e-5 * period),
                         maximum=0.05 * period, direct=False)
            d.set_controls(s, "TIME INCREMENTATION", PATIENCE_TIME_INCREMENTATION)
            d.set_step_inc(s, max(_cur_inc(d, s), 1000))
        elif action_id == "fixed_increments":
            d.set_static(s, initial=0.01 * period, direct=True)
            d.set_step_inc(s, max(_cur_inc(d, s), 200))
        elif action_id == "line_search_wide":
            d.set_controls(s, "LINE SEARCH", LINE_SEARCH_WIDE)
        elif action_id == "linear_solver_alt":
            d.set_static(s, solver="ITERATIVE CHOLESKY")
        elif action_id == "contact_penalty_soften":
            for b in d.find("SURFACE BEHAVIOR"):
                vals = [x.strip() for x in b.data[0].split(",")]
                vals[0] = f"{float(vals[0]) * 0.1:.10g}"
                b.data[0] = ",".join(vals)
        elif action_id == "contact_node_to_surface":
            for b in d.find("CONTACT PAIR"):
                b.params["TYPE"] = "NODE TO SURFACE"
                b.header = "*CONTACT PAIR," + ",".join(k if v is None else f"{k}={v}" for k, v in b.params.items())
            for b in d.find("SURFACE BEHAVIOR"):
                if (b.params.get("PRESSURE-OVERCLOSURE") or "").upper() == "LINEAR" and "," not in b.data[0]:
                    b.data[0] = b.data[0] + ",1.e-3"
        elif action_id == "remove_friction":
            d.blocks = [b for b in d.blocks if b.keyword != "FRICTION"]
        else:  # pragma: no cover - catalog and implementation out of sync
            raise UnsupportedActionError(f"{action_id}: not implemented for CalculiX")
    out = d.text()
    if spec.category == NUMERICAL:
        assert_physics_frozen(deck_text, out)
    return out
