import json
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256

import pytest
from pydantic import ValidationError

from research.v3.unified import rollout_monitor as monitor
from engine.tests.test_v3_chat import BAD_DRAFT, body, db, server  # noqa: F401


START = datetime(2026, 12, 14, tzinfo=timezone.utc)
END = START + timedelta(hours=24)
ACCOUNT_IDS = [sha256(str(i).encode()).hexdigest() for i in range(10)]
RUNTIME, APPROVAL = "a" * 64, "b" * 64


def request(i=0, *, when=START, **overrides):
    row = {
        "request_id": sha256(f"request-{when}-{i}".encode()).hexdigest(),
        "account_digest": ACCOUNT_IDS[i % 2],
        "observed_at": (when + timedelta(minutes=10 + i)).isoformat(),
        "status": "completed", "http_status": 200, "seconds": 21.5,
        "trace": {
            "model_eligible": True, "model_attempted": True, "model_authored": True,
            "self_repair_attempted": False, "self_repair_succeeded": False,
            "model_fallback": False, "answer_source": "llm", "outcome": "answer",
        },
    }
    return dict(row, **overrides)


def wave(number=2, *, start=START, end=END, n=50):
    return {
        "cohort_size": number, "opens_at": start.isoformat(), "observed_until": end.isoformat(),
        "runtime_sha256": RUNTIME, "account_digests": ACCOUNT_IDS[:number],
        "capture_complete": True, "incidents_reviewed": True, "incidents": [],
        "cost": {"wave_cost_usd": "0.50", "budget_spent_usd": "0.50", "budget_cap_usd": "2.00",
                 "receipt_sha256": "c" * 64},
        "requests": [request(i, when=start) for i in range(n)],
    }


def report(*waves, scope="live", now=END + timedelta(days=3)):
    payload = {
        "scope": scope, "schema": monitor.SCHEMA,
        "approval": {"actor": "kien", "runtime_sha256": RUNTIME, "approval_sha256": APPROVAL},
        "waves": list(waves),
    }
    return monitor.assess_bytes(json.dumps(payload).encode(), runtime_sha256=RUNTIME,
                                approval_sha256=APPROVAL, now=now)


def test_fifty_requests_and_twenty_four_hours_unlock_review_only():
    result = report(wave())
    assert result["recommendation"] == "review_next_wave"
    assert result["automatic_promotion"] is False
    metrics = result["waves"][0]
    assert metrics["requests"] == 50
    assert metrics["reliability"] == 1
    assert metrics["median_completed_s"] == metrics["p95_completed_s"] == 21.5
    assert Decimal(metrics["cost_per_delivered_answer_usd"]) == Decimal("0.01")
    assert metrics["model"]["attempted"] == metrics["model"]["authored"] == 50


@pytest.mark.parametrize("n, minutes", [(49, 1440), (50, 1439)])
def test_both_observation_minima_are_required(n, minutes):
    assert report(wave(n=n, end=START + timedelta(minutes=minutes)))["recommendation"] == "continue_observation"


def test_cohort_can_expand_only_after_first_reviewable_window():
    later = wave(10, start=END, end=END + timedelta(days=1))
    assert report(wave(), later)["recommendation"] == "review_completed_rollout"
    assert report(wave(n=49), later)["recommendation"] == "hold"
    overlap = wave(10, start=END - timedelta(seconds=1), end=END + timedelta(days=1))
    with pytest.raises(ValidationError):
        report(wave(), overlap)
    with pytest.raises(ValidationError):
        report(later)
    with pytest.raises(ValidationError):
        report(wave(), dict(later, account_digests=[*ACCOUNT_IDS[1:], "e" * 64]))


@pytest.mark.parametrize("status, http", [("timeout", None), ("rate_limited", 429), ("error", 503)])
def test_valid_terminal_failures_count_and_trigger_roll_back(status, http):
    data = wave()
    data["requests"][0] = request(status=status, http_status=http, trace=None)
    result = report(data)
    assert result["recommendation"] == "rollback_recommended"
    measurements = result["waves"][0]
    assert measurements["requests"] == 50
    assert measurements["status_counts"][status] == 1
    assert measurements["reliability"] == 0.98
    assert measurements["rollback_triggers"] == ["reliability_below_99_percent"]


def test_http_200_without_terminal_answer_cannot_count_as_completed():
    data = wave()
    data["requests"][0]["trace"]["outcome"] = "truncated"
    with pytest.raises(ValidationError):
        report(data)
    data["requests"][0] = request(status="completed", http_status=429)
    with pytest.raises(ValidationError):
        report(data)


@pytest.mark.parametrize("kind", ["critical_legal_error", "lost_saved_data", "data_exposure"])
def test_confirmed_incident_triggers_immediately(kind):
    data = wave(n=2, end=START + timedelta(hours=1))
    data["incidents"] = [{"kind": kind, "receipt_sha256": "d" * 64}]
    assert report(data)["waves"][0]["rollback_triggers"] == [kind]
    assert report(data)["recommendation"] == "rollback_recommended"


def test_cost_threshold_and_missing_review():
    data = wave()
    data["cost"]["budget_spent_usd"] = "2.01"
    assert report(data)["waves"][0]["rollback_triggers"] == ["budget_exceeded"]
    data["cost"] = None
    assert report(data)["recommendation"] == "hold"
    data = wave()
    data["incidents_reviewed"] = False
    assert report(data)["recommendation"] == "hold"
    data = wave()
    data["capture_complete"] = False
    assert report(data)["recommendation"] == "hold"


def test_repair_authorship_fallback_and_source_only_are_distinct():
    data = wave()
    data["requests"][0]["trace"].update(answer_source="llm_repaired", self_repair_attempted=True,
                                       self_repair_succeeded=True)
    data["requests"][1]["trace"].update(answer_source="symbolic", model_authored=False,
                                       model_fallback=True, self_repair_attempted=True)
    data["requests"][2]["trace"].update(answer_source="evidence_only", model_authored=False,
                                       outcome="fallback", model_fallback=True)
    result = report(data)
    metrics = result["waves"][0]
    assert metrics["reliability"] == 1
    assert metrics["delivered_answers"] == 49
    assert metrics["model"]["eligible"] == metrics["model"]["attempted"] == 50
    assert metrics["model"]["authored"] == 48
    assert metrics["model"]["repair_attempted"] == 2
    assert metrics["model"]["repair_succeeded"] == 1
    assert metrics["model"]["fallback"] == 2
    assert metrics["model"]["evidence_only"] == 1


def test_wrong_runtime_duplicates_outside_window_and_payload_are_rejected():
    data = wave()
    data["runtime_sha256"] = "d" * 64
    with pytest.raises(ValidationError):
        report(data)
    data = wave()
    data["requests"][1]["request_id"] = data["requests"][0]["request_id"]
    with pytest.raises(ValidationError):
        report(data)
    data = wave()
    data["requests"][0]["observed_at"] = (END + timedelta(seconds=1)).isoformat()
    with pytest.raises(ValidationError):
        report(data)
    data = wave()
    data["requests"][0]["trace"]["answer"] = "private"
    with pytest.raises(ValidationError):
        report(data)
    with pytest.raises(ValueError):
        report(wave(), now=START)


def test_no_runtime_approval_pin_mismatch_or_synthetic_gate():
    assert report(wave(), scope="synthetic")["recommendation"] == "synthetic_only"
    assert report(wave(), scope="synthetic")["automatic_promotion"] is False
    bad = {"schema": monitor.SCHEMA, "scope": "live",
           "approval": {"actor": "kien", "runtime_sha256": RUNTIME, "approval_sha256": APPROVAL},
           "waves": [wave()]}
    for pins in ((RUNTIME, "e" * 64), ("e" * 64, APPROVAL)):
        with pytest.raises(ValueError, match="pin"):
            monitor.assess_bytes(json.dumps(bad).encode(), runtime_sha256=pins[0],
                                 approval_sha256=pins[1], now=END)


def test_project_trace_keeps_only_operational_fields():
    raw = deepcopy(request()["trace"])
    raw["interpretation"] = {"text": "student private text"}
    raw["request_id"] = "rps"
    trace = monitor.project_trace(raw)
    assert trace.model_dump() == request()["trace"]
    raw.pop("model_eligible")
    with pytest.raises(ValidationError):
        monitor.project_trace(raw)


def test_cli_writes_hash_bound_report_and_no_private_data_on_invalid(tmp_path, capsys):
    path, output = tmp_path / "input.json", tmp_path / "report.json"
    observed_until = datetime.now(timezone.utc) - timedelta(seconds=1)
    payload = {"schema": monitor.SCHEMA, "scope": "synthetic",
               "approval": {"actor": "kien", "runtime_sha256": RUNTIME, "approval_sha256": APPROVAL},
               "waves": [wave(start=observed_until - timedelta(days=1), end=observed_until)]}
    valid = json.dumps(payload).encode()
    path.write_bytes(valid)
    args = [str(path), "--runtime-sha256", RUNTIME, "--approval-sha256", APPROVAL, "--output", str(output)]
    assert monitor.main(args) == 0
    result = json.loads(output.read_bytes())
    assert result["input_sha256"] == sha256(valid).hexdigest()
    assert ACCOUNT_IDS[0] not in json.dumps(result)
    assert request()["request_id"] not in json.dumps(result)
    assert monitor.main(args) == 2
    malicious = "private learner text"
    path.write_bytes(("{\"schema\":\"x\",\"schema\":\"" + malicious + "\"}").encode())
    assert monitor.main(args) == 2
    messages = capsys.readouterr()
    assert malicious not in messages.err + messages.out



def test_healthy_transport_does_not_hide_missing_model_attempts():
    data = wave()
    data["requests"][0]["trace"].update(answer_source="symbolic", model_attempted=False, model_authored=False)
    result = report(data)
    assert result["recommendation"] == "hold"
    measurements = result["waves"][0]
    assert measurements["reliability"] == 1
    assert measurements["hold_reasons"] == ["eligible_model_attempts_missing"]
    assert measurements["model"]["attempt_rate_on_eligible"] == 0.98


def test_429_and_timeout_still_fail_if_stream_started_with_http_200():
    data = wave()
    data["requests"][0] = request(status="error", http_status=200, trace=None)
    data["requests"][1] = request(i=1, status="timeout", http_status=200, trace=None)
    measurements = report(data)["waves"][0]
    assert measurements["reliability"] == 0.96
    assert measurements["model"]["telemetry_observed"] == 48
    assert measurements["median_completed_s"] == 21.5


def test_greetings_and_source_only_have_no_full_answer_cost_denominator():
    greetings = wave()
    for row in greetings["requests"]:
        row["trace"].update(answer_source="scope_greeting", model_eligible=False, model_attempted=False,
                            model_authored=False)
    measurements = report(greetings)["waves"][0]
    assert measurements["delivered_answers"] == 0
    assert measurements["cost_per_delivered_answer_usd"] is None
    assert measurements["model"]["attempt_rate_on_eligible"] is None


def test_projects_v3_wire_telemetry_for_real_repair_fallback_and_local_reply(server):
    client, worker = server
    repaired = client.post("/api/v1/chat", json=body(as_of="2026-12-14"))
    assert repaired.status_code == 200
    first = monitor.project_trace(repaired.json()["telemetry"])
    assert first.model_eligible and first.model_authored and first.self_repair_succeeded
    assert first.answer_source == "llm_repaired"

    worker.drafts = [BAD_DRAFT] * 2
    fallback = client.post("/api/v1/chat", json=body(as_of="2026-12-14"))
    assert fallback.status_code == 200
    second = monitor.project_trace(fallback.json()["telemetry"])
    assert second.model_fallback and second.self_repair_attempted and not second.model_authored

    local = client.post("/api/v1/chat", json=body("Bạn là ai?", as_of="2026-12-14"))
    assert local.status_code == 200
    third = monitor.project_trace(local.json()["telemetry"])
    assert third.answer_source == "model_identity"
    assert not (third.model_eligible or third.model_attempted or third.model_authored)
