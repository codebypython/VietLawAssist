"""Several possible sentencing brackets for a single offence and age."""

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("age-options") / "corpus.db"
    build_vietlaw_db(path)
    return path


def assess(corpus, age, reference, offence="trộm cắp tài sản"):
    return resolve_symbolic_reply(
        ArchetypeMode.CRIMINAL_AGE,
        f"Người thực hiện hành vi {age} tuổi phạm tội {offence} theo {reference}. "
        "Phân tích điều kiện độ tuổi chịu trách nhiệm hình sự cho các trường hợp được nêu.",
        db_path=corpus,
    )


@pytest.mark.parametrize("reference", [
    "khoản 2 Điều 173 BLHS hoặc khoản 3 Điều 173 BLHS",
    "khoản 2 và khoản 3 Điều 173 BLHS",
    "Điều 173 BLHS, trường hợp thứ nhất có khung phạt tù từ 2 năm đến 7 năm, "
    "trường hợp thứ hai có khung phạt tù từ 7 năm đến 15 năm",
    "Điều 173 BLHS, xét mức cao nhất lần lượt là 7 và 15 năm tù",
    "Điều 173 BLHS, xét lần lượt khung phạt tù từ 2 đến 7 năm và khung phạt tù từ 7 đến 15 năm",
    "khoản 2, hoặc khoản 3 Điều 173 BLHS",
])
def test_opposite_outcomes_across_the_seven_year_boundary(corpus, reference):
    reply = assess(corpus, 15, reference)
    assert reply.source == "symbolic"
    assert reply.anchor["status"] == "CONDITIONAL"
    assert reply.anchor["age_requirement_met"] is None
    assert reply.anchor["criminal_liability_determined"] is False
    assert reply.anchor["severity_resolved"] is None
    assert [
        (row["clause_number"], row["max_penalty_years"], row["severity_resolved"], row["age_requirement_met"])
        for row in reply.anchor["structured_table"]
    ] == [(2, 7, "SERIOUS", False), (3, 15, "VERY_SERIOUS", True)]
    assert "Khoản 2 Điều 173" in reply.answer and "Khoản 3 Điều 173" in reply.answer
    assert "Điều 9" in reply.answer and "khoản 2 điều 12" in reply.answer.casefold()
    assert "không đáp ứng điều kiện tuổi" in reply.answer and "đáp ứng điều kiện tuổi" in reply.answer


def test_general_age_threshold_holds_in_both_brackets(corpus):
    reply = assess(corpus, 16, "khoản 2 và 3 Điều 173 BLHS")
    assert reply.anchor["age_requirement_met"] is True
    assert reply.anchor["severity_resolved"] is None
    assert all(row["age_requirement_met"] for row in reply.anchor["structured_table"])
    assert "khoản 1 Điều 12" in reply.answer and "ngoại lệ" in reply.answer


def test_multiple_brackets_of_another_offence(corpus):
    reply = assess(corpus, 15, "khoản 2, 3 và 4 Điều 178 BLHS",
                   offence="hủy hoại hoặc cố ý làm hư hỏng tài sản")
    assert [row["clause_number"] for row in reply.anchor["structured_table"]] == [2, 3, 4]
    assert [row["max_penalty_years"] for row in reply.anchor["structured_table"]] == [7, 10, 20]
    assert [row["age_requirement_met"] for row in reply.anchor["structured_table"]] == [False, True, True]


@pytest.mark.parametrize("reference", [
    "khoản 2 Điều 173 BLHS (tối đa 15 năm tù) hoặc khoản 3 Điều 173 BLHS (tối đa 7 năm tù)",
    "khoản 2 và khoản 5 Điều 173 BLHS",
    "khoản 2 và khoản 9 Điều 173 BLHS",
    "Điều 173 BLHS, xét mức cao nhất lần lượt là 8 và 15 năm tù",
    "Điều 173 BLHS",
])
def test_missing_or_conflicting_brackets_request_clarification(corpus, reference):
    reply = assess(corpus, 15, reference)
    assert reply.source == "clarification"
    assert reply.anchor is None
    assert "làm rõ" in reply.answer


def test_missing_corpus_does_not_assert_bracket_provenance(tmp_path):
    reply = assess(tmp_path / "missing.db", 15, "khoản 2 và khoản 3 Điều 173 BLHS")
    assert reply.source == "clarification"
    assert reply.anchor is None


def test_alternative_articles_need_clarification(corpus):
    reply = assess(corpus, 15, "khoản 2 Điều 173 BLHS hoặc khoản 3 Điều 178 BLHS")
    assert reply.source == "clarification"
    assert reply.anchor is None


def test_inconsistent_named_offence_needs_clarification(corpus):
    reply = assess(corpus, 15, "khoản 2 và khoản 3 Điều 178 BLHS")
    assert reply.source == "clarification"
    assert "mâu thuẫn" in reply.answer


def test_one_explicit_bracket_preserves_existing_contract(corpus):
    reply = assess(corpus, 15, "khoản 3 Điều 173 BLHS, mức cao nhất 15 năm tù")
    assert reply.anchor["status"] == "VERIFIED"
    assert reply.anchor["age_requirement_met"] is True
    assert reply.anchor["severity_resolved"] == "VERY_SERIOUS"
    assert len(reply.anchor["structured_table"]) == 1


def test_auto_answer_and_history_include_all_options(corpus, tmp_path):
    class NoModel:
        async def stream_chat(self, **kwargs):
            pytest.fail("A model call would bypass the statutory options")
            yield

    settings = CloudV2Settings(
        corpus_db_path=corpus, sessions_db_path=tmp_path / "sessions.db", load_neural_models=False,
    )
    query = (
        "Trong giả định một người 15 tuổi phạm tội trộm cắp tài sản theo khoản 2 hoặc khoản 3 "
        "Điều 173 BLHS, hãy xét tuổi chịu trách nhiệm hình sự cho từng khung hình phạt."
    )
    with TestClient(create_app(settings=settings, llm_client=NoModel())) as client:
        response = client.post("/api/v1/chat", json={"query": query, "stream": False})
        assert response.status_code == 200
        data = response.json()
        assert data["mode"] == "CRIMINAL_AGE"
        assert data["telemetry"]["answer_source"] == "symbolic"
        assert len(data["symbolic_anchor"]["structured_table"]) == 2
        turns = client.app.state.session_store.get_session_turns(data["session_id"])
        assert turns[-1]["role"] == "assistant" and turns[-1]["id"] == data["turn_id"]
        assert turns[-1]["content"] == data["answer"]

        verified = client.post("/api/v1/verify/criminal-age", json={"query": query})
        assert verified.status_code == 200
        assert verified.json()["solution_text"] == data["answer"]
        assert verified.json()["penalty_options"] == data["symbolic_anchor"]["structured_table"]
