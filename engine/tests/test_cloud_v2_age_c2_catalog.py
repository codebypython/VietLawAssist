"""Detect drift between the age solver's catalogue and verified D12 in C2."""
import re

from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import ART_12_CLAUSE_2_CATALOG


def test_article_12_catalogue_matches_verified_official_clause(tmp_path):
    db = tmp_path / "vietlaw_v2.db"
    build_vietlaw_db(db)
    with CorpusStore(db) as store:
        clause, = store.exact_article_lookup("BLHS2015", 12, clause_number=2)
        retained, = store.exact_article_lookup("BLHS2015", 180)
    assert clause.verification_status == "verified_official"
    assert retained.verification_status == "verified_official"
    _, separator, list_text = clause.content.partition("một trong các điều")
    assert separator
    official = re.findall(r"\b\d+\b", list_text)
    assert len(official) == len(set(official)) == 28
    assert set(map(int, official)) == set(ART_12_CLAUSE_2_CATALOG)
