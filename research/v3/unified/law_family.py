"""Reproduce dated publication evidence for marriage, family and labor provisions."""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import asdict
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import re
import subprocess

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from research.v3.knowledge.legal import normal, parse_structure, _tone_signature
from research.v3.knowledge.official import decode_html
from research.v3.knowledge.special_laws import capture, DOCUMENTS
from research.v3.unified.law_social import (
    CHECKED_THROUGH,
    Publication,
    SOURCES as SOCIAL_PUBLICATIONS,
    _paragraph_body,
)


REVIEWED_RECEIPT_SHA256 = "a22930657ed268a8be6d7b0c17b8b13887713d2990b7dadf72067a671e9fec5d"
FAMILY_ARTICLES = (2, 5, 8, 9, 10, 11, 12, 17, 19, 33, 43, 51, 55, 56, 59, 65, 69, 70, 81)
LABOR_PAGES = {17: (8, 8), 36: (16, 17), 105: (42, 42), 143: (55, 56), 169: (64, 64), 188: (72, 74)}
FAMILY_GOV = "https://vanban.chinhphu.vn/?pageid=27160&docid=175351"
FAMILY_PDF = "https://datafiles.chinhphu.vn/cpp/files/vbpq/2014/08/52_honnhan_gd.signed.pdf"
FAMILY_MOJ = "https://vbpl-bientap-gateway.moj.gov.vn/api/qtdc/public/doc/36870"
FAMILY_PUBLICATIONS = {
    "family_vbpl": Publication(
        "family-html.src", DOCUMENTS["HNGD2014"].url,
        "4990f4484777752fe0af830faa5602b8689e421486d83f357f414c5a621b8ab3",
    ),
    "family_moj": Publication(
        "family-moj.src", FAMILY_MOJ,
        "1f41bc8347087ab6bc6087d2c205aeabfd64c4c234ceefed30290678ff0ce50f",
    ),
    "family_timeline": Publication(
        "family-gov.src", FAMILY_GOV,
        "d86dd594b18db41abad710cc4a4b6bc98b53894357cf4e34ef53242a34a1d17f",
    ),
    "family_signed": Publication(
        "family-full.pdf", FAMILY_PDF,
        "5c8b6404a81129b5f90b9ff2cfb96701a178a81aacb86c12e9126a3a3abc87c1",
    ),
}
LABOR_PUBLICATIONS = {key: SOCIAL_PUBLICATIONS[key] for key in ("labor", "labor_18", "labor_52")}
OCR_SHA256 = "508d97f77fc213866d28d564a59e782098ab2e90b9eea93b241c7ea2f64466d2"
SOURCE_KEYS = {
    "HNGD2014": {"articles": FAMILY_ARTICLES, "start": "2015-01-01", "source": "family_vbpl"},
    "BLLD2019": {"articles": tuple(LABOR_PAGES), "start": "2021-01-01", "source": "labor"},
}


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _check(path: Path, expected: str) -> bytes:
    raw = path.read_bytes()
    if _digest(raw) != expected:
        raise ValueError(f"Unexpected publication digest for {path.name}")
    return raw


def _manifest() -> dict:
    publications = FAMILY_PUBLICATIONS | LABOR_PUBLICATIONS
    return {
        "publications": {key: asdict(source) for key, source in publications.items()},
        "family_ocr": {
            "file": "family-scan-ocr.json", "sha256": OCR_SHA256,
            "tool": "pdftoppm -gray -r 145 and Tesseract vie --psm 6",
            "derived_from": FAMILY_PUBLICATIONS["family_signed"].sha256,
            "scope": "Locator corroboration only. Citation text comes from the Ministry of Justice.",
        },
    }


def _normalized_ocr(value: str) -> str:
    return normalize_for_search(value).replace(" ", "")


def _scan_locator(pages: list[str], article: int, body: str) -> dict:
    document = "\n\f\n".join(pages)

    def heading(number: int):
        return re.search(rf"(?im)^[ |:/\\-]*[đdð]iều[ \t]+{number}[.,:][ \t]+", document)

    begin, finish = heading(article), heading(article + 1)
    if not begin or not finish or begin.end() >= finish.start():
        raise ValueError(f"Cannot locate the scanned text of Article {article}")
    source = _normalized_ocr(body)
    ocr = _normalized_ocr(document[begin.end():finish.start()])
    matches = SequenceMatcher(None, source, ocr, autojunk=False).get_matching_blocks()
    score = sum(block.size for block in matches) / len(source)
    if score < 0.98:
        raise ValueError(f"Scan did not corroborate Article {article}: {score:.4f}")
    first = document.count("\f", 0, begin.start()) + 1
    last = document.count("\f", 0, finish.start()) + 1
    return {"first_page": first, "next_heading_page": last, "ocr_body_coverage": round(score, 4)}


def _record(code: str, number: int, title: str, content: str, locator: dict, note: str) -> dict:
    context = SOURCE_KEYS[code]
    publication = (FAMILY_PUBLICATIONS | LABOR_PUBLICATIONS)[context["source"]]
    end = "2027-03-01" if (code, number) == ("BLLD2019", 143) else None
    parse_structure(content)
    return {
        "law": code, "article": number, "title": title, "content": content,
        "start": context["start"], "end": end, "url": publication.url,
        "instrument": "52/2014/QH13" if code == "HNGD2014" else "45/2019/QH14",
        "method": "VBPL_MOJ_AND_SIGNED_SCAN" if code == "HNGD2014" else "VBPL_AND_SIGNED_GAZETTE",
        "evidence_journal": "unified/legal-family/verified.json",
        "locator": {"publication_sha256": publication.sha256, "article": number, **locator},
        "text_sha256": _digest(normal(content).encode("utf8")),
        "applicability_note": note,
    }


def _family_rows(raw: dict[str, bytes], pages: list[str]) -> list[dict]:
    info = json.loads(raw["family_moj"])["data"]
    if (
        info["docNum"] != "52/2014/QH13" or info["issueDate"] != "2014-06-19T00:00:00"
        or info["effFrom"] != "2015-01-01T00:00:00" or info.get("effTo")
        or info["effStatus"]["code"] != "CHL" or not info["hasOriginalPdf"]
    ):
        raise ValueError("Unexpected status or date in the Ministry of Justice record.")
    metadata = decode_html(raw["family_timeline"])
    if FAMILY_PDF not in metadata or not re.search(r"Ngày có hiệu lực</td>\s*<td>\s*01-01-2015", metadata):
        raise ValueError("Government publication does not confirm the signed attachment and date.")
    document = DOCUMENTS["HNGD2014"]
    fragment, articles = capture(decode_html(raw["family_vbpl"]), document.title, document.articles)
    ministry = info["documentContent"]["content"]
    effective = _paragraph_body(fragment, 132)
    if "từ ngày 01 tháng 01 năm 2015" not in effective or effective != _paragraph_body(ministry, 132):
        raise ValueError("Article 132 does not confirm the date.")
    timing = _scan_locator(pages, 132, effective)
    transition = _paragraph_body(fragment, 131)
    if transition != _paragraph_body(ministry, 131):
        raise ValueError("Transitional rule mismatches the official copies.")
    _scan_locator(pages, 131, transition)
    rows = []
    for number in FAMILY_ARTICLES:
        article = articles[number]
        body = _paragraph_body(fragment, number)
        if body != _paragraph_body(ministry, number) or normal(body) != normal(article.text):
            raise ValueError(f"Ministry and portal paragraph text disagree at Article {number}")
        rows.append(_record("HNGD2014", number, article.heading.text, body, {
            "heading_id": article.heading.id,
            "moj_url": FAMILY_MOJ, "moj_sha256": FAMILY_PUBLICATIONS["family_moj"].sha256,
            "signed_pdf_url": FAMILY_PDF, "signed_pdf_sha256": FAMILY_PUBLICATIONS["family_signed"].sha256,
            "signed_pdf": _scan_locator(pages, number, body),
            "effectivity": {"article": 132, "signed_pdf_page": timing["first_page"]},
            "transition_article": 131,
        }, "Đối chiếu Điều 131 khi quan hệ hôn nhân và gia đình được xác lập trước ngày 01/01/2015."))
    return rows


def _labor_gazette_body(text: str, number: int) -> str:
    text = re.sub(r"(?m)^.*CÔNG BÁO/Số 131/Ngày 28-02-2026.*$", "", text)
    block = re.search(
        rf"(?ms)^[ \t]*Điều {number}\..*?^[ \t]*(1\. .*?)(?=^[ \t]*(?:Điều {number + 1}\.|Chương [IVX]+))",
        text,
    )
    if not block:
        raise ValueError(f"Signed Gazette is missing boundaries for Article {number}")
    # Poppler renders a dash in the agency's name as an en dash.
    return block[1].replace("–", "-")


def _labor_rows(raw: dict[str, bytes], pages: list[str]) -> list[dict]:
    if not all(item in pages[0] for item in (
        "45/2019/QH14", "01 tháng 01 năm 2021", "71/2025/QH15", "113/2025/QH15", "124/2025/QH15",
    )):
        raise ValueError("Signed labor consolidation does not match the checked timeline.")
    _, future = capture(decode_html(raw["labor_52"]), "Luật 52/2026/QH16 của Quốc hội", 6)
    affected = {int(item) for item in re.findall(r"Điều (\d+)\b", future[1].text)}
    if affected & LABOR_PAGES.keys() != {143} or "từ ngày 01 tháng 3 năm 2027" not in future[6].text:
        raise ValueError("Unexpected future labor amendment scope or date.")
    if not re.search(r"Thay thế cụm từ .Bộ Lao động - Thương binh và Xã hội. bằng cụm từ .Bộ Nội vụ.[^.]+khoản 3 Điều 143", future[1].text):
        raise ValueError("Future replacement of the authority named by Article 143 is missing.")
    document = DOCUMENTS["BLLD2019"]
    fragment, articles = capture(decode_html(raw["labor"]), document.title, document.articles)
    rows = []
    for number, (first, last) in LABOR_PAGES.items():
        body = _paragraph_body(fragment, number)
        gazette_body = _labor_gazette_body("\n".join(pages[first - 1:last]), number)
        if _tone_signature(gazette_body) != _tone_signature(body) or normal(articles[number].text) != normal(body):
            raise ValueError(f"Signed Gazette text differs from VBPL at Article {number}")
        notes = {
            143: "Luật 52/2026/QH16 thay tên cơ quan tại khoản 3 từ ngày 01/03/2027.",
            169: "Đối chiếu lộ trình theo năm và điều kiện cụ thể khi xác định tuổi nghỉ hưu.",
        }
        rows.append(_record("BLLD2019", number, articles[number].heading.text, body, {
            "heading_id": articles[number].heading.id,
            "gazette": "18/VBHN-VPQH", "pdf_pages": [first, last],
            "gazette_url": LABOR_PUBLICATIONS["labor_18"].url,
            "gazette_sha256": LABOR_PUBLICATIONS["labor_18"].sha256,
            "future_review": "52/2026/QH16, Điều 1 và khoản 1 Điều 6",
        }, notes.get(number, "")))
    return rows


def build_receipt(input_dir: Path, labor_dir: Path, pdftotext: str = "pdftotext") -> bytes:
    family = {key: _check(input_dir / doc.filename, doc.sha256) for key, doc in FAMILY_PUBLICATIONS.items()}
    if not family["family_signed"].startswith(b"%PDF-"):
        raise ValueError("The signed family original is missing.")
    scanned = json.loads(_check(input_dir / "family-scan-ocr.json", OCR_SHA256))
    if not isinstance(scanned, list) or len(scanned) != 43 or not all(isinstance(page, str) for page in scanned):
        raise ValueError("Unexpected family scan OCR page inventory.")
    labor = {key: _check(labor_dir / doc.filename, doc.sha256) for key, doc in LABOR_PUBLICATIONS.items()}
    path = labor_dir / LABOR_PUBLICATIONS["labor_18"].filename
    pages = subprocess.run(
        [pdftotext, "-layout", "-enc", "UTF-8", str(path), "-"],
        check=True, capture_output=True, text=True, encoding="utf8", timeout=60,
    ).stdout.split("\f")
    rows = [*_family_rows(family, scanned), *_labor_rows(labor, pages)]
    content = {"schema": 1, "checked_through": CHECKED_THROUGH, "sources": _manifest(), "editions": rows}
    return (json.dumps(content, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf8")


def load_editions(path: Path) -> dict[tuple[str, str], list[dict]]:
    receipt = json.loads(_check(path, REVIEWED_RECEIPT_SHA256))
    if receipt["schema"] != 1 or receipt["checked_through"] != CHECKED_THROUGH or receipt["sources"] != _manifest():
        raise ValueError("Unexpected family and labor publication receipt.")
    editions: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in receipt["editions"]:
        law, article = row["law"], row["article"]
        expected = SOURCE_KEYS.get(law)
        end = "2027-03-01" if (law, article) == ("BLLD2019", 143) else None
        if expected is None or article not in expected["articles"] or row["start"] != expected["start"] or row["end"] != end:
            raise ValueError("Publication receipt contains a provision outside the verified intervals.")
        source = (FAMILY_PUBLICATIONS | LABOR_PUBLICATIONS)[expected["source"]]
        if (
            row["url"] != source.url or row["locator"]["publication_sha256"] != source.sha256
            or row["locator"]["article"] != article or row["text_sha256"] != _digest(normal(row["content"]).encode("utf8"))
        ):
            raise ValueError("Publication receipt links to an invalid article or digest.")
        editions[law, str(article)].append(row)
    expected_keys = {(law, str(number)) for law, scope in SOURCE_KEYS.items() for number in scope["articles"]}
    if editions.keys() != expected_keys or any(len(rows) != 1 for rows in editions.values()):
        raise ValueError("Reviewed family and labor article inventory differs from the receipt.")
    return dict(editions)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--labor-inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pdftotext", default="pdftotext")
    args = parser.parse_args()
    receipt = build_receipt(args.inputs, args.labor_inputs, args.pdftotext)
    digest = _digest(receipt)
    if digest != REVIEWED_RECEIPT_SHA256:
        raise ValueError(f"Rebuilt receipt differs from reviewed digest: {digest}")
    with args.output.open("xb") as handle:
        handle.write(receipt)
    print(digest)


if __name__ == "__main__":
    main()
