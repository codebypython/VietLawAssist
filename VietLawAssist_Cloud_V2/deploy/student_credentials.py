"""Additive student credential operations for the pinned v1 store or the v2 store."""
from contextlib import closing
import hmac
import secrets
import sqlite3

from .pilot_accounts import (
    AccountError, AccountStore, _DUMMY_DIGEST, _normalize_username, _password_bytes,
    _password_digest, _slot, _token_digest, _username_key,
)


class SecuredAccountStore(AccountStore):
    """Use the packaged store's own schema and never infer roles from a missing table."""

    @staticmethod
    def _eligible(db, slot):
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 2:
            return not db.execute(
                "SELECT 1 FROM locked_accounts WHERE slot=?", (slot,),
            ).fetchone()
        if version != 1 or db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND "
            "lower(name) IN ('locked_accounts','administrator','admin_sessions')"
        ).fetchone():
            raise sqlite3.DatabaseError("Unexpected account authorization schema")
        return True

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
                "SELECT password_salt, password_digest FROM accounts WHERE slot=?", (slot,),
            ).fetchone()
            try:
                encoded = _password_bytes(current)
            except AccountError:
                encoded = b""
            if not row or not self._eligible(db, slot) or not hmac.compare_digest(_password_digest(encoded, row[0]), row[1]):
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
                "WHERE a.username_key=?",
                (key,),
            ).fetchone()
            expected = row[1] if row else _DUMMY_DIGEST
            if not hmac.compare_digest(expected, _token_digest(code) or b"") or not row or not self._eligible(db, row[0]):
                raise AccountError("invalid_credentials")
            self._replace_password(db, row[0], password)
