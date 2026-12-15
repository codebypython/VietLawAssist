"""Private staging gates and optional checks against the actual web package."""
from argparse import Namespace
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from research.v3.unified import modal_stage as stage


@pytest.mark.parametrize("used, balance", [
    ("16.808", "2"), ("0", ".46"), ("-1", "2"), ("NaN", "2"),
    ("0", "Infinity"), ("0", "-20"), ("bogus", "1"),
])
def test_private_lease_denies_unsafe_meter_reports_before_start(used, balance):
    with pytest.raises(ValueError):
        stage.lease_seconds(used, balance)


def test_private_lease_dimensions_fit_reserved_cost():
    seconds = stage.lease_seconds("0.01079260", "1.00")
    assert seconds == 2016
    assert Decimal(seconds) * stage.HOURLY_RESERVATION / 3600 + stage.RESERVE <= 1
    assert stage.lease_seconds("0", "21.01") == stage.MAX_LEASE_SECONDS


def make_contract(tmp_path, monkeypatch):
    package = tmp_path / "stage"
    (package / "webroot").mkdir(parents=True)
    fake_manifest = {"staging": {"modal_profile": stage.WORKSPACE, "modal_environment": stage.ENVIRONMENT}}
    verified = []
    def verify(path, digest):
        verified.append((path, digest))
        return fake_manifest
    monkeypatch.setattr(stage.stage_bundle, "verify", verify)
    deps = [(name, "1.0") for name in ("fastapi", "httpx", "tokenizers", "jinja2", "pydantic",
                                      "uvicorn[standard]", "numpy", "PyYAML")]
    (package / "webroot" / "requirements.txt").write_text(
        "".join(f"{name}=={version}\n" for name, version in deps), encoding="utf8",
    )
    requirements = tmp_path / "linux.txt"
    requirements.write_text("".join(f"{name}=={version} \\\n    --hash=sha256:{'1' * 64}\n"
                                   for name, version in deps), encoding="utf8")
    manifest_sha = "2" * 64
    lock = {
        "schema": "vietlaw-private-stage-v1", "manifest_sha256": manifest_sha,
        "workspace": stage.WORKSPACE, "environment": stage.ENVIRONMENT,
        "volume": "vla-v3-stage-0123456789ab", "volume_id": "vo-abc01234567890",
        "linux_requirements_sha256": stage.sha256(requirements),
        "cpu_image": "python:3.11-slim-bookworm@sha256:" + "3" * 64,
        "runner_sha256": stage.sha256(Path(stage.__file__)),
        "verifier_sha256": stage.sha256(Path(stage.stage_bundle.__file__)),
        "gpu": {"model": stage.GPU_NAME, "revision": stage.GPU_REVISION, "image": stage.GPU_IMAGE,
                "worker_sha256": stage.GPU_WORKER_SHA, "adapter_id": None},
    }
    lock_path = tmp_path / "lock.json"
    lock_path.write_text(json.dumps(lock), encoding="utf8")
    return package, manifest_sha, lock_path, stage.sha256(lock_path), requirements, lock, verified


def test_all_artifacts_are_bound_by_external_hash(tmp_path, monkeypatch):
    package, digest, lock_path, lock_sha, requirements, lock, verified = make_contract(tmp_path, monkeypatch)
    assert stage.contracts(package, digest, lock_path, lock_sha, requirements)[1] == lock
    assert verified == [(package, digest)]
    requirements.write_text("not a lock", encoding="utf8")
    with pytest.raises(ValueError, match="dependency lock hash"):
        stage.contracts(package, digest, lock_path, lock_sha, requirements)
    with pytest.raises(ValueError, match="stage lock hash"):
        stage.contracts(package, digest, lock_path, "0" * 64, requirements)


@pytest.mark.parametrize("updates", [
    {"workspace": "production"},
    {"environment": "main"},
    {"volume": "production-snapshots"},
    {"volume_id": "invalid"},
    {"cpu_image": "python:latest"},
    {"runner_sha256": "d" * 64},
    {"verifier_sha256": "a" * 64},
    {"manifest_sha256": "b" * 64},
])
def test_invalid_lock_cannot_use_production_or_unbound_runtime(tmp_path, monkeypatch, updates):
    package, digest, path, _, requirements, lock, _ = make_contract(tmp_path, monkeypatch)
    path.write_text(json.dumps({**lock, **updates}), encoding="utf8")
    with pytest.raises(ValueError, match="Invalid private stage lock"):
        stage.contracts(package, digest, path, stage.sha256(path), requirements)


@pytest.mark.parametrize("line", [
    "--index-url https://example.invalid/simple", "-r /root/injected.txt", "-e .",
    "fastapi @ https://example.invalid/fastapi.whl",
    "fastapi==1.0", "fastapi==1.0 --hash=md5:abcd",
])
def test_linux_requirements_cannot_supply_urls_pip_flags_or_unhashed_dependencies(line):
    with pytest.raises(ValueError, match="exact package versions"):
        stage._requirements(line, require_hashes=True)


def test_invalid_profile_fails_before_import_or_lookup(tmp_path, monkeypatch):
    package, digest, path, lock_sha, requirements, *_ = make_contract(tmp_path, monkeypatch)
    monkeypatch.setenv("MODAL_PROFILE", "kien1152005")
    monkeypatch.setenv("MODAL_ENVIRONMENT", "main")
    monkeypatch.setitem(sys.modules, "modal", None)
    opts = Namespace(package=package, sha256=digest, lock=path, lock_sha256=lock_sha,
                     linux_requirements=requirements)
    with pytest.raises(ValueError, match="dedicated staging"):
        stage.launch(opts)


def test_cpu_registration_has_no_web_route_and_pins_linux_install(tmp_path, monkeypatch):
    from VietLawAssist_Cloud_V2.deploy import modal_inference

    calls = {}
    class Image:
        def add_local_file(self, *args, **kwargs):
            return self
        def add_local_dir(self, *args):
            calls["packaged"] = args
            return self
        def run_commands(self, *commands):
            calls["commands"] = commands
            return self
        def env(self, values):
            return self
        @classmethod
        def from_registry(cls, image):
            calls["image"] = image
            return cls()

    class FakeApp:
        def function(self, **kwargs):
            calls["settings"] = kwargs
            return lambda fn: fn

    fake_modal = type("Modal", (), {"Image": Image})
    class UnserializableClass:
        def __call__(self):
            pytest.fail("Bind the generator only after app.run has hydrated its handles")
    gpu_class = UnserializableClass()
    monkeypatch.setattr(modal_inference, "register", lambda *args: gpu_class)
    lock = {"cpu_image": "pinned-cpu-image", "linux_requirements_sha256": "1" * 64,
            "gpu": {"worker_sha256": stage.GPU_WORKER_SHA}}
    worker_digest = hashlib.sha256(Path(modal_inference.__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    assert worker_digest == stage.GPU_WORKER_SHA
    mounted = object()
    trial, registered = stage.register_private(
        FakeApp(), fake_modal, tmp_path, tmp_path / "requirements.txt", "2" * 64,
        lock, mounted, int(time.time()) + 500, "0" * 12, 2, 1,
    )
    assert registered is gpu_class
    assert all(cell.cell_contents is not gpu_class for cell in trial.__closure__ or ())
    generate = object()
    def check_exercise(*args, **kwargs):
        assert kwargs["worker"].generate is generate
        assert kwargs["volume"] is mounted
        return {"synthetic_only": True}

    monkeypatch.setitem(sys.modules, "modal_stage", Namespace(exercise=check_exercise))
    assert trial(generate) == {"synthetic_only": True}
    assert calls["settings"]["min_containers"] == 0
    assert calls["settings"]["max_containers"] == 1
    assert calls["settings"]["volumes"] == {stage.MOUNT: mounted}
    assert "sha256sum -c" in calls["commands"][0]
    assert "--require-hashes" in calls["commands"][1]
    assert "python -m pip check" in calls["commands"]



def test_private_rpc_failure_still_stops_the_attached_app(tmp_path, monkeypatch):
    from contextlib import contextmanager
    import importlib.metadata

    package, digest, path, lock_sha, requirements, lock, _ = make_contract(tmp_path, monkeypatch)
    monkeypatch.setenv("MODAL_PROFILE", stage.WORKSPACE)
    monkeypatch.setenv("MODAL_ENVIRONMENT", stage.ENVIRONMENT)
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "1.7.0")
    lifecycle = []

    class Workspace:
        name = stage.WORKSPACE
        billing = Namespace(summary=lambda: Namespace(metered_cost=Decimal("0.01")))

        @classmethod
        def from_context(cls):
            return cls()

        def hydrate(self):
            lifecycle.append("workspace")

    class Volume:
        object_id = lock["volume_id"]

        @classmethod
        def from_name(cls, name, *, environment_name, create_if_missing):
            assert (name, environment_name, create_if_missing) == (lock["volume"], stage.ENVIRONMENT, False)
            return cls()

        def hydrate(self):
            lifecycle.append("volume")

    class App:
        def __init__(self, name, *, include_source):
            assert not include_source
            self.name = name

        @contextmanager
        def run(self, *, detach, interactive, environment_name):
            assert (detach, interactive, environment_name) == (False, False, stage.ENVIRONMENT)
            lifecycle.append("attached")
            try:
                yield
            finally:
                lifecycle.append("disconnected")

        def stop(self):
            lifecycle.append("explicit_stop")

    class LazyMethod:
        ready = False

        def hydrate(self):
            self.ready = True
            return self

    generate = LazyMethod()

    def worker_cls():
        assert lifecycle[-1] == "attached"
        return Namespace(generate=generate)

    def failed_remote(method):
        assert method is generate and method.ready
        lifecycle.append("rpc")
        raise RuntimeError("simulated RPC failure")

    monkeypatch.setitem(sys.modules, "modal", Namespace(Workspace=Workspace, Volume=Volume, App=App))
    monkeypatch.setattr(stage, "register_private", lambda *args: (Namespace(remote=failed_remote), worker_cls))
    out = tmp_path / "trial"
    opts = Namespace(package=package, sha256=digest, lock=path, lock_sha256=lock_sha, out=out,
                     linux_requirements=requirements, credits_left="1", cohort=2, rounds=1)
    with pytest.raises(RuntimeError, match="simulated RPC failure"):
        stage.launch(opts)
    assert lifecycle == ["workspace", "volume", "attached", "rpc", "explicit_stop", "disconnected"]
    teardown = json.loads((out / "teardown.json").read_text(encoding="utf8"))
    assert teardown["explicit_stop_confirmed"] is True
    assert not (out / "result.json").exists()


def test_actual_portal_package_handles_ten_separate_accounts_and_restores(tmp_path):
    package = os.getenv("VLA_STAGE_PACKAGE")
    digest = os.getenv("VLA_STAGE_PACKAGE_SHA256")
    if not package or not digest:
        pytest.skip("Provide an independently pinned real package for the Portal integration exercise")
    output = tmp_path / "stage-result.json"
    result = subprocess.run([
        sys.executable, "-B", "-m", "research.v3.unified.modal_stage",
        "local", "--package", package, "--sha256", digest, "--cohort", "10",
        "--rounds", "5", "--out", str(output),
    ], capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stderr
    report = json.loads(output.read_text(encoding="utf8"))
    assert not report["acceptance_evidence"]
    assert not report["gpu_rpc_enabled"]
    assert report["storage_replay_verified"]
    assert report["accounts"] == 10
    assert len(report["measurements"]) == 50
    assert all(item["status"] == 200 and not item["attempted"] for item in report["measurements"])
