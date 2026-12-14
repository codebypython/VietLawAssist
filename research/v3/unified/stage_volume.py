"""Short, private CPU-only storage rehearsal for the frozen 005 synthetic snapshot."""
from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from uuid import uuid4
from zipfile import ZipFile, ZipInfo

WS, ENV = "vietlawassist-research", "vla-v3-staging"
SYNTHETIC = "3a76c0dc02ba4bc1c3b342335984e0722c459ce33c19984b05836a9f50aa7d8f"
LINUX = "86342dbf5c0e4dd79853dc8aed944a745bc0d92b0b84358c8d7523e8af4c61c8"
MANIFEST = "d532a2d49528e66157dfe78933fd8bc6aade2fbe2dbe313e9cba34e790ce677e"
LOCK = "8f773681722f913a4de12c4ddabd11110b0cf24e87fc81edfb589abdc16a6106"


def check_scope(workspace, environment, cost):
    try:
        amount = Decimal(str(cost))
    except InvalidOperation:
        raise ValueError("unknown cost") from None
    if ((workspace, environment) != (WS, ENV) or not amount.is_finite()
            or not 0 <= amount < Decimal("16.808")):
        raise ValueError("invalid staging scope or research budget")
    return amount


def checksum(path):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 65536:
        raise ValueError("expected a small, pinned synthetic archive")
    return sha256(path.read_bytes()).hexdigest()


def linux_archive(source, destination):
    """Freeze Unix writer metadata before transport, with independent hashes on both sides."""
    if checksum(source) != SYNTHETIC:
        raise ValueError("original Windows fixture required")
    with ZipFile(source) as original, ZipFile(destination, "x") as copy:
        for name in sorted(original.namelist()):
            item = ZipInfo(name)
            item.create_system = 3
            copy.writestr(item, original.read(name))
    if checksum(destination) != LINUX:
        raise ValueError("Linux fixture mismatch")
    return destination


async def cycle(directory, volume, role, source, storage):
    expected = checksum(source)
    if role not in ("writer", "reader") or expected not in (SYNTHETIC, LINUX):
        raise ValueError("synthetic backup required")
    store = storage(directory, volume)
    if role == "writer":
        if store.path.exists() or store.path.is_symlink():
            raise ValueError("refuse to overwrite a previous generation")
        await store.restore_backup(source)
    if checksum(store.path) != expected:
        raise ValueError("unexpected mounted generation")
    with TemporaryDirectory() as work:
        copy = Path(work) / "readback.zip"
        await store.write_backup(copy)
        if checksum(copy) != expected:
            raise ValueError("round-trip SHA mismatch")
    return expected


def crosscheck(writer, reader):
    for record, role in ((writer, "writer"), (reader, "reader")):
        if record["role"] != role or record["sha256"] != LINUX or not record["task"]:
            raise ValueError("incomplete storage receipt")
    if writer["task"] == reader["task"]:
        raise ValueError("independent mount required")


def bind(modal, app, volume, lock, package, archive, nonce, deadline):
    image = modal.Image.from_registry(lock["cpu_image"])
    for name in ("volume_snapshots.py", "pilot_accounts.py"):
        local = package / "webroot/VietLawAssist_Cloud_V2/deploy" / name
        image = image.add_local_file(local, "/root/store005/" + name)
    image = (image.add_local_file(Path(__file__), "/root/drill005.py")
             .add_local_file(archive, "/opt/synthetic-005.zip"))

    @app.function(image=image, serialized=True, name="verify_volume_005",
                  volumes={"/mnt/volume": volume}, single_use_containers=True, cpu=0.5, memory=512,
                  timeout=45, startup_timeout=90, min_containers=0, max_containers=1,
                  buffer_containers=0, retries=0)
    async def operation(role):
        import os
        import time
        from pathlib import Path
        from drill005 import cycle
        from store005.volume_snapshots import VolumeSnapshots
        if time.time() + 45 > deadline:
            raise TimeoutError("mount rehearsal expired")
        task = os.environ["MODAL_TASK_ID"]
        await volume.reload.aio()
        digest = await cycle(Path("/mnt/volume") / "storage-drill" / nonce, volume, role,
                             Path("/opt/synthetic-005.zip"), VolumeSnapshots)
        return dict(task=task, role=role, sha256=digest)

    return operation


def launch(home, output):
    from . import modal_stage as stage
    import modal
    check_scope(os.getenv("MODAL_PROFILE"), os.getenv("MODAL_ENVIRONMENT"), 0)
    if modal.__version__ != "1.7.0":
        raise ValueError("expected Modal SDK 1.7.0")
    package = home / "stage-v3-final-005"
    linux = home / "stage-linux"
    _, lock = stage.contracts(package, MANIFEST, linux / "stage-v3-final-005.lock.json", LOCK,
                              linux / "requirements-linux-amd64-py311-selected.txt")
    source = home / "restore-cloud-005/restore-001/latest-synthetic-snapshots.zip"
    if checksum(source) != SYNTHETIC:
        raise ValueError("unexpected archived bytes")
    workspace = modal.Workspace.from_context()
    workspace.hydrate()
    if workspace.name != WS:
        raise ValueError("wrong workspace")
    def cost():
        return str(check_scope(workspace.name, ENV, workspace.billing.summary().metered_cost))
    start_cost = cost()
    volume = modal.Volume.from_name(lock["volume"], environment_name=ENV, create_if_missing=False)
    volume.hydrate()
    if volume.object_id != lock["volume_id"]:
        raise ValueError("staging volume mismatch")
    output.mkdir(parents=True, exist_ok=False)
    source = linux_archive(source, output / "synthetic-linux.zip")
    nonce = uuid4().hex
    app = modal.App("vietlaw-volume-005-" + nonce[:12], include_source=False)
    deadline = int(time.time()) + 300
    op = bind(modal, app, volume, lock, package, source, nonce, deadline)
    events = dict(original_sha256=SYNTHETIC, linux_sha256=LINUX, workspace=WS, environment=ENV, volume_id=volume.object_id, namespace=nonce,
                  metered_before=start_cost, deadline=deadline, lock=LOCK, manifest=MANIFEST,
                  synthetic_only=True, gpu=False, public_rto_verified=False, acceptance_evidence=False,
                  runner=stage.sha256(Path(__file__)), stopped=False, verified=False)
    stage.record(output / "reservation.json", events)
    try:
        with app.run(detach=False, interactive=False, environment_name=ENV):
            events["app_id"] = app.app_id
            try:
                for role in ("writer", "reader"):
                    cost()
                    if time.time() + 45 > deadline:
                        raise TimeoutError("insufficient time")
                    events[role] = op.remote(role)
                    stage.record(output / (role + ".json"), events[role])
                crosscheck(events["writer"], events["reader"])
                events["verified"] = True
            finally:
                app.stop()
                events["stopped"] = True
    finally:
        try:
            events["metered_end_subject_to_lag"] = cost()
        finally:
            events["closed_at"] = int(time.time())
            stage.record(output / "outcome.json", events)
    print(stage.sha256(output / "outcome.json"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    launch(args.home, args.output)
