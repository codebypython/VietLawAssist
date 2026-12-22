"""Account and session behavior for the pilot dashboard."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
from pathlib import Path
import secrets
import re
import sqlite3
from threading import Barrier
from time import time

import pytest

from VietLawAssist_Cloud_V2.deploy.pilot_accounts import AccountError, AccountStore


PASSWORD = "bài tập số 23 dài"


def test_account_lifecycle_and_restart(tmp_path: Path):
    path = tmp_path / "accounts.db"
    accounts = AccountStore(path)
    assert accounts.count() == 0

    account = accounts.register("Học_viên.1", PASSWORD)
    assert account == "pilot1"
    assert accounts.username(account) == "Học_viên.1"
    assert accounts.authenticate("HO\u0323C_VIE\u0302N.1", PASSWORD) == account
    assert accounts.authenticate("Học_viên.1", PASSWORD + " ") is None
    assert accounts.authenticate("Missing", PASSWORD) is None
    assert accounts.authenticate("X" * 10_000, PASSWORD) is None

    now = int(time())
    token = accounts.new_session(account, now + 100)
    other_device = accounts.new_session(account, now + 200)
    assert re.fullmatch(r"[a-zA-Z0-9_-]{43}", token)
    assert token != other_device
    assert accounts.resolve("bad", now) is None
    assert accounts.resolve(token, now + 99) == account
    assert accounts.resolve(token, now + 100) is None

    restarted = AccountStore(path)
    assert restarted.count() == 1
    assert restarted.authenticate("Học_viên.1", PASSWORD) == account
    assert restarted.resolve(token, now) == account
    restarted.logout(token)
    restarted.logout(token)
    assert accounts.resolve(token, now) is None
    assert accounts.resolve(other_device, now) == account


def test_passwords_are_salted_and_session_tokens_are_not_stored_in_plaintext(tmp_path: Path):
    path = tmp_path / "accounts.db"
    accounts = AccountStore(path)
    accounts.register("user.one", PASSWORD)
    accounts.register("user.two", PASSWORD)
    token = accounts.new_session("pilot1", int(time()) + 100)
    with sqlite3.connect(path) as connection:
        rows = connection.execute("SELECT password_salt, password_digest FROM accounts").fetchall()
        stored_token = connection.execute("SELECT token_digest FROM sessions").fetchone()[0]
    assert len(rows) == 2
    assert rows[0][0] != rows[1][0]
    assert rows[0][1] != rows[1][1]
    assert isinstance(stored_token, bytes) and len(stored_token) == 32
    assert PASSWORD.encode() not in path.read_bytes()
    assert token.encode() not in path.read_bytes()


@pytest.mark.parametrize(
    ("username", "password", "code"),
    [
        ("", PASSWORD, "invalid_username"),
        ("a", PASSWORD, "invalid_username"),
        ("<script>", PASSWORD, "invalid_username"),
        ("bad name", PASSWORD, "invalid_username"),
        ("name\u202e123", PASSWORD, "invalid_username"),
        ("name" * 10, PASSWORD, "invalid_username"),
        ("valid", "1234567", "invalid_password"),
        ("valid", "a" * 129, "invalid_password"),
        ("valid", "123456789\n", "invalid_password"),
        ("valid", "\ud80012345678", "invalid_password"),
    ],
)
def test_rejects_invalid_credentials(tmp_path: Path, username, password, code):
    accounts = AccountStore(tmp_path / "accounts.db")
    with pytest.raises(AccountError) as error:
        accounts.register(username, password)
    assert error.value.code == code
    assert accounts.count() == 0


def test_rejects_ambiguous_usernames(tmp_path: Path):
    accounts = AccountStore(tmp_path / "accounts.db")
    assert accounts.register(" ABC ", PASSWORD) == "pilot1"
    with pytest.raises(AccountError) as error:
        accounts.register("AbC", PASSWORD)
    assert error.value.code == "taken"
    assert accounts.username("pilot1") == "ABC"


def test_concurrent_registrations_enforce_ten_seats(tmp_path: Path):
    path = tmp_path / "accounts.db"
    accounts = AccountStore(path)
    ready = Barrier(13, timeout=5)

    def register(index):
        ready.wait()
        try:
            return accounts.register(f"Tester-{index}", PASSWORD)
        except AccountError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=13) as executor:
        results = list(executor.map(register, range(13)))

    assert results.count("full") == 3
    assert set(results) == {"full", *(f"pilot{i}" for i in range(1, 11))}
    assert AccountStore(path).count() == 10


def create_legacy_database(path):
    token = secrets.token_urlsafe(32)
    salt = bytes(range(16))
    digest = hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), salt, 600_000)
    deadline = int(time()) + 120
    token_digest = hashlib.sha256(token.encode("ascii")).digest()
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.executescript("""
            CREATE TABLE accounts (
                slot INTEGER PRIMARY KEY CHECK (slot BETWEEN 1 AND 4),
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
        connection.executemany(
            "INSERT INTO accounts VALUES (?, ?, ?, ?, ?)",
            [(slot, f"Legacy{slot}", f"legacy{slot}", salt, digest) for slot in range(1, 5)],
        )
        connection.execute("INSERT INTO sessions VALUES (?, 4, ?)", (token_digest, deadline))
    return token, deadline


def test_upgrade_preserves_all_legacy_rows_and_active_session(tmp_path):
    path = tmp_path / "accounts.db"
    old_session, deadline = create_legacy_database(path)
    with closing(sqlite3.connect(path)) as before:
        old_accounts = before.execute("SELECT * FROM accounts ORDER BY slot").fetchall()
        old_sessions = before.execute("SELECT * FROM sessions").fetchall()

    accounts = AccountStore(path)
    assert accounts.resolve(old_session, deadline - 1) == "pilot4"
    assert accounts.authenticate("legacy4", PASSWORD) == "pilot4"
    for slot in range(5, 11):
        assert accounts.register(f"New{slot}", PASSWORD) == f"pilot{slot}"

    restarted = AccountStore(path)
    assert restarted.username("pilot10") == "New10"
    assert restarted.resolve(old_session, deadline) is None
    assert restarted.resolve(old_session, deadline - 1) == "pilot4"
    with pytest.raises(AccountError, match="full"):
        restarted.register("Next", PASSWORD)
    new_session = restarted.new_session("pilot10", deadline + 10)
    assert restarted.resolve(new_session, deadline) == "pilot10"

    with closing(sqlite3.connect(path)) as after:
        assert after.execute("SELECT * FROM accounts WHERE slot <= 4 ORDER BY slot").fetchall() == old_accounts
        assert after.execute("SELECT * FROM sessions WHERE account_slot <= 4").fetchall() == old_sessions
        assert after.execute("PRAGMA foreign_key_check").fetchall() == []
        assert after.execute("SELECT 1 FROM sqlite_master WHERE name = 'sessions_expiry'").fetchone() == (1,)
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"):
            after.execute("INSERT INTO accounts VALUES (11, 'A11', 'a11', X'00', X'00')")
    for invalid in ("pilot0", "pilot01", "pilot11", "pilot١"):
        with pytest.raises(KeyError):
            restarted.username(invalid)


def test_migration_failure_rolls_back_schema_and_credentials(tmp_path):
    path = tmp_path / "accounts.db"
    create_legacy_database(path)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("UPDATE sessions SET account_slot = 99")
    old_state = path.read_bytes()
    with pytest.raises(sqlite3.IntegrityError):
        AccountStore(path)
    assert path.read_bytes() == old_state


def test_concurrent_constructors_can_open_same_legacy_store(tmp_path):
    path = tmp_path / "accounts.db"
    token, deadline = create_legacy_database(path)
    barrier = Barrier(4, timeout=5)

    def open_and_resolve(_):
        barrier.wait()
        return AccountStore(path).resolve(token, deadline - 1)

    with ThreadPoolExecutor(max_workers=4) as executor:
        assert list(executor.map(open_and_resolve, range(4))) == ["pilot4"] * 4
    assert AccountStore(path).register("More", PASSWORD) == "pilot5"
