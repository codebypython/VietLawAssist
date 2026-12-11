"""Check the sourced XLVPHC Article 3(1) through the Cloud corpus and AUTO."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.llm_client import CloudLLMClient
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

CANONICAL = Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2/data/canonical_2026"
ARTICLE_ID = "XLVPHC2012_D3"
LEAD = "Nguyên tắc xử phạt vi phạm hành chính bao gồm:"
EXCEPTION = (
    "trừ trường hợp hành vi vi phạm hành chính nhiều lần được Chính phủ quy định là tình tiết tăng nặng"
)
POINTS = {
    "a": (
        "Mọi vi phạm hành chính phải được phát hiện, ngăn chặn kịp thời và phải bị xử lý nghiêm minh, "
        "mọi hậu quả do vi phạm hành chính gây ra phải được khắc phục theo đúng quy định của pháp luật;"
    ),
    "b": (
        "Việc xử phạt vi phạm hành chính được tiến hành nhanh chóng, công khai, khách quan, đúng thẩm quyền, "
        "bảo đảm công bằng, đúng quy định của pháp luật;"
    ),
    "c": (
        "Việc xử phạt vi phạm hành chính phải căn cứ vào tính chất, mức độ, hậu quả vi phạm, "
        "đối tượng vi phạm và tình tiết giảm nhẹ, tình tiết tăng nặng;"
    ),
    "d": (
        "Chỉ xử phạt vi phạm hành chính khi có hành vi vi phạm hành chính do pháp luật quy định. "
        "Một hành vi vi phạm hành chính chỉ bị xử phạt một lần. "
        "Nhiều người cùng thực hiện một hành vi vi phạm hành chính thì mỗi người vi phạm đều bị xử phạt "
        "về hành vi vi phạm hành chính đó. Một người thực hiện nhiều hành vi vi phạm hành chính hoặc "
        f"vi phạm hành chính nhiều lần thì bị xử phạt về từng hành vi vi phạm, {EXCEPTION};"
    ),
    "đ": (
        "Người có thẩm quyền xử phạt có trách nhiệm chứng minh vi phạm hành chính. Cá nhân, tổ chức bị xử phạt "
        "có quyền tự mình hoặc thông qua người đại diện hợp pháp chứng minh mình không vi phạm hành chính;"
    ),
    "e": (
        "Đối với cùng một hành vi vi phạm hành chính thì mức phạt tiền đối với tổ chức "
        "bằng 02 lần mức phạt tiền đối với cá nhân."
    ),
}
CLAUSE = "\n".join((f"1. {LEAD}", *(f"{point}) {text}" for point, text in POINTS.items())))
MARKER = "[CĂN CỨ PHÁP LÝ & GIÁO TRÌNH TRUY XUẤT]"
OPEN_PROBES = (
    ("exposed-free-03", "Theo Điều 3 Luật Xử lý vi phạm hành chính 2012, việc xử phạt vi phạm hành chính phải tuân thủ những nguyên tắc cơ bản nào?", ARTICLE_ID),
    ("explicit-clause", "Khoản 1 Điều 3 Luật Xử lý vi phạm hành chính 2012 nói gì về xử phạt nhiều lần và mức phạt tiền của tổ chức?", ARTICLE_ID),
    ("same-number-control", "Theo Điều 3 Bộ luật Dân sự 2015, các nguyên tắc cơ bản của pháp luật dân sự là gì?", "BLDS2015_D3"),
)


@pytest.fixture(scope="module")
def art3_db(tmp_path_factory):
    db = tmp_path_factory.mktemp("art3-xlvphc") / "corpus.db"
    build_vietlaw_db(db)
    return db


def test_xlvphc_seed_contains_official_first_clause():
    source = (CANONICAL / "canonical_statutes_2026.json").read_bytes()
    law = next(doc for doc in json.loads(source)["documents"] if doc["code"] == "XLVPHC2012")
    [article] = [row for row in law["articles"] if row["article_number"] == 3]
    assert article["full_text"] == CLAUSE
    assert article.get("verification_status", "curated_unverified") == "curated_unverified"
    manifest = json.loads((CANONICAL / "seed_manifest.json").read_bytes())
    assert manifest["statutes_sha256"] == sha256(source.replace(b"\r\n", b"\n")).hexdigest()


def test_xlvphc_index_contains_six_points_and_amended_fts_phrase(art3_db):
    with CorpusStore(art3_db) as store:
        article = store.get_doc_by_id(ARTICLE_ID)
        assert article.content == CLAUSE
        rows = {row.clause_id: row for row in store.get_clauses_for_article(ARTICLE_ID)}
        prefix = f"{ARTICLE_ID}_K1"
        assert set(rows) == {prefix, *(f"{prefix}_P{point}" for point in POINTS)}
        for point, text in POINTS.items():
            row = rows[f"{prefix}_P{point}"]
            assert row.clause_number == 1
            assert row.content.endswith(text)

    fts_phrase = '"' + normalize_for_search(EXCEPTION) + '"'
    with closing(sqlite3.connect(f"{art3_db.as_uri()}?mode=ro", uri=True)) as db:
        matches = db.execute(
            "SELECT id FROM articles_fts WHERE articles_fts MATCH ? AND id = ?",
            (fts_phrase, ARTICLE_ID),
        ).fetchall()
    assert matches == [(ARTICLE_ID,)]


def capture_requests(db, tmp_path, query):
    posts = []

    def upstream(request):
        assert request.method == "POST" and request.url.path == "/v1/chat/completions"
        posts.append(request.content)
        chunk = {"choices": [{"delta": {"content": "Nội dung thử để thu đoạn căn cứ."}, "finish_reason": "stop"}]}
        return httpx.Response(200, text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")

    llm = CloudLLMClient("http://fixture.invalid/v1", "fixture", transport=httpx.MockTransport(upstream))
    settings = CloudV2Settings(corpus_db_path=db, sessions_db_path=tmp_path / "sessions.db", load_neural_models=False)
    with TestClient(create_app(settings=settings, llm_client=llm)) as client:
        response = client.post("/api/v1/chat", json={"query": query, "mode": "AUTO", "stream": False})
    assert response.status_code == 200, response.text
    return response.json()["provenance"], posts


@pytest.mark.parametrize(("query", "expected"), [pytest.param(query, expected, id=tag) for tag, query, expected in OPEN_PROBES])
def test_auto_sends_scoped_first_clause_to_upstream(art3_db, tmp_path, query, expected):
    provenance, posts = capture_requests(art3_db, tmp_path, query)
    assert provenance["statutory_hits"][0]["doc_id"] == expected
    assert posts
    for body in posts:
        system = json.loads(body)["messages"][0]
        assert system["role"] == "system" and MARKER in system["content"]
        section = system["content"].split(MARKER, 1)[1]
        if expected == ARTICLE_ID:
            assert CLAUSE in section
        else:
            assert "Điều 3. Các nguyên tắc cơ bản của pháp luật dân sự" in section
            assert EXCEPTION not in section
