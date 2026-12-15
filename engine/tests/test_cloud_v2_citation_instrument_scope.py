import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import audit_citations_against_corpus
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


@pytest.fixture(scope="module")
def corpus_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("instrument_scope") / "law.db"
    build_vietlaw_db(path)
    return path


@pytest.mark.parametrize("expand", [False, True])
def test_explicit_unknown_instrument_never_borrows_known_law(corpus_path, expand):
    answer = (
        "Theo Điều 644 của Thông tư số 78/2026/TT-BTP, A có quyền.\n"
        "Điều 651 BLDS 2015 quy định thứ tự."
    )
    with CorpusStore(corpus_path) as store:
        result = audit_citations_against_corpus(
            answer,
            store,
            allowed_doc_ids={"BLDS2015_D644", "BLDS2015_D651"},
            allow_corpus_expansion=expand,
        )
    refs = {item["article_number"]: item for item in result["guardrail"]["citations"]}
    assert refs[644]["status"] == "UNSUPPORTED_REFERENCE"
    assert refs[644]["reason"] == "INSTRUMENT_NUMBER_MISMATCH"
    assert "78/2026/TT-BTP" in refs[644]["label"]
    assert refs[651]["article_id"] == "BLDS2015_D651"
    assert not result["expanded_docs"]


@pytest.mark.parametrize(
    ("number", "expected"),
    [("91/2015/QH13", "REFERENCE_EXISTS"), ("92/2015/QH13", "UNSUPPORTED_REFERENCE")],
)
def test_explicit_official_number_agrees_with_named_law(corpus_path, number, expected):
    answer = f"Căn cứ **khoản 1 Điều 644 Bộ luật Dân sự số {number}**."
    with CorpusStore(corpus_path) as store:
        report = audit_citations_against_corpus(answer, store)["guardrail"]
    assert report["status"] == expected


def test_numbered_instruments_do_not_cross_adjacent_law_scopes(corpus_path):
    answer = (
        "Khoản 1 Điều 644 Bộ luật Dân sự số 91/2015/QH13 và "
        "Điều 9 Bộ luật Hình sự số 100/2015/QH13."
    )
    with CorpusStore(corpus_path) as store:
        report = audit_citations_against_corpus(
            answer, store, allowed_doc_ids={"BLDS2015_D644", "BLHS2015_D9"},
        )["guardrail"]
    assert report["status"] == "REFERENCE_EXISTS"
    assert {r["article_id"] for r in report["citations"]} == {"BLDS2015_D644", "BLHS2015_D9"}


def test_repeated_article_cannot_hide_explicit_mismatch(corpus_path):
    answer = (
        "Điều 644 BLDS quy định vấn đề A. "
        "Điều 644 của Thông tư 78/2026/TT-BTP quy định vấn đề B."
    )
    with CorpusStore(corpus_path) as store:
        report = audit_citations_against_corpus(answer, store)["guardrail"]
    assert report["status"] == "UNSUPPORTED_REFERENCE"
    assert report["unverified_citations"]



@pytest.mark.parametrize(
    ("number", "status"),
    [("91/2015/QH13", "CORPUS_VERIFIED_EXPANDED"), ("92/2015/QH13", "UNSUPPORTED_REFERENCE")],
)
def test_instrument_validation_preserves_existing_expansion_policy(corpus_path, number, status):
    answer = f"Căn cứ khoản 1 Điều 644 Bộ luật Dân sự số {number}."
    with CorpusStore(corpus_path) as store:
        result = audit_citations_against_corpus(
            answer, store, allowed_doc_ids=set(), allow_corpus_expansion=True,
        )
    ref, = result["guardrail"]["citations"]
    assert ref["status"] == status
    assert result["guardrail"]["expanded_count"] == len(result["expanded_docs"])
    assert bool(result["expanded_docs"]) == ref["verified"]
