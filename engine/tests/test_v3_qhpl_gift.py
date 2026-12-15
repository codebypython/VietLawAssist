"""Review a voluntary gift without inventing facts, parties or a legal basis."""
import pytest

from VietLawAssist_Cloud_V2.backend.qhpl_analysis import qhpl_draft_issue
from engine.tests.test_v3_chat import body, db, server


FACTS = "Lâm tặng Hà một cây bút. Hà đã nhận bút. Hai bên không có thỏa thuận khác."
ASK = " Phân tích quan hệ pháp luật dân sự."
QUERY = FACTS + ASK


@pytest.mark.parametrize("claim", [
    "Hà là bên tặng cho, Lâm là bên được tặng cho.",
    "Bên nhận: Lâm.",
    "Việc Lâm tặng bút cho Hà là sự biến pháp lý.",
    "Hà đã nhận bút, đây là một sự biến pháp lý.",
    "Nếu đủ điều kiện, hợp đồng có hiệu lực từ khi Lâm đề nghị tặng.",
    "Hợp đồng có hiệu lực trước khi Hà nhận bút.",
    "Hợp đồng tặng cho có hiệu lực ngay khi ký hợp đồng.",
    "Hợp đồng có hiệu lực vào thời điểm giao kết.",
    "Hợp đồng có hiệu lực khi Hà nhận bút theo khoản 1 Điều 117 BLDS 2015.",
    "Theo Điều 457 BLDS 2015, hợp đồng có hiệu lực kể từ khi Hà nhận bút.",
    "Theo khoản 2 Điều 458 BLDS 2015, hợp đồng có hiệu lực khi Hà nhận bút.",
])
def test_unsupported_gift_claim_gets_a_repair_request(claim):
    assert qhpl_draft_issue(QUERY, claim)


def test_gift_with_direct_object_before_recipient():
    question = (
        "Anh Nam tặng một quyển truyện cho chị Oanh. Oanh đã nhận truyện. "
        "Các bên không có thỏa thuận khác về thời điểm có hiệu lực. Nêu quyền và nghĩa vụ của các bên."
    )
    assert qhpl_draft_issue(question, "Bên tặng cho: Oanh.")
    assert qhpl_draft_issue(question, "Hợp đồng có hiệu lực từ lúc ký.")
    assert not qhpl_draft_issue(question, "Bên tặng cho: Nam. Bên nhận: Oanh.")


@pytest.mark.parametrize("claim", [
    "Hà không phải là bên tặng cho. Lâm không phải là bên được tặng cho.",
    "Nếu Hà là bên tặng cho trong một ví dụ khác, vai trò của hai người sẽ đổi.",
    "Không thể kết luận từ đề rằng Hà là bên tặng cho.",
    "Không thể coi việc nhận bút là sự biến pháp lý.",
    "Việc nhận bút không phải là sự biến pháp lý.",
    "Không có căn cứ để nói hợp đồng có hiệu lực khi ký.",
    "Không thể kết luận hợp đồng có hiệu lực từ lúc giao kết.",
    "Hợp đồng không có hiệu lực trước khi Hà nhận bút.",
    "Hợp đồng có hiệu lực khi Hà ký nhận bút.",
    "Hợp đồng có hiệu lực khi Hà nhận và ký biên bản.",
    "Hợp đồng có hiệu lực lúc ký nếu hai bên có thỏa thuận khác.",
    "Nếu có thỏa thuận khác, hợp đồng có hiệu lực khi giao kết.",
    "Trường hợp động sản phải đăng ký, hợp đồng có hiệu lực khi đăng ký.",
    "Theo Điều 117, giao dịch cần có đủ điều kiện. Theo khoản 1 Điều 458, hợp đồng có hiệu lực khi Hà nhận bút.",
    "Theo Điều 457, Lâm là bên tặng cho. Nếu đủ điều kiện theo Điều 117, hợp đồng có hiệu lực khi Hà nhận.",
])
def test_negation_distinctions_and_exceptions_do_not_trigger_repair(claim):
    assert qhpl_draft_issue(QUERY, claim) is None


@pytest.mark.parametrize("facts", [
    "Lâm tặng Hà một ô tô. Hà đã nhận.",
    "Lâm tặng Hà quyền sử dụng đất.",
    "Lâm tặng Hà một cây bút. Họ thỏa thuận hợp đồng có hiệu lực lúc ký.",
    "Lâm tặng Hà một cây bút nếu Hà đạt điểm tốt.",
    "Lâm tặng Hà và Khôi một cây bút.",
    "Lâm và Nhi tặng Hà một cây bút.",
    "Lâm tặng Hà một cây bút. Như thay Lâm giao bút.",
    "Lâm tặng Hà một cây bút. Hà tặng lại Lâm một chiếc áo.",
    "Lâm định tặng Hà một cây bút. Hà chưa nhận.",
    "Lâm không tặng Hà một cây bút.",
    "Năm 2015, Lâm tặng Hà một cây bút.",
])
def test_gift_review_does_not_generalize_to_other_relationships(facts):
    assert qhpl_draft_issue(facts + ASK, "Hà là bên tặng cho.") is None


def test_no_unstated_timing_assumptions():
    facts = "Lâm tặng Hà một cây bút. Hà đã nhận."
    assert not qhpl_draft_issue(facts + ASK, "Hợp đồng có hiệu lực từ lúc ký.")
    assert qhpl_draft_issue(facts + ASK, "Hà là bên tặng cho.")


def test_wrong_giver_repaired_in_chat(server):
    client, worker = server
    valid = (
        "Sự kiện pháp lý là hành vi chủ động tặng và nhận bút. Chủ thể gồm Lâm là bên tặng cho, Hà là bên nhận. "
        "Đề chưa cho biết tuổi của mỗi bên. [TH_CH04_SEC03_QHPL_ELEMENTS] "
        "Khách thể là quyền sở hữu chiếc bút. Theo Điều 457 BLDS 2015, Lâm có nghĩa vụ giao bút và "
        "chuyển quyền sở hữu cho Hà mà không yêu cầu đền bù. Hà có quyền nhận bút. "
        "Theo khoản 1 Điều 458 BLDS 2015, nếu đủ điều kiện thì hợp đồng có hiệu lực khi Hà nhận bút."
    )
    worker.drafts = [valid.replace("Lâm là bên tặng cho, Hà là bên nhận", "Hà là bên tặng cho, Lâm là bên nhận"), valid]
    response = client.post("/api/v1/chat", json=body(QUERY, as_of="2026-12-15", archetype_mode="QHPL_STRUCTURE"))
    assert response.status_code == 200
    assert len(worker.calls) == 2
    assert "Giữ đúng bên tặng" in worker.calls[1][-1]["content"]
    assert response.json()["provenance"]["answer_source"] == "llm_repaired"
    assert response.json()["answer"] == valid



@pytest.mark.parametrize("offer", [
    "Hương tặng Chi một chiếc áo. Chi đã nhận áo.",
    "Linh tặng hai quyển truyện cho Vinh. Vinh đã nhận truyện.",
    "Lan tặng cho Minh một cây bút. Minh đã nhận bút.",
])
def test_relationship_repair_gets_relevant_sources_even_when_word_order_changes(server, offer):
    client, worker = server
    query = offer + " Các bên không thỏa thuận khác. Xác định sự kiện pháp lý và quan hệ pháp luật phát sinh."
    worker.drafts = ["Theo Điều 9999 BLDS 2015, bên nhận có lỗi."] * 2
    response = client.post("/api/v1/chat", json=body(query, as_of="2027-12-14", archetype_mode="QHPL_STRUCTURE"))
    assert response.status_code == 200
    assert len(worker.calls) == 2
    meta = response.json()["provenance"]
    stats = response.json()["telemetry"]
    assert meta["answer_source"] == "evidence_rule"
    assert stats["model_attempted"] and stats["model_fallback"] and not stats["self_repair_succeeded"]
    assert stats["model_fallback_reason"] == "rejected"
    assert [audit["stage"] for audit in stats["rejected_draft_audits"]] == ["draft", "repair"]
    assert stats["guardrail"]["audit_target"] == "final_answer"
    assert stats["guardrail"]["candidate_stage"] == "rule"
    assert meta["verified_parts"]["source_ids"] == ["BLDS2015_D117", "BLDS2015_D457", "BLDS2015_D458"]
    assert meta["verified_parts"]["textbook_ids"] == ["TH_CH04_SEC04_LEGAL_EVENTS"]
    assert "9999" not in response.json()["answer"]
    assert any(link["source_id"] == "BLDS2015_D458" and str(link["clause_number"]) == "1"
               for link in meta["claim_links"])


def test_registration_assertions_are_distinct_from_an_exception():
    claim = "Hợp đồng tặng cho có hiệu lực từ thời điểm đăng ký theo khoản 2 Điều 458 BLDS 2015."
    assert qhpl_draft_issue(QUERY, claim)
    assert not qhpl_draft_issue(QUERY, "Đối với động sản phải đăng ký quyền sở hữu, " + claim)
    assert not qhpl_draft_issue(QUERY, "Nếu tài sản phải đăng ký quyền sở hữu, " + claim)
    assert not qhpl_draft_issue(QUERY, "Không thể nói " + claim)
