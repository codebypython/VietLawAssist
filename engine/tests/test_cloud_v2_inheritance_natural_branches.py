"""AUTO controls for separately stated inheritance facts and two distinct branches."""
from fastapi.testclient import TestClient
import pytest

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db


class NoModel:
    async def stream_chat(self, **kwargs):
        raise AssertionError("This inheritance route must be deterministic")
        yield  # pragma: no cover


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("inh-natural-branches") / "corpus.db"
    build_vietlaw_db(path)
    return path


@pytest.fixture(params=[False, True])
def client(corpus, tmp_path, request):
    cfg = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path / "sessions.db",
                          load_neural_models=False, inheritance_follow_up=request.param)
    with TestClient(create_app(settings=cfg, llm_client=NoModel())) as client:
        yield client


def ask(client, question):
    response = client.post("/api/v1/chat", json={
        "query": question, "archetype_mode": "AUTO", "stream": False,
    })
    assert response.status_code == 200
    data = response.json()
    assert data["mode"] == "CIVIL_INHERIT"
    return data


def shares(data, total):
    assert data["telemetry"]["answer_source"] == "symbolic", data["answer"]
    rows = data["symbolic_anchor"]["structured_table"]
    awards = {row["heir_name"]: (row["amount_vnd"], row["exact_fraction"]) for row in rows if row["amount_vnd"]}
    assert sum(a for a, _ in awards.values()) == total
    return awards


def test_named_child_resumes_ownership_after_a_contrast(client):
    data = ask(client, "Bà Yến có tài sản riêng trị giá 960 triệu đồng và qua đời không để lại di chúc. "
               "Hàng thừa kế thứ nhất gồm chồng là ông Định, con gái Lan. "
               "Con trai trưởng là anh Tâm qua đời trước bà Yến nhưng anh Tâm có hai con đẻ là cháu Lâm và cháu Bông. "
               "Hãy chia di sản của bà Yến.")
    assert shares(data, 960_000_000) == {
        "Định": (320_000_000, "1/3"), "Lan": (320_000_000, "1/3"),
        "Lâm": (160_000_000, "1/6"), "Bông": (160_000_000, "1/6"),
    }
    assert any("652" in cite for cite in data["symbolic_anchor"]["citations"])


def test_two_represented_sibling_branches_with_reverse_relationships(client):
    data = ask(client, "Bà An qua đời, không để lại di chúc. Tài sản riêng 1080 triệu đồng. Chồng là Bội. "
               "Con trai Quang qua đời trước bà An. Cháu Hân là con của Quang. "
               "Con gái Thủy qua đời cùng thời điểm với bà An. Bé Lựu là con đẻ của Thủy. "
               "Cháu Ninh là con của Quang. Con trai Tuệ còn sống lúc mở thừa kế. Chia di sản.")
    assert shares(data, 1_080_000_000) == {
        "Bội": (270_000_000, "1/4"), "Tuệ": (270_000_000, "1/4"),
        "Hân": (135_000_000, "1/8"), "Ninh": (135_000_000, "1/8"), "Lựu": (270_000_000, "1/4"),
    }


@pytest.mark.parametrize("asset", [
    "Khối di sản riêng gồm 900 triệu đồng.",
    "Tài sản thuộc sở hữu riêng của bà Hà trị giá 927 triệu đồng. Nợ riêng 27 triệu đồng.",
])
def test_distinct_separate_property_phrases_keep_gross_and_debt(client, asset):
    data = ask(client, f"Bà Hà qua đời, không để lại di chúc. {asset} Chồng là Viên. "
               "Con gái Phượng còn sống lúc mở thừa kế. Chia di sản.")
    assert shares(data, 900_000_000) == {"Viên": (450_000_000, "1/2"), "Phượng": (450_000_000, "1/2")}


def test_reverse_relationship_never_creates_representation_while_parent_is_alive(client):
    data = ask(client, "Ông Kha qua đời, không để lại di chúc. Di sản ròng 660 triệu đồng. Vợ ông là Hoa. "
               "Con trai Nghị còn sống lúc mở thừa kế. Nghị có vợ là Liên. "
               "Cháu Pha là con của Nghị. Chia di sản.")
    assert shares(data, 660_000_000) == {"Hoa": (330_000_000, "1/2"), "Nghị": (330_000_000, "1/2")}
    assert all("652" not in cite for cite in data["symbolic_anchor"]["citations"])


@pytest.mark.parametrize(("detail", "missing"), [
    ("Con trai Nghị. Cháu Pha là con của Nghị. Nghị đã qua đời.", ("Nghị", "trước", "cùng", "sau")),
    ("Con trai Nghị còn sống lúc mở thừa kế. Cháu Pha là con của Dự.", ("cha hoặc mẹ",)),
])
def test_missing_branch_owner_or_time_stops_award(client, detail, missing):
    data = ask(client, "Ông Kha qua đời, không để lại di chúc. Di sản ròng 660 triệu đồng. Vợ ông là Hoa. "
               + detail + " Chia di sản.")
    assert data["telemetry"]["outcome"] == "clarification"
    assert data["symbolic_anchor"] is None
    assert all(term in data["answer"] for term in missing)


def test_separate_money_of_someone_else_is_not_the_estate(client):
    data = ask(client, "Bà Hà qua đời, không để lại di chúc. Tài sản thuộc sở hữu riêng của bà Bé trị giá 927 triệu đồng. "
               "Chồng là Viên. Con gái Phượng còn sống lúc mở thừa kế. Chia di sản.")
    assert data["telemetry"]["outcome"] == "clarification"
    assert data["symbolic_anchor"] is None
