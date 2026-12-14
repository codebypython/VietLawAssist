"""Exercise pilot startup and both private observation stores with synthetic requests."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from hashlib import sha256
import json
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from engine.tests.test_cloud_v2_pilot_dashboard import Backing, ORIGIN, make
from engine.tests.test_v3_rollout_ingress import Clock, QUERY, START, register, submit
from VietLawAssist_Cloud_V2.deploy.dashboard import COOKIE, USERS
from research.v3.unified.rollout_deploy import PilotApproval, PilotState, build_pilot_portal


KEY = b"test-pilot-observer-only-not-for-deployment"
RUNTIME = "b" * 64
APPROVAL = "a" * 64
TECHNICAL = "c" * 64


def pinned_json(tmp_path, filename, contents):
    path = tmp_path / filename
    raw = json.dumps(contents).encode("utf-8")
    path.write_bytes(raw)
    return path, sha256(raw).hexdigest()


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    from VietLawAssist_Cloud_V2.backend import evidence_packing

    monkeypatch.setenv("VIETLAW_V3_ENABLED", "1")
    monkeypatch.setenv("VIETLAW_V3_ACCOUNTS", "pilot1,pilot2")
    monkeypatch.setattr(evidence_packing, "load_qwen_tokenizer", lambda _: object())
    report, pin = pinned_json(tmp_path, "verified.json", {
        "scope": "bound_evidence", "technical_pass": True, "approved_for_public": True,
        "automatic_promotion": False, "runtime_sha256": RUNTIME, "approval_sha256": APPROVAL,
        "technical_sha256": TECHNICAL,
    })
    approval = PilotApproval.verify(report, pin, runtime_sha256=RUNTIME, approval_sha256=APPROVAL)
    outcomes, admissions, account_store = Backing(), Backing(), Backing()
    clock = Clock()
    make(tmp_path, account_store)
    state = PilotState(outcomes, admissions, approval, secret=KEY, account_ids=("pilot1", "pilot2"))
    return tmp_path, approval, state, account_store, clock


def test_live_binding_requires_independent_pins_and_gate(tmp_path):
    for flags in ({"approved_for_public": False}, {"scope": "unverified_preview"}, {"automatic_promotion": True}):
        report, pin = pinned_json(tmp_path, "rejected.json", {
            "scope": "bound_evidence", "technical_pass": True, "approved_for_public": True,
            "automatic_promotion": False, "runtime_sha256": RUNTIME, "approval_sha256": APPROVAL,
            "technical_sha256": TECHNICAL, **flags,
        })
        with pytest.raises(ValueError):
            PilotApproval.verify(report, pin, runtime_sha256=RUNTIME, approval_sha256=APPROVAL)


def coverage_file(pilot, *, complete=True, opens_at=START, cohort_size=2):
    tmp_path, _, _, _, _ = pilot
    return pinned_json(tmp_path, "coverage.json", {
        "schema": "vietlaw-v3-pilot-coverage/1",
        "runtime_sha256": RUNTIME,
        "approval_sha256": APPROVAL,
        "opens_at": opens_at.isoformat(),
        "observed_until": (opens_at + timedelta(days=1)).isoformat(),
        "cohort_size": cohort_size,
        "complete": complete,
    })


def wave(state, coverage=None):
    return asyncio.run(state.build_wave(
        opens_at=START, observed_until=START + timedelta(days=1), now=START + timedelta(days=2),
        coverage=coverage, incidents_reviewed=False, incidents=[], cost=None,
    ))


def test_durable_portal_records_each_request_once_and_excludes_private_fields(pilot):
    root, _, state, account_store, clock = pilot
    asyncio.run(state.initialize())
    rid = str(uuid4())
    session = None
    for _ in range(2):
        app = build_pilot_portal(root, ORIGIN, None, None, account_store, state=state,
                                 timeout_seconds=10, clock=clock, campus=True)
        with TestClient(app, base_url=ORIGIN) as client:
            if session is None:
                session = register(client, "NeverStoreStudentName")
            else:
                client.cookies.set(COOKIE, session)
            assert submit(client, rid, stream=False).status_code == 200
    result = wave(state, coverage_file(pilot))
    assert result.capture_complete
    assert [record.status for record in result.requests] == ["completed"]
    for storage in (state.outcomes, state.admissions):
        blob = asyncio.run(storage.get("pilot_sqlite"))
        for value in ("pilot1", "NeverStoreStudentName", rid, QUERY):
            assert value.encode() not in blob


def test_holds_without_coverage_or_after_receipt_changes(pilot):
    _, _, state, _, _ = pilot
    asyncio.run(state.initialize())
    assert not wave(state).capture_complete
    assert not wave(state, coverage_file(pilot, complete=False)).capture_complete
    path, pin = coverage_file(pilot)
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        wave(state, (path, pin))


def test_independent_records_survive_primary_failure_and_hold_coverage(pilot, monkeypatch):
    root, _, state, account_store, clock = pilot
    asyncio.run(state.initialize())
    from research.v3.unified.rollout_ledger import PilotLedger

    def fail_ledger(*args, **kwargs):
        raise OSError("fixture")
    monkeypatch.setattr(PilotLedger, "begin", fail_ledger)
    app = build_pilot_portal(root, ORIGIN, None, None, account_store, state=state,
                             timeout_seconds=10, clock=clock, campus=True)
    with TestClient(app, base_url=ORIGIN) as client:
        register(client, "FixtureStudent")
        assert submit(client, stream=False).status_code == 200
    result = wave(state, coverage_file(pilot))
    assert not result.capture_complete
    assert not result.requests


def test_startup_requires_seeded_stores_and_exact_runtime_cohort(pilot, monkeypatch):
    root, _, state, account_store, clock = pilot
    kwargs = dict(state=state, timeout_seconds=10, clock=clock, campus=True)
    with pytest.raises((ValueError, RuntimeError)):
        with TestClient(build_pilot_portal(root, ORIGIN, None, None, account_store, **kwargs)):
            pass
    asyncio.run(state.initialize())
    monkeypatch.setenv("VIETLAW_V3_ACCOUNTS", "pilot1,pilot3")
    with pytest.raises(ValueError):
        build_pilot_portal(root, ORIGIN, None, None, account_store, **kwargs)


def test_equal_counts_with_different_requests_still_hold(pilot):
    from contextlib import closing
    import sqlite3

    root, _, state, account_store, clock = pilot
    asyncio.run(state.initialize())
    app = build_pilot_portal(root, ORIGIN, None, None, account_store, state=state,
                             timeout_seconds=10, clock=clock, campus=True)
    with TestClient(app, base_url=ORIGIN) as client:
        register(client, "FixtureStudent")
        assert submit(client, stream=False).status_code == 200
    audit = root / "tampered.sqlite"
    audit.write_bytes(asyncio.run(state.admissions.get("pilot_sqlite")))
    with closing(sqlite3.connect(audit)) as db:
        db.execute("UPDATE admissions SET request_id = ?", ("f" * 64,))
        db.commit()
    asyncio.run(state.admissions.put("pilot_sqlite", audit.read_bytes()))
    result = wave(state, coverage_file(pilot))
    assert len(result.requests) == 1
    assert not result.capture_complete


@pytest.mark.parametrize("store_name", ["admissions", "outcomes"])
def test_provider_fault_preserves_chat_and_prevents_complete_wave(pilot, monkeypatch, store_name, caplog):
    class ProviderFault(Exception):
        pass

    async def fail_snapshot(*args):
        raise ProviderFault("private provider diagnostic")

    root, _, state, account_store, clock = pilot
    asyncio.run(state.initialize())
    monkeypatch.setattr(getattr(state, store_name), "put", fail_snapshot)
    app = build_pilot_portal(root, ORIGIN, None, None, account_store, state=state,
                             timeout_seconds=10, clock=clock, campus=True)
    with TestClient(app, base_url=ORIGIN) as client:
        register(client, "FixtureStudent")
        assert submit(client, stream=False).status_code == 200
    assert not wave(state, coverage_file(pilot)).capture_complete
    assert "private provider diagnostic" not in caplog.text


def test_modal_wiring_uses_distinct_mounts_and_reopens_snapshots_after_restart(pilot):
    from types import SimpleNamespace

    root, approval, _, _, _ = pilot
    commits = []

    class Volume:
        def __init__(self, object_id):
            self.object_id = object_id
            self.commit = SimpleNamespace(aio=self.write)

        async def write(self):
            commits.append(self.object_id)

    volumes = dict(outcomes_mount=root / "outcomes", outcomes_volume=Volume("outcomes"),
                   admissions_mount=root / "admissions", admissions_volume=Volume("admissions"))
    config = dict(approved=approval, secret=KEY, account_ids=["pilot1", "pilot2"])
    with pytest.raises(ValueError):
        PilotState.from_modal(**{**volumes, "outcomes_volume": volumes["admissions_volume"]}, **config)
    with pytest.raises(ValueError):
        PilotState.from_modal(**{**volumes, "admissions_mount": volumes["outcomes_mount"] / "bad"}, **config)
    state = PilotState.from_modal(**volumes, **config)
    asyncio.run(state.initialize())
    assert commits == ["outcomes", "admissions"]
    restored = PilotState.from_modal(**volumes, **config)
    assert wave(restored, coverage_file(pilot)).capture_complete


def test_same_request_is_not_counted_after_expanding_to_ten_accounts(pilot, monkeypatch):
    from research.v3.unified.rollout_monitor import Observation, SCHEMA

    root, approval, state, account_store, clock = pilot
    asyncio.run(state.initialize())
    shared = dict(timeout_seconds=10, clock=clock, campus=True)
    rid = str(uuid4())
    first_app = build_pilot_portal(root, ORIGIN, None, None, account_store, state=state, **shared)
    with TestClient(first_app, base_url=ORIGIN) as client:
        session = register(client, "FixtureStudent")
        assert submit(client, rid, stream=False).status_code == 200
    first = wave(state, coverage_file(pilot))
    assert first.capture_complete and len(first.requests) == 1

    clock.now = START + timedelta(days=1)
    monkeypatch.setenv("VIETLAW_V3_ACCOUNTS", ",".join(USERS))
    expanded = PilotState(state.outcomes, state.admissions, approval, secret=KEY, account_ids=USERS)
    second_app = build_pilot_portal(root, ORIGIN, None, None, account_store, state=expanded, **shared)
    with TestClient(second_app, base_url=ORIGIN) as client:
        client.cookies.set(COOKIE, session)
        assert submit(client, rid, stream=False).status_code == 200
        assert submit(client, stream=False).status_code == 200
    second = asyncio.run(expanded.build_wave(
        opens_at=clock.now, observed_until=START + timedelta(days=2), now=START + timedelta(days=3),
        coverage=coverage_file(pilot, opens_at=clock.now, cohort_size=10),
        incidents_reviewed=False, incidents=[], cost=None,
    ))
    assert second.capture_complete and len(second.requests) == 1
    Observation(schema=SCHEMA, scope="synthetic", approval=approval.approval, waves=[first, second])
