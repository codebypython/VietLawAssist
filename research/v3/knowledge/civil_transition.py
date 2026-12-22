"""Review routing for the original 91/2015/QH13, articles 688 and 689.

No authorization, no case-law selection, no deadline arithmetic. Dates are
civil days in Vietnam. A lookup date is never an input to a legal branch.
"""
from dataclasses import asdict, dataclass
from pathlib import Path
from hashlib import sha256
import argparse
import json

from . import civil_scan, legal, official
from .inventory import static_db
from .recovery import checked_path, digest, load_json, require

EFFECTIVE = "2017-01-01"
OLD, NEW = "33/2005/QH11", "91/2015/QH13"
DB = "evidence/P0.3/default-2-temp/v2_runtime_data0/vietlaw_v2.db"
DB_PIN = "601566a5d5e8fc59de02698ba79a405f86fcad2264e0d59423ffb64735ed151a"
META = "legal-snapshot/MANIFEST.json"
META_PIN = "25d19b62577919eda677ee83fa6abf67b3832ff27ccc02716000ec51cd0d6e2c"
PREVIOUS = "coordination/03/K06/008/receipt.json"
PREVIOUS_PIN = "f7ad8e83abf7014ef2fc72ccf68b621d556e610c4de895138bf1b1356fb35fe1"
PENDING = dict(civil_scan.DENY, status="PENDING_REVIEW", cloud=False)


@dataclass(frozen=True)
class Facts:
    issue: str
    event_on: str | None
    formed_on: str | None = None
    stage: str | None = None  # at entry into force
    content_fits: bool | None = None
    form_fits: bool | None = None
    agreement: str | None = None
    completed_on: str | None = None
    disputed: bool | None = None
    decided_on: str | None = None
    civil_basis: bool | None = None
    searched_on: str | None = None


def _validate(f):
    require(type(f) is Facts and f.issue in ("transaction","limitation","cassation","reopening"),
            "Unsupported issue")
    for day in (f.formed_on,f.event_on,f.completed_on,f.decided_on,f.searched_on):
        if day is not None:
            legal.civil_date(day)
    for flag in (f.content_fits,f.form_fits,f.disputed,f.civil_basis):
        require(flag is None or type(flag) is bool, "Expected a boolean or null")
    require(f.stage in (None,"pending","ongoing","completed"), "Unknown performance stage")
    require(f.agreement in (None,"none","unilateral","amend_and_apply","unclear"), "Unknown agreement")
    case = f.issue in ("cassation","reopening")
    if case:
        require(f.formed_on is None, "Do not mix court and transaction events")
    else:
        require(f.decided_on is None and f.civil_basis is None, "Unexpected court facts")
    if f.issue!="transaction" or (f.formed_on and f.formed_on>=EFFECTIVE):
        require(all(x is None for x in (f.stage,f.content_fits,f.form_fits,f.agreement,
                                        f.completed_on,f.disputed)), "Inapplicable transaction fields")
    if f.stage=="completed":
        require(f.completed_on is None or f.completed_on<EFFECTIVE, "Completion must precede cutoff")
        require(all(x is None for x in (f.form_fits,f.content_fits,f.agreement)),
                "Compatibility only used for pending or ongoing transactions")
    else:
        require(f.completed_on is None and f.disputed is None, "Completion facts require completed stage")
    if f.event_on:
        require(all(d is None or d<=f.event_on for d in (f.formed_on,f.decided_on,f.completed_on)),
                "Event chronology invalid")
    if f.formed_on and f.completed_on:
        require(f.formed_on<=f.completed_on, "Completion precedes formation")


def triage(f):
    """Return a review path, never a boolean usable as a transition grant."""
    _validate(f)

    def result(code, *anchors, candidate=None, missing=()):
        return dict(code=code, anchors=["start","end",*anchors],
                    candidate=candidate, missing=list(missing), **PENDING)

    if not f.event_on:
        return result("MISSING",missing=["event_on"])
    if f.event_on<EFFECTIVE:
        return result("HISTORICAL")
    if f.issue in ("cassation","reopening"):
        if not f.decided_on:
            return result("MISSING","p2",missing=["decided_on"])
        if f.decided_on>=EFFECTIVE or f.civil_basis is False:
            return result("OUTSIDE_RULE","p2")
        if f.civil_basis is None:
            return result("MISSING","p2",missing=["civil_basis"])
        return result("EXCLUDE_2015_BASIS","p2")

    if not f.formed_on:
        return result("MISSING","lead",missing=["formed_on"])
    if f.formed_on>=EFFECTIVE:
        return result("CHECK_2015",candidate=NEW)
    if f.issue=="limitation":
        return result("LIMITATION","lead","d",candidate=NEW)
    if not f.stage:
        return result("MISSING","lead",missing=["stage"])
    if f.stage=="completed":
        if not f.completed_on:
            return result("MISSING","lead","c",missing=["completed_on"])
        if f.disputed is None:
            return result("MISSING","lead","c",missing=["disputed"])
        if not f.disputed:
            return result("OUTSIDE_RULE","lead","c")
        return result("OLD_DISPUTED","lead","c",candidate=OLD)

    key="a1" if f.stage=="pending" else "a2"
    missing=[name for name in ("content_fits","form_fits") if getattr(f,name) is None]
    if missing:
        return result("MISSING","lead",key,"b",missing=missing)
    if f.content_fits!=f.form_fits:
        return result("MIXED_REVIEW","lead",key,"b")
    if f.content_fits:
        return result("COMPATIBLE","lead","b",candidate=NEW)
    if f.stage=="ongoing":
        return result("OLD_ONGOING","lead","a2",candidate=OLD)
    if f.agreement in (None,"unclear"):
        return result("MISSING","lead","a1",missing=["agreement"])
    if f.agreement=="amend_and_apply":
        return result("EXCEPTION_REVIEW","lead","a1",candidate=NEW)
    return result("OLD_PENDING","lead","a1",candidate=OLD)


# Zero-based half-open offsets in the NFC/space-normalized article body.
# Both limbs of point a are in one HTML block. Article 689 has two unlabelled blocks.
PARTS = {
    "lead":(688,1,0,125), "a1":(688,2,126,583), "a2":(688,2,584,820),
    "b":(688,3,821,988), "c":(688,4,989,1234), "d":(688,5,1235,1291),
    "p2":(688,6,1292,1485), "start":(689,1,0,62), "end":(689,2,63,142),
}


def read_bodies(home):
    with static_db(checked_path(home,DB),DB_PIN) as (db,_):
        rows=db.execute("""SELECT article_number,content FROM articles
            WHERE law_code='BLDS2015' AND source_doc=? AND article_number IN (688,689)
            AND effective_date=? ORDER BY article_number""",(NEW,EFFECTIVE)).fetchall()
    require([n for n,_ in rows]==[688,689],"Unexpected article identity")
    return dict(rows)


def evidence(home,articles):
    """Bind source and selector against the scan, VBPL and both snapshot projections."""
    require(set(articles)=={688,689},"Unexpected article scope")
    require(digest(checked_path(home.parent,PREVIOUS))==PREVIOUS_PIN, "K06/008 changed")
    require(digest(checked_path(home,META))==META_PIN, "Snapshot metadata changed")
    require(digest(checked_path(home,civil_scan.ARTIFACT))==civil_scan.PIN, "PDF locators changed")
    meta=load_json(home/META)
    # Newlines delimit clauses. Do not pass a collapsed article to the structure parser.
    originals=articles
    articles={n:legal.normal(body) for n,body in originals.items()}
    by_id=civil_scan.inputs(home)
    scan=load_json(home/civil_scan.ARTIFACT)
    index=civil_scan.index_rows(home,scan)
    anchors={}
    versions=[]
    for n in (688,689):
        pin=official.evidence_hash(articles[n])
        require(by_id[n]["official_normalized_sha256"]==index[n-1]["vbpl_body_sha256"]==pin,
                "Article differs from pinned VBPL")
        require(by_id[n]["location"]["heading_html_id"]==index[n-1]["heading_id"],"Heading mismatch")
        require(index[n-1]["document"]==2 and index[n-1]["file_page"]=={688:77,689:78}[n],
                "Attachment changed")
        segments=[]
        for k,(number,ordinal,start,end) in PARTS.items():
            if n!=number:
                continue
            paragraph=by_id[n]["location"]["body_paragraphs"][ordinal-1]
            require(paragraph["ordinal_after_heading"]==ordinal and 0<=start<end<=len(articles[n]),
                    "Invalid paragraph boundary")
            text=articles[n][start:end]
            segments.append(text)
            anchors[k]=dict(article=n,start_cp=start,end_cp=end,paragraph=ordinal,
                paragraph_id=paragraph["html_id"],sha256=official.evidence_hash(text),
                article_sha256=pin,heading_id=index[n-1]["heading_id"])
        require(" ".join(segments)==articles[n],"Uncovered source tokens")
    require(articles[688][584:].startswith("Giao dịch dân sự đang được thực hiện")
            and "01 tháng 01 năm 2017" in articles[689][:62],"Transition split mismatch")

    with static_db(checked_path(home,"legal-snapshot/legal.sqlite"),meta["sqlite_file_sha256"]) as (db,_):
        trigger,=db.execute("""SELECT effective_day,legal_locator,review FROM transition_candidate
            WHERE law_code='BLDS2015' AND article_number='688'""").fetchall()
        require(tuple(trigger)==(EFFECTIVE,NEW,"PENDING_REVIEW"),"Trigger mismatch")
        for n in (688,689):
            spans=legal.parse_structure(originals[n])
            require(len(spans)==(7 if n==688 else 1),"Lost article structure")
            for source in ("P18","F-STATUTES"):
                name=f"{source}:BLDS2015:{n}"
                rows=db.execute("""SELECT s.unit_kind,s.clause,s.point,s.start_cp,s.end_cp,s.canonical_sha256
                    FROM article_version a JOIN source_span s ON a.id=s.article_id
                    WHERE a.id=? AND a.article_number=? AND a.source_id=? AND a.law_code='BLDS2015'
                    AND a.observed_date=? AND a.gate='PENDING_REVIEW' ORDER BY s.ordinal""",
                    (name,str(n),source,EFFECTIVE)).fetchall()
                require([tuple(row) for row in rows]==[(s.kind,s.clause,s.point,s.start,s.end,s.canonical_sha256)
                        for s in spans],"Snapshot unit identity mismatch")
                for kind,clause,point,start,end,pin in rows:
                    versions.append(dict(edition=name,kind=kind,clause=clause,point=point,
                                         start_cp=start,end_cp=end,canonical_sha256=pin))
    require(len(versions)==16,"Source span count")
    return dict(edition=NEW,prior=OLD,effective=EFFECTIVE,previous_receipt=PREVIOUS_PIN,
                vbpl=official.BLDS_HTML,fragment_sha256=official.BLDS_FRAGMENT_SHA,
                metadata_sha256=META_PIN,db_sha256=DB_PIN,snapshot_sha256=meta["sqlite_file_sha256"],
                scan_sha256=civil_scan.PIN,pdf=scan["documents"][1],attachment_pages=[77,78],
                anchors=anchors,bindings=versions,**PENDING)


def refetch(home):
    raw=official.fetch(official.BLDS_HTML)
    fragment=official.html_fragment(official.decode_html(raw))
    require(official.evidence_hash(fragment)==official.BLDS_FRAGMENT_SHA,"Official extract changed")
    docs=official.parse_blds(fragment,range(1,690))
    articles={n:docs[n].text for n in (688,689)}
    originals=read_bodies(home)
    require(articles=={n:legal.normal(t) for n,t in originals.items()},"Whole article mismatch")
    audit=evidence(home,originals)
    for anchor in audit["anchors"].values():
        doc=docs[anchor["article"]]
        require(doc.heading.id==anchor["heading_id"] and
                doc.paragraph_ids[anchor["paragraph"]-1]==anchor["paragraph_id"],"HTML id mismatch")
    return dict(source_sha256=civil_scan.identity(audit),fragment_sha256=official.BLDS_FRAGMENT_SHA,
                response_sha256=sha256(raw).hexdigest(),response_bytes=len(raw),**PENDING)


def exercises():
    before,day,after="2016-12-31",EFFECTIVE,"2017-01-02"
    yield Facts("transaction",None,formed_on=before)
    yield Facts("transaction",after)
    yield Facts("transaction",before,formed_on=before)
    yield Facts("transaction",day,formed_on=day)
    yield Facts("transaction",after,formed_on=after)
    yield Facts("transaction",day,formed_on=before)
    for stage in ("pending","ongoing"):
        for content,form in ((True,True),(True,False),(False,True),(True,None),(None,True)):
            yield Facts("transaction",after,before,stage,content,form)
        for a in (None,"none","unilateral","amend_and_apply","unclear"):
            yield Facts("transaction",after,before,stage,False,False,a)
    for dispute in (True,False,None):
        yield Facts("transaction",after,"2016-01-01","completed",completed_on=before,disputed=dispute)
    yield Facts("transaction",after,"2016-01-01","completed",disputed=True)
    for d in (before,day,after):
        yield Facts("limitation",after,d)
    for issue in ("cassation","reopening"):
        for d in (before,day,after):
            yield Facts(issue,after,decided_on=d,civil_basis=True)
        yield Facts(issue,after,decided_on=before,civil_basis=False)
        yield Facts(issue,after,decided_on=before)


def compile_review(home):
    sources=evidence(home,read_bodies(home))
    items=[]
    for i,f in enumerate(exercises(),1):
        entry=dict(id=f"TR-{i:02d}",facts=asdict(f),source_sha256=civil_scan.identity(sources))
        items.append(dict(entry,digest=civil_scan.identity(entry)))
    return dict(owner="03",sources=sources,items=items,received=0,**PENDING)


def blank_form(packet,slot):
    require(slot in ("A","B"),"Unknown reviewer slot")
    return dict(slot=slot,queue_sha256=civil_scan.identity(packet),reviewer=None,independence=None,
                qualification=None,start=None,end=None,items=[
                dict(id=i["id"],digest=i["digest"],decision=None,missing=None,reason=None,
                     version=None,locator=None,authority=None,transition=None,amendments=None,
                     rights=None,signature=None) for i in packet["items"]])


def technical(packet):
    return [dict(id=i["id"],digest=i["digest"],**triage(Facts(**i["facts"]))) for i in packet["items"]]


def verify_output(home,packet,results,form_a,form_b):
    expected=compile_review(home)
    for actual,ref in ((packet,expected),(results,technical(expected)),(form_a,blank_form(expected,"A")),
                       (form_b,blank_form(expected,"B"))):
        require(civil_scan.identity(actual)==civil_scan.identity(ref),"Transition review data changed")
    return True


def review_page(packet):
    """Offline read-only prompt index. Reviewers get separate blank copies, no machine choices."""
    from html import escape
    labels={"transaction":"Giao dịch","limitation":"Thời hiệu","cassation":"Giám đốc thẩm",
            "reopening":"Tái thẩm"}
    stages={"pending":"chưa thực hiện","ongoing":"đang thực hiện","completed":"đã thực hiện xong"}
    agreements={"none":"Không có thỏa thuận","unilateral":"Chỉ một bên đề nghị",
                "amend_and_apply":"Các bên thỏa thuận sửa đổi, bổ sung để phù hợp và áp dụng BLDS 2015",
                "unclear":"Có nói đến thỏa thuận, chưa rõ nội dung"}
    yes_no={True:"Có",False:"Không"}
    def val(x,table=None):
        if x is None:
            return "Chưa nêu"
        return escape(table[x] if table is not None else x)
    rows=[]
    for item in packet["items"]:
        f=Facts(**item["facts"])
        fields=[("Ngày sự kiện cần xem xét",val(f.event_on))]
        if f.issue in ("cassation","reopening"):
            fields.extend([("Ngày Tòa án giải quyết",val(f.decided_on)),
                           ("Giải quyết theo pháp luật dân sự",val(f.civil_basis,yes_no))])
        else:
            fields.append(("Ngày xác lập",val(f.formed_on)))
        if f.issue=="transaction" and f.formed_on and f.formed_on<EFFECTIVE:
            fields.append(("Tình trạng tại mốc hiệu lực",val(f.stage,stages)))
            if f.stage=="completed":
                fields.extend([("Hoàn thành ngày",val(f.completed_on)),
                               ("Có tranh chấp",val(f.disputed,yes_no))])
            elif f.stage in ("pending","ongoing"):
                fields.extend([("Nội dung phù hợp",val(f.content_fits,yes_no)),
                               ("Hình thức phù hợp",val(f.form_fits,yes_no)),
                               ("Thỏa thuận",val(f.agreement,agreements))])
        details="".join(f"<dt>{key}</dt><dd>{value}</dd>" for key,value in fields)
        code=escape(item["id"])
        rows.append(f'<details id="{code}"><summary><b>{code}</b> {labels[f.issue]}</summary>'
                    f'<dl>{details}</dl><small>SHA256 · {escape(item["digest"])}</small></details>')
    return f"""<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>Rà soát giao dịch dân sự · 026</title>
<style>
body{{margin:auto;padding:24px 16px 50px;max-width:810px;background:#f4f6f4;color:#192e39;
font:16px/1.55 system-ui,sans-serif}}h1{{font:650 clamp(25px,4vw,36px)/1.18 system-ui}}
h2{{font-size:19px;margin:25px 0 10px}}p{{max-width:76ch}}small{{overflow-wrap:anywhere;color:#435c69}}
nav{{display:flex;flex-wrap:wrap;gap:10px;margin:18px 0}}
a{{color:#005f59;text-underline-offset:4px}}nav a{{border:1px solid #93bcb4;border-radius:7px;padding:8px 12px}}
details{{margin:8px 0;background:white;border:1px solid #c8d9d9;border-radius:9px;padding:12px 16px}}
summary{{cursor:pointer}}b{{color:#00645e;margin-right:14px}}
dl{{display:grid;grid-template-columns:minmax(170px,45%) 1fr;gap:8px}}dd{{font-weight:600;margin:0}}
@media(max-width:550px){{dl{{display:block}}dd{{margin:1px 0 8px}}}}
</style><main><b>VIETLAWASSIST · 03 / 026</b>
<h1>Chọn quy định theo thời điểm giao dịch</h1>
<p>{len(rows)} tình huống kỹ thuật chờ hai người rà soát độc lập. Mốc đối chiếu là 01/01/2017.
Ngày tra cứu không thay thế ngày sự kiện. “Chưa nêu” có nghĩa là thiếu dữ kiện.</p>
<nav><a href="queue.json">Dữ kiện và vị trí nguồn</a><a href="A.json">Phiếu A</a><a href="B.json">Phiếu B</a></nav>
<h2>Cách rà soát</h2>
<p>Mỗi người dùng một bản sao phiếu riêng. Ghi mã tình huống, quy định, đoạn, phiên bản, điều kiện còn thiếu,
lý do và bằng chứng quyền. Ghi nhận tư cách, thời gian và chữ ký theo quy trình. Không sửa bản gốc.
Chỉ mở kết quả kỹ thuật sau khi đã hoàn tất hai lượt độc lập.</p>
<p>Đọc <a href="{official.BLDS_HTML}" rel="noreferrer">Điều 688–689 trên cơ sở dữ liệu quốc gia</a>
và <a href="{civil_scan.SOURCES[1][0]}#page=77" rel="noreferrer">tệp Chính phủ thứ hai, trang 77–78</a>.
Phải rà soát sửa đổi và luật chuyên ngành. Chưa xác minh chữ ký tệp thứ hai hoặc quyền phát hành.</p>
<h2>Chọn tình huống để xem dữ kiện</h2>{"".join(rows)}
</main></html>
"""


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refetch",action="store_true")
    parser.add_argument("--example",choices=[f"TR-{i:02d}" for i,_ in enumerate(exercises(),1)])
    args=parser.parse_args()
    home=Path.home()/".codex/vietlaw-v3/03-knowledge"
    packet=compile_review(home)
    if args.refetch:
        output=refetch(home)
    elif args.example:
        output=next(x for x in technical(packet) if x["id"]==args.example)
    else:
        output=dict(rows=len(packet["items"]),queue_sha256=civil_scan.identity(packet),
                    source_sha256=civil_scan.identity(packet["sources"]),**PENDING)
    print(json.dumps(output,ensure_ascii=False))


if __name__=="__main__":
    main()
