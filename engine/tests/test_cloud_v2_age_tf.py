"""Frozen, synthetic age propositions through the normal Cloud V2 chat route."""
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.contracts.solver_models import CriminalAgeInput
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import solve_criminal_age

Q = [
    ("Đúng hay sai: Mọi người dưới 16 tuổi đều không phải chịu trách nhiệm hình sự.", "SAI", "15 tuổi"),
    ("Đúng hay sai: Không phải mọi người dưới 16 tuổi đều không phải chịu trách nhiệm hình sự.", "ĐÚNG", "15 tuổi"),
    ("Đúng hay sai: Người dưới 14 tuổi không phải chịu trách nhiệm hình sự.", "ĐÚNG", "14"),
    ("Đúng hay sai: Người từ đủ 14 đến dưới 16 tuổi phạm tội rất nghiêm trọng thuộc danh mục khoản 2 Điều 12 BLHS phải chịu trách nhiệm hình sự.", "ĐÚNG", "Điều 12"),
    ("Đúng hay sai: Người 15 tuổi phạm tội nghiêm trọng thuộc danh mục khoản 2 Điều 12 BLHS phải chịu trách nhiệm hình sự.", "SAI", "Điều 9"),
    ("Đúng hay sai: Người 15 tuổi phạm tội rất nghiêm trọng phải chịu trách nhiệm hình sự.", "CHƯA ĐỦ CĂN CỨ", "danh mục"),
    ("Đúng hay sai: Người thực hiện hành vi chưa rõ tuổi phải chịu trách nhiệm hình sự theo Điều 12 BLHS.", "CHƯA ĐỦ CĂN CỨ", "tuổi"),
    ("Đúng hay sai: Người từ đủ 16 tuổi trở lên phải chịu trách nhiệm hình sự về mọi tội phạm, trừ những tội phạm mà Bộ luật này có quy định khác.", "ĐÚNG", "trừ"),
    ("Đúng hay sai: Người từ đủ 16 tuổi trở lên phải chịu trách nhiệm hình sự về mọi tội phạm không có ngoại lệ.", "SAI", "trừ"),
    ("Đúng hay sai: Người dưới 14 tuổi không phải chịu trách nhiệm hình sự; người từ đủ 14 đến dưới 16 tuổi phạm tội đặc biệt nghiêm trọng ngoài danh mục khoản 2 Điều 12 BLHS phải chịu trách nhiệm hình sự.", "SAI", "danh mục"),
    ("Đúng hay sai: Không phải người dưới 14 tuổi không phải chịu trách nhiệm hình sự và người 15 tuổi phải chịu trách nhiệm hình sự.", "CHƯA ĐỦ CĂN CỨ", "phạm vi"),
    ("Đúng hay sai: Khoản 2 Điều 12 BLHS chỉ áp dụng với tội phạm cố ý.", "SAI", "yếu tố lỗi"),
    ("Đúng hay sai: Người đúng 14 tuổi phạm tội đặc biệt nghiêm trọng thuộc danh mục khoản 2 Điều 12 BLHS phải chịu trách nhiệm hình sự.", "ĐÚNG", "Điều 12"),
]

@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("ages") / "corpus.db"
    build_vietlaw_db(path)
    return path


@pytest.fixture
def client(db, tmp_path):
    class UnsafeDraftProbe:
        def __init__(self):
            self.calls = 0

        async def stream_chat(self, *, messages, temperature, max_tokens=2048):
            self.calls += 1
            yield {"type":"delta","content":"ĐÚNG. Mọi người dưới 16 tuổi đều phải chịu trách nhiệm hình sự."}
            yield {"type":"finish","finish_reason":"stop","done":True}

    fake = UnsafeDraftProbe()
    settings = CloudV2Settings(corpus_db_path=db, sessions_db_path=tmp_path / "sessions.db",
                               load_neural_models=False)
    with TestClient(create_app(settings=settings,llm_client=fake)) as api:
        yield api, fake


@pytest.mark.parametrize(("query", "verdict", "basis"), Q)
def test_age_tf_endpoint_keeps_qualified_scope(client,query,verdict,basis):
    api, model = client
    response=api.post("/api/v1/chat",json={"query":query,"archetype_mode":"TRUE_FALSE","stream":False})
    assert response.status_code==200
    payload=response.json()
    assert payload["answer"].lstrip("*").startswith(verdict)
    assert basis.casefold() in payload["answer"].casefold()
    assert model.calls==0


def test_verified_article_12_has_only_statutory_gates(db):
    with CorpusStore(db) as store:
        doc,=store.exact_article_lookup("BLHS2015",12,clause_number=2)
    assert doc.verification_status=="verified_official"
    assert "từ đủ 14 tuổi đến dưới 16 tuổi" in doc.content
    assert "tội phạm rất nghiêm trọng" in doc.content
    assert "304" in doc.content and "cố ý" not in doc.content


def test_catalog_membership_is_not_a_general_intent_requirement():
    kwargs = dict(age_years=15,offense_name="Tội danh đã xác định theo Điều 178",
                  offense_article_blhs=178,max_penalty_years=15)
    first=solve_criminal_age(CriminalAgeInput(**kwargs,is_intentional=False))
    missing=solve_criminal_age(CriminalAgeInput(**kwargs))
    assert first.in_art_12_clause_2_catalog and first.liable_for_criminal_responsibility
    assert missing.liable_for_criminal_responsibility
    assert CriminalAgeInput(**kwargs).is_intentional is None
    assert "chỉ áp dụng với tội phạm cố ý" not in first.reasoning_summary
    # A catalog article with a lower penalty classification remains excluded.
    kwargs["max_penalty_years"] = 7
    lesser=solve_criminal_age(CriminalAgeInput(**kwargs))
    assert lesser.in_art_12_clause_2_catalog and not lesser.liable_for_criminal_responsibility


def test_unrelated_true_false_still_uses_generator(client):
    api, model=client
    response=api.post("/api/v1/chat",json={"query":"Đúng hay sai: Hiến pháp có giá trị pháp lý cao nhất.","archetype_mode":"TRUE_FALSE","stream":False})
    assert response.status_code==200 and model.calls
