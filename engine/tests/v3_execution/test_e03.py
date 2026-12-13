from copy import deepcopy
from pathlib import Path

import pytest

from research.v3.execution.profiles import (
    ProfileError,
    checked_file,
    comparison_kind,
    run_claim,
    validate_baseline_lock,
    validate_document_order,
    validate_run_claim,
)


@pytest.fixture
def registry():
    profiles = {}
    for name, digit in (("QA-FOUNDATION", "1"), ("LAW180-HIST", "2")):
        profiles[name] = {
            "corpus_id": name,
            "release_id": name.lower(),
            "fixture_id": f"{name.lower()}@{digit * 16}",
            "fixture_byte_sha256": digit * 64,
            "sqlite_byte_sha256": digit * 64,
            "logical_sha256": ("a" if digit == "1" else "b") * 64,
            "schema_version": "2.2.0",
            "rights_policy_id": "audit-only",
            "purpose": "offline_replay",
            "source_snapshot": {"zone": "fixture", "path": f"{name}.db"},
            "code_sha": "d" * 40,
            "builder": {"sha256": "f" * 64},
            "counts": {"articles": 4},
            "index": {"sha256": "c" * 64, "kind": "fts5"},
            "cutoff_date": None,
            "date_policy": {
                "id": "unreviewed",
                "approved_for_temporal_retrieval": False,
            },
        }
    return profiles


def test_recognizes_exact_pinned_identity(registry):
    claim = run_claim(registry["LAW180-HIST"])
    assert validate_run_claim(registry, claim) == registry["LAW180-HIST"]


@pytest.mark.parametrize("field", [
    "fixture_byte_sha256", "logical_sha256", "index_sha256", "index_kind",
    "release_id", "fixture_id", "rights_policy_id", "code_sha",
    "cutoff_date", "date_policy_id", "builder_sha256",
])
def test_rejects_different_profile_metadata(registry, field):
    claim = run_claim(registry["LAW180-HIST"])
    claim[field] = "e" * 64
    with pytest.raises(ProfileError, match=field):
        validate_run_claim(registry, claim)


def test_rejects_pinned_qa_masquerading_as_law180(registry):
    claim = run_claim(registry["QA-FOUNDATION"])
    claim["corpus_id"] = "LAW180-HIST"
    with pytest.raises(ProfileError, match="release_id"):
        validate_run_claim(registry, claim)


def test_unknown_profile_and_missing_null_field_are_rejected(registry):
    claim = run_claim(registry["QA-FOUNDATION"])
    claim["corpus_id"] = "NEW"
    with pytest.raises(ProfileError, match="unknown"):
        validate_run_claim(registry, claim)
    claim = run_claim(registry["QA-FOUNDATION"])
    del claim["cutoff_date"]
    with pytest.raises(ProfileError, match="cutoff_date"):
        validate_run_claim(registry, claim)


@pytest.mark.parametrize("day", ["2026-02-30", "20261214", "today", "2026-12-14T00:00:00Z"])
def test_rejects_invalid_event_day(registry, day):
    with pytest.raises(ProfileError, match="event day"):
        validate_run_claim(registry, run_claim(registry["LAW180-HIST"]), event_day=day)


def test_temporal_retrieval_rejects_unreviewed_cutoff(registry):
    claim = run_claim(registry["LAW180-HIST"])
    with pytest.raises(ProfileError, match="reviewed cutoff"):
        validate_run_claim(registry, claim, event_day="2026-12-14", temporal=True)


def test_requires_an_explicit_date_within_reviewed_coverage(registry):
    profile = registry["LAW180-HIST"]
    profile["cutoff_date"] = "2026-12-14"
    profile["date_policy"]["approved_for_temporal_retrieval"] = True
    claim = run_claim(profile)
    with pytest.raises(ProfileError, match="event day"):
        validate_run_claim(registry, claim, temporal=True)
    with pytest.raises(ProfileError, match="after"):
        validate_run_claim(registry, claim, event_day="2026-12-15", temporal=True)
    assert validate_run_claim(registry, claim, event_day="2026-12-14", temporal=True) == profile


def test_corpus_changes_require_preregistered_equal_factor_comparison(registry):
    qa = run_claim(registry["QA-FOUNDATION"])
    history = run_claim(registry["LAW180-HIST"])
    assert comparison_kind(registry, qa, qa) == "DIRECT"
    with pytest.raises(ProfileError, match="corpus ablation"):
        comparison_kind(registry, qa, history)
    controls = {
        "cases_sha256": "0" * 64,
        "event_days_sha256": "1" * 64,
        "engine_sha": "2" * 40,
        "model_sha256": "3" * 64,
        "retrieval_recipe_sha256": "4" * 64,
        "settings_sha256": "5" * 64,
    }
    prereg = "6" * 64
    assert comparison_kind(
        registry, qa, history, ablation_lock_sha256=prereg,
        registered_pair=(qa["fixture_id"], history["fixture_id"]),
        left_controls=controls, right_controls=deepcopy(controls),
    ) == "CORPUS_ABLATION"
    with pytest.raises(ProfileError, match="paired controls"):
        comparison_kind(
            registry, qa, history, ablation_lock_sha256=prereg,
            registered_pair=(qa["fixture_id"], history["fixture_id"]),
            left_controls=controls, right_controls={**controls, "model_sha256": "7" * 64},
        )


def test_dense_mock_metadata_must_match_corpus_and_id_order(registry):
    ids = ["A11", "B4", "TXT1"]
    types = ["article", "article", "textbook"]
    active = [True, False, True]
    logical = registry["LAW180-HIST"]["logical_sha256"]
    meta = {
        "doc_ids": ids.copy(), "doc_count": 3, "is_active_mask": active.copy(),
        "doc_types": types.copy(), "corpus_sha256": logical,
    }
    assert len(validate_document_order(meta, ids, types, active, logical)) == 64
    wrong_order = {**meta, "doc_ids": ["B4", "A11", "TXT1"]}
    with pytest.raises(ProfileError, match="order"):
        validate_document_order(wrong_order, ids, types, active, logical)
    with pytest.raises(ProfileError, match="corpus SHA"):
        validate_document_order(meta, ids, types, active, "f" * 64)


def test_safe_paths_reject_traversal_and_bad_sha(tmp_path: Path):
    (tmp_path / "fixture.db").write_bytes(b"synthetic fixture")
    with pytest.raises(ProfileError, match="relative path"):
        checked_file(tmp_path, "../fixture.db")
    with pytest.raises(ProfileError, match="byte SHA"):
        checked_file(tmp_path, "fixture.db", expected_sha256="0" * 64)


def test_p18_binding_requires_package_pin_and_corpus_identity():
    profile = {
        "fixture_byte_sha256": "1" * 64,
        "counts": {"articles": 714, "article_clauses": 2280},
    }
    source_pin = {
        "foundation": {"sha": "44f2f5db6c670c2e6866373b7e626d57704a10b3", "account_schema": 2},
        "p18": {
            "git_sha": "4a366391c89bfc61ef4bcbc5906dac3357c23413", "account_schema": 1,
            "files_verified": 309,
            "bundle_sha256": "71a62de13d1299815affe74959f586e936513822a9cdfe2a0f3bc8dbfd022763",
            "files": {"civil.db": "1" * 64},
            "corpus": {"path": "civil.db", "sha256": "1" * 64, "articles": 714, "clauses": 2280},
        },
    }
    assert validate_baseline_lock(source_pin, profile)["files_verified"] == 309
    bad_corpus = deepcopy(source_pin)
    bad_corpus["p18"]["files"]["civil.db"] = "2" * 64
    with pytest.raises(ProfileError, match="P18 corpus"):
        validate_baseline_lock(bad_corpus, profile)
    bad_baseline = deepcopy(source_pin)
    bad_baseline["p18"]["account_schema"] = 2
    with pytest.raises(ProfileError, match="P18 package"):
        validate_baseline_lock(bad_baseline, profile)
