"""C2 AGE profile must be narrower than allowing arbitrary metadata drift."""
from contextlib import closing
import shutil
import sqlite3

import pytest

from VietLawAssist_Cloud_V2.tests.corpus_release import assert_law180_snapshot


def _same_count_copy(built_dbs, tmp_path, sql):
    path = tmp_path / "altered.db"
    shutil.copyfile(built_dbs["vietlaw_db"], path)
    with closing(sqlite3.connect(path)) as db:
        before = db.execute("SELECT COUNT(*) FROM articles").fetchone()
        logical = db.execute("SELECT value FROM corpus_metadata WHERE key='corpus_sha256'").fetchone()
        assert db.execute(sql).rowcount == 1
        assert db.execute("SELECT COUNT(*) FROM articles").fetchone() == before == (264,)
        assert db.execute("SELECT value FROM corpus_metadata WHERE key='corpus_sha256'").fetchone() == logical
        db.commit()
    return path


def test_law180_age_profile_is_explicit_and_historical_default_stays_strict(built_dbs, tmp_path):
    new = built_dbs["vietlaw_db"]
    with pytest.raises(AssertionError, match="Historical P6-05 rows changed: articles"):
        assert_law180_snapshot(new)
    assert len(assert_law180_snapshot(new, allow_verified_d12=True)) == 335
    closed = _same_count_copy(
        built_dbs, tmp_path,
        "UPDATE articles SET verification_status='curated_unverified', verification_source='' WHERE id='BLHS2015_D12'",
    )
    assert len(assert_law180_snapshot(closed)) == 335
    with pytest.raises(AssertionError, match="D12 does not have the approved metadata"):
        assert_law180_snapshot(closed, allow_verified_d12=True)


@pytest.mark.parametrize(("sql", "error"), [
    ("UPDATE articles SET source_doc='sai trường không được phép' WHERE id='BLHS2015_D12'",
     "Historical P6-05 rows changed: articles"),
    ("UPDATE articles SET verification_source='sai điều khác' WHERE id='BLHS2015_D11'",
     "Historical P6-05 rows changed: articles"),
    ("UPDATE articles SET verification_source='sai giá trị cho phép' WHERE id='BLHS2015_D12'",
     "D12 does not have the approved metadata"),
    ("UPDATE articles SET verification_source='sai nguồn Điều 180' WHERE id='BLHS2015_D180'",
     "LAW-180 added rows changed: articles"),
])
def test_age_profile_rejects_same_count_mutation(built_dbs, tmp_path, sql, error):
    db = _same_count_copy(built_dbs, tmp_path, sql)
    with pytest.raises(AssertionError, match=error):
        assert_law180_snapshot(db, allow_verified_d12=True)
