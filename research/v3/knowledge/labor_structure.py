"""Offline evidence for the quarantined structure of F-STATUTES:BLLD2019:112."""
from contextlib import closing
from pathlib import Path
import sqlite3

from . import legal, official
from .recovery import BASE, checked_path, digest, git, load_json, require, verify_plan


KEY = ("BLLD2019", "112")
ARTICLE_ID = "F-STATUTES:BLLD2019:112"
EDITION = "45/2019/QH14"
OFFICIAL_URL = "https://vbpl.vn/van-ban/chi-tiet/bo-luat-lao-dong-so-45-2019-qh14--139264"
OFFICIAL_FRAGMENT_SHA256 = "63ec8d00ae7758184cc500051613836689acd636e6ca7b68d1370aafb7df01ee"
OFFICIAL_AUDITS = {
    "evidence/special-laws/audit-1.json": "e2e625eb59ef76731bb7fe6bdabc7bf29e50b943dbf228257ef0153e9ff1f316",
    "evidence/special-laws/audit.json": "227c8447a4fac9e144d896a34639de0011af90d092e156232b8088a7246a9635",
    "evidence/special-laws/audit-3.json": "e6a9af904b81ac29b2d8da962b78f68b5355231dbab5d231cc4ecab197d39308",
}
SNAPSHOT_MANIFEST_SHA256 = "25d19b62577919eda677ee83fa6abf67b3832ff27ccc02716000ec51cd0d6e2c"


def _pinned_json(root: Path, relative: str, pin: str) -> dict:
    path = checked_path(root, relative)
    require(digest(path) == pin, "pinned labor metadata changed")
    return load_json(path)


def _official_metadata(home: Path) -> dict:
    copies = []
    receipts = []
    for relative, pin in OFFICIAL_AUDITS.items():
        audit = _pinned_json(home, relative, pin)
        require(audit["seed_sha256"] == legal.SEED_SHA, "official audit source mismatch")
        documents = [item for item in audit["documents"] if item["code"] == KEY[0]]
        require(len(documents) == 1, "ambiguous official document")
        document = documents[0]
        require((document["number"], document["official_url"]) == (EDITION, OFFICIAL_URL),
                "unexpected official document")
        status = document["status"]
        receipts.append({"path": relative, "sha256": pin, "status": status})
        if status == "OFFICIAL_COMPARISON_UNAVAILABLE":
            require(not document.get("rows"), "unexpected rows in unavailable official audit")
            continue
        require(status == "COMPARED_PENDING_REVIEW" and
                document["fragment_sha256"] == OFFICIAL_FRAGMENT_SHA256, "official fragment mismatch")
        rows = [row for row in document["rows"] if row["article"] == int(KEY[1])]
        require(len(rows) == 1, "ambiguous official article")
        copies.append(rows[0])
    require(len(copies) == 2 and copies[0] == copies[1], "conflicting official article metadata")
    row = copies[0]
    require(row["heading_comparison"] == row["body_comparison"] == "DIFF_CONTENT",
            "unexpected official comparison")
    ids = row["official_body_paragraph_ids"]
    require(len(ids) == len(set(ids)) == 9 and all(ids), "unexpected official paragraph inventory")
    return {
        "edition": EDITION,
        "url": OFFICIAL_URL,
        "fragment_sha256": OFFICIAL_FRAGMENT_SHA256,
        "receipts": receipts,
        "heading_id": row["official_heading_id"],
        "paragraphs": [{"ordinal": ordinal, "html_id": html_id}
                       for ordinal, html_id in enumerate(ids, 1)],
        **{key: row[key] for key in (
            "body_comparison", "heading_comparison", "official_body_sha256",
            "official_heading_sha256", "seed_body_sha256", "seed_heading_sha256",
        )},
    }


def _extent(raw: str, begin: int, end: int) -> dict:
    return {
        "start_cp": begin, "end_cp": end,
        "start_utf8": len(raw[:begin].encode()), "end_utf8": len(raw[:end].encode()),
    }


def _article_hashes(raw: str) -> dict:
    return {
        "codepoints": len(raw), "bytes": len(raw.encode()),
        "raw_sha256": legal._hex(raw),
        "canonical_sha256": official.evidence_hash(official.nfc_spaces(raw)),
    }


def _points(raw: str, matches: list) -> list[dict]:
    result = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
        span = legal._span(raw, "point", "1", match[1], match.start(), end)
        result.append({
            "ordinal": index + 2,  # article ordinal 0, clause ordinal 1
            "line": raw.count("\n", 0, match.start()) + 1,
            "clause": span.clause, "point": span.point,
            "label_extent": _extent(raw, match.start(1), match.end(1)),
            "span_extent": _extent(raw, span.start, span.end),
            "raw_sha256": span.raw_sha256, "canonical_sha256": span.canonical_sha256,
            "body_sha256": legal._hex(raw[match.end():span.end]),
        })
    return result


def _proposal(raw: str, official_body_sha256: str) -> dict:
    clauses = [(match.start(), match[1]) for match in legal.CLAUSE.finditer(raw)]
    points = list(legal.POINT.finditer(raw))
    require(clauses == [(0, "1")] and [m[1] for m in points] == list("abcdee"),
            "unexpected BLLD2019:112 structure")
    first_duplicate = points[-2]
    begin, end = first_duplicate.span(1)
    candidate = raw[:begin] + "\u0111" + raw[end:]
    parsed = legal.parse_structure(candidate)
    require([span.point for span in parsed if span.kind == "point"] == list("abcd\u0111e"),
            "unexpected projected structure")
    observed = _points(raw, points)
    after = _points(candidate, list(legal.POINT.finditer(candidate)))
    candidate_hashes = _article_hashes(candidate)
    return {
        "reason": "DUPLICATE_LITERAL_POINT_IN_INHERITED_CONTENT",
        "coordinate_system": "zero-based half-open Unicode codepoints and UTF-8 byte offsets",
        "ordinals": "zero-based source-span order, plus one-based lines and official paragraph ordinals",
        "observed": observed,
        "diff": {"operation": "replace_point_label_in_candidate", "before": observed[-2], "after": after[-2]},
        "untouched_duplicate": observed[-1],
        "projected_following_point": after[-1],
        "article_before": _article_hashes(raw),
        "article_after": candidate_hashes,
        "candidate_matches_official_body": candidate_hashes["canonical_sha256"] == official_body_sha256,
        "applied": False, "citation_allowed": False, "release_eligible": False,
    }


def assemble(home: Path, workspace: Path) -> dict:
    """Compare the two inherited catalogues and pinned VBPL metadata without writes."""
    home, workspace = Path(home), Path(workspace)
    base = home.parent
    plan = base / "02-planning"
    verify_plan(plan)
    ownership = load_json(checked_path(plan, "OWNERSHIP.json"))
    owner = ownership["branches"]["03"]
    require(workspace.resolve() == Path(owner["worktree"])
            and git(workspace, "branch", "--show-current") == owner["ref"]
            and git(workspace, "merge-base", BASE, "HEAD") == BASE, "wrong labor checkout")

    p18, seed, findings = legal.compare(base, Path(ownership["roots"]["foundation"]))
    comparisons = [row for row in findings if (row["law_code"], row["article_number"]) == KEY]
    require(len(comparisons) == 1 and comparisons[0]["key_status"] == "F_ONLY"
            and KEY not in p18.articles, "inherited labor inventory changed")
    article = seed.articles[KEY]
    require(article["id"] == ARTICLE_ID and article["structure"] == "AMBIGUOUS_STRUCTURE",
            "inherited labor structure changed")

    snapshot = _pinned_json(home, "legal-snapshot/MANIFEST.json", SNAPSHOT_MANIFEST_SHA256)
    database = checked_path(home, "legal-snapshot/legal.sqlite")
    with closing(legal._safe_db(database, snapshot["sqlite_file_sha256"])) as db:
        rows = db.execute(
            """select v.id,v.locator,v.raw_sha256,v.canonical_sha256,v.structure_status,v.gate
               from article_version v where v.law_code=? and v.article_number=?""", KEY
        ).fetchall()
        spans = db.execute(
            """select ordinal,unit_kind,start_cp,end_cp,raw_sha256,canonical_sha256
               from source_span where article_id=? order by ordinal""", (ARTICLE_ID,)
        ).fetchall()
    require(rows == [(ARTICLE_ID, article["source_locator"], article["raw_sha256"],
                      article["canonical_sha256"], "AMBIGUOUS_STRUCTURE", "PENDING_REVIEW")]
            and spans == [(0, "article", 0, article["codepoints"],
                           article["raw_sha256"], article["canonical_sha256"])],
            "labor catalogue no longer quarantined")
    reference = _official_metadata(home)
    proposal = _proposal(article["raw"], reference["official_body_sha256"])
    require(proposal["article_before"]["canonical_sha256"] == reference["seed_body_sha256"],
            "official audit article does not bind to the inherited source")
    return {
        "article_id": ARTICLE_ID,
        "status": "QUARANTINED",
        "inherited": {
            "F-STATUTES": {
                "present": True, "file": legal.SEED, "file_sha256": legal.SEED_SHA,
                "locator": article["source_locator"], "structure_status": rows[0][-2],
                "gate": rows[0][-1], "span_ordinals": [0], **proposal["article_before"],
            },
            "P18": {"present": False, "file": legal.P18, "file_sha256": legal.P18_SHA},
        },
        "catalogue_manifest_sha256": SNAPSHOT_MANIFEST_SHA256,
        "official": reference,
        "proposal": proposal,
        "requires": [
            "official_full_article_and_per_paragraph_comparison",
            "review_full_body_and_heading_before_creating_a_new_source_revision",
            "independent_reviewer_applicability_and_rights",
        ],
        "citation_allowed": False, "human_verified": False, "release_eligible": False,
    }
