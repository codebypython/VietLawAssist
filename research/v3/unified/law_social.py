"""Replay official publication checks for labor, constitutional and administrative articles."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from research.v3.knowledge.legal import normal, parse_structure, _tone_signature
from research.v3.knowledge.official import ParagraphParser, RATIFICATION, SUBDIVISIONS, decode_html, flatten_html
from research.v3.knowledge import special_laws


CHECKED_THROUGH = "2026-12-14"
REVIEWED_RECEIPT_SHA256 = "747e58d31b9875bbe2e9ebbd3d7745902f514cdf14c99066c0e3bfeb38ea2879"
PORTAL = "https://vbpl.vn/van-ban/chi-tiet/"
MOJ = "https://vbpl-bientap-gateway.moj.gov.vn/api/qtdc/public/doc/"
GOV_PDF = "https://datafiles.chinhphu.vn/cpp/files/vbpq/"
GAZETTE = "https://congbaocdn.chinhphu.vn/180507251028987904/"
HP_AMENDMENT = special_laws.HP_AMENDMENT


@dataclass(frozen=True)
class Publication:
    filename: str
    url: str
    sha256: str


SOURCES = {
    "labor": Publication("labor-html.src", PORTAL + "bo-luat-lao-dong-so-45-2019-qh14--139264",
                         "eceef3073837162df25c42e69a99f135ce9688746a1ab48629c3e45dda1b599b"),
    "labor_18": Publication("labor-consolidated.pdf", GAZETTE + "2026/3/5/468971-1772684381_v1_1772690833_signed.pdf",
                            "9f0ead44c45112ca46882b01036179c23772d1494f7af32024c07f2366a62d27"),
    "labor_52": Publication("labor-future.src", PORTAL + "b92f8500-f53f-11f1-8820-8728f93350ef",
                            "c87d359584011d5c8e5fbdfa7243967833d77d69ef7b23dffd3c55b45e78dd48"),
    "hp": Publication("constitution-html.src", PORTAL + "hien-phap-nam-2013--32801",
                      "6de4491c8ea4f8237c6102180e3c0866da51e112f79e653ce497eeb7f6f6a70c"),
    "hp_moj": Publication("constitution-moj.src", MOJ + "32801",
                          "e1d6b4e79ce60b168efa67c52506d0f29820c8278c7995ffb45b1ab869378617"),
    "hp_pdf": Publication("constitution.pdf", GOV_PDF + "2013/12/hp.pdf",
                          "4036ec0b5843fbdd0596b75b6d6c99efa5e1b8c5936c27b9c829396a024767bb"),
    "hp_64": Publication("hp-basis.pdf", GOV_PDF + "2013/12/64nq.pdf",
                         "4e7beaf948febc95424f94e80488dbdd33199a401822fcb465c4d117846a1e61"),
    "hp_203": Publication("constitution-amendment.src", HP_AMENDMENT,
                          "ea252583a1a1b34d8bf8b2b4a335a3cbaec2e203c860892c326bda9510dc8375"),
    "admin": Publication("vbpl-xlv.src", PORTAL + "luat-xu-ly-vi-pham-hanh-chinh-so-15-2012-qh13--27621",
                         "232178d428bb802a85214092417c4e506900e9195403c31b4e56bb8841514c93"),
    "admin_moj": Publication("admin-moj.src", MOJ + "27621",
                             "9953e448cec07c3333cdc6c81450c177985f30eb82610ffcb8317aec4878ddf5"),
    "admin_67": Publication("admin-67.pdf", GOV_PDF + "2021/02/67.signed.pdf",
                            "f8d06eeab469fd8a11f162cb8ed139db859029e44c02bf1d760fd38132b0c715"),
    "admin_88": Publication("admin-88.pdf", GOV_PDF + "2025/7/88-2025-qh15.pdf",
                            "5b26f69c2adc8bf5891392a2d613d82edd92c27195bf1b738e12f52becd0e156"),
    "admin_90": Publication("admin-90.pdf", GAZETTE + "2026/4/16/469265-1776333430_v1_1776333912_signed.pdf",
                            "a8e88f9227afa7be35680f142926f32924978df2a1ee5a6b0742761fc20ea641"),
}
# One pair of physical page locators per selected article in 18/VBHN-VPQH.
LABOR_PAGES = {
    13: (7, 7), 20: (9, 10), 25: (11, 11), 26: (11, 12), 30: (13, 13),
    35: (15, 16), 122: (48, 49), 125: (49, 50), 127: (50, 50), 198: (78, 78), 204: (80, 80),
}
HP_PAGES = {2: (1, 2), 69: (14,), 102: (26,)}
ADMIN_TITLE = "Điều 2. Giải thích từ ngữ"
SOURCE_SCOPE = {
    "BLLD2019": set(LABOR_PAGES),
    "HP2013": set(HP_PAGES),
    "XLVPHC2012": {2},
}


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _content_hash(text: str) -> str:
    return _sha(normal(text).encode("utf8"))


def _source(root: Path, key: str) -> bytes:
    entry = SOURCES[key]
    data = (root / entry.filename).read_bytes()
    if _sha(data) != entry.sha256:
        raise ValueError(f"{entry.filename}: sha256 differs from reviewed publication")
    return data


def _pages(root: Path, names: set[str], executable: str) -> dict[str, list[str]]:
    return {
        key: subprocess.run(
            [executable, "-layout", "-enc", "UTF-8", str(root / SOURCES[key].filename), "-"],
            check=True, capture_output=True, text=True, encoding="utf8", timeout=60,
        ).stdout.split("\f")
        for key in sorted(names)
    }


def _paragraph_body(article_html: str, number: int) -> str:
    parser = ParagraphParser()
    parser.feed(article_html)
    parser.close()
    start = False
    body = []
    for p in parser.paragraphs:
        if "prov-article" in p.classes:
            if start:
                break
            start = bool(re.match(rf"^Điều {number}(?:[.: ]|$)", p.text))
        elif start and p.text:
            if p.classes & SUBDIVISIONS or p.text.startswith(RATIFICATION + special_laws.HIEN_PHAP_RATIFICATION):
                break
            if re.match(r"^(?:CHƯƠNG|Chương|Mục|Phần)\s+(?:[IVXLCDM]+|\d+)(?:\s|$)", p.text):
                break
            body.append(p.text)
    if not body:
        raise ValueError(f"Missing article body {number}")
    return "\n".join(body)


def _capture(raw: bytes, code: str):
    doc = special_laws.DOCUMENTS[code]
    return special_laws.capture(decode_html(raw), doc.title, doc.articles)


def _row(code, number, title, body, start, end, instrument, source, method, locator, note="") -> dict:
    return {
        "law": code, "article": number, "title": title, "content": body.strip(),
        "start": start, "end": end, "instrument": instrument, "method": method,
        "url": SOURCES[source].url, "evidence_journal": "unified/legal-social/verified.json",
        "locator": {"publication_sha256": SOURCES[source].sha256, **locator},
        "text_sha256": _content_hash(body), "applicability_note": note,
    }


def _labor(initial: dict[str, bytes], pages: list[str]) -> list[dict]:
    fragment, originals = _capture(initial["labor"], "BLLD2019")
    _, law52 = special_laws.capture(decode_html(initial["labor_52"]), "Luật 52/2026/QH16 của Quốc hội", 6)
    affected = {int(n) for n in re.findall(r"Điều (\d+)\b", law52[1].text)}
    if not all(i in pages[0] for i in ("45/2019/QH14", "01 tháng 01 năm 2021", "124/2025/QH15")):
        raise ValueError("Labor Gazette has no publication timeline")
    if "từ ngày 01 tháng 3 năm 2027" not in law52[6].text or affected & LABOR_PAGES.keys():
        raise ValueError("Reviewed labor article has a forthcoming direct amendment")
    rows = []
    for number, (first, last) in LABOR_PAGES.items():
        doc = originals[number]
        page_text = "\n".join(pages[first - 1:last])
        # The Gazette prints the applicable sections without editorial footnotes
        # inside any selected article. Locate its full span between heading lines.
        page_text = re.sub(r"(?m)^.*CÔNG BÁO/Số 131/Ngày 28-02-2026.*$", "", page_text)
        boundary = re.search(
            rf"(?ms)^[ \t]*Điều {number}\.[^\n]*\n(.*?)(?=^[ \t]*Điều {number + 1}\.)",
            page_text,
        )
        if not boundary or _tone_signature(boundary[1]) != _tone_signature(doc.text):
            raise ValueError(f"Labor Gazette and VBPL disagree at article {number}")
        body = _paragraph_body(fragment, number)
        if normal(body) != normal(doc.text):
            raise ValueError(f"Labor figure has inconsistent paragraph boundaries at article {number}")
        rows.append(_row(
            "BLLD2019", number, doc.heading.text, body, "2021-01-01", None, "45/2019/QH14",
            "labor", "vbpl_gazette_exact_text",
            {"article": number, "heading_id": doc.heading.id, "gazette": "18/VBHN-VPQH",
             "pdf_pages": [first, last], "gazette_sha256": SOURCES["labor_18"].sha256,
             "future_review": "52/2026/QH16, Điều 1 và khoản 1 Điều 6"},
        ))
    return rows


def _constitution(initial: dict[str, bytes]) -> list[dict]:
    fragment, articles = _capture(initial["hp"], "HP2013")
    moj = json.loads(initial["hp_moj"])["data"]
    if moj["effFrom"] != "2014-01-01T00:00:00" or moj["issueDate"] != "2013-11-28T00:00:00":
        raise ValueError("Unexpected Constitution effective date")
    amendment = special_laws.government_body(decode_html(initial["hp_203"]))
    scope = {int(n) for n in re.findall(
        r"(?:Sửa đổi, bổ sung|Sửa đổi)\s+(?:khoản\s+\d+\s+)?Điều\s+(\d+)", flatten_html(amendment)
    )}
    if scope != {9, 10, 84, 110, 111}:
        raise ValueError("Unexpected Constitution amendment scope")
    rows = []
    for number, pages in HP_PAGES.items():
        article = articles[number]
        body = _paragraph_body(fragment, number)
        if normal(article.text) != normal(body) or normal(body) != normal(_paragraph_body(moj["documentContent"]["content"], number)):
            raise ValueError(f"Constitution sources disagree at article {number}")
        rows.append(_row(
            "HP2013", number, article.heading.text, body, "2014-01-01", None, "Hiến pháp năm 2013",
            "hp", "vbpl_constitution_scope_checked",
            {"article": number, "heading_id": article.heading.id, "signed_pdf_pages": list(pages),
             "signed_pdf_sha256": SOURCES["hp_pdf"].sha256, "effectivity": "64/2013/QH13, Điều 1",
             "checked_amendment": "203/2025/QH15, Điều 1", "amended_articles": sorted(scope)},
        ))
    return rows


def _admin_current(pages: list[str]) -> str:
    intro = normal(pages[0])
    if not all(s in intro for s in ("15/2012/QH13", "01 tháng 7 năm 2013", "120/2025/QH15", "01 tháng 7 năm 2026")):
        raise ValueError("Unexpected 90/VBHN-VPQH effectivity")
    first = pages[2].split(ADMIN_TITLE, 1)[1].split("“Căn cứ Hiến pháp", 1)[0]
    if "5.5 Tái phạm" not in first or any(s not in pages[2] for s in (
        "điểm a khoản 28 Điều 1", "khoản 8 Điều 54", "a khoản 72 Điều 1", "khoản 1 Điều 1",
    )):
        raise ValueError("Unexpected administrative Gazette amendment footnotes")
    middle = pages[3].split("\n", 1)[1]
    final = pages[4].split("\n", 1)[1].split("Điều 3. Nguyên tắc xử lý vi phạm hành chính", 1)[0]
    if "16.6 (được bãi bỏ)" not in final or "khoản 10 Điều 54" not in pages[4]:
        raise ValueError("Missing 2026 repeal basis for Article 2 clause 16")
    # Superscript footnotes in Poppler's layout extraction are attached to words
    # and clause numerals. Replace only the six anchored, checked print markers.
    raw = normal(" ".join((
        first.replace("đặc khu2;", "đặc khu;").replace("bắt buộc3.", "bắt buộc.")
        .replace("cộng đồng4", "cộng đồng").replace("5.5 Tái phạm", "5. Tái phạm"),
        middle, final.replace("16.6 (được bãi bỏ)", "16. (được bãi bỏ)"),
    )))
    # The Gazette's numbered definitions are contiguous and every numeral is
    # unique in this article. Restore their boundaries after joining PDF pages.
    return re.sub(r" (?=(?:[1-9]|1[0-7])\. )", "\n", raw)


def _admin(initial: dict[str, bytes], pages: list[str]) -> list[dict]:
    _, docs = special_laws.capture(decode_html(initial["admin"]), "Luật 15/2012/QH13 của Quốc hội", 142)
    moj = json.loads(initial["admin_moj"])["data"]
    original = _paragraph_body(moj["documentContent"]["content"], 2)
    if moj["docNum"] != "15/2012/QH13" or moj["effFrom"] != "2013-07-01T00:00:00" or normal(docs[2].text) != normal(original):
        raise ValueError("Original administrative article or effective date disagrees")
    current = _admin_current(pages)
    expected = [str(number) for number in range(1, 18)]
    if any([span.clause for span in parse_structure(body) if span.kind == "clause"] != expected
           for body in (current, original)) or "CÔNG BÁO" in current:
        raise ValueError("Administrative article has incomplete or contaminated clauses")
    original_16 = re.search(r"(?m)^16\. Người nghiện ma túy[^\n]+", original)[0]
    pre_2026 = current.replace("đưa đi cai nghiện bắt buộc", "đưa vào cơ sở cai nghiện bắt buộc").replace(
        "16. (được bãi bỏ)", original_16)
    pre_2025 = pre_2026.replace("xã, phường, đặc khu", "xã, phường, thị trấn")
    original_5 = re.search(r"(?m)^5\. Tái phạm[^\n]+", original)[0]
    rebuilt_original = re.sub(r"(?m)^5\. Tái phạm[^\n]+", original_5, pre_2025)
    rebuilt_original = rebuilt_original.replace(", biện pháp giáo dục dựa vào cộng đồng", "")
    if _tone_signature(rebuilt_original) != _tone_signature(original):
        raise ValueError("Checked amendment reversals do not reproduce the original")
    descriptions = (
        (original, "2013-07-01", "2022-01-01", "15/2012/QH13", "admin", "bản gốc"),
        (pre_2025, "2022-01-01", "2025-07-01", "15/2012/QH13 + 67/2020/QH14", "admin_90",
         "67/2020/QH14, khoản 1 và điểm a khoản 72 Điều 1"),
        (pre_2026, "2025-07-01", "2026-07-01", "15/2012/QH13 + 67/2020/QH14 + 88/2025/QH15", "admin_90",
         "88/2025/QH15, điểm a khoản 28 Điều 1"),
        (current, "2026-07-01", None, "15/2012/QH13 + 67/2020/QH14 + 88/2025/QH15 + 120/2025/QH15",
         "admin_90", "120/2025/QH15, khoản 8 và khoản 10 Điều 54"),
    )
    return [_row(
        "XLVPHC2012", 2, ADMIN_TITLE, body, start, end, instrument, key,
        "vbpl_signed_gazette_dated", {"article": 2, "gazette": "90/VBHN-VPQH",
        "gazette_pdf_pages": [3, 4, 5], "gazette_print_pages": [58, 59, 60], "variant_basis": basis,
        "transitional_scope": "Kiểm quy định chuyển tiếp theo hồ sơ và thời điểm vi phạm."},
    ) for body, start, end, instrument, key, basis in descriptions]


def build_receipt(input_dir: Path, executable: str = "pdftotext") -> bytes:
    raw = {key: _source(input_dir, key) for key in SOURCES}
    pages = _pages(input_dir, {"labor_18", "admin_90"}, executable)
    rows = [*_labor(raw, pages["labor_18"]), *_constitution(raw), *_admin(raw, pages["admin_90"])]
    payload = {"schema": 1, "checked_through": CHECKED_THROUGH, "sources": _source_manifest(), "editions": rows}
    receipt = (json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf8")
    if _sha(receipt) != REVIEWED_RECEIPT_SHA256:
        raise ValueError("Rebuilt publication receipt differs from reviewed sha256")
    return receipt


def _source_manifest() -> dict:
    return {name: {"url": entry.url, "sha256": entry.sha256} for name, entry in SOURCES.items()}


def load_social_editions(path: Path) -> dict[tuple[str, str], list[dict]]:
    receipt = path.read_bytes()
    if _sha(receipt) != REVIEWED_RECEIPT_SHA256:
        raise ValueError("Publication receipt sha256 was not reviewed")
    data = json.loads(receipt)
    if data["schema"] != 1 or data["checked_through"] != CHECKED_THROUGH or data["sources"] != _source_manifest():
        raise ValueError("Unrecognized publication manifest")
    editions: dict[tuple[str, str], list[dict]] = {}
    for row in data["editions"]:
        if row["article"] not in SOURCE_SCOPE.get(row["law"], set()):
            raise ValueError("Unexpected article in the reviewed scope")
        start = date.fromisoformat(row["start"])
        end = date.fromisoformat(row["end"]) if row["end"] else date.max
        if start >= end or start > date.fromisoformat(CHECKED_THROUGH):
            raise ValueError("Unexpected historical date interval")
        if row["text_sha256"] != _content_hash(row["content"]):
            raise ValueError("Article sha256 does not match reviewed text")
        if not any(entry.url == row["url"] and entry.sha256 == row["locator"]["publication_sha256"] for entry in SOURCES.values()):
            raise ValueError("Citation locator does not match a pinned official source")
        editions.setdefault((row["law"], str(row["article"])), []).append(row)
    expected_keys = {(code, str(number)) for code, numbers in SOURCE_SCOPE.items() for number in numbers}
    if expected_keys != editions.keys():
        raise ValueError("Reviewed article keys are incomplete")
    for items in editions.values():
        for before, after in zip(items, items[1:]):
            if not before["end"] or before["end"] != after["start"]:
                raise ValueError("Reviewed article editions overlap or leave a gap")
    return editions


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True, help="Folder of pinned downloaded publication bytes")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pdftotext", default="pdftotext")
    args = parser.parse_args()
    receipt = build_receipt(args.inputs, args.pdftotext)
    with args.output.open("xb") as handle:
        handle.write(receipt)
    print(f"{args.output.name} sha256 {_sha(receipt)}")


if __name__ == "__main__":
    main()
