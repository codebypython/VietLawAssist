"""Check that rollback snapshots are taken behind a closed, idle ASGI gate."""
import asyncio
from types import SimpleNamespace

import pytest
from starlette.responses import JSONResponse
from starlette.testclient import TestClient

from research.v3.unified.rollback_drain import DrainError, RollbackDrain


def portal_state(*, v3=True):
    state = SimpleNamespace(
        auth_uncertain=False, unsynced=set(), saving_chat=set(),
        reader_writes={}, waiting_chats=set(), lock=asyncio.Lock(),
        history_locks={"pilot1": asyncio.Lock()},
        backing=SimpleNamespace(_uncertain=False, _guard=asyncio.Lock()),
    )
    if v3:
        state.replay_tasks = set()
    return state


async def idle():
    return True


async def empty_app(scope, receive, send):
    await JSONResponse({"served": True})(scope, receive, send)


def test_public_routes_close_including_get_and_operator_lookalike():
    async def scenario():
        gate = RollbackDrain(empty_app, portal_state(v3=False), gpu_idle=idle)
        recorded = []

        async def send(message):
            recorded.append(message)

        async def never_receive():
            raise AssertionError("Maintenance response never touches the request body")

        scope = {"type": "http", "method": "GET", "path": "/health"}
        await gate(scope, never_receive, send)
        assert recorded[0]["status"] == 200
        gate.close()
        gate.close()
        assert gate.closed
        for method, path in (("GET", "/health"), ("GET", "/api/v1/conversations"),
                             ("POST", "/auth/logout"), ("POST", "/private/export")):
            recorded.clear()
            await gate({"type": "http", "method": method, "path": path}, never_receive, send)
            assert recorded[0]["status"] == 503
            assert dict(recorded[0]["headers"])[b"cache-control"] == b"no-store"
            assert dict(recorded[0]["headers"])[b"retry-after"] == b"30"
    asyncio.run(scenario())


def test_close_waits_for_admitted_http_then_detached_v3_write_then_gpu():
    async def scenario():
        portal = portal_state()
        started, allow_response, allow_commit, gpu_finished = (asyncio.Event() for _ in range(4))
        gpu_checked = asyncio.Event()
        audit = []

        async def flush():
            await allow_commit.wait()
            audit.append("committed")

        async def app(scope, receive, send):
            started.set()
            await allow_response.wait()
            task = asyncio.create_task(flush())
            portal.replay_tasks.add(task)
            task.add_done_callback(portal.replay_tasks.discard)
            audit.append("response finished")

        async def gpu_idle():
            gpu_checked.set()
            return gpu_finished.is_set()

        async def write_snapshot():
            audit.append("snapshotted")
            return "snapshot"

        gate = RollbackDrain(app, portal, gpu_idle=gpu_idle, poll_interval=.001)
        request = asyncio.create_task(gate({"type": "http"}, None, None))
        await started.wait()
        export = asyncio.create_task(gate.export(write_snapshot, 1))
        await asyncio.sleep(0)
        assert gate.closed and not export.done() and not gpu_checked.is_set()
        allow_response.set()
        await request
        assert not export.done() and not gpu_checked.is_set()
        allow_commit.set()
        await gpu_checked.wait()
        assert not export.done()
        gpu_finished.set()
        assert await export == "snapshot"
        assert audit == ["response finished", "committed", "snapshotted"]
    asyncio.run(scenario())


@pytest.mark.parametrize("activity", [
    "auth_uncertain", "unsynced", "saving_chat", "reader_writes", "waiting_chats",
    "lock", "history_locks", "volume_lock", "volume_uncertain", "gpu",
])
def test_activity_and_uncertain_commit_prevent_snapshot(activity):
    async def scenario():
        portal = portal_state(v3=False)
        if activity == "auth_uncertain":
            portal.auth_uncertain = True
        elif activity in ("unsynced", "saving_chat", "waiting_chats"):
            getattr(portal, activity).add("pilot1")
        elif activity == "reader_writes":
            portal.reader_writes["pilot1"] = asyncio.Event()
        elif activity == "lock":
            await portal.lock.acquire()
        elif activity == "history_locks":
            await portal.history_locks["pilot1"].acquire()
        elif activity == "volume_lock":
            await portal.backing._guard.acquire()
        elif activity == "volume_uncertain":
            portal.backing._uncertain = True

        async def gpu_idle():
            return activity != "gpu"

        async def write_snapshot():
            raise AssertionError("Published before reaching quiescence")

        gate = RollbackDrain(empty_app, portal, gpu_idle=gpu_idle, poll_interval=.001)
        with pytest.raises(DrainError):
            await gate.export(write_snapshot, .012)
        assert gate.closed
    asyncio.run(scenario())


@pytest.mark.parametrize("probe_result", [None, 0, "idle"])
def test_gpu_probe_must_return_observed_boolean(probe_result):
    async def scenario():
        async def gpu_idle():
            return probe_result

        async def write_snapshot():
            raise AssertionError("Missing GPU confirmation")

        gate = RollbackDrain(empty_app, portal_state(), gpu_idle=gpu_idle)
        with pytest.raises(DrainError, match="GPU"):
            await gate.export(write_snapshot, 1)
        assert gate.closed
    asyncio.run(scenario())


def test_failed_drain_can_be_rechecked_without_reopening_http():
    async def scenario():
        portal = portal_state()
        portal.auth_uncertain = True
        gate = RollbackDrain(empty_app, portal, gpu_idle=idle, poll_interval=.001)
        with pytest.raises(DrainError, match="account snapshot"):
            await gate.export(idle, .012)
        portal.auth_uncertain = False
        assert await gate.export(idle, 1)
        assert gate.closed
    asyncio.run(scenario())


def test_rechecks_volume_after_async_gpu_probe():
    async def scenario():
        portal = portal_state()

        async def probe():
            portal.backing._uncertain = True
            return True

        async def write_snapshot():
            raise AssertionError("Volume became uncertain during the probe")

        gate = RollbackDrain(empty_app, portal, gpu_idle=probe, poll_interval=.001)
        with pytest.raises(DrainError, match="Volume"):
            await gate.export(write_snapshot, .015)
    asyncio.run(scenario())


@pytest.mark.parametrize("failure", [OSError, TimeoutError])
def test_gpu_probe_failure_keeps_gate_closed(failure):
    async def scenario():
        async def probe():
            raise failure("sensitive provider detail")

        async def write_snapshot():
            raise AssertionError("Missing GPU confirmation")

        gate = RollbackDrain(empty_app, portal_state(), gpu_idle=probe)
        with pytest.raises(DrainError, match="^GPU idle check failed$"):
            await gate.export(write_snapshot, 1)
        assert gate.closed
    asyncio.run(scenario())


def test_student_web_lazy_start_cannot_pass_while_startup_is_running():
    async def scenario():
        portal, startup_finish = portal_state(), asyncio.Event()

        async def startup():
            await startup_finish.wait()
            return portal

        task = asyncio.create_task(startup())
        student_web = SimpleNamespace(started=task, runtime=None)
        gate = RollbackDrain(empty_app, portal, gpu_idle=idle, student_web=student_web, poll_interval=.001)
        with pytest.raises(DrainError, match="starting"):
            await gate.export(idle, .012)
        assert not task.cancelled()
        startup_finish.set()
        await task
        assert await gate.export(idle, 1)
    asyncio.run(scenario())


@pytest.mark.parametrize('wrapper', ['direct', 'student'])
def test_snapshot_after_acknowledged_chat(tmp_path, monkeypatch, wrapper):
    from research.v3.execution.p18_stream import FakeWorker
    from research.v3.unified.storage_drill import LocalVolume, _make_runtime, _verified_records, sha256_file
    from VietLawAssist_Cloud_V2.deploy.dashboard import Portal
    from VietLawAssist_Cloud_V2.deploy.student_web import StudentWeb

    monkeypatch.setenv("VIETLAW_V3_ENABLED", "0")
    root = tmp_path / "app"
    _make_runtime(root, None)
    fake = FakeWorker("control")
    volume = LocalVolume(tmp_path / "volume")
    origin = "https://drain.invalid"
    portal = Portal(root, origin, fake, None, volume.store, campus=True)
    student_web = StudentWeb(origin, b"<html></html>", lambda: portal)
    output = tmp_path / "drained.zip"

    async def probe():
        return not fake.active

    async def write_snapshot():
        await volume.committed_reader().write_backup(output)
        return sha256_file(output)

    if wrapper == "student":
        gate = RollbackDrain(student_web, portal, gpu_idle=probe, student_web=student_web)
    else:
        gate = RollbackDrain(portal, portal, gpu_idle=probe)
    with TestClient(gate, base_url=origin, headers={"origin": origin}, follow_redirects=False) as client:
        fields = {"username": "SyntheticDrain", "password": "synthetic-only-fixture-password"}
        assert client.post("/auth/register", data={**fields, "confirm": fields["password"]}).status_code == 303
        payload = {"query": "Xin chào!", "stream": False, "session_id": "sess_" + "a" * 64}
        answer = client.post("/api/v1/chat", json=payload)
        assert answer.status_code == 200 and answer.json()["answer"]
        digest = client.portal.call(gate.export, write_snapshot, 15)
        assert client.get("/api/v1/conversations").status_code == 503
        records = _verified_records(output, digest)
        assert "pilot1" in records
        assert records == volume.committed_reader()._decode(volume.durable)
    assert fake.active == 0


def test_shutdown_waits_to_release_portal_until_snapshot_writer_returns():
    async def scenario():
        shutdown_requested, shutdown_delivered, writing, release = (asyncio.Event() for _ in range(4))

        async def receive():
            await shutdown_requested.wait()
            return {"type": "lifespan.shutdown"}

        async def app(scope, receive, send):
            assert await receive() == {"type": "lifespan.shutdown"}
            shutdown_delivered.set()

        async def writer():
            writing.set()
            await release.wait()
            return "committed"

        gate = RollbackDrain(app, portal_state(), gpu_idle=idle)
        lifecycle = asyncio.create_task(gate({"type": "lifespan"}, receive, None))
        export = asyncio.create_task(gate.export(writer, 1))
        await writing.wait()
        shutdown_requested.set()
        await asyncio.sleep(0)
        assert not shutdown_delivered.is_set()
        release.set()
        assert await export == "committed"
        await lifecycle
        assert shutdown_delivered.is_set()
        with pytest.raises(DrainError, match="shutdown"):
            await gate.export(idle, 1)
    asyncio.run(scenario())


def test_deadline_cancels_writer_and_retains_closed_gate():
    async def scenario():
        gate = RollbackDrain(empty_app, portal_state(), gpu_idle=idle)
        cancelled = asyncio.Event()

        async def writer():
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        with pytest.raises(DrainError, match="snapshot write"):
            await gate.export(writer, .020)
        assert cancelled.is_set()
        assert gate.closed
    asyncio.run(scenario())


def test_cancelling_export_does_not_cancel_admitted_request():
    async def scenario():
        admitted, finish = asyncio.Event(), asyncio.Event()

        async def app(scope, receive, send):
            admitted.set()
            await finish.wait()

        gate = RollbackDrain(app, portal_state(), gpu_idle=idle)
        request = asyncio.create_task(gate({"type": "http"}, None, None))
        await admitted.wait()
        export = asyncio.create_task(gate.export(idle, 1))
        await asyncio.sleep(0)
        export.cancel()
        with pytest.raises(asyncio.CancelledError):
            await export
        assert gate.closed
        assert not request.cancelled()
        finish.set()
        await request
    asyncio.run(scenario())
