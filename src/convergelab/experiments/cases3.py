"""Experiment 3: held-out test set for the ConvergeLab 2.0 predictive models and policy D.

Written down before any experiment-3 run, before any predictive model was trained, and
never used for training or model selection (``docs/experiment3_protocol.md``).

What is new compared with experiments 1 and 2 (which are the training data):

* **Base models (groups).**  Ten new groups.  Every group differs from all 16 training
  groups in geometry or mesh, and most also in material constants and contact penalty.
  No group of experiment 3 shares a physics hash with experiments 1 or 2.
* **Material constants and contact penalty** outside the single training value
  (training: C10 = 0.4 MPa, D1 = 0.025 1/MPa, penalty 50 MPa/mm).
* **As-submitted numerical settings**: the training settings plus three settings that
  never occur in the training data (``direct_fine``, ``max_inc_cap``, ``min_inc_mid``).

The material constants are illustrative (a generic compressible Neo-Hooke solid), not data
of any real compound.  Selection is a seeded random sample of a declared grid; nothing
is chosen after looking at outcomes.
"""
from __future__ import annotations

import itertools
import random
from typing import Dict, List

from ..benchmarks.compression import CaseSpec
from .cases import N2S, S2S, CaseDef
from .cases2 import NUMERICS_VARIANTS

SEED = 20261205

MATERIALS: Dict[str, Dict[str, float]] = {
    "M1": {"c10": 0.4, "d1": 0.025},    # the training material
    "M2": {"c10": 0.25, "d1": 0.05},    # softer, more compressible
    "M3": {"c10": 0.8, "d1": 0.01},     # stiffer, closer to incompressible
}

# (label, geometry, mesh, contact type, material, penalty MPa/mm, reinforcement modulus MPa)
BLOCK_GROUPS = [
    ("a16_b8_h2_n2s_M2_P50", {"a": 16.0, "b": 8.0}, {"nx": 8, "ny": 4}, N2S, "M2", 50.0),
    ("a16_b8_h1_s2s_M3_P150", {"a": 16.0, "b": 8.0}, {"nx": 16, "ny": 8}, S2S, "M3", 150.0),
    ("a24_b12_h3_s2s_M1_P20", {"a": 24.0, "b": 12.0}, {"nx": 8, "ny": 4}, S2S, "M1", 20.0),
    ("a24_b12_h1.5_n2s_M3_P50", {"a": 24.0, "b": 12.0}, {"nx": 16, "ny": 8}, N2S, "M3", 50.0),
    ("a10_b10_h1.25_s2s_M2_P150", {"a": 10.0, "b": 10.0}, {"nx": 8, "ny": 8}, S2S, "M2", 150.0),
    ("a30_b10_h2.5_n2s_M1_P150", {"a": 30.0, "b": 10.0}, {"nx": 12, "ny": 4}, N2S, "M1", 150.0),
]
RING_GROUPS = [
    ("r15_t2_nt24_E0_s2s_M1_P50", {"r_out": 15.0, "t": 2.0}, {"nr": 3, "nt": 24}, S2S, "M1", 50.0, 0.0),
    ("r15_t3_nt24_E1000_n2s_M3_P20", {"r_out": 15.0, "t": 3.0}, {"nr": 3, "nt": 24}, N2S, "M3", 20.0, 1000.0),
    ("r25_t3_nt40_E0_n2s_M2_P150", {"r_out": 25.0, "t": 3.0}, {"nr": 3, "nt": 40}, N2S, "M2", 150.0, 0.0),
    ("r25_t5_nr4_nt40_E250_s2s_M1_P50", {"r_out": 25.0, "t": 5.0}, {"nr": 4, "nt": 40}, S2S, "M1", 50.0, 250.0),
]

FRICTIONS = (0.0, 0.3, 0.5)
BLOCK_COMPRESSION = (0.35, 0.5, 0.65)
RING_COMPRESSION = (0.4, 0.5, 0.6)

# training settings (experiments 1 and 2) plus three settings never seen in training
NUMERICS_POOL: Dict[str, Dict] = {
    "initial_full": {"initial_increment": 1.0},
    "initial_0.2": {"initial_increment": 0.2},
    "min_inc_large": dict(NUMERICS_VARIANTS["min_inc_large"]),
    "inc_count_tight": dict(NUMERICS_VARIANTS["inc_count_tight"]),
    "tight_controls": dict(NUMERICS_VARIANTS["tight_controls"]),
    "direct_coarse": dict(NUMERICS_VARIANTS["direct_coarse"]),
    "direct_fine": {"initial_increment": 0.05, "direct": True},  # new: 20 fixed increments
    "max_inc_cap": {"initial_increment": 0.1, "max_increment": 0.1, "max_increments": 30},  # new
    "min_inc_mid": {"initial_increment": 0.5, "min_increment": 0.02},  # new
}
NEW_NUMERICS = ("direct_fine", "max_inc_cap", "min_inc_mid")

PHYSICS_PER_GROUP = 4
NUMERICS_PER_PHYSICS = 3


def build_holdout_case_set(seed: int = SEED) -> List[CaseDef]:
    rng = random.Random(seed)
    cases: List[CaseDef] = []
    groups = [("block", g[0], g[1], g[2], g[3], g[4], g[5], 0.0) for g in BLOCK_GROUPS] + \
             [("ring", g[0], g[1], g[2], g[3], g[4], g[5], g[6]) for g in RING_GROUPS]
    for gi, (family, label, geom, mesh, ctype, mat, penalty, reinf) in enumerate(groups, 1):
        gid = f"x3{'blk' if family == 'block' else 'rng'}{gi:02d}_{label}"
        comp = BLOCK_COMPRESSION if family == "block" else RING_COMPRESSION
        physics = sorted(rng.sample(list(itertools.product(FRICTIONS, comp)), PHYSICS_PER_GROUP))
        for pi, (mu, c) in enumerate(physics, 1):
            names = sorted(rng.sample(sorted(NUMERICS_POOL), NUMERICS_PER_PHYSICS))
            for name in names:
                d = {"family": family, "geometry": geom, "mesh": mesh, "compression": c,
                     "material": MATERIALS[mat], "contact": {"friction": mu, "ctype": ctype, "penalty": penalty},
                     "numerics": {**NUMERICS_POOL[name], "label": name}}
                if family == "ring":
                    d["reinforcement"] = {"row_from_outside": 1, "youngs": reinf}
                cases.append(CaseDef(f"{gid}_p{pi:02d}_{name}", gid, family, CaseSpec.from_dict(d)))
    return cases
