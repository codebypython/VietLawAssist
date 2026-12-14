"""Date-bound official Constitution and administrative-violation articles for V3."""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import re

from research.v3.knowledge import special_laws
from research.v3.knowledge.legal import _tone_signature, normal, parse_structure
from research.v3.knowledge.official import decode_html, flatten_html

from .law_social import (
    CHECKED_THROUGH, SOURCES, _capture, _content_hash, _pages, _paragraph_body, _sha, _source,
)


HP = (1, 3, 4, 5, 6, 8, 12, 14, 15, 16, 19, 20, 21, 22, 24, 25, 27, 31, 32, 44, 65, 73,
      74, 86, 88, 94, 107, 113, 114, 119)
ADMIN = (3, 5, 6, 9, 10, 11, 21, 22, 23, 119)
SOURCE_KEYS = ("hp", "hp_moj", "hp_pdf", "hp_64", "hp_203",
               "admin", "admin_moj", "admin_67", "admin_88", "admin_90")
SCOPE = {"HP2013": HP, "XLVPHC2012": ADMIN}
REVIEWED_RECEIPT_SHA256 = "6e49ed87757cf54efa59015cb8344013fca4c296bd17f08c36cd7ce00141633d"
_XLV_START = "2013-07-01"
_XLV_67 = "2022-01-01"
_XLV_88 = "2025-07-01"
_XLV_120 = "2026-07-01"
_NOTE = "Kiểm quy định chuyển tiếp theo thời điểm vi phạm và hồ sơ cụ thể."

# Transcribed from printed page 2 of signed Law 67/2020/QH14 (Art. 1(4)).
_D6_2022_A1 = """a) Thời hiệu xử phạt vi phạm hành chính là 01 năm, trừ các trường hợp sau đây:
Vi phạm hành chính về kế toán; hóa đơn; phí, lệ phí; kinh doanh bảo hiểm; quản lý giá; chứng khoán; sở hữu trí tuệ; xây dựng; thủy sản; lâm nghiệp; điều tra, quy hoạch, thăm dò, khai thác, sử dụng nguồn tài nguyên nước; hoạt động dầu khí và hoạt động khoáng sản khác; bảo vệ môi trường; năng lượng nguyên tử; quản lý, phát triển nhà và công sở; đất đai; đê điều; báo chí; xuất bản; sản xuất, xuất khẩu, nhập khẩu, kinh doanh hàng hóa; sản xuất, buôn bán hàng cấm, hàng giả; quản lý lao động ngoài nước thì thời hiệu xử phạt vi phạm hành chính là 02 năm.
Vi phạm hành chính về thuế thì thời hiệu xử phạt vi phạm hành chính theo quy định của pháp luật về quản lý thuế;"""
_D6_2022_A2 = """a) Thời hiệu áp dụng biện pháp giáo dục tại xã, phường, thị trấn là 01 năm, kể từ ngày cá nhân thực hiện hành vi vi phạm quy định tại khoản 1 Điều 90; 06 tháng, kể từ ngày cá nhân thực hiện hành vi vi phạm quy định tại khoản 2 Điều 90; 06 tháng, kể từ ngày cá nhân thực hiện lần cuối một trong các hành vi vi phạm quy định tại các khoản 3, 4 và 6 Điều 90; 03 tháng, kể từ ngày cá nhân thực hiện lần cuối hành vi vi phạm quy định tại khoản 5 Điều 90 của Luật này;"""

# Physical page ranges in signed 90/VBHN-VPQH. Next article used as boundary.
_GAZETTE_PAGES = {
    3: (5, 6), 5: (6, 7), 6: (7, 9), 9: (9, 9), 10: (9, 10), 11: (10, 10),
    21: (16, 17), 22: (17, 17), 23: (17, 18), 119: (71, 71),
}
_FOOTNOTE_MARKERS = {
    3: (("d)7 Chỉ", "d) Chỉ"),),
    6: (("a)9 Thời", "a) Thời"), ("c)10 Trường", "c) Trường"),
        ("a)11 Thời", "a) Thời"), ("b)12 Thời", "b) Thời"),
        ("d)13 (được", "d) (được"), ("đ)14 Trong", "đ) Trong")),
    21: (("xử phạt25", "xử phạt"), ("3.26 Mỗi", "3. Mỗi")),
    23: (("thành phố27", "thành phố"), ("3.28 Căn", "3. Căn"),
         ("thành phố29", "thành phố"), ("4.30 Mức", "4. Mức")),
    119: (("bắt buộc218", "bắt buộc"),),
}

_AMENDMENT_MARKERS = {
    3: ((5, "khoản 2 Điều 1"), (5, "67/2020/QH14")),
    6: ((7, "điểm a khoản 4 Điều 1"), (7, "88/2025/QH15"), (8, "điểm b khoản 1 Điều 1"),
        (8, "khoản 1 Điều 54"), (8, "khoản 10 Điều 54")),
    21: ((16, "điểm c khoản 28 Điều 1"), (17, "khoản 8 Điều 1")),
    23: ((17, "điểm a khoản 29 Điều 1"), (18, "điểm a khoản 29 Điều 1"), (18, "khoản 9 Điều 1")),
    119: ((71, "đưa vào cơ sở cai nghiện bắt buộc"), (71, "khoản 8 Điều 54")),
}


def _replace_one(value: str, source: str, target: str) -> str:
    if value.count(source) != 1:
        raise ValueError(f"Unexpected text locator: {source}")
    return value.replace(source, target, 1)


def _row(law: str, number: int, title: str, body: str, start: str, end: str | None,
         instrument: str, key: str, method: str, locator: dict) -> dict:
    if not body.strip() or "CÔNG BÁO/" in body:
        raise ValueError(f"Empty or contaminated official article {law}:{number}")
    publication = SOURCES[key]
    return {
        "law": law, "article": number, "title": title, "content": body,
        "start": start, "end": end, "instrument": instrument, "method": method,
        "url": publication.url, "evidence_journal": "unified/legal-public/verified.json",
        "locator": {"publication_sha256": publication.sha256, **locator},
        "text_sha256": _content_hash(body), "applicability_note": _NOTE if law == "XLVPHC2012" else "",
    }


def _constitution(raw: dict[str, bytes]) -> list[dict]:
    fragment, docs = _capture(raw["hp"], "HP2013")
    moj = json.loads(raw["hp_moj"])["data"]
    if moj["effFrom"] != "2014-01-01T00:00:00" or moj["issueDate"] != "2013-11-28T00:00:00":
        raise ValueError("Unexpected effective date in Ministry of Justice record")
    amendment = flatten_html(special_laws.government_body(decode_html(raw["hp_203"])))
    affected = {int(number) for number in re.findall(
        r"(?:Sửa đổi, bổ sung|Sửa đổi)\s+(?:khoản\s+\d+\s+)?Điều\s+(\d+)", amendment
    )}
    if (affected != {9, 10, 84, 110, 111} or affected.intersection(HP)
            or "qua ngày 16 tháng 6 năm 2025" not in amendment
            or "có hiệu lực thi hành từ ngày được thông qua" not in amendment):
        raise ValueError("Unexpected constitutional amendment scope or date")
    rows = []
    for number in HP:
        doc = docs[number]
        body = _paragraph_body(fragment, number)
        ministry = _paragraph_body(moj["documentContent"]["content"], number)
        if not (normal(doc.text) == normal(body) and body == ministry):
            raise ValueError(f"VBPL and Ministry of Justice disagree about Article {number}")
        rows.append(_row(
            "HP2013", number, doc.heading.text, body, "2014-01-01", None, "Hiến pháp năm 2013", "hp",
            "vbpl_moj_constitution_amendment_scope_checked",
            {"article": number, "heading_id": doc.heading.id, "paragraph_ids": doc.paragraph_ids,
             "moj_sha256": SOURCES["hp_moj"].sha256, "signed_pdf_sha256": SOURCES["hp_pdf"].sha256,
             "effectivity": "64/2013/QH13, Điều 1",
             "effectivity_pdf_sha256": SOURCES["hp_64"].sha256,
             "reviewed_amendment": "203/2025/QH15, Điều 1, Điều 2",
             "reviewed_amendment_sha256": SOURCES["hp_203"].sha256,
             "amended_articles": sorted(affected)},
        ))
    return rows


def _main_lines(page: str) -> list[str]:
    body = []
    for line in page.splitlines():
        if re.fullmatch(r"\s*\d+\s*", line):
            break
        if line.strip() and not re.search(r"CÔNG BÁO/Số 222/Ngày 16-04-2026", line):
            body.append(line)
    return body


def _gazette_article(pages: list[str], number: int, official_title: str) -> tuple[str, str]:
    for physical_page, marker in _AMENDMENT_MARKERS.get(number, ()):
        if marker not in normal(pages[physical_page - 1]):
            raise ValueError(f"Gazette annotation omitted for Article {number}: {marker}")
    first, last = _GAZETTE_PAGES[number]
    excerpt = "\n".join(line for page in pages[first - 1:last] for line in _main_lines(page))
    article = re.search(
        rf"(?ms)^[ \t]+(Điều {number}\.[^\n]+)\n(.*?)(?=^[ \t]+Điều {number + 1}\.)", excerpt
    )
    if not article:
        raise ValueError(f"Gazette article {number} boundary is ambiguous")
    joined = article[1].strip() + "\n" + article[2]
    for source, target in _FOOTNOTE_MARKERS.get(number, ()):
        joined = _replace_one(joined, source, target)
    title, _, content = joined.partition("\n")
    if number != 21 and _tone_signature(title) != _tone_signature(official_title):
        raise ValueError(f"Unexpected Gazette title at article {number}")
    if number == 21 and title != "Điều 21. Nguyên tắc quy định các hình thức xử phạt":
        raise ValueError("Unexpected title for amended Article 21")
    paragraphs = []
    for line in content.splitlines():
        if line[:1].isspace() or not paragraphs:
            paragraphs.append(line.strip())
        else:
            paragraphs[-1] += " " + line.strip()
    return title, "\n".join(paragraphs)


def _point(body: str, clause: int, letter: str) -> str:
    matches = [body[span.start:span.end] for span in parse_structure(body)
               if span.kind == "point" and span.clause == str(clause) and span.point == letter]
    if len(matches) != 1:
        raise ValueError(f"Expected a single match for clause {clause} point {letter}")
    return matches[0]


def _admin(raw: dict[str, bytes], pages: list[str]) -> list[dict]:
    frag, docs = special_laws.capture(decode_html(raw["admin"]), "Luật 15/2012/QH13 của Quốc hội", 142)
    moj = json.loads(raw["admin_moj"])["data"]
    if moj["docNum"] != "15/2012/QH13" or moj["effFrom"] != "2013-07-01T00:00:00":
        raise ValueError("Unexpected administrative-law ministerial record")
    intro = normal(pages[0])
    for label in ("15/2012/QH13", "01 tháng 7 năm 2013", "67/2020/QH14", "01 tháng 01 năm 2022",
                  "88/2025/QH15", "01 tháng 7 năm 2025", "120/2025/QH15", "01 tháng 7 năm 2026"):
        if label not in intro:
            raise ValueError(f"Missing Gazette timeline: {label}")
    rows = []
    for number in ADMIN:
        doc = docs[number]
        title = doc.heading.text
        original = _paragraph_body(frag, number)
        if original != _paragraph_body(moj["documentContent"]["content"], number):
            raise ValueError(f"Different original administrative paragraphs at {number}")
        current_title, current = _gazette_article(pages, number, title)
        first, last = _GAZETTE_PAGES[number]
        locator = {"article": number, "heading_id": doc.heading.id, "gazette": "90/VBHN-VPQH",
                   "gazette_pdf_pages": [first, last], "gazette_print_pages": [first + 55, last + 55],
                   "gazette_sha256": SOURCES["admin_90"].sha256}
        mb = "15/2012/QH13"
        inst67 = mb + " + 67/2020/QH14"
        inst88 = inst67 + " + 88/2025/QH15"
        variants = []
        if number == 3:
            reverse = _replace_one(current,
                                   ", trừ trường hợp hành vi vi phạm hành chính nhiều lần được Chính phủ quy định là tình tiết tăng nặng;",
                                   ";")
            if _tone_signature(original) != _tone_signature(reverse):
                raise ValueError("Article 3 reversal does not reconstruct original")
            variants = [(title, current, _XLV_67, inst67, "67/2020/QH14, khoản 2 Điều 1")]
        elif number == 6:
            v88 = _replace_one(current, _point(current, 2, "a"), _D6_2022_A2)
            v88 = _replace_one(v88, "d) (được bãi bỏ)", _point(original, 2, "d"))
            v67 = _replace_one(v88, _point(v88, 1, "a"), _D6_2022_A1)
            v67 = _replace_one(v67, _point(v67, 1, "c"), _point(original, 1, "c"))
            reverse = v67
            for clause, letter in ((1, "a"), (2, "a"), (2, "b")):
                reverse = _replace_one(reverse, _point(reverse, clause, letter), _point(original, clause, letter))
            reverse = _replace_one(reverse, "\n" + _point(reverse, 2, "đ"), "")
            if _tone_signature(reverse) != _tone_signature(original):
                raise ValueError("Article 6 reversals do not reconstruct original")
            variants = [
                (title, v67, _XLV_67, inst67, "67/2020/QH14, khoản 4 Điều 1 (bản ký trang 2–3)"),
                (title, v88, _XLV_88, inst88, "88/2025/QH15, khoản 1 Điều 1"),
                (title, current, _XLV_120, inst88 + " + 120/2025/QH15", "120/2025/QH15, khoản 1 và 10 Điều 54"),
            ]
        elif number == 21:
            if _tone_signature(original.partition("\n3. ")[0]) != _tone_signature(current.partition("\n3. ")[0]):
                raise ValueError("Article 21 clauses 1–2 changed unexpectedly")
            variants = [
                (title, current, _XLV_67, inst67, "67/2020/QH14, khoản 8 Điều 1"),
                (current_title, current, _XLV_88, inst88, "88/2025/QH15, điểm c khoản 28 Điều 1"),
            ]
        elif number == 23:
            v67 = _replace_one(current, "nội thành của thành phố thì", "nội thành của thành phố trực thuộc trung ương thì")
            v67 = _replace_one(v67, "Hội đồng nhân dân thành phố có", "Hội đồng nhân dân thành phố trực thuộc trung ương có")
            if _tone_signature(v67.partition("\n3. ")[0]) != _tone_signature(original.partition("\n3. ")[0]):
                raise ValueError("Article 23 clauses 1–2 changed unexpectedly")
            variants = [
                (title, v67, _XLV_67, inst67, "67/2020/QH14, khoản 9 Điều 1"),
                (title, current, _XLV_88, inst88, "88/2025/QH15, điểm a khoản 29 Điều 1"),
            ]
        elif number == 119:
            reverse = _replace_one(current, "đưa đi cai nghiện bắt buộc", "đưa vào cơ sở cai nghiện bắt buộc")
            if _tone_signature(reverse) != _tone_signature(original):
                raise ValueError("Article 119 reversal does not reconstruct original")
            variants = [(title, current, _XLV_120, mb + " + 120/2025/QH15", "120/2025/QH15, khoản 8 Điều 54")]
        elif _tone_signature(original) != _tone_signature(current):
            raise ValueError(f"Administrative Article {number} differs from original")
        rows.append(_row(
            "XLVPHC2012", number, title, original, _XLV_START, variants[0][2] if variants else None,
            mb, "admin", "vbpl_moj_gazette_amendment_scope_checked", locator,
        ))
        for index, (heading, body, start, instrument, basis) in enumerate(variants):
            proof = {**locator, "variant_basis": basis}
            if number == 6 and start in (_XLV_67, _XLV_88):
                proof["law_67_pdf_sha256"] = SOURCES["admin_67"].sha256
                proof["law_67_pdf_pages"] = [2, 3]
            if start == _XLV_88:
                proof["law_88_pdf_sha256"] = SOURCES["admin_88"].sha256
            end = variants[index + 1][2] if index + 1 < len(variants) else None
            rows.append(_row(
                "XLVPHC2012", number, heading, body, start, end, instrument, "admin_90",
                "signed_gazette_text_and_amendment_annotations", proof,
            ))
    return rows


def _manifest() -> dict:
    return {key: {"url": SOURCES[key].url, "sha256": SOURCES[key].sha256} for key in SOURCE_KEYS}


def build_receipt(inputs: Path, pdftotext: str = "pdftotext") -> bytes:
    raw = {key: _source(inputs, key) for key in SOURCE_KEYS}
    pages = _pages(inputs, {"admin_90"}, pdftotext)["admin_90"]
    report = {"schema": 1, "checked_through": CHECKED_THROUGH, "sources": _manifest(),
              "editions": [*_constitution(raw), *_admin(raw, pages)]}
    receipt = (json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf8")
    if _sha(receipt) != REVIEWED_RECEIPT_SHA256:
        raise ValueError("Rebuilt receipt differs from reviewed value")
    return receipt


def load_editions(path: Path) -> dict[tuple[str, str], list[dict]]:
    receipt = path.read_bytes()
    if _sha(receipt) != REVIEWED_RECEIPT_SHA256:
        raise ValueError("Public law receipt sha256 differs from reviewed value")
    data = json.loads(receipt)
    if data["schema"] != 1 or data["checked_through"] != CHECKED_THROUGH or data["sources"] != _manifest():
        raise ValueError("Unrecognized public law receipt manifest")
    tables = {}
    for row in data["editions"]:
        known_source = any(
            source["url"] == row["url"] and source["sha256"] == row["locator"]["publication_sha256"]
            for source in data["sources"].values()
        )
        start, end = row["start"], row["end"]
        if not known_source or _content_hash(row["content"]) != row["text_sha256"]:
            raise ValueError("Public law edition lacks a verified text or official locator")
        start_day = date.fromisoformat(start)
        end_day = date.fromisoformat(end) if end else date.max
        if start_day > date.fromisoformat(CHECKED_THROUGH) or start_day >= end_day:
            raise ValueError("Invalid public law edition interval")
        parse_structure(row["content"])
        tables.setdefault((row["law"], str(row["article"])), []).append(row)
    if tables.keys() != {(law, str(number)) for law, articles in SCOPE.items() for number in articles}:
        raise ValueError("Public law receipt scope differs from reviewed scope")
    for editions in tables.values():
        if editions[-1]["end"] is not None or any(
            first["end"] != second["start"] for first, second in zip(editions, editions[1:])
        ):
            raise ValueError("Public law receipt contains gaps or overlaps")
    return tables


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pdftotext", default="pdftotext")
    args = parser.parse_args()
    receipt = build_receipt(args.inputs, args.pdftotext)
    with args.output.open("xb") as file:
        file.write(receipt)
    print(f"{args.output.name} sha256 {_sha(receipt)}")


if __name__ == "__main__":
    main()
