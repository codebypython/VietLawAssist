"""Delivery of complete civil analyses on latency-constrained deployments."""
import json

import pytest

from engine.tests.test_cloud_v2_issue_context import TORT, engine
from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.backend.qppl_rules import requests_qppl_application

FIND = (
    "Phân tích cấu trúc quy phạm pháp luật tại khoản 1 Điều 230 BLDS 2015 trong trường hợp "
    "người phát hiện tài sản không biết địa chỉ người bỏ quên. "
    "Tách giả định, quy định và chế tài. Nêu nghĩa vụ của cơ quan tiếp nhận."
)
LATE = (
    "Xác định giả định, quy định và hệ quả pháp lý của Điều 359 BLDS 2015. "
    "Nêu thời điểm tính rủi ro và cho biết điều này có quy định phạt tiền hành chính không."
)
SETTING = "VIETLAW_PREFER_VERIFIED_CIVIL"


@pytest.mark.parametrize("subject", ["Điều 359", "điều này", "điều luật này"])
def test_an_internal_sanction_question_is_not_an_application(subject):
    q = LATE.replace("điều này", subject)
    assert not requests_qppl_application(q)
    assert requests_qppl_application(q + " Và cho biết bên A bị xử phạt như thế nào?")


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("query,parts", [
    (FIND, ["không biết địa chỉ", "thông báo công khai", "chế tài"]),
    (LATE, ["kể từ thời điểm chậm tiếp nhận", "không quy định phạt tiền hành chính"]),
    (TORT, ["lý trí", "ý chí", "điều 584", "điều 586", "điều 585"]),
])
def test_prefer_verified_civil_answer_only_after_full_audit(engine, tmp_path, monkeypatch, query, parts, stream):
    monkeypatch.setenv(SETTING, "1")
    reply, stored, calls = exchange(engine[1], tmp_path / "answers.db", query=query, mode="AUTO", stream=stream)
    assert calls == 0
    info = reply["telemetry"]
    assert info["answer_source"] == reply["provenance"]["answer_source"] == "evidence_rule"
    assert not info["raw_llm_used"] and not info["self_repair_attempted"]
    assert info["guardrail"]["audit_target"] == "final_answer"
    assert info["guardrail"]["verified_count"] == info["guardrail"]["total_citations"] > 0
    assert all(part in reply["answer"].lower() for part in parts)
    assert stored["content"] == reply["answer"]
    assert json.loads(stored["provenance_json"]) == reply["provenance"]


@pytest.mark.parametrize("query,mode", [
    (FIND, "QPPL_STRUCTURE"),
    (TORT, "VPPL_ELEMENTS"),
    (LATE + " Cho thêm ví dụ minh họa cụ thể.", "AUTO"),
    (FIND + " Hãy so sánh với nhặt được vật vô chủ.", "AUTO"),
    (TORT + " Hãy tính số tiền bồi thường.", "AUTO"),
    (TORT + " Bên sử dụng lao động có cùng chịu trách nhiệm không?", "AUTO"),
])
def test_preference_does_not_swallow_more_tasks_or_explicit_modes(engine, tmp_path, monkeypatch, query, mode):
    monkeypatch.setenv(SETTING, "1")
    reply, _, calls = exchange(engine[1], tmp_path / "extra.db", query=query, mode=mode)
    assert calls > 0
    if mode == "AUTO":
        assert reply["telemetry"]["answer_source"] != "evidence_rule"


@pytest.mark.parametrize("query", [
    TORT.replace("đủ điều kiện", "không đủ điều kiện"),
    TORT.replace("đủ điều kiện", "chưa có điều kiện"),
    TORT.replace("có nghĩa vụ", "không có nghĩa vụ"),
    TORT.replace("anh không chằng", "anh Bình không chằng"),
    TORT.replace("rơi trực tiếp", "rơi nhưng không trực tiếp"),
    TORT.replace("Không có bất khả kháng", "Có bất khả kháng"),
    FIND + " Người nhặt được hưởng bao nhiêu tiền?",
    LATE + " Bên A có phải bồi thường không?",
])
def test_no_unqualified_rule_when_facts_or_task_are_incomplete(engine, tmp_path, query, monkeypatch):
    monkeypatch.setenv(SETTING, "1")
    reply, _, _ = exchange(engine[1], tmp_path / "facts.db", query=query, mode="AUTO")
    assert reply["telemetry"]["answer_source"] != "evidence_rule"


REWARD = "Phân tích ba bộ phận của quy phạm ở khoản 2 Điều 572 BLDS 2015."
TIE = " Đối chiếu với khoản 3 Điều 572 về hoàn thành cùng lúc."


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("extra", ["", TIE, " Nêu thêm cách chia thưởng nếu những người tham gia hoàn thành cùng lúc."])
def test_prefer_verified_reward_with_exact_support(engine, tmp_path, monkeypatch, stream, extra):
    monkeypatch.setenv(SETTING, "1")
    reply, stored, calls = exchange(engine[1], tmp_path / "reward.db", query=REWARD + extra,
                                    stream=stream, mode="AUTO")
    assert calls == 0
    assert stored["content"] == reply["answer"]
    assert reply["telemetry"]["answer_source"] == "evidence_rule"
    assert not reply["telemetry"]["raw_llm_used"]
    assert reply["telemetry"]["guardrail"]["verified_count"] == (2 if extra else 1)
    assert ("chia đều" in stored["content"]) == bool(extra)


@pytest.mark.parametrize("extra", [
    " Hãy tính phần thưởng của mỗi người nếu tiền thưởng là 6 triệu đồng.",
    " Người hứa thưởng muốn rút lại tuyên bố thì sao?",
    " Nếu cùng hợp tác làm công việc thì được thưởng thế nào?",
    " Hãy cho một ví dụ.",
    " Phân tích riêng khoản 3 Điều 572.",
    TIE + " Vậy Mai được nhận bao nhiêu?",
])
def test_reward_extra_task_kept_for_full_analysis(engine, tmp_path, monkeypatch, extra):
    monkeypatch.setenv(SETTING, "1")
    reply, _, calls = exchange(engine[1], tmp_path / "extra.db", query=REWARD + extra, mode="AUTO")
    assert reply["telemetry"]["answer_source"] != "evidence_rule"


@pytest.mark.parametrize("stream", [False, True])
def test_real_ability_to_perform_is_distinct_from_legal_capacity(engine, tmp_path, monkeypatch, stream):
    monkeypatch.setenv(SETTING, "1")
    reply, saved, calls = exchange(engine[1], tmp_path / "ability.db", query=TORT, mode="AUTO", stream=stream)
    assert calls == 0 and saved["content"] == reply["answer"]
    conduct = reply["answer"].partition("**Tính trái pháp luật**")[0]
    assert "có điều kiện thực tế" in conduct and "nghĩa vụ" in conduct
