"""Promote a V1 preview after independent grading and Kiên's spot-check receipt."""

from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path

from VietLawAssist_Cloud_V2.training.v3 import qlora

from .dev_release import json_bytes, jsonl_bytes
from .judge import spotcheck
from .judge_remote import IndependentGrade, ensure_independent
from .judge_schema import digest_file
from .pilot_export import SPLITS, VERSION, _read_object, _read_records, write_files

TRAINING = {
    "train.jsonl": "training-preview/train.jsonl",
    "validation.jsonl": "training-preview/validation.jsonl",
    "spans.jsonl": "training-preview/spans.jsonl",
}


def _unique_rows(rows: list[dict], label: str) -> dict[str, dict]:
    indexed = {row["id"]: row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError(f"Duplicate ID in {label}")
    return indexed


def _training_rows(source: Path) -> dict[str, dict]:
    rows = []
    for split in SPLITS:
        items = _read_records(source / TRAINING[split + ".jsonl"])
        expected = {"train": 160, "validation": 32}[split]
        if len(items) != expected or any(row.get("split") != split for row in items):
            raise ValueError(f"Preview {split} does not match planned cohort")
        rows.extend(items)
    return _unique_rows(rows, "training preview")


def promote(preview: Path, judgement: Path, sample_receipt: Path) -> dict[str, bytes]:
    report = _read_object(preview / "report.json")
    if (report.get("dataset") != "V1" or report.get("plan_version") != VERSION
            or report.get("leakage_flags") != 0 or report.get("rows_without_verified_sources") != []):
        raise ValueError("V1 preview still has unresolved source or leakage flags")
    for name in ("cases.jsonl", *TRAINING.values()):
        if digest_file(preview / name) != report["files_sha256"].get(name):
            raise ValueError(f"Prepared file {name} does not match the preview receipt")
    case_sha = report["files_sha256"]["cases.jsonl"]
    summary = _read_object(judgement / "summary.json")
    if (summary.get("dataset") != "V1" or summary.get("smoke") is not False
            or summary.get("acceptance_evidence") is not True
            or summary.get("graded_target") != "authored_reference"
            or summary.get("case_sha256") != case_sha
            or summary.get("corpus_sha256") != report.get("corpus_sha256")):
        raise ValueError("V1 requires a complete live authored-case report pinned to the preview and sources")
    ensure_independent(summary["judge_model_requested"], "Qwen/Qwen2.5-7B-Instruct", None)
    grades_path = judgement / "grades.jsonl"
    grades = _unique_rows(_read_records(grades_path), "judge results")
    expected = _unique_rows(_read_records(preview / "cases.jsonl"), "authored cases")
    training = _training_rows(preview)
    if grades.keys() != expected.keys() or training.keys() != expected.keys():
        raise ValueError("V1 grading and training coverage must match every authored case")
    for row_id, grade in grades.items():
        original = expected[row_id]
        assembled = training[row_id]
        if any(grade.get(key) != original[key] for key in ("id", "mode", "family_id")):
            raise ValueError(f"{row_id} grade identity does not match")
        if (any(assembled.get(key) != original[key] for key in ("id", "split", "family_id", "question", "as_of"))
                or assembled.get("task") != original["mode"] or assembled.get("answer") != original["gold"]):
            raise ValueError(f"{row_id} training identity or text does not match")
        model = grade.get("judge_model_observed")
        if not isinstance(model, str):
            raise ValueError(f"{row_id} has no verified independent model")
        ensure_independent(model, "Qwen/Qwen2.5-7B-Instruct", None)
        deterministic = grade.get("deterministic") or {}
        independent = IndependentGrade.model_validate(grade.get("independent"))
        if (grade.get("verification_status") != "auto_verified" or grade.get("correct") is not True
                or grade.get("critical") is not False or grade.get("disagreement") is not False
                or grade.get("judge_error") is not None
                or grade.get("arithmetic") not in {"pass", "not_applicable"}
                or deterministic.get("failures") != [] or deterministic.get("unresolved") != []
                or independent.id != row_id or independent.verdict != "correct" or independent.critical
                or independent.action != original["oracle"].get("action", "answer")):
            raise ValueError(f"{row_id} has not passed both verification layers")

    selected = _read_object(judgement / "spotcheck.json")
    if selected != spotcheck(list(grades.values()), ratio=selected["target_ratio"]):
        raise ValueError("Spot-check list disagrees with the seeded independent results")
    spot = _read_object(sample_receipt)
    if spot.get("reviewer") != "Kiên" or spot.get("case_sha256") != case_sha:
        raise ValueError("A Kiên spot-check receipt bound to the V1 case file is required")
    if spot.get("grades_sha256") != digest_file(grades_path):
        raise ValueError("The spot-check receipt is for another judge run")
    reviewed = spot.get("checked_ids")
    sample = set(selected["sampled_ids"]) | set(selected["conflict_ids"])
    if not isinstance(reviewed, list) or len(reviewed) != len(sample) or set(reviewed) != sample:
        raise ValueError("The completed spot-check must cover all sampled cases and flagged conflicts")
    if spot.get("outcome") != "approved":
        raise ValueError("The spot-check outcome has not been approved")
    files = {name: (preview / source).read_bytes() for name, source in TRAINING.items()}
    files["verification.jsonl"] = jsonl_bytes({
        "id": row_id, "row_sha256": qlora.digest(row), "deterministic_pass": True, "judge_pass": True,
        "judge_model": grades[row_id]["judge_model_observed"],
        "status": "spot_checked" if row_id in sample else "auto_verified",
    } for row_id, row in training.items())
    files["release.json"] = json_bytes({
        "dataset": "V1", "plan_version": VERSION, "case_sha256": case_sha,
        "split_sha256": report["split_sha256"], "judge_summary_sha256": digest_file(judgement / "summary.json"),
        "judge_grades_sha256": spot["grades_sha256"], "sample_receipt_sha256": digest_file(sample_receipt),
        "files_sha256": {name: sha256(data).hexdigest() for name, data in files.items()},
    })
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", required=True, type=Path)
    parser.add_argument("--judgement", required=True, type=Path)
    parser.add_argument("--sample-receipt", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        files = promote(args.preview, args.judgement, args.sample_receipt)
        write_files(args.output, files)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))
    print(files["release.json"].decode("utf-8"), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
