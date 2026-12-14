"""Owner-only, open K08 design review. No approval, signature verification or release."""
from collections import Counter, defaultdict
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re

from .families import logical
from .leakage import K08, OPEN, open_registry
from .recovery import checked_path, check_files, digest, load_json, no_links, publish, require

AUDIT = "ece9ce7159e75795618ba49d54f98656535d00dffc705966709a7c07d8d9f348"
SIZE = 16
SLOTS = ("A", "B")
CUES = (
    "Đối chiếu hai điều kiện về danh mục tội và mức độ nghiêm trọng. Hai ca có chỉ đảo điều kiện bị thiếu trong cùng một phép kiểm không?",
    "Tách giai đoạn chuẩn bị khỏi việc kiểm danh mục chung. Xác định dữ kiện nào thực sự làm đổi đường lập luận.",
    "Phân biệt quyền mua ưu tiên khi định đoạt phần sở hữu với xác định phần tài sản thuộc di sản. So vai trò của từng chủ thể.",
    "So hai trục thời gian. Ngày chết, ngày lập giấy và ngày ra quyết định có làm đổi căn cứ xác định thời điểm mở thừa kế không?",
    "Thử tách từng người tham gia. Kiểm xem có tái dùng cùng một nhánh xác định tuổi và danh mục không.",
    "Đặt ngày thông qua, hiệu lực, hành vi và điều khoản chuyển tiếp trên cùng trục. Kiểm nhánh nào quyết định kết luận.",
    "Tìm điểm khác về độ tin cậy của giấy tờ và vai trò của trích lục. Kiểm xem việc bỏ một chứng cứ có tạo biến thể cùng họ không.",
    "So người có thẩm quyền ban hành, người ký, đối tượng thi hành và dữ kiện bị khuyết.",
    "Đối chiếu thời điểm hành vi và sinh nhật. Kiểm xem một bản chỉ bỏ thời điểm trong bản kia hay có vấn đề pháp lý riêng.",
    "Phân biệt sửa đổi trong định đoạt tài sản và sửa đổi văn bản quy phạm. Ghi rõ ý nghĩa của thứ tự thời gian trong từng trường hợp.",
    "So phạm vi đại diện lúc giao kết với việc chấp nhận sau đó. Kiểm cùng nguồn và cấu trúc giao dịch.",
    "Đối chiếu căn cứ hưởng hoa lợi và phạm vi sử dụng khi cho thuê lại. So các bên và quyền thực hiện.",
    "So phần tối thiểu phải được hưởng với hiệu lực của phần định đoạt. Rà thứ tự áp dụng khi có nhiều người thụ hưởng.",
    "Phân biệt đổi người đại diện với vượt phạm vi đại diện. So vai trò của pháp nhân trước và sau giao kết.",
)
GENERAL = "So nguồn, quan hệ, trình tự và vấn đề quyết định. Bỏ tên, số và cách diễn đạt rồi kiểm lại tính độc lập."
INSTRUCTIONS = """# Rà ngữ nghĩa của thiết kế mở · 004

Chỉ dùng cục bộ trong phạm vi 03. Mở REVIEW.html, dùng Ctrl+F theo mã họ hoặc mã cặp. Thứ tự ưu tiên theo TF-IDF trên từ đơn và cặp từ. Đây là gợi ý đọc. Không suy ra xác suất rò rỉ hay tính độc lập từ điểm. Mỗi họ có một láng giềng khác tập, sau đó gộp cặp hai chiều. Các cặp ngoài danh sách vẫn phải kiểm khi có hàng thật.

1. Mỗi người nhận bản sao của một phiếu A hoặc B tương ứng. Không xem phản hồi bên kia trước khi nộp. Không sửa mẫu gốc. Lô đầu P001–P016 ở đây tách biệt hoàn toàn với 16 mục đo thời gian duyệt nguồn.
2. So hai vấn đề, vai trò, thứ tự sự kiện, nguồn và gốc biến thể. Ghi decision là RELATED nếu có cùng gốc hoặc chỉ đổi cách kể, DISTINCT nếu có cơ sở phân biệt, UNCERTAIN nếu chưa đủ chứng cứ. Ghi rationale cho từng cặp bằng nhận xét riêng, không chép tài liệu riêng hoặc nội dung đề. Nếu phát hiện liên hệ khác, ghi mã họ mở và lý do để bổ sung đợt kế.
3. Điền reviewer bằng mã riêng. Ghi evidence_sha256 là SHA256 chữ thường của biên bản độc lập đã ký, nêu mã lô, mã người, băm sổ thiết kế, các mã cặp và nhận định. Nộp qua vùng riêng được chỉ định. Không gửi qua chat. Giữ tên và chữ ký thật ngoài tệp này.
4. Dùng inspect_pair trong semantic_queue với hai bản đã nạp bằng recovery.load_json. Hàm chỉ phân luồng. Cần kiểm người, quyền, chữ ký và nội dung biên bản riêng. Nếu nghi trùng, giữ cả thành phần liên thông để phân xử. Không chuyển họ giữa các tập đã khóa. Chưa xử lý xong thì chặn việc sử dụng.

Chưa kiểm câu hỏi, đáp án, biểu diễn đồ thị đã gán nhãn, kho cũ hoặc vùng kín. Không dùng phiếu để phát hành hoặc cấp quyền.
"""


def assemble(owner):
    audit = checked_path(owner, "evidence/leakage-004/open.json")
    require(digest(audit) == AUDIT, "wrong open report")
    source = load_json(audit)
    rows = open_registry()
    require(source["registration"] == K08 and source["design_digest"] == logical(rows)
            and not source["release_eligible"] and source["human_reviews"] == 0, "wrong scope")
    designs = {r["family_id"]:{k:r[k] for k in
               ("split","task","issue","graph","source_group","variant_root")} for r in rows}
    counts = Counter()
    pairs = []
    covered = set()
    for i, pair in enumerate(source["manual_pairs"]):
        a, b = pair["left_id"], pair["right_id"]
        split = sorted([designs[a]["split"], designs[b]["split"]])
        require(split[0] != split[1] and set(split) <= OPEN, "wrong split")
        counts["/".join(split)] += 1
        covered.update((a,b))
        pairs.append(dict(pair, id=f"P{i+1:03}", cue=CUES[i] if i<len(CUES) else GENERAL))
    require(len(pairs)==218 and covered==set(designs) and len(designs)==272, "missing pair")
    return dict(owner="03", registration=K08, audit_sha256=AUDIT, scope="OPEN_DESIGN_ONLY",
                designs=designs, pairs=pairs, counts=dict(sorted(counts.items())), received=0,
                release_eligible=False)


def validate(book):
    expected=assemble(Path.home()/".codex/vietlaw-v3/03-knowledge")
    require(logical(book)==logical(expected), "changed review book")


def packet(book,slot,batch):
    require(slot in SLOTS and type(batch) is int and 1 <= batch <= 14, "batch")
    rows = book["pairs"][(batch-1)*SIZE:batch*SIZE]
    return dict(scope=book["scope"], audit_sha256=AUDIT, book_digest=logical(book),
                slot=slot, batch=batch, reviewer=None, evidence_sha256=None,
                items=[dict(id=r["id"],left_id=r["left_id"],right_id=r["right_id"],
                            decision=None,rationale=None) for r in rows])


def _review(book,slot,batch,form):
    template=packet(book,slot,batch)
    require(type(form) is dict and form.keys()==template.keys(), "packet fields")
    items=form["items"]
    require(type(items) is list and len(items)==len(template["items"]), "packet length")
    if form["reviewer"] is None:
        require(logical(form)==logical(template), "partial return")
        return None
    reviewer,proof=form["reviewer"],form["evidence_sha256"]
    require(type(reviewer) is str and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{1,31}",reviewer)
            and type(proof) is str and re.fullmatch("[a-f0-9]{64}",proof), "review metadata")
    template.update(reviewer=reviewer,evidence_sha256=proof)
    for row,expected in zip(items,template["items"],strict=True):
        require(type(row) is dict and row.keys()==expected.keys(), "item fields")
        decision,reason=row["decision"],row["rationale"]
        require(decision in ("DISTINCT","RELATED","UNCERTAIN")
                and type(reason) is str and 0<len(reason.strip())<=2000, "decision")
        expected.update(decision=decision,rationale=reason)
    require(logical(form)==logical(template), "unexpected packet")
    return reviewer.casefold(),proof


def inspect_pair(book,batch,a,b):
    validate(book)
    left,right=_review(book,"A",batch,a),_review(book,"B",batch,b)
    if left and right:
        require(left[0]!=right[0] and left[1]!=right[1], "not independent")
    result=dict(adjudicate=0, pending=0, needs_authentication=0, release_eligible=False, hold=[])
    for x,y in zip(a["items"],b["items"],strict=True):
        if any(r["decision"] in ("UNCERTAIN","RELATED") for r in (x,y)):
            result["adjudicate"]+=1
            result["hold"].append(x["id"])
        elif left and right:
            result["needs_authentication"]+=1
        else:
            result["pending"]+=1
    return result


def render(book):
    page = ["""<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Rà chéo thiết kế mở · 004</title>
<style>
body{font:1rem/1.5 system-ui,sans-serif;color:#192e39;background:#f7f6f1;margin:auto;max-width:72rem;padding:2vw}
a{color:#005852;text-underline-offset:.18em}section{border-top:3px solid #146960;margin:2.25rem 0}
article{border-top:1px solid #b8c9c7;padding-bottom:.7rem;break-inside:avoid}
article:target{background:#fff3ce}small,code{overflow-wrap:anywhere}p{max-width:80ch}
.flex{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,22rem),1fr));gap:1rem}
.flex div{background:white;border-left:3px solid #adc8c3;padding:1rem}
h1,h2,h3{line-height:1.24}h3{font-weight:500}strong{color:#80430c}nav{line-height:2}
@media print{nav,details{display:none}section{break-before:page}body{font-size:10pt}}
</style></head><body id="top">
<p>VIETLAWASSIST V3 · 03 · 004</p><h1>Rà chéo thiết kế mở</h1>
<p><strong>218 cặp chờ rà · 272 họ · 0/436 lượt nhận</strong></p>
<p>Chọn láng giềng khác tập bằng TF-IDF, gộp cặp trùng chiều ngược. Điểm chỉ giúp sắp thứ tự đọc.
Chưa kiểm hàng thật hoặc đối chiếu kín. Chưa có xác nhận của người duyệt.</p>
<p><a href="README.md">Hướng dẫn và tiêu chí</a> · <a href="worklist.json">Tải sổ JSON</a></p>
<nav>Đến lô &nbsp;"""]
    page.extend(f'<a href="#L{i:02}">{i:02}</a> &nbsp;' for i in range(1,15))
    page.append("</nav><details><summary>Tra theo mã họ và tập</summary>")
    reverse = defaultdict(list)
    for row in book["pairs"]:
        for key in ("left_id","right_id"):
            reverse[row[key]].append(row["id"])
    for key in sorted(reverse):
        meta=book["designs"][key]
        links=" · ".join(f'<a href="#{escape(k)}">{escape(k)}</a>' for k in reverse[key])
        page.append(f'<p><code>{escape(key)}</code> · {escape(meta["split"])} · {links}</p>')
    page.append("</details>")
    for i,row in enumerate(book["pairs"]):
        if i%SIZE==0:
            if i:
                page.append("</section>")
            batch=f"{i//SIZE+1:02}"
            page.append(f'<section id="L{batch}"><h2>Lô {batch}</h2><p>'
                        f'<a href="A/{batch}.json">Phiếu A</a> · <a href="B/{batch}.json">Phiếu B</a>'
                        ' · <a href="#top">Đầu trang</a></p>')
        pid=escape(row["id"])
        page.append(f'<article id="{pid}"><h3>{pid} · {row["similarity"]:.4f}</h3><div class="flex">')
        for k in ("left_id","right_id"):
            key=row[k]
            info={k:escape(v) for k,v in book["designs"][key].items()}
            page.append(f'<div><small>{info["split"]} · {info["task"]}</small><p><b>{info["issue"]}</b></p>'
                        f'<p>{info["graph"]}</p><code>{escape(key)}</code><br><small>'
                        f'{info["source_group"]} · {info["variant_root"]}</small></div>')
        page.append(f'</div><p>{escape(row["cue"])}</p></article>')
    return "".join(page)+"</section></body></html>\n"


def _contents(book):
    def dump(value):
        return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode()
    yield "worklist.json",dump(book)
    yield "README.md",INSTRUCTIONS.encode()
    yield "REVIEW.html",render(book).encode()
    for slot in SLOTS:
        for i in range(1,15):
            yield f"{slot}/{i:02}.json",dump(packet(book,slot,i))


def _inventory(book):
    return dict(audit_sha256=AUDIT, book_digest=logical(book), release_eligible=False,
                files=[dict(path=k, bytes=len(v), sha256=sha256(v).hexdigest())
                       for k,v in _contents(book)])


def verify_bundle(root,book):
    validate(book)
    index=load_json(checked_path(root,"BATCHES.json"))
    require(logical(index)==logical(_inventory(book)), "packet manifest")
    check_files(root,index["files"])
    found=set()
    for f in root.rglob("*"):
        no_links(f)
        found.add(f.relative_to(root).as_posix())
    require(found=={"A","B","BATCHES.json"}|{r["path"] for r in index["files"]}, "packet drift")
    return len(index["files"])


def write_bundle(root,book):
    validate(book)
    no_links(root)
    root.mkdir(parents=True,exist_ok=False)
    for name,raw in _contents(book):
        dest=root/name
        no_links(dest)
        dest.parent.mkdir(exist_ok=True)
        with dest.open("xb") as out:
            out.write(raw)
    publish(root/"BATCHES.json",_inventory(book))
    return verify_bundle(root,book)


if __name__=="__main__":
    owner=Path.home()/".codex/vietlaw-v3/03-knowledge"
    book=assemble(owner)
    root=owner/"drafts/leakage-004"
    if root.exists():
        verify_bundle(root,book)
    else:
        write_bundle(root,book)
    print(json.dumps(dict(sha256=digest(root/"BATCHES.json"),counts=book["counts"],
                          pairs=len(book["pairs"]),received=0,release_eligible=False)))
