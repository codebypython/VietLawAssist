import pytest
from research.v3.unified import stage_cpu as cpu


def ok():
    return dict(manifest_sha256=cpu.MANIFEST, accounts=10, rounds=5, synthetic_only=True,
                acceptance_evidence=False, storage_replay_verified=True, gpu_rpc_enabled=False,
                measurements=[dict(status=200, attempted=False, authored=False) for _ in range(50)])


@pytest.mark.parametrize("change", [
    {"manifest_sha256":"f"*64}, {"synthetic_only":False}, {"acceptance_evidence":True},
    {"gpu_rpc_enabled":True}, {"storage_replay_verified":False}, {"accounts":2}, {"rounds":1},
    {"measurements":ok()["measurements"][:49]},
])
def test_no_live_substitutions_or_partial_rounds(change):
    assert cpu.verify(ok())["completed"] == 50
    with pytest.raises(ValueError):
        cpu.verify({**ok(), **change})


@pytest.mark.parametrize("change",[{"status":429},{"attempted":True},{"authored":True},{"status":0}])
def test_reject_failed_or_modelled_greetings(change):
    result = ok()
    result["measurements"][17].update(change)
    with pytest.raises(ValueError):
        cpu.verify(result)
