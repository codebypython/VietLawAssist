"""Exercise the academic metadata trace using only synthetic source fixtures."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

import pytest

from research.v3.knowledge import academic_trace as trace
from research.v3.knowledge.inventory import SourceChanged


@pytest.fixture
def sources(tmp_path, monkeypatch):
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    paths = {
        "runtime": home / trace.DB,
        "catalog": home / trace.CATALOG,
        "seed": workspace / trace.SOURCE_FILES["F-CURRICULUM"],
        "manifest": home / "academic-snapshot/MANIFEST.json",
    }
    for path in paths.values():
        path.parent.mkdir(parents=True, exist_ok=True)

    units = [
        dict(unit_code=f"test-{index}", chapter_number=1, section_title="Fixture",
             content="Synthetic example.")
        for index in range(71)
    ]
    with closing(sqlite3.connect(paths["runtime"])) as db:
        db.execute("CREATE TABLE textbook_chunks (chunk_id, chapter_number, section_title, content)")
        db.executemany(
            "INSERT INTO textbook_chunks VALUES (:unit_code, :chapter_number, :section_title, :content)",
            units,
        )
        db.commit()
    paths["seed"].write_text(json.dumps({"units": units}), encoding="utf-8")

    def catalog(policy):
        with closing(sqlite3.connect(paths["catalog"])) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS source (id PRIMARY KEY, rights_json);
                CREATE TABLE IF NOT EXISTS node (id PRIMARY KEY, kind, key, locator, row_sha256);
                CREATE TABLE IF NOT EXISTS semantic_edge (from_id, to_id, relation);
                CREATE TABLE IF NOT EXISTS academic_law_edge (from_id, target);
            """)
            db.execute("DELETE FROM source")
            db.execute("DELETE FROM node")
            db.execute("DELETE FROM academic_law_edge")
            db.executemany(
                "INSERT INTO source VALUES (?, ?)",
                ((name, json.dumps(rights)) for name, rights in policy.items()),
            )
            db.executemany(
                "INSERT INTO node VALUES (?, 'curriculum', ?, ?, ?)",
                ((f"F-CURRICULUM:curriculum:{row['unit_code']}", row["unit_code"],
                  f"/units/{index}", trace._hash(row)) for index, row in enumerate(units)),
            )
            db.executemany(
                "INSERT INTO academic_law_edge VALUES ('F-CURRICULUM:curriculum:test-0', ?)",
                ((f"test-law-{index}",) for index in range(85)),
            )
            db.commit()
        catalog_pin = sha256(paths["catalog"].read_bytes()).hexdigest()
        paths["manifest"].write_text(
            json.dumps({"files": {"academic.sqlite": {"sha256": catalog_pin}}}),
            encoding="utf-8",
        )
        monkeypatch.setattr(trace, "CAT_PIN", catalog_pin)
        monkeypatch.setattr(trace, "SPEC_PIN", sha256(paths["manifest"].read_bytes()).hexdigest())

    decision = {
        "status": "ALLOWED",
        "scope": ["inventory_metadata"],
        "evidence_ids": ["synthetic-grant"],
    }
    policy = {
        name: {"read": dict(decision), "store": dict(decision)}
        for name in ("F-CURRICULUM", "F-LEARNING", "F-STUDY-CONCEPTS")
    }
    catalog(policy)
    monkeypatch.setattr(trace, "DB_PIN", sha256(paths["runtime"].read_bytes()).hexdigest())
    monkeypatch.setattr(trace, "SEED_PIN", sha256(paths["seed"].read_bytes()).hexdigest())
    monkeypatch.setattr(trace, "TOPICS", {})
    monkeypatch.setattr(trace, "PASSAGES", {})
    return home, workspace, paths, policy, catalog


@pytest.mark.parametrize("edit", [
    {"evidence_ids": []},
    {"valid_until_exclusive": "2000-01-01"},
    {"valid_from": "2999-01-01"},
    {"scope": "inventory_metadata"},
    {"valid_from": "2999-1-1"},
])
def test_invalid_metadata_grant_stops_before_reading_seed(sources, monkeypatch, edit):
    home, workspace, paths, policy, catalog = sources
    policy["F-LEARNING"]["store"].update(edit)
    catalog(policy)
    before = Path.read_bytes

    def read(path):
        assert path != paths["seed"], "curriculum read before grants were checked"
        return before(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="metadata permission"):
        trace.assemble(home, workspace)


def test_runtime_cards_require_covered_metadata_rights(sources):
    home, _, _, policy, catalog = sources
    policy["F-CURRICULUM"]["read"]["valid_until_exclusive"]="2020-01-01"
    catalog(policy)
    with pytest.raises(ValueError, match="metadata permission"):
        trace.cards(home)


def test_missing_source_grant_fails_closed(sources):
    home, workspace, _, policy, catalog = sources
    del policy["F-STUDY-CONCEPTS"]
    catalog(policy)
    with pytest.raises(ValueError, match="metadata permission"):
        trace.assemble(home, workspace)


@pytest.mark.parametrize("target,suffix", [
    ("runtime", "-wal"),
    ("runtime", "-shm"),
    ("runtime", "-journal"),
    ("catalog", "-wal"),
])
def test_sqlite_sidecar_is_rejected(sources, target, suffix):
    home, workspace, paths, _, _ = sources
    path = paths[target]
    path.with_name(path.name + suffix).touch()
    with pytest.raises(SourceChanged, match="sidecar"):
        trace.assemble(home, workspace)
    if target == "runtime":
        with pytest.raises(SourceChanged, match="sidecar"):
            trace.cards(home)


def test_assemble_uses_one_runtime_read(sources, monkeypatch):
    home, workspace, paths, _, _ = sources
    connections = []
    connect = sqlite3.connect

    def opened(database, **kwargs):
        db = connect(database, **kwargs)
        if database.startswith(paths["runtime"].as_uri() + "?"):
            connections.append(database)
        return db

    monkeypatch.setattr(sqlite3, "connect", opened)
    output = trace.assemble(home, workspace)
    assert len(output["rows"]) == 71
    assert connections == [paths["runtime"].as_uri() + "?mode=ro&immutable=1"]


@pytest.mark.parametrize("target", ["seed", "manifest"])
def test_parsed_json_bytes_are_pinned(sources, monkeypatch, target):
    home, workspace, paths, _, _ = sources
    before = Path.read_bytes

    def read(path):
        data = before(path)
        return data + b" " if path == paths[target] else data

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(SourceChanged, match="digest mismatch"):
        trace.assemble(home, workspace)


@pytest.mark.parametrize("target", ["runtime", "catalog", "seed", "manifest"])
def test_assemble_rechecks_each_source_after_use(sources, monkeypatch, target):
    home, workspace, paths, _, _ = sources
    classify = trace.classify
    changed = False

    def change_once(original, actual):
        nonlocal changed
        if not changed:
            changed = True
            with paths[target].open("ab") as stream:
                stream.write(b" ")
        return classify(original, actual)

    monkeypatch.setattr(trace, "classify", change_once)
    with pytest.raises(SourceChanged, match="digest mismatch"):
        trace.assemble(home, workspace)


@pytest.mark.parametrize("sidecar", [False, True])
def test_cards_rechecks_runtime_after_use(sources, monkeypatch, sidecar):
    home, _, paths, _, _ = sources
    runtime = paths["runtime"]

    def change(*_):
        if sidecar:
            runtime.with_name(runtime.name + "-journal").touch()
        else:
            with runtime.open("ab") as stream:
                stream.write(b" ")

    monkeypatch.setattr(trace, "span", change)
    with pytest.raises(SourceChanged, match="sidecar" if sidecar else "digest mismatch"):
        trace.cards(home)
