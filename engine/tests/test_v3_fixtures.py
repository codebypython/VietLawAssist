from pathlib import Path

import pytest

from research.v3.unified import fixtures


@pytest.fixture
def layout(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    source = tmp_path / "qa"
    repo.mkdir()
    source.mkdir()
    path = "engine/data/db/law_corpus.db"
    payload = b"known-public-fixture"
    digest = fixtures.sha256_bytes(payload)
    spec = {path: digest}
    monkeypatch.setattr(fixtures, "PINNED_INPUTS", spec)
    monkeypatch.setattr(fixtures, "assert_ignored", lambda root, rel: None)
    source_file = source / path
    source_file.parent.mkdir(parents=True)
    source_file.write_bytes(payload)
    return repo, source, path, payload, spec


def test_prepares_only_verified_fixture_and_reuses_an_identical_copy(layout):
    repo, source, path, payload, spec = layout
    (source / "unlisted.sqlite").write_bytes(b"account-data")
    assert fixtures.prepare(repo, source) == {path: {"sha256": spec[path], "status": "copied"}}
    assert (repo / path).read_bytes() == payload
    assert not (repo / "unlisted.sqlite").exists()
    assert fixtures.prepare(repo, source)[path]["status"] == "present"


def test_refuses_mismatched_source_before_writing(layout):
    repo, source, path, _, _ = layout
    (source / path).write_bytes(b"unexpected-content")
    with pytest.raises(fixtures.FixtureError, match="source SHA-256"):
        fixtures.prepare(repo, source)
    assert not list(repo.iterdir())


def test_refuses_mismatched_existing_destination_without_overwriting(layout):
    repo, source, path, _, _ = layout
    target = repo / path
    target.parent.mkdir(parents=True)
    target.write_bytes(b"other-version")
    with pytest.raises(fixtures.FixtureError, match="existing SHA-256"):
        fixtures.prepare(repo, source)
    assert target.read_bytes() == b"other-version"


def test_validates_every_entry_before_copying(layout):
    repo, source, _, _, spec = layout
    spec["engine/app/data/missing.db"] = fixtures.sha256_bytes(b"placeholder")
    with pytest.raises(fixtures.FixtureError, match="missing"):
        fixtures.prepare(repo, source)
    assert not list(repo.iterdir())


def test_refuses_unignored_destinations(layout, monkeypatch):
    repo, source, _, _, _ = layout

    def require_ignore(root: Path, rel: str) -> None:
        raise fixtures.FixtureError("destination is not ignored")

    monkeypatch.setattr(fixtures, "assert_ignored", require_ignore)
    with pytest.raises(fixtures.FixtureError, match="destination is not ignored"):
        fixtures.prepare(repo, source)
    assert not list(repo.iterdir())


def test_checks_destination_path_containment(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    with pytest.raises(fixtures.FixtureError, match="outside"):
        fixtures.contained_file(root, "../unrelated.sqlite")
