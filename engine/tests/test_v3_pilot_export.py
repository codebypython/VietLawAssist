from datetime import date
from hashlib import sha256
import json

import pytest

from research.v3.unified.dev_release import json_bytes, jsonl_bytes
from research.v3.unified.judge_sources import Source, SourceCatalog
from research.v3.unified.pilot_export import (
    bind_cases, context_preview, prepare_files, write_files,
)
from research.v3.unified.splits import MODES, build_split_lock, family_id


def dev_rows():
    return [
        {"mode": mode, "id": f"d80-example-{mode}-{index}", "split": "development",
         "family_id": family_id(mode, f"dev-{index}"), "question": f"Đề gốc {mode} loại {chr(97 + index)}."}
        for mode in MODES for index in range(10)
    ]


def authored_row(mode, index):
    return {
        "id": f"v1-{mode.lower().replace('_', '-')}-{index}", "mode": mode,
        "question": f"Tình huống đặc thù {chr(97 + index)} của dạng {mode} đặt ra vấn đề gì?",
        "as_of": "2026-12-14", "gold": "Phân tích từ ba căn cứ theo thứ tự đề bài.",
        "rubric": ["Nêu điều kiện.", "Đối chiếu tình tiết.", "Chốt hệ quả."],
        "required_sources": ["BLDS2015:651"], "oracle": {"action": "answer"},
    }


def lock_for(dev):
    return build_split_lock(dev, d80_sha256=sha256(jsonl_bytes(dev)).hexdigest())


def test_binder_stable_and_all_rows_fall_in_plan_v1_slots():
    lock = lock_for(dev_rows())
    authored = [authored_row(mode, index) for index in range(24) for mode in MODES]
    rows = bind_cases(authored, lock, require_all=True)
    assert len(rows) == 192 and len({row["family_id"] for row in rows}) == 192
    assert len([row for row in rows if row["split"] == "validation"]) == 32
    assert {row["family_id"] for row in rows} == {
        item["id"] for item in lock["families"] if "V1" in item.get("dataset_versions", ())
    }
    assert all(row["verification_status"] == "pending_two_tier" for row in rows)
    assert authored[0].get("family_id") is None


def test_cannot_overwrite_locked_id_or_assign_an_unlocked_family():
    lock = lock_for(dev_rows())
    authored = [authored_row("TRUE_FALSE", index) for index in range(24)]
    authored[0]["family_id"] = dev_rows()[0]["family_id"]
    with pytest.raises(ValueError, match="deterministic V1 reservation"):
        bind_cases(authored, lock)


def test_case_without_source_can_only_be_nonanswer():
    lock = lock_for(dev_rows())
    authored = [authored_row("FREE_CHAT", index) for index in range(24)]
    authored[0]["required_sources"] = []
    with pytest.raises(ValueError, match="no supporting source"):
        bind_cases(authored, lock)
    authored[0]["oracle"] = {"action": "greet"}
    rows = bind_cases(authored, lock)
    target = next(row for row in rows if row["id"] == authored[0]["id"])
    training, spans, audit = context_preview([target], SourceCatalog())
    assert len(training["train"][0]["context"]) == 1 and audit[0]["preview_ready"]
    assert spans[0]["original_source_id"] == "course-scope"


def test_preview_hashes_only_verified_dated_complete_source_and_preserves_target():
    lock = lock_for(dev_rows())
    authored = [authored_row("QPPL_STRUCTURE", index) for index in range(24)]
    authored[1]["required_sources"] = ["BLDS2015:655"]
    authored[2]["as_of"] = "2035-01-01"
    # An open edition may be used beyond the audit. A closed edition must still fail.
    authored[3].update(required_sources=["BLDS2015:653"], as_of="2035-01-01")
    source_hash = "Hàng thừa kế, gồm các trường hợp quy định."
    catalog = SourceCatalog([
        Source("BLDS2015_D651", "legal", source_hash, date(2017, 1, 1), None, True, date(2026, 12, 14)),
        Source("BLDS2015_D653", "legal", "Bản giả lập đã kết thúc.", date(2017, 1, 1),
               date(2035, 1, 1), True, date(2026, 12, 14)),
        Source("BLDS2015_D655", "legal", "Văn bản không xác minh.", date(2017, 1, 1), None, False),
    ])
    rows = bind_cases(authored, lock)
    training, spans, audits = context_preview(rows, catalog)
    future = next(row for row in training["train"] if row["id"] == authored[2]["id"])
    assert future["as_of"] == "2035-01-01"
    assert len(training["train"]) == 18 and len(spans) == 1
    assert all(row["answer"] == authored[0]["gold"] for row in training["train"])
    assert spans[0]["text_sha256"] == sha256(source_hash.encode()).hexdigest()
    rejected = {row["id"]: row["failed_sources"][0]["status"]
                for row in audits if row["failed_sources"]}
    assert rejected == {authored[1]["id"]: "unverified_effectivity", authored[3]["id"]: "wrong_edition"}


def test_prepare_detects_reuse_and_d80_drift_and_never_writes_verification(tmp_path):
    dev = dev_rows()
    d80 = tmp_path / "d80.jsonl"
    d80.write_bytes(jsonl_bytes(dev))
    lock = tmp_path / "split.lock.json"
    lock.write_bytes(json_bytes(lock_for(dev)))
    catalog = tmp_path / "sources.jsonl"
    catalog.write_bytes(jsonl_bytes([{
        "source_id": "BLDS2015_D651", "kind": "legal", "text": "Hàng thừa kế.",
        "effective_from": "2017-01-01", "interval_verified": True,
    }]))
    rows = [authored_row(mode, index) for index in range(24) for mode in MODES]
    rows[0]["question"] = dev[0]["question"]
    files = prepare_files(rows, d80, lock, [catalog])
    assert files == prepare_files(rows, d80, lock, [catalog])
    assert "verification.jsonl" not in str(files.keys())
    assert json.loads(files["report.json"])["training_allowed"] is False
    assert json.loads(files["leakage.json"])["flags"]
    write_files(tmp_path / "first", files)
    with pytest.raises(FileExistsError):
        write_files(tmp_path / "first", files)
    d80.write_bytes(d80.read_bytes() + b" \n")
    with pytest.raises(ValueError):
        prepare_files(rows, d80, lock, [catalog])


def test_training_release_requires_hash_bound_verification_and_kien_sample(tmp_path):
    from research.v3.unified.judge import _record, spotcheck
    from research.v3.unified.judge_remote import IndependentGrade, Rubric
    from research.v3.unified.judge_schema import Case, Prediction
    from research.v3.unified.pilot_export_release import promote

    dev = dev_rows()
    d80 = tmp_path / "d80.jsonl"
    d80.write_bytes(jsonl_bytes(dev))
    lock = tmp_path / "split.lock.json"
    lock.write_bytes(json_bytes(lock_for(dev)))
    catalog = tmp_path / "academic.jsonl"
    catalog.write_bytes(jsonl_bytes([{
        "source_id": "lesson", "kind": "academic", "text": "Tình huống kiểm thử giả lập.",
        "interval_verified": True,
    }]))
    rows = []
    for mode_index, mode in enumerate(MODES):
        for index in range(24):
            row = authored_row(mode, index)
            # Make independent prompts for this exercise. Technical terms change
            # both word identity and shingle overlap without content fixtures.
            token = chr(97 + mode_index) + chr(97 + index)
            row.update(question=f"Tình huống {token} dùng chữ {token} trong mục {token} kỳ này?",
                       required_sources=["lesson"], distractor_sources=[], oracle={"action": "clarify"})
            rows.append(row)
    preview = tmp_path / "preview"
    preview_files = prepare_files(rows, d80, lock, [catalog])
    write_files(preview, preview_files)
    report = json.loads(preview_files["report.json"])
    assert report["leakage_flags"] == 0
    cases = [Case.model_validate_json(line) for line in preview_files["cases.jsonl"].splitlines()]
    rubric = Rubric.load()
    sources = SourceCatalog.load([catalog])

    class IndependentProviderStub:
        fixture = False

        def grade(self, case, prediction, rubric, checks, catalog, as_of, *, authored):
            grade = IndependentGrade.model_validate({
                "id": case.id, "verdict": "correct", "action": case.oracle.action,
                "applicable_sources": [ref.source_id for ref in checks.citations],
                "issues": [], "reason": "Kiểm thử hợp đồng của giám khảo.",
                "criteria": {
                    row["id"]: {"score": row["max_points"], "reason": "Tiêu chí khớp."}
                    for row in rubric.for_case(case)
                },
            })
            grade._provider_model = "independent-test-fixture"
            return grade

    grades = [
        _record(case, Prediction(id=case.id, answer=case.gold, citations=case.required_sources, as_of=case.as_of),
                IndependentProviderStub(), rubric, sources, case.as_of, authored=True) for case in cases
    ]
    assert all(grade["verification_status"] == "auto_verified" for grade in grades), [
        (grade["id"], grade["deterministic"]) for grade in grades
        if grade["verification_status"] != "auto_verified"
    ][:6]
    assert all("critical" not in grade["independent"] for grade in grades)
    judgement = tmp_path / "synthetic-judge"
    judgement.mkdir()
    grade_data = jsonl_bytes(grades)
    (judgement / "grades.jsonl").write_bytes(grade_data)
    sample = spotcheck(grades, ratio=0.18)
    (judgement / "spotcheck.json").write_bytes(json_bytes(sample))
    summary = {
        "dataset": "V1", "smoke": True, "acceptance_evidence": True, "graded_target": "authored_reference",
        "judge_model_requested": "independent-test-fixture", "case_sha256": report["files_sha256"]["cases.jsonl"],
        "corpus_sha256": report["corpus_sha256"],
    }
    (judgement / "summary.json").write_bytes(json_bytes(summary))
    receipt = tmp_path / "spot.json"
    with pytest.raises(ValueError, match="requires a complete live"):
        promote(preview, judgement, receipt)
    (judgement / "summary.json").write_bytes(json_bytes({**summary, "smoke": False}))
    manual = {
        "reviewer": "Kiên", "case_sha256": summary["case_sha256"], "grades_sha256": sha256(grade_data).hexdigest(),
        "checked_ids": sample["sampled_ids"], "outcome": "approved",
    }
    receipt.write_bytes(json_bytes({**manual, "checked_ids": []}))
    with pytest.raises(ValueError, match="spot-check must cover"):
        promote(preview, judgement, receipt)
    receipt.write_bytes(json_bytes(manual))
    published = promote(preview, judgement, receipt)
    original_grade = grades[0]["independent"]
    grades[0]["independent"] = {
        **original_grade, "issues": [{"code": "WRONG_LAW", "serious": True, "reason": "Căn cứ sai."}]
    }
    (judgement / "grades.jsonl").write_bytes(jsonl_bytes(grades))
    with pytest.raises(ValueError, match="not passed both verification layers"):
        promote(preview, judgement, receipt)
    (judgement / "grades.jsonl").write_bytes(grade_data)
    proof = [json.loads(line) for line in published["verification.jsonl"].splitlines()]
    assert len(proof) == 192
    assert {r["id"] for r in proof if r["status"] == "spot_checked"} == set(sample["sampled_ids"])
    (preview / "training-preview" / "validation.jsonl").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="does not match the preview receipt"):
        promote(preview, judgement, receipt)
