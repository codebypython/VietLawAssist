"""Verify Article 149(2) reasoning independently of the correct first-line verdict."""
import pytest

from engine.tests.test_v3_chat import body, db, server
from engine.tests.test_v3_limitation_034 import CORRECT, QUESTION
from VietLawAssist_Cloud_V2.backend.tf_verifier import limitation_explanation_issue


INCORRECT = (
    "Trường hợp chỉ một bên yêu cầu, Tòa án vẫn phải chờ bên còn lại đồng ý.",
    "Yêu cầu đơn phương chưa đủ vì phía bên kia còn phải đồng ý.",
    "Hồ sơ yêu cầu áp dụng thời hiệu phải có chữ ký của cả hai bên.",
    "Khi không còn thời hiệu khởi kiện, cả hai bên đều phải cùng yêu cầu thì Tòa án mới áp dụng.",
    "Điều kiện áp dụng thời hiệu là\ncả hai bên đều phải\ncùng yêu cầu.",
    "Cả hai bên phải, theo quy định này, cùng yêu cầu.",
    "Quan niệm không cần sự đồng thuận của cả hai bên là không đúng.",
    "Chỉ người được hưởng lợi mới có quyền yêu cầu áp dụng thời hiệu.",
    "Một bên chỉ có quyền yêu cầu nếu bên đó được hưởng lợi từ việc áp dụng thời hiệu.",
    "Một bên còn có thể đưa yêu cầu lần đầu tại phiên tòa phúc thẩm.",
    "Sau khi Tòa án cấp sơ thẩm đã ra bản án, đương sự vẫn được yêu cầu áp dụng thời hiệu lần đầu.",
    "Yêu cầu lần đầu ở phúc thẩm vẫn hợp lệ.",
    "Đương sự được quyền yêu cầu lần đầu sau khi sơ thẩm tuyên án.",
    "Trong trường hợp này Tòa án sẽ tự động áp dụng thời hiệu nếu các bên không yêu cầu.",
    "Nếu không ai yêu cầu thì Tòa án vẫn tự mình áp dụng thời hiệu.",
)
CORRECT_ELABORATIONS = (
    "Tòa án không phải chờ đến khi cả hai bên phải cùng yêu cầu.",
    "Sai ở chỗ coi điều kiện là cả hai bên phải cùng yêu cầu trước khi sơ thẩm tuyên án.",
    "Hai bên cần có sự đồng thuận của hai bên để chốt thỏa thuận hòa giải.",
    "Không cần chờ bên kia đồng ý thì một bên mới được yêu cầu.",
    "Yêu cầu lần đầu ở phúc thẩm đã quá muộn.",
    "Đương sự không được yêu cầu áp dụng thời hiệu lần đầu tại cấp phúc thẩm.",
    "Ví dụ nếu đương sự yêu cầu lần đầu tại phúc thẩm thì đã quá hạn.",
    "Phúc thẩm vẫn có thể xem xét yêu cầu đã được nêu đúng hạn tại cấp sơ thẩm.",
    "Người được hưởng lợi có quyền từ chối áp dụng thời hiệu, trừ ngoại lệ luật định.",
    "Không thể nói rằng chỉ người được hưởng lợi mới có quyền yêu cầu áp dụng thời hiệu.",
    "Nhận định “Tòa án sẽ tự động áp dụng thời hiệu nếu các bên không yêu cầu” là sai.",
    "Nếu không ai yêu cầu, Tòa án không được tự mình áp dụng thời hiệu.",
    "Chữ ký của cả hai bên trong biên bản hòa giải thể hiện sự tự nguyện của họ.",
    "Yêu cầu của cả hai bên đều được xem xét nếu gửi đúng hạn.",
    "Tòa không thể tự áp dụng, nhưng người được hưởng lợi có quyền từ chối theo luật.",
)


@pytest.mark.parametrize("extra", INCORRECT)
def test_correct_first_line_does_not_mask_false_condition(extra):
    issue = limitation_explanation_issue(CORRECT + "\n\n" + extra)
    assert issue and "149" in issue


@pytest.mark.parametrize("extra", CORRECT_ELABORATIONS)
def test_keep_rejections_and_unrelated_agreements(extra):
    assert limitation_explanation_issue(CORRECT + "\n\n" + extra) is None


@pytest.mark.parametrize("extra", [INCORRECT[0], INCORRECT[4], INCORRECT[9], INCORRECT[-1]])
@pytest.mark.parametrize("recover", [False, True])
def test_portal_repairs_once_and_withholds_contradictions(server, extra, recover):
    client, worker = server
    bad = CORRECT + "\n\n" + extra
    worker.drafts = [bad, CORRECT if recover else bad]
    response = client.post("/api/v1/chat", json=body(QUESTION, as_of="2026-12-14"))
    assert response.status_code == 200
    result = response.json()
    assert len(worker.calls) == 2
    assert result["telemetry"]["answer_source"] == ("llm_repaired" if recover else "symbolic")
    assert extra not in result["answer"]
    assert "Điều 149" in result["answer"] and "sơ thẩm" in result["answer"]


@pytest.mark.parametrize(("sentence", "contradiction"), [
    ("Tòa án phải chờ tới khi cả hai bên cùng yêu cầu.", True),
    ("Kể cả khi không ai yêu cầu, Tòa án vẫn tự áp dụng thời hiệu.", True),
    ("Đương sự có thể yêu cầu áp dụng thời hiệu lần đầu tại phiên phúc thẩm.", True),
    ("Tòa án không được phép tự động áp dụng thời hiệu nếu không ai yêu cầu.", False),
    ("Không bắt buộc cả hai bên phải cùng yêu cầu.", False),
    ("Khi một bên đã yêu cầu đúng hạn, không cần cả hai bên đều phải đồng ý.", False),
    ("Giải thích rằng hai bên phải cùng yêu cầu là không phù hợp.", False),
    ("Tòa án không được tự áp dụng thời hiệu nếu không có bên nào yêu cầu.", False),
    ("Nếu hai bên không cùng yêu cầu thì một bên vẫn có thể tự yêu cầu.", False),
    ("Không thể nói rằng khi không ai yêu cầu, Tòa án vẫn phải chờ cả hai bên đồng ý.", False),
    ("Không được yêu cầu lần đầu tại cấp phúc thẩm, nhưng hai bên phải cùng yêu cầu ở sơ thẩm.", True),
])
def test_article_149_scope_of_denials(sentence, contradiction):
    assert bool(limitation_explanation_issue(sentence)) is contradiction
