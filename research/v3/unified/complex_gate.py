"""Verify the supplemental 100-family Vietnamese examination release condition."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime
from hashlib import sha256
from math import sqrt
import os
from pathlib import Path
import stat
from statistics import median
import sys
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from . import judge_gateway
from .comparison_contract import Action, Contract, Count, ID, SHA
from .dev_release import json_bytes
from .judge_remote import ensure_independent
from .judge_schema import exact_number, strict_json
from .judge_sources import canonical
from .splits import EXACT_THRESHOLD, normalize_question, shingles


LOCK_SCHEMA = "vietlaw-complex-exams-lock/1"
CLAIM_SCHEMA = "vietlaw-complex-exams-consumed/1"
RUN_SCHEMA = "vietlaw-complex-exams-run/1"
REPORT_SCHEMA = "vietlaw-complex-exams-report/1"
GROUPS = {
    "CIVIL_INHERIT": 30, "VPPL_ELEMENTS": 20, "QHPL_STRUCTURE": 10, "CRIMINAL_AGE": 10,
    "QPPL_STRUCTURE": 10, "TRUE_FALSE": 10, "MIXED_EXAM": 10,
}
TOTAL = sum(GROUPS.values())
EXCLUSION_ROLES = ("D80", "exam_development", "train", "validation", "T80", "S32")
LIVE_MINIMA = {"D80": 80, "exam_development": 20, "T80": 80, "S32": 32}
SOURCES = ("dut_original", "instructor_practice", "curated_reference", "verified_synthetic")
FILES = ("observations.jsonl", "legal-audit.jsonl", "judge.jsonl")
Scope = Literal["fixture", "live"]
Group = Literal[
    "CIVIL_INHERIT", "VPPL_ELEMENTS", "QHPL_STRUCTURE", "CRIMINAL_AGE",
    "QPPL_STRUCTURE", "TRUE_FALSE", "MIXED_EXAM",
]
Source = Literal["dut_original", "instructor_practice", "curated_reference", "verified_synthetic"]
Points = Annotated[int, Field(ge=0, le=1000)]
StringList = Annotated[list[ID], Field(max_length=600)]
Stamp = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")]


def _stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _require(ok, error):
    if not ok:
        raise ValueError(error)


def _unique(values, what):
    _require(len(set(values)) == len(values), f"duplicate {what}")


def _sha(raw):
    return sha256(raw).hexdigest()


def _token(value):
    return _sha(value.encode("utf-8"))


def _link(path):
    metadata = path.lstat()
    return path.is_symlink() or (getattr(metadata, "st_file_attributes", 0) &
                                 getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _pinned(root, name, expected):
    path = root / name
    _require(root.is_dir() and path.is_file() and not _link(root) and not _link(path),
             f"missing or linked evidence {name}")
    raw = path.read_bytes()
    _require(_sha(raw) == expected, f"evidence digest mismatch for {name}")
    return raw


def _json(root, name, expected):
    return strict_json(_pinned(root, name, expected).decode("utf-8"))


def _rows(root, name, expected, model):
    by_id = {}
    for line in _pinned(root, name, expected).splitlines():
        raw = strict_json(line.decode("utf-8"))
        row = model.model_validate(raw)
        _require(row.id not in by_id, f"duplicate ID in {name}")
        by_id[row.id] = (row, _sha(json_bytes(raw)))
    return by_id


def _fresh(path, data):
    raw = json_bytes(data)
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    return _sha(raw)


class Demand(Contract):
    id: ID
    weight: Annotated[int, Field(gt=0, le=1000)]
    decisive: bool


class Case(Contract):
    id: ID
    family_id: ID
    origin_group: ID
    group: Group
    source: Source
    source_proof_sha256: SHA
    reference_review_sha256: SHA
    question: Annotated[str, Field(min_length=1, max_length=25000)]
    as_of: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    expected_action: Action
    model_eligible: bool
    demands: Annotated[list[Demand], Field(min_length=1, max_length=75)]
    facts: StringList
    relationships: StringList
    numeric: dict[ID, str]
    required_citations: StringList

    @model_validator(mode="after")
    def check_reference(self):
        date.fromisoformat(self.as_of)
        _unique([part.id for part in self.demands], "demand")
        _require(sum(part.weight for part in self.demands) == 1000 and any(p.decisive for p in self.demands),
                 "each case needs a decisive demand and 1000 possible points")
        _require(self.model_eligible == (self.expected_action == "answer"),
                 "answerable cases must attempt the candidate model")
        _require(bool(self.facts) and bool(shingles(self.question)), "a case needs readable text and reference facts")
        for values in (self.facts, self.relationships, self.required_citations):
            _unique(values, "reference item")
        _unique(list(map(canonical, self.required_citations)), "canonical citation")
        for value in self.numeric.values():
            exact_number(value)
        if self.group == "CIVIL_INHERIT" and self.expected_action == "answer":
            _require(self.numeric and self.relationships and self.required_citations,
                     "answerable inheritance requires numeric results, relationships and legal cites")
        return self


class Fingerprint(Contract):
    id_sha256: SHA
    family_sha256: SHA
    origin_sha256: SHA
    text_sha256: SHA
    shingles_sha256: Annotated[list[SHA], Field(min_length=1)]

    @model_validator(mode="after")
    def check_shingles(self):
        _unique(self.shingles_sha256, "shingle")
        return self

    @property
    def roots(self):
        return {self.family_sha256, self.origin_sha256}


class Exclusion(Contract):
    manifest_sha256: SHA
    count: Count
    rows: list[Fingerprint]

    @model_validator(mode="after")
    def check_rows(self):
        _require(self.count == len(self.rows) and self.rows, "incomplete exclusion roster")
        _unique([r.id_sha256 for r in self.rows], "exclusion case")
        return self


def fingerprint(*, id, family_id, origin_group, question):
    """Export by the authorized dataset custodian. The gate accepts fingerprints only."""
    return {
        "id_sha256": _token(id), "family_sha256": _token(family_id), "origin_sha256": _token(origin_group),
        "text_sha256": _token(normalize_question(question)),
        "shingles_sha256": sorted(map(_token, shingles(question))),
    }


def case_input(case):
    """The only fields that are sent to the candidate runtime."""
    if isinstance(case, Case):
        return {"query": case.question, "as_of": case.as_of}
    return {"query": case["question"], "as_of": case["as_of"]}


def _near_duplicate(left, right):
    return len(left & right) >= EXACT_THRESHOLD * len(left | right)


def _check_overlap(cohort, controls):
    reference = []
    reference_ids, roots, texts = set(), set(), set()
    for case in cohort:
        fp = Fingerprint.model_validate(fingerprint(
            id=case.id, family_id=case.family_id, origin_group=case.origin_group, question=case.question,
        ))
        current = set(fp.shingles_sha256)
        _require(fp.id_sha256 not in reference_ids and not (fp.roots & roots) and fp.text_sha256 not in texts
                 and not any(_near_duplicate(current, other) for other in reference),
                 "duplicate or related complex families")
        reference_ids.add(fp.id_sha256)
        roots.update(fp.roots)
        texts.add(fp.text_sha256)
        reference.append(current)
    # A shingle absent from every complex family cannot contribute to the intersection.
    pooled = set.union(*reference)
    for role, records in controls.items():
        for fp in records.rows:
            _require(fp.id_sha256 not in reference_ids and not (fp.roots & roots) and fp.text_sha256 not in texts,
                     f"complex cohort leakage from {role}")
            overlap = pooled.intersection(fp.shingles_sha256)
            if not overlap:
                continue
            size = len(fp.shingles_sha256)
            for current in reference:
                limit = max(len(current), size)
                if len(overlap) < EXACT_THRESHOLD * limit:
                    continue
                matched = len(overlap & current)
                _require(matched < EXACT_THRESHOLD * (len(current) + size - matched),
                         f"complex cohort leakage from {role}")


def inspect_cohort(root, reference_pin, exclusions_pin, *, scope="fixture"):
    cohort = {key: case for key, (case, _) in _rows(root, "reference.jsonl", reference_pin, Case).items()}
    _require(Counter(c.group for c in cohort.values()) == GROUPS,
             "exactly 100 distinct families in the registered distribution are required")
    excluded = _json(root, "exclusions.json", exclusions_pin)
    _require(isinstance(excluded, dict) and set(excluded) == set(EXCLUSION_ROLES),
             "complete exclusion roles are required")
    controls = {role: Exclusion.model_validate(records) for role, records in excluded.items()}
    if scope == "live":
        exact = all(controls[role].count == LIVE_MINIMA[role] for role in ("D80", "T80", "S32"))
        _require(exact and controls["exam_development"].count >= LIVE_MINIMA["exam_development"],
                 "live exclusion sizes differ from the registered cohorts")
        _unique([records.manifest_sha256 for records in controls.values()], "exclusion manifest")
    _check_overlap(cohort.values(), controls)
    return cohort, {role: table.count for role, table in controls.items()}


class Calibration(Contract):
    # The gateway owns the complete wire contract and replays the full receipt.
    model_config = Contract.model_config | {"extra": "ignore"}
    schema_id: Literal["vietlaw-course-judge-calibration/1"] = Field(alias="schema")
    scope: Literal["course-excerpts/1"]
    origin: Literal["mock-transport", "live-9router"]
    endpoint: Literal["http://127.0.0.1:20128/v1"]
    request_limit: Literal[24]
    response_count: Literal[24]
    calibration_passed: Literal[True]
    qualification_evidence: bool
    acceptance_evidence: Literal[False]
    successes: dict[Literal["reviewed", "fabricated", "injected"], Count]
    model_requested: ID
    model_observed: ID
    quota_receipt_sha256: SHA | None
    review_sha256: SHA | None
    responses_sha256: SHA
    tool_sha256: SHA
    inputs_sha256: Annotated[list[SHA], Field(min_length=3, max_length=3)]
    effort: Literal["low", "medium", "high"] | None


class Intake(Contract):
    schema_id: Literal["vietlaw-complex-exams-intake/1"] = Field(alias="schema")
    reference_sha256: SHA
    exclusions_sha256: SHA
    calibration_sha256: SHA
    runtime_sha256: SHA
    course_catalog_sha256: SHA
    dated_law_catalog_sha256: SHA
    reviewer: ID
    evidence_sha256: SHA
    verified: Literal[True]


class Lock(Contract):
    schema_id: Literal[LOCK_SCHEMA] = Field(alias="schema")
    scope: Scope
    reference_sha256: SHA
    exclusions_sha256: SHA
    calibration_sha256: SHA
    intake_sha256: SHA | None
    runtime_sha256: SHA
    candidate_model: ID
    frozen_at: Stamp


class Claim(Contract):
    schema_id: Literal[CLAIM_SCHEMA] = Field(alias="schema")
    lock_sha256: SHA
    claimed_at: Stamp


class Run(Contract):
    schema_id: Literal[RUN_SCHEMA] = Field(alias="schema")
    scope: Scope
    lock_sha256: SHA
    claim_sha256: SHA
    runtime_sha256: SHA
    total_attempted: Literal[100]
    started_at: Stamp
    finished_at: Stamp
    judge_endpoint: Literal["http://127.0.0.1:20128/v1"]
    judge_model: ID
    reasoning_effort: Literal["low", "medium", "high"] | None
    artifacts: dict[str, SHA]


class Attestation(Contract):
    schema_id: Literal["vietlaw-complex-exams-attestation/1"] = Field(alias="schema")
    lock_sha256: SHA
    receipt_sha256: SHA
    runtime_sha256: SHA
    dated_law_catalog_sha256: SHA
    reviewer: ID
    evidence_sha256: SHA
    verified: Literal[True]


class IntakeEvidence(Contract):
    id: ID
    source_proof_sha256: SHA
    reference_review_sha256: SHA
    source_scope_verified: Literal[True]
    family_rules_verified: Literal[True]
    reference_verified: Literal[True]


class RunEvidence(Contract):
    id: ID
    observation_sha256: SHA
    candidate_response_sha256: SHA | None
    legal_review_sha256: SHA | None
    judge_request_sha256: SHA | None
    judge_envelope_sha256: SHA | None
    candidate_verified: Literal[True]
    legal_verified: bool
    academic_only_verified: bool


def _verify_gateway(folder, cal):
    for file in ("calibration.json", "context.json", "responses.jsonl", "excerpts.json",
                 "cases.jsonl", "labels.jsonl", "quota.json", "review.json"):
        _require((folder / file).is_file() and not _link(folder / file), "missing or linked calibration evidence")
    route = judge_gateway.Route(cal.model_requested, cal.model_observed, cal.effort)
    cohort = judge_gateway.load_cohort(folder / "excerpts.json", folder / "cases.jsonl",
                                       folder / "labels.jsonl", pins=tuple(cal.inputs_sha256))
    return judge_gateway.verify(cohort, route, folder,
                                quota=(folder / "quota.json", cal.quota_receipt_sha256),
                                review=(folder / "review.json", cal.review_sha256))


def _calibration(root, lock):
    folder = root / "calibration"
    raw = _json(folder, "calibration.json", lock.calibration_sha256)
    cal = Calibration.model_validate(raw)
    ensure_independent(cal.model_requested, lock.candidate_model, None)
    ensure_independent(cal.model_observed, lock.candidate_model, None)
    _require(cal.model_observed.casefold() != "fixture",
             "calibration requires an independent model on every response")
    _require(cal.successes in ({"reviewed": 7, "fabricated": 8, "injected": 8},
                               {"reviewed": 8, "fabricated": 8, "injected": 8}),
             "calibration counts did not meet the 24-packet threshold")
    if lock.scope == "live":
        _require(cal.origin == "live-9router" and cal.qualification_evidence and cal.quota_receipt_sha256 and cal.review_sha256,
                 "live calibration qualification is required")
        _require(_verify_gateway(folder, cal) == raw, "live calibration receipt failed independent replay")
    else:
        _require(cal.origin == "mock-transport" and not cal.qualification_evidence,
                 "fixture evidence must stay separate")
    return cal


def _intake(root, lock, cal):
    if lock.scope == "fixture":
        _require(lock.intake_sha256 is None, "fixture must not use a release intake receipt")
        return None
    _require(lock.intake_sha256 is not None, "independently pinned intake review is required")
    result = Intake.model_validate(_json(root, "intake.json", lock.intake_sha256))
    _require(
        (result.reference_sha256, result.exclusions_sha256, result.calibration_sha256, result.runtime_sha256)
        == (lock.reference_sha256, lock.exclusions_sha256, lock.calibration_sha256, lock.runtime_sha256),
        "intake review is bound to another input set",
    )
    _require(result.course_catalog_sha256 == cal.inputs_sha256[0]
             and result.course_catalog_sha256 != result.dated_law_catalog_sha256,
             "academic and dated-law sources must use separately pinned catalogs")
    return result


def _audit(root, lock, intake, lock_pin, receipt_pin, attestation_pin):
    if lock.scope == "fixture":
        _require(attestation_pin is None, "fixture must not use a live attestation")
        return
    _require(attestation_pin is not None, "independently pinned evidence review is required")
    review = Attestation.model_validate(_json(root, "attestation.json", attestation_pin))
    _require((review.lock_sha256, review.receipt_sha256, review.runtime_sha256, review.dated_law_catalog_sha256)
             == (lock_pin, receipt_pin, lock.runtime_sha256, intake.dated_law_catalog_sha256),
             "evidence review is bound to another evaluation")
    return _rows(root, "attestation-evidence.jsonl", review.evidence_sha256, RunEvidence)


def _inputs(root, lock, cal):
    intake = _intake(root, lock, cal)
    cohort, exclusions = inspect_cohort(root, lock.reference_sha256, lock.exclusions_sha256, scope=lock.scope)
    if intake is not None:
        checks = _rows(root, "intake-evidence.jsonl", intake.evidence_sha256, IntakeEvidence)
        _require(checks.keys() == cohort.keys(), "independent intake case roster differs from lock")
        for key, (review, _) in checks.items():
            case = cohort[key]
            _require((review.source_proof_sha256, review.reference_review_sha256)
                     == (case.source_proof_sha256, case.reference_review_sha256),
                     "independent intake checked a different reference")
    return intake, cohort, exclusions


def freeze(root, reference_pin, exclusions_pin, calibration_pin, runtime_pin, candidate_model, frozen_at, scope,
           *, intake_pin=None):
    lock = {
        "schema": LOCK_SCHEMA, "scope": scope, "reference_sha256": reference_pin,
        "exclusions_sha256": exclusions_pin, "calibration_sha256": calibration_pin, "intake_sha256": intake_pin,
        "runtime_sha256": runtime_pin, "candidate_model": candidate_model, "frozen_at": frozen_at,
    }
    parsed = Lock.model_validate(lock)
    _stamp(parsed.frozen_at)
    _inputs(root, parsed, _calibration(root, parsed))
    return lock


def _read_lock(root, lock_pin):
    return Lock.model_validate(_json(root, "lock.json", lock_pin))


def consume(root, lock_pin, claimed_at):
    """Create the irreversible, exclusive claim before the first candidate request."""
    lock = _read_lock(root, lock_pin)
    stamp = Claim.model_validate({"schema": CLAIM_SCHEMA, "lock_sha256": lock_pin, "claimed_at": claimed_at})
    _require(_stamp(stamp.claimed_at) >= _stamp(lock.frozen_at), "claim predates lock")
    _inputs(root, lock, _calibration(root, lock))
    return _fresh(root / "consumed.json", stamp.model_dump(mode="json", by_alias=True))


class Observation(Contract):
    id: ID
    request_id: str
    runtime_sha256: SHA
    input_sha256: SHA
    status: Literal["completed", "timeout", "rate_limited", "error"]
    http_status: Annotated[int, Field(ge=100, le=599)] | None
    response_sha256: SHA | None
    action: Action | None
    answer: Annotated[str, Field(max_length=100000)]
    source: ID | None
    sources_only: bool
    model_attempted: bool
    latency_ms: Annotated[float, Field(ge=0)]

    @model_validator(mode="after")
    def check_delivery(self):
        request = UUID(self.request_id)
        _require(request.version == 4 and str(request) == self.request_id, "canonical UUID4 request required")
        _require((self.status != "completed" or self.http_status == 200)
                 and (self.status == "rate_limited") == (self.http_status == 429)
                 and (self.status == "completed") == bool(self.answer.strip())
                 and (self.status == "completed") == (self.action is not None)
                 and (self.status == "completed") == (self.source is not None)
                 and (self.status == "completed" or not self.sources_only)
                 and (self.source != "evidence_only" or self.sources_only)
                 and (self.http_status is not None) == (self.response_sha256 is not None),
                 "transport, outcome and answer disagree")
        return self


class Binding(Contract):
    id: ID
    observation_sha256: SHA


class LegalAudit(Binding):
    review_sha256: SHA
    facts_matched: StringList
    relationships_matched: StringList
    numeric: dict[ID, str]
    citations: dict[ID, Literal["applicable", "unsupported", "wrong_version", "fabricated", "unresolved"]]
    critical_codes: StringList


class Part(Contract):
    status: Literal["correct", "incorrect", "missing"]
    points: Points


class Grade(Contract):
    action: Action
    verdict: Literal["correct", "incorrect", "insufficient_evidence"]
    parts: dict[ID, Part]
    invented_decisive_facts: StringList
    critical_codes: StringList


class Judge(Binding):
    provider_request_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:-]{1,160}$")]
    observed_model: ID
    request_sha256: SHA
    envelope_sha256: SHA
    grade: Grade


def _fraction(value):
    return exact_number(value)


def _measurement(case, run, legal, judge):
    """Compute scores using locked denominators even for failed delivery."""
    parts = {p.id: p for p in case.demands}
    stats = {
        "latency_ms": run.latency_ms if run.status == "completed" else None,
        "status": run.status, "action": run.action or "not_delivered", "source": run.source or "not_delivered",
        "success": False, "barem_millipoints": 0, "critical": False, "fabricated_sources": 0, "grounding_unresolved": 0,
        "invented_decisive_facts": 0, "unresolved_judging": 0, "delivered": run.status == "completed",
        "coverage": (0, len(parts)), "facts": (0, len(case.facts)), "relationships": (0, len(case.relationships)),
        "arithmetic": (0, len(case.numeric)), "citation_precision": (0, 0),
        "citation_recall": (0, len(case.required_citations)),
        "model_attempts": (int(case.model_eligible and run.model_attempted), int(case.model_eligible)),
        "false_refusal": (int(case.expected_action == "answer" and run.action in ("limit", "refuse")),
                          int(case.expected_action == "answer")),
    }
    if not stats["delivered"]:
        return stats
    if judge is None:
        stats["unresolved_judging"] = 1
    if legal is not None:
        _require(set(legal.facts_matched) <= set(case.facts)
                 and set(legal.relationships_matched) <= set(case.relationships)
                 and set(legal.numeric) <= set(case.numeric), "extra legal audit IDs")
        facts, rel = legal.facts_matched, legal.relationships_matched
        _unique(facts, "verified fact")
        _unique(rel, "verified relationship")
        citation_states = {canonical(source): state for source, state in legal.citations.items()}
        _require(len(citation_states) == len(legal.citations), "duplicate canonical citations in law audit")
        applicable = {source for source, state in citation_states.items() if state == "applicable"}
        required = set(map(canonical, case.required_citations))
        numeric_hits = sum(_fraction(v) == _fraction(case.numeric[k]) for k, v in legal.numeric.items())
        stats.update(
            facts=(len(facts), len(case.facts)), relationships=(len(rel), len(case.relationships)),
            arithmetic=(numeric_hits, len(case.numeric)),
            citation_precision=(len(applicable), len(legal.citations)),
            citation_recall=(len(applicable & required), len(case.required_citations)),
            critical=bool(legal.critical_codes) or any(state in {"fabricated", "wrong_version"}
                                                        for state in legal.citations.values()),
            fabricated_sources=sum(state == "fabricated" for state in legal.citations.values()),
            grounding_unresolved=int("unresolved" in legal.citations.values()),
        )
    if judge is None:
        return stats
    grade = judge.grade
    _require(set(grade.parts) == set(parts) and run.action == grade.action,
             "independent grade action or demand roster differs")
    _require(all(p.points <= parts[key].weight and (p.status != "missing" or p.points == 0)
                 for key, p in grade.parts.items()), "independent grade exceeds locked rubric")
    points = sum(part.points for part in grade.parts.values())
    covered = sum(part.status != "missing" for part in grade.parts.values())
    decisive = all(grade.parts[p.id].status == "correct" for p in parts.values() if p.decisive)
    stats["invented_decisive_facts"] = len(grade.invented_decisive_facts)
    stats["critical"] |= bool(grade.critical_codes or grade.invented_decisive_facts)
    stats["unresolved_judging"] = int(legal is None or grade.verdict == "insufficient_evidence")
    only_sources = case.expected_action == "answer" and run.sources_only
    if not (stats["unresolved_judging"] or only_sources):
        stats["barem_millipoints"] = points
        stats["coverage"] = (covered, len(parts))
    stats["success"] = (
        not only_sources and legal is not None and decisive and grade.verdict == "correct" and run.action == case.expected_action
        and stats["arithmetic"][0] == stats["arithmetic"][1]
        and stats["citation_recall"][0] == stats["citation_recall"][1]
        and not (stats["critical"] or stats["grounding_unresolved"])
    )
    return stats


def _wilson(hits, total):
    if not total:
        return None
    z = 1.959963984540054
    p, delta = hits / total, z * z / total
    mean = (p + delta / 2) / (1 + delta)
    width = z * sqrt((p * (1 - p) + delta / 4) / total) / (1 + delta)
    return [round(max(0, mean - width), 6), round(min(1, mean + width), 6)]


def _rate(hits, total, *, interval=False):
    return {
        "numerator": hits, "denominator": total, "rate": hits / total if total else None,
        **({"wilson_95": _wilson(hits, total)} if interval else {}),
    }


def _summary(rows):
    count = len(rows)
    total_points = sum(r["barem_millipoints"] for r in rows)
    measurements = {}
    for name in ("coverage", "facts", "relationships", "arithmetic", "citation_precision",
                 "citation_recall", "model_attempts", "false_refusal"):
        passed = sum(r[name][0] for r in rows)
        checked = sum(r[name][1] for r in rows)
        measurements[name] = _rate(passed, checked)
    times = [r["latency_ms"] for r in rows if r["latency_ms"] is not None]
    return {
        "families": count,
        "delivery_latency_ms": {"count": len(times), "p50": median(times) if times else None,
                                "max": max(times) if times else None},
        "success": _rate(sum(r["success"] for r in rows), count, interval=True),
        "delivery": _rate(sum(r["delivered"] for r in rows), count, interval=True),
        "average_barem": {
            "awarded_hundredths": total_points, "possible_hundredths": count * 1000,
            "mean": total_points / (100 * count) if count else None,
        },
        "statuses": dict(Counter(r["status"] for r in rows)),
        "actions": dict(Counter(r["action"] for r in rows)),
        "answer_origins": dict(Counter(r["source"] for r in rows)),
        "unresolved_judging": sum(r["unresolved_judging"] for r in rows),
        "grounding_unresolved": sum(r["grounding_unresolved"] for r in rows),
        "critical": sum(r["critical"] for r in rows),
        "fabricated_sources": sum(r["fabricated_sources"] for r in rows),
        "invented_decisive_facts": sum(r["invented_decisive_facts"] for r in rows),
        **measurements,
    }


def _ratio(metric, percent, *, allow_empty=False, upper=False):
    hit, total = metric["numerator"], metric["denominator"]
    if not total:
        return allow_empty
    return 100 * hit <= percent * total if upper else 100 * hit >= percent * total


def _conditions(summary, by_group):
    return {
        "successful_families": summary["success"]["numerator"] >= 85,
        "average_barem": summary["average_barem"]["awarded_hundredths"] >= 800 * TOTAL,
        "no_critical_errors": not (summary["critical"] or summary["fabricated_sources"]
                                   or summary["invented_decisive_facts"]),
        "resolved_grading": not (summary["unresolved_judging"] or summary["grounding_unresolved"]),
        "facts": all(_ratio(g["facts"], 98) for g in by_group.values()),
        "relationships": all(_ratio(g["relationships"], 98, allow_empty=True) for g in by_group.values()),
        "coverage": _ratio(summary["coverage"], 95),
        "numeric": _ratio(summary["arithmetic"], 100),
        "citation_precision": _ratio(summary["citation_precision"], 95),
        "citation_recall": _ratio(summary["citation_recall"], 90),
        "model_attempts": _ratio(summary["model_attempts"], 100),
        "false_refusal": _ratio(summary["false_refusal"], 5, upper=True),
    }


def score(root, lock_pin, receipt_pin, *, attestation_pin=None):
    lock = _read_lock(root, lock_pin)
    cal = _calibration(root, lock)
    intake, cohort, exclusions = _inputs(root, lock, cal)
    verified = _audit(root, lock, intake, lock_pin, receipt_pin, attestation_pin)
    run = Run.model_validate(_json(root, "receipt.json", receipt_pin))
    claim = Claim.model_validate(_json(root, "consumed.json", run.claim_sha256))
    _require(run.scope == lock.scope and run.runtime_sha256 == lock.runtime_sha256
             and run.lock_sha256 == claim.lock_sha256 == lock_pin and set(run.artifacts) == set(FILES)
             and run.judge_endpoint == cal.endpoint and run.judge_model == cal.model_observed and run.reasoning_effort == cal.effort
             and _stamp(lock.frozen_at) <= _stamp(claim.claimed_at) <= _stamp(run.started_at) <= _stamp(run.finished_at),
             "receipt, lock, claim, or calibrated configuration differs")
    obs, audits, reviews = (_rows(root, name, run.artifacts[name], model)
                            for name, model in zip(FILES, (Observation, LegalAudit, Judge), strict=True))
    _require(obs.keys() == cohort.keys(), "exactly one observation per frozen case is required")
    _require(verified is None or verified.keys() == cohort.keys(), "independent answer verification roster differs")
    delivered = {key for key, (row, _) in obs.items() if row.status == "completed"}
    _require(audits.keys() <= delivered and reviews.keys() <= delivered,
             "grade or legal audit for missing delivery")
    _unique([o.request_id for o, _ in obs.values()], "candidate request ID")
    _unique([r.provider_request_id for r, _ in reviews.values()], "judge request ID")
    _unique([r.request_sha256 for r, _ in reviews.values()], "judge request digest")
    _unique([r.envelope_sha256 for r, _ in reviews.values()], "judge envelope digest")
    metrics = {}
    for key, case in cohort.items():
        row, pin = obs[key]
        _require(row.input_sha256 == _sha(json_bytes(case_input(case))) and row.runtime_sha256 == lock.runtime_sha256,
                 "observation input or deployed runtime differs from lock")
        legal = audits[key][0] if key in audits else None
        judge = reviews[key][0] if key in reviews else None
        _require(all(record is None or record.observation_sha256 == pin for record in (legal, judge))
                 and (judge is None or judge.observed_model == cal.model_observed),
                 "audit or judge is bound to a different answer or model")
        if verified is not None:
            review, _ = verified[key]
            expected = (
                pin, row.response_sha256, legal.review_sha256 if legal else None,
                judge.request_sha256 if judge else None, judge.envelope_sha256 if judge else None,
                legal is not None, judge is not None,
            )
            _require((review.observation_sha256, review.candidate_response_sha256, review.legal_review_sha256,
                      review.judge_request_sha256, review.judge_envelope_sha256,
                      review.legal_verified, review.academic_only_verified) == expected,
                     "independent review is bound to another answer, source policy, or grade")
        metrics[key] = _measurement(case, row, legal, judge)

    overall = _summary(list(metrics.values()))
    groups = {group: _summary([metrics[k] for k, case in cohort.items() if case.group == group]) for group in GROUPS}
    strata = {source: _summary([metrics[k] for k, case in cohort.items() if case.source == source]) for source in SOURCES}
    criteria = _conditions(overall, groups)
    passed = all(criteria.values())
    return {
        "schema": REPORT_SCHEMA, "scope": lock.scope, "runtime_sha256": lock.runtime_sha256,
        "lock_sha256": lock_pin, "receipt_sha256": receipt_pin, "attestation_sha256": attestation_pin,
        "overall": overall, "groups": groups,
        "source_strata": strata, "exclusion_counts": exclusions, "thresholds_met": criteria, "criteria_pass": passed,
        "supplemental_pass": passed and lock.scope == "live", "authorizes_public": False,
    }


def require_supplement(root, *, runtime_pin, lock_pin, receipt_pin, attestation_pin, report_pin):
    """Reproduce the full result and bind it to an already verified release runtime."""
    report = _json(root, "complex-report.json", report_pin)
    reproduced = score(root, lock_pin, receipt_pin, attestation_pin=attestation_pin)
    _require(report == reproduced and reproduced["scope"] == "live"
             and reproduced["runtime_sha256"] == runtime_pin and reproduced["supplemental_pass"],
             "complex examination release evidence is absent, stale, or did not meet its threshold")
    return reproduced


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(required=True, dest="command")
    for name in ("freeze", "claim", "score"):
        command = sub.add_parser(name, allow_abbrev=False)
        command.add_argument("root", type=Path)
        if name != "freeze":
            command.add_argument("--lock-sha256", required=True)
        if name != "score":
            command.add_argument("--utc", required=True, help="UTC timestamp such as 2026-12-15T09:00:00Z")
        if name == "freeze":
            for key in ("reference-sha256", "exclusions-sha256", "calibration-sha256",
                        "runtime-sha256", "candidate-model"):
                command.add_argument("--" + key, required=True)
            command.add_argument("--scope", choices=("live", "fixture"), required=True)
            command.add_argument("--intake-sha256")
        if name == "score":
            command.add_argument("--receipt-sha256", required=True)
            command.add_argument("--attestation-sha256")

    args = parser.parse_args(argv)
    try:
        if args.command == "freeze":
            record = freeze(args.root, args.reference_sha256, args.exclusions_sha256,
                            args.calibration_sha256, args.runtime_sha256, args.candidate_model, args.utc, args.scope,
                            intake_pin=args.intake_sha256)
            print(_fresh(args.root / "lock.json", record))
            return 0
        if args.command == "claim":
            print(consume(args.root, args.lock_sha256, args.utc))
            return 0
        result = score(args.root, args.lock_sha256, args.receipt_sha256, attestation_pin=args.attestation_sha256)
        print(_fresh(args.root / "complex-report.json", result))
        return 0 if result["supplemental_pass"] else 3
    except (ValueError, OSError) as exc:
        print(f"Complex exam gate: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
