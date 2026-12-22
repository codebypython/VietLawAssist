"""Evidence-gated labor-law study answers."""

import pytest

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from VietLawAssist_Cloud_V2.backend.labor_propositions import labor_answer
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


@pytest.fixture(scope="module")
def sources(tmp_path_factory):
    path = build_pinned_corpus(tmp_path_factory.mktemp("labor") / "corpus.db")
    with CorpusStore(path) as corpus:
        return {number: corpus.exact_article_lookup("BLLD2019", number)[0] for number in (13, 20, 105)}


WEEKLY = (
    "Áp dụng pháp luật Việt Nam tại ngày 01/06/2024. "
    "Doanh nghiệp công bố lịch làm việc bình thường theo tuần, từ thứ Hai đến thứ Sáu, mỗi ngày 10 giờ. "
    "Nhận định “lịch này đáp ứng giới hạn thời giờ làm việc bình thường vì mỗi ngày chỉ có 10 giờ làm việc” "
    "đúng hay sai? Giải thích."
)
DAILY = (
    "Công ty áp dụng thời giờ làm việc bình thường theo ngày, làm 5 ngày mỗi tuần, mỗi ngày làm 9 giờ. "
    'Nhận định "lịch này đáp ứng giới hạn thời giờ làm việc bình thường" đúng hay sai?'
)
LAWFUL = (
    "Công ty thông báo lịch làm việc bình thường theo tuần, 10 giờ mỗi ngày, 5 ngày trong tuần. "
    "Nhận định “Lịch này hợp pháp vì mỗi ngày chỉ làm việc 10 giờ” đúng hay sai? Giải thích."
)
CONTRACT = (
    "Cơ sở may ký với An văn bản mang tên “hợp đồng cộng tác viên”. "
    "An làm việc theo ca do cơ sở phân công, hưởng lương hằng tháng và chịu sự giám sát của cơ sở. "
    'Nhận định "văn bản không được coi là hợp đồng lao động vì tên gọi là hợp đồng cộng tác viên" '
    "đúng hay sai? Giải thích."
)
COMPARE = (
    "Phân biệt hợp đồng lao động không xác định thời hạn và hợp đồng lao động xác định thời hạn "
    "theo cách các bên ấn định thời điểm chấm dứt hiệu lực. Hợp đồng có thời hạn được ấn định tối đa "
    "bao lâu và tính từ mốc nào?"
)


@pytest.mark.parametrize(("query", "verdict", "phrases"), [
    (WEEKLY, "SAI", ("Khoản 2 Điều 105", "10 giờ/ngày", "48 giờ/tuần", "50 giờ", "vượt trần tuần")),
    (
        WEEKLY.replace("thứ Sáu, mỗi ngày 10 giờ", "thứ Bảy, mỗi ngày 8 giờ")
        .replace(" vì mỗi ngày chỉ có 10 giờ làm việc", ""),
        "ĐÚNG", ("Khoản 2 Điều 105", "48 giờ", "6 ngày"),
    ),
    (DAILY, "SAI", ("Khoản 1 Điều 105", "8 giờ/ngày", "45 giờ", "vượt trần ngày")),
    (LAWFUL, "SAI", ("Khoản 2 Điều 105", "50 giờ", "vượt trần tuần")),
    (
        DAILY.replace("theo ngày", "theo tuần").replace("mỗi ngày làm 9", "mỗi ngày làm 9,5"),
        "ĐÚNG", ("Khoản 2 Điều 105", "47,5 giờ"),
    ),
    (
        WEEKLY.replace(
            "đáp ứng giới hạn thời giờ làm việc bình thường vì mỗi ngày chỉ có 10 giờ làm việc",
            "vượt giới hạn thời giờ làm việc bình thường",
        ),
        "ĐÚNG", ("Khoản 2 Điều 105", "50 giờ"),
    ),
])
def test_daily_and_weekly_limits_use_the_schedule(sources, query, verdict, phrases):
    answer = labor_answer(query, "TRUE_FALSE", [sources[105]])
    assert answer and verdict in answer.splitlines()[0]
    assert all(phrase in answer for phrase in phrases)


@pytest.mark.parametrize(("query", "verdict"), [
    (CONTRACT, "SAI"),
    (
        CONTRACT.replace("không được coi", "vẫn được coi")
        .replace("vì tên gọi là hợp đồng cộng tác viên", "dù mang tên khác"),
        "ĐÚNG",
    ),
])
def test_contract_classification_follows_the_actual_work(sources, query, verdict):
    answer = labor_answer(query, "TRUE_FALSE", [sources[13]])
    assert answer and verdict in answer.splitlines()[0]
    assert "Khoản 1 Điều 13" in answer
    assert "trả lương" in answer and "giám sát" in answer
    assert "được coi là hợp đồng lao động" in answer


def test_contract_types_from_both_points_of_the_clause(sources):
    answer = labor_answer(COMPARE, "GENERAL_THEORY", [sources[20]])
    assert answer and "Khoản 1 Điều 20" in answer
    assert "không ấn định thời hạn" in answer
    assert "ấn định thời hạn và thời điểm chấm dứt hiệu lực" in answer
    assert "36 tháng kể từ thời điểm hợp đồng có hiệu lực" in answer
    assert "đơn phương" not in answer


@pytest.mark.parametrize(("query", "mode", "number"), [
    (WEEKLY.replace("theo tuần", ""), "TRUE_FALSE", 105),
    (WEEKLY.replace("từ thứ Hai đến thứ Sáu, ", ""), "TRUE_FALSE", 105),
    (WEEKLY.replace("mỗi ngày 10 giờ.", "mỗi ngày 10 giờ, kể cả giờ làm thêm."), "TRUE_FALSE", 105),
    (WEEKLY.replace("mỗi ngày 10 giờ.", "mỗi ngày 10 giờ, riêng thứ Tư nghỉ."), "TRUE_FALSE", 105),
    (WEEKLY.replace("mỗi ngày 10 giờ.", "mỗi ngày 10 giờ, thứ Tư làm 4 giờ."), "TRUE_FALSE", 105),
    (WEEKLY.replace("2024", "2020"), "TRUE_FALSE", 105),
    (WEEKLY.replace("vì mỗi ngày chỉ có 10 giờ làm việc", "theo khoản 1 Điều 105"), "TRUE_FALSE", 105),
    (LAWFUL.replace("5 ngày trong tuần", "4 ngày trong tuần"), "TRUE_FALSE", 105),
    (CONTRACT.replace("hưởng lương hằng tháng", "không hưởng lương"), "TRUE_FALSE", 13),
    (CONTRACT.replace("hưởng lương hằng tháng", "chưa từng nhận tiền lương"), "TRUE_FALSE", 13),
    (CONTRACT.replace("hưởng lương hằng tháng", "Bình hưởng lương hằng tháng"), "TRUE_FALSE", 13),
    (CONTRACT.replace("và chịu sự giám sát của cơ sở", ""), "TRUE_FALSE", 13),
    (CONTRACT.replace("vì tên gọi", "và cơ sở phải bồi thường vì tên gọi"), "TRUE_FALSE", 13),
    (COMPARE + " Nêu các trường hợp đơn phương chấm dứt.", "GENERAL_THEORY", 20),
    (COMPARE + " Hợp đồng bị hủy trong bao lâu?", "GENERAL_THEORY", 20),
    (WEEKLY, "VPPL_ELEMENTS", 105),
])
def test_defers_out_of_scope_or_underspecified_requests(sources, query, mode, number):
    assert labor_answer(query, mode, [sources[number]]) is None


@pytest.mark.parametrize("changes", [
    {"doc_type": "textbook"},
    {"doc_id": "BLLD2019_D999"},
    {"law_code": "BLDS2015"},
    {"article_number": 99},
    {"is_active": False},
    {"effective_date": "2022-01-01"},
    {"source_doc": "10/2012/QH13"},
    {"verification_status": "stale"},
])
def test_rejects_mismatched_source_metadata(sources, changes):
    article = sources[105]
    assert labor_answer(WEEKLY, "TRUE_FALSE", [article.model_copy(update=changes)]) is None


def test_rejects_missing_or_changed_controlling_text(sources):
    article = sources[105]
    assert labor_answer(WEEKLY, "TRUE_FALSE", [sources[13], sources[20]]) is None
    wrong = article.model_copy(update={"content": article.content.replace("10 giờ", "12 giờ")})
    assert labor_answer(WEEKLY, "TRUE_FALSE", [wrong]) is None
    broken = sources[20].model_copy(update={"content": sources[20].content.replace("36 tháng", "48 tháng")})
    assert labor_answer(COMPARE, "FREE_CHAT", [broken]) is None


def test_does_not_change_curated_source_metadata(sources):
    article = sources[105]
    assert article.verification_status == "curated_unverified"
    state_before = article.model_dump()
    assert labor_answer(WEEKLY, "TRUE_FALSE", [article])
    assert article.model_dump() == state_before


@pytest.mark.parametrize("suffix", [
    "31/12/2020", "2020-12-31", "29/02/2023", "30.02.2024", "01/01/2100",
])
def test_calendar_dates_without_a_prefix_are_validated(sources, suffix):
    assert labor_answer(suffix + ". " + DAILY, "TRUE_FALSE", [sources[105]]) is None


@pytest.mark.parametrize("replacement", [
    ("An làm việc", "Hồng làm việc"),
    ("của cơ sở.", "của một bên thứ ba."),
    ("ký với An", "ký với Anh"),
    ("của cơ sở.", "của Dũng."),
])
def test_contract_must_be_linked_to_the_work_and_supervisor(sources, replacement):
    assert labor_answer(CONTRACT.replace(*replacement), "TRUE_FALSE", [sources[13]]) is None


def test_unmet_notice_cannot_be_ignored_for_compliance(sources):
    query = DAILY.replace("theo ngày", "theo tuần").replace(
        "Nhận định", "Người lao động chưa nhận được thông báo. Nhận định"
    ).replace("đáp ứng giới hạn", "tuân thủ quy định về")
    assert labor_answer(query, "TRUE_FALSE", [sources[105]]) is None


@pytest.mark.parametrize(("worker", "verb", "control", "conclude"), [
    ("Lê Khánh", "hưởng lương mỗi tháng", "sự giám sát", "SAI"),
    ("H", "nhận lương hằng tháng", "sự điều hành, giám sát", "SAI"),
    ("Nguyễn Hòa", "được trả lương hàng tuần", "sự điều hành và giám sát", "ĐÚNG"),
])
def test_employment_reasons_state_the_worker_and_apply_each_fact(sources, worker, verb, control, conclude):
    assertion = "văn bản này vẫn được coi là hợp đồng lao động dù mang tên khác" if conclude == "ĐÚNG" else (
        "văn bản này không thể được coi là hợp đồng lao động vì tên gọi là thỏa thuận cộng tác"
    )
    query = (
        f"Cửa hàng ký với {worker} văn bản mang tên “thỏa thuận cộng tác”. "
        f"{worker} làm việc theo ca do cửa hàng phân công, {verb} và chịu {control} của quản lý cửa hàng. "
        f"Nhận định “{assertion}” đúng hay sai? Giải thích."
    )
    answer = labor_answer(query, "TRUE_FALSE", [sources[13]])
    assert answer and conclude in answer.splitlines()[0]
    assert f"{worker} làm việc theo ca" in answer and verb in answer and control in answer
    assert "phân ca thể hiện" in answer


@pytest.mark.parametrize("change", [
    ("do cơ sở phân công", "do công ty khác phân công"),
    ("của cơ sở.", "của cơ sở chi nhánh khác."),
    ("của cơ sở.", "của Dũng và của cơ sở."),
])
def test_employment_defers_when_supervision_or_shift_assignment_is_split(sources, change):
    assert labor_answer(CONTRACT.replace(*change), "TRUE_FALSE", [sources[13]]) is None


@pytest.mark.parametrize("work", [
    "Duy làm việc cho Công ty N, nhận lương từ Công ty N và chịu sự giám sát trực tiếp.",
    "Duy làm việc cho Công ty N, nhận lương và chịu sự giám sát của Công ty M.",
    "Duy làm việc theo lịch do Công ty M sắp xếp, nhận lương từ Công ty N và chịu sự giám sát của Công ty M.",
])
def test_actor_facts_from_another_company_do_not_classify_the_named_document(sources, work):
    query = (
        "Công ty M ký với Duy văn bản mang tên “giấy mượn máy”. "
        f"{work} Nhận định “văn bản này được coi là hợp đồng lao động” đúng hay sai? Giải thích."
    )
    assert labor_answer(query, "TRUE_FALSE", [sources[13]]) is None


@pytest.mark.parametrize(("notice", "scope", "verdict"), [
    ("Chưa người lao động nào được báo về lịch.", "tuân thủ quy định về", "SAI"),
    ("Doanh nghiệp chưa thông báo lịch cho người lao động.", "tuân thủ quy định về", "SAI"),
    ("Công ty không thông báo lịch cho người lao động.", "vi phạm quy định về", "ĐÚNG"),
    ("Chưa có nhân viên nào được thông báo về lịch.", "đáp ứng giới hạn", "ĐÚNG"),
])
def test_weekly_schedule_keeps_notice_and_numerical_limits_distinct(sources, notice, scope, verdict):
    query = (
        "Công ty áp dụng lịch làm việc bình thường theo tuần từ thứ Hai đến thứ Sáu, mỗi ngày 9 giờ. "
        f"{notice} Nhận định “lịch này {scope} thời giờ làm việc bình thường” đúng hay sai? Giải thích."
    )
    answer = labor_answer(query, "TRUE_FALSE", [sources[105]])
    assert answer and verdict in answer.splitlines()[0] and "45 giờ" in answer
    if "quy định" in scope:
        assert "chưa thông báo" in answer and "khoản 2 Điều 105" in answer
    else:
        assert "đáp ứng cả giới hạn ngày và giới hạn tuần" in answer
