"""K06. Bind the promulgation order to review coordinates. No legal verdicts."""
from datetime import date, datetime, timedelta
from hashlib import sha256
from html import unescape
from pathlib import Path
import json
import re
from urllib.request import Request, build_opener

from . import official, supplement
from .recovery import checked_path, digest, load_json, require
from .special_laws import NoRedirect

ORDER = "https://congbaocdn.chinhphu.vn/CongBaoCP/VanBan/2024/12/43597/53617-1-20241537-153830-2024-l-ctn.pdf"
INDEX = "https://congbao.chinhphu.vn/cong-bao/cong-bao-so-1537-1538-ngay-30-12-2024-43596.htm"
ORDER_PAGE = "https://congbao.chinhphu.vn/van-ban/lenh-so-30-2024-l-ctn-43597.htm"
ORDER_SHA = "d350d9a9da3e3ea6e4240e265351455463b52926204fa13db0a933ae9067bfc5"
ROOT = "evidence/sources-017/"
REFERENCE_SHA = "3a34bbf337deb82a0857b9865a0221b803735853de17afd92a185c99994828af"
ANCHOR = "a2d59b9c8481603d368fd9298a8c5063d5eb27900eaf2e1ca86ff472e1da5752"
AMENDMENT = "2006becec8de118bb813a4e75f565c6ca55334ac7fb0a505891aa8c66969e3eb"
POINTS = {1: "abcdđ", 5: "abc", 6: "ab"}
CLOSED = dict(citation_allowed=False, train=False, release_eligible=False, human_verified=False)
CONDITIONS = {
    1: ["PROCEDURAL_STAGE", "UNFINISHED_AT_CUTOFF", "EXCEPTIONS_FOR_TIMELIMITS_OR_ENFORCEMENT"],
    2: ["CHAPTER_VI", "BENEFICIAL_RULE", "DATE_OF_PROMULGATION"],
    3: ["ACT_BEFORE_CUTOFF", "BENEFICIAL_RULE", "STAGE_AT_CUTOFF", "CHAPTER_III_OR_VI"],
    4: ["FINAL_JUDGMENT_DATE", "REVIEW_GROUNDS_AND_DATE", "EXCEPTION_CLAUSE_2"],
    5: ["SENTENCED_BEFORE_ORDER", "FINAL_JUDGMENT", "AGE_AT_ACT", "TERM_AND_TIME_SERVED",
        "ARTICLE_119_121_122_EXCEPTIONS"],
    6: ["SUSPENDED_SENTENCE_BEFORE_ORDER", "FINAL_JUDGMENT", "PROBATION_OVER_THREE_YEARS",
        "PROBATION_SERVED"],
    7: ["EXPLANATION_DUTY", "REVIEW_CLAUSES_5_AND_6"],
}


def _expect(value, message):
    if not value:
        raise ValueError(message)


def _stamp(value):
    _expect(type(value) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value), "civil date required")
    return date.fromisoformat(value)


def _position(day, anchor):
    middle = _stamp(anchor)
    return "BEFORE" if day < middle else "AFTER" if day > middle else "ON"


def route(clause, day, point=None):
    """Flag the relevant date to investigate. A date alone cannot select an applicable version."""
    _expect(type(clause) is int and clause in CONDITIONS, "unknown clause")
    _expect(point is None or type(point) is str and len(point) == 1
            and point in POINTS.get(clause, ""), "unknown point")
    when = _stamp(day)
    target = str(clause) + (":" + point if point else "")
    order = clause in (2, 5, 6)
    trigger = "2024-12-02" if order else None if clause == 7 else "2026-01-01"
    instruments = ["59/2024/QH15"]
    if order:
        instruments.append("30/2024/L-CTN")
    amendments = [9, 10] if clause == 6 else [9] if clause == 5 and point in (None, "c") else []
    conditions = list(CONDITIONS[clause])
    if amendments:
        conditions.append("ARTICLE_6_EXCEPTION")
        instruments.append("85/2025/QH15")
    return dict(target=target, day=day, trigger=trigger, relation=_position(when, trigger) if trigger else None,
                instruments=instruments, conditions=conditions, requires_clauses={4: [2, 3], 7: [5, 6]}.get(clause, []),
                amendment_checks=amendments, review_exception=bool(amendments),
                amendment_boundary=_position(when, "2025-07-01") if amendments else None,
                status="REVIEW_ONLY", **CLOSED)


def dates(order, issue):
    """Use the date in the operative document, independently checked against the issue index."""
    order, issue = map(official.nfc_spaces, (order, issue))
    title = "Luật Tư pháp người chưa thành niên"
    for term in ("Số: 30/2024/L-CTN", "Hà Nội, ngày ", "LỆNH Về việc công bố Luật",
                 "NAY CÔNG BỐ: " + title + " Đã được Quốc hội", "thông qua ngày ",
                 "CÔNG BÁO/Số 1537 + 1538/Ngày 30-12-2024"):
        _expect(order.count(term) == 1, "order identity drift")
    fmt = r"([0-9]{2} tháng [0-9]{2} năm [0-9]{4})"
    dated = re.search(r"Số: 30/2024/L-CTN Hà Nội, ngày " + fmt + " LỆNH", order)
    adopted = re.search(r"thông qua ngày " + fmt + r"\./\.", order)
    _expect(dated and adopted, "missing or ambiguous date")
    d, a = [datetime.strptime(m[1], "%d tháng %m năm %Y").date() for m in (dated, adopted)]
    _expect((d.isoformat(), a.isoformat()) == ("2024-12-02", "2024-11-30"), "date drift")
    entry = ("Số: 1537 + 1538 Ngày 30 tháng 12 năm 2024 MỤC LỤC Văn bản quy phạm pháp luật Trang "
             "CHỦ TỊCH NƯỚC Lệnh số 30/2024/L-CTN về việc công bố Luật. 02-12-2024 2 "
             "Văn bản quy phạm pháp luật QUỐC HỘI Luật số 59/2024/QH15 luật Tư pháp người chưa thành niên. "
             "(Đăng từ Công báo số 1537 + 1538 đến số 1539 + 1540) 30-11-2024 3")
    _expect(issue.count(entry) == 1, "gazette locator drift")
    return dict(order_date=d.isoformat(), adopted=a.isoformat(), gazette_date="2024-12-30",
                gazette_entry_sha256=official.evidence_hash(entry),
                order_page_sha256=official.evidence_hash(order), order_date_cp=list(dated.span(1)),
                adoption_date_cp=list(adopted.span(1)), gazette_order_page=2, gazette_law_page=3)


def partition(pages, offsets=None):
    """Bind clause and nested point extents, excluding headers, to original normalized PDF coordinates."""
    _expect(list(pages) == [10, 11, 12] and all(pages.values()), "page inventory")
    offsets = offsets if offsets is not None else {k: 0 for k in pages}
    text = " ".join(pages.values())
    _expect(text.startswith("Điều 179. Quy định chuyển tiếp 1. "), "article heading")
    spans = {}
    def slot(key, start, end):
        while end > start and text[end - 1].isspace():
            end -= 1
        ranges, pos, slices = [], 0, []
        for n, t in pages.items():
            i, j = max(start - pos, 0), min(end - pos, len(t))
            if i < j:
                slices.append(t[i:j])
                ranges.append(dict(page=n, printed_page=n + 1, start_cp=offsets[n] + i,
                                   end_cp=offsets[n] + j, sha256=official.evidence_hash(t[i:j])))
            pos += len(t) + 1
        _expect(key not in spans and slices and " ".join(slices) == text[start:end], "invalid extent")
        spans[key] = dict(ranges=ranges, sha256=official.evidence_hash(text[start:end]))
    # Exclude the article number in the heading. Keep offsets in the full block.
    clauses = re.compile(r"(?<!\S)([0-9]+)\. ")
    marks = list(clauses.finditer(text, len("Điều 179. Quy định chuyển tiếp ")))
    _expect([x[1] for x in marks] == list("1234567"), "clause sequence")
    for i, m in enumerate(marks, 1):
        stop = marks[i].start() if i < len(marks) else len(text)
        start = m.start()
        slot(str(i), start, stop)
        sub = list(re.finditer(r"(?<!\S)([a-zđ])\) ", text[start:stop]))
        _expect("".join(x[1] for x in sub) == POINTS.get(i, ""), "point sequence")
        for j, point in enumerate(sub, 1):
            slot(f"{i}:{point[1]}", start + point.start(), start + sub[j].start() if j < len(sub) else stop)
    return spans


def _prior(home):
    files = []
    for name, pin in [("anchors", ANCHOR), ("amendments", AMENDMENT)]:
        path = checked_path(home, f"evidence/supplement-007/{name}.json")
        require(digest(path) == pin, "wrong transition input")
        files.append(load_json(path))
    anchors, changes = files
    require(changes["links"]["LUAT592024:179"] == ["LUAT852025:3:9", "LUAT852025:3:10", "LUAT852025:6"],
            "amendment references")
    return anchors, changes


def _download(url):
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html,application/pdf"})
    with build_opener(NoRedirect).open(req, timeout=25) as response:
        require(response.status == 200 and response.geturl() == url, "gazette response")
        data = response.read(2_000_001)
    require(0 < len(data) <= 2_000_000, "unexpected size")
    return data


def capture(home):
    """Explicit public fetch. A source mismatch requires a new revision."""
    anchors, _ = _prior(home)
    landing = official.decode_html(_download(ORDER_PAGE))
    require(ORDER in landing, "order file not linked")
    index = official.decode_html(_download(INDEX))
    require("/van-ban/lenh-so-30-2024-l-ctn-43597/53617.htm" in index
            and "/van-ban/luat-so-59-2024-qh15-43598/53619.htm" in index, "unbound index")
    order = _download(ORDER)
    require(sha256(order).hexdigest() == ORDER_SHA, "order bytes changed")
    clock = dates(official.pdf_pages(order, "pdftotext", 1, 1)[1], unescape(re.sub(r"<[^>]+>", " ", index)))
    suffix, pin = official.PDFS["59/2024/QH15"]
    url = official.PDF_BASE + suffix
    raw = _download(url)
    require(sha256(raw).hexdigest() == pin == anchors["sources"]["LUAT592024"]["sha256"], "source changed")
    pages = {i: official.nfc_spaces(t) for i, t in official.pdf_pages(raw, "pdftotext", 10, 12).items()}
    bound = supplement.section(pages, "Điều 179. Quy định", "Luật này được Quốc hội")
    require(bound == anchors["locations"]["LUAT592024:179"]["span"], "historical coverage")
    content, offsets = {}, {}
    for r in bound["pages"]:
        n = r["page"]
        header = "CÔNG BÁO/Số 1539 + 1540/Ngày 30-12-2024"
        prefix = "12 " + header + " " if n == 11 else header + f" {n+1} "
        require(pages[n].startswith(prefix), "running header changed")
        offsets[n] = max(r["start_cp"], len(prefix))
        content[n] = pages[n][offsets[n]:r["end_cp"]]
    units = partition(content, offsets)
    clock_hits = {}
    for i in range(1, 8):
        parts = [pages[x["page"]][x["start_cp"]:x["end_cp"]] for x in units[str(i)]["ranges"]]
        clock_hits[str(i)] = " ".join(parts).count("ngày Luật này được công bố")
    require(list(clock_hits.values()) == [0, 1, 0, 0, 2, 2, 0], "promulgation references")
    return dict(index=INDEX, landing=ORDER_PAGE, pdf=ORDER, order_sha256=ORDER_SHA, law_url=url,
                law_sha256=pin, paragraphs=bound, dates=clock, references_by_clause=clock_hits,
                units=units, offsets="NFC, collapsed spaces, half-open codepoints within each original page",
                **CLOSED)


def verify(home):
    anchors, changes = _prior(home)
    ref = checked_path(home, ROOT + "order.json")
    require(digest(ref) == REFERENCE_SHA, "order capture drift")
    data = load_json(ref)
    require(data["order_sha256"] == ORDER_SHA and data["dates"]["order_date"] == "2024-12-02"
            and data["paragraphs"] == anchors["locations"]["LUAT592024:179"]["span"], "order verification")
    probes = []
    for key in data["units"]:
        label, _, point = key.partition(":")
        def boundary(day):
            return route(int(label), day, point or None)
        record = boundary(data["dates"]["order_date"])
        triggers = [record["trigger"] or "2024-12-02"]
        if record["amendment_checks"]:
            triggers.append("2025-07-01")
        for center in triggers:
            for delta in (-1, 0, 1):
                day = _stamp(center) + timedelta(days=delta)
                probes.append(dict(boundary(day.isoformat()), sampled_around=center, offset=delta))
    return dict(owner="03", status="PENDING_REVIEW", pins=[REFERENCE_SHA, ANCHOR, AMENDMENT],
                amendment_source=changes["sources"]["LUAT852025"], dates=data["dates"],
                units=data["units"], probes=probes, **CLOSED)


if __name__ == "__main__":
    print(json.dumps(verify(Path.home()/".codex/vietlaw-v3/03-knowledge"), ensure_ascii=False))
