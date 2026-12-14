"""Rollback uses the current generation and pinned v18 code, including disabled accounts."""
import json
import os
from pathlib import Path

import pytest

from research.v3.unified import rollback as rb


@pytest.fixture
def pair(tmp_path, monkeypatch):
    old, new = tmp_path / "v18", tmp_path / "new"
    for folder in (old, new):
        directory = folder / "webroot" / rb.DEPLOY
        directory.mkdir(parents=True)
        (directory / "pilot_accounts.py").write_bytes(b"v1" if folder == old else b"v2")
        (directory / "dashboard.py").write_bytes(b"old" if folder == old else b"new")
        (folder / "webroot/civil.db").write_bytes(b"old corpus" if folder == old else b"new corpus")
    old_files = {p.relative_to(old / "webroot").as_posix(): rb.digest(p.read_bytes())
                 for p in (old / "webroot").rglob("*") if p.is_file()}
    new_files = {p.relative_to(new / "webroot").as_posix(): {"sha256": rb.digest(p.read_bytes())}
                 for p in (new / "webroot").rglob("*") if p.is_file()}
    monkeypatch.setattr(rb, "verified_files", lambda package: old_files)
    def verify(package, pin):
        if pin != "a"*64:
            raise ValueError("package")
        return {"files": new_files, "source": {"worktree_dirty": False, "git_revision": "b"*40}}
    monkeypatch.setattr(rb.stage_bundle, "verify", verify)
    return old, new, "a"*64, tmp_path / "bridge"


def test_bridge_keeps_old_backend_and_corpus_but_uses_current_accounts(pair):
    pin = rb.prepare(*pair)
    manifest = rb.verify(*pair, pin)
    root = pair[-1] / "webroot"
    assert manifest["deployment_authorized"] is False and manifest["public_version"] == "v18"
    assert manifest["source_bundle_sha256"] == rb.BUNDLE
    assert (root / rb.ACCOUNT).read_bytes() == b"v2"
    assert (root / rb.GUARD).is_file()
    assert (root / rb.DEPLOY / "dashboard.py").read_bytes() == b"old"
    assert (root / "civil.db").read_bytes() == b"old corpus"
    assert (pair[0] / "webroot" / rb.ACCOUNT).read_bytes() == b"v1"
    with pytest.raises(FileExistsError):
        rb.prepare(*pair)


@pytest.mark.parametrize("path", [rb.GUARD, rb.ACCOUNT, "civil.db", "orders.json", "manifest.json"])
def test_rehashed_bridge_cannot_change_the_source_contract(pair, path):
    rb.prepare(*pair)
    base = pair[-1]
    manifest = json.loads((base / "manifest.json").read_bytes())
    if path == "manifest.json":
        manifest["deployment_authorized"] = True
    else:
        (base / "webroot" / path).write_bytes(b"wrong")
        manifest["files"][path] = rb.digest(b"wrong")
    raw = rb.encode(manifest)
    (base / "manifest.json").write_bytes(raw)
    with pytest.raises(ValueError):
        rb.verify(*pair, rb.digest(raw))


def test_package_digest_and_scratch_roots_are_mandatory(pair):
    old, new, _, output = pair
    with pytest.raises(ValueError):
        rb.prepare(old, new, "c"*64, output)
    with pytest.raises(ValueError):
        rb.prepare(old, new, "a"*64, old / "bridge")
    assert not output.exists()


@pytest.mark.parametrize("kind", ["answers", "notes", "feedback", "replays", "accounts"])
def test_downgrade_rejects_stale_or_changed_readback(kind):
    exact = {k: "a"*64 for k in ("answers", "notes", "feedback", "replays", "accounts")}
    rb.check_readback(exact, exact.copy())
    with pytest.raises(ValueError, match=kind):
        rb.check_readback(exact, {**exact, kind: "b"*64})
    with pytest.raises(ValueError):
        rb.check_readback(exact, {k: v for k, v in exact.items() if k != kind})
    with pytest.raises(ValueError):
        rb.check_readback({}, {})


def test_no_credentials_or_external_handles_pass_to_subprocess(monkeypatch, tmp_path):
    for key in ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET", "OPENAI_API_KEY", "VIETLAW_V3_ENABLED",
                "VIETLAW_V3_ACCOUNTS", "HTTP_PROXY", "HOME", "REMOTE_SECRET"):
        monkeypatch.setenv(key, "must-never-pass")
    env = rb.child_environment(tmp_path)
    assert "must-never-pass" not in env.values()
    assert env["TEMP"] == env["HOME"] == str(tmp_path)
    assert env["HF_HUB_OFFLINE"] == "1"


def test_verified_package_pair_if_present(tmp_path):
    keys = ["VLA_P18_PACKAGE", "VLA_STAGE_PACKAGE", "VLA_STAGE_PACKAGE_SHA256"]
    if not all(os.getenv(k) for k in keys):
        pytest.skip("Requires both frozen packages")
    old, new, pin = (os.environ[k] for k in keys)
    args = (Path(old), Path(new), pin, tmp_path / "bridge")
    receipt = rb.verify(*args, rb.prepare(*args))
    assert len(receipt["files"]) == 310
    assert receipt["files"][rb.ACCOUNT] != receipt["legacy_accounts_sha256"]


def test_full_rehearsal_on_frozen_webroots(tmp_path):
    keys = ["VLA_P18_PACKAGE", "VLA_STAGE_PACKAGE", "VLA_STAGE_PACKAGE_SHA256"]
    if not all(os.getenv(k) for k in keys):
        pytest.skip("Requires both frozen packages")
    old, new, pin = (os.environ[k] for k in keys)
    args = (Path(old), Path(new), pin, tmp_path / "fallback")
    bridge_pin = rb.prepare(*args)
    output = tmp_path / "evidence"
    proof = rb.trial(*args, bridge_pin, output)
    assert list(output.iterdir()) == [output / "evidence.json"]
    raw = (output / "evidence.json").read_bytes()
    assert rb.digest(raw) == proof
    report = json.loads(raw)
    assert report["synthetic_only"] and not any(report[k] for k in (
        "cloud", "gpu", "acceptance_evidence", "deployment_authorized", "public_rto_verified"))
    assert all(field not in raw for field in (b"Exercise1", b"password", b"cookie", b"users", b"session_id"))
    assert tuple(item["phase"] for item in report["phases"]) == rb.PHASES
    legacy, pilot, expanded, negative, fallback, reopened = report["phases"]
    assert negative["schema2_refused_by_unmodified_v18"]
    assert [p["account_schema"] for p in (legacy, pilot, expanded, fallback, reopened)] == [1, 2, 2, 2, 2]
    assert [p["new_answers"] for p in (legacy, pilot, expanded, fallback, reopened)] == [10, 2, 10, 9, 0]
    assert fallback["stale_retries_blocked"] == reopened["replays_verified"] == 9
    assert fallback["denied_locked_logins"] == reopened["denied_locked_logins"] == 1
    assert all(p["admission_closed"] and p["quiescent"] for p in (legacy, pilot, expanded, fallback, reopened))
    assert reopened["counts"] == fallback["counts"] == {
        "accounts": 10, "answers": 31, "feedback": 31, "replays": 12, "notes": 10}
    assert reopened["fake_model_calls"] == 0
