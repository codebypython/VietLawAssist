"""Verify account upgrades and administrator actions for the V2.1 staging app."""
from contextlib import closing
import sqlite3
import time

import pytest

from VietLawAssist_Cloud_V2.deploy.pilot_accounts import AccountError, AccountStore


def test_v4_upgrade_preserves_student_slots_passwords_and_sessions(tmp_path):
    path = tmp_path / "accounts.db"
    password = "a student password"
    import hashlib
    import secrets

    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            PRAGMA user_version=1;
            CREATE TABLE accounts (
                slot INTEGER PRIMARY KEY CHECK (slot BETWEEN 1 AND 10),
                username TEXT NOT NULL,
                username_key TEXT NOT NULL UNIQUE,
                password_salt BLOB NOT NULL,
                password_digest BLOB NOT NULL
            );
            CREATE TABLE sessions (
                token_digest BLOB PRIMARY KEY NOT NULL,
                account_slot INTEGER NOT NULL REFERENCES accounts(slot),
                expires_at INTEGER NOT NULL
            );
            CREATE INDEX sessions_expiry ON sessions (expires_at);
        """)
        db.execute("INSERT INTO accounts VALUES (?, ?, ?, ?, ?)", (10, "Student", "student", salt, digest))
        db.execute(
            "INSERT INTO sessions VALUES (?, ?, ?)",
            (hashlib.sha256(token.encode()).digest(), 10, now + 180),
        )

    accounts = AccountStore(path)
    assert accounts.username("pilot10") == "Student"
    assert accounts.authenticate("Student", password) == "pilot10"
    assert accounts.resolve(token, now) == "pilot10"
    assert accounts.ensure_admin("Administrator", "an admin password") == "admin"
    admin_token = accounts.new_session("admin", now + 180)
    restored = AccountStore(path)
    assert restored.authenticate("Administrator", "an admin password") == "admin"
    assert restored.resolve(admin_token, now) == "admin"
    assert restored.resolve(token, now) == "pilot10"
    assert restored.role("admin") == "admin"
    assert restored.role("pilot10") == "student"
    assert restored.count() == 1
    assert restored.list_students() == [{"id": "pilot10", "username": "Student", "locked": False}]
    restored.logout(admin_token)
    assert restored.resolve(admin_token, now) is None


def test_admin_is_separate_and_credentials_are_never_replaced_implicitly(tmp_path):
    path = tmp_path / "accounts.db"
    store = AccountStore(path)
    password = "an admin password"
    assert store.ensure_admin("Administrator", password) == "admin"
    before = path.read_bytes()
    assert store.ensure_admin("administrator", password) == "admin"
    assert path.read_bytes() == before
    for pair in (("new-admin", password), ("Administrator", "alternative password")):
        with pytest.raises(AccountError, match="admin_mismatch"):
            store.ensure_admin(*pair)
    with pytest.raises(AccountError, match="taken"):
        store.register("ADMINISTRATOR", password)
    with pytest.raises(AccountError, match="taken"):
        store.register("Admin", password)
    assert store.count() == 0
    for slot in range(1, 11):
        assert store.register(f"Student-{slot}", password) == f"pilot{slot}"
    with pytest.raises(AccountError, match="full"):
        store.register("Student-11", password)
    assert path.read_bytes().find(password.encode()) == -1
    assert store.username("admin") == "Administrator"
    assert len(store.list_students()) == 10


def test_admin_does_not_take_existing_username(tmp_path):
    store = AccountStore(tmp_path / "accounts.db")
    gid = store.register("User.One", "a student password")
    with pytest.raises(AccountError, match="taken"):
        store.ensure_admin("user.one", "an admin password")
    assert store.authenticate("user.one", "a student password") == gid
    assert store.authenticate("user.one", "an admin password") is None


def test_lock_revoke_and_unlock_are_durable_and_apply_only_to_the_target(tmp_path):
    path = tmp_path / "accounts.db"
    store = AccountStore(path)
    password = "a shared test password"
    one = store.register("Student-One", password)
    two = store.register("Student-Two", password)
    admin = store.ensure_admin("SeparateAdmin", password)
    now = int(time.time())
    first, second = (store.new_session(one, now + 200) for _ in range(2))
    other = store.new_session(two, now + 200)
    admin_session = store.new_session(admin, now + 200)

    store.manage(one, "revoke")
    assert store.resolve(first, now) is None
    assert store.resolve(second, now) is None
    assert store.authenticate("Student-One", password) == one
    new = store.new_session(one, now + 200)
    store.manage(one, "lock")
    store.manage(one, "lock")
    assert store.resolve(new, now) is None
    assert store.authenticate("student-one", password) is None
    with pytest.raises(AccountError, match="locked"):
        store.new_session(one, now + 200)
    assert store.resolve(other, now) == two
    assert store.resolve(admin_session, now) == admin
    for bad in ("admin", "pilot3", "pilot-1"):
        with pytest.raises(KeyError):
            store.manage(bad, "revoke")
    with pytest.raises(ValueError):
        store.manage(two, "delete")

    restored = AccountStore(path)
    assert restored.list_students() == [
        {"id": one, "username": "Student-One", "locked": True},
        {"id": two, "username": "Student-Two", "locked": False},
    ]
    restored.manage(one, "unlock")
    assert restored.authenticate("Student-One", password) == one
    token = restored.new_session(one, now + 200)
    assert restored.resolve(token, now) == one
    assert restored.resolve(new, now) is None
