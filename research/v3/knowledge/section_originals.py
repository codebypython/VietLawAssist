"""Bounded public evidence for the 020 study routes. No text saved or served."""
from collections import Counter,defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata

from .recovery import checked_path, digest, load_json, require
from .source_units import other_refs
from .special_laws import DOCUMENTS

PINS={
    "BLLD2019":"63ec8d00ae7758184cc500051613836689acd636e6ca7b68d1370aafb7df01ee",
    "HNGD2014":"c84963ec94d120bb78244100cadc70f062d517d1a86f21e90efd49291d68df9e",
}
GAPS="drafts/readiness-020/GAPS.json"
SECTIONS="evidence/readiness-020/sections.json"
SOURCE_PINS={GAPS:"749559ff94b21bb4f9c14409fb10b859f622fe8a24400410342a7b7aaf5f80f2",
             SECTIONS:"db27650ab193fd1d70143c61a2fa5e21825f26056f54b65ca2d299cc06282049"}
ARTIFACT="evidence/originals-021/locations.json"
PIN="cfc6c1c62d3b2adbe3bbe7ee547b12d894b9008f270cb0ce43ce52f9c89477ee"
DENY=dict(citation_allowed=False,release_eligible=False,training_allowed=False,human_verified=False)


def _hash(value):
    return sha256(value.encode("utf8")).hexdigest()


def inventory(home):
    for k,pin in SOURCE_PINS.items():
        require(digest(checked_path(home,k))==pin,"study source drift")
    grouped=defaultdict(list)
    for section in load_json(home/SECTIONS)["items"]:
        require(not section["citation_allowed"] and not section["release_eligible"],"unsafe route")
        for t in section["targets"]:
            grouped[t["law"], t["number"]].append((section["id"], t["state"]))
    gaps={(it["law"],it["number"]):[(s,it["state"]) for s in it["sections"]]
          for it in load_json(home/GAPS)["items"]}
    require({k:v for k,v in grouped.items() if v[0][1]!="PENDING_REVIEW"}==gaps
            and len(gaps)==36 and len(grouped)==66,"lost study requests")
    return dict(grouped)


def map_article(code,n,capture,links):
    loc=capture["location"]
    heading=loc["heading_ordinal"]
    ordinals=loc["paragraph_ordinals"]
    lines=capture["lines"]
    require(code in PINS and type(n) is int and n>0 and links and type(heading) is int
            and heading>0 and len(lines)==len(ordinals)>0,"article identity")
    blocks=[]
    cursor=0
    last=heading
    clause=None
    for raw,ordinal in zip(lines,ordinals):
        require(type(ordinal) is int and ordinal>last and isinstance(raw,str)
                and raw.strip() and raw.strip()==raw,"invalid paragraph")
        last=ordinal
        line=" ".join(unicodedata.normalize("NFC",raw).split())
        kind,label="body",None
        if m:=re.match(r"^([1-9][0-9]*)\.\s+",line):
            kind,label="clause",m[1]
            clause=label
        elif m:=re.match(r"^([a-zđ])\)\s+",line):
            kind,label="point",m[1]
        blocks.append(dict(paragraph=ordinal,kind=kind,label=label,clause=clause,
                           start_cp=cursor,end_cp=cursor+len(line),sha256=_hash(line)))
        cursor+=len(line)+1
    body=" ".join(unicodedata.normalize("NFC"," ".join(lines)).split())
    require(cursor-1==len(body) and len(set(v for _,v in links))==1,"inconsistent article")
    return dict(law=code,number=n,sections=[s for s,_ in links],snapshot_state=links[0][1],
                location=loc,body_sha256=_hash(body),body_cp=len(body),blocks=blocks,
                status="ORIGINAL_LOCATOR_ONLY",**DENY)


def _summary(records):
    return dict(distinct_articles=len(records),
                per_source=dict(Counter(r["law"] for r in records)),
                linked_sections=len({k for row in records for k in row["sections"]}),
                missing_in_snapshot=sum(r["snapshot_state"]=="MISSING_VERSION" for r in records),
                held=sum(r["snapshot_state"]=="QUARANTINED" for r in records),
                blocks=sum(len(r["blocks"]) for r in records),
                labels=dict(Counter(s["kind"] for r in records for s in r["blocks"])),
                approved=0)


def capture(home):
    scope=inventory(Path(home))
    rows=[]
    sources={}
    for code,pin in PINS.items():
        requested=sorted(n for law,n in scope if law==code)
        original,sources[code]=other_refs(code,requested,pin)
        require(set(original)=={(code,n) for n in requested},"source omissions")
        for n in requested:
            rows.append(map_article(code,n,original[code,n],scope[code,n]))
    return dict(status="PENDING_REVIEW",inputs=SOURCE_PINS,sources=sources,articles=rows,
                offsets="NFC, collapsed whitespace, one space join, [start,end), ordinal 1-based",
                counts=_summary(rows),**DENY)


def verify_local(home,packet):
    scope=inventory(Path(home))
    require(packet["inputs"]==SOURCE_PINS and set(packet["sources"])==set(PINS)
            and packet["counts"]==_summary(packet["articles"]),"inventory")
    for code,pin in PINS.items():
        doc=DOCUMENTS[code]
        require(packet["sources"][code]==dict(url=doc.url,edition=doc.number,fragment_sha256=pin),
                "source metadata")
    require([(r["law"],r["number"]) for r in packet["articles"]]==sorted(scope),"article order")
    seen=set()
    for row in packet["articles"]:
        code=row["law"]
        require(scope[code,row["number"]]==[(s,row["snapshot_state"]) for s in row["sections"]]
                and all(row[key] is False for key in DENY),"section linkage")
        loc=row["location"]
        key=code,loc["heading_html_id"]
        require(key not in seen and key[1] and loc["paragraph_ordinals"]==
                [s["paragraph"] for s in row["blocks"]],"locator mismatch")
        seen.add(key)
        start=0
        ordinal=loc["heading_ordinal"]
        for block in row["blocks"]:
            require(type(block["paragraph"]) is int and block["paragraph"]>ordinal
                    and block["start_cp"]==start and block["end_cp"]>start
                    and re.fullmatch("[a-f0-9]{64}",block["sha256"]),"invalid block")
            ordinal=block["paragraph"]
            start=block["end_cp"]+1
        require(start==row["body_cp"]+1,"length")
    require(all(packet[k] is False for k in DENY)
            and _hash(json.dumps(packet,sort_keys=True,ensure_ascii=False,allow_nan=False))==PIN,
            "unrecognized receipt")
    return packet["counts"]


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refetch",action="store_true")
    args=parser.parse_args()
    home=Path.home()/".codex/vietlaw-v3/03-knowledge"
    packet=load_json(checked_path(home,ARTIFACT))
    counts=verify_local(home,packet)
    if args.refetch:
        require(capture(home)==packet,"source differs")
    print(json.dumps(dict(**counts,refetched=args.refetch),sort_keys=True))
