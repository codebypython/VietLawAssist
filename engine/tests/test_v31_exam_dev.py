from copy import deepcopy
import json

import pytest

from research.v3.unified import exam_dev


def load():
    return exam_dev.read_jsonl(exam_dev.CASES), exam_dev.read_jsonl(exam_dev.VARIANTS)


def test_release_contains_twenty_unique_development_families():
    cases, variants = load()
    report = exam_dev.validate(cases, variants)
    assert report["families"] == 20
    assert report["cases"] == 20
    assert report["variants"] >= 4
    assert len(report["coverage"]) == 8
    assert report["multi_mode_cases"] >= 1
    assert report["cases_requiring_clarification"] >= 2
    assert not report["acceptance_evidence"]


def test_projection_uses_allowlist_and_preserves_input_without_target_labels():
    cases, variants = load()
    source = cases[0]
    dispatch = exam_dev.project(cases, variants)
    assert len(dispatch) == len(cases)
    output = dispatch[0]
    assert set(output) == {"id", "family_id", "question", "as_of"}
    assert output["question"] == source["question"]
    assert "1.200 triệu" not in output["question"]
    assert len(exam_dev.project(cases, variants, include_variants=True)) == len(cases) + len(variants)
    assert dispatch == exam_dev.project(cases, variants)


def test_reference_example_is_development_only():
    cases, variants = load()
    case = next(row for row in cases if row["source_class"] == "side_chat_example")
    assert case["split"] == "development"
    assert "Tháng 3/2025, ông A" in case["question"]
    assert [demand["label"] for demand in case["demands"]] == ["a", "b", "c"]
    assert case["demands"][-1]["depends_on"] == ["a", "b"]
    assert all(row["family_id"] == case["family_id"] for row in variants if row["variant_of"] == case["id"])


@pytest.mark.parametrize(
    "change, match",
    [
        (lambda row: row.update(gold="B cannot see this"), "fields"),
        (lambda row: row.update(split="test"), "development"),
        (lambda row: row.update(source_class="official_dut"), "source"),
        (lambda row: row.update(family_id="fam_different"), "family"),
        (lambda row: row["demands"][0].update(anchor="Text absent from question"), "anchor"),
        (lambda row: row["demands"][1].update(depends_on=["c"]), "depends"),
        (lambda row: row["demands"][0].update(label="z"), "label"),
    ],
)
def test_validator_rejects_contract_drift(change, match):
    cases, variants = load()
    change(cases[0])
    with pytest.raises(ValueError, match=match):
        exam_dev.validate(cases, variants)


def test_duplicate_family_and_cross_family_paraphrase_are_rejected():
    cases, variants = load()
    shifted = deepcopy(cases[0])
    shifted.update(topic_key="different-family", id="v31-dev-different-family")
    shifted["question"] = shifted["question"].replace("300 triệu đồng", "360 triệu đồng")
    shifted["family_id"] = exam_dev.make_family_id(shifted)
    cases[1] = shifted
    with pytest.raises(ValueError, match="overlap"):
        exam_dev.validate(cases, variants)


def test_variant_must_keep_canonical_family():
    cases, variants = load()
    variants[0]["variant_of"] = cases[1]["id"]
    with pytest.raises(ValueError, match="canonical"):
        exam_dev.validate(cases, variants)


def test_external_overlap_does_not_return_questions():
    cases, variants = load()
    case = cases[0]
    sensitive = case["question"] + " Đoạn khai báo dành cho kiểm toán."
    refs = [{
        "id": "train-duplicate", "family_id": "different-root", "source_group": "old",
        "split": "train", "question": sensitive,
    }]
    flags = exam_dev.find_collisions(cases + variants, refs)
    assert flags[0]["reference_id"] == "train-duplicate"
    assert flags[0]["reason"] == "similar_question"
    assert sensitive not in json.dumps(flags, ensure_ascii=False)
    assert exam_dev.find_collisions(
        [case], [{"id": "known-family", "split": "test", "family_id": case["family_id"]}],
    )[0]["reason"] == "family_identity"


def test_cli_writes_new_projection_and_refuses_overwrite_or_input(tmp_path):
    out = tmp_path / "questions.jsonl"
    assert exam_dev.main(["project", "--out", str(out)]) == 0
    before = out.read_bytes()
    assert len(exam_dev.read_jsonl(out)) == 20
    with pytest.raises(FileExistsError):
        exam_dev.main(["project", "--out", str(out)])
    assert out.read_bytes() == before
    with pytest.raises(ValueError, match="outside"):
        exam_dev.main(["project", "--out", str(exam_dev.CASES.parent / "new.jsonl")])


def test_reserved_metadata_comparison_uses_only_hashes():
    cases, _ = load()
    case = cases[0]
    original = exam_dev._fingerprint(case)
    similar = {
        "id": "held-out-sample",
        "split": "test",
        "family_id": "different-id",
        "normalized_sha256": original.normalized_digest,
        "shingle_sha256s": sorted(original.grams),
    }
    [flag] = exam_dev.find_collisions([case], [similar])
    assert flag["reason"] == "normalized_copy"
    assert flag["jaccard"] == 1.0
    similar["question"] = case["question"]
    with pytest.raises(ValueError, match="held-out"):
        exam_dev.find_collisions([case], [similar])


def test_chapter_omission_is_detected():
    cases, variants = load()
    cases[0]["demands"].pop()
    with pytest.raises(ValueError, match="incomplete demand labels"):
        exam_dev.validate(cases, variants)


def test_refuses_training_pin_mismatch(tmp_path):
    wrong = tmp_path / "train.jsonl"
    wrong.write_text('{"id":"wrong"}', encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        exam_dev._verified_reference(wrong, "0" * 64, "train")
