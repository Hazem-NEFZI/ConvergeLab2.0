"""Reference solutions for verification: the same frozen model solved twice with refined increments.

``reference_fine``  : initial 0.4 %, maximum 0.4 %, minimum 1e-7 of the step, Newton patience controls.
``reference_finer`` : initial 0.2 %, maximum 0.2 %, same otherwise.

A reference is *reliable* only if both runs converge and agree (final force,
strain energy and force-displacement curve) within ``REFERENCE_AGREEMENT``,
which is a fraction of the corresponding verification tolerance.  Otherwise
reference-based checks are reported as unavailable (verification incomplete).
The finer run is used as the reference; the fine run is the sensitivity check.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from ..adapters.calculix.actions import PATIENCE_TIME_INCREMENTATION
from ..adapters.calculix.deck import Deck, assert_physics_frozen
from ..adapters.calculix.parsers import parse_dat
from ..benchmarks.compression import CaseSpec, mesh_for_verification
from ..verification.compression import _interp, history, strain_energy

REFERENCE_SETTINGS = {"reference_fine": 0.004, "reference_finer": 0.002}
REFERENCE_AGREEMENT = 1.0 / 3.0  # reference discrepancy must be below 1/3 of the verification tolerance


def reference_deck(text: str, max_frac: float, min_frac: float = 1e-7) -> str:
    d = Deck(text)
    for s in range(1, d.n_steps + 1):
        f = d.static_fields(s)
        period = float(f[1]) if len(f) > 1 and f[1] else 1.0
        d.set_static(s, initial=max_frac * period, minimum=min_frac * period, maximum=max_frac * period,
                     direct=False)
        d.set_controls(s, "TIME INCREMENTATION", PATIENCE_TIME_INCREMENTATION)
        d.set_step_inc(s, max(int(round(3.0 / max_frac)), 1000))
    out = d.text()
    assert_physics_frozen(text, out)
    return out


def reference_data(dat_text: str, spec: CaseSpec) -> Optional[Dict[str, Any]]:
    """Force-travel history, final force and stored energy (computed from the displacement field)."""
    dat = parse_dat(dat_text)
    _ts, travel, force = history(dat)
    u_all = dat.get("u:RNODES", {})
    if not travel or not force or not u_all:
        return None
    energy = strain_energy(spec, mesh_for_verification(spec), u_all[max(u_all)])
    return {"travel": travel, "force": force, "force_final": force[-1], "energy_final": energy}


def compare_references(fine: Optional[Dict[str, Any]], finer: Optional[Dict[str, Any]],
                       tolerances: Dict[str, float]) -> Dict[str, Any]:
    """Agreement of the two references (relative to the finer one) and the reliability verdict."""
    if fine is None or finer is None:
        return {"reliable": False, "reason": "a reference run did not converge"}
    ff = finer["force_final"]
    d_force = abs(fine["force_final"] - ff) / abs(ff) if ff else float("inf")
    d_energy = (abs(fine["energy_final"] - finer["energy_final"]) / abs(finer["energy_final"])
                if fine.get("energy_final") and finer.get("energy_final") else float("inf"))
    devs = [abs(f - fr) / abs(ff) for x, f in zip(fine["travel"], fine["force"])
            if (fr := _interp(finer["travel"], finer["force"], x)) is not None]
    d_curve = max(devs) if devs else float("inf")
    limits = {"force_final_rel": tolerances["force_final_rel"] * REFERENCE_AGREEMENT,
              "energy_rel": tolerances["energy_rel"] * REFERENCE_AGREEMENT,
              "curve_rel": tolerances["curve_rel"] * REFERENCE_AGREEMENT}
    ok = d_force <= limits["force_final_rel"] and d_energy <= limits["energy_rel"] and d_curve <= limits["curve_rel"]
    return {"reliable": ok, "d_force_final": d_force, "d_energy": d_energy, "d_curve": d_curve, "limits": limits,
            "reason": "references agree" if ok else "references disagree (increment-sensitive solution)"}
