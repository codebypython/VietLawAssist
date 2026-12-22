"""Original BLDS 2015 text, independent of its applicability on a later date."""

import hashlib
import json
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


SEED = Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2/data/canonical_2026"


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("civil_provisions") / "test.db"
    build_vietlaw_db(path)
    with CorpusStore(path) as store:
        yield store


def test_original_civil_provision_hashes_match_source():
    statutes = json.loads((SEED / "canonical_statutes_2026.json").read_bytes())
    civil, = [law for law in statutes["documents"] if law["code"] == "BLDS2015"]
    by_number = {row["article_number"]: row for row in civil["articles"]}
    assert by_number[661]["title"] == "Điều 661. Hạn chế phân chia di sản"
    audit = json.loads((SEED / "blds2015_corrections.json").read_bytes())
    assert audit["source_sha256"] == "bfe7cd00ac5dff68a2d8dede284f7289cffaaf31bc1f20336005a54fdf54364a"
    assert audit["official_number"] == civil["official_number"] == "91/2015/QH13"
    assert audit["effective_from"] == civil["effective_from"] == "2017-01-01"
    assert len(audit["articles"]) == 35
    for number, proof in audit["articles"].items():
        row = by_number[int(number)]
        assert row["verification_source"] == audit["source_url"]
        assert row["verification_status"] == "verified_official"
        raw = (row["title"] + "\n" + row["full_text"]).encode()
        assert hashlib.sha256(raw).hexdigest() == proof["title_and_text_sha256"]


@pytest.mark.parametrize(("number", "parts", "fragment"), [
    (186, {0}, "Chủ sở hữu được thực hiện mọi hành vi"),
    (635, {0}, "có thể yêu cầu công chứng hoặc chứng thực"),
    (643, {1, 2, 3, 4, 5}, "không có hiệu lực toàn bộ hoặc một phần"),
    (645, {1, 2}, "không được dành một phần di sản dùng vào việc thờ cúng"),
    (650, {1, 2}, "nhưng không còn tồn tại vào thời điểm mở thừa kế"),
])
def test_recovered_civil_provisions_survive_indexing(corpus, number, parts, fragment):
    article, = corpus.exact_article_lookup("BLDS2015", number)
    assert fragment in article.content
    sections = corpus.get_clauses_for_article(article.doc_id)
    assert {row.clause_number for row in sections} == parts
    assert any(fragment in row.content for row in sections)
    assert article.doc_id in {
        hit.doc_id for hit in corpus.search_fts_articles(article.title, law_filter="BLDS2015", top_k=10)
    }
