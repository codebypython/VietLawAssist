import sqlite3

from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


def test_curated_criminal_code_articles_are_indexed(tmp_path):
    path = tmp_path / "vietlaw_v2.db"
    build_vietlaw_db(path)
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        for number, count in [(134, 6), (173, 5), (174, 5)]:
            clauses = db.execute(
                "SELECT DISTINCT clause_number FROM article_clauses WHERE article_id = ? ORDER BY clause_number",
                (f"BLHS2015_D{number}",),
            ).fetchall()
            assert clauses == [(ordinal,) for ordinal in range(1, count + 1)]

        def content(suffix):
            row = db.execute(
                "SELECT content FROM article_clauses WHERE clause_id = ?",
                (f"BLHS2015_D{suffix}",),
            ).fetchone()
            return row[0] if row else None

        assert "05 năm đến 10 năm" in content("134_K3")
        assert "Tài sản là di vật, cổ vật." in content("173_K1_Pđ")
        assert "Lợi dụng thiên tai, dịch bệnh." in content("173_K3_Pb")
        assert "07 năm đến 15 năm" in content("174_K3")
        assert "Lợi dụng thiên tai, dịch bệnh." in content("174_K3_Pc")
        for removed in ["174_K2_Pg", "174_K3_Pb", "174_K4_Pb"]:
            assert content(removed) is None

    with CorpusStore(path) as store:
        for number in [134, 173, 174]:
            [article] = store.exact_article_lookup("BLHS2015", number, clause_number=3)
            assert article.doc_id == f"BLHS2015_D{number}"
