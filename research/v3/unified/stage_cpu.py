"""Exercise the pinned web image and authentication on private CPU-only Modal RPC."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import time
from uuid import uuid4

from . import modal_stage as stage
from .stage_volume import LOCK, MANIFEST, check_scope


def verify(result):
    if (result["manifest_sha256"] != MANIFEST or result["accounts"] != 10 or result["rounds"] != 5
            or result["synthetic_only"] is not True or result["storage_replay_verified"] is not True
            or result["gpu_rpc_enabled"] is not False or result["acceptance_evidence"] is not False):
        raise ValueError("expected the synthetic 005 CPU exercise")
    rows = result["measurements"]
    if len(rows) != 50 or any(r["status"] != 200 or r.get("attempted") is not False
                              or r.get("authored") is not False for r in rows):
        raise ValueError("incomplete or unexpected CPU response")
    return {"completed": len(rows), "history_reopened": True, "accounts": 10,
            "synthetic_only": True, "gpu": False, "acceptance_evidence": False}


def register(app, modal, package, requirements, lock, expires):
    """Use the exact dependencies and webroot of the private staging app without registering a GPU."""
    digest = lock["linux_requirements_sha256"]
    package_path, tools = stage.REMOTE_PACKAGE, stage.REMOTE_TOOLS
    image = (
        modal.Image.from_registry(lock["cpu_image"])
        .add_local_file(requirements, "/opt/vla-stage/linux-requirements.txt", copy=True)
        .run_commands(f"printf '%s  %s\\n' {digest} /opt/vla-stage/linux-requirements.txt | sha256sum -c -",
                      "python -m pip install --disable-pip-version-check --require-hashes "
                      "--only-binary=:all: --index-url https://pypi.org/simple "
                      "-r /opt/vla-stage/linux-requirements.txt", "python -m pip check")
        .env({"PYTHONPATH": f"{package_path}/webroot:{tools}", "PYTHONDONTWRITEBYTECODE": "1"})
        .add_local_file(Path(stage.__file__), f"{tools}/modal_stage.py")
        .add_local_file(Path(stage.stage_bundle.__file__), f"{tools}/stage_bundle.py")
        .add_local_dir(package, package_path)
    )
    pin = MANIFEST

    @app.function(name="web_005_smoke", image=image, serialized=True, include_source=False,
                  cpu=1, memory=2048, min_containers=0, max_containers=1, single_use_containers=True,
                  buffer_containers=0, retries=0, timeout=160, startup_timeout=90)
    def exercise():
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import modal_stage
        with TemporaryDirectory() as scratch:
            return modal_stage.exercise(Path(package_path), pin, Path(scratch) / "synthetic", expires,
                                        cohort=10, rounds=5)
    return exercise


def launch(home, output):
    import modal
    check_scope(os.getenv("MODAL_PROFILE"), os.getenv("MODAL_ENVIRONMENT"), 0)
    if modal.__version__ != "1.7.0":
        raise ValueError("use Modal 1.7.0")
    package = home / "stage-v3-final-005"
    linux = home / "stage-linux"
    requirements = linux / "requirements-linux-amd64-py311-selected.txt"
    _, lock = stage.contracts(package, MANIFEST, linux / "stage-v3-final-005.lock.json", LOCK, requirements)
    workspace = modal.Workspace.from_context()
    workspace.hydrate()
    if workspace.name != stage.WORKSPACE:
        raise ValueError("wrong workspace")

    def cost():
        return str(check_scope(workspace.name, stage.ENVIRONMENT, workspace.billing.summary().metered_cost))

    before = cost()
    output.mkdir(parents=True, exist_ok=False)
    app = modal.App("vietlaw-portal-cpu-" + uuid4().hex[:12], include_source=False)
    expires = int(time.time()) + 360
    rpc = register(app, modal, package, requirements, lock, expires)
    receipt = dict(workspace=workspace.name, environment=stage.ENVIRONMENT, metered_before=before,
                   name=app.name, runner=stage.sha256(Path(__file__)), manifest=MANIFEST, lock=LOCK,
                   deadline=expires, entered=False, stopped=False, detach=False, verified=False)
    stage.record(output / "reservation.json", receipt)
    try:
        with modal.enable_output(), app.run(detach=False, interactive=False, environment_name=stage.ENVIRONMENT):
            receipt.update(entered=True, app_id=app.app_id)
            try:
                cost()
                if expires - time.time() < 90:
                    raise TimeoutError("not enough time for the portal")
                result = rpc.remote()
                stage.record(output / "portal.json", result)
                receipt.update(verify(result), verified=True, portal_sha256=stage.sha256(output / "portal.json"))
            finally:
                app.stop()
                receipt.update(stopped=True)
    finally:
        try:
            receipt.update(metered_after_subject_to_lag=cost())
        finally:
            receipt.update(closed_at=int(time.time()))
            stage.record(output / "outcome.json", receipt)
    print(stage.sha256(output / "outcome.json"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    launch(options.home, options.output)
