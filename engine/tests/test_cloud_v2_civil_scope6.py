"""Exercise the scope of the AUTO civil shortcut through the chat endpoint."""
import pytest

from engine.tests.test_cloud_v2_issue_context import engine
from engine.tests.test_cloud_v2_qppl_final_audit import exchange

TORT = (
    "Anh Kha 41 tuổi, có đầy đủ năng lực. Khi thay biển hiệu, anh không lắp chốt giữ thanh nhôm "
    "dù có nghĩa vụ và đủ điều kiện làm. Anh không thấy trước hậu quả dù phải thấy trước "
    "và có thể thấy trước. Thanh nhôm rơi trực tiếp làm hư hỏng tài sản của người khác, thiệt hại "
    "thực tế đã xác định. Không có bất khả kháng hoặc lỗi của bên bị thiệt hại. "
    "Phân tích cấu thành vi phạm pháp luật và xác định loại vi phạm."
)
FIND = (
    "Phân tích cấu trúc quy phạm pháp luật tại khoản 1 Điều 230 BLDS 2015. "
    "Tách giả định, quy định và chế tài đối với người phát hiện. "
)
DELAY = (
    "Xác định giả định, quy định và hệ quả pháp lý của Điều 359 BLDS 2015. "
    "Nêu thời điểm phát sinh rủi ro và điều kiện bồi thường."
)


def post(engine, tmp_path, monkeypatch, query, stream):
    monkeypatch.setenv("VIETLAW_PREFER_VERIFIED_CIVIL", "1")
    visible, _, calls = exchange(
        engine[1], tmp_path / "civil-scope.db", query=query, mode="AUTO", stream=stream,
    )
    return visible["telemetry"]["answer_source"], visible["answer"], calls


@pytest.mark.parametrize(("query", "stream"), [
    (TORT.replace("Anh Kha 41 tuổi, có đầy đủ năng lực.", "Người làm chứng 41 tuổi, có đầy đủ năng lực.")
         .replace("anh không lắp", "người thợ không lắp")
         .replace("Anh không thấy", "Người thợ không thấy"), False),
    (TORT.replace("Anh không thấy trước", "Người làm chứng không thấy trước"), True),
    (TORT.replace("Anh không thấy trước", "Người làm chứng khai không thấy trước"), False),
    (TORT.replace("Anh Kha 41 tuổi, có đầy đủ năng lực. Khi thay biển hiệu, anh không lắp",
                  "Khi thay biển hiệu, anh Kha 41 tuổi, có đầy đủ năng lực, người thợ không lắp"), False),
    (TORT.replace("có đầy đủ năng lực.", "đứng trên giàn giáo. Người làm chứng có đầy đủ năng lực."), False),
    (FIND + "Người phát hiện nhớ chính xác nơi ở của người bỏ quên, "
            "còn cơ quan tiếp nhận không biết địa chỉ của người bỏ quên.", True),
    (FIND + "Người phát hiện nhớ số nhà của người bỏ quên nhưng không biết địa chỉ trụ sở công an xã.", False),
    (DELAY + " Người bán đề nghị nhận hàng sớm một tuần, người mua từ chối nhận trước hạn. "
             "Người mua đã gánh rủi ro chưa?", True),
    (DELAY + " Giao dịch được thực hiện xong vào năm 2016. Người mua gánh rủi ro từ mốc nào?", False),
    (DELAY + " Ngày 18/05/2016 là mốc áp dụng của hồ sơ.", False),
])
def test_unbound_facts_or_additional_tasks_go_through_draft(engine, tmp_path, monkeypatch, query, stream):
    source, _, calls = post(engine, tmp_path, monkeypatch, query, stream)
    assert calls > 0
    assert source != "evidence_rule"


@pytest.mark.parametrize(("query", "expected"), [
    (TORT, "tự chịu trách nhiệm bồi thường"),
    (TORT.replace("anh không lắp", "anh Kha không lắp").replace("Anh không thấy", "Anh Kha không thấy"),
     "Lỗi** Chủ thể có lỗi vô ý do cẩu thả"),
    (FIND + "Người phát hiện không biết địa chỉ của người bỏ quên.", "thông báo hoặc giao nộp"),
    (FIND + "Người phát hiện biết địa chỉ của người bỏ quên.", "thông báo hoặc trả lại tài sản"),
    (DELAY, "kể từ thời điểm chậm tiếp nhận"),
])
def test_matching_subject_and_abstract_structure_keep_shortcut(engine, tmp_path, monkeypatch, query, expected):
    source, answer, calls = post(engine, tmp_path, monkeypatch, query, False)
    assert calls == 0
    assert source == "evidence_rule"
    assert expected in answer


@pytest.mark.parametrize(("query", "expected"), [
    (
        "Tách cấu trúc quy phạm trong trường hợp người nhặt được tài sản bị bỏ quên "
        "chưa rõ địa chỉ của người bỏ quên, theo quy định tại khoản 1 Điều 230 BLDS 2015. "
        "Nêu giả định, quy định, chế tài và nghĩa vụ của cơ quan tiếp nhận.",
        "thông báo hoặc giao nộp",
    ),
    (
        TORT.replace("Anh Kha 41 tuổi, có đầy đủ năng lực. Khi thay biển hiệu, anh không lắp",
                     "Khi thay biển hiệu, anh Kha 41 tuổi, đầy đủ năng lực, không lắp")
            .replace("Anh không thấy trước", "Anh cho biết không thấy trước"),
        "Theo lời trình bày",
    ),
])
def test_equivalent_facts_keep_the_verified_answer(engine, tmp_path, monkeypatch, query, expected):
    source, answer, calls = post(engine, tmp_path, monkeypatch, query, True)
    assert calls == 0
    assert source == "evidence_rule"
    assert expected in answer
