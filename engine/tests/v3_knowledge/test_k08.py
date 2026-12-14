from collections import Counter
from copy import deepcopy

import pytest

from research.v3.knowledge.families import (
    MODES, allocate, build_locks, components, validate_history, validate_lock,
)


def test_connected_families_never_split_indirectly():
    rows = [
        dict(family_id="1", source_group="x", graph="a", variant_root="a"),
        dict(family_id="2", source_group="x", graph="b", variant_root="b"),
        dict(family_id="3", source_group="y", graph="b", variant_root="c"),
        dict(family_id="4", source_group="z", graph="c", variant_root="d"),
    ]
    assert components(rows) == [("1", "2", "3"), ("4",)]
    rows[-1]["variant_root"] = "a"
    assert components(rows) == [("1", "2", "3", "4")]


def test_preregistration_invariants_without_any_real_question():
    rows = []
    for mode in MODES:
        for i in range(34):
            rows.append(dict(task=mode, topic="unit "+str(i), issue=mode+str(i),
                             graph=mode+str(i), outcome=("clarify" if i == 0 else
                             "exception" if i == 1 else "answer"),
                             difficulty="easy" if 2 <= i < 11 else
                             "hard" if i == 1 or i >= 27 else "medium"))
    allocation = allocate(rows)
    assert allocate(list(reversed(rows))) == allocation
    assert Counter(r["split"] for r in allocation) == dict(train=160, validation=32,
                                                            development=80, test=80)
    locks = build_locks(allocation)
    validate_lock(locks)
    assert all(sum(i["weight"] for i in rubric) == 10
               for rubric in locks["rubric.lock"]["modes"].values())
    invalid = deepcopy(allocation)
    invalid[0]["split"] = "train" if invalid[0]["split"] != "train" else "test"
    with pytest.raises(ValueError):
        validate_history(allocation, invalid)
    with pytest.raises(ValueError):
        validate_history(allocation, allocation[:-1])
    bad = deepcopy(locks)
    bad["protocol.lock"]["split_seed"] += 1
    with pytest.raises(ValueError):
        validate_lock(bad)
    rows[-1]["graph"] = rows[-2]["graph"]
    with pytest.raises(ValueError):
        allocate(rows)
