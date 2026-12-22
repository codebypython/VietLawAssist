"""Verify the session's independent grading, previews, and submitted owner review.

The output is a preflight receipt. The report records local agent attribution,
the owner's supplied name, and the independently provided hash of the review.
It does not issue a Kaggle release or attest a provider API model identity.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
import re

from VietLawAssist_Cloud_V2.training.v3.tokenizer_probe import MODEL

from . import judge_packets, pilot_export_release, pilot_export_tokenizer, spot_review, v2_export_release
from .dev_release import json_bytes
from .judge_schema import strict_json
from .pilot_export import VERSION, _read_records

JUDGE_LABEL = "gpt-6-codex-agent"
AS_OF = date(2026, 12, 14)
BUNDLE_SHA = "445b20aaa3b0b9434e73ff58ee1e25051d489919608147f83855013246d8a8e9"
REVIEW_HTML_SHA = "e5183e1c20a2925260e00552dd351745a08df54653fef1a6d3bbe9653b57b46b"
SYSTEM_SHA = "20f01503447b3e5fef9b69558d7ee5e51dbe08d7522cda8a87e716df2483d032"

# Pins taken from the actual reviewed session. There is no arbitrary report intake.
REPORT_PINS = {
    "D80": (
        "36a7e45e7727029a13c37d916f6cb07eca7860693c2994ddfd9baadac4822961",
        "4584111abc957ebd6f9389a89a412115f13ac3f11baf058576df1083342cdfb3",
        "90aaed589cbfed2e88cbc8e3b9598e7d2caf27e352882fbce952f1d4a87bbf34",
        "874dba2f78e3eb4c1a414d27ac00cac8e7dcefd3c80945513034808cc22a0a79",
        "3da0e091477a0e6a85cbabff1472f6afa52e9c9a08ed0dfd5d6dbee7531d24a3",
    ),
    "V1": (
        "918da8e55d6b5af55a5ec072ff209cddba96b6eb1d4716ff83ce1ee0563b6765",
        "76c31426743e1d76acf889252149b79f4866dbf05c3c49bee9d5715784fa3bcb",
        "d286497940e4a51b01fc451881ff3735bebfeb9cfaccd8e94555e4969b7f0eb5",
        "d10a7e701381094c100f9a17486dedc9655c4b2889748a56bf87cf8d579bebe5",
        "9b71b57478dda6bf75f9c42c3424c938dc9a9307e29d4070a05ec6594bb23d2e",
    ),
    "V2": (
        "db1806e34e1e601006cf1737e09eee24c46b93fb1c3a70d043d10722c99fa77d",
        "944ea96110b525b532441ac82adeed31520f1834cde35fa43f492604a3a7c58f",
        "c15502baa24cf60dd2441fc0dbac020658d7a30032ec47a6061bd1f65dd5d73a",
        "78ec9d79fab510699e1c77153cbfc1ff976c7a7eb7a5d650db9d155f78a04983",
        "112a6863a2ec6a4de564491a05528b4828d964c96931ccf3ff53f4e0a9399887",
    ),
}
PREVIEWS = {
    "V1": ("pilot/v1-candidates-007", "89354923b0edcd267a6aecd8d821935e0c88a74784c8d1f8401fecc19d7f282e"),
    "V2": ("v2/v2-candidates-002", "e8945dde201470656370d871ba50f07aa6eb30d4301e4397d9e0ccd9725d015b"),
}
TOKEN_GATES = {
    "V1": ("pilot/v1-tokenizer-verified-007.json", "a92ea3b46ec275c235fd88fe36f98f1019f493301efb08f28f99e8404cd9c058"),
    "V2": ("v2/v2-tokenizer-002.json", "74765eac94c78322933e8cc91f61e90d6637d7907aa9893910605c018ef8ba57"),
}
TOKEN_RECEIPTS = {
    "V1": "03-knowledge/tokenizer-probe.json",
    "V2": "04-execution/artifacts/E04/001/training/qwen-verified.json",
}
COUNTS = {"D80": 80, "V1": 192, "V2": 512}


def _locked(path: Path, expected: str) -> bytes:
    if not isinstance(expected, str) or not re.fullmatch(judge_packets.SHA_PATTERN, expected):
        raise ValueError(f"Invalid independent digest for {path.name}")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"content digest mismatch for {path.name}")
    return raw


def _verify_archived_source(source: Path, archive: Path, expected: str) -> None:
    if sha256(source.read_bytes()).hexdigest() == expected:
        return
    original = _locked(archive / source.name, expected)
    # The integration commit standardized line endings and the trailing newline.
    normalized = original.replace(b"\r\n", b"\n").rstrip(b"\n") + b"\n"
    if source.read_bytes() != normalized:
        raise ValueError(f"Current judge source differs from the recorded source: {source.name}")


def _verify_attribution(dataset: str, kind: str, model: str, invocation: str,
                        *, corrected: bool) -> None:
    known = (
        {f"/root/judge_d{i:02d}" for i in range(1, 5)} if dataset == "D80"
        else {f"/root/judge_v{i:02d}" for i in range(1, 17)}
    )
    if corrected:
        known = {"/root/judge_corrections"}
    if kind != "independent_agent" or model != JUDGE_LABEL or invocation not in known:
        raise ValueError("Missing or inconsistent independent invocation attribution")


def _verify_preview(dataset: str, home: Path, spec: judge_packets.PacketInputs, manifest: dict) -> dict:
    rel, expected = PREVIEWS[dataset]
    directory = home / rel
    report = strict_json(_locked(directory / "report.json", expected).decode("utf-8"))
    if (report["dataset"] != dataset or report["plan_version"] != VERSION
            or report["files_sha256"]["cases.jsonl"] != manifest["input_sha256"]["cases"]
            or report["corpus_sha256"] != manifest["input_sha256"]["corpus"]
            or directory / "cases.jsonl" != spec.cases
            or report["training_allowed"] is not False or report["leakage_flags"] != 0
            or report["verification_status"] != "pending_two_tier"
            or report["preview_ready_sources"] != COUNTS[dataset]
            or report["rows_without_verified_sources"] != []):
        raise ValueError(f"{dataset} preview is not bound to the verified cases")
    if dataset == "V2":
        _, originals = v2_export_release._verify_preview(directory)
        training = v2_export_release._training_rows(directory)
    else:
        for filename, digest in report["files_sha256"].items():
            _locked(directory / filename, digest)
        originals = pilot_export_release._unique_rows(_read_records(spec.cases), "V1 authored cases")
        training = pilot_export_release._training_rows(directory)
    if training.keys() != originals.keys():
        raise ValueError(f"{dataset} training preview is missing reviewed cases")
    for case_id, row in training.items():
        case = originals[case_id]
        if (any(row.get(key) != case[key] for key in ("id", "split", "family_id", "question", "as_of"))
                or row["task"] != case["mode"] or row["answer"] != case["gold"]):
            raise ValueError(f"{dataset} training preview changed the text of {case_id}")
    return {"preview_sha256": expected, "split_sha256": report["split_sha256"]}


def _verify_token_gate(dataset: str, workspace: Path) -> str:
    home = workspace / "unified"
    rel, expected = TOKEN_GATES[dataset]
    gate = strict_json(_locked(home / rel, expected).decode("utf-8"))
    preview = home / PREVIEWS[dataset][0]
    assets = workspace / "03-knowledge/locks/tokenizer-cpu/assets"
    receipt = workspace / TOKEN_RECEIPTS[dataset]
    if (version("transformers"), version("tokenizers")) != ("4.51.3", "0.21.1"):
        raise ValueError("The pinned Qwen tokenizer dependencies are required")
    if dataset == "V1":
        _locked(receipt, gate["tokenizer_receipt_sha256"])
        actual = pilot_export_tokenizer.check(preview, assets, receipt)
        valid = actual["encoded_cases"] == COUNTS[dataset] and not actual["rejected"]
    else:
        system = _locked(home / "v2/system.txt", SYSTEM_SHA).decode("utf-8")
        tokenizer, pins = v2_export_release._load_tokenizer(assets, receipt, gate["pins"]["tokenizer_receipt_sha256"])
        actual = v2_export_release.inspect_tokens(preview, tokenizer, system, pins=pins)
        valid = all(
            report["encoded_cases"] == COUNTS[dataset] and not report["rejected"] and report["config_sha256"]
            for report in actual["seeds"].values()
        )
    if not valid or actual != gate:
        raise ValueError(f"{dataset} Qwen encoding differs from the pinned result")
    return expected


def _replay_grades(dataset: str, current: Path, original: Path, archive: Path,
                   spec: judge_packets.PacketInputs) -> tuple[dict, dict]:
    manifest_pin, response_pin, summary_pin, compare_pin, prior_pin = REPORT_PINS[dataset]
    manifest = strict_json(_locked(current / "manifest.json", manifest_pin).decode("utf-8"))
    summary = strict_json(_locked(current / "audit-final/summary.json", summary_pin).decode("utf-8"))
    compare = strict_json(_locked(current / "input-check.json", compare_pin).decode("utf-8"))
    _locked(original / "summary.json", prior_pin)
    response_path = current / "verified-inputs.jsonl"
    _locked(response_path, response_pin)
    reports = {name: _locked(current / "audit-final" / name, digest)
               for name, digest in summary["report_sha256"].items()}
    if (summary["live"] is not False or summary["smoke"] is not False
            or summary["acceptance_evidence"] is not False or summary["manifest_sha256"] != manifest_pin
            or summary["critical"] != 0 or summary["disagreements"] != 0
            or summary["pending"] != 0 or summary["response_batch_sha256"] != [response_pin]
            or summary["response_kinds"] != {"independent_agent": COUNTS[dataset]}
            or summary["statuses"] != {"offline_verified": COUNTS[dataset]}):
        raise ValueError(f"{dataset} audit is incomplete or misstates model provenance")
    grades = spot_review.object_rows(reports["grades.jsonl"])
    rebased = spot_review.object_rows(b"\n".join(json_bytes(row) for row in compare["rows"]))
    regenerated, generated_files, cases, predictions, rubric, catalog = judge_packets._build(spec)
    config = manifest["config"]
    _verify_archived_source(Path(judge_packets.__file__), archive, config["packet_code_sha256"])
    for module in (judge_packets.judge, judge_packets.judge_checks, judge_packets.judge_remote,
                   judge_packets.judge_schema, judge_packets.judge_sources):
        source = Path(module.__file__)
        _verify_archived_source(source, archive, config["grading_code_sha256"][source.name])
    # Rebuild packets with current inputs. The original run hash reflects exact
    # code bytes before the integration commit standardized line endings.
    compare_fields = set(config) - {"packet_code_sha256", "grading_code_sha256"}
    if (any(config[key] != regenerated["config"][key] for key in compare_fields)
            or regenerated["input_sha256"] != manifest["input_sha256"]):
        raise ValueError(f"{dataset} replay configuration differs")
    entries = {entry["id"]: entry for entry in manifest["packets"]}
    refreshed = {entry["id"]: entry for entry in regenerated["packets"]}
    responses, batch_hashes = judge_packets._load_responses([response_path], entries, manifest_pin)
    if (entries.keys() != refreshed.keys() or entries.keys() != responses.keys()
            or entries.keys() != grades.keys() or entries.keys() != rebased.keys()
            or len(entries) != COUNTS[dataset] or batch_hashes != [response_pin]):
        raise ValueError(f"{dataset} authored grade rows or packet rows are missing")
    for case_id, entry in entries.items():
        if not re.fullmatch(r"packets/[0-9]{4}\.json", entry["file"]):
            raise ValueError("Invalid independently graded packet path")
        raw = _locked(current / entry["file"], entry["sha256"])
        old = strict_json(raw.decode("utf-8"))
        fresh = strict_json(generated_files[refreshed[case_id]["file"]].decode("utf-8"))
        if (old.pop("run_sha256") != manifest["run_sha256"]
                or fresh.pop("run_sha256") != regenerated["run_sha256"]
                or json_bytes(old) != json_bytes(fresh)):
            raise ValueError(f"Generated prompt or case changed for {case_id}")
        response = responses[case_id]
        attributed = rebased[case_id]
        if attributed["new_packet_sha256"] != entry["sha256"] or type(attributed["regraded"]) is not bool:
            raise ValueError(f"Correction attribution changed for {case_id}")
        _verify_attribution(dataset, response.kind, response.model, response.invocation_id,
                            corrected=attributed["regraded"])
        replay = judge_packets._record(
            cases[case_id], predictions[case_id], judge_packets._ImportedGrade(response),
            rubric, catalog, spec.as_of, authored=True,
        )
        if (replay["verification_status"] != "auto_verified" or replay["judge_error"] is not None
                or replay["judge_model_observed"] is not None):
            raise ValueError(f"Independent + deterministic verification failed for {case_id}")
        replay.update(verification_status="offline_verified", packet_sha256=entry["sha256"],
                      judge_model_reported=response.model, invocation_id_reported=response.invocation_id,
                      response_kind=response.kind, response_sha256=judge_packets.digest_json(
                          response.model_dump(mode="json")))
        if json_bytes(replay) != json_bytes(grades[case_id]):
            raise ValueError(f"Replayed result differs from pinned report for {case_id}")
    return manifest, {"cases": COUNTS[dataset], "manifest_sha256": manifest_pin,
                      "cases_sha256": summary["case_sha256"], "corpus_sha256": summary["corpus_sha256"],
                      "grade_summary_sha256": summary_pin, "response_batch_sha256": response_pin}


def _verify_session(workspace: Path, repo: Path) -> tuple[dict, dict]:
    home = workspace / "unified"
    judge_root = home / "judge-packets"
    sources = (home / "legal-next-3/vietlaw_legal.db", home / "academic/academic.sqlite",
               repo / "VietLawAssist_Cloud_V2/data/canonical_2026/canonical_curriculum_2026.json")
    inputs, reports = {}, {}
    for dataset in spot_review.COHORTS:
        current = judge_root / f"{dataset.lower()}-corrected"
        original = judge_root / f"{dataset.lower()}-independent" / spot_review.REPORT_DIR[dataset]
        case_path = (home / "dev-audit/errata-2/d80_scoring_errata_2.jsonl" if dataset == "D80"
                     else home / PREVIEWS[dataset][0] / "cases.jsonl")
        spec = judge_packets.PacketInputs(dataset, case_path, sources, None, AS_OF, JUDGE_LABEL, MODEL)
        manifest, reports[dataset] = _replay_grades(dataset, current, original, home / "audit-original-code", spec)
        if dataset in PREVIEWS:
            reports[dataset].update(_verify_preview(dataset, home, spec, manifest))
        inputs[dataset] = current, original
    sheet = spot_review.build(inputs)
    if sheet["bundle_sha256"] != BUNDLE_SHA:
        raise ValueError("The required owner sample does not match the pinned review bundle")
    _locked(home / "spot-review/index.html", REVIEW_HTML_SHA)
    return sheet, reports


def verify_owner_export(payload: dict, sheet: dict) -> dict[str, list[str]]:
    """Verify every explicit approval and its exact case memberships."""
    if (not isinstance(payload, dict)
            or set(payload) != {"schema", "bundle_sha256", "exported_at", "reviewer",
                                "cohorts", "resume_case_key", "entries", "totals"}
            or payload["schema"] != sheet["schema"] or payload["bundle_sha256"] != sheet["bundle_sha256"]
            or payload["reviewer"] != "Kiên" or json_bytes(payload["cohorts"]) != json_bytes(sheet["cohorts"])):
        raise ValueError("The owner export does not match the locked review bundle and reviewer")
    exported = payload["exported_at"]
    if not isinstance(exported, str) or not exported.endswith("Z"):
        raise ValueError("Invalid browser export timestamp")
    if datetime.fromisoformat(exported).utcoffset() != timedelta(0):
        raise ValueError("Invalid browser export timestamp")
    expected = {item["key"]: item for item in sheet["items"]}
    entries = payload["entries"]
    totals = {"required": len(expected), "reviewed": len(expected)}
    resume = payload["resume_case_key"]
    if (not isinstance(entries, list) or len(entries) != len(expected)
            or json_bytes(payload["totals"]) != json_bytes(totals)
            or not (resume is None or isinstance(resume, str) and resume in expected)):
        raise ValueError("The complete owner review must cover every sampled and flagged case")
    reviewed = {name: [] for name in sheet["cohorts"]}
    seen = set()
    for entry in entries:
        if (not isinstance(entry, dict) or set(entry) != {"key", "decision", "memberships"}
                or not isinstance(entry["key"], str) or entry["key"] not in expected or entry["key"] in seen):
            raise ValueError("Duplicate, unknown, or incomplete owner review case")
        decision = entry["decision"]
        if (not isinstance(decision, dict) or set(decision) != {"status", "note"}
                or decision["status"] != "approve" or not isinstance(decision["note"], str)
                or len(decision["note"].encode("utf-16-le")) > 4000):
            raise ValueError("Every sampled and flagged case requires explicit approval")
        membership = {
            name: {key: member[key] for key in ("id", "packet_sha256", "row_sha256")}
            for name, member in expected[entry["key"]]["membership"].items()
        }
        if entry["memberships"] != membership:
            raise ValueError("The owner export has a changed case binding")
        for name, info in membership.items():
            reviewed[name].append(info["id"])
        seen.add(entry["key"])
    return {name: sorted(ids) for name, ids in reviewed.items()}


def preflight(workspace: Path, repo: Path, *, owner_receipt: Path | None = None,
              owner_sha256: str | None = None) -> dict:
    if (owner_receipt is None) != (owner_sha256 is None):
        raise ValueError("Owner export and separately supplied SHA-256 must be supplied together")
    payload = (strict_json(_locked(owner_receipt, owner_sha256).decode("utf-8"))
               if owner_receipt is not None else None)
    sheet, reports = _verify_session(workspace, repo)
    reviewed = verify_owner_export(payload, sheet) if owner_receipt is not None else None
    if reviewed is not None:
        for dataset in PREVIEWS:
            reports[dataset]["encoding_receipt_sha256"] = _verify_token_gate(dataset, workspace)
    return {
        "schema": "vietlaw-agent-owner-preflight/1", "as_of": AS_OF.isoformat(),
        "independent_session_replayed": True, "judge_model_reported": JUDGE_LABEL,
        "judge_model_observed": None, "live": False, "acceptance_evidence": False,
        "review_bundle_sha256": sheet["bundle_sha256"], "reviewer_claim": "Kiên" if reviewed else None,
        "owner_receipt_sha256": owner_sha256, "owner_review_complete": reviewed is not None,
        "checked_ids": reviewed, "reports": reports, "training_authorized": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--owner-export", type=Path)
    parser.add_argument("--owner-sha256")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = preflight(args.workspace, args.repo, owner_receipt=args.owner_export,
                           owner_sha256=args.owner_sha256)
        with args.output.open("xb") as f:
            f.write(json_bytes(result))
    except (ImportError, KeyError, OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(json_bytes(result).decode("utf-8"), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())