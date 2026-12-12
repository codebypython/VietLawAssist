"""Exercise labor-rule paraphrases against checked evidence and both API reply paths."""
import json

import pytest

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.backend.labor_propositions import labor_answer
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("labor-variations") / "law.db")


CONTRACT = (
    "Công ty Hoa Mai ký với Dung văn bản mang tên “giấy mượn dụng cụ”. "
    "Dung làm việc cho Công ty Hoa Lan, nhận lương từ Công ty Hoa Lan và chịu sự giám sát trực tiếp. "
    "Nhận định “văn bản này được coi là hợp đồng lao động” đúng hay sai? Giải thích."
)
PAY = (
    "Làm thêm vào ban ngày, Lâm có bốn giờ vào ngày nghỉ hằng tuần và hai giờ vào ngày thường. "
    "Căn cứ là tiền lương thực trả theo công việc đang làm, 52.000 đồng/giờ. "
    "Giải thích từng phép tính và cho biết số tiền làm thêm tối thiểu cộng chung."
)
TYPES = (
    "Phân biệt hợp đồng lao động không xác định thời hạn và hợp đồng lao động xác định thời hạn "
    "về thời điểm kết thúc hiệu lực. Nếu ngày ký khác ngày hợp đồng có hiệu lực, thời hạn tối đa "
    "của hợp đồng xác định thời hạn là bao nhiêu và được tính từ ngày nào?"
)


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("query,number,phrases", [
    (PAY, 98, ("150%", "200%", "156.000", "416.000", "572.000")),
    (CONTRACT, 13, ("sai", "công ty hoa mai", "công ty hoa lan", "không đủ")),
    (TYPES, 20, ("không ấn định", "hai bên ấn định", "36 tháng", "từ ngày hợp đồng có hiệu lực", "ngày ký")),
])
def test_variations_use_the_app_evidence_path(law, tmp_path, query, number, phrases, stream):
    reply, stored, calls = exchange(law, tmp_path / "session.db", query=query, mode="AUTO", stream=stream)
    assert calls == 0
    proof = reply["telemetry"]["final_provenance"]
    assert proof["answer_source"] == "evidence_rule"
    assert proof["verified_parts"]["source_ids"] == [f"BLLD2019_D{number}"]
    assert json.loads(stored["provenance_json"])["verified_parts"] == proof["verified_parts"]
    assert all(phrase in reply["answer"].lower() for phrase in phrases)


@pytest.mark.parametrize("replacement", [
    ("ngày nghỉ hằng tuần", "ngày nghỉ lễ"),
    ("bốn giờ", "một trăm giờ"),
    ("Lâm có bốn giờ", "Lâm không có bốn giờ"),
    ("hai giờ", "hai giờ và một giờ"),
    ("52.000 đồng/giờ", "52.000 đồng/tháng"),
    ("tối thiểu cộng chung", "tối thiểu cộng chung và tiền lương ban đêm"),
    ("cộng chung.", "cộng chung. Có được làm thêm ngày lễ không?"),
    ("Căn cứ là", "Không lấy căn cứ là"),
])
def test_overtime_uncertainty_defers(law, replacement):
    old, new = replacement
    with CorpusStore(law) as corpus:
        doc = corpus.get_doc_by_id("BLLD2019_D98")
    assert labor_answer(PAY.replace(old, new), "GENERAL_THEORY", [doc]) is None


@pytest.mark.parametrize("addition", [
    " Trường hợp ký khác ngày có hiệu lực thì có phải đóng bảo hiểm không?",
    " So sánh thêm mức bồi thường.",
    " Xác định thêm ngày kết thúc cụ thể.",
])
def test_signing_date_scope_does_not_hide_other_issues(law, addition):
    with CorpusStore(law) as corpus:
        doc = corpus.get_doc_by_id("BLLD2019_D20")
    assert labor_answer(TYPES + addition, "GENERAL_THEORY", [doc]) is None


def test_separate_work_and_payer_do_not_classify_the_document(law):
    with CorpusStore(law) as corpus:
        doc = corpus.get_doc_by_id("BLLD2019_D13")
    reply = labor_answer(CONTRACT, "TRUE_FALSE", [doc], explain_separate_relationship=True)
    assert reply and reply.startswith("**SAI.")
    assert ("Công ty Hoa Mai" in reply and "Công ty Hoa Lan" in reply
            and "không đủ" in reply and "Điều 13" in reply)


@pytest.mark.parametrize("replacement", [
    ("nhận lương từ Công ty Hoa Lan", "nhận lương từ Công ty Hoa Mai"),
    ("cho Công ty Hoa Lan, nhận lương", "cho Công ty Hoa Lan, không nhận lương"),
    ("và chịu sự giám sát trực tiếp", "và chịu sự giám sát của Công ty Hoa Mai"),
    ("được coi là hợp đồng lao động", "không thể được coi là hợp đồng lao động vì tên văn bản là giấy mượn dụng cụ"),
    ("cho Công ty Hoa Lan", "cho Công ty Hoa Lan thay mặt Công ty Hoa Mai"),
])
def test_mixed_work_facts_or_title_reason_need_context(law, replacement):
    with CorpusStore(law) as corpus:
        doc = corpus.get_doc_by_id("BLLD2019_D13")
    assert labor_answer(CONTRACT.replace(*replacement), "TRUE_FALSE", [doc],
                        explain_separate_relationship=True) is None


@pytest.mark.parametrize("stream", [False, True])
def test_contract_contrast_keeps_real_parties_distinct_from_hypothetical(law, tmp_path, stream):
    query = CONTRACT.replace("Hoa Mai", "An Bình").replace("Hoa Lan", "Nam Phương").replace("Dung", "Linh")
    reply, stored, calls = exchange(law, tmp_path / "turn.db", query=query, mode="AUTO", stream=stream)
    assert calls == 0
    answer = reply["answer"]
    assert answer == stored["content"] and answer.startswith("**SAI.")
    facts, marker, hypothetical = answer.partition("Phản ví dụ")
    assert marker and "không đủ" in facts
    assert "Công ty An Bình" in hypothetical and "Linh" in hypothetical
    assert "Nam Phương" not in hypothetical
    assert "nếu" in hypothetical.lower() and "trả lương" in hypothetical
    assert "giám sát" in hypothetical and "hợp đồng lao động" in hypothetical


@pytest.mark.parametrize("stream", [False, True])
def test_contract_comparison_links_each_duration_to_its_own_point(law, tmp_path, stream):
    reply, stored, calls = exchange(law, tmp_path / "turn.db", query=TYPES, mode="AUTO", stream=stream)
    assert calls == 0 and stored["content"] == reply["answer"]
    lines = reply["answer"].lower().splitlines()
    assert any("điểm a khoản 1 điều 20" in line and "không ấn định" in line for line in lines)
    assert any("điểm b khoản 1 điều 20" in line and "36 tháng" in line for line in lines)


def test_no_contract_comparison_when_point_label_changes(law):
    with CorpusStore(law) as corpus:
        doc = corpus.get_doc_by_id("BLLD2019_D20")
    changed = doc.content.replace("b) Hợp đồng lao động xác định", "c) Hợp đồng lao động xác định")
    assert changed != doc.content
    assert labor_answer(TYPES, "GENERAL_THEORY", [doc.model_copy(update={"content": changed})]) is None
