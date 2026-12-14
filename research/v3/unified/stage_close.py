"""Validate private staging teardown using the Modal control plane and current billing."""
from decimal import Decimal, InvalidOperation
import json
import subprocess
import sys
import time

from . import modal_stage as stage

RESERVE_SECONDS = 60


def inventory():
    result = subprocess.run(
        [sys.executable, "-B", "-m", "modal", "app", "list", "--profile", stage.WORKSPACE,
         "--env", stage.ENVIRONMENT, "--json", "--limit", "0"],
        capture_output=True, timeout=8, check=True,
    )
    if len(result.stdout) > 5_000_000:
        raise ValueError("Oversized staging inventory")
    rows = json.loads(result.stdout)
    if not isinstance(rows, list):
        raise ValueError("Invalid staging inventory")
    return rows


def validate(receipt, app_id, first_ms, last_ms):
    try:
        start, end, expires = receipt["opened_ms"], receipt["stopped_ms"], receipt["expires"]
        opening, closing = receipt["metered_at_open"], receipt["metered_at_close"]
        if (receipt["workspace"] == stage.WORKSPACE and receipt["environment"] == stage.ENVIRONMENT
                and receipt["app_id"] == app_id and receipt["state"] == "stopped"
                and type(receipt["tasks"]) is int and receipt["tasks"] == 0
                and receipt["explicit_stop_confirmed"] is True and receipt["entered"] is True
                and receipt["detach"] is False and receipt["metered_subject_to_lag"] is True
                and all(type(v) is int for v in (start, end, expires, first_ms, last_ms))
                and 0 < start < end <= expires * 1000 <= start + stage.MAX_LEASE_SECONDS * 1000
                and start - 1000 <= first_ms <= last_ms <= end + 1000
                and isinstance(opening, str) and isinstance(closing, str)
                and Decimal(opening).is_finite() and Decimal(closing).is_finite()
                and 0 <= Decimal(opening) <= Decimal(closing) < stage.STOP):
            return
    except (KeyError, TypeError, InvalidOperation):
        pass
    raise ValueError("Unconfirmed staging teardown, expired lease or invalid metered costs")


def finish(app, workspace, output, entered, expires, opened_ms, cost):
    """Only stop this local app handle. A lost RPC reply still needs a positive inventory check."""
    evidence = dict(app_id=app.app_id, workspace=workspace.name, environment=stage.ENVIRONMENT,
                    entered=entered, detach=False, explicit_stop_confirmed=False, state=None, tasks=None,
                    expires=expires, opened_ms=opened_ms, stopped_ms=None, metered_at_open=str(cost),
                    metered_at_close=None, metered_subject_to_lag=True)
    try:
        if not entered:
            return
        try:
            app.stop()
        except Exception:
            pass
        for attempt in range(4):
            try:
                rows = [row for row in inventory() if row["app_id"] == app.app_id]
                if (len(rows) == 1 and rows[0]["description"] == app.name and rows[0]["state"] == "stopped"
                        and str(rows[0]["tasks"]) == "0"):
                    evidence.update(state="stopped", tasks=0, explicit_stop_confirmed=True,
                                    stopped_ms=int(time.time() * 1000))
                    break
            except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError):
                pass
            if attempt < 3 and time.time() + 9 < expires:
                time.sleep(1)
            else:
                break
        evidence["metered_at_close"] = str(workspace.billing.summary().metered_cost)
        validate(evidence, app.app_id, opened_ms, opened_ms)
    finally:
        stage.record(output / "teardown.json", evidence)
