"""Recovery must verify the receipt, dependencies, source tree and logs."""
import json
from pathlib import Path

import pytest

from research.v3.execution import evidence as ev


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf8")
    return path


def fixture(root, task="E04"):
    receipt = root / "coordination/04" / task / "001/receipt.json"
    inp = write(root / "02-planning/plan.json", {"version": 1})
    log = write(receipt.parent / "check.log", {"ok": True})
    out = write(root / "04-execution/artifacts" / task / "result.json", {"count": 1})
    data = dict(id=task, owner="04", attempt="001", state="PASS",
                start_utc="2026-12-13T19:03:47Z", end_utc="2026-12-13T19:03:48Z",
                plan_manifest_sha256=ev.PLAN, code_sha=ev.FOUNDATION, dependency_receipts=[],
                inputs=[ev.reference(root, inp)], outputs=[ev.reference(root, out)],
                commands=[dict(command="check", exit=0, log_sha256=ev.digest(log),
                               log=log.relative_to(root).as_posix())],
                rights={"gpu": False}, scope=["local"], gate_evidence=["tested"],
                unresolved=[], retry_count=0, next_id="E05")
    write(receipt, data)
    return receipt, data


def test_recompute_and_protect(tmp_path):
    path, data = fixture(tmp_path)
    pin = ev.digest(path)
    assert ev.check_receipt(tmp_path, path, pin) == data
    with pytest.raises(FileExistsError):
        ev.publish(path, data)
    assert ev.digest(path) == pin
    with pytest.raises(ValueError):
        ev.check_receipt(tmp_path, path, "0" * 64)


@pytest.mark.parametrize("key", ["inputs", "outputs", "commands"])
def test_tamper(tmp_path, key):
    path, data = fixture(tmp_path)
    (tmp_path / data[key][0]["log" if key == "commands" else "path"]).write_bytes(b"x")
    with pytest.raises(ValueError):
        ev.check_receipt(tmp_path, path, ev.digest(path))


@pytest.mark.parametrize("key,change", [
    ("id", "E08"), ("plan_manifest_sha256", "a" * 64), ("state", "complete"),
    ("commands", []), ("owner", "03"), ("attempt", "002"), ("retry_count", 4),
])
def test_invalid_receipt(tmp_path, key, change):
    path, data = fixture(tmp_path)
    write(path, {**data, key: change})
    with pytest.raises(ValueError):
        ev.check_receipt(tmp_path, path, ev.digest(path))


@pytest.mark.parametrize("path", ["../other", "coordination/../other", "C:/temp/other",
                                  "coordination\\04", "/other", "x:extra", "./other"])
def test_escape(tmp_path, path):
    with pytest.raises(ValueError):
        ev.local(tmp_path, path)


def test_dependency_replay(tmp_path):
    pre, first = fixture(tmp_path, "P0.6")
    path, data = fixture(tmp_path, "P0.1")
    data["dependency_receipts"] = [{"id": "P0.6", "sha": ev.digest(pre)}]
    write(path, data)
    plan = {"P0.6": {"depends_on": [], "owner": "04"},
            "P0.1": {"depends_on": ["P0.6"], "owner": "04"}}
    assert ev.replay(tmp_path, plan)["P0.1"]["sha"] == ev.digest(path)
    write(pre, dict(first, state="BLOCKED"))
    with pytest.raises(ValueError):
        ev.replay(tmp_path, plan)


def test_publish_no_replace(tmp_path):
    path = tmp_path / "a/b/receipt.json"
    ev.publish(path, {"n": 1})
    assert json.loads(path.read_bytes()) == {"n": 1}
    with pytest.raises(FileExistsError):
        ev.publish(path, {"n": 2})
    assert json.loads(path.read_bytes()) == {"n": 1}


def test_all_checks_failed(tmp_path):
    path, data = fixture(tmp_path)
    data["commands"][0]["exit"] = 1
    write(path, data)
    with pytest.raises(ValueError):
        ev.check_receipt(tmp_path, path, ev.digest(path))


def test_index_changed_even_if_files_are_consistent(tmp_path):
    path, data = fixture(tmp_path)
    plan = {"E04": {"depends_on": [], "owner": "04"}}
    index = ev.replay(tmp_path, plan)
    write(path, dict(data, gate_evidence=["changed"]))
    with pytest.raises(ValueError):
        ev.check_index(tmp_path, index, ev.replay(tmp_path, plan))
