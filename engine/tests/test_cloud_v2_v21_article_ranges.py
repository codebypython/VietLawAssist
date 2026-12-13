"""Regression checks for exact citation lookup of short article ranges."""
import pytest

from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


def _references(question):
    return [(ref.law_code, ref.article_number, ref.clause_number)
            for ref in parse_legal_query(question).citations]


@pytest.mark.parametrize("dash", ["-", "‐", "‑", "‒", "–", "—", "−"])
def test_article_range_preserves_law_and_original_citation(dash):
    citation = f"Điều 494 {dash} 496"
    parsed = parse_legal_query(f"Phân tích {citation} BLDS 2015.")
    assert [(ref.law_code, ref.article_number, ref.raw_match) for ref in parsed.citations] == [
        ("BLDS2015", number, citation) for number in (494, 495, 496)
    ]


def test_article_range_keeps_separate_laws_and_clauses():
    assert _references(
        "Đối chiếu Điều 494–496 Bộ luật Dân sự 2015 và khoản 1 Điều 173 BLHS 2015."
    ) == [
        ("BLDS2015", 494, None), ("BLDS2015", 495, None), ("BLDS2015", 496, None),
        ("BLHS2015", 173, 1),
    ]


def test_historical_range_preserves_edition():
    parsed = parse_legal_query("Điều 494–496 Bộ luật Dân sự năm 2005")
    assert parsed.historical_laws == ["BLDS2005"]
    assert [(ref.law_code, ref.article_number) for ref in parsed.citations] == [
        ("BLDS2005", number) for number in (494, 495, 496)
    ]


def test_article_ranges_mix_with_lists_and_remove_duplicates():
    assert _references("Điều 494–Điều 496, 495 và 498 BLDS 2015") == [
        ("BLDS2015", number, None) for number in (494, 495, 496, 498)
    ]


@pytest.mark.parametrize("query", [
    "Các khoản 1, 2 Điều 12–13 và 15 BLHS 2015.",
    "Điều 12–13 và 15 khoản 1, 2 BLHS 2015.",
])
def test_explicit_clause_list_keeps_scope_across_range(query):
    assert _references(query) == [
        ("BLHS2015", article, clause) for article in (12, 13, 15) for clause in (1, 2)
    ]


@pytest.mark.parametrize("query", [
    "Năm 2015–2016, người 14–16 tuổi mượn 494–496 triệu đồng, theo BLDS 2015?",
    "Điều 496–494 BLDS 2015",
    "Điều 494–504 BLDS 2015",
    "Điều 1–99999 BLDS 2015",
    "Điều 12–13–14 BLDS 2015",
    "Điều 14–16 tuổi",
    "Điều 2015–2016 năm",
    "Điều 494–496 triệu đồng",
])
def test_parser_ignores_non_article_and_invalid_ranges(query):
    assert not parse_legal_query(query).citations


def test_article_range_allows_ten_articles_and_keeps_independent_valid_references():
    assert _references("Điều 12–21 và 100–200 BLHS 2015") == [
        ("BLHS2015", number, None) for number in range(12, 22)
    ]


def test_article_range_survives_exact_lookup_in_development_corpus(tmp_path):
    path = tmp_path / "corpus.db"
    build_vietlaw_db(path)
    with CorpusStore(path) as store:
        result = RAGPipelineV2(store).retrieve("Điều 494–496 BLDS 2015 quy định gì?")

    assert result.missing_citations == []
    assert not result.abstain.should_abstain
    assert {doc.doc_id for doc in result.evidence if doc.exact_match} == {
        "BLDS2015_D494", "BLDS2015_D495", "BLDS2015_D496",
    }
