"""One bounded P18 D80 run. No HTTP endpoint and no production resources."""
from decimal import Decimal
import json
import os
from pathlib import Path
import time
import uuid
from . import p18_baseline as runner


WORKSPACE = "vietlawassist-research"
ENVIRONMENT = "vla-v3-research"


def validate_workspace(workspace, environment):
    if workspace != WORKSPACE or environment != ENVIRONMENT:
        raise ValueError("Use only the dedicated research account and environment")


def allowance(used, credits_left):
    cost, credits = Decimal(used), Decimal(credits_left)
    cap = Decimal("21.01")
    if (not cost.is_finite() or not credits.is_finite() or cost < 0 or credits < 0
            or cost >= cap * Decimal("0.80")):
        raise ValueError("Spending limit or invalid metering")
    # Reserve 25% of the initial credit for image, scale-down, network and storage.
    seconds = int((min(credits, cap-cost)-Decimal("0.25")) * 3600 / Decimal("1.10"))
    if seconds < 450:
        raise ValueError("Insufficient credit for a bounded cold start")
    return min(2400, seconds)


def execute(home: Path, output: Path, credits_left: str):
    validate_workspace(os.environ.get("MODAL_PROFILE"), os.environ.get("MODAL_ENVIRONMENT"))
    import modal
    from VietLawAssist_Cloud_V2.deploy import modal_inference as gpu
    workspace = modal.Workspace.from_context()
    workspace.hydrate()
    validate_workspace(workspace.name, ENVIRONMENT)
    cost = workspace.billing.summary().metered_cost
    seconds = allowance(cost, credits_left)
    d80 = home / "unified/dev/d80.jsonl"
    sha = runner.read_json(d80.with_name("report.json"))["d80_sha256"]
    cases = runner.read_d80(d80, sha)
    package = home / "rebuilt-v18"
    runner.verified_files(package)
    raw = runner.git_blob(runner.ROOT, runner.P18, runner.WORKER)
    if Path(gpu.__file__).read_bytes().replace(b"\r\n", b"\n") != raw:
        raise ValueError("P18 source is not pinned")
    pin = runner.worker_profile(raw)
    output.mkdir(parents=True, exist_ok=False)
    name = "vietlaw-p18-research-" + uuid.uuid4().hex[:10]
    app = modal.App(name, include_source=False)
    expires = int(time.time()) + seconds
    gpu.register(app, modal, expires)
    receipt = {"app": name, "workspace": workspace.name, "environment": ENVIRONMENT,
               "credits_at_check": credits_left, "metered_start": str(cost),
               "expires_at_unix": expires, "seconds": seconds, "worker": pin}
    runner.write_json(output / "reservation.json", receipt)
    deployed = False
    try:
        print("Building private image", name, flush=True)
        with modal.enable_output():
            app.deploy(environment_name=ENVIRONMENT)
        deployed = True
        worker = modal.Cls.from_name(name, "VietLawInferenceWorker", environment_name=ENVIRONMENT, version=1)
        worker.hydrate()
        live = dict(profile=WORKSPACE, environment=ENVIRONMENT, app=name, class_id=worker.object_id,
                    deployment_version=1, worker_source_sha256=pin["source_sha256"],
                    model_revision=pin["revision"], expires_at_unix=expires,
                    remaining_seconds=expires-int(time.time()))
        runner.write_json(output / "binding.json", live)
        binding = runner.live_binding(output / "binding.json")
        print("Dispatching", len(cases), "cases", flush=True)
        report = runner.run(package, output / "results", cases, d80_pin=sha, live=binding)
        print(report["status_counts"], report["rpc_completed"], flush=True)
        if not report["real_model_rpc_observed"] or report["recorded_cases"] != 80:
            raise RuntimeError("No complete live measurement")
    finally:
        if deployed:
            app.stop()
        runner.write_json(output / "close.json", {
            "deployed_then_stopped": deployed, "time_unix": int(time.time()),
            "metered_at_close_subject_to_lag": str(workspace.billing.summary().metered_cost),
        })


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--home", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--credits-left", required=True)
    args = p.parse_args()
    execute(args.home, args.out, args.credits_left)
