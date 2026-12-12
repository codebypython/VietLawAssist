"""Export a separate BLDS 2015 snapshot from the pinned official electronic text."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from difflib import unified_diff
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import unicodedata

from VietLawAssist_Cloud_V2.data.build_databases import _collect_articles_from_canonical
from VietLawAssist_Cloud_V2.data.text_norm import fix_vietnamese_diphthong_tones


OFFICIAL_NUMBER = "91/2015/QH13"
OFFICIAL_URL = "https://vbpl.vn/van-ban/chi-tiet/bo-luat-dan-su-so-91-2015-qh13--95942"
OFFICIAL_SHA256 = "bfe7cd00ac5dff68a2d8dede284f7289cffaaf31bc1f20336005a54fdf54364a"
ARTICLE_COUNT = 689
SCRIPT_PREFIX = "self.__next_f.push("
ARTICLE_HEADER = re.compile(r"Điều\s+([1-9][0-9]*)\.\s+(.+)", re.DOTALL)
CHAPTER_HEADER = re.compile(r"Chương\s+([IVXLCDM]+)(?:\s*[:.])?(?:\s+(.+))?", re.DOTALL)
CLAUSE_MARKER = re.compile(r"^([1-9][0-9]*)\.\s")
POINT_MARKER = re.compile(r"^([a-zđ])\)\s")
POINTS = "abcdđeghiklmno"
STRUCTURAL_CLASSES = {"prov-part", "prov-chapter", "prov-section", "prov-subsection"}
BODY_CLASSES = {"prov-article", "prov-clause", "prov-content", "prov-item"}
VOID_ELEMENTS = frozenset("area base br col embed hr img input link meta param source track wbr".split())


def _clean(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


class _Scripts(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.scripts: list[str] = []
        self._current: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self._current = []

    def handle_data(self, data):
        if self._current is not None:
            self._current.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._current is not None:
            self.scripts.append("".join(self._current))
            self._current = None


def decode_document(html: str) -> str:
    """Decode the one embedded document that contains the official number."""
    decoded = _Scripts()
    decoded.feed(html)
    decoded.close()
    candidates = []
    for script in decoded.scripts:
        script = script.strip()
        if not (script.startswith(SCRIPT_PREFIX) and script.endswith(")")):
            continue
        payload = json.loads(script[len(SCRIPT_PREFIX):-1])
        if (
            isinstance(payload, list)
            and len(payload) == 2
            and payload[0] == 1
            and isinstance(payload[1], str)
            and "Luật số: " + OFFICIAL_NUMBER in payload[1]
            and 'class="prov-article"' in payload[1]
        ):
            candidates.append(payload[1])
    _require(len(candidates) == 1, "Expected exactly one embedded BLDS 91/2015/QH13 document")
    return candidates[0]


@dataclass(frozen=True)
class _Block:
    tag: str
    css_class: str
    html_id: str
    merged: bool
    strong: bool
    text: str


class _DocumentBlocks(HTMLParser):
    """Collect top-level paragraphs and metadata tables, keeping explicit line breaks."""

    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[_Block] = []
        self._tags: list[str] = []
        self._attrs: dict[str, str | None] = {}
        self._parts: list[str] = []
        self._strong = False

    def handle_starttag(self, tag, attrs):
        if tag in VOID_ELEMENTS:
            if tag == "br" and self._tags:
                self._parts.append("\n")
            return
        if not self._tags:
            _require(tag in {"p", "table"}, f"Unexpected top-level element {tag}")
            self._attrs = dict(attrs)
            self._parts = []
            self._strong = False
        if tag == "strong":
            self._strong = True
        self._tags.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_ELEMENTS:
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self._tags:
            self._parts.append(re.sub(r"\s+", " ", data))
        else:
            _require(not data.strip(), "Unexpected text outside a top-level block")

    def handle_endtag(self, tag):
        _require(bool(self._tags) and self._tags[-1] == tag, f"Unexpected closing element {tag}")
        self._tags.pop()
        if not self._tags:
            lines = (_clean(line) for line in "".join(self._parts).splitlines())
            self.blocks.append(_Block(
                tag=tag,
                css_class=self._attrs.get("class") or "",
                html_id=self._attrs.get("id") or "",
                merged=self._attrs.get("data-merged") == "true",
                strong=self._strong,
                text="\n".join(line for line in lines if line),
            ))

    def close(self):
        super().close()
        _require(not self._tags, "Unclosed block in the official text")


@dataclass(frozen=True)
class Provision:
    number: int
    title: str
    chapter_title: str
    heading_id: str
    paragraphs: tuple[str, ...]
    clause_numbers: tuple[int, ...]
    points_by_clause: dict[int, tuple[str, ...]]

    @property
    def full_text(self) -> str:
        return "\n".join(self.paragraphs)

    def canonical_row(self) -> dict:
        return {
            "article_number": self.number,
            "title": self.title,
            "chapter_title": self.chapter_title,
            "full_text": self.full_text,
            "verification_status": "verified_official",
            "verification_source": OFFICIAL_URL,
        }


def _parse_body(number: int, chapter: str, heading: _Block, body: list[_Block]) -> Provision:
    _require(bool(body), f"Missing text for Article {number}")
    clauses = []
    points: dict[int, list[str]] = {}
    for block in body:
        for line in block.text.splitlines():
            clause = CLAUSE_MARKER.match(line)
            point = POINT_MARKER.match(line)
            if clause:
                label = int(clause[1])
                _require(label == len(clauses) + 1, f"Unexpected clause {label} in Article {number}")
                clauses.append(label)
            if point:
                labels = points.setdefault(len(clauses), [])
                _require(
                    len(labels) < len(POINTS) and point[1] == POINTS[len(labels)],
                    f"Unexpected point {point[1]} in Article {number}, clause {len(clauses)}",
                )
                labels.append(point[1])
        _require(
            block.css_class != "prov-item" or bool(POINT_MARKER.match(block.text)),
            f"Missing point label in Article {number}",
        )
    return Provision(
        number, _clean(heading.text), chapter, heading.html_id,
        tuple(block.text for block in body), tuple(clauses),
        {clause: tuple(labels) for clause, labels in points.items()},
    )


def parse_provisions(fragment: str, *, expected_count: int) -> list[Provision]:
    """Group source paragraphs by the numbered heading, keeping every substantive line."""
    parsed = _DocumentBlocks()
    parsed.feed(fragment)
    parsed.close()
    provisions: list[Provision] = []
    heading_ids = set()
    chapter = pending_chapter = ""
    current: _Block | None = None
    body: list[_Block] = []

    def close_article() -> None:
        nonlocal current, body
        if current is not None:
            provisions.append(_parse_body(len(provisions) + 1, chapter, current, body))
            current, body = None, []

    for block in parsed.blocks:
        if not block.text:
            continue
        number = len(provisions) + 1
        css_class = block.css_class
        match = ARTICLE_HEADER.fullmatch(_clean(block.text))
        if css_class == "prov-article" and block.strong and not block.merged and match:
            close_article()
            number = len(provisions) + 1
            _require(number <= expected_count and int(match[1]) == number, f"Expected Article {number}, got {match[1]}")
            _require(bool(chapter) and not pending_chapter, f"Missing chapter for Article {number}")
            _require(bool(block.html_id) and block.html_id not in heading_ids, f"Invalid heading ID for Article {number}")
            current = block
            heading_ids.add(block.html_id)
        elif css_class in STRUCTURAL_CLASSES:
            close_article()
            if css_class == "prov-chapter":
                chapter_match = CHAPTER_HEADER.fullmatch(_clean(block.text))
                if chapter_match:
                    _require(not pending_chapter, "Missing chapter title before next chapter")
                    pending_chapter = chapter_match[1]
                    if chapter_match[2]:
                        chapter = f"Chương {pending_chapter}: {chapter_match[2]}"
                        pending_chapter = ""
                else:
                    _require(bool(pending_chapter), f"Unidentified chapter title {block.text}")
                    chapter = f"Chương {pending_chapter}: {_clean(block.text)}"
                    pending_chapter = ""
        elif current is not None and css_class in BODY_CLASSES:
            _require(block.tag == "p", f"Unexpected body element in Article {number}")
            body.append(block)
        elif current is not None and number == 493 and css_class == "" and block.tag == "p" and block.text.startswith(
            "Khi chấm dứt hợp đồng thuê khoán,"
        ):
            body.append(block)
        elif current is not None and number == ARTICLE_COUNT and css_class == "" and block.text.startswith(
            "Bộ luật này đã được Quốc hội"
        ):
            close_article()
        elif current is None and len(provisions) == ARTICLE_COUNT and block.tag == "table" and (
            "CHỦ TỊCH QUỐC HỘI" in block.text and "Nguyễn Sinh Hùng" in block.text
        ):
            continue
        elif not provisions and current is None and not css_class:
            continue
        else:
            raise ValueError(f"Unexpected text or markup before Article {number}: {css_class or block.tag}")

    close_article()
    _require(len(provisions) == expected_count, f"Expected {expected_count} articles, got {len(provisions)}")
    _require(not pending_chapter, "Unfinished chapter heading")
    return provisions


def _comparison_tones(text: str) -> str:
    # The two common tone placements in oa, oe and uy may differ in electronic and print editions.
    converted = fix_vietnamese_diphthong_tones(text)
    decomposed = unicodedata.normalize("NFD", converted)
    moved = re.sub(
        r"(?i)(?:(o)([ae])|(u)(y))([\u0300\u0301\u0303\u0309\u0323])(?![\u0300-\u036f])",
        lambda match: (match[1] or match[3]) + match[5] + (match[2] or match[4]),
        decomposed,
    )
    return unicodedata.normalize("NFC", moved)


def compare_text(old: str, new: str) -> str:
    """Classify differences without treating a changed legal expression as normalization."""
    if old == new:
        return "exact"
    old_norm, new_norm = _clean(old), _clean(new)
    if old_norm == new_norm:
        return "whitespace_only"
    if _comparison_tones(old_norm) == _comparison_tones(new_norm):
        return "diphthong_only"
    return "text_differs"


def _compare_article(old: dict, provision: Provision) -> dict:
    title = compare_text(old["title"], provision.title)
    content = compare_text(old["full_text"], provision.full_text)
    result = {"title_status": title, "content_status": content}
    if title == "text_differs" or content == "text_differs":
        result["diff"] = list(unified_diff(
            [old["title"], *old["full_text"].splitlines()],
            [provision.title, *provision.full_text.splitlines()],
            fromfile="canonical", tofile="official",
            lineterm="",
        ))
    return result


def _encode(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def export_snapshot(source: Path, canonical: Path, output: Path) -> dict:
    """Verify and export both files to a directory that has not been used before."""
    if output.exists():
        raise FileExistsError(output)
    source_bytes = source.read_bytes()
    source_sha = sha256(source_bytes).hexdigest()
    _require(source_sha == OFFICIAL_SHA256, "Official HTML SHA-256 does not match the approved snapshot")
    fragment = decode_document(source_bytes.decode("utf-8"))
    provisions = parse_provisions(fragment, expected_count=ARTICLE_COUNT)
    _require(len({provision.chapter_title for provision in provisions}) == 27, "Expected 27 chapters")
    _require("có hiệu lực thi hành từ ngày 01 tháng 01 năm 2017" in provisions[-1].full_text, "Effective date missing")

    canonical_bytes = canonical.read_bytes()
    baseline = json.loads(canonical_bytes)
    civil = [law for law in baseline["documents"] if law["code"] == "BLDS2015"]
    _require(len(civil) == 1, "Expected one BLDS2015 document in the canonical baseline")
    civil = civil[0]
    _require(civil["official_number"] == OFFICIAL_NUMBER and civil["effective_from"] == "2017-01-01", "Wrong canonical BLDS version")
    baseline_articles = {article["article_number"]: article for article in civil["articles"]}
    _require(
        len(baseline_articles) == len(civil["articles"]) and set(baseline_articles) <= set(range(1, ARTICLE_COUNT + 1)),
        "Invalid or duplicate article number in canonical baseline",
    )
    compared = {
        str(number): _compare_article(article, provisions[number - 1])
        for number, article in sorted(baseline_articles.items())
    }
    runtime_661 = next((article for article in _collect_articles_from_canonical(canonical) if article["id"] == "BLDS2015_D661"), None)
    runtime_comparison = _compare_article(
        {"title": runtime_661["title"], "full_text": runtime_661["content"]}, provisions[660],
    ) if runtime_661 else None

    snapshot = _encode({
        "schema_version": baseline["schema_version"],
        "documents": [{**civil, "articles": [provision.canonical_row() for provision in provisions]}],
    })
    audit = {
        "official_number": OFFICIAL_NUMBER,
        "source_url": OFFICIAL_URL,
        "source_sha256": source_sha,
        "effective_from": "2017-01-01",
        "scope": "Toàn văn điện tử bản gốc và ngày hiệu lực ban đầu. Chưa kiểm sửa đổi hoặc hiệu lực theo thời điểm khác.",
        "statutes_sha256": sha256(snapshot).hexdigest(),
        "canonical_sha256_lf": sha256(canonical_bytes.replace(b"\r\n", b"\n")).hexdigest(),
        "articles": ARTICLE_COUNT,
        "chapters": 27,
        "paragraph_blocks": sum(len(provision.paragraphs) for provision in provisions),
        "numbered_clauses": sum(len(provision.clause_numbers) for provision in provisions),
        "lettered_points": sum(sum(map(len, provision.points_by_clause.values())) for provision in provisions),
        "source_layout": {
            "33": "Giữ đoạn tiếp nối không đánh số trong khoản 3.",
            "490": "Nhận diện khoản 1 theo số trong văn bản dù HTML gắn nhãn nội dung chung.",
            "493": "Giữ đoạn thân điều thiếu lớp HTML.",
            "538": "Giữ ngắt dòng gốc ở đoạn tiếp nối khoản 3.",
            "661": "VBPL gộp thân điều thành một đoạn. So riêng bản JSON và nội dung đã sửa lúc dựng DB.",
        },
        "provisions": {
            str(provision.number): {
                "heading_id": provision.heading_id,
                "paragraph_blocks": len(provision.paragraphs),
                "clause_numbers": provision.clause_numbers,
                "points_by_clause": provision.points_by_clause,
                "title_and_text_sha256": sha256(f"{provision.title}\n{provision.full_text}".encode("utf-8")).hexdigest(),
            }
            for provision in provisions
        },
        "canonical_comparison": {
            "compared_articles": len(compared),
            "title_status_counts": dict(Counter(article["title_status"] for article in compared.values())),
            "content_status_counts": dict(Counter(article["content_status"] for article in compared.values())),
            "articles": compared,
            "article_661_effective_builder_row": runtime_comparison,
        },
    }
    encoded_audit = _encode(audit)
    output.mkdir(exist_ok=False)
    with (output / "blds2015-statutes.json").open("xb") as target:
        target.write(snapshot)
    with (output / "blds2015-audit.json").open("xb") as target:
        target.write(encoded_audit)
    return audit


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-html", type=Path, required=True)
    parser.add_argument("--baseline-canonical", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    audit = export_snapshot(args.source_html, args.baseline_canonical, args.out_dir)
    print(f"BLDS {audit['articles']} articles | {audit['numbered_clauses']} clauses | {audit['lettered_points']} points")
    print(f"Snapshot SHA-256 {audit['statutes_sha256']}")


if __name__ == "__main__":
    main()
