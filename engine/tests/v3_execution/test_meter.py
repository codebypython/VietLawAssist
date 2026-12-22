"""Resource and restart controls for the offline E04 rehearsal."""
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor

import pytest

from research.v3.execution.meter import Budget, Usage, Run, Simulation, Denied, admit


@pytest.fixture
def job():
    return Run("sim-23", "04", "kaggle", "T4", "pilot-C3", "a" * 64, 1, 4, 0)


@pytest.fixture
def budget(job):
    return Budget(job, 1, 40001, 10, 0)


@pytest.fixture
def usage():
    return Usage(100, 0, 0, 30, 0.85, 12, 18)


def test_zero_cost_verified(job, budget, usage):
    assert admit(job, budget, usage, 100) is None


@pytest.mark.parametrize("field,value", [
    ("observed", 150), ("observed", 30), ("hours", 8), ("hours", -1),
    ("remaining", 3), ("spent", .01), ("peak_vram_fraction", .91),
    ("scratch_gib", 16), ("disk_gib", 0), ("remaining", float("nan")),
    ("spent", float("inf")), ("stopped", True), ("revoked", True),
])
def test_no_meter_or_unsafe(job, budget, usage, field, value):
    with pytest.raises(Denied):
        admit(job, budget, replace(usage, **{field: value}), 100)


@pytest.mark.parametrize("change", [
    {"devices": 2}, {"owner": "03"}, {"digest": "invalid"}, {"run_id": "../other"},
    {"estimate_hours": 0}, {"estimate_usd": 0.01}, {"estimate_usd": -1},
    {"estimate_hours": 11}, {"devices": True},
])
def test_invalid_even_when_bound(job, budget, usage, change):
    bad = replace(job, **change)
    with pytest.raises(Denied):
        admit(bad, replace(budget, run=bad), usage, 100)


def test_missing_inputs_and_mismatch(job, budget, usage):
    for b in (None, replace(budget, start=120), replace(budget, expires=400),
              replace(budget, run=replace(job, digest="b" * 64)),
              replace(budget, max_hours=0)):
        with pytest.raises(Denied):
            admit(job, b, usage, 100)
    with pytest.raises(Denied):
        admit(job, budget, None, 100)


def test_dollar_threshold_and_forecast(job, budget, usage):
    job = replace(job, estimate_usd=2)
    budget = replace(budget, run=job, max_usd=10)
    admit(job, budget, replace(usage, spent=7), 100)
    for spent in [8, 10, 11]:
        with pytest.raises(Denied):
            admit(job, budget, replace(usage, spent=spent), 100)
    with pytest.raises(Denied):
        admit(job, replace(budget, max_usd=1), usage, 100)


def test_one_winner_and_no_automatic_restart(job, budget, usage, tmp_path):
    def compete(_):
        try:
            return Simulation(tmp_path).acquire(job, budget, usage, 100)
        except Denied:
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        winners = [x for x in pool.map(compete, range(12)) if x]
    assert len(winners) == 1
    token = winners[0]
    restored = Simulation(tmp_path)
    assert restored.inspect()["run"]["run_id"] == job.run_id
    with pytest.raises(Denied):
        restored.heartbeat("unknown", usage, 101)
    restored.heartbeat(token, usage, 101)
    assert restored.inspect()["heartbeat"] == 101
    with pytest.raises(Denied):
        restored.heartbeat(token, replace(usage, revoked=True), 102)
    with pytest.raises(Denied):
        restored.heartbeat(token, usage, 103)
    with pytest.raises(Denied):
        restored.release(token, worker_stopped=True, volumes_checked=False, billing_checked=True)
    with pytest.raises(Denied):
        restored.acquire(job, replace(budget, expires=90000), replace(usage, observed=50000), 50000)
    receipt = restored.release(token, worker_stopped=True, volumes_checked=True, billing_checked=True)
    assert receipt.is_file() and restored.inspect() is None
    with pytest.raises(Denied):
        restored.acquire(job, budget, usage, 100)


def test_corrupt_lease_stays_closed(job, budget, usage, tmp_path):
    ctl = Simulation(tmp_path)
    ctl.acquire(job, budget, usage, 100)
    ctl.path.write_bytes(b"{")
    with pytest.raises(Denied):
        ctl.acquire(job, budget, usage, 101)
    with pytest.raises(Denied):
        ctl.inspect()


def test_interrupted_release_requires_matching_receipt(job, budget, usage, tmp_path):
    ctl = Simulation(tmp_path)
    token = ctl.acquire(job, budget, usage, 100)
    before = ctl.path.read_bytes()
    flags = dict(worker_stopped=True, volumes_checked=True, billing_checked=True)
    receipt = ctl.release(token, **flags)
    ctl.path.write_bytes(before)
    with pytest.raises(Denied):
        ctl.heartbeat(token, usage, 101)
    assert ctl.release(token, **flags) == receipt
    ctl.path.write_bytes(before)
    receipt.write_text("{}", encoding="utf8")
    with pytest.raises(Denied):
        ctl.release(token, **flags)
    assert ctl.path.exists()
