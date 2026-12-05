"""Experiment 4 case set: what its protocol claims about novelty is true."""
import collections

from convergelab.experiments.cases4 import build_holdout4_case_set
from convergelab.experiments.runner import select_case_set


def _earlier():
    out = []
    for name in ("exp1", "exp2", "exp3"):
        out += select_case_set(name)
    return out


def _geo(c):
    return c.family, tuple(sorted(c.spec.geometry.items())), tuple(sorted(c.spec.mesh.items()))


def test_size_and_determinism():
    a, b = build_holdout4_case_set(), build_holdout4_case_set()
    assert [c.case_id for c in a] == [c.case_id for c in b]
    assert len(a) == 120 and len({c.group_id for c in a}) == 10
    assert len({c.spec.physics_hash() for c in a}) == 40
    assert collections.Counter(c.family for c in a) == {"block": 72, "ring": 48}


def test_nothing_shared_with_the_training_experiments():
    old, new = _earlier(), build_holdout4_case_set()
    assert not {c.spec.physics_hash() for c in old} & {c.spec.physics_hash() for c in new}
    assert not {_geo(c) for c in old} & {_geo(c) for c in new}
    assert not {c.group_id for c in old} & {c.group_id for c in new}


def test_new_friction_values_and_penalties():
    old, new = _earlier(), build_holdout4_case_set()
    assert {0.25, 0.45} <= {c.spec.contact.friction for c in new}
    assert not {0.25, 0.45} & {c.spec.contact.friction for c in old}
    new_pen = {30.0, 80.0, 100.0}
    assert not new_pen & {c.spec.contact.penalty for c in old}
    by_group = {c.group_id: c.spec.contact.penalty for c in new}
    assert sum(p in new_pen for p in by_group.values()) == 8
