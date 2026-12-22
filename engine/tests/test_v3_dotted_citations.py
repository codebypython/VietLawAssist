"""Keep the clause and point in bracketed citations through the answer audit."""

import pytest

from VietLawAssist_Cloud_V2.backend.source_provenance import claim_links
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import audit_citations_against_corpus
from VietLawAssist_Cloud_V2.backend.v3_chat import check_passages
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query
from engine.tests.cloud_corpus_fixture import build_pinned_corpus


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("dotted-citations") / "law.db")


@pytest.mark.parametrize(("reference", "clause", "reason"), [
    ("[BLHS2015 | Điều 123.1.đ]", 1, None),
    ("[BLHS2015 | Dieu 123.1.Đ]", 1, None),
    ("[BLHS2015 | Điều 123.1]", 1, None),
    ("[BLHS2015 | Điều 123.1.z]", 1, "MISSING_POINT_IN_CORPUS"),
    ("[BLHS2015 | Điều 123.1.zz]", 1, "MISSING_POINT_IN_CORPUS"),
    ("[BLHS2015 | Điều 123.2.đ]", 2, "MISSING_POINT_IN_CORPUS"),
    ("[BLHS2015 | Điều 123.99.đ]", 99, "MISSING_IN_CORPUS"),
    ("[LUAT2024 | Điều 123.1.đ]", 1, "MISSING_IN_CORPUS"),
])
def test_dotted_scope_and_missing_points(corpus, reference, clause, reason):
    with CorpusStore(corpus) as store:
        audited = audit_citations_against_corpus(
            f"Căn cứ {reference}.",
            store,
            allowed_doc_ids={"BLHS2015_D123"},
            allow_corpus_expansion=True,
        )["guardrail"]

    citation, = audited["citations"]
    assert citation["clause_number"] == clause
    assert citation["raw_text"] == reference
    assert citation["reason"] == reason
    assert citation["verified"] is (reason is None)


def test_law_scopes_and_repeated_reference(corpus):
    text = (
        "[BLDS2015 | Điều 5.1] và [XLVPHC2012 | Điều 5.1.a]. "
        "Khoản 1 Điều 123 BLHS 2015; [BLHS2015 | Điều 123.1.z]."
    )
    with CorpusStore(corpus) as store:
        citations = audit_citations_against_corpus(text, store)["guardrail"]["citations"]

    assert [(r["law_code"], r["article_number"], r["clause_number"], r["verified"]) for r in citations] == [
        ("BLDS2015", 5, 1, True),
        ("XLVPHC2012", 5, 1, True),
        ("BLHS2015", 123, 1, False),
    ]


def test_keep_existing_number_and_article_list_parsing():
    text = "Mức tham chiếu là 1.5 triệu đồng. Xem Điều 644, 651. [1.2] Sau đó tra Điều 652 BLDS 2015."
    parsed = parse_legal_query(text)
    assert [(r.article_number, r.clause_number) for r in parsed.citations] == [(644, None), (651, None), (652, None)]


def test_link_returns_exact_point_and_rejects_point_outside_excerpt(corpus):
    text = "Căn cứ [BLHS2015 | Điều 123.1.đ]."
    with CorpusStore(corpus) as store:
        doc, = store.exact_article_lookup("BLHS2015", 123)
        citations = audit_citations_against_corpus(text, store)["guardrail"]["citations"]

    link, = claim_links(text, citations, [doc])
    assert (link["source_id"], link["clause_number"], link["point"]) == ("BLHS2015_D123", 1, "đ")
    assert link["quote"].startswith("đ)")
    assert check_passages(text, citations, [doc]) is None
    truncated = doc.model_copy(update={"content": "1. Trích giới hạn.\na) Chỉ điểm a.", "comparison_content": None})
    assert check_passages(text, citations, [truncated])
