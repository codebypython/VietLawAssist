"""Regression tests for the missing bracket of a completed offence under BLHS Article 123."""

import os
from pathlib import Path
from datetime import date
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode


@pytest.fixture(scope="module")
def corpus():
    stage = os.environ.get("VLA_STAGE_PACKAGE")
    if not stage:
        pytest.skip("Requires the staged legal edition corpus")
    return Path(stage) / "webroot/civil.db"


DAY = date(2026, 12, 15)
QUERY = "A 13 tuổi thực hiện tội giết người. A có phải chịu TNHS không?"


def solve(question, db):
    return resolve_symbolic_reply(ArchetypeMode.CRIMINAL_AGE, question, db_path=db, as_of=DAY)


@pytest.mark.parametrize(("age", "result"), [(13, False), (14, True), (15, True), (16, True)])
def test_age_invariant_across_completed_brackets(age, result, corpus):
    reply = solve(QUERY.replace("13 tuổi", f"{age} tuổi"), corpus)
    assert reply.source == "symbolic"
    anchor = reply.anchor
    assert anchor["status"] == "CONDITIONAL"
    assert anchor["age_requirement_met"] is result
    assert anchor["criminal_liability_determined"] is False
    assert anchor["severity_resolved"] is None
    assert [
        (r["clause_number"], r["severity_resolved"], r["maximum_label"], r["age_requirement_met"])
        for r in anchor["structured_table"]
    ] == [
        (1, "EXTREMELY_SERIOUS", "tử hình", result),
        (2, "VERY_SERIOUS", "15 năm tù", result),
    ]
    assert "Điều 9" in reply.answer and "Điều 12" in reply.answer
    assert "chưa đủ tình tiết" in reply.answer.casefold()
    if age == 13:
        assert "chưa đủ 14 tuổi" in reply.answer.casefold()
        assert "không đáp ứng điều kiện tuổi" in reply.answer.casefold()


@pytest.mark.parametrize(("clause", "severity"), [(1, "EXTREMELY_SERIOUS"), (2, "VERY_SERIOUS")])
def test_explicit_bracket_remains_verified(clause, severity, corpus):
    reply = solve(
        f"A 13 tuổi thực hiện tội giết người theo khoản {clause} Điều 123 BLHS 2015. A có phải chịu TNHS không?",
        corpus,
    )
    assert reply.anchor["status"] == "VERIFIED"
    assert reply.anchor["age_requirement_met"] is False
    assert reply.anchor["severity_resolved"] == severity


def test_explicit_hypothetical_maximum_remains_single_bracket(corpus):
    reply = solve(
        "A 15 tuổi thực hiện tội giết người theo Điều 123 BLHS 2015. Giả định mức cao nhất của khung là 15 năm tù. A có phải chịu TNHS không?",
        corpus,
    )
    assert reply.anchor["status"] == "VERIFIED"
    assert reply.anchor["severity_resolved"] == "VERY_SERIOUS"


def test_preparation_case_stays_a_separate_question(corpus):
    dated = "Ngày 05/09/2022, người 15 tuổi 3 tháng chuẩn bị phạm tội giết người theo khoản 1 Điều 123 BLHS. Người đó có phải chịu TNHS không?"
    reply = solve(dated, corpus)
    assert reply.anchor["stage"] == "preparation"
    assert reply.anchor["preparation_punishable"] is True
    assert "Điều 14" in reply.answer


@pytest.mark.parametrize(
    "question",
    [
        "A 15 tuổi chuẩn bị phạm tội giết người. A có phải chịu TNHS không?",
        "A 15 tuổi thực hiện hành vi phạm tội chưa đạt theo Điều 123 BLHS 2015. A có phải chịu TNHS không?",
        "A 15 tuổi phạm tội trộm cắp tài sản theo Điều 173 BLHS 2015. A có phải chịu TNHS không?",
        "A 15 tuổi phạm tội giết người theo khoản 3 Điều 123 BLHS 2015. A có phải chịu TNHS không?",
    ],
)
def test_incomplete_cases_still_ask(question, corpus):
    reply = solve(question, corpus)
    assert reply.source == "clarification"
    assert reply.anchor is None


def test_incomplete_index_does_not_publish_partial_options(corpus):
    with patch("VietLawAssist_Cloud_V2.backend.symbolic_bridge.completed_penalty_brackets", return_value={}):
        assert solve(QUERY, corpus).source == "clarification"


def test_asgi_returns_grounded_age_result(tmp_path, monkeypatch, corpus):
    root = corpus.parent
    monkeypatch.setenv("VIETLAW_V3_ACADEMIC_DB", str(root / "academic.sqlite"))
    monkeypatch.setenv("VIETLAW_V3_KNOWLEDGE_SHA256", os.environ["VLA_V31_ESTATE_LEGAL_SHA256"])
    monkeypatch.setenv(
        "VIETLAW_V3_TOKENIZER_PATH", str(root / "VietLawAssist_Cloud_V2/runtime_data/tokenizer")
    )

    class Stub:
        calls = []

        async def stream_chat(self, *, messages, temperature):
            self.calls.append(messages)
            if False:
                yield

    worker = Stub()
    settings = CloudV2Settings(
        v3_enabled=True,
        corpus_db_path=corpus,
        v3_legal_db=corpus,
        sessions_db_path=tmp_path / "isolated.sqlite",
    )
    with TestClient(create_app(settings=settings, llm_client=worker)) as client:
        response = client.post(
            "/api/v1/chat", json={"query": QUERY, "as_of": DAY.isoformat(), "stream": False}
        )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "không đáp ứng điều kiện tuổi" in payload["answer"].casefold()
    assert "khoản 1 điều 123" in payload["answer"].casefold()
    assert "khoản 2 điều 123" in payload["answer"].casefold()
    assert "người trong đề chưa đến tuổi chịu trách nhiệm hình sự" in payload["answer"].casefold()
    assert worker.calls == []


@pytest.mark.parametrize("age", [12, 13, 14, 15, 16])
@pytest.mark.parametrize(
    "description",
    [
        "tội giết người",
        "tội giết người theo khoản 1 và khoản 2 Điều 123 BLHS",
        "tội trộm cắp tài sản theo khoản 2 và khoản 3 Điều 173 BLHS",
    ],
)
def test_multiple_brackets_explain_the_absolute_lower_age_limit(age, description, corpus):
    reply = solve(f"An {age} tuổi thực hiện {description}. An có phải chịu TNHS không?", corpus)
    assert reply.source == "symbolic"
    assert reply.anchor["status"] == "CONDITIONAL"
    assert reply.anchor["criminal_liability_determined"] is False
    assert reply.anchor["age_years"] == age
    text = reply.answer.casefold()
    if age < 14:
        assert reply.anchor["age_requirement_met"] is False
        assert "người chưa đủ 14 tuổi không phải chịu trách nhiệm hình sự" in text
        assert "người trong đề chưa đến tuổi chịu trách nhiệm hình sự" in text
        assert "không đáp ứng điều kiện tuổi" in text
    else:
        assert "phải chịu trách nhiệm hình sự" not in text
        assert "chưa đến tuổi chịu trách nhiệm hình sự" not in text
