from types import SimpleNamespace
import json

import pytest

from research.v3.unified import dev_worker as worker


def fixture(tmp_path):
    pins = {}
    for name in worker.BASE_FILES:
        blob = name.encode()
        if name == worker.INDEX:
            blob = json.dumps({"weight_map": dict(enumerate(worker.SHARDS))}).encode()
        (tmp_path / name).write_bytes(blob)
        pins[name] = {"sha256": worker.digest(blob), "size": len(blob)}
    return {"repository": worker.REPOSITORY, "revision": worker.REVISION, "files": pins}


def test_base_weights_and_tokenizer_have_separate_digests(tmp_path):
    lock = fixture(tmp_path)
    measured = worker.verify_model(tmp_path, lock)
    assert len(set(measured.values())) == 2
    shard = tmp_path / worker.SHARDS[0]
    shard.write_bytes(b"invalid")
    with pytest.raises(ValueError, match="artifact"):
        worker.verify_model(tmp_path, lock)


def test_extra_adapter_or_unknown_shard_is_rejected(tmp_path):
    lock = fixture(tmp_path)
    (tmp_path / "extra.safetensors").write_bytes(b"extra")
    with pytest.raises(ValueError, match="inventory"):
        worker.verify_model(tmp_path, lock)
    (tmp_path / "extra.safetensors").unlink()
    blob = b'{"weight_map":{"x":"incorrect.safetensors"}}'
    (tmp_path / worker.INDEX).write_bytes(blob)
    lock["files"][worker.INDEX] = {"sha256": worker.digest(blob), "size": len(blob)}
    with pytest.raises(ValueError, match="index"):
        worker.verify_model(tmp_path, lock)


def test_adapter_verifies_both_files_and_registered_recipe(tmp_path):
    weights = tmp_path / "adapter_model.safetensors"
    weights.write_bytes(b"fake tensor bytes used as a test fixture")
    config = {
        "base_model_name_or_path": worker.REPOSITORY, "revision": worker.REVISION,
        "peft_type": "LORA", "task_type": "CAUSAL_LM", "inference_mode": True, "r": 16,
        "lora_alpha": 32, "bias": "none", "target_modules": sorted(worker.TARGETS),
    }
    config_path = tmp_path / "adapter_config.json"
    config_path.write_text(json.dumps(config), encoding="utf8")
    pins = worker.verify_adapter(tmp_path, worker.digest(weights.read_bytes()),
                                 worker.digest(config_path.read_bytes()))
    assert pins["adapter_model.safetensors"] == worker.digest(weights.read_bytes())
    with pytest.raises(ValueError, match="adapter"):
        worker.verify_adapter(tmp_path, pins["adapter_model.safetensors"], "1" * 64)
    config.pop("revision")
    config_path.write_text(json.dumps(config), encoding="utf8")
    with pytest.raises(ValueError, match="recipe"):
        worker.verify_adapter(tmp_path, pins["adapter_model.safetensors"],
                              worker.digest(config_path.read_bytes()))


REQUEST = "a93a506f-b079-4d4b-aa63-080f46d344f0"
CHAT = [{"role": "system", "content": "Giải bài."}, {"role": "user", "content": "Câu hỏi"}]


@pytest.mark.parametrize("args", [
    ("bad-id", 1, CHAT, 2048, 3407),
    (REQUEST, True, CHAT, 2048, 3407),
    (REQUEST, 3, CHAT, 2048, 3407),
    (REQUEST, 1, CHAT, 2049, 3407),
    (REQUEST, 1, CHAT, 2048, 9),
    (REQUEST, 1, CHAT + [{"role": "tool", "content": "x"}], 2048, 3407),
])
def test_bad_requests_fail(args):
    with pytest.raises(ValueError):
        worker.validate_request(*args)


def exercise(monkeypatch, *, adapter_loaded=True, adapter=True, prompt=40, expires=5000, wrong_output=False):
    w = worker._ResearchWorker()
    monkeypatch.setattr(worker.time, "time", lambda: 4800)
    w.expires = expires
    w.receipt = {"observed_revision": worker.REVISION, "observed_adapter_sha256": "1"*64 if adapter else None}
    w.lora = SimpleNamespace(lora_int_id=1) if adapter else None
    w.tokenizer = SimpleNamespace(apply_chat_template=lambda *args, **kwargs: [7] * prompt)
    received = {}
    w.sampling = lambda **kwargs: kwargs

    def generate(prompts, sampling_params, use_tqdm, lora_request):
        received.update(prompts=prompts, sampling=sampling_params, lora=lora_request)
        return [SimpleNamespace(finished=True, lora_request=None if wrong_output else lora_request, outputs=[
            SimpleNamespace(text="Một lời giải.", finish_reason="stop", token_ids=[9, 10])
        ])]

    w.model = SimpleNamespace(generate=generate, llm_engine=SimpleNamespace(
        list_loras=lambda: {1} if adapter_loaded else set()
    ))
    return w, received


@pytest.mark.parametrize("adapter", [False, True])
def test_generation_receipt_uses_real_tokenized_prompt_and_seed(monkeypatch, adapter):
    w, observed = exercise(monkeypatch, adapter=adapter, adapter_loaded=adapter)
    result = w.answer(REQUEST, 1, CHAT, 2048, 3407)
    assert result["request_id"] == REQUEST and result["attempt"] == 1
    assert result["prompt_tokens"] == 40 and result["generated_tokens"] == 2
    assert observed["prompts"] == {"prompt_token_ids": [7] * 40}
    assert observed["sampling"]["seed"] == 3407
    assert (observed["lora"] is not None) == adapter


@pytest.mark.parametrize("kwargs,reason", [
    ({"prompt": 6145}, "window"),
    ({"expires": 4949}, "lease"),
    ({"adapter_loaded": False}, "adapter"),
    ({"adapter": False}, "adapter"),
    ({"wrong_output": True}, "output adapter"),
])
def test_generation_fails_before_answer_if_identity_or_budget_is_wrong(monkeypatch, kwargs, reason):
    w, _ = exercise(monkeypatch, **kwargs)
    with pytest.raises((RuntimeError, ValueError), match=reason):
        w.answer(REQUEST, 1, CHAT, 2048, 3407)


def test_inventory_cannot_be_replaced_by_a_caller_with_a_new_raw_pin(tmp_path):
    blob = worker.canonical(fixture(tmp_path))
    changed = tmp_path / "inventory.json"
    changed.write_bytes(blob)
    with pytest.raises(ValueError, match="registered artifact list"):
        worker.read_inventory(changed, worker.digest(blob))


@pytest.mark.parametrize("capped", [False, True])
def test_registration_submits_cpu_and_ram_request_and_limit(monkeypatch, tmp_path, capped):
    worker_sdk_installed = worker._modal is not None
    # The backend environment excludes the Modal SDK. Exercise registration there too.
    monkeypatch.setattr(worker, "ResearchWorker", object, raising=False)

    setattr_chain = ("entrypoint", "run_commands", "env", "add_local_file")
    image = SimpleNamespace()
    for name in setattr_chain:
        setattr(image, name, lambda *args: image)
    fake = SimpleNamespace(Image=SimpleNamespace(from_registry=lambda *_: image))
    monkeypatch.setattr(worker, "_modal", fake)
    monkeypatch.setattr(worker, "version", lambda *_: "1.7.0")
    monkeypatch.setattr(worker, "read_inventory", lambda *_: {})
    monkeypatch.setenv("MODAL_PROFILE", worker.WORKSPACE)
    monkeypatch.setenv("MODAL_ENVIRONMENT", worker.ENVIRONMENT)
    captured = {}

    def register(**kwargs):
        captured.update(kwargs)
        return lambda _: "registered"

    app = SimpleNamespace(cls=register)
    opts = {"limit_worker_resources": True} if capped else {}
    assert worker.register(app, fake, inventory_path=tmp_path, inventory_sha256="a" * 64,
                           expires=int(worker.time.time()) + 5900, **opts) == "registered"
    assert captured["cpu"] == ((2, 2) if capped else 2)
    assert captured["memory"] == ((12288, 12288) if capped else 12288)
    assert captured["gpu"] == "L4" and captured["max_containers"] == 1 and captured["retries"] == 0
    assert captured["timeout"] == worker.REQUEST_TIMEOUT and captured["startup_timeout"] == worker.STARTUP_TIMEOUT
    if worker_sdk_installed:
        from modal._resources import convert_fn_config_to_resources_config

        resources = convert_fn_config_to_resources_config(
            cpu=captured["cpu"], memory=captured["memory"], gpu=captured["gpu"])
        assert resources.milli_cpu == 2000 and resources.milli_cpu_max == (2000 if capped else 0)
        assert resources.memory_mb == 12288 and resources.memory_mb_max == (12288 if capped else 0)
