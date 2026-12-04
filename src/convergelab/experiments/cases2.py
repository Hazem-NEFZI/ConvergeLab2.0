"""Experiment 2: as-submitted numerical settings vary, physics restricted to models with a verified answer.

Why a second experiment.  In experiment 1 the as-submitted decks differed only
in their initial increment, most failures were not recoverable by any numerical
action, and every recoverable case was recovered by the first action of the
fixed sequence: the comparison could not discriminate between policies.
Experiment 2 asks the question in the regime where it is meaningful: failures
caused by the *numerical settings a user submitted*, on models for which a
verified answer is computable.

Design (fixed before any experiment-2 run; ``docs/experiment2_protocol.md``):

* **Physics.**  Every distinct physical model (physics hash) of experiment 1
  that has a *reliable* reference solution (two refined runs that agree).
  Selection uses only the reference runs, never a policy outcome.  The list is
  frozen in ``data/exp2_physics.json`` (written by :func:`freeze_physics`).
* **As-submitted numerical settings** (all five for every model):

  ``default``         initial increment = step, CalculiX defaults otherwise
  ``min_inc_large``   initial 0.25, minimum increment 0.05
  ``inc_count_tight`` initial 0.05, maximum 0.05, at most 20 increments
  ``tight_controls``  initial 0.1, ``*CONTROLS`` with at most 10 Newton
                      iterations and 3 cutbacks per increment (defaults 16 and 5)
  ``direct_coarse``   ``*STATIC,DIRECT``: 10 fixed increments of 0.1

  These are numerical settings only: the physics hash is identical across the
  five, so all five share one reference solution.
"""
from __future__ import annotations

import json
import os
from typing import Dict, List

from ..benchmarks.compression import CaseSpec
from .cases import CaseDef

PHYSICS_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "exp2_physics.json")

NUMERICS_VARIANTS: Dict[str, Dict] = {
    "default": {"initial_increment": 1.0},
    "min_inc_large": {"initial_increment": 0.25, "min_increment": 0.05},
    "inc_count_tight": {"initial_increment": 0.05, "max_increment": 0.05, "max_increments": 20},
    "tight_controls": {"initial_increment": 0.1, "controls_time_incrementation": "4,8,9,10,10,4,12,3,6,3"},
    "direct_coarse": {"initial_increment": 0.1, "direct": True},
}


def freeze_physics(exp1_db: str, out: str = PHYSICS_FILE) -> List[Dict]:
    """Select the physics of experiment 1 with a reliable reference and write them to ``out``."""
    from ..database import Store
    st = Store(exp1_db)
    by_hash: Dict[str, Dict] = {}
    for row in st.cases():
        ref = st.reference(row["case_id"])
        if not ref or not ref["reliable"]:
            continue
        spec = json.loads(row["spec_json"])
        spec.pop("numerics", None)
        e = by_hash.setdefault(row["physics_hash"], {"physics_hash": row["physics_hash"], "group_id": row["group_id"],
                                                    "family": row["family"], "spec": spec, "source_cases": []})
        e["source_cases"].append(row["case_id"])
    phys = sorted(by_hash.values(), key=lambda e: (e["group_id"], e["spec"]["contact"]["friction"],
                                                   e["spec"]["compression"], e["physics_hash"]))
    doc = {"selection_rule": "distinct physics of experiment 1 with a reliable reference solution "
                             "(two refined runs agree within 1/3 of the verification tolerances)",
           "source": "experiment 1 database (convergelab benchmark, 168 cases)", "n": len(phys), "physics": phys}
    with open(out, "w") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
    return phys


def build_numerics_case_set(physics_file: str = PHYSICS_FILE) -> List[CaseDef]:
    phys = json.load(open(physics_file))["physics"]
    cases: List[CaseDef] = []
    count: Dict[str, int] = {}
    for e in phys:
        g = e["group_id"]
        count[g] = count.get(g, 0) + 1
        for name, num in NUMERICS_VARIANTS.items():
            spec = CaseSpec.from_dict({**e["spec"], "numerics": {**num, "label": name}})
            assert spec.physics_hash() == e["physics_hash"], "physics changed while building experiment 2"
            cases.append(CaseDef(f"{g}_p{count[g]:02d}_{name}", g, e["family"], spec))
    return cases
