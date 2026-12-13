"""Recovery invariants, using synthetic files and no blind material."""
from hashlib import sha256

import pytest

from research.v3.knowledge.recovery import (
    check_files, check_dependencies, load_json, publish, verify_plan,
)


def test_reject_changes_and_unsafe_paths(tmp_path):
    path = tmp_path / "case.json"
    publish(path, {"id": "một"})
    row = {"path": path.name, "bytes": path.stat().st_size,
           "sha256": sha256(path.read_bytes()).hexdigest()}
    check_files(tmp_path, [row])
    with pytest.raises(FileExistsError):
        publish(path, {})
    for name in ["../case.json", "/case.json", "Case.json", "x/../case.json",
                 "c:case.json", "NUL.json", "case.json.", r"..\\case.json"]:
        with pytest.raises(ValueError):
            check_files(tmp_path, [dict(row, path=name)])
    path.write_bytes(b"x" * row["bytes"])
    with pytest.raises(ValueError):
        check_files(tmp_path, [row])


def test_unique_keys_strict_json_and_plan_pin(tmp_path):
    path = tmp_path / "PLAN-MANIFEST.json"
    for payload in [b'{"a":1,"a":2}', b'{"a":NaN}', b'{}\\r\\n', b'\\xef\\xbb\\xbf{}']:
        path.write_bytes(payload)
        with pytest.raises(ValueError):
            load_json(path)
    with pytest.raises(ValueError):
        verify_plan(tmp_path)


def test_dont_trust_pass_or_another_owner():
    known = {"K00": {"state": "PASS", "receipt_sha256": "a" * 64}}
    refs = [{"id": "K00", "sha": "a" * 64}]
    check_dependencies(["K00"], refs, known)
    for bad in [[], refs * 2, [{"id": "K00", "sha": "b" * 64}]]:
        with pytest.raises(ValueError):
            check_dependencies(["K00"], bad, known)
    known["K00"]["state"] = "BLOCKED"
    with pytest.raises(ValueError):
        check_dependencies(["K00"], refs, known)
