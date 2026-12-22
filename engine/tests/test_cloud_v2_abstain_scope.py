"""Scope checks for a fresh lexical-only Cloud V2 index."""

import pytest

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainReason
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2


@pytest.fixture(scope="module")
def rag(tmp_path_factory):
    db_path = tmp_path_factory.mktemp("abstain_scope") / "corpus.db"
    build_vietlaw_db(db_path)
    with CorpusStore(db_path) as store:
        yield RAGPipelineV2(store)


@pytest.mark.parametrize("mode", [ArchetypeMode.AUTO, ArchetypeMode.FREE_CHAT])
@pytest.mark.parametrize(
    "query",
    [
        "Hướng dẫn chi tiết công thức nấu phở bò Hà Nội chuẩn vị bằng nồi áp suất.",
        "Huong dan chi tiet cong thuc nau pho bo Ha Noi chuan vi bang noi ap suat.",
        "Xin hướng dẫn chi tiết cách trồng lan hồ điệp.",
    ],
)
def test_degraded_retrieval_rejects_incidental_request_wording(rag, mode, query):
    result = rag.retrieve(query, mode=mode)
    assert result.telemetry["fts_candidates"] > 0
    assert result.abstain.reason == AbstainReason.ABSTAIN_LOW_CONFIDENCE
    assert not result.formatted_context


@pytest.mark.parametrize(
    "query",
    [
        "Giúp tôi phân biệt lỗi cố ý gián tiếp và lỗi vô ý vì quá tự tin.",
        "Giup toi phan biet loi co y gian tiep va loi vo y vi qua tu tin.",
        "Hướng dẫn chi tiết cách xác định cấu thành vi phạm pháp luật.",
    ],
)
def test_degraded_retrieval_accepts_shared_legal_phrases(rag, query):
    result = rag.retrieve(query, mode=ArchetypeMode.FREE_CHAT)
    assert result.abstain.reason == AbstainReason.PASS_EVIDENCE
    assert result.formatted_context
