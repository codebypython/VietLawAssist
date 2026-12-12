"""Citation correctness alone must not validate a reversed civil entitlement."""
import pytest

from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


QUERY = (
    "Phân tích giả định, quy định và chế tài theo khoản 2 Điều 572 BLDS 2015. "
    "Đối chiếu thêm với khoản 3 Điều 572 về hoàn thành cùng lúc."
)
BASE = """**Giả định**

Nhiều người thực hiện độc lập công việc được hứa thưởng.

**Quy định**

Người hoàn thành đầu tiên có quyền nhận thưởng.

**Chế tài**

Khoản 2 không đặt ra chế tài trực tiếp.

**Căn cứ** Khoản 2 Điều 572 BLDS 2015.

**Đối chiếu**

Khoản 3 Điều 572 BLDS 2015. Nếu cùng lúc hoàn thành thì những người ấy được chia đều phần thưởng."""


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("entitlement") / "source.db"
    build_vietlaw_db(path)
    return path


@pytest.mark.parametrize(("old", "new"), [
    ("Người hoàn thành đầu tiên có quyền nhận thưởng.", "Ai hoàn thành cũng được nhận thưởng như nhau."),
    ("Người hoàn thành đầu tiên có quyền nhận thưởng.", "Người làm xong sau cùng có quyền hưởng thưởng."),
    ("Khoản 2 không đặt ra chế tài trực tiếp.", "Việc mất thưởng là hình phạt đối với người hoàn thành muộn."),
    ("được chia đều phần thưởng", "chia theo công sức từng người"),
    ("được chia đều phần thưởng", "không được chia đều phần thưởng"),
    ("Người hoàn thành đầu tiên có quyền nhận thưởng.", "Người hoàn thành đầu tiên không có quyền nhận thưởng."),
    ("Khoản 2 không đặt ra chế tài trực tiếp.", "Người không nhận thưởng bị áp dụng chế tài."),
])
def test_reverse_promise_cannot_survive_correct_citation(corpus, tmp_path, old, new):
    response, _, _ = exchange(corpus, tmp_path / "chat.db", mode="AUTO", query=QUERY, stream=True,
                              replies=(BASE.replace(old, new),))
    assert response["telemetry"]["answer_source"] == "evidence_rule"
    text = response["answer"]
    assert new not in text
    assert "hoàn thành đầu tiên được nhận thưởng" in text and "chia đều" in text


def test_missing_requested_comparison_can_be_repaired(corpus, tmp_path):
    result, _, count = exchange(corpus, tmp_path / "chat.db", mode="AUTO", query=QUERY,
                                replies=(BASE.split("**Đối chiếu**")[0], BASE))
    assert count == 2
    assert result["telemetry"]["answer_source"] == "llm_repaired"
    assert result["answer"] == BASE


@pytest.mark.parametrize("draft", [
    BASE,
    BASE.replace("Người hoàn thành đầu tiên có quyền nhận thưởng.",
                 "Ai hoàn thành trước tiên thì được hưởng thưởng.").replace(
                     "Khoản 2 không đặt ra chế tài trực tiếp.",
                     "Đây là quyền, không phải một chế tài.").replace(
                         "được chia đều phần thưởng", "nhận phần thưởng bằng nhau"),
])
def test_supported_paraphrases_remain_unchanged(corpus, tmp_path, draft):
    result, _, count = exchange(corpus, tmp_path / "chat.db", mode="AUTO", query=QUERY, replies=(draft,))
    assert count == 1 and result["answer"] == draft
    assert result["telemetry"]["answer_source"] == "llm"
