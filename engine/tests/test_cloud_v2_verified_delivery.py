"""Audited single-clause analysis and use of false documents, from AUTO to stored turn."""
import json

import pytest

from engine.tests.test_cloud_v2_issue_context import engine, search
from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.backend.vppl_analysis import inspect_vppl


RULE = "Tách giả định, quy định, chế tài của khoản 1 Điều 35 Bộ luật Lao động 2019."
USE = (
    "Ngày 20/05/2024, H là người thành niên đủ năng lực trách nhiệm hình sự, biết rõ giấy xác nhận "
    "của tổ chức là giả. H vẫn xuất trình giấy này để được hưởng trợ cấp trái pháp luật. "
    "Đề xác định việc sử dụng giấy tờ giả để thực hiện hành vi trái pháp luật, không có tình tiết "
    "định khung tăng nặng và không có thiệt hại vật chất. Phân tích cấu thành vi phạm pháp luật và "
    "xác định loại vi phạm theo khoản 1 Điều 341 BLHS 2015 sửa đổi năm 2017."
)


@pytest.mark.parametrize(("question", "source", "terms"), [
    (RULE, "BLLD2019_D35", ("Giả định", "Quy định", "Chế tài", "công việc đặc thù", "45 ngày")),
    (USE, "BLHS2015_D341", ("Phần 1", "Phần 2", "Phần 3", "Lý trí", "Ý chí", "hành động",
        "20/05/2024", "trật tự quản lý hành chính", "cố ý trực tiếp", "không đòi hỏi", "mục đích")),
])
def test_verified_rule_matches_sse_and_storage(engine, tmp_path, question, source, terms):
    visible, stored, requests = exchange(engine[1], tmp_path / "s.db", mode="AUTO", query=question, stream=True)
    assert not requests
    assert all(word.casefold() in visible["answer"].casefold() for word in terms)
    proof = visible["telemetry"]["final_provenance"]
    assert proof["answer_source"] == "evidence_rule"
    assert source in proof["verified_parts"]["source_ids"]
    assert visible["telemetry"]["guardrail"]["audit_target"] == "final_answer"
    assert json.loads(stored["provenance_json"]) == proof
    assert "đã được hưởng" not in visible["answer"]


@pytest.mark.parametrize(("pattern", "replacement"), [
    ("biết rõ", "không biết rõ"),
    ("vẫn xuất trình", "chưa xuất trình"),
    ("đủ năng lực", "không đủ năng lực"),
    ("thành niên", "chưa thành niên"),
    ("20/05/2024", "20/05/2016"),
    ("không có tình tiết", "có tình tiết"),
    ("để được hưởng trợ cấp trái pháp luật", "nhưng chưa rõ mục đích"),
])
def test_no_silent_substitution_for_absent_or_conflicting_facts(engine, pattern, replacement):
    q = USE.replace(pattern, replacement)
    result = inspect_vppl(q, search(engine, q).evidence)
    assert result is None or not result.answer


def test_extra_application_question_needs_individual_analysis(engine, tmp_path):
    query = RULE + " Ngoài ra, tính số ngày báo trước cho anh An trong trường hợp đặc thù."
    _, _, calls = exchange(engine[1], tmp_path / "s.db", query=query, mode="AUTO")
    assert calls
