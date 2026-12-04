"""Supported/unsupported actions, physics freeze, physics-altering actions kept manual."""

import pytest

from convergelab.actions import CATALOG, NUMERICAL_ACTIONS, PHYSICS_ALTERING
from convergelab.adapters.calculix.actions import UnsupportedActionError, applicability, apply_action
from convergelab.adapters.calculix.deck import Deck, PhysicsChangeError, assert_physics_frozen, frozen_fingerprint
from convergelab.benchmarks.compression import CaseSpec, write_deck

ALL_LIN = ("SPOOLES", "ITERATIVE SCALING", "ITERATIVE CHOLESKY")


def deck(ctype="NODE TO SURFACE", mu=0.2):
    return write_deck(CaseSpec.from_dict({"family": "block", "geometry": {"a": 20.0, "b": 10.0},
                                          "mesh": {"nx": 4, "ny": 2}, "compression": 0.3,
                                          "contact": {"friction": mu, "ctype": ctype}}), "t")


@pytest.mark.parametrize("action", NUMERICAL_ACTIONS)
def test_numerical_actions_keep_physics_frozen(action):
    src = deck("SURFACE TO SURFACE")
    out = apply_action(src, action, linear_solvers=ALL_LIN)
    assert out != src
    assert frozen_fingerprint(Deck(out)) == frozen_fingerprint(Deck(src))


def test_line_search_rejected_for_node_to_surface():
    ok, why = applicability(deck("NODE TO SURFACE"), "line_search_wide", ALL_LIN)
    assert not ok and "SURFACE TO SURFACE" in why.upper()
    with pytest.raises(UnsupportedActionError):
        apply_action(deck("NODE TO SURFACE"), "line_search_wide", linear_solvers=ALL_LIN)


def test_linear_solver_action_rejected_when_not_built():
    with pytest.raises(UnsupportedActionError):
        apply_action(deck(), "linear_solver_alt", linear_solvers=("SPOOLES",))


@pytest.mark.parametrize("action", [a for a, s in CATALOG.items() if s.category == PHYSICS_ALTERING])
def test_physics_altering_actions_refused_without_manual_flag(action):
    with pytest.raises(PhysicsChangeError):
        apply_action(deck("SURFACE TO SURFACE"), action, linear_solvers=ALL_LIN)


def test_physics_altering_preview_changes_fingerprint():
    src = deck("SURFACE TO SURFACE")
    out = apply_action(src, "remove_friction", allow_physics_changes=True, linear_solvers=ALL_LIN)
    with pytest.raises(PhysicsChangeError):
        assert_physics_frozen(src, out)


def test_physics_guard_detects_hidden_change():
    src = deck()
    tampered = src.replace("*FRICTION\n0.2", "*FRICTION\n0.1")
    assert tampered != src
    with pytest.raises(PhysicsChangeError):
        assert_physics_frozen(src, tampered)


def test_field_controls_refused():
    d = Deck(deck())
    with pytest.raises(PhysicsChangeError):
        d.set_controls(1, "FIELD", ["0.01"])  # convergence tolerances are acceptance criteria: frozen


def test_min_increment_floor_enforced():
    with pytest.raises(UnsupportedActionError):
        apply_action(deck(), "inc_very_conservative", min_increment_floor=1e-5, linear_solvers=ALL_LIN)


def test_no_numerical_action_changes_load_or_tolerances():
    src = deck("SURFACE TO SURFACE")
    for a in NUMERICAL_ACTIONS:
        out = apply_action(src, a, linear_solvers=ALL_LIN)
        assert "PTOP,2,2,-3" in out, a           # target load unchanged
        assert "*CONTROLS,PARAMETERS=FIELD" not in out.upper().replace(" ", ""), a


def test_restart_blockers_detects_energy_output():
    from convergelab.adapters.calculix.adapter import restart_blockers
    assert restart_blockers("*STEP\n*EL PRINT,ELSET=BODY,TOTALS=ONLY\nELSE\n*END STEP\n")
    assert restart_blockers("*STEP\n*EL PRINT,ELSET=BODY\nS, ELSE\n*END STEP\n")
    assert not restart_blockers("*STEP\n*EL PRINT,ELSET=BODY\nS\n*NODE PRINT,NSET=N\nU\n*END STEP\n")
