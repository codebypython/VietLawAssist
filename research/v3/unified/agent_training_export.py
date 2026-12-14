"""Build Kaggle inputs from the independently replayed Codex grading session."""

from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path
import re

from VietLawAssist_Cloud_V2.training.v3 import qlora

from . import owner_intake, spot_review
from .dev_release import json_bytes, jsonl_bytes
from .judge_schema import strict_json
from .judge_sources import SourceCatalog
from .pilot_export import SPLITS, VERSION, context_preview, write_files
from .pilot_export_release import TRAINING

DATASETS = ("V1", "V2")
REVIEW_HTML_SHA = "e0320e44c13e8092f3f35569554552c53700fd47a629dd204f72a090054a18b3"
REVIEW_BUNDLE_SHA = "9df61ac2e4d90393743b053a917833ed4eeed3421119132d38bb2e77d43caade"
ALIGNMENT_SHA = "b8c8b740cd561e24b7c030fa6376a6d4575895764ff6ed26ef74bf7427d5d4e7"
LEGAL_SHA = "0f395cb7c200b144c40ee7f6f884d17dd56eff49ebe85f8331e7732754765460"
OWNER_DATA = re.compile(rb'<script type="application/json" id="review-data">(.*?)</script>', re.S)


def _digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def _object(raw: bytes) -> dict:
    value = strict_json(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def _bound_review(path: Path, original: dict) -> dict:
    """Use the published sheet, retaining every replayed V1 and V2 binding."""
    html = owner_intake._locked(path, REVIEW_HTML_SHA)
    models = OWNER_DATA.findall(html)
    if len(models) != 1:
        raise ValueError("Expected one published review model")
    sheet = _object(models[0])
    bundle = sheet.pop("bundle_sha256")
    if (sheet["schema"] != spot_review.SCHEMA
            or _digest(spot_review.canonical(sheet)) != bundle or bundle != REVIEW_BUNDLE_SHA):
        raise ValueError("The published review model digest differs")
    for version in DATASETS:
        if (sheet["cohorts"][version] != original["cohorts"][version]
                or [item for item in sheet["items"] if version in item["membership"]]
                != [item for item in original["items"] if version in item["membership"]]):
            raise ValueError(f"The published sheet changed the sampled or flagged cases for {version}")
    return {**sheet, "bundle_sha256": bundle}


def _check_alignment(version: str, report: dict, alignment: dict) -> list[str]:
    statuses = (
        "byte_identical_judge_messages", "identical_source_evidence",
        "deterministic_clean", "matching_offline_grades_on_identical_inputs",
    )
    final_corpus = [LEGAL_SHA, *report["corpus_sha256"][1:]]
    if (alignment["counts"] != dict.fromkeys(statuses, owner_intake.COUNTS[version])
            or alignment["changed_case_ids"]
            or alignment["cases_sha256"] != report["cases_sha256"]
            or alignment["prior_manifest_sha256"] != report["manifest_sha256"]
            or alignment["prior_summary_sha256"] != report["grade_summary_sha256"]
            or alignment["prior_response_batch_sha256"] != report["response_batch_sha256"]
            or alignment["corpus_sha256"] != final_corpus):
        raise ValueError(f"{version} is not aligned with the final corpus")
    return final_corpus


def _read_rows(raw: bytes) -> list[dict]:
    return [_object(line) for line in raw.splitlines() if line.strip()]


def _verify_dataset(version: str, workspace: Path, report: dict, alignment: dict, catalog) -> dict:
    final_corpus = _check_alignment(version, report, alignment)
    out = workspace / "unified"
    preview = out / owner_intake.PREVIEWS[version][0]
    preview_manifest = _object(owner_intake._locked(preview / "report.json", report["preview_sha256"]))
    owner_intake._locked(out / "dev/split.lock.json", report["split_sha256"])
    cases = _read_rows(owner_intake._locked(preview / "cases.jsonl", report["cases_sha256"]))
    training, spans, audit = context_preview(cases, catalog)
    if (len(audit) != len(cases) or any(row["failed_sources"] for row in audit)
            or jsonl_bytes(audit) != owner_intake._locked(
                preview / "source-audit.jsonl", preview_manifest["files_sha256"]["source-audit.jsonl"])):
        raise ValueError(f"Training source resolution changed on the final corpus for {version}")
    regenerated = {"spans.jsonl": jsonl_bytes(spans)}
    regenerated.update({f"{split}.jsonl": jsonl_bytes(training[split]) for split in SPLITS})
    for name, path in TRAINING.items():
        original = owner_intake._locked(preview / path, preview_manifest["files_sha256"][path])
        if regenerated[name] != original:
            raise ValueError(f"Training data for {version} changed on the final corpus: {name}")

    audit_dir = out / "judge-packets" / f"{version.lower()}-corrected" / "audit-final"
    grade_summary = _object(owner_intake._locked(audit_dir / "summary.json", report["grade_summary_sha256"]))
    grades_sha = grade_summary["report_sha256"]["grades.jsonl"]
    grades = spot_review.object_rows(owner_intake._locked(audit_dir / "grades.jsonl", grades_sha))
    indexed = {row["id"]: row for split in SPLITS for row in training[split]}
    if indexed.keys() != grades.keys() or len(indexed) != owner_intake.COUNTS[version]:
        raise ValueError(f"The verified grade set does not cover {version}")
    token_gate = owner_intake._verify_token_gate(version, workspace)
    gate_path = out / owner_intake.TOKEN_GATES[version][0]
    token_report = _object(owner_intake._locked(gate_path, token_gate))
    token_receipt = token_report.get("pins", token_report)["tokenizer_receipt_sha256"]
    if token_report["system_prompt_sha256"] != owner_intake.SYSTEM_SHA:
        raise ValueError(f"{version} used a different system prompt")
    owner_intake._locked(out / "v2/system.txt", owner_intake.SYSTEM_SHA)
    return {
        "evidence": {
            **report, "cases": len(indexed), "corpus_sha256": final_corpus,
            "preview_corpus_sha256": report["corpus_sha256"],
            "final_manifest_sha256": alignment["final_manifest_sha256"],
            "grades_sha256": grades_sha, "encoding_receipt_sha256": token_gate,
            "tokenizer_receipt_sha256": token_receipt,
        },
        "training": indexed, "files": regenerated, "grades": grades,
    }


def _verify_workspace(workspace: Path, repo: Path) -> tuple[dict, dict]:
    out = workspace / "unified"
    original, reports = owner_intake._verify_session(workspace, repo)
    sheet = _bound_review(out / "spot-review-final/index.html", original)
    alignment = _object(owner_intake._locked(out / "regrade-legal-final-002/summary.json", ALIGNMENT_SHA))
    if alignment["final_legal_sha256"] != LEGAL_SHA:
        raise ValueError("Unexpected final legal corpus in aligned grades")
    sources = [
        out / "legal-next-4-final/vietlaw_legal.db", out / "academic/academic.sqlite",
        repo / "VietLawAssist_Cloud_V2/data/canonical_2026/canonical_curriculum_2026.json",
    ]
    for path, expected in zip(sources, [LEGAL_SHA, *reports["V1"]["corpus_sha256"][1:]], strict=True):
        owner_intake._locked(path, expected)
    catalog = SourceCatalog.load(sources)
    verified = {
        version: _verify_dataset(version, workspace, reports[version], alignment["datasets"][version], catalog)
        for version in DATASETS
    }
    return sheet, verified


def _release(version: str, data: dict, checked: list[str], owner_sha256: str) -> dict[str, bytes]:
    files = dict(data["files"])
    rows = data["training"]
    grades = data["grades"]
    sampled = set(checked)
    if sampled - rows.keys() or rows.keys() != grades.keys():
        raise ValueError(f"Approval or independent grade set differs from {version}")
    receipts, bindings = [], []
    for row_id, row in rows.items():
        grade = grades[row_id]
        model = grade["judge_model_reported"]
        if (grade["verification_status"] != "offline_verified" or grade["response_kind"] != "independent_agent"
                or grade["judge_model_observed"] is not None or model != owner_intake.JUDGE_LABEL
                or grade["critical"] is not False or grade["disagreement"] is not False
                or grade["correct"] is not True or grade["judge_error"] is not None
                or not all(re.fullmatch(r"[0-9a-f]{64}", grade[key]) for key in ("packet_sha256", "response_sha256"))):
            raise ValueError(f"Invalid independent grade for {row_id}")
        digest = qlora.digest(row)
        receipts.append({
            "id": row_id, "row_sha256": digest, "deterministic_pass": True, "judge_pass": True,
            "judge_model": model, "status": "spot_checked" if row_id in sampled else "auto_verified",
        })
        bindings.append({
            "id": row_id, "row_sha256": digest, "packet_sha256": grade["packet_sha256"],
            "response_sha256": grade["response_sha256"], "invocation_id_reported": grade["invocation_id_reported"],
            "prior_verification_status": grade["verification_status"],
        })
    files["verification.jsonl"] = jsonl_bytes(receipts)
    files["judge-bindings.jsonl"] = jsonl_bytes(bindings)
    files["release.json"] = json_bytes({
        "schema": "vietlaw-training-export/1", "dataset": version, "plan_version": VERSION,
        "judge_kind": "independent_agent", "judge_model_reported": owner_intake.JUDGE_LABEL,
        "judge_model_observed": None, "live": False, "acceptance_evidence": False,
        "evidence": data["evidence"], "alignment_sha256": ALIGNMENT_SHA,
        "owner_sha256": owner_sha256, "review_bundle_sha256": REVIEW_BUNDLE_SHA,
        "spot_checked": len(sampled), "auto_verified": len(rows) - len(sampled),
        "files_sha256": {name: _digest(blob) for name, blob in files.items()},
    })
    return files


def prepare(workspace: Path, repo: Path, *, owner_export: Path | None = None,
            owner_sha256: str | None = None) -> tuple[dict, dict[str, dict[str, bytes]]]:
    if (owner_export is None) != (owner_sha256 is None):
        raise ValueError("Owner export and its independently supplied SHA-256 are required together")
    owner = _object(owner_intake._locked(owner_export, owner_sha256)) if owner_export else None
    sheet, verified = _verify_workspace(workspace, repo)
    reviewed = owner_intake.verify_owner_export(owner, sheet) if owner is not None else None
    packages = {
        version: _release(version, data, reviewed[version], owner_sha256) for version, data in verified.items()
    } if reviewed is not None else {}
    summary = {
        "schema": "vietlaw-training-export-preflight/1", "judge_model_reported": owner_intake.JUDGE_LABEL,
        "judge_kind": "independent_agent", "judge_model_observed": None, "live": False,
        "acceptance_evidence": False, "review_bundle_sha256": sheet["bundle_sha256"],
        "owner_review_complete": reviewed is not None, "owner_sha256": owner_sha256,
        "export_authorized": reviewed is not None, "training_started": False,
        "datasets": {version: data["evidence"] for version, data in verified.items()},
    }
    return summary, packages


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--owner-export", type=Path)
    parser.add_argument("--owner-sha256")
    parser.add_argument("--output", type=Path, help="New directory for both exports once owner review passes")
    args = parser.parse_args(argv)
    if args.output is not None and args.owner_export is None:
        parser.error("Writing export files requires the real owner's review")
    if args.output is not None and args.output.exists():
        parser.error("Export destination already exists")
    try:
        summary, packages = prepare(args.workspace, args.repo, owner_export=args.owner_export,
                                    owner_sha256=args.owner_sha256)
        if args.output is not None:
            files = {f"{version}/{name}": blob for version, package in packages.items()
                     for name, blob in package.items()}
            summary["release_manifest_sha256"] = {key: _digest(value["release.json"]) for key, value in packages.items()}
            files["receipt.json"] = json_bytes(summary)
            write_files(args.output, files)
    except (ImportError, KeyError, OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(json_bytes(summary).decode("utf-8"), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
