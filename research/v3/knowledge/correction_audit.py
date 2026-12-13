"""Rebuild open K06 exceptions from pinned public inputs. No article text is persisted."""
from collections import Counter, defaultdict
from hashlib import sha256
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from . import admin_law, legal, official, source_units as su, subspans
from .corrections import (AMENDED, PENAL, blank, check_blank, difference,
                          fingerprint, parts, probes, relabel, route)
from .recovery import checked_path, digest, load_json, no_links, publish, require
from .time_matrix import LAW87, LAW87_SHA

INPUT = {
    "source-units-003/audit.json": "f5d390254428a7e8c3449a8e44c563d11771fc8112f8e42f33cdb42bdad899c1",
    "source-units-003/visual.json": "a33b0b105cdbf4c0c4c23ab86dd41787b7be325058e6f0717c838d24d197967a",
    "k06-a005/review.json": "eed1300fe481f8c24c8130b3fc02e76b2a72c70ad55ed2c9784745c59aabffde",
    "k06-b005/review.json": "2cda4564d91487f2cbe932a6570da1ffe28bc817253ae44f0adda37d7ca31127",
    "time-matrix-002/audit.json": "639e629015d6d46a10ef411f24ec6f70f5f86985b8fb74c8e1a1d66cb07e2567",
    "supplement-007/anchors.json": "a2d59b9c8481603d368fd9298a8c5063d5eb27900eaf2e1ca86ff472e1da5752",
}
# Reading of the signed images, not an independent human transcript. Keep older readings separately.
READING = {
    "54":"698544375568848f3184d112d2b5148cc00ac39314fe2e47ff56287e5397767a",
    "55":"2976c73e3fd9f9889b0ddb430a3a339b3d06af5ca3e0fc7a99ce962a1d95316c",
    "57":"c44ff04251347f80f20640e4e5e1d8f17a67a2d7b9d178d305d09a375ab68052",
}
PAGES = {"54":(20,9),"55":(21,10),"57":(22,10)}
HASH = official.evidence_hash
ROOT = "drafts/corrections-010"
LABEL_CONFLICT = "BLHS2015_D174_K1_Pđ"
SPACE_ID = "BLHS2015_D287_K3_Pb"
HOLD = dict(status="PENDING_REVIEW",citation_allowed=False,release_eligible=False,human_verified=False,
            train=False,rights="UNCONFIRMED")


def locked(owner):
    data = {}
    for key, pin in INPUT.items():
        file = checked_path(owner, "evidence/"+key)
        require(digest(file)==pin, "input changed "+key)
        if key.startswith("source-units-003/"):
            data[key.split("/")[-1]] = load_json(file)
    prev, visual = data["audit.json"],data["visual.json"]
    require(visual["unit_audit_sha256"] == INPUT["source-units-003/audit.json"],"unit links changed")
    require(prev["counts"] == su.summarize(prev["rows"],714),"unit summary")
    return prev,visual


def read87(blocks):
    require(isinstance(blocks,dict) and set(blocks)==set(READING), "three numbered clauses required")
    for n, value in blocks.items():
        require(isinstance(value,str) and HASH(value)==READING[n], "unregistered transcription "+n)
    return blocks


def block_check(text, item):
    require(HASH(text)==item["block_text_sha256"] and HASH(legal.normal(text))==item["article_sha256"],
            "article text changed")


def signed_pages(owner, visual):
    require(visual["sources"][AMENDED]["url"] == LAW87 and visual["sources"][AMENDED]["sha256"] == LAW87_SHA,
            "unregistered edition")
    records = {}
    scratch = owner/"evidence/discrepancy-010"
    no_links(scratch)
    scratch.mkdir(parents=True,exist_ok=True)
    for book, pages in [(AMENDED,(9,10,11)),(PENAL,(43,46,47,73,78,233))]:
        src = visual["sources"][book]
        blob = admin_law.pinned_pdf(LAW87,LAW87_SHA) if book==AMENDED else official.fetch(src["url"])
        require(sha256(blob).hexdigest()==src["sha256"],"wrong signed PDF bytes")
        records[book] = {}
        for n in pages:
            args = ["pdftoppm","-singlefile","-f",str(n),"-l",str(n),"-scale-to","1420",
                    "-jpeg","-jpegopt","quality=87","-"]
            with TemporaryDirectory(dir=scratch) as tmp:
                image = subprocess.run(args,input=blob,capture_output=True,timeout=22,
                                       check=True,cwd=tmp).stdout
            pin = sha256(image).hexdigest()
            require(image.startswith(b"\xff\xd8") and image.endswith(b"\xff\xd9"),"page rendering")
            require(visual["page_sha256"][book].get(str(n),pin)==pin,"rendered page changed")
            records[book][str(n)] = pin
    return records


def reverse(raw, local):
    result = []
    for span in legal.parse_structure(raw):
        if span.kind not in ("clause","point"):
            continue
        key = (span.clause or "1",span.point)
        if key in local:
            continue
        text = raw[span.start:span.end]
        result.append(dict(clause=span.clause,point=span.point,kind=span.kind,
                           start=span.start,end=span.end,sha256=HASH(text),
                           repeal_marker="được bãi bỏ" in text.lower(),citation_allowed=False))
    return result


def row_evidence(code, n, raw, unit, value, lead, old):
    item = su.inspect_unit(code,n,raw,unit,value)
    uid = unit["source_unit_id"]
    if old:
        require(item==old or (uid==SPACE_ID and item["comparison"]=="DIFF_SPACING"
                              and {**item,"comparison":"DIFF_TONE_PLACEMENT_ONLY"}==old), "candidate drift "+uid)
    vec = item["proof"]
    if uid == LABEL_CONFLICT:
        alias = relabel(raw,value)
        vec = alias["proof"]
        chosen = alias["point_hint"]
    else:
        chosen = unit["point_hint"]
    payload = legal.normal(value.split("]",1)[1])
    require(len(vec) in (1,2) and all(x["end"]<=y["start"] for x,y in zip(vec,vec[1:])), "span order")
    bodies = [legal.normal(raw[x["start"]:x["end"]]) for x in vec]
    require(all(HASH(t)==r["canonical_sha256"] for t,r in zip(bodies,vec,strict=True)), "proof body")
    repeated = len(vec)==2
    context, body = parts(payload,lead if repeated else None)
    content = difference(body,bodies[-1])
    prefix = difference(context,bodies[0]) if repeated else None
    change = content["kind"]
    if prefix and prefix["kind"]!="SAME":
        change = "REPEATED_LEAD_ONLY" if change=="SAME" else "LEAD_AND_POINT"
    combined = HASH(legal.normal(" ".join(bodies)))
    if uid==LABEL_CONFLICT:
        require(combined==alias["official_combined_sha256"],"wrong label candidate")
        change="LABEL_AND_SPACING" if alias["spacing"] else "LABEL_ONLY"
    else:
        require(combined==item["official_combined_sha256"],"wrong comparison hash")
    return dict(change=change,point=chosen,proof=vec,combined_sha256=combined,
                lead=prefix,body=content,block_sha256=HASH(raw))


def assemble(owner,transcript):
    previous, visual = locked(owner)
    su.prior_inputs(owner.parent)
    typed = read87(transcript)
    pages = signed_pages(owner,visual)
    material = list(su.local_units(owner.parent))
    prior = {z["source_unit_id"]:z for z in previous["rows"]}
    other = {z["source_unit_id"]:z for z in visual["law87"]}
    scope, leads, labels = defaultdict(set), {}, defaultdict(set)
    for code,n,u,v in material:
        coord = code,n,u["clause"]
        scope[code].add(int(n))
        labels[code,n].add((u["clause"],u["point_hint"]))
        if not u["point_hint"]:
            require(coord not in leads, "duplicate parent")
            leads[coord] = legal.normal(v.split("]",1)[1])
    refs,unmatched = {},{}
    for code, nums in sorted(scope.items()):
        src = previous["sources"][code]
        if code=="BLDS2015":
            docs,source = subspans.fetch_html(code,nums)
        elif code=="BLHS2015":
            docs,source = subspans.fetch_pdf(nums)
        else:
            docs,source = su.other_refs(code,nums,src["fragment_sha256"])
        key = "sha256" if code=="BLHS2015" else "fragment_sha256"
        require(source[key]==src[key] and source["edition"]==src["edition"],"edition drift")
        for num in sorted(nums):
            n = str(num)
            key = f"{code}:{n}"
            raw = su.join_labels("\n".join(docs[code,num]["lines"]))
            block_check(raw,previous["locations"][key])
            refs[code,n] = raw
            gaps = reverse(raw,labels[code,n])
            if gaps:
                unmatched[key]=gaps
    require(len(refs)==714 and len(material)==len(prior)==2280,"bad inventory")
    rows = []
    for code,n,u,v in material:
        uid = u["source_unit_id"]
        old = prior[uid]
        raw = refs[code,n]
        if old["comparison"] == su.OK:
            require(su.inspect_unit(code,n,raw,u,v)==old,"matching row drift "+uid)
            continue
        lead = leads.get((code,n,u["clause"]))
        candidate = row_evidence(code,n,typed[n] if uid in other else raw,u,v,lead,None if uid in other else old)
        basis = dict(source_unit_id=uid,unit_sha256=u["byte_sha256"],code=code,article=n,
                     clause=u["clause"],point=u["point_hint"],source=previous["sources"][code]["edition"],
                     location=previous["locations"][code+":"+n],old_signal=old["comparison"])
        if uid == LABEL_CONFLICT:
            marker = visual["article174"]
            require((marker["page"],marker["footnote"],marker["pdf_label"]) == (73,98,"d")
                    and marker["unit_sha256"]==u["byte_sha256"] and candidate["change"]=="LABEL_AND_SPACING"
                    and HASH(legal.normal(v.split("]",1)[1]))==marker["official_candidate_sha256"]
                    and candidate["lead"]["kind"]=="SAME" and candidate["body"]["kind"]=="SPACING",
                    "independent label check required")
            candidate["visual_payload_sha256"] = marker["official_candidate_sha256"]
        comparison = None
        if uid in other:
            prev = other[uid]
            base = su.inspect_unit(code,n,raw,u,v)
            require(old==base and old["unit_sha256"]==prev["unit_sha256"] and
                    HASH(legal.normal(v.split("]",1)[1]))==prev["normalized_payload_sha256"],"base units")
            amendment,page = PAGES[n]
            basis.update(amending_clause=amendment,amendment_pdf_page=page)
            comparison = dict(original_sha256=base["official_combined_sha256"],
                              visual003_block_sha256=prev["visual_candidate_sha256"],
                              visual003_payload_sha256=prev["official_combined_sha256"],
                              readings_disagree=prev["official_combined_sha256"]!=candidate["combined_sha256"])
        rows.append(dict(basis=basis,candidate=candidate,edition=AMENDED if uid in other else basis["source"],
                         alternate=comparison,**HOLD))
    return dict(owner="03",task="K06",inputs=INPUT,pages=pages,transcript_sha256=READING,
                rows=rows,reverse=unmatched,probes=probes(),**HOLD)

# The canonical metadata hash was calculated before publication, excluding transient fetch times.
REVIEW_PIN = "60dde9eac95631e01d0fa27a311c66654bb920eec834c24927930e52c308b1dd"


def authenticate(data):
    require(fingerprint(data)==REVIEW_PIN, "different review packet")
    require(data["probes"]==probes() and not any(z["citation_allowed"] for z in data["probes"]),
            "routing regression")
    require(len(data["rows"])==len({z["basis"]["source_unit_id"] for z in data["rows"]})==70,
            "exceptions incomplete")
    reverse_set = {(s["clause"],s["point"],s["repeal_marker"]) for s in data["reverse"]["BLHS2015:174"]}
    require(reverse_set=={("1","d",False),("2","g",True),("3","b",True),("4","b",True)},
            "reverse locator drift")
    return dict(units=len(data["rows"]),articles=len({(x["basis"]["code"],x["basis"]["article"])
                                                       for x in data["rows"]}),
                reviewed_by_humans=0,slots=140,reviewed_by_ai_only=True,probes=len(data["probes"]),
                readings_disagree=sum(bool((x["alternate"] or {}).get("readings_disagree"))
                                      for x in data["rows"]),
                kinds=dict(Counter(x["candidate"]["change"] for x in data["rows"])),
                reverse_markers=len(reverse_set),citations_allowed=0)


def forms(data, slot):
    return [blank(slot,row["basis"]["source_unit_id"],fingerprint(row["basis"])) for row in data["rows"]]


def page(data):
    from html import escape
    counts=authenticate(data)
    notes={
        "134":"Đối chiếu chú thích 43 trang 43. Kiểm mốc 01/01/2026 và Điều 179 Luật 59 trước khi chọn bản.",
        "138":"Đối chiếu số năm ở khoản 1 và phương án cải tạo không giam giữ ở khoản 2–3. Trang 46–47, chú thích 45–47.",
        "174":"Đối chiếu trang 73–74, chú thích 98–101. Tách khoản 1 điểm d khỏi khoản 2 điểm đ và ba điểm đã bãi bỏ.",
        "180":"Đối chiếu phương án hình phạt ở khoản 2. Trang 78, chú thích 114.",
        "341":"Kiểm đủ đối tượng trước và sau khoảng số lượng. Trang 233, chú thích 330.",
        "287":"Kiểm khoảng trắng trước dấu phẩy với bản in. Kiểm dấu thanh riêng.",
    }
    rows=[]
    for item in sorted(data["rows"],key=lambda r:(r["basis"]["code"]=="BLDS2015",r["basis"]["source_unit_id"])):
        b,c = item["basis"],item["candidate"]
        n=b["article"]
        if item["edition"]==AMENDED:
            note = f'Khoản {b["amending_clause"]} Điều 1 Luật 87, trang {b["amendment_pdf_page"]}. '
            note += ("Hai lượt đọc khác nhau. Đọc độc lập cả đoạn từ ảnh ký." if item["alternate"]["readings_disagree"]
                     else "Hai lượt đọc khớp phần đối chiếu. Cần xác thực phiên bản và điều kiện chuyển tiếp.")
        elif item["edition"]==PENAL:
            note = notes[n]
        else:
            note = "Giữ dấu gốc, kiểm từng từ và vị trí đoạn trong bản ban hành."
        if c["change"]=="REPEATED_LEAD_ONLY":
            note += " Chỉ phần dẫn lặp có khác biệt. Đối chiếu thân điểm riêng."
        badge = {"TEXT":"Từ ngữ","NUMBER":"Chữ số hoặc hình phạt","LABEL_AND_SPACING":"Nhãn d/đ và khoảng trắng",
                 "REPEATED_LEAD_ONLY":"Câu dẫn lặp","LEAD_AND_POINT":"Câu dẫn và thân điểm",
                 "PUNCTUATION":"Dấu câu","SPACING":"Khoảng trắng","SAME":"Khớp lần đọc mới","TONE":"Vị trí dấu"}[c["change"]]
        rows.append("<tr>"+"".join(f"<td>{escape(v)}</td>" for v in [
            b["source_unit_id"],item["edition"],badge,note])+"</tr>")
    return f"""<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Đối chiếu điều khoản</title>
<style>body{{max-width:1060px;margin:auto;padding:24px;color:#173445;font:16px/1.55 system-ui}}
h1,h2,a{{color:#075e55}}a{{margin-right:1em}}table{{width:100%;border-collapse:collapse;text-align:left}}
td,th{{vertical-align:top;padding:10px;border-bottom:1px solid #ccd5da;overflow-wrap:anywhere}}
th{{background:#e8f3f0}}td:first-child{{font:14px/1.6 monospace}}aside{{background:#fff3d8;padding:16px}}
@media(max-width:680px){{td,tr{{display:block}}thead{{display:none}}tr{{border:1px solid #bbc;margin:12px 0}}}}
</style><main><h1>Đối chiếu 70 mục thuộc {counts["articles"]} điều</h1>
<aside>Bản làm việc nội bộ. Chưa có xác nhận của người duyệt. Chưa dùng để trích dẫn, huấn luyện hoặc phát hành.</aside>
<h2>Kiểm độc lập</h2><p>Giao một bản sao phiếu và danh mục nguồn cho mỗi người. Giữ riêng hai kết quả.
Người duyệt tự đọc văn bản gốc, ghi vị trí, ngày, ngoại lệ và chứng cứ quyền trước khi xem nhận xét máy bên dưới.
Không sửa mẫu đã khóa. RV01 thu biên bản ký và phân xử theo hồ sơ.</p>
<p><a href="A.json">Phiếu A</a><a href="B.json">Phiếu B</a><a href="sources.json">Danh mục nguồn</a>
<a href="index.json">Bằng chứng và phép thử</a></p>
<h2>Điểm cần kiểm trước</h2>
<p>Điều 174 BLHS, khoản 1. P18 ghi đ. Bản đối chiếu ghi d. Giữ nguyên mã P18 và kiểm dấu chấm cạnh chú thích 98.
Không dùng điểm đ khoản 2 thay thế. Điểm g khoản 2, điểm b khoản 3 và điểm b khoản 4 có dấu hiệu bãi bỏ.</p>
<p>Luật 87. Bốn mục có kết quả đọc khác nhau giữa hai lần là điểm b và c khoản 2 Điều 54,
khoản 3 Điều 55 và khoản 2 Điều 57. Rà trang 9–11 với bản ký. Xét riêng văn bản cấp huyện,
thay thế ở cấp xã, ngoại lệ cấp trên, mốc hết ngày 28/02/2027 và Điều 83 Luật 32/2026.</p>
<p>Đã đối chiếu 2.280 đơn vị. Cột bên dưới phân loại phần cần kiểm. Các giá trị băm của toàn khối,
câu dẫn và phần ghép có phạm vi khác nhau. Độ lệch tính theo ký tự Unicode, đầu bao gồm và cuối loại trừ.</p>
<table><thead><tr><th>Mã gốc</th><th>Bản đối chiếu</th><th>Dấu hiệu</th><th>Việc cần làm</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></main></html>
"""


def catalogue(owner,data):
    prior, visual = locked(owner)
    return dict(sources=prior["sources"],signed=visual["sources"],
                records=[dict(**row["basis"],basis_sha256=fingerprint(row["basis"])) for row in data["rows"]],
                **HOLD)


def verify_pack(owner):
    root = owner/ROOT
    no_links(root)
    require(root.is_dir(), "missing packet directory")
    require({p.name for p in root.iterdir()}=={"index.json","sources.json","A.json","B.json","REVIEW.html"},
            "packet file inventory")
    data=load_json(checked_path(root,"index.json"))
    counts=authenticate(data)
    require(load_json(checked_path(root,"sources.json"))==catalogue(owner,data),"source index")
    for slot in ("A","B"):
        received=load_json(checked_path(root,slot+".json"))
        for record,expected in zip(received,forms(data,slot),strict=True):
            check_blank(record,slot,expected["source_unit_id"],expected["basis_sha256"])
    require(checked_path(root,"REVIEW.html").read_bytes()==page(data).encode(),"review page drift")
    return counts


def write_pack(owner,data):
    from uuid import uuid4
    authenticate(data)
    root = owner/ROOT
    no_links(root)
    require(not root.exists(),"existing packet")
    stage=root.with_name(".corrections-"+uuid4().hex)
    stage.mkdir()
    for filename,payload in [("index",data),("sources",catalogue(owner,data)),
                             ("A",forms(data,"A")),("B",forms(data,"B"))]:
        publish(stage/(filename+".json"),payload)
    with (stage/"REVIEW.html").open("xb") as fp:
        fp.write(page(data).encode())
    stage.rename(root)
    return verify_pack(owner)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--build",action="store_true",help="Read the registered numbered clauses from JSON stdin.")
    mode.add_argument("--lookup",nargs=5,metavar=("CODE","ARTICLE","CLAUSE","POINT","DATE"))
    args=parser.parse_args()
    home=Path.home()/".codex/vietlaw-v3/03-knowledge"
    if args.build:
        result=write_pack(home,assemble(home,json.loads(sys.stdin.buffer.read(65536).decode("utf8"))))
    else:
        result=verify_pack(home)
        if args.lookup:
            law,art,k,pt,day=args.lookup
            result=route(law,art,k,None if pt=="-" else pt,day)
    print(json.dumps(result,ensure_ascii=False))
