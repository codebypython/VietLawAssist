from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import sqlite3
from uuid import UUID

import pytest

from research.v3.unified.rollout_ledger import PilotLedger
from research.v3.unified.rollout_monitor import Observation, assess_bytes

START = datetime(2026, 12, 14, 8, tzinfo=timezone.utc)
RUNTIME = "a" * 64
APPROVAL = "b" * 64
SECRET = b"rollout-test-key-material-" + b"0" * 32
ACCOUNTS = ("student-internal-id-one", "student-internal-id-two")
REQUEST = "3017b8a3-df6b-4255-9eec-4b8b5f45f230"
TRACE = {
    "model_eligible": True,
    "model_attempted": True,
    "model_authored": True,
    "self_repair_attempted": False,
    "self_repair_succeeded": False,
    "model_fallback": False,
    "answer_source": "llm",
    "outcome": "answer",
    "user_message": "private student message",
    "answer": "private student response",
}


@pytest.fixture
def ledger(tmp_path):
    return PilotLedger(tmp_path / "pilot.sqlite3", secret=SECRET, runtime_sha256=RUNTIME, account_ids=ACCOUNTS)


def begin(ledger, request=REQUEST, account=ACCOUNTS[0], at=START, timeout=10.0):
    return ledger.begin(account, request, at=at, timeout_seconds=timeout)


def wave(ledger, *, until=None, now=None, external_count=1):
    finish = until or (START + timedelta(hours=24))
    return ledger.build_wave(
        opens_at=START, observed_until=finish, now=now or finish,
        ingress_count=external_count, incidents_reviewed=True, incidents=[], cost=None,
    )


def test_resumes_original_identity_preserves_first_terminal_and_allowlists_telemetry(tmp_path, ledger):
    assert begin(ledger, account="outside cohort") is None
    first = begin(ledger)
    assert first.state == "new"
    assert first.observed_at == START
    assert first.deadline == START + timedelta(seconds=10)
    assert first.request_id != first.account_digest
    assert len(first.request_id) == len(first.account_digest) == 64

    other_instance = PilotLedger(tmp_path / "pilot.sqlite3", secret=SECRET, runtime_sha256=RUNTIME,
                                 account_ids=reversed(ACCOUNTS))
    retry = begin(other_instance, at=START + timedelta(seconds=2), timeout=120)
    assert retry.state == "pending"
    assert (retry.request_id, retry.observed_at, retry.deadline) == (first.request_id, first.observed_at, first.deadline)
    assert other_instance.finish(retry, status="completed", http_status=200, trace=TRACE,
                                 at=START + timedelta(seconds=3))
    assert begin(ledger).state == "terminal"
    assert not ledger.finish(first, status="error", http_status=503, at=START + timedelta(seconds=4))

    result = wave(ledger)
    assert result.capture_complete
    row = result.requests[0]
    assert row.status == "completed"
    assert row.seconds == 3.0
    assert row.trace.model_authored
    for content in (result.model_dump_json().encode(), (tmp_path / "pilot.sqlite3").read_bytes()):
        for private in (*ACCOUNTS, REQUEST, TRACE["user_message"], TRACE["answer"]):
            assert private.encode() not in content
        assert SECRET not in content


def test_pending_is_incomplete_then_expires_at_the_original_deadline_without_observed_http(ledger):
    begin(ledger)
    midway = START + timedelta(seconds=1)
    pending = wave(ledger, until=midway, now=midway)
    assert not pending.capture_complete
    assert pending.requests == []
    deadline = START + timedelta(seconds=10)
    expired = wave(ledger, until=midway, now=deadline)
    assert expired.capture_complete
    assert expired.requests[0].status == "timeout"
    assert expired.requests[0].http_status is None
    assert expired.requests[0].seconds == 10.0
    assert expired.requests[0].trace is None
    assert begin(ledger, at=deadline).state == "terminal"


def test_late_http_completion_cannot_upgrade_expired_request(ledger):
    entry = begin(ledger)
    assert not ledger.finish(entry, status="completed", http_status=200, trace=TRACE,
                             at=START + timedelta(seconds=10))
    row = wave(ledger).requests[0]
    assert (row.status, row.http_status, row.seconds, row.trace) == ("timeout", None, 10.0, None)


def test_rate_limit_and_error_are_counted_and_reconnect_never_duplicates(ledger):
    limited = begin(ledger)
    assert ledger.finish(limited, status="rate_limited", http_status=429, at=START)
    failed = begin(ledger, account=ACCOUNTS[1])
    assert limited.request_id != failed.request_id
    assert ledger.finish(failed, status="error", http_status=503, at=START)
    for account in ACCOUNTS:
        assert begin(ledger, account=account).state == "terminal"
    result = wave(ledger, external_count=2)
    assert result.capture_complete
    assert sorted(row.status for row in result.requests) == ["error", "rate_limited"]


def test_capture_gaps_and_independent_count_mismatch_fail_closed(ledger):
    first = begin(ledger)
    assert ledger.finish(first, status="error", http_status=500, at=START)
    assert not wave(ledger, external_count=None).capture_complete
    assert not wave(ledger, external_count=2).capture_complete
    assert wave(ledger).capture_complete
    ledger.mark_capture_failed(at=START)
    assert not wave(ledger).capture_complete


def test_concurrent_attempts_have_one_admission_and_one_terminal_write(ledger):
    with ThreadPoolExecutor(max_workers=8) as executor:
        observations = list(executor.map(lambda _: begin(ledger), range(24)))
        assert sum(observation.state == "new" for observation in observations) == 1
        assert {observation.request_id for observation in observations} == {observations[0].request_id}
        recorded = list(executor.map(lambda entry: ledger.finish(
            entry, status="error", http_status=503, at=START,
        ), observations))
    assert sum(recorded) == 1
    assert len(wave(ledger).requests) == 1


def test_key_runtime_metadata_and_strict_input_validation(tmp_path, ledger):
    path = tmp_path / "pilot.sqlite3"
    with pytest.raises(ValueError):
        PilotLedger(path, secret=b"k" * 32, runtime_sha256=RUNTIME, account_ids=ACCOUNTS)
    with pytest.raises(ValueError):
        PilotLedger(path, secret=SECRET, runtime_sha256="c" * 64, account_ids=ACCOUNTS)
    for kwargs in (dict(request=REQUEST.upper()), dict(timeout=float("nan")),
                   dict(timeout=0), dict(at=START.replace(tzinfo=None))):
        with pytest.raises(ValueError):
            begin(ledger, **kwargs)
    first = begin(ledger)
    with pytest.raises(ValueError):
        ledger.finish(first, status="completed", http_status=200, trace=None, at=START)
    with pytest.raises(ValueError):
        ledger.finish(first, status="error", http_status=429, at=START - timedelta(seconds=1))
    assert begin(ledger).state == "pending"


def test_two_waves_same_ledger_do_not_allow_uuid_reuse_and_export_deterministically(tmp_path, ledger):
    first = begin(ledger)
    assert ledger.finish(first, status="completed", http_status=200, trace=TRACE, at=START)
    initial = wave(ledger)
    later_start = START + timedelta(hours=24)
    larger = PilotLedger(tmp_path / "pilot.sqlite3", secret=SECRET, runtime_sha256=RUNTIME,
                         account_ids=(*ACCOUNTS, *(f"student-{i}" for i in range(8))))
    assert begin(larger, at=later_start).state == "terminal"
    another = begin(larger, request=str(UUID(int=10)), at=later_start)
    assert larger.finish(another, status="error", http_status=503, at=later_start)
    observed_until = later_start + timedelta(hours=24)
    later = larger.build_wave(opens_at=later_start, observed_until=observed_until,
                              now=observed_until, ingress_count=1, incidents_reviewed=False,
                              incidents=[], cost=None)
    receipt = Observation.model_validate({
        "schema": "vietlaw-v3-pilot-observation/1", "scope": "synthetic",
        "approval": {"actor": "kien", "runtime_sha256": RUNTIME, "approval_sha256": APPROVAL},
        "waves": [initial, later],
    })
    assert initial.cohort_size == 2 and later.cohort_size == 10
    assert set(initial.account_digests) <= set(later.account_digests)
    assert [row.request_id for row in later.requests] == [another.request_id]
    assert wave(ledger).model_dump_json() == initial.model_dump_json()
    raw = receipt.model_dump_json(by_alias=True).encode("utf-8")
    report = assess_bytes(raw, runtime_sha256=RUNTIME, approval_sha256=APPROVAL, now=observed_until)
    assert report["recommendation"] == "synthetic_only"
    assert report["input_sha256"] == sha256(raw).hexdigest()
    assert json.loads(raw)["waves"][0]["capture_complete"] is True


def test_historical_snapshot_excludes_completion_observed_after_snapshot_time(ledger):
    entry = begin(ledger)
    assert ledger.finish(entry, at=START + timedelta(seconds=8), status="completed",
                         http_status=200, trace=TRACE)
    window_end = START + timedelta(seconds=1)
    partial = wave(ledger, until=window_end, now=START + timedelta(seconds=4))
    assert not partial.capture_complete and partial.requests == []
    complete = wave(ledger, until=window_end, now=START + timedelta(seconds=8))
    assert complete.capture_complete and complete.requests[0].seconds == 8


def test_live_ledger_never_silently_recreates_deleted_storage(tmp_path, ledger):
    path = tmp_path / "pilot.sqlite3"
    begin(ledger)
    path.unlink()
    with pytest.raises(sqlite3.OperationalError):
        begin(ledger)
    with pytest.raises(sqlite3.OperationalError):
        wave(ledger)
    assert not path.exists()


def test_running_instance_rejects_database_replaced_with_another_runtime(tmp_path, ledger):
    path = tmp_path / "pilot.sqlite3"
    replacement = tmp_path / "other.sqlite3"
    PilotLedger(replacement, secret=SECRET, runtime_sha256="c" * 64, account_ids=ACCOUNTS)
    replacement.replace(path)
    with pytest.raises(ValueError, match="runtime"):
        begin(ledger)
    with pytest.raises(ValueError, match="runtime"):
        wave(ledger)
