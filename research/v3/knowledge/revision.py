"""Record the second open design pass without implicitly authorizing new families."""
from html import escape
from pathlib import Path

from .academic_routes import build_routes
from .alternatives import (STRATA, TYPES, assign, diagnostics, read_pinned,
                           source_material, MODE_REQUIREMENTS, validate_specs)
from .families import logical
from .recovery import digest, load_json, publish, no_links, checked_path, require
from .showcase import verify_page

FIRST="b36153b1df2863fd903b172e83d4b71880be5daa6f3f0184fc3242039346f517"
EDITORIAL="cf80254fefc40f50602e18d1d52b7df5cefcc6ca6534eb1f88c52bb19e3ae5b7"
ROUTES="63b3815f04506343eb42fa17d50b47a9de365f211b423af2b8aebde1cd4eb880"
REVIEWED=(0,2,3,4,6,9,10,15,18,19,25,33,34,36,41,42,44)
OUTPUT="drafts/revision-006"


def make_draft(owner):
    editorial=read_pinned(owner,"evidence/alternatives-006/editorial.json",EDITORIAL)
    require(editorial["proposal_sha256"]==FIRST and not editorial["release_eligible"],"wrong origin")
    return [dict(row,difference=row["reason"]) for row in editorial["rows"]]


def refresh(first,second):
    items=first["proposals"]
    review=[items[i]["family_id"] for i in REVIEWED]
    require(len(second)==len(review) and [r["replaces"] for r in second]==review,"bad replacement list")
    require(all(set(r)==TYPES|{"reason","replaces"} for r in second),"unexpected fields")
    prior={r["family_id"]:r for r in items}
    forbidden={v[field] for v in items for field in ("issue","graph")}
    for row in second:
        original=prior[row["replaces"]]
        require(all(row[k]==original[k] for k in STRATA),"changed stratum")
        require(row["issue"] not in forbidden and row["graph"] not in forbidden,"same brief")
        require(25<len(row["reason"])<=500,"rationale required")
    updated={r["replaces"]:r for r in second}
    return [{k:updated.get(r["family_id"],r)[k] for k in sorted(TYPES)} for r in items]


def reroute(owner):
    routes=read_pinned(owner,"evidence/routes-006/routes.json",ROUTES)
    require(logical(routes)==logical(build_routes(owner)) and not routes["citation_allowed"]
            and not routes["training_allowed"] and not routes["release_eligible"],"route state")
    return [dict(note=note["id"],target=item["target"],resolution=item["resolution"],
                 batch=item["queue"]["batch_id"] if item.get("queue") else None)
            for note in routes["academic_to_k06"] for item in note["candidates"]]


def build(owner):
    first=read_pinned(owner,"drafts/alternatives-006/proposal.json",FIRST)
    reg,hold,pilot,_=source_material(owner)
    second=make_draft(owner)
    new=refresh(first,second)
    validate_specs(reg,hold,new)
    update=assign(reg,hold,pilot,new)
    removed=[v["replaces"] for v in second]
    superseded=[r for r in first["proposals"] if r["family_id"] in removed]
    # Never compare a surviving design to itself as if it were a distinct contact.
    history=reg+superseded
    diag=diagnostics(history,update["candidates"],hold|set(removed))
    fresh={r["family_id"]:r for r in update["candidates"]}
    original={r["family_id"]:r for r in first["proposals"]}
    require(len(set(fresh)-set(original))==len(second)
            and not set(removed)&set(fresh),"incorrect identity retention")
    prior_split={r["family_id"]:r["split"] for r in first["proposals"]}
    moves=sorted(k for k in set(fresh)&set(original) if fresh[k]["split"]!=prior_split[k])
    pilot_rows=[r for r in update["edges"] if r["pilot_affected"]]
    require(len(pilot_rows)==7,"pilot changes")
    revisions=dict(coverage=len(fresh),contacts_per_view=diag["pairs_per_view"],
                   new_only_contacts=len(second)*(len(reg)+len(original))+len(second)*(len(second)-1)//2,
                   pilot_proposal=update["proposed_pilot"],unregistered_split_changes=moves,
                   proposed_digest=update["proposed_digest"])
    return dict(scope="OPEN_ONLY_DRAFT",parent=FIRST,changes=EDITORIAL,
        approval_count=0,human_verified=False,release_eligible=False,locked=False,
        first_revision=dict(coverage=len(original),risk_ids=removed),second_revision=revisions,
        withdrawn_designs=removed,diagnostics=diag,edges=update["edges"],pending=sorted(fresh),
        pilot_checks=pilot_rows,impact=first["impact"],route_pin=ROUTES,academic_routes=reroute(owner),
        proposals=list(fresh.values()),fresh_review=[dict(family_id=k,pending=True) for k in sorted(fresh)],
        suspicion_log=[dict(previous=v["replaces"],reason=v["reason"]) for v in second])


def generate(result):
    from .alternatives import open_registry
    first=load_json(Path.home()/".codex/vietlaw-v3/03-knowledge/drafts/alternatives-006/proposal.json")
    before={r["family_id"]:r for r in first["proposals"]}
    # Use a separate summary because neighbours now include discarded proposals.
    all_rows={r["family_id"]:r for r in open_registry()+first["proposals"]+result["proposals"]}
    near={i["id"]:i for i in result["diagnostics"]["neighbours"]}
    pilot={r["proposed"] for r in result["pilot_checks"]}
    counts=result["second_revision"]
    page=['''<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Đợt 006 · Rà đề xuất</title><style>
body{font:17px/1.5 system-ui;max-width:69rem;margin:auto;padding:2vw;color:#15393e;background:#f9f8f3}
h1,h2,h3{line-height:1.2}h2{border-top:3px solid #167364;padding-top:1rem;margin-top:2rem}
a{color:#056359}strong{color:#853909}p{max-width:82ch}code{overflow-wrap:anywhere}
details{background:white;padding:.8rem;margin:.5rem 0;border-left:4px solid #87baae}summary{cursor:pointer}
td,th{padding:.5rem;border-bottom:1px solid #d7e0df;text-align:left}table{width:100%;border-collapse:collapse}
</style></head><body id="top"><p>VLA · 03 · 006</p>
<h1>Rà phương án cho 45 chỗ trống</h1>
<p><strong>Chưa thay sổ K08.</strong> Giữ 7 vị trí pilot trong phương án để đối chiếu,
chưa đưa bất kỳ đề xuất nào vào tập thật. 17 mô tả cũ đã được rút khỏi phương án này sau khi đọc so sánh.
Không dùng các nhận xét ở đây làm kết luận đã hết rò rỉ.</p>
<p><a href="#first">Mục đã thay</a> · <a href="#sources">Tra học liệu</a> ·
<a href="index.json">Tải dữ liệu đối chiếu</a></p>''']
    page.append(f'<p>Mỗi lượt so {counts["contacts_per_view"]:,} cặp với ít nhất một vị trí đề xuất, gồm cả so với 17 ý đã rút. '
                f'Có {counts["new_only_contacts"]:,} cặp liên quan tới nội dung viết lại. '
                f'Trong nhóm chỉ tồn tại ở bản nháp, có {len(counts["unregistered_split_changes"])} ý được xếp lại theo băm. '
                'Không dịch chuyển các họ đã đăng ký.</p>')
    for r in sorted(result["proposals"],key=lambda r:(r["family_id"] not in pilot,r["task"],r["family_id"])):
        key=r["family_id"]
        tag="Ưu tiên pilot · " if key in pilot else ""
        page.append('<details><summary>'+tag+escape(r["issue"])+'</summary><p>'+escape(r["graph"])+'</p><p>'+
                    escape(r["task"]+" · "+r["split"]+" · "+r["topic"]+" · "+r["difficulty"]+" · "+r["outcome"])+'</p>')
        for title,body in [("Mục tiêu",r["learning_objective"]),("Cần kiểm",MODE_REQUIREMENTS[r["task"]]),
                           ("Nguồn cần xác minh"," · ".join(r["source_needs"]))]:
            page.append("<p><b>"+title+"</b> · "+escape(body)+"</p>")
        for field,label in [("prior_any","Lịch sử gần nhất"),("prior_other_split","Khác tập"),("new_peer","Trong nhóm mới")]:
            contact=near[key][field]
            page.append(f'<p>{label} · {contact["cosine"]:.4f} · '+escape(all_rows[contact["id"]]["issue"])+'</p>')
        page.append('<code>'+escape(key)+'</code></details>')
    page.append('<h2 id="first">17 mô tả đã rút</h2>')
    for row in result["suspicion_log"]:
        page.append('<details><summary>'+escape(before[row["previous"]]["issue"])+'</summary><p>'+
                    escape(row["reason"])+'</p></details>')
    page.append('<h2 id="sources">K07 → K06</h2><p>82 lượt tra, 77 đích. '
                'Ưu tiên bổ sung tám mục còn trống và 20 vị trí mới khớp cấp điều. Không thay việc xác minh bản gốc.</p>'
                '<table><tr><th>Mục</th><th>Đích cần kiểm</th><th>Mức tìm được</th><th>Lô</th></tr>')
    labels={"UNRESOLVED_NO_QUEUE_ITEM":"Thiếu","ARTICLE_QUEUE_ITEM_ONLY":"Cấp điều","EXACT_QUEUE_ITEM":"Đúng mục"}
    for r in sorted(result["academic_routes"],key=lambda r:(list(labels).index(r["resolution"]),r["note"],r["target"])):
        page.append('<tr>'+''.join('<td>'+escape(s)+'</td>' for s in (r["note"],r["target"],labels[r["resolution"]],
                       r["batch"] or "Chưa có"))+'</tr>')
    return "".join(page)+'</table><p><a href="#top">Đầu trang</a></p></body></html>\n'


def verify_review(owner):
    verify_page(owner)
    folder=owner/OUTPUT
    data=build(owner)
    require(logical(load_json(checked_path(folder,"index.json")))==logical(data),"revision mismatch")
    require(checked_path(folder,"REVIEW.html").read_bytes()==generate(data).encode(),"revision display")
    return data


if __name__=="__main__":
    owner=Path.home()/".codex/vietlaw-v3/03-knowledge"
    directory=owner/OUTPUT
    no_links(directory)
    if not directory.exists():
        obj=build(owner)
        page=generate(obj)
        directory.mkdir()
        publish(directory/"index.json",obj)
        with (directory/"REVIEW.html").open("xb") as handle:
            handle.write(page.encode())
    o=verify_review(owner)
    print(len(o["fresh_review"]),o["second_revision"]["new_only_contacts"],
          o["diagnostics"]["pairs_per_view"],len(o["diagnostics"]["flagged_candidates"]),digest(directory/"index.json"))
