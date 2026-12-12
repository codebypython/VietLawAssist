"""DUT solver prerequisites should be retrievable without an article number in the question."""
import json

import pytest

from engine.tests.test_cloud_v2_issue_context import engine, search
from engine.tests.test_cloud_v2_qppl_final_audit import exchange
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode


LIMIT = (
    "Đúng hay sai? Khi tranh chấp dân sự đã hết thời hiệu, Tòa án phải tự mình áp dụng "
    "thời hiệu kể cả khi không có bên nào yêu cầu. Giải thích theo BLDS 2015."
)
COSTS = (
    "Đúng hay sai? Người thực hiện công việc không có ủy quyền được thanh toán chi phí "
    "hợp lý kể cả khi kết quả công việc không đúng ý người có công việc."
)


@pytest.mark.parametrize(("text", "ids"), [
    (LIMIT, {"BLDS2015_D149"}),
    (COSTS, {"BLDS2015_D574", "BLDS2015_D576"}),
])
def test_inferred_rules_are_not_explicit_citations(engine, tmp_path, text, ids):
    result = search(engine, text)
    assert not any(d.exact_match for d in result.evidence)
    assert ids.issubset(result.telemetry["rubric_context_ids"])
    assert len(search(engine, text, top_k=1).evidence) == 1
    visible, stored, calls = exchange(engine[1], tmp_path / "session.db", mode="AUTO", stream=True, query=text)
    assert calls == 0
    proof = visible["telemetry"]["final_provenance"]
    assert proof["answer_source"] == "symbolic"
    assert set(proof["verified_parts"]["source_ids"]) == ids
    assert json.loads(stored["provenance_json"]) == proof
    assert all("Điều " + i.split("_D")[-1] in visible["answer"] for i in ids)


@pytest.mark.parametrize(("text", "expected"), [
    ("Di sản của bà đã được chia cho hai con. Sau khi chia mới có người thừa kế mới. "
     "Hãy tính phần mỗi người phải thanh toán và giải thích theo BLDS.", "CIVIL_INHERIT"),
    ("Giải thích quy định về người thừa kế mới sau khi di sản đã được chia theo BLDS.", "GENERAL_THEORY"),
    ("Theo BLDS, phân tích ba bộ phận của quy phạm điều chỉnh di sản đã được chia.", "QPPL_STRUCTURE"),
    ("Nhận định đúng hay sai? Khi có người thừa kế mới phải chia lại hiện vật đã nhận.", "TRUE_FALSE"),
])
def test_inheritance_restitution_requires_a_computation(text, expected):
    assert detect_archetype_mode(text).value == expected
