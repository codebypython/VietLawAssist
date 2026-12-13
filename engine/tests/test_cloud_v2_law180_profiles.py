"""Keep the canonical build and the immutable LAW-180 release independently testable."""
from hashlib import sha256
import json

import pytest

from VietLawAssist_Cloud_V2.data.build_databases import (
    DEFAULT_CANONICAL_DIR,
    build_vietlaw_db,
)
from VietLawAssist_Cloud_V2.tests.corpus_release import LAW180_CORPUS_SHA, assert_law180_snapshot


def test_current_corpus_is_deterministic_and_cannot_pass_as_law180(tmp_path):
    manifest = json.loads((DEFAULT_CANONICAL_DIR / "seed_manifest.json").read_bytes())
    for kind in ("statutes", "curriculum"):
        seed = DEFAULT_CANONICAL_DIR / f"canonical_{kind}_2026.json"
        assert sha256(seed.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == manifest[f"{kind}_sha256"]

    first = build_vietlaw_db(tmp_path / "first.db")
    second = build_vietlaw_db(tmp_path / "second.db")
    assert first["corpus_sha256"] == second["corpus_sha256"] == manifest["corpus_logical_sha256"]
    assert first["corpus_sha256"] != LAW180_CORPUS_SHA
    assert first["article_count"] == second["article_count"] == manifest["article_count"]
    assert first["textbook_chunk_count"] == second["textbook_chunk_count"] == manifest["curriculum_unit_count"]
    assert first["clause_count"] == second["clause_count"] == 3114
    with pytest.raises(AssertionError, match="LAW-180 row count changed: articles"):
        assert_law180_snapshot(tmp_path / "first.db", allow_verified_d12=True)


@pytest.mark.parametrize("kind", ["statutes", "curriculum"])
def test_law180_inputs_reject_drift_before_build(tmp_path, kind):
    from VietLawAssist_Cloud_V2.tests.law180_inputs import law180_sources

    paths = law180_sources()
    for source in paths.values():
        target = tmp_path / source.name
        target.write_bytes(source.read_bytes())
    changed = tmp_path / f"canonical_{kind}_2026.json"
    changed.write_bytes(changed.read_bytes() + b" ")
    with pytest.raises(ValueError, match=changed.name):
        law180_sources(tmp_path)
    changed.unlink()
    with pytest.raises(FileNotFoundError, match=changed.name):
        law180_sources(tmp_path)
