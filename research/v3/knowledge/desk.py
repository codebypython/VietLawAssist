"""Offline review desk. Returned files are proposals, never signed approvals."""
from copy import deepcopy
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import math

from .recovery import check_files, digest, load_json, publish, require


REVIEW_FIELDS = {"outcome", "comment", "minutes", "proof", "citation"}
SOURCE_FIELDS = {"actions", "basis", "scope", "expiry", "proof", "grantor", "withdrawal"}
DECISION_FIELDS = {"response"}
OUTCOMES = ("", "NEEDS_INFORMATION", "REVISE", "DISAGREE", "AGREE_IN_PRINCIPLE")
ACTIONS = {"read": "Đọc", "store": "Lưu", "train": "Huấn luyện",
           "cloud": "Cloud", "distribute": "Phân phối"}


def prepare(root):
    q = root / "drafts/review-001"
    check_files(root.parent, load_json(q / "INTAKE.json")["files"])
    oracle = load_json(root / "drafts/oracle/review-A.json")
    exercises = {r["exercise"]["id"]: r for r in oracle["cases"]}
    notes = {row["id"]: row for row in load_json(root / "drafts/academic/notes.json")["notes"]}
    jobs = []
    for row in load_json(q / "packet-A.json"):
        key = row["id"]
        if row["task"] == "K02":
            require(exercises[key]["input_sha256"] == row["digest"], "changed exercise")
            text = exercises[key]["exercise"]["prompt"]
        elif row["task"] == "K07":
            n = notes[key]
            text = "\n\n".join((n["title"], n["definition"], "Ví dụ · " + n["illustration"],
                                "Phản ví dụ · " + n["counterexample"],
                                "Cách ôn · " + n["study_guidance"]))
        else:
            text = {"BLHS-9": "Điều 9 BLHS · trang 5 bản hợp nhất 135/VBHN-VPQH",
                    "BLHS-12": "Điều 12 BLHS · trang 6 bản hợp nhất 135/VBHN-VPQH",
                    "BLDS-688": "Điều 688 BLDS · giao dịch chuyển tiếp và thời hiệu"}[key]
        jobs.append(dict(id=key, task=row["task"], digest=row["digest"], check=row["check"],
                         reference=row.get("binding", row["reference"]), text=text,
                         outcome="", comment="", minutes=None, proof="", citation=""))
    rights = []
    for row in load_json(root / "inventory-rights.json")["sources"]:
        rights.append((row["source_id"], row.get("sha256") or row["expected_sha256"],
                       row["pin_status"], row["rights"]["train"]["status"]))
    for item, path in [
        ("NOTES-ORIGINAL", "drafts/academic/notes.json"),
        ("ORACLE-DEV", "drafts/oracle/exercises.json"),
        ("FAMILY-DESIGNS", "families.json"),
        ("OFFICIAL-REFERENCES", "evidence/official-recheck/official-evidence.json"),
    ]:
        rights.append((item, digest(root / path), "DRAFT_OR_METADATA",
                       "DENIED" if item == "ORACLE-DEV" else "UNKNOWN"))
    ledger = [dict(id=name, digest=pin, origin=kind, train_status=train, grantor="", scope="",
                   basis="", proof="", expiry="", withdrawal="",
                   actions={k: "UNKNOWN" for k in ACTIONS}) for name, pin, kind, train in rights]
    decisions = [
        ("Nhân sự", "RV01 có tự giải lô A không? Nếu có, ghi vai trò, chuyên môn và xung đột "
         "lợi ích. Nếu không, chỉ định một người khác. Chưa tính RV01 là người đã duyệt."),
        ("Chuyên môn luật", "Chỉ định người duyệt còn lại bằng mã riêng, phạm vi năng lực và "
         "cách kiểm chữ ký. Cần hai người thật và ít nhất một người độc lập với tác giả."),
        ("Phân xử", "Chọn người thứ ba xử lý bất đồng. Giữ các phiếu gốc của cả hai bên."),
        ("Nguồn và ấn bản", "Cung cấp căn cứ được phép sử dụng từng nguồn, bản và mục đích. "
         "Có xác nhận ấn bản DUT hay chỉ dùng ghi chú tự soạn? Không đính kèm sách cá nhân."),
        ("Quản lý đề", "Chỉ định người giữ đề và khu vực tách quyền cho T80, S32. "
         "Không ghi câu hỏi, khóa, nonce hay đường dẫn bí mật vào đây."),
        ("Sao lưu", "Xác nhận khi có thiết bị độc lập, nơi lưu thứ ba và quy trình RV01 "
         "kiểm soát khóa. Không điền khóa, mật khẩu hoặc mã khôi phục."),
    ]
    return dict(format="VLA-RV01-002", coordinator="RV01", backup_key_custodian="RV01",
                legal_expert=None, cloud=False, release_exception=False,
                decisions=[dict(id=label, question=text, response="") for label, text in decisions],
                rights=ledger, reviews=jobs)


def validate_return(original, reply):
    """Count proposed edits after checking all bindings against the local original."""
    require(isinstance(reply, dict) and set(original) == set(reply), "header changed")
    frozen = deepcopy(reply)
    counts = {"reviews": 0, "rights": 0, "decisions": 0}
    for key, fields in (("reviews", REVIEW_FIELDS), ("rights", SOURCE_FIELDS),
                        ("decisions", DECISION_FIELDS)):
        require(isinstance(frozen[key], list) and len(frozen[key]) == len(original[key]),
                "incomplete batch")
        for row, base in zip(frozen[key], original[key], strict=True):
            require(isinstance(row, dict) and set(row) == set(base), "fields changed")
            counts[key] += int(any(row[k] != base[k] for k in fields))
            for name in fields:
                value = row[name]
                if name == "minutes":
                    require(value is None or (type(value) in (int, float) and 0 < value <= 1440
                            and math.isfinite(value)), "invalid time")
                elif name == "actions":
                    require(isinstance(value, dict) and set(value) == set(ACTIONS)
                            and all(v in ("UNKNOWN", "DENIED", "EVIDENCE_PROPOSED")
                                    for v in value.values()), "permission assertion")
                    require(value["cloud"] == value["distribute"] == "UNKNOWN", "external scope")
                    if row["train_status"] == "DENIED":
                        require(value["train"] != "EVIDENCE_PROPOSED", "excluded training input")
                elif name == "outcome":
                    require(value in OUTCOMES, "unexpected assertion")
                else:
                    require(isinstance(value, str) and len(value) <= 16000, "invalid field")
                row[name] = base[name]
    require(json.dumps(frozen, sort_keys=True) == json.dumps(original, sort_keys=True),
            "bound content changed")
    return dict(no_approval=True, review_entries=counts["reviews"], rights_entries=counts["rights"],
                decision_entries=counts["decisions"])


def build_page(data):
    payload = json.dumps(data, ensure_ascii=False).replace("<", r"\u003c").replace("&", r"\u0026")
    sections = []

    def field(group, index, key, label, values=None):
        attr = f'data-path="{group}/{index}/{key}"'
        if values:
            options = "".join(f'<option value="{value}">{name}</option>' for value, name in values)
            element = f"<select {attr}>{options}</select>"
        elif key == "minutes":
            element = f'<input type="number" {attr} min="1" max="1440" step="1">'
        else:
            height = 6 if key == "comment" else 2
            element = f'<textarea rows="{height}" {attr} maxlength="16000"></textarea>'
        return f"<label>{label}{element}</label>"

    for group, title, description in [
        ("decisions", "Quyết định của RV01", "Chỉ dùng mã định danh. Để trống mục chưa có thông tin."),
        ("reviews", "Lô rà đầu tiên", "Chỉ điền khi nhận giải độc lập. Chưa xem đáp án hoặc bài giải "
         "của người khác. Ghi thời gian thực tế. Các phiếu ở đây cần được ký và kiểm riêng."),
        ("rights", "Bằng chứng quyền", "Ghi phạm vi cụ thể từng tệp, người cấp, điều khoản, thời hạn, "
         "cách thu hồi và mã biên bản. Quyền kiểm kê metadata không cấp quyền dùng nguyên văn. "
         "Tài liệu tham chiếu cần chứng cứ riêng theo bản và từng nguồn gốc."),
    ]:
        sections.append(f'<section id="{group}"><h2>{title}</h2><p>{description}</p>')
        for i, item in enumerate(data[group]):
            name = escape(item["id"])
            sections.append(f'<details><summary>{i+1:02d} · {name}</summary>')
            if group == "decisions":
                sections.append(f'<p>{escape(item["question"])}</p>' +
                                field(group, i, "response", "Ý kiến và mã hồ sơ"))
            if group == "reviews":
                sections.append(f'<p class="case">{escape(item["text"])}</p>'
                                f'<p>{escape(item["check"])}</p>'
                                f'<small>{escape(item["reference"])}</small>')
                sections.append(field(group, i, "outcome", "Ý kiến sơ bộ", zip(OUTCOMES, [
                    "Chưa rà", "Cần thêm dữ kiện", "Đề nghị sửa", "Không đồng ý", "Đồng ý sơ bộ"])))
                for k, label in [("comment", "Bài giải độc lập hoặc nhận xét"), ("citation", "Căn cứ và phiên bản"),
                                 ("minutes", "Thời gian thực tế (phút)"), ("proof", "Mã biên bản ký riêng")]:
                    sections.append(field(group, i, k, label))
            if group == "rights":
                sections.append(f'<p>{escape(item["origin"])} · Quyền train hiện tại '
                                f'{escape(item["train_status"])}</p>')
                for op in ("read", "store", "train"):
                    options = [("UNKNOWN", "Chưa rõ"), ("DENIED", "Từ chối")]
                    if op != "train" or item["train_status"] != "DENIED":
                        options.append(("EVIDENCE_PROPOSED", "Có hồ sơ chờ kiểm"))
                    sections.append(field(group, i, "actions/"+op, ACTIONS[op], options))
                for k, label in [("grantor", "Mã bên cấp"), ("basis", "Căn cứ và điều khoản"),
                                 ("scope", "Đích, phạm vi, thời hạn lưu và dẫn nguồn"),
                                 ("expiry", "Hiệu lực từ ngày, đến ngày"),
                                 ("withdrawal", "Điều kiện thu hồi"), ("proof", "Mã chứng cứ")]:
                    sections.append(field(group, i, k, label))
            if "digest" in item:
                sections.append(f'<small>SHA256 · {escape(item["digest"])}</small>')
            sections.append("</details>")
        sections.append("</section>")
    return """<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>RV01 · Phiếu rà soát 002</title>
<style>
:root{--ink:#143b43;--bg:#f7f5ef;--accent:#006452;--rule:#cbd7d0;--light:#fff;--note:#854201}
body{font:16px/1.55 system-ui;color:var(--ink);background:var(--bg);max-width:53rem;margin:0 auto;padding:0 1.2rem 4rem}
h1{font-size:clamp(1.7rem,5vw,2.7rem);line-height:1.13}h2{margin:2rem 0 .25rem}
nav{background:var(--bg);display:flex;gap:.8rem;align-items:center;flex-wrap:wrap;padding:.8rem 0;border-bottom:1px solid var(--rule)}
a{color:var(--accent)}button{background:var(--accent);color:var(--light);border:none;padding:.8rem 1rem;border-radius:.4rem;font:inherit;cursor:pointer}
details{border-top:1px solid var(--rule);padding:.6rem .8rem}details[open]{background:var(--light)}
summary{cursor:pointer;font-weight:650;padding:.4rem 0}label{display:block;margin:.5rem 0}
select,textarea,input{font:inherit;display:block;padding:.55rem;width:100%;box-sizing:border-box}
small{overflow-wrap:anywhere}.case{white-space:pre-line}.warn{color:var(--note)}
@media print{button,nav{display:none}details{break-inside:avoid}}
</style><body>
<header><p>VIETLAWASSIST · 03 / LÔ 002</p><h1>Phiếu xác nhận của RV01</h1>
<p>Đã ghi nhận RV01 phụ trách dự án và giữ khóa sao lưu. Chưa có người duyệt luật thứ hai,
biên bản quyền đầy đủ, phương tiện độc lập, ngoại lệ phát hành hoặc quyền cloud.</p>
<p class="warn">Dữ liệu ở trên máy. Xuất JSON trước khi đóng trang vì biểu mẫu không tự lưu.
Tệp xuất là bản đề xuất riêng, không phải chữ ký. Không gửi mật khẩu, khóa hoặc đề mù.</p>
<nav><a href="#decisions">6 quyết định</a><a href="#reviews">16 mục rà</a>
<a href="#rights">14 nguồn và nhóm hồ sơ</a>
<button type="button" id="save">Xuất bản nháp JSON</button></nav>
<noscript>Trình duyệt cần bật JavaScript để xuất. Có thể điền tệp JSON trống cùng thư mục.</noscript>
<p role="status" id="status"></p></header>""" + "".join(sections) + """
<script type="application/json" id="batch">""" + payload + r"""</script>
<script>
const packet = JSON.parse(document.getElementById('batch').textContent);
const fields = [...document.querySelectorAll('[data-path]')];
function sync(){
  let filled = 0;
  for(const field of fields) {
    const path = field.dataset.path.split('/');
    const key = path.pop();
    let target = packet;
    for(const part of path) target = target[part];
    target[key] = field.type === 'number' ? (field.value ? Number(field.value) : null) : field.value;
    if(field.value && field.value !== 'UNKNOWN') filled++;
  }
  document.getElementById('status').textContent = filled + ' trường có ý kiến. Chưa xác thực chữ ký.';
}
document.addEventListener('input',sync);
document.getElementById('save').addEventListener('click',()=>{
  for (const field of fields) if(!field.checkValidity()) {
    field.closest('details').open = true; field.reportValidity(); return;
  }
  sync();
  const file = new Blob([JSON.stringify(packet,null,2)+'\n'],{type:'application/json'});
  const anchor = document.createElement('a');
  anchor.href = URL.createObjectURL(file);
  anchor.download = 'RV01-draft-'+Date.now()+'.json'; anchor.click();
  setTimeout(()=>URL.revokeObjectURL(anchor.href),1000);
});
sync();
</script></body></html>"""


def main():
    import argparse
    import os
    from .recovery import no_links
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", type=Path, help="Inspect returned proposal only")
    args = parser.parse_args()
    root = Path.home() / ".codex/vietlaw-v3/03-knowledge"
    data = prepare(root)
    out = root / "drafts/rv01-002"
    if args.check:
        if args.check.stat().st_size > 8_000_000:
            raise ValueError("oversized proposal")
        print(json.dumps(validate_return(data, load_json(args.check))))
        return
    no_links(out)
    out.mkdir(exist_ok=False)
    publish(out / "RV01-blank.json", data)
    raw = build_page(data).encode()
    temp = out / "RV01.tmp"
    with temp.open("xb") as fp:
        fp.write(raw)
        fp.flush()
        os.fsync(fp.fileno())
    temp.rename(out / "RV01.html")
    print(json.dumps({"sha256": sha256(raw).hexdigest(), "pending": len(data["reviews"])}))


if __name__ == "__main__":
    main()
