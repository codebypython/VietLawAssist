"""Reconcile historical and inherited effective dates with public evidence."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .official import (
    LAW86_HTML, PDF_BASE, PDFS, compare, decode_html, fetch, html_fragment,
    nfc_spaces, pdf_pages, response_metadata,
)
from .penal_audit import seed_articles
from .recovery import checked_path, digest, load_json, publish
from .special_laws import DOCUMENTS, capture_gov

HIST = "https://vbpl.vn/van-ban/chi-tiet/bo-luat-hinh-su-so-100-2015-qh13--96122?view=full"
ORIGINAL = ("https://xaydungchinhsach.chinhphu.vn/"
            + DOCUMENTS["VBQPPL2025"].slug)
LAW87 = PDF_BASE + "2025/7/87-2025-qh15.pdf"
LAW87_SHA = "9611ab855396f3bf198578f5df9f162c8a23b46cdca6b4db604ea7f498174ea9"
HIST_FRAGMENT_SHA = "590ca010a40672a6d3f544ed42689955f61a8cb5362f810df6179b4d6e717f42"
HIST_KEYS = {91, 101}
VBQPPL_KEYS = {53, 54, 55, 57, 58, 71, 72}
HEAD = re.compile(r"Điều (\d+)\.\s+")


def boundary_days(value):
    center = date.fromisoformat(value)
    if center.isoformat() != value:
        raise ValueError("required YYYY-MM-DD date")
    return [(center + timedelta(days=offset)).isoformat() for offset in (-1, 0, 1)]


def select_missing_history(text):
    """Select complete bodies between structural heading lines."""
    current = None
    out = {}
    for line in text.splitlines():
        match = HEAD.match(line)
        if match:
            current = int(match[1])
            if current in HIST_KEYS:
                if current in out:
                    raise ValueError("duplicate historical heading")
                out[current] = []
        elif current in HIST_KEYS:
            out[current].append(line)
    selected = {key: nfc_spaces(" ".join(lines)) for key, lines in out.items()}
    if set(selected) != HIST_KEYS or not all(selected.values()):
        raise ValueError("missing historical article")
    return selected


def verify_row(code, article, official, candidate, url, location):
    result = compare(nfc_spaces(official), nfc_spaces(candidate))
    return {
        "code": code,
        "article": str(article),
        "comparison": result["comparison"],
        "official_sha256": sha256(nfc_spaces(official).encode()).hexdigest(),
        "seed_sha256": sha256(nfc_spaces(candidate).encode()).hexdigest(),
        "location": location,
        "url": url,
        "limitations": ["So sánh kỹ thuật. Cần duyệt bản áp dụng theo thời điểm và dữ kiện."],
        "publishable": False,
    }


def get(url):
    if url not in {HIST, ORIGINAL, LAW87}:
        raise ValueError("source URL outside this audit")
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept":"text/html,application/pdf"}), timeout=18) as response:
        if urlsplit(response.url).hostname != urlsplit(url).hostname:
            raise ValueError("changed source host")
        payload = response.read(25_000_001)
        if not payload or len(payload) > 25_000_000:
            raise ValueError("source size")
        return payload


def hist_reference():
    from .official import ParagraphParser
    raw = get(HIST)
    fragment = html_fragment(decode_html(raw))
    if sha256(fragment.encode()).hexdigest() != HIST_FRAGMENT_SHA:
        raise ValueError("historical HTML fragment changed")
    parser = ParagraphParser()
    parser.feed(fragment)
    parser.close()
    parser.finish()
    output = {}
    current = None
    for index, item in enumerate(parser.paragraphs):
        heading = HEAD.match(item.text) if "prov-article" in item.classes else None
        if heading:
            current = int(heading[1])
            if current in HIST_KEYS:
                if current in output:
                    raise ValueError("ambiguous historical heading")
                output[current] = (item, index, [])
        elif item.classes & {"prov-chapter", "prov-section", "prov-subsection"}:
            current = None
        elif current in HIST_KEYS and item.text:
            output[current][2].append(item)
    if set(output) != HIST_KEYS or any(not parts for _, _, parts in output.values()):
        raise ValueError("missing historical edition")
    return response_metadata(HIST, raw) | {"fragment_sha256": HIST_FRAGMENT_SHA}, output


def read_ocr(raw, number):
    png = subprocess.run(
        ["pdftoppm", "-f", str(number), "-l", str(number), "-r", "190",
         "-png", "-singlefile", "-"],
        input=raw, capture_output=True, check=True, timeout=15,
    ).stdout
    text = subprocess.run(["tesseract", "stdin", "stdout", "-l", "vie"],
                          input=png, capture_output=True, check=True, timeout=22).stdout
    return nfc_spaces(text.decode())


def law87_reference():
    raw = get(LAW87)
    if not raw.startswith(b"%PDF-") or sha256(raw).hexdigest() != LAW87_SHA:
        raise ValueError("signed scan identity")
    with ThreadPoolExecutor(max_workers=3) as pool:
        pages = dict(zip((9, 10, 11), pool.map(lambda n: read_ocr(raw, n), (9, 10, 11))))
    evidence = response_metadata(LAW87, raw)
    evidence["ocr"] = {str(n): sha256(t.encode()).hexdigest() for n, t in pages.items()}
    evidence["media"] = "signed PDF scan, OCR anchor checks only"
    for n, markers in {
        9: ["Điều 53", "Điều 54"],
        10: ["Điều 55", "Điều 57", "Điều 58", "Điều 72"],
        11: ["01 tháng 7 năm 2025", "Điều 3.", "chuyển tiếp"],
    }.items():
        missing = [m for m in markers if m not in pages[n]]
        if missing:
            evidence.setdefault("ocr_missing_anchors", {})[str(n)] = missing
    return evidence


def reconcile(base):
    p = base / "03-knowledge"
    profiles = load_json(p / "profiles.json")
    path = checked_path(base, profiles["profiles"]["P18"]["source_snapshot"]["path"])
    pin = profiles["profiles"]["P18"]["fixture_byte_sha256"]
    if digest(path) != pin:
        raise ValueError("P18 byte hash changed")
    foundation = Path(load_json(base / "02-planning/OWNERSHIP.json")["roots"]["foundation"])
    f_path = checked_path(foundation, profiles["profiles"]["F-STATUTES"]["source_snapshot"]["path"])
    if digest(f_path) != profiles["profiles"]["F-STATUTES"]["fixture_byte_sha256"]:
        raise ValueError("F seed byte hash changed")
    seed = {d["code"]: d for d in json.loads(f_path.read_text("utf-8-sig"))["documents"]}
    penalty = seed_articles(base)
    latest = load_json(p / "evidence/penal-audit/audit.json")
    latest_articles = {int(row["article"]): row for row in latest["rows"]}
    queue = load_json(p / "drafts/review-legal-001/queue.json")
    dates_changed = {(r["code"], int(r["article"])) for r in queue["records"]
                     if r["dates"] == "DIFFERENT_INHERITED_FIELDS"}
    known_dates = {("BLHS2015", n) for n in (250, 252)} | {("VBQPPL2025", n) for n in VBQPPL_KEYS}
    if dates_changed != known_dates:
        raise ValueError("unexpected inherited date inventory")

    with ThreadPoolExecutor(max_workers=4) as pool:
        historical = pool.submit(hist_reference)
        amendment = pool.submit(law87_reference)
        original = pool.submit(get, ORIGINAL)
        juvenile = pool.submit(fetch, PDF_BASE + PDFS["59/2024/QH15"][0])
        mhist, hist = historical.result()
        m87 = amendment.result()
        r64 = original.result()
        r59 = juvenile.result()

    _, vb = capture_gov(decode_html(r64), "64/2025/QH15", 72)
    if sha256(r59).hexdigest() != PDFS["59/2024/QH15"][1]:
        raise ValueError("juvenile law byte hash changed")
    lp = {k: nfc_spaces(v) for k, v in pdf_pages(r59, "pdftotext", 7, 11).items()}
    if not all(marker in " ".join(lp.values()) for marker in
               ("Bãi bỏ chương XII", "Điều 178.", "Điều 179.")):
        raise ValueError("juvenile legal anchors")

    l86 = fetch(LAW86_HTML)
    from .special_laws import GovernmentParser, government_body
    parser = GovernmentParser()
    parser.feed(government_body(decode_html(l86)))
    parser.close()
    parser.finish()
    tr = [q.text for q in parser.paragraphs if q.text.startswith(
        ("b) Quy định có lợi cho người phạm tội", "c) Quy định không có lợi cho người phạm tội"))]
    if len(tr) != 2 or "250" not in tr[0] or "252" not in tr[1]:
        raise ValueError("penal amendment transition anchors")

    seed_rows = {(code, int(item["article_number"])): item for code in seed
                 for item in seed[code]["articles"]}
    rows = []
    def inherited(code, n, db):
        result = db.execute("SELECT effective_date, source_doc FROM articles "
                            "WHERE law_code=? AND article_number=?", (code, n)).fetchone()
        return {"F": seed_rows[code, n].get("effective_from") or seed[code]["effective_from"],
                "P18": result[0] if result else None, "P18_source_doc": result[1] if result else None}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for n, (head, ordinal, parts) in sorted(hist.items()):
            r = verify_row("BLHS2015", n, " ".join(x.text for x in parts),
                           penalty[str(n)]["full_text"], HIST,
                           {"edition": "100/2015/QH13 bản ban hành", "heading_html_id": head.id,
                            "paragraph_range_zero_based": [ordinal + 1, ordinal + len(parts)]})
            r["limitations"].extend(["Đã bãi bỏ Chương XII từ 01/01/2026 theo Điều 177 và 178 Luật 59/2024.",
                                    "Đối chiếu điều khoản chuyển tiếp Điều 179 và bản từng thời kỳ."])
            r["inherited_dates"] = inherited("BLHS2015", n, db)
            r["boundary"] = "JUVENILE_CHAPTER"
            rows.append(r)
        for code, n in sorted(known_dates):
            if code == "BLHS2015":
                prior = latest_articles[n]
                row = {"code": code, "article": str(n),
                       "comparison": prior["body_comparison"]["comparison"],
                       "official_sha256": prior["official_normalized_body_sha256"],
                       "location": prior["location"], "url": latest["source"]["url"],
                       "limitations": ["Luật 86/2025 áp dụng từ 01/07/2025 có quy tắc chuyển tiếp.",
                                       "Điều 250 có cả nhánh có lợi và bất lợi. Điều 252 thuộc danh sách bất lợi.",
                                       "Phải so quy định cụ thể và ngày hành vi trước khi chọn bản."],
                       "boundary": "PENAL_AMENDMENT", "publishable": False}
            else:
                art = vb[n]
                row = verify_row(code, n, art.text, seed_rows[code, n]["full_text"], ORIGINAL,
                                 {"edition": "64/2025/QH15 nguyên bản", "article": n,
                                  "amendment_scan_pages": [9, 10, 11]})
                row["limitations"].extend(["Lấy ngày 01/04/2025 theo Điều 71 bản gốc và mốc sửa 01/07/2025.",
                                           "Đối chiếu Điều 3 Luật 87/2025. Bản scan OCR cần kiểm bằng mắt."])
                row["boundary"] = "LEGISLATION_AMENDMENT"
            row["inherited_dates"] = inherited(code, n, db)
            rows.append(row)
    boundaries = {
        "LEGISLATION_ORIGINAL": ["2025-04-01", "64/2025/QH15 Điều 71–72",
            ["Kiểm Luật 80/2015 (đã sửa) và quy định chuyển tiếp.",
             "Bắt đầu Luật 64, kiểm từng hồ sơ và văn bản theo Điều 72.",
             "Giữ phân loại chuyển tiếp cho hồ sơ/văn bản tồn tại từ trước mốc."]],
        "LEGISLATION_AMENDMENT": ["2025-07-01", "87/2025/QH15 Điều 1–3, bản ký trang 9–11",
            ["Luật 64 bản gốc cùng quy định chuyển tiếp theo từng loại hồ sơ.",
             "Bản sửa đổi có hiệu lực, phân nhánh theo Điều 3 của Luật 87.",
             "Ghim bản đã sửa hoặc nhánh chuyển tiếp, xác nhận thẩm quyền theo cấp."]],
        "PENAL_AMENDMENT": ["2025-07-01", "86/2025/QH15 Điều 3–4",
            ["Kiểm ngày hành vi, chọn bản tại thời điểm và xét quy định mới có lợi.",
             "Kiểm Điều 4 theo ngày hành vi, điều khoản, tình trạng tố tụng.",
             "Bản sửa cho hành vi mới. Hành vi trước mốc dùng nhánh Điều 4."]],
        "JUVENILE_CHAPTER": ["2026-01-01", "59/2024/QH15 Điều 177–179",
            ["Kiểm phiên bản Chương XII và giai đoạn tố tụng theo thời điểm.",
             "Bãi bỏ Chương XII. Kiểm các trường hợp chuyển tiếp Điều 179.",
             "Áp dụng khung tư pháp người chưa thành niên và nhánh chuyển tiếp, gồm mốc riêng 2028."]],
        "JUVENILE_EXCEPTIONS": ["2028-01-01", "59/2024/QH15 Điều 178 khoản 2, Điều 179",
            ["Khoản 2 Điều 178 định hiệu lực riêng cho Điều 139 và khoản 1–2 Điều 162.",
             "Kiểm điều kiện áp dụng quy định riêng và Điều 179.",
             "Rà hậu quả tố tụng theo điều khoản và trường hợp chuyển tiếp."]],
    }
    return {
        "status": "PENDING_REVIEW", "owner": "03",
        "rows": rows, "counts": dict(Counter(r["comparison"] for r in rows)),
        "boundaries": {key: {"basis": label, "cases": [
            {"date": stamp, "check": rule} for stamp, rule in zip(boundary_days(value), rules, strict=True)
        ]} for key, (value, label, rules) in boundaries.items()},
        "sources": {"historical": mhist, "nq87": m87,
                    "law64": response_metadata(ORIGINAL, r64),
                    "law86": response_metadata(LAW86_HTML, l86) | {
                        "transition_clause_normalized_sha256": [sha256(t.encode()).hexdigest() for t in tr]},
                    "law59": response_metadata(PDF_BASE + PDFS["59/2024/QH15"][0], r59) | {
                        "page_normalized_sha256": {str(k): sha256(v.encode()).hexdigest() for k,v in lp.items()}},
                    "consolidated": latest["source"]},
    }


def main():
    base = Path.home() / ".codex/vietlaw-v3"
    result = reconcile(base)
    publish(base / "03-knowledge/evidence/time-matrix-002/audit.json", result)
    print(json.dumps({"status": result["status"], "keys": len(result["rows"]),
                      "counts": result["counts"]}))


if __name__ == "__main__":
    main()
