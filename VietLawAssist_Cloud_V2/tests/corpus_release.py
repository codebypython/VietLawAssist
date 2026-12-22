"""Check the LAW-180 build and its unchanged P6-05 subset."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from VietLawAssist_Cloud_V2.data.build_databases import compute_corpus_sha256


LAW180_ARTICLE_ID = "BLHS2015_D180"
LAW180_CORPUS_SHA = "f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562"
P605_SNAPSHOT_PATH = (
    Path(__file__).resolve().parents[1] / "data/canonical_2026/p605_snapshot_2026-12-11.json"
)

# Frozen full-row digests from the independent read-only B vs. LAW-180 replay
# (law180_coordinator/clean_lf/prompt_capture/law180_replay.json).
# These cover metadata such as verification status that the logical SHA omits.
_RELEASE_TABLES = (
    ("articles", "id", "articles", 264, {LAW180_ARTICLE_ID},
     "b506875a530def21124cdb6d433c572deebefe4191311d0863532d1d93b82dc0"),
    ("article_clauses", "clause_id", "clause_rows", 1162,
     {"BLHS2015_D180_K1", "BLHS2015_D180_K2"},
     "9aff2dfe39949220e645c08515bd890410c3fe6714d483b3c7ad5dd8ec4d8847"),
    ("textbook_chunks", "chunk_id", "textbook_chunks", 71, set(),
     "73ed58b461ed66859d416bf0a0300138e76d4d65a07c793ebc9d2a16b4053f6a"),
)


_D12_HISTORICAL_METADATA = {"verification_status": "curated_unverified", "verification_source": ""}
_D12_APPROVED_AGE_METADATA = {
    "verification_status": "verified_official",
    "verification_source": "135/VBHN-VPQH (Cổng Chính phủ, Điều 12; khoản 2 theo Luật 12/2017/QH14)",
}
_LAW180_ADDED_FULL_ROW_DIGESTS = {
    "BLHS2015_D180": "c54d5ae2e8adc63aecc2db1296c6aa99e796814b629485580dcad7ab8a9d8019",
    "BLHS2015_D180_K1": "fc335e1db0a8a0ca42f8d62455f1a76c324f5d7216ad0f08690c10b59c402c08",
    "BLHS2015_D180_K2": "44ba20552573ec3d56a55a0b7f8996d48d79e501073aaff1a118227840f3707d",
}


def _restore_historical_d12(row: sqlite3.Row) -> tuple:
    observed = {column: row[column] for column in _D12_APPROVED_AGE_METADATA}
    assert observed == _D12_APPROVED_AGE_METADATA, "D12 does not have the approved metadata"
    return tuple(_D12_HISTORICAL_METADATA.get(column, row[column]) for column in row.keys())


def _digest_json(value: object) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _logical_sha(rows: dict[str, list[dict]]) -> str:
    return compute_corpus_sha256(rows["articles"], rows["textbook_chunks"], rows["article_clauses"])


def assert_law180_snapshot(db_path: Path, *, allow_verified_d12: bool = False) -> set[str]:
    """Check frozen rows, with explicit opt-in for the two approved AGE metadata values."""

    p605 = json.loads(P605_SNAPSHOT_PATH.read_text(encoding="utf-8"))
    current = {}
    historical = {}
    added_metadata_digests = {}
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        for table, key, section, count, added_ids, expected_digest in _RELEASE_TABLES:
            rows = conn.execute(f"SELECT * FROM {table} ORDER BY {key}").fetchall()
            assert len(rows) == count, f"LAW-180 row count changed: {table}"
            assert added_ids <= {row[key] for row in rows}, f"LAW-180 keys missing: {table}"
            old_rows = [row for row in rows if row[key] not in added_ids]
            assert len(old_rows) == p605[section]
            keyed_digests = {}
            for row in old_rows:
                values = tuple(row)
                if allow_verified_d12 and table == "articles" and row[key] == "BLHS2015_D12":
                    values = _restore_historical_d12(row)
                keyed_digests[row[key]] = _digest_json(values)
            if allow_verified_d12 and added_ids:
                added_metadata_digests[table] = (
                    {row[key]: _digest_json(tuple(row)) for row in rows if row[key] in added_ids},
                    {row_id: _LAW180_ADDED_FULL_ROW_DIGESTS[row_id] for row_id in added_ids},
                )
            # The replay escapes non-ASCII clause IDs in the enclosing key map.
            serialized = json.dumps(keyed_digests, sort_keys=True, separators=(",", ":"))
            actual_digest = sha256(serialized.encode("utf-8")).hexdigest()
            assert actual_digest == expected_digest, f"Historical P6-05 rows changed: {table}"
            current[table] = [dict(row) for row in rows]
            historical[table] = [dict(row) for row in old_rows]

        reported_sha = conn.execute(
            "SELECT value FROM corpus_metadata WHERE key = 'corpus_sha256'"
        ).fetchone()
    assert _logical_sha(historical) == p605["corpus_sha256"]
    assert _logical_sha(current) == LAW180_CORPUS_SHA, "LAW-180 logical corpus SHA changed"
    assert reported_sha is not None and reported_sha[0] == LAW180_CORPUS_SHA
    for table, (observed, expected) in added_metadata_digests.items():
        assert observed == expected, f"LAW-180 added rows changed: {table}"
    return {row["id"] for row in current["articles"]} | {
        row["chunk_id"] for row in current["textbook_chunks"]
    }
