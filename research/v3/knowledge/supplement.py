"""Resolve missing K07 links with article-level provenance and bounded public spans.

Retain only fingerprints, section coordinates and review metadata. No citation authorization.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import re

from . import official as law, subspans, special_laws as special, time_matrix as dates
from .recovery import checked_path, digest, load_json, require

PINS = {
    "routes": ("routes-006/routes.json", "63b3815f04506343eb42fa17d50b47a9de365f211b423af2b8aebde1cd4eb880"),
    "spans": ("subspans-003/audit.json", "e947b05f0ce9cfc46e278e40b30f8a560e6e36050123891dba6b86ebe01d80ff"),
    "units": ("source-units-003/audit.json", "f5d390254428a7e8c3449a8e44c563d11771fc8112f8e42f33cdb42bdad899c1"),
    "dates": ("time-matrix-002/audit.json", "639e629015d6d46a10ef411f24ec6f70f5f86985b8fb74c8e1a1d66cb07e2567"),
    "official": ("official-recheck/official-evidence.json", "3741bedac8367cf1b5e49a7377c1c7feff438665e58f4278309109f86b6a0ff5"),
}
HASH = law.evidence_hash
TWENTY = {
    "BLDS2015": {21: ("2","3","4"), 117: ("1","2"), 584: ("1","2"), 620: ("2",), 644: ("2",)},
    "BLHS2015": {7: ("2","3"), 9: ("1",), 10: ("1","2"), 11: ("1","2"), 12: ("1","2")},
    "HP2013": {16: ("1","2")},
}
EXTRA = {"LUAT122017:1:2", "LUAT122017:1:3", "LUAT592024:177", "LUAT592024:178",
         "LUAT592024:179", "LUAT862025:3", "LUAT862025:4", "VBQPPL2025:2"}


def inputs(owner):
    result = {}
    for key, (name, pin) in PINS.items():
        path = checked_path(owner / "evidence", name)
        require(digest(path) == pin, "source index drift " + key)
        result[key] = load_json(path)
    return result


def additional(routes):
    need = {f"{code}:{n}:{cl}" for code, articles in TWENTY.items()
            for n, clauses in articles.items() for cl in clauses}
    flat = [(r["id"], v) for r in routes["academic_to_k06"] for v in r["candidates"]]
    require(len(flat) == 82 and len({v["target"] for _, v in flat}) == 77, "inventory mismatch")
    result = {}
    editions = {"LUAT122017":"12/2017/QH14", "LUAT862025":"86/2025/QH15", "LUAT592024":"59/2024/QH15"}
    for note, item in flat:
        key = item["target"]
        code = key.split(":")[0]
        require(item["citation_allowed"] is False and item["status"] == "PENDING_HUMAN_REVIEW"
                and item["instrument"] == editions.get(code, code), "unauthorized or invalid target")
        if key in EXTRA:
            require(item["queue"] is None and item["resolution"] == "UNRESOLVED_NO_QUEUE_ITEM",
                    "expected unassigned item")
        elif key in need:
            require(item["resolution"] == "ARTICLE_QUEUE_ITEM_ONLY"
                    and item["queue"]["target"] == key.rsplit(":", 1)[0], "wrong article")
        else:
            require(item["resolution"] == "EXACT_QUEUE_ITEM" and item["queue"]["target"] == key,
                    "not an exact target")
            continue
        require(key not in result, "repeated target")
        result[key] = (note, item)
    require(result.keys() == need | EXTRA, "not all expected subspans found")
    return result


def clause(lines, number):
    """Keep PDF detached '2.' with its text while preserving original line coordinates."""
    require(lines and all(v and v == law.nfc_spaces(v) for v in lines), "dirty blocks")
    starts = []
    for i, text in enumerate(lines):
        label = re.match(r"^(\d+)\.(?: |$)", text)
        if label:
            require(label[1] == str(len(starts)+1), "unexpected label")
            starts.append(i)
    require(number in {str(i+1) for i in range(len(starts))}, "missing label")
    ends = starts[1:] + [len(lines)]
    for a, b in zip(starts, ends):
        require(not (a+1 == b and re.fullmatch(r"\d+\.", lines[a])), "empty label")
    idx = int(number)-1
    a, b = starts[idx], ends[idx]
    article = " ".join(lines)
    content = " ".join(lines[a:b])
    start = sum(len(v)+1 for v in lines[:a])
    require(article[start:start+len(content)] == content and content.startswith(number+". "), "offset")
    return dict(blocks=[a+1, b], start_cp=start, end_cp=start+len(content),
                detached_label=lines[a] == number+".", sha256=HASH(content), article_sha256=HASH(article))


def section(pages, first, stop):
    """Inclusive start, exclusive stop within the sequence of normalized pages."""
    require(pages and list(pages) == list(range(min(pages), max(pages)+1))
            and all(v and law.nfc_spaces(v) == v for v in pages.values()), "page gap")
    text = " ".join(pages.values())
    require(text.count(first) == text.count(stop) == 1, "ambiguous section markers")
    a, b = text.index(first), text.index(stop)
    require(a+len(first) < b, "bad interval")
    while text[b-1] == " ":
        b -= 1
    ranges = []
    pos = 0
    for n, page in pages.items():
        left, right = max(a-pos, 0), min(b-pos, len(page))
        if left < right:
            ranges.append(dict(page=n, start_cp=left, end_cp=right, page_sha256=HASH(page),
                               sha256=HASH(page[left:right])))
        pos += len(page)+1
    require(" ".join(pages[r["page"]][r["start_cp"]:r["end_cp"]] for r in ranges) == text[a:b],
            "incomplete slice")
    return dict(start_page=ranges[0]["page"], end_page=ranges[-1]["page"],
                pages=ranges, sha256=HASH(text[a:b]))


def existing(code, data):
    needed = TWENTY[code]
    refs, meta = (subspans.fetch_pdf(needed) if code == "BLHS2015"
                  else subspans.fetch_html(code, needed))
    before = data["spans"]["sources"][code]
    check = "sha256" if code == "BLHS2015" else "fragment_sha256"
    require(meta[check] == before[check] and before["edition"] == meta["edition"], "version changed")
    old = {r["target"]: r for r in data["spans"]["rows"]}
    spans = {}
    for n, clauses in needed.items():
        article = f"{code}:{n}"
        ref = refs[code, n]
        location = ref["location"]
        require(not location.get("flags"), "flagged parsing")
        prev = data["units"]["locations"].get(article)
        for label in clauses:
            key = article+":"+label
            span = clause(ref["lines"], label)
            if prev:
                require(prev["article_sha256"] == span["article_sha256"], "article drift")
            if key in old:
                require(all(span[k] == v for k, v in old[key]["official"].items()), "earlier locator drift")
            spans[key] = dict(method="NUMBERED_BLOCKS", location=location, span=span,
                              prior_span_match=key in old, prior_unit_article_match=bool(prev))
    return code, meta, spans


def government(code, data):
    amendment = code == "LUAT862025"
    previous = data["dates"]["sources"]["law86" if amendment else "law64"]
    url = law.LAW86_HTML if amendment else dates.ORIGINAL
    require(previous["url"] == url, "unexpected URL")
    raw = law.fetch(url) if amendment else dates.get(url)
    html = law.decode_html(raw)
    fragment = special.government_body(html)
    parser = special.GovernmentParser()
    parser.feed(fragment)
    parser.close()
    parser.finish()
    paragraphs = parser.paragraphs
    meta = dict(url=url, sha256=sha256(raw).hexdigest(), bytes=len(raw), fragment_sha256=HASH(fragment),
                edition="86/2025/QH15" if amendment else "64/2025/QH15")
    if amendment:
        require(HASH(fragment) == "5dae2b42efd89d8d4e4256f76a8bae78656b46d1197310b30e6509937a502144",
                "86 amendment page changed")
        bounds = [(3, "Điều 3. Hiệu lực thi hành", "Điều 4. Điều khoản chuyển tiếp"),
                  (4, "Điều 4. Điều khoản chuyển tiếp", "Luật này được Quốc hội")]
    else:
        require(HASH(fragment) == data["units"]["sources"][code]["fragment_sha256"], "64 page changed")
        _, articles = special.capture_gov(html, meta["edition"], 72)
        bounds = [(2, articles[2].heading.text, articles[3].heading.text)]
    result = {}
    for n, head, stop in bounds:
        starts = [i for i, p in enumerate(paragraphs) if p.text == head]
        ends = [i for i, p in enumerate(paragraphs) if p.text.startswith(stop)]
        require(len(starts) == len(ends) == 1 and starts[0]+1 < ends[0], "heading boundary")
        a, b = starts[0], ends[0]
        blocks = [p.text for p in paragraphs[a+1:b] if p.text]
        if amendment and n == 4:
            require(set(previous["transition_clause_normalized_sha256"]) <= {HASH(t) for t in blocks},
                    "missing favorable/adverse temporal rule")
        body = " ".join(blocks)
        if not amendment:
            require(articles[n].text == body, "body incomplete")
        result[f"{code}:{n}"] = dict(method="GOVERNMENT_HTML", location=dict(
            heading_ordinal=a+1, next_heading_or_signature_ordinal=b+1, heading_sha256=HASH(head)),
            span=dict(sha256=HASH(body), length_cp=len(body), blocks=len(blocks)))
    return code, meta, result


def signed(code, data):
    juvenile = code == "LUAT592024"
    edition = "59/2024/QH15" if juvenile else "12/2017/QH14"
    suffix, pin = law.PDFS[edition]
    try:
        raw = law.fetch(law.PDF_BASE + suffix)
    except TimeoutError:
        print("Retrying signed PDF after read timeout", edition)
        raw = law.fetch(law.PDF_BASE + suffix)
    require(sha256(raw).hexdigest() == pin == data["official"]["official_pdf"][edition]["sha256"],
            "signed file changed")
    meta = dict(edition=edition, url=law.PDF_BASE+suffix, bytes=len(raw), sha256=pin)
    if juvenile:
        pages = {n:law.nfc_spaces(t) for n,t in law.pdf_pages(raw, "pdftotext", 7, 12).items()}
        for n, expected in data["dates"]["sources"]["law59"]["page_normalized_sha256"].items():
            require(HASH(pages[int(n)]) == expected, "text extractor drift")
        boundaries = [("177", "Điều 177. Sửa đổi", "Điều 178. Hiệu lực", (7,9)),
                      ("178", "Điều 178. Hiệu lực", "Điều 179. Quy định", (9,10)),
                      ("179", "Điều 179. Quy định", "Luật này được Quốc hội", (10,12))]
    else:
        pages = {p:dates.read_ocr(raw, p) for p in (1,2)}
        # OCR is used only to locate images, never as the citation or verified text.
        markers = []
        for label, pattern, p in [(2, r"2\. Sửa .{1,28}Điều[. ]9 như sau", 1),
                                  (3, r"3\. Sửa .{1,28}khoản 2 Điều 12 như sau", 2),
                                  (4, r"4\. Sửa .{1,28}Điều 14 như sau", 2)]:
            matches = re.findall(pattern, pages[p])
            require(len(matches) == 1, f"review OCR boundary {label}")
            markers.append(matches[0])
        boundaries = [("1:2", markers[0], markers[1], (1,2)), ("1:3", markers[1], markers[2], (2,2))]
    found = {}
    for key, first, stop, pair in boundaries:
        span = section(pages, first, stop)
        require((span["start_page"],span["end_page"]) == pair, "unexpected page interval")
        found[f"{code}:{key}"] = dict(method="PDF_TEXT" if juvenile else "SCAN_OCR_LOCATOR_ONLY",
            location=dict(pages=list(range(pair[0], pair[1]+1)), includes_page_furniture=True),
            span=span, exact_legal_text=False)
    return code, meta, found


def collect(owner):
    data = inputs(owner)
    needed = additional(data["routes"])
    by_code, records = {}, {}
    tasks = [(existing,c) for c in TWENTY] + [(government,"VBQPPL2025"), (government,"LUAT862025"),
                                            (signed,"LUAT122017"), (signed,"LUAT592024")]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for job in [pool.submit(fn, code, data) for fn, code in tasks]:
            code, meta, spans = job.result()
            require(not records.keys() & spans.keys(), "duplicate span")
            by_code[code] = meta
            records.update(spans)
    require(records.keys() == needed.keys(), "missing public locator")
    return dict(inputs={k:v[1] for k,v in PINS.items()}, sources=by_code, locations=records,
                counts=dict(Counter(v["method"] for v in records.values())),
                state="PENDING_HUMAN_REVIEW", citation_allowed=False, release_eligible=False,
                human_verified=False, training_allowed=False)


if __name__ == "__main__":
    import os
    from .recovery import publish, verify
    base = Path.home()/".codex/vietlaw-v3"
    verify(Path.cwd(), base)
    os.environ["OMP_THREAD_LIMIT"] = "2"
    owner = base/"03-knowledge"
    findings = collect(owner)
    publish(owner/"evidence/supplement-007/anchors.json", findings)
    print(findings["counts"])
