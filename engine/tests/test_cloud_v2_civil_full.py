"""Test the complete as-enacted Civil Code and its sparse SQLite index."""

from hashlib import sha256
import json
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.backend.prompts import build_messages, detect_archetype_mode
from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.data.export_blds2015_snapshot import OFFICIAL_URL
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2


SEED = Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2/data/canonical_2026"


@pytest.fixture(scope="module")
def indexed(tmp_path_factory):
    path = tmp_path_factory.mktemp("civil_code") / "index.db"
    metadata = build_vietlaw_db(path)
    with CorpusStore(path) as store:
        yield store, metadata


def test_civil_code_matches_complete_electronic_original():
    statutes = json.loads((SEED / "canonical_statutes_2026.json").read_bytes())
    civil, = [law for law in statutes["documents"] if law["code"] == "BLDS2015"]
    assert [a["article_number"] for a in civil["articles"]] == list(range(1, 690))
    assert civil["official_number"] == "91/2015/QH13"
    assert civil["effective_from"] == "2017-01-01"
    snapshot = {**statutes, "documents": [civil]}
    encoded = (json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    audit = json.loads((SEED / "blds2015_corrections.json").read_bytes())
    assert sha256(encoded).hexdigest() == audit["snapshot_sha256"]
    assert len(statutes["documents"]) == 17


def test_original_articles_and_subdivisions_indexed(indexed):
    store, metadata = indexed
    manifest = json.loads((SEED / "seed_manifest.json").read_bytes())
    assert metadata["article_count"] == manifest["article_count"] == 875
    assert store.corpus_sha256 == manifest["corpus_logical_sha256"]
    for number in range(1, 690):
        article, = store.exact_article_lookup("BLDS2015", number)
        assert article.verification_source == OFFICIAL_URL
        assert article.verification_status == "verified_official"
        assert article.title.startswith(f"Điều {number}. ")
        assert article.content.strip()
    transition = store.get_clauses_for_article("BLDS2015_D688")
    assert {c.clause_id for c in transition} == {
        "BLDS2015_D688_K1", "BLDS2015_D688_K2",
        "BLDS2015_D688_K1_Pa", "BLDS2015_D688_K1_Pb",
        "BLDS2015_D688_K1_Pc", "BLDS2015_D688_K1_Pd",
    }


@pytest.mark.parametrize(("number", "fragment"), [
    (393, "Sự im lặng của bên được đề nghị"),
    (688, "Thời hiệu được áp dụng theo quy định của Bộ luật này"),
    (689, "ngày 01 tháng 01 năm 2017"),
])
def test_explicit_civil_article_reaches_prompt(indexed, number, fragment):
    store, _ = indexed
    question = f"Giải thích Điều {number} Bộ luật Dân sự 2015."
    mode = detect_archetype_mode(question)
    bundle = RAGPipelineV2(store).retrieve(question, mode=mode)
    assert not bundle.abstain.should_abstain
    assert bundle.evidence[0].doc_id == f"BLDS2015_D{number}"
    assert bundle.evidence[0].exact_match
    messages = build_messages(query=question, mode=mode, evidence_bundle=bundle, symbolic_anchor=None)
    assert fragment in messages[0]["content"]
    assert bundle.formatted_context in messages[0]["content"]


def test_invalid_transition_clause_still_abstains(indexed):
    store, _ = indexed
    query = "Phân tích khoản 3 Điều 688 Bộ luật Dân sự 2015."
    bundle = RAGPipelineV2(store).retrieve(query, mode=detect_archetype_mode(query))
    assert bundle.abstain.should_abstain
    assert not bundle.formatted_context


def test_missing_statute_name_cannot_disambiguate_shared_number(indexed):
    store, _ = indexed
    pipeline = RAGPipelineV2(store)
    query = "Điều 31 quy định vấn đề gì?"
    ambiguous = pipeline.retrieve(query, mode=detect_archetype_mode(query))
    assert ambiguous.abstain.should_abstain
    assert ambiguous.missing_citations
    for name, law in [("Hiến pháp 2013", "HP2013"), ("Bộ luật Dân sự 2015", "BLDS2015")]:
        named = f"Điều 31 {name} quy định vấn đề gì?"
        result = pipeline.retrieve(named, mode=detect_archetype_mode(named))
        assert result.evidence[0].doc_id == f"{law}_D31"
        assert result.evidence[0].exact_match
        assert not result.abstain.should_abstain
