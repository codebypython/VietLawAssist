"""Verify statutory points against the cited clause before accepting evidence."""
import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import audit_citations_against_corpus
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from engine.tests.cloud_corpus_fixture import build_pinned_corpus


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    return build_pinned_corpus(tmp_path_factory.mktemp("citation-points") / "law.db")


@pytest.mark.parametrize("mode", list(ArchetypeMode))
@pytest.mark.parametrize("allowed_doc_ids", [None, {"BLDS2015_D21"}, set()])
def test_invented_point_is_never_accepted(corpus, mode, allowed_doc_ids):
    with CorpusStore(corpus) as store:
        audit = audit_citations_against_corpus(
            "Căn cứ điểm z khoản 2 Điều 21 BLDS 2015.",
            store,
            allowed_doc_ids=allowed_doc_ids,
            allow_corpus_expansion=True,
            query="Trình bày năng lực hành vi dân sự.",
            mode=mode,
        )

    assert audit["expanded_docs"] == []
    guardrail = audit["guardrail"]
    assert guardrail["total_citations"] == 1
    assert guardrail["verified_count"] == guardrail["expanded_count"] == 0
    assert guardrail["status"] == "UNSUPPORTED_REFERENCE"


@pytest.mark.parametrize(("text", "expected"), [
    ("điểm đ khoản 1 Điều 123 BLHS 2015", True),
    ("các điểm a, d và đ khoản 1 Điều 123 BLHS 2015", True),
    ("các điểm a, d và z khoản 1 Điều 123 BLHS 2015", False),
    ("điểm a và điểm z khoản 1 Điều 123 BLHS 2015", False),
    ("Điều 123 khoản 1 điểm z BLHS 2015", False),
    ("Điều 123 khoản 1 điểm đ BLHS 2015", True),
    ("**điểm z** khoản 1 Điều 123 BLHS 2015", False),
    ("điểm đ khoản 2 Điều 123 BLHS 2015", False),
    ("khoản 1 Điều 123 BLHS 2015; điểm z khoản 1 Điều 123 BLHS 2015", False),
    ("điểm z khoản 1 Điều 123 BLHS 2015; khoản 1 Điều 123 BLHS 2015", False),
    ("điểm a khoản 1 Điều 123; điểm đ khoản 1 Điều 123 BLHS 2015", True),
    ("Điều 123 BLHS 2015", True),
    ("khoản 1 Điều 123 BLHS 2015", True),
    ("Bài có điểm A. Khoản 1 Điều 123 BLHS 2015.", True),
    ("Theo quan điểm A, khoản 2 Điều 21 BLDS 2015 được áp dụng.", True),
    ("điểm d khoản 1 Điều 631 BLDS 2015", True),
    ("điểm đ khoản 1 Điều 631 BLDS 2015", False),
])
def test_point_lists_and_clause_boundaries(corpus, text, expected):
    with CorpusStore(corpus) as store:
        guardrail = audit_citations_against_corpus(text, store)["guardrail"]

    assert guardrail["total_citations"] == 1
    assert guardrail["verified_count"] == int(expected)


def test_point_validation_preserves_valid_expansion(corpus):
    with CorpusStore(corpus) as store:
        audit = audit_citations_against_corpus(
            "điểm đ khoản 1 Điều 123 BLHS 2015",
            store,
            allowed_doc_ids=set(),
            allow_corpus_expansion=True,
        )

    assert audit["guardrail"]["expanded_count"] == 1
    assert [doc.doc_id for doc in audit["expanded_docs"]] == ["BLHS2015_D123"]


def test_point_scope_does_not_leak_between_laws(corpus):
    with CorpusStore(corpus) as store:
        audit = audit_citations_against_corpus(
            "khoản 1 Điều 5 BLDS 2015; điểm a khoản 1 Điều 5 Luật Xử lý vi phạm hành chính",
            store,
        )

    guardrail = audit["guardrail"]
    assert guardrail["total_citations"] == guardrail["verified_count"] == 2
