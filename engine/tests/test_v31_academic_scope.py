"""Future study questions use reviewed course material without querying legal editions."""
from pathlib import Path

import pytest

from engine.tests.test_v31_integrated_parts import candidate, dev
from engine.tests.test_v3_chat import body


FUTURE = "2026-12-15"
THEORY = "Phân tích chiều tác động từ nhà nước đến pháp luật, cho ví dụ có điều kiện."
MORALS = "So sánh pháp luật và đạo đức theo nguồn hình thành, phạm vi, hình thức và bảo đảm thực hiện."
TUTORIAL = "Hướng dẫn mình quy trình kiểm tra phiên bản văn bản và ngày hiệu lực để tự học."
CURRENT = "So sánh pháp luật và đạo đức rồi cho biết điều nào áp dụng cho vụ việc của tôi."


def _open_course_index():
    from research.v3.unified.academic import AcademicIndex

    research = Path.home() / ".codex/vietlaw-v3/unified/academic/academic.sqlite"
    return AcademicIndex(research, expected_sha256="ee35c6323fb90d652e8acfe04552df99bb7ab8cd62173e72754f261ed2d4b09b")


@pytest.fixture(scope="module")
def course_index():
    return _open_course_index()


@pytest.fixture
def app_parts(candidate, monkeypatch):
    app = candidate.app
    index = _open_course_index()
    monkeypatch.setattr(app.state.unified_rag, "academic", index)
    monkeypatch.setattr(app.state.settings, "v3_academic_sha256", "ee35c6323fb90d652e8acfe04552df99bb7ab8cd62173e72754f261ed2d4b09b")
    return candidate, index


def _request(client, question, **extra):
    request = body(question, as_of=FUTURE, **extra)
    response = client.post("/api/v1/chat", json=request)
    assert response.status_code == 200
    return request, response.json()


@pytest.mark.parametrize("prompt", [THEORY, TUTORIAL])
def test_academic_answer_never_looks_up_law_after_the_checked_day(app_parts, monkeypatch, prompt):
    client, _ = app_parts
    legal = client.app.state.unified_rag.legal
    calls = len(client.app.state.llm_client.calls)

    def denied(*args, **kwargs):
        pytest.fail("the academic route must not resolve statutes")

    for name in ("get_article", "lookup", "resolve"):
        monkeypatch.setattr(legal, name, denied)
    request, record = _request(client, prompt)
    p = record["provenance"]
    assert p["answer_source"] == "academic_rule"
    assert p["evidence_basis"] == "reviewed_course_material"
    assert p["requested_as_of"] == FUTURE and "as_of" not in p
    assert not p["statutory_hits"] and not p["verified_parts"]["source_ids"]
    assert {row["doc_id"] for row in p["textbook_hits"]} == set(p["verified_parts"]["textbook_ids"])
    assert all(row["citation_role"] == "academic" and row["is_current_law"] is False for row in p["textbook_hits"])
    assert all(row["doc_id"] in record["answer"] for row in p["textbook_hits"])
    if prompt == THEORY:
        assert record["telemetry"]["model_attempted"] and record["telemetry"]["model_eligible"]
        assert not record["telemetry"]["model_authored"]
        assert len(client.app.state.llm_client.calls) == calls + 2
        assert "Điều 9999" not in record["answer"]
    else:
        assert len(client.app.state.llm_client.calls) == calls
    assert client.post("/api/v1/chat", json=request).json() == record


@pytest.mark.parametrize("prompt", [
    CURRENT,
    "Hướng dẫn cách tra văn bản hiệu lực và xác định Điều 12 BLHS đang áp dụng cho vụ của tôi.",
    "So sánh pháp luật và đạo đức. Cho biết tôi có được miễn nghĩa vụ trả nợ không?",
    "Hướng dẫn cách kiểm tra phiên bản văn bản đồng thời xác minh hồ sơ của tôi có hợp lệ không?",
    "Tôi xin một bài luyện tập rồi kết luận trách nhiệm thực tế và mức phạt.",
    "Cho biết Điều 650 BLDS quy định gì. Chỉ xem đây là lý luận.",
    "So sánh pháp luật và đạo đức rồi cho biết tôi có được lấy lại tiền đặt cọc không?",
    "Hướng dẫn cách kiểm tra phiên bản văn bản và tôi có thể đòi lại tiền được không?",
    "Theo lý luận, phân tích dữ kiện và cho biết bên bán phải hoàn trả tiền không?",
    "So sánh pháp luật và nhà nước rồi tính phần hưởng trong di sản.",
])
def test_case_or_statute_never_uses_pure_course_route(app_parts, prompt):
    client, _ = app_parts
    _, record = _request(client, prompt, archetype_mode="GENERAL_THEORY")
    p = record["provenance"]
    assert p["answer_source"] != "academic_rule"
    assert p.get("evidence_basis") != "reviewed_course_material"
    assert p["as_of"] == FUTURE
    assert "9999" not in record["answer"]


@pytest.mark.parametrize("damage", ["pending", "tampered_text", "absent_source"])
def test_partial_or_unchecked_course_source_requests_clarification(app_parts, monkeypatch, damage):
    client, index = app_parts
    original = index.get

    def unreviewed(doc_id):
        row = original(doc_id)
        if not row or damage == "absent_source":
            return None
        if damage == "pending":
            return {**row, "review_status": "pending", "text_image_checked": False}
        return {**row, "content": "Theo luật hiện hành, hồ sơ của bạn chắc chắn hợp lệ."}

    monkeypatch.setattr(index, "get", unreviewed)
    _, record = _request(client, THEORY)
    p = record["provenance"]
    assert record["telemetry"]["outcome"] == "clarification"
    assert not p["statutory_hits"] and not p["textbook_hits"]
    assert not p["verified_parts"].get("textbook_ids")
    assert "chắc chắn hợp lệ" not in record["answer"]


def test_mixed_future_exam_keeps_study_source_local(app_parts):
    client, _ = app_parts
    _, record = _request(client, f"Câu 1. {THEORY}\nCâu 2. Điều 650 BLDS 2015 hiện còn hiệu lực không?")
    theory, law = record["provenance"]["exam"]["parts"]
    assert theory["status"] == "answer" and theory["basis"] == "reviewed_course_material"
    assert theory["requested_as_of"] == FUTURE and not theory.get("as_of")
    assert theory["verified_parts"]["textbook_ids"] == theory["source_ids"]
    assert law["as_of"] == FUTURE and "BLDS2015_D650" in law["source_ids"]
    assert any(hit["doc_id"] == "BLDS2015_D650" and hit["as_of"] == FUTURE
               for hit in record["provenance"]["statutory_hits"])


@pytest.mark.parametrize("defect", ["missing", "wrong_hash", "page", "ineligible", "source", "content"])
def test_comparison_without_reviewed_material_for_one_side_asks_for_a_source(app_parts, monkeypatch, defect):
    client, index = app_parts
    original = index.get

    def get(key):
        row = original(key)
        if key != "textbook_2023:GT298_CH02_P063_L028":
            return row
        if defect == "missing":
            return None
        return {**row, **{
            "wrong_hash": {"content_sha256": "0" * 64},
            "page": {"spans": [{**row["spans"][0], "printed": 97}]},
            "ineligible": {"eligible": False},
            "source": {"source_sha256": "0" * 64},
            "content": {"content": row["content"] + " thêm câu chưa đối chiếu"},
        }[defect]}

    monkeypatch.setattr(index, "get", get)
    _, record = _request(client, MORALS)
    assert record["telemetry"]["outcome"] == "clarification"
    assert not record["provenance"]["textbook_hits"]
    assert not record["provenance"]["verified_parts"].get("textbook_ids")


@pytest.mark.parametrize(("title", "statuses"), [
    ("theory-law-morality", ["answer", "answer", "answer"]),
    ("theory-state-and-law", ["answer", "answer", "answer"]),
    ("study-coach-avoid-inference", ["answer", "answer", "answer"]),
    ("study-coach-verify-links", ["answer", "answer", "answer"]),
    ("mixed-library-exam", ["abstain", "answer", "abstain", "abstain", "answer"]),
])
def test_actual_development_questions_respect_per_part_evidence(app_parts, title, statuses):
    client, _ = app_parts
    _, record = _request(client, dev(title))
    exam = record["provenance"]["exam"]
    assert [row["status"] for row in exam["parts"]] == statuses
    p = record["provenance"]
    if title == "mixed-library-exam":
        assert p["statutory_hits"] and all(hit["as_of"] == FUTURE for hit in p["statutory_hits"])
    else:
        assert not p["statutory_hits"]
    for row in exam["parts"]:
        if row.get("basis") != "reviewed_course_material":
            continue
        assert row["requested_as_of"] == FUTURE and not row.get("as_of")
        if row["status"] == "answer":
            verified = row["verified_parts"]
            assert verified["source_ids"] == []
            assert verified["textbook_ids"] == row["source_ids"]


def test_ethics_comparison_is_grounded_without_promoting_pending_ocr(app_parts):
    client, index = app_parts
    req, record = _request(client, MORALS)
    answer = record["answer"]
    for term in ("Nguồn hình thành", "Phạm vi", "Hình thức", "Bảo đảm", "dư luận", "cưỡng chế"):
        assert term in answer
    assert "chiếc ví" not in answer and "dụng cụ" not in answer
    p = record["provenance"]
    assert p["answer_source"] == "academic_rule" and not p["statutory_hits"]
    book = [hit for hit in p["textbook_hits"] if hit["source_id"] == "textbook_2023"]
    assert {hit["reviewed_excerpt_page"] for hit in book} >= {42, 49, 62}
    for hit in book:
        assert hit["doc_id"] in answer and not hit["is_current_law"]
        assert hit["review_status"] == index.get(hit["doc_id"])["review_status"] == "pending"
        assert hit["text_image_checked"] is False
    assert client.post("/api/v1/chat", json=req).json() == record


def test_ethical_examples_follow_material_facts_and_explain_both_limits(app_parts):
    client, _ = app_parts
    _, record = _request(client, dev("theory-law-morality"))
    answer = record["answer"]
    for term in ("chiếc ví", "dụng cụ", "thẩm quyền", "thời điểm", "Khi giải đề"):
        assert term in answer
    assert answer.count("Nguồn hình thành") == 1
    assert not record["provenance"]["statutory_hits"]


def test_unrelated_moral_examples_cannot_inherit_the_illustrations():
    from VietLawAssist_Cloud_V2.backend import academic_scope

    topic = academic_scope.select("Dùng hai tình huống trong đề để minh họa giới hạn của hai nhận định.",
                                  context="So sánh pháp luật và đạo đức. Ví dụ về giúp người già và đi học muộn.")
    assert topic in (None, "morals_missing_examples")
    for facts in ("Bạn làm rơi ví nhưng người nhặt không hoàn trả.",
                  "Bạn làm rơi ví và người nhặt từ chối hoàn trả.",
                  "Bạn làm rơi ví và được hoàn trả. Tôi đang tranh chấp."):
        assert academic_scope.select(
            "Dùng hai tình huống trong đề để minh họa giới hạn của hai nhận định.",
            context=f"Pháp luật và đạo đức. {facts} Nội quy yêu cầu nộp dụng cụ đúng hạn.",
        ) in (None, "morals_missing_examples")


def test_academic_model_only_gets_to_emphasize_exact_reviewed_prose(app_parts, monkeypatch):
    client, index = app_parts
    from VietLawAssist_Cloud_V2.backend.academic_scope import render
    sentence = render("state_to_law", index).emphasis[0]
    worker = client.app.state.llm_client
    captured = []

    async def choose(**kwargs):
        captured.append(kwargs["messages"])
        yield {"type": "delta", "content": sentence}
        yield {"type": "finish", "finish_reason": "stop", "done": True}

    monkeypatch.setattr(worker, "stream_chat", choose)
    _, result = _request(client, THEORY)
    assert len(captured) == 1 and "> " + sentence in result["answer"]
    assert result["telemetry"]["model_contribution"] == "selected_emphasis"
    assert result["telemetry"]["model_eligible"] and not result["telemetry"]["model_authored"]
    assert not result["provenance"]["statutory_hits"]


def test_general_practice_asks_about_a_fact_without_inventing_an_actor(app_parts):
    client, _ = app_parts
    _, result = _request(client, "Đặt một câu hỏi luyện tập về dữ kiện còn thiếu trong bài Pháp luật Đại cương.")
    assert result["telemetry"]["outcome"] == "answer"
    assert "gửi thông tin giao việc" not in result["answer"]
    assert "Gợi ý tự học" in result["answer"]


@pytest.mark.parametrize("question", [
    "Trong môn Pháp luật đại cương, giải thích bản chất giai cấp và xã hội của nhà nước.",
    "Phân tích quan hệ giữa nhà nước và pháp luật. Nêu ví dụ về giới hạn quyền lực.",
    "So sánh đạo đức và pháp luật. Hãy minh họa bằng chuyện hứa giúp người cao tuổi.",
    "Phân tích vai trò của pháp luật với nhà nước và cho ví dụ về thẩm quyền.",
    "Phân biệt đạo đức với pháp luật. Lấy tình huống mang đồ giúp bạn để liên hệ.",
    "Phân tích nguồn gốc của nhà nước và pháp luật, cho biết điểm khác nhau.",
    "So sánh pháp luật và đạo đức qua trường hợp giúp đỡ người khác.",
    "Phân tích mối quan hệ giữa nhà nước và pháp luật với hai ví dụ tự chọn.",
    "Nêu ví dụ thực tiễn, phân tích nhà nước và pháp luật tác động qua lại ra sao.",
    "Giải thích sự khác nhau giữa nhà nước và pháp luật khi có tranh chấp.",
    "Phân tích chức năng của nhà nước theo lý luận môn pháp luật đại cương.",
])
def test_course_template_does_not_answer_other_topics_or_skip_requested_examples(question):
    from VietLawAssist_Cloud_V2.backend.academic_scope import select
    assert select(question) is None


@pytest.mark.parametrize(("question", "topic"), [
    ("Phân tích mối quan hệ qua lại giữa nhà nước và pháp luật.", "state_and_law"),
    ("Trình bày hai chiều tác động của pháp luật và nhà nước.", "state_and_law"),
    ("Phân tích chiều tác động từ pháp luật đến nhà nước.", "law_to_state"),
    ("Phân tích chiều tác động từ nhà nước đến pháp luật, cho ví dụ có điều kiện.", "state_to_law"),
    ("So sánh đạo đức và pháp luật theo phạm vi, nguồn và hình thức.", "morals"),
])
def test_covered_course_topics_still_use_reviewed_explanations(question, topic):
    from VietLawAssist_Cloud_V2.backend.academic_scope import select
    assert select(question) == topic


def test_law_to_state_uses_given_scope_and_review_without_deciding_validity(course_index):
    from VietLawAssist_Cloud_V2.backend import academic_scope

    context = (
        "Trong giờ Pháp luật Đại cương, nhóm thảo luận quan hệ giữa nhà nước và pháp luật. "
        "Một nhóm nêu ví dụ nhân viên ký theo ủy quyền vượt quá phạm vi ủy quyền, "
        "đơn vị có thẩm quyền phải kiểm tra lại văn bản theo trình tự đã quy định."
    )
    apply = "Phân tích chiều tác động từ pháp luật đến nhà nước, dùng tình huống ký theo ủy quyền để minh họa."
    reply = academic_scope.render(academic_scope.select(apply, context=context), course_index)
    assert reply.documents
    assert "vượt phạm vi được giao" in reply.answer
    assert "xem xét lại theo thủ tục" in reply.answer
    assert "cần kiểm tra căn cứ giao thẩm quyền" not in reply.answer

    synthesize = "Tổng hợp hai chiều và giải thích giới hạn khi đánh giá hiệu lực."
    reply = academic_scope.render(academic_scope.select(synthesize, context=context), course_index)
    assert "cần kiểm tra căn cứ giao thẩm quyền và thủ tục cụ thể" in reply.answer


@pytest.mark.parametrize("example", [
    "Cán bộ chỉ ký thay trong phạm vi được giao. Cơ quan chưa phải xem xét lại quyết định theo thủ tục.",
    "Nếu cán bộ ký thay ngoài phạm vi được giao thì cơ quan phải xem xét lại quyết định theo thủ tục.",
    "Cán bộ chưa ký thay vào văn bản ngoài phạm vi được giao. Cơ quan chưa phải xem xét lại theo thủ tục.",
])
def test_law_to_state_does_not_assert_conditional_or_negated_premises(course_index, example):
    from VietLawAssist_Cloud_V2.backend import academic_scope

    question = "Phân tích chiều tác động từ pháp luật đến nhà nước, dùng tình huống ký thay để minh họa."
    answer = academic_scope.render(academic_scope.select(question, context=example), course_index).answer
    assert "vượt phạm vi được giao" not in answer
    assert "xem xét lại theo thủ tục" not in answer


def test_law_to_state_keeps_explicit_scope_when_review_is_uncertain(course_index):
    from VietLawAssist_Cloud_V2.backend import academic_scope

    context = "Cán bộ ký thay ngoài phạm vi được giao. Chưa rõ cơ quan có trách nhiệm xem xét lại theo thủ tục."
    question = "Phân tích chiều tác động từ pháp luật đến nhà nước, dùng tình huống ký thay để minh họa."
    topic = academic_scope.select(question, context=context)
    answer = academic_scope.render(topic, course_index).answer
    assert "vượt phạm vi được giao" in answer and "xem xét lại theo thủ tục" not in answer
