"""Verify grounded state-structure reasoning through AUTO delivery."""

import shutil
import sqlite3

import pytest

from VietLawAssist_Cloud_V2.backend import study_concepts
from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_concept_delivery import interact


SOURCE = "TH_CH01_SEC05_STATE_FORMS"
ELECTION = "Giả sử nước Tùng Lâm có nguyên thủ do quốc hội bầu theo nhiệm kỳ. "
REQUEST = "Hãy xác định nước Tùng Lâm là nhà nước đơn nhất hay nhà nước liên bang."
AFFIRMATION = (
    "Hiến pháp của nước Tùng Lâm xác lập cả chính quyền liên bang và chính quyền bang, "
    "mỗi cấp đều có thẩm quyền riêng. "
)
FEDERAL_CASE = ELECTION + AFFIRMATION + REQUEST


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("grounded-theory") / "law.db")


@pytest.mark.parametrize(
    "query",
    [
        FEDERAL_CASE,
        ELECTION
        + "Hiến pháp nước Tùng Lâm tổ chức hai cấp chính quyền liên bang và các tiểu bang. "
        + "Thẩm quyền của mỗi cấp được phân định riêng. "
        + REQUEST,
        "Giả sử Hiến pháp quốc gia Mai Ninh phân chia thẩm quyền riêng giữa "
        "cấp liên bang và cấp bang thành viên. Đây là nhà nước liên bang hay đơn nhất?",
    ],
)
def test_auto_delivers_constitutional_application_with_verified_course(corpus, tmp_path, query):
    answer, proof, posts = interact(corpus, tmp_path, query)
    assert proof["answer_source"] == "evidence_rule" and not posts
    assert proof["verified_parts"]["textbook_ids"] == [SOURCE]
    assert answer.startswith("**Nhà nước liên bang.**")
    assert "hiến pháp" in answer.lower() and "thẩm quyền riêng" in answer.lower()
    assert "Chương 1" in answer
    if query.startswith(ELECTION):
        assert "chính thể" in answer.lower()


@pytest.mark.parametrize("amendment", ["missing", "altered"])
def test_auto_requires_the_verified_course_revision(corpus, tmp_path, amendment):
    replica = tmp_path / "law.db"
    shutil.copyfile(corpus, replica)
    with sqlite3.connect(replica) as con:
        sql = (
            "delete from textbook_chunks where chunk_id=?"
            if amendment == "missing"
            else "update textbook_chunks set content=content || ' Văn bản sửa đổi.' where chunk_id=?"
        )
        assert con.execute(sql, (SOURCE,)).rowcount == 1
    _, proof, posts = interact(replica, tmp_path, FEDERAL_CASE)
    assert proof["answer_source"] != "evidence_rule"
    assert not proof["verified_parts"].get("textbook_ids")
    assert posts and posts[0][-1]["content"] == FEDERAL_CASE


@pytest.mark.parametrize(
    "query",
    [
        ELECTION + AFFIRMATION.replace("xác lập", "không xác lập") + REQUEST,
        ELECTION + "Nếu " + AFFIRMATION + REQUEST,
        ELECTION + "Một đề xuất nêu rằng " + AFFIRMATION + REQUEST,
        ELECTION + AFFIRMATION.rstrip().removesuffix(".") + "? " + REQUEST,
        ELECTION + "‘" + AFFIRMATION.strip() + "’ " + REQUEST,
        ELECTION + AFFIRMATION.replace("quyền riêng", "quyền hành chính do trung ương ủy quyền") + REQUEST,
        ELECTION + AFFIRMATION.replace("Tùng Lâm", "An Hòa") + REQUEST,
        ELECTION + AFFIRMATION + REQUEST + " Hãy phân tích thêm chế độ chính trị.",
        ELECTION + AFFIRMATION + "Hãy xác định nguyên thủ được bầu như thế nào.",
        ELECTION + AFFIRMATION + "Các bang chỉ là các đơn vị hành chính. " + REQUEST,
        ELECTION + "Nước Tùng Lâm tổ chức hai cấp chính quyền liên bang và bang. "
        + "Mỗi cấp có thẩm quyền riêng. " + REQUEST,
    ],
)
def test_grounded_matcher_leaves_incomplete_conflicting_or_different_requests_to_analysis(query):
    assert study_concepts.grounded_theory_answer(query, "GENERAL_THEORY") is None


def test_auto_preserves_the_reverse_inference_request(corpus, tmp_path):
    query = AFFIRMATION + "Có thể suy ra từ cấu trúc liên bang rằng nguyên thủ do cử tri bầu hay không?"
    _, proof, posts = interact(corpus, tmp_path, query)
    assert proof["answer_source"] != "evidence_rule"
    assert posts and posts[0][-1]["content"] == query
