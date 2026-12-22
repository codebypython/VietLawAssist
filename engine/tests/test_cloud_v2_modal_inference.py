"""Offline tests of the private Qwen worker's Modal configuration and stream."""
import asyncio
import hashlib
import json
import re
import time
from types import SimpleNamespace

import httpx
import pytest

from VietLawAssist_Cloud_V2.deploy import modal_inference as inference


class FakeImage:
    def __init__(self, pin):
        self.settings = {"pin": pin}

    def _step(self, name, value):
        self.settings[name] = value
        return self

    def entrypoint(self, value):
        return self._step("entrypoint", value)

    def env(self, value):
        return self._step("env", value)

    def run_commands(self, command):
        return self._step("download", self.settings.get("download", "") + " " + command)

    def add_local_file(self, source, target, *, copy=False):
        return self._step("source", (source, target, copy))


def make_fake_modal():
    def decoration(name, options):
        def decorate(obj):
            setattr(obj, name + "_options", options)
            return obj
        return decorate

    return SimpleNamespace(
        Image=SimpleNamespace(from_registry=lambda pin: FakeImage(pin)),
        concurrent=lambda **kw: decoration("concurrent", kw),
        enter=lambda **kw: decoration("enter", kw),
        exit=lambda **kw: decoration("exit", kw),
        method=lambda **kw: decoration("method", kw),
    )


@pytest.mark.parametrize("mode", ["bounded", "on_demand"])
def test_private_modal_class_has_bounded_gpu_and_no_web_method(mode):
    until = int(time.time()) + 600 if mode == "bounded" else mode
    app = SimpleNamespace(cls=lambda **kw: lambda obj: (kw, obj))
    settings, worker = inference.register(app, make_fake_modal(), until)
    assert settings["gpu"] == "L4"
    assert settings["min_containers"] == 0
    assert settings["max_containers"] == 1
    assert settings["buffer_containers"] == 0
    assert settings["scaledown_window"] == 10
    assert settings["timeout"] == 150
    assert settings["startup_timeout"] == 240
    assert settings["retries"] == 0
    assert settings["env"] == {"VIETLAW_INFERENCE_EXPIRES_AT": str(until)}
    assert settings["include_source"] is False
    assert worker.__qualname__ == "VietLawInferenceWorker"
    assert settings["serialized"] is False
    assert not {"secrets", "volumes"}.intersection(settings)
    assert worker.concurrent_options["max_inputs"] == 4
    assert worker.start.enter_options == {}
    assert worker.stop.exit_options == {}
    assert worker.generate.method_options == {"is_generator": True}
    assert worker.probe.method_options == {}
    assert settings["image"].settings["entrypoint"] == []
    assert settings["image"].settings["env"]["HF_HUB_OFFLINE"] == "1"
    assert settings["image"].settings["env"]["PYTHONPATH"] == "/root"
    assert settings["image"].settings["source"][1] == "/root/VietLawAssist_Cloud_V2/deploy/modal_inference.py"
    assert "python --version" in settings["image"].settings["download"]
    assert "pip --version" in settings["image"].settings["download"]
    assert inference.MODEL_REVISION in settings["image"].settings["download"]
    assert re.fullmatch("[0-9a-f]{40}", inference.MODEL_REVISION)


@pytest.mark.parametrize("value", [
    "on-demand", "ON_DEMAND", "", "10001", True, None, 10001.0, 10000, 28001, 10**400,
])
def test_register_rejects_invalid_expiry(value, monkeypatch):
    monkeypatch.setattr(inference, "time", SimpleNamespace(time=lambda: 10000.0))
    with pytest.raises(ValueError, match="pilot expiry"):
        inference.register(None, None, value)


@pytest.mark.parametrize(("setting", "deadline"), [("on_demand", None), ("123456789", 123456789)])
def test_worker_reads_expiry_setting(setting, deadline, monkeypatch):
    started = []

    async def start(model):
        started.append(model.expires_at)

    monkeypatch.setenv("VIETLAW_INFERENCE_EXPIRES_AT", setting)
    monkeypatch.setattr(inference.LocalInference, "start", start)
    worker = inference._InferenceMethods()
    asyncio.run(worker.start())

    assert started == [deadline]


def test_worker_rejects_invalid_expiry_setting(monkeypatch):
    monkeypatch.setenv("VIETLAW_INFERENCE_EXPIRES_AT", "forever")
    with pytest.raises(ValueError):
        asyncio.run(inference._InferenceMethods().start())


def test_on_demand_worker_keeps_startup_and_generation_timeouts_after_five_hours(monkeypatch):
    model = inference.LocalInference(None)
    monkeypatch.setattr(inference, "time", SimpleNamespace(time=lambda: 6 * 60 * 60))
    model.process = SimpleNamespace(poll=lambda: None)

    async def ready(client):
        return True

    monkeypatch.setattr(model, "_ready", ready)
    assert model.allowed_seconds(inference.STARTUP_SECONDS) == inference.STARTUP_SECONDS
    assert model.allowed_seconds(inference.GENERATION_SECONDS) == inference.GENERATION_SECONDS
    assert asyncio.run(model.probe()) is True


def test_vllm_is_loopback_offline_and_has_no_request_logs():
    args = inference.serve_command()
    assert args[args.index("--host") + 1] == "127.0.0.1"
    assert args[args.index("--quantization") + 1] == "awq_marlin"
    assert args[args.index("--max-num-seqs") + 1] == "4"
    assert args[args.index("--served-model-name") + 1] == inference.MODEL
    assert "--disable-log-requests" in args
    assert "--api-key" not in args
    assert inference.MODEL_PATH.startswith("/")


def test_payload_selects_only_supported_parameters():
    data = inference.build_request({
        "model": "different",
        "messages": [{"role": "user", "content": "Tình huống giả định", "other": "discard"}],
        "stream": False, "user": "discard", "temperature": 0.2,
        "frequency_penalty": 0.15, "max_tokens": 1200,
    })
    assert data == {
        "model": inference.MODEL,
        "messages": [{"role": "user", "content": "Tình huống giả định"}],
        "stream": True, "temperature": 0.2, "frequency_penalty": 0.15, "max_tokens": 1200,
    }
    for bad in ([], [{"role": "tool", "content": "x"}], [{"role": "user", "content": {}}],
                [{"role": "user", "content": "a" * 120001}]):
        with pytest.raises(ValueError, match="Invalid"):
            inference.build_request({"messages": bad})
    with pytest.raises(ValueError, match="Invalid"):
        inference.build_request({"messages": [{"role": "user", "content": "a"}],
                                 "max_tokens": 100000})


def corpus_stream(lines, status=200):
    def respond(request):
        assert request.url.host == "127.0.0.1"
        assert request.url.path == "/v1/chat/completions"
        assert json.loads(request.content)["model"] == inference.MODEL
        return httpx.Response(status, text="\n".join(lines) + "\n")

    return httpx.MockTransport(respond)


def collect(lines, *, ending=None, status=200):
    async def read():
        model = inference.LocalInference(ending if ending is not None else time.time() + 10)
        async with httpx.AsyncClient(transport=corpus_stream(lines, status)) as client:
            return [piece async for piece in model._stream(client, {
                "messages": [{"role": "user", "content": "a"}]
            })]
    return asyncio.run(read())


def test_generator_emits_content_only_and_requires_done():
    lines = ['', 'data: {"choices":[{"delta":{"role":"assistant"}}]}', '',
             'data: {"choices":[{"delta":{"content":"Chào"}}]}', '',
             'data: {"choices":[{"delta":{"content":" bạn"}}]}', '',
             'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}', '',
             'data: [DONE]', '']
    assert collect(lines) == ["Chào", " bạn"]
    with pytest.raises(RuntimeError, match="ended early"):
        collect(lines[:-2])
    with pytest.raises(RuntimeError, match="ended early"):
        collect(["data: [DONE]"])


def test_deadline_and_inference_errors_do_not_leak_inputs():
    with pytest.raises(RuntimeError, match="ended"):
        collect([], ending=time.time() - 1)
    with pytest.raises(RuntimeError, match="rejected") as error:
        collect(["synthetic private detail"], status=400)
    assert "synthetic" not in str(error.value)
    with pytest.raises(RuntimeError, match="could not complete") as error:
        collect(['data: {"error":{"message":"synthetic private detail"}}'])
    assert "synthetic" not in str(error.value)


def test_done_after_cutoff_is_not_a_complete_answer():
    for reason in ("length", None):
        with pytest.raises(RuntimeError, match="ended early"):
            collect(['data: '+json.dumps({"choices":[{"delta":{"content":"abc"},"finish_reason":reason}]}),
                     "data: [DONE]"])


@pytest.mark.parametrize("window", (10, 60, 120))
@pytest.mark.parametrize("mode", ["bounded", "on_demand"])
def test_retention_registration_uses_chosen_window_without_idle_gpu(window, mode):
    until = int(time.time()) + 300 if mode == "bounded" else mode
    app = SimpleNamespace(cls=lambda **kw: lambda worker: (kw, worker))
    spec, worker = inference.register(app, make_fake_modal(), until, scaledown_seconds=window)
    assert spec["scaledown_window"] == window
    assert spec["min_containers"] == spec["buffer_containers"] == 0
    assert spec["max_containers"] == 1 and spec["retries"] == 0
    assert worker.concurrent_options == {"max_inputs": 4}
    assert spec["env"] == {"VIETLAW_INFERENCE_EXPIRES_AT": str(until)}


@pytest.mark.parametrize("window", (0, 30, 121, -1, 10.0, True, "60", None, []))
def test_unsupported_retention_is_rejected_before_image_work(window):
    with pytest.raises(ValueError, match="idle window"):
        inference.register(None, None, "on_demand", scaledown_seconds=window)
