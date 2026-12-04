"""Benchmark-specific checks for the block/ring compression families.

Context keys:
  benchmark   CaseSpec as dict (frozen physics)
  reference   dict or None: {"travel": [...], "force": [...], "energy_final": float,
                             "force_final": float, "reliable": bool, "note": str}
  tolerances  dict (see benchmarks/tolerances.yaml); fixed before policy evaluation.

Every check states its required/optional status.  Missing data -> UNAVAILABLE.
"""
from __future__ import annotations

import bisect
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..adapters.calculix.parsers import parse_dat
from ..benchmarks.analytic import plane_strain_compression
from ..benchmarks.compression import CaseSpec, mesh_for_verification
from ..model import CheckResult, CheckStatus, RunLog

U = CheckStatus.UNAVAILABLE


def _interp(xs: Sequence[float], ys: Sequence[float], x: float) -> Optional[float]:
    if not xs or x < xs[0] - 1e-12 or x > xs[-1] + 1e-9 * max(1.0, abs(xs[-1])):
        return None
    i = bisect.bisect_left(xs, x)
    if i == 0:
        return ys[0]
    if i >= len(xs):
        return ys[-1]
    x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
    return y0 if x1 == x0 else y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def history(dat: Dict[str, Dict[float, Any]]) -> Tuple[List[float], List[float], List[float]]:
    """(times, platen travel, platen reaction magnitude) over printed (converged) increments."""
    rf = dat.get("rf_total:PTOP", {})
    up = dat.get("u:PREF", {})
    ts = sorted(set(rf) & set(up))
    travel = [-next(iter(up[t].values()))[1] for t in ts]
    force = [abs(rf[t][1]) for t in ts]
    return ts, travel, force


def quad_jacobians(xy: Sequence[Tuple[float, float]]) -> List[float]:
    """det(dx/dxi) at the 2x2 Gauss points of a bilinear quad (counter-clockwise nodes)."""
    g = 1.0 / math.sqrt(3.0)
    out = []
    for xi, eta in ((-g, -g), (g, -g), (g, g), (-g, g)):
        dn_dxi = (-(1 - eta) / 4, (1 - eta) / 4, (1 + eta) / 4, -(1 + eta) / 4)
        dn_deta = (-(1 - xi) / 4, -(1 + xi) / 4, (1 + xi) / 4, (1 - xi) / 4)
        x_xi = sum(d * p[0] for d, p in zip(dn_dxi, xy))
        y_xi = sum(d * p[1] for d, p in zip(dn_dxi, xy))
        x_eta = sum(d * p[0] for d, p in zip(dn_deta, xy))
        y_eta = sum(d * p[1] for d, p in zip(dn_deta, xy))
        out.append(x_xi * y_eta - x_eta * y_xi)
    return out


def min_jacobian_ratio(nodes0: Dict[int, Tuple[float, float]], elems: Dict[int, List[int]],
                       u: Dict[int, Tuple[float, float, float]]) -> Optional[float]:
    """min over elements and Gauss points of det(F) = J_deformed / J_reference (plane strain)."""
    worst = math.inf
    for conn in elems.values():
        if any(n not in u for n in conn):
            return None
        x0 = [nodes0[n] for n in conn]
        x1 = [(nodes0[n][0] + u[n][0], nodes0[n][1] + u[n][1]) for n in conn]
        for j0, j1 in zip(quad_jacobians(x0), quad_jacobians(x1)):
            r = j1 / j0
            if not math.isfinite(r):
                return math.nan  # non-finite displacement field: reported as a failed check
            worst = min(worst, r)
    return worst


def _grad_bilinear(x0: Sequence[Tuple[float, float]], xi: float, eta: float):
    """Shape-function gradients w.r.t. reference coordinates and det(J0) at (xi, eta)."""
    dn_dxi = (-(1 - eta) / 4, (1 - eta) / 4, (1 + eta) / 4, -(1 + eta) / 4)
    dn_deta = (-(1 - xi) / 4, -(1 + xi) / 4, (1 + xi) / 4, (1 - xi) / 4)
    j11 = sum(d * p[0] for d, p in zip(dn_dxi, x0))
    j12 = sum(d * p[1] for d, p in zip(dn_dxi, x0))
    j21 = sum(d * p[0] for d, p in zip(dn_deta, x0))
    j22 = sum(d * p[1] for d, p in zip(dn_deta, x0))
    det = j11 * j22 - j12 * j21
    grads = [((j22 * a - j12 * b) / det, (-j21 * a + j11 * b) / det) for a, b in zip(dn_dxi, dn_deta)]
    return grads, det


def strain_energy(spec: CaseSpec, mesh: dict, u: Dict[int, Tuple[float, float, float]]) -> Optional[float]:
    """Stored energy per unit thickness of the quarter model, computed from the nodal displacement field.

    Bilinear interpolation of nodal displacements (the internal incompatible modes of C3D8I are not
    output, so this is a post-processing estimate), 2x2 Gauss points, plane strain.  Rubber:
    CalculiX compressible Neo-Hooke W = C10 (I1bar - 3) + (J - 1)^2 / D1.  Reinforcement band
    (ring): Saint Venant-Kirchhoff with the band's E, nu.  The *same* computation is applied to the
    reference, so the comparison is consistent.  CalculiX's own ELSE output is not used because it
    is accumulated incrementally in nonlinear analyses (manual, *EL PRINT) and therefore depends on
    the increment sizes.
    """
    g = 1.0 / math.sqrt(3.0)
    c10, d1 = spec.material.c10, spec.material.d1
    reinf = set()
    if spec.family == "ring" and "reinf_row" in mesh["meta"]:
        nr = spec.mesh["nr"]
        reinf = {e for e in mesh["body_elems"] if (e - 1) % nr == mesh["meta"]["reinf_row"]}
        ey, nu = spec.reinforcement.youngs, spec.reinforcement.poisson
        lam, mu = ey * nu / ((1 + nu) * (1 - 2 * nu)), ey / (2 * (1 + nu))
    total = 0.0
    for e, conn in mesh["body_elems"].items():
        if any(n not in u for n in conn):
            return None
        x0 = [mesh["nodes"][n] for n in conn]
        ue = [u[n] for n in conn]
        for xi, eta in ((-g, -g), (g, -g), (g, g), (-g, g)):
            grads, det0 = _grad_bilinear(x0, xi, eta)
            f11 = 1 + sum(gr[0] * uu[0] for gr, uu in zip(grads, ue))
            f12 = sum(gr[1] * uu[0] for gr, uu in zip(grads, ue))
            f21 = sum(gr[0] * uu[1] for gr, uu in zip(grads, ue))
            f22 = 1 + sum(gr[1] * uu[1] for gr, uu in zip(grads, ue))
            if e in reinf:
                c11, c22 = f11 * f11 + f21 * f21, f12 * f12 + f22 * f22
                c12 = f11 * f12 + f21 * f22
                e11, e22, e12 = 0.5 * (c11 - 1), 0.5 * (c22 - 1), 0.5 * c12
                w = 0.5 * lam * (e11 + e22) ** 2 + mu * (e11 * e11 + e22 * e22 + 2 * e12 * e12)
            else:
                jac = f11 * f22 - f12 * f21
                if not jac > 0:
                    return None
                i1 = f11 * f11 + f12 * f12 + f21 * f21 + f22 * f22 + 1.0
                w = c10 * (jac ** (-2.0 / 3.0) * i1 - 3.0) + (jac - 1.0) ** 2 / d1
            total += w * det0
    return total


def _finite(*xs) -> bool:
    return all(x is not None and math.isfinite(x) for x in xs)


def compression_checks(run_dir: str, log: RunLog, ctx: Dict[str, Any]) -> List[CheckResult]:
    spec = CaseSpec.from_dict(ctx["benchmark"])
    tol = ctx.get("tolerances") or {}
    ref = ctx.get("reference")
    out: List[CheckResult] = []
    p = os.path.join(run_dir, "job.dat")
    if not os.path.exists(p):
        return [CheckResult("results_file", U, required=True, detail="no .dat file")]
    dat = parse_dat(open(p, encoding="latin-1").read())
    ts, travel, force = history(dat)
    target = spec.platen_travel
    u_all0 = dat.get("u:RNODES", {})
    vals = list(travel) + list(force) + [c for v in (u_all0[max(u_all0)].values() if u_all0 else []) for c in v]
    bad = sum(1 for x in vals if not math.isfinite(x))
    out.append(CheckResult("finite_results", CheckStatus.PASS if vals and not bad else
                           (U if not vals else CheckStatus.FAIL), float(bad), 0.0, True,
                           f"{bad} non-finite values among {len(vals)} printed displacements/forces"))
    # 1. target displacement reached
    if travel:
        err = abs(travel[-1] - target) / target
        out.append(CheckResult("target_displacement_reached", CheckStatus.PASS if err <= 1e-6 else CheckStatus.FAIL,
                               err, 1e-6, True, f"final platen travel {travel[-1]:.6g} mm, target {target:.6g} mm"))
    else:
        out.append(CheckResult("target_displacement_reached", U, required=True, detail="no platen displacement"))
    # 2. global equilibrium: platen reaction vs symmetry-plane reaction (y)
    rf_top, rf_sym = dat.get("rf_total:PTOP", {}), dat.get("rf_total:RSYMY", {})
    if rf_top and rf_sym:
        t = max(rf_top)
        ftop, fsym = rf_top[t][1], rf_sym.get(t, (math.nan,) * 3)[1]
        imb = abs(ftop + fsym) / max(abs(ftop), 1e-30)
        tl = tol.get("equilibrium_rel", 0.01)
        out.append(CheckResult("global_equilibrium", CheckStatus.PASS if imb <= tl else CheckStatus.FAIL, imb, tl,
                               True, f"platen Fy={ftop:.6g} N/mm, symmetry-plane Fy={fsym:.6g} N/mm"))
    else:
        out.append(CheckResult("global_equilibrium", U, required=True, detail="reaction totals not printed"))
    # 3./4. force-displacement response vs reference
    usable_ref = ref is not None and ref.get("reliable", False) and ref.get("travel")
    if usable_ref and force:
        fref = ref["force_final"]
        e_final = abs(force[-1] - fref) / abs(fref)
        tl = tol.get("force_final_rel", 0.02)
        out.append(CheckResult("final_force_vs_reference", CheckStatus.PASS if e_final <= tl else CheckStatus.FAIL,
                               e_final, tl, True, f"F={force[-1]:.6g}, F_ref={fref:.6g} N/mm"))
        devs = [abs(f - fr) / abs(fref) for x, f in zip(travel, force)
                if (fr := _interp(ref["travel"], ref["force"], x)) is not None]
        tl = tol.get("curve_rel", 0.03)
        if devs:
            mx = max(devs)
            out.append(CheckResult("force_displacement_curve_vs_reference",
                                   CheckStatus.PASS if mx <= tl else CheckStatus.FAIL, mx, tl, True,
                                   f"max deviation over {len(devs)} increments, relative to final reference force"))
        else:
            out.append(CheckResult("force_displacement_curve_vs_reference", U, required=True,
                                   detail="no overlap with reference travel range"))
    else:
        why = "no reference solution" if ref is None else "reference unreliable (increment-sensitive)"
        out.append(CheckResult("final_force_vs_reference", U, required=True, detail=why))
        out.append(CheckResult("force_displacement_curve_vs_reference", U, required=True, detail=why))
    # 5. analytic homogeneous solution (frictionless block only)
    mesh = mesh_for_verification(spec)
    u_all = dat.get("u:RNODES", {})
    u_final = u_all[max(u_all)] if u_all else None
    if spec.family == "block" and spec.contact.friction == 0.0:
        if u_final and force:
            b, a = spec.geometry["b"], spec.geometry["a"]
            top = [n for n, (x, y) in mesh["nodes"].items() if abs(y - b) < 1e-9 and n in u_final]
            lam_y = 1.0 + sum(u_final[n][1] for n in top) / len(top) / b
            tl = tol.get("analytic_rel", 0.01)
            if not (_finite(lam_y, force[-1]) and 0.0 < lam_y <= 1.0):
                out.append(CheckResult("analytic_homogeneous_compression", CheckStatus.FAIL, None, tl, True,
                                       f"top stretch {lam_y!r} not a compression state (non-finite or outside (0, 1])"))
            else:
                st = plane_strain_compression(lam_y, spec.material.c10, spec.material.d1, a)
                fa = abs(st.force_per_thickness_quarter)
                e = abs(force[-1] - fa) / fa
                out.append(CheckResult("analytic_homogeneous_compression",
                                       CheckStatus.PASS if e <= tl else CheckStatus.FAIL, e, tl, True,
                                       f"lambda_y={lam_y:.6f}, F_analytic={fa:.6g}"))
        else:
            out.append(CheckResult("analytic_homogeneous_compression", U, required=True, detail="missing results"))
    # 6. element validity (det F at Gauss points of the deformed rubber mesh)
    if u_final:
        jmin = min_jacobian_ratio(mesh["nodes"], mesh["body_elems"], u_final)
        tl = tol.get("min_detF", 0.2)
        if jmin is None:
            out.append(CheckResult("element_validity_min_detF", U, required=True, detail="incomplete displacement field"))
        else:
            out.append(CheckResult("element_validity_min_detF", CheckStatus.PASS if jmin >= tl else CheckStatus.FAIL,
                                   jmin, tl, True, "min det(F) over 2x2 Gauss points of all deformable-body elements"))
    else:
        out.append(CheckResult("element_validity_min_detF", U, required=True, detail="no displacement field"))
    # 7. contact penetration (slave nodes vs deformed platen face)
    u_pbot = dat.get("u:PBOT", {})
    if u_final and u_pbot:
        up = u_pbot[max(u_pbot)]
        y_face = mesh["meta"]["platen_y0"] + sum(v[1] for v in up.values()) / len(up)
        x_end = mesh["meta"]["platen_w"]
        pen = 0.0
        for n in mesh["slave_nodes"]:
            x0, y0 = mesh["nodes"][n]
            x, y = x0 + u_final[n][0], y0 + u_final[n][1]
            if x <= x_end:
                pen = max(pen, y - y_face)
        rel = pen / mesh["meta"]["elem_size"]
        if not all(math.isfinite(c) for n in mesh["slave_nodes"] for c in u_final[n][:2]) or not math.isfinite(y_face):
            rel = math.nan
        tl = tol.get("penetration_rel_elem", 0.1)
        out.append(CheckResult("contact_penetration", CheckStatus.PASS if rel <= tl else CheckStatus.FAIL, rel, tl,
                               True, f"max penetration {pen:.4g} mm / element size {mesh['meta']['elem_size']:.3g} mm"))
    else:
        out.append(CheckResult("contact_penetration", U, required=True, detail="no displacement output"))
    # 8. ring: no self-penetration across the symmetry plane (inner surface)
    if spec.family == "ring":
        if u_final:
            # A node of the inner surface crossing a symmetry plane would penetrate its mirror image
            # (self-contact is not modelled, so this must not happen within the benchmark range).
            coords = [mesh["nodes"][n] for n in mesh["inner_nodes"]]
            ys = [y0 + u_final[n][1] for n, (x0, y0) in zip(mesh["inner_nodes"], coords) if y0 > 1e-9]
            xs = [x0 + u_final[n][0] for n, (x0, y0) in zip(mesh["inner_nodes"], coords) if x0 > 1e-9]
            vals = ys + xs
            gap = min(vals) / spec.geometry["r_out"] if vals else None
            out.append(CheckResult("no_inner_self_penetration",
                                   CheckStatus.PASS if gap is not None and gap > 0 else CheckStatus.FAIL,
                                   gap, 0.0, True,
                                   "min coordinate (y, resp. x) of inner-surface nodes off the symmetry planes / "
                                   "r_out; must stay > 0"))
        else:
            out.append(CheckResult("no_inner_self_penetration", U, required=True, detail="no displacement output"))
    # 9. stored energy (computed from the displacement field) vs reference (same computation)
    e_att = strain_energy(spec, mesh, u_final) if u_final else None
    if usable_ref and ref.get("energy_final") and _finite(e_att):
        e = abs(e_att - ref["energy_final"]) / abs(ref["energy_final"])
        tl = tol.get("energy_rel", 0.03)
        out.append(CheckResult("strain_energy_vs_reference", CheckStatus.PASS if e <= tl else CheckStatus.FAIL, e, tl,
                               True, f"W={e_att:.6g}, W_ref={ref['energy_final']:.6g} N mm/mm (from nodal "
                                     f"displacements, Neo-Hooke/SVK at Gauss points)"))
    elif usable_ref and ref.get("energy_final") and u_final:
        out.append(CheckResult("strain_energy_vs_reference", CheckStatus.FAIL, None, None, True,
                               "stored energy not computable (non-finite field or inverted element)"))
    else:
        out.append(CheckResult("strain_energy_vs_reference", U, required=True,
                               detail="no displacement output or no reliable reference"))
    # 10. external work vs stored energy (informational: trapezoidal work depends on the printed increments)
    # Block family only: for the bending-dominated ring the bilinear post-processing of the nodal field
    # contains parasitic shear (observed ~1.8x the external work), so the comparison would be meaningless.
    if spec.family == "block" and _finite(e_att) and len(travel) >= 2 and all(math.isfinite(f) for f in force):
        w = sum(0.5 * (f0 + f1) * (x1 - x0) for x0, x1, f0, f1 in zip(travel, travel[1:], force, force[1:]))
        w += 0.5 * force[0] * travel[0]
        out.append(CheckResult("work_vs_stored_energy", CheckStatus.PASS if w >= e_att * 0.98 else CheckStatus.FAIL,
                               (w - e_att) / max(abs(w), 1e-30), -0.02, False,
                               "informational; trapezoidal work along printed increments vs computed stored energy"))
    return out
