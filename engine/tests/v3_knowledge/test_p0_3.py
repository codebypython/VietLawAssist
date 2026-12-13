from hashlib import sha256
from pathlib import Path
import sqlite3

import pytest

from research.v3.knowledge.profiles import (
    BASE, PINNED, audit_database, build_registry, compare, fts_identity,
)

ROOT = Path.home() / ".codex" / "vietlaw-v3"
F = ROOT.parent / "worktrees" / "vla-v3-foundation" / "PBL6_VietLawAssist_Unified"


def test_frozen_sources_have_distinct_identities():
    registry = build_registry(ROOT, F)
    profiles = registry["profiles"]
    assert set(profiles) == {"P18", "F-STATUTES", "QA-FOUNDATION", "LAW180-HIST"}
    assert len({p["logical_sha256"] for p in profiles.values()}) == 4
    assert profiles["F-STATUTES"]["index"] is None
    for name, pin in PINNED.items():
        p = profiles[name]
        assert p["fixture_byte_sha256"] == pin["byte"]
        assert p["logical_sha256"] == pin["logical"]
        assert p["code_sha"] == BASE
        assert p["date_policy"]["effective_intervals"] == "[from, until_exclusive)"
        assert p["date_policy"]["event_day_required"] is True
        if p["sqlite_byte_sha256"] is not None:
            assert p["index"]["kind"] == "fts5"
            assert len(p["index"]["sha256"]) == 64
            assert p["index"]["dense_approved"] is False
            assert p["checks"]["quick_check"] == "ok"
            assert p["checks"]["foreign_key_violations"] == 0


def test_only_exact_fixtures_compare_directly():
    p = build_registry(ROOT, F)["profiles"]
    assert compare(p["P18"], p["P18"]) == "DIRECT"
    assert compare(p["LAW180-HIST"], p["QA-FOUNDATION"]) == "DISTINCT_PROFILE"
    assert compare(p["LAW180-HIST"], p["QA-FOUNDATION"], paired_ablation=True) == "CORPUS_ABLATION_ONLY"
    changed = dict(p["P18"], fixture_byte_sha256="a" * 64)
    assert compare(p["P18"], changed) == "DISTINCT_PROFILE"
    changed = dict(p["P18"], date_policy=dict(p["P18"]["date_policy"], event_day_required=False))
    assert compare(p["P18"], changed) == "DISTINCT_PROFILE"
    changed = dict(p["P18"], sqlite_byte_sha256="a" * 64)
    assert compare(p["P18"], changed) == "DISTINCT_PROFILE"
    with pytest.raises(ValueError):
        compare({}, p["P18"])


def test_byte_pin_and_pending_wal_fail_closed(tmp_path):
    source = ROOT / PINNED["LAW180-HIST"]["path"]
    path = tmp_path / "static.db"
    raw = source.read_bytes()
    path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    with pytest.raises(ValueError, match="byte"):
        audit_database(path, PINNED["LAW180-HIST"])
    path.write_bytes(raw)
    (tmp_path / "static.db-wal").touch()
    with pytest.raises(ValueError, match="sidecar"):
        audit_database(path, PINNED["LAW180-HIST"])


def test_fts_hash_changes_when_index_changes():
    with sqlite3.connect(":memory:") as db:
        for name, src in (("articles_fts", "articles"), ("textbook_fts", "textbook_chunks")):
            db.execute(f"CREATE TABLE {src}(key TEXT, content TEXT)")
            db.execute(f"CREATE VIRTUAL TABLE {name} USING fts5(key, content)")
        before = fts_identity(db)
        db.execute("INSERT INTO articles VALUES ('m1','Điều thử')")
        with pytest.raises(ValueError, match="FTS"):
            fts_identity(db)
        db.execute("INSERT INTO articles_fts VALUES ('m1','Điều thử')")
        after = fts_identity(db)
        assert before != after
        assert len(after["sha256"]) == 64
