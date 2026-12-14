"""Staging preflight accepts only the audited byte-level payload."""
import hashlib
import json
import sqlite3

import pytest

from research.v3.unified import stage_bundle as stage


def test_sqlite_requires_matching_audit_and_no_sidecars(tmp_path):
    database = tmp_path / "payload.db"
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE records (id INTEGER PRIMARY KEY)")
    audit = tmp_path / "audit.json"
    audit.write_text(json.dumps({"sqlite_sha256": stage._file_sha(database)}))
    assert stage._legal_source(database, audit, "sqlite_sha256")["sha256"] == stage._file_sha(database)
    sidecar = database.with_name("payload.db-wal")
    sidecar.touch()
    with pytest.raises(ValueError, match="sidecar"):
        stage._legal_source(database, audit, "sqlite_sha256")
    sidecar.unlink()
    database.write_bytes(database.read_bytes() + b"\x00")
    with pytest.raises(ValueError, match="does not match"):
        stage._legal_source(database, audit, "sqlite_sha256")


@pytest.fixture
def package(tmp_path, monkeypatch):
    runtime = tmp_path / "webroot"
    for name in stage.REQUIRED | {f"{stage.DIST}/assets/index-x.js"}:
        path = runtime / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
    monkeypatch.setattr(stage, "TOKEN_DIGESTS", {
        name: stage._file_sha(runtime / stage.TOKEN_DIR / name) for name in stage.TOKEN_DIGESTS
    })
    files = stage._inventory(runtime)
    manifest = {
        "schema": stage.SCHEMA, "purpose": "local-preflight", "deployment_authorized": False,
        "files": files, "runtime": {"env": stage._manifest_env(files)},
        "corpora": {"legal": files["civil.db"], "academic": files["academic.sqlite"]},
    }
    record = json.dumps(manifest).encode()
    (tmp_path / "manifest.json").write_bytes(record)
    return tmp_path, hashlib.sha256(record).hexdigest()


def test_verification_requires_independent_manifest_hash(package):
    root, digest = package
    assert not stage.verify(root, digest)["deployment_authorized"]
    with pytest.raises(ValueError, match="Manifest hash mismatch"):
        stage.verify(root, "0" * 64)


def test_tampering_and_unknown_files_fail_verification(package):
    root, digest = package
    private = root / "webroot" / "training.jsonl"
    private.write_text("private")
    with pytest.raises(ValueError, match="Unexpected runtime"):
        stage.verify(root, digest)
    private.unlink()
    (root / "webroot" / "civil.db").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="Runtime does not match"):
        stage.verify(root, digest)


def test_modules_follow_local_imports_and_exclude_training(tmp_path, monkeypatch):
    monkeypatch.setattr(stage, "MODULE_ROOTS", (f"{stage.CLOUD}.backend.entry",))
    backend = tmp_path / stage.CLOUD / "backend"
    backend.mkdir(parents=True)
    (backend / "__init__.py").touch()
    (backend / "entry.py").write_text("from . import dependency\n")
    (backend / "dependency.py").touch()
    names = stage._modules(tmp_path).keys()
    assert names == {
        f"{stage.CLOUD}/backend/__init__.py", f"{stage.CLOUD}/backend/entry.py",
        f"{stage.CLOUD}/backend/dependency.py",
    }
    training = tmp_path / stage.CLOUD / "training"
    training.mkdir()
    (training / "example.py").touch()
    (backend / "entry.py").write_text(f"from {stage.CLOUD}.training import example\n")
    with pytest.raises(ValueError, match="outside the package allowlist"):
        stage._modules(tmp_path)


def test_student_entry_required_for_browser_stage(package):
    root, digest = package
    entry = root / "webroot" / stage.CLOUD / "deploy" / "student_web.py"
    assert entry.is_file()
    entry.unlink()
    with pytest.raises(ValueError, match="Missing runtime"):
        stage.verify(root, digest)
