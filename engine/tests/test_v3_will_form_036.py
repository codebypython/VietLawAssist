"""Article 630 requires every condition in subsection 1 for an unattested written will."""
import pytest

from engine.tests.test_v3_chat import body, db, server
from VietLawAssist_Cloud_V2.backend import tf_verifier
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query

QUESTION = (
    'Đúng hay sai: “Di chúc bằng văn bản không có công chứng hoặc chứng thực luôn vô hiệu.” '
    'Chỉ rõ điều kiện và phản ví dụ.'
)
CORRECT = (
    "SAI. Theo khoản 4 Điều 630 BLDS 2015, di chúc bằng văn bản không công chứng, "
    "chứng thực có thể hợp pháp nếu đáp ứng khoản 1 Điều 630. "
    "Khi lập di chúc, người lập phải minh mẫn, sáng suốt và tự nguyện. "
    "Nội dung không vi phạm điều cấm của luật, không trái đạo đức xã hội. "
    "Hình thức không trái quy định của luật. "
    "Khoản 3 Điều 630 yêu cầu di chúc của người bị hạn chế về thể chất hoặc không biết chữ "
    "do người làm chứng lập thành văn bản và phải có công chứng hoặc chứng thực. "
    "Ví dụ, một người trưởng thành biết chữ, có thể tự viết và tự ký một di chúc không có người làm chứng "
    "theo Điều 633 BLDS 2015. Di chúc có thể hợp pháp nếu đáp ứng các điều kiện đã nêu."
)
INCOMPLETE = (
    "SAI. Theo Điều 630 BLDS 2015, di chúc bằng văn bản không có công chứng hoặc chứng thực "
    "có thể hợp pháp nếu người lập minh mẫn, sáng suốt và nội dung không vi phạm điều cấm của luật, "
    "không trái đạo đức xã hội. Ví dụ, người lập một di chúc bằng văn bản minh mẫn và có nội dung "
    "hợp pháp, nên di chúc vẫn hợp pháp dù thiếu công chứng, chứng thực."
)


def sources(text):
    return tf_verifier.civil_test_source_requirements(parse_legal_query(text, mode=ArchetypeMode.TRUE_FALSE))


@pytest.mark.parametrize("text", [
    QUESTION,
    "Đúng hay sai: Di chúc bằng văn bản thiếu công chứng, chứng thực thì đương nhiên vô hiệu.",
    "Nhận định đúng hay sai: “Di chúc lập bằng văn bản không được công chứng "
    "hay chứng thực thì lúc nào cũng vô hiệu.” Nêu phản ví dụ.",
    "Đúng hay sai: “Di chúc bằng văn bản không công chứng và không chứng thực "
    "thì không thể hợp pháp.” Giải thích.",
])
def test_recognize_a_categorical_claim(text):
    assert sources(text) == ((630, 4), (630, 1), (630, 3), (633, None))


@pytest.mark.parametrize("text", [
    QUESTION.replace("bằng văn bản", "miệng"),
    QUESTION.replace("luôn vô hiệu", "luôn hợp pháp"),
    QUESTION.replace("bằng văn bản", "của người không biết chữ"),
    QUESTION.replace("luôn vô hiệu", "có thể vô hiệu"),
    QUESTION + " Di chúc có hiệu lực từ ngày nào?",
    "Trích văn bản: “Di chúc bằng văn bản không có công chứng hoặc chứng thực luôn vô hiệu.” "
    "Đúng hay sai?",
])
def test_other_will_questions_keep_usual_route(text):
    assert not sources(text)


@pytest.mark.parametrize("draft", [
    INCOMPLETE,
    CORRECT.replace("và tự nguyện", ""),
    CORRECT.replace("Hình thức không trái quy định của luật.", ""),
    CORRECT.replace("không trái đạo đức xã hội", "tùy ý"),
    CORRECT.replace("tự viết và tự ký", "tự viết"),
    CORRECT + " Riêng với bản di chúc không có người làm chứng, chỉ cần tự ký là đủ.",
    CORRECT + " Dù thuộc trường hợp khoản 3 Điều 630 cũng không cần công chứng hoặc chứng thực.",
    CORRECT + " Chỉ cần minh mẫn và nội dung hợp pháp là di chúc đương nhiên hợp pháp.",
    CORRECT + " Không cần tự nguyện khi lập di chúc.",
    CORRECT + " Di chúc không có người làm chứng thì không bắt buộc phải tự viết.",
    CORRECT + " Không có người làm chứng thì người lập không cần tự ký.",
])
def test_detect_missing_or_contradicted_condition(draft):
    issue = tf_verifier.will_form_explanation_issue(draft)
    assert issue and ("630" in issue or "633" in issue)


@pytest.mark.parametrize("draft", [
    CORRECT,
    CORRECT.replace("minh mẫn, sáng suốt và tự nguyện",
                    "tỉnh táo, không bị lừa dối, đe dọa hoặc cưỡng ép"),
    CORRECT.replace("Hình thức không trái quy định của luật.", "Hình thức hợp pháp."),
    CORRECT.replace(
        "có thể tự viết và tự ký một di chúc không có người làm chứng",
        "tự tay viết và ký tên vào bản di chúc không có người làm chứng",
    ),
    CORRECT + " Mệnh đề 'chỉ cần minh mẫn và nội dung hợp pháp' là sai.",
    CORRECT + " Ví dụ trên không cần công chứng hoặc chứng thực.",
    CORRECT + " Nếu có người làm chứng theo luật, người lập không cần tự viết.",
    CORRECT.replace("Nội dung không vi phạm điều cấm của luật, không trái đạo đức xã hội. "
                    "Hình thức không trái quy định của luật.", "Nội dung và hình thức đều hợp pháp."),
])
def test_keep_correct_explanations(draft):
    assert tf_verifier.will_form_explanation_issue(draft) is None


@pytest.mark.parametrize("repairs", [True, False])
def test_api_repairs_incomplete_grounding_or_returns_verified_fallback(server, repairs):
    client, worker = server
    worker.drafts = [INCOMPLETE, CORRECT if repairs else INCOMPLETE]
    response = client.post("/api/v1/chat", json=body(QUESTION, as_of="2026-12-14"))
    assert response.status_code == 200
    result = response.json()
    assert len(worker.calls) == 2
    assert result["telemetry"]["answer_source"] == ("llm_repaired" if repairs else "symbolic")
    assert INCOMPLETE not in result["answer"]
    assert all(article in result["answer"] for article in ("Điều 630", "Điều 633"))


def test_api_keeps_fully_grounded_first_attempt(server):
    client, worker = server
    worker.drafts = [CORRECT]
    result = client.post("/api/v1/chat", json=body(QUESTION, as_of="2026-12-14")).json()
    assert len(worker.calls) == 1
    assert result["telemetry"]["answer_source"] == "llm"
    assert result["answer"] == CORRECT
