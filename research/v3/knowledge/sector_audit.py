"""Read public legal documents and retain only provision hashes and locators."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import subprocess
import re
from urllib.request import Request, build_opener

from .official import AuditError, MAX_BYTES, compare, decode_html, evidence_hash, nfc_spaces
from .recovery import publish
from .special_laws import GovernmentParser, NoRedirect, TITLE, load_seed


VBPL = "https://vbpl.vn/van-ban/chi-tiet/"
GOV = "https://vanban.chinhphu.vn/?pageid=27160&docid="
PDF = "https://datafiles.chinhphu.vn/cpp/files/vbpq/"
KEYS = {
    "BLTTHS2015": {417},
    "LDD2013": {202},
    "LDD2024": {12, 236},
    "PCTN2018": {2, 3, 7, 8},
    "TCTAND2024": {4},
}
# Cutoffs here describe review questions. They are not authority to infer a date
# interval for an individual proceeding.
LIMITS = {
    "BLTTHS2015": ["Kiểm thời điểm tố tụng, Nghị quyết 41/2017/QH14 và các sửa đổi sau bản gốc; không dùng ngày ghi tại bản gốc nếu có lùi hiệu lực."],
    "LDD2013": ["Bản 2013 dùng trong kiểm lịch sử. Xác định loại tranh chấp, ngày nhận hồ sơ, hòa giải hoặc thụ lý và điều khoản chuyển tiếp. Đối chiếu mốc 01/08/2024 và ngoại lệ theo Luật 43/2024/QH15."],
    "LDD2024": ["Luật 43/2024/QH15 sửa khoản 1 Điều 252, đưa mốc hiệu lực chung lên 01/08/2024. Kiểm các ngoại lệ, tình trạng hồ sơ và thẩm quyền tại ngày áp dụng."],
    "PCTN2018": ["Kiểm phạm vi chủ thể và khu vực nhà nước hoặc ngoài nhà nước. Luật 132/2025/QH15 có hiệu lực 01/07/2026 theo Cổng Văn bản Chính phủ. Bản PDF sửa đổi thiếu lớp văn bản có thể trích, cần rà ảnh để xác định phạm vi sửa đổi."],
    "TCTAND2024": ["Luật 81/2025/QH15 có hiệu lực 01/07/2025 theo Cổng Văn bản Chính phủ. PDF bản ký chỉ có lớp chữ ký, cần kiểm ảnh từng thay đổi cơ cấu trước khi dùng Điều 4 bản gốc."],
}
DOCUMENTS = {
    "BLTTHS2015": (
        VBPL + "bo-luat-to-tung-hinh-su-so-101-2015-qh13--96172?tab=content",
        "Bộ luật 101/2015/QH13 của Quốc hội",
    ),
    "LDD2013": (
        VBPL + "luat-dat-dai-so-45-2013-qh13--32833?tab=content",
        "Luật 45/2013/QH13 của Quốc hội",
    ),
}
PUBLIC_PDFS = {
    "LDD2024": {
        12: ("2024/9/31-2024-qh15_1.pdf", "2558044082ee768192a311aee548eb9fae4daada546013aa5181eb91c8842637", "211189"),
        236: ("2024/9/31-2024-qh15_3.pdf", "6f679f5043ac94fec88ec6f565131faf7aacc819290191069f80799b60d294d0", "211189"),
    },
    "PCTN2018": dict.fromkeys(
        (2, 3, 7, 8), ("2022/07/36-2018-qh14..pdf",
                       "f42ce1fced7172521d79a4df458968c48add6cb0bd86fc8800c9c037f9923cb8", "206104")),
    "TCTAND2024": {
        4: ("2024/9/34-2024-qh15.pdf", "93563b0c26b6f1d596b7f7a3c5d3a654796245d5abe1265920be52cd1ff6553e", "211192"),
    },
}
AMENDMENTS = {
    "BLTTHS2015": dict(number="41/2017/QH14", effective_from="2017-06-20", url=GOV+"190230",
                       pdf=PDF+"2017/07/41.signed.pdf",
                       sha256="c4e82d5cfc5bee5302dea386c4e8cd341c244d464f92a3e9a2d6ae080928cfa1",
                       review="Kiểm khoản 3 Điều 1 về mốc áp dụng Bộ luật Tố tụng hình sự 01/01/2018."),
    "LDD2024": dict(number="43/2024/QH15", effective_from="2024-08-01", url=GOV+"211201",
                  pdf=PDF+"2024/9/43-2024-qh15.pdf",
                  sha256="859d1f08a3a9fd5555ffc4396226cb2c86a4c48c6f577331cdd476071d2e00f4",
                  review="Kiểm khoản 2 Điều 1 sửa khoản 1 Điều 252 tại trang 2 PDF, gồm ngoại lệ."),
    "PCTN2018": dict(number="132/2025/QH15", effective_from="2026-07-01", url=GOV+"216513",
                    pdf=PDF+"2026/01/luat132-2025.pdf",
                    sha256="d2dfb0f90eeaa9fb7c459069d3b633cedc0a11c3e8f3723e0fa311709d001cc4",
                    review="Bản scan, cần đọc ảnh và đối chiếu điều sửa trước khi dùng bản gốc."),
    "TCTAND2024": dict(number="81/2025/QH15", effective_from="2025-07-01", url=GOV+"214577",
                      pdf=PDF+"2025/7/81qh.signed.pdf",
                      sha256="8dde2d587feabb8ec6431f1399c18c1671c6bd88cd15ebdfa885d8e0a60a087a",
                      review="Bản scan, cần xác nhận điều sửa và chuyển tiếp cơ cấu tòa."),
}
ARTICLE_HEAD = re.compile(r"^Điều\s+([1-9][0-9]*)(?:[.:]\s+\S.*)?$")
STOP_HEAD = re.compile(r"^(?:Chương|Phần|Mục|Tiểu mục)\b", re.I)
RATIFIED = re.compile(
    r"^(?:Bộ luật|Luật|Nghị quyết) này (?:đã )?được Quốc hội\b", re.I
)


@dataclass(frozen=True)
class Provision:
    heading: str
    text: str
    index: int
    element_id: str | None
    clause_ids: tuple


def article_id(value):
    if type(value) not in (int, str) or not re.fullmatch(r"[1-9][0-9]*", str(value)):
        raise AuditError("invalid article identifier")
    return int(value)


class Parser(GovernmentParser):
    """Track explicit emphasis independently of interspersed inline links."""

    def __init__(self):
        super().__init__()
        self.emphasis = set()

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag in {"b", "strong"} and self.attrs is not None:
            self.emphasis.add(len(self.paragraphs) + 1)


def extract(fragment, number, requested, *, identity_confirmed=False):
    parser = Parser()
    parser.feed(fragment)
    parser.close()
    parser.finish()
    if not identity_confirmed:
        identification = " ".join(p.text for p in parser.paragraphs[:30])
        if not re.search(r"(?<![\w/])" + re.escape(number) + r"(?![\w/])", identification):
            raise AuditError("wrong official document identity")

    groups = {}
    active = None
    for index, para in enumerate(parser.paragraphs, 1):
        heading = ARTICLE_HEAD.fullmatch(para.text)
        structured = (index in parser.emphasis
                      or bool(para.classes & {"prov-article", "h2", "h3", "h4", "h5"}))
        if heading and structured:
            active = int(heading[1])
            if active in groups:
                raise AuditError("duplicate official article")
            groups[active] = (para, index, [])
        elif RATIFIED.match(para.text):
            break
        elif structured and STOP_HEAD.match(para.text):
            active = None
        elif active is not None and para.text:
            groups[active][2].append(para)

    if not all(key in groups and groups[key][2] for key in requested):
        raise AuditError("missing or empty official body")
    return {
        key: Provision(heading.text, " ".join(p.text for p in body), index, heading.id,
                       tuple(p.id for p in body))
        for key in requested for heading, index, body in (groups[key],)
    }


def compare_provision(provision, seed_text):
    audit = compare(provision.text, seed_text)
    return {
        "comparison": audit["comparison"], "seed_sha256": audit["sha256"],
        "official_sha256": evidence_hash(provision.text),
        "location": {
            "heading_index": provision.index,
            "heading_id": provision.element_id,
            "paragraph_ids": provision.clause_ids,
        },
    }


def capture_vbpl(page, title, number, requested):
    match = TITLE.search(page)
    if not match or nfc_spaces(unescape(match[1])) != title + " | CSDL quốc gia về pháp luật":
        raise AuditError("wrong official document identity")
    chunks = []
    decoder = json.JSONDecoder()
    for part in page.split("self.__next_f.push(")[1:]:
        try:
            fields, _ = decoder.raw_decode(part)
        except json.JSONDecodeError:
            continue
        if isinstance(fields, list) and len(fields) > 1 and isinstance(fields[1], str):
            chunks.append(fields[1])
    candidates = []
    for fragment in chunks:
        if all(re.search(r"Điều\s+" + str(n) + r"(?![0-9])", fragment) for n in requested):
            try:
                articles = extract(fragment, number, requested, identity_confirmed=True)
            except AuditError:
                continue
            candidates.append((fragment, articles))
    if len(candidates) != 1:
        raise AuditError("missing or ambiguous article fragment")
    return candidates[0]


def download(url):
    with build_opener(NoRedirect).open(
        Request(url, headers={"User-Agent": "Mozilla/5.0"}),
        timeout=16,
    ) as response:
        if response.geturl() != url or response.status != 200:
            raise AuditError("unexpected official response")
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise AuditError("oversize document")
    return decode_html(raw), sha256(raw).hexdigest()


PDF_HEADING = re.compile(r"^\s*Điều\s+([1-9][0-9]*)\.\s+\S")
PDF_SECTION = re.compile(
    r"^(?:Chương\s+[IVXLCDM]+\b|Mục\s+\d+\b|Phần\s+[IVXLCDM]+\b|Tiểu mục\s+\d+\b)"
)


def extract_pdf(text, number, requested, *, unnumbered=False):
    if number not in text[:3000]:
        raise AuditError("wrong PDF document identity")
    pages = text.split("\f")
    lines = [(page, index, line.strip()) for page, value in enumerate(pages, 1)
             for index, line in enumerate(value.splitlines(), 1)]
    matching = [offset for offset, (_, _, line) in enumerate(lines)
                if (m := PDF_HEADING.match(line)) and int(m[1]) == requested]
    if len(matching) != 1:
        raise AuditError("missing or ambiguous PDF heading")
    start = matching[0]
    result = []
    begun = unnumbered
    for page, index, line in lines[start + 1:]:
        if PDF_HEADING.match(line) or PDF_SECTION.match(line) or RATIFIED.match(line):
            break
        if not line or re.fullmatch(r"[0-9]+", line) or re.fullmatch(
                r"(?:CÔNG BÁO|SỐ\s+\d+)\b.*", line.upper()):
            continue
        # A long heading sometimes wraps before its first numbered paragraph.
        # Strict refusal protects unnumbered or mixed layouts.
        if not begun:
            if not re.match(r"^1\.\s+", line):
                continue
            begun = True
        result.append((page, index, line))
    if not result:
        raise AuditError("missing numbered PDF body")
    return Provision(lines[start][2], " ".join(line for _, _, line in result), lines[start][1],
                     None, ()), {"page": lines[start][0], "body_lines": [[pg, i] for pg, i, _ in result]}


def audit_pdf(number, requested, seed, config):
    relative, pin, docid = config
    url = PDF + relative
    with build_opener(NoRedirect).open(Request(url, headers={"User-Agent": "Mozilla/5.0"}),
                                       timeout=16) as response:
        if response.geturl() != url or response.status != 200:
            raise AuditError("unexpected PDF response")
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or not raw.startswith(b"%PDF-") or sha256(raw).hexdigest() != pin:
        raise AuditError("PDF fingerprint changed")
    poppler = subprocess.run(["pdftotext", "-enc", "UTF-8", "-", "-"], input=raw,
                             capture_output=True, check=True, timeout=20)
    body = poppler.stdout.decode("utf-8").replace("\u00ad", "")
    result, locator = extract_pdf(body, number, requested,
                                  unnumbered=(number, requested) == ("31/2024/QH15", 12))
    fields = compare_provision(result, seed)
    fields["location"].update(locator)
    return dict(fields, url=url, record_url=GOV+docid, pdf_sha256=pin,
                document_bytes=len(raw))


def audit_document(document):
    code, number = document["code"], document["official_number"]
    required = KEYS[code]
    items = {article_id(r["article_number"]): r for r in document["articles"]}
    if set(items) != required:
        raise AuditError("seed key inventory")
    common = dict(code=code, number=number, limitations=LIMITS[code],
                  amendments=AMENDMENTS.get(code if code != "LDD2013" else "LDD2024"),
                  status="PENDING_REVIEW", human_reviewed=False)
    if code in PUBLIC_PDFS:
        rows = []
        for n in sorted(required):
            config = PUBLIC_PDFS[code][n]
            try:
                found = audit_pdf(number, n, items[n]["full_text"], config)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                found = dict(url=PDF+config[0], location=None, official_sha256=None,
                             comparison="NO_PIN", reason_code=type(exc).__name__+": "+str(exc)[:130])
            rows.append(dict(common, article=str(n), **found))
        return rows
    url, title = DOCUMENTS.get(code, (None, None))
    if url:
        try:
            page, page_sha = download(url)
            fragment, articles = capture_vbpl(page, title, number, required)
        except (OSError, ValueError) as exc:
            failure = type(exc).__name__ + ": " + str(exc)[:150]
        else:
            return [dict(common, article=str(n), url=url, page_sha256=page_sha,
                         fragment_sha256=evidence_hash(fragment),
                         **compare_provision(articles[n], items[n]["full_text"]))
                    for n in sorted(required)]
    else:
        failure = "OFFICIAL_FULLTEXT_NOT_PINNED"
    return [dict(common, article=str(n), url=url, comparison="NO_PIN", official_sha256=None,
                 location=None, reason_code=failure)
            for n in sorted(required)]


def main():
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--write", metavar="BASENAME", choices=("audit", "audit-retry", "audit-final", "audit-rerun"))
    args = ap.parse_args()
    base = Path.home() / ".codex/vietlaw-v3"
    seeds = [doc for doc in load_seed(base) if doc["code"] in KEYS]
    if len(seeds) != len(KEYS):
        raise AuditError("seed document inventory")
    with ThreadPoolExecutor(max_workers=5) as pool:
        rows = [item for group in pool.map(audit_document, seeds) for item in group]
    if len(rows) != 9:
        raise AuditError("sector key inventory")
    payload = dict(owner="03", task="K06", status="PENDING_REVIEW",
                   checked_utc=datetime.now(timezone.utc).isoformat(),
                   rows=rows)
    if args.write:
        publish(base / "03-knowledge/evidence/sector-002" / (args.write + ".json"), payload)
    print(json.dumps({"rows": len(rows), "matched": sum(r["comparison"] != "NO_PIN" for r in rows),
                      "outcomes": [(r["code"], r["article"], r["comparison"]) for r in rows]}))


if __name__ == "__main__":
    main()
