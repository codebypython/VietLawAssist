"""Single-clause permissions are grounded in the text, extra questions stay contextual."""
import json

import pytest

from engine.tests.cloud_corpus_fixture import build_pinned_corpus
from engine.tests.test_cloud_v2_qppl_final_audit import exchange

QUESTION = "Hãy phân tích khoản 1 Điều 657 BLDS 2015 theo ba bộ phận của quy phạm pháp luật. "
ROLES = "Nêu điều kiện để người quản lý di sản kiêm nhiệm vai trò của người phân chia di sản."


@pytest.fixture(scope="module")
def law(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("roles")/"law.db")


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("more", ["", ROLES, "Làm rõ ranh giới giữa người quản lý và người phân chia di sản."])
def test_pure_permission_is_resolved_without_a_draft(law, tmp_path, more, stream):
    reply, saved, calls = exchange(law, tmp_path / "store.db", query=QUESTION + more, mode="AUTO", stream=stream)
    assert calls == 0
    assert all(phrase in reply["answer"] for phrase in (
        "Giả định", "Quy định", "Chế tài", "thỏa thuận", "chỉ định", "tùy nghi", "Khoản 1 Điều 657"
    ))
    parts = reply["telemetry"]["final_provenance"]["verified_parts"]
    assert parts == json.loads(saved["provenance_json"])["verified_parts"]
    assert parts["source_ids"] == ["BLDS2015_D657"]


@pytest.mark.parametrize("extra", [
    "Nếu An được giao trông nhà có nghiễm nhiên là người quản lý không?",
    "Bà Hà được hưởng bao nhiêu khi di sản là nhà đất?",
    "Nêu thêm thù lao và quyền từ chối.",
    "Người quản lý giải quyết tranh chấp với người thừa kế như thế nào?",
    "Tính nghĩa vụ thanh toán.",
    "Nêu điều kiện để được hưởng di sản.",
    "Tại sao không có chế tài trực tiếp?",
])
def test_do_not_drop_additional_issues(law, tmp_path, extra):
    reply, _, calls = exchange(law, tmp_path / "store.db", query=QUESTION + extra, mode="AUTO", stream=True)
    assert calls > 0
