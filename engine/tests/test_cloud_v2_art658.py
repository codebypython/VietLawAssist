"""Check the number and text of each priority in official BLDS Điều 658."""
from hashlib import sha256
import json
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


CANONICAL = Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2/data/canonical_2026"
ARTICLE_ID = "BLDS2015_D658"
SOURCE = "https://vbpl.vn/van-ban/chi-tiet/bo-luat-dan-su-so-91-2015-qh13--95942"
GATEWAY = "https://vbpl-bientap-gateway.moj.gov.vn/api/qtdc/public/doc/95942"
TITLE = "Điều 658. Thứ tự ưu tiên thanh toán"
PREAMBLE = "Các nghĩa vụ tài sản và các khoản chi phí liên quan đến thừa kế được thanh toán theo thứ tự sau đây:"
PRIORITIES = (
    "Chi phí hợp lý theo tập quán cho việc mai táng.",
    "Tiền cấp dưỡng còn thiếu.",
    "Chi phí cho việc bảo quản di sản.",
    "Tiền trợ cấp cho người sống nương nhờ.",
    "Tiền công lao động.",
    "Tiền bồi thường thiệt hại.",
    "Thuế và các khoản phải nộp khác vào ngân sách nhà nước.",
    "Các khoản nợ khác đối với cá nhân, pháp nhân.",
    "Tiền phạt.",
    "Các chi phí khác.",
)
ARTICLE_TEXT = "\n".join((PREAMBLE, *(f"{number}. {text}" for number, text in enumerate(PRIORITIES, 1))))


@pytest.fixture(scope="module")
def art658_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("art658") / "corpus.db"
    build_vietlaw_db(path)
    return path


def test_article_658_seed_has_official_source_and_clauses():
    source = (CANONICAL / "canonical_statutes_2026.json").read_bytes()
    laws = json.loads(source)["documents"]
    civil = next(law for law in laws if law["code"] == "BLDS2015")
    [article] = (art for art in civil["articles"] if art["article_number"] == 658)
    assert article["full_text"].splitlines() == ARTICLE_TEXT.splitlines()
    assert article["title"] == TITLE
    assert article["verification_status"] == "verified_official"
    assert article["verification_source"] == SOURCE
    audit = json.loads((CANONICAL / "art658_source_audit.json").read_bytes())
    assert audit["source_url"] == GATEWAY
    assert audit["official_number"] == civil["official_number"] == "91/2015/QH13"
    assert audit["effective_from"] == civil["effective_from"] == "2017-01-01"
    assert audit["title_and_text_sha256"] == sha256(f"{TITLE}\n{ARTICLE_TEXT}".encode()).hexdigest()
    manifest = json.loads((CANONICAL / "seed_manifest.json").read_bytes())
    assert manifest["statutes_sha256"] == sha256(source.replace(b"\r\n", b"\n")).hexdigest()


def test_article_658_fresh_corpus_keeps_ordered_clause_ids(art658_db):
    with CorpusStore(art658_db) as store:
        article = store.get_doc_by_id(ARTICLE_ID)
        assert article.title == TITLE
        assert article.content == ARTICLE_TEXT
        assert article.source_doc == "91/2015/QH13"
        assert article.effective_date == "2017-01-01"
        assert article.verification_status == "verified_official"
        assert article.verification_source == SOURCE

        clauses = store.get_clauses_for_article(ARTICLE_ID)
        assert [clause.clause_number for clause in clauses] == list(range(11))
        assert clauses[0].content.endswith(PREAMBLE)
        for number, (clause, expected) in enumerate(zip(clauses[1:], PRIORITIES), 1):
            clause_id = f"{ARTICLE_ID}_K{number}"
            assert clause.clause_id == clause_id
            assert clause.content == f"[BLDS2015 - Điều 658 - Khoản {number}] {expected}"
            assert store.get_clause_by_id(clause_id) == clause
        assert store.get_clause_by_id(f"{ARTICLE_ID}_K11") is None


@pytest.mark.parametrize("law_reference", ["BLDS 2015", "Bộ luật Dân sự 2015"])
def test_article_658_alias_routes_to_exact_priority(art658_db, law_reference):
    parsed = parse_legal_query(f"Khoản 4 Điều 658 {law_reference} quy định gì?")
    [reference] = parsed.citations
    assert reference.law_code == "BLDS2015"
    assert (reference.article_number, reference.clause_number) == (658, 4)
    with CorpusStore(art658_db) as store:
        [article] = store.exact_article_lookup(reference.law_code, reference.article_number,
                                               clause_number=reference.clause_number)
        assert article.doc_id == ARTICLE_ID
        assert article.exact_match
        assert normalize_for_search(PRIORITIES[3]) in normalize_for_search(article.content)
