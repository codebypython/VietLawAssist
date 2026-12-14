import asyncio
from decimal import Decimal
import json
import time
from types import SimpleNamespace

import pytest

from research.v3.unified import modal_p18 as p18


class FakeApp:
    def __init__(self, *, tag="owned", state="deployed", fail_stop=False):
        self.app_id = "ap-example0123456789"
        self.tag = tag
        self.state = state
        self.fail_stop = fail_stop
        self.stops = 0
        self.get_tags = SimpleNamespace(aio=self.tags)
        self.stop = SimpleNamespace(aio=self.stop_remote)

    async def tags(self):
        return {p18.OWNER_TAG: self.tag}

    async def stop_remote(self):
        self.stops += 1
        self.state = "stopped"
        if self.fail_stop:
            raise RuntimeError("session_token=hidden")

    def row(self):
        return {"app_id": self.app_id, "description": "exact-app",
                "state": self.state, "tasks": "0"}


def handle(remote):
    calls = []

    async def lookup(app_id, *, environment_name, create_if_missing):
        calls.append((app_id, environment_name, create_if_missing))
        assert app_id == remote.app_id
        return remote

    return SimpleNamespace(App=SimpleNamespace(lookup=SimpleNamespace(aio=lookup))), calls


@pytest.mark.parametrize("stop_raises", [False, True])
def test_recovers_a_deploy_when_only_the_scoped_tagged_app_is_visible(stop_raises):
    app = FakeApp(fail_stop=stop_raises)
    modal, calls = handle(app)

    async def apps():
        return [app.row(), {**app.row(), "description": "unrelated"}]

    result = asyncio.run(p18.stop_owned(modal, apps, "exact-app", "owned", expected_id=None))
    assert app.stops == 1
    assert result["stop_confirmed"] is True
    assert result["app_id"] == app.app_id
    assert calls == [(app.app_id, p18.ENVIRONMENT, False)]


def test_refuses_stop_on_tag_mismatch():
    app = FakeApp(tag="another-run")
    modal, _ = handle(app)

    async def apps():
        return [app.row()]

    result = asyncio.run(p18.stop_owned(modal, apps, "exact-app", "owned", expected_id=None))
    assert not app.stops and not result["stop_confirmed"]
    assert result["stop_status"] == "ownership_unconfirmed"


@pytest.mark.parametrize("scenario", ["absent", "ambiguous", "wrong_id"])
def test_refuses_stop_when_scoped_identity_is_missing(scenario, monkeypatch):
    app = FakeApp()
    modal, calls = handle(app)

    async def no_delay(_):
        return None

    monkeypatch.setattr(p18.asyncio, "sleep", no_delay)

    async def apps():
        if scenario == "absent":
            return []
        if scenario == "ambiguous":
            return [app.row(), {**app.row(), "app_id": "ap-unrelated0123456789"}]
        return [app.row()]

    expected_id = "ap-other0123456789" if scenario == "wrong_id" else None
    result = asyncio.run(p18.stop_owned(modal, apps, "exact-app", "owned", expected_id=expected_id))
    assert not app.stops and not calls
    assert not result["stop_confirmed"]


def test_successful_deploy_and_worker_failure_preserve_partial_outcome(tmp_path):
    app = FakeApp()
    modal, _ = handle(app)

    async def apps():
        return [app.row()]

    async def deploy(**_):
        return None

    async def cost():
        return Decimal("1.01")

    async def body():
        (tmp_path / "partial.jsonl").write_text("kept", encoding="utf8")
        raise RuntimeError("session_token=hidden")

    app.deploy = SimpleNamespace(aio=deploy)
    with pytest.raises(RuntimeError, match="measurement_failed") as error:
        asyncio.run(p18.measure(modal, app, apps, cost, "exact-app", "owned", tmp_path,
                               time.time() + 300, Decimal("1.00"), body))
    assert "session_token" not in str(error.value)
    report = json.loads((tmp_path / "close.json").read_text(encoding="utf8"))
    assert app.stops == 1 and report["deployed_then_stopped"]
    assert report["stop_confirmed"] and report["metered_delta_subject_to_lag"] == "0.01"
    assert (tmp_path / "partial.jsonl").is_file()


def test_lost_deploy_response_runs_teardown_and_records_failed_billing(tmp_path):
    remote = FakeApp()
    modal, _ = handle(remote)

    async def apps():
        return [remote.row()]

    async def deploy(**kwargs):
        assert kwargs == {"environment_name": p18.ENVIRONMENT}
        raise RuntimeError("Please add a payment method to use L4 GPU functions. secret=synthetic")

    async def billing():
        raise RuntimeError("access_token=synthetic")

    async def body():
        pytest.fail("inference after failed deploy")

    app = SimpleNamespace(app_id=None, deploy=SimpleNamespace(aio=deploy))
    with pytest.raises(RuntimeError, match="payment_method_required") as error:
        asyncio.run(p18.measure(modal, app, apps, billing, "exact-app", "owned", tmp_path,
                               time.time() + 300, Decimal("1.00"), body))
    assert "secret" not in str(error.value)
    text = (tmp_path / "close.json").read_text(encoding="utf8")
    close = json.loads(text)
    assert remote.stops == 1 and close["stop_confirmed"]
    assert not close["deploy_completed"] and not close["deployed_then_stopped"]
    assert close["metered_at_close_subject_to_lag"] is None
    assert close["billing_status"] == "read_failed" and close["operator_check_required"]
    assert "synthetic" not in text


def test_expired_deploy_budget_does_not_admit_measurement(tmp_path):
    remote = FakeApp()
    modal, _ = handle(remote)

    async def apps():
        return []

    async def deploy(**_):
        pytest.fail("deploy after lease expired")

    async def billing():
        return Decimal("0.10")

    async def body():
        pytest.fail("inference after lease expired")

    app = SimpleNamespace(app_id=None, deploy=SimpleNamespace(aio=deploy))
    with pytest.raises(RuntimeError, match="lease_exhausted"):
        asyncio.run(p18.measure(modal, app, apps, billing, "exact-app", "owned", tmp_path,
                               time.time(), Decimal("0.10"), body))
    close = json.loads((tmp_path / "close.json").read_text(encoding="utf8"))
    assert close["stop_status"] == "deploy_not_attempted"


def test_refuses_public_profile_without_touching_the_sdk(tmp_path, monkeypatch):
    monkeypatch.setenv("MODAL_PROFILE", "kien1152005")
    monkeypatch.setenv("MODAL_ENVIRONMENT", "main")
    with pytest.raises(ValueError, match="dedicated research"):
        p18.execute(tmp_path, tmp_path / "out", "2.50")
    assert not (tmp_path / "out").exists()


def test_lease_cost_cap_and_clean_seconds():
    assert p18.allowance("0", "21.01") == 2400
    for cost, credit in [("16.808", "8"), ("NaN", "5"), ("0.001", "0.25")]:
        with pytest.raises(ValueError):
            p18.allowance(cost, credit)


def test_modal_inventory_uses_exact_profile_and_environment(monkeypatch):
    seen = []

    def run(command, *, capture_output, timeout):
        seen.extend(command)
        assert capture_output and timeout == 8
        return SimpleNamespace(returncode=0, stdout=b'[{"app_id":"ap-example0123456789",'
                               b'"description":"exact-app","state":"stopped","tasks":"0"}]  ')

    monkeypatch.setattr(p18.subprocess, "run", run)
    rows = p18.list_research_apps()
    assert p18.is_stopped(rows[0])
    assert seen[1:] == ["-B", "-m", "modal", "app", "list", "--profile", p18.WORKSPACE,
                        "--env", p18.ENVIRONMENT, "--json", "--limit", "0"]


def test_reports_threshold_crossed_after_measurement(tmp_path):
    remote = FakeApp()
    modal, _ = handle(remote)

    async def apps():
        return [remote.row()]

    async def no_work(**_):
        return None

    async def billing():
        return p18.STOP_USD

    remote.deploy = SimpleNamespace(aio=no_work)
    with pytest.raises(RuntimeError, match="budget requires review"):
        asyncio.run(p18.measure(modal, remote, apps, billing, "exact-app", "owned", tmp_path,
                               time.time() + 300, Decimal("16.50"), no_work))
    close = json.loads((tmp_path / "close.json").read_text(encoding="utf8"))
    assert close["stop_confirmed"] and close["billing_status"] == "review_required"
    assert close["operator_check_required"] and close["metered_delta_subject_to_lag"] == "0.3080"
