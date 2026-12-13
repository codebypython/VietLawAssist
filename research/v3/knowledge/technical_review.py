"""Triage actual AI assessments of open development material for the owner.

Never consume this as a human review receipt, license, split clearance or key.
Only a coordinator should consult it, after independent responses are frozen.
"""
from collections import Counter, defaultdict
from fractions import Fraction
from html import escape
import json
from pathlib import Path
import re

from .exercise_review import report as exercise_report
from .families import logical
from .recovery import checked_path, digest, load_json, no_links, publish, require
from .semantic_queue import assemble, verify_bundle, SIZE

TRIAGE = (
    "4cac7966ba9622550ad63373930db5d6c577a6139111670bb1d394c04605fb5c",
    "09ba30eef44875db1481743068bfbd6a5fd755087d1fe1014f210a1ba78b2fdb",
    "aa1e4f11e9d1df96e6e05da7ba9f87b84efe804252fad3cfd227705baf93436c",
    "5587cd16d557d73a728132ed2d7e61e753a3342713216ac6290827ff8c9398c4",
)
WORKLIST = "5ba4d604c0a9f27a7f4a5049d76fc88f91dc1d8f0a423ffd4a25ca9d37d90a67"
NOTES = "90a07bbae8bfb50a0d32aca156368143ed08c5397fafb9f124eb581164e9463a"
RIGHTS = "31bc8a98af22dbae3948a3939e328e5e9f60f55dc4a07589f92b4d0d0b600b3d"
PENDING="PENDING_HUMAN_REVIEW"


def _read(root,relative,pin):
    path=checked_path(root,relative)
    require(digest(path)==pin,"independent evidence changed")
    value=load_json(path)
    require(digest(path)==pin,"evidence changed while reading")
    return value


def components(pairs,labels):
    graph=defaultdict(set)
    for row in pairs:
        if row["signal"] in labels:
            a,b=row["left_id"],row["right_id"]
            graph[a].add(b)
            graph[b].add(a)
    seen=set()
    groups=[]
    for start in sorted(graph):
        if start in seen:
            continue
        todo=[start]
        group=set()
        while todo:
            current=todo.pop()
            if current in group:
                continue
            group.add(current)
            todo.extend(graph[current]-group)
        seen.update(group)
        groups.append(sorted(group))
    return groups


def triage(book,values):
    require(len(book["pairs"])==len(values)==218, "partial review")
    pairs=[]
    for i,(item,pair) in enumerate(zip(values,book["pairs"],strict=True)):
        require(type(item) is dict and set(item)=={"id","signal","reason"} and item["id"]==pair["id"]
                and item["signal"] in ("HOLD","CHECK","TOPIC")
                and type(item["reason"]) is str and 30<=len(item["reason"].strip())<=320,
                "unexpected machine note")
        pairs.append(dict(item,left_id=pair["left_id"],right_id=pair["right_id"],packet=i//SIZE+1))
    designs=book["designs"]
    groups=components(pairs,{"HOLD"})
    all_possible=components(pairs,{"HOLD","CHECK"})
    affected={i for group in groups for i in group}
    extended={i for group in all_possible for i in group}
    impact=Counter(designs[i]["task"]+"/"+designs[i]["split"] for i in affected)
    return dict(scope="OPEN_DESIGN_ONLY",pairs=pairs,signals=dict(Counter(r["signal"] for r in pairs)),
                hold_components=groups,hold_designs=len(affected),possible_components=all_possible,
                possible_designs=len(extended),impact=dict(sorted(impact.items())),
                by_split=dict(sorted(Counter(designs[i]["split"] for i in affected).items())),
                pending=sorted(designs),cleared=[],release_eligible=False)


def calculate(amounts):
    require(type(amounts) is dict and amounts,"missing allocation")
    total=Fraction()
    for amount in amounts.values():
        require(type(amount) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,15})(?:/[1-9][0-9]{0,15})?",amount),
                "invalid amount")
        number=Fraction(amount)
        require(str(number)==amount,"amount not reduced")
        total+=number
    return str(total)


def _triage_inputs(owner):
    book=assemble(owner)
    directory=owner/"drafts/leakage-004"
    require(digest(directory/"worklist.json")==WORKLIST,"unexpected worklist")
    verify_bundle(directory,book)
    values=[]
    for label,pin in zip("abcd",TRIAGE,strict=True):
        obj=_read(owner,f"evidence/triage-005-{label}/notes.json",pin)
        require(set(obj)=={"scope","rows"} and obj["scope"]=="OPEN_MACHINE_ONLY","machine scope")
        values.extend(obj["rows"])
    return triage(book,values)


EDITORIAL="545f1f6c2c6e0405d153b31da2826d0755dcf44abc18f8fcd3612ecc085c4509"
PINS={
    "k02-a005": "fa69072e083c2b9c1d7a3edcf0b83331334d5372906bcec5f916bd82c8789490",
    "k02-b005": "d622110211b8f095b52710188f5afa2b3708b206c739181ffe600c89af9e4f34",
    "k06-a005": "eed1300fe481f8c24c8130b3fc02e76b2a72c70ad55ed2c9784745c59aabffde",
    "k06-b005": "2cda4564d91487f2cbe932a6570da1ffe28bc817253ae44f0adda37d7ca31127",
    "k07-a005": "f48e1a0fe562e8a797a147202e2e4f2b94f3f1189594a96864b38117d2910572",
    "k07-b005": "5d8b43369248145c5ab2f71cb05b4f1cd59c8b6801c3ff0214826720ec03cec0",
    "rights-005": "21ccb67fdc435a908855b06b6640d76da2dba7ad1331ae8364470513d6e4bfb5"
}


def _canonical_amounts(row,mapping):
    amounts=row["amounts"]
    require(type(amounts) is dict and set(amounts)==set(mapping),"role mapping")
    # The original fraction reviewer emitted 0/1 for the excluded recipient.
    converted={mapping[k]:("0" if v=="0/1" else v) for k,v in amounts.items()}
    calculate(converted)
    return converted


def reconcile(owner,inputs):
    exercise_report()
    keys=load_json(owner/"drafts/oracle/candidate-key.json")
    draft=_read(owner,"evidence/semantic-005/editorial.json",EDITORIAL)
    roles_by_case=draft["roles"]
    sets=[inputs[f"k02-{k}005"]["rows"] for k in ("a","b")]
    require(all([r["id"] for r in rows]==list(keys) for rows in sets),"exercise inventory")
    result=[]
    for i,(identity,key) in enumerate(keys.items()):
        pair=[rows[i] for rows in sets]
        require(all(r["decision"]==key["decision"] and len(r["steps"])==5 and r["refs"]
                    and bool(r["missing"])==(i>=3) for r in pair),"decision needs adjudication")
        amount=None
        if i<3:
            a,b=[_canonical_amounts(r,roles) for r,roles in zip(pair,roles_by_case[i],strict=True)]
            require(a==b and {k:v for k,v in a.items() if v!="0"}==key["final"]
                    and calculate(a)==key["net"],"amount needs adjudication")
            amount=calculate(a)
        else:
            require(all(r["amounts"] is None and r["conditions"] for r in pair),"premature allocation")
        summary,caution=draft["comments"][i]
        result.append(dict(id=identity,decision=key["decision"],allocation_total=amount,
                      comparison="EXACT_AMOUNTS_WITH_ASSUMPTIONS" if amount else "CONDITIONAL_READING",
                      summary=summary,caution=caution,status=PENDING))
    return result


def verified_inputs(owner):
    result={}
    for folder,pin in PINS.items():
        obj=_read(owner,f"evidence/{folder}/review.json",pin)
        require(obj["scope"]=="AI_ANALYSIS_OPEN" and obj["release_eligible"] is False
                and obj["human_verified"] is False, "not machine evidence")
        result[folder]=obj
    return result
def revised_exercises(owner):
    """A separate, unapproved wording proposal. No answers in the reviewer copy."""
    exercise_report()
    cases=load_json(owner/"drafts/oracle/exercises.json")
    draft=_read(owner,"evidence/semantic-005/editorial.json",EDITORIAL)
    edits=draft["edits"]
    rows=[]
    for case,extra in zip(cases,edits,strict=True):
        origin=case["prompt"]
        if case["id"]=="ORACLE-K02-002":
            before,after=draft["substitution"]
            require(origin.count(before)==1,"unexpected value basis")
            origin=origin.replace(before,after)
        rows.append(dict(id=case["id"]+"-D005",parent=case["id"],parent_sha256=logical(case),
                         prompt=origin+" "+extra))
    return dict(scope="ORIGINAL_DEVELOPMENT_ONLY",status="PROPOSED_REWORDING",
                human_verified=False,release_eligible=False,rows=rows)


def analyze(owner):
    inputs=verified_inputs(owner)
    draft=_read(owner,"evidence/semantic-005/editorial.json",EDITORIAL)
    scope=_read(owner,"evidence/scope-005.json","bbc2b54b12b4de458830c55a6d60a5ae5e9ac82787b504fb919ea36afe24345b")
    require(scope["draft_use"] is True and not scope["human_verified"],"authorization boundary")
    _read(owner,"inventory-rights.json",RIGHTS)
    notes=_read(owner,"drafts/academic/notes.json",NOTES)["notes"]
    require(draft["input_pins"]==PINS and draft["human_verified"] is False
            and draft["release_eligible"] is False,"editorial scope")
    require(len(inputs["k06-a005"]["unit_reviews"])==70 and
            len(inputs["k06-b005"]["boundary_probes"])==21 and
            inputs["k06-b005"]["counts"]["high_priority_reviewed"]==40 and
            inputs["k07-b005"]["pointer_summary"]["counts"]["pointers"]==85 and
            len(inputs["rights-005"]["items"])==14,"review coverage")
    rows=[]
    by_id={r["id"]:r for r in notes}
    expected=list(by_id)
    require(expected==[f"AC-{i:02}" for i in range(1,9)],"academic inventory")
    for label in ("k07-a005","k07-b005"):
        ids=[r["id"] for r in inputs[label]["rows"]]
        require(len(ids)==8 and set(ids)==set(expected),"academic review mismatch")
    for key,(definition,example,counterexample,action) in zip(expected,draft["revisions"],strict=True):
        note=by_id[key]
        rows.append(dict(id=key,title=note["title"],proposal_id=key+"-D005",parent_sha256=logical(note),
                         definition=definition,example=example,counterexample=counterexample,
                         action=action,review_sources=["k07-a005","k07-b005"],
                         status=PENDING,training_permission="UNKNOWN"))
    return dict(owner="03",scope="AI_ANALYSIS_OPEN",draft_use="RV01",input_pins=PINS,triage_pins=TRIAGE,
                human_signatures=0,human_verified=False,release_eligible=False,inheritance=reconcile(owner,inputs),
                academic=rows,legal_findings=draft["legal"],rights_actions=draft["rights"],open_designs=_triage_inputs(owner))
def render(result):
    """Passive coordinator view. No links to applicant data or editable review forms."""
    out=['''<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>VLA 03 · Đối chiếu nội bộ 005</title><style>
body{max-width:76rem;margin:auto;padding:3vw;font:1rem/1.55 system-ui;color:#122d40;background:#f8f7f2}
h1,h2,h3{line-height:1.2}h1{font-size:clamp(1.7rem,4vw,3rem)}h2{margin-top:2.4rem;border-top:3px solid #11655b;padding-top:.8rem}
p,li{max-width:80ch}a{color:#005950}nav a{display:inline-block;padding:.3em .8em .3em 0}
strong{color:#8a3806}code,dd{overflow-wrap:anywhere}article{padding:.5rem 1rem;margin:1rem 0;background:white;border-left:4px solid #b4d2cb}
details{background:white;padding:.75rem;margin:.55rem 0}summary{cursor:pointer;font-weight:650}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,20rem),1fr));gap:1rem}
.grid div{padding:1rem;background:#e1f0eb}b{display:block;font-size:1.4rem}
@media print{article{break-inside:avoid}nav{display:none}}
</style></head><body id="top"><p>VIETLAWASSIST V3 · RV01 · NỘI BỘ 005</p>
<h1>Đối chiếu độc lập trên tài liệu mở</h1>
<p><strong>Chỉ dành cho điều phối.</strong> Tách bản này khỏi hồ sơ giải độc lập để tránh gợi ý đáp án.
RV01 cho phép dùng kết quả AI để soạn và sửa bản nội bộ. Chưa có chữ ký người duyệt,
xác nhận quyền của bên cấp hoặc quyết định phát hành.</p>
<nav><a href="#k02">K02 · Năm bài</a><a href="#k06">K06 · Luật</a>
<a href="#k07">K07 · Học liệu</a><a href="#rights">Quyền</a><a href="#k08">K08 · Giữ để rà</a>
<a href="index.json">Dữ liệu đối chiếu</a></nav>''']
    out.append('<h2 id="k02">K02 · Kết quả của hai lượt giải tách biệt</h2>'
               '<p>Đơn vị triệu đồng. Hai bên chỉ nhận đề mở. So riêng quyết định, từng vai trò và tổng theo phân số. '
               'Đối chiếu điều kiện và căn cứ là phần nhận xét chuyên môn, chưa có chữ ký xác thực.</p>')
    for row in result["inheritance"]:
        out.append('<article><h3>'+escape(row["id"])+'</h3><p>'+escape(row["summary"])+'</p>'
                   '<p>'+escape(row["caution"])+'</p></article>')
    out.append('<h2 id="k06">K06 · Điểm cần quyết định về nguồn và thời gian</h2>')
    for line in result["legal_findings"]:
        out.append('<p>'+escape(line)+'</p>')
    out.append('<h2 id="k07">K07 · Đề xuất biên tập riêng cho từng mục</h2>'
               '<p>Giữ nguyên bản gốc. Định nghĩa dưới đây là diễn giải học tập của AI. '
               'Chưa xác thực ấn bản, quyền huấn luyện hoặc liên kết trích dẫn.</p>')
    for row in result["academic"]:
        out.append('<article><h3>'+escape(row["id"]+' · '+row["title"])+'</h3>')
        for key,label in (("definition","Nội dung"),("example","Ví dụ"),("counterexample","Phản ví dụ"),
                          ("action","Khi rà")):
            out.append('<p><strong>'+label+'</strong> · '+escape(row[key])+'</p>')
        out.append('</article>')
    out.append('<p>Đã rà 85 con trỏ, trong đó 70 khớp toàn bộ bản đối chiếu. '
               '5 trường hợp khác nội dung liên quan Điều 10, 11 và 14 BLHS cần xem lại. '
               '8 tham chiếu bổ sung của AC-04 và AC-05 nằm ngoài sổ 85. Chưa duyệt trích dẫn.</p>')
    out.append('<h2 id="rights">Hồ sơ quyền</h2>')
    for line in result["rights_actions"]:
        out.append('<p>'+escape(line)+'</p>')
    q=result["open_designs"]
    out.append(f"""<h2 id="k08">K08 · Kiểm chéo thiết kế</h2>
<div class="grid"><div><b>{q["signals"]["HOLD"]} cặp ưu tiên</b>{q["hold_designs"]} thiết kế trong
{len(q["hold_components"])} cụm</div><div><b>{q["signals"]["CHECK"]} cặp cần kiểm thêm</b>
{q["possible_designs"]} thiết kế nếu gộp hai mức</div><div><b>{q["signals"]["TOPIC"]} cặp chung chủ đề</b>
Tất cả 218 cặp vẫn chờ người duyệt</div></div>
<p>Mỗi cạnh ưu tiên tạm giữ cả cụm liên thông trong luồng soạn nội bộ. Không dịch chuyển họ
giữa các tập. Nếu xác nhận trùng, cần đăng ký họ độc lập thay thế ở phiên bản mới trước khi viết câu.
Chưa có đề hoặc đáp án thật của pilot.</p>""")
    for signal,title in [("HOLD","Tạm giữ"),("CHECK","Đối chiếu thêm"),("TOPIC","Cùng chủ đề hoặc từ ngữ")]:
        out.append('<details'+(' open' if signal=="HOLD" else '')+'><summary>'+title+'</summary>')
        for pair in q["pairs"]:
            if pair["signal"]==signal:
                out.append('<article><h3>'+escape(pair["id"])+f' · Lô {pair["packet"]:02}</h3><p>'+
                           escape(pair["reason"])+'</p><code>'+escape(pair["left_id"]+' ↔ '+pair["right_id"])+'</code></article>')
        out.append('</details>')
    return "".join(out)+'<a href="#top">Đầu trang</a></body></html>\n'


def verify_record(owner):
    directory=owner/"drafts/coordination-005"
    obj=analyze(owner)
    require(logical(load_json(checked_path(directory,"index.json")))==logical(obj),"review index drift")
    require(checked_path(directory,"REVIEW.html").read_bytes()==render(obj).encode(),"coordination page drift")
    require({i.name for i in directory.iterdir()}=={"index.json","REVIEW.html"},"unexpected review file")
    draft=checked_path(owner,"drafts/exercises-005/proposal.json")
    require(logical(load_json(draft))==logical(revised_exercises(owner)),"wording proposal drift")
    return obj


if __name__=="__main__":
    root=Path.home()/".codex/vietlaw-v3/03-knowledge"
    directory=root/"drafts/coordination-005"
    no_links(directory)
    obj=analyze(root)
    if not directory.exists():
        directory.mkdir()
        with (directory/"REVIEW.html").open("xb") as stream:
            stream.write(render(obj).encode("utf-8"))
        publish(directory/"index.json",obj)
    draft=root/"drafts/exercises-005/proposal.json"
    if not draft.exists():
        publish(draft,revised_exercises(root))
    verify_record(root)
    print(json.dumps(dict(index_sha256=digest(directory/"index.json"),
                          analysis=len(obj["input_pins"]),open_pairs=len(obj["open_designs"]["pairs"]),
                          held=obj["open_designs"]["hold_designs"],release_eligible=False)))
