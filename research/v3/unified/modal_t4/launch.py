"""Validate, launch, and retrieve a bounded Modal T4 research job."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import time
import uuid
from decimal import Decimal

from VietLawAssist_Cloud_V2.training.v3.checkpoint import _assert_safe_directory

from . import budget, controller as ctl


def charge(wallet, *, phase, job, reserved, app_id=None, app_name=None, starting=None):
    seconds = job["limit_seconds"] if phase == "before" else int(time.time()) - job["issued_unix"]
    return budget.provider(wallet, phase=phase, purpose=job["phase"], seconds=seconds,
                           cpu=Decimal("2"), memory_mib=12288, reserved=reserved,
                           starting=starting, app_id=app_id, app_name=app_name)


def stop(app, app_id, owner):
    ctl.require(app_id == app.app_id and app.name == "vla-train-" + owner, "Research owner changed")
    for attempt in range(9):
        rows = ctl.modal_p18.find_apps(ctl.modal_p18.list_research_apps(), app.name)
        if len(rows) == 1 and rows[0]["app_id"] == app_id:
            if ctl.modal_p18.is_stopped(rows[0]):
                return rows[0]
            if attempt in (0, 3, 6):
                try:
                    app.stop()
                except Exception as error:
                    print("Stop check", type(error).__name__, flush=True)
        time.sleep(5)
    raise RuntimeError("Verify provider closure before opening another GPU")


def validate(args, owner):
    job = ctl.make_job(args.run_id, args.arm, args.phase, args.seconds, owner, int(time.time()))
    ctl.verify_gates(job, args.prerequisite, args.pin, bundle=args.bundle, wheel_lock=args.wheel_lock)
    output = _assert_safe_directory(args.output_root)
    target = output / args.run_id / f"{args.arm}-{args.phase}"
    ctl.require(not target.exists() and not target.is_symlink(), "This job has evidence already")
    if target.parent.exists() or target.parent.is_symlink():
        _assert_safe_directory(target.parent)
    return job, target


def start(args):
    ctl.check_profile(os.getenv("MODAL_PROFILE"), os.getenv("MODAL_ENVIRONMENT"))
    tag = uuid.uuid4().hex
    job, target = validate(args, tag)
    import modal

    ctl.require(modal.__version__ == ctl.modal_p18.SDK_VERSION, "Unexpected Modal client")
    app, function, volume = ctl.resources(modal, tag, args.seconds, bundle=args.bundle, wheel_lock=args.wheel_lock)
    target.mkdir(parents=True)
    print("Admission", app.name, target, flush=True)
    before = charge(args.wallet, phase="before", job=job, reserved=args.reserved_usd)
    ctl.save(target / "before.json", before)
    ctl.require(before["status"] == "admitted", "Billing refused")
    launcher = dict(
        owner_tag=tag, prerequisite_sha256=args.pin, runner_sha256=ctl.RUNNER_PIN,
        component_pins=ctl.component_pins(), mirror_sha256=ctl.file_sha(ctl.ROOT / "checkpoint_mirror.py"),
        controller_sha256=ctl.file_sha(Path(ctl.__file__)), launch_sha256=ctl.file_sha(Path(__file__)),
        git=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ctl.ROOT, text=True).strip(),
    )
    ctl.save(target / "local.json", launcher)
    job = ctl.make_job(args.run_id, args.arm, args.phase, args.seconds, tag, int(time.time()))
    pin = ctl.save(target / "job.json", job)
    print("Lease", job["issued_unix"], job["deadline_unix"], pin, flush=True)
    app_id = None
    try:
        with modal.enable_output(), app.run(detach=True, environment_name=ctl.ENVIRONMENT):
            app_id = app.app_id
            ctl.save(target / "app.json", dict(app_id=app_id, name=app.name, volume=volume.object_id, owner=tag))
            now = int(time.time())
            ctl.verify_job(job, now)
            ctl.require(now + 300 < min(job["deadline_unix"], job["issued_unix"] + 1800),
                        "Training image readiness deadline passed")
            call = function.spawn(ctl.canonical_json(job), pin, ctl.RUNNER_PIN, launcher["mirror_sha256"], app_id)
            ctl.save(target / "call.json", dict(app_id=app_id, function_call=call.object_id))
            envelope = call.get(timeout=max(1, job["deadline_unix"] - time.time() + 10))
            ctl.save(target / "envelope.json", envelope)
            reply = ctl.resolve_pointer(envelope, volume, job, app_id)
            ctl.save(target / "rpc.json", reply)
            ctl.verify_rpc(reply, job, app_id, ctl.RUNNER_PIN)
            print("Received", len(reply["files"]), "files", flush=True)
    finally:
        app_id = app_id or app.app_id
        if app_id:
            stopped = stop(app, app_id, tag)
            ctl.save(target / "stopped.json", stopped)
            after = charge(args.wallet, phase="after", job=job, reserved=args.reserved_usd,
                           app_id=app_id, app_name=app.name, starting=before)
            ctl.save(target / "after.json", after)
            print("End", after["status"], after["budget"]["metered_cost_usd"], flush=True)
    retrieve(target)


def retrieve(target):
    ctl.check_profile(os.getenv("MODAL_PROFILE"), os.getenv("MODAL_ENVIRONMENT"))
    target = _assert_safe_directory(target)
    after, job, app, reply, local = (
        ctl.read(target / f"{name}.json") for name in ("after", "job", "app", "rpc", "local")
    )
    ctl.verify_job(job, job["issued_unix"])
    ctl.require(target.name == f"{job['arm']}-{job['phase']}" and target.parent.name == job["run_id"]
                and (app["owner"], local["owner_tag"]) == (job["owner_tag"], job["owner_tag"])
                and local["runner_sha256"] == ctl.RUNNER_PIN
                and after["app"]["app_id"] == app["app_id"] and ctl.modal_p18.is_stopped(after["app"])
                and after["status"] == "closed" and after["app"]["description"] == "vla-train-" + job["owner_tag"]
                and (after["workspace"], after["environment"], after["purpose"]) ==
                    (ctl.WORKSPACE, ctl.ENVIRONMENT, job["phase"])
                and Decimal(after["budget"]["billed_cost_usd"]) == 0, "Unresolved provider state")
    ctl.verify_rpc(reply, job, app["app_id"], ctl.RUNNER_PIN)
    before = ctl.read(target / "before.json")
    ctl.require((before["workspace"], before["environment"], before["status"]) ==
                (ctl.WORKSPACE, ctl.ENVIRONMENT, "admitted"), "Unbound admission")
    import modal

    ctl.require(modal.__version__ == ctl.modal_p18.SDK_VERSION, "Unexpected Modal client")
    volume = modal.Volume.from_name(ctl.VOLUME, environment_name=ctl.ENVIRONMENT)
    volume.hydrate()
    ctl.require(volume.object_id == app["volume"], "Different volume")
    task = ctl.attempt_prefix(reply, job, local["component_pins"]) if "component_pins" in local else ""
    prefix = f"{job['owner_tag']}/{task}{job['run_id']}/{target.name}"
    destination = target / "result"
    ctl.download(volume, prefix, destination, reply["files"])
    name = "gpu-probe.json" if job["phase"] == "probe" else "run-receipt.json"
    artifact = ctl.read(destination / name, reply["files"][name])
    ctl.require(artifact["job_sha256"] == ctl.file_sha(target / "job.json") and artifact["provider"] == "modal"
                and artifact["owner_tag"] == job["owner_tag"], "Unbound artifact")
    readback = dict(
        schema="vietlaw-modal-t4-readback/1", provider="modal", workspace=job["workspace"],
        environment=job["environment"], owner_tag=job["owner_tag"], job_sha256=reply["job_sha256"],
        arm=job["arm"], run_id=job["run_id"], app_id=app["app_id"], task_id=reply["task_id"], status="completed",
        run_receipt_sha256=reply["files"][name], observed_unix=int(time.time()), started_unix=artifact["started_unix"],
        finished_unix=artifact["finished_unix"], stopped_unix=after["observed_unix"], provider_state="stopped",
        tasks=0, billed_cost_usd="0", metered_start_usd=before["budget"]["metered_cost_usd"],
        metered_end_usd=after["budget"]["metered_cost_usd"],
    )
    path = target / "readback.json"
    if path.exists() or path.is_symlink():
        previous = ctl.read(path)
        ctl.require(previous == {**readback, "observed_unix": previous["observed_unix"]},
                    "Existing readback differs from the retrieved result")
        pin = ctl.file_sha(path)
    else:
        pin = ctl.save(path, readback)
    print("Readback", pin, "artifact", reply["files"][name], flush=True)
    return pin


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    tasks = cli.add_subparsers(dest="action", required=True)
    for action in ("validate", "launch"):
        parser = tasks.add_parser(action, allow_abbrev=False)
        parser.add_argument("--run-id", required=True)
        parser.add_argument("--phase", choices=("train", "probe"), required=True)
        parser.add_argument("--arm", choices=("C3", "C4"), required=True)
        parser.add_argument("--pin", required=True)
        parser.add_argument("--seconds", type=int, required=True)
        for name in ("bundle", "wheel-lock", "prerequisite", "output-root"):
            parser.add_argument("--" + name, type=Path, required=True)
        if action == "launch":
            parser.add_argument("--wallet", type=Path, required=True)
            parser.add_argument("--reserved-usd", type=budget.dollars, required=True)
    tasks.add_parser("retrieve", allow_abbrev=False).add_argument("--target", type=Path, required=True)
    args = cli.parse_args(argv)
    if args.action == "validate":
        job, target = validate(args, "0" * 32)
        print(f"Offline validation passed for {job['run_id']} at {target}.")
    elif args.action == "launch":
        start(args)
    else:
        retrieve(args.target)


if __name__ == "__main__":
    main()
