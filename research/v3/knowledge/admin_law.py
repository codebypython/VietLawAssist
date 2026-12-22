"""Compare administrative-law seed articles with two pinned Government editions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import Request, build_opener

from .official import AuditError, MAX_BYTES, RATIFICATION, compare, decode_html, evidence_hash, flatten_html
from .recovery import publish
from .special_laws import GovernmentParser, NoRedirect, load_seed

GOV = "https://vanban.chinhphu.vn/?pageid=27160&docid="
PDF_ROOT = "https://datafiles.chinhphu.vn/cpp/files/vbpq/"
RULES = {
    "XLVPHC2012": {
        "code": "XLVPHC2012", "number": "15/2012/QH13", "url": GOV+"163070",
        "limit": [
            "Toàn văn bản gốc 15/2012/QH13 có hiệu lực chung 2013-07-01. Rà khoản chuyển tiếp riêng.",
            "Seed ghi sửa đổi 2020. Phải đối chiếu Luật 67/2020/QH14 từ 2022-01-01 và 88/2025/QH15 từ 2025-07-01 trước khi sử dụng.",
            "Khác bản gốc là tín hiệu cần rà. Không kết luận căn cứ có hiệu lực từ phép so chuỗi.",
        ],
    },
    "VBQPPL2015": {
        "code": "VBQPPL2015", "number": "80/2015/QH13", "url": GOV+"180583",
        "content_url": PDF_ROOT+"2015/07/80-qh-13.signed.pdf",
        "sha256": "3c7685e34d39eda4df2a89ce8bf7d1fec82abb711443ea13551f74fddfa216b9",
        "limit": [
            "Bản gốc có hiệu lực chung 2016-07-01. Luật 63/2020/QH14 sửa đổi từ 2021-01-01.",
            "Luật 64/2025/QH15 có hiệu lực 2025-04-01 và thay thế 80/2015/QH13 đã được sửa đổi. Rà Điều 71–72 áp dụng và chuyển tiếp.",
            "Luật 87/2025/QH15 sửa Luật 64/2025. Từ 2025-07-01 rà quy định và điều khoản chuyển tiếp theo phiên bản.",
        ],
    },
}
EXTRA = {
    "63/2020/QH14": (PDF_ROOT+"2020/07/63.signed.pdf", "3544c9a2d9a0c520282f67c18bf4987997e27ed1ab6dc3309ff284c856cd65d8"),
    "88/2025/QH15": (PDF_ROOT+"2025/7/88-2025-qh15.pdf", "5b26f69c2adc8bf5891392a2d613d82edd92c27195bf1b738e12f52becd0e156"),
    "87/2025/QH15": (PDF_ROOT+"2025/7/87-2025-qh15.pdf", "9611ab855396f3bf198578f5df9f162c8a23b46cdca6b4db604ea7f498174ea9"),
}
ALLOWED = {v for doc in RULES.values() for k,v in doc.items() if k.endswith("url")}
ALLOWED.update(v[0] for v in EXTRA.values())
HEAD = re.compile(r"^Điều\s+(\d+)\s*[.:]\s+\S", re.I)
DIVISION = re.compile(r"^(?:Chương|Mục|Phần)\s+(?:[IVXLCDM]+|\d+)(?:\.|\s|$)",re.I)


class NamedParagraphParser(GovernmentParser):
    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag == "a" and self.attrs is not None and not self.attrs.get("id"):
            self.attrs["id"] = dict(attrs).get("name")


def download(url):
    if url not in ALLOWED:
        raise AuditError("unregistered official URL")
    with build_opener(NoRedirect).open(Request(url, headers={"User-Agent":"Mozilla/5.0"}), timeout=12) as response:
        if response.geturl() != url or response.status != 200:
            raise AuditError("unexpected response")
        data = response.read(MAX_BYTES+1)
    if len(data) > MAX_BYTES:
        raise AuditError("response too large")
    return data


def capture(page, number, required):
    if not re.search(r"(?i)(?:Luật\s+số|Số)\s*:\s*"+re.escape(number)+r"\b", flatten_html(page)):
        raise AuditError("document identity mismatch")
    parser = NamedParagraphParser()
    parser.feed(page)
    parser.close()
    parser.finish()
    groups = {}
    active = None
    for ordinal,p in enumerate(parser.paragraphs,1):
        text = p.text.lstrip("\u200b").strip()
        m = HEAD.match(text)
        is_heading = m and (p.classes & {"h2", "h3", "h4", "h5"} or re.fullmatch(r"Điều\s+\d+[.:]\s+[^.]{1,190}", text, re.I))
        if is_heading:
            active = int(m[1])
            if active in groups:
                raise AuditError("repeated article heading")
            groups[active] = (p.id, ordinal, [])
        elif text.startswith(RATIFICATION):
            active = None
        elif DIVISION.match(text):
            active = None
        elif active is not None and text:
            groups[active][2].append(text)
    if not required.issubset(groups) or any(not groups[n][2] for n in required):
        raise AuditError("missing required official articles")
    return {n: {"text":" ".join(groups[n][2]), "anchor":groups[n][0],
                "ordinal":groups[n][1]} for n in required}


def detail(doc, seed, reference):
    row = dict(code=doc["code"], article=str(seed["article_number"]),
               comparison="NO_PIN", official_sha256=None, location=None,
               url=doc.get("content_url",doc["url"]), limitations=doc["limit"],
               review_status="PENDING_REVIEW")
    if reference:
        row["location"] = {k:v for k,v in reference.items() if k != "text"}
        row["official_sha256"] = evidence_hash(reference["text"])
        row["comparison"] = compare(reference["text"],seed["full_text"])["comparison"]
        if "pdf_pages" in reference:
            row["comparison"] = "OCR_REVIEW_REQUIRED"
            row["limitations"] = [*row["limitations"], "Tesseract vie. SHA là bản OCR chuẩn hóa để rà, cần đối chiếu ảnh trang."]
    return row


def pinned_pdf(url, sha):
    raw = download(url)
    if not raw.startswith(b"%PDF-") or sha256(raw).hexdigest() != sha:
        raise AuditError("wrong public PDF revision")
    return raw


OCR_HEAD = re.compile(r"^(?:[^\w\s]|[hịỊiIl]\s)*\s*Điều\s+(\d+)\s*[.:]?\s+[A-ZÀ-Ỹ]", re.UNICODE)


def ocr_page(raw, page):
    # On Windows some Poppler builds create a file even when capturing stdout.
    scratch = Path.home()/".codex/vietlaw-v3/03-knowledge/evidence/admin-law-002"
    from .recovery import no_links
    no_links(scratch)
    with TemporaryDirectory(dir=scratch) as directory:
        image = subprocess.run(
            ["pdftoppm", "-f", str(page), "-l", str(page), "-r", "145", "-singlefile", "-"],
            cwd=directory, input=raw, capture_output=True, timeout=12, check=True
        ).stdout
    if not image.startswith((b"P6", b"P5")):
        raise AuditError("missing page raster")
    text = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "vie", "--psm", "6"],
        input=image, capture_output=True, timeout=20, check=True
    ).stdout.decode("utf-8")
    return page,text


def capture_ocr(pages, required):
    groups = {}
    active = None
    for n,text in pages:
        for line in text.splitlines():
            line = line.strip()
            if not line or line.isdecimal():
                continue
            match = OCR_HEAD.match(line)
            if match:
                active = int(match[1])
                if active in groups:
                    raise AuditError("repeated OCR heading")
                groups[active] = (set(), [])
                groups[active][0].add(n)
            elif DIVISION.match(line) or line.startswith(RATIFICATION):
                active = None
            elif active is not None:
                groups[active][0].add(n)
                groups[active][1].append(line)
    return {n:{"text":" ".join(lines), "pdf_pages":sorted(page_nums), "method":"ocr-vie"}
            for n,(page_nums,lines) in groups.items() if n in required and lines}


def audit(base):
    documents = {d["code"]:d for d in load_seed(base) if d["code"] in RULES}
    if sum(len(d["articles"]) for d in documents.values()) != 20:
        raise AuditError("expected twenty keys")
    details, sources = [], {}
    for code,doc in RULES.items():
        articles = documents[code]["articles"]
        keys = {int(r["article_number"]) for r in articles}
        try:
            page = download(doc["url"])
            if not re.search(r"<title[^>]*>[^<]+?"+re.escape(doc["number"])+r"\b",
                             decode_html(page), re.I | re.S):
                raise AuditError("government title does not name requested law")
            sources[code] = {"record_url":doc["url"],"record_sha256":sha256(page).hexdigest()}
            if code == "XLVPHC2012":
                references = capture(decode_html(page),doc["number"],keys)
            else:
                raw = pinned_pdf(doc["content_url"],doc["sha256"])
                sources[code].update(pdf_url=doc["content_url"],pdf_sha256=doc["sha256"])
                page_nums = [1,2,3,4,*range(70,75)]
                with ThreadPoolExecutor(8) as pool:
                    pages = list(pool.map(lambda n:ocr_page(raw,n),page_nums))
                references = capture_ocr(pages,keys)
        except (OSError, AuditError, subprocess.SubprocessError) as err:
            sources.setdefault(code, {"record_url":doc["url"]})["status"] = type(err).__name__
            references = {}
        details.extend(detail(doc,r,references.get(int(r["article_number"]))) for r in articles)
    def verify_amendment(item):
        number,(url,expected) = item
        try:
            raw = pinned_pdf(url,expected)
            return number,dict(url=url,sha256=expected,bytes=len(raw),status="SIGNED_PDF_PINNED")
        except (OSError,AuditError):
            return number,dict(url=url,status="SOURCE_UNAVAILABLE")
    with ThreadPoolExecutor(3) as pool:
        provisions = dict(pool.map(verify_amendment, EXTRA.items()))
    return dict(owner="03", status="PENDING_REVIEW", audited_utc=datetime.now(timezone.utc).isoformat(),
                seed_count=20, locators_found=sum(bool(r["location"]) for r in details), rows=details,
                sources=sources, amendment_evidence=provisions)


def main():
    base = Path.home()/".codex/vietlaw-v3"
    evidence = audit(base)
    destination = base/"03-knowledge/evidence/admin-law-002"
    for name in ("audit.json", "audit-2.json"):
        target = destination/name
        if not target.exists():
            publish(target, evidence)
            break
    else:
        raise AuditError("existing attempts are immutable")
    print(json.dumps({"locators_found":evidence["locators_found"],
                      "comparisons":{r["code"]:sum(bool(i["location"]) for i in evidence["rows"]
                                                  if i["code"]==r["code"]) for r in evidence["rows"]}}))


if __name__ == "__main__":
    main()
