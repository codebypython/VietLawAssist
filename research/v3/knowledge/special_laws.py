"""Compare selected Vietnamese legal seed articles to official public HTML.

The audit records text hashes and HTML locators. Rights, applicability and
citations remain subject to independent review.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .official import (
    Article, AuditError, MAX_BYTES, ParagraphParser, RATIFICATION, SUBDIVISIONS,
    compare, decode_html, evidence_hash, flatten_html, nfc_spaces,
)
from .recovery import checked_path, digest, load_json, publish, verify_plan

VBPL = "https://vbpl.vn/van-ban/chi-tiet/"
GOV = "https://xaydungchinhsach.chinhphu.vn/"
HP_AMENDMENT = (
    GOV + "nghi-quyet-203-2025-qh15-sua-doi-bo-sung-mot-so-dieu-cua-hien-phap-"
    "nuoc-cong-hoa-xa-hoi-chu-nghia-viet-nam-119250616181735552.htm"
)
SEED_SHA = "9ef3871bea0ac02fd86535b564cf92d643ff04f0c7259595841d547d506356dd"
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
HEADING = re.compile(r"^Điều\s+(\d+)(?:(?:\.|:)\s+\S.*)?$")
HIEN_PHAP_RATIFICATION = ("Hiến pháp này được Quốc hội", "Hiến pháp này đã được Quốc hội")


@dataclass(frozen=True)
class Document:
    number: str
    title: str
    slug: str
    articles: int
    limitation: str
    origin: str = VBPL

    @property
    def url(self):
        return self.origin + self.slug


DOCUMENTS = {
    "VBQPPL2025": Document(
        "64/2025/QH15", "Luật Ban hành văn bản quy phạm pháp luật",
        "toan-van-luat-so-64-2025-qh15-ban-hanh-van-ban-quy-pham-phap-luat-119250311155839688.htm",
        72, "Bản gốc. Kiểm riêng Luật 87/2025/QH15 và các điều kiện chuyển tiếp "
        "tại Điều 72 trước khi áp dụng theo ngày.", GOV
    ),
    "HP2013": Document(
        "Hiến pháp năm 2013", "Hiến pháp của Quốc hội", "hien-phap-nam-2013--32801", 120,
        "Văn bản năm 2013. Rà riêng phạm vi sửa đổi bởi Nghị quyết 203/2025/QH15 "
        "trước khi sử dụng theo ngày."
    ),
    "BLLD2019": Document(
        "45/2019/QH14", "Bộ luật 45/2019/QH14 của Quốc hội",
        "bo-luat-lao-dong-so-45-2019-qh14--139264", 220,
        "Đối chiếu bản theo định danh gốc. Kiểm riêng luật sửa đổi và quy định "
        "chuyển tiếp về tuổi nghỉ hưu, bảo hiểm xã hội và các điều có dẫn chiếu."
    ),
    "HNGD2014": Document(
        "52/2014/QH13", "Luật 52/2014/QH13 của Quốc hội",
        "luat-hon-nhan-va-gia-dinh-so-52-2014-qh13--36870", 133,
        "Xác định ngày của sự kiện, điều kiện chuyển tiếp Điều 131 và văn bản "
        "hướng dẫn trước khi áp dụng."
    ),
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        raise AuditError("unexpected official redirect")


def download(url):
    if url not in {HP_AMENDMENT, *(d.url for d in DOCUMENTS.values())}:
        raise AuditError("unregistered official document")
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html"})
    with build_opener(NoRedirect).open(request, timeout=16) as response:
        if response.geturl() != url or response.status != 200:
            raise AuditError("unexpected official response")
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise AuditError("response exceeds limit")
    return decode_html(raw)


def capture(page, document_title, article_count):
    title_match = TITLE.search(page)
    expected_title = document_title + " | CSDL quốc gia về pháp luật"
    if title_match is None or nfc_spaces(unescape(title_match[1])) != expected_title:
        raise AuditError("wrong official document identity")

    decoder = json.JSONDecoder()
    fragments = []
    for tail in page.split("self.__next_f.push(")[1:]:
        try:
            fields, _ = decoder.raw_decode(tail)
        except json.JSONDecodeError:
            continue
        if (isinstance(fields, list) and len(fields) > 1 and isinstance(fields[1], str)
                and "prov-article" in fields[1]):
            fragments.append(fields[1])
    if len(fragments) != 1:
        raise AuditError("missing or ambiguous official HTML fragment")

    parser = ParagraphParser()
    parser.feed(fragments[0])
    parser.close()
    parser.finish()
    groups = {}
    current = None
    for paragraph in parser.paragraphs:
        match = HEADING.fullmatch(paragraph.text) if "prov-article" in paragraph.classes else None
        if match:
            current = int(match[1])
            if current in groups:
                raise AuditError("duplicate official heading")
            groups[current] = (paragraph, [])
        elif paragraph.classes & SUBDIVISIONS or paragraph.text.startswith(
                RATIFICATION + HIEN_PHAP_RATIFICATION):
            current = None
        elif current is not None and paragraph.text:
            groups[current][1].append(paragraph)
    if list(groups) != list(range(1, article_count + 1)) or not all(body for _, body in groups.values()):
        raise AuditError("incomplete official article inventory")
    return fragments[0], {
        number: Article(heading, " ".join(p.text for p in body), [p.id for p in body])
        for number, (heading, body) in groups.items()
    }



ARTICLE_BODY = re.compile(
    r'<div\b(?=[^>]*\bitemprop="articleBody")(?=[^>]*\bclass="detail-content\b)[^>]*>'
)

class GovernmentParser(ParagraphParser):
    def handle_starttag(self, tag, attrs):
        if tag in {"h2", "h3", "h4", "h5"}:
            super().handle_starttag("p", attrs + [("class", tag)])
        else:
            super().handle_starttag(tag, attrs)
        if tag == "a" and self.attrs is not None and not self.attrs.get("id"):
            self.attrs["id"] = dict(attrs).get("id")

    def handle_endtag(self, tag):
        super().handle_endtag("p" if tag in {"h2", "h3", "h4", "h5"} else tag)


def government_body(page):
    openings = list(ARTICLE_BODY.finditer(page))
    if len(openings) != 1:
        raise AuditError("ambiguous government body")
    start = openings[0].end()
    end = page.find("<!-- bonewsrelation -->", start)
    if end < 0:
        raise AuditError("government closing marker missing")
    return page[start:end]


def capture_gov(page, number, article_count):
    fragment = government_body(page)
    preamble = flatten_html(fragment[:fragment.find("<h4")])
    pattern = r"\bLuật số:\s*" + re.escape(number).replace("/", r"\s*/\s*") + r"(?:\s|$)"
    if not re.search(pattern, preamble):
        raise AuditError("wrong government document identity")
    parser = GovernmentParser()
    parser.feed(fragment)
    parser.close()
    parser.finish()
    groups = {}
    current = None
    for paragraph in parser.paragraphs:
        is_heading = bool(paragraph.classes & {"h2", "h3", "h4", "h5"})
        match = HEADING.fullmatch(paragraph.text) if is_heading else None
        if match:
            current = int(match[1])
            if current in groups:
                raise AuditError("duplicate official heading")
            groups[current] = (paragraph, [])
        elif is_heading and paragraph.text.startswith("Chương "):
            current = None
        elif paragraph.text.startswith(RATIFICATION):
            break
        elif not is_heading and current is not None and paragraph.text:
            groups[current][1].append(paragraph)
    if list(groups) != list(range(1, article_count + 1)) or not all(body for _, body in groups.values()):
        raise AuditError("incomplete official article inventory")
    return fragment, {
        number: Article(title, " ".join(p.text for p in content), [p.id for p in content])
        for number, (title, content) in groups.items()
    }


def constitution_amendment():
    fragment = government_body(download(HP_AMENDMENT))
    text = flatten_html(fragment)
    provisions = r"(?:Sửa đổi, bổ sung|Sửa đổi)\s+(?:khoản\s+\d+\s+)?Điều\s+(\d+)"
    revised = sorted({int(x) for x in re.findall(provisions, text)})
    ratified = "qua ngày 16 tháng 6 năm 2025"
    effective_rule = "có hiệu lực thi hành từ ngày được thông qua"
    if revised != [9, 10, 84, 110, 111] or ratified not in text or effective_rule not in text:
        raise AuditError("amendment evidence incomplete")
    return {
        "number": "203/2025/QH15", "official_url": HP_AMENDMENT,
        "fragment_sha256": evidence_hash(fragment), "revised_articles": revised,
        "ratification_date": "2025-06-16", "effective_from": "2025-06-16",
        "applicability": "review transition at Article 2",
    }


def compact_result(seed_article, official_articles):
    key = int(seed_article["article_number"])
    record = official_articles[key]
    body = compare(record.text, seed_article["full_text"])
    heading = compare(record.heading.text, seed_article["title"])
    return {
        "article": key,
        "official_heading_id": record.heading.id,
        "official_body_paragraph_ids": record.paragraph_ids,
        "official_heading_sha256": evidence_hash(record.heading.text),
        "official_body_sha256": evidence_hash(record.text),
        "seed_body_sha256": body["sha256"],
        "seed_heading_sha256": heading["sha256"],
        "body_comparison": body["comparison"],
        "heading_comparison": heading["comparison"],
    }


def load_seed(base):
    plan = base / "02-planning"
    verify_plan(plan)
    knowledge = base / "03-knowledge"
    state = load_json(knowledge / "STATE.json")
    for task in ("K04", "P0.3"):
        entry = state["tasks"][task]
        path = checked_path(base, f"coordination/03/{task}/{entry['attempt']}/receipt.json")
        receipt = load_json(path)
        if (entry["state"], receipt["id"], receipt["owner"], receipt["state"], digest(path)) != (
                "PASS", task, "03", "PASS", entry["receipt_sha256"]):
            raise AuditError("dependency receipt mismatch")
    foundation = Path(load_json(plan / "OWNERSHIP.json")["roots"]["foundation"])
    seed = checked_path(foundation, "VietLawAssist_Cloud_V2/data/canonical_2026/canonical_statutes_2026.json")
    raw = seed.read_bytes()
    if sha256(raw).hexdigest() != SEED_SHA:
        raise AuditError("seed bytes changed")
    candidates = [d for d in json.loads(raw)["documents"] if d["code"] not in ("BLDS2015", "BLHS2015")]
    if sum(len(d["articles"]) for d in candidates) != 118:
        raise AuditError("expected 118 source keys")
    return candidates


def audit_document(seed):
    code = seed["code"]
    document = DOCUMENTS.get(code)
    common = {"code": code, "number": seed["official_number"], "seed_keys": len(seed["articles"])}
    if document is None:
        return dict(common, status="OFFICIAL_FULLTEXT_NOT_PINNED")
    if document.number != seed["official_number"]:
        raise AuditError("seed document identity changed")
    try:
        page = download(document.url)
        if document.origin == GOV:
            fragment, articles = capture_gov(page, document.number, document.articles)
        else:
            fragment, articles = capture(page, document.title, document.articles)
    except (OSError, ValueError) as exc:
        return dict(common, status="OFFICIAL_COMPARISON_UNAVAILABLE",
                    reason_type=type(exc).__name__, reason="official response or article boundaries need review",
                    official_url=document.url)
    rows = [compact_result(item, articles) for item in seed["articles"]]
    result = dict(common, status="COMPARED_PENDING_REVIEW", official_url=document.url,
                fragment_sha256=evidence_hash(fragment), fragment_bytes=len(fragment.encode("utf-8")),
                official_articles=len(articles), body_comparisons=dict(Counter(r["body_comparison"] for r in rows)),
                heading_comparisons=dict(Counter(r["heading_comparison"] for r in rows)),
                applicability_limit=document.limitation, rows=rows)
    if code == "HP2013":
        try:
            amendment = constitution_amendment()
            amendment["revised_seed_articles"] = sorted(
                set(amendment["revised_articles"]) & {r["article"] for r in rows})
        except (OSError, ValueError):
            amendment = {"status": "REVIEW_NEEDED", "official_url": HP_AMENDMENT}
        result["amendment_evidence"] = amendment
    return result


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--attempt", type=int, default=1, choices=(1, 2, 3))
    attempt = parser.parse_args().attempt
    base = Path.home() / ".codex/vietlaw-v3"
    with ThreadPoolExecutor(max_workers=4) as pool:
        reports = list(pool.map(audit_document, load_seed(base)))
    checked_keys = sum(len(d.get("rows", [])) for d in reports)
    data = dict(status="PENDING_REVIEW", owner="03", task="K06",
                audited_utc=datetime.now(timezone.utc).isoformat(), seed_sha256=SEED_SHA,
                scope="Selected in-memory comparison against official HTML",
                seed_total=118, checked_keys=checked_keys,
                unchecked_keys=118-checked_keys, human_reviewed=False,
                normalization="NFC and whitespace, retain punctuation in comparison",
                documents=reports)
    folder = base / "03-knowledge/evidence/special-laws"
    name = "audit.json" if attempt == 1 else f"audit-{attempt}.json"
    publish(folder / name, data)
    print(json.dumps({d["code"]: [d["status"], len(d.get("rows", []))]
                      for d in reports}, ensure_ascii=False))


if __name__ == "__main__":
    main()
