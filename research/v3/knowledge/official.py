"""Recheck pinned public-law evidence in memory and emit metadata only."""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass
import gzip
import io
import os
from hashlib import sha256
from html import unescape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import unicodedata
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .recovery import checked_path, digest, load_json, no_links, publish, verify_plan


BLDS_HTML = "https://vbpl.vn/van-ban/chi-tiet/bo-luat-dan-su-so-91-2015-qh13--95942"
BLDS_GOV = "https://vanban.chinhphu.vn/?pageid=27160&docid=183188"
BLDS_FRAGMENT_SHA = "f78e913a3a636842bd9581036764fbbb52e2903e55eae84e8a12d2904caa4efb"
BLDS_LOGICAL_SHA = "9688a574506b8637dd85eff3e39b9d25345be506f20790ffde6dec135ed3f131"
PDFS = {
    "91/2015/QH13": ("2016/01/91.signed.pdf", "d2f9e486faa8aa205dff952c813251acb82475a614b388d2a52449a05dd37205"),
    "135/VBHN-VPQH": ("2025/9/135-vbhn-vpqh.pdf", "ce7f1dc86e2f40c102f26e5d6980519d51842f864070a979939e182125400155"),
    "12/2017/QH14": ("2017/07/12.signed.pdf", "c46d7309658740541c1de33771ab12c19a6a0254eebd18e788ab89b0f2e17c97"),
    "41/2017/QH14": ("2017/07/41.signed.pdf", "c4e82d5cfc5bee5302dea386c4e8cd341c244d464f92a3e9a2d6ae080928cfa1"),
    "86/2025/QH15": ("2025/7/86-2025-qh15.pdf", "582de567b20a1855dd5db4ecf59994504520f8d242f27d47905056c27146c53c"),
    "59/2024/QH15": ("2025/01/luat59_tiep.pdf", "9db62d53abc5196f5e4562adaa87cdef68650cb5b7d48658e62c835f6001915f"),
}
LAW86_HTML = "https://xaydungchinhsach.chinhphu.vn/toan-van-luat-so-86-2025-qh15-sua-doi-bo-sung-mot-so-dieu-cua-bo-luat-hinh-su-119250723084702787.htm"
PDF_BASE = "https://datafiles.chinhphu.vn/cpp/files/vbpq/"
PUBLIC_URLS = {BLDS_HTML, BLDS_GOV, LAW86_HTML,
               *(PDF_BASE + suffix for suffix, _ in PDFS.values())}
HEADING = re.compile(r"^Điều (\d+)\.\s+\S")
SUBDIVISIONS = {"prov-part", "prov-chapter", "prov-section", "prov-subsection"}
RATIFICATION = ("Bộ luật này được Quốc hội", "Bộ luật này đã được Quốc hội",
                "Luật này được Quốc hội", "Luật này đã được Quốc hội")
ARTICLE_9_12_REFERENCE = {
    9: "3c5aa07ba65771bed07ce77479f9d5730bf7654e4f6a518e53d1e7c96379223d",
    12: "120a2682ea11af494b5893d8083b764bf30d4a74864eab5fcbd65e5271a07b5e",
}
MAX_BYTES = 16 * 1024 * 1024


class AuditError(ValueError):
    """The input does not establish the expected evidence."""


class OfficialRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        if newurl not in PUBLIC_URLS:
            raise AuditError("unlisted redirect")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def fetch(url):
    if url not in PUBLIC_URLS:
        raise AuditError("unlisted destination")
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html,application/pdf"})
    with build_opener(OfficialRedirect).open(request, timeout=25) as response:
        if response.geturl() not in PUBLIC_URLS or response.status != 200:
            raise AuditError("unexpected response")
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise AuditError("response exceeds limit")
    return raw


def nfc_spaces(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def evidence_hash(text):
    return sha256(text.encode("utf-8")).hexdigest()


@dataclass
class Paragraph:
    id: str | None
    classes: set[str]
    text: str


@dataclass
class Article:
    heading: Paragraph
    text: str
    paragraph_ids: list[str | None]
    page: int | None = None


class ParagraphParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.attrs = None
        self.buffer = []
        self.paragraphs = []

    def handle_starttag(self, tag, attrs):
        if tag == "p":
            self.finish()
            self.attrs = dict(attrs)
        if tag == "br" and self.attrs is not None:
            self.buffer.append(" ")

    def handle_endtag(self, tag):
        if tag == "p":
            self.finish()

    def handle_data(self, data):
        if self.attrs is not None:
            self.buffer.append(data)

    def finish(self):
        if self.attrs is not None:
            self.paragraphs.append(Paragraph(self.attrs.get("id"),
                                             set(self.attrs.get("class", "").split()),
                                             nfc_spaces("".join(self.buffer))))
            self.attrs = None
            self.buffer = []


def html_fragment(page):
    fragments = []
    decoder = json.JSONDecoder()
    for chunk in page.split("self.__next_f.push(")[1:]:
        try:
            values, _ = decoder.raw_decode(chunk)
        except json.JSONDecodeError:
            continue
        if (isinstance(values, list) and len(values) > 1 and isinstance(values[1], str)
                and "prov-article" in values[1] and "Điều 1." in values[1]):
            fragments.append(values[1])
    if len(fragments) != 1:
        raise AuditError("ambiguous official HTML fragment")
    return fragments[0]


def parse_blds(fragment, expected):
    parser = ParagraphParser()
    parser.feed(fragment)
    parser.close()
    parser.finish()
    groups = {}
    heading = None
    for paragraph in parser.paragraphs:
        match = HEADING.match(paragraph.text) if "prov-article" in paragraph.classes else None
        if match:
            heading = int(match[1])
            if heading in groups:
                raise AuditError("duplicate heading")
            groups[heading] = (paragraph, [])
        elif paragraph.classes & SUBDIVISIONS or paragraph.text.startswith(RATIFICATION):
            heading = None
        elif heading is not None and paragraph.text:
            groups[heading][1].append(paragraph)
    if list(groups) != list(expected) or not all(content for _, content in groups.values()):
        raise AuditError("incomplete or unexpected article inventory")
    return {key: Article(title, " ".join(p.text for p in content), [p.id for p in content])
            for key, (title, content) in groups.items()}


def capture_blds(page, expected):
    return parse_blds(html_fragment(page), expected)


def capture_blhs(pages):
    result = {}
    for page, number in [(4, 7), (5, 9), (6, 12)]:
        text = pages.get(page, "")
        sections = list(re.finditer(r"(?m)^\s*Điều (\d+)\.[^\r\n]+", text))
        start = next((i for i, m in enumerate(sections) if m[1] == str(number)), None)
        if start is None:
            raise AuditError("article heading missing")
        title = sections[start].group().strip()
        if start + 1 < len(sections) and sections[start + 1][1] == str(number + 1):
            end = sections[start + 1].start()
        elif number == 7 and "Điều 8." in pages.get(5, ""):
            end = len(text)
        else:
            raise AuditError("article closing boundary missing")
        payload = text[sections[start].end():end]
        if number == 9:
            title = re.sub(r"(?<=phạm)5$", "", title)
        if number == 12:
            payload = re.sub(r"(?m)^(\s*2\.)6(?=\s)", r"\1", payload, count=1)
        result[number] = Article(Paragraph(None, set(), nfc_spaces(title)),
                                 nfc_spaces(payload), [], page)
    return result


def pdf_pages(raw, executable, first, last):
    command = [executable, "-f", str(first), "-l", str(last), "-enc", "UTF-8", "-", "-"]
    proc = subprocess.run(command, input=raw, capture_output=True, check=False, timeout=30)
    raw_pages = proc.stdout.decode("utf-8").split("\f")
    if raw_pages and not raw_pages[-1].strip():
        raw_pages.pop()
    if proc.returncode or proc.stderr or len(raw_pages) != last - first + 1:
        raise AuditError("PDF text extraction failed")
    return dict(zip(range(first, last + 1), raw_pages, strict=True))


def split_tone(word):
    plain = []
    accents = []
    tones = "\u0300\u0301\u0303\u0309\u0323"
    for char in unicodedata.normalize("NFD", word):
        if char in tones:
            accents.append((len(plain) - 1, char))
        else:
            plain.append(char)
    return "".join(plain), accents


def same_vowel_tone(first, other):
    a, at = split_tone(first)
    b, bt = split_tone(other)
    if a != b or len(at) != 1 or len(bt) != 1 or at[0][1] != bt[0][1]:
        return False
    # Mark re-placement within a single Vietnamese syllable as an editorial
    # discrepancy. Keep the original hashes even when this classification holds.
    i, j = sorted((at[0][0], bt[0][0]))
    baseless = lambda v: "".join(ch for ch in v if not unicodedata.combining(ch))
    segment = baseless(a[i:j+1]).lower()
    return len(segment) > 1 and all(ch in "aeiouy" for ch in segment)


def compare(reference, candidate):
    value = nfc_spaces(reference)
    if candidate is None:
        return {"comparison": "MISSING_SOURCE_ROW", "sha256": None}
    actual = nfc_spaces(candidate)
    if actual == value:
        verdict = "MATCH_NFC_WHITESPACE"
    elif actual and value.startswith(actual + " ") and re.match(r"\d+\.\s", value[len(actual)+1:]):
        verdict = "DIFF_TRAILING_CLAUSE_OMITTED"
    else:
        # Compare corresponding Vietnamese word tokens and retain punctuation.
        tokens = lambda text: re.findall(r"\w+|[^\w\s]", text)
        left, right = tokens(value), tokens(actual)
        if left == right:
            return {"comparison": "DIFF_SPACING", "sha256": evidence_hash(actual)}
        tone_only = len(left) == len(right) and all(x == y or same_vowel_tone(x, y)
                                                    for x, y in zip(left, right))
        verdict = "DIFF_TONE_PLACEMENT_ONLY" if tone_only else "DIFF_CONTENT"
    return {"comparison": verdict, "sha256": evidence_hash(actual)}


def source_data(base):
    plan = base / "02-planning"
    verify_plan(plan)
    workspace = base / "03-knowledge"
    owner = load_json(plan / "OWNERSHIP.json")
    foundation = Path(owner["roots"]["foundation"])
    registry = load_json(workspace / "profiles.json")
    state = load_json(workspace / "STATE.json")
    for task in ("K04", "P0.3"):
        slot = state["tasks"][task]
        receipt = checked_path(base, f"coordination/03/{task}/{slot['attempt']}/receipt.json")
        if slot["state"] != "PASS" or digest(receipt) != slot["receipt_sha256"]:
            raise AuditError("dependency receipt")
        rec = load_json(receipt)
        if rec["owner"] != "03" or rec["state"] != "PASS":
            raise AuditError("dependency receipt owner or state")
        if task == "P0.3" and not any(x["path"] == "03-knowledge/profiles.json"
                                     and x["sha256"] == digest(workspace / "profiles.json")
                                     for x in rec["outputs"]):
            raise AuditError("corpus profile evidence")
    entries = registry["profiles"]
    datasets = {}
    for name, root, expected in (
        ("F-STATUTES", foundation, "9ef3871bea0ac02fd86535b564cf92d643ff04f0c7259595841d547d506356dd"),
        ("P18", base, "15a9a2c3674db69ff1c85fab6bfc3776356a4cdd3ac2611c5242487f368297ef"),
    ):
        location = entries[name]["source_snapshot"]["path"]
        path = checked_path(root, location)
        if digest(path) != expected or entries[name]["fixture_byte_sha256"] != expected:
            raise AuditError("audit source byte hash")
        texts = {}
        if name == "F-STATUTES":
            document = json.loads(path.read_text("utf-8-sig"))
            for doc in document["documents"]:
                if doc["code"] in ("BLDS2015", "BLHS2015"):
                    for article in doc["articles"]:
                        texts[(doc["code"], int(article["article_number"]))] = article["full_text"]
        else:
            if any(os.path.lexists(path.with_name(path.name + ext))
                   for ext in ("-journal", "-wal", "-shm")):
                raise AuditError("database has sidecar")
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise AuditError("database integrity")
                rows = db.execute(
                    "SELECT law_code, article_number, content FROM articles "
                    "WHERE law_code IN ('BLDS2015', 'BLHS2015')"
                ).fetchall()
                for code, number, content in rows:
                    texts[(code, int(number))] = content
                if len(rows) != len(texts):
                    raise AuditError("duplicate database key")
        if sum(code == "BLDS2015" for code, number in texts) != 689 or digest(path) != expected:
            raise AuditError("audit source changed or incomplete BLDS")
        datasets[name] = texts
    return datasets


def decode_html(raw):
    if raw.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise AuditError("decompressed HTML exceeds limit")
    return raw.decode("utf-8")


def flatten_html(source):
    return nfc_spaces(unescape(re.sub(r"<[^>]+>", " ", source)))


def assert_mentions(text, checks):
    if not all(nfc_spaces(phrase).casefold() in text.casefold() for phrase in checks):
        raise AuditError("expected legal metadata was not found")


def temporal_receipts(blds, urls, pdfmeta, pdfraw, poppler):
    gov_raw = fetch(BLDS_GOV)
    gov = flatten_html(decode_html(gov_raw))
    assert_mentions(gov, ["91/2015/QH13", "Ngày có hiệu lực 01-01-2017", "Quốc hội"])
    article688 = blds[688].text
    assert_mentions(article688, ["giao dịch dân sự", "nội dung và hình thức", "thời hiệu"])
    assert_mentions(blds[689].text, ["ngày 01 tháng 01 năm 2017"])

    dates59 = pdf_pages(pdfraw["59/2024/QH15"], poppler, 7, 10)
    p7 = nfc_spaces(dates59[7])
    p9 = nfc_spaces(dates59[9])
    p10 = nfc_spaces(dates59[10])
    assert_mentions(p7, ["Điều 177.", "Bãi bỏ chương XII", "điểm g khoản 1 Điều 134"])
    assert_mentions(p9, ["Điều 178.", "ngày 01 tháng 01 năm 2026"])
    assert_mentions(p10, ["Điều 179.", "ngày 01 tháng 01 năm 2028",
                          "điều tra, truy tố, xét xử sơ thẩm"])
    law86_raw = fetch(LAW86_HTML)
    law86 = flatten_html(decode_html(law86_raw))
    title = re.search(r"Điều 4\.\s+Điều khoản chuyển tiếp", law86)
    if title is None:
        raise AuditError("government transition heading missing")
    law86_articles_3_4 = law86[law86.rfind("Điều 3.", 0, title.start()):]
    assert_mentions(law86_articles_3_4, ["ngày 01 tháng 7 năm 2025",
                    "Quy định có lợi", "Quy định không có lợi", "điều tra, truy tố, xét xử",
                    "trừ trường hợp quy định tại khoản 4 Điều này"])
    assert_mentions(law86_articles_3_4.replace(" ,", ","), ["248"])
    urls["government_blds_record"] = response_metadata(BLDS_GOV, gov_raw)
    urls["government_law86_transcription"] = response_metadata(LAW86_HTML, law86_raw)
    return {
        "BLDS2015": {
            "authority": "Quốc hội", "general_effective_from": "2017-01-01",
            "basis": "91/2015/QH13, Điều 688–689",
            "transition": "Xét nội dung và hình thức, tình trạng thực hiện của giao dịch trước mốc hiệu lực và thời hiệu. Khi thiếu dữ kiện quyết định, giữ trạng thái chờ làm rõ.",
        },
        "BLHS2015_2017_revision": {
            "effective_from": "2018-01-01",
            "basis": "135/VBHN-VPQH, trang 5 chú thích 5 và trang 6 chú thích 6; khoản 2 và khoản 3 Điều 1 Luật 12/2017/QH14",
            "scope": "Điều 9 và khoản 2 Điều 12. Xác định riêng điều luật và khung hình phạt của hành vi tại ngày áp dụng.",
        },
        "BLHS_2025_transition": {
            "general_effective_from": "2025-07-01", "basis": "86/2025/QH15, Điều 3–4",
            "transition": "Đối chiếu hành vi trước mốc 0 giờ theo quy định có lợi, quy định bất lợi, giai đoạn tố tụng và ngoại lệ được dẫn.",
            "affected_age_list_articles": [248, 249, 250, 251, 252],
        },
        "juvenile_2026_transition": {
            "general_effective_from": "2026-01-01", "specified_exception_from": "2028-01-01",
            "basis": "59/2024/QH15, Điều 177–179, PDF phần tiếp trang 7–10",
            "transition": "Bãi bỏ chương XII BLHS, bỏ từ tư pháp tại điểm g khoản 1 Điều 134. Xét ngoại lệ hiệu lực và chuyển tiếp theo giai đoạn.",
            "page_hashes": {str(n): evidence_hash(nfc_spaces(t)) for n, t in dates59.items()},
        },
    }


def response_metadata(url, raw):
    return {"url": url, "bytes": len(raw), "sha256": sha256(raw).hexdigest()}


def recheck(base, poppler):
    datasets = source_data(base)
    pdfraw = {}
    pdfmeta = {}
    for code, (suffix, expected) in PDFS.items():
        uri = PDF_BASE + suffix
        raw = fetch(uri)
        meta = response_metadata(uri, raw)
        if not raw.startswith(b"%PDF-") or meta["sha256"] != expected:
            raise AuditError("official PDF identity")
        pdfraw[code] = raw
        pdfmeta[code] = meta
    raw = fetch(BLDS_HTML)
    fragment = html_fragment(decode_html(raw))
    if evidence_hash(fragment) != BLDS_FRAGMENT_SHA:
        raise AuditError("official BLDS HTML fragment changed")
    blds = parse_blds(fragment, range(1, 690))
    logical = evidence_hash(json.dumps({str(i): a.text for i, a in blds.items()},
                                        ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    if logical != BLDS_LOGICAL_SHA:
        raise AuditError("BLDS normalized inventory hash mismatch")
    if not all(row.heading.id for row in blds.values()):
        raise AuditError("incomplete HTML locator")
    pages = pdf_pages(pdfraw["135/VBHN-VPQH"], poppler, 4, 6)
    blhs = capture_blhs(pages)
    for article, expected in ARTICLE_9_12_REFERENCE.items():
        if evidence_hash(blhs[article].text) != expected:
            raise AuditError("BLHS normalized article hash mismatch")
    assert_mentions(blhs[9].text, ["pháp nhân thương mại", "Điều 76"])
    assert_mentions(nfc_spaces(pages[5]), ["Luật số 12/2017/QH14", "01 tháng 01 năm 2018"])
    assert_mentions(nfc_spaces(pages[6]), ["Luật số 12/2017/QH14", "01 tháng 01 năm 2018"])
    # Expose text hashes, official byte-pins, physical/markup locators and
    # comparison status only. Reviewers can fetch primary evidence by URL.
    records = []
    from collections import Counter
    counts = Counter()
    for code, articles in [("BLDS2015", blds), ("BLHS2015", blhs)]:
        for i, article in articles.items():
            matches = {k: compare(article.text, sources.get((code, i))) for k, sources in datasets.items()}
            for k, result in matches.items():
                counts[(code,k,result["comparison"])] += 1
            location = ({"pdf_page": article.page, "article": i} if article.page else
                        {"heading_html_id": article.heading.id,
                         "body_paragraphs": [{"ordinal_after_heading": offset, "html_id": tag}
                                             for offset, tag in enumerate(article.paragraph_ids, 1)]})
            records.append({"code": code, "article": str(i), "state": "PENDING_REVIEW",
                            "official_source": "135/VBHN-VPQH" if article.page else "VBPL-95942",
                            "location": location, "official_normalized_sha256": evidence_hash(article.text),
                            "comparisons": matches})
    urls = {"VBPL-95942": response_metadata(BLDS_HTML, raw) |
            {"fragment_sha256": BLDS_FRAGMENT_SHA, "logical_sha256": logical}}
    temporal = temporal_receipts(blds, urls, pdfmeta, pdfraw, poppler)
    version = subprocess.run([poppler, "-v"], check=True, capture_output=True, timeout=10)
    return {"status": "PENDING_REVIEW", "owner": "03",
            "normalization": "NFC followed by collapse of Unicode whitespace; preserve punctuation and tone placement",
            "extractor": (version.stdout + version.stderr).decode("utf-8").splitlines()[0],
            "official_html": urls, "official_pdf": pdfmeta,
            "temporal_evidence": temporal,
            "counts": [{"code": k[0], "dataset": k[1], "comparison": k[2], "count": n}
                       for k,n in sorted(counts.items())],
            "rows": records,
            "limitations": [
                "Phạm vi đối chiếu gồm 689 điều BLDS và ba điều BLHS. Những điều hoặc phiên bản khác vẫn cần kiểm riêng.",
                "PDF 86/2025/QH15 là bản scan. Đối chiếu điều khoản chuyển tiếp qua bản HTML của Chính phủ.",
                "Bản kiểm kê giữ URL, SHA và vị trí. Nhãn chuyên môn và quyền theo thao tác cần hồ sơ độc lập.",
            ]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    base = Path.home() / ".codex/vietlaw-v3"
    out = base / "03-knowledge/evidence/official-recheck/official-evidence.json"
    result = recheck(base, "pdftotext")
    if args.write:
        no_links(out)
        publish(out, result)
    print(json.dumps({"status": result["status"], "rows": len(result["rows"]),
                      "counts": result["counts"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
