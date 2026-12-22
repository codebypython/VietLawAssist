"""Reconstruct date-bound BLHS research text from official publications.

A verified edition locates the wording in force on a calendar day. Deciding
which rule applies to an offence still requires the date, facts and relevant
transitional provisions.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from research.v3.knowledge.legal import normal, parse_structure
from research.v3.knowledge.official import (
    ARTICLE_9_12_REFERENCE, LAW86_HTML, PDF_BASE, PDFS,
    ParagraphParser, RATIFICATION, SUBDIVISIONS, decode_html, html_fragment,
)
from research.v3.knowledge.penal_audit import parse_pdf_xml
from research.v3.knowledge.special_laws import GovernmentParser, government_body


BASE = "100/2015/QH13"
ORIGINAL_URL = "https://vbpl.vn/van-ban/chi-tiet/bo-luat-hinh-su-so-100-2015-qh13--96122"
ORIGINAL_FRAGMENT = "590ca010a40672a6d3f544ed42689955f61a8cb5362f810df6179b4d6e717f42"
LAW86_FRAGMENT = "5dae2b42efd89d8d4e4256f76a8bae78656b46d1197310b30e6509937a502144"
VBHN = "135/VBHN-VPQH"
PINS = {
    VBHN: "135-vbhn-vpqh.pdf",
    "12/2017/QH14": "12-2017.pdf",
    "41/2017/QH14": "41-2017.pdf",
    "59/2024/QH15": "59-2024.pdf",
}
START = date(2018, 1, 1)
LAW86_START = date(2025, 7, 1)
JUVENILE_START = date(2026, 1, 1)
D80_ARTICLES = frozenset("10 11 32 123 134 168 171 173 174".split())

# These inventory rows already have their own separately pinned edition audit.
SEPARATE_AUDIT = frozenset("7 9 12 250 252".split())
# Chapter XII was repealed. Its past wording needs its own historical source.
REPEALED_HISTORICAL = frozenset("91 101".split())
SEED_ARTICLES = frozenset(
    ("1 2 3 7 8 9 10 11 12 13 14 15 16 17 20 21 22 23 24 25 26 27 30 32 "
     "40 58 65 91 101 108 123 128 129 132 133 134 138 141 142 143 144 150 151 "
     "155 156 168 169 170 171 173 174 175 178 180 248 249 250 251 252 256 "
     "260 265 266 286 287 289 290 299 303 304 330 341 352 353 354").split()
)
# The first 250 physical pages contain all requested headings and the following boundary.
ADDITIONAL_SCOPE = SEED_ARTICLES - SEPARATE_AUDIT - REPEALED_HISTORICAL
LAW86_TARGETS = frozenset(
    ("40 49 62 63 109 110 114 192 193 194 195 235 236 237 238 239 240 241 242 "
     "243 244 245 246 248 249 250 251 252 255 256a 317 353 354 355 356 357 "
     "358 359 421").split()
)
UNIT = re.compile(r"^(?:[0-9]+[a-z]?\.(?: |$)|[a-zđ]\)(?: |$))")
ORPHAN_PUNCTUATION = re.compile(r"^[.,;:]$")
ORIGINAL_HEADING = re.compile(r"^Điều (\d+[a-z]?)\.\s")
APPLICABILITY = (
    "Đối chiếu Điều 7 BLHS và điều khoản chuyển tiếp. Ngày hiệu lực của câu chữ "
    "không tự quyết định quy định nào áp dụng cho hành vi cụ thể."
)
JUVENILE_APPLICABILITY = (
    "Đối chiếu Điều 177, 178 và 179 Luật 59/2024/QH15. Hiệu lực của câu chữ tại "
    "điểm g khoản 1 khác với việc chọn quy định cho vụ án chuyển tiếp."
)


@dataclass(frozen=True)
class CriminalArticle:
    number: str
    title: str
    content: str
    start: date
    through_exclusive: date | None
    instrument: str
    url: str
    location: dict
    text_sha256: str
    applicability_note: str


def _digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def _text_digest(text: str) -> str:
    return _digest(normal(text).encode("utf-8"))


def _pinned_pdf(directory: Path, instrument: str) -> bytes:
    path = directory / PINS[instrument]
    raw = path.read_bytes()
    if not raw.startswith(b"%PDF-") or _digest(raw) != PDFS[instrument][1]:
        raise ValueError(f"Official PDF failed its byte pin: {instrument}")
    return raw


def _extract(command: list[str], raw: bytes) -> str:
    completed = subprocess.run(command, input=raw, capture_output=True, timeout=45, check=True)
    if completed.stderr or not completed.stdout:
        raise ValueError(f"Official PDF extraction diagnostic: {command[0]}")
    return completed.stdout.decode("utf-8")


def _pages(raw: bytes, first: str, last: str) -> str:
    return _extract(["pdftotext", "-f", first, "-l", last, "-enc", "UTF-8", "-", "-"], raw)


def _structured_body(lines: list[str]) -> str:
    """Keep numbered clauses and points; join line wraps and note punctuation."""
    blocks = []
    for raw in lines:
        line = normal(raw)
        if not line:
            continue
        if ORPHAN_PUNCTUATION.fullmatch(line) and blocks:
            blocks[-1] += line
        elif UNIT.match(line) or not blocks:
            blocks.append(line)
        else:
            blocks[-1] += " " + line
    content = "\n".join(blocks)
    if not content or "\ufffd" in content:
        raise ValueError("Missing or damaged criminal article text")
    parse_structure(content)
    return content


def _original_articles(source_dir: Path) -> dict[str, tuple[str, str]]:
    fragment = html_fragment(decode_html((source_dir / "vbpl-96122.html").read_bytes()))
    if _digest(fragment.encode("utf-8")) != ORIGINAL_FRAGMENT:
        raise ValueError("Official VBPL original text changed")
    parser = ParagraphParser()
    parser.feed(fragment)
    parser.close()
    parser.finish()
    groups: dict[str, tuple[str, list[str]]] = {}
    number = None
    for paragraph in parser.paragraphs:
        heading = ORIGINAL_HEADING.match(paragraph.text) if "prov-article" in paragraph.classes else None
        if heading:
            number = heading[1]
            if number in groups:
                raise ValueError("Duplicate VBPL original heading")
            groups[number] = (paragraph.text, [])
        elif paragraph.classes & SUBDIVISIONS or paragraph.text.startswith(RATIFICATION):
            number = None
        elif number is not None and paragraph.text:
            groups[number][1].append(paragraph.text)
    return {key: (title, normal(" ".join(lines))) for key, (title, lines) in groups.items()}


def _law86_text(source_dir: Path) -> tuple[list[str], str]:
    raw = (source_dir / "86-2025.html").read_bytes()
    fragment = government_body(decode_html(raw))
    if _digest(fragment.encode("utf-8")) != LAW86_FRAGMENT:
        raise ValueError("Official Law 86 HTML changed")
    parser = GovernmentParser()
    parser.feed(fragment)
    parser.close()
    parser.finish()
    lines = [paragraph.text for paragraph in parser.paragraphs]
    law_start = lines.index("Điều 1. Sửa đổi, bổ sung một số điều của Bộ luật Hình sự")
    law_end = next(i for i in range(law_start + 1, len(lines)) if lines[i].startswith("Điều 2."))
    amendments = [line for line in lines[law_start:law_end] if re.match(
        r"^\d+\.\s+(?:Sửa đổi|Bổ sung|Bãi bỏ|Thay thế|Bỏ)", line
    )]
    ids = [int(line.partition(".")[0]) for line in amendments]
    if ids != list(range(1, 30)):
        raise ValueError("Unexpected Law 86 amendment list")
    if not any("có hiệu lực thi hành từ ngày 01 tháng 7 năm 2025" in line for line in lines):
        raise ValueError("Law 86 effective-date evidence missing")
    return amendments, _digest(fragment.encode("utf-8"))


def _source_locators(article, original_match: str, amends_2025: bool, law86_sha: str) -> dict:
    sources = {
        instrument: {"url": PDF_BASE + PDFS[instrument][0], "sha256": PDFS[instrument][1]}
        for instrument in (VBHN, "41/2017/QH14")
    }
    sources["86/2025/QH15"] = {"url": LAW86_HTML, "fragment_sha256": law86_sha}
    if article.markers:
        sources["12/2017/QH14"] = {
            "url": PDF_BASE + PDFS["12/2017/QH14"][0], "sha256": PDFS["12/2017/QH14"][1],
        }
    return {
        **article.locator,
        "last_body_pdf_page": article.pages[-1],
        "markers": article.markers,
        "pdf_extracted_body_sha256": _text_digest(article.body),
        "original_comparison": original_match,
        "amended_2025": amends_2025,
        "sources": sources,
    }


def _edition(number: str, article, content: str, start: date, end: date | None,
             instruments: list[str], locator: dict, note: str = APPLICABILITY) -> CriminalArticle:
    return CriminalArticle(
        number, article.title, content, start, end, ", ".join(instruments),
        PDF_BASE + PDFS[VBHN][0], locator, _text_digest(content), note,
    )


def verified_criminal_editions(source_dir: Path) -> dict[str, tuple[CriminalArticle, ...]]:
    """Verify primary-source bytes and return ordered editions for each BLHS key."""
    source_dir = Path(source_dir)
    pdfs = {document: _pinned_pdf(source_dir, document) for document in PINS}
    preface = normal(_pages(pdfs[VBHN], "1", "1"))
    metadata = (
        BASE, "Điều 1 của Nghị quyết số 41/2017/QH14", "01 tháng 01 năm 2018",
        "12/2017/QH14", "59/2024/QH15", "86/2025/QH15",
    )
    if not all(value in preface for value in metadata):
        raise ValueError("Consolidated edition authority or effective date missing")
    juvenile = normal(_pages(pdfs["59/2024/QH15"], "1", "15"))
    if not all(value in juvenile for value in (
        "Bãi bỏ chương XII", 'Bỏ từ “tư pháp” tại điểm g khoản 1 Điều 134',
        "Luật này có hiệu lực thi hành từ ngày 01 tháng 01 năm 2026",
        "Điều 179. Quy định chuyển tiếp",
    )):
        raise ValueError("Juvenile amendment evidence missing")
    _, law86_sha = _law86_text(source_dir)
    original = _original_articles(source_dir)
    xml = _extract(["pdftohtml", "-f", "1", "-l", "250", "-xml", "-stdout", "-i",
                    "-noroundcoord", "-", "-"], pdfs[VBHN])
    official = parse_pdf_xml(xml)
    if any(_text_digest(official[str(key)].body) != want for key, want in ARTICLE_9_12_REFERENCE.items()):
        raise ValueError("Independent BLHS article 9/12 anchor drift")
    if not ADDITIONAL_SCOPE <= official.keys() or REPEALED_HISTORICAL & official.keys():
        raise ValueError("Unexpected BLHS article inventory")
    result = {}
    for number in sorted(ADDITIONAL_SCOPE, key=int):
        article = official[number]
        if article.parse_flags:
            continue
        lines = article.lines
        if number == "169":
            # In physical p.69, clause "2." has note 87 between its characters
            # in the PDF text layer. Removing the note leaves two text runs.
            old = ["2", ". Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 05"]
            if not {87, 88, 89} == {marker["marker"] for marker in article.markers}:
                raise ValueError("Unexpected article 169 amendment markers")
            matches = [i for i, line in enumerate(lines[:-1]) if [line, lines[i + 1]] == old]
            if len(matches) != 1:
                raise ValueError("Article 169 clause 2 requires its pinned split-run layout")
            position = matches[0]
            lines = [*lines[:position], "2" + old[1], *lines[position + 2:]]
        content = _structured_body(lines)
        original_title, original_body = original[number]
        original_match = "EXACT_NFC_WHITESPACE" if normal(content) == original_body else "CHANGED"
        if number in D80_ARTICLES - {"11", "134", "173", "174"} and (
            original_match != "EXACT_NFC_WHITESPACE" or original_title != article.title
        ):
            raise ValueError(f"Independent original BLHS comparison failed for article {number}")
        if number == "11":
            if original_body.count("ngăn ngừa được. 2.") != 1 or original_body.replace(
                "ngăn ngừa được. 2.", "ngăn ngừa được; 2."
            ) != normal(content):
                raise ValueError("BLHS article 11 unexpected difference beyond documented punctuation")
            original_match = "ONE_PUNCTUATION_DIFFERENCE_VBPL_PERIOD_VBHN_SEMICOLON"
        amends_2025 = number in LAW86_TARGETS
        start = LAW86_START if amends_2025 else START
        instruments = [BASE]
        if article.markers and (not amends_2025 or original_match == "CHANGED"):
            instruments.append("12/2017/QH14")
        if amends_2025:
            instruments.append("86/2025/QH15")
        if number == "134":
            # Consolidated note 43 and the Gazette identify a single deleted word.
            # Reconstruct only this earlier text from the official one-word operation.
            exact = "đang chấp hành biện pháp giáo dục tại trường giáo dưỡng"
            if content.count(exact) != 1 or not re.search(
                r"(?m)^g\) Trong thời gian .+" + re.escape(exact), content
            ):
                raise ValueError("Point g clause 1 of article 134 is not uniquely identifiable")
            known_markers = {marker["marker"] for marker in article.markers}
            if known_markers != {42, 43}:
                raise ValueError("Unexpected article 134 amendment notes")
            old = content.replace(exact, exact.replace("biện pháp ", "biện pháp tư pháp "))
            old_locator = _source_locators(article, original_match, amends_2025, law86_sha)
            old_locator["reconstruction"] = "Reverse only the deletion of “tư pháp”, note 43"
            old_locator["sources"]["59/2024/QH15"] = {
                "url": PDF_BASE + PDFS["59/2024/QH15"][0],
                "sha256": PDFS["59/2024/QH15"][1],
                "scope": "điểm b khoản 1 Điều 177, Điều 178–179",
            }
            current_locator = {**old_locator, "reconstruction": "None. Verbatim consolidated text."}
            result[number] = (
                _edition(number, article, old, START, JUVENILE_START, instruments,
                         old_locator, JUVENILE_APPLICABILITY),
                _edition(number, article, content, JUVENILE_START, None,
                         [*instruments, "59/2024/QH15"], current_locator, JUVENILE_APPLICABILITY),
            )
        else:
            locator = _source_locators(article, original_match, amends_2025, law86_sha)
            if number == "169":
                locator["layout_repair"] = "Rejoined clause 2 label split by superscript note 87."
            result[number] = (_edition(number, article, content, start, None, instruments, locator),)
    if not D80_ARTICLES <= result.keys():
        raise ValueError("At least one planned criminal-law article is missing")
    return result


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("official_source_dir", type=Path)
    cli.add_argument("audit_output", type=Path)
    args = cli.parse_args()
    checked = verified_criminal_editions(args.official_source_dir)
    report = {
        "verified_articles": len(checked),
        "verified_editions": sum(map(len, checked.values())),
        "d80_articles": sorted(D80_ARTICLES, key=int),
        "excluded_separate_audit": sorted(SEPARATE_AUDIT, key=int),
        "excluded_historical": sorted(REPEALED_HISTORICAL, key=int),
        "articles": {key: [asdict(row) for row in rows] for key, rows in checked.items()},
    }
    with args.audit_output.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(report, out, indent=2, ensure_ascii=False, default=date.isoformat)
        out.write("\n")


if __name__ == "__main__":
    main()
