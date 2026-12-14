"""Inspect paired tokenization or promote a fully verified V2 preview."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from VietLawAssist_Cloud_V2.training.v3 import qlora
from VietLawAssist_Cloud_V2.training.v3.inputs import paired_inputs
from VietLawAssist_Cloud_V2.training.v3.kaggle_job import QWEN_EOS_ID, _file_json
from VietLawAssist_Cloud_V2.training.v3.registration import pair_config
from VietLawAssist_Cloud_V2.training.v3.tokenizer_probe import MODEL, REVISION, verify_assets

from .dev_release import json_bytes, jsonl_bytes
from .judge import spotcheck
from .judge_remote import IndependentGrade, ensure_independent
from .judge_schema import Case, digest_file
from .pilot_export import SPLITS, VERSION, _digest, _read_object, _read_records, write_files
from .pilot_export_release import TRAINING, _unique_rows
from .splits import FUTURE_COUNTS, MODES
from .v2_export import TOTAL

SEEDS = (3407, 3408, 3409)
MANIFEST_FILES = {
    "cases.jsonl", "source-audit.jsonl", "leakage.json", "spotcheck-plan.json", *TRAINING.values(),
}


def _training_rows(preview):
    rows = []
    for split in SPLITS:
        items = _read_records(preview / TRAINING[f"{split}.jsonl"])
        if any(item.get("split") != split for item in items):
            raise ValueError(f"Preview includes rows outside {split}")
        rows.extend(items)
    return _unique_rows(rows, "V2 training preview")


def inspect_tokens(preview, tokenizer, system, *, pins=None):
    """Measure encoding with training's actual prompt budgets for the registered V2 seeds."""
    if not system.strip():
        raise ValueError("Training system prompt is empty")
    rows = _training_rows(preview)
    spans = _read_records(preview / TRAINING["spans.jsonl"])
    texts = {(span["source_id"], span["span"]): span["text"] for span in spans}
    if len(texts) != len(spans):
        raise ValueError("Duplicate evidence span in V2")
    used = {(span["source_id"], span["span"]) for row in rows.values() for span in row["context"]}
    if used != texts.keys():
        raise ValueError("V2 spans do not match the training context")
    # The label is required by the shared encoder and is never written to the preview.
    reports = {}
    for seed in SEEDS:
        pairs = paired_inputs(
            ({**row, "label_method": "auto_verified"} for row in rows.values()),
            texts.__getitem__, tokenizer, system=system, seed=seed,
        )
        configuration = None
        configuration_error = None
        if not pairs.rejected:
            try:
                configuration = pair_config(pairs, qlora.Recipe("V2", seed, "T4"), tokenizer.eos_token_id)
            except ValueError as exc:
                configuration_error = str(exc)
        reports[str(seed)] = {
            "encoded_cases": len(pairs.rows),
            "rejected": [asdict(item) for item in pairs.rejected],
            "max_prompt_tokens": max((max(row.c3.prompt_tokens, row.c4.prompt_tokens)
                                      for row in pairs.rows), default=0),
            "max_supervised_tokens": max((row.c3.supervised_tokens for row in pairs.rows), default=0),
            "contrast_rows": configuration["contrast_rows"] if configuration else None,
            "config_sha256": qlora.digest(configuration) if configuration else None,
            "config_error": configuration_error,
        }
    return {
        "dataset": "V2", "model_revision": REVISION, "purpose": "encoding_gate",
        "candidate_rows": len(rows), "system_prompt_sha256": _digest(system.encode("utf-8")),
        "training_preview_sha256": {name: digest_file(preview / path) for name, path in TRAINING.items()},
        "pins": pins or {},
        "seeds": reports,
    }


def _verify_preview(preview):
    report = _read_object(preview / "report.json")
    if (report.get("dataset") != "V2" or report.get("plan_version") != VERSION
            or report.get("verification_status") != "pending_two_tier"
            or report.get("training_allowed") is not False or report.get("preview_ready_sources") != TOTAL
            or report.get("leakage_flags") != 0 or report.get("rows_without_verified_sources") != []):
        raise ValueError("V2 preview still has unresolved source or leakage flags")
    file_hashes = report["files_sha256"]
    if file_hashes.keys() != MANIFEST_FILES:
        raise ValueError("V2 preview manifest has an unexpected file inventory")
    for name, wanted in file_hashes.items():
        if digest_file(preview / name) != wanted:
            raise ValueError(f"Prepared file {name} does not match the preview receipt")
    if _read_object(preview / "leakage.json")["flags"]:
        raise ValueError("V2 has flagged leakage")
    expected = _unique_rows(_read_records(preview / "cases.jsonl"), "V2 authored cases")
    counts = Counter((row["mode"], row["split"]) for row in expected.values())
    if (counts != {(mode, split): FUTURE_COUNTS[split] for mode in MODES for split in SPLITS}
            or len({row["family_id"] for row in expected.values()}) != TOTAL):
        raise ValueError("Incorrect V2 cohort size or reservation reuse")
    inherited = [row for row in expected.values() if row["id"].startswith("v1-")]
    if len(inherited) != 192 or _digest(jsonl_bytes(inherited)) != report["v1_case_sha256"]:
        raise ValueError("V2 inherited case bytes disagree with V1")
    source_audit = _unique_rows(_read_records(preview / "source-audit.jsonl"), "V2 source audit")
    if source_audit.keys() != expected.keys() or any(
        audit["failed_sources"] or audit["preview_ready"] is not True for audit in source_audit.values()
    ):
        raise ValueError("V2 source audit is incomplete")
    return report, expected


def _verify_judgement(report, judgement, expected, training):
    case_sha = report["files_sha256"]["cases.jsonl"]
    summary = _read_object(judgement / "summary.json")
    if (summary.get("dataset") != "V2" or summary.get("smoke") is not False
            or summary.get("acceptance_evidence") is not True
            or summary.get("graded_target") != "authored_reference"
            or summary.get("case_sha256") != case_sha or summary.get("corpus_sha256") != report["corpus_sha256"]
            or summary.get("cases") != TOTAL or summary.get("correct") != TOTAL or summary.get("critical") != 0
            or summary.get("statuses") != {"auto_verified": TOTAL} or summary.get("judge_errors") != {}):
        raise ValueError("V2 requires a complete live authored-case report pinned to the preview and sources")
    ensure_independent(summary["judge_model_requested"], MODEL, None)
    grades = _unique_rows(_read_records(judgement / "grades.jsonl"), "V2 judge results")
    if grades.keys() != expected.keys() or training.keys() != expected.keys():
        raise ValueError("V2 grading and training coverage must match every authored case")
    for row_id, original in expected.items():
        grade, assembled = grades[row_id], training[row_id]
        case = Case.model_validate(original)
        if any(grade.get(key) != original[key] for key in ("id", "mode", "family_id")):
            raise ValueError(f"{row_id} grade identity does not match")
        if (any(assembled.get(key) != original[key]
                for key in ("id", "split", "family_id", "source_group", "question", "as_of"))
                or assembled.get("task") != case.mode or assembled.get("answer") != case.gold):
            raise ValueError(f"{row_id} training identity or text does not match")
        model = grade.get("judge_model_observed")
        if not isinstance(model, str):
            raise ValueError(f"{row_id} has no observed independent judge model")
        ensure_independent(model, MODEL, None)
        deterministic = grade.get("deterministic") or {}
        try:
            independent = IndependentGrade.model_validate(grade.get("independent"))
        except ValueError:
            raise ValueError(f"{row_id} has an invalid independent grade") from None
        if (grade.get("verification_status") != "auto_verified" or grade.get("correct") is not True
                or grade.get("critical") is not False or grade.get("disagreement") is not False
                or grade.get("judge_error") is not None or deterministic.get("failures") != []
                or deterministic.get("unresolved") != []
                or grade.get("arithmetic") not in {"pass", "not_applicable"}
                or (case.oracle.numeric and grade.get("arithmetic") != "pass")
                or independent.id != row_id or independent.verdict != "correct"
                or independent.critical or independent.action != case.oracle.action):
            raise ValueError(f"{row_id} has not passed both verification layers")
    return grades


def _verify_sample(judgement, sample_receipt, case_sha, grades):
    selected = _read_object(judgement / "spotcheck.json")
    if selected != spotcheck(list(grades.values()), ratio=selected["target_ratio"]):
        raise ValueError("Spot-check list disagrees with seeded results")
    spot = _read_object(sample_receipt)
    if spot.get("reviewer") != "Kiên" or spot.get("case_sha256") != case_sha:
        raise ValueError("A Kiên spot-check receipt bound to the V2 case file is required")
    if spot.get("grades_sha256") != digest_file(judgement / "grades.jsonl"):
        raise ValueError("The spot-check receipt is for another judge run")
    reviewed = spot.get("checked_ids")
    sample = set(selected["sampled_ids"]) | set(selected["conflict_ids"])
    if not isinstance(reviewed, list) or len(reviewed) != len(sample) or set(reviewed) != sample:
        raise ValueError("The completed spot-check must cover all sampled cases and flagged conflicts")
    if spot.get("outcome") != "approved":
        raise ValueError("The spot-check outcome has not been approved")
    return sample


def promote(preview, judgement, sample_receipt, *, tokenizer, system, pins):
    report, expected = _verify_preview(preview)
    training = _training_rows(preview)
    grades = _verify_judgement(report, judgement, expected, training)
    case_sha = report["files_sha256"]["cases.jsonl"]
    sample = _verify_sample(judgement, sample_receipt, case_sha, grades)
    token_report = inspect_tokens(preview, tokenizer, system, pins=pins)
    for seed, row in token_report["seeds"].items():
        if row["rejected"] or row["encoded_cases"] != TOTAL:
            raise ValueError(f"V2 token budget rejects rows at seed {seed}")
        if not row["config_sha256"]:
            raise ValueError(f"V2 tokenized training does not match the paired recipe at seed {seed}")
    files = {name: (preview / source).read_bytes() for name, source in TRAINING.items()}
    files["verification.jsonl"] = jsonl_bytes({
        "id": row_id, "row_sha256": qlora.digest(row), "deterministic_pass": True, "judge_pass": True,
        "judge_model": grades[row_id]["judge_model_observed"],
        "status": "spot_checked" if row_id in sample else "auto_verified",
    } for row_id, row in training.items())
    files["token-report.json"] = json_bytes(token_report)
    files["release.json"] = json_bytes({
        "dataset": "V2", "plan_version": VERSION, "case_sha256": case_sha,
        "v1_case_sha256": report["v1_case_sha256"], "split_sha256": report["split_sha256"],
        "corpus_sha256": report["corpus_sha256"], "judge_summary_sha256": digest_file(judgement / "summary.json"),
        "judge_grades_sha256": digest_file(judgement / "grades.jsonl"),
        "sample_receipt_sha256": digest_file(sample_receipt), "spot_checked": len(sample),
        "files_sha256": {name: _digest(data) for name, data in files.items()},
    })
    return files


def _load_tokenizer(directory, receipt_path, expected_sha):
    receipt, observed_sha = _file_json(receipt_path)
    if observed_sha != expected_sha:
        raise ValueError("Tokenizer receipt digest mismatch")
    if receipt.get("mode") == "PUBLIC_TOKENIZER_SYNTHETIC_ROWS_CPU":
        receipt = {
            "model": receipt["model"], "model_revision": receipt["revision"], "asset_hashes": receipt["assets"],
        }
    assets = verify_assets(directory, receipt)
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(
        str(directory), local_files_only=True, trust_remote_code=False, use_fast=True,
    )
    if tokenizer.eos_token_id != QWEN_EOS_ID:
        raise ValueError("Unexpected Qwen tokenizer EOS")
    return tokenizer, {"tokenizer_receipt_sha256": observed_sha, "tokenizer_assets": assets}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("tokens", "promote"))
    for name in ("preview", "tokenizer", "tokenizer-receipt", "system-prompt", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--tokenizer-receipt-sha", required=True)
    parser.add_argument("--judgement", type=Path)
    parser.add_argument("--sample-receipt", type=Path)
    args = parser.parse_args(argv)
    if args.operation == "promote" and not (args.judgement and args.sample_receipt):
        parser.error("Promotion requires --judgement and --sample-receipt")
    try:
        tokenizer, pins = _load_tokenizer(args.tokenizer, args.tokenizer_receipt, args.tokenizer_receipt_sha)
        system = args.system_prompt.read_bytes().decode("utf-8")
        if args.operation == "promote":
            files = promote(args.preview, args.judgement, args.sample_receipt,
                            tokenizer=tokenizer, system=system, pins=pins)
            write_files(args.output, files)
            print(files["release.json"].decode("utf-8"), end="")
            return 0
        token_report = inspect_tokens(args.preview, tokenizer, system, pins=pins)
        with args.output.open("xb") as file:
            file.write(json_bytes(token_report))
        print(json_bytes(token_report).decode("utf-8"), end="")
        return 3 if any(not row["config_sha256"] for row in token_report["seeds"].values()) else 0
    except (ImportError, KeyError, TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
