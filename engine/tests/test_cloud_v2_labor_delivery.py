"""Keep labour answers and their actual scope in the JSON and SSE replies."""
import json

import pytest

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import exchange


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("labor-proof") / "law.db")


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("query,article", [
    ("Công ty thông báo lịch làm việc bình thường theo tuần, 10 giờ mỗi ngày, 5 ngày trong tuần. "
     "Nhận định “Lịch này hợp pháp vì mỗi ngày chỉ làm việc 10 giờ” đúng hay sai? Giải thích.", 105),
    ("Doanh nghiệp ký với H văn bản mang tên “hợp đồng cộng tác”. H làm việc theo ca do doanh nghiệp "
     "phân công, nhận lương hằng tháng và chịu sự giám sát của doanh nghiệp. Nhận định “văn bản này "
     "không thể được coi là hợp đồng lao động vì tên văn bản là hợp đồng cộng tác” đúng hay sai?", 13),
    ("So sánh hợp đồng lao động xác định thời hạn và hợp đồng lao động không xác định thời hạn.", 20),
])
def test_labor_evidence_reaches_final_reply(law, tmp_path, stream, query, article):
    reply, stored, calls = exchange(law, tmp_path/"labor.db", query=query, mode="AUTO", stream=stream)
    assert calls == 0
    proof = reply["telemetry"]["final_provenance"]
    assert proof["answer_source"] == "evidence_rule"
    assert proof["verified_parts"]["source_ids"] == [f"BLLD2019_D{article}"]
    assert json.loads(stored["provenance_json"])["verified_parts"] == proof["verified_parts"]
    assert f"Điều {article}" in reply["answer"]
    if article == 105:
        assert reply["answer"].lstrip("*").startswith("SAI") and "50" in reply["answer"] and "48" in reply["answer"]
