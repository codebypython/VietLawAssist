"""Public source fingerprint checks. Keep official numbering conflicts unresolved."""
from datetime import date, datetime, timezone
from hashlib import sha256
from io import BytesIO
import re
import unicodedata
from urllib.request import Request, build_opener

from . import labor_history, official, special_laws
from .recovery import checked_path, digest, load_json, require

HOME = "evidence/labor-history-029/"
CHANGES = HOME+"changes.json"
PIN = "e7bac3b6a1ff6d626c46dfdfabffbe46a12ed03d02c12ddf8aa3377e4c93a7e5"
NEW = "https://vbpl.vn/van-ban/chi-tiet/b92f8500-f53f-11f1-8820-8728f93350ef"
FRAGMENT = "eba9f28636b40efb29b0e8468172e2185e45b9a761c7a7919153614762d26e36"
BULLETIN = "https://congbaocdn.chinhphu.vn/180507251028987904/2026/3/5/468971-1772684381_v1_1772690833_signed.pdf"
POPULATION = "https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/01/luat113-2025.pdf"
PDF_HASHES = {BULLETIN:"9f0ead44c45112ca46882b01036179c23772d1494f7af32024c07f2366a62d27",
              POPULATION:"792cc0e350fd37e05e38fed76341bab9479b239313af3e6e57926d18d6b085af"}
DIRECT=("112.1.g","112.1.h","112.3","143.3")
INDIRECT=("98.1.c","111.3")
TO_REVIEW=DIRECT+INDIRECT+("112.1",)
PAGES={98:40,111:44,112:44,220:88}
DATE=date(2027,3,1)


def route(when, unit):
    require(unit in TO_REVIEW+("112.2","220.1","220.2","220.3"), "unsupported unit")
    out=labor_history.review(when,scope="unknown",prior_agreement=None)
    changed=when is not None and when>=DATE
    key=out.pop("status")
    action=("REVIEW_52_AND_OTHER_CHANGES" if changed else
            "REVIEW_ORIGINAL_AND_PRIOR_CHANGES" if key=="REVIEW_EDITION" else key)
    return dict(unit=unit,action=action,requires_52=changed and unit in TO_REVIEW, **out)


def download(url):
    require(url in (NEW, labor_history.DOCUMENT.url, *PDF_HASHES),"unexpected source")
    request=Request(url,headers={"User-Agent":"Mozilla/5.0"})
    with build_opener(special_laws.NoRedirect).open(request,timeout=20) as response:
        raw=response.read(official.MAX_BYTES+1)
        require(response.status==200 and response.geturl()==url
                and 0<len(raw)<=official.MAX_BYTES,"wrong response")
    if url in PDF_HASHES:
        require(sha256(raw).hexdigest()==PDF_HASHES[url],"changed PDF")
    return raw


def slim(text):
    return "".join(unicodedata.normalize("NFC",text).split())


def compare_pdf(raw, population, articles):
    from pypdf import PdfReader
    doc=PdfReader(BytesIO(raw))
    require(len(doc.pages)==88,"unexpected gazette pages")
    cover=slim(doc.pages[0].extract_text())
    require(all(k in cover for k in ("45/2019/QH14","71/2025/QH15","113/2025/QH15","124/2025/QH15")),
            "missing amendments on cover")
    matched={}
    for number,p in PAGES.items():
        page=slim(doc.pages[p-1].extract_text())
        a=articles[number]
        expected=slim(a.heading.text+" "+a.text)
        require(page.count(expected)==1, f"article {number} not matched against complete PDF text")
        stop=page.index(expected)+len(expected)
        end="VĂNPHÒNGQUỐCHỘI" if number==220 else f"Điều{number+1}."
        require(page[stop:].startswith(end),f"article {number} unaccounted suffix")
        matched[str(number)]=dict(pdf_page=p,gazette_page=p+21,source_sha256=sha256(expected.encode()).hexdigest(),
                                  start=stop-len(expected),end=stop,normalization="NFC_NO_WHITESPACE")
    text=slim(PdfReader(BytesIO(population)).pages[12].extract_text())
    require("Điều29." in text and "49/2019/QH14" in text.split("Điều29.")[-1]
            and "Điều139" in text.split("Điều29.")[-1],"unexpected cross-reference")
    return matched,dict(source_url=POPULATION,source_sha256=PDF_HASHES[POPULATION],pdf_page=13,
                        locator="29.1",target="139.1",observed="49/2019/QH14",expected="45/2019/QH14",
                        auto_resolved=False,needs_correction_review=True)


def capture(home):
    require(labor_history.verified(home),"wrong original snapshot")
    original=official.decode_html(download(labor_history.DOCUMENT.url))
    require(labor_history.capture(home,original)==load_json(home/labor_history.SNAPSHOT),
            "changed original")
    _,articles=special_laws.capture(original,labor_history.DOCUMENT.title,220)
    html=official.decode_html(download(NEW))
    fragment,rows=special_laws.capture(html,"Luật 52/2026/QH16 của Quốc hội",6)
    require(official.evidence_hash(fragment)==FRAGMENT,"changed amendment fragment")
    parser=official.ParagraphParser()
    parser.feed(fragment)
    parser.close()
    parser.finish()
    def text(n):
        return parser.paragraphs[n-1].text
    require("Bộ luật Lao động" in text(15) and "Điều 112" in text(33)
            and "điểm g và điểm h vào sau điểm e khoản 1" in text(34)
            and "27 tháng 7 dương lịch" in text(35) and "24 tháng 11 dương lịch" in text(36)
            and "khoản 3" in text(37) and "Trước ngày 30 tháng 9" in text(38)
            and "Bộ trưởng Bộ Nội vụ" in text(38) and "khoản 3 Điều 143" in text(63)
            and text(154)=="1. Luật này có hiệu lực thi hành từ ngày 01 tháng 3 năm 2027.",
            "amendment clauses changed")
    locators={"1":15,"1.8":33,"1.8.a":34,"1.8.a.g":35,"1.8.a.h":36,"1.8.b":37,"1.8.b.3":38,
              "1.16":62,"1.16.a":63,"1.16.b":64,"1.16.c":65,"1.16.d":66,"1.16.đ":67,
              "6":153,"6.1":154}
    evidence={k:dict(ordinal=n,id=parser.paragraphs[n-1].id,sha256=official.evidence_hash(text(n)))
              for k,n in locators.items()}
    require(evidence["1.8.a.g"]["id"]==evidence["1.8.a.h"]["id"]
            and evidence["1.8.a.g"]["sha256"]!=evidence["1.8.a.h"]["sha256"],"duplicate locator change")
    # Match direct article numbers across the full labour amendment, including clause 16.
    selected={r["article"] for r in load_json(home/labor_history.SNAPSHOT)["articles"]}
    references={int(n) for n in re.findall(r"Điều (\d+)\b",rows[1].text)}
    require(references & selected=={112,143},"new amendment candidate")
    matched,conflict=compare_pdf(download(BULLETIN),download(POPULATION),articles)
    return dict(owner="03",edition="52/2026/QH16",url=NEW,units=evidence,fragment_sha256=FRAGMENT,
                printed_effective=DATE.isoformat(),direct=list(DIRECT),cross_references=list(INDIRECT),
                bulletin=BULLETIN,bulletin_sha256=PDF_HASHES[BULLETIN],consolidated=matched,
                original_sha256=labor_history.SNAPSHOT_SHA256,
                candidate_count_by_version={"original_112.1":11,"after_52_112.1":13},
                article_139_effect_confirmed=False,reference_number_conflict=conflict,
                rights_confirmed=False, permissions=labor_history.CLOSED)


def check(home):
    path=checked_path(home,CHANGES)
    require(digest(path)==PIN and labor_history.verified(home),"changed amendment evidence")
    out=load_json(path)
    require(out["original_sha256"]==labor_history.SNAPSHOT_SHA256 and not any(out["permissions"].values()),
            "unapproved evidence scope")
    return out
