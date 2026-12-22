"""Open, synthetic exercises for outcome routing and the statutory ceiling."""
import sqlite3
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    extract_criminal_age_from_query, resolve_symbolic_reply,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode as Mode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("auto-age") / "dev.db"
    build_vietlaw_db(path)
    return path


@pytest.mark.parametrize("text", [
    "Khoa 15 tuổi trộm cắp tài sản. Xét điều kiện tuổi khi thiếu khoản áp dụng.",
    "Trúc 15 tuổi cướp giật tài sản. Xác định trách nhiệm hình sự theo độ tuổi.",
    "Nam 15 tuổi trộm cắp tài sản. Khung hình phạt cao nhất là 15 năm tù. Xét tuổi chịu TNHS.",
    "Điều kiện về tuổi chịu TNHS của An khi 15 tuổi trộm cắp tài sản là gì?",
])
def test_age_without_mode_or_explicit_code(text):
    assert detect_archetype_mode(text) == Mode.CRIMINAL_AGE
    assert detect_archetype_mode(text, "FREE_CHAT") == Mode.FREE_CHAT


@pytest.mark.parametrize("text", [
    "An 15 tuổi mua một chiếc xe do trộm cắp mà có. Phân tích hiệu lực giao dịch dân sự.",
    "Chị Thu 20 tuổi bị trộm cắp tài sản. Hỏi về nghĩa vụ bồi thường thiệt hại.",
    "Minh 15 tuổi đi học. Xét điều kiện tuổi để kết hôn.",
    "Người 15 tuổi trộm cắp tài sản luôn chịu TNHS. Nhận định đúng hay sai?",
])
def test_age_needs_criminal_intent_in_the_question(text):
    assert detect_archetype_mode(text) != Mode.CRIMINAL_AGE


def test_violation_distinct_from_general_explanation():
    q = ("An cố ý làm hỏng điện thoại của bạn. Đề không cho biết giá trị thiệt hại. "
         "Phân tích hành vi và trách nhiệm pháp lý của An.")
    assert detect_archetype_mode(q) == Mode.VPPL_ELEMENTS
    assert detect_archetype_mode("Phân biệt hành vi và trách nhiệm pháp lý.") == Mode.GENERAL_THEORY


@pytest.mark.parametrize("label", [
    "mức cao nhất của khung hình phạt là 3 năm tù",
    "mức tối đa là 3 năm tù",
    "khung hình phạt cao nhất là 3 năm tù",
])
def test_maximum_in_full_sentence(label):
    q = f"B sinh ngày 03/03/2010. Ngày 07/05/2025 B phạm tội theo khoản 1 Điều 173 BLHS, {label}."
    data = extract_criminal_age_from_query(q)[0]
    assert data.max_penalty_years == 3
    assert (data.offense_article_blhs, data.offense_clause_blhs) == (173, 1)


def test_explicit_conflicting_maximum_cannot_be_dropped(corpus):
    q = ("Người 15 tuổi phạm tội trộm cắp theo khoản 1 Điều 173 BLHS. "
         "Mức cao nhất của khung hình phạt là 15 năm tù. Xét tuổi chịu TNHS.")
    reply = resolve_symbolic_reply(Mode.CRIMINAL_AGE, q, db_path=corpus)
    assert reply.source == "clarification" and reply.anchor is None


def test_named_offence_must_match_article(corpus):
    q = "Thảo 15 tuổi phạm tội trộm cắp tài sản theo khoản 3 Điều 178 BLHS. Xét tuổi chịu TNHS."
    reply = resolve_symbolic_reply(Mode.CRIMINAL_AGE, q, db_path=corpus)
    assert reply.source == "clarification" and reply.anchor is None


def test_unqualified_reference_needs_a_matching_offence_name():
    q = "Một người 15 tuổi trộm cắp tài sản theo khoản 3 Điều 173. Xét tuổi chịu TNHS."
    data = extract_criminal_age_from_query(q)[0]
    assert (data.offense_article_blhs, data.offense_clause_blhs) == (173, 3)


class NoModel:
    async def stream_chat(self, **kwargs):
        raise AssertionError("No model request expected for a statutory exercise")
        yield


def auto(corpus, tmp_path, q):
    cfg = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path / "sessions.db",
                          strict_study_scope=True, load_neural_models=False, inheritance_follow_up=True)
    with TestClient(create_app(settings=cfg, llm_client=NoModel())) as client:
        r = client.post("/api/v1/chat", json={"query": q, "archetype_mode": "AUTO", "stream": False})
        assert r.status_code == 200
        out = r.json()
        turns = client.app.state.session_store.get_session_turns(out["session_id"])
        assert turns[-1]["content"] == out["answer"]
        return out


def test_missing_bracket_in_exam_shows_conditional_results(corpus, tmp_path):
    q = "Một người 15 tuổi bị cho là đã trộm cắp tài sản. Xét điều kiện tuổi khi thiếu khoản áp dụng."
    result = auto(corpus, tmp_path, q)
    assert result["mode"] == "CRIMINAL_AGE"
    assert result["telemetry"]["answer_source"] == "symbolic"
    assert result["telemetry"]["raw_llm_used"] is False
    a = result["symbolic_anchor"]
    assert a["status"] == "CONDITIONAL" and a["age_requirement_met"] is None
    assert a["criminal_liability_determined"] is False
    assert [(r["clause_number"], r["age_requirement_met"]) for r in a["structured_table"]] == [
        (1, False), (2, False), (3, True), (4, True),
    ]
    assert "chưa xác định" in result["answer"].lower()
    assert "Điều 9" in result["answer"] and "Điều 12" in result["answer"]


@pytest.mark.parametrize("detail", [
    "chuẩn bị phạm tội trộm cắp tài sản", "phạm tội trộm cắp tài sản theo khoản 9 Điều 173 BLHS",
    "trộm cắp tài sản và cướp giật tài sản", "phạm tội chưa xác định",
])
def test_no_synthetic_brackets_when_not_safe(corpus, detail):
    q = f"Người 15 tuổi {detail}. Xét điều kiện tuổi khi thiếu khoản áp dụng."
    reply = resolve_symbolic_reply(Mode.CRIMINAL_AGE, q, db_path=corpus)
    assert reply.source == "clarification" and reply.anchor is None


def test_absent_article_nine_still_blocks_verdict(tmp_path):
    path = tmp_path / "incomplete.db"
    build_vietlaw_db(path)
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM article_clauses WHERE clause_id LIKE 'BLHS2015_D9_%'")
        conn.execute("DELETE FROM articles WHERE id = 'BLHS2015_D9'")
    result = auto(path, tmp_path, "Mai 15 tuổi phạm tội trộm cắp theo khoản 3 Điều 173 BLHS. Xét tuổi chịu TNHS.")
    assert result["telemetry"]["answer_source"] == "retrieval_abstain"
    assert not result["symbolic_anchor"]

def test_no_preparatory_penalty_in_completed_offence_scenarios(corpus):
    q = "Hưng 15 tuổi cố ý gây thương tích. Xét điều kiện tuổi khi thiếu khoản áp dụng."
    reply = resolve_symbolic_reply(Mode.CRIMINAL_AGE, q, db_path=corpus)
    assert reply.source == "symbolic"
    assert [r["clause_number"] for r in reply.anchor["structured_table"]] == [1, 2, 3, 4, 5]
    assert "Khoản 6" not in reply.answer


@pytest.mark.parametrize("q", [
    "Châu 15 tuổi trộm cắp tài sản theo khoản 2 Điều 174. Xét tuổi chịu TNHS khi thiếu khoản áp dụng.",
    "Khang 15 tuổi trộm cắp tài sản và lừa đảo chiếm đoạt tài sản. Xét tuổi chịu TNHS khi thiếu khoản áp dụng.",
    "Tú 15 tuổi trộm cắp tài sản theo Điều 173 BLDS. Xét điều kiện tuổi khi thiếu khoản áp dụng.",
    "Nghĩa 15 tuổi là bị hại trong vụ trộm cắp tài sản. Xét điều kiện tuổi khi thiếu khoản áp dụng.",
])
def test_open_brackets_exclude_victim_multiple_offences_or_wrong_law(corpus, q):
    reply = resolve_symbolic_reply(Mode.CRIMINAL_AGE, q, db_path=corpus)
    assert reply.source == "clarification" and not reply.anchor


def test_incomplete_snapshot_cannot_supply_all_brackets(tmp_path):
    path = tmp_path / "missing-clause.db"
    build_vietlaw_db(path)
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM article_clauses WHERE clause_id = 'BLHS2015_D173_K4'")
    q = "Yến 15 tuổi trộm cắp tài sản. Xét điều kiện tuổi khi thiếu khoản áp dụng."
    reply = resolve_symbolic_reply(Mode.CRIMINAL_AGE, q, db_path=path)
    assert reply.source == "clarification" and not reply.anchor
