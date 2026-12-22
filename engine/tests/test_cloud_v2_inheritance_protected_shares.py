"""Mixed obligations and contingent heirs in a single, separately owned estate."""
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


class NeverPost:
    async def stream_chat(self, **kwargs):
        raise AssertionError("Allocation must be calculated or missing facts identified")
        yield


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    directory = tmp_path_factory.mktemp("priority")
    corpus = directory/"civil.db"
    build_vietlaw_db(corpus)
    settings = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=directory/"sessions.db",
                               load_neural_models=False)
    with TestClient(create_app(settings=settings, llm_client=NeverPost())) as instance:
        yield instance


def ask(client, q):
    result = client.post("/api/v1/chat", json={"query": q, "archetype_mode": "AUTO", "stream": False})
    assert result.status_code == 200
    return result.json()


def checked(client, query):
    result = ask(client, query)
    assert result["telemetry"]["answer_source"] == "symbolic", result["answer"]
    anchor = result["symbolic_anchor"]
    assert len(anchor["arithmetic_steps"]) == 5
    assert anchor["estate_conservation"]["passed"]
    assert "| " in result["answer"]
    return result["answer"], anchor


LIMITED = ("Di sản riêng của ông Vĩnh tại lúc mất năm 2022 chỉ có 410 triệu đồng. "
           "Ông có di chúc hợp pháp dành 50 triệu đồng thờ cúng và 360 triệu cho bạn Đào. "
           "Chi phí mai táng hợp lý 20 triệu, khoản nợ đến hạn là 480 triệu. "
           "Không có tài sản hay nghĩa vụ khác. Tính nợ còn thiếu và phần thừa kế của mỗi người.")
UNBORN = ("Chị Cẩm mất năm 2022, không để lại di chúc. Di sản riêng là 745 triệu đồng, "
          "chi phí mai táng hợp lý 25 triệu đồng. Không có nợ hoặc chi phí khác. "
          "Cha mẹ đều đã chết. Những người thuộc hàng thừa kế thứ nhất là chồng Minh, "
          "con trai Lộc và một thai nhi đã thành thai trước khi Cẩm mất. "
          "Hãy chia di sản khi thai nhi chưa sinh, tính trường hợp sinh ra còn sống "
          "và trường hợp chết trước khi sinh.")


@pytest.mark.parametrize(("debt", "short"), [(480, 90), (390, 0), (600, 210)])
def test_no_distribution_distinguishes_insolvency_from_exact_payment(client, debt, short):
    text, anchor = checked(client, LIMITED.replace("480 triệu", f"{debt} triệu"))
    ledger = anchor["settlement"]
    assert [(row["priority"], row["paid_vnd"]) for row in ledger] == [(1, 20_000_000), (8, 390_000_000)]
    assert ledger[-1]["unpaid_vnd"] == short * 1_000_000
    assert "Điều 658" in text and "Điều 615" in text and "thỏa thuận khác" in text
    assert ("khoản 2 Điều 645" in text) == bool(short)
    assert "Đào" in text and "thờ cúng" in text
    assert not any(row["amount_vnd"] for row in anchor["structured_table"])
    assert f"{short * 1_000_000:,} đồng" in text


def test_tax_and_multiple_unsecured_claims_use_priority_groups(client):
    q = LIMITED.replace("khoản nợ đến hạn là 480 triệu",
                        "nợ riêng 220 triệu, thuế phải nộp 50 triệu và khoản nợ 250 triệu")
    _, anchor = checked(client, q)
    ledger = anchor["settlement"]
    assert [(p["priority"], p["paid_vnd"], p["unpaid_vnd"]) for p in ledger] == [
        (1, 20_000_000, 0), (7, 50_000_000, 0), (8, 340_000_000, 130_000_000)
    ]


def test_funeral_cost_can_exhaust_estate_before_creditors(client):
    _, anchor = checked(client, LIMITED.replace("410 triệu", "15 triệu"))
    assert [(p["paid_vnd"], p["unpaid_vnd"]) for p in anchor["settlement"]] == [
        (15_000_000, 5_000_000), (0, 480_000_000)
    ]


@pytest.mark.parametrize("alt", [
    LIMITED.replace("480 triệu", "80 triệu"),
    LIMITED.replace("Di sản riêng", "Di sản ròng"),
    LIMITED.replace("khoản nợ đến hạn", "khoản nợ của anh Tùng"),
    LIMITED.replace("410 triệu đồng", "410 triệu đồng hoặc 500 triệu đồng"),
    LIMITED.replace("480 triệu", "480 triệu và khoản phải trả chưa rõ số tiền"),
    LIMITED.replace("khoản nợ", "khoản nợ chung của hai vợ chồng"),
    LIMITED.replace("khoản nợ đến hạn là 480 triệu", "khoản nợ 100 triệu hoặc 480 triệu"),
    LIMITED.replace("410 triệu đồng", "410 triệu đồng và một thửa đất chưa định giá"),
    LIMITED.replace("480 triệu", "480 triệu, đã trả một phần"),
])
def test_no_false_shortfall(client, alt):
    result = ask(client, alt)
    assert not (result.get("symbolic_anchor") or {}).get("settlement")


@pytest.mark.parametrize(("gross", "per", "other"), [(745, 240, 360), (805, 260, 390)])
def test_reserve_and_allocate_only_after_contingency(client, gross, per, other):
    answer, anchor = checked(client, UNBORN.replace("745 triệu", f"{gross} triệu"))
    assert anchor["status"] == "CONDITIONAL"
    assert anchor["reserve_vnd"] == per * 1_000_000
    assert {r["heir_name"]: r["amount_vnd"] for r in anchor["structured_table"]} == {
        "Minh": per * 1_000_000, "Lộc": per * 1_000_000, "Phần dành lại": per * 1_000_000
    }
    assert {r["heir_name"]: r["amount_vnd"] for r in anchor["if_not_live_born"]} == {
        "Minh": other * 1_000_000, "Lộc": other * 1_000_000
    }
    for term in ["Điều 613", "Điều 650", "Điều 651", "Điều 658", "Điều 660",
                 "còn sống", "chết trước khi sinh", f"{other * 1_000_000:,} đồng"]:
        assert term in answer


@pytest.mark.parametrize("query", [
    UNBORN.replace("đã thành thai trước khi Cẩm mất", "chưa rõ thời điểm thành thai"),
    UNBORN.replace("một thai nhi", "hai thai nhi"),
    UNBORN.replace("Không có nợ", "Có khoản nợ chưa biết số tiền"),
    UNBORN.replace("là chồng Minh", "là chồng Minh, mẹ Dung"),
    UNBORN.replace("không để lại di chúc", "có di chúc để lại tài sản cho Minh"),
    UNBORN.replace("mất năm 2022", "mất năm 2014"),
    UNBORN.replace("Di sản riêng", "Tài sản chung"),
])
def test_reservation_needs_unambiguous_roster_and_scope(client, query):
    result = ask(client, query)
    assert result["telemetry"]["answer_source"] == "clarification"
    assert not (result.get("symbolic_anchor") or {}).get("reserve_vnd")


@pytest.mark.parametrize("change", [
    ("410 triệu đồng", "410 triệu đồng và căn hộ chưa bán"),
    ("khoản nợ đến hạn là 480 triệu", "khoản nợ đến hạn là 480 triệu và nợ thuế chưa rõ"),
    ("khoản nợ đến hạn là 480 triệu", "khoản nợ đến hạn là 480 triệu, khoản vay chưa xác minh"),
    ("khoản nợ đến hạn là 480 triệu", "khoản nợ đến hạn là 480 triệu và phải cấp dưỡng hàng tháng"),
    ("khoản nợ đến hạn là 480 triệu", "khoản nợ đến hạn là 480 triệu do người khác đứng tên"),
    ("khoản nợ đến hạn là 480 triệu", "khoản nợ đến hạn là 480 triệu đã được trả hết"),
    ("khoản nợ đến hạn là 480 triệu", "khoản nợ đến hạn là 480 triệu có tài sản bảo đảm"),
])
def test_do_not_certify_an_incomplete_ledger(client, change):
    result = ask(client, LIMITED.replace(*change))
    assert result["telemetry"]["answer_source"] == "clarification"
    assert not result["symbolic_anchor"]


def test_cloud_arithmetic_does_not_require_a_second_source_tree(monkeypatch):
    import sys
    from VietLawAssist_Cloud_V2.symbolic.estate_priorities import check_total

    monkeypatch.setitem(sys.modules, "engine.app.services.ast_sandbox", None)
    check_total(9007199254740997, [9007199254740991, 6])
    with pytest.raises(ValueError):
        check_total(9007199254740997, [9007199254740991, 5])


def test_explicit_reservation_does_not_ignore_unknown_parent_or_will(client):
    for query in (UNBORN.replace("Cha mẹ đều đã chết", "Mẹ của Cẩm còn sống"),
                  UNBORN.replace("không để lại di chúc", "di chúc vô hiệu một phần")):
        assert ask(client, query)["telemetry"]["answer_source"] == "clarification"


@pytest.mark.parametrize("cash", [390, 480])
def test_zero_net_never_implies_a_computed_share(client, cash):
    text, anchor = checked(client, LIMITED.replace("480 triệu", f"{cash} triệu"))
    statutory_step = anchor["arithmetic_steps"][1]
    assert "không xác định suất" in statutory_step.casefold()
    assert "suất thừa kế theo pháp luật của mỗi người" not in text
    assert "không còn" in statutory_step.casefold()
    assert anchor["estate_conservation"]["net_estate_vnd"] == 0
    assert anchor["unpaid_vnd"] == (cash - 390) * 1_000_000
