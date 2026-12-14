"""Replay public sector, road traffic, anticorruption, and land statute receipts.

The Ministry's structured official text supplies paragraph breaks. The signed
or Gazette PDFs are independently pinned where available. Law 132/2025 is
reconstructed directly from its signed PDF, since the Ministry record's
structured HTML contains the text of Law 136/2025.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata

from research.v3.knowledge.legal import normal, parse_structure
from research.v3.knowledge.official import ParagraphParser
from research.v3.knowledge.decrees import PINS as GAZETTE_PINS

CHECKED_THROUGH = "2026-12-14"
RECEIPT_SHA256 = "d2fc2e530d90cdfabefe8e77485f7ce4b8f55d0930ab05b60bd51d4f4e829db0"
MOJ = "https://vbpl-bientap-gateway.moj.gov.vn/api/qtdc/public/doc/"
GOV = "https://datafiles.chinhphu.vn/cpp/files/vbpq/"
SCOPE = {
    "ND1442021": {5, 7, 15, 21, 54},
    "ND2822025": {5, 7},
    "ND1682024": {7},
    "TTATGTDB2024": {9, 33},
    "PCTN2018": {2, 3, 7, 8},
    "LDD2013": {202},
    "LDD2024": {12, 236},
}


@dataclass(frozen=True)
class Source:
    url: str
    filename: str
    sha256: str
    document: str = ""
    document_id: str = ""


def _moj(stem: str, document: str, identifier: str, digest: str, filename: str | None = None) -> Source:
    return Source(MOJ + identifier, filename or f"{stem}-moj.json", digest, document, identifier)


SOURCES = {
    "nd144": _moj("nd144", "144/2021/NĐ-CP", "152994", "142422c6f832771c0de00ab7972758aef008443c5ed208c315b862b4e007c1a2"),
    "nd282": _moj("nd282", "282/2025/NĐ-CP", "185254", "e763126b0faf28275ab3165b7021ab6d2638869680d6779ddf5a1fafdbd37d6b"),
    "nd168": _moj("nd168", "168/2024/NĐ-CP", "173920", "9abd923cf69b04e2c705334da25f9ff52cdf9f01570baf910e8e89504236b979"),
    "traffic": _moj("luat36", "36/2024/QH15", "170620", "69560602884b38d5e270c93a47b66610b5452c36282d48847c21333be3eec0f2"),
    "pctn": _moj("pctn", "36/2018/QH14", "137284", "33280dad6548e183fb11b3f693076039a4b1cf6d5a52c85b5553154606e02c64"),
    "enterprise": _moj("pctn59", "59/2020/QH14", "142881", "4f632e68b1490012f9dfe8a2002eee6b2514d3e947e267ee394b53dec4558212"),
    "old_land": _moj("old_land", "45/2013/QH13", "32833", "38f473b97ffe0b0d17e0269968dcc174e4cfcfd4ddc24865b64e3f8a3ee6eda9", "moj-2013.src"),
    "land": _moj("ldd31", "31/2024/QH15", "177815", "c137cb4262c78704a77bd5f3ad97216c3c2312ad9ebc5fd5b4743ed5fd8cab4b"),
    "nd151": _moj("ldd151", "151/2025/NĐ-CP", "178259", "e3ff6d0573e14a0b235226972d6d315bdfddaa93f511263f4a796026ac6cb394"),
    "nd49": _moj("nd49", "49/2026/NĐ-CP", "187157", "eea6746a46d70f822c9abe7c9af0e2af55907a54afd8d22a0b32fb25299de0ac"),
    "nd106": _moj("nd106", "106/2025/NĐ-CP", "177735", "e6f0f1944b8ce1af946e699a85dec3508f43c6a52b6669cc505800b45225dd6a"),
    "nd238": _moj("nd238", "238/2026/NĐ-CP", "f4b0c320-79e6-11f1-8c8a-3587e086d762", "7d5e6ebcc8a6400d833c6271cd5380ac7c6c4339782fa9b8deac2d319ca623df"),
    "nd347": _moj("nd347", "347/2026/NĐ-CP", "e31a9340-c912-11f1-8fd7-57e5e0f2ef73", "e76e08666db5ce1a71d3a76eb265083a00a063c999d8217f3c7b636d099c1d4c"),
    "nd59": _moj("nd59", "59/2026/NĐ-CP", "187063", "9b32176b0ceed77dd4079221da61446e51d85c280a953c3ea55b9490a0cadf6b"),
    "pctn132_signed": Source(GOV + "2026/01/luat132-2025.pdf", "PCTN2018-amend.pdf", "d2dfb0f90eeaa9fb7c459069d3b633cedc0a11c3e8f3723e0fa311709d001cc4"),
    "pctn_signed": Source(GOV + "2022/07/36-2018-qh14..pdf", "PCTN2018-2.pdf", "f42ce1fced7172521d79a4df458968c48add6cb0bd86fc8800c9c037f9923cb8"),
    "land_first_signed": Source(GOV + "2024/9/31-2024-qh15_1.pdf", "LDD2024-12.pdf", "2558044082ee768192a311aee548eb9fae4daada546013aa5181eb91c8842637"),
    "land_last_signed": Source(GOV + "2024/9/31-2024-qh15_3.pdf", "LDD2024-236.pdf", "6f679f5043ac94fec88ec6f565131faf7aacc819290191069f80799b60d294d0"),
    "land43_signed": Source("https://datafiles.chinhphu.vn/cpp/files/vbpq/2024/9/43-2024-qh15.pdf", "LDD2024-amend.pdf", "859d1f08a3a9fd5555ffc4396226cb2c86a4c48c6f577331cdd476071d2e00f4"),
    **{f"{key}_pdf": Source(url, f"{key}-signed.pdf", digest) for key, (url, digest) in GAZETTE_PINS.items()},
}

# All listed ranges are PDF page numbers starting from page one, rather than
# the running page number printed in the Gazette.
PAGES = {
    "nd144": ("144_pdf", {5: (6, 6), 7: (7, 12), 15: (30, 32), 21: (40, 40), 54: (68, 68)}),
    "nd282": ("282_pdf", {5: (5, 5), 7: (6, 6)}),
    "nd168": ("168_pdf", {7: (18, 25)}),
    "traffic": ("36a_pdf", {9: (7, 10), 11: (10, 13)}),
    "pctn": ("pctn_signed", {2: (1, 2), 3: (2, 3), 7: (4, 5), 8: (5, 5)}),
    "land": ("land_first_signed", {12: (12, 12)}),
}
EXTRA_PAGES = {
    ("traffic", 33): ("36b_pdf", (6, 7)),
    ("land", 236): ("land_last_signed", (46, 48)),
}

_END = re.compile(r"^(?:Điều \d+[a-z]?\.|Chương [IVXLCDM]+\b|(?:Tiểu mục|Mục) \d+\b)", re.I)


def _hash(data: bytes) -> str:
    return sha256(data).hexdigest()


def _source_manifest() -> dict:
    return {key: {"url": s.url, "sha256": s.sha256} for key, s in SOURCES.items()}


def _pinned_sources(directory: Path) -> dict[str, bytes]:
    result = {}
    for key, source in SOURCES.items():
        data = (directory / source.filename).read_bytes()
        if _hash(data) != source.sha256:
            raise ValueError(f"Official input digest mismatch: {key}")
        if not source.document and not data.startswith(b"%PDF"):
            raise ValueError(f"Expected PDF: {key}")
        result[key] = data
    return result


def _paragraphs(key: str, raw: bytes) -> list[str]:
    source = SOURCES[key]
    detail = json.loads(raw)["data"]
    if detail["id"] != source.document_id or detail["docNum"] != source.document:
        raise ValueError(f"Incorrect legal instrument: {key}")
    parser = ParagraphParser()
    parser.feed(detail["documentContent"]["content"])
    parser.close()
    lines = [unicodedata.normalize("NFC", p.text.strip()) for p in parser.paragraphs if p.text.strip()]
    if not lines:
        raise ValueError(f"Official publication has no paragraphs: {key}")
    return lines


def _article(lines: list[str], number: int) -> tuple[str, str, dict]:
    prefix = f"Điều {number}. "
    start, = [idx for idx, line in enumerate(lines) if line.startswith(prefix)]
    end = next(idx for idx in range(start + 1, len(lines)) if _END.match(lines[idx]))
    content = "\n".join(lines[start:end])
    parse_structure(content)
    return lines[start][len(prefix):], content, {"paragraph_start": start + 1, "paragraph_end": end}


def _replace_once(body: str, before: str, after: str) -> str:
    if body.count(before) != 1:
        raise ValueError("Expected a single matching amendment anchor")
    return body.replace(before, after)


def _mentions(lines: list[str], *phrases: str) -> None:
    text = " ".join(lines).casefold()
    if any(phrase.casefold() not in text for phrase in phrases):
        raise ValueError(f"Official basis text did not match {phrases!r}")


# The amendment PDF is an image scan. Text below was transcribed against its
# signed pages 1–2, preserving explicit point and clause boundaries.
_PCTN_9 = (
    "9. Cơ quan, tổ chức, đơn vị khu vực nhà nước (sau đây gọi là cơ quan, tổ chức, đơn vị) "
    "bao gồm cơ quan nhà nước, tổ chức chính trị, tổ chức chính trị - xã hội, đơn vị vũ trang "
    "nhân dân, đơn vị sự nghiệp công lập, doanh nghiệp nhà nước và tổ chức, đơn vị khác do Nhà nước "
    "thành lập, đầu tư cơ sở vật chất, cấp toàn bộ hoặc một phần kinh phí hoạt động."
)
_PCTN_2 = (
    "2. Thực hiện các hành vi sau đây đối với người phản ánh, tố cáo, báo cáo về hành vi tham nhũng:\n"
    "a) Đe dọa, dùng bạo lực, gây áp lực, vu khống, cô lập, xúc phạm hoặc xâm phạm quyền, lợi ích hợp pháp "
    "của người phản ánh, tố cáo, báo cáo về hành vi tham nhũng;\n"
    "b) Xâm phạm bất hợp pháp nhà ở, chỗ ở, chiếm giữ, hủy hoại tài sản, xúc phạm nhân phẩm, danh dự hoặc "
    "có hành vi ảnh hưởng đến sức khỏe, an toàn cá nhân của người phản ánh, tố cáo, báo cáo về hành vi tham nhũng;\n"
    "c) Trả thù hoặc thuê, nhờ, xúi giục người khác uy hiếp tinh thần, trả thù người phản ánh, tố cáo, báo cáo "
    "về hành vi tham nhũng;\n"
    "d) Thực hiện không đúng quy định, phân biệt đối xử, đề ra tiêu chí, điều kiện, nhận xét, đánh giá mang tính "
    "áp đặt gây bất lợi trong công tác cán bộ, khen thưởng, kỷ luật đối với người phản ánh, tố cáo, báo cáo về "
    "hành vi tham nhũng; luân chuyển, điều động, biệt phái người phản ánh, tố cáo, báo cáo về hành vi tham nhũng "
    "khi đang giải quyết vụ việc;\n"
    "đ) Gây khó khăn, cản trở khi thực hiện chế độ, chính sách của Đảng, Nhà nước, giải quyết các thủ tục hành chính, "
    "các dịch vụ công theo quy định của pháp luật, các hoạt động sản xuất, kinh doanh, nghề nghiệp, việc làm, lao động, "
    "học tập hoặc thực thi nhiệm vụ của người phản ánh, tố cáo, báo cáo về hành vi tham nhũng."
)
_PCTN_3A = (
    "3a. Ngăn chặn, hủy bỏ thông tin, tài liệu, chứng cứ về phản ánh, tố cáo, báo cáo về hành vi tham nhũng; "
    "che giấu, không báo cáo, trì hoãn hoặc xử lý, xác minh đề nghị, yêu cầu được bảo vệ không đúng quy định; "
    "tiết lộ các thông tin cần được giữ bí mật trong quá trình bảo vệ; không kịp thời chỉ đạo, tháo gỡ khó khăn, "
    "vướng mắc của tổ chức, cá nhân trong thực hiện nhiệm vụ bảo vệ; không thay đổi người thực hiện nhiệm vụ bảo vệ "
    "khi có căn cứ xác định người đó thiếu trách nhiệm, không khách quan trong thực hiện nhiệm vụ."
)
_LAND_236_NOTE = (
    "Đây là nguyên văn Điều 236. Từ 01/07/2025, điểm g khoản 2 Điều 5 Nghị định "
    "151/2025/NĐ-CP chuyển thẩm quyền nêu tại điểm a khoản 3 và khoản 4 Điều 236 "
    "sang Chủ tịch UBND cấp xã trong phạm vi quy định. Điểm đ2 khoản 3 Điều 16 "
    "Nghị định 49/2026/NĐ-CP giữ điểm g khoản 2 Điều 5. Cần đối chiếu quy định chuyển tiếp "
    "và văn bản áp dụng tại ngày giải quyết."
)


def _signed_source(key: str, number: int) -> tuple[str, tuple[int, int]] | None:
    extra = EXTRA_PAGES.get((key, number))
    if extra:
        return extra
    if key in PAGES:
        pdf, pages = PAGES[key]
        if number in pages:
            return pdf, pages[number]
    return None


def _locator(key: str, paragraphs: dict, signed: tuple[str, tuple[int, int]] | None, corroboration: list[str]) -> dict:
    primary = SOURCES[key]
    location = {"publication_sha256": primary.sha256, **paragraphs}
    if signed:
        pdf, (first, last) = signed
        location["signed_or_gazette"] = {
            "url": SOURCES[pdf].url, "sha256": SOURCES[pdf].sha256, "pdf_pages": [first, last],
        }
    if corroboration:
        location["basis"] = [{"url": SOURCES[k].url, "sha256": SOURCES[k].sha256} for k in corroboration]
    return location


def _row(
    law: str, number: int, docs: dict[str, list[str]], key: str, start: str, end: str | None = None,
    *, body: str | None = None, instrument: str | None = None, amendment: tuple[int, int] | None = None,
    corroboration: tuple[str, ...] = (), note: str = "",
) -> dict:
    title, original, paragraphs = _article(docs[key], number)
    signed = _signed_source(key, number)
    primary = "pctn132_signed" if amendment else key
    location = _locator(primary, paragraphs if not amendment else {
        "amendment_pdf_pages": list(amendment),
        "original_url": SOURCES[key].url,
        "original_sha256": SOURCES[key].sha256,
        "original_paragraphs": paragraphs,
    }, signed, list(corroboration))
    content = body if body is not None else original
    return {
        "law": law, "article": number, "title": title, "content": content,
        "start": start, "end": end, "instrument": instrument or SOURCES[key].document,
        "method": "OFFICIAL_SIGNED_AMENDMENT" if amendment else "OFFICIAL_STRUCTURED_PUBLICATION",
        "url": SOURCES[primary].url, "locator": location,
        "evidence_journal": "unified/legal-special/verified-v4.json",
        "text_sha256": _hash(normal(content).encode("utf8")),
        "raw_text_sha256": _hash(content.encode("utf8")), "applicability_note": note,
    }


def _validate_basis(docs: dict[str, list[str]]) -> None:
    _mentions(docs["nd144"], "ngày 01 tháng 01 năm 2022")
    _mentions(docs["nd282"], "ngày 15 tháng 12 năm 2025", "Nghị định này thay thế Nghị định số 144/2021/NĐ-CP")
    _mentions(docs["nd106"], "Bãi bỏ mục 3 của Chương II Nghị định số 144/2021/NĐ-CP")
    _mentions(docs["nd168"], "ngày 01 tháng 01 năm 2025")
    _mentions(docs["nd238"], "điểm e khoản 1 Điều 7", "điểm b khoản 6 Điều 7", "ngày 15 tháng 8 năm 2026")
    _mentions(docs["traffic"], "ngày 01 tháng 01 năm 2025")
    _mentions(docs["pctn"], "ngày 01 tháng 7 năm 2019")
    _mentions(docs["enterprise"], "ngày 01 tháng 01 năm 2021", "các điều 3, 20, 30, 34, 39 và 61")
    _mentions(docs["old_land"], "ngày 01 tháng 7 năm 2014")
    _, land236, _ = _article(docs["land"], 236)
    if "Chủ tịch Ủy ban nhân dân cấp huyện giải quyết" not in land236:
        raise ValueError("Unexpected original land dispute jurisdiction")
    _mentions(docs["nd151"], "điểm a khoản 3 Điều 236", "ngày 01 tháng 7 năm 2025")
    _mentions(docs["nd49"], "Điều 5, trừ các điểm i khoản 1, điểm g khoản 2 và điểm d khoản 5")


def _check_edition_keys(rows: list[dict]) -> dict[tuple[str, str], list[dict]]:
    grouped: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        law, number = row["law"], row["article"]
        if number not in SCOPE.get(law, set()):
            raise ValueError(f"Unexpected article in reviewed scope: {law}:{number}")
        if not row["content"].startswith(f"Điều {number}. {row['title']}"):
            raise ValueError("Article title and text do not agree")
        if (_hash(normal(row["content"]).encode("utf8")) != row["text_sha256"]
                or _hash(row["content"].encode("utf8")) != row["raw_text_sha256"]):
            raise ValueError("Reviewed text changed")
        if not any(
            row["url"] == source.url and row["locator"]["publication_sha256"] == source.sha256
            for source in SOURCES.values()
        ):
            raise ValueError("Reviewed locator is not pinned")
        parse_structure(row["content"])
        start = date.fromisoformat(row["start"])
        end = date.fromisoformat(row["end"]) if row["end"] else date.max
        if not start < end or start > date.fromisoformat(CHECKED_THROUGH):
            raise ValueError("Invalid edition interval")
        prior = grouped.setdefault((law, str(number)), [])
        if prior and prior[-1]["end"] != row["start"]:
            raise ValueError("Edition intervals overlap or have a gap")
        prior.append(row)
    if set(grouped) != {(law, str(n)) for law, numbers in SCOPE.items() for n in numbers}:
        raise ValueError("Reviewed scope is incomplete")
    return grouped


def _traffic_penalty_editions(docs: dict[str, list[str]]) -> list[dict]:
    _, body, _ = _article(docs["nd168"], 7)
    _, amendment, _ = _article(docs["nd238"], 19)
    paragraphs = amendment.splitlines()
    replacements = (
        (1, "e", 'chỉ được phép chuyển sang một làn đường liền kề',
         " hoặc chuyển làn đường không bảo đảm khoảng cách an toàn với xe phía trước, xe phía sau, xe hai bên",
         "điểm e khoản 1 Điều 7"),
        (6, "b", "đối với loại phương tiện đang điều khiển",
         " hoặc có quy định cấm của cấp có thẩm quyền đối với loại phương tiện đang điều khiển",
         "điểm b khoản 6 Điều 7"),
    )
    body_lines = body.splitlines()
    for clause, point, anchor, addition, target in replacements:
        if not any(anchor in line and addition.strip() in line and target in line for line in paragraphs):
            raise ValueError(f"Amending instruction missing: {target}")
        first = next(i for i, line in enumerate(body_lines) if line.startswith(f"{clause}. "))
        last = next(i for i in range(first + 1, len(body_lines)) if re.match(r"^\d+\. ", body_lines[i]))
        at, = [i for i in range(first + 1, last) if body_lines[i].startswith(f"{point}) ")]
        body_lines[at] = _replace_once(body_lines[at], anchor, anchor + addition)
    return [
        _row("ND1682024", 7, docs, "nd168", "2025-01-01", "2026-08-15", corroboration=("nd238",)),
        _row("ND1682024", 7, docs, "nd168", "2026-08-15", body="\n".join(body_lines),
             instrument="168/2024/NĐ-CP, khoản 2 và 3 Điều 19 Nghị định 238/2026/NĐ-CP",
             corroboration=("nd238",),
             note="Vi phạm xảy ra và kết thúc trước 15/08/2026 phải đối chiếu Điều 21 Nghị định 238/2026/NĐ-CP."),
    ]


def build_receipt(directory: Path) -> dict:
    raws = _pinned_sources(directory)
    docs = {key: _paragraphs(key, raw) for key, raw in raws.items() if SOURCES[key].document}
    _validate_basis(docs)
    rows = [
        *(_row("ND1442021", n, docs, "nd144", "2022-01-01", "2025-12-15", corroboration=("282_pdf", "nd106"),
               note="Xem điều khoản chuyển tiếp tại Điều 70 Nghị định 282/2025/NĐ-CP.")
          for n in sorted(SCOPE["ND1442021"])),
        *(_row("ND2822025", n, docs, "nd282", "2025-12-15", corroboration=("nd347", "nd59"))
          for n in sorted(SCOPE["ND2822025"])),
        *_traffic_penalty_editions(docs),
        *(_row("TTATGTDB2024", n, docs, "traffic", "2025-01-01")
          for n in sorted(SCOPE["TTATGTDB2024"])),
        _row("PCTN2018", 2, docs, "pctn", "2019-07-01"),
    ]
    _, original3, _ = _article(docs["pctn"], 3)
    enterprise_version = _replace_once(original3, "doanh nghiệp nhà nước", "doanh nghiệp do Nhà nước nắm giữ 100% vốn điều lệ")
    current3, count = re.subn(r"(?m)^9\. [^\n]+$", _PCTN_9, original3)
    if count != 1:
        raise ValueError("Expected exactly one Article 3 clause 9")
    rows.extend([
        _row("PCTN2018", 3, docs, "pctn", "2019-07-01", "2021-01-01"),
        _row("PCTN2018", 3, docs, "pctn", "2021-01-01", "2026-07-01", body=enterprise_version,
             instrument="36/2018/QH14, khoản 3 Điều 217 Luật 59/2020/QH14", corroboration=("enterprise",)),
        _row("PCTN2018", 3, docs, "pctn", "2026-07-01", body=current3, amendment=(1, 1),
             instrument="36/2018/QH14, khoản 1 Điều 1 Luật 132/2025/QH15"),
    ])
    _, original7, _ = _article(docs["pctn"], 7)
    current7 = _replace_once(original7, "Ủy ban Tư pháp", "Ủy ban Pháp luật và Tư pháp")
    _, original8, _ = _article(docs["pctn"], 8)
    current8, count = re.subn(r"(?m)^2\. [^\n]+$", _PCTN_2, original8)
    if count != 1:
        raise ValueError("Expected exactly one Article 8 clause 2")
    current8 = _replace_once(current8, "\n4. Bao che", f"\n{_PCTN_3A}\n4. Bao che")
    rows.extend([
        _row("PCTN2018", 7, docs, "pctn", "2019-07-01", "2026-07-01"),
        _row("PCTN2018", 7, docs, "pctn", "2026-07-01", body=current7, amendment=(7, 7),
             instrument="36/2018/QH14, điểm a khoản 22 Điều 1 Luật 132/2025/QH15"),
        _row("PCTN2018", 8, docs, "pctn", "2019-07-01", "2026-07-01"),
        _row("PCTN2018", 8, docs, "pctn", "2026-07-01", body=current8, amendment=(1, 2),
             instrument="36/2018/QH14, khoản 2 Điều 1 Luật 132/2025/QH15"),
        _row("LDD2013", 202, docs, "old_land", "2014-07-01", "2024-08-01", corroboration=("land_last_signed", "land43_signed"),
             note="Đối chiếu Điều 252 Luật 31/2024/QH15 đã sửa đổi và các điều khoản chuyển tiếp."),
        _row("LDD2024", 12, docs, "land", "2024-08-01", corroboration=("land43_signed",)),
        _row("LDD2024", 236, docs, "land", "2024-08-01", "2025-07-01", corroboration=("land43_signed",)),
        _row("LDD2024", 236, docs, "land", "2025-07-01", corroboration=("nd151", "nd49"), note=_LAND_236_NOTE),
    ])
    _check_edition_keys(rows)
    return {
        "schema": 1, "checked_through": CHECKED_THROUGH, "sources": _source_manifest(), "editions": rows,
        "source_review": {
            "historical_only": ["ND1442021:5", "ND1442021:7", "ND1442021:15", "ND1442021:21",
                                "ND1442021:54", "LDD2013:202"],
            "source_conflicts": [
                "MOJ id 187888 reports 132/2025/QH15 with HTML text of 136/2025/QH15. Signed PDF used.",
                "MOJ 45/2013/QH13 general expiry conflicts with signed 43/2024/QH15. Signed amendment governs this Article 202 interval.",
            ],
        },
    }


def load_editions(path: Path) -> dict[tuple[str, str], list[dict]]:
    raw = path.read_bytes()
    if _hash(raw) != RECEIPT_SHA256:
        raise ValueError("Special statute receipt digest is not approved")
    data = json.loads(raw)
    if data["schema"] != 1 or data["checked_through"] != CHECKED_THROUGH or data["sources"] != _source_manifest():
        raise ValueError("Unknown special statute receipt")
    return _check_edition_keys(data["editions"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    receipt = build_receipt(arguments.sources)
    raw = (json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf8")
    with arguments.output.open("xb") as target:
        target.write(raw)
    print(f"{len(receipt['editions'])} editions | SHA256 {_hash(raw)}")


if __name__ == "__main__":
    main()
