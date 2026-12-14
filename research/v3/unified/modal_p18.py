"""Measure the pinned P18 on a dedicated research deployment with a bounded lease."""
import asyncio
from decimal import Decimal, InvalidOperation
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

from . import p18_baseline as runner


WORKSPACE = runner.RESEARCH_WORKSPACE
ENVIRONMENT = runner.RESEARCH_ENVIRONMENT
CAP_USD = Decimal("21.01")
STOP_USD = CAP_USD * Decimal("0.80")
OWNER_TAG = "vietlaw-p18-run"
CLEANUP_SECONDS = 60
SDK_VERSION = "1.7.0"
_APP_ID = re.compile(r"ap-[A-Za-z0-9]{10,64}\Z")


def validate_workspace(workspace, environment):
    if workspace != WORKSPACE or environment != ENVIRONMENT:
        raise ValueError("Use only the dedicated research account and environment")


def usd(value):
    try:
        result = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Invalid USD amount") from None
    if not result.is_finite() or result < 0:
        raise ValueError("Invalid USD amount")
    return result


def allowance(used, credits_left):
    cost, credits = usd(used), usd(credits_left)
    if cost >= STOP_USD:
        raise ValueError("Spending stop threshold reached for research")
    # Reserve $0.25 for image, scale-down, network and storage.
    seconds = int((min(credits, CAP_USD - cost) - Decimal("0.25")) * 3600 / Decimal("1.10"))
    if seconds < 450:
        raise ValueError("Insufficient credit for a bounded cold start")
    return min(2400, seconds)


def list_research_apps():
    command = [sys.executable, "-B", "-m", "modal", "app", "list", "--profile", WORKSPACE,
               "--env", ENVIRONMENT, "--json", "--limit", "0"]
    process = subprocess.run(command, capture_output=True, timeout=8)
    if process.returncode or len(process.stdout) > 5_000_000:
        raise RuntimeError("Failed to read the research app inventory")
    records = json.loads(process.stdout)
    fields = {"app_id", "description", "state", "tasks"}
    if (not isinstance(records, list) or any(
            not isinstance(row, dict) or not fields <= row.keys() for row in records)):
        raise ValueError("Invalid research app inventory")
    return records


def find_apps(records, name):
    return [row for row in records if row["description"] == name]


def is_stopped(row):
    return row["state"] == "stopped" and str(row["tasks"]) == "0"


async def stop_owned(modal, apps, name, owner, *, expected_id):
    """Recover an app by scoped inventory and allocation tag, including failed deploys."""
    status = {"app_id": None, "stop_confirmed": False, "stop_status": "not_observed"}
    for _ in range(3):
        matching = find_apps(await apps(), name)
        if matching:
            break
        await asyncio.sleep(1)
    else:
        return status
    if len(matching) != 1:
        return {**status, "stop_status": "ambiguous_app"}
    item = matching[0]
    app_id = item["app_id"]
    if (not isinstance(app_id, str) or not _APP_ID.fullmatch(app_id)
            or (expected_id is not None and app_id != expected_id)):
        return {**status, "stop_status": "identity_unconfirmed"}

    remote = await modal.App.lookup.aio(app_id, environment_name=ENVIRONMENT, create_if_missing=False)
    if remote.app_id != app_id or (await remote.get_tags.aio()).get(OWNER_TAG) != owner:
        return {**status, "stop_status": "ownership_unconfirmed"}
    status["app_id"] = app_id
    if not is_stopped(item):
        try:
            await remote.stop.aio()
        except Exception:
            # A lost stop response can follow a successful provider stop.
            pass
    for _ in range(3):
        matching = find_apps(await apps(), name)
        if len(matching) == 1 and matching[0]["app_id"] == app_id and is_stopped(matching[0]):
            return {**status, "stop_confirmed": True, "stop_status": "stopped"}
        await asyncio.sleep(1)
    return {**status, "stop_status": "stop_unconfirmed"}


async def measure(modal, app, apps, billing, name, owner, output, expires, cost, body):
    attempted = deployed = False
    failure = None
    stop = {"app_id": None, "stop_confirmed": False, "stop_status": "deploy_not_attempted"}
    closing_cost = delta = None
    billing_status = "read_failed"
    try:
        available = expires - time.time() - CLEANUP_SECONDS
        if available < runner.BUDGET_RESERVE_SECONDS:
            failure = "lease_exhausted"
        else:
            async with asyncio.timeout(available):
                attempted = True
                await app.deploy.aio(environment_name=ENVIRONMENT)
                deployed = True
                await body()
    except TimeoutError:
        failure = "lease_exhausted"
    except Exception as error:
        if not deployed and "Please add a payment method to use L4 GPU functions" in str(error):
            failure = "payment_method_required"
        else:
            failure = "measurement_failed" if deployed else "deploy_failed"
    finally:
        if attempted:
            try:
                async with asyncio.timeout(42):
                    stop = await stop_owned(modal, apps, name, owner, expected_id=app.app_id)
            except Exception:
                stop["stop_status"] = "provider_check_failed"
        try:
            async with asyncio.timeout(12):
                closing_cost = usd(await billing())
            if closing_cost < cost:
                billing_status = "metered_decreased"
            else:
                billing_status = "review_required" if closing_cost >= STOP_USD else "recorded"
                delta = closing_cost - cost
        except Exception:
            pass
        runner.write_json(output / "close.json", {
            "app": name, "workspace": WORKSPACE, "environment": ENVIRONMENT, "owner_tag": owner,
            "time_unix": int(time.time()), "failure": failure,
            "deploy_attempted": attempted, "deploy_completed": deployed,
            "deployed_then_stopped": deployed and stop["stop_confirmed"], **stop,
            "metered_start": str(cost),
            "metered_at_close_subject_to_lag": str(closing_cost) if closing_cost is not None else None,
            "metered_delta_subject_to_lag": str(delta) if delta is not None else None,
            "billing_status": billing_status,
            "operator_check_required": (attempted and not stop["stop_confirmed"]) or billing_status != "recorded",
        })
    if failure:
        raise RuntimeError(f"P18 {failure}. See close.json.") from None
    if not stop["stop_confirmed"] or billing_status != "recorded":
        raise RuntimeError("P18 provider state or budget requires review. See close.json.")


async def _execute(home, output, credits_left):
    validate_workspace(os.environ.get("MODAL_PROFILE"), os.environ.get("MODAL_ENVIRONMENT"))
    import modal
    from VietLawAssist_Cloud_V2.deploy import modal_inference as gpu

    if version("modal") != SDK_VERSION:
        raise ValueError(f"Use Modal SDK {SDK_VERSION}")
    d80 = home / "unified/dev/d80.jsonl"
    sha = runner.read_json(d80.with_name("report.json"))["d80_sha256"]
    cases = runner.read_d80(d80, sha)
    package = home / "rebuilt-v18"
    runner.verified_files(package)
    raw = runner.git_blob(runner.ROOT, runner.P18, runner.WORKER)
    if Path(gpu.__file__).read_bytes().replace(b"\r\n", b"\n") != raw:
        raise ValueError("P18 source is not pinned")
    pin = runner.worker_profile(raw)

    workspace = modal.Workspace.from_context()

    async def billing():
        return (await workspace.billing.summary.aio()).metered_cost

    async def apps():
        return await asyncio.to_thread(list_research_apps)

    async with asyncio.timeout(25):
        await workspace.hydrate.aio()
        validate_workspace(workspace.name, ENVIRONMENT)
        owner = uuid.uuid4().hex
        name = "vietlaw-p18-research-" + owner
        if find_apps(await apps(), name):
            raise RuntimeError("Research app name already exists")
        cost = usd(await billing())
    seconds = allowance(cost, credits_left)

    output.mkdir(parents=True, exist_ok=False)
    app = modal.App(name, include_source=False, tags={OWNER_TAG: owner})
    expires = int(time.time()) + seconds
    gpu.register(app, modal, expires)
    receipt = {"app": name, "workspace": workspace.name, "environment": ENVIRONMENT, "owner_tag": owner,
               "credits_at_check": credits_left, "metered_start": str(cost), "reserved_close_seconds": CLEANUP_SECONDS,
               "expires_at_unix": expires, "seconds": seconds, "worker": pin, "sdk_version": SDK_VERSION}
    runner.write_json(output / "reservation.json", receipt)

    async def body():
        worker = modal.Cls.from_name(name, "VietLawInferenceWorker", environment_name=ENVIRONMENT, version=1)
        await worker.hydrate.aio()
        live = dict(profile=WORKSPACE, environment=ENVIRONMENT, app=name, class_id=worker.object_id,
                    deployment_version=1, worker_source_sha256=pin["source_sha256"],
                    model_revision=pin["revision"], expires_at_unix=expires,
                    remaining_seconds=expires-int(time.time())-CLEANUP_SECONDS-1)
        runner.write_json(output / "binding.json", live)
        binding = runner.live_binding(output / "binding.json")
        print("Dispatching", len(cases), "cases", flush=True)
        report = await asyncio.to_thread(runner.run, package, output / "results", cases, d80_pin=sha, live=binding)
        print(report["status_counts"], report["rpc_completed"], flush=True)
        if not report["acceptance_evidence"]:
            raise RuntimeError("No complete live measurement")

    print("Building private image", name, flush=True)
    await measure(modal, app, apps, billing, name, owner, output, expires, cost, body)


def execute(home: Path, output: Path, credits_left: str):
    return asyncio.run(_execute(home, output, credits_left))


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--home", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--credits-left", required=True)
    args = p.parse_args()
    try:
        execute(args.home, args.out, args.credits_left)
    except Exception:
        # Details in reservation and close receipts are restricted to defined fields.
        if (args.out / "close.json").is_file():
            raise SystemExit("P18 run stopped. Check close.json for the outcome.") from None
        raise SystemExit("P18 preflight failed. Check the dedicated workspace, current credits, and local pins.") from None
