"""Account and session behavior for the four-user dashboard."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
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


def test_concurrent_registrations_enforce_four_seats(tmp_path: Path):
    path = tmp_path / "accounts.db"
    accounts = AccountStore(path)
    ready = Barrier(8, timeout=5)

    def register(index):
        ready.wait()
        try:
            return accounts.register(f"Tester-{index}", PASSWORD)
        except AccountError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(register, range(8)))

    assert sorted(results) == ["full"] * 4 + ["pilot1", "pilot2", "pilot3", "pilot4"]
    assert AccountStore(path).count() == 4
