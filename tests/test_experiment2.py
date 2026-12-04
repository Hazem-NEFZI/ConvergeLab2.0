"""Experiment-2 case set (as-submitted numerics) and tolerance-sensitivity helpers (no solver needed)."""
import json

from convergelab.actions import NUMERICAL_ACTIONS
from convergelab.adapters.calculix.actions import apply_action, applicability
from convergelab.adapters.calculix.deck import Deck, frozen_fingerprint
from convergelab.benchmarks.compression import CaseSpec, write_deck
from convergelab.experiments.cases import build_case_set
from convergelab.experiments.cases2 import NUMERICS_VARIANTS, PHYSICS_FILE, build_numerics_case_set
from convergelab.experiments.sensitivity import SCALED, _reliable, scaled_tolerances


def test_exp2_variants_share_physics_and_differ_only_in_numerics():
    cases = build_numerics_case_set()
    phys = json.load(open(PHYSICS_FILE))
    assert len(cases) == len(NUMERICS_VARIANTS) * phys["n"]
    by_hash = {}
    for c in cases:
        by_hash.setdefault(c.spec.physics_hash(), []).append(c)
    assert len(by_hash) == phys["n"]
    for members in by_hash.values():
        assert len({m.group_id for m in members}) == 1  # same split
        fps = {frozen_fingerprint(Deck(write_deck(m.spec, m.case_id))) for m in members}
        assert len(fps) == 1  # identical frozen physics in the deck


def test_exp2_deck_cards():
    c = {x.spec.numerics.label: x for x in build_numerics_case_set()[:5]}
    t = write_deck(c["direct_coarse"].spec, "x")
    assert "*STATIC,DIRECT" in t
    t = write_deck(c["tight_controls"].spec, "x")
    assert "*CONTROLS,PARAMETERS=TIME INCREMENTATION\n4,8,9,10,10,4,12,3,6,3" in t
    assert "*STEP,NLGEOM,INC=20" in write_deck(c["inc_count_tight"].spec, "x")


def test_actions_apply_to_exp2_settings_with_physics_frozen():
    for c in build_numerics_case_set()[:5]:
        t = write_deck(c.spec, c.case_id)
        for a in NUMERICAL_ACTIONS:
            if applicability(t, a, ("SPOOLES", "ITERATIVE CHOLESKY"))[0]:
                apply_action(t, a, linear_solvers=("SPOOLES", "ITERATIVE CHOLESKY"))  # asserts physics frozen


def test_new_numerics_fields_do_not_change_exp1_specs():
    for c in build_case_set()[:10]:
        d = c.spec.to_dict()
        assert set(d["numerics"]) == {"initial_increment", "min_increment", "max_increment", "max_increments"}
        assert CaseSpec.from_dict(d) == c.spec


def test_tolerance_scaling_and_reference_reliability():
    tol = {"force_final_rel": 0.02, "curve_rel": 0.03, "energy_rel": 0.03, "min_detF": 0.2,
           "equilibrium_rel": 0.01, "analytic_rel": 0.01, "penetration_rel_elem": 0.1}
    s = scaled_tolerances(tol, 2.0)
    assert s["min_detF"] == 0.2 and all(s[k] == 2 * tol[k] for k in SCALED)
    ref = {"comparison": {"d_force_final": 0.01, "d_energy": 0.001, "d_curve": 0.001}}
    assert not _reliable(ref, tol)  # 0.01 > 0.02/3
    assert _reliable(ref, s)  # 0.01 <= 0.04/3
    assert not _reliable({}, s)
