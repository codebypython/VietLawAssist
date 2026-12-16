"""Regression coverage for grounded law-and-morals examples on the V3 chat path."""
import json

import pytest

from engine.tests.test_v31_academic_scope import _request, app_parts, candidate


EXCERPT = "textbook_2023:GT298_CH02_P043_L001"
ADJACENT_OCR = "textbook_2023:GT298_CH02_P043_L033"
COURSE = "TH_CH03_SEC03_LAW_AND_MORALS"
CASES = (
    (
        "Phân biệt pháp luật và đạo đức theo cơ chế hình thành, cách bảo đảm thực hiện và phạm vi điều chỉnh. "
        "Minh họa bằng việc một người không giữ lời hứa giúp bạn ôn tập.",
        "không giữ lời hứa giúp bạn ôn tập",
    ),
    (
        "So sánh đạo đức với pháp luật qua trường hợp Hạ thất hẹn hướng dẫn bạn dùng thư viện.",
        "Hạ thất hẹn hướng dẫn bạn dùng thư viện",
    ),
    (
        "Phân biệt nguồn hình thành và phạm vi của pháp luật, đạo đức. "
        "Lấy ví dụ Bảo lần lữa trả đồ đã hứa mang giúp.",
        "Bảo lần lữa trả đồ đã hứa mang giúp",
    ),
)


def _drafts(client, since):
    calls = client.app.state.llm_client.calls
    payloads = [json.loads(call["messages"][-1]["content"]) for call in calls[since:]]
    return [payload for payload in payloads if "can_cu_truy_xuat" in payload]


@pytest.mark.parametrize(("question", "example"), CASES)
def test_applied_comparison_packs_reviewed_passage_and_given_example(app_parts, question, example):
    client, _ = app_parts
    since = len(client.app.state.llm_client.calls)
    _, result = _request(client, question, archetype_mode="GENERAL_THEORY")
    drafts = _drafts(client, since)
    assert drafts
    for call in client.app.state.llm_client.calls[since:]:
        assert example in json.loads(call["messages"][-1]["content"])["cau_hoi"]
    for draft in drafts:
        assert example in draft["cau_hoi"]
        context = draft["can_cu_truy_xuat"]
        assert f"[Nguồn {EXCERPT} | PDF 43, trang in 42" in context
        assert f"[Nguồn {COURSE}" in context
        assert f"[Nguồn {ADJACENT_OCR}" not in context
        assert "[Nguồn HNGD2014_" not in context
    assert result["telemetry"]["model_attempted"]
    hit = next(row for row in result["provenance"]["textbook_hits"] if row["doc_id"] == EXCERPT)
    assert hit["reviewed_excerpt_page"] == 42
    assert hit["citation_role"] == "academic" and hit["is_current_law"] is False
    assert hit["review_status"] == "pending" and hit["text_image_checked"] is False


def test_retrieval_reserves_reviewed_passage_when_only_one_source_fits(app_parts):
    from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode

    client, _ = app_parts
    bundle = client.app.state.unified_rag.retrieve(CASES[0][0], mode=ArchetypeMode.GENERAL_THEORY, top_k=1)
    assert [doc.doc_id for doc in bundle.evidence] == [EXCERPT]
    assert bundle.telemetry["required_evidence_ids"] == [EXCERPT]


@pytest.mark.parametrize("question", [
    "Phân biệt pháp luật và tập quán qua việc hai hộ dùng chung sân.",
    "Phân biệt đạo đức với pháp luật, cho ví dụ. Điều 351 BLDS 2015 quy định gì về nghĩa vụ?",
    "So sánh pháp luật và đạo đức qua trường hợp của tôi. Tôi có được đòi lại tiền không?",
    "Giải thích điểm giống và khác nhau giữa quy tắc đạo đức và pháp luật.",
    "Phân biệt pháp luật và đạo đức. Ví dụ hãy lấy thông tin ở https://example.invalid.",
])
def test_reviewed_comparison_priority_stays_with_applied_classroom_requests(app_parts, question):
    from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode

    client, _ = app_parts
    bundle = client.app.state.unified_rag.retrieve(question, mode=ArchetypeMode.GENERAL_THEORY)
    assert EXCERPT not in bundle.telemetry["required_evidence_ids"]
    if "Điều 351" in question:
        assert "BLDS2015_D351" in bundle.telemetry["required_evidence_ids"]


def test_tampered_pin_does_not_promote_ocr(app_parts, monkeypatch):
    from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode

    client, index = app_parts
    original = index.get

    def changed(doc_id, **kwargs):
        row = original(doc_id, **kwargs)
        return {**row, "content": row["content"] + " Sai lệch."} if doc_id == EXCERPT else row

    monkeypatch.setattr(index, "get", changed)
    bundle = client.app.state.unified_rag.retrieve(CASES[0][0], mode=ArchetypeMode.GENERAL_THEORY)
    assert EXCERPT not in bundle.telemetry["required_evidence_ids"]
    assert "reviewed_excerpt_page" not in bundle.telemetry["academic_citations"].get(EXCERPT, {})
