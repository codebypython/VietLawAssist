"""One private reading state per student's existing SQLite snapshot.

The Portal owns authentication and serializes changes alongside all other
writes to that student's snapshot. The persisted revision survives a clear.
"""
from __future__ import annotations

import asyncio
from contextlib import closing, nullcontext
import hashlib
import json
import sqlite3
import time

from starlette.responses import JSONResponse

from .public_guide import PDF_SHA


PATH = "/api/v1/reader"
HEADER = "X-Reader-Session"
MAX_BYTES = 128 * 1024
MAX_REVISION = (1 << 53) - 1
# Verified against the pinned browser edition. No book text or PDF is needed.
IDS = frozenset("""
preface 1 1.1 1.1.1 1.1.1.1 1.1.1.2 1.1.1.3 1.1.2 1.1.2.1 1.1.2.2 1.1.3 1.2 1.2.1 1.2.1.1
1.2.1.2 1.2.2 1.2.2.1 1.2.2.2 1.2.3 1.2.3.1 1.2.3.2 1.2.3.3 1.2.4 1.2.5 1.2.5.1 1.2.5.2
1.2.5.3 2 2.1 2.1.1 2.1.2 2.1.3 2.1.4 2.2 2.2.1 2.2.2 2.3 2.3.1 2.3.1.1 2.3.1.2 2.3.1.3
2.3.1.4 2.3.1.5 2.3.2 2.4 2.4.1 2.4.1.1 2.4.1.2 2.4.1.3 2.4.2 2.4.2.1 2.4.2.2 3 3.1 3.1.1
3.1.2 3.1.3 3.2 3.2.1 3.2.2 3.2.3 3.2.4 3.2.5 3.2.6 3.2.6.1 3.2.6.2 3.2.6.3 3.2.7 3.2.7.1
3.2.7.2 3.2.7.3 3.2.7.4 3.2.7.5 3.2.7.6 3.2.7.7 3.3 3.3.1 3.3.2 3.3.3 4 4.1 4.1.1 4.1.2
4.1.3 4.1.4 4.1.4.1 4.1.4.2 4.1.4.3 4.2 4.2.1 4.2.2 4.3 4.3.1 4.3.2 4.3.2.1 4.3.2.2 4.3.2.3
4.3.3 4.4 4.4.1 4.4.1.1 4.4.1.2 4.4.1.3 4.4.1.4 4.4.2 4.4.2.1 4.4.2.2 4.4.2.3 4.5 4.5.1
4.5.2 4.5.3 4.5.4 5 5.1 5.1.1 5.1.2 5.1.3 5.2 5.2.1 5.2.1.1 5.2.1.2 5.2.2 5.2.3 5.2.4 5.2.5
5.2.6 5.3 5.3.1 5.3.2 5.3.3 5.4 5.4.1 5.4.2 6 6.1 6.1.1 6.1.2 6.1.3 6.1.4 6.2 6.2.1 6.2.2
6.2.3 6.2.4 6.2.4.1 6.2.4.2 6.2.4.3 6.2.4.4 6.3 6.3.1 6.3.2 6.3.3 6.3.3.1 6.3.3.2 6.4 6.4.1
6.4.2 6.4.3 6.4.3.1 6.4.3.2 6.5 6.5.1 6.5.2 6.5.3 6.5.3.1 6.5.3.2 6.5.4 7 7.1 7.1.1 7.1.2
7.1.3 7.1.4 7.1.4.1 7.1.4.2 7.2 7.2.1 7.2.1.1 7.2.1.2 7.2.2 7.2.2.1 7.2.2.2 7.2.2.3 7.3
""".split())


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate key")
    return obj


def _is_id(value):
    return isinstance(value, str) and value in IDS


def _valid(progress):
    if progress is None:
        return True
    if not isinstance(progress, dict) or progress.keys() != {"id", "pdf", "marks", "notes"}:
        return False
    page, marks, notes = progress["pdf"], progress["marks"], progress["notes"]
    return (
        _is_id(progress["id"])
        and type(page) is int and 1 <= page <= 298
        and isinstance(marks, list) and len(marks) <= len(IDS)
        and all(map(_is_id, marks)) and len(set(marks)) == len(marks)
        and isinstance(notes, dict) and len(notes) <= len(IDS)
        and all(_is_id(key) and isinstance(note, str) and len(note) <= 4000
                for key, note in notes.items())
    )


def _parse(body):
    obj = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object)
    if not isinstance(obj, dict) or obj.keys() != {"edition", "revision", "progress"}:
        raise ValueError("Invalid payload")
    rev = obj["revision"]
    if (obj["edition"] != PDF_SHA or type(rev) is not int or not 0 <= rev < MAX_REVISION
            or not _valid(obj["progress"])):
        raise ValueError("Invalid state")
    # Reject broken surrogate pairs rather than failing at response serialization.
    encoded = json.dumps(obj["progress"], ensure_ascii=False, separators=(",", ":"))
    encoded.encode("utf-8")
    return rev, encoded


def _state(repo, update):
    # A chat may be writing turns on a different connection. Never create a
    # table, acquire a write transaction or wait for the writer on a GET.
    connection = (repo.connection() if update is not None else
                  closing(sqlite3.connect(repo.path.as_uri() + "?mode=ro", uri=True, timeout=0)))
    with connection as db:
        if update is not None:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS reader_state(
                edition TEXT PRIMARY KEY, revision INTEGER NOT NULL, progress TEXT NOT NULL)""")
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='reader_state'"
        ).fetchone()
        row = db.execute("SELECT revision,progress FROM reader_state WHERE edition=?",
                         (PDF_SHA,)).fetchone() if exists else None
        revision, encoded = row if row else (0, "null")
        if update is not None:
            expected, encoded = update
            if expected != revision:
                return None
            revision += 1
            db.execute("""INSERT INTO reader_state(edition,revision,progress) VALUES(?,?,?)
                      ON CONFLICT(edition) DO UPDATE SET
                      revision=excluded.revision,progress=excluded.progress""",
                       (PDF_SHA, revision, encoded))
        progress = json.loads(encoded)
        if not _valid(progress):
            raise ValueError("Invalid saved progress")
        return dict(edition=PDF_SHA, revision=revision, progress=progress)


async def handle(portal, req, user, token, body, fail):
    writing = req.method == "PUT"
    if not writing and req.method != "GET":
        return fail(405)
    if req.query_params or "x-reader-owner" in req.headers:
        return fail(422)
    epoch = hashlib.sha256(token.encode()).hexdigest()[:24]
    supplied = req.headers.getlist(HEADER)
    if (writing or supplied) and supplied != [epoch]:
        return fail(403)
    update = None
    if writing:
        if req.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return JSONResponse({"detail": "Yêu cầu dữ liệu JSON."}, 415)
        try:
            update = _parse(body)
        except (ValueError, RecursionError):
            return fail(422)

    def uncertain():
        return JSONResponse({"detail": "Chưa xác nhận được dữ liệu đọc. Hãy tải lại để kiểm tra."},
                            503, headers={"retry-after": "3"})

    lock = portal.history_locks[user]
    if lock.locked():
        if writing or user not in portal.saving_chat or user in portal.unsynced:
            return fail(409)
        # Only the last committed reader state is visible during generation.
        # No suspension or snapshot mutation on this path.
        lock = nullcontext()
    async with lock:
        if user in portal.unsynced and not await portal.sync_history(user):
            return uncertain()
        if portal.store.resolve(token, int(time.time())) != user:
            return fail(401)
        try:
            state = _state(portal.repos[user], update)
        except (sqlite3.Error, ValueError, RecursionError):
            return uncertain()
        if state is None:
            return fail(409)
        if writing:
            portal.reader_writes[user] = asyncio.Event()
            try:
                if not await portal.sync_history(user):
                    return uncertain()
            finally:
                portal.reader_writes.pop(user).set()
        if portal.store.resolve(token, int(time.time())) != user:
            return fail(401)
        return JSONResponse(state, headers={HEADER: epoch})
