from hashlib import sha256
import json
from pathlib import Path

import pytest

from research.v3.unified.modal_t4 import restart_store as store
from VietLawAssist_Cloud_V2.training.v3.checkpoint import (
    _SHA_FIELDS,
    canonical_json,
    write_checkpoint,
)


JOB = "1" * 64
TASK = "ta-first"
NEXT = "ta-second"
MEMBERS = {
    "adapter_config.json": b"config",
    "adapter_model.safetensors": b"adapter",
    "state.json": b"state",
    "state.safetensors": b"optimizer",
}


def checkpoint(root, step, start, *, job=JOB, content=None):
    root.mkdir(exist_ok=True)
    identity = dict.fromkeys(_SHA_FIELDS, "a" * 64)
    identity.update(budget_receipt=job, run_id="trial-C3", arm="C3", seed=3407, code_sha="b" * 64,
                    model_revision="c" * 40, decoding={"do_sample": False})
    for i in range(start, step + 1):
        (root / f"update-{i:06d}.json").write_bytes(canonical_json({"step": i, "epoch": 1, "seconds": 10}))
    return write_checkpoint(root, identity, step=step, epoch=1, state_files=content or MEMBERS)


def test_absent_store_and_source(tmp_path):
    source, volume, output = (tmp_path / name for name in ("source", "volume", "out"))
    assert store.snapshot(source, volume, JOB, TASK) == 0
    assert store.recover(volume, output, JOB) == 0
    assert not list(output.iterdir())


def test_snapshot_then_recover_full_history(tmp_path):
    source, volume, output = (tmp_path / name for name in ("source", "volume", "out"))
    first, _ = checkpoint(source, 2, 1)
    second, pin = checkpoint(source, 4, 3)
    (source / "update-000005.json").write_bytes(b"in-progress")
    assert store.snapshot(source, volume, JOB, TASK) == 4
    record = json.loads((volume / "restart-000004.json").read_bytes())
    assert record["task_id"] == TASK
    assert record["job_sha256"] == JOB
    assert record["manifest_sha256"] == pin
    assert record["previous_sha256"] == sha256((volume / "restart-000002.json").read_bytes()).hexdigest()
    assert store.recover(volume, output, JOB) == 4
    assert sorted(p.name for p in output.iterdir()) == [
        first.name, second.name, *(f"update-{i:06d}.json" for i in range(1, 5))]
    for path in output.rglob("*"):
        if path.is_file():
            assert path.read_bytes() == (source / path.relative_to(output)).read_bytes()


def test_suffix_only_retry_and_merged_tree(tmp_path):
    first, retry, volume, output = (tmp_path / name for name in ("first", "retry", "volume", "out"))
    checkpoint(first, 2, 1)
    assert store.snapshot(first, volume, JOB, TASK) == 2
    checkpoint(retry, 4, 3)
    assert store.snapshot(retry, volume, JOB, NEXT) == 4
    assert json.loads((volume / "restart-000002.json").read_bytes())["task_id"] == TASK
    assert json.loads((volume / "restart-000004.json").read_bytes())["task_id"] == NEXT
    assert store.recover(volume, output, JOB) == 4
    assert store.snapshot(output, volume, JOB, NEXT) == 4


def test_partial_later_copy_does_not_replace_pinned_prefix(tmp_path):
    first, retry, volume, output = (tmp_path / name for name in ("first", "retry", "volume", "out"))
    checkpoint(first, 2, 1)
    assert store.snapshot(first, volume, JOB, TASK) == 2
    record = (volume / "restart-000002.json").read_bytes()
    (volume / "step-000004").mkdir()
    (volume / "step-000004" / "state.safetensors").write_bytes(b"partial")
    (volume / "update-000003.json").write_bytes(b"partial")
    (volume / ".checkpoint-hidden").mkdir()
    assert store.recover(volume, output, JOB) == 2
    assert not (output / "step-000004").exists()
    checkpoint(retry, 4, 3)
    assert store.snapshot(retry, volume, JOB, NEXT) == 4
    assert (volume / "restart-000002.json").read_bytes() == record
    assert (volume / "step-000004" / "state.safetensors").read_bytes() == MEMBERS["state.safetensors"]
    assert json.loads((volume / "update-000003.json").read_bytes())["step"] == 3


@pytest.mark.parametrize("member", ["step-000002/state.safetensors", "step-000002/MANIFEST.json",
                                    "update-000001.json", "restart-000002.json"])
def test_recover_rejects_corrupt_committed_files(tmp_path, member):
    first, volume, output = (tmp_path / name for name in ("first", "volume", "out"))
    checkpoint(first, 2, 1)
    store.snapshot(first, volume, JOB, TASK)
    path = volume / member
    path.write_bytes(b"x" * path.stat().st_size)
    with pytest.raises(ValueError):
        store.recover(volume, output, JOB)
    assert not output.exists()


def test_missing_prefix_marker_detected(tmp_path):
    source, volume, output = (tmp_path / name for name in ("source", "volume", "out"))
    checkpoint(source, 2, 1)
    checkpoint(source, 4, 3)
    store.snapshot(source, volume, JOB, TASK)
    (volume / "restart-000002.json").unlink()
    with pytest.raises(ValueError):
        store.recover(volume, output, JOB)


def test_snapshot_detects_wrong_input_scope(tmp_path):
    source, volume, output = (tmp_path / name for name in ("source", "volume", "out"))
    checkpoint(source, 2, 1, job="9" * 64)
    with pytest.raises(ValueError):
        store.snapshot(source, volume, JOB, TASK)
    assert not (volume / "restart-000002.json").exists()
    store.snapshot(source, volume, "9" * 64, TASK)
    with pytest.raises(ValueError):
        store.recover(volume, output, JOB)


def test_snapshot_does_not_rehash_committed_tensors(tmp_path, monkeypatch):
    source, volume = (tmp_path / name for name in ("source", "volume"))
    checkpoint(source, 2, 1)
    store.snapshot(source, volume, JOB, TASK)
    checkpoint(source, 4, 3)
    original = Path.open

    def exclude_prior_tensors(path, *args, **kwargs):
        if path.parent.name == "step-000002" and path.suffix == ".safetensors":
            pytest.fail("snapshot reread a committed tensor")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", exclude_prior_tensors)
    assert store.snapshot(source, volume, JOB, TASK) == 4
    assert store.snapshot(source, volume, JOB, NEXT) == 4


def test_snapshot_rejects_incomplete_telemetry_before_new_commit(tmp_path):
    source, volume = (tmp_path / name for name in ("source", "volume"))
    checkpoint(source, 2, 1)
    (source / "update-000002.json").unlink()
    with pytest.raises(ValueError):
        store.snapshot(source, volume, JOB, TASK)
    assert not (volume / "restart-000002.json").exists()


def test_refuses_existing_nonempty_destination(tmp_path):
    source, volume, output = (tmp_path / name for name in ("source", "volume", "out"))
    checkpoint(source, 2, 1)
    store.snapshot(source, volume, JOB, TASK)
    output.mkdir()
    (output / "existing").write_bytes(b"original")
    with pytest.raises(ValueError):
        store.recover(volume, output, JOB)
    assert (output / "existing").read_bytes() == b"original"


def test_refuses_file_symlinks(tmp_path):
    source, volume = (tmp_path / name for name in ("source", "volume"))
    checkpoint(source, 2, 1)
    link = source / "step-000002/state.safetensors"
    target = tmp_path / "outside"
    link.rename(target)
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks unavailable on this host")
    with pytest.raises(ValueError):
        store.snapshot(source, volume, JOB, TASK)
    assert not (volume / "restart-000002.json").exists()


def test_ignores_in_progress_copy_of_already_committed_source_prefix(tmp_path):
    first, retry, volume = (tmp_path / name for name in ("first", "retry", "volume"))
    checkpoint(first, 2, 1)
    store.snapshot(first, volume, JOB, TASK)
    checkpoint(retry, 4, 3)
    (retry / "step-000002").mkdir()
    (retry / "step-000002" / "state.safetensors").write_bytes(b"data is being copied")
    (retry / "update-000001.json").write_bytes(b"{")
    assert store.snapshot(retry, volume, JOB, NEXT) == 4
    (retry / "run-receipt.json").write_bytes(b"published")
    with pytest.raises(ValueError):
        store.snapshot(retry, volume, JOB, NEXT)
