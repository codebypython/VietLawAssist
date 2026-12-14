"""Summarize private-metadata receipts for the sequential V3 public pilot."""
from __future__ import annotations

from argparse import ArgumentParser
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from statistics import median
import sys
from typing import Annotated, Literal, Mapping

from pydantic import AwareDatetime, Field, model_validator

from research.v3.unified.comparison import _at_least, _rate
from research.v3.unified.comparison_contract import Contract, Duration, ReleaseApproval, SHA
from research.v3.unified.judge_schema import strict_json


SCHEMA = "vietlaw-v3-pilot-observation/1"
MINIMUM_WINDOW = timedelta(hours=24)
MINIMUM_REQUESTS = 50
MINIMUM_RELIABILITY_PERCENT = 99
MAX_RECEIPT_BYTES = 32 * 1024 * 1024
STATUS = ("completed", "timeout", "rate_limited", "error")
AUTHORED_SOURCES = {"llm", "llm_repaired"}
ANSWER_SOURCES = AUTHORED_SOURCES | {"symbolic", "evidence_rule"}
USD = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=8)]


class ModelTrace(Contract):
    model_eligible: bool
    model_attempted: bool
    model_authored: bool
    self_repair_attempted: bool
    self_repair_succeeded: bool
    model_fallback: bool
    answer_source: Literal[
        "llm", "llm_repaired", "symbolic", "evidence_rule", "evidence_only",
        "unavailable", "retrieval_abstain", "scope_abstain", "scope_greeting",
        "missing_context", "clarification", "model_identity",
    ]
    outcome: Literal["answer", "clarification", "abstain", "fallback", "error", "truncated", "empty"]

    @model_validator(mode="after")
    def consistent(self) -> ModelTrace:
        if (
            (self.self_repair_attempted and not self.model_attempted)
            or (self.self_repair_succeeded and not self.self_repair_attempted)
            or self.model_authored != (
                self.answer_source in AUTHORED_SOURCES and self.outcome == "answer"
            )
            or (self.model_authored and (not self.model_attempted or self.model_fallback))
            or (self.model_authored and self.self_repair_succeeded != (self.answer_source == "llm_repaired"))
        ):
            raise ValueError("inconsistent model trace")
        return self


def project_trace(telemetry: Mapping[str, object]) -> ModelTrace:
    """Allowlist the end-of-request fields before writing an observation receipt."""
    return ModelTrace.model_validate({name: telemetry[name] for name in ModelTrace.model_fields
                                      if name in telemetry})


class RequestObservation(Contract):
    request_id: SHA
    account_digest: SHA
    observed_at: AwareDatetime
    status: Literal["completed", "timeout", "rate_limited", "error"]
    http_status: Annotated[int, Field(ge=100, le=599)] | None
    seconds: Duration
    trace: ModelTrace | None

    @model_validator(mode="after")
    def terminal_result(self) -> RequestObservation:
        if (self.http_status == 429) != (self.status == "rate_limited"):
            raise ValueError("HTTP 429 must be rate limited")
        if self.status == "completed":
            if (self.http_status != 200 or self.trace is None
                    or self.trace.outcome not in {"answer", "clarification", "abstain", "fallback"}
                    or self.trace.answer_source == "unavailable"):
                raise ValueError("completion requires an observed terminal response and model trace")
        return self


class CostObservation(Contract):
    wave_cost_usd: USD
    budget_spent_usd: USD
    budget_cap_usd: Annotated[USD, Field(gt=0)]
    receipt_sha256: SHA

    @model_validator(mode="after")
    def consistent(self) -> CostObservation:
        if self.wave_cost_usd > self.budget_spent_usd:
            raise ValueError("wave cost exceeds reported cumulative cost")
        return self


class Incident(Contract):
    kind: Literal["critical_legal_error", "lost_saved_data", "data_exposure"]
    receipt_sha256: SHA


class Wave(Contract):
    cohort_size: Literal[2, 10]
    opens_at: AwareDatetime
    observed_until: AwareDatetime
    runtime_sha256: SHA
    account_digests: list[SHA]
    capture_complete: bool
    incidents_reviewed: bool
    incidents: list[Incident]
    cost: CostObservation | None
    requests: list[RequestObservation]

    @model_validator(mode="after")
    def valid_window(self) -> Wave:
        accounts = set(self.account_digests)
        if len(self.account_digests) != self.cohort_size or len(accounts) != self.cohort_size:
            raise ValueError("wrong number of enrolled accounts")
        if self.opens_at >= self.observed_until:
            raise ValueError("empty observation window")
        for row in self.requests:
            if row.account_digest not in accounts or not self.opens_at <= row.observed_at < self.observed_until:
                raise ValueError("request outside the enrolled cohort or observation window")
        return self


class Observation(Contract):
    schema_version: Literal[SCHEMA] = Field(alias="schema")
    scope: Literal["live", "synthetic"]
    approval: ReleaseApproval
    waves: Annotated[list[Wave], Field(min_length=1, max_length=2)]

    @model_validator(mode="after")
    def sequential(self) -> Observation:
        first = self.waves[0]
        if first.cohort_size != 2:
            raise ValueError("observation must start with two accounts")
        if len(self.waves) == 2:
            later = self.waves[1]
            if (later.cohort_size != 10 or later.opens_at < first.observed_until
                    or not set(first.account_digests) <= set(later.account_digests)):
                raise ValueError("ten-account observation must follow and include the first cohort")
            if first.cost and later.cost and (
                first.cost.budget_cap_usd != later.cost.budget_cap_usd
                or first.cost.budget_spent_usd > later.cost.budget_spent_usd
            ):
                raise ValueError("inconsistent public budget snapshots")
        requests = [row.request_id for wave in self.waves for row in wave.requests]
        if len(requests) != len(set(requests)):
            raise ValueError("count only one row per independent request")
        if any(wave.runtime_sha256 != self.approval.runtime_sha256 for wave in self.waves):
            raise ValueError("all observations must use the approved runtime")
        return self


def summarize_wave(wave: Wave) -> dict:
    requests = len(wave.requests)
    counts = Counter(row.status for row in wave.requests)
    completed = counts["completed"]
    hours = (wave.observed_until - wave.opens_at).total_seconds() / 3600
    traces = [row.trace for row in wave.requests if row.trace is not None]
    delivered = sum(row.status == "completed" and row.trace is not None
                    and row.trace.outcome == "answer" and row.trace.answer_source in ANSWER_SOURCES
                    for row in wave.requests)
    model_counts = {
        "telemetry_observed": len(traces),
        "eligible": sum(trace.model_eligible for trace in traces),
        "attempted": sum(trace.model_attempted for trace in traces),
        "attempted_eligible": sum(trace.model_attempted and trace.model_eligible for trace in traces),
        "authored": sum(trace.model_authored for trace in traces),
        "repair_attempted": sum(trace.self_repair_attempted for trace in traces),
        "repair_succeeded": sum(trace.self_repair_succeeded for trace in traces),
        "fallback": sum(trace.model_fallback for trace in traces),
        "evidence_only": sum(trace.answer_source == "evidence_only" for trace in traces),
    }
    model_counts.update({
        "attempt_rate_on_eligible": _rate(model_counts["attempted_eligible"], model_counts["eligible"]),
        "authorship_rate_on_attempted": _rate(model_counts["authored"], model_counts["attempted"]),
        "repair_success_rate": _rate(model_counts["repair_succeeded"], model_counts["repair_attempted"]),
        "fallback_rate_on_attempted": _rate(model_counts["fallback"], model_counts["attempted"]),
        "source_only_rate_on_observed": _rate(model_counts["evidence_only"], len(traces)),
    })
    elapsed = sorted(row.seconds for row in wave.requests if row.status == "completed")
    reasons = sorted({incident.kind for incident in wave.incidents})
    cost = wave.cost
    if cost and cost.budget_spent_usd > cost.budget_cap_usd:
        reasons.append("budget_exceeded")
    if (wave.capture_complete and requests >= MINIMUM_REQUESTS
            and not _at_least(completed, requests, MINIMUM_RELIABILITY_PERCENT)):
        reasons.append("reliability_below_99_percent")
    hold = [label for label, missing in (
        ("request_capture_incomplete", not wave.capture_complete),
        ("incidents_review_pending", not wave.incidents_reviewed),
        ("verified_cost_unavailable", cost is None),
        ("eligible_model_attempts_missing", model_counts["attempted_eligible"] < model_counts["eligible"]),
    ) if missing]
    state = "reviewable"
    if reasons:
        state = "rollback_recommended"
    elif hold:
        state = "hold"
    elif wave.observed_until - wave.opens_at < MINIMUM_WINDOW or requests < MINIMUM_REQUESTS:
        state = "continue_observation"

    return {
        "cohort_size": wave.cohort_size, "opens_at": wave.opens_at.isoformat(),
        "observed_until": wave.observed_until.isoformat(), "hours": hours, "requests": requests,
        "accounts_observed": len({row.account_digest for row in wave.requests}),
        "status_counts": {name: counts[name] for name in STATUS},
        "reliability": _rate(completed, requests),
        "median_completed_s": median(elapsed) if elapsed else None,
        "p95_completed_s": elapsed[ceil(0.95 * len(elapsed)) - 1] if elapsed else None,
        "delivered_answers": delivered,
        "wave_cost_usd": str(cost.wave_cost_usd) if cost else None,
        "cost_per_delivered_answer_usd": str(cost.wave_cost_usd / delivered) if cost and delivered else None,
        "budget_spent_usd": str(cost.budget_spent_usd) if cost else None,
        "budget_cap_usd": str(cost.budget_cap_usd) if cost else None,
        "billing_receipt_sha256": cost.receipt_sha256 if cost else None,
        "model": model_counts, "state": state, "rollback_triggers": reasons, "hold_reasons": hold,
    }


def assess_bytes(raw: bytes, *, runtime_sha256: str, approval_sha256: str, now: datetime) -> dict:
    if not raw or len(raw) > MAX_RECEIPT_BYTES:
        raise ValueError("empty or oversized receipt")
    body = raw.decode("utf-8")
    strict_json(body)
    observation = Observation.model_validate_json(body)
    if (observation.approval.runtime_sha256 != runtime_sha256
            or observation.approval.approval_sha256 != approval_sha256):
        raise ValueError("runtime or approval pin mismatch")
    if now.utcoffset() is None or observation.waves[-1].observed_until > now:
        raise ValueError("observation must end by the current time")

    waves = [summarize_wave(wave) for wave in observation.waves]
    state = waves[-1]["state"]
    if observation.scope == "synthetic":
        recommendation = "synthetic_only"
    elif any(wave["rollback_triggers"] for wave in waves):
        recommendation = "rollback_recommended"
    elif len(waves) == 2 and waves[0]["state"] != "reviewable":
        recommendation = "hold"
    elif state == "reviewable":
        recommendation = "review_next_wave" if len(waves) == 1 else "review_completed_rollout"
    else:
        recommendation = state
    return {
        "schema": SCHEMA, "scope": observation.scope,
        "input_sha256": sha256(raw).hexdigest(),
        "runtime_sha256": runtime_sha256, "approval_sha256": approval_sha256,
        "automatic_promotion": False, "recommendation": recommendation, "waves": waves,
    }


def main(argv: list[str] | None = None) -> int:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--runtime-sha256", required=True)
    parser.add_argument("--approval-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        with args.receipt.open("rb") as handle:
            raw = handle.read(MAX_RECEIPT_BYTES + 1)
        report = assess_bytes(raw, runtime_sha256=args.runtime_sha256,
                              approval_sha256=args.approval_sha256, now=datetime.now(timezone.utc))
    except (OSError, ValueError, RecursionError):
        print("Pilot receipt is invalid, unreadable or mismatched.", file=sys.stderr)
        return 2
    try:
        with args.output.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(report, handle, indent=2, allow_nan=False)
            handle.write("\n")
    except OSError:
        print("Unable to create the pilot report.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
