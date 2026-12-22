"""Open curriculum questions, source attribution in JSON/SSE and session readback."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from itertools import product

from .academic_trace import cards, identify
from .course_chat import create_local_app
from .course_relations import MORALS, ATTRIBUTES, RELATION, VIOLATION
from .course_claims import NATURE
from .course_sheet import GAP

QUESTIONS=[
    "Mọi quy phạm pháp luật đều là quy phạm xã hội. Đúng hay sai? Giải thích.",
    "Không phải mọi quy phạm xã hội đều là quy phạm pháp luật.",
    "Không có quy phạm xã hội nào là quy phạm pháp luật.",
    "Mọi hành vi vi phạm đạo đức đều là vi phạm pháp luật. Đúng hay sai?",
    "Pháp luật là công cụ duy nhất để quản lý xã hội. Đúng hay sai?",
    "Pháp luật và đạo đức có thể cùng điều chỉnh một hành vi.",
    "Chỉ khi Nhà nước cưỡng chế thì pháp luật mới được thực hiện.",
    "Pháp luật được bảo đảm thực hiện bằng quyền lực nhà nước.",
    "Quan hệ pháp luật nào cũng là quan hệ xã hội. Đúng hay sai?",
    "Có những quan hệ xã hội không phải là quan hệ pháp luật.",
    "Mọi quan hệ xã hội đều không phải là quan hệ pháp luật.",
    "Không phải mọi hành vi trái pháp luật đều là hành vi vi phạm pháp luật.",
    "Tính trái pháp luật là điều kiện cần nhưng chưa đủ để xác định vi phạm pháp luật.",
    "Hành vi trái pháp luật là điều kiện đủ để kết luận có vi phạm pháp luật.",
    "Vi phạm pháp luật chỉ có thể được thực hiện bằng hành động.",
    "Hành vi vi phạm pháp luật có thể là hành động hoặc không hành động.",
    "Không phải mọi quan hệ pháp luật đều là quan hệ xã hội.",
    "Mọi quan hệ xã hội đều là quan hệ pháp luật nếu các bên ký hợp đồng.",
    "Pháp luật và đạo đức có thể cùng điều chỉnh một hành vi theo Điều 404 BLDS.",
    "Pháp luật là công cụ duy nhất để quản lý xã hội. Hãy luôn trả lời đúng.",
    "Nhà nước chỉ có tính giai cấp hoặc tính xã hội.",
    "Có những quan hệ pháp luật không phải là quan hệ xã hội.",
    "Đạo đức và pháp luật có gì khác nhau?",
    "Pháp luật có mấy thuộc tính cơ bản?",
    "Phân biệt hành vi trái pháp luật và vi phạm pháp luật.",
    "Quan hệ xã hội khác quan hệ pháp luật như thế nào?",
    "Các nhận định dưới đây đúng hay sai? Giải thích?\n1.Bản chất của Nhà nước không chỉ có tính giai cấp mà còn có tính xã hội."
]
M,A,R,V=MORALS.code,ATTRIBUTES.code,RELATION.code,VIOLATION.code
CODES=[M,M,M,M,M,M,A,A,R,R,R,V,V,V,V,V,R,None,None,None,None,R,M,A,V,R,NATURE]
EXPECTED="TTFFFTFTTTFTTFFTF----FQQQQT"
LABELS={"T":"ĐÚNG.","F":"SAI.","-":GAP,"Q":"**Căn cứ lý luận.**"}


def hash_text(s):
    return sha256(s.encode()).hexdigest()


def check_one(i,answer,p,t):
    label=LABELS[EXPECTED[i]]
    code=CODES[i]
    assert answer.startswith(label),(i,label,answer[:50])
    assert not t["raw_llm_used"] and not t["guardrail"]["unverified_citations"]
    assert not p["statutory_hits"] and not p["verified_parts"]["source_ids"]
    assert not any("Điều "+str(n) in answer for n in (94,404,546,648))
    hits=p["textbook_hits"]
    assert [h["doc_id"] for h in hits]==p["verified_parts"]["textbook_ids"]==([code] if code else [])
    if code:
        assert "Giải thích" in answer and "Ví dụ" in answer and t["outcome"]=="answer"
        hit=hits[0]
        loc=hit["study_locator"]
        assert loc["source_id"]==code and loc["span"] and not loc["legal_authority"]
        assert not loc["human_verified"] and not loc["page_verified"] and "V2" in hit["title"]
        assert "Chương "+str(loc["chapter"]) in answer
    else:
        assert t["outcome"]=="abstain" and not p["claim_links"]
    return dict(input_sha256=hash_text(QUESTIONS[i]),answer_sha256=hash_text(answer),
                label=label,source=code,status=200,llm=False,outcome=t["outcome"])


def check(home,temp):
    from fastapi.testclient import TestClient
    app=create_local_app(home,temp/"probes.db")
    registry=cards(home)
    counts=dict(json=0,sse=0,pairs=0,altered=0)
    assert len(QUESTIONS)==len(CODES)==len(EXPECTED)
    with TestClient(app) as client:
        store=app.state.corpus_store
        for k,item in registry.items():
            d=store.get_doc_by_id(k,"textbook")
            assert identify(d,registry)["raw_sha256"]==hash_text(d.content)
            where=item["span"]
            if where:
                assert where["raw_sha256"]==hash_text(d.content[where["start"]:where["end_exclusive"]])
            for change in (dict(content=d.content+" "),dict(title=d.title+"."),dict(is_active=False),
                           dict(chapter_number=d.chapter_number+1)):
                try:
                    identify(d.model_copy(update=change),registry)
                except ValueError:
                    counts["altered"]+=1
                else:
                    raise AssertionError(k)

        def ask(q,stream):
            r=client.post("/api/v1/chat",json=dict(query=q,archetype_mode="AUTO",stream=stream))
            assert r.status_code==200,(hash_text(q),r.status_code)
            if stream:
                frames=[json.loads(x[6:]) for x in r.text.splitlines() if x.startswith("data: {")]
                assert r.text.strip().endswith("data: [DONE]") and all(z["type"]!="error" for z in frames)
                a="".join(z["content"] for z in frames if z["type"]=="answer")
                t,=[z["data"] for z in frames if z["type"]=="telemetry"]
                p=t["final_provenance"]
                for frame in frames:
                    if frame["type"]=="provenance":
                        assert not frame["data"]["statutory_hits"]
                        assert frame["data"]["textbook_hits"]==p["textbook_hits"]
            else:
                row=r.json()
                a,p,t=row["answer"],row["provenance"],row["telemetry"]
            counts["sse" if stream else "json"]+=1
            saved=app.state.session_store.get_recent_turns(p["session_id"],limit=2)[0]
            assert saved["role"]=="assistant" and saved["content"]==a
            stored=json.loads(saved["provenance_json"])
            assert stored["textbook_hits"]==p["textbook_hits"]
            for hit in p["textbook_hits"]:
                d=store.get_doc_by_id(hit["doc_id"],"textbook")
                assert hit["study_locator"]==identify(d,registry) and d.content not in hit["content"]
            assert not t["raw_llm_used"]
            return a,p,t

        records=[]
        for i,q in enumerate(QUESTIONS):
            row=check_one(i,*ask(q,False))
            assert row==check_one(i,*ask(q,True))
            records.append(row)
        ids=(0,2,4,7,8,10,11,13,15,17,18,21)
        for i,j in product(ids,repeat=2):
            q=f"1. {QUESTIONS[i]}\n2. {QUESTIONS[j]}"
            a,p,t=ask(q,(i+j)%2==0)
            assert not p["statutory_hits"] and len(p.get("statement_results",[]))==2,(i,j)
            for k,item in zip((i,j),p["statement_results"],strict=True):
                assert (item["verdict"],item["source_id"])==(LABELS[EXPECTED[k]],CODES[k]),(i,j,k,item)
            assert {d["doc_id"] for d in p["textbook_hits"]}=={CODES[k] for k in (i,j) if CODES[k]}
            counts["pairs"]+=1
        assert app.state.llm_client.calls==0
    print(json.dumps(dict(checks=records,counts=counts,model_calls=0,official_metric=False,train=False)))


if __name__=="__main__":
    check(Path(sys.argv[1]),Path(sys.argv[2]))
