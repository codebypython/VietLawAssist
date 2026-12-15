import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from research.v3.unified import dev_worker, serve_adapter_runtime as runtime, serve_adapter_worker as worker


def pin(value):
    return value * 64


def variant(fmt="detached"):
    return runtime.Variant(
        arm="C3", format=fmt, seed=3407, manifest_sha256=pin("1"),
        base_revision=dev_worker.REVISION, image=dev_worker.IMAGE,
        artifact_manifest_sha256=pin("2"), model_files_sha256=pin("3"),
        tokenizer_sha256=pin("4"), adapter_receipt_sha256=pin("5"),
        adapter_weights_sha256=pin("6"), adapter_config_sha256=pin("7"),
        upstream_manifest_sha256={"detached": None, "merged": pin("5"), "awq": pin("8")}[fmt],
        calibration_sha256=pin("9") if fmt == "awq" else None,
        worker_source_sha256=dev_worker.file_pin(Path(worker.__file__)),
        decoding_sha256=worker.decoding_sha256(),
        dtype="float16" if fmt == "awq" else "bfloat16",
        quantization="awq_marlin" if fmt == "awq" else None,
    )


def payload():
    return {
        "messages": [{"role": "user", "content": "Ca đối chứng tổng hợp"}],
        "temperature": 0.05, "frequency_penalty": 0.15,
        "max_tokens": 2048, "include_finish_reason": True,
    }


class Engine:
    def __init__(self, model, tokenizer, **options):
        self.options = options
        self.llm_engine = self
        self.calls = []
        self.ids = set()
        self.result_override = None
        self.model_config = SimpleNamespace(
            model=model, tokenizer=tokenizer, dtype="torch." + options["dtype"],
            quantization=options["quantization"],
        )
        self.lora_config = object() if options["enable_lora"] else None

    def add_lora(self, request):
        self.ids.add(request.lora_int_id)
        return True

    def list_loras(self):
        if self.lora_config is None:
            pytest.fail("No LoRA manager is present in the merged/AWQ engine")
        return self.ids

    def get_tokenizer(self):
        return self

    def apply_chat_template(self, messages, **options):
        assert options == {"tokenize": True, "add_generation_prompt": True}
        return [20, 13]

    def generate(self, prompt, *, sampling_params, use_tqdm, lora_request):
        self.calls.append((prompt, sampling_params, lora_request))
        assert use_tqdm is False
        if self.result_override:
            return self.result_override(lora_request)
        output = SimpleNamespace(text="căn cứ", token_ids=[4 if lora_request else 9, 24], finish_reason="stop")
        return [SimpleNamespace(finished=True, lora_request=lora_request, outputs=[output])]


@pytest.fixture
def start(monkeypatch, tmp_path):
    monkeypatch.setenv("MODAL_TASK_ID", "ta-ABCDEFGHIJK")
    monkeypatch.setenv("MODAL_APP_ID", "ap-ABCDEFGHIJK")
    now = iter(range(11_000, 20_000))
    monkeypatch.setattr(worker, "now_ms", lambda: next(now))
    monkeypatch.setattr(worker.time, "time", lambda: 10)
    captured = []

    def verify(spec, **options):
        assert options["observed_decoding_sha256"] == worker.decoding_sha256()
        assert options["model_path"] == tmp_path / "model"
        assert options["worker_source"] == Path(worker.__file__)
        captured.append(spec)
        return spec.runtime_sha256

    def engine_factory(**kwargs):
        assert len(captured) == 1
        return Engine(**kwargs)

    monkeypatch.setattr(runtime, "verify_worker_artifacts", verify)
    monkeypatch.setattr(worker, "_engine_types", lambda: (
        engine_factory,
        lambda **kw: kw,
        lambda name, number, path: SimpleNamespace(lora_name=name, lora_int_id=number, lora_path=path),
    ))
    def load(spec):
        return worker.AdapterInference(
            spec, runtime_sha256=spec.runtime_sha256, model_path=tmp_path / "model",
            artifact_manifest=tmp_path / "inventory.json", expires=1000,
            adapter_path=tmp_path / "lora" if spec.format == "detached" else None,
        )
    return load


@pytest.mark.parametrize("fmt", ["detached", "merged", "awq"])
def test_private_and_portal_response_is_bound_to_actual_engine(start, fmt):
    spec = variant(fmt)
    model = start(spec)
    identity = model.identity("ap-ABCDEFGHIJK")
    assert identity["model_revision"] == spec.base_revision
    assert identity["adapter_id"] == spec.adapter_weights_sha256
    assert identity["task_id"] == "ta-ABCDEFGHIJK"
    assert model.engine.options["enable_lora"] is (fmt == "detached")
    reply = model.answer(identity["app_id"], str(uuid4()), payload())
    receipt = reply["receipt"]
    assert set(receipt) == runtime._FIELDS
    assert receipt["task_id"] == identity["task_id"]
    assert receipt["process_id"] == identity["process_id"]
    assert receipt["lora_sha256"] == spec.active_adapter_sha256
    assert receipt["runtime_sha256"] == spec.runtime_sha256
    assert receipt["prompt_sha256"] == dev_worker.digest(dev_worker.canonical([20, 13]))
    assert reply["request_sha256"] == dev_worker.digest(dev_worker.canonical(payload()))
    assert reply["text"] == "căn cứ" and reply["generated_tokens"] == 2
    assert model.engine.calls[0][1]["seed"] == 3407
    assert model.engine.calls[0][1]["temperature"] == .05


def test_ablation_changes_only_lora_and_replays_same_tokens(start):
    model = start(variant())
    rows = model.ablation("ap-ABCDEFGHIJK", [payload()])
    identity = model.identity("ap-ABCDEFGHIJK")
    assert rows[0]["prompt_sha256"] == rows[1]["prompt_sha256"] == rows[2]["prompt_sha256"]
    scope = {field: identity[field] for field in ("app_id", "task_id", "process_id")}
    proof = runtime.verify_ablation(model.spec, rows, expected_worker=scope,
                                    expected_prompts={rows[0]["prompt_sha256"]},
                                    opened_ms=11_000, expires_ms=999_999)
    assert proof["changed"] == 1
    assert [bool(item[2]) for item in model.engine.calls] == [True, False, True]


def test_merged_does_not_allow_ablating_lora(start):
    model = start(variant("merged"))
    with pytest.raises(ValueError, match="detached"):
        model.ablation("ap-ABCDEFGHIJK", [payload()])
    assert not model.engine.calls


def test_reject_app_decode_and_result_mismatch(start):
    model = start(variant())
    for app, request in (("ap-WRONGPARENT", payload()), ("ap-ABCDEFGHIJK", {**payload(), "temperature": 0.2})):
        with pytest.raises(ValueError):
            model.answer(app, str(uuid4()), request)
    assert not model.engine.calls
    model.engine.result_override = lambda _actual: [
        SimpleNamespace(finished=True, lora_request=None, outputs=[object()]),
    ]
    with pytest.raises(ValueError, match="LoRA"):
        model.answer("ap-ABCDEFGHIJK", str(uuid4()), payload())


def test_fail_closed_if_adapter_disappears_during_request(start):
    model = start(variant())
    def finish(lora):
        model.engine.ids.clear()
        output = SimpleNamespace(text="test", token_ids=[2], finish_reason="stop")
        return [SimpleNamespace(finished=True, lora_request=lora, outputs=[output])]
    model.engine.result_override = finish
    with pytest.raises(ValueError, match="Active LoRA"):
        model.answer("ap-ABCDEFGHIJK", str(uuid4()), payload())


@pytest.mark.parametrize("change", [
    {"format": "unregistered"}, {"seed": 3408}, {"decoding_sha256": "0" * 64},
    {"quantization": "awq_marlin"}, {"worker_source_sha256": "0" * 64},
])
def test_start_refuses_changed_variant(start, change):
    with pytest.raises(ValueError):
        start(replace(variant(), **change))


def test_independent_reply_validation_detects_scope_and_request_mismatch(start):
    model = start(variant())
    expected = model.identity("ap-ABCDEFGHIJK")
    request_id = str(uuid4())
    reply = model.answer(expected["app_id"], request_id, payload())
    assert worker.verify_reply(reply, expected=expected, request_id=request_id, payload=payload()) == (
        "căn cứ", "stop",
    )
    for received in (
        {**reply, "request_sha256": pin("9")},
        {**reply, "receipt": {**reply["receipt"], "task_id": "ta-OTHERWORKER"}},
        {**reply, "receipt": {**reply["receipt"], "lora_sha256": None}},
        {**reply, "receipt": {**reply["receipt"], "control": "disabled"}},
    ):
        with pytest.raises(ValueError):
            worker.verify_reply(received, expected=expected, request_id=request_id, payload=payload())


def test_portal_relay_only_streams_validated_response(start):
    model = start(variant())
    identity = model.identity("ap-ABCDEFGHIJK")
    request_id = str(uuid4())
    forwarded = []
    receipts = []

    async def rpc(app_id, forwarded_id, request):
        assert forwarded_id == request_id
        assert "stage_load_request_id" not in request
        result = model.answer(app_id, forwarded_id, request)
        if forwarded:
            result["receipt"]["process_id"] = "0" * 32
        return result

    client = SimpleNamespace(generate=SimpleNamespace(remote=SimpleNamespace(aio=rpc)))
    relay = worker.PortalRelay(client, identity, on_verified=receipts.append)

    async def collect():
        async for item in relay.aio({**payload(), "stage_load_request_id": request_id}):
            forwarded.append(item)
    asyncio.run(collect())
    assert forwarded == ["căn cứ", {"finish_reason": "stop"}]
    assert len(receipts) == 1 and receipts[0]["receipt"]["request_id"] == request_id
    with pytest.raises(ValueError, match="receipt"):
        asyncio.run(collect())
    assert len(forwarded) == 2 and len(receipts) == 1


@pytest.mark.parametrize("include_usage", [False, True])
def test_relay_usage_is_opt_in_and_uses_verified_snapshot(start, include_usage):
    model = start(variant())
    identity = model.identity("ap-ABCDEFGHIJK")
    request_id = str(uuid4())
    observed = []
    model.engine.result_override = lambda lora: [
        SimpleNamespace(
            finished=True, lora_request=lora,
            outputs=[SimpleNamespace(text="căn cứ", token_ids=[4, 24, 31], finish_reason="stop")],
        )
    ]

    def collect_verified(reply):
        observed.append((reply["prompt_tokens"], reply["generated_tokens"]))
        reply["prompt_tokens"] = 13
        reply["generated_tokens"] = 29

    async def rpc(app_id, forwarded_id, request):
        assert forwarded_id == request_id
        assert request == payload()
        return model.answer(app_id, forwarded_id, request)

    client = SimpleNamespace(generate=SimpleNamespace(remote=SimpleNamespace(aio=rpc)))
    relay = worker.PortalRelay(client, identity, on_verified=collect_verified)

    async def collect():
        return [chunk async for chunk in relay.aio({
            **payload(), "stage_load_request_id": request_id, "include_usage": include_usage,
        })]

    terminal = {"finish_reason": "stop"}
    if include_usage:
        terminal["usage"] = {"prompt_tokens": 2, "completion_tokens": 3}
    assert asyncio.run(collect()) == ["căn cứ", terminal]
    assert observed == [(2, 3)]


@pytest.mark.parametrize("bad_payload", [
    {"include_usage": 1}, {"include_usage": None}, {"include_usage": "true"},
    {"include_usage": True, "usage": {"prompt_tokens": 7, "completion_tokens": 1}},
])
def test_relay_usage_rejects_caller_supplied_counts_and_non_boolean_flags(start, bad_payload):
    model = start(variant())
    identity = model.identity("ap-ABCDEFGHIJK")

    async def rpc(*_args):
        pytest.fail("Invalid Portal usage input reached the worker")

    client = SimpleNamespace(generate=SimpleNamespace(remote=SimpleNamespace(aio=rpc)))
    relay = worker.PortalRelay(client, identity)

    async def collect():
        return [chunk async for chunk in relay.aio({**payload(), **bad_payload})]

    with pytest.raises(ValueError):
        asyncio.run(collect())


@pytest.mark.parametrize(("field", "wrong"), [
    ("prompt_tokens", True), ("prompt_tokens", 0),
    ("prompt_tokens", worker.DECODING["max_model_len"]),
    ("generated_tokens", "3"), ("generated_tokens", -1),
    ("generated_tokens", worker.DECODING["max_tokens"] + 1),
])
def test_relay_usage_never_streams_invalid_worker_counts(start, field, wrong):
    model = start(variant())
    identity = model.identity("ap-ABCDEFGHIJK")
    receipts = []
    chunks = []

    async def rpc(app_id, request_id, request):
        return {**model.answer(app_id, request_id, request), field: wrong}

    client = SimpleNamespace(generate=SimpleNamespace(remote=SimpleNamespace(aio=rpc)))
    relay = worker.PortalRelay(client, identity, on_verified=receipts.append)

    async def collect():
        async for chunk in relay.aio({**payload(), "include_usage": True}):
            chunks.append(chunk)

    with pytest.raises(ValueError, match="Invalid serving response"):
        asyncio.run(collect())
    assert not chunks and not receipts


def test_campus_v3_relay_usage_emits_worker_usage_before_finish(start):
    from VietLawAssist_Cloud_V2.deploy.modal_web import CampusLLM

    model = start(variant())

    async def rpc(app_id, request_id, request):
        assert "include_usage" not in request
        return model.answer(app_id, request_id, request)

    client = SimpleNamespace(generate=SimpleNamespace(remote=SimpleNamespace(aio=rpc)))
    relay = worker.PortalRelay(client, model.identity("ap-ABCDEFGHIJK"))
    campus = CampusLLM(relay, v3_usage=True)

    async def collect():
        return [
            chunk async for chunk in campus.stream_v3_chat(
                messages=payload()["messages"], temperature=0.05, max_tokens=worker.DECODING["max_tokens"],
            )
        ]

    assert asyncio.run(collect()) == [
        {"type": "delta", "content": "căn cứ"},
        {"type": "usage", "prompt_tokens": 2, "completion_tokens": 2},
        {"type": "finish", "finish_reason": "stop", "done": True},
    ]


@pytest.mark.parametrize("temperature", [0.05, 0.4])
def test_campus_llm_consumes_verified_adapter_output(start, temperature):
    from VietLawAssist_Cloud_V2.deploy.modal_web import CampusLLM

    model = start(variant())
    app_id = "ap-ABCDEFGHIJK"
    receipts = []

    async def rpc(observed_app_id, request_id, request):
        return model.answer(observed_app_id, request_id, request)

    client = SimpleNamespace(generate=SimpleNamespace(remote=SimpleNamespace(aio=rpc)))
    relay = worker.PortalRelay(client, model.identity(app_id), on_verified=receipts.append)
    campus = CampusLLM(relay)
    messages = payload()["messages"]

    async def collect():
        return [chunk async for chunk in campus.stream_chat(messages=messages, temperature=temperature)]

    assert asyncio.run(collect()) == [
        {"type": "delta", "content": "căn cứ"},
        {"type": "finish", "finish_reason": "stop", "done": True},
    ]
    assert model.engine.calls[0][1]["temperature"] == temperature
    assert len(receipts) == 1
    assert receipts[0]["receipt"]["lora_sha256"] == model.spec.active_adapter_sha256


def test_worker_identity_requires_expected_variant_and_provider_task(start):
    model = start(variant())
    app = "ap-ABCDEFGHIJK"
    task = "ta-ABCDEFGHIJK"
    observed = model.identity(app)
    assert worker.verify_identity(model.spec, observed, expected_app_id=app, expected_task_id=task) == observed
    for field, wrong in (
        ("task_id", "ta-WRONGTASK001"), ("runtime_sha256", pin("e")),
        ("adapter_id", pin("f")), ("process_id", "unbounded"),
        ("active_adapter_config_sha256", None),
    ):
        with pytest.raises(ValueError, match="identity"):
            worker.verify_identity(model.spec, {**observed, field: wrong},
                                   expected_app_id=app, expected_task_id=task)
    with pytest.raises(ValueError, match="identity"):
        worker.verify_identity(model.spec, observed, expected_app_id="ap-WRONGAPP001")


@pytest.mark.parametrize("bad", ["../model", "/model", "a//b", "a/../b", "C:/local", "a/."])
def test_mount_admission_rejects_escaping_paths(bad):
    with pytest.raises(ValueError, match="artifact path"):
        worker._relative_mount(bad)


def test_register_is_on_demand_read_only_and_staging_bound(monkeypatch, tmp_path):
    class Builder:
        def __init__(self):
            self.local = []

        def entrypoint(self, command):
            return self

        def run_commands(self, command):
            return self

        def env(self, options):
            return self

        def add_local_dir(self, local, remote, **kwargs):
            assert str(remote).startswith("/root/")
            self.local.append(local)
            return self

        def add_local_file(self, local, remote):
            assert str(remote).startswith("/root/")
            self.local.append(local)
            return self

    registrations = []
    def register_cls(**options):
        registrations.append(options)
        return lambda cls: cls

    mount = object()
    sdk = SimpleNamespace(Image=SimpleNamespace(from_registry=lambda _image: Builder()))
    volume_id = "vo-ABCDEFGHIJK"
    def read_only(*, read_only):
        assert read_only is True
        return mount

    volume = SimpleNamespace(name="vla-serving-fixture", object_id=volume_id, with_mount_options=read_only)
    monkeypatch.setattr(worker, "_sdk", sdk)
    monkeypatch.setattr(worker, "version", lambda _name: "1.7.0")
    monkeypatch.setenv("MODAL_PROFILE", "vietlawassist-research")
    monkeypatch.setenv("MODAL_ENVIRONMENT", "vla-v3-research")
    monkeypatch.setattr(worker.time, "time", lambda: 10)
    spec = variant("awq")
    kwargs = dict(spec=spec, runtime_sha256=spec.runtime_sha256, volume=volume, volume_id=volume_id,
                  model_dir="release/awq", artifact_manifest="release/awq.json", expires=2410)
    app = SimpleNamespace(cls=register_cls)
    with pytest.raises(ValueError, match="workspace"):
        worker.register(app, sdk, **kwargs)
    monkeypatch.setenv("MODAL_ENVIRONMENT", "vla-v3-staging")
    with pytest.raises(ValueError, match="staging lease"):
        worker.register(app, sdk, **{**kwargs, "expires": 2411})
    with pytest.raises(ValueError, match="volume"):
        worker.register(app, sdk, **{**kwargs, "volume": SimpleNamespace(name=None, object_id=volume_id)})
    worker.register(app, sdk, **kwargs)
    assert len(registrations) == 1
    config = registrations[0]
    assert config["min_containers"] == 0 and config["max_containers"] == 1
    assert config["volumes"] == {worker.MOUNT: mount} and config["block_network"] is True
    assert config["env"]["VLA_SERVING_ADAPTER_RUNTIME"] == spec.runtime_sha256
