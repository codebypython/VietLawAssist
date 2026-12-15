"""A signal colour must match the actual rule, facts and scope of the remedy."""
from datetime import date

import pytest

from VietLawAssist_Cloud_V2.backend.vppl_liability import liability_issue
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc

AS_OF = date(2026, 9, 11)
CASE = (
    "Người điều khiển xe đã thành niên, biết đèn tín hiệu màu đỏ cấm đi, "
    "vẫn cố tình vượt qua nút giao. Không có hiệu lệnh ưu tiên. Phân tích vi phạm pháp luật."
)
LAW = RetrievedDoc(
    doc_id="TTATGTDB2024_D11", doc_type="article", law_code="TTATGTDB2024", article_number=11,
    effective_date="2025-01-01", verification_source="https://vbpl.vn/", is_active=True,
    verification_status="verified_official", title="Điều 11. Chấp hành báo hiệu đường bộ",
    content=(
        "2. Thứ tự ưu tiên báo hiệu.\na) Hiệu lệnh của người điều khiển giao thông;\n"
        "b) Tín hiệu đèn giao thông;\n3. Hiệu lệnh của người điều khiển giao thông.\n"
        "c) Tay bên phải giơ về phía trước.\n4. Tín hiệu đèn giao thông có 03 màu.\n"
        "a) Tín hiệu đèn màu xanh là được đi;\nb) Tín hiệu đèn màu vàng phải dừng lại trước vạch dừng;\n"
        "c) Tín hiệu đèn màu đỏ là cấm đi.\n5. Báo hiệu của biển báo hiệu đường bộ."
    ),
)
DEFINITIONS = LAW.model_copy(update={
    "doc_id": "XLVPHC2012_D2", "law_code": "XLVPHC2012", "article_number": 2,
    "title": "Điều 2. Giải thích từ ngữ",
    "content": "1. Vi phạm hành chính là hành vi có lỗi do cá nhân, tổ chức thực hiện, "
               "vi phạm quy định của pháp luật về quản lý nhà nước mà không phải là tội phạm "
               "và theo quy định của pháp luật phải bị xử phạt vi phạm hành chính.\n"
               "2. Xử phạt vi phạm hành chính là việc người có thẩm quyền xử phạt áp dụng hình thức xử phạt.",
})
DOCS = (LAW, DEFINITIONS)
VALID = (
    "Đèn đỏ cấm đi theo điểm c khoản 4 Điều 11 Luật Trật tự, an toàn giao thông đường bộ. "
    "Hành động đi tiếp là cố ý đối với việc không chấp hành tín hiệu. "
    "Chưa đủ căn cứ kết luận về thái độ đối với hậu quả."
)


@pytest.mark.parametrize("statement", [
    "Đèn đỏ cấm đi theo [TTATGTDB2024 | Điều 11.3.c].",
    "Theo điểm c khoản 3 Điều 11, đèn đỏ cấm đi.",
    "Điểm b khoản 4 Điều 11 TTATGTDB2024 quy định về hiệu lệnh đèn đỏ.",
    "Theo khoản 3 Điều 11 Luật Trật tự, an toàn giao thông đường bộ, đèn đỏ cấm đi.",
    "Đèn đỏ cấm đi theo Điều 11 khoản 4 điểm a TTATGTDB2024.",
])
def test_existing_but_unrelated_provision(statement):
    issue = liability_issue(CASE, statement + " " + VALID, DOCS, AS_OF)
    assert issue and "điểm c khoản 4 Điều 11" in issue


@pytest.mark.parametrize("claim,expected", [
    ("Thời gian chưa rõ, phương tiện là xe ô tô.", "loại xe"),
    ("Người lái xe máy cố tình vượt đèn.", "loại xe"),
    ("Ý chí — không chấp nhận hậu quả có thể xảy ra.", "hậu quả"),
    ("Người lái mong muốn gây tai nạn.", "hậu quả"),
    ("Xử phạt — có thể phạt tiền hoặc cảnh cáo theo Điều 2 XLVPHC2012.", "xử phạt"),
    ("Chủ thể sẽ bị phạt 6 triệu đồng.", "xử phạt"),
])
def test_unsupported_additions(claim, expected):
    issue = liability_issue(CASE, VALID + " " + claim, DOCS, AS_OF)
    assert issue and expected in issue


@pytest.mark.parametrize("qualification", [
    "Chưa rõ đây là ô tô hay xe máy.",
    "Nếu là ô tô thì cần tra cứu thêm quy định tương ứng.",
    "Không đủ căn cứ xác định mức phạt tiền hoặc cảnh cáo.",
    "Không thể suy ra người lái mong muốn gây tai nạn.",
    "Khoản 3 Điều 11 điều chỉnh hiệu lệnh của người điều khiển giao thông.",
    "Điểm a khoản 4 Điều 11 quy định về đèn xanh.",
    "Điểm c khoản 3 Điều 11 không phải quy định về đèn đỏ.",
])
def test_supported_and_qualified(qualification):
    assert liability_issue(CASE, VALID + " " + qualification, DOCS, AS_OF) is None


def test_anchored_review_is_sensitive_to_facts_and_law():
    assert liability_issue(CASE.replace("điều khiển xe", "điều khiển ô tô"), VALID + " Người lái ô tô.", DOCS, AS_OF) is None
    yellow = CASE.replace("màu đỏ", "màu vàng")
    assert "điểm b khoản 4" in liability_issue(yellow, "Đèn vàng theo điểm a khoản 4 Điều 11.", DOCS, AS_OF)
    assert liability_issue(yellow, "Đèn vàng theo điểm b khoản 4 Điều 11.", DOCS, AS_OF) is None
    for source in [LAW.model_copy(update={"is_active": False}), LAW.model_copy(update={"content": "4. Không đủ trích đoạn."})]:
        assert liability_issue(CASE, "Đèn đỏ theo khoản 3 Điều 11.", (source,), AS_OF) is None
    assert liability_issue(CASE, "Đèn đỏ theo khoản 3 Điều 11.", DOCS, date(2024, 1, 1)) is None


def test_combined_repair_and_fallback_are_bounded():
    from VietLawAssist_Cloud_V2.backend.traffic_signals import signal_fallback, signal_guidance

    bad = ("Đèn đỏ cấm đi theo [TTATGTDB2024 | Điều 11.3.c]. Người lái ô tô "
           "có thể bị phạt tiền theo khoản 2 Điều 2 XLVPHC2012.")
    repair = liability_issue(CASE, bad, DOCS, AS_OF)
    assert all(part in repair for part in ("điểm c khoản 4", "loại xe", "cố ý", "xử phạt"))
    advice = signal_guidance(CASE, DOCS, AS_OF)
    assert "điểm c khoản 4" in advice and "loại xe" in advice and "cố ý" in advice
    fallback = signal_fallback(CASE, DOCS, AS_OF)
    assert all(part in fallback for part in ("điểm c khoản 4 Điều 11", "khoản 1 Điều 2", "cố ý", "Lý trí", "Ý chí", "Chủ thể", "Khách thể"))
    assert liability_issue(CASE, fallback, DOCS, AS_OF) is None
    assert "ô tô" not in fallback and "phạt tiền" not in fallback
    for other in (
        CASE.replace("vẫn cố tình vượt qua", "đã dừng trước"),
        CASE.replace("Không có hiệu lệnh ưu tiên", "Có người điều khiển giao thông cho phép đi"),
        CASE.replace("Không có hiệu lệnh ưu tiên", "Có biển phụ cho phép rẽ phải"),
        "Một xe đứng chờ đèn đỏ. Hãy phân tích.",
        CASE.replace("thành niên", "chưa thành niên"),
        CASE + " Đây là xe ưu tiên đang làm nhiệm vụ.",
        CASE.replace("đỏ", "vàng"), CASE.replace("biết", "không biết"),
        CASE.replace("đỏ", "đỏ và đèn xanh"),
    ):
        assert not signal_fallback(other, DOCS, AS_OF), other
    assert not signal_fallback(CASE, (LAW,), AS_OF)
    assert not signal_fallback(CASE, DOCS, date(2024, 2, 2))
    assert not signal_guidance(CASE, (DEFINITIONS,), AS_OF)


@pytest.mark.parametrize("extension", [
    "Tín hiệu đó dành cho làn khác.",
    "Đây là đèn dành cho người đi bộ.",
    "Người lái khác lại đang dừng.",
    "Hai người lái xe khai khác nhau.",
    "Một người bị thương.",
    "Sau đó xảy ra tai nạn.",
    "Người lái nói không nhìn thấy đèn.",
    "Có cảnh sát ra hiệu đi tiếp.",
    "Người này đã đi theo đèn mũi tên.",
])
def test_fallback_does_not_answer_disputed_or_compound_cases(extension):
    from VietLawAssist_Cloud_V2.backend.traffic_signals import signal_fallback
    assert not signal_fallback(CASE + " " + extension, DOCS, AS_OF)


def test_no_misleading_signal_statement_or_blanket_exemption():
    assert liability_issue(CASE, "Đèn đỏ cho phép đi theo điểm c khoản 4 Điều 11. " + VALID, DOCS, AS_OF)
    assert liability_issue(CASE, "Đèn đỏ cấm đi theo Điều 11 khoản 4 điểm c. Không có lỗi cố ý.", DOCS, AS_OF)
    assert not liability_issue(CASE, VALID + " Nếu là xe máy, cần tra cứu thêm.", DOCS, AS_OF)
    assert not liability_issue(CASE, VALID + " Có thể có cảnh sát điều khiển giao thông.", DOCS, AS_OF)


def test_signal_analysis_cites_supplied_elements_lesson_and_requires_its_source():
    from VietLawAssist_Cloud_V2.backend.traffic_signals import signal_fallback, signal_guidance, signal_references
    from VietLawAssist_Cloud_V2.backend.v3_chat import check_study_references

    lesson = LAW.model_copy(update={
        "doc_id": "F-LEARNING:section:2.4.1.2", "doc_type": "textbook",
        "title": "Cấu thành của vi phạm pháp luật", "law_code": None, "article_number": None,
        "content": "Mặt khách quan gồm hành vi. Mặt chủ quan xét lỗi qua lý trí và ý chí. "
                   "Cần chỉ rõ chủ thể và khách thể bị xâm hại.",
    })
    assert signal_references(CASE, [lesson, *DOCS], AS_OF) == (LAW.doc_id, DEFINITIONS.doc_id, lesson.doc_id)
    for incomplete in (
        [lesson, LAW], [lesson, DEFINITIONS], DOCS,
        [lesson, LAW, DEFINITIONS.model_copy(update={"is_active": False})],
        [*DOCS, lesson.model_copy(update={"content": "Lý trí và ý chí."})],
        [lesson, DEFINITIONS, LAW.model_copy(update={"content": "4. Chưa rõ tín hiệu."})],
    ):
        assert not signal_references(CASE, incomplete, AS_OF)
    assert not signal_references(CASE, [lesson, *DOCS], date(2024, 1, 1))
    assert not signal_references("Phân tích thiệt hại tài sản.", [lesson, *DOCS], AS_OF)
    for docs in ((lesson, *DOCS), (*DOCS, lesson)):
        final = signal_fallback(CASE, docs, AS_OF)
        assert check_study_references(final, docs) == ([lesson.doc_id], False)
        section = final.split("**Phần 2.")[1].split("**Phần 3.")[0]
        assert f"[{lesson.doc_id}]" in section
        assert lesson.doc_id in signal_guidance(CASE, docs, AS_OF)
        assert liability_issue(CASE, final, docs, AS_OF) is None
    for patch in ({"content": ""}, {"content": "Hình thức xử phạt là gì?"},
                  {"doc_type": "article"}, {"doc_id": "F-LEARNING:section:2.4.1.21"}):
        docs = (*DOCS, lesson.model_copy(update=patch))
        assert "F-LEARNING" not in signal_fallback(CASE, docs, AS_OF)
        assert "F-LEARNING" not in signal_guidance(CASE, docs, AS_OF)
