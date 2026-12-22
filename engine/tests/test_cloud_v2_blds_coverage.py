"""Keep verified BLDS articles available through SQLite and FTS."""

from hashlib import sha256
import json
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


CANONICAL = Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2/data/canonical_2026"
OFFICIAL_URL = "https://vbpl.vn/van-ban/chi-tiet/bo-luat-dan-su-so-91-2015-qh13--95942"
EXPECTED = {
    149: ("Thời hiệu", {1: "Thời hiệu là thời hạn do luật quy định", 2: "Tòa án chỉ áp dụng quy định về thời hiệu theo yêu cầu"}),
    212: ("Sở hữu chung của các thành viên gia đình", {1: "Tài sản của các thành viên gia đình", 2: "nguồn thu nhập chủ yếu của gia đình"}),
    328: ("Đặt cọc", {1: "để bảo đảm giao kết hoặc thực hiện hợp đồng", 2: "thì phải trả cho bên đặt cọc tài sản đặt cọc và một khoản tiền tương đương"}),
    335: ("Bảo lãnh", {1: "sẽ thực hiện nghĩa vụ thay cho bên có nghĩa vụ", 2: "không có khả năng thực hiện nghĩa vụ bảo lãnh"}),
    430: ("Hợp đồng mua bán tài sản", {0: "bên bán chuyển quyền sở hữu tài sản cho bên mua"}),
    439: ("Trách nhiệm giao tài sản không đúng chủng loại", {0: "tài sản được giao không đúng chủng loại", 1: "Nhận và thanh toán", 2: "Yêu cầu giao tài sản đúng chủng loại", 3: "Hủy bỏ hợp đồng và yêu cầu bồi thường thiệt hại"}),
    619: ("Việc thừa kế của những người có quyền thừa kế di sản của nhau mà chết cùng thời điểm", {0: "trừ trường hợp thừa kế thế vị"}),
    662: ("Phân chia di sản trong trường hợp có người thừa kế mới hoặc có người thừa kế bị bác bỏ quyền thừa kế", {1: "không thực hiện việc phân chia lại di sản bằng hiện vật", 2: "phải trả lại di sản"}),
}


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    directory = tmp_path_factory.mktemp("blds_coverage")
    first_path = directory / "corpus.db"
    second_path = directory / "corpus-check.db"
    first = build_vietlaw_db(first_path)
    second = build_vietlaw_db(second_path)
    return first_path, first, second


def test_blds_seed_reproduces_audited_article_hashes_and_manifest():
    statute_bytes = (CANONICAL / "canonical_statutes_2026.json").read_bytes().replace(b"\r\n", b"\n")
    laws = json.loads(statute_bytes)["documents"]
    civil = next(law for law in laws if law["code"] == "BLDS2015")
    assert civil["official_number"] == "91/2015/QH13"
    assert civil["effective_from"] == "2017-01-01"
    audit = json.loads((CANONICAL / "blds2015_coverage_source_audit.json").read_bytes())
    assert audit["source_url"] == OFFICIAL_URL
    assert audit["source_sha256"] == "bfe7cd00ac5dff68a2d8dede284f7289cffaaf31bc1f20336005a54fdf54364a"
    assert set(audit["articles"]) == {str(number) for number in EXPECTED}
    for number in EXPECTED:
        [article] = [article for article in civil["articles"] if article["article_number"] == number]
        assert article["verification_status"] == "verified_official"
        assert article["verification_source"] == OFFICIAL_URL
        assert sha256(f'{article["title"]}\n{article["full_text"]}'.encode()).hexdigest() == (
            audit["articles"][str(number)]["title_and_text_sha256"]
        )
    manifest = json.loads((CANONICAL / "seed_manifest.json").read_bytes())
    assert manifest["statutes_sha256"] == sha256(statute_bytes).hexdigest()
    assert manifest["article_count"] == sum(len(law["articles"]) for law in laws)


@pytest.mark.parametrize("number", EXPECTED)
def test_verified_blds_articles_are_readable_and_indexed(database, number):
    path, _, _ = database
    title, expected_sections = EXPECTED[number]
    with CorpusStore(path) as corpus:
        [article] = corpus.exact_article_lookup("BLDS2015", number)
        assert article.title == f"Điều {number}. {title}"
        assert article.source_doc == "91/2015/QH13"
        assert article.effective_date == "2017-01-01"
        assert article.verification_status == "verified_official"
        assert article.verification_source == OFFICIAL_URL
        assert article.doc_id in {
            result.doc_id for result in corpus.search_fts_articles(title, law_filter="BLDS2015", top_k=10)
        }
        sections = {clause.clause_number: clause.content for clause in corpus.get_clauses_for_article(article.doc_id)}
        assert set(sections) == set(expected_sections)
        for number, fragment in expected_sections.items():
            assert fragment in sections[number]
        if article.article_number == 439:
            assert "\nTrường hợp tài sản gồm nhiều chủng loại" in article.content


def test_blds_corpus_build_hash_is_stable(database):
    path, first, second = database
    manifest = json.loads((CANONICAL / "seed_manifest.json").read_bytes())
    with CorpusStore(path) as corpus:
        assert first["corpus_sha256"] == second["corpus_sha256"] == corpus.corpus_sha256
    assert first["corpus_sha256"] == manifest["corpus_logical_sha256"]
    assert first["corpus_sha256"] != "75ebc135c9567a8450c04f8dc815085c03ababc2afed29e3218bf5b68f87513f"
