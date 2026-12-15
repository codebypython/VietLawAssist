"""The parties' request and the first-instance cutoff in Article 149 BLDS."""
import pytest

from engine.tests.test_v3_chat import body, db, server
from VietLawAssist_Cloud_V2.backend.tf_verifier import civil_test_source_requirements
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query

QUESTION = (
    "Nhận định đúng hay sai: “Tòa án tự động áp dụng thời hiệu trong vụ án dân sự "
    "dù không bên nào yêu cầu.” Nêu thời hạn yêu cầu."
)
CORRECT = (
    "SAI. Theo khoản 2 Điều 149 BLDS 2015, Tòa án chỉ áp dụng thời hiệu theo yêu cầu của "
    "một bên hoặc các bên trước khi Tòa án cấp sơ thẩm ra bản án, quyết định giải quyết vụ, việc. "
    "Ví dụ, khi không bên nào yêu cầu, Tòa án không tự áp dụng thời hiệu."
)


def sources(text):
    return civil_test_source_requirements(parse_legal_query(text, mode=ArchetypeMode.TRUE_FALSE))


@pytest.mark.parametrize("text", [
    QUESTION,
    "Đúng hay sai: Tòa án đương nhiên áp dụng thời hiệu khi không có bên nào yêu cầu.",
    "Đúng hay sai: Trong vụ án dân sự, khi hết thời hiệu, Tòa án tự áp dụng thời hiệu dù không ai yêu cầu.",
    "Đúng hay sai: “Tòa án mặc nhiên áp dụng thời hiệu cho mọi tranh chấp dân sự kể cả khi các bên đều không yêu cầu.” Giải thích thời điểm yêu cầu.",
])
def test_automatic_claim_is_not_authority(text):
    assert sources(text) == ((149, 2),)


@pytest.mark.parametrize("text", [
    QUESTION.replace("dân sự", "hình sự"),
    QUESTION.replace("dân sự", "hành chính"),
    QUESTION.replace("thời hiệu", "thời hiệu truy cứu trách nhiệm hình sự"),
    QUESTION.replace("không bên nào", "một bên"),
    QUESTION.replace("áp dụng", "không áp dụng"),
    QUESTION + " Người đại diện có được thỏa thuận không?",
    "Đúng hay sai: “Văn bản quy định Tòa án tự động áp dụng thời hiệu khi không bên nào yêu cầu.”",
])
def test_no_special_rule_for_other_claims(text):
    assert not sources(text)


@pytest.mark.parametrize("later", [
    "Vì thế, việc áp dụng thời hiệu phải dựa trên sự đồng ý của các bên liên quan.",
    "Do vậy cần có sự đồng thuận của cả hai bên để áp dụng thời hiệu.",
    "Muốn áp dụng thời hiệu thì cả hai bên phải cùng yêu cầu.",
    "Tòa án chỉ áp dụng thời hiệu nếu hai bên đều đồng ý.",
    "Điều này đòi hỏi tất cả các bên cùng có yêu cầu.",
])
@pytest.mark.parametrize("repaired", [True, False])
def test_correct_verdict_with_inconsistent_grounds_never_reaches_reader(server, later, repaired):
    client, worker = server
    bad = CORRECT + " " + later
    worker.drafts = [bad, CORRECT if repaired else bad]
    result = client.post("/api/v1/chat", json=body(QUESTION, as_of="2026-12-14")).json()
    assert len(worker.calls) == 2
    assert result["telemetry"]["repaired"] is repaired
    assert result["telemetry"]["answer_source"] == ("llm_repaired" if repaired else "symbolic")
    assert later not in result["answer"]
    assert "Điều 149" in result["answer"] and "sơ thẩm" in result["answer"]


@pytest.mark.parametrize("later", [
    "Tòa án không cần có sự đồng ý của cả hai bên.",
    "Không phải cả hai bên đều phải yêu cầu.",
    "Nếu cả hai bên cùng yêu cầu thì cũng đáp ứng điều kiện về người yêu cầu.",
    "Không nhất thiết phải có sự đồng thuận của các bên.",
    "Quan điểm cho rằng cả hai bên phải cùng yêu cầu là sai.",
    "Ví dụ cả hai bên đồng ý hòa giải rồi một bên yêu cầu áp dụng thời hiệu.",
])
def test_preserves_denials_and_voluntary_agreement(server, later):
    client, worker = server
    worker.drafts = [CORRECT + " " + later]
    result = client.post("/api/v1/chat", json=body(QUESTION, as_of="2026-12-14")).json()
    assert result["telemetry"]["answer_source"] == "llm"
    assert len(worker.calls) == 1
