"""Read Modal T4 spend and verify admission or shutdown for a research run."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import sys
import time

from research.v3.unified import modal_p18


WORKSPACE = modal_p18.WORKSPACE
ENVIRONMENT = modal_p18.ENVIRONMENT
CAP = modal_p18.CAP_USD
BRAKE = modal_p18.STOP_USD
CREDIT_BASE = Decimal("30")
T4_SECONDS = Decimal("0.000150")
CPU_SECONDS = Decimal("0.00003942")
RAM_SECONDS = Decimal("0.00000667")
NEXT_D80 = Decimal("2.45")
JOB_OVERHEAD = Decimal("0.25")
MICRODOLLAR = Decimal("0.000001")
APP_ID = re.compile(r"ap-[A-Za-z0-9]{10,64}\Z")
SCHEMA = "vietlaw-modal-t4-funding/1"


def dollars(value):
    if type(value) is bool:
        raise ValueError("Invalid USD amount")
    return modal_p18.usd(value)


def rate(cpu, memory_mib):
    cpu = dollars(cpu)
    if (not Decimal("0.125") <= cpu <= 64 or type(memory_mib) is not int
            or not 128 <= memory_mib <= 262144):
        raise ValueError("Invalid Modal CPU or memory cap")
    return (T4_SECONDS + CPU_SECONDS * cpu + RAM_SECONDS * memory_mib / 1024) * 3600


def _cost(hourly, seconds):
    return (hourly * seconds / 3600).quantize(MICRODOLLAR, rounding=ROUND_CEILING) + JOB_OVERHEAD


def _billing(limit, summary, workspace, now):
    checked = datetime.fromisoformat(limit["checked"])
    if checked.utcoffset() is None or not summary.start <= checked <= datetime.fromtimestamp(now, timezone.utc) < summary.end:
        raise ValueError("Reconcile the wallet for the current billing period")
    if (limit["workspace"] != workspace
            or dollars(limit["credits_remaining_usd"]) != CREDIT_BASE
            or dollars(limit["verified_total_usage_limit_usd"]) != CAP
            or dollars(limit["stop_new_research_at_usd"]) != BRAKE):
        raise ValueError("Research wallet recorded limits differ from the approved 30 USD credit and spending caps")
    try:
        credit_adjustment = Decimal(summary.adjustments["Credits"])
    except (InvalidOperation, KeyError, ValueError, TypeError):
        raise ValueError("Invalid live credit adjustment") from None
    if not credit_adjustment.is_finite() or not -CREDIT_BASE <= credit_adjustment <= 0:
        raise ValueError("Invalid live credit adjustment")
    return dollars(summary.metered_cost), dollars(summary.billed_cost), -credit_adjustment


def _find_closed_app(records, phase, app_id, app_name):
    if (not isinstance(records, list)
            or any(not isinstance(row, dict) or not isinstance(row.get("app_id"), str)
                   or not APP_ID.fullmatch(row["app_id"])
                   or not isinstance(row.get("description"), str)
                   or not isinstance(row.get("state"), str)
                   or type(row.get("tasks")) not in (str, int)
                   or not str(row["tasks"]).isdigit() for row in records)
            or len({row["app_id"] for row in records}) != len(records)):
        raise ValueError("Invalid research app inventory")
    if any(not modal_p18.is_stopped(row) for row in records):
        raise ValueError("A research app is still active")
    if phase == "before":
        if app_id or app_name:
            raise ValueError("App identity is checked after closure")
        return None
    if not isinstance(app_id, str) or not APP_ID.fullmatch(app_id):
        raise ValueError("Expected app ID is required after closure")
    app = next((row for row in records if row["app_id"] == app_id), None)
    if app is None or (app_name is not None and app["description"] != app_name):
        raise ValueError("Expected app was not confirmed stopped with zero tasks")
    return {**app, "tasks": 0}


def check(limit, *, workspace, records, summary, now, phase, purpose, seconds, cpu, memory_mib,
          reserved, starting, app_id, app_name):
    modal_p18.validate_workspace(workspace, ENVIRONMENT)
    if phase not in ("before", "after") or purpose not in ("probe", "train"):
        raise ValueError("Invalid funding phase or purpose")
    minimum = 1 if phase == "before" else 0
    maximum = 2700 if purpose == "probe" else 21600
    if type(seconds) is not int or not minimum <= seconds <= (maximum if phase == "before" else 86400):
        raise ValueError("Invalid timeout or elapsed seconds for the funding observation")
    hourly = rate(cpu, memory_mib)
    reserved = dollars(reserved)
    app = _find_closed_app(records, phase, app_id, app_name)
    metered, billed, applied = _billing(limit, summary, workspace, now)
    charged = max(metered, applied)
    full = _cost(hourly, seconds)
    resources = {"gpu": "T4", "gpu_count": 1, "cpu_cap": str(cpu), "memory_mib_cap": memory_mib}
    start = summary.start.isoformat()
    end = summary.end.isoformat()
    if phase == "before":
        if starting is not None:
            raise ValueError("Supply a prior admission only after the app closes")
        if billed != 0:
            raise ValueError("Reconcile the live billed amount before opening a Modal app")
        if charged + reserved >= BRAKE:
            raise ValueError("Spending stop threshold reached for research")
        if charged + reserved + full + NEXT_D80 > min(CAP, CREDIT_BASE):
            raise ValueError("Insufficient budget after reserving the next D80 collection")

    caution = []
    delta = None
    unmetered = None
    effective = charged + reserved
    if phase == "after":
        if starting is not None:
            if (starting.get("schema"), starting.get("phase"), starting.get("status"),
                    starting.get("workspace"), starting.get("environment"), starting.get("purpose"),
                    starting.get("resources"), starting.get("billing_start"), starting.get("billing_end")) != (
                    SCHEMA, "before", "admitted", workspace, ENVIRONMENT, purpose, resources, start, end):
                raise ValueError("Prior funding receipt differs in scope, billing period or allocation")
            before_time = starting.get("observed_unix")
            if type(before_time) is not int or before_time > now:
                raise ValueError("Prior funding receipt has an invalid observation time")
            budget = starting["budget"]
            delta = metered - dollars(budget["metered_cost_usd"])
            if delta < 0:
                caution.append("metered_decreased")
            # The workspace delta may include earlier activity. Use its oldest known spend as a floor.
            before_charged = max(dollars(budget["metered_cost_usd"]), dollars(budget["applied_credits_usd"]))
            unmetered = max(Decimal(0), before_charged + full - charged)
            effective += unmetered
            if seconds > starting["seconds"]:
                caution.append("elapsed_exceeded_initial_timeout")
        else:
            caution.append("no_prior_funding_receipt")
        if billed != 0:
            caution.append("nonzero_billed_amount")
        if effective >= BRAKE:
            caution.append("new_start_brake_reached")
        if effective + NEXT_D80 > CAP:
            caution.append("cap_exceeded_with_d80_reserve")
    return {
        "schema": SCHEMA,
        "workspace": workspace,
        "environment": ENVIRONMENT,
        "phase": phase,
        "purpose": purpose,
        "status": ("admitted" if phase == "before" else "review_required" if caution else "closed"),
        "review": caution,
        "observed_unix": now,
        "billing_start": start,
        "billing_end": end,
        "seconds": seconds,
        "resources": resources,
        "app_count": len(records),
        "active_apps": 0,
        "app": app,
        "budget": {
            "pricing_url": "https://modal.com/pricing",
            "credit_base_usd": str(CREDIT_BASE),
            "hard_cap_usd": str(CAP),
            "new_start_brake_usd": str(BRAKE),
            "cost_per_hour_usd": str(hourly),
            "job_overhead_usd": str(JOB_OVERHEAD),
            "max_job_usd": str(full),
            "next_d80_usd": str(NEXT_D80),
            "metered_cost_usd": str(metered),
            "billed_cost_usd": str(billed),
            "applied_credits_usd": str(applied),
            "conservative_credit_left_usd": str(max(Decimal(0), CREDIT_BASE - charged)),
            "outstanding_reservation_usd": str(reserved),
            "metered_delta_usd": None if delta is None else str(delta),
            "unmetered_reserve_usd": None if unmetered is None else str(unmetered),
            "effective_spend_usd": str(effective),
        }
    }


def provider(wallet, **settings):
    import modal

    modal_p18.validate_workspace(os.getenv("MODAL_PROFILE"), os.getenv("MODAL_ENVIRONMENT"))
    if version("modal") != modal_p18.SDK_VERSION:
        raise ValueError("Expected Modal SDK " + modal_p18.SDK_VERSION)
    workspace = modal.Workspace.from_context()
    workspace.hydrate()
    modal_p18.validate_workspace(workspace.name, ENVIRONMENT)
    limit = json.loads(wallet.read_text(encoding="utf-8-sig"), parse_float=Decimal)
    records = modal_p18.list_research_apps()
    summary = workspace.billing.summary()
    return check(limit, workspace=workspace.name, records=records, summary=summary,
                 now=int(time.time()), **settings)


def _parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("before", "after"), required=True)
    parser.add_argument("--purpose", choices=("probe", "train"), required=True)
    parser.add_argument("--seconds", type=int, required=True)
    parser.add_argument("--cpu", type=dollars, default=Decimal(2))
    parser.add_argument("--memory-mib", type=int, default=12288)
    parser.add_argument("--reserved-usd", type=dollars, default=Decimal(0))
    parser.add_argument("--before-receipt", type=Path)
    parser.add_argument("--app-id")
    parser.add_argument("--app-name")
    parser.add_argument("--wallet", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse(argv)
    try:
        if args.out.exists():
            raise ValueError("Funding receipt path already exists")
        starting = json.loads(args.before_receipt.read_bytes()) if args.before_receipt else None
        result = provider(args.wallet, phase=args.phase, purpose=args.purpose, seconds=args.seconds,
                          cpu=args.cpu, memory_mib=args.memory_mib, reserved=args.reserved_usd,
                          starting=starting, app_id=args.app_id, app_name=args.app_name)
        raw = json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n"
        with args.out.open("x", encoding="utf8", newline="\n") as output:
            output.write(raw)
        print(raw, end="")
        return 3 if result["status"] == "review_required" else 0
    except (AttributeError, KeyError, OSError, ValueError, RuntimeError, TypeError) as exc:
        print(json.dumps({"schema": SCHEMA, "status": "refused", "phase": args.phase, "error": str(exc)}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
