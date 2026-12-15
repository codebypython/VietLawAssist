"""Usage telemetry across the vLLM SSE, private Modal RPC and V3 stream boundaries."""
import asyncio
import json
import time
from types import SimpleNamespace

import httpx
import pytest

from engine.tests.test_cloud_v2_campus_transport import bridge, DRAFT, FINISH, LENGTH, MESSAGES
from engine.tests.test_v3_chat import BAD_DRAFT, GOOD_DRAFT, body, db, server
from VietLawAssist_Cloud_V2.backend import estate_exam_writer
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError
from VietLawAssist_Cloud_V2.deploy import modal_inference
from VietLawAssist_Cloud_V2.deploy.modal_web import CampusLLM, PrivateLLM


USAGE = {"prompt_tokens": 12, "completion_tokens": 3}


def make_worker(reply, *, reason="stop", reports=(), done=True):
    def respond(request):
        caller, data = calls[-1], json.loads(request.content)
        assert data.get("stream_options") == (
            {"include_usage": True} if caller.get("include_usage") else None
        )
        frames = [
            {"choices": [{"delta": {"content": reply}, "finish_reason": reason}], "usage": None},
            *({"choices": [], "usage": report} for report in reports),
        ]
        sse = "".join(f"data: {json.dumps(frame)}\n\n" for frame in frames)
        return httpx.Response(200, text=sse + ("data: [DONE]\n\n" if done else ""))

    calls = []
    worker = modal_inference._InferenceMethods()
    worker.guard = modal_inference.RecoveryGate()
    worker.inference = modal_inference.LocalInference(None)
    worker.inference.process = SimpleNamespace(poll=lambda: None)

    async def generate(payload):
        calls.append(payload)
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as client:
            async for item in worker.inference._stream(client, payload):
                yield item

    worker.inference.generate = generate
    return bridge(worker.generate), worker, calls


def collect(web, *, v3=False):
    async def read():
        stream = web.stream_v3_chat if v3 else web.stream_chat
        return [item async for item in stream(messages=MESSAGES, temperature=.05)]
    return asyncio.run(read())


@pytest.mark.parametrize("cls", [CampusLLM, PrivateLLM])
def test_legacy_payload_unchanged_even_when_v3_usage_allowed(cls):
    modal, _, calls = make_worker("Bản nháp", reports=[USAGE])
    options = {"v3_usage": True}
    if cls is PrivateLLM:
        options["expires_at"] = None
    assert collect(cls(modal, **options)) == [DRAFT, FINISH]
    expected = {"messages", "temperature", "max_tokens", "frequency_penalty"}
    if cls is CampusLLM:
        expected.add("include_finish_reason")
    assert set(calls[0]) == expected


@pytest.mark.parametrize(("reason", "end"), [("stop", FINISH), ("length", LENGTH)])
@pytest.mark.parametrize("reports", [[USAGE], [{"prompt_tokens": 0, "completion_tokens": 0}], []])
def test_v3_sse_preserves_the_receipt_or_its_absence(reason, end, reports):
    modal, worker, calls = make_worker("Bản nháp", reason=reason, reports=reports)
    expected = [DRAFT, *({"type": "usage", **report} for report in reports), end]
    assert collect(CampusLLM(modal, v3_usage=True), v3=True) == expected
    assert calls[0]["include_usage"] is True
    assert worker.guard.active == 0 and not worker.guard.suspect


@pytest.mark.parametrize("report", [
    {}, {"prompt_tokens": True, "completion_tokens": 1},
    {"prompt_tokens": 12, "completion_tokens": -1},
    {"prompt_tokens": 0, "completion_tokens": "3"},
    {**USAGE, "total_tokens": 9},
])
def test_sse_rejects_invalid_usage(report):
    modal, worker, _ = make_worker("Bản nháp", reports=[report])
    with pytest.raises(CloudLLMError) as error:
        collect(CampusLLM(modal, v3_usage=True), v3=True)
    assert error.value.code == "LLM_UNREACHABLE"
    assert worker.guard.active == 0


@pytest.mark.parametrize("frames", [
    [{"usage": USAGE}],
    [{"finish_reason": "stop", "usage": {**USAGE, "text": "private"}}],
    [{"finish_reason": "stop", "usage": {"prompt_tokens": True, "completion_tokens": 3}}],
    [{"finish_reason": "stop", "usage": USAGE}, "text after terminal frame"],
])
def test_rpc_rejects_invalid_usage_without_releasing_a_receipt(frames):
    async def remote(_):
        yield "Bản nháp"
        for frame in frames:
            yield frame

    web = CampusLLM(bridge(remote), v3_usage=True)

    async def read():
        got = []
        with pytest.raises(CloudLLMError, match="luồng trả lời hoàn chỉnh"):
            async for item in web.stream_v3_chat(messages=MESSAGES, temperature=.05):
                got.append(item)
        assert got == [DRAFT]

    asyncio.run(read())


@pytest.mark.parametrize("done", [True, False])
def test_duplicate_receipts_or_missing_done_do_not_publish_usage(done):
    modal, _, _ = make_worker("Bản nháp", reports=[USAGE] * (2 if done else 1), done=done)
    with pytest.raises(CloudLLMError):
        collect(CampusLLM(modal, v3_usage=True), v3=True)


def test_default_v3_path_preserves_payload_for_strict_adapter_relay():
    async def relay(payload):
        assert set(payload) == {"messages", "temperature", "max_tokens", "frequency_penalty", "include_finish_reason"}
        yield "Bản nháp"
        yield {"finish_reason": "stop"}

    assert collect(CampusLLM(bridge(relay)), v3=True) == [DRAFT, FINISH]


def test_private_v3_opt_in_adds_usage_without_updating_legacy_defaults():
    modal, _, calls = make_worker("Bản nháp", reports=[USAGE])
    assert collect(PrivateLLM(modal, None, v3_usage=True), v3=True) == [
        DRAFT, {"type": "usage", **USAGE}, FINISH,
    ]
    assert calls[0]["include_finish_reason"] is True
    assert calls[0]["max_tokens"] == 1600


def test_v3_rpc_usage_flags_do_not_reach_v2_apps(monkeypatch, tmp_path):
    from VietLawAssist_Cloud_V2.deploy.dashboard import Portal

    monkeypatch.setenv("VIETLAW_V3_ENABLED", "1")
    monkeypatch.setenv("VIETLAW_V3_ACCOUNTS", "pilot1")
    modal, _, calls = make_worker("Bản nháp", reports=[USAGE])
    v3_portal = Portal(tmp_path, "https://example.test", modal, None, None, campus=True)
    assert collect(v3_portal.llm, v3=True) == [DRAFT, FINISH]

    monkeypatch.setenv("VIETLAW_V3_RPC_USAGE", "1")
    v3_portal = Portal(tmp_path, "https://example.test", modal, None, None, campus=True)
    assert collect(v3_portal.llm, v3=True) == [DRAFT, {"type": "usage", **USAGE}, FINISH]
    assert collect(v3_portal.llm) == [DRAFT, FINISH]
    assert [call.get("include_usage") for call in calls] == [None, True, None]


def test_paired_estate_collector_uses_v3_stream_and_recognizes_an_explicit_zero():
    modal, _, calls = make_worker("Diễn giải", reports=[{"prompt_tokens": 0, "completion_tokens": 0}])
    text, prompt, completion, counted = asyncio.run(
        estate_exam_writer._collect(CampusLLM(modal, v3_usage=True), MESSAGES, time.perf_counter() + 4)
    )
    assert (text, prompt, completion, counted) == ("Diễn giải", 0, 0, True)
    assert calls[0]["include_usage"] is True


@pytest.mark.parametrize("is_exam", [False, True])
def test_v3_api_counts_repair_usage_and_replays_the_same_receipts(server, is_exam):
    client, fallback = server
    remotes = [
        make_worker(BAD_DRAFT, reports=[USAGE]),
        make_worker(GOOD_DRAFT, reports=[{"prompt_tokens": 29, "completion_tokens": 10}]),
    ]

    async def route(payload):
        generator, _, _ = remotes.pop(0)
        async for frame in generator.generate.remote_gen.aio(payload):
            yield frame

    client.app.state.llm_client = CampusLLM(bridge(route), v3_usage=True)
    query = (
        "Câu 1. Phân biệt cầm cố và thế chấp bằng ví dụ về chiếc ô tô. Ai giao tài sản?\n"
        "Câu 2. Hôm nay có mưa không?"
    )
    request = body(query, as_of="2026-12-14") if is_exam else body(as_of="2026-12-14")
    response = client.post("/api/v1/chat", json=request)
    assert response.status_code == 200
    reply = response.json()
    data = reply["telemetry"]
    assert (data["usage_receipts"], data["prompt_tokens"], data["completion_tokens"]) == (2, 41, 13)
    assert BAD_DRAFT not in reply["answer"] and not remotes and not fallback.calls
    if is_exam:
        assert data["exam_components"][0]["usage_receipts"] == 2
    again = client.post("/api/v1/chat", json=request)
    assert again.status_code == 200 and again.json() == reply
