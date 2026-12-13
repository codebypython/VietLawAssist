"""Persistent credentials and login sessions for the web pilot."""
from __future__ import annotations

from contextlib import closing
import hashlib
import hmac
from pathlib import Path
import re
import secrets
import sqlite3
import time
import unicodedata


MAX_ACCOUNTS = 10
_SCHEMA_VERSION = 1
_PASSWORD_ITERATIONS = 600_000
_DUMMY_SALT = b"\x00" * 16
_DUMMY_DIGEST = b"\x00" * 32
_SESSION_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)
_USER_ID = re.compile(r"pilot([1-9][0-9]?)", re.ASCII)
_ACCOUNT_COLUMNS = """(
    slot INTEGER PRIMARY KEY CHECK (slot BETWEEN 1 AND {limit}),
    username TEXT NOT NULL,
    username_key TEXT NOT NULL UNIQUE,
    password_salt BLOB NOT NULL,
    password_digest BLOB NOT NULL
)"""
_SESSION_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    token_digest BLOB PRIMARY KEY NOT NULL,
    account_slot INTEGER NOT NULL REFERENCES accounts(slot),
    expires_at INTEGER NOT NULL
)
"""


class AccountError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _normalize_username(username: str) -> str:
    if not isinstance(username, str) or len(username) > 128:
        raise AccountError("invalid_username")
    name = unicodedata.normalize("NFC", username.strip())
    if (
        not 3 <= len(name) <= 32
        or not name[0].isalnum()
        or not all(ch.isalnum() or ch in "_.-" for ch in name)
    ):
        raise AccountError("invalid_username")
    return name


def _username_key(username: str) -> str:
    return unicodedata.normalize("NFC", username.casefold())


def _password_bytes(password: str) -> bytes:
    if (
        not isinstance(password, str)
        or not 8 <= len(password) <= 128
        or not all(ch.isprintable() for ch in password)
    ):
        raise AccountError("invalid_password")
    return password.encode("utf-8")


def _password_digest(password: bytes, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password, salt, _PASSWORD_ITERATIONS)


def _slot(user_id: str) -> int:
    match = _USER_ID.fullmatch(user_id)
    if match is None or int(match[1]) > MAX_ACCOUNTS:
        raise KeyError(user_id)
    return int(match[1])


def _token_digest(token: str) -> bytes | None:
    if not isinstance(token, str) or _SESSION_TOKEN.fullmatch(token) is None:
        return None
    return hashlib.sha256(token.encode("ascii")).digest()


class AccountStore:
    """Use a separate short-lived SQLite connection for each operation.

    SQLite's default rollback journal keeps a quiescent database in one file,
    allowing the caller to flush the persistent volume after each write.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            self._initialize_schema(connection)

    @staticmethod
    def _initialize_schema(connection: sqlite3.Connection) -> None:
        if connection.execute("PRAGMA user_version").fetchone()[0] == _SCHEMA_VERSION:
            return

        # Rebuilding a parent table needs foreign keys disabled on this connection.
        # The write transaction verifies those links before committing.
        connection.execute("PRAGMA foreign_keys = OFF")
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version == _SCHEMA_VERSION:
                return
            if version != 0:
                raise sqlite3.DatabaseError("Unsupported account schema version.")

            accounts = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'accounts'"
            ).fetchone()
            columns = _ACCOUNT_COLUMNS.format(limit=MAX_ACCOUNTS)
            if accounts is None:
                connection.execute("CREATE TABLE accounts " + columns)
            else:
                legacy = "CREATE TABLE accounts " + _ACCOUNT_COLUMNS.format(limit=4)
                if accounts[0].split() != legacy.split():
                    raise sqlite3.DatabaseError("Unexpected legacy account schema.")
                connection.execute("CREATE TABLE accounts_replacement " + columns)
                connection.execute(
                    "INSERT INTO accounts_replacement "
                    "(slot, username, username_key, password_salt, password_digest) "
                    "SELECT slot, username, username_key, password_salt, password_digest FROM accounts"
                )
                connection.execute("DROP TABLE accounts")
                connection.execute("ALTER TABLE accounts_replacement RENAME TO accounts")
            connection.execute(_SESSION_SCHEMA)
            connection.execute(
                "CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions (expires_at)"
            )
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise sqlite3.IntegrityError("Account migration found an invalid session reference.")
            connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def register(self, username: str, password: str) -> str:
        name = _normalize_username(username)
        key = _username_key(name)
        encoded = _password_bytes(password)
        salt = secrets.token_bytes(16)
        digest = _password_digest(encoded, salt)

        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute(
                "SELECT 1 FROM accounts WHERE username_key = ?", (key,)
            ).fetchone():
                raise AccountError("taken")
            slot = connection.execute(
                "SELECT COALESCE(MAX(slot), 0) + 1 FROM accounts"
            ).fetchone()[0]
            if slot > MAX_ACCOUNTS:
                raise AccountError("full")
            connection.execute(
                "INSERT INTO accounts (slot, username, username_key, password_salt, password_digest)"
                " VALUES (?, ?, ?, ?, ?)",
                (slot, name, key, salt, digest),
            )
        return f"pilot{slot}"

    def authenticate(self, username: str, password: str) -> str | None:
        valid = True
        try:
            key = _username_key(_normalize_username(username))
            encoded = _password_bytes(password)
        except AccountError:
            valid = False
            key = ""
            encoded = b"invalid"

        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT slot, password_salt, password_digest FROM accounts WHERE username_key = ?",
                (key,),
            ).fetchone()
        slot, salt, expected = row or (0, _DUMMY_SALT, _DUMMY_DIGEST)
        matches = hmac.compare_digest(_password_digest(encoded, salt), expected)
        if valid and row and matches:
            return f"pilot{slot}"
        return None

    def username(self, user_id: str) -> str:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT username FROM accounts WHERE slot = ?", (_slot(user_id),)
            ).fetchone()
        if row is None:
            raise KeyError(user_id)
        return row[0]

    def count(self) -> int:
        with closing(self._connect()) as connection:
            return connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]

    def new_session(self, user_id: str, expires_at: int) -> str:
        now = int(time.time())
        if type(expires_at) is not int or expires_at <= now:
            raise ValueError("Expected a future session expiry")
        slot = _slot(user_id)
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode("ascii")).digest()
        with closing(self._connect()) as connection, connection:
            connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
            connection.execute(
                "INSERT INTO sessions (token_digest, account_slot, expires_at) VALUES (?, ?, ?)",
                (digest, slot, expires_at),
            )
        return token

    def resolve(self, token: str, now: int) -> str | None:
        digest = _token_digest(token)
        if digest is None:
            return None
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT account_slot FROM sessions WHERE token_digest = ? AND expires_at > ?",
                (digest, now),
            ).fetchone()
        return f"pilot{row[0]}" if row else None

    def logout(self, token: str) -> None:
        digest = _token_digest(token)
        if digest is None:
            return
        with closing(self._connect()) as connection, connection:
            connection.execute("DELETE FROM sessions WHERE token_digest = ?", (digest,))
