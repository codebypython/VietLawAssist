from collections import Counter
from fractions import Fraction
from hashlib import sha256
import json

import pytest

from research.v3.unified.dev_release import (
    CANONICAL, compile_case, compile_cases, parse_numeric, release_files,
    supported_source_ids, write_release,
)
from research.v3.unified.splits import MODES, SEED, check_cross_split, family_id


def test_development_cases_are_synthetic_source_pinned_and_balanced():
    rows = compile_cases()
    assert len(rows) == len({row["family_id"] for row in rows}) == 80
    assert Counter(row["mode"] for row in rows) == {mode: 10 for mode in MODES}
    assert all(row["synthetic"] and row["verification_status"] == "pending_two_tier" for row in rows)
    assert {row["oracle"]["action"] for row in rows} == {"answer", "clarify", "greet", "refuse"}
    allowed = supported_source_ids(CANONICAL)
    assert all(set(row["required_sources"]) <= allowed and len(row["required_sources"]) <= 5
               for row in rows)
    assert len({row["as_of"] for row in rows}) >= 3


def test_every_closed_inheritance_case_conserves_exact_money():
    civil = [row["oracle"] for row in compile_cases() if row["mode"] == "CIVIL_INHERIT"]
    assert len([row for row in civil if row["action"] == "clarify"]) == 1
    assert len([row for row in civil if row["action"] == "answer"]) == 9
    for row in civil:
        if row["action"] != "answer":
            assert not row["numeric"] and "estate_total" not in row
            continue
        assert sum(Fraction(value["value"]) for value in row["numeric"]) == Fraction(row["estate_total"])
    assert any(Fraction(item["value"]).denominator > 1 for row in civil for item in row["numeric"])


def test_criminal_oracle_anchors_the_date_of_conduct():
    rows = {row["family_key"]: row for row in compile_cases() if row["mode"] == "CRIMINAL_AGE"}
    assert rows["tuoi-khi-lam-khac-tuoi-khi-xu"]["as_of"] == "2026-09-29"
    assert rows["tuoi-khi-lam-khac-tuoi-khi-xu"]["oracle"]["numeric"] == [
        {"label": "Việt", "value": "15", "unit": "YEARS"},
    ]
    assert rows["ngay-sat-moc-muoi-bon"]["oracle"]["numeric"][0]["value"] == "13"


def test_invalid_money_and_age_fixtures_fail_closed():
    with pytest.raises(ValueError, match="sum"):
        parse_numeric(["A=100/3;B=100/3", "100"], "CIVIL_INHERIT", "answer")
    with pytest.raises(ValueError, match="whole years"):
        parse_numeric(["C=29/2"], "CRIMINAL_AGE", "answer")
    with pytest.raises(ValueError, match="Unexpected numeric"):
        parse_numeric(["C=0"], "CIVIL_INHERIT", "clarify")


def test_unknown_sources_and_non_nfc_prompt_are_rejected():
    draft = next(row for row in compile_cases() if row["oracle"]["action"] == "answer"
                 and row["mode"] == "GENERAL_THEORY")
    line = [draft["mode"], draft["family_key"], "answer", draft["question"],
            " | ".join(draft["rubric"]), "BLDS2015:999"]
    with pytest.raises(ValueError, match="source IDs"):
        compile_case(line, supported_source_ids(CANONICAL))
    line[-1] = ",".join(draft["required_sources"])
    line[3] += " e\u0301"
    with pytest.raises(ValueError, match="NFC"):
        compile_case(line, supported_source_ids(CANONICAL))


def test_manifest_freezes_actual_dev_and_reserves_other_splits(tmp_path):
    files = release_files()
    assert files == release_files()
    assert len(files["d80.jsonl"].splitlines()) == len(files["qrels.jsonl"].splitlines()) == 80
    report = json.loads(files["report.json"])
    lock = json.loads(files["split.lock.json"])
    assert report["d80_sha256"] == lock["d80_sha256"] == sha256(files["d80.jsonl"]).hexdigest()
    assert len(report["spot_check_ids"]) == 12
    assert lock["seed"] == SEED
    entries = lock["families"]
    assert Counter(row["split"] for row in entries) == {
        "development": 80, "train": 448, "validation": 64, "test": 80, "safety": 32,
    }
    assert Counter(row["split"] for row in entries if "V1" in row.get("dataset_versions", [])) == {
        "train": 160, "validation": 32,
    }
    assert all(row["status"] == "reserved" and "case_id" not in row
               for row in entries if row["split"] != "development")
    write_release(tmp_path, files)
    write_release(tmp_path, files)
    with pytest.raises(ValueError, match="frozen"):
        write_release(tmp_path, {**files, "d80.jsonl": b"changed\n"})
    assert (tmp_path / "d80.jsonl").read_bytes() == files["d80.jsonl"]


def test_leakage_uses_scenario_root_and_content_across_splits():
    root = family_id("CIVIL_INHERIT", "parent")
    clean = {"id": "d1", "split": "development", "family_id": root,
             "question": "Kiểm tra tài sản riêng 30 triệu thuộc di sản chia theo pháp luật."}
    cheap_renaming = {**clean, "id": "t1", "split": "train", "family_id": "other",
                      "question": "Kiem tra tai san rieng 90 trieu thuoc di san chia theo phap luat!"}
    keep_family = {**clean, "id": "v1", "split": "validation", "family_id": "variant",
                   "variant_root": root, "question": "Một tình huống mới có lược bỏ dữ kiện quyết định."}
    assert [row["reason"] for row in check_cross_split([clean, cheap_renaming, keep_family])] == [
        "normalized_copy", "family_identity",
    ]
    assert check_cross_split([clean, {**cheap_renaming, "split": "development"}]) == []
    assert check_cross_split([clean, {**cheap_renaming, "split": "development"}],
                             include_same_split=True)[0]["minhash_estimate"] == 1
