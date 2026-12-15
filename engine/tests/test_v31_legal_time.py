
from datetime import date, datetime, timedelta
from types import SimpleNamespace
import sqlite3

import pytest

from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from research.v3.unified import legal_corpus as legal


CHECKED = date(2026, 12, 14)
BOUNDARY = date(2027, 3, 1)
SUSPEND = date(2027, 6, 1)
RESUME = date(2027, 7, 1)
END = date(2028, 1, 1)
ARTICLE = "BLDS2015_D100"
CONTINUING = "BLDS2015_D101"
FUTURE = "BLDS2015_D102"
URL = "https://vbpl.vn/van-ban/chi-tiet/example"


def edition(instrument, start, stop, content):
    return legal.Edition(
        instrument, start, stop, content,
        legal.Verification("MATCH_NFC_WHITESPACE", URL, "fixture", {}, legal._hash(legal.normal(content))),
    )


@pytest.fixture()
def corpus(tmp_path):
    """Use the production writer and schema against a small dated fixture."""
    path = tmp_path / "versions.sqlite"
    statutory = [
        edition("original", date(2017, 1, 1), BOUNDARY,
                "1. Bản đầu áp dụng phí 10 đồng.\na) Hồ sơ màu xanh."),
        edition("amendment", BOUNDARY, SUSPEND,
                "1. Bản sửa đổi áp dụng phí 20 đồng.\na) Hồ sơ màu đỏ."),
        edition("resumption", RESUME, END,
                "1. Tiếp tục áp dụng phí 20 đồng.\na) Được bãi bỏ."),
    ]
    entries = {
        ARTICLE: statutory,
        CONTINUING: [edition("continuing", date(2017, 1, 1), None, "Mức phí cố định là 9 đồng.")],
        FUTURE: [edition("promulgated", BOUNDARY, None, "Hồ sơ điện tử bắt đầu được chấp nhận.")],
    }
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE articles (
                id TEXT PRIMARY KEY, law_code TEXT, law_name TEXT, article_number INTEGER, title TEXT, chapter TEXT
            );
            CREATE TABLE corpus_metadata (key TEXT PRIMARY KEY, value TEXT);
        """)
        articles = []
        selected = {}
        for article_id, editions in entries.items():
            law, number = article_id.split("_D")
            article = {"law_code": law, "article_number": int(number), "title": f"Điều {number}"}
            db.execute("INSERT INTO articles VALUES (?, ?, ?, ?, ?, ?)",
                       (article_id, law, "Bộ luật Dân sự", int(number), article["title"], ""))
            articles.append(article)
            audit = (article_id, "", "", "", None, None, None, None, 0, "", "", None, "", "", "", "")
            selected[law, number] = (article_id, audit, editions)
        legal._populate(db, articles, selected, (), {"legal_checked_through": CHECKED.isoformat()})
    return legal.LegalCorpus(path)


@pytest.mark.parametrize("days", [0, 1, 30, 365])
def test_open_edition_remains_available_after_data_check(corpus, days):
    day = CHECKED + timedelta(days=days)
    assert corpus.checked_through == CHECKED
    row = corpus.lookup(CONTINUING, day)
    assert row and row["instrument"] == "continuing"
    article = corpus.get_article(CONTINUING, day)
    assert article and article.content == row["unit_content"]
    assert any(hit["master_id"] == CONTINUING for hit in corpus.search("mức phí cố định", day))


@pytest.mark.parametrize("day,instrument", [
    (date(2016, 12, 31), None),
    (date(2017, 1, 1), "original"),
    (BOUNDARY - timedelta(days=1), "original"),
    (BOUNDARY, "amendment"),
    (SUSPEND - timedelta(days=1), "amendment"),
    (SUSPEND, None),
    (RESUME - timedelta(days=1), None),
    (RESUME, "resumption"),
    (END, None),
])
def test_lookup_respects_effective_intervals_even_after_data_check(corpus, day, instrument):
    result = corpus.lookup(ARTICLE, day)
    assert (result["instrument"] if result else None) == instrument
    result = corpus.get_article(ARTICLE, day)
    assert (result.source_doc if result else None) == instrument


def test_dated_rebinding_selects_amended_point_and_hides_repealed_point(corpus):
    assert corpus.lookup(ARTICLE, BOUNDARY - timedelta(days=1), clause="1", point="a")["unit_content"] == "a) Hồ sơ màu xanh."
    assert corpus.lookup(ARTICLE, BOUNDARY, clause="1", point="a")["unit_content"] == "a) Hồ sơ màu đỏ."
    assert corpus.lookup(ARTICLE, RESUME, clause="1", point="a") is None
    assert corpus.lookup(ARTICLE, RESUME, clause="1", point="a", allow_repealed=True)["unit_content"] == "a) Được bãi bỏ."
    old = corpus.get_article(ARTICLE, CHECKED)
    assert old is not None
    assert corpus.resolve(old, BOUNDARY).source_doc == "amendment"
    assert corpus.resolve(old, SUSPEND) is None
    prior = next(row for row in corpus.search("màu đỏ", BOUNDARY - timedelta(days=1)) if row["master_id"] == ARTICLE)
    assert prior["instrument"] == "original"
    current = next(row for row in corpus.search("màu đỏ", BOUNDARY) if row["master_id"] == ARTICLE)
    assert current["instrument"] == "amendment"
    assert not any(row["master_id"] == ARTICLE for row in corpus.search("màu đỏ", SUSPEND))


def test_promulgated_edition_is_only_visible_after_effective_date(corpus):
    compatibility = RetrievedDoc(
        doc_id=FUTURE, doc_type="article", title="Điều 102", content="Câu chữ trong mục lục",
        law_code="BLDS2015", article_number=102,
    )
    assert corpus.resolve(compatibility, CHECKED) is None
    assert corpus.get_article(FUTURE, CHECKED) is None
    assert corpus.lookup(FUTURE, CHECKED) is None
    assert not any(row["master_id"] == FUTURE for row in corpus.search("điện tử", CHECKED))
    assert corpus.resolve(compatibility, BOUNDARY).source_doc == "promulgated"
    assert any(row["master_id"] == FUTURE for row in corpus.search("điện tử", BOUNDARY))


@pytest.mark.parametrize("invalid", ["2026-12-15", datetime(2026, 12, 15)])
def test_lookup_retains_date_type_validation(corpus, invalid):
    with pytest.raises(ValueError, match="as_of"):
        corpus.lookup(ARTICLE, invalid)
    with pytest.raises(ValueError, match="as_of"):
        corpus.search("mức phí", invalid)
    assert corpus.get_article(ARTICLE, invalid) is None


def test_additional_receipt_accepts_verified_future_editions(monkeypatch, tmp_path):
    provider_receipt = tmp_path / "verified.json"
    provider_receipt.write_text("time fixture", encoding="utf8")
    historical = edition("original", date(2017, 1, 1), BOUNDARY, "Nội dung trước sửa đổi.")
    future = edition("enacted", BOUNDARY, None, "Nội dung đã ban hành.")
    key = ("HNGD2014", "66")
    rows = [{
        "law": key[0], "article": key[1], "title": "Điều 66", "instrument": item.instrument,
        "start": item.start.isoformat(), "end": item.through_exclusive.isoformat() if item.through_exclusive else None,
        "content": item.content, "method": item.proof.method, "url": item.proof.url,
        "evidence_journal": item.proof.reference, "locator": item.proof.location,
        "text_sha256": item.proof.text_sha256,
    } for item in (historical, future)]
    monkeypatch.setattr(legal, "import_module", lambda name: SimpleNamespace(load_editions=lambda _: {key: rows}))
    loaded, _ = legal._load_additional_editions({"law_family": provider_receipt}, {key}, set())
    assert loaded[key].editions == (historical, future)
    rows[1]["url"] = "https://example.test/fake-source"
    with pytest.raises(ValueError, match="integrity"):
        legal._load_additional_editions({"law_family": provider_receipt}, {key}, set())


def _dated_retriever(corpus, *, projected=CHECKED, rubric=()):
    from engine.tests.test_v3_retrieval import Legacy
    from VietLawAssist_Cloud_V2.rag.unified import UnifiedRetriever

    # The legacy index has a different edition and its top hit is an unrelated article.
    legacy = Legacy([corpus.get_article(CONTINUING, CHECKED)], rubric=rubric)
    legacy.store.get_doc_by_id = lambda key, doc_type=None: corpus.get_article(key, projected)
    return UnifiedRetriever(legacy, legal=corpus)


@pytest.mark.parametrize("day,query,winner,source", [
    (BOUNDARY, "Điều kiện nộp hồ sơ màu đỏ là gì?", ARTICLE, "amendment"),
    (BOUNDARY, "Nộp hồ sơ điện tử được không?", FUTURE, "promulgated"),
    (CHECKED, "Nộp hồ sơ điện tử được không?", CONTINUING, "continuing"),
    (CHECKED, "Nộp hồ sơ màu đỏ được không?", CONTINUING, "continuing"),
    (BOUNDARY, "Có chấp nhận hồ sơ màu xanh?", CONTINUING, "continuing"),
    (SUSPEND, "Có chấp nhận hồ sơ màu đỏ?", CONTINUING, "continuing"),
    (RESUME, "Có chấp nhận hồ sơ màu đỏ?", CONTINUING, "continuing"),
    (BOUNDARY, "Quy định về hồ sơ?", CONTINUING, "continuing"),
])
def test_natural_query_finds_distinctive_phrase_only_in_active_edition(corpus, day, query, winner, source):
    result = _dated_retriever(corpus).retrieve(query, as_of=day, top_k=1)
    assert [(d.doc_id, d.source_doc) for d in result.evidence] == [(winner, source)]
    assert result.telemetry["dated_phrase_ids"] == ([] if winner == CONTINUING else [winner])
    assert not result.evidence[0].exact_match
    assert result.telemetry["as_of"] == day.isoformat()


def test_new_phrase_can_also_be_in_an_older_edition(corpus):
    rag = _dated_retriever(corpus, projected=BOUNDARY)
    result = rag.retrieve("Hồ sơ màu xanh được chấp nhận khi nào?", as_of=CHECKED, top_k=1)
    assert result.evidence[0].source_doc == "original"


def test_dated_search_respects_exact_scopes_and_required_slots(corpus):
    rag = _dated_retriever(corpus, rubric=[CONTINUING])
    query = "Hồ sơ màu đỏ có được chấp nhận?"
    assert rag.retrieve(query, as_of=BOUNDARY, top_k=1).evidence[0].doc_id == CONTINUING
    query = "Điều 101 BLDS 2015 có đề cập đến hồ sơ màu đỏ không?"
    result = rag.retrieve(query, as_of=BOUNDARY, top_k=2)
    assert [d.doc_id for d in result.evidence] == [CONTINUING]
    assert result.evidence[0].exact_match


def test_dated_phrase_respects_named_law_and_question_focus(corpus):
    rag = _dated_retriever(corpus)
    query = "Hồ sơ màu đỏ có được chấp nhận theo Bộ luật Lao động 2019?"
    assert not rag.retrieve(query, as_of=BOUNDARY).telemetry["dated_phrase_ids"]
    result = rag.retrieve("Nộp hồ sơ màu đỏ. Mức phí cố định là bao nhiêu?",
                          as_of=BOUNDARY, focus="Mức phí cố định là bao nhiêu?")
    assert not result.telemetry["dated_phrase_ids"]


def test_dated_phrase_does_not_bypass_catalog_ambiguity_check(corpus, monkeypatch):
    rag = _dated_retriever(corpus)
    monkeypatch.setattr(corpus, "get_article", lambda *args: None)
    result = rag.retrieve("Hồ sơ màu đỏ có được chấp nhận?", as_of=BOUNDARY)
    assert [doc.doc_id for doc in result.evidence] == [CONTINUING]
    assert result.telemetry["dated_phrase_ids"] == []
