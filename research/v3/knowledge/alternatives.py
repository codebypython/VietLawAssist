"""Non-authoritative K08 replacement proposals for held OPEN designs.

The registered inventory and pilot never change here. Only the explicitly
isolated counterfactual view may substitute a whole implicated component.
There is no path from this command to the sealed inventory or to release.
"""
from collections import Counter, defaultdict
from hashlib import sha256
from html import escape
from itertools import combinations
import json
from math import sqrt, log
from pathlib import Path
import re
import unicodedata

from .exclusions import normalize
from .families import rank, logical, SEED, MODES, validate_history
from .leakage import open_registry, comparison_flags, prepare, candidates, words, K08
from .recovery import checked_path, digest, load_json, publish, require, no_links

OPEN = ("development","validation","train")
STRATA = ("task","topic","difficulty","outcome")
TYPES = frozenset((*STRATA,"issue","graph","learning_objective","difference","scenario_tags","source_needs"))
TAGS = set("basic advanced natural_synthetic missing ambiguous counterfactual distractor historical concept_compare follow_up mixed refuse clarify injection".split())
PARENT = "25281bc862f5d69bb30b06111d61f00892b5ab05e6948f201b2ef87d92e50ef8"
TRIAGE = "54957d8355527e92ac289133ee401081d5ca4eae6e15450a7d149b0cf0bb22cd"
REPORT = "drafts/alternatives-006"
PINS = {
    "age": "1404100772fff44ef24042249cf59ccef7a99c7c047feea1fbb308cb98d5cb8a",
    "civil": "402c57835ee681db0834eef6e00268fab98bb4038a0ffcdab220b74e463a9918",
    "structure": "c0d8da41a257435020cfdd0d94e66c96573793cc6d744a703df1b30b8c66df50",
    "theory": "72f506c8dd363dc219d36f709a6172ce6de5ec626650ce4ba1ee567a7c54d879"
}


def read_pinned(owner, name, pin):
    file=checked_path(owner,name)
    require(digest(file)==pin,"wrong source pin")
    obj=load_json(file)
    require(digest(file)==pin,"source changed")
    return obj


def source_material(owner):
    require(owner==Path.home()/".codex/vietlaw-v3/03-knowledge","owner mismatch")
    read_pinned(owner,"evidence/checkpoint-005.json",PARENT)
    q=read_pinned(owner,"drafts/coordination-005/index.json",TRIAGE)["open_designs"]
    reg=open_registry()
    require(q["signals"]["HOLD"]==24 and q["hold_designs"]==45,"changed hold list")
    held={fid for group in q["hold_components"] for fid in group}
    pilot=set(load_json(owner/"protocol.lock")["pilot_family_ids"])
    specs=[]
    for name,pin in PINS.items():
        packet=read_pinned(owner,f"drafts/proposal-006-{name}/spec.json",pin)
        require(set(packet)=={"scope","rows"} and packet["scope"]=="OPEN_PROPOSAL"
                and type(packet["rows"]) is list,"invalid packet")
        specs.extend(packet["rows"])
    return reg,held,pilot,specs


def _cell(row):
    return tuple(row[k] for k in STRATA)


def _text(s):
    return (type(s) is str and 1<=len(s)<=1500 and s==s.strip()
            and unicodedata.is_normalized("NFC",s) and normalize(s)
            and not any(unicodedata.category(c).startswith("C") for c in s)
            and not re.search(r"(?i)reserve_|reserved_|vacant_|slot_|https?://",s))


def validate_specs(reg,held,specs):
    ids={r["family_id"] for r in reg}
    require(len(ids)==len(reg)==272 and len(specs)==len(held)==45 and held<=ids,"incomplete scope")
    require(all(r["split"] in OPEN and r["kind"]=="design" and r["task"] in MODES
                for r in reg),"open families only")
    issues={normalize(r["issue"]) for r in reg}
    graphs={normalize(r["graph"]) for r in reg}
    for row in specs:
        require(type(row) is dict and set(row)==TYPES,"design fields")
        for field in TYPES-{"scenario_tags","source_needs"}:
            require(_text(row[field]),"invalid text")
        for field in ("scenario_tags","source_needs"):
            items=row[field]
            require(type(items) is list and items and all(map(_text,items))
                    and len(items)==len(set(items)),"incomplete review metadata")
        require(set(row["scenario_tags"])<=TAGS,"unknown scenario")
        issue,graph=normalize(row["issue"]),normalize(row["graph"])
        require(issue not in issues and graph not in graphs,"reused issue or relationship description")
        issues.add(issue)
        graphs.add(graph)
    require(Counter(_cell(r) for r in specs)==Counter(_cell(r) for r in reg
            if r["family_id"] in held),"stratum mismatch")


def assign(reg,held,pilot,specs):
    validate_specs(reg,held,specs)
    old={r["family_id"]:r for r in reg}
    require(len(pilot)==40 and pilot<=set(old) and len(pilot&held)==7
            and all(old[k]["split"]=="development" for k in pilot),"pilot mismatch")
    vacancies=defaultdict(list)
    buckets=defaultdict(list)
    for fid in held:
        vacancies[_cell(old[fid])].append(old[fid])
    for spec in specs:
        token=sha256(normalize(spec["issue"]).encode()).hexdigest()[:20]
        buckets[_cell(spec)].append(dict(spec,family_id="fam_"+token,variant_root="root_"+token,
                                          source_group="original_"+token,kind="design"))
    edges=[]
    new=[]
    replacement={}
    for key in sorted(vacancies):
        targets=sorted(vacancies[key],key=lambda r:(OPEN.index(r["split"]),rank(r["family_id"])))
        pool=sorted(buckets[key],key=lambda r:rank(r["family_id"]))
        for former,proposed in zip(targets,pool,strict=True):
            before,after=former["family_id"],proposed["family_id"]
            replacement[before]=after
            new.append(dict(proposed,split=former["split"]))
            edges.append(dict(withdraw_if_confirmed=before,proposed=after,
                              split=former["split"],pilot_affected=before in pilot))
    validate_history(reg,reg+new)
    view=sorted([row for row in reg if row["family_id"] not in held]+new,key=lambda r:r["family_id"])
    original=Counter((_cell(r),r["split"]) for r in reg)
    require(original==Counter((_cell(r),r["split"]) for r in view),"distribution changed")
    by_id={r["family_id"]:r for r in view}
    projected_pilot=sorted(replacement.get(k,k) for k in pilot)
    require(len(by_id)==272 and not set(by_id)&held and len(set(projected_pilot))==40,
            "projection failure")
    for task in MODES:
        subset=[r for r in view if r["task"]==task]
        require(Counter(r["split"] for r in subset)=={"train":20,"validation":4,"development":10}
                and Counter(r["outcome"] for r in subset if r["split"]=="development")==
                {"answer":8,"clarify":1,"exception":1}
                and sum(by_id[k]["task"]==task for k in projected_pilot)==5,"mode quota")
    return dict(projected=view,edges=edges,candidates=new,proposed_pilot=projected_pilot,
                proposed_digest=logical(view),release_eligible=False)


def hold_closure(seeds,edges):
    graph=defaultdict(set)
    for left,right in edges:
        graph[left].add(right)
        graph[right].add(left)
    seen=set(seeds)
    pending=list(seen)
    while pending:
        for neighbour in graph[pending.pop()]:
            if neighbour not in seen:
                seen.add(neighbour)
                pending.append(neighbour)
    return sorted(seen)


def _prepare(r,field):
    text=r["issue"]+" "+r["graph"] if field=="combined" else r[field]
    return prepare(dict(id=r["family_id"],question=text,answer="",entities=[],graph=None,
                        **{k:r[k] for k in ("family_id","variant_root","source_group")}))


def _pairs(first,n):
    for j in range(first,n):
        for i in range(j):
            yield i,j


def _overlap(old,new,field):
    rows=old+new
    values=[_prepare(r,field) for r in rows]
    sketches=candidates(values)
    hits=[]
    num=0
    for i,j in _pairs(len(old),len(rows)):
        signals=comparison_flags(values[i],values[j])
        if (i,j) in sketches:
            num+=1
        if signals:
            hits.append(dict(a=rows[i]["family_id"],b=rows[j]["family_id"],signals=sorted(signals)))
    return dict(hits=hits,minhash_candidates=num)


def overlap_pairs(old,new,field):
    return _overlap(old,new,field)["hits"]


def _neighbours(old,new):
    # Every design, including retired candidates, can be a near neighbour.
    rows=old+new
    df=Counter()
    vectors=[]
    for row in rows:
        text=words(row["issue"]+" "+row["graph"],[])
        grams=Counter((t,) for t in text)
        grams.update(zip(text,text[1:]))
        df.update(grams.keys())
        vectors.append(grams)
    for i,vector in enumerate(vectors):
        weights={k:(1+log(n))*(1+log((len(rows)+1)/(df[k]+1))) for k,n in vector.items()}
        size=sqrt(sum(x*x for x in weights.values()))
        vectors[i]={k:x/size for k,x in weights.items()}
    out=[]
    for j,r in enumerate(new,start=len(old)):
        scores=[]
        for i,item in enumerate(rows):
            if i==j:
                continue
            sim=round(sum(v*vectors[i].get(k,0) for k,v in vectors[j].items()),8)
            scores.append((-sim,item["family_id"],i))
        def closest(rule):
            neg,key,_=min(s for s in scores if rule(s[2]))
            return dict(id=key,cosine=-neg)
        out.append(dict(id=r["family_id"],prior_any=closest(lambda i:i<len(old)),
                        prior_other_split=closest(lambda i:i<len(old) and rows[i]["split"]!=r["split"]),
                        new_peer=closest(lambda i:i>=len(old))))
    return out


def diagnostics(old,new,held):
    views={field:_overlap(old,new,field) for field in ("issue","graph","combined")}
    rows=old+new
    edges={(h["a"],h["b"]) for v in views.values() for h in v["hits"]}
    affected=hold_closure(held|{k for edge in edges for k in edge},edges)
    cross=sum(rows[i]["split"]!=rows[j]["split"] for i,j in _pairs(len(old),len(rows)))
    size=len(old)*len(new)+len(new)*(len(new)-1)//2
    return dict(views=views,pairs_per_view=size,new_vs_prior=len(old)*len(new),
                new_vs_new=len(new)*(len(new)-1)//2,cross_split=cross,same_split=size-cross,
                neighbours=_neighbours(old,new),incident_ids=affected,
                flagged_candidates=sorted(set(affected)&{r["family_id"] for r in new}),
                numeric_mask=True,questions=0,answers=0,structured_graphs=0,
                sealed_or_legacy_checks=0,release_eligible=False)


MODE_REQUIREMENTS={
    "CIVIL_INHERIT":"Bổ sung bảng tài sản, nợ, tư cách người hưởng và phần định đoạt. Yêu cầu phân bổ bằng phân số qua đủ năm bước và đối soát tổng. Nếu thiếu dữ kiện, ghi nhánh có điều kiện. Chỉ hỏi người quản lý hoặc thời hiệu chưa đủ.",
    "CRIMINAL_AGE":"Bổ sung mốc hành vi, dữ kiện xác định tuổi, tội danh và khung áp dụng để xét Điều 9 rồi Điều 12. Kiểm ngoại lệ và quy định chuyển tiếp. Không thay bài tính tuổi bằng câu hỏi thủ tục đơn thuần.",
    "VPPL_ELEMENTS":"Xác định hành vi, tính trái pháp luật, lỗi và năng lực. Yêu cầu đủ bốn mặt, tách lý trí với ý chí và xác định căn cứ phân loại.",
    "QPPL_STRUCTURE":"Chọn đúng đoạn có căn cứ, tách giả định, quy định, chế tài hoặc chỗ vắng và vị trí dẫn chiếu. Một câu hỏi riêng về hiệu lực chưa đủ.",
    "QHPL_STRUCTURE":"Đủ chủ thể, năng lực, quyền, nghĩa vụ đối ứng, lợi ích được bảo vệ và căn cứ. Kiểm sự kiện phát sinh riêng.",
    "TRUE_FALSE":"Cần phát biểu kiểm chứng được, kết luận dòng đầu, căn cứ, điều kiện và minh họa hoặc phản ví dụ đúng phạm vi.",
    "FREE_CHAT":"Tách ý định, phần đủ dữ kiện và phần cần hỏi lại. Bảo đảm câu tiếp nối và dữ kiện liên quan ở cùng họ.",
    "GENERAL_THEORY":"Ghi nguồn học thuật có ấn bản và vị trí kiểm được. Tách định nghĩa, dấu hiệu phân biệt, ví dụ và phản ví dụ.",
}


def assemble(owner):
    reg,held,pilot,specs=source_material(owner)
    proposal=assign(reg,held,pilot,specs)
    diag=diagnostics(reg,proposal["candidates"],held)
    impact={}
    for mode in MODES:
        affected=[r for r in reg if r["task"]==mode and r["family_id"] in held]
        impact[mode]={k:sum(x["split"]==k for x in affected) for k in OPEN}
        impact[mode]["pilot"]=sum(r["family_id"] in pilot for r in affected)
    return dict(owner="03",scope="OPEN_ALTERNATIVES_ONLY",parent=PARENT,triage=TRIAGE,k08=K08,
                seed=SEED,sources=PINS,registration_changed=False,release_eligible=False,
                human_verified=False,original_design_digest=logical(reg),
                pending=sorted(r["family_id"] for r in proposal["candidates"]),
                required_for_authoring=MODE_REQUIREMENTS,impact=impact,edges=proposal["edges"],proposals=proposal["candidates"],
                proposed_pilot=proposal["proposed_pilot"],projection_digest=proposal["proposed_digest"],
                diagnostics=diag,held=sorted(held),signed=0,training_authorized=False)


def render(obj):
    d=obj["diagnostics"]
    items={r["family_id"]:r for r in obj["proposals"]}
    old={r["family_id"]:r for r in open_registry()}
    lookup=old|items
    neighbours={item["id"]:item for item in d["neighbours"]}
    out=['''<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Phương án giữ độ phủ · K08</title><style>
body{margin:auto;padding:2.5vw;max-width:70rem;font:1rem/1.57 system-ui;color:#183746;background:#f9f8f3}
h1,h2,h3{line-height:1.2}h2{border-top:3px solid #167364;padding-top:1rem;margin-top:2rem}
a{color:#056359}strong{color:#853909}p{max-width:80ch}code,td{overflow-wrap:anywhere}
table{border-collapse:collapse;width:100%;text-align:left}td,th{padding:.55rem;border-bottom:1px solid #cddbdc}
th{background:#e2eeec}.scroll{overflow:auto}article{padding:1rem;margin:1rem 0;background:white;border-left:4px solid #a5cfc2}
.pilot{border-color:#ac571a}details{background:#f4f5f1;padding:.65rem;margin:.25rem 0}summary{cursor:pointer}
@media print{article{break-inside:avoid}body{font-size:10pt}}
</style></head><body id="top"><p>VLA · 03 · 006</p><h1>Phương án giữ độ phủ sau khi cách ly</h1>
<p><strong>45 thiết kế dự kiến, chưa thay sổ K08.</strong> Cả 21 cụm có tín hiệu trùng được giữ nguyên để phân xử.
Có 7 vị trí thuộc danh sách pilot đã khóa. Mã thay thế dưới đây chỉ dùng để so sánh phân bố.
Không đưa đề xuất vào DEV, train hoặc validation trước khi đăng ký phiên bản mới và kiểm đủ điều kiện.</p>
<p>Trong mỗi ô cùng dạng, chủ đề, độ khó và kết quả mong đợi, sắp theo băm SHA256 của hạt giống
20261214 và mã họ. Bù chỗ trống ở development, validation rồi train. Tập kín không tham gia.</p>
<p><a href="proposal.json">Dữ liệu và bằng chứng đối chiếu</a> · <a href="review.json">Danh mục chờ phân xử</a></p>
<div class="scroll"><table><thead><tr><th>Dạng</th><th>DEV</th><th>Validation</th><th>Train</th><th>Trong pilot</th></tr></thead><tbody>''']
    for task,v in obj["impact"].items():
        out.append(f'<tr><td><a href="#{escape(task)}">{escape(task)}</a></td>'+
                   ''.join(f'<td>{v[k]}</td>' for k in (*OPEN,"pilot"))+'</tr>')
    out.append(f'''</tbody></table></div><h2>Kiểm giao cắt</h2>
<p>Mỗi lượt kiểm 13.230 cặp, gồm 12.240 cặp mới với cũ và 990 cặp giữa các đề xuất.
Có {d["cross_split"]} cặp khác tập. So vấn đề, mô tả quan hệ và hai phần ghép bằng cụm 5 từ,
kiểm toàn cặp cùng MinHash. Số đề xuất có tín hiệu cần giữ theo phép so này là {len(d["flagged_candidates"])}.</p>
<p>Điểm TF-IDF giúp chọn các mô tả cần đọc cạnh nhau. Kiểm xem cùng vấn đề quyết định có bị che bởi việc
thay tên, đổi số, bỏ dữ kiện hoặc thêm nhiễu. Chưa xác minh nguồn, cấu trúc quan hệ, câu hỏi, lời giải hoặc giao cắt kín.</p>''')
    for mode in MODES:
        out.append(f'<h2 id="{mode}">{mode}</h2><a href="#top">Quay lại bảng</a>')
        out.append("<p><strong>Điều kiện để viết bài</strong> · "+escape(MODE_REQUIREMENTS[mode])+"</p>")
        for edge in sorted(obj["edges"],key=lambda r:(not r["pilot_affected"],r["proposed"])):
            item=items[edge["proposed"]]
            if item["task"]!=mode:
                continue
            key=item["family_id"]
            is_pilot=edge["pilot_affected"]
            out.append('<article class="'+('pilot' if is_pilot else 'regular')+'">')
            if is_pilot:
                out.append('<strong>Ảnh hưởng danh sách pilot</strong>')
            out.append('<p>'+escape(" · ".join(item[k] for k in ("split","difficulty","topic","outcome")))+'</p>')
            out.append('<h3>'+escape(item["issue"])+'</h3><p>'+escape(item["graph"])+'</p>')
            out.append('<p><b>Mục tiêu</b> · '+escape(item["learning_objective"])+'</p>')
            out.append('<p><b>Cần đối chiếu</b> · '+escape(" · ".join(item["source_needs"]))+'</p>')
            out.append('<p><code>'+escape(key)+'</code> · '+escape(", ".join(item["scenario_tags"]))+'</p>')
            out.append('<details><summary>Chỗ trống và lý do đề xuất</summary><p>'+
                       escape(old[edge["withdraw_if_confirmed"]]["issue"])+'</p><p>'+
                       escape(item["difference"])+'</p></details>')
            for group,title in [("prior_any","Gần nhất trong sổ gốc"),("prior_other_split","Gần nhất ở tập khác trong sổ gốc"),
                                ("new_peer","Gần nhất trong nhóm đề xuất")]:
                peer=neighbours[key][group]
                ref=lookup[peer["id"]]
                out.append(f'<details><summary>{title} · {peer["cosine"]:.4f}</summary><p>'+
                           escape(ref["issue"])+'</p><p>'+escape(ref["graph"])+'</p><code>'+
                           escape(ref["family_id"])+'</code></details>')
            out.append('</article>')
    return "".join(out)+'</body></html>\n'


def worklist(obj):
    return dict(scope=obj["scope"],proposal_sha256=logical(obj),human_verified=False,release_eligible=False,
                rows=[dict(proposed=e["proposed"],slot=e["withdraw_if_confirmed"],pilot=e["pilot_affected"],
                           origin_review=None,legal_basis=None,semantic_review=None,
                           rights_evidence=None,status="PENDING")
                      for e in sorted(obj["edges"],key=lambda x:(not x["pilot_affected"],x["proposed"]))])


def verify_files(owner):
    folder=owner/REPORT
    obj=assemble(owner)
    require(set(p.name for p in folder.iterdir())=={"proposal.json","review.json","REVIEW.html"},
            "unexpected proposal artifact")
    require(logical(load_json(checked_path(folder,"proposal.json")))==logical(obj),"proposal drift")
    require(logical(load_json(checked_path(folder,"review.json")))==logical(worklist(obj)),"review drift")
    require(checked_path(folder,"REVIEW.html").read_bytes()==render(obj).encode(),"viewer drift")
    return obj


if __name__=="__main__":
    root=Path.home()/".codex/vietlaw-v3/03-knowledge"
    directory=root/REPORT
    no_links(directory)
    if not directory.exists():
        obj=assemble(root)
        directory.mkdir(exist_ok=False)
        publish(directory/"proposal.json",obj)
        publish(directory/"review.json",worklist(obj))
        with (directory/"REVIEW.html").open("xb") as stream:
            stream.write(render(obj).encode())
    info=verify_files(root)
    print(json.dumps(dict(proposal=digest(directory/"proposal.json"),n=len(info["pending"]),
                          pairs=info["diagnostics"]["pairs_per_view"],
                          flagged=len(info["diagnostics"]["flagged_candidates"]),
                          release_eligible=False)))
