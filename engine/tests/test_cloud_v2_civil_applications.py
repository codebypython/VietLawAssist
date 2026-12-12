"""Verify civil-law applications against the built corpus and changed facts."""
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.backend.civil_applications import (
    civil_application_articles,
    inspect_civil_application,
)
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import audit_citations_against_corpus
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from engine.tests.cloud_corpus_fixture import build_pinned_corpus


PHOTO = (
    "Một phòng tập sử dụng ảnh của một khách hàng để quảng cáo gói hội viên mà không có sự đồng ý. "
    "Ở vụ khác một tài khoản đăng tin bịa đặt làm giảm uy tín của một huấn luyện viên. "
    "So sánh quyền đối với hình ảnh và quyền được bảo vệ danh dự, nhân phẩm, uy tín theo BLDS 2015."
)
EVENT_PHOTO = PHOTO.replace(
    "Một phòng tập sử dụng ảnh của một khách hàng để quảng cáo gói hội viên mà không có sự đồng ý.",
    "Tờ báo dùng ảnh từ một trận đấu công cộng khi đưa tin về trận đấu, không làm tổn hại danh dự, "
    "nhân phẩm, uy tín của người trong ảnh và không xin đồng ý.",
)
RETENTION = (
    "Người bán giao máy in cho bên mua. Hợp đồng mua bán ghi nhận bảo lưu quyền sở hữu bằng văn bản. "
    "Bên mua chưa trả hết tiền và hai bên không có thỏa thuận khác về rủi ro. "
    "Giải thích vì sao có thể tách quyền sử dụng, quyền sở hữu và việc chịu rủi ro tài sản."
)
PASSIVE_PHOTO = PHOTO.replace(
    "Một phòng tập sử dụng ảnh của một khách hàng để quảng cáo gói hội viên mà không có sự đồng ý.",
    "Ảnh chụp của người lái xe bị đăng để tiếp thị dịch vụ khi chưa được người đó đồng ý.",
)
EXPLICIT_RISK = RETENTION.replace(
    "hai bên không có thỏa thuận khác về rủi ro", "hai bên thỏa thuận bên bán chịu rủi ro"
)
NO_WRITING = RETENTION.replace(
    "Hợp đồng mua bán ghi nhận bảo lưu quyền sở hữu bằng văn bản.",
    "Hai bên chỉ thỏa thuận miệng về bảo lưu quyền sở hữu, không lập văn bản.",
)
ABUSE = (
    "Người thuê có quyền yêu cầu bàn giao kho vào ngày hợp đồng quy định. Giải thích giới hạn "
    "thực hiện quyền dân sự theo Điều 10 BLDS 2015 và lấy ví dụ gây thiệt hại."
)
SILENCE = (
    "Bên nhận đề nghị giao kết hợp đồng đã xem tin nhắn, im lặng đến hết hạn trả lời. "
    "Hai bên không có thỏa thuận coi im lặng là chấp nhận và cũng chưa hình thành thói quen giao dịch. "
    "Giải thích ý nghĩa của việc im lặng và điều kiện làm thay đổi kết luận."
)
AGREEMENT = SILENCE.replace("không có thỏa thuận coi im lặng là chấp nhận", "đã thỏa thuận coi im lặng là chấp nhận")
ONE_APPLICABLE_CUSTOM = SILENCE.replace(
    "và cũng chưa hình thành thói quen giao dịch",
    ". Hai bên đã hình thành thói quen coi im lặng là chấp nhận",
)
OTHER_TRADE = SILENCE.replace(
    "và cũng chưa hình thành thói quen giao dịch",
    "và chỉ có thói quen coi im lặng là chấp nhận với khách hàng khác",
)
UNKNOWN_SILENCE = SILENCE.replace(
    "Hai bên không có thỏa thuận coi im lặng là chấp nhận và cũng chưa hình thành thói quen giao dịch. ",
    "",
)
CAPACITY = (
    "Một người có đầy đủ năng lực hành vi dân sự ký hợp đồng bán đàn. "
    "Kết quả giám định xác định tại thời điểm ký người này không nhận thức và làm chủ được hành vi. "
    "Một tháng sau người ký đã hồi phục. Giải thích ý nghĩa của thời điểm xác lập giao dịch và "
    "quyền yêu cầu tuyên bố vô hiệu theo BLDS 2015."
)
AFTER = CAPACITY.replace(
    "tại thời điểm ký người này không nhận thức và làm chủ được hành vi",
    "người này vẫn nhận thức và làm chủ được hành vi lúc ký, sau khi ký mới mất khả năng nhận thức",
)
PRESENT_ONLY = CAPACITY.replace("tại thời điểm ký", "hiện nay")


@pytest.fixture(scope="module")
def corpus(tmp_path_factory) -> Path:
    return build_pinned_corpus(tmp_path_factory.mktemp("civil-application") / "corpus.db")


def inspect(query, store, mode=None):
    sources = civil_application_articles(query, mode=mode)
    evidence = [doc for code, article in sources for doc in store.exact_article_lookup(code, article)]
    return inspect_civil_application(query, evidence, mode=mode)


@pytest.mark.parametrize(("query", "numbers", "checks"), [
    (PHOTO, (32, 34), ("quyền nhân thân", "thù lao", "chấm dứt việc sử dụng", "bác bỏ", "xin lỗi", "cải chính", "khoản 2 Điều 32")),
    (EVENT_PHOTO, (32, 34), ("điểm b khoản 2 Điều 32", "không cần xin đồng ý")),
    (PASSIVE_PHOTO, (32, 34), ("phải xin đồng ý", "thông tin bịa đặt")),
    (RETENTION, (331, 333), ("văn bản riêng", "bên bán còn giữ quyền sở hữu", "hoa lợi, lợi tức", "bên mua chịu rủi ro")),
    (EXPLICIT_RISK, (331, 333), ("bên bán chịu rủi ro theo thỏa thuận", "bên bán còn giữ quyền sở hữu")),
    (NO_WRITING, (331, 333), ("thỏa thuận miệng", "chưa đáp ứng", "Điều 333")),
    (ABUSE, (10,), ("ngày hợp đồng", "một phần hoặc toàn bộ", "tính chất, hậu quả", "thiệt hại", "buộc bồi thường")),
    (SILENCE, (393,), ("toàn bộ nội dung", "không phải là chấp nhận", "đã đọc", "hết hạn", "Ví dụ", "thói quen đã được xác lập")),
    (AGREEMENT, (393,), ("đã thỏa thuận", "có thể được coi là chấp nhận")),
    (ONE_APPLICABLE_CUSTOM, (393,), ("đã hình thành thói quen", "có thể được coi là chấp nhận")),
    (OTHER_TRADE, (393,), ("khách hàng khác", "không phải là chấp nhận")),
    (CAPACITY, (128, 132), ("đúng lúc xác lập", "quyền yêu cầu Tòa án", "điểm d khoản 1 Điều 132", "ngày xác lập", "02 năm", "hồi phục")),
    (AFTER, (128, 132), ("không đủ để yêu cầu", "sau khi ký")),
])
def test_application_requires_verified_reasoning(query, numbers, checks, corpus):
    with CorpusStore(corpus) as store:
        assert civil_application_articles(query) == tuple(("BLDS2015", n) for n in numbers)
        result = inspect(query, store)
        assert result is not None and result.answer
        for fragment in checks:
            assert fragment.casefold() in result.answer.casefold()
        assert result.source_ids == tuple(f"BLDS2015_D{n}" for n in numbers)
        audit = audit_citations_against_corpus(
            result.answer, store, allowed_doc_ids=set(result.source_ids), query=query,
            mode=ArchetypeMode.GENERAL_THEORY,
        )["guardrail"]
        assert audit["total_citations"] == audit["verified_count"] > 0
        assert audit.get("grounding_issue") is None
        assert {c["article_id"] for c in audit["citations"] if c["verified"]} == set(result.source_ids)


@pytest.mark.parametrize("query", [
    UNKNOWN_SILENCE, PRESENT_ONLY,
    PASSIVE_PHOTO.replace("chưa được người đó đồng ý", "đã được người đó đồng ý"),
    PASSIVE_PHOTO.replace("chưa được người đó đồng ý", "chưa được người đó cho biết có đồng ý hay không"),
    PASSIVE_PHOTO.replace("bị đăng", "không bị đăng"),
    SILENCE.replace("Hai bên không có thỏa thuận coi im lặng là chấp nhận", "Bên đề nghị tự ghi rằng im lặng là chấp nhận"),
    SILENCE.replace("không có thỏa thuận coi im lặng là chấp nhận", "đã thỏa thuận coi im lặng là không chấp nhận"),
    SILENCE.replace("và cũng chưa hình thành thói quen giao dịch",
                    "và vốn có thói quen coi im lặng là không chấp nhận với chính bên kia"),
    PHOTO.replace("làm giảm uy tín", "không làm giảm uy tín"),
    PHOTO.replace("không có sự đồng ý", "không thể xác minh có sự đồng ý"),
    PHOTO.replace("ảnh của một khách hàng để quảng cáo", "thông tin có chữ ảnh, không dùng ảnh nhưng có quảng cáo"),
    RETENTION.replace("không có thỏa thuận khác về rủi ro", "không thỏa thuận bên bán chịu rủi ro"),
    RETENTION.replace("giao máy in", "chưa giao máy in"),
    CAPACITY.replace("Kết quả giám định xác định tại thời điểm ký",
                     "Kết quả giám định xác định lúc người bán khám bệnh, và tại thời điểm ký chưa xác định liệu"),
    CAPACITY.replace("không nhận thức và làm chủ", "không hề mất khả năng nhận thức và làm chủ"),
    EVENT_PHOTO.replace("không làm tổn hại danh dự", "không làm tổn hại danh dự nhưng gây tổn hại uy tín"),
    SILENCE.replace("không có thỏa thuận coi im lặng là chấp nhận", "có trao đổi nhưng chưa rõ nội dung thỏa thuận"),
    SILENCE.replace("Hai bên không có", "Nếu hai bên không có"),
    PHOTO.replace("mà không có sự đồng ý", "mà chưa rõ có được đồng ý không"),
    RETENTION.replace("chưa trả hết tiền", "đã trả đủ tiền"),
    RETENTION.replace("không có thỏa thuận khác về rủi ro", "có thỏa thuận về rủi ro nhưng chưa rõ ai chịu"),
    CAPACITY.replace("Kết quả giám định xác định", "Người bán cho rằng"),
    CAPACITY.replace("Một tháng sau người ký đã hồi phục.", "Bên mua nói rằng người bán hoàn toàn tỉnh táo lúc ký."),
])
def test_uncertain_or_competing_facts_get_guidance_only(query, corpus):
    with CorpusStore(corpus) as store:
        result = inspect(query, store)
        assert result and result.answer is None and result.guidance


@pytest.mark.parametrize("query", [
    "Giải thích bảo lưu quyền sở hữu theo Điều 331 BLDS 2015.",
    "So sánh quyền đối với hình ảnh và quyền được bảo vệ danh dự, nhân phẩm, uy tín.",
    "Chấp nhận đề nghị giao kết hợp đồng nghĩa là gì?",
    SILENCE.replace("hợp đồng", "hợp đồng theo BLDS 2005", 1),
    PHOTO + " Hãy đối chiếu Điều 155 BLHS 2015.",
    RETENTION + " Theo Điều 332 BLDS 2015 bên bán có quyền gì?",
    RETENTION + " Bên mua còn muốn biết có quyền đòi lại tiền đặt cọc không.",
    SILENCE + " Theo khoản 3 Điều 393 BLDS 2015.",
    CAPACITY.replace("ký hợp đồng bán đàn", "ký hợp đồng bán đàn năm 2014"),
    "Đúng hay sai? " + SILENCE,
    "Phân tích cấu thành vi phạm pháp luật. " + PHOTO,
    ABUSE + " Phân tích cấu trúc của quy phạm pháp luật tương ứng.",
])
def test_other_modes_and_unsupplied_scopes_do_not_route(query, corpus):
    with CorpusStore(corpus) as store:
        assert civil_application_articles(query) == ()
        assert inspect(query, store) is None


def test_citation_does_not_override_missing_or_incomplete_verified_source(corpus):
    with CorpusStore(corpus) as store:
        photo, = store.exact_article_lookup("BLDS2015", 32)
        honor, = store.exact_article_lookup("BLDS2015", 34)
        missing_clause = photo.model_copy(update={"content": photo.content.split("2. Việc sử dụng hình ảnh")[0]})
        for docs in ([photo], [missing_clause, honor], [photo, honor.model_copy(update={"is_active": False})]):
            result = inspect_civil_application(PHOTO, docs)
            assert result and result.answer is None and result.source_ids == () and result.guidance
        result = inspect_civil_application(PHOTO, [photo, honor], mode=ArchetypeMode.QHPL_STRUCTURE)
        assert result is None
