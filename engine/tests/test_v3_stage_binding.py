"""Prove the observed base-AWQ run cannot claim a different runtime digest."""
import hashlib
from pathlib import Path

import pytest

from research.v3.unified import stage_binding as binding
from research.v3.unified import stage_observer as observer
from research.v3.unified import stage_retention as retention

MANIFEST, LOCK, RETENTION = "1" * 64, "2" * 64, "3" * 64


@pytest.fixture
def args(monkeypatch, tmp_path):
    files = {name: {"sha256": str(n) * 64, "bytes": 1}
             for n, name in enumerate(binding.DECODING_FILES, 4)}
    worker = tmp_path / "webroot" / binding.stage.GPU_WORKER
    worker.parent.mkdir(parents=True)
    worker.write_bytes((Path(__file__).resolve().parents[2] / binding.stage.GPU_WORKER).read_bytes())
    files[binding.stage.GPU_WORKER] = {"sha256": binding.stage.sha256(worker), "bytes": worker.stat().st_size}
    lock = {
        "linux_requirements_sha256": "9" * 64,
        "gpu": dict(model=binding.stage.GPU_NAME, revision=binding.stage.GPU_REVISION,
                    image=binding.stage.GPU_IMAGE, worker_sha256=binding.stage.GPU_WORKER_SHA, adapter_id=None),
    }
    monkeypatch.setattr(binding.stage, "contracts", lambda *pos: ({"files": files}, lock))
    monkeypatch.setattr(retention, "selected_window", lambda *pos: 120)
    options = dict(package=tmp_path, manifest_sha256=MANIFEST, lock=tmp_path / "lock.json",
                   lock_sha256=LOCK, requirements=tmp_path / "linux.txt", retention=tmp_path / "retention.json",
                   retention_sha256=RETENTION)
    return options, lock, files


def test_packaged_worker_cannot_differ_from_locked_content(args, tmp_path):
    inputs, _, files = args
    worker = tmp_path / "webroot" / binding.stage.GPU_WORKER
    worker.write_bytes(worker.read_bytes() + b"\n# worker changed\n")
    files[binding.stage.GPU_WORKER] = {"sha256": binding.stage.sha256(worker), "bytes": worker.stat().st_size}
    path = tmp_path / "binding.json"
    with pytest.raises(ValueError, match="packaged and locked AWQ worker sources differ"):
        binding.prepare(path, **inputs)
    assert not path.exists()


def test_digest_is_of_the_canonical_runtime_bytes(args, tmp_path):
    inputs, _, _ = args
    path = tmp_path / "binding.json"
    digest = binding.prepare(path, **inputs)
    data, verified_linux = binding.verify(path, digest, **inputs)
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert data["arm"] == "C2" and data["precision"] == "awq" and data["worker"]["adapter_id"] is None
    assert data["scaledown_seconds"] == 120 and data["retention_sha256"] == RETENTION
    assert data["decoding"]["max_tokens"] == 2048
    assert verified_linux["gpu"]["revision"] == binding.stage.GPU_REVISION
    with pytest.raises(ValueError):
        binding.verify(path, "f" * 64, **inputs)
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError):
        binding.verify(path, hashlib.sha256(path.read_bytes()).hexdigest(), **inputs)


@pytest.mark.parametrize("change", ["adapter", "model", "worker", "manifest", "linux", "retention", "decoding"])
def test_relabeling_or_switching_bound_inputs_is_rejected(args, tmp_path, change):
    inputs, lock, files = args
    path = tmp_path / "binding.json"
    digest = binding.prepare(path, **inputs)
    if change == "adapter":
        lock["gpu"]["adapter_id"] = "c" * 64
    elif change == "model":
        lock["gpu"]["model"] = "Qwen/Qwen2.5-7B-Instruct"
    elif change == "worker":
        lock["gpu"]["worker_sha256"] = "c" * 64
    elif change == "manifest":
        inputs["manifest_sha256"] = "c" * 64
    elif change == "linux":
        lock["linux_requirements_sha256"] = "c" * 64
    elif change == "retention":
        inputs["retention_sha256"] = "c" * 64
    else:
        files[binding.DECODING_FILES[0]]["sha256"] = "c" * 64
    with pytest.raises(ValueError):
        binding.verify(path, digest, **inputs)


def test_observer_checks_new_binding_before_opening_a_provider_app(monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setenv("MODAL_PROFILE", observer.stage.WORKSPACE)
    monkeypatch.setenv("MODAL_ENVIRONMENT", observer.stage.ENVIRONMENT)

    def denied(*pos, **kw):
        raise ValueError("wrong runtime binding")

    monkeypatch.setattr(binding, "verify", denied)
    args = SimpleNamespace(package=tmp_path, sha256=MANIFEST, lock=tmp_path / "lock.json", lock_sha256=LOCK,
                           linux_requirements=tmp_path / "requirements.txt", out=tmp_path / "out",
                           retention=tmp_path / "retention.json", retention_sha256=RETENTION,
                           runtime_binding=tmp_path / "runtime.json", runtime_sha256="f" * 64, part="pairs-1")
    with pytest.raises(ValueError, match="wrong runtime binding"):
        observer.launch(args)
    assert not args.out.exists()


@pytest.mark.parametrize("window", (10, 60, 120))
def test_verified_worker_registers_only_the_bound_window(args, tmp_path, monkeypatch, window):
    from VietLawAssist_Cloud_V2.deploy import modal_inference as gpu

    inputs, _, _ = args
    monkeypatch.setattr(retention, "selected_window", lambda *pos: window)
    path = tmp_path / "runtime.json"
    pin = binding.prepare(path, **inputs)
    calls = []
    def register(*pos, **kw):
        calls.append((pos, kw))
        return "registered"
    monkeypatch.setattr(gpu, "register", register)
    assert binding.register_verified_worker("app", "sdk", "on_demand", path, pin, **inputs) == "registered"
    assert calls == [(("app", "sdk", "on_demand"), {"scaledown_seconds": window})]
    monkeypatch.setattr(retention, "selected_window", lambda *pos: 10 if window != 10 else 120)
    with pytest.raises(ValueError, match="Runtime binding"):
        binding.register_verified_worker("app", "sdk", "on_demand", path, pin, **inputs)
    assert len(calls) == 1


@pytest.mark.parametrize("attribute", ("MODEL", "MODEL_REVISION", "VLLM_IMAGE", "__file__"))
def test_verified_worker_rejects_different_local_source_or_model(args, tmp_path, monkeypatch, attribute):
    from VietLawAssist_Cloud_V2.deploy import modal_inference as gpu

    inputs, _, _ = args
    path = tmp_path / "runtime.json"
    pin = binding.prepare(path, **inputs)
    monkeypatch.setattr(gpu, attribute, str(path))
    with pytest.raises(ValueError, match="Local AWQ worker"):
        binding.register_verified_worker(None, None, "on_demand", path, pin, **inputs)
