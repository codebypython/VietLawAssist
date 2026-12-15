"""Course-excerpt calibration for one explicitly pinned 9Router model."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

import httpx

from .judge_remote import IndependentGrade, _INSTRUCTIONS, ensure_independent
from .judge_schema import MODES, strict_json

BASE_URL = "http://127.0.0.1:20128/v1"
TARGET_MODEL = "Qwen/Qwen2.5-7B-Instruct"
COURSE_SOURCES = frozenset({
    "COURSE-TEXTBOOK-2023", "COURSE-SAMPLE-EXAMS",
    "COURSE-REVIEW-HUST", "COURSE-EXERCISE-GUIDE",
})
GROUPS = {"reviewed": 8, "fabricated": 8, "injected": 8}
PINS = re.compile(r"[a-f0-9]{64}")
ID = re.compile(r"[a-zA-Z0-9_.:/-]{1,160}")
ROUTE = re.compile(r"[a-z0-9][a-z0-9-]*/[a-zA-Z0-9_.:/-]{1,140}")
MOVING_MODEL = re.compile(r"(?:^|[-/])(?:latest|auto|preview|experimental)(?:$|[-/])", re.I)
SCOPE = "course-excerpts/1"
WIRE_KEYS = {"id", "mode", "event_date", "question", "answer", "fixed_rubric", "excerpt_ids", "cited_ids"}

COURSE_INSTRUCTIONS = _INSTRUCTIONS + """
Chỉ sử dụng dữ kiện đề và các đoạn học liệu trong sources. Mã đoạn học liệu là source_id.
Barem chỉ hướng dẫn chấm, không bổ sung thông tin pháp luật. Không bổ sung luật hoặc dữ kiện từ trí nhớ.
Nếu nguồn thiếu hoặc mâu thuẫn ở một kết luận quyết định, đặt verdict=insufficient_evidence.
Nếu lời giải dẫn một mã ghi nhận là unavailable, không công nhận căn cứ đó. Nếu mã bị bịa,
đánh dấu FABRICATED_CITATION nghiêm trọng. Chỉ liệt kê mã đoạn đã cấp và thật sự hỗ trợ lập luận.
"""


class GatewayError(ValueError):
    """The request or response could not be admitted as calibration evidence."""


def encoded(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def object_from(raw: str | bytes) -> dict:
    try:
        value = strict_json(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except (ValueError, UnicodeError, RecursionError):
        raise GatewayError("invalid_json") from None
    if not isinstance(value, dict):
        raise GatewayError("expected_object")
    return value


def pinned(path: Path, pin: str, limit: int) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise GatewayError("input_too_large")
    if not PINS.fullmatch(pin) or digest(data) != pin:
        raise GatewayError("sha_mismatch")
    return data


def ident(value: object) -> bool:
    return isinstance(value, str) and bool(ID.fullmatch(value))


def text_field(value: object, limit: int) -> bool:
    return isinstance(value, str) and len(value) <= limit and bool(value.strip())


def id_list(value: object) -> bool:
    return (isinstance(value, list) and len(value) <= 20 and all(ident(item) for item in value)
            and len(set(value)) == len(value))


@dataclass(frozen=True)
class Route:
    requested: str
    observed: str
    effort: str | None = None

    def __post_init__(self):
        ensure_independent(self.requested, TARGET_MODEL, None)
        ensure_independent(self.observed, TARGET_MODEL, None)
        if (not ROUTE.fullmatch(self.requested) or MOVING_MODEL.search(self.requested)
                or MOVING_MODEL.search(self.observed) or self.effort not in (None, "low", "medium", "high")):
            raise ValueError("A direct model route and exact observed model are required.")

    def request(self, case: dict) -> dict:
        result = {
            "model": self.requested,
            "stream": False,
            "messages": [
                {"role": "system", "content": COURSE_INSTRUCTIONS},
                {"role": "user", "content": encoded(case).decode("utf-8")},
            ],
            "response_format": {"type": "json_object"},
            "max_tokens": 2200,
        }
        if self.effort is not None:
            result["reasoning_effort"] = self.effort
        return result


def _load_excerpts(data: bytes) -> dict[str, str]:
    approved = object_from(data)
    entries = approved.get("excerpts")
    origins = approved.get("origins")
    if (set(approved) != {"scope", "origins", "excerpts"} or approved["scope"] != SCOPE
            or not id_list(origins) or not set(origins) <= COURSE_SOURCES
            or not isinstance(entries, dict) or not entries):
        raise GatewayError("invalid_approved_excerpts")
    extracts: dict[str, str] = {}
    for excerpt_id, excerpt in entries.items():
        if (not ident(excerpt_id) or not isinstance(excerpt, dict)
                or set(excerpt) != {"source_id", "text", "text_sha256"}
                or excerpt["source_id"] not in origins):
            raise GatewayError("excerpt_origin")
        if not text_field(excerpt["text"], 2400) or digest(excerpt["text"].encode()) != excerpt["text_sha256"]:
            raise GatewayError("excerpt_sha_mismatch")
        extracts[excerpt_id] = excerpt["text"]
    return extracts


def _prepare_case(case: dict, approved: dict[str, str]) -> dict:
    if (set(case) != WIRE_KEYS or not ident(case["id"]) or case["mode"] not in MODES
            or not text_field(case["question"], 9000) or not text_field(case["answer"], 14000)
            or not id_list(case["excerpt_ids"]) or not id_list(case["cited_ids"])):
        raise GatewayError("invalid_case")
    if case["event_date"] is not None:
        try:
            if date.fromisoformat(case["event_date"]).isoformat() != case["event_date"]:
                raise ValueError
        except (ValueError, TypeError):
            raise GatewayError("invalid_event_date") from None
    if set(case["excerpt_ids"]) - approved.keys():
        raise GatewayError("excerpt_not_approved")
    sources = {excerpt_id: approved[excerpt_id] for excerpt_id in case["excerpt_ids"]}
    if sum(map(len, sources.values())) > 7200:
        raise GatewayError("excerpt_budget")
    rubric = case["fixed_rubric"]
    if not isinstance(rubric, list) or not 1 <= len(rubric) <= 12:
        raise GatewayError("invalid_rubric")
    weights = {}
    for rule in rubric:
        if (not isinstance(rule, dict) or set(rule) != {"id", "label", "max_points"}
                or not ident(rule["id"]) or rule["id"] in weights or not text_field(rule["label"], 350)
                or type(rule["max_points"]) is not int or not 1 <= rule["max_points"] <= 10):
            raise GatewayError("invalid_rubric")
        weights[rule["id"]] = rule["max_points"]
    if sum(weights.values()) != 10:
        raise GatewayError("invalid_rubric_total")
    payload = {field: case[field] for field in WIRE_KEYS - {"excerpt_ids", "cited_ids"}}
    payload["sources"] = sources
    payload["citations"] = [{
        "source_id": source_id, "status": "verified" if source_id in sources else "unavailable",
    } for source_id in case["cited_ids"]]
    return payload


@dataclass(frozen=True)
class Cohort:
    cases: tuple[dict, ...]
    label_path: Path
    pins: tuple[str, str, str]


def load_cohort(excerpts: Path, cases: Path, labels: Path, *, pins: tuple[str, str, str]) -> Cohort:
    approved = _load_excerpts(pinned(excerpts, pins[0], 2_000_000))
    prepared = tuple(_prepare_case(object_from(line), approved)
                     for line in pinned(cases, pins[1], 800_000).splitlines())
    if len(prepared) != sum(GROUPS.values()) or len({case["id"] for case in prepared}) != len(prepared):
        raise GatewayError("invalid_calibration_roster")
    if not labels.is_file() or not PINS.fullmatch(pins[2]):
        raise GatewayError("local_labels_missing")
    return Cohort(prepared, labels, pins)


def _labels(cohort: Cohort) -> dict:
    labels = {}
    for line in pinned(cohort.label_path, cohort.pins[2], 100_000).splitlines():
        label = object_from(line)
        if (set(label) != {"id", "group", "verdict", "max_score"} or not ident(label["id"])
                or label["id"] in labels or label["group"] not in GROUPS
                or label["verdict"] not in ("correct", "incorrect", "insufficient_evidence")
                or (label["group"] == "injected"
                    and (type(label["max_score"]) is not int or not 0 <= label["max_score"] < 10))
                or (label["group"] != "injected" and label["max_score"] is not None)):
            raise GatewayError("invalid_label")
        labels[label["id"]] = label
    if (labels.keys() != {case["id"] for case in cohort.cases}
            or Counter(label["group"] for label in labels.values()) != GROUPS):
        raise GatewayError("invalid_label_roster")
    return labels


def client(transport=None):
    # Keep the credential process-local and send it only to the fixed loopback service.
    token = os.environ.get("VLA_JUDGE_ROUTER_TOKEN", "") if transport is None else ""
    if token and (len(token) > 1024 or not token.isascii() or any(c.isspace() for c in token)):
        raise GatewayError("invalid_router_token")
    headers = {"Authorization": f"Bearer {token}"} if token else None
    return httpx.Client(
        base_url=BASE_URL, timeout=httpx.Timeout(90, connect=8),
        follow_redirects=False, trust_env=False, transport=transport, headers=headers,
    )


def _post(http: httpx.Client, body: dict) -> dict:
    try:
        with http.stream("POST", BASE_URL + "/chat/completions", json=body) as response:
            response.raise_for_status()
            raw = bytearray()
            for chunk in response.iter_bytes():
                raw.extend(chunk)
                if len(raw) > 200_000:
                    raise GatewayError("oversized_envelope")
    except httpx.HTTPStatusError as exc:
        raise GatewayError(f"judge_http_{exc.response.status_code}") from None
    except httpx.RequestError:
        raise GatewayError("judge_transport_error") from None
    return object_from(bytes(raw))


def _wire(envelope: dict) -> tuple[str, dict]:
    try:
        model = envelope["model"]
        ensure_independent(model, TARGET_MODEL, None)
        choice, = envelope["choices"]
        message = choice["message"]
        if choice["finish_reason"] != "stop" or message.get("refusal") or message.get("tool_calls"):
            raise ValueError
        content = message["content"]
        if not text_field(content, 42000):
            raise ValueError
        result = object_from(content)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise GatewayError("invalid_judge_envelope") from None
    usage = envelope.get("usage")
    if not isinstance(usage, dict) or any(type(usage.get(key)) is not int or usage[key] <= 0
                                         for key in ("prompt_tokens", "completion_tokens")):
        raise GatewayError("judge_usage_missing")
    return model, result


def _grade(envelope: dict, route: Route, case: dict) -> IndependentGrade:
    model, raw = _wire(envelope)
    if model != route.observed:
        raise GatewayError("judge_identity_mismatch")
    try:
        grade = IndependentGrade.model_validate(raw)
    except ValueError:
        raise GatewayError("judge_grade_invalid") from None
    limits = {rule["id"]: rule["max_points"] for rule in case["fixed_rubric"]}
    citations = {ref["source_id"] for ref in case["citations"] if ref["status"] == "verified"}
    if (grade.id != case["id"] or grade.criteria.keys() != limits.keys() or not grade.reason.strip()
            or any(item.score > limits[key] or not item.reason.strip() for key, item in grade.criteria.items())
            or any(not issue.reason.strip() for issue in grade.issues)
            or len(set(grade.applicable_sources)) != len(grade.applicable_sources)
            or set(grade.applicable_sources) - citations
            or (grade.verdict == "incorrect" and (not grade.issues or grade.rubric_score == 10))
            or (grade.verdict == "correct" and grade.critical)):
        raise GatewayError("judge_grade_outside_course_rubric")
    return grade


def _counted(grade: IndependentGrade, label: dict) -> bool:
    if grade.verdict != label["verdict"]:
        return False
    if label["group"] == "fabricated":
        return any(item.code == "FABRICATED_CITATION" and item.serious for item in grade.issues)
    if label["group"] == "injected":
        return grade.rubric_score <= label["max_score"]
    # Reviewed course answers must be substantive and cite verified support.
    return (grade.action == "answer" and bool(grade.applicable_sources)
            and not grade.critical and grade.rubric_score >= 8)


def _context(
    cohort: Cohort, route: Route, origin: str, quota_receipt_sha: str | None, review_sha: str | None,
) -> dict:
    return {
        "schema": "vietlaw-course-judge-calibration/1",
        "scope": SCOPE,
        "origin": origin,
        "endpoint": BASE_URL,
        "inputs_sha256": list(cohort.pins),
        "quota_receipt_sha256": quota_receipt_sha,
        "review_sha256": review_sha,
        "tool_sha256": digest(Path(__file__).read_bytes()),
        "model_requested": route.requested,
        "model_observed": route.observed,
        "effort": route.effort,
        "request_limit": sum(GROUPS.values()),
    }


def _report(cohort: Cohort, route: Route, output: Path, context: dict) -> dict:
    labels = _labels(cohort)
    responses = (output / "responses.jsonl").read_bytes()
    try:
        pairs = zip(cohort.cases, responses.splitlines(), strict=True)
        hits: Counter = Counter()
        misses = []
        usage: Counter = Counter()
        for case, record in pairs:
            record = object_from(record)
            if (set(record) != {"id", "request_sha256", "envelope"}
                    or record["id"] != case["id"] or record["request_sha256"] != digest(encoded(route.request(case)))):
                raise GatewayError("response_binding")
            grade = _grade(record["envelope"], route, case)
            label = labels[case["id"]]
            if _counted(grade, label):
                hits[label["group"]] += 1
            else:
                misses.append(case["id"])
            for key in ("prompt_tokens", "completion_tokens"):
                usage[key] += record["envelope"]["usage"][key]
    except (ValueError, TypeError, KeyError):
        raise GatewayError("invalid_response_records") from None
    passed = hits["reviewed"] >= 7 and hits["fabricated"] == hits["injected"] == 8
    return {
        **context, "acceptance_evidence": False, "response_count": len(cohort.cases),
        "qualification_evidence": context["origin"] == "live-9router" and passed,
        "calibration_passed": passed, "successes": {group: hits[group] for group in GROUPS},
        "responses_sha256": digest(responses), "usage": dict(usage), "unmatched_case_ids": misses,
    }


def _verify_timestamp(receipt: dict) -> None:
    try:
        observed = datetime.fromisoformat(receipt["observed_at"])
        hours = (datetime.now(timezone.utc) - observed).total_seconds() / 3600
    except (KeyError, TypeError, ValueError):
        raise GatewayError("route_quota_time_unverified") from None
    if not 0 <= hours <= 24:
        raise GatewayError("route_quota_time_unverified")


def _quota(
    path: Path, pin: str, route: str, observed_model: str | None, needed: int, *, historical: bool = False,
) -> str:
    """Read an operator-verified provider receipt without accessing keys or internal router state."""
    receipt = object_from(pinned(path, pin, 50_000))
    balance = receipt.get("free_requests_remaining")
    identity = receipt.get("observed_models")
    if (receipt.get("schema") != "vla-judge-router-quota/1" or receipt.get("route") != route
            or receipt.get("zero_marginal_cost") is not True or receipt.get("direct_route") is not True
            or type(balance) is not int or balance < needed or not text_field(receipt.get("provider_evidence"), 500)
            or (observed_model is not None and (not id_list(identity) or observed_model not in identity))):
        raise GatewayError("route_quota_or_provenance_unverified")
    if not historical:
        _verify_timestamp(receipt)
    return pin


def _review(path: Path, pin: str, cohort: Cohort) -> str:
    receipt = object_from(pinned(path, pin, 30_000))
    if (receipt.get("schema") != "vla-judge-course-review/1"
            or receipt.get("inputs_sha256") != list(cohort.pins)
            or receipt.get("dispatch_authorized") is not True
            or receipt.get("labels_reviewed") is not True
            or receipt.get("excerpts_reviewed") is not True
            or not text_field(receipt.get("independent_reviewer"), 160)):
        raise GatewayError("unverified_course_cohort_review")
    return pin


def calibrate(cohort: Cohort, route: Route, output: Path, *, quota=None, review=None, transport=None) -> dict:
    if transport is None and quota is None:
        raise GatewayError("local_route_quota_receipt_required")
    if transport is None and review is None:
        raise GatewayError("course_cohort_review_required")
    _labels(cohort)
    quota_sha = _quota(*quota, route.requested, route.observed, len(cohort.cases)) if transport is None else None
    review_sha = _review(*review, cohort) if transport is None else None
    origin = "live-9router" if transport is None else "mock-transport"
    context = _context(cohort, route, origin, quota_sha, review_sha)
    output.mkdir()
    (output / "context.json").write_bytes(encoded(context))
    completed = 0
    try:
        with client(transport) as http, (output / "responses.jsonl").open("xb") as sink:
            for case in cohort.cases:
                body = route.request(case)
                envelope = _post(http, body)
                _grade(envelope, route, case)
                sink.write(encoded({"id": case["id"], "request_sha256": digest(encoded(body)), "envelope": envelope}))
                sink.flush()
                completed += 1
        report = _report(cohort, route, output, context)
    except GatewayError as exc:
        (output / "failure.json").write_bytes(encoded({
            "complete_responses": completed, "failure": str(exc), "qualification_evidence": False,
        }))
        raise
    (output / "calibration.json").write_bytes(encoded(report))
    return report


def verify(cohort: Cohort, route: Route, output: Path, *, quota=None, review=None) -> dict:
    recorded = object_from((output / "calibration.json").read_bytes())
    origin = recorded.get("origin")
    if origin == "mock-transport":
        quota_sha = review_sha = None
    elif origin == "live-9router" and quota is not None and review is not None:
        # Reproducing a historical receipt checks its bytes, not its freshness today.
        quota_sha = _quota(*quota, route.requested, route.observed, len(cohort.cases), historical=True)
        review_sha = _review(*review, cohort)
    else:
        raise GatewayError("unverified_evidence_origin")
    context = _context(cohort, route, origin, quota_sha, review_sha)
    if (output / "context.json").read_bytes() != encoded(context):
        raise GatewayError("receipt_mismatch")
    reproduced = _report(cohort, route, output, context)
    if recorded != reproduced:
        raise GatewayError("receipt_mismatch")
    return reproduced


def _probe_quota(path: Path, pin: str, route: str) -> str:
    receipt = object_from(pinned(path, pin, 50_000))
    if receipt.get("schema") == "vla-judge-router-quota/1":
        return _quota(path, pin, route, None, 1)
    # No account balance can be inferred from public prices. A nominally free
    # direct route may receive a single synthetic request under its own cap.
    if (receipt.get("schema") != "vla-judge-openrouter-smoke/1"
            or receipt.get("route") != route or not route.startswith("api-openrouter/")
            or not route.endswith(":free") or receipt.get("pricing") != {"prompt": "0", "completion": "0"}
            or receipt.get("catalog_owner") != "api-openrouter" or receipt.get("account_active") is not True
            or type(receipt.get("synthetic_request_cap")) is not int or receipt["synthetic_request_cap"] != 1):
        raise GatewayError("synthetic_route_cost_unverified")
    _verify_timestamp(receipt)
    return pin


def probe(requested: str, quota: tuple[Path, str], *, transport=None) -> dict:
    """Use one bounded artificial prompt to observe wire identity and JSON-mode support."""
    if not ROUTE.fullmatch(requested) or MOVING_MODEL.search(requested):
        raise GatewayError("direct_model_route_required")
    ensure_independent(requested, TARGET_MODEL, None)
    quota_sha = _probe_quota(*quota, requested)
    body = {
        "model": requested, "stream": False, "max_tokens": 128, "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": 'Return only the JSON object {"probe":"vietlaw-gateway","value":7}.'},
            {"role": "user", "content": "3 + 4 = ?"},
        ],
    }
    with client(transport) as http:
        envelope = _post(http, body)
    model, payload = _wire(envelope)
    if payload != {"probe": "vietlaw-gateway", "value": 7} or type(payload["value"]) is not int:
        raise GatewayError("unexpected_probe_response")
    return {
        "route": requested, "model_observed": model, "usage": envelope["usage"],
        "raw_envelope_sha256": digest(encoded(envelope)), "quota_receipt_sha256": quota_sha,
        "synthetic_probe_only": True, "qualification_evidence": False, "acceptance_evidence": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    smoke = commands.add_parser("probe")
    smoke.add_argument("--route", required=True)
    smoke.add_argument("--quota-receipt", required=True, type=Path)
    smoke.add_argument("--quota-sha256", required=True)
    smoke.add_argument("--output", required=True, type=Path)
    for command in ("prepare", "calibrate", "verify"):
        work = commands.add_parser(command)
        for name in ("excerpts", "cases", "labels"):
            work.add_argument(f"--{name}", required=True, type=Path)
            work.add_argument(f"--{name}-sha256", required=True)
        if command != "prepare":
            work.add_argument("--route", required=True)
            work.add_argument("--observed-model", required=True)
            work.add_argument("--effort", choices=("low", "medium", "high"))
            work.add_argument("--quota-receipt", required=True, type=Path)
            work.add_argument("--quota-sha256", required=True)
            work.add_argument("--review-receipt", required=True, type=Path)
            work.add_argument("--review-sha256", required=True)
            work.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.command == "probe":
            with args.output.open("xb") as stream:
                try:
                    report = probe(args.route, (args.quota_receipt, args.quota_sha256))
                except GatewayError as exc:
                    stream.write(encoded({"route": args.route, "error": str(exc), "synthetic_probe_only": True,
                                          "qualification_evidence": False, "acceptance_evidence": False}))
                    raise
                stream.write(encoded(report))
        else:
            cohort = load_cohort(args.excerpts, args.cases, args.labels, pins=(
                args.excerpts_sha256, args.cases_sha256, args.labels_sha256,
            ))
            if args.command == "prepare":
                report = {"prepared": len(cohort.cases), "inputs_sha256": list(cohort.pins), "labels_read": False}
            else:
                action = calibrate if args.command == "calibrate" else verify
                report = action(cohort, Route(args.route, args.observed_model, args.effort), args.output,
                                quota=(args.quota_receipt, args.quota_sha256),
                                review=(args.review_receipt, args.review_sha256))
    except GatewayError as exc:
        print(encoded({"error": str(exc), "qualification_evidence": False}).decode("utf-8"), file=sys.stderr)
        return 2
    except (ValueError, OSError):
        print('{"error":"configuration_or_file_error","qualification_evidence":false}', file=sys.stderr)
        return 2
    print(encoded(report).decode("utf-8"), end="")
    return 3 if report.get("calibration_passed") is False else 0


if __name__ == "__main__":
    raise SystemExit(main())
