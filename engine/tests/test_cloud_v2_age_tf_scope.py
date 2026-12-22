"""Exercise the full answer and anchor after the Article 12 age-only fix."""
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.contracts.solver_models import CriminalAgeInput
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import solve_criminal_age

TF = [
    ("Đúng hay sai: Người từ đủ 14 đến dưới 16 tuổi phải chịu TNHS nếu phạm tội rất nghiêm trọng thuộc danh mục khoản 2 Điều 12 BLHS.", "ĐÚNG"),
    ("Đúng hay sai: Không phải mọi người dưới 16 tuổi đều không phải chịu trách nhiệm hình sự.", "ĐÚNG"),
    ("Đúng hay sai: Theo Điều 12 Hiến pháp, mọi người dưới 16 tuổi đều không phải chịu trách nhiệm hình sự.", "CHƯA ĐỦ CĂN CỨ"),
    ("Đúng hay sai: Người đúng 16 tuổi phạm tội theo Điều 173 BLHS phải chịu trách nhiệm hình sự.", "CHƯA ĐỦ CĂN CỨ"),
    ("Đúng hay sai: Người từ đủ 16 tuổi trở lên phải chịu trách nhiệm hình sự về mọi tội phạm, trừ những tội phạm mà Bộ luật này có quy định khác.", "ĐÚNG"),
    ("Đúng hay sai: Người từ đủ 16 tuổi trở lên phải chịu trách nhiệm hình sự về mọi tội phạm không có ngoại lệ.", "SAI"),
]

@pytest.fixture(scope="module")
def db(tmp_path_factory):
    p=tmp_path_factory.mktemp("scope")/"corpus.db"
    build_vietlaw_db(p)
    return p

@pytest.fixture
def api(db,tmp_path):
    class NoUnboundedAnswer:
        async def stream_chat(self, **kwargs):
            pytest.fail("unbounded draft was invoked")
            yield {}

    with TestClient(create_app(settings=CloudV2Settings(corpus_db_path=db,sessions_db_path=tmp_path/"s.db",
                  load_neural_models=False),llm_client=NoUnboundedAnswer())) as client:
        yield client

@pytest.mark.parametrize(("query","expected"),TF)
def test_tf_scope_receives_no_broader_liability(api,query,expected):
    r=api.post("/api/v1/chat",json={"query":query,"stream":False})
    assert r.status_code==200
    payload=r.json()
    assert payload["answer"].lstrip("*").startswith(expected)
    if "Hiến pháp" in query:
        assert "Điều 12 BLHS" not in payload["answer"]
        assert not payload.get("symbolic_anchor")
    elif "ngoại lệ" in query or "có quy định khác" in query:
        assert "trừ" in payload["answer"]


@pytest.mark.parametrize("intent",[False,None])
def test_solver_never_assigns_intent_from_article_age_gate(intent):
    model=CriminalAgeInput(age_years=15,offense_article_blhs=173,offense_name="Tội trộm cắp tài sản",
                           max_penalty_years=15,is_intentional=intent)
    result=solve_criminal_age(model)
    assert result.liable_for_criminal_responsibility  # old boolean, age gate only
    assert "phạm tội cố ý" not in result.reasoning_summary
    assert "điều kiện tuổi" in result.reasoning_summary.casefold()
    assert "kết luận tội danh" in result.reasoning_summary.casefold()


def test_qualified_age_answer_and_anchor_do_not_adjudicate_guilt(api):
    query=("Một người 15 tuổi được nêu trong bài giả định về tội trộm cắp tài sản "
           "theo khoản 3 Điều 173 BLHS, mức cao nhất 15 năm tù. Theo tuổi có đủ điều kiện không?")
    r=api.post("/api/v1/chat",json={"query":query,"archetype_mode":"CRIMINAL_AGE","stream":False})
    assert r.status_code==200
    data=r.json()
    assert "phạm tội cố ý" not in data["answer"] and "kết luận tội danh" in data["answer"]
    a=data["symbolic_anchor"]
    assert a["liable_for_criminal_responsibility"] is True
    assert a["age_requirement_met"] is True and a["criminal_liability_determined"] is False
    assert a["assessment_scope"]=="age_requirement_only"
    assert "Điều kiện tuổi" in a["verdict"]
    assert a["structured_table"][0]["assessment_scope"]=="age_requirement_only"


def test_conflicting_named_offence_and_article_request_clarification(api):
    query=("Một người 15 tuổi phạm tội vô ý làm chết người theo Điều 123 BLHS, "
           "mức cao nhất 15 năm tù. Có phải chịu trách nhiệm hình sự không?")
    r=api.post("/api/v1/chat",json={"query":query,"archetype_mode":"CRIMINAL_AGE","stream":False})
    assert r.status_code==200
    data=r.json()
    assert "mâu thuẫn" in data["answer"] and "làm rõ" in data["answer"]
    assert not data.get("symbolic_anchor")
