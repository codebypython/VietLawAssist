"""A stated exception cannot also trigger the same conduct in a generated answer."""
import pytest

from engine.tests.test_cloud_v2_qppl_classroom import classroom, structured
from engine.tests.test_cloud_v2_qppl_final_audit import corpus, exchange
from VietLawAssist_Cloud_V2.backend.qppl_rules import civil_grounding_issue, inspect_qppl


RULE = classroom("Đơn vị tiếp nhận phải kiểm tra vé trước khi vào, trừ trường hợp sơ tán.")
BASE = "Đơn vị tiếp nhận phải kiểm tra vé trước khi vào, trừ trường hợp sơ tán."


@pytest.mark.parametrize("claim", [
    "Khi sơ tán, đơn vị tiếp nhận vẫn phải kiểm tra vé trước khi vào.",
    "Nếu sơ tán thì việc kiểm tra vé vẫn bắt buộc.",
    "Trong trường hợp sơ tán, quy định này vẫn áp dụng.",
    "Đơn vị vẫn phải kiểm tra vé kể cả khi sơ tán.",
    "Khi có tình huống sơ tán, việc kiểm tra vé trước khi vào vẫn bắt buộc.",
    "Khi sơ tán thì phải kiểm tra vé.",
])
@pytest.mark.parametrize("in_summary", [False, True])
def test_review_rejects_reinstating_the_excluded_obligation(claim, in_summary):
    draft = structured("Đơn vị tiếp nhận.", BASE if in_summary else BASE + " " + claim)
    if in_summary:
        draft += "\n\n**Kết luận:** " + claim
    assert civil_grounding_issue(inspect_qppl(RULE, []), draft)


@pytest.mark.parametrize("claim", [
    "Khi sơ tán, đơn vị tiếp nhận không phải kiểm tra vé.",
    "Khi sơ tán, việc kiểm tra vé không còn bắt buộc.",
    "Khi sơ tán, quy định này không áp dụng.",
    "Trừ trường hợp sơ tán, đơn vị tiếp nhận vẫn phải kiểm tra vé.",
    "Nếu không sơ tán, đơn vị tiếp nhận vẫn phải kiểm tra vé.",
    "Khi sơ tán, đơn vị vẫn phải giữ lối ra thông thoáng.",
    "Khi sơ tán thì không áp dụng. Bình thường, đơn vị vẫn phải kiểm tra vé.",
    "Khi sơ tán thì không áp dụng, còn khi vào bình thường vẫn phải kiểm tra vé.",
    "Khi sơ tán, khách được miễn kiểm tra vé. Việc di chuyển theo hướng dẫn vẫn bắt buộc.",
    "Khi sơ tán, không thể khẳng định đơn vị vẫn phải kiểm tra vé.",
])
def test_review_keeps_exceptions_negations_and_unrelated_conduct(claim):
    draft = structured("Đơn vị tiếp nhận.", BASE + " " + claim)
    assert civil_grounding_issue(inspect_qppl(RULE, []), draft) is None


def test_exception_to_a_prohibition_is_not_an_obligation():
    q = classroom("Nhân viên không được di chuyển hồ sơ, trừ khi có lệnh bàn giao.")
    rule = inspect_qppl(q, [])
    bad = structured("Nhân viên.", "Khi có lệnh bàn giao, nhân viên vẫn không được di chuyển hồ sơ.")
    good = structured("Nhân viên.", "Không được di chuyển hồ sơ, trừ khi có lệnh bàn giao.")
    assert civil_grounding_issue(rule, bad)
    assert civil_grounding_issue(rule, good) is None


@pytest.mark.parametrize("fixed", [False, True])
def test_repair_or_fallback_preserves_the_exception_in_saved_answer(corpus, tmp_path, fixed):
    bad = structured("Đơn vị tiếp nhận.", BASE + " Khi sơ tán, đơn vị vẫn phải kiểm tra vé.")
    good = structured("Đơn vị tiếp nhận.", BASE + " Khi sơ tán, việc kiểm tra vé không bắt buộc.")
    reply, saved, count = exchange(corpus, tmp_path / "scope.db", query=RULE, stream=True,
                                   replies=(bad, good if fixed else bad))
    assert count == 2
    assert reply["telemetry"]["answer_source"] == ("llm_repaired" if fixed else "evidence_rule")
    assert reply["answer"] == saved["content"]
    assert "vẫn phải kiểm tra vé" not in saved["content"]
    assert "sơ tán" in saved["content"]
