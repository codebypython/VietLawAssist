from copy import deepcopy
from pathlib import Path

import pytest
from research.v3.knowledge.review_batch import assemble, pending, measure


def test_review_batch_keeps_independent_evidence_apart():
    root = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    batch = assemble(root)
    assert len(batch) == 16
    assert len({i["id"] for i in batch}) == 16
    assert not any("candidate-key" in str(i) for i in batch)
    assert all(len(i["digest"]) == 64 for i in batch)
    assert measure(batch, [], verified=None)["status"] == "UNMEASURED"
    assert all(not item["proof"] and not item["person_id"] for item in pending(batch, "A"))


def test_time_requires_distinct_evidence_and_exact_count():
    batch = [{"id": f"unit{i}", "digest": str(i).zfill(64), "task": "K07"} for i in range(16)]
    rows = [dict(r, person_id=slot, proof=f"fixture-{slot}-{r['id']}", minutes=3)
            for slot in ("A", "B") for r in pending(batch, slot)]
    assert measure(batch, rows, verified=None)["status"] == "UNMEASURED"
    assert measure(batch, rows, verified=lambda _: True)["person_minutes"] == 96
    for patch in [{"person_id": "B"}, {"minutes": -1}, {"minutes": float("nan")},
                  {"digest": "a"*64}, {"minutes": True}, {"slot": "B"}]:
        bad = deepcopy(rows)
        bad[0].update(patch)
        with pytest.raises(ValueError):
            measure(batch, bad, verified=lambda _: True)
