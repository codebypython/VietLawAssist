"""Corpus-only regression tests for the official BLHS Điều 180 addition."""
import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

CLOUD = Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2"
CANONICAL = CLOUD / "data/canonical_2026"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    db = tmp_path_factory.mktemp("law180") / "vietlaw_v2.db"
    build_vietlaw_db(db)
    return db


def test_canonical_seed_pins_article_180_and_manifest():
    path = CANONICAL / "canonical_statutes_2026.json"
    documents = json.loads(path.read_bytes())["documents"]
    penal = next(doc for doc in documents if doc["code"] == "BLHS2015")
    hits = [row for row in penal["articles"] if row["article_number"] == 180]
    assert len(hits) == 1
    assert hits[0]["verification_status"] == "verified_official"
    manifest = json.loads((CANONICAL / "seed_manifest.json").read_bytes())
    assert manifest["article_count"] == sum(len(doc["articles"]) for doc in documents) == 264
    assert manifest["statutes_sha256"] == hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


@pytest.mark.parametrize(("clause", "threshold", "penalty"), [
    (1, "từ 100.000.000 đồng đến dưới 500.000.000 đồng", "cải tạo không giam giữ đến 02 năm"),
    (2, "500.000.000 đồng trở lên", "phạt tù từ 03 tháng đến 02 năm"),
])
def test_article_180_canonical_clauses(corpus, clause, threshold, penalty):
    with CorpusStore(corpus) as store:
        docs = store.exact_article_lookup("BLHS2015", 180, clause_number=clause)
        assert len(docs) == 1
        article = docs[0]
        assert article.verification_status == "verified_official"
        assert "tài sản của người khác" in article.content
        assert threshold in article.content and penalty in article.content
        assert not store.exact_article_lookup("BLHS2015", 180, clause_number=3)


def test_serving_keeps_negligent_article_and_unrelated_control(corpus, tmp_path):
    probes = {row["id"]: row for row in json.loads((FIXTURES / "law180_development.json").read_bytes())["cases"]}

    class CaptureOnly:
        def __init__(self):
            self.prompts = []

        async def stream_chat(self, *, messages, temperature, max_tokens=2048):
            self.prompts.append(messages)
            yield {"type": "delta", "content": "Đầu ra giả lập để kiểm tra ngữ cảnh."}
            yield {"type": "finish", "finish_reason": "stop", "done": True}

    model = CaptureOnly()
    settings = CloudV2Settings(corpus_db_path=corpus, sessions_db_path=tmp_path / "sessions.db",
                               load_neural_models=False)
    with TestClient(create_app(settings=settings, llm_client=model)) as client:
        for probe, token in (("P-CARELESS", "Điều 180"), ("C-WILL", "Điều 630")):
            first = len(model.prompts)
            response = client.post("/api/v1/chat", json={"query": probes[probe]["query"], "stream": False})
            assert response.status_code == 200 and len(model.prompts) > first
            system = model.prompts[first][0]["content"]
            assert token in system
            if probe == "P-CARELESS":
                assert "100.000.000 đồng" in system
            else:
                assert "05 ngày làm việc" in system and "Điều 180" not in system
