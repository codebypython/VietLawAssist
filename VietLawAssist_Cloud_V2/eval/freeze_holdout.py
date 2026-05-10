"""Holdout V2 Integrity Validator & SHA-256 Freeze Tool.

Validates that `holdout_v2.json` has:
- Exactly 100 items matching `stratified_targets` across all 8 official DUT modes.
- Proper Vietnamese text with no duplicate IDs or duplicate normalized questions.
- 100% of `expected_citations` present in read-only `vietlaw_v2.db` (`articles.id` or `textbook_chunks.chunk_id`).
- Sufficient Abstain Gate traps (`expect_abstain == true`) with empty `expected_citations`.
- Optional enforcement of `human_verified == true` before writing `holdout_v2.sha256`.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search

_CLOUD_V2_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HOLDOUT_PATH = _CLOUD_V2_ROOT / "contracts" / "holdout_v2.json"
DEFAULT_DB_PATH = _CLOUD_V2_ROOT / "runtime_data" / "vietlaw_v2.db"
DEFAULT_SHA_PATH = _CLOUD_V2_ROOT / "contracts" / "holdout_v2.sha256"

EXPECTED_STRATIFIED_TARGETS: Dict[str, int] = {
    "QPPL_STRUCTURE": 12,
    "QHPL_STRUCTURE": 12,
    "VPPL_ELEMENTS": 16,
    "CIVIL_INHERIT": 16,
    "CRIMINAL_AGE": 12,
    "TRUE_FALSE": 16,
    "GENERAL_THEORY": 10,
    "FREE_CHAT": 6,
}

_STATUTE_ID_RE = re.compile(r"^[A-Z0-9]+_D\d+$")


def load_db_valid_ids(db_path: Path) -> Tuple[Set[str], Set[str], str]:
    """Open vietlaw_v2.db in read-only mode and return (article_ids, textbook_ids, corpus_sha256)."""
    if not db_path.exists():
        raise FileNotFoundError(f"Corpus database not found: {db_path}")
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        article_ids = {r[0] for r in conn.execute("SELECT id FROM articles").fetchall()}
        textbook_ids = {r[0] for r in conn.execute("SELECT chunk_id FROM textbook_chunks").fetchall()}
        row = conn.execute(
            "SELECT value FROM corpus_metadata WHERE key = 'corpus_sha256'"
        ).fetchone()
        corpus_sha256 = str(row[0]) if row else ""
        return article_ids, textbook_ids, corpus_sha256
    finally:
        conn.close()


def load_db_active_article_ids(db_path: Path) -> Set[str]:
    """Open vietlaw_v2.db in read-only mode and return active article IDs (is_active = 1)."""
    if not db_path.exists():
        raise FileNotFoundError(f"Corpus database not found: {db_path}")
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        return {r[0] for r in conn.execute("SELECT id FROM articles WHERE is_active = 1").fetchall()}
    finally:
        conn.close()


def compute_file_sha256(path: Path) -> str:
    """Compute hex SHA-256 digest of exact file bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_holdout(
    holdout_path: Path,
    db_path: Path,
    *,
    require_human_verified: bool = False,
) -> Dict[str, Any]:
    """Validate structure, stratification, uniqueness, and DB citation grounding."""
    data = json.loads(holdout_path.read_text(encoding="utf-8"))
    errors: List[str] = []
    warnings: List[str] = []

    target_total = int(data.get("target_total_items", 100))
    targets = data.get("stratified_targets", {})
    if targets != EXPECTED_STRATIFIED_TARGETS:
        errors.append(
            f"stratified_targets mismatch: expected {EXPECTED_STRATIFIED_TARGETS}, got {targets}"
        )

    items = data.get("items")
    if not isinstance(items, list):
        errors.append("'items' must be a JSON array")
        return {
            "valid": False,
            "errors": errors,
            "warnings": warnings,
            "total_items": 0,
            "mode_counts": {},
            "abstain_trap_count": 0,
            "human_verified_count": 0,
            "unverified_count": 0,
            "corpus_sha256": "",
        }

    if len(items) != target_total or len(items) != 100:
        errors.append(f"Expected 100 items (target_total_items={target_total}), found {len(items)}")

    article_ids, textbook_ids, corpus_sha256 = load_db_valid_ids(db_path)
    active_article_ids = load_db_active_article_ids(db_path)
    all_valid_ids = article_ids | textbook_ids

    seen_ids: Set[str] = set()
    seen_questions: Set[str] = set()
    mode_counts: Counter[str] = Counter()
    abstain_trap_count = 0
    human_verified_count = 0

    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"Item #{idx} is not an object")
            continue

        item_id = str(item.get("id", "")).strip()
        mode = str(item.get("mode", "")).strip()
        question = str(item.get("question", "")).strip()
        citations = item.get("expected_citations")
        key_points = item.get("expected_key_points")
        expect_abstain = bool(item.get("expect_abstain", False))
        human_verified = bool(item.get("human_verified", False))
        allow_inactive = bool(
            item.get("allow_inactive", False)
            or item.get("historical", False)
            or ("historical" in (item.get("tags") or []))
        )

        if not item_id:
            errors.append(f"Item #{idx} missing 'id'")
        elif item_id in seen_ids:
            errors.append(f"Duplicate item id: {item_id}")
        else:
            seen_ids.add(item_id)

        if mode not in EXPECTED_STRATIFIED_TARGETS:
            errors.append(f"{item_id}: invalid mode '{mode}'")
        else:
            mode_counts[mode] += 1

        if len(question) < 10:
            errors.append(f"{item_id}: question too short")
        norm_q = normalize_for_search(question)
        if norm_q in seen_questions:
            errors.append(f"{item_id}: duplicate normalized question")
        else:
            seen_questions.add(norm_q)

        if not isinstance(key_points, list) or not key_points:
            errors.append(f"{item_id}: expected_key_points must be a non-empty list")

        if not isinstance(citations, list):
            errors.append(f"{item_id}: expected_citations must be a list")
        else:
            if expect_abstain:
                abstain_trap_count += 1
                if citations:
                    errors.append(
                        f"{item_id}: abstain trap must have empty expected_citations, got {citations}"
                    )
            else:
                if not citations:
                    errors.append(f"{item_id}: non-abstain item must have >= 1 expected_citation")
                for cid in citations:
                    if not isinstance(cid, str) or not cid.strip():
                        errors.append(f"{item_id}: invalid citation entry {cid!r}")
                        continue
                    if cid not in all_valid_ids:
                        errors.append(
                            f"{item_id}: citation '{cid}' does not exist in vietlaw_v2.db"
                        )
                    elif _STATUTE_ID_RE.match(cid) and cid not in article_ids:
                        errors.append(
                            f"{item_id}: statutory citation '{cid}' not found in articles table"
                        )
                    elif cid in article_ids and cid not in active_article_ids and not allow_inactive:
                        errors.append(
                            f"{item_id}: statutory citation '{cid}' is inactive (is_active=0) without historical/allow_inactive flag"
                        )

        if human_verified:
            human_verified_count += 1

    for mode_name, expected_cnt in EXPECTED_STRATIFIED_TARGETS.items():
        actual_cnt = mode_counts.get(mode_name, 0)
        if actual_cnt != expected_cnt:
            errors.append(
                f"Mode {mode_name} count mismatch: expected {expected_cnt}, got {actual_cnt}"
            )

    if abstain_trap_count < 5:
        errors.append(
            f"Insufficient Abstain Gate traps: expected >= 5, got {abstain_trap_count}"
        )

    unverified_count = len(items) - human_verified_count
    if unverified_count > 0:
        msg = f"{unverified_count}/{len(items)} items still have human_verified=false"
        if require_human_verified:
            errors.append(msg)
        else:
            warnings.append(msg)

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "total_items": len(items),
        "mode_counts": dict(mode_counts),
        "abstain_trap_count": abstain_trap_count,
        "human_verified_count": human_verified_count,
        "unverified_count": unverified_count,
        "corpus_sha256": corpus_sha256,
    }


def freeze_holdout(
    holdout_path: Path,
    db_path: Path,
    sha_out_path: Path,
    *,
    mark_verified: bool = False,
    allow_unverified: bool = False,
) -> Dict[str, Any]:
    """Validate holdout_v2.json and write canonical holdout_v2.sha256."""
    if mark_verified:
        pre_report = validate_holdout(holdout_path, db_path, require_human_verified=False)
        if not pre_report["valid"]:
            raise ValueError("Cannot mark verified; validation failed:\n" + "\n".join(pre_report["errors"]))
        data = json.loads(holdout_path.read_text(encoding="utf-8"))
        data["schema_version"] = "2.0.0-frozen"
        data["status"] = "FROZEN_SHA256"
        for item in data["items"]:
            item["human_verified"] = True
        holdout_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    report = validate_holdout(
        holdout_path,
        db_path,
        require_human_verified=not allow_unverified,
    )
    if not report["valid"]:
        raise ValueError("Holdout validation failed:\n" + "\n".join(report["errors"]))

    digest = compute_file_sha256(holdout_path)
    sha_out_path.parent.mkdir(parents=True, exist_ok=True)
    sha_out_path.write_text(f"{digest}  {holdout_path.name}\n", encoding="utf-8", newline="\n")
    report["holdout_sha256"] = digest
    report["sha_file"] = str(sha_out_path)
    return report


def verify_freeze(holdout_path: Path, sha_path: Path) -> Dict[str, Any]:
    """Verify holdout_v2.json matches recorded SHA-256 digest."""
    if not sha_path.exists():
        return {"matched": False, "reason": f"Missing freeze file: {sha_path}"}
    recorded = sha_path.read_text(encoding="utf-8").strip().split()[0]
    actual = compute_file_sha256(holdout_path)
    return {
        "matched": recorded == actual,
        "recorded_sha256": recorded,
        "actual_sha256": actual,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate and freeze VietLawAssist Holdout V2 (100 items).")
    parser.add_argument("--holdout", type=Path, default=DEFAULT_HOLDOUT_PATH)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--sha-out", type=Path, default=DEFAULT_SHA_PATH)
    parser.add_argument("--check-only", action="store_true", help="Validate without writing .sha256")
    parser.add_argument("--freeze", action="store_true", help="Write holdout_v2.sha256 after validation")
    parser.add_argument("--mark-verified", action="store_true", help="Set human_verified=true on all items before freezing")
    parser.add_argument("--allow-unverified", action="store_true", help="Allow freezing even if human_verified=false")
    parser.add_argument("--verify-freeze", action="store_true", help="Verify holdout_v2.json against holdout_v2.sha256")
    args = parser.parse_args(argv)

    if args.verify_freeze:
        res = verify_freeze(args.holdout, args.sha_out)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["matched"] else 1

    if args.freeze:
        try:
            rep = freeze_holdout(
                args.holdout,
                args.db,
                args.sha_out,
                mark_verified=args.mark_verified,
                allow_unverified=args.allow_unverified,
            )
            print(json.dumps(rep, ensure_ascii=False, indent=2))
            return 0
        except ValueError as exc:
            print(f"[FAIL] {exc}", file=sys.stderr)
            return 1

    rep = validate_holdout(args.holdout, args.db, require_human_verified=False)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
