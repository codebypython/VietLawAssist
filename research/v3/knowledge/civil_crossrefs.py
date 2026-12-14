"""Compare selected Civil Code provisions and their explicit links without exporting text."""

from collections import Counter
from hashlib import sha256
from pathlib import Path
import re

from . import legal, official, subspans
from .authority import PINS as AUTHORITY_PINS
from .recovery import checked_path, digest, load_json, require

CODE = "BLDS2015"
EDITION = "91/2015/QH13"
ARTICLES = (16, 19, 20, 21, 22, 23, 24, 119, 611, 612, 613, 615, 620, 621, 644, 650, 651, 652)
DEPENDENCIES = (71,)
RECEIPT = "evidence/official-recheck/official-evidence.json"
LINKS = (
    (20, 2, None, 22, None, None),
    (20, 2, None, 23, None, None),
    (20, 2, None, 24, None, None),
    (611, 1, None, 71, 2, None),
    (621, 2, None, 621, 1, None),
    (644, 2, None, 644, 1, None),
    (644, 2, None, 620, None, None),
    (644, 2, None, 621, 1, None),
)
REFERENCE = re.compile(
    r"\b(?:các điều (?P<group>\d+(?:, \d+)*(?: và \d+)?)(?!\d)"
    r"|(?:điểm (?P<point>[a-zđ]) )?(?:khoản (?P<clause>\d+) )?"
    r"điều (?P<article>\d+|này)\b)", re.IGNORECASE
)
FOREIGN = re.compile(r" của (?!Bộ luật này\b)", re.IGNORECASE)
CLOSED = {"citation_allowed": False, "release_eligible": False}


def article_units(blocks):
    """Map (clause, point) to half-open paragraph ranges; index the whole article too."""
    require(blocks and all(b and b == official.nfc_spaces(b) for b in blocks),
            "Empty or non-normalized article blocks")
    clauses = [((None, None), 0)]
    points = []
    clause = None
    for index, block in enumerate(blocks):
        number = legal.CLAUSE.match(block)
        point = legal.POINT.match(block)
        if number:
            parsed = int(number[1])
            require(parsed == len(clauses), "Nonconsecutive or ambiguous clause numbering")
            clause = parsed
            clauses.append(((clause, None), index))
        elif point:
            points.append(((clause, point[1]), index))
    units = {
        key: (start, clauses[i + 1][1] if i + 1 < len(clauses) else len(blocks))
        for i, (key, start) in enumerate(clauses)
        if key != (None, None)
    }
    units[(None, None)] = (0, len(blocks))
    for i, (key, start) in enumerate(points):
        parent = units[(key[0], None)]
        end = points[i + 1][1] if i + 1 < len(points) else len(blocks)
        require(key not in units, "Duplicate point numbering")
        units[key] = (start, min(end, parent[1]))
    return units


def _span(blocks, start, end):
    value = " ".join(blocks[start:end])
    offset = sum(len(line) + 1 for line in blocks[:start])
    return dict(blocks=[start + 1, end], start_cp=offset, end_cp=offset + len(value),
                sha256=official.evidence_hash(value))


def _mentions(number, blocks, units):
    found = {}
    offset = 0
    for i, block in enumerate(blocks):
        current = max(((clause, point) for (clause, point), (start, end) in units.items()
                       if start <= i < end), key=lambda key: (key[0] or 0, key[1] is not None))
        for match in REFERENCE.finditer(block):
            if FOREIGN.match(block, match.end()):
                continue
            if match["group"]:
                targets = [(int(n), None, None) for n in re.findall(r"\d+", match["group"])]
            elif match["article"].casefold() != "này":
                targets = [(int(match["article"]), int(match["clause"]) if match["clause"] else None,
                            match["point"].lower() if match["point"] else None)]
            elif match["clause"]:
                targets = [(number, int(match["clause"]), match["point"].lower() if match["point"] else None)]
            else:
                continue
            for target in targets:
                key = (number, *current, *target)
                found.setdefault(key, []).append(
                    dict(block=i + 1, start_cp=offset + match.start(), end_cp=offset + match.end(),
                         sha256=official.evidence_hash(match[0])))
        offset += len(block) + 1
    return found


def check_links(articles, expected, source_articles=None):
    units = {number: article_units(blocks) for number, blocks in articles.items()}
    mentions = {}
    for number in articles if source_articles is None else source_articles:
        if number in articles:
            mentions.update(_mentions(number, articles[number], units[number]))
    expected = tuple(expected)
    rows = []
    for key in (*expected, *(key for key in mentions if key not in expected)):
        start, start_clause, start_point, stop, stop_clause, stop_point = key
        incoming = mentions.get(key, [])
        target = units.get(stop, {}).get((stop_clause, stop_point))
        if key not in expected:
            status = "UNEXPECTED_MENTION"
        elif not incoming:
            status = "MENTION_MISSING"
        elif len(incoming) != 1:
            status = "AMBIGUOUS_MENTION"
        elif target is None:
            status = "TARGET_MISSING"
        else:
            status = "MATCH"
        rows.append(dict(
            source=dict(article=start, clause=start_clause, point=start_point),
            mention=incoming[0] if len(incoming) == 1 else None,
            mention_count=len(incoming),
            target=dict(article=stop, clause=stop_clause, point=stop_point,
                        unit=_span(articles[stop], *target) if target else None),
            status=status, quarantined=status != "MATCH", **CLOSED,
        ))
    return rows


def verify(home, workspace):
    """Replay from pinned inputs and fixed government URLs, on any Git HEAD."""
    home, workspace = Path(home), Path(workspace)
    prior_path = checked_path(home, RECEIPT)
    prior_sha = digest(prior_path)
    require(prior_sha == AUTHORITY_PINS[RECEIPT], "Changed official source receipt")
    require(digest(checked_path(workspace, legal.SEED)) == legal.SEED_SHA,
            "Changed worktree statute snapshot")
    previous = load_json(prior_path)
    prior = {int(row["article"]): row for row in previous["rows"] if row["code"] == CODE}

    suffix, signed_sha = official.PDFS[EDITION]
    signed_url = official.PDF_BASE + suffix
    raw = official.fetch(signed_url)
    require(raw.startswith(b"%PDF-") and sha256(raw).hexdigest() == signed_sha,
            "Changed signed original")
    requested = (*ARTICLES, *DEPENDENCIES)
    sources, meta = subspans.fetch_html(CODE, requested)
    require(meta["edition"] == EDITION and meta["fragment_sha256"] == official.BLDS_FRAGMENT_SHA,
            "Changed official HTML transcription")
    candidates = official.source_data(home.parent)

    article_rows = []
    article_blocks = {}
    for number in requested:
        key = (CODE, number)
        capture = sources[key]
        blocks = capture["lines"]
        location = capture["location"]
        body = " ".join(blocks)
        prior_row = prior[number]
        require(prior_row["official_source"] == "VBPL-95942"
                and location["heading_html_id"] == prior_row["location"]["heading_html_id"]
                and len(blocks) == len(prior_row["location"]["body_paragraphs"])
                and official.evidence_hash(body) == prior_row["official_normalized_sha256"],
                f"Changed official transcription locator or body for Article {number}")
        comparison = {name: official.compare(body, data.get(key)) for name, data in candidates.items()}
        for result in comparison.values():
            result["quarantined"] = result["comparison"] != "MATCH_NFC_WHITESPACE"
        units = []
        for (clause, point), (start, end) in article_units(blocks).items():
            units.append(dict(clause=clause, point=point, **_span(blocks, start, end)))
        article_blocks[number] = blocks
        article_rows.append(dict(article=number, dependency_only=number in DEPENDENCIES,
                                 location=location, official_normalized_sha256=prior_row["official_normalized_sha256"],
                                 candidates=comparison, units=units, **CLOSED))
    links = check_links(article_blocks, LINKS, source_articles=ARTICLES)
    return dict(
        law_code=CODE, edition=EDITION, status="TECHNICAL_COMPARISON_ONLY",
        signed_original=dict(url=signed_url, sha256=signed_sha, bytes=len(raw)),
        official_transcription=dict(url=official.BLDS_HTML, fragment_sha256=official.BLDS_FRAGMENT_SHA,
                                    evidence_receipt=RECEIPT, receipt_sha256=prior_sha),
        candidate_pins={"F-STATUTES": legal.SEED_SHA, "P18": legal.P18_SHA},
        offsets="1-based inclusive paragraph ranges and 0-based half-open codepoints in NFC whitespace-normalized article bodies",
        articles=article_rows, links=links,
        candidate_counts=dict(Counter(r["comparison"] for row in article_rows for r in row["candidates"].values())),
        link_counts=dict(Counter(row["status"] for row in links)),
        **CLOSED,
    )
