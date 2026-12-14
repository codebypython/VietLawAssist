"""Local worklist joining the two source inventories. Never ingest actual review returns."""
from collections import Counter
from datetime import date
from html import escape
from pathlib import Path
import json
import os
from uuid import uuid4

from .audit_report import table
from .recovery import check_files, checked_path, digest, no_links, require, load_json, publish
from .source_units import POINTERS, OK
from .subspans import check_bundle, PINS
from .time_matrix import LAW87_SHA

MASTER = "4373cc723bb3dc42aa1707caa2b218de7e8e84481fec72b0e2ba83992dfb3c28"
UNITS = "f5d390254428a7e8c3449a8e44c563d11771fc8112f8e42f33cdb42bdad899c1"
VISUAL = "a33b0b105cdbf4c0c4c23ab86dd41787b7be325058e6f0717c838d24d197967a"
FAMILY = "76d42d2d7325f6ee38210d253857ce856612a87c5dc876de1156848cd93b9157"


def check_visual(data, source):
    require(data["status"] == "PENDING_REVIEW" and data["release_eligible"] is False and
            data["unit_audit_sha256"] == UNITS and
            data["sources"]["87/2025/QH15"]["sha256"] == LAW87_SHA and
            data["sources"]["135/VBHN-VPQH"] == source["sources"]["BLHS2015"], "unbound evidence")
    for triplet, center in zip(data["boundary_dates"], ("2025-07-01", "2027-02-28"), strict=True):
        offset = date.fromisoformat(center).toordinal()
        require([date.fromisoformat(day).toordinal()-offset for day in triplet] == [-1,0,1], "dates")
    originals = {item["source_unit_id"]:item for item in source["rows"]}
    penal = data["article174"]
    key = penal["source_unit_id"]
    require(key == "BLHS2015_D174_K1_Pđ" and penal["unit_sha256"] == originals[key]["unit_sha256"]
            and (penal["p18_label"], penal["pdf_label"], penal["page"]) == ("đ", "d", 73)
            and penal["normalized_payload_sha256"] == penal["official_candidate_sha256"]
            and penal["citation_allowed"] is False, "identity conflict")
    results = {key:"LABEL_CONFLICT"}
    for entry in data["law87"]:
        uid = entry["source_unit_id"]
        require(uid not in results and uid in originals and entry["citation_allowed"] is False and
                entry["unit_sha256"] == originals[uid]["unit_sha256"], "different original unit")
        expected = {"54":(20,9), "55":(21,10), "57":(22,10)}[originals[uid]["article"]]
        require(originals[uid]["law_code"] == "VBQPPL2025" and
                (entry["article_1_amending_clause"],entry["page"]) == expected, "incorrect locator")
        match = entry["normalized_payload_sha256"] == entry["official_combined_sha256"]
        require(entry["comparison"] == (OK if match else "DIFF_CONTENT"), "candidate mismatch")
        results[uid] = "AMENDED_VERSION_CANDIDATE" if match else "AMENDMENT_DIFF"
    require(len(results) == 8, "incomplete visual record")
    return results


def assemble(owner):
    pins = {"drafts/review-legal-002/BATCHES.json":MASTER,
            "evidence/crosswalk-002/audit.json":PINS["crosswalk-002/audit.json"],
            "evidence/subspans-003/audit.json":POINTERS,
            "evidence/source-units-003/audit.json":UNITS,
            "evidence/source-units-003/family.json":FAMILY,
            "evidence/source-units-003/visual.json":VISUAL}
    for file, pin in pins.items():
        require(digest(checked_path(owner, file)) == pin, "changed source data")
    manifests = load_json(owner / "drafts/review-legal-002/BATCHES.json")
    base = owner / "drafts/review-legal-002"
    check_files(base, manifests["files"])
    batches = {}
    for file in manifests["files"]:
        if not file["path"].startswith("A/"):
            continue
        a = load_json(base / file["path"])
        b = load_json(base / "B" / (a["batch"]+".json"))
        require(a["items"] == b["items"] and a["batch"] == b["batch"], "packet divergence")
        for item in a["items"]:
            ident = item["id"]
            require(ident not in batches, "duplicate item")
            batches[ident] = a["batch"]
    require(len(batches) == 967, "incomplete packets")
    e = owner / "evidence"
    refs = load_json(e / "subspans-003/audit.json")
    older = load_json(e / "crosswalk-002/audit.json")
    check_bundle(older["forward"], refs["rows"])
    source = load_json(e / "source-units-003/audit.json")
    supplement = load_json(e / "source-units-003/family.json")
    visual = load_json(e / "source-units-003/visual.json")
    signals = check_visual(visual, source)
    issues = []
    for u in source["rows"]:
        if u["comparison"] == OK:
            continue
        ident = u["source_unit_id"]
        article = u["law_code"]+":"+u["article"]
        issues.append(dict(target=ident, article=article, batch=batches[article],
                           signal=signals.get(ident, u["comparison"]), prior=u["comparison"],
                           pin=u["unit_sha256"]))
    order = ["LABEL_CONFLICT","AMENDMENT_DIFF","AMENDED_VERSION_CANDIDATE",
             "NO_EXACT_LOCATOR","DIFF_CONTENT","DIFF_TONE_PLACEMENT_ONLY"]
    issues.sort(key=lambda r:(order.index(r["signal"]), r["target"]))
    links = []
    notes = {r["pointer_id"]:r["signal"] for r in source["teaching_differences"]}
    for row in refs["rows"]:
        pin = row["pointer_id"]
        status = "/".join(c["comparison"] for c in row["comparisons"])
        links.append(dict(target=row["target"],batch=batches[pin],pointer_id=pin,
                          blocks=row["official"]["blocks"], kind=row["kind"],
                          status=status, signal=notes.get(pin,""), pin=row["official"]["sha256"]))
    links.sort(key=lambda r:("DIFF" not in r["status"],r["kind"]!="clause",r["target"]))
    return dict(status="PENDING_REVIEW", owner="03", citations_allowed=0, input_sha256=pins,
                counts=dict(units=len(issues),links=len(links),evidence_rows=len(signals),
                            family=len(supplement["rows"])),
                units=issues, links=links, family=supplement["rows"])


LABELS = {"LABEL_CONFLICT":"Khác nhãn d và đ", "AMENDMENT_DIFF":"Vẫn khác khi so Luật 87",
          "AMENDED_VERSION_CANDIDATE":"Khớp bản đọc thử Luật 87", "DIFF_CONTENT":"Khác nội dung",
          "NO_EXACT_LOCATOR":"Thiếu vị trí", "DIFF_TONE_PLACEMENT_ONLY":"Khác vị trí dấu",
          OK:"Khớp sau chuẩn hóa"}


def html(data):
    findings = table(["Mã đơn vị P18","So bản đầu","Cần kiểm","Phiếu A hoặc B"],
                     [[r["target"],LABELS[r["prior"]],LABELS[r["signal"]],r["batch"]]
                      for r in data["units"]])
    def signal(row):
        if row["signal"] == "PARENTHETICAL_ADDITION":
            return "Có chú giải trong ngoặc"
        return " · ".join(LABELS[x] for x in row["status"].split("/"))
    pointers = table(["Đích","Khối trong thân điều","So F rồi P18 nếu có","Phiếu A hoặc B"],
                     [[r["target"],"–".join(str(v) for v in r["blocks"]),signal(r),r["batch"]]
                      for r in data["links"]])
    family = table(["Điều bổ sung","Số khối","ID tiêu đề chính thức"],
                   [[r["ref"],r["blocks"],r["source_locator"]["heading_html_id"]]
                    for r in data["family"]])
    return f"""<!doctype html><html lang="vi"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>VietLawAssist · Rà căn cứ đợt 003</title><style>
body{{color:#143941;background:#faf8f2;font:16px/1.55 system-ui;margin:auto;max-width:72rem;padding:1.4rem}}
h1,h2{{line-height:1.2}}h2{{margin-top:2.2rem}}a{{color:#00614f}}p{{max-width:82ch}}
header{{border-top:5px solid #007263}}.scroll{{max-height:65vh;overflow:auto}}
table{{border-collapse:collapse;background:white;width:100%;font-size:.92rem}}th,td{{padding:.65rem;text-align:left}}
th{{position:sticky;top:0;color:white;background:#135560}}tr:nth-child(even){{background:#eaf3ee}}
strong{{color:#803403}}@media print{{.scroll{{max-height:none;overflow:visible}}}}
</style><body><header><p>VIETLAWASSIST · K02 / K06 / K07 · 003</p>
<h1>Những căn cứ cần rà trước pilot</h1><p><strong>Chưa được phép trích dẫn.</strong>
Đây là đối chiếu kỹ thuật để phân công. Hai người duyệt độc lập, mỗi người nhận đúng phiếu A hoặc B
từ lô 002. Không ghi vào bản chuẩn. Dùng Ctrl+F để tìm mã điều.</p>
<nav><a href="#p18">70 đơn vị khác biệt</a> · <a href="#links">85 liên kết</a> ·
<a href="#k02">Căn cứ thừa kế</a> · <a href="worklist.json">Mã băm và liên kết phiếu</a></nav></header>
<h2>Hai điểm cần phân xử trước</h2>
<p><strong>Điều 174 BLHS, khoản 1.</strong> Trang 73 bản 135/VBHN-VPQH ghi điểm d.
Đơn vị P18 mang nhãn đ có phần thân và dẫn nhập khớp sau chuẩn hóa với điểm d trên ảnh.
Kiểm chú thích 98 và Luật 12/2017/QH14. Giữ cả hai nhãn, không đổi tự động và tránh ghép với khoản 2.</p>
<p><strong>Điều 54 Luật Ban hành văn bản quy phạm pháp luật, khoản 2.</strong> Bản gốc 64/2025/QH15
chưa có điểm d. Đối chiếu khoản 20 Điều 1 Luật 87/2025/QH15 trang 9.
Rà tiếp khoản 21 và 22 ở trang 10 đối với Điều 55, 57. So 7 đơn vị với bản đọc thử trên ảnh,
3 khớp và 4 còn khác. Đọc lại trang gốc trước khi kết luận. Kiểm mốc 01/07/2025,
Điều 3 về trường hợp chuyển tiếp của văn bản cấp huyện, ngoại lệ văn bản cấp xã hoặc cấp trên
và thời hạn đến hết 28/02/2027 ở trang 11.</p>
<h2 id="p18">Đối chiếu 2.280 đơn vị thuộc 714 điều</h2>
<p>2.210 đơn vị khớp sau chuẩn hóa NFC và khoảng trắng, 53 khác vị trí dấu,
15 khác nội dung, 2 thiếu vị trí đúng nhãn ở bản so ban đầu. Có 523 trường hợp dẫn nhập và điểm
được định vị riêng. Không suy từ độ khớp sang hiệu lực. Các lượt đọc ảnh chỉ là bằng chứng bổ sung.</p>
{findings}
<h2 id="links">Học liệu và pháp luật</h2>
<p>Đã định vị 27/27 khoản, 23 khớp tất cả ứng viên. Còn bốn khoản thuộc Điều 10 và 11 BLHS
có thêm chú giải trong ngoặc ở F. Đánh dấu riêng phần giảng giải, không coi là nguyên văn.
Điều 14 cần rà nội dung và phiên bản. 58 đích còn lại ở cấp điều.
Khối đánh số từ 1, lấy cả hai đầu theo đoạn HTML hoặc dòng PDF. Vị trí bên trong bản chuẩn hóa,
mã băm và vị trí ứng viên nằm trong hồ sơ subspans-003.</p>{pointers}
<h2 id="k02">Năm bài thừa kế</h2>
<p>82 lượt dẫn đến 27 điều. Đã bổ sung vị trí 3 điều của Luật Hôn nhân và gia đình 52/2014/QH13
còn thiếu trong ánh xạ ban đầu. Rà bản áp dụng, thời điểm mở thừa kế, chuyển tiếp,
tài sản chung và dữ kiện chưa đủ. Hai bài còn câu hỏi về dữ kiện. Người giải phải tự tính bằng phân số
và nộp độc lập trước khi xem nhận xét của người khác.</p>{family}
<p>Phiếu về các điều bổ sung cần tách riêng nếu chưa thuộc sổ gốc 882 khóa. Các tham chiếu
không cấp quyền sử dụng. Chưa có xác nhận của người duyệt.</p></body></html>"""


def family_forms(root):
    from .intake import review_digest
    from .batch_intake import REVIEW_FIELDS
    path = checked_path(root, "evidence/source-units-003/family.json")
    require(digest(path) == FAMILY, "family map changed")
    supplementary = load_json(path)
    require(digest(checked_path(root,"evidence/inheritance-003/audit.json"))
            == supplementary["mapping_sha256"], "original map changed")
    out = []
    for slot in ("A","B"):
        items = [dict(task="K06", id=r["ref"], target=r["ref"], priority=1,
                      item_sha256=review_digest(r), pending=["EDITION","RIGHTS","TEMPORAL","EXACT_SPAN"],
                      **dict.fromkeys(sorted(REVIEW_FIELDS))) for r in supplementary["rows"]]
        out.append(dict(batch="K06-FAMILY-003", slot=slot, state="PENDING", approval=False,
                        queue_sha256=FAMILY, academic_sha256=supplementary["mapping_sha256"], items=items))
    return out


def inspect_family(root, returns):
    from .batch_intake import inspect_returns
    forms = family_forms(root)
    for packet in forms:
        file = "drafts/review-003/family/" + packet["slot"] + ".json"
        require(load_json(checked_path(root,file)) == packet, "family form changed")
    return inspect_returns(forms,returns or forms)


if __name__ == "__main__":
    root = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--family", action="store_true")
    parser.add_argument("--return-packet", type=Path, action="append", default=[])
    options = parser.parse_args()
    if options.family:
        from .batch_intake import _read_return
        try:
            paths = options.return_packet
            if not paths:
                for form in family_forms(root):
                    file = root / "drafts/review-003/family" / (form["slot"] + ".json")
                    if not file.exists():
                        publish(file, form)
            print(json.dumps(inspect_family(root, [_read_return(path) for path in paths])))
        except (TypeError, ValueError, KeyError, OSError, RecursionError):
            print('{"result":"REJECTED","verified":0}')
            raise SystemExit(1)
        raise SystemExit(0)
    require(not options.return_packet, "family mode required")
    data = assemble(root)
    destination = root / "drafts/review-003"
    no_links(destination)
    require(not destination.exists(), "attempt exists")
    stage = destination.with_name(".sources-" + uuid4().hex)
    stage.mkdir()
    publish(stage / "worklist.json", data)
    with (stage / "REVIEW.html").open("xb") as stream:
        stream.write(html(data).encode())
        stream.flush()
        os.fsync(stream.fileno())
    stage.rename(destination)
    print(json.dumps(data["counts"]))
