"""Build an optional expansion of the pinned V3 legal corpus and verify D80 sources."""
from __future__ import annotations

import argparse
from collections.abc import Mapping
from contextlib import closing
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .judge_schema import Case, Citation, strict_json
from .judge_sources import SourceCatalog
from .legal_corpus import (
    AUDIT_NAME, COURSE, COURSE_SHA256, PRODUCTION_DB, _ADDITIONAL_SOURCE_LAWS, _OFFICIAL_EXPANSIONS,
    _pinned_bytes, build,
)
from .splits import MODES

BASELINE_SHA256 = "7c657ab1a6039daa4cd32aaea900658f9e615bcf6cc282fd9da6e6e8e62322c7"
BASELINE_AUDIT_SHA256 = "b221ee052751f8138b212a65c9f7c7c6002511369368582277f314af6a335983"
ACADEMIC_SHA256 = "ee35c6323fb90d652e8acfe04552df99bb7ab8cd62173e72754f261ed2d4b09b"
D80_SHA256 = "b288c8b4faa2a3cbdc35a47834808c99e7a7a26aa417db3769e5b552549a5f77"


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8", newline="\n")


def prove_d80_sources(d80: Path, corpora: list[Path]) -> dict:
    """Verify exact references in D80 by date, including academic material."""
    pinned = _pinned_bytes(d80, D80_SHA256)
    raw = [strict_json(line) for line in pinned.decode("utf-8").splitlines()]
    if any(row.get("split") != "development" for row in raw):
        raise ValueError("Unexpected D80 split")
    rows = [Case.model_validate(row) for row in raw]
    if (len(rows) != 80 or len({r.family_id for r in rows}) != 80
            or any(r.as_of is None for r in rows)
            or {r.mode for r in rows} != set(MODES)):
        raise ValueError("Unexpected D80 inventory")
    _, academic, course = corpora
    _pinned_bytes(academic, ACADEMIC_SHA256)
    _pinned_bytes(course, COURSE_SHA256)
    catalogue = SourceCatalog.load(corpora)
    checks = []
    all_sources: dict[str, str] = {}
    for case in rows:
        for source_id in case.required_sources:
            result = catalogue.check(Citation(source_id=source_id), case.as_of)
            source = result.source
            if source:
                all_sources[result.source_id] = source.kind
            checks.append({
                "id": case.id,
                "family_id": case.family_id,
                "source": source_id,
                "day": case.as_of.isoformat(),
                "status": result.status,
                "effective_from": source.effective_from.isoformat()
                if source and source.effective_from else None,
            })
    unresolved = [row for row in checks if row["status"] != "verified"]
    return {
        "checks": checks,
        "families": len(rows),
        "required_judgments": len(checks),
        "available_judgments": len(checks) - len(unresolved),
        "distinct_legal_sources": sum(kind == "legal" for kind in all_sources.values()),
        "distinct_curriculum_sources": sum(kind == "academic" for kind in all_sources.values()),
        "distinct_sources": len(all_sources),
        "corpus_sha256": sha256(corpora[0].read_bytes()).hexdigest(),
        "academic_sha256": ACADEMIC_SHA256,
        "course_sha256": COURSE_SHA256,
        "d80_sha256": D80_SHA256,
        "unresolved": unresolved,
        "metric": "Exact source availability by date. Does not measure retrieval rank or legal reasoning.",
    }


def _indexed_editions(path: Path) -> set[tuple]:
    # Compare exact text and structure as well as dates and proof locators.
    uri = path.resolve(strict=True).as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return set(db.execute(
            """SELECT e.edition_id,e.master_id,e.instrument,e.valid_from,e.valid_until_exclusive,
                      e.source_url,e.content,e.normalization_sha256,e.evidence_ref,e.source_locator,
                      e.applicability_note,u.unit_id,u.kind,u.clause,u.point,u.content,u.start_cp,u.end_cp,
                      u.raw_sha256
                 FROM legal_editions e JOIN legal_units u USING(edition_id)"""
        ))


def compare_baseline(baseline: Path, candidate: Path, report: dict,
                     *, expected_additions: frozenset[str] = frozenset()) -> dict:
    _pinned_bytes(baseline / PRODUCTION_DB, BASELINE_SHA256)
    previous = strict_json(_pinned_bytes(baseline / AUDIT_NAME, BASELINE_AUDIT_SHA256).decode("utf-8"))
    if previous["sqlite_sha256"] != BASELINE_SHA256:
        raise ValueError("Baseline audit does not identify legal-next-3")
    baseline_rows = {row["source_id"]: row for row in previous["articles"]}
    current_rows = {row["source_id"]: row for row in report["articles"]}
    if (len(baseline_rows) != previous["candidate_articles"]
            or baseline_rows.keys() - current_rows.keys()
            or current_rows.keys() - baseline_rows.keys() != expected_additions
            or len(current_rows) != len(report["articles"])):
        raise ValueError("Unexpected change in the 882-article inventory or approved expansion")
    if any(current_rows[key]["disposition"] != "DATED_TEXT_MATCH" for key in expected_additions):
        raise ValueError("Official expansion is missing current-date proof")
    if _indexed_editions(baseline / PRODUCTION_DB) - _indexed_editions(candidate):
        raise ValueError("Candidate changed a verified prior edition or legal unit")
    promoted = []
    historical = []
    unresolved = []
    for key, old_row in sorted(baseline_rows.items()):
        new = current_rows[key]
        if old_row["disposition"] == "DATED_TEXT_MATCH" and new["disposition"] != "DATED_TEXT_MATCH":
            raise ValueError(f"Candidate lost current-date proof for {key}")
        if old_row["disposition"] != "RESEARCH_ONLY":
            continue
        item = {"source_id": key, "law_code": new["law_code"], "reasons": new["reasons"]}
        if new["disposition"] == "DATED_TEXT_MATCH":
            promoted.append(item)
        elif new["disposition"] == "HISTORICAL_EDITION_ONLY":
            item["editions"] = new["editions"]
            historical.append(item)
        else:
            unresolved.append(item)
    return {
        **({"approved_new_articles": sorted(expected_additions)} if expected_additions else {}),
        "baseline_sha256": BASELINE_SHA256,
        "candidate_sha256": report["sqlite_sha256"],
        "checked_through": report["checked_through"],
        "baseline_counts": previous["article_status"],
        "candidate_counts": report["article_status"],
        "new_current_date_proofs": promoted,
        "new_historical_only_proofs": historical,
        "remaining_research_only": unresolved,
    }


def build_candidate(workspace: Path, home: Path, output: Path, receipts: Mapping[str, Path]) -> dict:
    """Assemble a new immutable directory only after preserved-edition and source gates."""
    if not receipts:
        raise ValueError("Provide at least one reviewed official receipt")
    output = output.resolve()
    if output.exists():
        raise FileExistsError(output)
    unified = home / "unified"
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".legal-extension-", dir=output.parent) as temporary:
        candidate_dir = Path(temporary) / "verified"
        report = build(
            workspace, home / "03-knowledge", home / "v18-inputs/civil.db", candidate_dir,
            include_course=True, criminal_sources=unified / "legal-criminal",
            social_evidence=unified / "legal-social/verified-v3.json", additional_evidence=receipts,
        )
        legal_db = candidate_dir / PRODUCTION_DB
        expected_additions = frozenset(
            f"{law}_D{number}" for provider in receipts for law, number in _OFFICIAL_EXPANSIONS.get(provider, {})
        )
        changes = compare_baseline(
            unified / "legal-next-3", legal_db, report, expected_additions=expected_additions,
        )
        coverage = prove_d80_sources(unified / "dev/d80.jsonl", [
            legal_db, unified / "academic/academic.sqlite", workspace / COURSE,
        ])
        if coverage["unresolved"]:
            raise ValueError(f"Candidate lost {len(coverage['unresolved'])} required D80 source judgments")
        _write(candidate_dir / "extension-review.json", changes)
        _write(candidate_dir / "d80-source-coverage.json", coverage)
        if output.exists():
            raise FileExistsError(output)
        candidate_dir.rename(output)
    return {
        "sqlite_sha256": report["sqlite_sha256"],
        "article_status": report["article_status"],
        "edition_unit_counts": report["edition_unit_counts"],
        "new_current_date_proofs": len(changes["new_current_date_proofs"]),
        "new_historical_only_proofs": len(changes["new_historical_only_proofs"]),
        "remaining_research_only": len(changes["remaining_research_only"]),
        "d80_verified": coverage["available_judgments"],
        "d80_required": coverage["required_judgments"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--home", type=Path, required=True, help="V3 coordination directory")
    parser.add_argument("--output", type=Path, required=True, help="New candidate directory")
    for provider in _ADDITIONAL_SOURCE_LAWS:
        parser.add_argument("--" + provider.replace("_", "-"), type=Path)
    args = parser.parse_args()
    receipts = {name: path for name in _ADDITIONAL_SOURCE_LAWS if (path := getattr(args, name))}
    result = build_candidate(args.workspace, args.home, args.output, receipts)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
