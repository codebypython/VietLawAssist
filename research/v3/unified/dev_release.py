"""Compile the open D80 development set and its frozen evaluation contract."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterable, Mapping
import csv
from datetime import date
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from typing import Any
import unicodedata

from .splits import MODES, SEED, build_split_lock, check_cross_split, family_id, rank

PROJECT = Path(__file__).resolve().parents[3]
CANONICAL = PROJECT / "VietLawAssist_Cloud_V2" / "data" / "canonical_2026"
AUTHORING = Path(__file__).resolve().parent
INPUTS = ("dev_structure.tsv", "dev_statutes.tsv", "dev_discussion.tsv")
DEFAULT_AS_OF = date(2026, 12, 14)
ACTIONS = frozenset({"answer", "clarify", "refuse", "limit", "greet"})
SLUG = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True) + "\n").encode("utf-8")


def jsonl_bytes(rows: Iterable[Mapping[str, Any]]) -> bytes:
    return b"".join(json_bytes(row) for row in rows)


def supported_source_ids(canonical: Path) -> set[str]:
    statutes = json.loads((canonical / "canonical_statutes_2026.json").read_text(encoding="utf-8"))
    curriculum = json.loads((canonical / "canonical_curriculum_2026.json").read_text(encoding="utf-8"))
    legal_ids = {
        f"{doc['code']}:{article['article_number']}"
        for doc in statutes["documents"]
        for article in doc["articles"]
    }
    return legal_ids | {unit["unit_code"] for unit in curriculum["units"]}


def parse_numeric(fields: list[str], mode: str, action: str) -> dict[str, Any]:
    oracle: dict[str, Any] = {"action": action, "numeric": []}
    if action != "answer" or mode not in {"CIVIL_INHERIT", "CRIMINAL_AGE"}:
        if fields:
            raise ValueError("Unexpected numeric answer for this case.")
        return oracle
    expected_fields = 2 if mode == "CIVIL_INHERIT" else 1
    if len(fields) != expected_fields:
        raise ValueError("Missing or extra numeric oracle fields.")
    unit = "VND" if mode == "CIVIL_INHERIT" else "YEARS"
    labels = set()
    total = Fraction(0)
    for item in fields[0].split(";"):
        label, value = item.split("=", 1)
        if not label.strip() or label in labels or not re.fullmatch(r"\d+(?:/[1-9]\d*)?", value):
            raise ValueError("Invalid numeric oracle.")
        labels.add(label)
        amount = Fraction(value)
        if unit == "YEARS" and (amount.denominator != 1 or amount > 120):
            raise ValueError("Age oracle requires whole years.")
        oracle["numeric"].append({"label": label, "value": str(amount), "unit": unit})
        total += amount
    if mode == "CIVIL_INHERIT":
        estate = Fraction(fields[1])
        if estate != total:
            raise ValueError(f"Recipient values sum to {total}, estate amount is {estate}.")
        oracle["estate_total"] = str(estate)
    return oracle


def case_as_of(mode: str, question: str) -> str:
    if mode == "CIVIL_INHERIT" and "năm 2025" in question:
        return date(2025, 12, 31).isoformat()
    if mode == "CRIMINAL_AGE":
        if match := re.search(r"(?<!\d)(\d{2})/(\d{2})/2026(?!\d)", question):
            return date(2026, int(match[2]), int(match[1])).isoformat()
    return DEFAULT_AS_OF.isoformat()


def compile_case(fields: list[str], source_ids: set[str]) -> dict[str, Any]:
    if len(fields) < 6 or any(field != field.strip() for field in fields):
        raise ValueError("Case has missing fields or untrimmed authoring text.")
    mode, slug, action, question, answer, source_text, *numeric = fields
    if mode not in MODES or action not in ACTIONS or not SLUG.fullmatch(slug):
        raise ValueError("Unknown task, action or malformed family key.")
    if len(question) < 45 or any(not unicodedata.is_normalized("NFC", field) for field in fields):
        raise ValueError("Question is too short or text is outside Unicode NFC.")
    rubric = answer.split(" | ")
    if len(rubric) < 3 or len(set(rubric)) != len(rubric) or any(not phrase for phrase in rubric):
        raise ValueError("Author at least three distinct, atomic scoring criteria.")
    sources = [] if source_text == "-" else source_text.split(",")
    if set(sources) - source_ids or len(sources) != len(set(sources)) or len(sources) > 5:
        raise ValueError(f"Invalid or too many required source IDs: {source_text}.")
    if not sources and action == "answer":
        raise ValueError("An eligible answer requires a source reference.")
    return {
        "id": f"d80-{slug}",
        "family_id": family_id(mode, slug),
        "family_key": slug,
        "variant_root": family_id(mode, slug),
        "mode": mode,
        "split": "development",
        "question": question,
        "gold": "\n".join(rubric),
        "required_sources": sources,
        "rubric": rubric,
        "oracle": parse_numeric(numeric, mode, action),
        "as_of": case_as_of(mode, question),
        "synthetic": True,
        "verification_status": "pending_two_tier",
    }


def compile_cases(authoring: Path = AUTHORING, canonical: Path = CANONICAL) -> list[dict[str, Any]]:
    source_ids = supported_source_ids(canonical)
    rows = []
    for name in INPUTS:
        with (authoring / name).open(encoding="utf-8", newline="") as handle:
            for n, fields in enumerate(csv.reader(handle, delimiter="\t", quoting=csv.QUOTE_NONE), 1):
                try:
                    rows.append(compile_case(fields, source_ids))
                except ValueError as exc:
                    raise ValueError(f"{name}:{n}: {exc}") from exc
    if Counter(row["mode"] for row in rows) != {mode: 10 for mode in MODES}:
        raise ValueError("D80 requires ten cases per mode, across all eight modes.")
    if len({row["family_id"] for row in rows}) != 80 or len({row["id"] for row in rows}) != 80:
        raise ValueError("D80 IDs and family roots must be distinct.")
    if check_cross_split(rows, include_same_split=True):
        raise ValueError("D80 contains a near-duplicate or reused family.")
    return sorted(rows, key=lambda row: rank(row["family_id"]))


def release_files(authoring: Path = AUTHORING, canonical: Path = CANONICAL) -> dict[str, bytes]:
    rows = compile_cases(authoring, canonical)
    d80 = jsonl_bytes(rows)
    qrels = jsonl_bytes(
        {"id": row["id"], "family_id": row["family_id"], "as_of": row["as_of"],
         "required_sources": row["required_sources"]}
        for row in rows
    )
    source_files = {name: sha256((authoring / name).read_bytes()).hexdigest() for name in INPUTS}
    lock = build_split_lock(rows, d80_sha256=sha256(d80).hexdigest())
    # Select exactly 12 rows so the release always meets the minimum 15% rate.
    spotcheck = sorted(row["id"] for row in sorted(rows, key=lambda r: rank("spot-check|" + r["id"]))[:12])
    return {
        "d80.jsonl": d80,
        "qrels.jsonl": qrels,
        "split.lock.json": json_bytes(lock),
        "report.json": json_bytes({
            "plan_version": "3.0-plan.3",
            "split_seed": SEED,
            "count": len(rows),
            "by_mode": dict(Counter(row["mode"] for row in rows)),
            "by_action": dict(Counter(row["oracle"]["action"] for row in rows)),
            "required_sources": sum(len(row["required_sources"]) for row in rows),
            "source_files_sha256": source_files,
            "d80_sha256": sha256(d80).hexdigest(),
            "qrels_sha256": sha256(qrels).hexdigest(),
            "spot_check_ids": spotcheck,
            "source_check": "Article and curriculum identities checked against the canonical seed.",
            "verification_status": "Two-tier grading, date-aware source verification and spot-check pending.",
        }),
    }


def write_release(output: Path, files: Mapping[str, bytes]) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for filename, content in files.items():
        target = output / filename
        if target.exists() and target.read_bytes() != content:
            raise ValueError(f"Refusing to rewrite frozen bytes in {target}. Use a new output directory.")
    for filename, content in files.items():
        target = output / filename
        if target.exists():
            continue
        with NamedTemporaryFile(dir=output, prefix=f".{filename}-", delete=False) as temp:
            temp.write(content)
            temp_path = Path(temp.name)
        try:
            # Exclusive publication also prevents a concurrent writer from replacing the artifact.
            target.hardlink_to(temp_path)
        finally:
            temp_path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    files = release_files()
    write_release(args.output, files)
    print(json.loads(files["report.json"])["d80_sha256"])


if __name__ == "__main__":
    main()
