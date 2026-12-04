"""Stage-1 checks: does the solver + benchmark generator reproduce independently known responses?

1. ``official_contact1``: run the official CalculiX test example ``contact1.inp``
   (two cubes, node-to-surface contact) and compare every number of the
   ``.dat`` output with the reference ``contact1.dat.ref`` shipped with the
   example set.  Note: the Debian/Ubuntu example package is version 2.11 while
   the solver is 2.21, so small differences are possible and are reported.
2. ``block_homogeneous``: frictionless block, several compression levels and
   meshes, compared with the closed-form homogeneous solution
   (:func:`convergelab.benchmarks.analytic.plane_strain_compression`).
3. ``ring_small_deflection``: frictionless ring, small crush, compared with the
   classical diametral ring stiffness (plausibility only, see analytic.py),
   with a mesh-refinement sequence.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import shutil
from typing import Dict, List, Optional

from ..adapters.calculix import CalculiXAdapter, parse_dat
from .analytic import plane_strain_compression, ring_diametral_stiffness
from .compression import CaseSpec, Contact, Material, NumericalSettings, write_deck

EXAMPLE_DIRS = [
    os.environ.get("CONVERGELAB_CCX_EXAMPLES", ""),
    "/usr/share/doc/calculix-ccx-test/examples/test",
    "/opt/ccx-pkgs/extract/usr/share/doc/calculix-ccx-test/examples/test",
]
_NUM = re.compile(r"[-+]?\d+\.\d+E[-+]\d+")


def find_example(name: str) -> Optional[str]:
    for d in EXAMPLE_DIRS:
        if d and os.path.exists(os.path.join(d, f"{name}.inp")):
            return d
    return None


def _run(adapter: CalculiXAdapter, deck_path: str, run_dir: str):
    pr = adapter.prepare_run(deck_path, run_dir)
    ex = adapter.execute_run(pr, timeout_s=600)
    return pr, ex


def official_contact1(workdir: str, adapter: CalculiXAdapter) -> Dict:
    d = find_example("contact1")
    if d is None:
        return {"status": "skipped", "reason": "CalculiX example set not found (apt: calculix-ccx-test; "
                                                 "set CONVERGELAB_CCX_EXAMPLES)"}
    src = os.path.join(workdir, "contact1.inp")
    shutil.copyfile(os.path.join(d, "contact1.inp"), src)
    pr, ex = _run(adapter, src, os.path.join(workdir, "run_contact1"))
    ref_path = os.path.join(d, "contact1.dat.ref.gz")
    ref = gzip.open(ref_path, "rt").read() if os.path.exists(ref_path) else open(ref_path[:-3]).read()
    got = open(os.path.join(pr.run_dir, "job.dat")).read()
    a, b = [float(x) for x in _NUM.findall(got)], [float(x) for x in _NUM.findall(ref)]
    if len(a) != len(b):
        return {"status": "fail", "reason": f"different number of values ({len(a)} vs {len(b)})"}
    scale = max(abs(x) for x in b) or 1.0
    max_abs = max(abs(x - y) for x, y in zip(a, b))
    return {"status": "pass" if max_abs <= 1e-4 * scale else "fail", "values_compared": len(a),
            "max_abs_diff": max_abs, "max_abs_ref": scale, "criterion": "max |diff| <= 1e-4 * max |ref|",
            "return_code": ex.return_code, "example_dir": d,
            "note": "reference file comes from the 2.11 example package; solver is 2.21"}


def block_homogeneous(workdir: str, adapter: CalculiXAdapter, mat: Material = Material()) -> Dict:
    rows: List[Dict] = []
    for (nx, ny) in ((4, 2), (10, 5)):
        for comp in (0.1, 0.3, 0.5):
            spec = CaseSpec("block", {"a": 20.0, "b": 10.0}, {"nx": nx, "ny": ny}, comp, material=mat,
                            contact=Contact(friction=0.0), numerics=NumericalSettings(0.05, None, 0.05, 1000))
            name = f"block_h_m{nx}_c{comp}"
            p = os.path.join(workdir, name + ".inp")
            open(p, "w").write(write_deck(spec, name))
            pr, ex = _run(adapter, p, os.path.join(workdir, "run_" + name))
            dat = parse_dat(open(os.path.join(pr.run_dir, "job.dat")).read())
            rf = dat["rf_total:PTOP"]
            u = dat["u:RNODES"]
            worst = 0.0
            for t in sorted(rf):
                top = [v for n, v in u[t].items() if n > (nx + 1) * ny]  # top row nodes
                lam_y = 1.0 + sum(v[1] for v in top) / len(top) / 10.0
                st = plane_strain_compression(lam_y, mat.c10, mat.d1, 20.0)
                worst = max(worst, abs(abs(rf[t][1]) - abs(st.force_per_thickness_quarter))
                            / abs(st.force_per_thickness_quarter))
            rows.append({"mesh": f"{nx}x{ny}", "compression": comp, "increments_checked": len(rf),
                         "max_rel_error_vs_analytic": worst, "return_code": ex.return_code})
    ok = all(r["return_code"] == 0 and r["max_rel_error_vs_analytic"] < 1e-3 for r in rows)
    return {"status": "pass" if ok else "fail", "criterion": "max relative force error < 1e-3 at every increment",
            "rows": rows}


def ring_small_deflection(workdir: str, adapter: CalculiXAdapter, mat: Material = Material(),
                          element: str = "CPE4") -> Dict:
    rows = []
    r_out = 20.0
    for t in (4.0, 6.0):
        k_an = ring_diametral_stiffness(r_out, t, mat.youngs, mat.poisson)
        for (nr, nt) in ((2, 16), (4, 32), (8, 64)):
            spec = CaseSpec("ring", {"r_out": r_out, "t": t}, {"nr": nr, "nt": nt}, 0.005, material=mat,
                            contact=Contact(friction=0.0), numerics=NumericalSettings(0.25, None, None, 200),
                            element=element)
            name = f"ring_s_t{t:g}_m{nr}x{nt}_{element}"
            p = os.path.join(workdir, name + ".inp")
            open(p, "w").write(write_deck(spec, name))
            pr, ex = _run(adapter, p, os.path.join(workdir, "run_" + name))
            if ex.return_code != 0:
                rows.append({"t": t, "mesh": f"{nr}x{nt}", "return_code": ex.return_code})
                continue
            dat = parse_dat(open(os.path.join(pr.run_dir, "job.dat")).read())
            tf = max(dat["rf_total:PTOP"])
            f_quarter = abs(dat["rf_total:PTOP"][tf][1])
            u = dat["u:RNODES"][tf]
            # top of ring = nodes on x = 0 (last angular row): average vertical displacement through thickness
            top = list(u.items())[-(nr + 1):]
            dy = -sum(v[1] for _, v in top) / len(top)
            k_fe = (2.0 * f_quarter) / (2.0 * dy)  # full load W over decrease of the vertical diameter
            rows.append({"t": t, "mesh": f"{nr}x{nt}", "k_fe": k_fe, "k_analytic": k_an,
                         "ratio_fe_over_analytic": k_fe / k_an, "return_code": 0})
    return {"status": "info", "element": element,
            "note": "plausibility check: analytic value assumes point loads, small strain and curved-beam theory",
            "rows": rows}


def run_all(workdir: str, out_json: Optional[str] = None) -> Dict:
    os.makedirs(workdir, exist_ok=True)
    ad = CalculiXAdapter()
    res = {"capabilities": ad.inspect_capabilities().to_dict(),
           "official_contact1": official_contact1(workdir, ad),
           "block_homogeneous": block_homogeneous(workdir, ad),
           "ring_small_deflection_CPE4": ring_small_deflection(workdir, ad, element="CPE4"),
           "ring_small_deflection_C3D8I": ring_small_deflection(workdir, ad, element="C3D8I")}
    if out_json:
        with open(out_json, "w") as fh:
            json.dump(res, fh, indent=2)
    return res
