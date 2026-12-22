"""Join new public-source evidence to an immutable, unapproved legal queue."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .recovery import digest, load_json, require, checked_path, publish, verify_plan

PIN = re.compile("[a-f0-9]{64}")
SOURCES = ("admin-law-002", "sector-002", "decrees-002", "time-matrix-002")
HISTORY = "OFFICIAL_BODY_ABSENT"
CALENDAR = "DIFFERENT_INHERITED_FIELDS"


def key(row):
    return row["code"] + ":" + str(row["article"])


def verify_calendar(matrix):
    require(matrix, "missing calendar")
    for event in matrix.values():
        cases = event["cases"]
        dates = [date.fromisoformat(case["date"]) for case in cases]
        require(len(dates) == 3 and all(case["check"] for case in cases)
                and dates == [dates[1] + timedelta(days=n) for n in (-1, 0, 1)],
                "missing boundary case")
    return len(matrix) * 3


def check_evidence(row):
    require(not any(row.get(k) for k in ("publishable", "human_verified", "human_reviewed",
                                        "citation_allowed", "verified_for_citation")), "approval")
    require(row.get("limitations") and isinstance(row["comparison"], str), "missing limitations")
    url = row.get("url")
    if url:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        require(parsed.scheme == "https" and parsed.netloc == host and (
            host in ("vbpl.vn", "chinhphu.vn") or host.endswith((".gov.vn", ".chinhphu.vn", ".vbpl.vn"))
        ), "non-government locator")
    if row["comparison"] == "NO_PIN":
        require(not row.get("official_sha256"), "unexpected digest")
        return False
    require(url and row["location"] and PIN.fullmatch(row["official_sha256"] or ""),
            "incomplete locator")
    return True


def group_by_evidence(rows):
    groups = defaultdict(list)
    for row in rows:
        if "audit" in row:
            groups[(row["audit"], row["evidence"].get("url") or row["code"])].append(key(row))
    return dict(groups)


def merge(prior, audits):
    pending = {key(r): r for r in prior}
    require(len(pending) == len(prior) and all(r["publishable"] is False for r in prior),
            "altered baseline")
    wanted = {k for k, r in pending.items() if r["alignment"] in (HISTORY, "NO_PIN")
              or r["dates"] == CALENDAR}
    records, seen = {}, set()
    new, historic, dates = 0, 0, 0
    gaps = []
    for audit, rows in audits.items():
        require(audit in SOURCES, "unexpected audit")
        for item in rows:
            k = key(item)
            require(k in wanted and k not in seen, "missing or repeated legal key")
            seen.add(k)
            base = pending[k]
            date_check = base["dates"] == CALENDAR
            history = base["alignment"] == HISTORY
            require((audit == "time-matrix-002") == (date_check or history), "scope mismatch")
            found = check_evidence(item)
            if not found:
                gaps.append(k)
            dates += date_check
            historic += history and found
            new += base["alignment"] == "NO_PIN" and found
            scope = "HISTORICAL_ONLY" if history else "DATE_REVIEW" if date_check else "PUBLIC_SOURCE"
            records[k] = dict(base, audit=audit, scope=scope, evidence=item,
                              locator_found=found, citation_allowed=False, priority=1 if (
                                  not found or history or date_check or item.get("title_review")
                                  or "REVIEW_REQUIRED" in item["comparison"]
                                  or item["comparison"] == "DIFF_TRAILING_CLAUSE_OMITTED"
                              ) else 2)
    require(wanted == seen, "incomplete reconciliation")
    out = sorted([records.get(k, dict(x, citation_allowed=False)) for k, x in pending.items()],
                 key=lambda x: (x["priority"], key(x)))
    return dict(keys=len(out), new_locators=new, historical_locators=historic, date_checks=dates,
                publishable=0, unresolved_keys=sorted(gaps), records=out,
                by_priority=dict(Counter(str(r["priority"]) for r in out)),
                additional_comparisons=dict(Counter(
                    r["evidence"]["comparison"] for r in out if r.get("scope") == "PUBLIC_SOURCE")),
                status="PENDING_REVIEW", owner="03")


def decree_cases(evidence):
    from datetime import timedelta
    item = evidence["transition_282"]
    require(item["replacement"] == "144/2021/NĐ-CP" and len(item["rules"]) == 3
            and PIN.fullmatch(item["pdf_sha256"]), "transition evidence")
    rows = {}
    for key, start, expected, purpose, tests in [
        ("ND282", "effective_from", "2025-12-15", "Điều 69–70, hiệu lực chung", [
            "Kiểm quy định cũ, phạm vi và phần bị bãi bỏ trước đó.",
            "Xét thời điểm kết thúc, tiếp diễn hoặc khiếu nại quyết định cũ theo Điều 70.",
            "Tách nhánh chuyển tiếp theo dữ kiện, kiểm riêng Điều 14."]),
        ("ND282_ART14", "article_14_effective_from", "2026-01-01", "Hiệu lực riêng Điều 14", [
            "Chưa áp dụng mốc riêng Điều 14, kiểm căn cứ ở ngày hành vi.",
            "Rà Điều 14 theo mốc riêng và đối chiếu chuyển tiếp.",
            "Kiểm hành vi mới, tiếp diễn và văn bản sửa đổi."])
    ]:
        require(item[start] == expected, "unexpected effective date")
        base = date.fromisoformat(expected)
        rows[key] = dict(basis="Nghị định 282/2025/NĐ-CP, trang 95 · " + purpose,
                         cases=[dict(date=(base + timedelta(days=i-1)).isoformat(), check=text)
                                for i, text in enumerate(tests)])
    return rows


def build(root, supplements=None):
    verify_plan(root.parent / "02-planning")
    fingerprint = {}

    def source(name):
        file = checked_path(root, name)
        fingerprint[name] = digest(file)
        return load_json(file)

    baseline = source("drafts/review-legal-001/queue.json")
    for name, pin in baseline["source_fingerprints"].items():
        require(digest(checked_path(root, name)) == pin, "baseline drift")
    require(len(baseline["records"]) == 882 and baseline["status"] == "PENDING_REVIEW",
            "baseline count")
    payloads = {}
    for name in SOURCES:
        obj = source("evidence/" + name + "/audit.json")
        require((obj.get("owner") == "03" or (
            name == "decrees-002" and "owner" not in obj and obj.get("task") == "K06"
            and len(obj["rows"]) == 10 and fingerprint["evidence/decrees-002/audit.json"]
            == "98f432a8239bf1dcbdbdbcbac6225da30261669517a7de85f66076a89083a42a"
        )) and obj["status"] == "PENDING_REVIEW",
            "unrecognized audit")
        payloads[name] = obj
    for name, filename in (supplements or {}).items():
        extra = source("evidence/" + name + "/" + filename)
        require(extra.get("owner") == "03" and extra.get("status") == "PENDING_REVIEW",
                "invalid supplementary audit")
        old = {key(r): r for r in payloads[name]["rows"]}
        changes = set()
        for r in extra["rows"]:
            k = key(r)
            require(k in old and k not in changes, "supplement key")
            changes.add(k)
            if old[k]["comparison"] == "NO_PIN" and check_evidence(r):
                old[k] = r
        payloads[name]["rows"] = list(old.values())
    matrix = {**payloads["time-matrix-002"]["boundaries"],
              **decree_cases(payloads["decrees-002"])}
    count = verify_calendar(matrix)
    q = merge(baseline["records"], {name: item["rows"] for name, item in payloads.items()})
    require(len([r for r in q["records"] if "audit" in r]) == 50 and q["date_checks"] == 9,
            "incomplete coverage")
    links = source("evidence/crosswalk-002/audit.json")
    require(links["counts"]["citations_allowed"] == 0 and len(links["forward"]) == 85,
            "unexpected academic state")
    lookup = {key(r): r for r in q["records"]}
    for entry in links["forward"]:
        require(entry["citation_allowed"] is False, "link approval")
        row = lookup[key(entry["locator"])]
        row.setdefault("academic_links", []).append(entry["pointer_id"])
    q.update(calendar=matrix, boundary_cases=count,
             decree_282=payloads["decrees-002"]["transition_282"], source_fingerprints=fingerprint,
             baseline_counts=baseline["by_signal"], academic_links=links["counts"],
             limits=["Lưu riêng tín hiệu gốc, đối chiếu bổ sung và bản lịch sử.",
                     "Vị trí hoặc SHA của bản OCR chỉ hỗ trợ rà trang, cần kiểm văn bản gốc.",
                     "Phải duyệt thời điểm, căn cứ, hiệu lực từng khoản và quyền trước khi trích."])
    for name, expected in fingerprint.items():
        require(digest(checked_path(root, name)) == expected, "changed during reconciliation")
    return q


def review_table(queue):
    from .audit_report import table
    # Incoming labels, URLs and identifiers are escaped by table().
    rows = []
    for r in queue["records"]:
        info = r.get("evidence", {})
        rows.append((r["priority"], key(r), r["alignment"], info.get("comparison", "—"),
                     r.get("scope", "—"), len(r.get("academic_links", [])),
                     info.get("url") or "—"))
    return table(["Ưu tiên", "Điều", "Lượt 001", "Lượt 002", "Phạm vi", "Liên kết", "Nguồn bổ sung"], rows)


def worklist(queue):
    from .audit_report import table
    followup, dates = [], []
    for row in queue["records"]:
        if "audit" not in row:
            continue
        entry = row["evidence"]
        followup.append((key(row), entry["comparison"], row["scope"] + (
            " · Kiểm lại tiêu đề" if entry.get("title_review") else ""),
                         json.dumps(entry.get("location"), ensure_ascii=False) if entry.get("location") else "Chưa ghim",
                         " ".join(entry["limitations"]) if isinstance(entry["limitations"], list)
                         else entry["limitations"]))
    for event in queue["calendar"].values():
        dates.append((event["basis"], *(c["date"] + " · " + c["check"] for c in event["cases"])))
    gaps = escape(", ".join(queue["unresolved_keys"]) or "Không còn mục thiếu vị trí trong lô")
    return f"""<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>Rà luật · 002</title><style>
body{{margin:2rem auto;max-width:84rem;padding:0 1.4rem;font:16px/1.5 system-ui;color:#193944}}
a{{color:#006353}}td,th{{padding:.6rem;text-align:left;vertical-align:top;min-width:7rem;overflow-wrap:anywhere}}
table{{width:100%;font-size:.91rem;border-collapse:collapse}}tr:nth-child(even){{background:#eef5ef}}
th{{position:sticky;top:0;color:white;background:#155852}}.scroll{{overflow:auto;max-height:66vh}}
h1,h2{{line-height:1.2}}.warn{{color:#884908}}@media print{{.scroll{{max-height:none;overflow:visible}}}}
</style><body><p>VIETLAWASSIST · 03 / K06 + K07</p>
<h1>Đối chiếu luật cho người duyệt</h1>
<p>Đã xếp {queue['keys']} khóa. Chưa cho phép trích dẫn. Dùng Ctrl+F để tìm mã văn bản và số điều.
Ưu tiên 1 gồm bản lịch sử, ngày mâu thuẫn, trang OCR, khoảng trống và nghi vấn thiếu khoản.</p>
<p><a href="queue.json">Tải bản đối chiếu có SHA</a> · <a href="#all">Danh mục đầy đủ</a></p>
<p class="warn">Chưa ghim được vị trí ở lượt bổ sung · {gaps}</p>
<h2>Kiểm mốc trước, đúng và sau ngày thay đổi</h2>
{table(["Căn cứ cần rà", "Trước", "Đúng ngày", "Sau"], dates)}
<h2>Các trường hợp rà thêm</h2><p>HISTORICAL_ONLY chỉ phục vụ tình huống quá khứ.
DATE_REVIEW giữ nguyên xung đột ngày. PUBLIC_SOURCE nêu kết quả khảo sát nguồn công khai.
Đối chiếu lại văn bản gốc và sửa đổi. Ghi quyết định theo ngày sự kiện, điều khoản chuyển tiếp, phiên bản,
mã chứng cứ quyền và băm nội dung đã duyệt. Hai người lập phiếu riêng.</p>
{table(["Khóa", "Đối chiếu", "Phạm vi", "Vị trí", "Điểm cần kiểm"], followup)}
<h2 id="all">Toàn bộ khóa và số liên kết học liệu</h2>
<p>Gạch ngang ở lượt 002 nghĩa là ngoài phạm vi rà bổ sung. Số liên kết là số con trỏ học liệu chờ xác nhận.</p>
{review_table(queue)}</body></html>"""


def packets(queue, pointers, width=16):
    from .intake import review_digest
    require(1 <= width <= 32, "invalid batch size")
    batches = []
    for task, records in (("K06", queue["records"]), ("K07", pointers)):
        ids, groups = set(), defaultdict(list)
        for row in records:
            identifier = key(row) if task == "K06" else row["pointer_id"]
            require(identifier not in ids, "duplicate review subject")
            ids.add(identifier)
            priority = row.get("priority", 1)
            groups[priority].append(dict(
                task=task, id=identifier, item_sha256=review_digest(row),
                target=row.get("target", identifier), priority=priority,
                pending=row.get("gaps", [row.get("scope", row.get("alignment"))]),
                edition=None, official_locator=None, article_span_sha256=None,
                applicable_from=None, applicable_to_exclusive=None, transition_rule=None,
                legal_analysis=None, rights_evidence=None, outcome=None, minutes=None,
                person_id=None, role=None, signed_utc=None, proof=None))
        for priority in sorted(groups):
            rows = groups[priority]
            for i in range(0, len(rows), width):
                batches.append(dict(batch=f"{task}-{priority}-{i // width + 1:03d}",
                                    items=rows[i:i+width]))
    return batches


def generate(root, dest, supplements=None):
    import os
    from uuid import uuid4
    from .recovery import no_links, check_files
    require(dest.parent == root / "drafts" and re.fullmatch("review-legal-[0-9]{3,}", dest.name),
            "invalid target")
    no_links(dest)
    require(not os.path.lexists(dest), "attempt exists")
    queue = build(root, supplements)
    refs = load_json(root / "evidence/crosswalk-002/audit.json")
    require(digest(root / "evidence/crosswalk-002/audit.json") ==
            queue["source_fingerprints"]["evidence/crosswalk-002/audit.json"], "changed pointers")
    batches = packets(queue, refs["forward"])
    staging = dest.with_name(".review-" + uuid4().hex)
    no_links(staging)
    staging.mkdir()
    publish(staging / "queue.json", queue)
    with (staging / "REVIEW.html").open("xb") as fp:
        fp.write(worklist(queue).encode())
        fp.flush()
        os.fsync(fp.fileno())
    for slot in ("A", "B"):
        for page in batches:
            publish(staging / slot / (page["batch"] + ".json"),
                    dict(page, slot=slot, state="PENDING", approval=False,
                         queue_sha256=digest(staging / "queue.json"),
                         academic_sha256=queue["source_fingerprints"]["evidence/crosswalk-002/audit.json"]))
    inventory = [dict(path=path.relative_to(staging).as_posix(), bytes=path.stat().st_size,
                      sha256=digest(path)) for path in sorted(staging.rglob("*")) if path.is_file()]
    count = sum(len(page["items"]) for page in batches)
    require(count == 967, "incomplete worklist")
    summary = dict(items=count, slots=2, review_fields=count * 2,
                   batches_per_slot=len(batches), status="PENDING_REVIEW",
                   human_signatures=0, approved=0)
    publish(staging / "BATCHES.json", dict(summary, files=inventory))
    check_files(staging, inventory)
    staging.rename(dest)
    check_files(dest, inventory)
    return dict(summary, by_priority=queue["by_priority"], extra=queue["additional_comparisons"],
                gaps=queue["unresolved_keys"], queue_sha256=digest(dest / "queue.json"),
                manifest_sha256=digest(dest / "BATCHES.json"))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attempt", required=True)
    parser.add_argument("--decree-supplement", choices=["audit-2.json", "audit-final.json"])
    options = parser.parse_args()
    require(re.fullmatch("[0-9]{3,8}", options.attempt), "attempt number")
    where = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    supplements = {"admin-law-002": "audit-2.json"}
    if options.decree_supplement:
        supplements["decrees-002"] = options.decree_supplement
    print(json.dumps(generate(where, where / "drafts" / ("review-legal-" + options.attempt),
                              supplements)))
