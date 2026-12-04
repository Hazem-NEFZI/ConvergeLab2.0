"""Independent reference solutions used by the stage-1 checks.

These do not use the finite-element solver at all.

1. ``plane_strain_compression``: homogeneous plane-strain compression of a
   compressible Neo-Hooke solid exactly as defined by CalculiX
   (W = C10 (I1_bar - 3) + (J - 1)^2 / D1), traction-free laterally.  With
   frictionless platens and symmetry planes the FE block solution must be
   homogeneous and match this to solver tolerance.

2. ``ring_diametral_stiffness``: small-deflection stiffness of a ring loaded by
   two equal and opposite diametral line loads (classical curved-beam result
   as tabulated in Roark's Formulas for Stress and Strain, ring case "two
   equal and opposite radial loads", with hoop-stress (alpha) and shear
   (beta) corrections).  This is a plausibility check only: it assumes point
   loads (the FE model has a growing contact patch), small strain and a
   moderately thin ring.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


def _neo_hooke_cauchy_principal(lx: float, ly: float, lz: float, c10: float, d1: float):
    j = lx * ly * lz
    i1 = lx * lx + ly * ly + lz * lz
    pre = 2.0 * c10 / j * j ** (-2.0 / 3.0)
    vol = 2.0 / d1 * (j - 1.0)
    return (
        pre * (lx * lx - i1 / 3.0) + vol,
        pre * (ly * ly - i1 / 3.0) + vol,
        pre * (lz * lz - i1 / 3.0) + vol,
    )


@dataclass
class HomogeneousState:
    stretch_y: float  # imposed (compression: < 1)
    stretch_x: float  # lateral stretch from sigma_xx = 0
    sigma_yy: float  # Cauchy stress, MPa (negative in compression)
    force_per_thickness_quarter: float  # N/mm, = sigma_yy * current half-width


def plane_strain_compression(stretch_y: float, c10: float, d1: float, half_width: float) -> HomogeneousState:
    """Solve sigma_xx(lambda_x) = 0 by bisection (monotone in lambda_x)."""
    if not (0.0 < stretch_y <= 1.0 + 1e-12):
        raise ValueError("stretch_y must be in (0, 1]")

    def sxx(lx):
        return _neo_hooke_cauchy_principal(lx, stretch_y, 1.0, c10, d1)[0]

    lo, hi = 1e-3, 1.0
    while sxx(hi) < 0.0:  # expand until lateral stress becomes tensile
        hi *= 1.5
        if hi > 1e3:
            raise RuntimeError("no lateral equilibrium found")
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if sxx(mid) > 0.0:
            hi = mid
        else:
            lo = mid
        if hi - lo < 1e-14:
            break
    lx = 0.5 * (lo + hi)
    syy = _neo_hooke_cauchy_principal(lx, stretch_y, 1.0, c10, d1)[1]
    return HomogeneousState(stretch_y, lx, syy, syy * lx * half_width)


def ring_diametral_stiffness(r_out: float, t: float, youngs: float, poisson: float, plane_strain: bool = True,
                             shear_form_factor: float = 1.2) -> float:
    """Load per unit length W divided by the decrease of the loaded diameter (N/mm per mm).

    Uses the centroidal radius R = r_out - t/2, I = t^3/12, A = t (unit width).
    Delta D_v = (W R^3 / (E I)) * (k1 * pi/4 - 2 k2^2 / pi), k1 = 1 - alpha + beta,
    k2 = 1 - alpha, alpha = I/(A R^2), beta = F E I / (G A R^2).
    In plane strain E is replaced by E/(1 - nu^2) (no anticlastic curvature).
    """
    r = r_out - 0.5 * t
    e = youngs / (1.0 - poisson ** 2) if plane_strain else youngs
    g = youngs / (2.0 * (1.0 + poisson))
    inertia, area = t ** 3 / 12.0, t
    alpha = inertia / (area * r * r)
    beta = shear_form_factor * e * inertia / (g * area * r * r)
    k1, k2 = 1.0 - alpha + beta, 1.0 - alpha
    coeff = k1 * math.pi / 4.0 - 2.0 * k2 * k2 / math.pi
    return e * inertia / (coeff * r ** 3)
