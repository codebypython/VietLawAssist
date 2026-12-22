"""Recovery applies only to a future request. It never replays a question."""
import asyncio
from types import SimpleNamespace

import httpx
import pytest

from VietLawAssist_Cloud_V2.deploy import modal_inference as service


class Stub:
    def __init__(self):
        self.process = SimpleNamespace(poll=lambda: None)
        self.healthy = True
        self.calls = self.boots = self.stopped = 0
        self.expires_at = None

    def allowed_seconds(self, value):
        if self.expires_at == 0:
            raise RuntimeError("expired")
        return value

    async def probe(self):
        return self.healthy

    async def start(self):
        self.boots += 1
        await asyncio.sleep(.02)
        self.healthy = True
        self.process = SimpleNamespace(poll=lambda: None)

    def stop(self):
        self.stopped += 1
        self.process = None

    async def generate(self, payload):
        self.calls += 1
        yield "begin"
        if not self.healthy:
            raise RuntimeError("transport failed")
        yield "done"


def worker_with(stub):
    w = service._InferenceMethods()
    w.inference = stub
    w.guard = service.RecoveryGate()
    return w


async def collect(worker):
    return [x async for x in worker.generate({})]


@pytest.mark.asyncio
async def test_recover_once_for_four_new_requests_after_partial_stream():
    stub = Stub()
    w = worker_with(stub)
    stub.healthy = False
    with pytest.raises(RuntimeError, match="transport failed"):
        await collect(w)
    assert stub.calls == 1 and stub.boots == 0
    rows = await asyncio.gather(*(collect(w) for _ in range(4)))
    assert rows == [["begin", "done"]] * 4
    assert (stub.calls, stub.boots, stub.stopped) == (5, 1, 1)


@pytest.mark.asyncio
async def test_no_restart_if_probe_recovers_or_if_stream_still_in_use():
    stub = Stub()
    w = worker_with(stub)
    stream = w.generate({})
    assert await anext(stream) == "begin"
    stub.healthy = False
    with pytest.raises(RuntimeError, match="transport failed"):
        await collect(w)
    with pytest.raises(RuntimeError, match="draining"):
        await collect(w)
    assert stub.stopped == stub.boots == 0
    stub.healthy = True
    assert [x async for x in stream] == ["done"]
    assert await collect(w) == ["begin", "done"]
    assert stub.boots == stub.stopped == 0


@pytest.mark.asyncio
async def test_process_exit_restarts_once_with_cooldown_and_deadline():
    stub = Stub()
    w = worker_with(stub)
    stub.process.poll = lambda: 1
    assert await collect(w) == ["begin", "done"]
    stub.process.poll = lambda: 1
    with pytest.raises(RuntimeError, match="cooldown"):
        await collect(w)
    assert stub.boots == 1
    stub.expires_at = 0
    with pytest.raises(RuntimeError, match="expired"):
        await collect(worker_with(stub))
    assert stub.boots == stub.calls == 1


@pytest.mark.asyncio
async def test_sanitized_transport_type_and_no_payload_leak():
    secret = "sensitive-test-placeholder"
    async def fail(req):
        raise httpx.ConnectError(secret, request=req)
    model = service.LocalInference(None)
    async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
        with pytest.raises(RuntimeError, match="ConnectError") as info:
            async for _ in model._stream(client, {"messages": [{"role": "user", "content": secret}]}):
                pytest.fail("Unexpected output")
        assert secret not in str(info.value)



@pytest.mark.asyncio
async def test_responsive_api_does_not_prove_inference_is_alive():
    async def serve(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200,json={"data":[{"id":service.MODEL}]})
        assert request.url.path == "/health"
        return httpx.Response(503)
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        assert not await service.LocalInference._ready(client)


@pytest.mark.asyncio
async def test_cancelled_partial_stream_does_not_hold_recovery_lock():
    stub = Stub()
    w = worker_with(stub)
    partial = w.generate({})
    assert await anext(partial) == "begin"
    await partial.aclose()
    assert w.guard.active == 0
    assert await collect(w) == ["begin", "done"]
    assert stub.calls == 2 and not stub.boots
