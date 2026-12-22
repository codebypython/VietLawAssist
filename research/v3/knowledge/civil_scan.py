"""Map both scanned government attachments to the VBPL 95942 transcription.

All rendering and OCR is in memory. A page locator is for inspection only.
Neither text equivalence, certificate trust nor applicability follows from it.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
from urllib.request import build_opener, Request

from . import official, civil_crossrefs as cr
from .authority import PINS
from .recovery import checked_path, digest, load_json, require

ARTIFACT = "evidence/statutes-023/scan.json"
PRIOR = "evidence/readiness-020/civil/audit.json"
CROSSREF_SHA = "73a851d5acbd65a25c9e5b196cc3f145ce3d9186cc7792daf52e87828d5dd40a"
PIN = "2c53bc17f87d4fe49c60f83d13edfeafd046eacb1053203f49238dfe982c7c77"
FIRST, FIRST_SHA = official.PDFS[cr.EDITION]
SOURCES = ((official.PDF_BASE+FIRST, FIRST_SHA, 94),
           (official.PDF_BASE+"2016/01/91_.pdf",
            "dd2c45f8dee4e0d7b0416786b236e9588092863edcef64db07ef2b74954bba50", 78))
CRITICAL = sorted({*cr.ARTICLES, *cr.DEPENDENCIES, 125, 365, 366, 688, 689})
DENY = dict(citation_allowed=False, release_eligible=False, human_verified=False,
            applicability_verified=False, train=False, distribution_allowed=False)

# This check uses only the embedded certificate. No chain retrieval or revocation requests.
VERIFY = r'''$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Security.Cryptography.Pkcs
$stream=[System.IO.MemoryStream]::new()
[Console]::OpenStandardInput().CopyTo($stream)
$bytes=$stream.ToArray()
$offset=[BitConverter]::ToInt32($bytes,0)
$content=[byte[]]::new($bytes.Length - $offset)
$signature=[byte[]]::new($offset - 4)
[Buffer]::BlockCopy($bytes,4,$signature,0,$signature.Length)
[Buffer]::BlockCopy($bytes,$offset,$content,0,$content.Length)
$cms=[System.Security.Cryptography.Pkcs.SignedCms]::new([System.Security.Cryptography.Pkcs.ContentInfo]::new($content),$true)
$cms.Decode($signature)
if($cms.SignerInfos.Count -ne 1 -or !$cms.Detached){throw "Unexpected signature"}
$cms.CheckSignature($true)
$signer=$cms.SignerInfos[0]
[ordered]@{certificate_sha256=$signer.Certificate.GetCertHashString("SHA256").ToLowerInvariant()
algorithm=$signer.DigestAlgorithm.Value
signature_algorithm=$signer.SignatureAlgorithm.Value
mathematical_signature=$true
chain_verified=$false
revocation_verified=$false
} | ConvertTo-Json -Compress'''


def detached(raw):
    matches = re.findall(rb"/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]", raw)
    require(len(matches)==1 and raw.count(b"/ByteRange")==1, "ambiguous signed ranges")
    segments = list(map(int,matches[0]))
    start,a,b,tail = segments
    require(start==0 and 0<a<b<len(raw) and b+tail==len(raw)
            and re.search(rb"/Contents\s*$",raw[:a])
            and re.fullmatch(rb"<(?:[\da-fA-F]{2})+>",raw[a:b]), "uncovered bytes")
    return bytes.fromhex(raw[a+1:b-1].decode("ascii")),raw[:a]+raw[b:],segments


def run(args, payload):
    return subprocess.run(args, input=payload, capture_output=True, timeout=50,
                          env=dict(os.environ, OMP_THREAD_LIMIT="1", OMP_NUM_THREADS="1"))


def verify_signature(raw):
    require(raw.count(b"/SubFilter/adbe.pkcs7.detached") +
            raw.count(b"/SubFilter /adbe.pkcs7.detached")==1, "unexpected signature type")
    sig, content, segments = detached(raw)
    header = struct.pack("<I",len(sig)+4)+sig
    args = ["pwsh","-NoProfile","-NonInteractive","-Command",VERIFY]
    verified = run(args, header+content)
    require(not verified.returncode and not verified.stderr, "embedded signature failed")
    meta = json.loads(verified.stdout)
    require(meta["mathematical_signature"] is True and not meta["chain_verified"]
            and not meta["revocation_verified"] and meta["algorithm"]=="1.3.14.3.2.26"
            and meta["certificate_sha256"]=="44a3d0c0560aa9a94e96e6c12f88791126f30e2465b8fa628bfb3a360cd8d706",
            "unexpected signer profile")
    # Confirm a one-byte modification in a covered region fails with the same CMS.
    changed = run(args, header+b"x"+content[1:])
    require(changed.returncode!=0 and b"CheckSignature" in changed.stderr,"negative control failed")
    return dict(meta,byte_range=segments,signed_bytes_sha256=sha256(content).hexdigest(),
                weak_digest="SHA1",tamper_rejected=True)


def volume(n):
    require(type(n) is int and 1<=n<=689,"invalid civil article")
    return 1 if n<=365 else 2


def heading(line):
    m=re.match(r"^[^\w]{0,6}Điều\s+([1-9]\d{0,2})\.\s+\S", line)
    if m and int(m[1])<=689:
        return int(m[1])
    return None


def unique_locations(hits):
    counts=Counter(n for n,_,_ in hits)
    clean={n:(page,i) for n,page,i in hits if counts[n]==1 and i>0 and 1<=page<=172
           and volume(n)==(1 if page<=94 else 2)}
    # Suppress both endpoints of every inversion, without filling gaps by interpolation.
    return {n:key for n,key in clean.items()
            if all(key<other if n<m else key>other for m,other in clean.items() if m!=n)}


def compare(first,second):
    left,right=map(official.nfc_spaces,(first,second))
    kind=official.compare(left,right)["comparison"]
    edits=[]
    if left!=right:
        for tag,a,b,c,d in SequenceMatcher(None,left.split(),right.split(),autojunk=False).get_opcodes():
            if tag!="equal":
                edits.append([tag,a,b,c,d])
    return dict(kind=kind,edits=edits,observed_sha256=official.evidence_hash(right),
                expected_sha256=official.evidence_hash(left))


def fetch_documents():
    gov=official.decode_html(official.fetch(official.BLDS_GOV))
    official.assert_mentions(official.flatten_html(gov),[cr.EDITION,"Ngày có hiệu lực 01-01-2017","Quốc hội"])
    links=re.findall(r'<a\s+[^>]*href="([^"]+\.pdf)"',gov,re.I)
    require(links==[s[0] for s in SOURCES],"unexpected government attachments")
    for idx,(url,pin,pages) in enumerate(SOURCES,1):
        with build_opener(official.OfficialRedirect).open(Request(url),timeout=40) as r:
            require(r.geturl()==url,"misdirected attachment")
            raw=r.read(official.MAX_BYTES+1)
        require(raw.startswith(b"%PDF-") and sha256(raw).hexdigest()==pin,"PDF changed")
        info=run(["pdfinfo","-"],raw)
        require(not info.returncode and re.findall(rb"(?m)^Pages:\s+([0-9]+)",info.stdout)==[str(pages).encode()],
                "page count changed")
        if idx==1:
            signature=verify_signature(raw)
        else:
            require(b"/ByteRange" not in raw and b"/adbe.pkcs7" not in raw,"reinspect second attachment")
            signature=dict(mathematical_signature=None,chain_verified=False,revocation_verified=False,
                           note="NO_DETACHED_PDF_SIGNATURE_FOUND")
        yield raw,dict(id=idx,url=url,sha256=pin,bytes=len(raw),pages=pages,**signature)


def raster(raw,page):
    out=run(["pdftoppm","-f",str(page),"-l",str(page),"-scale-to","2300","-gray","-singlefile","-"],raw)
    require(not out.returncode and not out.stderr and out.stdout.startswith(b"P5"),"page rendering failed")
    return out.stdout


def extract(raw,page):
    image=raster(raw,page)
    result=run(["tesseract","stdin","stdout","-l","vie","--psm","6","--dpi","200"],image)
    require(not result.returncode,"OCR failed")
    lines=[official.nfc_spaces(line) for line in result.stdout.decode("utf8").splitlines() if line.strip()]
    require(len(lines)>=4,"missing OCR page")
    return lines,sha256(image).hexdigest()


def inputs(home):
    require(digest(checked_path(home,PRIOR))==CROSSREF_SHA and
            digest(checked_path(home,cr.RECEIPT))==PINS[cr.RECEIPT],"prior evidence changed")
    receipt=load_json(home/cr.RECEIPT)
    by_id={int(r["article"]):r for r in receipt["rows"] if r["code"]==cr.CODE}
    require(sorted(by_id)==list(range(1,690)),"missing civil articles")
    return by_id


def scan(home):
    prior=inputs(home)
    fragment=official.html_fragment(official.decode_html(official.fetch(official.BLDS_HTML)))
    require(official.evidence_hash(fragment)==official.BLDS_FRAGMENT_SHA,"HTML changed")
    source=official.parse_blds(fragment,range(1,690))
    documents=[]
    pages=[]
    hits=[]
    lines={}
    for raw,doc in fetch_documents():
        documents.append(doc)
        with ThreadPoolExecutor(max_workers=3) as pool:
            for local,(rows,pin) in enumerate(pool.map(lambda n:extract(raw,n),range(1,doc["pages"]+1)),1):
                page=len(pages)+1
                pages.append(dict(document=doc["id"],pdf_page=local,sequence=page,
                                  raster_sha256=pin,lines=len(rows),
                                  ocr_sha256=official.evidence_hash("\n".join(rows))))
                for i,line in enumerate(rows,1):
                    lines[page,i]=line
                    if n:=heading(line):
                        hits.append((n,page,i))
    unique=unique_locations(hits)
    keys=list(lines)
    positions={k:i for i,k in enumerate(keys)}
    rows=[]
    for n,ref in source.items():
        require(official.evidence_hash(ref.text)==prior[n]["official_normalized_sha256"]
                and ref.heading.id==prior[n]["location"]["heading_html_id"],"VBPL article mismatch")
        here=unique.get(n)
        following=unique.get(n+1)
        item=dict(article=n,document=volume(n),heading_id=ref.heading.id,
                  sha256=prior[n]["official_normalized_sha256"],priority=n in CRITICAL,
                  start=None,comparison=None,status="NO_UNIQUE_ANCHOR")
        if here:
            page,number=here
            item.update(start=dict(sequence=page,pdf_page=pages[page-1]["pdf_page"],line=number,
                                   heading_sha256=official.evidence_hash(lines[here])),status="HEADER_ONLY")
            if following:
                # Adjacent-heading span includes any page numbers and section labels.
                # Never call this noisy scan span a verified article body.
                window=" ".join(lines[k] for k in keys[positions[here]:positions[following]])
                diff=compare(ref.heading.text+" "+ref.text,window)
                if n not in CRITICAL:
                    diff["edit_groups"]=len(diff.pop("edits"))
                item.update(status="ADJACENT_HEADERS",comparison=diff)
        rows.append(item)
    tools={exe:digest(Path(shutil.which(exe))) for exe in ("pdftoppm","tesseract")}
    tools["vie"]=digest(Path(shutil.which("tesseract")).parent/"tessdata/vie.traineddata")
    return dict(edition=cr.EDITION,gov=official.BLDS_GOV,vbpl=official.BLDS_HTML,
                fragment=official.BLDS_FRAGMENT_SHA,prior_sha256=CROSSREF_SHA,documents=documents,
                pages=pages,tools=tools,articles=rows,priority=CRITICAL,
                offsets="Sequence from 1, attachment page from 1, nonblank OCR line from 1. "
                        "Edits [op,VBPL begin,end,OCR begin,end] are 0-based half-open word ranges.",
                **DENY)


def verify_local(home,record):
    prior=inputs(home)
    require(record==load_json(checked_path(home,ARTIFACT)) and digest(home/ARTIFACT)==PIN,
            "scan record changed")
    require(record["edition"]==cr.EDITION and record["fragment"]==official.BLDS_FRAGMENT_SHA
            and record["gov"]==official.BLDS_GOV and record["vbpl"]==official.BLDS_HTML
            and all(record[k] is False for k in DENY), "invalid scope")
    docs=record["documents"]
    require(len(docs)==2 and len(record["pages"])==172 and len(record["articles"])==689,
            "incomplete civil scan")
    for i,(url,pin,length) in enumerate(SOURCES,1):
        doc=docs[i-1]
        require((doc["id"],doc["url"],doc["sha256"],doc["pages"])==(i,url,pin,length)
                and not doc["chain_verified"] and not doc["revocation_verified"],
                "unverified provenance")
    require(docs[0]["mathematical_signature"] is True and docs[0]["tamper_rejected"] is True
            and docs[0]["weak_digest"]=="SHA1" and docs[1]["mathematical_signature"] is None,
            "unexpected signature status")
    for i,page in enumerate(record["pages"],1):
        require(page["sequence"]==i and (page["document"],page["pdf_page"])==
                ((1,i) if i<=94 else (2,i-94)),"page order")
    last=(0,0)
    for n,row in enumerate(record["articles"],1):
        require(row["article"]==n and row["document"]==volume(n)
                and row["sha256"]==prior[n]["official_normalized_sha256"]
                and row["heading_id"]==prior[n]["location"]["heading_html_id"]
                and row["priority"]==(n in CRITICAL),"wrong article")
        if point:=row["start"]:
            location=point["sequence"],point["line"]
            page=record["pages"][point["sequence"]-1]
            require(location>last and page["document"]==row["document"]
                    and page["pdf_page"]==point["pdf_page"] and 1<=point["line"]<=page["lines"],
                    "invalid OCR order")
            last=location
        require(bool(row["comparison"])==bool(row["start"] and n<689 and record["articles"][n]["start"]),
                "non-adjacent scan comparison")
    rows=record["articles"]
    return dict(articles=len(rows),pages=len(record["pages"]),attachments=2,
                located=sum(bool(v["start"]) for v in rows),
                gaps=sum(not v["start"] for v in rows),
                priority_located=sum(bool(v["start"]) and v["priority"] for v in rows),
                comparisons=sum(bool(v["comparison"]) for v in rows),
                exact_windows=sum((v["comparison"] or {}).get("kind")=="MATCH_NFC_WHITESPACE" for v in rows),
                eligible=0)



# AI visual readings of 11 heading regions on the pinned renders. Never repair OCR bytes.
IMAGE = {
    65:(20,37,"PREFIX"), 88:(27,12,"HEADER_WORD"), 102:(30,35,"OCR_NUMBER_192"),
    192:(54,19,"COLLISION_102"), 254:(68,35,"PREFIX"), 302:(79,17,"HEADER_WORD"),
    311:(81,38,"HEADER_WORD"), 405:(102,24,"HEADER_WORD"), 486:(122,19,"PREFIX"),
    527:(131,22,"HEADER_WORD"), 578:(143,9,"HEADER_WORD"),
}


def index_rows(home,record):
    counts=verify_local(home,record)
    require(counts["gaps"]==len(IMAGE),"image locator count changed")
    result=[]
    last=(0,0)
    for item in record["articles"]:
        n=item["article"]
        start=item["start"]
        if start:
            require(n not in IMAGE,"visual scope changed")
            page,line,note=start["sequence"],start["line"],None
        else:
            require(n in IMAGE,"uninspected gap")
            page,line,note=IMAGE[n]
        info=record["pages"][page-1]
        require(info["document"]==volume(n) and 1<=line<=info["lines"] and (page,line)>last,
                "invalid page locator")
        last=page,line
        result.append(dict(id=f"BLDS2015-{n}",article=n,page=page,line=line,file_page=info["pdf_page"],
                           document=volume(n),source_sha256=SOURCES[volume(n)-1][1],
                           raster_sha256=info["raster_sha256"],heading_id=item["heading_id"],
                           vbpl_body_sha256=item["sha256"],note=note,priority=item["priority"],
                           kind="OCR_LOCATOR" if start else "AI_IMAGE_LOCATOR",**DENY))
    return result


def identity(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),
                             allow_nan=False).encode()).hexdigest()


def review_queue(home):
    rows=index_rows(home,load_json(checked_path(home,ARTIFACT)))
    earlier=load_json(checked_path(home,PRIOR))
    witness={row["article"]:row for row in earlier["articles"]}
    items=[]
    for n in (102,192,*CRITICAL,*(i for i in IMAGE if i not in (102,192))):
        info=dict(rows[n-1],prior=witness.get(n))
        items.append(dict(info,review_sha256=identity(info)))
    require(len(items)==len({r["id"] for r in items})==35,"lost review units")
    return dict(edition=cr.EDITION,scan_sha256=PIN,index_sha256=identity(rows),
                items=items,received=0,**DENY)


def review_form(queue,slot):
    require(slot in ("A","B"),"invalid slot")
    fields=("decision","reason","applicability","event_date","amendments","transition",
            "version_digest","clause_locator","correction_reference","rights_reference",
            "signature_reference","official_copy_evidence","attachment_signature_scope")
    return dict(slot=slot,queue_canonical_sha256=identity(queue),reviewer=None,qualification=None,
                independence=None,start=None,end=None,signature_reference=None,verdict=None,
                decisions=[dict(id=r["id"],sha256=r["review_sha256"],**dict.fromkeys(fields))
                           for r in queue["items"]])


def review_page(queue):
    lines=[]
    for row in queue["items"]:
        url=SOURCES[row["document"]-1][0]+"#page="+str(row["file_page"])
        status={"PREFIX":"Nhiễu trước tiêu đề","HEADER_WORD":"OCR đọc nhầm chữ Điều",
                "OCR_NUMBER_192":"Ảnh ghi 102, OCR đọc 192","COLLISION_102":"Kiểm riêng số 192",
                None:"Kiểm nội dung và thời điểm"}[row["note"]]
        n=row["article"]
        prior=row["prior"]
        diff=prior["candidates"]["P18"]["comparison"] if prior else None
        if diff=="DIFF_TONE_PLACEMENT_ONLY":
            status+=" · P18 khác vị trí dấu thanh"
        lines.append(f'<tr><th scope="row">{n}</th><td><a href="{url}">Tệp {row["document"]} · tr. {row["file_page"]}</a>'
                     f'</td><td>{row["page"]}</td><td>{status}</td></tr>')
    return f"""<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>BLDS 2015 · Kiểm nguồn</title>
<style>body{{max-width:900px;margin:3em auto;padding:0 16px;color:#172d30;font:16px/1.55 system-ui}}
h1{{line-height:1.12}}table{{border-collapse:collapse;width:100%}}td,th{{text-align:left;padding:10px 6px;
border-bottom:1px solid #ccdcdb}}thead{{background:#e2f4ed}}a{{color:#006259}}p{{max-width:78ch}}
@media(max-width:520px){{body{{margin:1em auto;padding:0 8px}}table{{font-size:13px}}td,th{{padding:6px 3px}}}}</style>
<main><b>03 · Kiểm nguồn · Chờ duyệt</b><h1>Bộ luật Dân sự 2015</h1>
<p>35 mục gồm 24 điều ưu tiên và 11 vị trí cần xem trên ảnh. Chưa có chữ ký của người duyệt.
Mỗi người làm trên bản sao riêng, kiểm mã băm trước khi ký và giữ độc lập hai lượt.</p>
<p><a href="A.json">Phiếu A</a> · <a href="B.json">Phiếu B</a> ·
<a href="queue.json">Hồ sơ 35 mục</a> · <a href="index.json">Tra 689 vị trí</a> ·
<a href="{official.BLDS_GOV}">Hai tệp gốc</a> · <a href="{official.BLDS_HTML}">Đối chiếu VBPL</a></p>
<h2>Kiểm trước khi trích</h2>
<p>Trang liên kết tính riêng trong mỗi PDF. Cột “Trang in” tính từ đầu bộ luật.
Tệp đầu có chữ ký số dùng SHA-1, chưa kiểm chuỗi chứng thư và tình trạng thu hồi.
Tệp tiếp theo bắt đầu ở trang 95. Chưa tìm được chữ ký PDF độc lập cho phần này.</p>
<p>Đọc cả ngoại lệ, phần sang trang và các văn bản sửa đổi theo ngày sự kiện. Ghi rõ điều, khoản, điểm,
bằng chứng quyền theo mục đích và nguồn thay thế nếu tệp đính kèm chưa đủ căn cứ. Không dùng OCR làm trích dẫn.</p>
<table><thead><tr><th>Điều</th><th>Trang PDF</th><th>Trang in</th><th>Việc cần kiểm</th></tr></thead>
<tbody>{''.join(lines)}</tbody></table></main></html>"""


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refetch",action="store_true")
    opts=parser.parse_args()
    home=Path.home()/".codex/vietlaw-v3/03-knowledge"
    record=load_json(checked_path(home,ARTIFACT))
    result=verify_local(home,record)
    if opts.refetch:
        require(scan(home)==record,"government PDF, OCR or transcription changed")
    print(json.dumps(dict(result,refetched=opts.refetch),sort_keys=True))
