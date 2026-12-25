"""Thread-safe Read-Write WAL store for sessions.db (sessions, turns, feedback_flywheel)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any, Dict, List, Optional, Tuple


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


_SESSIONS_DDL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_mode TEXT NOT NULL DEFAULT 'AUTO',
    structured_state_json TEXT
);

CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    turn_index INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
    content TEXT NOT NULL,
    mode TEXT,
    provenance_json TEXT,
    telemetry_json TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS IDX_turns_session_created
    ON turns (session_id, created_at);

CREATE TABLE IF NOT EXISTS feedback_flywheel (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT REFERENCES sessions(session_id) ON DELETE SET NULL,
    turn_id INTEGER REFERENCES turns(id) ON DELETE SET NULL,
    query TEXT NOT NULL,
    mode TEXT NOT NULL,
    rating INTEGER NOT NULL CHECK(rating IN (-1, 1)),
    error_category TEXT,
    correction_note TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS IDX_feedback_mode_created
    ON feedback_flywheel (mode, created_at);
"""


class SessionTurnConflict(RuntimeError):
    """An expected session tail was replaced before writing a continuation."""


class SessionStore:
    """WAL-mode SQLite persistence for conversations and feedback flywheel."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SESSIONS_DDL)
        try:
            self._conn.execute("ALTER TABLE sessions ADD COLUMN owner_username TEXT")
        except sqlite3.OperationalError:
            pass
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def check_wal_ready(self) -> Tuple[bool, str]:
        with self._lock:
            row = self._conn.execute("PRAGMA journal_mode;").fetchone()
            mode = str(row[0]).lower() if row else "unknown"
            return (mode == "wal", mode)

    def upsert_session(
        self,
        session_id: str,
        last_mode: str = "AUTO",
        structured_state: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = _utc_now_iso()
        state_json = json.dumps(structured_state, ensure_ascii=False) if structured_state is not None else None
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO sessions (session_id, created_at, updated_at, last_mode, structured_state_json)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    updated_at = excluded.updated_at,
                    last_mode = excluded.last_mode,
                    structured_state_json = COALESCE(excluded.structured_state_json, sessions.structured_state_json)
                """,
                (session_id, now, now, last_mode, state_json),
            )
            self._conn.commit()

    def append_turn(
        self,
        session_id: str,
        role: str,
        content: str,
        *,
        mode: Optional[str] = None,
        provenance: Optional[Dict[str, Any]] = None,
        telemetry: Optional[Dict[str, Any]] = None,
        expected_tail_id: Optional[int] = None,
    ) -> int:
        now = _utc_now_iso()
        prov_json = json.dumps(provenance, ensure_ascii=False) if provenance is not None else None
        tel_json = json.dumps(telemetry, ensure_ascii=False) if telemetry is not None else None
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO sessions (session_id, created_at, updated_at, last_mode)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    updated_at = excluded.updated_at,
                    last_mode = COALESCE(?, sessions.last_mode)
                """,
                (session_id, now, now, mode or "AUTO", mode),
            )
            tail = self._conn.execute(
                "SELECT id, turn_index FROM turns WHERE session_id = ? ORDER BY turn_index DESC, id DESC LIMIT 1",
                (session_id,),
            ).fetchone()
            if expected_tail_id is not None and (tail is None or tail["id"] != expected_tail_id):
                raise SessionTurnConflict("The session has received another turn.")
            next_idx = int(tail["turn_index"]) + 1 if tail else 0
            cur = self._conn.execute(
                """
                INSERT INTO turns (session_id, turn_index, role, content, mode, provenance_json, telemetry_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, next_idx, role, content, mode, prov_json, tel_json, now),
            )
            turn_id = int(cur.lastrowid)
            if role == "assistant" and provenance is not None and "user_turn_id" in provenance:
                final_provenance = {**provenance, "assistant_turn_id": turn_id}
                self._conn.execute(
                    "UPDATE turns SET provenance_json = ? WHERE id = ? AND session_id = ?",
                    (json.dumps(final_provenance, ensure_ascii=False), turn_id, session_id),
                )
            return turn_id

    def get_recent_turns(self, session_id: str, *, limit: int = 2) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM turns WHERE session_id = ? ORDER BY turn_index DESC, id DESC LIMIT ?",
                (session_id, limit),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_user_turn(self, session_id: str, turn_id: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM turns WHERE session_id = ? AND id = ? AND role = 'user'",
                (session_id, turn_id),
            ).fetchone()
            return dict(row) if row is not None else None

    def get_session_turns(self, session_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM turns WHERE session_id = ? ORDER BY turn_index ASC, id ASC",
                (session_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def session_tail(self, session_id: str) -> Optional[Tuple[int, str]]:
        """Read the committed turn metadata only. Chat creates a session with its first turn."""
        with self._lock:
            row = self._conn.execute(
                "SELECT id, role FROM turns WHERE session_id = ? ORDER BY turn_index DESC, id DESC LIMIT 1",
                (session_id,),
            ).fetchone()
            return (int(row["id"]), row["role"]) if row else None

    def set_session_owner(self, session_id: str, username: str) -> None:
        uname = (username or "").strip().lower()
        if not uname:
            return
        now = _utc_now_iso()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO sessions (session_id, created_at, updated_at, last_mode, owner_username)
                VALUES (?, ?, ?, 'AUTO', ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    updated_at = excluded.updated_at,
                    owner_username = COALESCE(sessions.owner_username, excluded.owner_username)
                """,
                (session_id, now, now, uname),
            )

    def get_session_owner(self, session_id: str) -> Optional[str]:
        with self._lock:
            row = self._conn.execute(
                "SELECT owner_username FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None or not row["owner_username"]:
                return None
            return str(row["owner_username"])

    def delete_session(self, session_id: str) -> bool:
        with self._lock, self._conn:
            self._conn.execute(
                """DELETE FROM feedback_flywheel
                   WHERE session_id = ? OR turn_id IN (SELECT id FROM turns WHERE session_id = ?)""",
                (session_id, session_id),
            )
            cur = self._conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            return cur.rowcount > 0

    def insert_feedback(
        self,
        *,
        session_id: Optional[str],
        turn_id: Optional[int],
        query: str,
        mode: str,
        rating: int,
        error_category: Optional[str] = None,
        correction_note: Optional[str] = None,
    ) -> int:
        now = _utc_now_iso()
        with self._lock:
            valid_session_id = session_id
            if valid_session_id is not None:
                exists = self._conn.execute(
                    "SELECT 1 FROM sessions WHERE session_id = ?", (valid_session_id,)
                ).fetchone()
                if exists is None:
                    valid_session_id = None
            valid_turn_id = turn_id
            if valid_turn_id is not None:
                t_exists = self._conn.execute(
                    "SELECT 1 FROM turns WHERE id = ?", (valid_turn_id,)
                ).fetchone()
                if t_exists is None:
                    valid_turn_id = None

            cur = self._conn.execute(
                """
                INSERT INTO feedback_flywheel
                    (session_id, turn_id, query, mode, rating, error_category, correction_note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (valid_session_id, valid_turn_id, query, mode, rating, error_category, correction_note, now),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_feedback_summary(self) -> Dict[str, int]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN rating = 1 THEN 1 ELSE 0 END), 0) AS positive,
                    COALESCE(SUM(CASE WHEN rating = -1 THEN 1 ELSE 0 END), 0) AS negative
                FROM feedback_flywheel
                """
            ).fetchone()
            return {
                "total": int(row["total"]),
                "positive": int(row["positive"]),
                "negative": int(row["negative"]),
            }
