"""Cross-reference draft teaching pointers to pinned legal metadata on CPU."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

from .recovery import PLAN, check_files, digest, load_json, no_links, publish, require

TARGET = re.compile(
    r"([A-Z][A-Z0-9]{1,31}):([1-9][0-9]*[a-z]?)(?::([1-9][0-9]*)(?::([a-zđ]))?)?"
)
SHA256 = re.compile(r"[0-9a-f]{64}")


def canonical_target(text):
    match = TARGET.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        raise ValueError("Invalid exact teaching locator")
    return match.groups()


def canonical_day(raw):
    if raw is None:
        return None
    day = date.fromisoformat(raw)
    if day.isoformat() != raw:
        raise ValueError("Use YYYY-MM-DD")
    return day


def date_relation(candidate, effective_from, effective_to_exclusive):
    try:
        requested_start = canonical_day(effective_from)
        requested_end = canonical_day(effective_to_exclusive)
        observed_start = canonical_day(candidate["observed_date"])
        observed_end = canonical_day(candidate["candidate_end_exclusive"])
        for start, end in ((requested_start, requested_end), (observed_start, observed_end)):
            if start and end and end <= start:
                return "INVALID_DATE"
    except (ValueError, TypeError):
        return "INVALID_DATE"
    if requested_start is None and requested_end is None:
        return "DATE_UNSPECIFIED"
    if requested_start is None or observed_start is None:
        return "OBSERVED_RANGE_UNRESOLVED"
    if (observed_end and requested_start >= observed_end) or (
        requested_end and requested_end <= observed_start
    ):
        return "OUTSIDE_OBSERVED_RANGE"
    if requested_start < observed_start or (
        observed_end and (requested_end is None or observed_end < requested_end)
    ):
        return "PARTIAL_OBSERVED_RANGE"
    return "WITHIN_OBSERVED_RANGE"


def invert(rows):
    reverse = defaultdict(list)
    for row in rows:
        for candidate in row["candidates"]:
            if candidate["span_ordinals"]:
                reverse[candidate["article_id"]].append({
                    "pointer_id": row["pointer_id"],
                    "academic_node_id": row["academic_node_id"],
                    "target": row["target"],
                    "span_ordinals": candidate["span_ordinals"],
                })
    return {key: sorted(links, key=lambda row: row["pointer_id"])
            for key, links in sorted(reverse.items())}


def summarize(forward, reverse):
    return {
        "pointers": len(forward),
        "unique_targets": len({row["target"] for row in forward}),
        "unique_academic_nodes": len({row["academic_node_id"] for row in forward}),
        "matched_pointers": sum(any(c["span_ordinals"] for c in row["candidates"])
                                for row in forward),
        "reverse_article_versions": len(reverse),
        "reverse_edges": sum(len(links) for links in reverse.values()),
        "by_code": dict(sorted(Counter(row["locator"]["code"] for row in forward).items())),
        "by_gap": dict(sorted(Counter(gap for row in forward for gap in row["gaps"]).items())),
        "citations_allowed": sum(row["citation_allowed"] for row in forward),
    }


def open_metadata(path):
    no_links(path)
    for suffix in ("-wal", "-shm", "-journal"):
        require(not path.with_name(path.name + suffix).exists(), "SQLite sidecar")
    database = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    database.row_factory = sqlite3.Row
    database.execute("PRAGMA query_only=ON")
    database.execute("PRAGMA trusted_schema=OFF")
    return database


def _civil_checkpoint_link(base, receipt, prior):
    """K06/008 pins checkpoint 022, which in turn pins K06/007.

    This one historical link is immutable. Future receipts must name their
    immediate predecessor directly. An incomplete snapshot is never merged.
    """
    from .recovery import checked_path
    path=checked_path(base,"coordination/03/K06/008/receipt.json")
    require(digest(path)=="f7ad8e83abf7014ef2fc72ccf68b621d556e610c4de895138bf1b1356fb35fe1"
            and receipt==load_json(path),"unrecognized civil receipt")
    name="03-knowledge/evidence/checkpoint-022.json"
    pins=[item for item in receipt["inputs"] if item["path"]==name]
    require(len(pins)==1 and pins[0]["sha256"]==
            "1c8a4f03f373e0304fb3b427c47d40214c575569ca46e6e27751ba44b43c0880",
            "unrecognized predecessor checkpoint")
    check_files(base,pins)
    snap=load_json(checked_path(base,name))
    require(snap["owner"]=="03" and snap["plan"]==PLAN,"invalid predecessor scope")
    return [item for item in snap["files"] if item["path"]==prior]


def snapshot_outputs(base, receipt, task, attempt, needed):
    """Follow only digest-pinned same-task predecessor receipts for an unchanged draft.

    A partial database/manifest set must never be completed from another version.
    """
    from .recovery import checked_path
    require(task in ("K06", "K07") and needed, "unexpected snapshot task")
    while True:
        require(isinstance(attempt, str) and attempt.isascii() and attempt.isdigit()
                and len(attempt) == 3 and int(attempt) >= 1, "invalid attempt")
        require((receipt["owner"], receipt["id"], receipt["state"], receipt["attempt"],
                 receipt["plan_manifest_sha256"]) == ("03", task, "BLOCKED", attempt, PLAN),
                "unexpected snapshot receipt")
        outputs = [item for item in receipt["outputs"] if item["path"] in needed]
        if outputs:
            pins = {item["path"]: item for item in outputs}
            require(len(outputs) == len(pins) and set(pins) == set(needed), "incomplete snapshot")
            return pins
        require(int(attempt) > 1, "no snapshot in receipt chain")
        attempt = f"{int(attempt)-1:03}"
        prior = f"coordination/03/{task}/{attempt}/receipt.json"
        links = [r for r in receipt["inputs"] if r["path"] == prior]
        if task=="K06" and attempt=="007":
            require(not links, "unexpected direct link in sealed receipt")
            links=_civil_checkpoint_link(base, receipt, prior)
        require(len(links) == 1, "missing or ambiguous predecessor")
        check_files(base, links)
        path = checked_path(base, prior)
        receipt = load_json(path)
        require(digest(path) == links[0]["sha256"], "predecessor changed")


def check_prerequisites(base):
    state_loc = "03-knowledge/STATE.json"
    state = load_json(base / state_loc)
    require(state["owner"] == "03" and state["plan_manifest_sha256"] == PLAN, "Wrong owner or plan")
    readback = {}
    pins = {}
    needed = [
        "03-knowledge/academic-snapshot/academic.sqlite",
        "03-knowledge/academic-snapshot/MANIFEST.json",
        "03-knowledge/legal-snapshot/legal.sqlite",
        "03-knowledge/legal-snapshot/MANIFEST.json",
        "03-knowledge/drafts/review-legal-001/queue.json",
    ]
    required = {"K07": needed[:2], "K06": needed[2:]}
    for task in ("K06", "K07"):
        row = state["tasks"][task]
        require(row["state"] == "BLOCKED", "Use pinned draft snapshot")
        rel = f"coordination/03/{task}/{row['attempt']}/receipt.json"
        file = base / rel
        no_links(file)
        sha = digest(file)
        require(sha == row["receipt_sha256"], "Receipt mismatch")
        receipt = load_json(file)
        require((receipt["id"], receipt["owner"], receipt["state"], receipt["plan_manifest_sha256"])
                == (task, "03", "BLOCKED", PLAN), "Unexpected receipt identity")
        readback[task] = {"path": rel, "sha256": sha}
        pins.update(snapshot_outputs(base, receipt, task, row["attempt"], required[task]))
    check_files(base, [pins[key] for key in needed])
    return readback, {key: pins[key]["sha256"] for key in needed}


def exact_candidates(db, locator, edge):
    code, article, clause, point = locator
    results = []
    versions = db.execute("""
        SELECT a.id AS article_id, a.source_id, a.locator, a.observed_date,
               a.observed_through, a.candidate_end_exclusive, a.raw_sha256,
               a.canonical_sha256, a.structure_status, a.gate,
               s.locator AS source_locator, s.sha256 AS source_sha256, d.metadata_json
        FROM article_version AS a
        JOIN source AS s ON s.id=a.source_id
        JOIN document AS d ON d.law_code=a.law_code AND d.source_id=a.source_id
        WHERE a.law_code=? AND a.article_number=?
        ORDER BY a.source_id, a.id
    """, (code, article)).fetchall()
    kind = "point" if point else "clause" if clause else "article"
    for row in versions:
        candidate = dict(row)
        document = json.loads(candidate.pop("metadata_json"))
        candidate["official_number_in_source"] = document.get("official_number")
        candidate["date_relation"] = date_relation(
            candidate, edge["effective_from"], edge["effective_to_exclusive"]
        )
        candidate["spans"] = [dict(span) for span in db.execute("""
            SELECT ordinal, start_cp, end_cp, raw_sha256, canonical_sha256 FROM source_span
            WHERE article_id=? AND unit_kind=? AND clause IS ? AND point IS ?
            ORDER BY ordinal
        """, (candidate["article_id"], kind, clause, point))]
        candidate["span_ordinals"] = [span["ordinal"] for span in candidate["spans"]]
        results.append(candidate)
    return results


def bind_pointer(db, pointer, evidence):
    target = pointer["target"]
    locator = canonical_target(target)
    code, article, clause, point = locator
    binding = hashlib_payload([pointer["academic_node_id"], target])
    require(pointer["status"] == "PENDING" and pointer["relation"] == "teaching_reference",
            "Use pending teaching references only")
    require(pointer["academic_row_sha256"] == pointer["edge_evidence_sha256"]
            and SHA256.fullmatch(pointer["academic_source_sha256"])
            and SHA256.fullmatch(pointer["academic_row_sha256"]), "Wrong academic binding")
    candidates = exact_candidates(db, locator, pointer)
    comparison = evidence.get((code, article))
    gaps = {"MISSING_EXPLICIT_VERSION", "REVIEW_AND_RIGHTS_REQUIRED"}
    if pointer["effective_from"] is None or pointer["effective_to_exclusive"] is None:
        gaps.add("MISSING_EFFECTIVE_DATE")
    if not candidates:
        gaps.add("ARTICLE_NOT_IN_DRAFT_CATALOGUE")
    candidate_spans = [c for c in candidates if c["span_ordinals"]]
    if candidates and not candidate_spans:
        gaps.add("EXACT_SUBSPAN_MISSING")
    if candidate_spans and len(candidate_spans) != len(candidates):
        gaps.add("SUBSPAN_NOT_IN_ALL_VERSIONS")
    if any(len(c["span_ordinals"]) > 1 for c in candidates):
        gaps.add("AMBIGUOUS_SUBSPAN")
    if len(candidates) > 1:
        gaps.add("AMBIGUOUS_SOURCE_VERSION")
    if len({c["canonical_sha256"] for c in candidates}) > 1:
        gaps.add("INHERITED_ARTICLE_TEXT_DIVERGES")
    if comparison and comparison["dates"] == "DIFFERENT_INHERITED_FIELDS":
        gaps.add("INHERITED_DATE_CONFLICT")
    if not comparison or not comparison["official_normalized_sha256"]:
        gaps.add("NO_OFFICIAL_ARTICLE_TEXT_PIN")
    elif comparison["alignment"] != "MATCH_NFC_WHITESPACE":
        gaps.add("OFFICIAL_ARTICLE_DIFFERENCE")
    if clause:
        gaps.add("NEEDS_OFFICIAL_EXACT_SUBSPAN")
    if any(c["date_relation"] == "INVALID_DATE" for c in candidates):
        gaps.add("INVALID_DATE")
    if candidates and all(c["date_relation"] == "OUTSIDE_OBSERVED_RANGE" for c in candidates):
        gaps.add("OUTSIDE_ALL_OBSERVED_RANGES")
    result = {key: value for key, value in pointer.items() if key != "status"}
    result.update(
        pointer_id=binding, locator=dict(code=code, article=article, clause=clause, point=point),
        candidates=candidates, article_comparison=comparison, gaps=sorted(gaps),
        status="PENDING_REVIEW", citation_allowed=False,
    )
    return result


def hashlib_payload(value):
    return sha256(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def audit_snapshot(base):
    receipts, pins = check_prerequisites(base)
    root = base / "03-knowledge"
    academic_manifest = load_json(root / "academic-snapshot/MANIFEST.json")
    legal_manifest = load_json(root / "legal-snapshot/MANIFEST.json")
    legal_queue = load_json(root / "drafts/review-legal-001/queue.json")
    require(academic_manifest["no_release"] and legal_manifest["verified_for_citation"] is False,
            "Draft-only metadata expected")
    compare = {(r["code"], str(r["article"])): r for r in legal_queue["records"]}
    require(len(compare) == len(legal_queue["records"]), "Non-unique legal comparison")
    with closing(open_metadata(root / "academic-snapshot/academic.sqlite")) as academic:
        pointers = list(academic.execute("""
            SELECT e.from_id AS academic_node_id, e.target, e.relation, e.status,
                   e.effective_from, e.effective_to AS effective_to_exclusive,
                   e.evidence_sha256 AS edge_evidence_sha256, n.locator AS academic_locator,
                   n.source_id AS academic_source_id, n.row_sha256 AS academic_row_sha256,
                   s.sha256 AS academic_source_sha256, s.revision AS academic_source_revision
            FROM academic_law_edge AS e
            JOIN node AS n ON e.from_id=n.id
            JOIN source AS s ON n.source_id=s.id
            ORDER BY e.from_id,e.target
        """))
        require(len(pointers) == academic_manifest["counts"]["law_pointers"] ==
                academic.execute("SELECT COUNT(*) FROM academic_law_edge").fetchone()[0],
                "Missing academic pointers")
    with closing(open_metadata(root / "legal-snapshot/legal.sqlite")) as legal:
        forward = [bind_pointer(legal, dict(pointer), compare) for pointer in pointers]
    require(len({row["pointer_id"] for row in forward}) == len(forward), "Duplicate pointer")
    check_prerequisites(base)
    reverse = invert(forward)
    return {
        "owner": "03", "task": "K07", "status": "PENDING_REVIEW", "direction": "both",
        "scope": "Technical metadata crosswalk", "plan_manifest_sha256": PLAN,
        "receipt_pins": receipts, "input_sha256": pins,
        "counts": summarize(forward, reverse),
        "forward": forward, "reverse": reverse,
        "limitations": [
            "No specific date or edition may be inferred from an article identifier.",
            "An article-text comparison does not attest the exact clause or point referenced.",
            "P18 and F seed candidates remain distinct even if text hashes match.",
            "The reverse index contains candidate teaching links only.",
            "Every link requires separate source rights, relevant legal version and human review.",
        ],
    }


def main():
    base = Path.home() / ".codex/vietlaw-v3"
    audit = audit_snapshot(base)
    audit["checked_at_utc"] = datetime.now(timezone.utc).isoformat()
    dest = base / "03-knowledge/evidence/crosswalk-002/audit.json"
    publish(dest, audit)
    restored = load_json(dest)
    require(restored == audit, "Written evidence changed")
    count_match = summarize(restored["forward"], restored["reverse"]) == audit["counts"]
    require(count_match and invert(restored["forward"]) == restored["reverse"], "Broken reverse index")
    print(json.dumps({"status": audit["status"], "counts": audit["counts"],
                      "sha256": digest(dest)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
