"""Verify sequential T4 training receipts before handing two shortlists to D80.

No provider calls. An offline closure does not replace admission against live billing.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_CEILING
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from . import dev_adapter as dev, dev_modal_adapter as modal
from VietLawAssist_Cloud_V2.training.v3.checkpoint import canonical_json, _assert_safe_directory


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _usd(value):
    try:
        amount = Decimal(value)
    except (TypeError, ValueError, InvalidOperation) as exc:
        raise ValueError("Invalid Modal amount") from exc
    _require(isinstance(value, str) and amount.is_finite() and 0 <= amount <= 30, "Invalid Modal amount")
    return amount


def pins(log):
    """Use the local controller output, not the downloaded checkpoint, as the external pin."""
    leases = re.findall(r"^Lease \d+ \d+ ([a-f0-9]{64})\r?$", log, re.MULTILINE)
    results = re.findall(r"^Readback ([a-f0-9]{64}) artifact ([a-f0-9]{64})\r?$", log, re.MULTILINE)
    _require(len(leases) == len(results) == 1, "Missing or ambiguous controller records")
    return leases[0], *results[0]


def closed_reserve(*, after, readback, rpc, expected_app):
    """Reconcile RPC, provider observation and a separately verified readback."""
    app = after["app"]
    _require(
        after["schema"] == "vietlaw-modal-t4-funding/1"
        and (after["phase"], after["purpose"], after["status"]) == ("after", "train", "closed")
        and after["workspace"] == readback["workspace"] == modal.WORKSPACE
        and after["environment"] == readback["environment"] == modal.ENVIRONMENT
        and after["review"] == [] and type(after["active_apps"]) is int and after["active_apps"] == 0
        and app["app_id"] == expected_app == readback["app_id"] == rpc["app_id"]
        and app["description"] == "vla-train-" + readback["owner_tag"]
        and app["state"] == readback["provider_state"] == "stopped"
        and type(app["tasks"]) is int and app["tasks"] == readback["tasks"] == 0
        and after["observed_unix"] == readback["stopped_unix"],
        "Modal app closure is missing or inconsistent",
    )
    _require(
        rpc["success"] is True and type(rpc["exit_code"]) is int and rpc["exit_code"] == 0
        and all(rpc[k] == readback[k] for k in ("task_id", "job_sha256", "owner_tag"))
        and rpc["files"].get("run-receipt.json") == readback["run_receipt_sha256"],
        "Modal RPC does not match the readback",
    )
    budget = {k: _usd(after["budget"][k + "_usd"]) for k in (
        "metered_cost", "applied_credits", "billed_cost", "effective_spend", "hard_cap", "new_start_brake",
        "next_d80", "unmetered_reserve", "outstanding_reservation",
    )}
    carry = budget["outstanding_reservation"] + budget["unmetered_reserve"]
    cost = max(budget["metered_cost"], budget["applied_credits"]) + carry
    _require(
        _usd(readback["metered_start_usd"]) <= _usd(readback["metered_end_usd"]) == budget["metered_cost"]
        and budget["billed_cost"] == 0 and budget["hard_cap"] == modal.MAX_METERED_USD
        and budget["next_d80"] == Decimal("2.45") and budget["new_start_brake"] == modal.STOP_NEW_USD
        and abs(cost - budget["effective_spend"]) <= Decimal("1e-20") and cost < modal.STOP_NEW_USD,
        "Reconcile research budget before proceeding",
    )
    return carry.quantize(Decimal("0.000001"), rounding=ROUND_CEILING)


def check_sequence(first, second, *, stopped_unix):
    _require(
        (first["arm"], second["arm"]) == ("C3", "C4")
        and first["phase"] == second["phase"] == "train"
        and first["owner_tag"] != second["owner_tag"]
        and first["issued_unix"] < stopped_unix <= second["issued_unix"]
        and all(first[k] == second[k] for k in (
            "run_id", "bundle_sha256", "source_sha256", "lock_sha256", "seed", "workspace", "environment"
        )),
        "C3 and C4 must be independent, sequential jobs with matching training inputs",
    )


def export_shortlist(*, directory: Path, log: Path, bundle: Path, output: Path, arm: str, run_id: str,
                     app_id: str, expected_job_pin: str):
    """Stage both registered checkpoints atomically. Never select a winner using validation alone."""
    directory = _assert_safe_directory(directory)
    job_pin, readback_pin, result_pin = pins(log.read_text(encoding="utf8"))
    _require(job_pin == expected_job_pin, "Different job than the registered launch")
    scope = dict(run_id=run_id, arm=arm, seed=modal.SEED, bundle_pin=modal.BUNDLE_SHA256)
    job = modal.read_job(dev._pinned_json(directory / "job.json", job_pin, "job"), **scope)
    proof = modal.read_operator(dev._pinned_json(directory / "readback.json", readback_pin, "readback"), job, job_pin)
    _require(proof["run_receipt_sha256"] == result_pin, "Controller exported a different training receipt")
    rpc = json.loads((directory / "rpc.json").read_bytes())
    after = json.loads((directory / "after.json").read_bytes())
    hold = closed_reserve(after=after, readback=proof, rpc=rpc, expected_app=app_id)
    root = directory / "result"
    data = dev._pinned_json(root / "run-receipt.json", result_pin, "training")
    candidates = data["dev_candidates"]
    _require(isinstance(candidates, list) and len(candidates) == 2, "Two registered candidates required")
    _require(not output.exists() and not output.is_symlink()
             and not output.resolve().is_relative_to(directory.resolve()), "Use a new, separate output directory")
    parent = _assert_safe_directory(output.parent)
    rows = []
    with TemporaryDirectory(dir=parent) as tmp:
        staging = Path(tmp) / "shortlist"
        for candidate in candidates:
            step, pin = candidate["step"], candidate["manifest_sha256"]
            name = f"step-{step:06d}"
            _require(rpc["files"].get(name + "/MANIFEST.json") == pin, "RPC checkpoint pin mismatch")
            receipt = modal.intake(
                artifact_root=root, job=directory / "job.json", job_pin=job_pin,
                readback=directory / "readback.json", readback_pin=readback_pin, bundle=bundle,
                checkpoint_pin=pin, output=staging / name, **scope,
            )
            rows.append({**candidate, "receipt_sha256": receipt, "receipt": name + "/receipt.json"})
        report = dict(
            schema="vietlaw-modal-t4-shortlist/1", **scope, job_sha256=job_pin, readback_sha256=readback_pin,
            run_receipt_sha256=result_pin, app_id=app_id, task_id=proof["task_id"], stopped_unix=proof["stopped_unix"],
            reserve_usd=str(hold), updates=len(data["training"]), validation=data["validation"],
            early_stop=data["early_stop"], candidates=rows, acceptance_evidence=False,
        )
        raw = canonical_json(report)
        (staging / "shortlist.json").write_bytes(raw)
        staging.rename(output)
    return report, sha256(raw).hexdigest()
