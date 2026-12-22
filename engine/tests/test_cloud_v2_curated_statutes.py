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
            assert article.verification_status == "verified_official"

        [d13] = store.exact_article_lookup("BLHS2015", 13)
        assert "rượu, bia" in d13.title.lower()
        assert "rượu, bia" in d13.content.lower()
        assert d13.verification_status == "verified_official"

        [d26] = store.exact_article_lookup("BLHS2015", 26)
        assert "mệnh lệnh" in d26.title.lower()
        assert "lực lượng vũ trang nhân dân" in d26.content.lower()
        assert d26.verification_status == "verified_official"

        [d175] = store.exact_article_lookup("BLHS2015", 175, clause_number=5)
        assert "4.000.000 đồng" in d175.content
        assert d175.verification_status == "verified_official"

        [d250] = store.exact_article_lookup("BLHS2015", 250, clause_number=4)
        assert "03 năm đến 07 năm" in d250.content
        assert "20 năm hoặc tù chung thân" in d250.content
        assert d250.verification_status == "verified_official"

        [d252] = store.exact_article_lookup("BLHS2015", 252, clause_number=5)
        assert "15 năm đến 20 năm hoặc tù chung thân" in d252.content
        assert d252.verification_status == "verified_official"

        [d287] = store.exact_article_lookup("BLHS2015", 287, clause_number=3)
        assert "hệ thống thông tin tài chính, ngân hàng" in d287.content
        assert d287.verification_status == "verified_official"

        [d644] = store.exact_article_lookup("BLDS2015", 644)
        assert d644.verification_status == "verified_official"
        assert d644.verification_source == (
            "https://vbpl.vn/van-ban/chi-tiet/bo-luat-dan-su-so-91-2015-qh13--95942"
        )
        assert "hai phần ba suất" in d644.content

        [civil_capacity] = store.exact_article_lookup("BLDS2015", 16)
        assert civil_capacity.verification_status == "verified_official"
        assert "Năng lực pháp luật dân sự" in civil_capacity.title

        [unverified] = store.exact_article_lookup("BLHS2015", 132)
        assert unverified.verification_status == "curated_unverified"


def test_runtime_data_db_and_dense_index_are_synced():
    from pathlib import Path
    import numpy as np
    from VietLawAssist_Cloud_V2.rag.dense_index import DenseIndex

    rt = Path("VietLawAssist_Cloud_V2/runtime_data")
    db_path = rt / "vietlaw_v2.db"
    idx_dir = rt / "indices"
    with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    with CorpusStore(db_path) as store:
        idx = DenseIndex.load(idx_dir, store.corpus_sha256)
        assert idx.doc_count == 334
        assert idx.embedding_dim == 1024
        norms = np.linalg.norm(idx._embeddings, axis=1)
        assert np.allclose(norms, 1.0, atol=1e-3)
