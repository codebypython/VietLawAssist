"""Extract and verify observable metadata for BLLĐ 2019 holiday rules."""

from datetime import date
from pathlib import Path
import re

from . import labor_spans, official, special_laws
from .recovery import checked_path, digest, load_json, require

DOCUMENT = special_laws.DOCUMENTS["BLLD2019"]
SNAPSHOT = "evidence/holidays-028/source/original.json"
SNAPSHOT_SHA256 = "3d43d7fe6b286eecbce9ede6cdca7c4bcac64c320523c97992a4b42dfaacdafb"
ARTICLE_112_REFERENCE = labor_spans.REFERENCE
ARTICLE_112_AUDIT = "evidence/sources-017/labor/audit.json"
ARTICLE_112_AUDIT_SHA256 = "01e49412fd2ea31c0f8c0e02fb7c5438df3d7752ecedf8de506f4a48fe165451"
EFFECTIVE_FROM = date(2021, 1, 1)
ARTICLE_112_LABELS = ("1", "1.a", "1.b", "1.c", "1.d", "1.đ", "1.e", "2", "3")


def original_effect_relation(when: date | None) -> str:
    """Compare only with the effective date printed in the original edition."""
    if when is None:
        return "UNDATED"
    if when < EFFECTIVE_FROM:
        return "BEFORE_ORIGINAL_EFFECT"
    return "ON_ORIGINAL_EFFECT" if when == EFFECTIVE_FROM else "AFTER_ORIGINAL_EFFECT"


def _clause_one_or_three(positions, article, number):
    heading_number, heading = positions[article.heading.id]
    paragraph_id = article.paragraph_ids[number - 1 if number == 3 else 0]
    require(isinstance(paragraph_id, str), "clause has no HTML locator")
    ordinal, paragraph = positions[paragraph_id]
    require(ordinal == heading_number + number and
            "prov-clause" in paragraph.classes and paragraph.text.startswith(f"{number}. "),
            "wrong source clause or paragraph order")
    return paragraph.text, {
        "heading_id": heading.id,
        "clause": number,
        "paragraph_id": paragraph.id,
        "document_ordinal": ordinal,
        "sha256": official.evidence_hash(paragraph.text),
    }


def capture(home: Path, page: str) -> dict:
    """Read the document in memory. The returned material contains no excerpts."""
    reference = labor_spans.capture_reference(home, page)
    require(reference == labor_spans._reference(home), "official Article 112 snapshot changed")
    fragment, articles = special_laws.capture(page, DOCUMENT.title, DOCUMENT.articles)
    parser = official.ParagraphParser()
    parser.feed(fragment)
    parser.close()
    parser.finish()
    selected = {
        reference["heading"]["html_id"], articles[111].heading.id,
        articles[111].paragraph_ids[2], articles[220].heading.id,
        articles[220].paragraph_ids[0], *(row["html_id"] for row in reference["paragraphs"]),
    }
    matches = [(index, paragraph) for index, paragraph in enumerate(parser.paragraphs, 1)
               if paragraph.id in selected]
    require(len(matches) == len(selected) and len({p.id for _, p in matches}) == len(selected),
            "missing or ambiguous holiday source locator")
    positions = {p.id: (index, p) for index, p in matches}
    rows = {}
    for row in reference["paragraphs"]:
        kind, clause, label = row["kind"], row["clause"], row["label"]
        locator = clause if kind == "clause" else f"{clause}.{label}"
        require(locator not in rows, "repeated holiday subdivision")
        rows[locator] = {
            "html_id": row["html_id"],
            "sha256": row["normalized_sha256"],
            "document_ordinal": row["document_ordinal"],
        }
    require(tuple(rows) == ARTICLE_112_LABELS, "wrong Article 112 subdivision order")
    rest_text, rest = _clause_one_or_three(positions, articles[111], 3)
    require("ngày nghỉ hằng tuần trùng với ngày nghỉ lễ, tết" in rest_text
            and re.findall(r"khoản ([0-9]+) Điều ([0-9]+)", rest_text) == [("1", "112")]
            and rest_text.endswith("vào ngày làm việc kế tiếp."), "wrong compensatory rest rule")
    schedule = positions[rows["3"]["html_id"]][1].text
    require("Thủ tướng Chính phủ" in schedule
            and re.search(r"điểm b và điểm đ khoản 1 Điều này\.$", schedule), "wrong annual scheduling scope")
    effect_text, effect = _clause_one_or_three(positions, articles[220], 1)
    printed = re.fullmatch(r"1\. Bộ luật này có hiệu lực thi hành từ ngày "
                           r"([0-9]+) tháng ([0-9]+) năm ([0-9]+)\.", effect_text)
    require(printed is not None and date(int(printed[3]), int(printed[2]), int(printed[1]))
            == EFFECTIVE_FROM, "wrong original effective date")
    audit_path = checked_path(home, ARTICLE_112_AUDIT)
    require(digest(audit_path) == ARTICLE_112_AUDIT_SHA256, "changed quarantine evidence")
    old = load_json(audit_path)
    require(old["status"] == "QUARANTINED" and old["body"]["missing_clauses"] == ["2", "3"]
            and [(r["inherited"]["label"], r["official"]["label"]) for r in old["paragraphs"]
                 if r["comparison"] == "DIFF_LABEL_ONLY"] == [("e", "đ")], "wrong quarantine scope")
    return {
        "edition": DOCUMENT.number,
        "url": DOCUMENT.url,
        "fragment_sha256": reference["fragment_sha256"],
        "article_112_heading_id": reference["heading"]["html_id"],
        "article_112": rows,
        "article_112_schedule_scope": ["1.b", "1.đ"],
        "article_111": {**rest, "target": {"article": 112, "clause": 1}},
        "article_220": {**effect, "effective_from": EFFECTIVE_FROM.isoformat()},
        "quarantine": {
            "article_id": old["article_id"],
            "status": old["status"],
            "label_disagreement": {"inherited": "e", "official": "đ"},
            "missing_clauses": old["body"]["missing_clauses"],
        },
        "permissions": {
            "current_effect_confirmed": False,
            "human_verified": False,
            "release_eligible": False,
            "train": False,
        },
    }


def verified(home: Path) -> bool:
    """Validate the three independently pinned local records without fetching VBPL."""
    try:
        snapshots = (
            (SNAPSHOT, SNAPSHOT_SHA256),
            (ARTICLE_112_REFERENCE, labor_spans.REFERENCE_SHA256),
            (ARTICLE_112_AUDIT, ARTICLE_112_AUDIT_SHA256),
        )
        return all(digest(checked_path(home, relative)) == expected for relative, expected in snapshots)
    except (OSError, ValueError):
        return False
