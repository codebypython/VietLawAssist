"""Trace 55 pending learning sections to candidate articles or explicit source gaps.

Numbered routes are editorial suggestions about topics, never a transcription,
an application of a specific version, or an approval to cite the supplied law.
"""
from collections import Counter
from pathlib import Path

from .academic_coverage import verify as coverage
from .inventory import static_db
from .recovery import checked_path, digest, require

PIN="69be6cfd717ba82544bcf5dee790c6e73b6b05aa8c1f04fa4b16ba7eac26dd92"
LAW={"5":"BLLD2019","6":"HNGD2014"}
# An empty tuple signals a concept requiring teaching material or a different law.
# A number absent from the pinned database remains a source acquisition task.
TABLE={
    "5":(), "5.1":(1,2), "5.1.1":(1,), "5.1.2":(1,2), "5.1.3":(),
    "5.2":(13,), "5.2.1":(13,20), "5.2.1.1":(13,), "5.2.1.2":(20,),
    "5.2.2":(18,), "5.2.3":(14,21), "5.2.4":(24,25,26,27),
    "5.2.5":(28,29,30), "5.2.6":(34,35,36),
    "5.3":(90,105,109), "5.3.1":(90,98), "5.3.2":(105,107),
    "5.3.3":(109,110,111,112), "5.4":(117,129), "5.4.1":(117,122,125,127),
    "5.4.2":(129,130),
    "6":(), "6.1":(1,2), "6.1.1":(3,), "6.1.2":(1,), "6.1.3":(),
    "6.1.4":(2,), "6.2":(8,9), "6.2.1":(3,), "6.2.2":(5,8), "6.2.3":(9,),
    "6.2.4":(10,11,12), "6.2.4.1":(3,8), "6.2.4.2":(10,), "6.2.4.3":(11,),
    "6.2.4.4":(12,), "6.3":(17,19), "6.3.1":(17,19), "6.3.2":(24,25,26),
    "6.3.3":(28,33,43), "6.3.3.1":(47,48), "6.3.3.2":(33,43),
    "6.4":(68,69,70), "6.4.1":(88,89), "6.4.2":(78,), "6.4.3":(69,70),
    "6.4.3.1":(69,70,71), "6.4.3.2":(75,76,77),
    "6.5":(51,55,56), "6.5.1":(3,), "6.5.2":(51,), "6.5.3":(55,56),
    "6.5.3.1":(55,), "6.5.3.2":(56,), "6.5.4":(57,59,81),
}


def validate_table(table,ids):
    require(set(table)==ids and len(ids)==55,"section drift")
    for key,group in table.items():
        require(key.split(".")[0] in LAW and type(group) is tuple
                and all(type(n) is int and n>0 for n in group)
                and len(set(group))==len(group),"invalid suggestion")


def verify(home,workspace):
    catalog=coverage(Path(home),Path(workspace))
    missing={k.split(":")[-1] for k in catalog["coverage"]["section"]["gaps"]
             if k.split(":")[-1].split(".")[0] in LAW}
    validate_table(TABLE,missing)
    path=checked_path(home,"legal-snapshot/legal.sqlite")
    require(digest(path)==PIN,"source snapshot changed")
    items=[]
    unique={}
    with static_db(path,PIN) as (con,_):
        for key,ns in TABLE.items():
            law=LAW[key.split(".")[0]]
            node=catalog["nodes"]["F-LEARNING:section:"+key]
            targets=[]
            for n in ns:
                rows=con.execute("select id,source_id,locator,raw_sha256,canonical_sha256 "
                                 "from article_version where law_code=? and article_number=? "
                                 "order by source_id",(law,str(n))).fetchall()
                bindings=[dict(id=i,source=s,locator=l,raw_sha256=raw,canonical_sha256=canon)
                          for i,s,l,raw,canon in rows]
                state="PENDING_REVIEW" if bindings else "MISSING_VERSION"
                if (law,n)==("BLLD2019",112):
                    state="QUARANTINED"
                unique[law,n]=state
                targets.append(dict(law=law,number=n,state=state,bindings=bindings))
            some=any(t["state"]=="PENDING_REVIEW" for t in targets)
            gap="NO_SINGLE_ARTICLE" if not targets else "SOURCE_GAP" if not some else "PENDING_REVIEW"
            items.append(dict(id=key,locator=node["locator"],row_sha256=node["row_sha256"],
                              state=gap,targets=targets,citation_allowed=False,release_eligible=False))
    require(digest(path)==PIN,"snapshot changed during check")
    linked=sum(row["state"]=="PENDING_REVIEW" for row in items)
    return dict(status="PROPOSED_TOPIC_LINKS",snapshot_sha256=PIN,items=items,
                counts=dict(sections=len(items),with_candidates=linked,explicit_gaps=len(items)-linked,
                            approved=0,distinct_targets=dict(Counter(unique.values()))),
                release_eligible=False,citation_allowed=False)
