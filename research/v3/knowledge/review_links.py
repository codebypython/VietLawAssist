"""Route each open academic target to an exact review form. No rights or approval inferred."""
from collections import defaultdict
from datetime import date
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from urllib.request import Request, build_opener

from . import supplement as supp, special_laws as gov
from .recovery import checked_path, digest, load_json, no_links, publish, require, verify

ANCHOR_PIN = "a2d59b9c8481603d368fd9298a8c5063d5eb27900eaf2e1ca86ff472e1da5752"
URL85 = "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/7/85-2025-qh15.pdf"
PIN85 = "9906ae2597736e203f30b49b34f7d6954b1508d184bcb666677577e8fdbbcb06"
URL32 = ("https://xaydungchinhsach.chinhphu.vn/toan-van-luat-van-ban-quy-pham-phap-luat-"
         "so-32-2026-qh16-119261204111603001.htm")
BODY32 = "daf7caf68e979f8979919c2a824037d1bdfcd19dd50320400d1cb651459c9294"
DEFINITION = "8972955b0e9c1b4b27d27d8e5aaefd0b42a51f30976891d48e4471a1f8eab98a"
LINKS = {
    "LUAT592024:179": ["LUAT852025:3:9", "LUAT852025:3:10", "LUAT852025:6"],
    "VBQPPL2025:2": ["VBQPPL2026:2", "VBQPPL2026:81", "VBQPPL2026:83"],
}
HASH = supp.HASH
FLAGS = dict(human_verified=False, citation_allowed=False, release_eligible=False, training_allowed=False)


def review_version(day):
    candidate, transition = None, None
    if day is not None:
        require(isinstance(day, str) and date.fromisoformat(day).isoformat() == day, "calendar date")
        if day >= "2027-03-01":
            candidate, transition = "32/2026/QH16", "32/2026/QH16 Điều 83"
        elif day >= "2025-04-01":
            candidate = "64/2025/QH15" + (" + 87/2025/QH15" if day >= "2025-07-01" else "")
            transition = "64/2025/QH15 Điều 72"
    return dict(date=day, candidate=candidate, check_transition=transition, citation_allowed=False)


def locked(owner):
    data = supp.inputs(owner)
    file = checked_path(owner, "evidence/supplement-007/anchors.json")
    require(digest(file) == ANCHOR_PIN, "re-check the public anchors")
    anchors = load_json(file)
    require(anchors["locations"].keys() == supp.additional(data["routes"]).keys()
            and all(anchors[k] is False for k in FLAGS), "anchor inventory")
    require(anchors["locations"]["VBQPPL2025:2"]["span"]["sha256"] == DEFINITION, "definition drift")
    return data, anchors


def public(url):
    require(url in (URL85, URL32), "unlisted host")
    req = Request(url, headers={"User-Agent":"Mozilla/5.0"})
    with build_opener(gov.NoRedirect).open(req, timeout=35) as response:
        require(response.status == 200 and response.geturl() == url, "unexpected response")
        raw = response.read(16_500_001)
        require(0 < len(raw) <= 16_500_000, "bad size")
        return raw


def amendments():
    raw = public(URL85)
    require(sha256(raw).hexdigest() == PIN85, "amending law changed")
    p19, p20 = (supp.dates.read_ocr(raw, i) for i in (19,20))
    require("khoản 6 Điều 179" in p19 and "Tòa án nhân dân khu vực" in p19
            and "ngày 01 tháng 7 năm 2025" in p20, "check scan")
    scan = {"edition":"85/2025/QH15", "url":URL85, "sha256":PIN85,
            "ocr_sha256":{"19":HASH(p19), "20":HASH(p20)}, "method":"SCAN_IMAGE_REVIEW_REQUIRED",
            "warning":"OCR đọc e. Ảnh trang 19, khoản 9 ghi c. Kiểm lại trên ảnh gốc.",
            "image_check":"AI_ONLY", "crop_at_142dpi":[115,600,1000,480]}
    raw = public(URL32)
    fragment = gov.government_body(supp.law.decode_html(raw))
    require(HASH(fragment) == BODY32, "successor body changed")
    parser = gov.GovernmentParser()
    parser.feed(fragment)
    parser.close()
    parser.finish()
    texts = [p.text for p in parser.paragraphs]
    require(len(texts) == 863 and HASH(texts[8]) == DEFINITION and
            "01 tháng 3 năm 2027" in texts[827] and
            all(t in texts[828] for t in ["64/2025/QH15","87/2025/QH15","Điều 83"]),
            "different law or application date")
    spans = {}
    for number, first, end in [(2,8,10), (81,827,831), (83,857,860)]:
        require(texts[first-1].startswith(f"Điều {number}.") and
                texts[end-1].startswith("Luật này được Quốc hội" if number == 83 else f"Điều {number+1}."),
                "article heading")
        spans[str(number)] = dict(heading_ordinal=first, last_body_ordinal=end-1,
                                  sha256=HASH(" ".join(texts[first:end-1])))
    successor = dict(edition="32/2026/QH16", url=URL32, sha256=sha256(raw).hexdigest(),
                     fragment_sha256=BODY32, method="GOVERNMENT_HTML", spans=spans)
    return dict(links=LINKS, sources={"LUAT852025":scan, "VBQPPL2026":successor}, **FLAGS)


def fingerprint(obj):
    return HASH(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",",":"), allow_nan=False))


def blank(slot, target, pin):
    require(slot in ("A", "B"), "review slot")
    return dict(slot=slot, target=target, evidence_sha256=pin, reviewer=None, relevant_date=None,
                dates_checked=None, amendment_checked=None, transition_checked=None,
                text_match=None, finding=None, issue=None, proposed_fix=None,
                rights_evidence=None, signature=None, **FLAGS)


def verify_blank(row, slot, target, pin):
    require(fingerprint(row) == fingerprint(blank(slot, target, pin)), "template modified")


def pack(owner):
    data, anchors = locked(owner)
    path = checked_path(owner, "evidence/supplement-007/amendments.json")
    change = load_json(path)
    require(digest(path) == "2006becec8de118bb813a4e75f565c6ca55334ac7fb0a505891aa8c66969e3eb",
            "changed amendment evidence")
    require(change["links"] == LINKS and change["sources"]["LUAT852025"]["sha256"] == PIN85
            and change["sources"]["VBQPPL2026"]["fragment_sha256"] == BODY32 and
            all(change[k] is False for k in FLAGS), "amendment drift")
    items = {}
    for key, (note, old) in supp.additional(data["routes"]).items():
        loc = anchors["locations"][key]
        src = anchors["sources"][key.split(":")[0]]
        items[key] = dict(note=note, document=src["edition"], url=src["url"],
                          source_sha256=src["sha256"], anchors=loc, prior_resolution=old["resolution"],
                          risks=old["risk_groups"], linked_checks=LINKS.get(key, []),
                          parent=old["queue"]["item_sha256"] if old["queue"] else None)
    for parent, children in LINKS.items():
        for key in children:
            code, number, *_ = key.split(":")
            src = change["sources"][code]
            where = (dict(pages=[20 if number == "6" else 19]) if code == "LUAT852025"
                     else src["spans"][number])
            items[key] = dict(note=items[parent]["note"], document=src["edition"], url=src["url"],
                              source_sha256=src["sha256"], anchors=dict(method=src["method"], location=where),
                              risks=["AMENDMENT_SCOPE"], linked_checks=[parent], parent=parent,
                              prior_resolution="ADDITIONAL_DEPENDENCY")
    for target, row in items.items():
        row["target"] = target
        row["check_id"] = fingerprint(row)
    files = {}
    for slot in ("A","B"):
        forms = [dict(source=item, response=blank(slot, k, item["check_id"])) for k,item in sorted(items.items())]
        files[slot + ".json"] = dict(slot=slot, instructions="Làm trên bản sao độc lập. Không xem phiếu bên còn lại. "
            "Kiểm bản gốc, mốc thời gian, sửa đổi và quyền. Không dùng OCR làm nguyên văn.",
            records=forms, **FLAGS)
    forward, reverse = {}, defaultdict(list)
    for note in data["routes"]["academic_to_k06"]:
        edges = []
        for old in note["candidates"]:
            key = old["target"]
            if key in items:
                info = dict(target=key, collection="review-007", item=items[key]["check_id"],
                            related=LINKS.get(key, []))
            else:
                queue = old["queue"]
                for record in queue["slots"].values():
                    require(digest(checked_path(owner, record["path"])) == record["sha256"], "old queue drift")
                info = dict(target=key, collection="review-legal-002", item=queue["item_sha256"],
                            batch=queue["batch_id"], related=[])
            edges.append(info)
            reverse[key].append(note["id"])
            for related in info["related"]:
                reverse[related].append(note["id"])
        forward[note["id"]] = edges
    require(len(items) == 34 and len(reverse) == 83 and sum(map(len, forward.values())) == 82,
            "incomplete review inventory")
    files["index.json"] = dict(owner="03", review_status="PENDING_REVIEW", inputs=dict(
        anchors=ANCHOR_PIN, amendments=digest(path), routes=supp.PINS["routes"][1]),
        academic_to_legal=forward, legal_to_academic=dict(reverse), items=items,
        version_checks=[review_version(v) for v in [None, "2026-12-14", *(
           day for d in ("2025-04-01","2025-07-01","2027-03-01") for day in supp.dates.boundary_days(d))]],
        template_pins={k:fingerprint(v) for k,v in files.items()}, signatures=0, **FLAGS)
    return files


def page(index):
    rows = []
    for key, item in sorted(index["items"].items()):
        meta = item["anchors"]
        loc = meta["location"]
        pages = loc.get("pages")
        place = ("PDF tr. " + "–".join(map(str,sorted({pages[0], pages[-1]}))) if pages else
                 "HTML mục "+str(loc["heading_ordinal"]))
        if meta.get("method") == "NUMBERED_BLOCKS":
            start, end = meta["span"]["blocks"]
            place += f" · khối {start}–{end}"
        if "SCAN" in meta["method"]:
            place += " · xem ảnh gốc"
        url = item["url"] + ("#page="+str(pages[0]) if pages else "")
        rows.append(f'<tr><td>{item["note"]}</td><td>{escape(key)}</td><td><a href="{escape(url,quote=True)}" '
                    f'rel="noreferrer">{escape(item["document"])}</a></td><td>{place}</td>'
                    f'<td>{escape(", ".join(item["linked_checks"] or item["risks"]) or "Chờ kiểm")}</td></tr>')
    return """<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Đối chiếu nguồn bổ sung</title>
<style>body{max-width:1080px;margin:3em auto;padding:0 4%;font:17px/1.55 system-ui;color:#172f37}
a,h2{color:#006353}section{overflow:auto}td,th{padding:10px;border-bottom:1px solid #c7ddd6;text-align:left}
th{background:#e1f2ef}p{max-width:84ch}aside{padding:15px;background:#fff4ce}</style>
<h1>Đối chiếu học liệu với văn bản</h1>
<aside>34 mục bổ sung · 68 lượt cần duyệt · 0 chữ ký. Chưa đủ điều kiện trích dẫn, huấn luyện hay phát hành.</aside>
<p>Trong 82 lượt tra cũ có 54 lượt khớp mục rà. Đã thêm 20 phiếu cấp khoản, 8 mục còn thiếu và 6 mục
kiểm văn bản liên quan. Xem <a href="index.json">liên kết hai chiều</a>. Gửi riêng từng mẫu
<a href="A.json">A</a> hoặc <a href="B.json">B</a> theo quyền. Người duyệt làm trên bản sao, ghi ngày, căn cứ,
phạm vi sửa đổi và bằng chứng. Giữ hai kết quả tách biệt trước khi phân xử.</p>
<h2>Ba việc cần kiểm trước</h2>
<p><b>Điều 179 Luật 59.</b> PDF phần tiếp từ trang 10 đến 12, tương ứng Công báo 11–13.
Kiểm điểm c khoản 5 và khoản 6 với khoản 9–10 Điều 3 Luật 85 và ngoại lệ tại Điều 6.
Ảnh trang 19 cho thấy điểm c, OCR đọc e. Lưu ý các mốc tính theo ngày công bố,
giai đoạn hồ sơ và việc thi hành án. Ngoại lệ 01/01/2028 ở Điều 178 chỉ dẫn đến Điều 139 và khoản 1–2 Điều 162.</p>
<p><b>Điều 2 Luật 64.</b> Đối chiếu sửa đổi bởi Luật 87. Cùng câu định nghĩa trong Luật 32/2026/QH16
không cho phép áp dụng luật mới trước 01/03/2027. Rà khoản 1–2 Điều 81 và Điều 83 cho hồ sơ chuyển tiếp.</p>
<p><b>Trách nhiệm hình sự.</b> Kiểm tuổi khi thực hiện hành vi, danh mục tội, mức cao nhất của khung
và thay đổi có lợi hoặc bất lợi. Không dùng thân điều trùng nhau để kết luận hiệu lực.
Bốn khoản Điều 10–11 BLHS có sai khác với bản đầu vào. Giữ cách ly.</p>
<section><table><thead><tr><th>Mục</th><th>Khóa rà</th><th>Nguồn chính thức</th>
<th>Vị trí</th><th>Đối chiếu thêm</th></tr></thead><tbody>""" + "".join(rows) + "</tbody></table></section></html>"


def verify_packet(owner):
    dest = owner/"drafts/review-007"
    files = pack(owner)
    no_links(dest)
    require({x.name for x in dest.iterdir()} == set(files) | {"REVIEW.html"}, "unexpected files")
    for key, expected in files.items():
        require(fingerprint(load_json(checked_path(dest,key))) == fingerprint(expected), "packet changed")
    for slot in ("A","B"):
        for form in files[slot+".json"]["records"]:
            item = form["source"]
            verify_blank(form["response"], slot, item["target"], item["check_id"])
    require(checked_path(dest, "REVIEW.html").read_bytes() == page(files["index.json"]).encode(), "page drift")
    return len(files["index.json"]["items"])


if __name__ == "__main__":
    import os
    import sys
    base = Path.home()/".codex/vietlaw-v3"
    verify(Path.cwd(), base)
    owner = base/"03-knowledge"
    os.environ["OMP_THREAD_LIMIT"] = "2"
    if sys.argv[1:] == ["--fetch"]:
        publish(owner/"evidence/supplement-007/amendments.json", amendments())
    elif sys.argv[1:] == ["--build"]:
        directory = owner/"drafts/review-007"
        files = pack(owner)
        for key, value in files.items():
            publish(directory/key, value)
        path = directory/"REVIEW.html"
        no_links(path)
        with path.open("xb") as fp:
            fp.write(page(files["index.json"]).encode())
        print("Supplemental review items", verify_packet(owner))
    else:
        require(not sys.argv[1:], "unexpected arguments")
        print("Verified review items", verify_packet(owner))
