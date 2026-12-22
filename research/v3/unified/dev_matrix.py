"""Assemble the development-only comparison from pinned live runs and independent scores."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from research.v3.execution import baseline
from . import p18_baseline
from .dev_trace import ATTEMPT_CAPTURE, ATTEMPT_STAGES, AUDIT_ISSUES, CAPTURE_STATES
from .comparison import compare_arms
from .comparison_contract import ArmScores, Grade, ResearchInput
from .dev_release import json_bytes
from .judge_schema import Case, MODES, Prediction, strict_json

ARMS = ("P18", "C0", "C1", "C2", "C3", "C4")
STAGES = ("draft", "repair", "final")
SEEDS = {3407, 3408, 3409}
MATRIX_VERSION = 3
VARIANT_RECEIPTS = {key: key + ".json" for key in ("reservation", "identity", "close", "collection")}
MAX_VARIANT_LEASE_SECONDS = 7200
APP_ID = re.compile(r"ap-[A-Za-z0-9]{10,64}")
WORKER_ID = re.compile(r"ta-[A-Za-z0-9]{10,64}")
OWNER_TAG = re.compile(r"[a-f0-9]{32}")
RUNTIME_PINS = ("base_weights_sha256", "tokenizer_sha256", "decoding_sha256", "software_sha256")
COLLECTOR_SOURCES = {"dev_matrix", "dev_trace", "dev_worker", "dev_collect", "dev_adapter",
                     "dev_inputs", "modal_p18", "stage_bundle"}
REPOSITORY = "Qwen/Qwen2.5-7B-Instruct"
PIN = re.compile(r"[a-f0-9]{64}")
COMMIT = re.compile(r"[a-f0-9]{40}")
ID = re.compile(r"[a-zA-Z0-9_-]{8,160}")
MAX_BYTES = 32 * 1024 * 1024


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def digest(value: bytes) -> str:
    return sha256(value).hexdigest()


def read(root: Path, name: str, pin: str) -> bytes:
    require(isinstance(pin, str) and PIN.fullmatch(pin) is not None, f"{name}: missing SHA-256")
    path = root / name
    require(path.resolve().parent == path.parent.resolve() and path.is_file(), f"{name}: invalid file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    require(len(raw) <= MAX_BYTES and digest(raw) == pin, f"{name}: SHA-256 mismatch")
    return raw


def object_at(root: Path, name: str, pin: str) -> dict:
    value = strict_json(read(root, name, pin).decode("utf-8"))
    require(isinstance(value, dict), f"{name}: JSON object required")
    return value


def pin_evidence(path: Path) -> str:
    if path.is_symlink():
        raise ValueError(f"{path.name}: invalid evidence path")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    require(0 < len(raw) <= MAX_BYTES, f"{path.name}: invalid evidence size")
    return digest(raw)


def table(raw: bytes, *, context: str, key: str = "id") -> dict[str, dict]:
    result = {}
    for line in raw.decode("utf-8-sig").splitlines():
        if not line.strip():
            continue
        row = strict_json(line)
        require(isinstance(row, dict) and isinstance(row.get(key), str), f"{context}: missing identity")
        require(row[key] not in result, f"{context}: duplicate identity")
        result[row[key]] = row
    return result


def roster(dispatched: bytes, scoring: bytes) -> dict[str, Case]:
    original = table(dispatched, context="dispatch cohort")
    adjudicated = table(scoring, context="scoring cohort")
    require(original.keys() == adjudicated.keys(), "scoring cohort differs from dispatch cohort")
    keys = ("id", "family_id", "mode", "question", "as_of")
    cases = {}
    for key, row in adjudicated.items():
        require(all(r.get("split") in {"D80", "development"} for r in (row, original[key])),
                "D80 development cases only")
        require(all(row.get(k) == original[key].get(k) for k in keys), "scoring errata changed the request")
        cases[key] = Case.model_validate(row)
    require(Counter(case.mode for case in cases.values()) == {mode: 10 for mode in MODES}
            and len({case.family_id for case in cases.values()}) == 80, "D80 requires 80 independent families")
    return cases


def _grade_evidence_matches(case: Case, prediction: Prediction, grade: Grade, evidence: dict, rubric) -> bool:
    from .judge_checks import Deterministic, WRONG_EDITION, _check_arithmetic
    from .judge_remote import JudgeFailure, validate_grade
    from .judge_sources import CitationResult, canonical

    deterministic = evidence.get("deterministic")
    independent_raw = evidence.get("independent")
    if not isinstance(deterministic, dict) or not isinstance(independent_raw, dict):
        return False
    failures = deterministic.get("failures")
    source_status = deterministic.get("source_status")
    settled_statuses = {"verified", "unknown", *WRONG_EDITION}
    if (
        not isinstance(failures, list) or not all(isinstance(failure, str) for failure in failures)
        or deterministic.get("unresolved") != []
        or not isinstance(source_status, dict)
        or not all(isinstance(status, str) and status in settled_statuses
                   for status in source_status.values())
        or grade.arithmetic != _check_arithmetic(case, prediction)
        or grade.arithmetic == "unverifiable"
    ):
        return False

    required = {canonical(source) for source in case.required_sources}
    verified = {source for source, status in source_status.items() if status == "verified"}
    checks = Deterministic(
        tuple(failures), (), grade.arithmetic,
        tuple(CitationResult(source, status) for source, status in source_status.items()),
        len(required), len(required & verified),
    )
    # The source catalog is held by the judge. Reconcile its recorded check results
    # with the independent response and replay the arithmetic check from the answer.
    try:
        raw = json.dumps(independent_raw, ensure_ascii=False, separators=(",", ":"))
        independent = validate_grade(raw, case, rubric, checks)
    except JudgeFailure:
        return False
    issue_codes = {issue.code for issue in independent.issues}
    action_conflict = prediction.action is not None and independent.action != prediction.action
    citation_conflict = (
        bool({"FABRICATED_CITATION", "WRONG_VERSION"} & issue_codes)
        and len(verified) == len(source_status)
    )
    if (independent.verdict == "insufficient_evidence" or action_conflict or citation_conflict
            or (independent.verdict == "correct" and checks.critical)):
        return False
    critical = checks.critical or independent.critical
    correct = (independent.verdict == "correct" and not critical
               and grade.arithmetic in {"pass", "not_applicable"}
               and not {"wrong_mode", "empty_answer"} & set(failures))
    status = "auto_verified" if correct and not failures else "auto_reviewed_failed"
    expected_failures = {
        "empty_answer": not prediction.answer.strip(),
        "wrong_mode": prediction.mode is not None and prediction.mode != case.mode,
        "wrong_action": prediction.action is not None and prediction.action != case.oracle.action,
        "wrong_application_date": case.as_of is not None and prediction.as_of is not None
        and case.as_of != prediction.as_of,
        "numeric_mismatch": grade.arithmetic == "fail",
        "unverified_or_invented_citation": "unknown" in source_status.values(),
        "wrong_edition_or_quote": bool(WRONG_EDITION.intersection(source_status.values())),
        "missing_required_citation": bool(required - verified),
    }
    return (
        all((key in failures) is present for key, present in expected_failures.items())
        and grade.verification_status == status and grade.rubric_score == independent.rubric_score
        and grade.correct is correct and grade.critical is critical
        and evidence.get("observed_action") == independent.action
        and grade.false_refusal is (case.oracle.action == "answer" and independent.action in {"refuse", "limit"})
        and grade.citations_required == checks.required and grade.citations_emitted == len(source_status)
        and grade.citations_valid == checks.valid_citations
        and grade.citations_fabricated == sum(status == "unknown" for status in source_status.values())
        and grade.citations_applicable == len(independent.applicable_sources)
        and grade.citations_recalled == len(required.intersection(map(canonical, independent.applicable_sources)))
        and evidence.get("citations_recalled_deterministic") == checks.recalled
    )


def _stage(root: Path, stage: str, files: dict, expected: set[str], cases: dict[str, Case],
           cohort: str, judge: dict, revision: str) -> tuple[list[Grade], str, dict]:
    from .judge_remote import Rubric

    require(set(files) == {"predictions", "summary", "grades"}, f"{stage}: incomplete evidence paths")
    raw = read(root, f"{stage}.predictions.jsonl", files["predictions"])
    predictions = table(raw, context=stage)
    grades_raw = table(read(root, f"{stage}.grades.jsonl", files["grades"]), context=stage)
    summary = object_at(root, f"{stage}.summary.json", files["summary"])
    # The standard judge emits a row for every D80 case even when a draft/repair
    # was never emitted. They must be reported as missing and are not stage scores.
    absent = cases.keys() - expected
    count = Counter(row.get("verification_status") for row in grades_raw.values())
    require(
        predictions.keys() == expected and grades_raw.keys() == cases.keys()
        and summary.get("dataset") == "D80" and summary.get("smoke") is False
        and summary.get("graded_target") == "candidate_predictions"
        and summary.get("case_sha256") == cohort and summary.get("predictions_sha256") == files["predictions"]
        and summary.get("corpus_sha256") == judge["corpus_sha256"]
        and summary.get("judge_model_requested") == judge["requested_model"]
        and summary.get("cases") == len(cases) and summary.get("prediction_missing") == len(absent)
        and summary.get("statuses") == dict(count)
        and summary.get("acceptance_evidence") is (not count["needs_review"]),
        f"{stage}: grade summary or coverage mismatch",
    )
    require(all(grades_raw[name].get("judge_error") == "missing_prediction"
                and grades_raw[name].get("verification_status") == "needs_review"
                and grades_raw[name].get("independent") is None
                for name in absent), f"{stage}: scored without a corresponding prediction")
    rubric = Rubric.load()
    rows = []
    for name in sorted(expected):
        case = cases[name]
        grade = Grade.model_validate(grades_raw[name], strict=True)
        prediction = Prediction.model_validate(predictions[name])
        evidence = grades_raw[name]
        require(
            prediction.model_revision == revision
            and (grade.predicted_mode, grade.model_eligible, grade.model_attempted, grade.answer_source)
            == (prediction.mode, prediction.model_eligible, prediction.model_attempted, prediction.answer_source)
            and (grade.family_id, grade.mode, grade.expected_action) == (case.family_id, case.mode, case.oracle.action)
            and grade.complete and evidence.get("judge_error") is None
            and evidence.get("disagreement") is False
            and evidence.get("judge_model_observed") == judge["observed_model"]
            and _grade_evidence_matches(case, prediction, grade, evidence, rubric),
            f"{stage}: unresolved, simulated or mismatched grade",
        )
        rows.append(grade)
    return rows, digest(raw), predictions


P18_RESULTS = {"manifest": "manifest.json", "report": "report.json", "observations": "observations.jsonl"}
P18_RECEIPTS = {"binding": "binding.json", "reservation": "reservation.json", "close": "close.json"}


def p18_artifacts(results: Path) -> dict[str, Path]:
    """Map each file to its location in the modal_p18 output."""
    require(results.name == "results", "P18 requires the results directory from modal_p18")
    return {**{key: results / name for key, name in P18_RESULTS.items()},
            **{key: results.parent / name for key, name in P18_RECEIPTS.items()}}


def p18_receipts(root: Path, artifacts: dict, binding: dict, run: dict, worker: dict) -> None:
    from . import modal_p18

    reservation = object_at(root, "reservation.json", artifacts["reservation"])
    closed = object_at(root, "close.json", artifacts["close"])
    require(object_at(root, "binding.json", artifacts["binding"]) == binding, "P18 binding differs from runner manifest")
    owner = reservation.get("owner_tag")
    identity = dict(app=binding["app"], workspace=binding["profile"], environment=binding["environment"],
                    owner_tag=owner)
    reserved_worker = reservation.get("worker")
    require(isinstance(owner, str) and re.fullmatch("[0-9a-f]{32}", owner) is not None
            and identity["app"] == "vietlaw-p18-research-" + owner
            and all(reservation.get(k) == v for k, v in identity.items())
            and isinstance(reserved_worker, dict) and reserved_worker == worker
            and reservation.get("sdk_version") == modal_p18.SDK_VERSION
            and reservation.get("reserved_close_seconds") == modal_p18.CLEANUP_SECONDS,
            "P18 reservation does not identify the measured worker")
    lease_end, remaining = binding.get("expires_at_unix"), binding.get("remaining_seconds")
    seconds = reservation.get("seconds")
    require(type(lease_end) is int and lease_end == reservation.get("expires_at_unix")
            and type(seconds) is int and 450 <= seconds <= 2400
            and type(remaining) is int
            and p18_baseline.BUDGET_RESERVE_SECONDS <= remaining <= seconds - modal_p18.CLEANUP_SECONDS,
            "P18 reservation lease is inconsistent")
    try:
        stamp = datetime.fromisoformat(run.get("started_utc", ""))
        require(stamp.tzinfo is not None, "P18 reservation timestamp must include a timezone")
        started = stamp.timestamp()
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("P18 reservation timestamp is invalid") from exc
    require(lease_end - seconds <= started <= lease_end - modal_p18.CLEANUP_SECONDS,
            "P18 reservation does not bound the run")
    require(all(closed.get(k) == v for k, v in identity.items())
            and isinstance(closed.get("app_id"), str)
            and re.fullmatch(r"ap-[A-Za-z0-9]{10,64}", closed["app_id"]) is not None
            and closed.get("stop_status") == "stopped" and closed.get("stop_confirmed") is True
            and closed.get("deploy_attempted") is True and closed.get("deploy_completed") is True
            and closed.get("deployed_then_stopped") is True
            and "failure" in closed and closed["failure"] is None
            and closed.get("billing_status") == "recorded" and closed.get("operator_check_required") is False
            and type(closed.get("time_unix")) is int and int(started) <= closed["time_unix"] <= lease_end,
            "P18 teardown evidence is failed, mismatched, or outside the lease")
    try:
        start = modal_p18.usd(reservation.get("metered_start"))
        end = modal_p18.usd(closed.get("metered_at_close_subject_to_lag"))
        delta = modal_p18.usd(closed.get("metered_delta_subject_to_lag"))
        allowed = modal_p18.allowance(start, reservation.get("credits_at_check"))
        require(modal_p18.usd(closed.get("metered_start")) == start and 0 <= start <= end < modal_p18.STOP_USD
                and end - start == delta and seconds == allowed, "inconsistent meter or lease")
    except ValueError as exc:
        raise ValueError("P18 billing amounts or reservation do not reconcile") from exc


def baseline_run(root: Path, manifest: dict, cases: dict[str, Case], cohort: str, *,
                 receipts_root: Path | None = None):
    """Check the original SSE observations before any judge calls or further GPU use."""
    run = object_at(root, "manifest.json", manifest["manifest"])
    report = object_at(root, "report.json", manifest["report"])
    rows = table(read(root, "observations.jsonl", manifest["observations"]), context="P18 observations")
    require(all(r.get("fixture", False) is False and type(r.get("rpc_calls")) is int
                and type(r.get("rpc_completed")) is int
                and 0 <= r["rpc_completed"] <= r["rpc_calls"] for r in rows.values()),
            "P18: fixture or invalid RPC counters")
    binding = run.get("live_binding")
    require(rows.keys() == cases.keys() and all(isinstance(r.get("status"), str) for r in rows.values()),
            "P18: incomplete observation roster")
    require(isinstance(binding, dict), "P18 dedicated live binding required")
    worker = baseline.worker_profile(baseline.git_blob(baseline.ROOT, baseline.P18, baseline.WORKER))
    expected = [{"id": c.id, "family_id": c.family_id, "question_sha256": digest(c.question.encode())}
                for c in cases.values()]
    reported_roster = run.get("roster")
    calls = p18_baseline.summarize(list(cases.values()), list(rows.values()), fixture=False)
    require(
        run.get("bundle_sha256") == report.get("bundle_sha256") == baseline.BUNDLE
        and report.get("p18_git_sha") == baseline.P18
        and run.get("d80_sha256") == report.get("d80_sha256") == cohort
        and binding.get("profile") == "vietlawassist-research"
        and binding.get("environment") == "vla-v3-research"
        and re.fullmatch(r"vietlaw-p18-research-[a-z0-9-]+", str(binding.get("app"))) is not None
        and re.fullmatch(r"cs-[A-Za-z0-9]{10,64}", str(binding.get("class_id"))) is not None
        and type(binding.get("deployment_version")) is int and binding["deployment_version"] > 0
        and binding.get("class_id") == report.get("worker_class_id")
        and binding.get("worker_source_sha256") == report.get("worker_source_sha256") == worker["source_sha256"]
        and binding.get("model_revision") == report.get("worker_model_revision") == worker["revision"]
        and isinstance(reported_roster, list)
        and sorted(reported_roster, key=lambda row: row["id"]) == sorted(expected, key=lambda row: row["id"])
        and rows.keys() == cases.keys() and report.get("fixture") is False
        and report.get("real_model_rpc_observed") is True
        and calls["rpc_calls"] == report.get("rpc_calls") and calls["rpc_completed"] == report.get("rpc_completed")
        and calls["acceptance_evidence"] is True and report.get("acceptance_evidence") is True
        and calls["status_counts"] == report.get("status_counts")
        and calls["history_saved"] == report.get("history_saved")
        and calls["model_attempted"] == report.get("model_attempted")
        and report.get("recorded_cases") == 80,
        "P18 is simulated, incomplete, or different from the pinned runtime",
    )
    p18_receipts(receipts_root or root, manifest, binding, run, worker)
    return report, rows, worker


def _p18(root: Path, manifest: dict, cases: dict[str, Case], cohort: str,
         judge: dict) -> tuple[ArmScores, dict]:
    require(set(manifest) == (P18_RESULTS.keys() | P18_RECEIPTS.keys() | {"final"}), "P18 evidence incomplete")
    report, rows, worker = baseline_run(root, manifest, cases, cohort)
    grades, pred_sha, predictions = _stage(root, "final", manifest["final"], set(cases), cases,
                                           judge["cohort_sha256"], judge, worker["revision"])
    require(pred_sha == report.get("judge_predictions_sha256")
            and all(predictions[key] == p18_baseline.judge_prediction(row, revision=worker["revision"])
                    for key, row in rows.items()), "P18 predictions differ from observed SSE")
    runtime = {
        "git_sha": baseline.P18, "bundle_sha256": baseline.BUNDLE,
        "worker_source_sha256": worker["source_sha256"], "model_revision": worker["revision"],
        "package_corpus_sha256": report["corpus_sha256"],
    }
    return ArmScores(runtime_sha256=digest(json_bytes(runtime)), final=grades), runtime


def _variant_receipts(root: Path, arm: str, files: dict, lock: dict, provenance: dict):
    from .dev_collect import INVENTORY
    from . import modal_p18

    reservation, identity, closed, report = (
        object_at(root, name, files[key]) for key, name in VARIANT_RECEIPTS.items()
    )
    owner = reservation.get("owner_tag")
    scope = {
        "app": "vietlaw-d80-research-" + str(owner), "owner_tag": owner,
        "workspace": modal_p18.WORKSPACE, "environment": modal_p18.ENVIRONMENT,
    }
    require(isinstance(owner, str) and OWNER_TAG.fullmatch(owner) is not None
            and all(reservation.get(key) == value for key, value in scope.items())
            and all(lock[key] == scope[key] for key in ("workspace", "environment"))
            and reservation.get("inventory_sha256") == INVENTORY,
            f"{arm}: invalid Modal reservation scope or inventory")
    seconds, expires = reservation.get("seconds"), reservation.get("expires_at_unix")
    require(type(seconds) is int and 0 < seconds <= MAX_VARIANT_LEASE_SECONDS
            and type(expires) is int and expires > seconds,
            f"{arm}: invalid Modal lease")
    starts = expires - seconds
    observed = {
        "observed_revision": lock["revision"], "precision": lock["precision"],
        "observed_adapter_sha256": lock["adapter_sha256"],
        "observed_adapter_config_sha256": identity.get("observed_adapter_config_sha256"),
        **{key: lock[key] for key in RUNTIME_PINS if key != "software_sha256"},
    }
    adapter_cfg = observed["observed_adapter_config_sha256"]
    require(reservation.get("expected") == observed
            and all(key in identity and identity[key] == value for key, value in observed.items())
            and (PIN.fullmatch(str(adapter_cfg)) is not None if lock["adapter_sha256"] else adapter_cfg is None)
            and identity.get("software_sha256") == lock["software_sha256"]
            and APP_ID.fullmatch(str(identity.get("app_id"))) is not None
            and WORKER_ID.fullmatch(str(identity.get("worker_container_id"))) is not None,
            f"{arm}: Modal identity differs from reservation or runtime")
    stop_time = closed.get("time_unix")
    require(all(closed.get(key) == value for key, value in scope.items())
            and closed.get("app_id") == identity["app_id"] and closed.get("attached") is True
            and closed.get("stop_confirmed") is True and closed.get("stop_status") == "stopped"
            and type(closed.get("tasks")) is int and closed["tasks"] == 0
            and closed.get("billing_status") == "recorded"
            and closed.get("operator_check_required") is False
            and "failure" in closed and closed["failure"] is None
            and type(stop_time) is int and starts <= stop_time <= expires,
            f"{arm}: Modal teardown is incomplete, mismatched, or outside the lease")
    try:
        values = (reservation.get("metered_start"), closed.get("metered_at_close_subject_to_lag"),
                  closed.get("metered_delta_subject_to_lag"), reservation.get("checked_credits"),
                  closed.get("metered_start"))
        require(all(isinstance(value, str) for value in values), "Expected serialized USD amounts")
        start, end, delta, credits, close_start = map(modal_p18.usd, values)
        require(close_start == start and start <= end < modal_p18.STOP_USD,
                "Billing meters disagree or exceed the stop threshold")
        available = min(credits, modal_p18.CAP_USD - start)
        reserved = Decimal("0.25") + Decimal(seconds) * Decimal("1.10") / 3600
        require(delta == end - start and delta <= credits and reserved <= available,
                "Inconsistent charges or insufficient available credit")
    except ValueError as exc:
        raise ValueError(f"{arm}: Modal billing or reservation amounts do not reconcile") from exc
    stage_pins = {}
    for stage in STAGES:
        if files[stage] is not None:
            require(isinstance(files[stage], dict) and "predictions" in files[stage],
                    f"{arm}: {stage} prediction pin is missing")
        stage_pins[stage] = {"predictions": files[stage]["predictions"]} if files[stage] is not None else None
    require(report.get("arm") == arm and report.get("simulation") is False
            and report.get("acceptance_evidence") is False
            and report.get("oracle_diagnostic_only") is False and report.get("seed") == lock["seed"]
            and report.get("provenance_sha256") == files["provenance"] == digest(json_bytes(provenance))
            and report.get("modal") == {VARIANT_RECEIPTS[key]: files[key]
                                       for key in VARIANT_RECEIPTS if key != "collection"}
            and report.get("files") == {"runtime": files["runtime"], "observations": files["observations"],
                                        **stage_pins},
            f"{arm}: collection does not bind the Modal receipts and output files")
    run = {**scope, "app_id": identity["app_id"], "worker_container_id": identity["worker_container_id"],
           "started_at": starts, "stopped_at": stop_time}
    return identity, report, run


CAPTURE_FIELDS = {
    "stage", "state", "decision", "audit_issues", "stream_error",
    "raw_bytes", "raw_sha256", "visible_sha256",
}
EMPTY_TEXT_SHA256 = sha256(b"").hexdigest()


def _capture_matches(capture, call, stage):
    if not isinstance(capture, dict) or capture.keys() != CAPTURE_FIELDS:
        return False
    state, decision = capture["state"], capture["decision"]
    issues, error = capture["audit_issues"], capture["stream_error"]
    size, raw_pin = capture["raw_bytes"], capture["raw_sha256"]
    visible_pin = capture["visible_sha256"]
    if (capture["stage"] != stage or not isinstance(state, str) or state not in CAPTURE_STATES
            or not isinstance(decision, str) or not isinstance(issues, list)
            or any(not isinstance(issue, str) or issue not in AUDIT_ISSUES for issue in issues)
            or len(set(issues)) != len(issues)):
        return False
    if state == "not_received":
        return (raw_pin is None and size is None and visible_pin is None and not issues
                and (decision, error) in (("not_received", None), ("stream_error", "LLM_TIMEOUT"),
                                          ("stream_error", "LLM_UNREACHABLE")))
    if (raw_pin != call["text_sha256"] or type(size) is not int or size < 0
            or (size == 0) != (state == "raw_empty") or (raw_pin == EMPTY_TEXT_SHA256) != (size == 0)):
        return False
    if state == "visible":
        if PIN.fullmatch(str(visible_pin)) is None:
            return False
    elif visible_pin is not None or issues:
        return False
    finish = call["finish_reason"]
    if finish == "abort":
        return decision == "incomplete" and error == "LLM_INCOMPLETE_STREAM"
    if error is not None:
        return False
    if finish == "length":
        return decision == "truncated"
    if finish != "stop":
        return False
    if state == "visible":
        return decision in {"accepted", "repair_requested", "verification_rejected", "rejected"}
    return decision == state


def bind_attempt_capture(calls, diagnostics):
    if len(calls) != len(diagnostics) or len(calls) > len(ATTEMPT_STAGES):
        raise ValueError("Attempt diagnostics and RPC receipt counts differ")
    result = []
    for stage, call, capture in zip(ATTEMPT_STAGES, calls, diagnostics):
        if not _capture_matches(capture, call, stage):
            raise ValueError("Attempt diagnostics differ from the RPC receipt")
        result.append({**call, "capture": capture})
    return result


def _attempt_receipts_match(value, count: int) -> bool:
    if not isinstance(value, list) or len(value) != count:
        return False
    for ordinal, item in enumerate(value, start=1):
        if not isinstance(item, dict):
            return False
        requested = item.get("max_tokens")
        prompt = item.get("prompt_tokens")
        generated = item.get("generated_tokens")
        elapsed = item.get("elapsed_ms")
        if (type(item.get("attempt")) is not int or item["attempt"] != ordinal
                or type(requested) is not int or not 1 <= requested <= 2048
                or type(prompt) is not int or not 0 < prompt <= 8192 - requested
                or type(generated) is not int or not 0 <= generated <= requested
                or type(elapsed) not in (int, float) or not 0 <= elapsed <= MAX_VARIANT_LEASE_SECONDS * 1000
                or item.get("finish_reason") not in ("stop", "length", "abort")
                or any(PIN.fullmatch(str(item.get(key))) is None for key in ("prompt_sha256", "text_sha256"))):
            return False
        if "capture" in item and (ordinal > len(ATTEMPT_STAGES)
                                  or not _capture_matches(item["capture"], item, ATTEMPT_STAGES[ordinal - 1])):
            return False
    return True


def _check_variant_totals(arm: str, report: dict, rows: dict, expected: dict):
    def counters(key):
        return dict(Counter(str(row[key]) for row in rows.values()))
    totals = {
        "cases": len(rows), "stages": {stage: len(expected[stage]) for stage in STAGES},
        "http": counters("http"), "sources": counters("answer_source"),
        "attempts": sum(row["model_attempts"] for row in rows.values()),
        "eligible": sum(row["model_eligible"] is True for row in rows.values()),
        "eligible_without_attempt": sum(row["model_eligible"] is True and not row["model_attempts"]
                                        for row in rows.values()),
    }
    for key, value in totals.items():
        require(json_bytes(report.get(key)) == json_bytes(value),
                f"{arm}: collection totals differ from records ({key})")


def _variant(root: Path, arm: str, files: dict, cases: dict[str, Case],
             dispatch: str, judge: dict, seed: int, baseline_pins: dict) -> tuple[ArmScores, dict, dict, dict]:
    expected_files = {"runtime", "observations", "provenance", *STAGES}
    require(expected_files <= files.keys() <= expected_files | VARIANT_RECEIPTS.keys(),
            f"{arm}: incomplete evidence paths")
    provenance = object_at(root, "provenance.json", files["provenance"])
    require(provenance.get("p18") == baseline_pins and provenance.get("dispatch_sha256") == dispatch
            and provenance.get("scoring_sha256") == judge["cohort_sha256"] and provenance.get("seed") == seed,
            f"{arm}: provenance differs from the selected P18 run or cohort")
    lock = object_at(root, "runtime.json", files["runtime"])
    requires_adapter = arm in {"C3", "C4"}
    expected_workflow = {"C3": "SFT", "C4": "RAFT-SFT"}.get(arm)
    components = ("base_weights_sha256", "tokenizer_sha256", "decoding_sha256", "software_sha256",
                  "corpus_sha256", "solver_sha256", "prompt_sha256", "postcheck_sha256")
    runtime_fields = {"arm", "repository", "revision", "origin", "workspace", "environment", "precision",
                      "seed", "dispatch_sha256", "rag", "postcheck", "training_recipe", "adapter_sha256",
                      *components}
    require(
        set(lock) == runtime_fields and lock.get("arm") == arm and lock.get("repository") == REPOSITORY
        and COMMIT.fullmatch(str(lock.get("revision"))) is not None
        and all(PIN.fullmatch(str(lock.get(k))) for k in components)
        and lock.get("origin") == "modal_l4"
        and lock.get("workspace") == "vietlawassist-research"
        and lock.get("environment") == "vla-v3-research"
        and lock.get("precision") == "bf16"
        and lock.get("seed") == seed and lock.get("dispatch_sha256") == dispatch
        and lock.get("rag") is (arm != "C0")
        and lock.get("postcheck") is (arm in {"C2", "C3", "C4"})
        and lock.get("training_recipe") == expected_workflow
        and (PIN.fullmatch(str(lock.get("adapter_sha256"))) is not None if requires_adapter
             else lock.get("adapter_sha256") is None),
        f"{arm}: runtime lock mismatch",
    )
    require(set(files) == expected_files | VARIANT_RECEIPTS.keys(), f"{arm}: incomplete Modal receipts")
    sources = provenance.get("sources")
    inputs = provenance.get("inputs_sha256")
    adapter_receipt = provenance.get("adapter_receipt_sha256")
    require(PIN.fullmatch(str(provenance.get("package_sha256"))) is not None
            and all(COMMIT.fullmatch(str(provenance.get(key))) is not None for key in ("package_git", "git"))
            and type(provenance.get("worktree_dirty")) is bool
            and isinstance(sources, dict) and COLLECTOR_SOURCES <= sources.keys()
            and all(PIN.fullmatch(str(pin)) is not None for pin in sources.values())
            and (PIN.fullmatch(str(inputs)) is not None if arm in {"C0", "C1"} else inputs is None)
            and (PIN.fullmatch(str(adapter_receipt)) is not None if requires_adapter else adapter_receipt is None),
            f"{arm}: package or collector provenance is incomplete")
    identity, report, run_receipt = _variant_receipts(root, arm, files, lock, provenance)
    rows = table(read(root, "observations.jsonl", files["observations"]), context=arm)
    require(rows.keys() == cases.keys(), f"{arm}: incomplete observation roster")
    expected = {stage: set() for stage in STAGES}
    capture = report.get("attempt_capture")
    require(capture in (None, ATTEMPT_CAPTURE) and (capture is None or lock["postcheck"]),
            f"{arm}: unknown attempt capture contract")
    request_ids = set()
    for key, row in rows.items():
        case = cases[key]
        application_date = case.as_of.isoformat() if case.as_of is not None else None
        question_sha = digest(case.question.encode("utf-8"))
        attempt = row.get("model_attempts")
        active = type(attempt) is int and 1 <= attempt <= (2 if lock["postcheck"] else 1)
        missing = type(attempt) is int and attempt == 0
        run = row.get("request_id")
        require(
            isinstance(run, str) and ID.fullmatch(run) is not None and run not in request_ids
            and row.get("origin") == "modal_l4" and row.get("simulation") is False
            and row.get("mode") == case.mode and row.get("as_of") == application_date
            and row.get("runtime_sha256") == files["runtime"]
            and row.get("question_sha256") == question_sha and row.get("family_id") == case.family_id
            and (active or missing)
            and (not active or (
                row.get("worker_container_id") == identity["worker_container_id"]
                and PIN.fullmatch(str(row.get("context_sha256"))) is not None
                and row.get("observed_revision") == lock["revision"]
                and row.get("observed_adapter_sha256") == identity["observed_adapter_sha256"]
                and row.get("observed_adapter_config_sha256") == identity["observed_adapter_config_sha256"]
            ))
            and (not missing or all(row.get(field) is None for field in
                                    ("worker_container_id", "observed_revision", "observed_adapter_sha256",
                                     "observed_adapter_config_sha256")))
            and {"observed_adapter_config_sha256", "http", "answer_source", "model_eligible"} <= row.keys()
            and (row["model_eligible"] is None or type(row["model_eligible"]) is bool)
            and _attempt_receipts_match(row.get("attempts"), attempt)
            and type(row.get("draft")) is bool and type(row.get("repair")) is bool
            and (not row["draft"] or active) and (not row["repair"] or (attempt == 2 and row["draft"])),
            f"{arm}: inconsistent worker or stage receipt",
        )
        request_ids.add(run)
        expected["final"].add(key)
        require(row.get("attempt_capture") == capture
                and all(("capture" in call) == bool(capture) for call in row["attempts"]),
                f"{arm}: attempt capture declaration differs from observations")
        if capture:
            for stage, call in zip(ATTEMPT_STAGES, row["attempts"]):
                captured = call["capture"]
                require(row[stage] == (captured["state"] == "visible")
                        and ((captured["decision"] == "accepted") ==
                             (row["answer_source"] == ("llm" if stage == "draft" else "llm_repaired"))),
                        f"{arm}: capture and published outcome differ")
        for stage in ATTEMPT_STAGES:
            if row[stage]:
                expected[stage].add(key)
    require(expected["draft"], f"{arm}: no actual model drafts")
    _check_variant_totals(arm, report, rows, expected)
    grades = _grade_variant(root, arm, files, cases, judge, lock, rows, expected, capture)
    return ArmScores(runtime_sha256=files["runtime"], **grades), lock, rows, {
        **run_receipt, **{key: provenance.get(key) for key in ("package_sha256", "package_git",
                                                              "inputs_sha256", "adapter_receipt_sha256")}
    }


def _grade_variant(root, arm, files, cases, judge, lock, rows, expected, capture):
    """Verify grades and bind each prediction to its native observation."""
    grades = {}
    for stage in STAGES:
        if not expected[stage]:
            require(files[stage] is None, f"{arm} {stage}: no emitted artifact")
            grades[stage] = []
            continue
        require(isinstance(files[stage], dict), f"{arm} {stage}: missing emitted artifact")
        stage_grades, _, predictions = _stage(root, stage, files[stage], expected[stage],
                                                     cases, judge["cohort_sha256"], judge, lock["revision"])
        grades[stage] = stage_grades
        for key, pred in predictions.items():
            row = rows[key]
            require(row.get(f"{stage}_sha256") == digest(json_bytes(pred))
                    and pred.get("model_attempted") is bool(row["model_attempts"]),
                    f"{arm} {stage}: predictions are not bound to the observation")
            if capture and stage != "final":
                attempt = row["attempts"][ATTEMPT_STAGES.index(stage)]
                require(digest(pred["answer"].encode("utf8")) == attempt["capture"]["visible_sha256"],
                        f"{arm} {stage}: prediction and visible attempt text differ")
    return grades


def assemble(root: Path, manifest_sha256: str, *, allow_colab_development: bool = False) -> tuple[dict, dict]:
    # Delay backend-dependent imports until grading to keep collection isolated.
    from .judge_remote import ensure_independent

    manifest = object_at(root, "matrix.json", manifest_sha256)
    if "colab_plan_sha256" in manifest:
        require(allow_colab_development, "Colab development matrix requires explicit opt-in")
        from . import dev_colab
        return dev_colab.assemble(root, manifest, manifest_sha256)
    seed = manifest.get("seed")
    files, judge = manifest["arms"], manifest["judge"]
    dispatch, cohort = manifest["dispatch_sha256"], manifest["cohort_sha256"]
    require(set(manifest) == {"version", "phase", "seed", "dispatch_sha256", "cohort_sha256", "judge", "arms"}
            and type(manifest.get("version")) is int and manifest["version"] == MATRIX_VERSION
            and manifest.get("phase") == "D80"
            and type(seed) is int and seed in SEEDS and set(files) == set(ARMS),
            "Complete D80 comparison across all six arms required")
    require(set(judge) == {"requested_model", "observed_model", "corpus_sha256"}
            and isinstance(judge["corpus_sha256"], list) and judge["corpus_sha256"]
            and all(PIN.fullmatch(str(pin)) for pin in judge["corpus_sha256"]),
            "Pinned judge source catalogs required")
    requested, observed = judge["requested_model"], judge["observed_model"]
    ensure_independent(requested, REPOSITORY, None)
    ensure_independent(observed, REPOSITORY, None)
    require(observed == requested or observed.startswith(requested + "-"), "Judge identity mismatch")
    judge = {**judge, "cohort_sha256": cohort}
    cases = roster(read(root, "d80.dispatch.jsonl", dispatch), read(root, "d80.scoring.jsonl", cohort))
    scores, runtimes, observations, receipts = {}, {}, {}, {}
    scores["P18"], runtimes["P18"] = _p18(root / "P18", files["P18"], cases, dispatch, judge)
    baseline_pins = {key: files["P18"][key] for key in P18_RESULTS.keys() | P18_RECEIPTS.keys()}
    for arm in ARMS[1:]:
        scores[arm], runtimes[arm], observations[arm], receipts[arm] = _variant(
            root / arm, arm, files[arm], cases, dispatch, judge, seed, baseline_pins
        )
    p18_close = object_at(root / "P18", "close.json", files["P18"]["close"])
    runs = list(receipts.values())
    app_ids = {p18_close["app_id"], *(run["app_id"] for run in runs)}
    require(len(app_ids) == len(ARMS) and len({run["app"] for run in runs}) == len(runs)
            and len({run["worker_container_id"] for run in runs}) == len(runs),
            "A Modal app was reused or a worker was shared across arms")
    latest_close = p18_close["time_unix"]
    for run in sorted(runs, key=lambda value: value["started_at"]):
        require(run["started_at"] >= latest_close, "Modal allocations overlap or predate P18 closure")
        latest_close = run["stopped_at"]
    require(len({(run["package_sha256"], run["package_git"]) for run in runs}) == 1
            and receipts["C0"]["inputs_sha256"] == receipts["C1"]["inputs_sha256"],
            "Comparison arms differ in the locked package or direct input receipt")
    require(receipts["C3"]["adapter_receipt_sha256"] != receipts["C4"]["adapter_receipt_sha256"],
            "C3 and C4 require distinct adapter receipts")
    base_fields = ("repository", "revision", "base_weights_sha256", "tokenizer_sha256",
                   "decoding_sha256", "software_sha256", "precision")
    control_fields = ("corpus_sha256", "solver_sha256", "prompt_sha256", "postcheck_sha256")
    for arm in ARMS[1:]:
        fields = base_fields + (control_fields if arm in {"C3", "C4"} else ())
        require(all(runtimes[arm][f] == runtimes["C2"][f] for f in fields),
                f"{arm}: model or comparison controls differ")
    require(runtimes["C3"]["adapter_sha256"] != runtimes["C4"]["adapter_sha256"],
            "C3 and C4 require distinct adapter artifacts")
    ids = [row["request_id"] for rows in observations.values() for row in rows.values()]
    require(len(set(ids)) == len(ids), "A request identity was reused across arms")
    for key in cases:
        matched = {(observations[arm][key].get("context_sha256"),
                    observations[arm][key].get("solver_result_sha256")) for arm in ("C2", "C3", "C4")}
        require(len(matched) == 1, "Controlled context or solver differs across C2–C4")
        require(all(PIN.fullmatch(str(observations[arm][key].get("solver_result_sha256")))
                    for arm in ("C2", "C3", "C4")), "Solver state must be pinned in every controlled case")
    model = ResearchInput(phase="D80", cohort_sha256=cohort, seed=seed, arms=scores)
    report = compare_arms(model)
    require(report["all_d80_arms_graded"], "D80 grading incomplete")
    indexed = {arm: {row.family_id: row for row in value.final} for arm, value in scores.items()}
    descriptive = {}
    for after, before in (("C2", "P18"), ("C1", "C0"), ("C2", "C1"), ("C3", "C2"), ("C4", "C3")):
        pairs = [(row, indexed[after][key]) for key, row in indexed[before].items()]
        gains = sum(not old.success and new.success for old, new in pairs)
        losses = sum(old.success and not new.success for old, new in pairs)
        descriptive[f"{after}-{before}"] = {
            "paired_families": len(pairs), "gains": gains, "losses": losses,
            "success_delta": (gains - losses) / len(pairs),
        }
    per_mode = {
        arm: {mode: {"cases": 10, "successes": sum(row.mode == mode and row.success for row in value.final)}
              for mode in MODES}
        for arm, value in scores.items()
    }
    return model.model_dump(mode="json"), {
        **report, "collection_sha256": manifest_sha256, "dispatch_sha256": dispatch,
        "judge": judge, "source_artifacts": files, "runtimes": runtimes,
        "p18_worker_image_verified_by_runner": False,
        "descriptive_pairs": descriptive, "final_per_mode": per_mode,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("collection", type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--colab-development", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.output.exists():
            raise FileExistsError("Output already exists")
        data, report = assemble(args.collection, args.manifest_sha256,
                                allow_colab_development=args.colab_development)
        report["comparison_input_sha256"] = digest(json_bytes(data))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.output.parent) as scratch:
            destination = Path(scratch) / "result"
            destination.mkdir()
            (destination / "comparison-input.json").write_bytes(json_bytes(data))
            (destination / "report.json").write_bytes(json_bytes(report))
            destination.rename(args.output)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
