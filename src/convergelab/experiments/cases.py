"""Benchmark case set: base models (groups) and their variants.

A *group* is a base model (family, geometry, mesh, contact formulation,
reinforcement).  Variants of a group change friction, imposed compression and
the as-submitted initial increment.  All variants of a group always stay in
the same data split (grouped splits), so near-duplicate models cannot leak
from training into test.

The design is a deterministic sample of a full factorial grid (seeded), not a
selection made after looking at outcomes.  The failure rate it produces is
whatever the solver produces; it is not tuned to any target ratio.
"""
from __future__ import annotations

import itertools
import random
from dataclasses import dataclass
from typing import Dict, List

from ..benchmarks.compression import CaseSpec

S2S, N2S = "SURFACE TO SURFACE", "NODE TO SURFACE"


@dataclass
class CaseDef:
    case_id: str
    group_id: str
    family: str
    spec: CaseSpec


def block_groups() -> List[Dict]:
    out = []
    for (a, b), (cname, h), ctype in itertools.product([(20.0, 10.0), (12.0, 10.0)], [("coarse", 2.5), ("fine", 1.25)],
                                                       [N2S, S2S]):
        out.append({"family": "block", "geometry": {"a": a, "b": b},
                    "mesh": {"nx": max(2, round(a / h)), "ny": max(2, round(b / h))}, "ctype": ctype,
                    "label": f"a{a:g}_b{b:g}_{cname}_{'n2s' if ctype == N2S else 's2s'}"})
    return out


def ring_groups() -> List[Dict]:
    out = []
    for t, e, ctype in itertools.product([2.5, 4.0], [0.0, 500.0], [N2S, S2S]):
        out.append({"family": "ring", "geometry": {"r_out": 20.0, "t": t}, "mesh": {"nr": 3, "nt": 32},
                    "ctype": ctype, "reinforcement": {"row_from_outside": 1, "youngs": e},
                    "label": f"t{t:g}_E{e:g}_{'n2s' if ctype == N2S else 's2s'}"})
    return out


BLOCK_VARIANTS = list(itertools.product([0.0, 0.2, 0.4, 0.6], [0.3, 0.45, 0.6], [1.0, 0.2]))
RING_VARIANTS = list(itertools.product([0.0, 0.3, 0.6], [0.45, 0.55, 0.65], [1.0, 0.25]))


def build_case_set(seed: int = 20261204, per_block_group: int = 12, per_ring_group: int = 9) -> List[CaseDef]:
    rng = random.Random(seed)
    cases: List[CaseDef] = []
    for gi, g in enumerate(block_groups(), 1):
        gid = f"blk{gi:02d}_{g['label']}"
        for vi, (mu, c, dt) in enumerate(sorted(rng.sample(BLOCK_VARIANTS, per_block_group)), 1):
            spec = CaseSpec.from_dict({"family": "block", "geometry": g["geometry"], "mesh": g["mesh"],
                                       "compression": c, "contact": {"friction": mu, "ctype": g["ctype"]},
                                       "numerics": {"initial_increment": dt}})
            cases.append(CaseDef(f"{gid}_v{vi:02d}", gid, "block", spec))
    for gi, g in enumerate(ring_groups(), 1):
        gid = f"rng{gi:02d}_{g['label']}"
        for vi, (mu, c, dt) in enumerate(sorted(rng.sample(RING_VARIANTS, per_ring_group)), 1):
            spec = CaseSpec.from_dict({"family": "ring", "geometry": g["geometry"], "mesh": g["mesh"],
                                       "compression": c, "contact": {"friction": mu, "ctype": g["ctype"]},
                                       "numerics": {"initial_increment": dt}, "reinforcement": g["reinforcement"]})
            cases.append(CaseDef(f"{gid}_v{vi:02d}", gid, "ring", spec))
    return cases


def smoke_case_set() -> List[CaseDef]:
    """Two groups x two variants: used by the end-to-end test (minutes, not hours)."""
    out = []
    for c in build_case_set():
        if c.group_id.startswith(("blk01", "rng03")) and c.case_id.endswith(("_v01", "_v09")):
            out.append(c)
    return out
