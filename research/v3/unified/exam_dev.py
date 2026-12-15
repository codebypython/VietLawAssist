"""Validate and project the development-only V3.1 complex exam cohort."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import re
from typing import Any

from .splits import EXACT_THRESHOLD, MODES, family_id, normalize_question, shingles


DATA_DIR = Path(__file__).with_name("exam_dev_data")
CASES = DATA_DIR / "cases.jsonl"
VARIANTS = DATA_DIR / "variants.jsonl"
REPO_ROOT = Path(__file__).resolve().parents[3]

_ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_FAMILY = re.compile(r"fam_[0-9a-f]{20}\Z")
_FIELDS = frozenset({
    "id", "family_id", "question", "as_of", "split", "modes", "source_class", "origin",
    "topic_key", "features", "demands", "variant_of", "mutation",
})
_DEMAND_FIELDS = frozenset({"label", "mode", "anchor", "depends_on", "expected_action"})
_ORIGINS = {
    "side_chat_example": "VietLawAssist-side-chat-2026-12-15.md, Câu 3",
    "codex_authored_case": "VietLawAssist V3.1 developer-authored diagnostic",
}
_MUTATIONS = frozenset({"paraphrase", "reorder", "legal_change", "missing_facts"})
_DISPATCH_FIELDS = ("id", "family_id", "question", "as_of")
_D80_SHA256 = "b288c8b4faa2a3cbdc35a47834808c99e7a7a26aa417db3769e5b552549a5f77"

Row = Mapping[str, Any]


def _require(condition, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _unique_strings(value: object) -> bool:
    return (isinstance(value, list) and all(isinstance(x, str) and x.strip() for x in value)
            and len(set(value)) == len(value))


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    parts = dict(pairs)
    _require(len(parts) == len(pairs), "duplicate JSON field")
    return parts


def _read_jsonl_bytes(content: bytes, *, label: str) -> list[dict]:
    rows = []
    for number, line in enumerate(content.decode("utf-8").splitlines(), 1):
        try:
            value = json.loads(line, object_pairs_hook=_strict_object)
            _require(isinstance(value, dict), "row must be an object")
        except ValueError as exc:
            raise ValueError(f"invalid JSON object at {label} line {number}") from exc
        rows.append(value)
    _require(bool(rows), f"{label} is empty")
    return rows


def read_jsonl(path: Path) -> list[dict]:
    return _read_jsonl_bytes(path.read_bytes(), label=path.name)


def make_family_id(row: Row) -> str:
    return family_id(row["modes"][0], f"v31-dev-{row['topic_key']}")


def _check_case(row: Row) -> None:
    _require(row.keys() == _FIELDS, "development row has invalid fields")
    row_id = row["id"]
    _require(isinstance(row_id, str) and _ID.fullmatch(row_id), "invalid case ID")
    _require(row["split"] == "development", f"{row_id} must remain in development")
    actual_origin = _ORIGINS.get(str(row["source_class"]))
    _require(actual_origin and row["origin"] == actual_origin, f"{row_id}: invalid source claim")
    _require(isinstance(row["topic_key"], str) and _ID.fullmatch(row["topic_key"]),
             f"{row_id}: invalid family topic")
    _require(_unique_strings(row["modes"]) and row["modes"] and set(row["modes"]) <= set(MODES),
             f"{row_id}: invalid modes")
    _require(row["family_id"] == make_family_id(row), f"{row_id}: family ID differs from its canonical topic")
    _require(isinstance(row["as_of"], str) and date.fromisoformat(row["as_of"]).isoformat() == row["as_of"],
             f"{row_id}: invalid evaluation date")
    question = row["question"]
    _require(isinstance(question, str) and question.strip() == question and len(question.split()) >= 100,
             f"{row_id}: missing or too short for this development cohort")
    _require(_unique_strings(row["features"]) and len(row["features"]) >= 2, f"{row_id}: invalid features")
    demands = row["demands"]
    _require(isinstance(demands, list) and len(demands) >= 2, f"{row_id}: incomplete demand list")
    _validate_demands(row_id, question, demands, row["modes"])


def _validate_demands(row_id: str, question: str, demands: list[Row], modes: list[str]) -> None:
    existing = set()
    actual_modes = []
    current_marker = -1
    for demand in demands:
        _require(isinstance(demand, dict) and demand.keys() == _DEMAND_FIELDS,
                 f"{row_id}: demand fields must be structural")
        label = demand["label"]
        _require(isinstance(label, str) and re.fullmatch(r"(?:[1-9][0-9]*|[a-zđ])", label)
                 and label not in existing, f"{row_id}: invalid or duplicated demand label")
        start = re.search(fr"(?mi)^(?:Câu\s+{label}\s*[:.)]|{label}[.)])\s*", question)
        _require(start is not None and start.start() > current_marker, f"{row_id}: label absent or out of order")
        current_marker = start.start()
        anchor = demand["anchor"]
        _require(isinstance(anchor, str) and len(anchor) >= 12 and question.count(anchor) == 1
                 and question[start.end():].startswith(anchor), f"{row_id}: invalid demand anchor")
        dependencies = demand["depends_on"]
        _require(_unique_strings(dependencies) and set(dependencies) <= existing,
                 f"{row_id}: demand {label} depends on an unresolved demand")
        _require(demand["expected_action"] in ("answer", "clarify"), f"{row_id}: invalid development action")
        _require(demand["mode"] in modes, f"{row_id}: invalid demand mode")
        existing.add(label)
        if demand["mode"] not in actual_modes:
            actual_modes.append(demand["mode"])
    actual_labels = re.findall(r"(?mi)^(?:Câu\s+([1-9]\d*)\s*[:.)]|([1-9]\d*|[a-zđ])[.)])\s*", question)
    _require(len(actual_labels) == len(demands) and {left or right for left, right in actual_labels} == existing,
             f"{row_id}: incomplete demand labels")
    _require(actual_modes == modes, f"{row_id}: demand mode order differs")


def _roots(row: Row) -> frozenset[str]:
    return frozenset(str(row[key]) for key in ("family_id", "variant_root", "source_group") if row.get(key))


def _digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


@dataclass(frozen=True)
class Fingerprint:
    roots: frozenset[str]
    normalized_digest: str | None
    grams: frozenset[str]


def _fingerprint(row: Row) -> Fingerprint:
    roots = _roots(row)
    if "question" in row:
        _require(row.get("split") in {"development", "train", "validation"}, "raw held-out inputs are forbidden")
        return Fingerprint(roots, _digest(normalize_question(row["question"])),
                           frozenset(_digest(gram) for gram in shingles(row["question"])))
    normalized = row.get("normalized_sha256")
    grams = row.get("shingle_sha256s", ())
    _require(normalized is None or isinstance(normalized, str) and _SHA256.fullmatch(normalized),
             "invalid normalized question digest")
    _require(isinstance(grams, (tuple, list)) and all(isinstance(x, str) and _SHA256.fullmatch(x) for x in grams),
             "invalid shingle digests")
    return Fingerprint(roots, normalized, frozenset(grams))


def _overlap(left: Fingerprint, right: Fingerprint) -> tuple[str | None, float]:
    shared = len(left.grams & right.grams)
    total = len(left.grams) + len(right.grams) - shared
    jaccard = shared / total if total else 0.0
    if left.roots & right.roots:
        return "family_identity", jaccard
    if left.normalized_digest is not None and left.normalized_digest == right.normalized_digest:
        return "normalized_copy", jaccard
    if jaccard >= EXACT_THRESHOLD:
        return "similar_question", jaccard
    # A near-complete embedding can evade Jaccard when the larger question adds several parts.
    if shared >= 12 and shared / min(len(left.grams), len(right.grams)) >= 0.85:
        return "embedded_question", jaccard
    return None, jaccard


def find_collisions(cases: Iterable[Row], references: Iterable[Row]) -> list[dict]:
    """Compare known development/training text or precomputed held-out metadata.

    Call the latter from the held-out workflow with source text kept under its existing
    permissions. Hashes of individual shingles also stay inside that workflow.
    Only case IDs and collision reasons appear in the returned report.
    """
    fingerprints = [(case["id"], _fingerprint(case)) for case in cases]
    flags = []
    for ref in references:
        signature = _fingerprint(ref)
        for row_id, candidate in fingerprints:
            reason, score = _overlap(candidate, signature)
            if reason:
                flags.append({"case_id": row_id, "reference_id": ref["id"], "reference_split": ref["split"],
                              "reason": reason, "jaccard": round(score, 6)})
    return flags


def validate(cases: list[Row], variants: list[Row]) -> dict:
    _require(len(cases) == 20, "expected exactly 20 standalone development cases")
    all_rows = cases + variants
    for row in all_rows:
        _check_case(row)
    canonical = {row["id"]: row for row in cases}
    _require(len({row["id"] for row in all_rows}) == len(all_rows), "duplicate development ID")
    _require(len({row["family_id"] for row in cases}) == len(cases), "duplicate canonical family")
    for row in cases:
        _require(row["variant_of"] is None and row["mutation"] is None
                 and row["id"] == f"v31-dev-{row['topic_key']}", "invalid canonical case")
    for row in variants:
        parent = canonical.get(row["variant_of"])
        _require(parent is not None and row["id"].startswith(f"{parent['id']}-")
                 and all(row[key] == parent[key] for key in ("family_id", "topic_key", "source_class", "origin", "modes"))
                 and row["mutation"] in _MUTATIONS, "variant must keep its canonical family and source origin")
        required_parts = lambda value: [(x["label"], x["mode"], x["depends_on"]) for x in value["demands"]]
        _require(required_parts(row) == required_parts(parent), "variant changed the canonical demand structure")
    _require(len({row["question"] for row in all_rows}) == len(all_rows), "duplicate original question")
    fingerprints = [(row, _fingerprint(row)) for row in all_rows]
    for (left, first), (right, second) in combinations(fingerprints, 2):
        if left["family_id"] != right["family_id"]:
            flag, _ = _overlap(first, second)
            _require(flag is None, f"development family overlap {left['id']} / {right['id']}: {flag}")
    coverage = Counter(mode for row in cases for mode in row["modes"])
    _require(set(coverage) == set(MODES), "all eight modes must appear")
    _require(sum(row["source_class"] == "side_chat_example" for row in cases) == 1,
             "the handoff's illustrative case must be present exactly once")
    return {
        "schema": "vietlaw-exam-dev/1",
        "acceptance_evidence": False,
        "cases": len(cases),
        "families": len(canonical),
        "variants": len(variants),
        "coverage": dict(sorted(coverage.items())),
        "sources": dict(sorted(Counter(row["source_class"] for row in cases).items())),
        "case_demands": sum(len(row["demands"]) for row in cases),
        "multi_mode_cases": sum(len(row["modes"]) > 1 for row in cases),
        "cases_requiring_clarification": sum(
            any(demand["expected_action"] == "clarify" for demand in row["demands"]) for row in cases
        ),
    }


def project(cases: list[Row], variants: list[Row], *, include_variants: bool = False) -> list[dict]:
    validate(cases, variants)
    return [{field: row[field] for field in _DISPATCH_FIELDS}
            for row in (cases + variants if include_variants else cases)]


def _verified_reference(path: Path, pinned_sha256: str, split: str) -> list[dict]:
    raw = path.read_bytes()
    _require(isinstance(pinned_sha256, str) and _SHA256.fullmatch(pinned_sha256)
             and sha256(raw).hexdigest() == pinned_sha256, f"reference SHA-256 mismatch for {path.name}")
    rows = _read_jsonl_bytes(raw, label=path.name)
    allowed = ("id", "split", "family_id", "question")
    projected = []
    for row in rows:
        _require(row.get("split") == split
                 and all(isinstance(row.get(key), str) and row[key].strip() for key in allowed),
                 f"invalid {split} reference row")
        projected.append({key: row[key] for key in (*allowed, "variant_root", "source_group") if key in row})
    return projected


def audit_known_splits(home: Path, rows: list[Row]) -> dict:
    """Check the pinned D80, V1 and V2 development/training artifacts only."""
    d80_path = home / "unified" / "dev" / "d80.jsonl"
    records = _verified_reference(d80_path, _D80_SHA256, "development")
    counts = {"D80": len(records)}
    artifacts = {"D80": _D80_SHA256}
    for version in ("V1", "V2"):
        directory = home / "unified" / "ops-007" / "training" / "export-001" / version
        record = json.loads((directory / "release.json").read_bytes(), object_pairs_hook=_strict_object)
        _require(record.get("schema") == "vietlaw-training-export/1" and record.get("dataset") == version,
                 "invalid training provenance record")
        for split in ("train", "validation"):
            name = f"{split}.jsonl"
            pin = record["files_sha256"][name]
            subset = _verified_reference(directory / name, pin, split)
            counts[f"{version}/{split}"] = len(subset)
            artifacts[f"{version}/{split}"] = pin
            # V1 and V2 intentionally share some families. Preserve each pin and compare each version.
            records.extend({**row, "id": f"{version}/{row['id']}"} for row in subset)
    return {"rows": counts, "sha256": artifacts, "flags": find_collisions(rows, records)}


def _json_line(row: Row) -> str:
    return json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


def _write_new(path: Path, rows: Iterable[Row]) -> None:
    path = path.resolve()
    _require(not path.is_relative_to(REPO_ROOT), "write evidence outside the source worktree")
    with path.open("x", encoding="utf-8", newline="\n") as dest:
        dest.writelines(_json_line(row) for row in rows)


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    verify = sub.add_parser("verify", help="validate the committed development cohort")
    verify.add_argument("--vla-home", type=Path, help="local VietLawAssist data root for an optional overlap audit")
    verify.add_argument("--out", type=Path, help="new JSON record outside the worktree")
    dispatch = sub.add_parser("project", help="emit an input-only JSONL file")
    dispatch.add_argument("--out", type=Path, required=True)
    dispatch.add_argument("--include-variants", action="store_true")
    args = cli.parse_args(argv)
    cases, variants = read_jsonl(CASES), read_jsonl(VARIANTS)
    if args.command == "project":
        _write_new(args.out, project(cases, variants, include_variants=args.include_variants))
        return 0
    report = validate(cases, variants)
    report["case_sha256"] = sha256(CASES.read_bytes()).hexdigest()
    report["variant_sha256"] = sha256(VARIANTS.read_bytes()).hexdigest()
    if args.vla_home:
        report["known_split_audit"] = audit_known_splits(args.vla_home, cases + variants)
    if args.out:
        _write_new(args.out, [report])
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report.get("known_split_audit", {}).get("flags") else 0


if __name__ == "__main__":
    raise SystemExit(main())
