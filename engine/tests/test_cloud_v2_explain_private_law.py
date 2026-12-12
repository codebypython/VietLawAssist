"""Distinguish noncontractual obligations and possession from contractual status and title."""
import pytest
from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.backend.civil_applications import civil_application_articles, inspect_civil_application
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

TORT = "Vì sao hai người không có hợp đồng vẫn có thể phải bồi thường thiệt hại cho nhau? Cho một ví dụ và ngoại lệ."
STATUS = "Giải thích vì sao việc nắm giữ một tài sản chưa đủ để chứng minh quyền sở hữu. Hãy minh họa bằng một ví dụ."


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("explained") / "db.sqlite")


@pytest.mark.parametrize("text,articles,content", [
    (TORT, (275, 584), ("hoàn toàn", "thỏa thuận khác", "thiệt hại", "nhân quả")),
    ("Giải thích vì sao không ký hợp đồng mà vẫn phát sinh nghĩa vụ bồi thường thiệt hại ngoài hợp đồng. Cho ví dụ.",
     (275, 584), ("hình thức", "khoản 5", "bất khả kháng")),
    (STATUS, (158, 165, 179, 184), ("trực tiếp hoặc gián tiếp", "suy đoán", "mượn", "định đoạt")),
    ("Tại sao một người đang giữ tài sản chưa chắc là chủ sở hữu? Giải thích và cho ví dụ chiếm hữu theo BLDS 2015.",
     (158, 165, 179, 184), ("tranh chấp", "suy đoán", "mượn", "định đoạt")),
])
def test_explanation_uses_complete_verified_text_only(db, tmp_path, text, articles, content):
    with CorpusStore(db) as source:
        docs = [source.exact_article_lookup("BLDS2015", n)[0] for n in articles]
    assert set(civil_application_articles(text)) == {("BLDS2015", n) for n in articles}
    assessment = inspect_civil_application(text, docs)
    assert assessment and all(s in assessment.answer for s in content)
    for ix, doc in enumerate(docs):
        for changes in (dict(content="Điều này đã bị sửa."), dict(is_active=False), dict(law_code="BLHS2015")):
            damaged = docs[:ix] + [doc.model_copy(update=changes)] + docs[ix+1:]
            assert not inspect_civil_application(text, damaged).answer
    result, _, calls = exchange(db, tmp_path/"state.db", query=text, mode="AUTO", stream=True)
    assert not calls and result["answer"] == assessment.answer
    assert result["telemetry"]["guardrail"]["verified_count"] >= len(articles)


@pytest.mark.parametrize("query", [
    TORT + " Đó có phải là trách nhiệm hình sự không?",
    "Doanh nghiệp trả lương muộn. " + TORT,
    TORT + " Áp dụng cho trường hợp xe cơ giới gây tai nạn.",
    TORT.replace("không có", "đã ký"),
    STATUS + " Xét trường hợp nhặt được xe trên đường.",
    "Theo BLDS 2005, " + STATUS,
    STATUS + " Có được bán tài sản thuê không?",
    "Theo Điều 328 BLDS 2015, " + STATUS,
    "Tòa án chưa kết luận chủ sở hữu. " + STATUS,
    "Theo luật đất đai " + STATUS,
])
def test_no_decision_for_a_different_question(query):
    assert not civil_application_articles(query)

@pytest.mark.parametrize("extra", [
    " khi chó nhà Minh cắn người đi đường, và ai phải trả nếu Hoa đang trông chó?",
    ". Sau đó cho biết người chưa thành niên gây thiệt hại thì cha mẹ có phải trả thay không?",
    ". Có phải mọi thiệt hại đều do lỗi của A?",
    " nên người bị thiệt hại phải tự chịu chi phí?",
    " trong lúc Bình làm công cho Công ty Phúc?",
])
def test_tort_does_not_hide_a_second_issue(extra):
    assert not civil_application_articles("Vì sao không có hợp đồng vẫn phải bồi thường thiệt hại" + extra)


@pytest.mark.parametrize("extra", [
    ", và Nam đã giữ chiếc đồng hồ công khai liên tục ngay tình từ rất lâu thì có trở thành chủ sở hữu không?",
    ". Giải thích thêm quyền của người nhận cầm cố.",
    ". Cho ví dụ và nêu điều kiện đòi lại tài sản từ Minh.",
    " dù là vật vô chủ?",
])
def test_possession_does_not_hide_a_second_issue(extra):
    assert not civil_application_articles("Vì sao việc nắm giữ tài sản chưa đủ để chứng minh quyền sở hữu" + extra)
