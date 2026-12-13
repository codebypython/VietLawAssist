"""Invariants for the offline P18 transport probe, independent of cloud services."""
import asyncio
import json
import sqlite3

import pytest

from research.v3.execution import p18_stream as probe


def test_untrusted_package_is_rejected_before_start(tmp_path):
    (tmp_path / "receipt.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="receipt"):
        probe.verified_files(tmp_path)


def test_manifest_digest_cannot_be_self_certified(tmp_path):
    forged = {"files": {"civil.db": "0" * 64}, "bundle_sha256": probe.BUNDLE}
    with pytest.raises(ValueError, match="inventory"):
        probe.inventory(forged)


def test_frames_distinguish_complete_transport_from_partial_answer():
    raw = 'data: {"type":"answer","content":"Căn cứ"}\n\n: pending\n\ndata: [DONE]\n\n'
    frames, ended = probe.parse_sse(raw.encode())
    assert ended and frames == [{"type": "answer", "content": "Căn cứ"}]
    frames, ended = probe.parse_sse(raw.split("[DONE]")[0].rstrip("data: ").encode())
    assert not ended and len(frames) == 1
    with pytest.raises(ValueError, match="after"):
        probe.parse_sse((raw + raw).encode())
    with pytest.raises(ValueError):
        probe.parse_sse(b'data: {"type":\n\n')


def test_readback_requires_existing_file_and_includes_unpaired_user(tmp_path):
    path = tmp_path / "fake.db"
    with pytest.raises(sqlite3.OperationalError):
        probe.readback(path, "trial")
    assert not path.exists()
    db = sqlite3.connect(path)
    db.execute("create table turns(id integer, session_id text, role text, content text)")
    db.executemany("insert into turns values(?,?,?,?)", [
        (1, "other", "assistant", "khác"), (2, "trial", "user", "đề giả"),
        (3, "trial", "assistant", "đáp án"), (4, "trial", "user", "câu sau")])
    db.commit()
    db.close()
    history = probe.readback(path, "trial")
    assert history["roles"] == ["user", "assistant", "user"]
    assert history["assistant_sha256"] == [probe.digest("đáp án".encode())]
    assert "đề giả" not in json.dumps(history, ensure_ascii=False)


def test_worker_emulates_transport_distinctly():
    async def collect(kind):
        worker = probe.FakeWorker(kind)
        frames = [chunk async for chunk in worker.generate.remote_gen.aio(
            {"include_finish_reason": True, "max_tokens": 2048})]
        assert worker.calls == 1
        return frames

    assert asyncio.run(collect("length"))[-1] == {"finish_reason": "length"}
    assert asyncio.run(collect("empty")) == [{"finish_reason": "stop"}]
    assert asyncio.run(collect("no_finish")) == [probe.FRAGMENT]
    with pytest.raises(ConnectionError):
        asyncio.run(collect("broken"))
    with pytest.raises(TimeoutError):
        asyncio.run(collect("timeout"))


def test_no_remote_connections():
    with pytest.raises(PermissionError):
        probe.local_only("socket.connect", (None, ("192.0.2.1", 80)))
    with pytest.raises(PermissionError):
        probe.local_only("socket.getaddrinfo", ("example.org", 443))
    with pytest.raises(PermissionError):
        probe.local_only("subprocess.Popen", ())


def test_memory_store_returns_committed_bytes_after_lost_ack():
    async def check_commit():
        snapshots = probe.MemorySnapshots()
        await snapshots.put("pilot1", b"first")
        snapshots.failure = "before"
        with pytest.raises(ConnectionError):
            await snapshots.put("pilot1", b"second")
        assert await snapshots.get("pilot1") == b"first"
        snapshots.failure = "after"
        with pytest.raises(ConnectionError):
            await snapshots.put("pilot1", b"third")
        assert await snapshots.get("pilot1") == b"third"
        assert snapshots.failed_puts == 2
        assert await snapshots.get("pilot2") is None
    asyncio.run(check_commit())


def test_control_without_rpc_end_marker():
    async def missing_marker():
        worker = probe.FakeWorker("control_no_finish")
        return [chunk async for chunk in worker.generate.remote_gen.aio(
            {"include_finish_reason": True, "max_tokens": 2048})]
    assert asyncio.run(missing_marker()) == [probe.CONTROL]


def test_compare_response_to_reopened_history():
    response = {"turns": [
        {"state": "interrupted", "query": probe.HIT, "answer": ""},
        {"state": "complete", "query": probe.HIT, "answer": probe.CONTROL},
    ]}
    assert probe.history_trace(response) == {
        "states": ["interrupted", "complete"], "identical_queries": True,
        "answers_match": [False, True],
    }
    response["turns"][1]["answer"] = "khác"
    assert probe.history_trace(response)["answers_match"] == [False, False]
