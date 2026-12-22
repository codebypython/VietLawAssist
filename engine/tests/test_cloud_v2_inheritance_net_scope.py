"""Preserve stated cash net estates and scope awards to the first opening."""
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


BEGIN = "Ông Vinh qua đời, không lập di chúc. Vợ là Oanh. "
ROSTER = "Con gái Lam. "
DEAD_BRANCH = "Con gái Lam (Lam có một con là Thư). Lam qua đời sau ông Vinh. "
NO_WILL_ASK = "Chia di sản."
NET = "Di sản ròng đã xác định là 812 triệu đồng. "


class NotExpected:
    async def stream_chat(self, **kwargs):
        raise AssertionError("The fixture must use the deterministic route or ask for facts")
        yield  # pragma: no cover


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("verified-net") / "corpus.db"
    build_vietlaw_db(path)
    return path


@pytest.fixture(params=[False, True])
def client(corpus, tmp_path, request):
    settings = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path/"sessions.db",
                               load_neural_models=False, inheritance_follow_up=request.param)
    with TestClient(create_app(settings=settings, llm_client=NotExpected())) as instance:
        yield instance


def ask(client, query):
    resp = client.post("/api/v1/chat", json={"query": query, "stream": False})
    assert resp.status_code == 200
    return resp.json()


def shares(result):
    assert result["telemetry"]["answer_source"] == "symbolic"
    return {
        a["heir_name"]: (a["exact_fraction"], a["amount_vnd"])
        for a in result["symbolic_anchor"]["structured_table"]
        if a["amount_vnd"]
    }


def test_explicit_net_ignores_amounts_already_accounted_and_keeps_input_basis(client):
    r = ask(client, BEGIN + "Tài sản chung 1,4 tỷ. Tài sản riêng 210 triệu. Nợ chung 130 triệu. "
            "Nợ riêng 24 triệu. Chi phí mai táng 8 triệu. " + NET + ROSTER + NO_WILL_ASK)
    assert shares(r) == {"Oanh": ("1/2", 406_000_000), "Lam": ("1/2", 406_000_000)}
    basis = r["symbolic_anchor"]["estate_input"]
    assert basis["basis"] == "stated_net"
    assert basis["source"] == "user_query"
    assert basis["amount_vnd"] == 812_000_000
    assert all(t not in r["symbolic_anchor"]["arithmetic_steps"][0] for t in ("1/2 *", "- Nợ", "- Chi phí"))


@pytest.mark.parametrize("money,want", [
    ("1,314 tỷ đồng là di sản ròng. ", 1_314_000_000),
    ("Di sản ròng 1.234.567 đồng. ", 1_234_567),
    ("Khối di sản ròng: 653000001 VNĐ. ", 653_000_001),
])
def test_net_cash_units_and_hamilton_rounding(client, money, want):
    r = ask(client, BEGIN + money + ROSTER + NO_WILL_ASK)
    table = shares(r)
    assert set(table) == {"Oanh", "Lam"}
    assert {f for f, _ in table.values()} == {"1/2"}
    assert sum(x for _, x in table.values()) == want
    assert r["symbolic_anchor"]["estate_input"]["amount_vnd"] == want


def test_explicit_zero_net_remains_zero(client):
    r = ask(client, BEGIN + "Tài sản chung 500 triệu. Di sản ròng là 0 đồng. " + ROSTER + NO_WILL_ASK)
    assert shares(r) == {}
    assert r["symbolic_anchor"]["estate_input"]["amount_vnd"] == 0


@pytest.mark.parametrize("money", [
    "Di sản ròng là 720 triệu. Di sản ròng là 800 triệu. ",
    "Di sản ròng là 720 triệu hoặc 800 triệu. ",
    "Ví dụ minh họa, di sản ròng là 720 triệu. ",
    "Di sản ròng là 720 triệu (chỉ là số dùng minh họa). ",
])
def test_conflicting_or_illustrative_net_asks_for_actual_net(client, money):
    r = ask(client, BEGIN + money + ROSTER + NO_WILL_ASK)
    assert r["telemetry"]["answer_source"] == "clarification"
    assert r["symbolic_anchor"] is None
    assert "di sản ròng" in r["answer"]


def test_legacy_gross_path_ignores_illustrative_net(client):
    r = ask(client, BEGIN + "Ví dụ minh họa, di sản ròng là 720 triệu. "
            "Tài sản riêng 500 triệu. Nợ riêng 80 triệu. " + ROSTER + NO_WILL_ASK)
    assert shares(r) == {"Oanh": ("1/2", 210_000_000), "Lam": ("1/2", 210_000_000)}
    assert "estate_input" not in r["symbolic_anchor"]


def test_later_death_can_be_scoped_to_first_opening_without_second_estate_facts(client):
    r = ask(client, BEGIN + NET + DEAD_BRANCH + "Xác định phần hưởng của Lam ở lần mở thừa kế đầu.")
    assert shares(r) == {"Oanh": ("1/2", 406_000_000), "Lam": ("1/2", 406_000_000)}
    assert "di sản thứ hai" in r["answer"]
    assert not any("652" in ref for ref in r["symbolic_anchor"]["citations"])
    assert "tiếp theo" not in r["telemetry"]["extraction_missing_fields"]


def test_final_recipients_unknown_explain_first_share_and_ask_for_second_facts(client):
    r = ask(client, BEGIN + NET + DEAD_BRANCH + "Ai là người nhận phần cuối cùng ở cả hai lần chia di sản?")
    assert r["telemetry"]["answer_source"] == "clarification"
    assert r["symbolic_anchor"] is None
    progress = r["provenance"]["inheritance_progress"]
    assert progress["scope"] == "first_estate_only"
    assert progress["pending_second_estates"] == ["Lam"]
    assert {a["heir_name"]: a["amount_vnd"] for a in progress["first_estate_shares"]} == {
        "Oanh": 406_000_000, "Lam": 406_000_000,
    }
    assert "406" in r["answer"] and "di sản thứ hai" in r["answer"]
    assert all(t in r["answer"] for t in ("di chúc", "nợ", "người thừa kế"))
    assert "Thư:" not in r["answer"]


def test_unknown_time_with_stated_net_asks_order_before_computing_any_share(client):
    r = ask(client, BEGIN + NET + "Con gái Lam (Lam có một con là Thư). Lam đã qua đời. Chia di sản.")
    assert r["telemetry"]["answer_source"] == "clarification"
    assert r["symbolic_anchor"] is None
    assert "inheritance_progress" not in r["provenance"]
    assert all(t in r["answer"] for t in ("Lam", "trước", "cùng", "sau"))
    assert "số tiền và loại tài sản" not in r["answer"]



def test_opener_name_qualifies_which_net_asset_was_supplied(client):
    r = ask(client, BEGIN + "Di sản ròng của ông Vinh là 812 triệu. " + ROSTER + NO_WILL_ASK)
    assert shares(r)["Lam"] == ("1/2", 406_000_000)
    assert "ông Vinh" in r["symbolic_anchor"]["estate_input"]["statement"]


def test_second_estate_net_cannot_be_used_as_net_for_first_opening(client):
    result = ask(client, BEGIN + DEAD_BRANCH + "698 triệu là di sản ròng của Lam. Chỉ chia di sản của ông Vinh.")
    assert result["symbolic_anchor"] is None
    assert "inheritance_progress" not in result["provenance"]
    assert "số tiền thực tế" in result["answer"]


@pytest.mark.parametrize("asset", [
    "một chiếc ô tô trị giá 672 triệu đồng",
    "một căn hộ riêng được định giá 672 triệu đồng",
    "căn nhà có giá trị là 672 triệu đồng",
    "một thửa đất riêng trị giá 0,672 tỷ",
])
def test_whole_net_estate_can_be_one_valued_item(client, asset):
    r = ask(client, BEGIN + f"Di sản ròng của ông Vinh là {asset}. " + ROSTER + NO_WILL_ASK)
    assert shares(r) == {"Oanh": ("1/2", 336_000_000), "Lam": ("1/2", 336_000_000)}
    basis = r["symbolic_anchor"]["estate_input"]
    assert basis["basis"] == "stated_net"
    assert basis["amount_vnd"] == 672_000_000
    assert asset in basis["statement"]


@pytest.mark.parametrize("statement", [
    "Di sản ròng là một căn hộ chưa định giá.",
    "Di sản ròng là căn nhà trị giá 672 triệu và sổ tiết kiệm 91 triệu.",
    "Di sản ròng là căn nhà trị giá 672 triệu, còn có 25 triệu tiền mặt.",
    "Di sản ròng là căn nhà trị giá 672 triệu hoặc 790 triệu.",
    "Ví dụ minh họa, di sản ròng là căn nhà trị giá 672 triệu.",
    "Di sản ròng của bà Bình là căn nhà trị giá 672 triệu.",
    "Di sản ròng gồm một căn hộ trị giá 672 triệu và hiện vật khác.",
    "Di sản ròng là một căn nhà trị giá 672 triệu của người khác.",
    "Di sản ròng là căn nhà trị giá 672 triệu, một nửa là của vợ.",
    "Di sản ròng là căn nhà trị giá 672 triệu mỗi mét vuông.",
    "Di sản ròng là chiếc xe trị giá 672 triệu, không còn tài sản khác nhưng thêm tiền gửi 40 triệu.",
])
def test_part_of_estate_is_not_whole_value(client, statement):
    r = ask(client, BEGIN + statement + " " + ROSTER + NO_WILL_ASK)
    assert r["telemetry"]["answer_source"] == "clarification"
    assert r["symbolic_anchor"] is None


@pytest.mark.parametrize("negative", [
    "không còn tài sản nào khác",
    "không có tài sản hoặc khoản nợ khác",
    "không có tài sản hay nghĩa vụ nào khác",
    "không còn tài sản và nợ khác",
])
def test_single_item_can_have_explicit_no_other_assets(client, negative):
    r = ask(client, BEGIN + f"Di sản ròng là chiếc xe riêng trị giá 672 triệu, {negative}. "
            + ROSTER + NO_WILL_ASK)
    assert shares(r)["Lam"] == ("1/2", 336_000_000)


@pytest.mark.parametrize("speaker", ["Bà Oanh, vợ còn sống,", "Ông Kỳ, chồng còn sống,"])
def test_surviving_spouse_in_apposition_keeps_share(client, speaker):
    opening = "Ông Thọ" if "Oanh" in speaker else "Bà Ngọc"
    expected = "Oanh" if "Oanh" in speaker else "Kỳ"
    r = ask(client, f"{opening} qua đời, không có di chúc. Di sản ròng là một căn hộ trị giá 980 triệu. "
            f"{speaker} cùng con gái Trúc là hai người duy nhất thuộc hàng thừa kế thứ nhất. Chia di sản.")
    assert shares(r) == {expected: ("1/2", 490_000_000), "Trúc": ("1/2", 490_000_000)}


@pytest.mark.parametrize("s", [
    "Bà Thu, vợ còn sống của ông Kỳ, hiện ở xa.",
    "Bà Thu, vợ của Kỳ, ở xa.",
    "Bà Thu, vợ cũ, đã ly hôn.",
])
def test_do_not_import_unrelated_spouse(client, s):
    assert shares(ask(client, BEGIN + NET + ROSTER + s + " Chia di sản.")) == {
        "Oanh": ("1/2", 406_000_000), "Lam": ("1/2", 406_000_000)
    }


def test_conflicting_living_spouses_never_silently_merge(client):
    r = ask(client, BEGIN + NET + "Bà Huyền, vợ còn sống, cùng con gái Lam. Chia di sản.")
    assert r["telemetry"]["answer_source"] == "clarification"
    assert r["symbolic_anchor"] is None


def _deferral_query(death, request):
    return (f"Ông Thọ mất {death}, không để lại di chúc. Vợ là An. Con gái Mai. "
            "Di sản ròng là một căn hộ trị giá 980 triệu đồng. " + request + " Tính suất và chia di sản.")


def test_postponement_limits_from_opening_not_court_date(client):
    r = ask(client, _deferral_query("ngày 02/05/2021", "Chia ngay ảnh hưởng nghiêm trọng đến đời sống "
            "bà An và gia đình. Ngày 11/06/2021, bà An yêu cầu Tòa án hoãn chia và hỏi điều kiện gia hạn."))
    assert shares(r) == {"An": ("1/2", 490_000_000), "Mai": ("1/2", 490_000_000)}
    a = r["answer"]
    assert "02/05/2024" in a and "02/05/2027" in a and "11/06/2024" not in a
    assert all(term in a for term in ["Điều 661", "một lần", "chứng minh", "không làm mất", "nếu"])
    assert "Điều 661 BLDS 2015" in r["symbolic_anchor"]["citations"]


def test_deferral_without_an_opening_day_does_not_reuse_petition_date(client):
    r = ask(client, _deferral_query("năm 2020", "Vợ xin hoãn chia tại Tòa án ngày 22/08/2020."))
    assert "Điều 661" in r["answer"] and "22/08/2023" not in r["answer"]
    assert "ngày mở thừa kế" in r["answer"]


def test_agreement_not_bound_by_surviving_spouse_limit(client):
    r = ask(client, _deferral_query("ngày 14/04/2020", "Tất cả những người thừa kế thỏa thuận hoãn chia 4 năm."))
    assert "Điều 661" in r["answer"] and "thỏa thuận" in r["answer"]
    assert "14/04/2023" not in r["answer"] and "14/04/2026" not in r["answer"]


def test_no_deferral_when_no_request(client):
    r = ask(client, _deferral_query("ngày 14/04/2020", "Người vợ sống ở xa."))
    assert "Điều 661" not in r["answer"]
    assert "14/04/2023" not in r["answer"]


@pytest.mark.parametrize("when", ["ngày 17/09/2016", "năm 2015", "ngày 31/02/2021"])
def test_avoid_current_restriction_if_time_or_law_is_uncertain(client, when):
    r = ask(client, _deferral_query(when, "Tất cả những người thừa kế thỏa thuận hoãn chia 4 năm."))
    assert r["telemetry"]["answer_source"] == "clarification"
    assert "Điều 661 BLDS 2015" not in r["answer"]


def test_term_in_agreement_has_own_start_and_no_court_limit(client):
    q = _deferral_query("ngày 17/09/2021", "Tất cả những người thừa kế thỏa thuận hoãn chia "
                        "4 năm kể từ ngày mở thừa kế.")
    a = ask(client, q)["answer"]
    assert "17/09/2025" in a and "17/09/2024" not in a
    assert "17/09/2025" not in ask(client, q.replace(" kể từ ngày mở thừa kế", ""))["answer"]


def test_named_applicant_must_be_the_surviving_spouse(client):
    q = _deferral_query("ngày 07/04/2022", "Bà An xin hoãn chia vì đây là chỗ ở duy nhất của cả gia đình.")
    a = ask(client, q)["answer"]
    assert "An" in a and "ảnh hưởng nghiêm trọng" in a and "07/04/2025" in a
    b = ask(client, q.replace("Bà An xin", "Mai xin"))["answer"]
    assert "Mai không có quyền yêu cầu" in b and "07/04/2025" not in b


def test_negative_impact_does_not_get_affirmative_court_advice(client):
    a = ask(client, _deferral_query("ngày 07/04/2022", "Bà An xin hoãn chia. Chia ngay không ảnh hưởng "
                                 "nghiêm trọng đến đời sống bà và gia đình."))["answer"]
    assert "chưa thỏa mãn" in a
    assert "07/04/2025" not in a


def test_short_court_decision_does_not_create_early_extension(client):
    a = ask(client, _deferral_query("ngày 07/04/2022", "Tòa án chỉ cho hoãn chia một năm. "
                                 "Khi hết năm đầu bà An có được gia hạn ngay không?"))["answer"]
    assert "chưa đến mốc" in a and "07/04/2025" in a


def test_appositive_spouse_belongs_to_the_deceased(client):
    q = ("Ông Thọ mất ngày 05/04/2024, không có di chúc. Bà Anh, vợ còn sống của ông Thọ, "
         "cùng con gái Mai là hai người thừa kế. Di sản ròng là 980 triệu. Chia di sản.")
    assert shares(ask(client, q)) == {"Anh": ("1/2", 490_000_000), "Mai": ("1/2", 490_000_000)}
