"""Verify the private observer at the worker, Portal and control-plane boundaries."""
import asyncio
from types import SimpleNamespace

import pytest

from research.v3.unified import stage_observer as observer

REQUEST = "00000000-0000-4000-8000-000000000001"
OTHER = "00000000-0000-4000-8000-000000000002"
TASK = "ta-000000000000001"
REVISION = "c" * 40


class Inference:
    def __init__(self, expires):
        self.expires = expires

    async def start(self):
        self.process = object()

    def stop(self):
        self.process = None

    async def generate(self, payload):
        assert payload == {"messages": [{"role": "user", "content": "private prompt"}]}
        yield "private answer"


class Methods:
    async def stop(self):
        await asyncio.to_thread(self.inference.stop)


class Gate:
    def __init__(self):
        self.active = 0
        self.suspect = False

    async def enter(self, model):
        if self.suspect or not model.process:
            model.stop()
            await model.start()
        self.active += 1


GPU = SimpleNamespace(LocalInference=Inference, RecoveryGate=Gate, _InferenceMethods=Methods,
                      GenerationLengthError=type("GenerationLengthError", (RuntimeError,), {}))


def test_observer_uses_actual_worker_start_admission_and_stop(monkeypatch):
    monkeypatch.setenv("MODAL_TASK_ID", TASK)
    monkeypatch.setenv("VIETLAW_INFERENCE_EXPIRES_AT", "1800000100")
    ticks = iter(range(1800000000000, 1800000000010))
    monkeypatch.setattr(observer, "now_ms", lambda: next(ticks))
    observed = []

    async def publish(task, receipt):
        observed.append((task, receipt))

    async def call():
        worker = observer.observed_methods(GPU, publish)()
        await worker.start()
        assert worker.inference.process is not None
        first_boot = worker.inference.boots[0]
        for request in (REQUEST, REQUEST, OTHER):
            if request == OTHER:
                worker.guard.suspect = True
            output = [piece async for piece in worker.generate(
                {"stage_load_request_id": request, "messages": [{"role": "user", "content": "private prompt"}]},
            )]
            assert output == ["private answer"]
        await worker.stop()
        assert worker.inference.process is None and worker.guard.active == 0
        assert first_boot.process_id != worker.inference.boots[-1].process_id

    asyncio.run(call())
    task, receipt = observed[0]
    assert task == TASK and len(receipt.boots) == 2 and len(receipt.admissions) == 2
    assert all(row.stopped_ms is not None and row.task_id == task for row in receipt.boots)
    assert [entry.process_id for entry in receipt.admissions] == [entry.process_id for entry in receipt.boots]
    assert "private" not in receipt.model_dump_json()


def test_modal_class_retains_worker_method_owner_and_canonical_module(monkeypatch):
    from VietLawAssist_Cloud_V2.deploy import modal_inference

    monkeypatch.setenv("MODAL_TASK_ID", TASK)
    monkeypatch.setenv("VIETLAW_INFERENCE_EXPIRES_AT", "1800000100")
    monkeypatch.setattr(modal_inference, "LocalInference", Inference)
    monkeypatch.setattr(modal_inference, "RecoveryGate", Gate)
    monkeypatch.setattr(modal_inference, "_InferenceMethods", Methods)
    ticks = iter(range(1800000000000, 1800000000005))
    monkeypatch.setattr(observer, "now_ms", lambda: next(ticks))
    saved = []

    async def publish(task, receipt):
        saved.append((task, receipt))

    monkeypatch.setattr(observer, "_publish", publish)

    def decorator(**kwargs):
        return lambda fn: fn

    worker_type = observer._modal_worker(SimpleNamespace(enter=decorator, exit=decorator, method=decorator))
    assert worker_type.__module__ == "research.v3.unified.stage_observer"

    async def start_stop():
        worker = worker_type()
        await worker.start()
        await worker.stop()

    asyncio.run(start_stop())
    assert saved[0][0] == TASK and saved[0][1].boots[0].stopped_ms is not None


def test_relay_requires_internal_uuid_and_never_changes_input_dictionary():
    sent = []
    worker = SimpleNamespace(generate=SimpleNamespace(remote_gen=SimpleNamespace(aio=sent.append)))
    wrapped = observer._RequestRelay(worker)
    request = {"messages": []}
    with pytest.raises(ValueError):
        wrapped.generate.remote_gen.aio(request)
    token = observer._REQUEST.set(REQUEST)
    try:
        wrapped.generate.remote_gen.aio(request)
    finally:
        observer._REQUEST.reset(token)
    assert sent == [{"messages": [], "stage_load_request_id": REQUEST}]
    assert request == {"messages": []}


TELEMETRY = '{"type":"telemetry","data":{"request_id":"' + REQUEST + '","model_attempted":true,"model_revision":"' + REVISION + '"}}'
ANSWER = '{"type":"answer","content":"private answer"}'


@pytest.mark.parametrize("status,lines,success,timeout", [
    (200, [ANSWER, TELEMETRY, "[DONE]"], True, False),
    (200, [ANSWER, TELEMETRY], False, False),
    (200, [ANSWER, TELEMETRY.replace(REQUEST, OTHER), "[DONE]"], False, False),
    (200, ['{"type":"error","code":"HISTORY_UNCONFIRMED"}', ANSWER, TELEMETRY, "[DONE]"], False, False),
    (200, ['{"type":"error","code":"LLM_TIMEOUT"}', ANSWER, TELEMETRY, "[DONE]"], False, True),
    (200, [ANSWER, TELEMETRY, "[DONE]", '{"type":"error"}'], False, False),
    (200, [ANSWER, ANSWER, TELEMETRY, "[DONE]"], False, False),
    (429, [], False, False),
])
def test_portal_observer_requires_correlated_confirmed_sse(status, lines, success, timeout):
    reply = SimpleNamespace(status_code=status, headers={"content-type": "text/event-stream; charset=utf-8"},
                            iter_lines=lambda: ["data: " + data for data in lines])
    result = observer.sse_result(reply, REQUEST)
    assert result.status_code == status and result.timed_out is timeout
    assert result.persisted is result.final_received is success
    assert "private" not in result.model_dump_json()


def test_idle_uses_only_control_plane_stats():
    samples = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (0, 0, 0)]
    async def stats():
        containers, running, backlog = samples.pop(0)
        return SimpleNamespace(num_total_runners=containers, num_running_inputs=running, backlog=backlog)
    worker = SimpleNamespace(generate=SimpleNamespace(get_current_stats=SimpleNamespace(aio=stats)))
    asyncio.run(observer.await_idle(worker, poll=0))
    assert not samples
