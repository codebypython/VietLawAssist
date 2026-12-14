"""Exercise locked V1 inheritance and V2 verification with synthetic fixtures."""
from collections import Counter
from hashlib import sha256
import json

import pytest

from VietLawAssist_Cloud_V2.training.v3.dry_run import FakeChatTokenizer
from engine.tests.test_v3_pilot_export import authored_row, dev_rows, lock_for
from research.v3.unified.dev_release import json_bytes, jsonl_bytes
from research.v3.unified.judge import _record, spotcheck
from research.v3.unified.judge_remote import Rubric, validate_grade
from research.v3.unified.judge_schema import Case, Prediction
from research.v3.unified.judge_sources import SourceCatalog
from research.v3.unified.pilot_export import prepare_files as prepare_v1, write_files
from research.v3.unified.splits import MODES
from research.v3.unified.v2_export import bind_cases, prepare_files
from research.v3.unified.v2_export_release import inspect_tokens, promote

SYSTEM = "Trả lời theo căn cứ học liệu được cung cấp."


def rows_for(version):
    for mi, mode in enumerate(MODES):
        for index in range(24 if version == "v1" else 40):
            row = authored_row(mode, index)
            token = f"{version.translate(str.maketrans('12', 'ab'))}{chr(97 + mi)}{chr(97 + index // 20)}{chr(97 + index % 20)}"
            split = "train" if index < (20 if version == "v1" else 36) else "validation"
            row.update(
                id=row["id"].replace("v1-", version + "-", 1),
                question=f"Khái niệm {token} thuộc phần {token} khi xét ví dụ {token}?",
                split=split, required_sources=["lesson"],
                distractor_sources=["distractor"] if split == "train" else [],
            )
            if mode in {"CIVIL_INHERIT", "CRIMINAL_AGE"}:
                row["oracle"]["numeric_required"] = False
            if mode == "TRUE_FALSE":
                row["oracle"]["tf_verdict"] = "true"
                row["gold"] = f"Đúng. {row['gold']}"
            yield row


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    root = tmp_path_factory.mktemp("v2_export")
    dev = dev_rows()
    d80, lock, corpus = (root / name for name in ("d80.jsonl", "split.lock.json", "catalog.jsonl"))
    d80.write_bytes(jsonl_bytes(dev))
    lock.write_bytes(json_bytes(lock_for(dev)))
    corpus.write_bytes(jsonl_bytes([
        {"source_id": "lesson", "kind": "academic", "text": "Tư liệu giả lập.", "interval_verified": True},
        {"source_id": "distractor", "kind": "academic", "text": "Đoạn khác.", "interval_verified": True},
    ]))
    v1 = root / "v1"
    write_files(v1, prepare_v1(rows_for("v1"), d80, lock, [corpus]))
    return v1, d80, lock, corpus


def decode_rows(files, name):
    return [json.loads(line) for line in files[name].splitlines()]


def test_compiler_preserves_the_frozen_parent_and_fills_only_v2_slots(files):
    parent, d80, lock, corpus = files
    sources = list(rows_for("v2"))
    first = prepare_files(parent, sources, d80, lock, [corpus])
    assert first == prepare_files(parent, sources, d80, lock, [corpus])
    authored = decode_rows(first, "cases.jsonl")
    assert len(authored) == 512
    assert Counter((r["mode"], r["split"]) for r in authored) == {
        (mode, split): size for mode in MODES for split, size in (("train", 56), ("validation", 8))
    }
    base = [json.loads(line) for line in (parent / "cases.jsonl").read_bytes().splitlines()]
    assert [r for r in authored if r["id"].startswith("v1-")] == base
    assert {r["family_id"] for r in authored} == {
        r["id"] for r in json.loads(lock.read_bytes())["families"] if "V2" in r.get("dataset_versions", ())
    }
    assert all(r.get("family_id") is None for r in sources)
    report = json.loads(first["report.json"])
    assert report["preview_ready_sources"] == 512 and report["leakage_flags"] == 0
    assert report["training_allowed"] is False and "verification.jsonl" not in first


@pytest.mark.parametrize("modification, error", [
    ({"split": "test"}, "explicit train or validation"),
    ({"family_id": "fake"}, "must not preset"),
    ({"required_sources": []}, "supporting source"),
])
def test_compiler_rejects_unlocked_or_incomplete_new_rows(files, modification, error):
    parent, _, lock, _ = files
    authored = [json.loads(line) for line in (parent / "cases.jsonl").read_bytes().splitlines()]
    new = list(rows_for("v2"))
    new[0].update(modification)
    with pytest.raises(ValueError, match=error):
        bind_cases(authored, new, json.loads(lock.read_bytes()))


def test_compiler_reports_duplicate_between_v1_and_v2_even_in_same_split(files):
    parent, d80, lock, corpus = files
    source = list(rows_for("v2"))
    source[0]["question"] = next(
        row["question"] for row in map(json.loads, (parent / "cases.jsonl").read_bytes().splitlines())
        if row["split"] == "train"
    )
    result = prepare_files(parent, source, d80, lock, [corpus])
    flags = json.loads(result["leakage.json"])["flags"]
    assert any(source[0]["id"] in (row["left"], row["right"]) for row in flags)


def test_compiler_does_not_accept_modified_v1_case_file(files, tmp_path):
    parent, d80, lock, corpus = files
    drift = tmp_path / "drift"
    drift.mkdir()
    (drift / "report.json").write_bytes((parent / "report.json").read_bytes())
    (drift / "cases.jsonl").write_bytes((parent / "cases.jsonl").read_bytes() + b"\n")
    with pytest.raises(ValueError, match="V1 case bytes"):
        prepare_files(drift, rows_for("v2"), d80, lock, [corpus])


def test_release_requires_two_tier_complete_sample_and_paired_token_budget(files, tmp_path):
    parent, d80, lock, corpus = files
    output = prepare_files(parent, rows_for("v2"), d80, lock, [corpus])
    preview = tmp_path / "preview"
    write_files(preview, output)
    report = json.loads(output["report.json"])
    token = FakeChatTokenizer()
    token_stats = inspect_tokens(preview, token, SYSTEM)
    assert all(row["encoded_cases"] == 512 and row["contrast_rows"] == 448
               for row in token_stats["seeds"].values())
    blocked = inspect_tokens(preview, token, "L" * 2048)
    assert all(len(row["rejected"]) == 512 for row in blocked["seeds"].values())
    judgement = tmp_path / "judge"
    judgement.mkdir()
    class JudgeStub:
        # Exercise the live serialization branch with synthetic opinions.
        fixture = False

        def grade(self, case, prediction, rubric, checks, catalog, as_of, *, authored):
            raw = {
                "id": case.id, "verdict": "correct", "action": case.oracle.action,
                "criteria": {item["id"]: {"score": item["max_points"], "reason": "Kiểm thử."}
                             for item in rubric.for_case(case)},
                "issues": [], "applicable_sources": [row.source_id for row in checks.citations],
                "reason": "Dữ liệu tổng hợp dùng cho kiểm thử.",
            }
            checked = validate_grade(json.dumps(raw, ensure_ascii=False), case, rubric, checks)
            checked._provider_model = "synthetic-test-model"
            return checked

    rubric = Rubric.load()
    catalog = SourceCatalog.load([corpus])
    grades = []
    for row in decode_rows(output, "cases.jsonl"):
        case = Case.model_validate(row)
        prediction = Prediction(id=case.id, answer=case.gold, citations=case.required_sources, as_of=case.as_of)
        grades.append(_record(case, prediction, JudgeStub(), rubric, catalog, case.as_of, authored=True))
    assert all(grade["verification_status"] == "auto_verified" for grade in grades)
    assert all("critical" not in grade["independent"] for grade in grades)
    grade_data = jsonl_bytes(grades)
    (judgement / "grades.jsonl").write_bytes(grade_data)
    sample = spotcheck(grades, ratio=0.18)
    (judgement / "spotcheck.json").write_bytes(json_bytes(sample))
    summary = {
        "dataset": "V2", "smoke": True, "acceptance_evidence": True, "graded_target": "authored_reference",
        "judge_model_requested": "synthetic-test-model", "case_sha256": report["files_sha256"]["cases.jsonl"],
        "corpus_sha256": report["corpus_sha256"], "cases": 512, "correct": 512, "critical": 0,
        "statuses": {"auto_verified": 512}, "judge_errors": {},
    }
    summary_path = judgement / "summary.json"
    summary_path.write_bytes(json_bytes(summary))
    receipt = tmp_path / "spot.json"
    pins = {"tokenizer_receipt_sha256": "f" * 64, "tokenizer_assets": {"test": "a" * 64}}
    kwargs = {"tokenizer": token, "system": SYSTEM, "pins": pins}
    with pytest.raises(ValueError, match="complete live"):
        promote(preview, judgement, receipt, **kwargs)
    summary_path.write_bytes(json_bytes({**summary, "smoke": False}))
    manual = {
        "reviewer": "Kiên", "case_sha256": summary["case_sha256"], "grades_sha256": sha256(grade_data).hexdigest(),
        "checked_ids": sample["sampled_ids"], "outcome": "approved",
    }
    receipt.write_bytes(json_bytes({**manual, "checked_ids": []}))
    with pytest.raises(ValueError, match="spot-check must cover"):
        promote(preview, judgement, receipt, **kwargs)
    receipt.write_bytes(json_bytes(manual))
    published = promote(preview, judgement, receipt, **kwargs)
    proofs = decode_rows(published, "verification.jsonl")
    assert len(proofs) == 512
    assert {p["id"] for p in proofs if p["status"] == "spot_checked"} == set(sample["sampled_ids"])
    with pytest.raises(ValueError, match="token budget"):
        promote(preview, judgement, receipt, **{**kwargs, "system": "L" * 2048})

    # Keep the summary and outer critical flag favorable. A new hash alone
    # must not let a modified inner result through either verification gate.
    for modification, error in (
        ({"issues": [{"code": "WRONG_LAW", "serious": True, "reason": "Văn bản sai."}]}, "both verification layers"),
        ({"id": grades[-1]["id"]}, "both verification layers"),
        ({"critical": False}, "invalid independent grade"),
    ):
        altered = [{**grades[0], "independent": {**grades[0]["independent"], **modification}}, *grades[1:]]
        altered_data = jsonl_bytes(altered)
        (judgement / "grades.jsonl").write_bytes(altered_data)
        receipt.write_bytes(json_bytes({**manual, "grades_sha256": sha256(altered_data).hexdigest()}))
        with pytest.raises(ValueError, match=error):
            promote(preview, judgement, receipt, **kwargs)
    (judgement / "grades.jsonl").write_bytes(grade_data)
    receipt.write_bytes(json_bytes(manual))

    (preview / "training-preview" / "validation.jsonl").write_text("tampered", encoding="utf-8")
    with pytest.raises(ValueError, match="does not match the preview receipt"):
        promote(preview, judgement, receipt, **kwargs)


def test_reviewed_cases_state_decisive_facts_and_complete_legal_rules():
    from research.v3.unified import pilot_law, pilot_tf, v2_tf, v2_vppl

    def case(module, suffix):
        return next(row for row in module.CASE_ROWS if row["id"].endswith(suffix))

    form = case(pilot_law, "hai-chu-the-ho-tro")
    assert "người nộp có quyền đề nghị" in form["question"]
    assert "bộ phận tiếp nhận phải hướng dẫn" in form["question"].casefold()
    assert "quyền đề nghị nhận lại phiếu" in form["gold"]

    retroactive = case(v2_tf, "hoi-to-trach-nhiem-nang-hon")
    assert set(retroactive["required_sources"]) == {
        "VBQPPL2025_D55_K1", "VBQPPL2025_D55_K2", "VBQPPL2025_D55_K2_Pb",
    }
    assert retroactive["gold"].startswith("Sai.")

    kiosk = case(v2_vppl, "tu-lam-viec-bo-qua-yeu-cau-bao")
    assert "biết nơi cư trú của chủ ki-ốt" in kiosk["question"]
    assert "bực mình" in kiosk["gold"]

    broken = case(pilot_tf, "tre-em-tu-lam-hong-do")
    assert "khiến hai chiếc đĩa gốm vỡ tại chỗ" in broken["question"]
    assert "Cha mẹ chịu nghĩa vụ bồi thường" in broken["gold"]
