"""Reject incomplete content before publishing it through the V3 Portal."""
import pytest

from engine.tests.test_v3_chat import body, db, server
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from engine.tests.test_v3_chat import Worker
from fastapi.testclient import TestClient


QPPL_QUESTION = "Phân tích giả định, quy định và chế tài của khoản 1 Điều 328 BLDS 2015."
QPPL_EMPTY = "Theo khoản 1 Điều 328 BLDS 2015. Giả định, quy định và chế tài."
QPPL_EXPLAINED = (
    "Căn cứ: Khoản 1 Điều 328 BLDS 2015.\n"
    "Giả định: Hai bên muốn dùng tài sản để bảo đảm giao kết hoặc thực hiện hợp đồng.\n"
    "Quy định: Bên đặt cọc giao tiền hoặc tài sản có giá trị khác cho bên nhận đặt cọc trong một thời hạn.\n"
    "Chế tài: Khoản này không nêu chế tài trực tiếp."
)
TF_QUESTION = (
    "Đúng hay sai: Im lặng của bên được đề nghị không bao giờ được coi là chấp nhận đề nghị giao kết hợp đồng."
)
TF_EXPLAINED = (
    "Sai.\nTheo khoản 2 Điều 393 BLDS 2015, nếu hai bên có thỏa thuận hợp pháp, "
    "im lặng có thể được coi là chấp nhận đề nghị giao kết hợp đồng.\n"
    "Ví dụ: Hai bên đã thỏa thuận im lặng đúng thời hạn được xem là chấp nhận giao kết."
)
TF_CONFLICT = TF_EXPLAINED + "\nTổng hợp lại, kết luận của tôi về nhận định là đúng."


@pytest.mark.parametrize("mode,query,wrong,correct", [
    ("QPPL_STRUCTURE", QPPL_QUESTION, QPPL_EMPTY, QPPL_EXPLAINED),
    ("TRUE_FALSE", TF_QUESTION, TF_CONFLICT, TF_EXPLAINED),
])
def test_repaired_barem_is_published_and_persisted(server, db, tmp_path, mode, query, wrong, correct):
    worker = Worker()
    worker.drafts = [wrong, correct]
    request = body(query, archetype_mode=mode, as_of="2026-12-14")
    cfg = CloudV2Settings(corpus_db_path=db, sessions_db_path=tmp_path / "barem.db", v3_enabled=True,
                          v3_tokenizer_path=tmp_path, model_first=True)
    with TestClient(create_app(settings=cfg, llm_client=worker)) as client:
        response = client.post("/api/v1/chat", json=request)
        assert response.status_code == 200
        result = response.json()
        assert len(worker.calls) == 2, {
            name: result["provenance"].get(name) for name in ("answer_source", "mode", "prompt_blocked")
        }
        assert result["answer"] == correct, result["telemetry"]
        assert result["provenance"]["answer_source"] == "llm_repaired"
        saved = client.app.state.session_store.get_session_turns(result["session_id"])[-1]
        assert saved["content"] == correct


def test_repeated_contradiction_is_not_saved_as_an_answer(server):
    client, worker = server
    worker.drafts = [TF_CONFLICT, TF_CONFLICT]
    request = body(TF_QUESTION, archetype_mode="TRUE_FALSE", as_of="2026-12-14")
    response = client.post("/api/v1/chat", json=request)
    assert response.status_code == 200
    result = response.json()
    assert len(worker.calls) == 2
    assert result["telemetry"]["model_fallback"] is True
    assert result["answer"] != TF_CONFLICT
    saved = client.app.state.session_store.get_session_turns(result["session_id"])[-1]
    assert saved["content"] == result["answer"]
