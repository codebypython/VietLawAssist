"""Identify a source by legal issue, including cases with no named provision."""
import pytest

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode as M
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2, _course_topic_documents
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


CAPACITY = {"BLDS2015_D16", "BLDS2015_D21"}
STRUCTURE = {"TH_CH04_SEC02_QPPL_EXPRESSION"}
RETRO = {"VBQPPL2025_D55", "VBQPPL2025_D58"}


@pytest.fixture(scope="module")
def rag(tmp_path_factory):
    with CorpusStore(build_pinned_corpus(tmp_path_factory.mktemp("scope") / "law.db")) as store:
        yield RAGPipelineV2(store)


@pytest.mark.parametrize("text,refs", [
    ("Em bé có thể có quyền sở hữu, nhưng có được tự mình bán tài sản hay không?", CAPACITY),
    ("Giải thích năng lực pháp luật và năng lực hành vi dân sự của người chưa thành niên.", CAPACITY),
    ("Khánh 12 tuổi muốn tự dùng tiền mua máy ảnh. Có phải người chưa đủ tuổi không có quyền sở hữu?", CAPACITY),
    ("Trẻ dưới sáu tuổi có quyền nhận quà không và ai xác lập giao dịch?", CAPACITY),
    ("Giải thích cách thể hiện một quy phạm pháp luật trong nhiều điều luật.", STRUCTURE),
    ("Mệnh lệnh đặt tại một điều, còn hậu quả được ghi ở điều khác. Giải thích.", STRUCTURE),
    ("Có bắt buộc cả ba bộ phận của quy tắc phải nằm cùng một điều?", STRUCTURE),
    ("Văn bản mới có được hồi tố trách nhiệm pháp lý nặng hơn không?", RETRO),
    ("Nếu văn bản mới tăng trách nhiệm pháp lý đối với hành vi đã hoàn thành thì áp dụng thế nào?", RETRO),
    ("Trình bày giới hạn hiệu lực trở về trước của văn bản quy phạm pháp luật.", RETRO),
])
@pytest.mark.parametrize("mode", [M.FREE_CHAT, M.TRUE_FALSE, M.GENERAL_THEORY])
def test_inferred_sources_not_explicit_cites(text, refs, mode, rag):
    parsed = parse_legal_query(text, mode=mode)
    assert refs <= {k for k, _ in _course_topic_documents(parsed)}
    if "VBQPPL2025_D55" in refs and rag.store.get_doc_by_id("VBQPPL2025_D55") is None:
        return  # Legacy bundles have no 2025 retroactivity provision.
    result = rag.retrieve(text, mode=mode)
    assert refs <= set(result.telemetry["rubric_context_ids"])
    assert result.formatted_context and len(result.formatted_context) <= rag.max_context_chars
    assert result.telemetry["exact_hits"] == 0
    assert len(rag.retrieve(text, mode=mode, top_k=1).evidence) <= 1


@pytest.mark.parametrize("text,refs", [
    ("Chủ sở hữu 35 tuổi có quyền tự bán ô tô hay không?", CAPACITY),
    ("Người 14 tuổi có phải chịu trách nhiệm hình sự khi trộm cắp xe không?", CAPACITY),
    ("Con 13 tuổi ở với ai sau khi bố mẹ ly hôn theo Luật Hôn nhân và gia đình?", CAPACITY),
    ("Áp dụng Điều 21 BLDS 2015 với người chưa thành niên bán xe.", CAPACITY),
    ("So sánh nhiều điều trong hợp đồng dân sự.", STRUCTURE),
    ("Hậu quả của việc không trả tiền vay theo BLDS 2015.", STRUCTURE),
    ("Giải thích hồi tố theo Bộ luật Hình sự 2015.", RETRO),
    ("Hiệu lực trở về trước của văn bản theo Luật Ban hành VBQPPL 2015.", RETRO),
    ("Văn bản có hiệu lực từ tháng 1 năm 2024 có được hồi tố trách nhiệm pháp lý không?", RETRO),
    ("Văn bản mới có hiệu lực từ ngày 31/4/2025 có được hồi tố không?", RETRO),
    ("Văn bản có hiệu lực trở về trước từ năm 2030 có hợp lệ không?", RETRO),
])
def test_unrelated_time_subject_or_law_does_not_inject_material(text, refs):
    parsed = parse_legal_query(text, mode=M.GENERAL_THEORY)
    assert not refs.intersection(k for k, _ in _course_topic_documents(parsed))

@pytest.mark.parametrize("law,version", [
    ("Luật Ban hành VBQPPL năm 2025", "VBQPPL2025"),
    ("Luật Ban hành văn bản quy phạm pháp luật năm 2025", "VBQPPL2025"),
    ("Luật Ban hành VBQPPL", "VBQPPL2025"),
    ("Luật Ban hành VBQPPL năm 2015", "VBQPPL2015"),
    ("Luật số 80/2015/QH13", "VBQPPL2015"),
    ("VBQPPL 2015", "VBQPPL2015"),
    ("Luật số 64/2025/QH15", "VBQPPL2025"),
])
def test_article_law_version_binding(law,version):
    parsed = parse_legal_query(f"Giải thích Điều 55 {law}.")
    assert parsed.mentioned_laws == [version]
    assert parsed.citations[0].law_code == version


@pytest.mark.parametrize("article,when,required,excluded", [
    (55, "30/6/2025", "cấp huyện", "cấp xã"),
    (55, "01/07/2025", "cấp xã", "cấp huyện"),
    (57, "ngày 1 tháng 4 năm 2025", "tiếp tục có hiệu lực trong trường hợp", "trừ trường hợp được công bố tiếp tục"),
    (57, "02/07/2025", "trừ trường hợp được công bố tiếp tục", "tiếp tục có hiệu lực trong trường hợp"),
])
def test_amended_clause_date_is_bound_to_the_prompt(rag,article,when,required,excluded):
    question = f"Tại {when}, giải thích Điều {article} Luật số 64/2025/QH15."
    response = rag.retrieve(question,mode=M.GENERAL_THEORY)
    hit = next(doc for doc in response.evidence if doc.doc_id == f"VBQPPL2025_D{article}")
    assert required in hit.content and excluded not in hit.content
    assert required in response.formatted_context and excluded not in response.formatted_context
    assert hit.effective_date == ("2025-04-01" if "huyện" in required or "trong trường hợp" in required else "2025-07-01")


@pytest.mark.parametrize("when", ["31/03/2025", "31/04/2025", "01/03/2027", "28/08/2099"])
def test_no_unfounded_effective_version(rag,when):
    text = f"Tại ngày {when}, giải thích Điều 55 Luật số 64/2025/QH15."
    response = rag.retrieve(text,mode=M.GENERAL_THEORY)
    assert response.abstain.should_abstain and not response.formatted_context


def test_not_yet_effective_law_cannot_silently_use_old_article():
    parsed = parse_legal_query("Điều 65 Luật Ban hành VBQPPL năm 2026 quy định gì?")
    assert parsed.out_of_corpus_law_mentioned and not parsed.mentioned_laws


@pytest.mark.parametrize("when,role", [("12/06/2025",False),("01/07/2025",True)])
def test_territorial_effect_respects_the_same_amendment_date(rag,when,role):
    reply = rag.retrieve(f"Tại {when}, giải thích khoản 2 Điều 54 Luật số 64/2025/QH15.",mode=M.GENERAL_THEORY)
    doc = next(x for x in reply.evidence if x.doc_id == "VBQPPL2025_D54")
    assert ("Chủ tịch Ủy ban" in doc.content) == role
    assert ("Chủ tịch Ủy ban" in reply.formatted_context) == role


def test_capacity_does_not_introduce_irrelevant_criminal_articles(rag):
    query = ("Em Ánh 13 tuổi muốn tự mua một món đồ bằng số tiền được tặng. "
             "Em có quyền sở hữu nhưng có thể tự xác lập giao dịch không?")
    response = rag.retrieve(query,mode=M.FREE_CHAT)
    assert CAPACITY <= {d.doc_id for d in response.evidence}
    assert all(d.law_code == "BLDS2015" for d in response.evidence if d.doc_type == "article")


def test_mixed_question_remains_scoped_to_both_laws(rag):
    query = "Giải thích Điều 55 Luật số 64/2025/QH15 và Điều 7 BLHS 2015."
    response = rag.retrieve(query,mode=M.GENERAL_THEORY)
    assert {"VBQPPL2025_D55", "BLHS2015_D7"} <= {d.doc_id for d in response.evidence}

@pytest.mark.parametrize("version", [
    "Tại ngày 2025-06-30", "Tại 30.06.2025", "Trong bản gốc", "Ngay trước ngày 01/07/2025",
    "Vào tháng 6 năm 2025", "Tại ngày 30 tháng 6 năm 2025",
])
def test_original_version_cannot_switch_conclusion_by_date_format(rag,version):
    result = rag.retrieve(f"{version}, khoản 2 Điều 57 Luật Ban hành VBQPPL năm 2025 quy định gì?",mode=M.FREE_CHAT)
    assert "tiếp tục có hiệu lực trong trường hợp không trái" in result.formatted_context
    assert "2025-04-01" in result.formatted_context


@pytest.mark.parametrize("version", [
    "Tại ngày 2025-07-01", "Tại 1.7.2025", "Trong bản sửa đổi theo Luật số 87/2025/QH15",
])
def test_prompt_must_name_amendment_for_revised_clause(rag,version):
    result = rag.retrieve(f"{version}, khoản 2 Điều 57 Luật Ban hành VBQPPL 2025 quy định gì?",mode=M.FREE_CHAT)
    assert "trừ trường hợp được công bố tiếp tục" in result.formatted_context
    assert "khoản 22 Điều 1 Luật số 87/2025/QH15" in result.formatted_context


@pytest.mark.parametrize("version", [
    "Tại 31/03/2025", "Tại 2025-03-30", "Tháng 6 và tháng 7 năm 2025 có gì khác",
    "Từ ngày 1/06/2025 đến 01/08/2025", "Ngay trước ngày 01/04/2025",
    "Tại ngày 2025-11-31", "Tại 2027-03-02",
])
def test_no_single_text_for_unsupported_or_multiple_periods(rag,version):
    for number in (55,58):
        result = rag.retrieve(f"{version}, Điều {number} Luật số 64/2025/QH15 có nội dung gì?",mode=M.FREE_CHAT)
        assert result.abstain.should_abstain and not result.formatted_context


@pytest.mark.parametrize("year", ["2015","năm 2015"])
def test_both_publication_years_can_be_cited(rag,year):
    text = f"Đối chiếu Điều 152 Luật Ban hành VBQPPL {year} và Điều 55 Luật Ban hành VBQPPL 2025 tại ngày 1/8/2025."
    from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
    result = rag.retrieve(text,mode=detect_archetype_mode(text))
    assert {"VBQPPL2015_D152","VBQPPL2025_D55"} <= {d.doc_id for d in result.evidence}
    assert "2025-07-01" in result.formatted_context


def test_explicit_current_rules_can_refer_to_earlier_conduct(rag):
    text = ("Theo Luật Ban hành VBQPPL hiện hành, có được quy định hồi tố trách nhiệm pháp lý nặng hơn "
            "đối với hành vi xảy ra năm 2024 không?")
    result = rag.retrieve(text,mode=M.GENERAL_THEORY)
    assert RETRO <= {d.doc_id for d in result.evidence}
