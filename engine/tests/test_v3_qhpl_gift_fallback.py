from datetime import date

import pytest

from VietLawAssist_Cloud_V2.backend.qhpl_gift import gift_fallback
from VietLawAssist_Cloud_V2.backend.v3_chat import check_study_references
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from engine.tests.test_v3_chat import db


QUERY = (
    "Uyên tặng cho Tùng ba quyển truyện. Tùng đã nhận truyện. Các bên không có thỏa thuận khác. "
    "Hãy xác định sự kiện pháp lý và quan hệ pháp luật phát sinh."
)
DAY = date(2027, 12, 14)
IDS = ("BLDS2015_D117", "BLDS2015_D457", "BLDS2015_D458", "TH_CH04_SEC04_LEGAL_EVENTS")


@pytest.fixture(scope="module")
def sources(db):
    with CorpusStore(db) as store:
        docs = tuple(store.get_doc_by_id(key) for key in IDS)
    assert all(docs)
    return docs


@pytest.mark.parametrize("day", [date(2026, 12, 15), date(2027, 1, 13), DAY])
def test_answer_depends_on_parties_transfer_and_law_not_last_check(sources, day):
    answer = gift_fallback(QUERY, sources, day)
    assert "Uyên là bên tặng cho" in answer and "Tùng là bên được tặng cho" in answer
    assert "ba quyển truyện" in answer and "Điều 457" in answer
    assert "Điều 117" in answer and "khoản 1 Điều 458" in answer
    assert "khi Tùng nhận" in answer and "Nếu" in answer
    assert check_study_references(answer, sources) == ([IDS[-1]], False)
    replacement = QUERY.replace("Uyên", "Tú").replace("Tùng", "Loan").replace("ba quyển truyện", "một chiếc áo")
    replacement = replacement.replace("nhận truyện", "nhận áo")
    other = gift_fallback(replacement, tuple(reversed(sources)), day)
    assert "Tú là bên tặng cho" in other and "Loan là bên được tặng cho" in other
    assert "chiếc áo" in other and "Tùng" not in other and "truyện" not in other


@pytest.mark.parametrize("change", [
    ("Tùng đã nhận truyện.", "Tùng đồng ý nhận truyện."),
    ("Tùng đã nhận truyện.", "Tùng đã nhận truyện hộ Chi."),
    ("Tùng đã nhận truyện.", "Tùng đã nhận tiền."),
    ("Tùng đã nhận truyện.", "Tùng chưa nhận truyện."),
    ("ba quyển truyện", "chiếc xe máy"),
    ("Các bên không có thỏa thuận khác.", ""),
    ("Các bên không có thỏa thuận khác.", "Hai bên thỏa thuận hiệu lực từ khi ký."),
    ("phát sinh.", "phát sinh. Tùng tặng lại Uyên một cuốn sách."),
    ("phát sinh.", "phát sinh nếu Tùng 7 tuổi."),
    ("phát sinh.", "phát sinh theo BLDS 2005."),
    ("phát sinh.", "phát sinh và giải quyết tranh chấp về thừa kế."),
    ("Uyên", "Nhóm Uyên"),
    ("ba quyển", "0 quyển"),
])
def test_fallback_refuses_open_issues_and_additional_tasks(sources, change):
    assert gift_fallback(QUERY.replace(*change), sources, DAY) is None


@pytest.mark.parametrize("index", range(4))
def test_needs_complete_packed_sources(sources, index):
    rest = list(sources)
    doc = rest.pop(index)
    assert gift_fallback(QUERY, rest, DAY) is None
    assert gift_fallback(QUERY, rest + [doc.model_copy(update={"content": "không liên quan"})], DAY) is None
    assert gift_fallback(QUERY, rest + [doc, doc], DAY) is None


@pytest.mark.parametrize("patch", [
    {"is_active": False}, {"verification_status": "curated_unverified"}, {"verification_source": None},
    {"effective_date": "2029-01-01"}, {"effective_date": "2027-08-01"},
    {"law_code": "BLDS2005"}, {"article_number": 459},
])
def test_do_not_reuse_rule_for_unverified_or_changed_edition(sources, patch):
    changed = [x.model_copy(update=patch) if x.doc_id == IDS[2] else x for x in sources]
    assert gift_fallback(QUERY, changed, DAY) is None
    assert gift_fallback(QUERY, sources, date(2016, 12, 31)) is None


def test_receipt_of_a_different_item_does_not_unlock_fallback(sources):
    question = (
        "Hương tặng Chi một chiếc ba lô. Chi đã nhận lô. Hai bên không thỏa thuận khác. "
        "Nêu sự kiện pháp lý, chủ thể và nội dung của giao dịch."
    )
    assert not gift_fallback(question, sources, DAY)
    assert gift_fallback(question.replace("nhận lô", "nhận ba lô"), sources, DAY)
