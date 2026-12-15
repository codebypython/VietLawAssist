"""Dated facts and dependencies when the generation worker fails validation."""
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from engine.tests.test_v3_chat import body, server, db
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings

DATA = Path(__file__).resolve().parents[2] / "research/v3/unified/exam_dev_data/cases.jsonl"


def dev(name):
    return next(row["question"] for row in map(json.loads, DATA.read_text(encoding="utf8").splitlines())
                if row["id"] == f"v31-dev-{name}")


@pytest.fixture(scope="module")
def candidate(tmp_path_factory):
    from engine.tests.test_v31_estate_writer import Worker
    path = os.getenv("VLA_V31_ESTATE_LEGAL_DB")
    digest = os.getenv("VLA_V31_ESTATE_LEGAL_SHA256")
    if not (path and digest):
        pytest.skip("Requires a pinned dated V3 legal corpus")
    home = Path(os.environ.get("VLA_V3_DATA_HOME") or Path.home() / ".codex/vietlaw-v3")
    worker = Worker(*["Thông tin sai. Điều 9999."] * 60)
    cfg = CloudV2Settings(
        sessions_db_path=tmp_path_factory.mktemp("v31-editions") / "state.db", v3_enabled=True,
        v3_tokenizer_path=home / "03-knowledge/locks/tokenizer-cpu/assets",
        v3_legal_db=Path(path), v3_legal_sha256=digest,
    )
    with TestClient(create_app(settings=cfg, llm_client=worker)) as client:
        yield client


def submit(candidate, title):
    req = body(dev(title))
    response = candidate.post("/api/v1/chat", json=req)
    assert response.status_code == 200
    payload = response.json()
    assert candidate.post("/api/v1/chat", json=req).json() == payload
    assert "Điều 9999" not in response.text and "Thông tin sai" not in response.text
    prov = payload["provenance"]
    parts = prov["exam"]["parts"]
    available = {(hit["doc_id"], hit["as_of"]) for hit in prov.get("statutory_hits", [])}
    for part in parts:
        for day, ids in part.get("source_dates", {}).items():
            assert all((key, day) in available for key in ids)
    return payload, parts


def test_second_opening_only_carries_spouse_entitlement_once(candidate):
    record, (one, two, total) = submit(candidate, "estate-two-successions")
    assert record["provenance"]["exam"]["complete"]
    assert one["as_of"] == "2024-04-01" and two["as_of"] == "2025-09-01"
    assert two["facts"]["carried_entitlement_exact_vnd"] == "375000000"
    assert "BLDS2015_D614" in two["source_dates"][one["as_of"]]
    assert total["facts"]["totals_exact_vnd"] == {"Hạ": "1012500000", "Khoa": "1012500000"}
    assert record["telemetry"]["model_attempted"] and not record["telemetry"]["model_authored"]
    assert record["answer"].count("Bước 5") == 2


def test_age_crossing_birthday_keeps_both_references(candidate):
    record, (a, b, c) = submit(candidate, "age-two-dates")
    assert record["provenance"]["exam"]["complete"]
    assert [person["age_years"] for person in a["facts"]["people"]] == [15, 16]
    assert [person["meets_age_condition"] for person in b["facts"]["people"]] == [False, True]
    assert [person["age_years"] for person in c["facts"]["people"]] == [16, 16]
    assert set(c["source_dates"]) == {"2026-02-25", "2026-02-26"}
    assert record["telemetry"]["model_attempted"] and not record["telemetry"]["model_authored"]


@pytest.mark.parametrize("title", ["rule-borrowed-penalty", "rule-hidden-regulation"])
def test_provided_rule_is_local_to_question_even_when_lookup_date_is_unavailable(candidate, title):
    result, parts = submit(candidate, title)
    expected = "clarification" if title == "rule-borrowed-penalty" else "answer"
    assert [p["status"] for p in parts] == ["answer"] * (len(parts) - 1) + [expected]
    assert all(p["basis"] == "provided_hypothetical_text" for p in parts)
    assert not result["provenance"]["statutory_hits"] and result["telemetry"]["model_attempted"]
    assert all(not p["source_ids"] and not p.get("as_of") for p in parts)
    assert any(r["status"] == "not_provided" for p in parts for r in p["references"])


def test_one_line_paste_dispatches_separate_requests(server):
    from engine.tests.test_v3_chat import QUESTION, GOOD_DRAFT
    client, worker = server
    query = f"Câu 1. {QUESTION} Câu 2. Hôm nay trời có mưa không?"
    worker.drafts = [GOOD_DRAFT] * 6
    record = client.post("/api/v1/chat", json=body(query)).json()
    assert len(record["provenance"]["exam"]["parts"]) == 2
    assert worker.calls and "trời có mưa" not in str(worker.calls[0])
