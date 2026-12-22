"""The general rule of form is distinct from recognition after a defect."""
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.tf_verifier import civil_test_source_requirements, verified_civil_test
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


def statement(text):
    return parse_legal_query(text, mode=ArchetypeMode.TRUE_FALSE)


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("civil-form") / "civil.db"
    build_vietlaw_db(path)
    return path


@pytest.mark.parametrize("q", [
    "Đúng hay sai? Mọi giao dịch dân sự đều phải được lập thành văn bản. Hãy giải thích và nêu một phản ví dụ.",
    "Tất cả các giao dịch dân sự đều bắt buộc phải lập thành văn bản. Đúng hay sai?",
    "Đúng hay sai: Giao dịch dân sự luôn phải được thể hiện bằng văn bản?",
    "Mọi giao dịch dân sự đều phải giao kết bằng văn bản.",
])
def test_general_form_is_not_a_cure_for_defective_documents(corpus, q):
    with CorpusStore(corpus) as store:
        docs = store.exact_article_lookup("BLDS2015", 119)
        wrong = store.exact_article_lookup("BLDS2015", 129)
    parsed = statement(q)
    assert civil_test_source_requirements(parsed) == ((119, 1), (119, 2))
    assert verified_civil_test(parsed, wrong) is None
    assert verified_civil_test(parsed, [docs[0].model_copy(update={"is_active":False})]) is None
    truncated = docs[0].model_copy(update={"content":docs[0].content.split("\n2.")[0]})
    assert verified_civil_test(parsed, [truncated]) is None
    answer = verified_civil_test(parsed, docs).render()
    assert answer.startswith("**SAI.") and "Điều 129" not in answer
    assert all(x in answer.casefold() for x in ("lời nói", "hành vi cụ thể", "thông điệp dữ liệu", "công chứng", "chứng thực", "đăng ký"))


@pytest.mark.parametrize("q", [
    "Không phải mọi giao dịch dân sự đều phải lập thành văn bản.",
    "Tất cả giao dịch dân sự liên quan đến quyền sử dụng đất đều phải lập thành văn bản.",
    "Mọi giao dịch dân sự không lập thành văn bản đều vô hiệu.",
    "Mọi giao dịch dân sự phải lập thành văn bản nếu luật yêu cầu.",
    "Mọi giao dịch dân sự đều phải lập thành văn bản và công chứng.",
    "Mọi giao dịch dân sự đều phải lập thành văn bản. Phân tích thêm Điều 129 BLDS.",
    "Mọi giao dịch dân sự đều được lập thành văn bản.",
    "Mọi giao dịch dân sự đều phải lập thành văn bản. Nếu không thì hậu quả thế nào?",
])
def test_negation_special_forms_and_multiple_propositions_do_not_take_general_rule(q):
    assert not civil_test_source_requirements(statement(q))


def test_auto_answer_anchored_in_both_verified_clauses(corpus, tmp_path):
    cfg = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path / "s.db",
                          prefer_verified_civil=True, strict_study_scope=True, load_neural_models=False)
    with TestClient(create_app(settings=cfg, llm_client=object())) as client:
        r = client.post("/api/v1/chat", json={
            "query": "Đúng hay sai? Mọi giao dịch dân sự đều phải lập thành văn bản. Giải thích và nêu phản ví dụ.",
            "archetype_mode": "AUTO", "stream": False,
        })
        assert r.status_code == 200
        result = r.json()
        assert result["telemetry"]["answer_source"] == "symbolic"
        assert result["symbolic_anchor"]["verdict"] == "SAI"
        assert result["provenance"]["verified_parts"]["source_ids"] == ["BLDS2015_D119"]
        assert "Khoản 2 Điều 119" in result["answer"] and "Điều 129" not in result["answer"]
