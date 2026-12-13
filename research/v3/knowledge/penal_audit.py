"""Compare the 75 BLHS seed keys to the pinned official consolidated PDF."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree

from .official import (
    ARTICLE_9_12_REFERENCE, PDF_BASE, PDFS, AuditError, compare, evidence_hash, fetch, nfc_spaces,
    pdf_pages, response_metadata, source_data,
)
from .recovery import checked_path, digest, load_json, publish

EDITION = "135/VBHN-VPQH"
SOURCE_NUMBER = "100/2015/QH13"
SOURCE_DIGEST = "9ef3871bea0ac02fd86535b564cf92d643ff04f0c7259595841d547d506356dd"
HEAD = re.compile(r"^Điều (\d+[a-z]?)\.(?=\s|$)")
BARE_HEAD = re.compile(r"^Điều (\d+[a-z]?)$")
DIVISION = re.compile(r"^(?:Chương [IVXLCDM]+(?:\s.*)?|Mục \d+|Phần thứ\s.+)$", re.I)
NOTE_TEXT = re.compile(r"^(?:Điều|Khoản|Điểm|Chương|Cụm từ|Từ|Dấu|Tên|Phần|Mục)\b.*"
                       r"(?:được |đã được ).*(?:sửa đổi|bổ sung|bãi bỏ|thay|bỏ)")
JUVENILE_EXCEPTIONS = {"91", "101"}
JUVENILE_CROSS_CHECK = {"12", "14", "65", "134"}
LAW86_CROSS_CHECK = {"248", "249", "250", "251", "252"}


@dataclass
class Article:
    headings: list[str]
    locator: dict
    lines: list[str] = field(default_factory=list)
    pages: list[int] = field(default_factory=list)
    markers: list[dict] = field(default_factory=list)
    parse_flags: set[str] = field(default_factory=set)

    @property
    def title(self):
        return nfc_spaces(" ".join(self.headings))

    @property
    def body(self):
        return nfc_spaces(" ".join(self.lines))


def parse_pdf_xml(raw):
    """Split bold headings from body, with independent size-typed footnote markers."""
    try:
        root = ElementTree.fromstring(raw)
        if root.tag != "pdf2xml":
            raise AuditError("unexpected PDF XML")
        font_sizes = {font.attrib["id"]: int(font.attrib["size"])
                      for font in root.iter("fontspec")}
        articles, current = {}, None
        previous_page = None
        for page in root.findall("page"):
            number = int(page.attrib["number"])
            if previous_page is not None and number != previous_page + 1:
                raise AuditError("nonconsecutive PDF pages")
            previous_page = number
            runs = [(i, font_sizes[block.attrib["font"]], nfc_spaces("".join(block.itertext())),
                     block.find("b") is not None)
                    for i, block in enumerate(page.findall("text"), 1)]
            note_labels = {int(text) for _, size, text, _ in runs if size <= 13 and text.isdigit()}
            first = True
            pending_period = False
            for offset, (idx, size, text, bold) in enumerate(runs):
                if not text:
                    continue
                if first and text.isdigit():
                    first = False
                    continue
                first = False
                if pending_period:
                    pending_period = False
                    continue
                if size <= 13 or size < 20 and not bold and NOTE_TEXT.match(text):
                    continue
                if size == 14 and text.isdigit() and current is not None:
                    marker = int(text)
                    if marker in note_labels or not note_labels:
                        current.markers.append({"page": number, "marker": marker})
                        if not note_labels:
                            current.parse_flags.add("UNLABELLED_SUPERSCRIPT_REVIEW")
                    else:
                        current.parse_flags.add("UNCLASSIFIED_SUPERSCRIPT_REVIEW")
                        current.lines.append(text)
                    continue
                if size < 20:
                    continue
                heading = HEAD.match(text) if bold else None
                if bold and BARE_HEAD.fullmatch(text):
                    following = next((line for _, _, line, _ in runs[offset + 1:] if line), None)
                    if following == ".":
                        text += "."
                        heading = HEAD.match(text)
                        pending_period = True
                if heading:
                    ident = heading[1]
                    if ident in articles:
                        raise AuditError("duplicate official article heading")
                    current = articles[ident] = Article(
                        [text], {"pdf_page": number, "xml_text_element": idx}, pages=[number])
                elif bold and DIVISION.fullmatch(text):
                    current = None
                elif current is not None:
                    if number not in current.pages:
                        current.pages.append(number)
                    if bold and not current.lines:
                        current.headings.append(text)
                    else:
                        current.lines.append(text)
        if not articles:
            raise AuditError("no printed article headings")
        return articles
    except (ElementTree.ParseError, KeyError, ValueError) as exc:
        if isinstance(exc, AuditError):
            raise
        raise AuditError("invalid PDF XML layout") from exc


def flags(ident):
    values = ["APPLICABILITY_REVIEW"]
    if ident in JUVENILE_EXCEPTIONS | JUVENILE_CROSS_CHECK:
        values.append("JUVENILE_TRANSITION_REVIEW")
    if ident in LAW86_CROSS_CHECK:
        values.append("LAW86_TRANSITION_REVIEW")
    return values


def align(ident, candidate, official):
    source = official.get(ident)
    entry = {
        "code": "BLHS2015", "article": ident, "status": "PENDING_REVIEW",
        "seed_version_id": SOURCE_NUMBER, "official_edition": EDITION,
        "date_flags": flags(ident),
    }
    if source is None:
        return entry | {
            "location": None,
            "title_comparison": {
                "comparison": "OFFICIAL_HEADING_ABSENT",
                "sha256": evidence_hash(nfc_spaces(candidate["title"])) if "title" in candidate else None,
            },
            "body_comparison": {
                "comparison": "OFFICIAL_BODY_ABSENT",
                "sha256": evidence_hash(nfc_spaces(candidate["full_text"]))
                if "full_text" in candidate else None,
            },
        }
    return entry | {
        "location": source.locator | {"last_body_pdf_page": source.pages[-1]},
        "official_normalized_title_sha256": evidence_hash(source.title),
        "official_normalized_body_sha256": evidence_hash(source.body),
        "body_comparison": compare(source.body, candidate.get("full_text")),
        "title_comparison": compare(source.title, candidate.get("title")),
        "amendment_markers": source.markers,
        "extraction_flags": sorted(source.parse_flags),
    }


def seed_articles(base):
    # This performs the receipt and byte checks before loading headings and avoids
    # a second standards implementation for dependency evidence.
    source_data(base)
    plan = base / "02-planning"
    foundation = Path(load_json(plan / "OWNERSHIP.json")["roots"]["foundation"])
    profiles = load_json(base / "03-knowledge/profiles.json")
    path = checked_path(foundation, profiles["profiles"]["F-STATUTES"]["source_snapshot"]["path"])
    if digest(path) != SOURCE_DIGEST:
        raise AuditError("changed F source")
    doc = next(d for d in json.loads(path.read_text("utf-8-sig"))["documents"] if d["code"] == "BLHS2015")
    if doc["official_number"] != SOURCE_NUMBER or len(doc["articles"]) != 75:
        raise AuditError("incompatible F BLHS version")
    by_key = {str(row["article_number"]): row for row in doc["articles"]}
    if len(by_key) != 75 or not all(
        HEAD.match(nfc_spaces(row["title"])) and HEAD.match(nfc_spaces(row["title"]))[1] == key
        for key, row in by_key.items()
    ):
        raise AuditError("missing or ambiguous F BLHS title")
    return by_key


def recheck(base):
    seed = seed_articles(base)
    suffix, expected = PDFS[EDITION]
    url = PDF_BASE + suffix
    raw = fetch(url)
    if not raw.startswith(b"%PDF-") or sha256(raw).hexdigest() != expected:
        raise AuditError("official consolidated PDF identity")
    intro = nfc_spaces(pdf_pages(raw, "pdftotext", 1, 1)[1])
    for label in (SOURCE_NUMBER, "12/2017/QH14", "86/2025/QH15", "59/2024/QH15"):
        if label not in intro:
            raise AuditError("official consolidated version metadata")
    # The latest selected heading is followed by further headings on these pages.
    # This bounded region also avoids known corruption at the end of the PDF.
    args = ["pdftohtml", "-f", "1", "-l", "250", "-xml", "-stdout", "-i", "-noroundcoord", "-", "-"]
    proc = subprocess.run(args, input=raw, capture_output=True, check=False, timeout=45)
    if proc.returncode or proc.stderr:
        raise AuditError("unable to extract PDF XML")
    articles = parse_pdf_xml(proc.stdout)
    for ident, sha in ARTICLE_9_12_REFERENCE.items():
        if evidence_hash(articles[str(ident)].body) != sha:
            raise AuditError("PDF extraction failed independent anchor")
    if set(seed).difference(articles) != JUVENILE_EXCEPTIONS or int(list(articles)[-1]) <= 354:
        raise AuditError("unexpected missing headings or end boundary")
    rows = [align(ident, row, articles) for ident, row in
            sorted(seed.items(), key=lambda item: int(item[0]))]
    return {
        "status": "PENDING_REVIEW",
        "owner": "03",
        "source": response_metadata(url, raw) | {"edition": EDITION, "pdf_pages_examined": [1, 250]},
        "seed": {"version": SOURCE_NUMBER, "byte_sha256": SOURCE_DIGEST, "keys": 75},
        "body_summary": dict(Counter(r["body_comparison"]["comparison"] for r in rows)),
        "title_summary": dict(Counter(r["title_comparison"]["comparison"] for r in rows)),
        "anchors": {str(i): v for i, v in ARTICLE_9_12_REFERENCE.items()},
        "temporal_evidence": {
            "edition_intro": {"pdf_page": 1, "normalized_sha256": evidence_hash(intro)},
            "2017": {"instrument": "12/2017/QH14", "implementation": "41/2017/QH14",
                     "effective_from": "2018-01-01", "scope": "Xác định điều, khoản đã sửa tại ngày cần áp dụng."},
            "2025": {"instrument": "86/2025/QH15", "articles": [3, 4], "effective_from": "2025-07-01",
                     "scope": "Đối chiếu quy định có lợi, bất lợi, giai đoạn tố tụng và ngoại lệ chuyển tiếp."},
            "2026": {"instrument": "59/2024/QH15", "articles": [177, 178, 179],
                     "effective_from": "2026-01-01", "exception_date": "2028-01-01",
                     "scope": "Bãi bỏ chương XII BLHS, gồm Điều 91 và 101. Kiểm điều khoản riêng với hành vi và giai đoạn trước mốc."},
            "transition_review": "Không dùng mốc chung thay ngày hiệu lực của từng phiên bản và quy định chuyển tiếp.",
        },
        "limitations": [
            "Trích văn bản từ PDF bằng Poppler, phục vụ rà soát. Xác nhận ảnh trang khi có sai khác.",
            "So sánh giữ chữ, dấu câu và trật tự. Hai mốc Điều 9 và 12 khớp hash trích xuất độc lập.",
            "Hai khóa Điều 91 và 101 được giữ ở trạng thái chờ đối chiếu nguồn lịch sử.",
            "Không có chứng nhận nghiệp vụ, quyền sử dụng hoặc phát hành từ bản so sánh.",
        ],
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    options = parser.parse_args()
    base = Path.home() / ".codex/vietlaw-v3"
    result = recheck(base)
    if options.write:
        publish(base / "03-knowledge/evidence/penal-audit/audit.json", result)
    print(json.dumps({key: result[key] for key in ("status", "body_summary", "title_summary")}))


if __name__ == "__main__":
    main()
