"""Link public document blocks to draft teaching locators without storing any body."""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from urllib.error import HTTPError
from urllib.request import build_opener, Request

from . import official as law, special_laws as other, penal_audit as criminal
from .recovery import (require, load_json, publish, digest, checked_path, verify_plan)

PINS = {
    "crosswalk-002/audit.json": "bfcff5b63ebd4047a73c925a851876d0f3c5bbccc126f2940e1d979a0044de91",
    "penal-audit/audit.json": "d480dc6b9a91ea80e23dd647c3498b3243518361c16d7be6fa2ba05f4f24fc94",
    "special-laws/audit.json": "227c8447a4fac9e144d896a34639de0011af90d092e156232b8088a7246a9635",
    "official-recheck/official-evidence.json": "3741bedac8367cf1b5e49a7377c1c7feff438665e58f4278309109f86b6a0ff5",
}
HP = other.DOCUMENTS["HP2013"]
HP_FRAGMENT = "ee8fdeaf8e50f76768d5428d81fdeaad30c5f48819ba1b9a6f424429edad2876"


def exact_scope(code, number):
    require(code in ("BLDS2015", "BLHS2015", "HP2013") and
            isinstance(number, str) and re.fullmatch("[1-9][0-9]*", number), "invalid article")
    return code, int(number)


def official_span(lines, clause):
    """Return inclusive block indexes, and half-open codepoint offsets in a normalized body."""
    require(lines and all(line and law.nfc_spaces(line) == line for line in lines),
            "noncanonical blocks")
    body = " ".join(lines)
    first, end = 0, len(lines)
    if clause is not None:
        require(isinstance(clause, str) and re.fullmatch("[1-9][0-9]*", clause), "invalid label")
        starts = []
        for i, text in enumerate(lines):
            label = re.match(r"^(\d+)\.(?:\s|$)", text)
            if label:
                require(label[1] == str(len(starts)+1) and label.end() < len(text),
                        "nonconsecutive or empty label")
                starts.append(i)
        require(0 < int(clause) <= len(starts), "unlocated clause")
        first, end = starts[int(clause)-1], (starts + [len(lines)])[int(clause)]
    text = " ".join(lines[first:end])
    start = sum(len(x)+1 for x in lines[:first])
    stop = start + len(text)
    require(0 <= start < stop <= len(body) and body[start:stop] == text, "bad span")
    return dict(blocks=[first+1, end], start_cp=start, end_cp=stop,
                sha256=law.evidence_hash(text), article_sha256=law.evidence_hash(body))


def reference(lines, location):
    require(location and isinstance(location, dict), "missing location")
    official_span(lines, None)
    return {"lines": lines, "location": location}


def compare_candidates(row, src, materials):
    loc = row["locator"]
    code, number = exact_scope(loc["code"], loc["article"])
    clause = loc["clause"]
    require(loc["point"] is None and row["target"] == f"{code}:{number}" +
            (f":{clause}" if clause else ""), "target drift")
    blocks = src["lines"]
    span = official_span(blocks, clause)
    require(span["article_sha256"] == row["article_comparison"]["official_normalized_sha256"],
            "official article drift")
    text = " ".join(blocks)[span["start_cp"]:span["end_cp"]]
    out = []
    seen = set()
    for candidate in row["candidates"]:
        source = candidate["source_id"]
        require(source not in seen and source in materials and (code, number) in materials[source],
                "unknown or repeated candidate")
        seen.add(source)
        raw = materials[source][code, number]
        require(law.evidence_hash(raw) == candidate["raw_sha256"] and len(candidate["spans"]) == 1,
                "candidate drift")
        unit = candidate["spans"][0]
        left, right = unit["start_cp"], unit["end_cp"]
        require(type(left) is int and type(right) is int and 0 <= left < right <= len(raw)
                and law.evidence_hash(raw[left:right]) == unit["raw_sha256"], "candidate interval")
        if clause is not None:
            require(raw[left:right].lstrip().startswith(clause+"."), "incorrect local label")
        else:
            require(left == 0 and right == len(raw), "partial local article")
        diff = law.compare(text, raw[left:right])
        out.append(dict(source_id=source, start_cp=left, end_cp=right,
                        raw_sha256=unit["raw_sha256"], normalized_sha256=diff["sha256"],
                        comparison=diff["comparison"]))
    require(out, "no candidates")
    return dict(target=row["target"], pointer_id=row["pointer_id"], kind="clause" if clause else "article",
                source_locator=src["location"], official=span, comparisons=out,
                citation_allowed=False, review="PENDING_REVIEW")


def civil(page):
    fragment = law.html_fragment(page)
    require(law.evidence_hash(fragment) == law.BLDS_FRAGMENT_SHA, "civil fragment changed")
    return fragment, law.parse_blds(fragment, range(1, 690))


def bind_document(paragraphs, articles, code, needed):
    """Disambiguate repeated DOM IDs by the entire parsed heading and block ordinal."""
    headings = {}
    for index, block in enumerate(paragraphs):
        if "prov-article" not in block.classes:
            continue
        found = (law.HEADING.match(block.text) if code == "BLDS2015"
                 else other.HEADING.fullmatch(block.text))
        if found:
            number = int(found[1])
            require(number not in headings, "duplicate heading number")
            headings[number] = index
    require(list(headings) == list(articles), "article inventory drift")
    result = {}
    for number in sorted(needed):
        article = articles[number]
        start = headings[number]
        require(paragraphs[start] == article.heading, "heading mismatch")
        data = []
        limit = headings.get(number + 1, len(paragraphs))
        for k in range(start + 1, limit):
            item = paragraphs[k]
            if item.classes & law.SUBDIVISIONS or item.text.startswith(
                    law.RATIFICATION + other.HIEN_PHAP_RATIFICATION):
                break
            if item.text:
                data.append((k+1, item))
        lines = [x.text for _, x in data]
        require([x.id for _, x in data] == article.paragraph_ids and " ".join(lines) == article.text,
                "article reconstruction")
        result[code, number] = reference(
            lines, dict(heading_html_id=article.heading.id, heading_ordinal=start+1,
                        heading_sha256=law.evidence_hash(article.heading.text),
                        paragraph_ordinals=[k for k, _ in data]))
    return result


def fetch_html(code, needed):
    require(code in ("HP2013", "BLDS2015"), "unexpected source")
    url = HP.url if code == "HP2013" else law.BLDS_HTML
    for query in ("", "?tab=content", "?view=full"):
        effective = url + query
        try:
            req = Request(effective, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html"})
            with build_opener(other.NoRedirect).open(req, timeout=15) as response:
                require(response.geturl() == effective and response.status == 200, "unexpected response")
                raw = response.read(law.MAX_BYTES + 1)
            require(len(raw) <= law.MAX_BYTES, "oversized document")
            page = law.decode_html(raw)
            if code == "HP2013":
                fragment, articles = other.capture(page, HP.title, HP.articles)
                require(law.evidence_hash(fragment) == HP_FRAGMENT, "constitution drift")
            else:
                fragment, articles = civil(page)
            break
        except (OSError, ValueError) as exc:
            print(json.dumps(dict(source=code, variant=query, reason=type(exc).__name__,
                                  status=exc.code if isinstance(exc, HTTPError) else None)))
            if query == "?view=full":
                raise
    # Parse each document only once when collecting the target paragraph blocks.
    parser = law.ParagraphParser()
    parser.feed(fragment)
    parser.close()
    parser.finish()
    result = bind_document(parser.paragraphs, articles, code, needed)
    return result, dict(url=effective, sha256=sha256(raw).hexdigest(), bytes=len(raw),
                        fragment_sha256=law.evidence_hash(fragment), articles=len(articles),
                        edition=HP.number if code == "HP2013" else "91/2015/QH13")


def fetch_pdf(needed):
    suffix, expected = law.PDFS[criminal.EDITION]
    url = law.PDF_BASE + suffix
    raw = law.fetch(url)
    require(sha256(raw).hexdigest() == expected, "consolidated edition drift")
    end = 15 if max(needed) <= 16 else 250
    args = ["pdftohtml", "-f", "1", "-l", str(end), "-xml", "-stdout", "-i", "-noroundcoord", "-", "-"]
    proc = subprocess.run(args, input=raw, capture_output=True, check=True, timeout=30)
    require(not proc.stderr, "PDF extraction warning")
    articles = criminal.parse_pdf_xml(proc.stdout)
    require(str(max(needed)+1) in articles, "unbounded final article")
    for n, pin in law.ARTICLE_9_12_REFERENCE.items():
        require(law.evidence_hash(articles[str(n)].body) == pin, "bad independent PDF anchor")
    sources = {}
    for number in sorted(needed):
        article = articles[str(number)]
        lines = [law.nfc_spaces(x) for x in article.lines if x.strip()]
        require(" ".join(lines) == article.body, "PDF body mismatch")
        sources["BLHS2015", number] = reference(
            lines, dict(**article.locator, pages=article.pages, flags=sorted(article.parse_flags),
                        markers=article.markers))
    return sources, dict(url=url, sha256=expected, bytes=len(raw), edition=criminal.EDITION,
                         xml_sha256=sha256(proc.stdout).hexdigest(), pdf_pages_examined=[1, end])


def check_bundle(original, rows):
    require(len(original) == len(rows) == 85 and len({r["pointer_id"] for r in rows}) == 85,
            "pointer inventory")
    require(all(a["target"] == r["target"] and a["pointer_id"] == r["pointer_id"]
                and r["citation_allowed"] is False and r["review"] == "PENDING_REVIEW"
                for a, r in zip(original, rows, strict=True)), "changed binding")
    clauses = [r for r in rows if r["kind"] == "clause"]
    require(len(clauses) == 27, "incomplete clause coverage")
    matches = lambda r: all(c["comparison"] == "MATCH_NFC_WHITESPACE" for c in r["comparisons"])
    values = [x["comparison"] for r in rows for x in r["comparisons"]]
    require(len(values) == 161, "candidate inventory")
    return dict(pointers=len(rows), clauses=len(clauses), articles=len(rows)-len(clauses),
                comparisons=dict(Counter(values)), candidates=len(values),
                clauses_all_aligned=sum(matches(r) for r in clauses),
                clauses_any_aligned=sum(any(x["comparison"] == "MATCH_NFC_WHITESPACE"
                                            for x in r["comparisons"]) for r in clauses),
                pointers_all_aligned=sum(matches(r) for r in rows), citations_allowed=0)


def run(base):
    verify_plan(base / "02-planning")
    evidence = base / "03-knowledge/evidence"
    for name, pin in PINS.items():
        require(digest(checked_path(evidence, name)) == pin, "prior evidence drift")
    prior = load_json(evidence / "crosswalk-002/audit.json")["forward"]
    materials = law.source_data(base)
    hp = next(x for x in other.load_seed(base) if x["code"] == "HP2013")
    for item in hp["articles"]:
        materials["F-STATUTES"]["HP2013", int(item["article_number"])] = item["full_text"]
    sources, refs = {}, {}
    for code in ("BLDS2015", "HP2013", "BLHS2015"):
        needed = {int(x["locator"]["article"]) for x in prior if x["locator"]["code"] == code}
        dataset, meta = fetch_pdf(needed) if code == "BLHS2015" else fetch_html(code, needed)
        sources[code] = meta
        refs.update(dataset)
        print(json.dumps({"source": code, "requested_articles": len(needed)}))
    rows = []
    for item in prior:
        place = item["locator"]
        try:
            rows.append(compare_candidates(item, refs[exact_scope(place["code"], place["article"])],
                                           materials))
        except ValueError:
            print(json.dumps({"unresolved_target": item["target"]}))
            raise
    counts = check_bundle(prior, rows)
    return dict(owner="03", task="K07", status="PENDING_REVIEW",
                utc=datetime.now(timezone.utc).isoformat(), input_sha256=PINS, sources=sources,
                rules=["Offset Unicode [start_cp,end_cp) trong thân điều đã chuẩn NFC và gom khoảng trắng.",
                       "Đánh số khối từ 1, lấy cả hai đầu. HTML theo đoạn. PDF theo dòng trích xuất.",
                       "Offset ứng viên tính trên nguyên văn của mỗi nguồn trước chuẩn hóa.",
                       "Không suy hiệu lực, quyền sử dụng hoặc phê duyệt từ độ khớp."],
                counts=counts, rows=rows)


if __name__ == "__main__":
    base = Path.home() / ".codex/vietlaw-v3"
    value = run(base)
    output = base / "03-knowledge/evidence/subspans-003/audit.json"
    publish(output, value)
    require(load_json(output) == value, "readback")
    print(json.dumps(dict(sha256=digest(output), counts=value["counts"])))
