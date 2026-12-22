from __future__ import annotations

import asyncio
from pathlib import Path
import sqlite3
from uuid import uuid4

import pytest

from VietLawAssist_Cloud_V2.backend.request_replay import (
    ChatRequestReplay,
    ReplayBusy,
    ReplayConflict,
    ReplayExpired,
    ReplayInterrupted,
    ReplayResult,
    ReplayUnconfirmed,
    request_fingerprint,
)
from VietLawAssist_Cloud_V2.backend.session_store import SessionStore


def scope_digest(query="Cách chia thừa kế?", **changes):
    return request_fingerprint({"query": query, "session_id": "s1", "stream": True, **changes})


def record(value="x"):
    return ReplayResult({"answer": value, "turn_id": 2})


@pytest.mark.asyncio
async def test_retry_joins_work_even_after_first_subscriber_disconnects(tmp_path):
    db = tmp_path / "student.sqlite"
    history = SessionStore(db)
    requests = ChatRequestReplay(db)
    started = asyncio.Event()
    finish = asyncio.Event()
    intervals = []

    async def persist_claim():
        intervals.append("claim")
        with sqlite3.connect(db) as conn:
            assert conn.execute("SELECT state FROM chat_requests_v3").fetchone() == ("running",)
        return True

    async def solve():
        intervals.append("model")
        history.append_turn("s1", "user", "Cách chia thừa kế?")
        started.set()
        await finish.wait()
        turn = history.append_turn("s1", "assistant", "Mỗi người một suất.")
        return ReplayResult({"turn_id": turn, "answer": "Mỗi người một suất."})

    request_id = str(uuid4())
    primary, duplicate = await asyncio.gather(*(
        requests.start(request_id, "s1", scope_digest(), solve, persist_claim=persist_claim)
        for _ in range(2)
    ))
    assert sorted([primary.replayed, duplicate.replayed]) == [False, True]
    await started.wait()
    disconnected = asyncio.create_task(primary.result())
    await asyncio.sleep(0)
    disconnected.cancel()
    with pytest.raises(asyncio.CancelledError):
        await disconnected
    finish.set()
    expected = await duplicate.result()
    assert expected == ReplayResult({"turn_id": 2, "answer": "Mỗi người một suất."})
    assert intervals == ["claim", "model"]
    assert [row["role"] for row in history.get_session_turns("s1")] == ["user", "assistant"]
    history.close()

    # A durable account snapshot includes the journal because it shares the account DB.
    restored_path = tmp_path / "restored.sqlite"
    with sqlite3.connect(db) as source, sqlite3.connect(restored_path) as restored:
        source.backup(restored)
    restarted = ChatRequestReplay(restored_path)
    replay = await restarted.start(request_id, "s1", scope_digest(stream=False), solve)
    assert replay.replayed
    assert await replay.result() == expected
    assert intervals == ["claim", "model"]


@pytest.mark.asyncio
async def test_same_request_id_is_scoped_to_db_and_bound_to_request_body(tmp_path):
    a = ChatRequestReplay(tmp_path / "alice.db")
    b = ChatRequestReplay(tmp_path / "bob.db")
    request_id = str(uuid4())

    async def alice():
        return record("Alice only")

    async def bob():
        return record("Bob only")

    assert await (await a.start(request_id, "s1", scope_digest(), alice)).result() == await alice()
    assert await (await b.start(request_id, "s1", scope_digest(), bob)).result() == await bob()
    with pytest.raises(ReplayConflict):
        await a.start(request_id, "s2", scope_digest(session_id="s2"), bob)
    with pytest.raises(ReplayConflict):
        await a.start(request_id, "s1", scope_digest("nội dung khác"), bob)


@pytest.mark.asyncio
async def test_ttl_removes_reply_and_leaves_tombstone_to_block_duplicate(tmp_path):
    now = [1000.0]
    db = tmp_path / "ttl.sqlite"
    requests = ChatRequestReplay(db, ttl_seconds=60, clock=lambda: now[0])
    request_id = str(uuid4())
    count = 0

    async def solve():
        nonlocal count
        count += 1
        return record("nội dung riêng")

    ticket = await requests.start(request_id, "s1", scope_digest(), solve)
    await ticket.result()
    now[0] = 1059.999
    assert (await (await requests.start(request_id, "s1", scope_digest(), solve)).result()).payload
    now[0] = 1060.0
    assert await requests.prune() == 1
    with pytest.raises(ReplayExpired):
        await requests.start(request_id, "s1", scope_digest(), solve)
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT state, session_id, fingerprint, outcome FROM chat_requests_v3"
        ).fetchall() == [("retired", None, None, None)]
    assert count == 1


@pytest.mark.asyncio
async def test_delete_history_scrubs_replay_cache(tmp_path):
    db = tmp_path / "student.db"
    history = SessionStore(db)
    history.upsert_session("s1")
    coordinator = ChatRequestReplay(db)
    request_id = str(uuid4())

    async def solve():
        return record("private")

    await (await coordinator.start(request_id, "s1", scope_digest(), solve)).result()
    assert history.delete_session("s1")
    with pytest.raises(ReplayExpired):
        await coordinator.start(request_id, "s1", scope_digest(), solve)
    history.close()


@pytest.mark.parametrize("acknowledge", [False, True])
@pytest.mark.asyncio
async def test_uncertain_confirmation_or_interrupted_run_cannot_regenerate(tmp_path, acknowledge):
    db = Path(tmp_path / "student.db")
    requests = ChatRequestReplay(db)
    request_id = str(uuid4())
    entered = asyncio.Event()
    never = asyncio.Event()
    attempts = []

    async def confirm():
        return acknowledge

    async def solve():
        attempts.append("model")
        entered.set()
        await never.wait()
        return record()

    ticket = await requests.start(request_id, "s1", scope_digest(), solve, persist_claim=confirm)
    if acknowledge:
        await entered.wait()
        await requests.close()
        with pytest.raises(asyncio.CancelledError):
            await ticket.result()
    else:
        with pytest.raises(ReplayInterrupted):
            await ticket.result()
    reopened = ChatRequestReplay(db)
    with pytest.raises(ReplayInterrupted):
        await reopened.start(request_id, "s1", scope_digest(), solve)
    assert attempts == (["model"] if acknowledge else [])


@pytest.mark.asyncio
async def test_error_payload_replays_and_invalid_request_id_fails_before_work(tmp_path):
    db = Path(tmp_path / "student.db")
    requests = ChatRequestReplay(db)
    request_id = str(uuid4())
    count = 0

    async def solve():
        nonlocal count
        count += 1
        return ReplayResult({"turn_id": 2}, {"type": "error", "message": "Hết thời gian."})

    with pytest.raises(ValueError):
        await requests.start("anything", "s1", scope_digest(), solve)
    assert count == 0
    result = await (await requests.start(request_id, "s1", scope_digest(), solve)).result()
    reopened = ChatRequestReplay(db)
    assert await (await reopened.start(request_id, "s1", scope_digest(), solve)).result() == result
    assert count == 1


@pytest.mark.asyncio
async def test_lost_save_ack_retries_only_save_and_does_not_share_mutable_result(tmp_path):
    db = tmp_path / "student.db"
    requests = ChatRequestReplay(db)
    request_id = str(uuid4())
    events = []

    async def claim():
        events.append("claim")
        return True

    async def solve():
        events.append("model")
        return ReplayResult({"answer": "đã xử lý", "meta": {"sources": ["BLDS_650"]}})

    async def save():
        events.append("save")
        return events.count("save") > 1

    ticket = await requests.start(request_id, "s1", scope_digest(), solve, persist_claim=claim, persist_result=save)
    with pytest.raises(ReplayUnconfirmed):
        await ticket.result()

    retry = await requests.start(request_id, "s1", scope_digest(), solve, persist_claim=claim, persist_result=save)
    assert retry.replayed
    received = await retry.result()
    received.payload["meta"]["sources"].clear()
    assert (await retry.result()).payload["meta"]["sources"] == ["BLDS_650"]
    assert events == ["claim", "model", "save", "save"]


@pytest.mark.asyncio
async def test_inflight_request_rejects_new_id_and_valid_duplicate_shares_save_ack(tmp_path):
    db = tmp_path / "student.db"
    requests = ChatRequestReplay(db)
    request_id = str(uuid4())
    other = str(uuid4())
    saving = asyncio.Event()
    acknowledge = asyncio.Event()
    events = []

    async def solve():
        events.append("model")
        return record()

    async def persist():
        events.append("persist")
        saving.set()
        await acknowledge.wait()
        return True

    first = await requests.start(request_id, "s1", scope_digest(), solve, persist_result=persist)
    await saving.wait()
    with pytest.raises(ReplayBusy):
        await requests.start(other, "s1", scope_digest(), solve, persist_result=persist)
    duplicate = await requests.start(request_id, "s1", scope_digest(), solve, persist_result=persist)
    assert duplicate.replayed
    assert not duplicate.done
    acknowledge.set()
    assert await first.result() == await duplicate.result()
    assert events == ["model", "persist"]
    assert await (await requests.start(other, "s1", scope_digest(), solve)).result() == record()
    assert events == ["model", "persist", "model"]
