import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMError
from VietLawAssist_Cloud_V2.deploy import modal_inference
from VietLawAssist_Cloud_V2.deploy.modal_web import CampusLLM, PrivateLLM


MESSAGES = [{"role": "user", "content": "Hãy giải thích dữ kiện minh họa."}]
DRAFT = {"type": "delta", "content": "Bản nháp"}
FINISH = {"type": "finish", "finish_reason": "stop", "done": True}
LENGTH = {**FINISH, "finish_reason": "length"}


def bridge(generate):
    return SimpleNamespace(generate=SimpleNamespace(remote_gen=SimpleNamespace(aio=generate)))


async def collect(web, **kwargs):
    return [item async for item in web.stream_chat(messages=MESSAGES, temperature=0.05, **kwargs)]


def test_campus_uses_worker_limit_and_remains_compatible_with_string_only_worker():
    payloads = []

    async def legacy_worker(payload):
        payloads.append(payload)
        yield "Bản nháp"

    worker = bridge(legacy_worker)
    assert asyncio.run(collect(CampusLLM(worker))) == [DRAFT, FINISH]
    assert payloads[-1]["max_tokens"] == modal_inference.MAX_TOKENS == 2048
    assert asyncio.run(collect(CampusLLM(worker), max_tokens=512)) == [DRAFT, FINISH]
    assert payloads[-1]["max_tokens"] == 512
    assert asyncio.run(collect(PrivateLLM(worker, None))) == [DRAFT, FINISH]
    assert payloads[-1] == {"messages": MESSAGES, "temperature": 0.05,
                            "max_tokens": 1600, "frequency_penalty": 0.15}


def wrapped_worker(reason, *, done=True, content="Bản nháp"):
    worker = modal_inference._InferenceMethods()
    worker.guard = modal_inference.RecoveryGate()
    worker.inference = modal_inference.LocalInference(None)
    worker.inference.process = SimpleNamespace(poll=lambda: None)
    replies = [{"choices": [{"delta": {"content": content}, "finish_reason": None}]},
               {"choices": [{"delta": {}, "finish_reason": reason}]}]
    lines = "".join(f"data: {json.dumps(item)}\n\n" for item in replies)
    if done:
        lines += "data: [DONE]\n\n"

    def respond(req):
        req_data = json.loads(req.content)
        assert req_data["max_tokens"] <= modal_inference.MAX_TOKENS
        assert set(req_data) == {"model", "messages", "stream", "max_tokens", "temperature", "frequency_penalty"}
        return httpx.Response(200, text=lines)

    async def generate(payload):
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            async for part in worker.inference._stream(client, payload):
                yield part

    worker.inference.generate = generate
    return worker, bridge(worker.generate)


@pytest.mark.parametrize(("reason", "finish"), [("stop", FINISH), ("length", LENGTH)])
def test_vllm_verified_finish_reason_crosses_campus_bridge_without_marking_worker_suspect(reason, finish):
    worker, modal = wrapped_worker(reason)
    assert asyncio.run(collect(CampusLLM(modal))) == [DRAFT, finish]
    assert not worker.guard.suspect
    assert worker.guard.active == 0


@pytest.mark.parametrize("reason", ["length", "stop", None])
def test_missing_done_is_a_real_worker_failure(reason):
    worker, modal = wrapped_worker(reason, done=False)
    with pytest.raises(CloudLLMError) as err:
        asyncio.run(collect(CampusLLM(modal)))
    assert err.value.code == "LLM_UNREACHABLE"
    assert worker.guard.suspect
    assert worker.guard.active == 0


def test_legacy_length_remains_an_error_without_marking_a_healthy_worker_suspect():
    worker, modal = wrapped_worker("length")
    with pytest.raises(CloudLLMError) as err:
        asyncio.run(collect(PrivateLLM(modal, None)))
    assert err.value.code == "LLM_UNREACHABLE"
    assert not worker.guard.suspect
    assert worker.guard.active == 0


@pytest.mark.parametrize("frames", [
    [{"finish_reason": "interrupted"}],
    [{"finish_reason": "length"}, {"finish_reason": "stop"}],
    [{"finish_reason": "length"}, "invalid text after completion"],
])
def test_campus_rejects_invalid_rpc_finish_sequence(frames):
    async def worker(_payload):
        yield "Bản nháp"
        for frame in frames:
            yield frame

    with pytest.raises(CloudLLMError) as err:
        asyncio.run(collect(CampusLLM(bridge(worker))))
    assert err.value.code == "LLM_UNREACHABLE"
