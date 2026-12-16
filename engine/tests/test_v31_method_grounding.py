"""Generic method questions must not inherit rules from unrelated statutory hits."""

from datetime import date

import pytest

from engine.tests.test_v31_academic_scope import app_parts, candidate
from engine.tests.test_v3_study_links import doc
from engine.tests.test_v3_theory_relations_037 import STATE_ROLE, LAW_ROLE, EXAMPLE
from VietLawAssist_Cloud_V2.backend import v3_chat
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode


EDITION = (
    "Có hai phiên bản văn bản ở hai ngày khác nhau. Khi làm bài tình huống, "
    "mình cần ghi những mốc nào và tra phần nào để tránh lấy bản mới áp cho sự việc cũ?"
)
STATE = (
    "Phân tích hai chiều của mối quan hệ giữa nhà nước và pháp luật. "
    "Nêu một ví dụ pháp luật quy định phạm vi hành động của cơ quan nhà nước."
)
METHOD = (
    "Ghi ngày xảy ra sự kiện, nếu đề thiếu mốc thì nêu giả định. "
    "Kiểm tra phạm vi áp dụng, ngày bắt đầu có hiệu lực và ngày hết hiệu lực "
    "của từng điều khoản, kể cả sửa đổi, thay thế. Xem quy định chuyển tiếp và điều kiện hồi tố. "
    "Dẫn tên, số hiệu, phiên bản, điều, khoản phù hợp."
)
AUTHORED = "F-LEARNING:section:2.2.2"


@pytest.mark.parametrize("mode", [ArchetypeMode.FREE_CHAT, ArchetypeMode.GENERAL_THEORY])
@pytest.mark.parametrize("question", [
    EDITION,
    "Hướng dẫn cách đối chiếu phiên bản văn bản và hiệu lực của từng điều khi có bản mới.",
])
def test_lookup_method_does_not_pack_unrelated_statutes(app_parts, mode, question):
    client, _ = app_parts
    bundle = client.app.state.unified_rag.retrieve(question, mode=mode, as_of=date(2026, 12, 15))
    assert not bundle.abstain.should_abstain
    assert AUTHORED in {d.doc_id for d in bundle.evidence}
    assert not [d.doc_id for d in bundle.evidence if d.doc_type == "article"]
    assert v3_chat.study_only(mode.value, bundle.evidence)


@pytest.mark.parametrize("suffix,key", [
    (" Kiểm tra cụ thể Điều 61 BLDS 2015.", "BLDS2015_D61"),
    (" Tra thời hiệu theo Điều 27 BLHS 2015.", "BLHS2015_D27"),
])
def test_explicit_law_is_still_retrieved(app_parts, suffix, key):
    client, _ = app_parts
    bundle = client.app.state.unified_rag.retrieve(
        EDITION + suffix, mode=ArchetypeMode.FREE_CHAT, as_of=date(2026, 12, 15),
    )
    assert key in bundle.telemetry["required_evidence_ids"]
    assert key in {d.doc_id for d in bundle.evidence}


@pytest.mark.parametrize("bad_claim", [
    "Do văn bản có hiệu lực từ ngày này, áp dụng Điều 61 Bộ luật dân sự cho mọi sự kiện sau đó.",
    "Cứ sau ngày hiệu lực thì áp dụng khoản 1 Điều 27 BLHS 2015.",
    "Từ ngày văn bản có hiệu lực, mọi trường hợp đều áp dụng Điều 25 của luật này.",
])
def test_a_date_does_not_establish_application_of_an_arbitrary_provision(bad_claim):
    assert v3_chat.rubric_issue("FREE_CHAT", METHOD + " " + bad_claim, question=EDITION)
    assert not v3_chat.rubric_issue("FREE_CHAT", METHOD, question=EDITION)


@pytest.mark.parametrize("answer", [
    METHOD + " Không được mặc nhiên áp dụng Điều 61 chỉ vì sự kiện diễn ra sau ngày đó.",
    METHOD + " Ví dụ giả định, nếu điều 4 văn bản X điều chỉnh quan hệ này, xem điều khoản chuyển tiếp trước.",
])
def test_caution_or_hypothetical_not_treated_as_blanket_choice(answer):
    assert not v3_chat.rubric_issue("GENERAL_THEORY", answer, question=EDITION)


def test_unsupported_example_repair_focuses_on_a_fictional_organ():
    guidance = v3_chat.study_guidance("GENERAL_THEORY", STATE, date(2026, 12, 15))
    assert "cơ quan giả định" in guidance
    rejected = "Theo Điều 107 Hiến pháp, Chính phủ có quyền giải quyết mọi hồ sơ."
    feedback = v3_chat.study_repair_from_evidence(
        mode="GENERAL_THEORY", question=STATE, draft=STATE_ROLE + LAW_ROLE + rejected, issue=None,
        allowed_titles="", sources=[doc("F-LEARNING:section:1.1.3")], required=set(), invalid_reference=True,
    )
    assert "cơ quan giả định" in feedback
    assert "Điều 107" not in feedback
    assert not v3_chat.rubric_issue("GENERAL_THEORY", " ".join((STATE_ROLE, LAW_ROLE, EXAMPLE)), question=STATE)


def test_edition_prompt_preserves_the_request_and_explains_missing_dates():
    hint = v3_chat.study_guidance("FREE_CHAT", EDITION, date(2026, 12, 15))
    for word in ("số hiệu", "giả định", "ngày ban hành", "ngày đăng", "đối chiếu"):
        assert word in hint
    assert "2026" not in hint

@pytest.mark.parametrize("suffix", [
    " Đồng thời xác minh hồ sơ của tôi có hợp lệ không?",
    " Sau đó cho biết tôi có thể đòi lại tiền không?",
    " Văn bản nào áp dụng cho vụ việc của tôi?",
    " Xác định thêm trách nhiệm của người giám hộ.",
    " Tính mức phạt của người lái xe.",
])
def test_method_only_ranking_must_not_handle_mixed_requests(suffix):
    from VietLawAssist_Cloud_V2.backend.academic_scope import lookup_method_only

    assert lookup_method_only(EDITION)
    assert not lookup_method_only(EDITION + suffix)


def test_plain_date_tutorial_has_no_unrelated_articles_on_first_or_second_chat_call(app_parts):
    import json
    from engine.tests.test_v3_chat import body

    client, _ = app_parts
    worker = client.app.state.llm_client
    start = len(worker.calls)
    response = client.post("/api/v1/chat", json=body(
        EDITION, archetype_mode="FREE_CHAT", as_of="2026-12-15",
    ))
    assert response.status_code == 200
    calls = worker.calls[start:]
    assert len(calls) == 2
    for call in calls:
        first, request = call["messages"][:2]
        assert "Không dẫn số điều" in first["content"]
        data = json.loads(request["content"])
        assert EDITION in data["cau_hoi"]
        context = data["can_cu_truy_xuat"]
        assert AUTHORED in context
        assert "[Nguồn BLDS2015_D61" not in context
        assert "[Nguồn BLHS2015_D27" not in context
    result = response.json()
    assert result["provenance"]["answer_source"] not in {"llm", "llm_repaired"}
    assert "9999" not in result["answer"]
