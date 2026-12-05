"""Experiment 4: held-out test set for the ConvergeLab 2.1 models (trained on experiments 1-3).

Written down before any experiment-4 run and before the 2.1 models were trained
(``docs/experiment4_protocol.md``).  Never used for training, feature design, model
selection or threshold selection.

What is new compared with experiments 1, 2 and 3 (the 2.1 training data):

* **Base models (groups).**  Ten new groups (6 block, 4 ring).  Every group has a
  geometry or mesh that occurs in no earlier experiment, a material from a set that
  includes two new parameter sets, and a contact penalty mostly outside the earlier
  values (earlier: 20, 50, 150 MPa/mm; new here: 30, 80, 100).
* **Friction coefficients** 0.25 and 0.45 never occur in the training data (earlier:
  0, 0.2, 0.3, 0.4, 0.5, 0.6).
* **As-submitted numerical settings:** the same nine settings as experiment 3.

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
from .cases3 import MATERIALS as MATERIALS3
from .cases3 import NUMERICS_POOL

SEED = 20261206

MATERIALS: Dict[str, Dict[str, float]] = {
    **MATERIALS3,
    "M4": {"c10": 0.32, "d1": 0.035},   # new: between M1 and M2
    "M5": {"c10": 0.55, "d1": 0.018},   # new: between M1 and M3
}

# (label, geometry, mesh, contact type, material, penalty MPa/mm)
BLOCK_GROUPS = [
    ("a18_b9_h1.5_s2s_M4_P30", {"a": 18.0, "b": 9.0}, {"nx": 12, "ny": 6}, S2S, "M4", 30.0),
    ("a14_b7_h1_n2s_M5_P80", {"a": 14.0, "b": 7.0}, {"nx": 14, "ny": 7}, N2S, "M5", 80.0),
    ("a28_b14_h2_s2s_M2_P100", {"a": 28.0, "b": 14.0}, {"nx": 14, "ny": 7}, S2S, "M2", 100.0),
    ("a12_b6_h1.5_n2s_M3_P30", {"a": 12.0, "b": 6.0}, {"nx": 8, "ny": 4}, N2S, "M3", 30.0),
    ("a20_b8_h2_s2s_M1_P80", {"a": 20.0, "b": 8.0}, {"nx": 10, "ny": 4}, S2S, "M1", 80.0),
    ("a22_b11_h1_n2s_M4_P150", {"a": 22.0, "b": 11.0}, {"nx": 22, "ny": 11}, N2S, "M4", 150.0),
]
# (label, geometry, mesh, contact type, material, penalty MPa/mm, reinforcement modulus MPa)
RING_GROUPS = [
    ("r18_t2.5_nt28_E0_s2s_M4_P30", {"r_out": 18.0, "t": 2.5}, {"nr": 3, "nt": 28}, S2S, "M4", 30.0, 0.0),
    ("r18_t4_nt28_E500_n2s_M5_P80", {"r_out": 18.0, "t": 4.0}, {"nr": 3, "nt": 28}, N2S, "M5", 80.0, 500.0),
    ("r22_t3_nt36_E1500_s2s_M2_P100", {"r_out": 22.0, "t": 3.0}, {"nr": 3, "nt": 36}, S2S, "M2", 100.0, 1500.0),
    ("r30_t4_nr4_nt48_E0_n2s_M3_P50", {"r_out": 30.0, "t": 4.0}, {"nr": 4, "nt": 48}, N2S, "M3", 50.0, 0.0),
]

FRICTIONS = (0.0, 0.25, 0.45)
BLOCK_COMPRESSION = (0.35, 0.5, 0.65)
RING_COMPRESSION = (0.4, 0.5, 0.6)

PHYSICS_PER_GROUP = 4
NUMERICS_PER_PHYSICS = 3


def build_holdout4_case_set(seed: int = SEED) -> List[CaseDef]:
    rng = random.Random(seed)
    cases: List[CaseDef] = []
    groups = [("block", g[0], g[1], g[2], g[3], g[4], g[5], 0.0) for g in BLOCK_GROUPS] + \
             [("ring", g[0], g[1], g[2], g[3], g[4], g[5], g[6]) for g in RING_GROUPS]
    for gi, (family, label, geom, mesh, ctype, mat, penalty, reinf) in enumerate(groups, 1):
        gid = f"x4{'blk' if family == 'block' else 'rng'}{gi:02d}_{label}"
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
