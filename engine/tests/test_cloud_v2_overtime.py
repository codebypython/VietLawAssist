"""Check overtime categories, thresholds and evidence in the final reply."""
import pytest

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.backend.labor_propositions import labor_answer
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("pay") / "law.db")


BASE = "Tiền lương thực trả theo công việc đang làm là 60.000 đồng mỗi giờ. "
WORK = "Người lao động làm thêm ban ngày 1,5 giờ vào ngày nghỉ hằng tuần và 3 giờ vào ngày thường. "
TASK = "Tính tổng tiền lương làm thêm tối thiểu."


@pytest.mark.parametrize("basis,work,task,amounts", [
    (BASE, WORK, TASK, ["180.000", "270.000", "450.000", "200%", "150%"]),
    (BASE.replace("60.000", "35200"), "H làm thêm ban ngày 2 giờ ngày thường. ",
     TASK, ["150%", "105.600"]),
    ("Áp dụng pháp luật Việt Nam tại ngày 03/04/2025. Tiền lương thực trả theo công việc đang làm dùng làm căn cứ là 75.000 đồng/giờ. ",
     "Trang làm thêm ban ngày 1 giờ vào ngày làm việc bình thường và 3 giờ vào ngày nghỉ hàng tuần. ",
     "Giải thích cách tính và xác định tổng tiền lương làm thêm tối thiểu cho 4 giờ này.",
     ["112.500", "450.000", "562.500"]),
    (BASE, "M làm thêm ban ngày 2 giờ vào ngày nghỉ hằng tuần. ", TASK, ["200%", "240.000"]),
])
@pytest.mark.parametrize("stream", [True, False])
def test_overtime_in_app(law, tmp_path, basis, work, task, amounts, stream):
    reply, _, calls = exchange(law, tmp_path / "pay.db", query=basis + work + task, mode="AUTO", stream=stream)
    assert not calls
    proof = reply["telemetry"]["final_provenance"]
    assert proof["answer_source"] == "evidence_rule"
    assert proof["verified_parts"]["source_ids"] == ["BLLD2019_D98"]
    assert "khoản 1 điều 98" in reply["answer"].lower()
    assert all(value in reply["answer"] for value in amounts)


@pytest.mark.parametrize("old,new", [
    ("ban ngày", "ban đêm"), ("ban ngày", ""), ("ngày thường", "ngày nghỉ lễ"),
    ("ngày thường", "chủ nhật"), ("3 giờ", "không làm 3 giờ"), ("3 giờ", "30 giờ"),
    ("1,5 giờ", "1 giờ 5 phút"), ("60.000", "60.00"), ("60.000", "-60000"),
    ("60.000", "khoảng 60.000"), ("làm thêm ban ngày", "làm việc bình thường ban ngày"),
    ("tối thiểu.", "tối thiểu cho 5 giờ."), ("tối thiểu.", "tối thiểu. Có phải đóng bảo hiểm?"),
    ("mỗi giờ", "mỗi tháng"), ("mỗi giờ", "mỗi giờ, riêng cuối tuần là 80.000 đồng"),
    ("Tiền", "Ngày 31/12/2020. Tiền"), ("Tiền", "Theo Điều 97 BLLĐ 2012, tiền"),
])
def test_defer_incomplete_or_different_pay_bases(law, old, new):
    with CorpusStore(law) as db:
        doc = db.get_doc_by_id("BLLD2019_D98")
    assert labor_answer((BASE + WORK + TASK).replace(old, new), "GENERAL_THEORY", [doc]) is None


def test_no_calculation_with_mismatched_rates(law):
    with CorpusStore(law) as db:
        doc = db.get_doc_by_id("BLLD2019_D98")
    q = BASE + WORK + TASK
    assert labor_answer(q, "FREE_CHAT", [doc])
    assert not labor_answer(q, "FREE_CHAT", [])
    assert not labor_answer(q, "FREE_CHAT", [doc.model_copy(update={"content":doc.content.replace("150%", "125%")})])
