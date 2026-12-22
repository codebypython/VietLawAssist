"""Edition evidence for the 19 BLLĐ seed records plus two controlling articles.

All indices are one-based except half-open character offsets in NFC, space-
collapsed article bodies. Do not infer a unit's validity from a document flag.
"""
from collections import Counter
from datetime import date
import json
import re

from . import holiday_source, labor_structure, official, special_laws
from .recovery import checked_path, digest, load_json, require

SNAPSHOT = "evidence/labor-history-029/original.json"
SNAPSHOT_SHA256 = "b5b5bf3ea304f074aedb478b8cf337b27c281a2841b6e11f656c758d99582bad"
PRIOR = "evidence/special-laws/audit.json"
PRIOR_PIN = "227c8447a4fac9e144d896a34639de0011af90d092e156232b8088a7246a9635"
QUEUE = "drafts/review-legal-002/queue.json"
QUEUE_PIN = "c58ad95aceddd306a45a423bd7b5c8dfff3c9e05d466691d99cc6be05b32ab9e"
DOCUMENT = holiday_source.DOCUMENT
ORDER = "a;b;c;d;đ;e;g;h;i;k;l;m;n;o;p;q;r;s;t;u;v;x;y".split(";")
CLOSED = dict(current_effect_confirmed=False, citation_allowed=False, human_verified=False,
              release_eligible=False, train=False, official_metric=False)
KIND = {"prov-content", "prov-clause", "prov-item"}
MARK = re.compile(r"(?:(\d+)\.|([a-zđ])\))\s+")


def label_rows(article, paragraphs, *, strict=True):
    """Follow the printed hierarchy, preserving introductions and continuations."""
    clause=counter=0
    where=str(article)
    result=[]
    occupied=Counter()
    for kind, text in paragraphs:
        match=MARK.match(text)
        if match and match[1]:
            number=int(match[1])
            require(not strict or (kind=="prov-clause" and number==clause+1), "clause sequence")
            clause=number
            counter=0
            where=f"{article}.{clause}"
        elif match:
            require(not strict or (kind=="prov-item" and clause and counter<len(ORDER)
                    and ORDER[counter]==match[2]), "point sequence")
            counter+=1
            where=f"{article}.{clause}.{match[2]}"
        else:
            require(not strict or kind=="prov-content", "paragraph class")
        occupied[where]+=1
        result.append((where,occupied[where]))
    return result


def edition_fields(page):
    records=[]
    decoder=json.JSONDecoder()
    for chunk in page.split("self.__next_f.push(")[1:]:
        try:
            array,_=decoder.raw_decode(chunk)
        except json.JSONDecodeError:
            continue
        if not (isinstance(array,list) and len(array)>1 and isinstance(array[1],str)):
            continue
        for match in re.finditer(r'"initialDoc":\{',array[1]):
            value,_=decoder.raw_decode(array[1],match.end()-1)
            records.append(value)
    require(len(records)==1,"ambiguous document metadata")
    rec=records[0]
    require(rec["id"]=="139264" and rec["docNum"]==DOCUMENT.number and rec["agencyName"]=="Quốc hội"
            and rec["docType"]["code"]=="BL" and rec["isConsolidatedDocument"] is False
            and rec["issueDate"]=="2019-11-20T00:00:00" and rec["effFrom"]=="2021-01-01T00:00:00",
            "edition metadata changed")
    return dict(id=rec["id"], number=rec["docNum"], agency=rec["agencyName"], status=rec["effStatus"]["code"],
                issued=rec["issueDate"], printed_start=rec["effFrom"], partial_end_raw=rec.get("partialEffTo"),
                publication_raw=rec.get("publicDate"), publication_confirmed=False,
                related_count=len(rec["documentRelatedList"]), article_end_exclusive=None)


def review(when, *, scope, prior_agreement):
    require((when is None or type(when) is date) and scope in ("employee","other","unknown")
            and (type(prior_agreement) is bool or prior_agreement is None),"invalid review dimensions")
    status="DATE_REQUIRED" if when is None else (
        "BEFORE_2019_CODE" if when<holiday_source.EFFECTIVE_FROM else "REVIEW_EDITION")
    checks=["220.1","220.1+2"]
    if prior_agreement is not False:
        checks.append("220.2")
    if scope!="employee":
        checks.append("220.3")
    return dict(status=status, checks=checks, event=when.isoformat() if when else None,
                prior_agreement=prior_agreement, scope=scope, valid_until_exclusive=None, **CLOSED)


def matrix():
    days=(None, date(2020,12,31),date(2021,1,1),date(2021,1,2),
          date(2027,2,28),date(2027,3,1),date(2027,3,2))
    return [review(day,scope=s,prior_agreement=a) for day in days
            for s in ("employee","other","unknown") for a in (False,True,None)]


def line_matches(lines, observed):
    result=[]
    for text, (key,n) in zip(lines,observed):
        parts=text.split(" ",1)
        result.append(dict(locator=key, occurrence=n, sha256=official.evidence_hash(text),
                           payload=official.evidence_hash(parts[-1] if MARK.match(text) else text)))
    return result


def _rows(article, source, offset, parts, seed):
    items=[]
    for part in parts:
        classes=part.classes & KIND
        require(len(classes)==1, "ambiguous paragraph class")
        items.append((next(iter(classes)),part.text))
    positions=label_rows(article,items)
    labels=line_matches([p.text for p in parts],positions)
    lines=[official.nfc_spaces(x) for x in seed["full_text"].splitlines()] if seed else []
    inherited=line_matches(lines,label_rows(article,[(None,text) for text in lines],strict=False))
    counts=Counter(row["locator"] for row in inherited)
    start=0
    for index,(p,(locator,n),label) in enumerate(zip(parts,positions,labels)):
        end=start+len(p.text)
        require(source.text[start:end]==p.text and source.paragraph_ids[index]==p.id,
                "paragraph or offsets changed")
        candidates=[i for i,r in enumerate(inherited) if r["payload"]==label["payload"]]
        exact=[i for i in candidates if inherited[i]["locator"]==locator and
               inherited[i]["sha256"]==label["sha256"] and inherited[i]["occurrence"]==n]
        if not seed:
            status="OUTSIDE_SEED"
        elif any(r["locator"]==locator and MARK.match(lines[i]) for i,r in enumerate(inherited)) and counts[locator]>1:
            repeats=sum(r["locator"]==locator and bool(MARK.match(lines[i])) for i,r in enumerate(inherited))
            status="DUPLICATE_LABEL" if repeats>1 else ("MATCH" if exact else "CHECK_LINE")
        elif exact:
            status="MATCH"
        elif candidates:
            status="LABEL_DRIFT"
        elif any(r["locator"]==locator and r["occurrence"]==n for r in inherited):
            status="CHECK_LINE"
        else:
            status="NO_SEED_LINE"
        yield dict(key=locator if n==1 else f"{locator}+{n}", locator=locator, ordinal=offset+index+2,
                   article=article, html_id=p.id, kind=items[index][0], start=start,end=end,
                   sha256=label["sha256"], line_status=status, seed_matches=[i+1 for i in candidates])
        start=end+1
    require(start==len(source.text)+1,"unaccounted content")


def capture(home, page):
    require(holiday_source.verified(home),"missing 028 control")
    old=load_json(checked_path(home,holiday_source.SNAPSHOT))
    require(holiday_source.capture(home,page)==old,"028 replay differed")
    meta=edition_fields(page)
    fragment,articles=special_laws.capture(page,DOCUMENT.title,DOCUMENT.articles)
    require(official.evidence_hash(fragment)==labor_structure.OFFICIAL_FRAGMENT_SHA256,"wrong edition")
    for path,pin in ((PRIOR,PRIOR_PIN),(QUEUE,QUEUE_PIN)):
        require(digest(checked_path(home,path))==pin,"source inventory changed")
    prior,=[d for d in load_json(home/PRIOR)["documents"] if d["code"]=="BLLD2019"]
    seed,=[d for d in special_laws.load_seed(home.parent) if d["code"]=="BLLD2019"]
    queue={int(r["article"]):r for r in load_json(home/QUEUE)["records"] if r["code"]=="BLLD2019"}
    f={r["article_number"]:r for r in seed["articles"]}
    require(len(queue)==len(f)==19 and set(f)==set(queue) and prior["rows"]==[
        special_laws.compact_result(f[n],articles) for n in sorted(f)],"wrong 19 source keys")
    parser=official.ParagraphParser()
    parser.feed(fragment)
    parser.close()
    parser.finish()
    ids={p.id:i for i,p in enumerate(parser.paragraphs) if p.id}
    # Both printed lines of the Chapter I caption reuse one HTML identifier.
    # Only an identifier actually used as a locator must be globally unique.
    selected={v for n in set(f)|{111,220} for v in
              (articles[n].heading.id,*articles[n].paragraph_ids) if v}
    counts=Counter(p.id for p in parser.paragraphs if p.id)
    require(all(counts[v]==1 for v in selected),"duplicate or missing HTML locator")
    collected=[]
    summary=[]
    for n in sorted(set(f)|{111,220}):
        source=articles[n]
        index=ids[source.heading.id]
        body=parser.paragraphs[index+1:index+1+len(source.paragraph_ids)]
        rows=list(_rows(n,source,index,body,f.get(n)))
        collected.extend(rows)
        cmp=queue[n]["alignment"] if n in queue else "CONTROL"
        if n in f:
            require(cmp==special_laws.compact_result(f[n],articles)["body_comparison"],"queue mismatch")
        summary.append(dict(article=n, heading_id=source.heading.id,heading_sha256=official.evidence_hash(source.heading.text),
                            sha256=official.evidence_hash(source.text),comparison=cmp, units=len(rows),
                            inherited=queue[n]["inherited"] if n in queue else None,
                            problems=sum(r["line_status"]!="MATCH" for r in rows),**CLOSED))
    refs={r["key"]:r for r in collected}
    require(len(refs)==len(collected) and refs["220.1+2"]["html_id"] is None
            and "10/2012/QH13 hết hiệu lực" in articles[220].text and
            re.findall(r"\d+%",articles[98].text)==["150%","200%","300%","30%","20%"]
            and refs["111.3"]["sha256"]==old["article_111"]["sha256"]
            and all(refs["112."+k]["sha256"]==v["sha256"] for k,v in old["article_112"].items()),
            "controlling paragraph changed")
    return dict(owner="03", edition=DOCUMENT.number,url=DOCUMENT.url,
                fragment_sha256=old["fragment_sha256"], source_record=meta, inherited_flag=seed["status"],
                offsets="NFC_COLLAPSED_WHITESPACE_HALF_OPEN_CODEPOINTS", ordinals="ONE_BASED_HTML_P",
                articles=summary,units=collected,line_counts=dict(Counter(r["line_status"] for r in collected)),
                prior_sha256=PRIOR_PIN, queue_sha256=QUEUE_PIN, seed_sha256=special_laws.SEED_SHA,
                holiday_sha256=holiday_source.SNAPSHOT_SHA256, permissions=CLOSED)


def verified(home):
    try:
        return (holiday_source.verified(home) and digest(checked_path(home,SNAPSHOT))==SNAPSHOT_SHA256
                and digest(checked_path(home,PRIOR))==PRIOR_PIN and digest(checked_path(home,QUEUE))==QUEUE_PIN)
    except (OSError,ValueError):
        return False
