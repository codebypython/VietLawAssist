"""Test that each compound exam part receives law for its own question."""
import json
import os
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings


class RejectedDraftWorker:
    def __init__(self):
        self.calls = []

    async def stream_chat(self, **kwargs):
        self.calls.append(kwargs["messages"])
        yield {"type": "delta", "content": "Theo Điều 9918 BLDS 2015."}
        yield {"type": "finish", "finish_reason": "stop", "done": True}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    stage = os.environ.get("VLA_STAGE_PACKAGE")
    if not stage:
        pytest.skip("Requires the staged legal edition corpus")
    webroot = Path(stage) / "webroot"
    cfg = CloudV2Settings(
        v3_enabled=True, v3_legal_db=webroot / "civil.db",
        v3_legal_sha256=os.environ["VLA_V31_ESTATE_LEGAL_SHA256"],
        v3_academic_db=webroot / "academic.sqlite",
        v3_academic_sha256="ee35c6323fb90d652e8acfe04552df99bb7ab8cd62173e72754f261ed2d4b09b",
        v3_tokenizer_path=webroot / "VietLawAssist_Cloud_V2/runtime_data/tokenizer",
        sessions_db_path=tmp_path_factory.mktemp("exam-source").joinpath("state.sqlite"),
    )
    worker = RejectedDraftWorker()
    with TestClient(create_app(settings=cfg, llm_client=worker)) as client:
        yield client, worker


def examine(client, worker, query, day="2026-12-14"):
    worker.calls.clear()
    response = client.post("/api/v1/chat", json={"request_id": str(uuid4()), "query": query,
                                                "as_of": day, "stream": False})
    assert response.status_code == 200, response.text
    result = response.json()
    parts = result["provenance"]["exam"]["parts"]
    first_calls = [messages for messages in worker.calls if len(messages) == 2]
    packed = [json.loads(messages[1]["content"])["can_cu_truy_xuat"] for messages in first_calls]
    return parts, packed


def ids(part):
    return {int(doc.removeprefix("BLDS2015_D")) for doc in part["source_ids"]
            if doc.startswith("BLDS2015_D") and doc.removeprefix("BLDS2015_D").isdigit()}


def assert_packed_numbers(packed, numbers):
    for number in numbers:
        normalized = packed.casefold()
        assert f"blds2015_d{number}" in normalized or f"điều {number}" in normalized, packed


PROPOSITIONS = (
    "Ông Minh mất và có ngôi nhà đứng tên chung cùng vợ. Thỏa thuận ghi mỗi người sở hữu một nửa. "
    "Ông có hai con còn sống và một người con đã chết trước ông, người con này có hai con. "
    "Với mỗi nhận định, ghi đúng hay sai và giải thích.\n"
    "1) Toàn bộ ngôi nhà là di sản chỉ vì ông cùng đứng tên.\n"
    "2) Cháu gọi ông là ông nội luôn được hưởng trọn một suất trong hàng thứ nhất.\n"
    "3) Nếu có di chúc thì con chưa thành niên không được hưởng di sản khi bị bỏ tên."
)


@pytest.mark.parametrize(("index", "wanted"), [(0, {612}), (1, {651, 652}), (2, {644})])
def test_inheritance_proposition_sources_are_scoped(client, index, wanted):
    portal, worker = client
    parts, packed = examine(portal, worker, PROPOSITIONS)
    assert len(parts) == 3 and len(packed) == 3, parts
    assert wanted <= ids(parts[index]), parts[index]
    assert {612, 652, 644}.intersection(ids(parts[index])) <= wanted, parts[index]
    assert_packed_numbers(packed[index], wanted)


LEASE = (
    "Chị Hoa ủy quyền cho Nam ký hợp đồng thuê máy in giá tối đa 9 triệu đồng. "
    "Nam nhân danh Hoa giao kết hợp đồng thuê với bên cho thuê là Ngọc ở mức 7 triệu đồng. "
    "Ngọc lập thỏa thuận riêng với Cường để vận chuyển máy đến Hoa. Khi giao máy, biên bản ghi máy có lỗi. "
    "Dùng các dữ kiện này phân tích quan hệ pháp luật.\n"
    "a) Tách quan hệ ủy quyền, thuê và vận chuyển. Nêu chủ thể, khách thể, quyền và nghĩa vụ.\n"
    "b) Giải thích vai trò của Nam và cho biết ai có thể yêu cầu sửa lỗi máy theo hợp đồng thuê.\n"
    "c) Nếu Nam ký bằng tên của chính Nam và không có sự chấp thuận của Hoa, "
    "nêu dữ kiện cần kiểm tra để biết chủ thể nào chịu nghĩa vụ thanh toán."
)


@pytest.mark.parametrize(("index", "wanted"), [(0, {138, 472, 530}), (1, {139, 141, 477}), (2, {134, 142, 143})])
def test_related_contracts_get_sources_for_their_own_demands(client, index, wanted):
    portal, worker = client
    parts, packed = examine(portal, worker, LEASE)
    assert len(parts) == 3 and len(packed) == 3, parts
    assert wanted <= ids(parts[index]), parts[index]
    if index != 0:
        assert 530 not in ids(parts[index])
    assert_packed_numbers(packed[index], wanted)


@pytest.mark.parametrize("date", ["2026-12-15", "2027-01-13", "2027-12-14"])
def test_focused_inheritance_sources_follow_the_requested_day(client, date):
    portal, worker = client
    parts, packed = examine(portal, worker, PROPOSITIONS, date)
    assert len(parts) == len(packed) == 3
    assert all(part["as_of"] == date for part in parts)
    for i, numbers in enumerate(({612}, {651, 652}, {644})):
        assert numbers <= ids(parts[i])
        assert_packed_numbers(packed[i], numbers)


@pytest.mark.parametrize(("facts", "question", "expected"), [
    ("An chuyển tiền nhầm cho Bảo.", "An chuyển cho Bảo nhầm thì ai trả lại tiền?", []),
    ("Lan làm khách đi xe.", "Hợp đồng vận chuyển hành khách có các chủ thể nào?", []),
    ("Hà chuyển giao quyền sở hữu tài sản qua hợp đồng tặng cho.",
     "Hà chuyển tài sản tặng cho em có phải nhận tiền?", []),
    ("Chủ kho giao doanh nghiệp chở một lô hàng đến đại lý.",
     "Xác định các chủ thể của quan hệ vận chuyển hàng hóa.", [530]),
    ("Mai ủy quyền ký hợp đồng thuê nhà.", "Nếu Mai yêu cầu sửa chữa theo hợp đồng thuê thì sao?", [477]),
    ("Mai thuê người vận chuyển hàng hóa, không có hợp đồng thuê tài sản.",
     "Nêu quyền của bên thuê vận chuyển hàng hóa.", [530]),
    ("Giới hạn ủy quyền là năm triệu đồng. Người ký nhân danh chủ cửa hàng.",
     "Nếu ký vượt quá phạm vi đại diện thì hậu quả là gì?", [143, 141, 139]),
    ("Nhân viên không được ủy quyền nhưng đã nhân danh chủ cửa hàng.",
     "Nếu không có quyền đại diện thì quan hệ được xác lập với ai?", [142, 134]),
    ("Lan làm đại diện cho công ty mua đồ.", "Áp dụng Điều 430 BLDS 2015 khi giao kết vận chuyển hàng hóa.", []),
])
def test_part_hints_distinguish_civil_relationships(facts, question, expected):
    from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
    from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
    from VietLawAssist_Cloud_V2.rag.unified_topics import exam_part_articles
    parsed = parse_legal_query(facts + " " + question, mode=ArchetypeMode.QHPL_STRUCTURE)
    assert exam_part_articles(parsed, question) == [f"BLDS2015_D{n}" for n in expected]
