"""A class inclusion is not an equivalence. Test both orientations and scope."""
import pytest

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("tf-concepts")/"law.db")


@pytest.mark.parametrize("query,verdict,chapter", [
    ("Đúng hay sai? Mọi quan hệ xã hội đều là quan hệ pháp luật. Giải thích và nêu phản ví dụ.", "SAI", 4),
    ("Nhận định đúng hay sai: Không phải mọi quan hệ xã hội đều là quan hệ pháp luật.", "ĐÚNG", 4),
    ("Đúng hay sai? Tất cả các quan hệ pháp luật đều là quan hệ xã hội.", "ĐÚNG", 4),
    ("Đúng hay sai? Không phải mọi quan hệ pháp luật đều là quan hệ xã hội.", "SAI", 4),
    ("Nhận định đúng hay sai: Mọi hành vi trái pháp luật đều là vi phạm pháp luật. Giải thích.", "SAI", 5),
    ("Đúng hay sai? Không phải mọi hành vi trái pháp luật đều là vi phạm pháp luật.", "ĐÚNG", 5),
    ("Đúng hay sai? Mọi vi phạm pháp luật đều là hành vi trái pháp luật.", "ĐÚNG", 5),
])
def test_proposition_is_bound_to_its_course_source(law, tmp_path, query, verdict, chapter):
    response, _, calls = exchange(law, tmp_path/"sess.db", query=query, mode="AUTO", stream=True)
    assert calls == 0 and response["telemetry"]["answer_source"] == "evidence_rule"
    assert response["answer"].startswith(verdict)
    assert f"Chương {chapter}" in response["answer"]
    assert "Điều 16" not in response["answer"]
    assert response["telemetry"]["guardrail"]["verified_count"] == 0
    if chapter == 4:
        assert "quyền" in response["answer"] and "nghĩa vụ" in response["answer"]
    else:
        assert "năng lực" in response["answer"] and "lỗi" in response["answer"]


@pytest.mark.parametrize("text", [
    "Đúng hay sai? Mọi hành vi trái pháp luật đều là vi phạm pháp luật hình sự.",
    "Đúng hay sai? Mọi quan hệ xã hội đều là quan hệ pháp luật nếu có đủ điều kiện.",
    "Đúng hay sai? Không phải mọi quan hệ xã hội đều không phải là quan hệ pháp luật.",
    "Đúng hay sai? Không phải không phải mọi quan hệ pháp luật đều là quan hệ xã hội.",
    "Đúng hay sai? Mọi quan hệ pháp luật đều là quan hệ xã hội. Còn quan hệ thứ hai thì sao?",
    "Theo Điều 16 Hiến pháp, mọi quan hệ xã hội đều là quan hệ pháp luật, đúng hay sai?",
    "Đúng hay sai? Mọi quan hệ xã hội đều là quan hệ xã hội.",
    "Đúng hay sai? Mọi quan hệ xã hội đều là vi phạm pháp luật.",
    "Đúng hay sai? Tất cả quan hệ xã hội đều là quan hệ pháp luật? Giải thích cả ví dụ sau.",
])
def test_reject_conditional_negation_or_other_subject(text):
    from VietLawAssist_Cloud_V2.backend.tf_doctrine import course_proposition
    assert course_proposition(text) is None


def test_refuse_unavailable_outdated_or_negated_source(law):
    from VietLawAssist_Cloud_V2.backend.tf_doctrine import course_proposition
    q = "Đúng hay sai? Mọi quan hệ xã hội đều là quan hệ pháp luật."
    p = course_proposition(q)
    with CorpusStore(law) as db:
        docs = RAGPipelineV2(db).retrieve(q,mode=ArchetypeMode.TRUE_FALSE).evidence
    d = next(d for d in docs if d.doc_id==p.doc_id)
    assert p.render([d])
    assert p.render([d.model_copy(update={"content": d.content.replace("xã hội", "xã\nhội")})])
    assert not p.render([d.model_copy(update={"content": d.content+"\nĐịnh nghĩa trên đã bị thay thế."})])
    assert not p.render([])
    for patch in ({"is_active":False}, {"content":"Không đúng. "+d.content},
                  {"content":d.content.replace("là quan hệ xã hội","không phải là quan hệ xã hội")},
                  {"chapter_number":1}, {"doc_type":"article"}):
        assert not p.render([d.model_copy(update=patch)])


@pytest.mark.parametrize("query, label, example", [
    ("Mọi quan hệ xã hội đều là quan hệ pháp luật. Đúng/Sai?", "SAI", "lời hẹn"),
    ("Đúng/Sai: Không phải mọi vi phạm pháp luật đều là hành vi trái pháp luật.", "SAI", "năng lực"),
    ("Mọi quan hệ xã hội đều không phải là quan hệ pháp luật. Đúng hay sai?", "SAI", "thuê xe"),
    ("Đúng hay sai? Mọi quan hệ pháp luật đều không phải là quan hệ xã hội.", "SAI", "thuê xe"),
    ("Đúng hay sai? Tất cả các vi phạm pháp luật đều không phải là hành vi trái pháp luật.", "SAI", "có lỗi"),
    ("Đúng hay sai? Không có hành vi trái pháp luật nào là vi phạm pháp luật.", "SAI", "có lỗi"),
])
def test_scope_of_negation_in_auto(law, tmp_path, query, label, example):
    response, _, calls = exchange(law, tmp_path/"sess.db", query=query, mode="AUTO", stream=True)
    assert calls == 0 and response["telemetry"]["answer_source"] == "evidence_rule"
    assert response["answer"].startswith(label)
    assert example in response["answer"]
    if "đều không phải" in query or "Không có" in query:
        assert "đồng thời" in response["answer"]


@pytest.mark.parametrize("query", [
    "Đúng/Sai? Mọi quan hệ xã hội / đều là quan hệ pháp luật.",
    "Đúng/Sai? Không có quan hệ xã hội nào là quan hệ pháp luật nếu chưa đăng ký.",
    "Đúng/Sai? Mọi vi phạm pháp luật không phải đều là hành vi trái pháp luật.",
    "Đúng/Sai? Mọi vi phạm pháp luật đều là hành vi trái pháp luật. Đúng/Sai? Còn tội phạm?",
])
def test_uncertain_negation_and_operators_defer(query):
    from VietLawAssist_Cloud_V2.backend.tf_doctrine import course_proposition
    assert course_proposition(query) is None
