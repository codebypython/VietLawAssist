"""Account data compatibility in the student-only package and exact static allowlist."""
from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3

import pytest

from VietLawAssist_Cloud_V2.deploy import pilot_accounts as accounts
from VietLawAssist_Cloud_V2.deploy.modal_campus import validate_stage, PKG, STATIC
from engine.tests.test_cloud_v2_pilot_dashboard import CREDS


def test_credentials_are_additive_on_schema_one(tmp_path):
    from VietLawAssist_Cloud_V2.deploy.student_credentials import SecuredAccountStore

    class V1(SecuredAccountStore):
        @staticmethod
        def _initialize_schema(db):
            assert db.execute("PRAGMA user_version").fetchone() == (1,)

    path = tmp_path / "accounts.db"
    salt = b"test" * 4
    with closing(sqlite3.connect(path)) as db, db:
        accounts.AccountStore._upgrade_v1(db)
        db.execute("PRAGMA user_version = 1")
        db.execute("INSERT INTO accounts VALUES (1, ?, ?, ?, ?)", (
            CREDS["username"], CREDS["username"].casefold(), salt,
            accounts._password_digest(CREDS["password"].encode(), salt)))
        db.execute("INSERT INTO sessions VALUES (?, 1, 123)", (bytes(32),))
    store = V1(path)
    assert store.recovery_revision("pilot1") == b""
    recovery = store.update_student_credentials("pilot1", CREDS["password"])
    assert store.recovery_revision("pilot1") == hashlib.sha256(recovery.encode()).digest()
    store.reset_student_password(CREDS["username"], recovery, "fresh-test-only")
    with pytest.raises(accounts.AccountError):
        store.reset_student_password(CREDS["username"], recovery, "another-test-only")
    with closing(sqlite3.connect(path)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM sessions").fetchone() == (0,)
        assert db.execute("PRAGMA user_version").fetchone() == (1,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        salt, digest = db.execute("SELECT password_salt,password_digest FROM accounts").fetchone()
        assert digest == accounts._password_digest(b"fresh-test-only", salt)
        db.execute("CREATE TABLE locked_accounts(slot INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO locked_accounts VALUES(1)")
    with pytest.raises(sqlite3.DatabaseError):
        store.update_student_credentials("pilot1", "fresh-test-only")


def test_only_named_account_enhancements_may_be_staged(tmp_path):
    hashes = {}

    def add(name):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
        hashes[name] = hashlib.sha256(b"fixture").hexdigest()

    for name in ("civil.db", PKG+"backend/source_provenance.py", PKG+"deploy/dashboard.py",
                 PKG+"deploy/volume_snapshots.py", STATIC+"index.html",
                 STATIC+"account-entry.css", STATIC+"account-entry.js"):
        add(name)
    validate_stage(tmp_path, hashes)
    add(STATIC+"account-entry-debug.js")
    with pytest.raises(ValueError, match="Unexpected"):
        validate_stage(tmp_path, hashes)
