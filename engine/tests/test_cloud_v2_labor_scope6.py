"""Direct labor rules require all material facts and requests to be in scope."""
import pytest

from engine.tests import test_cloud_v2_qppl_final_audit as audit_fixture
from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.backend.labor_propositions import labor_answer
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


HOURS = (
    "Công ty áp dụng lịch làm việc bình thường theo tuần từ thứ Hai đến thứ Sáu, mỗi ngày 10 giờ"
)
HOURS_CLAIM = ' Nhận định "lịch này đáp ứng giới hạn thời giờ làm việc bình thường" đúng hay sai? Giải thích.'
AGREEMENT = 'Công ty Sao Việt ký với Mai văn bản mang tên "giấy mượn bàn". '
JOB = (
    "Mai làm việc theo ca do Công ty Sao Việt phân công, nhận lương "
    "và chịu sự giám sát của Công ty Sao Việt."
)
CONTRACT_CLAIM = ' Nhận định "văn bản này được coi là hợp đồng lao động" đúng hay sai? Giải thích.'
COMPARISON = "Phân biệt hợp đồng lao động không xác định thời hạn và hợp đồng lao động xác định thời hạn"
ANGLE = " về thời điểm chấm dứt hiệu lực."
SCHEDULE_EXCEPTION = HOURS + "; thứ Tư được miễn làm việc." + HOURS_CLAIM
SEPARATE_DOCUMENT = (
    AGREEMENT + JOB + " Văn bản này chỉ ghi việc Mai mượn bàn để dùng tại nhà. "
    "Việc làm có trả lương được quy định trong một hợp đồng khác." + CONTRACT_CLAIM
)
SPECIAL_COMPARISON = COMPARISON + " dành cho người lao động nước ngoài" + ANGLE


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("labor-scope") / "law.db")


@pytest.mark.parametrize("article,query", [
    (105, SCHEDULE_EXCEPTION),
    (105, SCHEDULE_EXCEPTION.replace("; thứ Tư", ". Thứ Tư")),
    (105, HOURS + " trở xuống." + HOURS_CLAIM),
    (105, HOURS.replace("áp dụng", "dự kiến áp dụng") + "." + HOURS_CLAIM),
    (105, HOURS.replace("10 giờ", "9 giờ") + ". Công ty đã thông báo lịch tháng trước cho người lao động. "
     "Lịch này vẫn đang chờ thông báo." + HOURS_CLAIM.replace("đáp ứng giới hạn", "tuân thủ quy định về")),
    (13, SEPARATE_DOCUMENT),
    (13, SEPARATE_DOCUMENT.replace("được coi", "không được coi")),
    (13, AGREEMENT + JOB.replace("nhận lương", "nhận lương cho một công việc khác") + CONTRACT_CLAIM),
    (13, AGREEMENT + JOB.replace("nhận lương", "nhận lương từ Công ty Sao")
     .replace("của Công ty Sao Việt.", "của Công ty Sao.") + CONTRACT_CLAIM),
    (20, SPECIAL_COMPARISON),
    (20, "Áp dụng pháp luật Việt Nam tại ngày 14/03/2025. " + SPECIAL_COMPARISON),
    (105, "Ngày 4/2/2025, " + SCHEDULE_EXCEPTION.replace("Công ty", "công ty", 1)),
    (13, "Một " + SEPARATE_DOCUMENT.replace("Công ty", "công ty", 1)),
    (20, "Đừng " + COMPARISON[0].lower() + COMPARISON[1:] + ANGLE),
    (20, COMPARISON + " và cho biết có bắt buộc lập thành văn bản không?"),
    (20, COMPARISON + ". Có bắt buộc lập thành văn bản không?"),
])
def test_direct_labor_rule_defers_unhandled_scope(law, article, query):
    with CorpusStore(law) as corpus:
        evidence = [corpus.get_doc_by_id(f"BLLD2019_D{article}")]
    mode = "GENERAL_THEORY" if article == 20 else "TRUE_FALSE"
    assert labor_answer(query, mode, evidence, explain_separate_relationship=True) is None


@pytest.mark.parametrize("article,query,expected", [
    (105, HOURS + "." + HOURS_CLAIM, "50 giờ/tuần"),
    (105, "Ngày 4/2/2025, " + HOURS.replace("Công ty áp dụng lịch", "công ty công bố thời giờ")
     .replace("10 giờ", "9 giờ") + "." + HOURS_CLAIM, "45 giờ/tuần"),
    (105, HOURS.replace("10 giờ", "9 giờ") + ". Công ty đã thông báo lịch này cho người lao động."
     + HOURS_CLAIM.replace("đáp ứng giới hạn", "tuân thủ quy định về"), "**ĐÚNG.**"),
    (13, AGREEMENT + JOB + CONTRACT_CLAIM, "**ĐÚNG.**"),
    (13, "Một " + AGREEMENT.replace("Công ty", "công ty", 1) + JOB + CONTRACT_CLAIM, "**ĐÚNG.**"),
    (20, COMPARISON + ANGLE, "36 tháng"),
    (20, "Áp dụng pháp luật Việt Nam tại ngày 14/03/2025. " + COMPARISON + ANGLE, "36 tháng"),
    (20, COMPARISON + ANGLE + " Hợp đồng có thời hạn được ấn định tối đa bao lâu và tính từ mốc nào?",
     "kể từ thời điểm hợp đồng có hiệu lực"),
])
def test_direct_answer_keeps_supported_cases(law, tmp_path, article, query, expected):
    reply, _, calls = exchange(law, tmp_path / "turn.db", query=query, mode="AUTO")
    proof = reply["telemetry"]["final_provenance"]
    assert calls == 0
    assert proof["answer_source"] == "evidence_rule"
    assert proof["verified_parts"]["source_ids"] == [f"BLLD2019_D{article}"]
    assert expected in reply["answer"]


@pytest.mark.parametrize("query", [SCHEDULE_EXCEPTION, SEPARATE_DOCUMENT, SPECIAL_COMPARISON])
def test_auto_does_not_publish_out_of_scope_as_a_labor_rule(law, tmp_path, query):
    reply, _, _ = exchange(law, tmp_path / "turn.db", query=query, mode="AUTO")
    proof = reply["telemetry"]["final_provenance"]
    assert proof["answer_source"] != "evidence_rule"



@pytest.mark.parametrize("joiner", [". ", " và cho biết "])
def test_extra_comparison_question_reaches_fallback(law, tmp_path, monkeypatch, joiner):
    requests = []
    fixture_provider = audit_fixture.fixture_provider

    def record_requests(_calls, model_error=False, replies=(audit_fixture.BAD_DRAFT,)):
        return fixture_provider(requests, model_error, replies)

    monkeypatch.setattr(audit_fixture, "fixture_provider", record_requests)
    extra = "có bắt buộc lập thành văn bản không?"
    reply, _, _ = exchange(law, tmp_path / "turn.db", query=COMPARISON + joiner + extra, mode="AUTO")
    assert reply["telemetry"]["final_provenance"]["answer_source"] != "evidence_rule"
    assert requests
    prompt = requests[0].content.decode("utf-8").lower()
    assert COMPARISON.lower() in prompt and extra in prompt
