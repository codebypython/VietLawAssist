"""Replay the Article 112 comparison against a pinned VBPL paragraph inventory."""

import re
from pathlib import Path

from . import labor_structure as labor
from . import legal, official, special_laws
from .recovery import checked_path, load_json, require

REFERENCE = "evidence/sources-017/labor/reference.json"
REFERENCE_SHA256 = "4f48eed635e39827a18b80748a67bd305c13ff021ce9a13ce8578c0418bdeee2"
LABEL = re.compile(r"(?:(?P<clause>[1-9][0-9]*)\.|(?P<point>[a-zđ])\))[ \t]+")


def _units(raw: str) -> list[dict]:
    """Identify each source row separately, including a repeated point label."""
    rows = []
    clause = None
    start = 0
    for ordinal, line in enumerate(raw.split("\n"), 1):
        found = LABEL.match(line)
        require(found is not None, "missing explicit paragraph label")
        if found["clause"]:
            clause = found["clause"]
            kind, label = "clause", clause
        else:
            require(clause is not None, "point missing owning clause")
            kind, label = "point", found["point"]
        end = start + len(line)
        begin_label = start + found.start(kind)
        end_label = start + found.end(kind)
        rows.append({
            "ordinal": ordinal,
            "kind": kind,
            "clause": clause,
            "label": label,
            "extent": labor._extent(raw, start, end),
            "label_extent": labor._extent(raw, begin_label, end_label),
            "raw_sha256": official.evidence_hash(line),
            "normalized_sha256": official.evidence_hash(official.nfc_spaces(line)),
            "payload_sha256": official.evidence_hash(official.nfc_spaces(line[found.end():])),
        })
        start = end + 1
    return rows


def capture_reference(home: Path, page: str) -> dict:
    """Extract only metadata from the expected edition and fragment in memory."""
    expected = labor._official_metadata(home)
    document = special_laws.DOCUMENTS[labor.KEY[0]]
    require((document.url, document.number) == (expected["url"], expected["edition"]),
            "changed official document")
    fragment, articles = special_laws.capture(page, document.title, document.articles)
    require(official.evidence_hash(fragment) == expected["fragment_sha256"], "changed VBPL fragment")
    article = articles[int(labor.KEY[1])]
    require(article.heading.id == expected["heading_id"]
            and article.paragraph_ids == [row["html_id"] for row in expected["paragraphs"]],
            "changed VBPL coordinates")
    parser = official.ParagraphParser()
    parser.feed(fragment)
    parser.close()
    parser.finish()
    ids = {article.heading.id, *article.paragraph_ids}
    selected = [(index, paragraph) for index, paragraph in enumerate(parser.paragraphs, 1)
                if paragraph.id in ids]
    require([paragraph.id for _, paragraph in selected] == [article.heading.id, *article.paragraph_ids],
            "missing or repeated VBPL coordinates")
    heading_ordinal, heading = selected[0]
    body = "\n".join(paragraph.text for _, paragraph in selected[1:])
    heading_sha256 = official.evidence_hash(heading.text)
    body_sha256 = official.evidence_hash(official.nfc_spaces(body))
    require((heading_sha256, body_sha256) ==
            (expected["official_heading_sha256"], expected["official_body_sha256"])
            and official.nfc_spaces(body) == article.text, "VBPL article hash mismatch")
    rows = _units(body)
    for row, (index, paragraph) in zip(rows, selected[1:], strict=True):
        source_class = "prov-clause" if row["kind"] == "clause" else "prov-item"
        require(source_class in paragraph.classes, "VBPL label and paragraph type disagree")
        row.update(document_ordinal=index, html_id=paragraph.id, source_class=source_class)
    prefix_end = rows[6]["extent"]["end_cp"]
    return {
        "edition": expected["edition"],
        "url": expected["url"],
        "fragment_sha256": expected["fragment_sha256"],
        "heading": {
            "document_ordinal": heading_ordinal,
            "html_id": heading.id,
            "normalized_sha256": heading_sha256,
            "extent": labor._extent(heading.text, 0, len(heading.text)),
        },
        "body": {
            "normalized_sha256": body_sha256,
            "raw_sha256": official.evidence_hash(body),
            "extent": labor._extent(body, 0, len(body)),
            "first_seven_normalized_sha256": official.evidence_hash(official.nfc_spaces(body[:prefix_end])),
        },
        "paragraphs": rows,
    }


def _reference(home: Path, path: str = REFERENCE) -> dict:
    return labor._pinned_json(home, path, REFERENCE_SHA256)


def _classify(inherited: dict | None, primary: dict) -> str:
    if inherited is None:
        return "MISSING_PARAGRAPH"
    if inherited["normalized_sha256"] == primary["normalized_sha256"]:
        return "MATCH_NFC_WHITESPACE"
    if (inherited["kind"], inherited["clause"], inherited["payload_sha256"]) == (
            primary["kind"], primary["clause"], primary["payload_sha256"]):
        if inherited["label"] != primary["label"]:
            return "DIFF_LABEL_ONLY"
    return "DIFF_CONTENT"


def verify(home: Path, workspace: Path) -> dict:
    """Recompute the offline comparison from the pinned capture, F and P18."""
    home = Path(home)
    reference = _reference(home)
    prior = labor.assemble(home, Path(workspace))
    proof = prior["official"]
    require(reference["edition"] == proof["edition"] and reference["url"] == proof["url"]
            and reference["fragment_sha256"] == proof["fragment_sha256"]
            and reference["heading"]["html_id"] == proof["heading_id"]
            and reference["heading"]["normalized_sha256"] == proof["official_heading_sha256"]
            and reference["body"]["normalized_sha256"] == proof["official_body_sha256"], "VBPL pin drift")
    primary = reference["paragraphs"]
    require([(row["ordinal"], row["html_id"]) for row in primary] ==
            [(row["ordinal"], row["html_id"]) for row in proof["paragraphs"]],
            "VBPL paragraph inventory mismatch")
    plan = load_json(checked_path(home.parent / "02-planning", "OWNERSHIP.json"))
    foundation = Path(plan["roots"]["foundation"])
    original = legal._seed(checked_path(foundation, legal.SEED)).articles[labor.KEY]
    inherited = _units(original["raw"])
    require([row["label"] for row in inherited] == list("1abcdee")
            and [row["label"] for row in primary] == list("1abcdđe23"), "unexpected article labels")
    require(original["canonical_sha256"] == proof["seed_body_sha256"]
            and official.evidence_hash(original["metadata_title"]) == proof["seed_heading_sha256"],
            "inherited article or heading mismatch")

    rows = []
    for index, target in enumerate(primary):
        source = inherited[index] if index < len(inherited) else None
        rows.append({"official": target, "inherited": source, "comparison": _classify(source, target)})
    outcomes = [row["comparison"] for row in rows]
    require(outcomes == (["MATCH_NFC_WHITESPACE"] * 5 + ["DIFF_LABEL_ONLY", "MATCH_NFC_WHITESPACE"]
                         + ["MISSING_PARAGRAPH"] * 2), "unexpected paragraph comparison")
    projection_sha = prior["proposal"]["article_after"]["canonical_sha256"]
    require(projection_sha == reference["body"]["first_seven_normalized_sha256"]
            and projection_sha != reference["body"]["normalized_sha256"],
            "label-only projection does not bind to official prefix")
    title_locator = original["source_locator"].removesuffix("/full_text") + "/title"
    return {
        "article_id": labor.ARTICLE_ID,
        "edition": reference["edition"],
        "url": reference["url"],
        "status": "QUARANTINED",
        "capture": {"path": REFERENCE, "sha256": REFERENCE_SHA256, "fragment_sha256": proof["fragment_sha256"]},
        "heading": {
            "official": reference["heading"],
            "inherited": {"locator": title_locator, "normalized_sha256": proof["seed_heading_sha256"]},
            "comparison": proof["heading_comparison"],
        },
        "body": {
            "coordinate_system": "Zero-based half-open codepoints and UTF-8 bytes over F or VBPL body joined with LF",
            "official": reference["body"],
            "inherited": prior["inherited"]["F-STATUTES"],
            "comparison": proof["body_comparison"],
            "label_corrected_sha256": projection_sha,
            "label_corrected_prefix_matches": True,
            "label_corrected_article_matches": False,
            "missing_clauses": ["2", "3"],
        },
        "paragraphs": rows,
        "counts": {
            "official_paragraphs": len(primary),
            "inherited_paragraphs": len(inherited),
            "exact_paragraphs": outcomes.count("MATCH_NFC_WHITESPACE"),
            "label_only_differences": outcomes.count("DIFF_LABEL_ONLY"),
            "content_differences": outcomes.count("DIFF_CONTENT"),
            "missing_paragraphs": outcomes.count("MISSING_PARAGRAPH"),
        },
        "human_verified": False,
        "citation_allowed": False,
        "release_eligible": False,
    }
