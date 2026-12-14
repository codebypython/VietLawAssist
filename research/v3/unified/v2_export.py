"""Compile the complete V2 authoring cohort and its quarantined training preview."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from importlib import import_module
from pathlib import Path
import re

from .dev_release import json_bytes, jsonl_bytes
from .judge import spotcheck
from .judge_schema import Case, require_nfc, strict_json
from .judge_sources import SourceCatalog, canonical
from .pilot_export import (
    SPLITS, TRAINING_ID, VERSION, _digest, _read_object, _read_records, _v1_roster,
    context_preview, write_files,
)
from .pilot_export_distractors import candidates as distractor_candidates
from .pilot_export_release import _unique_rows
from .splits import FUTURE_COUNTS, MODES, PILOT_COUNTS, SEED, build_split_lock, check_cross_split

MODULE_BY_MODE = dict(zip(MODES, (
    "v2_qppl", "v2_qhpl", "v2_vppl", "v2_civil", "v2_age", "v2_tf", "v2_theory", "v2_free",
), strict=True))
ROW_ID = re.compile(r"v([12])-[a-z0-9]+(?:-[a-z0-9]+)*\Z")
NEW_COUNTS = {split: FUTURE_COUNTS[split] - PILOT_COUNTS[split] for split in SPLITS}
TOTAL = sum(FUTURE_COUNTS[split] for split in SPLITS) * len(MODES)


def _v2_roster(lock):
    inherited = {root for roots in _v1_roster(lock).values() for root in roots}
    reserved = defaultdict(list)
    for item in lock["families"]:
        versions, family_id = item.get("dataset_versions"), item["id"]
        if family_id in inherited and versions != ["V1", "V2"]:
            raise ValueError("V1 reservation is missing its V2 inheritance")
        if versions != ["V2"]:
            continue
        mode, split = item["mode"], item["split"]
        if mode not in MODES or split not in SPLITS or item["status"] != "reserved":
            raise ValueError("V2-only family must be a training or validation reservation")
        reserved[mode, split].append(family_id)
    observed = {key: len(ids) for key, ids in reserved.items()}
    if observed != {(mode, split): size for mode in MODES for split, size in NEW_COUNTS.items()}:
        raise ValueError("Wrong cohort size in V2-only lock")
    return {key: sorted(ids) for key, ids in reserved.items()}


def _validate_case(row, version):
    require_nfc(row)
    case = Case.model_validate(row)
    match = ROW_ID.fullmatch(case.id)
    if match is None or int(match[1]) != version or len(case.id) > 96:
        raise ValueError(f"Case requires a v{version}-prefixed ID of at most 96 characters")
    if case.as_of is None or case.as_of.isoformat() != row.get("as_of"):
        raise ValueError(f"{case.id} needs an application date in YYYY-MM-DD")
    sources = case.required_sources
    if len(sources) > 5 or len(set(map(canonical, sources))) != len(sources):
        raise ValueError(f"{case.id} has duplicate or excessive supporting sources")
    if case.oracle.action == "answer" and not sources:
        raise ValueError(f"{case.id} has no supporting source")
    if len(set(case.rubric)) != len(case.rubric):
        raise ValueError(f"{case.id} repeats a rubric criterion")
    for field in ("variant_root", "source_group"):
        if not isinstance(row[field], str) or not TRAINING_ID.fullmatch(row[field]):
            raise ValueError(f"{case.id} has an invalid {field}")


def bind_cases(inherited, new_cases, lock):
    """Keep each inherited authoring row unchanged and bind new IDs by author order."""
    original_roster = {root: key for key, roots in _v1_roster(lock).items() for root in roots}
    new_roster = _v2_roster(lock)
    rows = [dict(row) for row in inherited]
    seen = set()
    for row in rows:
        _validate_case(row, 1)
        root = row["family_id"]
        if root in seen or original_roster.get(root) != (row["mode"], row.get("split")):
            raise ValueError("V1 does not match the inherited split or family reservation")
        seen.add(root)
    if seen != original_roster.keys():
        raise ValueError("V2 must inherit every V1 family")

    assigned = Counter()
    for candidate in new_cases:
        row = dict(candidate)
        mode, split = row.get("mode"), row.get("split")
        if mode not in MODES or split not in SPLITS:
            raise ValueError("V2 new cases need a valid mode and explicit train or validation split")
        if "family_id" in row:
            raise ValueError("V2 authors must not preset family_id")
        key = mode, split
        if assigned[key] >= len(new_roster[key]):
            raise ValueError(f"Too many V2 additions for {mode} {split}")
        family_id = new_roster[key][assigned[key]]
        assigned[key] += 1
        row.update(family_id=family_id, synthetic=True, verification_status="pending_two_tier")
        row.setdefault("variant_root", family_id)
        row.setdefault("source_group", family_id)
        _validate_case(row, 2)
        row.setdefault("distractor_sources", distractor_candidates(row))
        rows.append(row)
    if assigned != {key: len(roots) for key, roots in new_roster.items()}:
        raise ValueError("V2 additions must cover all 36 train and 4 validation cases in each mode")
    _unique_rows(rows, "V2 authoring cohort")
    return sorted(rows, key=lambda row: (SPLITS.index(row["split"]), row["mode"], row["family_id"]))


def authored_cases():
    for mode, name in MODULE_BY_MODE.items():
        module = import_module(f"{__package__}.{name}")
        for row in module.CASE_ROWS:
            if row.get("mode") != mode:
                raise ValueError(f"{name} contains a case for another mode")
            yield row


def prepare_files(v1_preview, new_cases, d80_path, lock_path, corpora):
    dev = _read_records(d80_path)
    d80_sha = _digest(d80_path.read_bytes())
    lock = _read_object(lock_path)
    split_sha = _digest(lock_path.read_bytes())
    if lock != build_split_lock(dev, d80_sha256=d80_sha):
        raise ValueError("The split lock does not reproduce from the supplied frozen D80")

    parent_report_path = v1_preview / "report.json"
    parent_report = _read_object(parent_report_path)
    parent_case_path = v1_preview / "cases.jsonl"
    parent_sha = _digest(parent_case_path.read_bytes())
    if (parent_report.get("dataset") != "V1" or parent_report.get("plan_version") != VERSION
            or parent_report.get("split_sha256") != split_sha or parent_report.get("d80_sha256") != d80_sha
            or parent_report.get("files_sha256", {}).get("cases.jsonl") != parent_sha):
        raise ValueError("V1 case bytes and split must match the frozen parent preview")

    rows = bind_cases(_read_records(parent_case_path), new_cases, lock)
    flags = check_cross_split([*dev, *rows], include_same_split=True)
    training, spans, source_audit = context_preview(rows, SourceCatalog.load(corpora))
    sample = spotcheck([dict(row, disagreement=False) for row in rows], ratio=0.18)
    files = {
        "cases.jsonl": jsonl_bytes(rows),
        "source-audit.jsonl": jsonl_bytes(source_audit),
        "training-preview/train.jsonl": jsonl_bytes(training.get("train", [])),
        "training-preview/validation.jsonl": jsonl_bytes(training.get("validation", [])),
        "training-preview/spans.jsonl": jsonl_bytes(spans),
        "leakage.json": json_bytes({
            "seed": SEED, "scope": ["D80", "V2 train", "V2 validation"],
            "examined_cases": len(dev) + len(rows), "flags": flags,
        }),
        "spotcheck-plan.json": json_bytes(sample),
    }
    failed = sorted(row["id"] for row in source_audit if not row["preview_ready"])
    files["report.json"] = json_bytes({
        "dataset": "V2", "plan_version": VERSION, "seed": SEED,
        "verification_status": "pending_two_tier", "training_allowed": False,
        "inherited_v1_cases": sum(PILOT_COUNTS.values()) * len(MODES),
        "added_v2_cases": sum(NEW_COUNTS.values()) * len(MODES),
        "v1_case_sha256": parent_sha, "v1_report_sha256": _digest(parent_report_path.read_bytes()),
        "by_mode_and_split": {mode: {split: FUTURE_COUNTS[split] for split in SPLITS} for mode in MODES},
        "preview_ready_sources": len(rows) - len(failed), "rows_without_verified_sources": failed,
        "rows_with_distractor_candidates": sum(bool(row["distractor_sources"]) for row in source_audit),
        "leakage_flags": len(flags), "d80_sha256": d80_sha, "split_sha256": split_sha,
        "corpus_sha256": [_digest(path.read_bytes()) for path in corpora],
        "files_sha256": {name: _digest(contents) for name, contents in files.items()},
    })
    return files


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v1-preview", required=True, type=Path)
    parser.add_argument("--d80", required=True, type=Path)
    parser.add_argument("--split-lock", required=True, type=Path)
    parser.add_argument("--corpus", required=True, action="append", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        files = prepare_files(args.v1_preview, authored_cases(), args.d80, args.split_lock, args.corpus)
        write_files(args.output, files)
    except (ImportError, AttributeError, KeyError, TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))
    raw = files["report.json"].decode("utf-8")
    report = strict_json(raw)
    print(raw, end="")
    return 3 if report["leakage_flags"] or report["rows_without_verified_sources"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
