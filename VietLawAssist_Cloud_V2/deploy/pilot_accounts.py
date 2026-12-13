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
_SCHEMA_VERSION = 2
_PASSWORD_ITERATIONS = 600_000
_DUMMY_SALT = b"\x00" * 16
_DUMMY_DIGEST = b"\x00" * 32
_SESSION_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)
ADMIN_ID = "admin"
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


_ADMIN_SCHEMA = """
CREATE TABLE administrator (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    username TEXT NOT NULL,
    username_key TEXT NOT NULL UNIQUE,
    password_salt BLOB NOT NULL,
    password_digest BLOB NOT NULL
)
"""
_ADMIN_SESSION_SCHEMA = """
CREATE TABLE admin_sessions (
    token_digest BLOB PRIMARY KEY NOT NULL,
    account_id INTEGER NOT NULL REFERENCES administrator(id),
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
            if version not in (0, 1):
                raise sqlite3.DatabaseError("Unsupported account schema version.")

            if version == 0:
                AccountStore._upgrade_v1(connection)
            connection.execute(
                "CREATE TABLE locked_accounts (slot INTEGER PRIMARY KEY REFERENCES accounts(slot))"
            )
            connection.execute(_ADMIN_SCHEMA)
            connection.execute(_ADMIN_SESSION_SCHEMA)
            connection.execute("CREATE INDEX admin_sessions_expiry ON admin_sessions (expires_at)")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise sqlite3.IntegrityError("Account migration found an invalid session reference.")
            connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")

    @staticmethod
    def _upgrade_v1(connection: sqlite3.Connection) -> None:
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
        connection.execute("CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions (expires_at)")

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def register(self, username: str, password: str) -> str:
        name = _normalize_username(username)
        key = _username_key(name)
        if key == ADMIN_ID:
            raise AccountError("taken")
        encoded = _password_bytes(password)
        salt = secrets.token_bytes(16)
        digest = _password_digest(encoded, salt)

        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute(
                "SELECT 1 FROM accounts WHERE username_key = ? "
                "UNION ALL SELECT 1 FROM administrator WHERE username_key = ?",
                (key, key),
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

    def ensure_admin(self, username: str, password: str) -> str:
        """Provision the singleton administrator using server-provided credentials."""
        name = _normalize_username(username)
        key = _username_key(name)
        encoded = _password_bytes(password)
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT username_key, password_salt, password_digest FROM administrator"
            ).fetchone()
            if existing:
                old_key, old_salt, old_digest = existing
                if old_key != key or not hmac.compare_digest(_password_digest(encoded, old_salt), old_digest):
                    raise AccountError("admin_mismatch")
                return ADMIN_ID
            if connection.execute("SELECT 1 FROM accounts WHERE username_key = ?", (key,)).fetchone():
                raise AccountError("taken")
            salt = secrets.token_bytes(16)
            connection.execute(
                "INSERT INTO administrator (id, username, username_key, password_salt, password_digest)"
                " VALUES (1, ?, ?, ?, ?)",
                (name, key, salt, _password_digest(encoded, salt)),
            )
        return ADMIN_ID

    def authenticate(self, username: str, password: str) -> str | None:
        try:
            key = _username_key(_normalize_username(username))
            encoded = _password_bytes(password)
        except AccountError:
            key = ""
            encoded = b"invalid"

        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT slot, password_salt, password_digest, "
                "EXISTS (SELECT 1 FROM locked_accounts AS l WHERE l.slot = accounts.slot) "
                "FROM accounts WHERE username_key = ? "
                "UNION ALL SELECT 0, password_salt, password_digest, 0 FROM administrator WHERE username_key = ?",
                (key, key),
            ).fetchone()
        slot, salt, expected, locked = row or (0, _DUMMY_SALT, _DUMMY_DIGEST, 1)
        matches = hmac.compare_digest(_password_digest(encoded, salt), expected)
        if row and matches and not locked:
            return f"pilot{slot}" if slot else ADMIN_ID
        return None

    def username(self, user_id: str) -> str:
        with closing(self._connect()) as connection:
            if user_id == ADMIN_ID:
                row = connection.execute("SELECT username FROM administrator").fetchone()
            else:
                row = connection.execute(
                    "SELECT username FROM accounts WHERE slot = ?", (_slot(user_id),)
                ).fetchone()
        if row is None:
            raise KeyError(user_id)
        return row[0]

    def role(self, user_id: str) -> str:
        self.username(user_id)
        return ADMIN_ID if user_id == ADMIN_ID else "student"

    def list_students(self) -> list[dict[str, str | bool]]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT a.slot, a.username, l.slot IS NOT NULL "
                "FROM accounts a LEFT JOIN locked_accounts l ON a.slot = l.slot ORDER BY a.slot"
            ).fetchall()
        return [{"id": f"pilot{slot}", "username": name, "locked": bool(locked)} for slot, name, locked in rows]

    def manage(self, user_id: str, action: str) -> None:
        if action not in ("lock", "unlock", "revoke"):
            raise ValueError("Invalid account action")
        slot = _slot(user_id)
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if not connection.execute("SELECT 1 FROM accounts WHERE slot = ?", (slot,)).fetchone():
                raise KeyError(user_id)
            if action == "lock":
                connection.execute("INSERT OR IGNORE INTO locked_accounts (slot) VALUES (?)", (slot,))
            elif action == "unlock":
                connection.execute("DELETE FROM locked_accounts WHERE slot = ?", (slot,))
            if action in ("lock", "revoke"):
                connection.execute("DELETE FROM sessions WHERE account_slot = ?", (slot,))

    def count(self) -> int:
        with closing(self._connect()) as connection:
            return connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]

    def new_session(self, user_id: str, expires_at: int) -> str:
        now = int(time.time())
        if type(expires_at) is not int or expires_at <= now:
            raise ValueError("Expected a future session expiry")
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode("ascii")).digest()
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
            connection.execute("DELETE FROM admin_sessions WHERE expires_at <= ?", (now,))
            if user_id == ADMIN_ID:
                if not connection.execute("SELECT 1 FROM administrator").fetchone():
                    raise KeyError(user_id)
                connection.execute(
                    "INSERT INTO admin_sessions (token_digest, account_id, expires_at) VALUES (?, 1, ?)",
                    (digest, expires_at),
                )
            else:
                slot = _slot(user_id)
                row = connection.execute(
                    "SELECT l.slot IS NOT NULL FROM accounts a LEFT JOIN locked_accounts l ON a.slot = l.slot "
                    "WHERE a.slot = ?",
                    (slot,),
                ).fetchone()
                if row is None:
                    raise KeyError(user_id)
                if row[0]:
                    raise AccountError("locked")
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
                "SELECT a.slot FROM sessions s JOIN accounts a ON a.slot = s.account_slot "
                "WHERE s.token_digest = ? AND s.expires_at > ? "
                "AND NOT EXISTS (SELECT 1 FROM locked_accounts l WHERE l.slot = a.slot) "
                "UNION ALL SELECT 0 FROM admin_sessions s "
                "JOIN administrator a ON a.id = s.account_id WHERE s.token_digest = ? AND s.expires_at > ?",
                (digest, now, digest, now),
            ).fetchone()
        if row is None:
            return None
        return f"pilot{row[0]}" if row[0] else ADMIN_ID

    @staticmethod
    def _recovery_table(db):
        # Additive to schema 2. The student-only rollback can ignore this table.
        db.execute(
            "CREATE TABLE IF NOT EXISTS student_recovery ("
            "slot INTEGER PRIMARY KEY REFERENCES accounts(slot), "
            "digest BLOB NOT NULL CHECK(length(digest)=32))"
        )

    @staticmethod
    def _replace_password(db, slot, password):
        encoded = _password_bytes(password)
        salt = secrets.token_bytes(16)
        db.execute("UPDATE accounts SET password_salt=?, password_digest=? WHERE slot=?",
                   (salt, _password_digest(encoded, salt), slot))
        db.execute("DELETE FROM sessions WHERE account_slot=?", (slot,))
        db.execute("DELETE FROM student_recovery WHERE slot=?", (slot,))

    def recovery_revision(self, user_id):
        """Bind a rotation form to the current code without exposing its digest."""
        with closing(self._connect()) as db:
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='student_recovery'"
            ).fetchone():
                return b""
            row = db.execute("SELECT digest FROM student_recovery WHERE slot=?",
                             (_slot(user_id),)).fetchone()
            return row[0] if row else b""

    def update_student_credentials(self, user_id, current, new_password=None):
        """Reauthenticate the session owner. Return a code only for explicit rotation."""
        slot = _slot(user_id)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT password_salt, password_digest FROM accounts WHERE slot=? "
                "AND slot NOT IN (SELECT slot FROM locked_accounts)", (slot,),
            ).fetchone()
            try:
                encoded = _password_bytes(current)
            except AccountError:
                encoded = b""
            if not row or not hmac.compare_digest(_password_digest(encoded, row[0]), row[1]):
                raise AccountError("invalid_credentials")
            self._recovery_table(db)
            if new_password is not None:
                self._replace_password(db, slot, new_password)
                return None
            code = secrets.token_urlsafe(32)
            db.execute("INSERT OR REPLACE INTO student_recovery(slot,digest) VALUES(?,?)",
                       (slot, _token_digest(code)))
            return code

    def reset_student_password(self, username, code, password):
        """Match and consume the bearer code atomically. No admin or unlock path."""
        try:
            key = _username_key(_normalize_username(username))
        except AccountError:
            key = ""
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._recovery_table(db)
            row = db.execute(
                "SELECT a.slot, r.digest FROM accounts a JOIN student_recovery r USING(slot) "
                "WHERE a.username_key=? AND a.slot NOT IN (SELECT slot FROM locked_accounts)",
                (key,),
            ).fetchone()
            expected = row[1] if row else _DUMMY_DIGEST
            if not hmac.compare_digest(expected, _token_digest(code) or b"") or not row:
                raise AccountError("invalid_credentials")
            self._replace_password(db, row[0], password)

    def revoke_admin_sessions(self) -> bool:
        """Invalidate every administrator cookie without altering student access."""
        with closing(self._connect()) as connection, connection:
            return connection.execute("DELETE FROM admin_sessions").rowcount > 0

    def logout(self, token: str) -> None:
        digest = _token_digest(token)
        if digest is None:
            return
        with closing(self._connect()) as connection, connection:
            connection.execute("DELETE FROM sessions WHERE token_digest = ?", (digest,))
            connection.execute("DELETE FROM admin_sessions WHERE token_digest = ?", (digest,))
