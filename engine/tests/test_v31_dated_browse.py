"""Browsing serves the editions that apply on the selected day."""
from contextlib import closing
from datetime import date, timedelta
from hashlib import sha256
import shutil
import sqlite3

from fastapi.testclient import TestClient
import pytest

from engine.tests.test_v3_chat import Worker, db, server  # noqa: F401
from VietLawAssist_Cloud_V2.backend import app as backend_app
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from research.v3.unified.legal_corpus import SCHEMA


REVISION = date(2026, 12, 15)
CHECKED = (REVISION - timedelta(days=1)).isoformat()
FIRST = "BLDS2015_D309"
SECOND = "BLDS2015_D317"
LEGACY = "Văn bản cũ có từ khóa mận."
EFFECTIVE = "Văn bản mới có từ khóa cam."
CONTINUING = "Văn bản vẫn có hiệu lực."
URL = "https://vanban.chinhphu.vn/"


@pytest.fixture
def browsing(db, tmp_path, monkeypatch):
    class Tokens:
        all_special_tokens = ()

        def encode(self, text, **_kwargs):
            return text.split()

    monkeypatch.setattr("VietLawAssist_Cloud_V2.backend.evidence_packing.load_qwen_tokenizer",
                        lambda _path: Tokens())
    path = tmp_path / "dated.db"
    shutil.copy2(db, path)
    with closing(sqlite3.connect(path)) as cx:
        cx.executescript(SCHEMA)
        cx.execute("INSERT INTO corpus_metadata VALUES ('legal_checked_through', ?)", (CHECKED,))
        for body, start, end, master, instrument in (
            (LEGACY, "2017-01-01", REVISION.isoformat(), FIRST, "91/2015/QH13"),
            (EFFECTIVE, REVISION.isoformat(), None, FIRST, "1/2026/QH16"),
            (CONTINUING, "2017-01-01", REVISION.isoformat(), SECOND, "91/2015/QH13"),
        ):
            digest = sha256(body.encode()).hexdigest()
            edition = f"{master}@{start}"
            cx.execute("INSERT INTO legal_editions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (edition, master, instrument, start, end, URL, body, digest, "unit", "test", ""))
            cx.execute("INSERT INTO legal_units VALUES (?,?,?,NULL,NULL,?,?,?,?)",
                       (edition + ":article", edition, "article", body, 0, len(body), digest))
            cx.execute("INSERT INTO legal_editions_fts VALUES (?, '', ?)", (edition, normalize_for_search(body)))
        cx.commit()

    monkeypatch.setattr(backend_app, "vietnam_today", lambda: REVISION)
    monkeypatch.setattr("VietLawAssist_Cloud_V2.rag.unified.vietnam_today", lambda: REVISION)
    config = CloudV2Settings(corpus_db_path=db, sessions_db_path=tmp_path / "state.db",
                             v3_enabled=True, v3_legal_db=path, v3_tokenizer_path=tmp_path)
    with TestClient(create_app(settings=config, llm_client=Worker())) as client:
        yield client


def read(client, path, **params):
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("days", [1, 30, 365])
def test_corpus_uses_known_effective_edition_after_check(browsing, days):
    day = (date.fromisoformat(CHECKED) + timedelta(days=days)).isoformat()
    item = read(browsing, f"/api/v1/corpus/articles/{FIRST}", as_of=day)
    assert item["article_id"] == FIRST and item["content"] == EFFECTIVE
    assert item["as_of"] == day and item["effective_date"] == REVISION.isoformat()
    assert item["legal_checked_through"] == CHECKED
    assert item["as_of_status"] == "active_in_snapshot"
    listing = read(browsing, "/api/v1/corpus/articles", as_of=day, law_code="BLDS2015")
    assert listing["as_of"] == day and listing["legal_checked_through"] == CHECKED
    assert listing["total"] == 1 and [i["article_id"] for i in listing["items"]] == [FIRST]
    assert listing["items"][0]["content"] == EFFECTIVE


def test_corpus_implicit_day_and_repeal_boundary(browsing):
    route = f"/api/v1/corpus/articles/{FIRST}"
    previous = read(browsing, route, as_of=CHECKED)
    assert previous["content"] == LEGACY and previous["as_of"] == CHECKED
    assert read(browsing, route)["content"] == EFFECTIVE
    expired = f"/api/v1/corpus/articles/{SECOND}"
    assert read(browsing, expired, as_of=CHECKED)["content"] == CONTINUING
    assert browsing.get(expired).status_code == 404
    assert read(browsing, "/api/v1/corpus/articles", as_of=CHECKED, limit=1, offset=2)["total"] == 2


def test_list_queries_selected_text(browsing):
    route = "/api/v1/corpus/articles"
    assert read(browsing, route, q="mận", as_of=CHECKED)["total"] == 1
    assert read(browsing, route, q="mận")["total"] == 0
    assert read(browsing, route, q="cam")["total"] == 1


@pytest.mark.parametrize("method", ["get", "post"])
def test_search_binds_edition(browsing, method):
    params = {"as_of": REVISION.isoformat(), "top_k": 50}
    query = "Điều 309 và Điều 317 Bộ luật Dân sự 2015"
    route = "/api/v1/search"
    response = (browsing.get(route, params=params | {"q": query}) if method == "get"
                else browsing.post(route, json=params | {"query": query}))
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["as_of"] == REVISION.isoformat() and payload["legal_checked_through"] == CHECKED
    articles = [hit for hit in payload["results"] if hit["doc_type"] == "article"]
    assert [(hit["article_id"], hit["content"], hit["as_of"]) for hit in articles] == [(FIRST, EFFECTIVE, REVISION.isoformat())]
    assert any("317" in item for item in payload["missing_citations"])


def test_legacy_no_date_fields(server):
    client, _ = server
    item = read(client, f"/api/v1/corpus/articles/{FIRST}")
    assert item["article_id"] == FIRST and "legal_checked_through" not in item
    listing = read(client, "/api/v1/corpus/articles", q="309")
    assert any(row["article_id"] == FIRST for row in listing["items"])
    assert "legal_checked_through" not in listing



def test_search_can_find_a_term_introduced_in_an_edition(browsing):
    route = "/api/v1/search"
    current = read(browsing, route, q="cam", as_of=REVISION.isoformat(), top_k=1)
    assert current["results"][0]["article_id"] == FIRST
    assert current["results"][0]["content"] == EFFECTIVE
    expired = read(browsing, route, q="mận", as_of=REVISION.isoformat())
    assert not any(LEGACY in row["content"] for row in expired["results"])
    historical = read(browsing, route, q="mận", as_of=CHECKED, top_k=1)
    assert historical["results"][0]["article_id"] == FIRST
    assert historical["results"][0]["content"] == LEGACY
