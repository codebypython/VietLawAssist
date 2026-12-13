"""Open reference regression on disposable V2 sessions, JSON and each SSE frame."""
from collections import Counter
from pathlib import Path
import json
import sys
from unittest.mock import patch

from .course_chat import create_local_app
from .course_sheet import GAP
from .citation_lookup import Reference, excerpt, source_index

BAD = "Điểm đ khoản 1 Điều 174 BLHS 2015 quy định gì?"
GOOD = "Điểm a khoản 1 Điều 644 BLDS 2015 quy định gì?"
OTHER = "Điều 174 BLDS 2015 quy định gì?"
LAWS = "Điều 54 Luật Ban hành văn bản quy phạm pháp luật năm 2025 quy định gì?"
CIVIL = "Mọi cá nhân đều có năng lực pháp luật dân sự như nhau"
CONFLICT = CIVIL+" (Điều 16 BLHS 2015)."
BATCH = "1. Nhà nước là hiện tượng lịch sử.\n2. "+BAD+"\n3. Người 18 tuổi là người chưa thành niên."
CODE="BLDS2015_D644"


def check(home,tmp):
    from fastapi.testclient import TestClient
    from .course_doctrine import ORIGIN
    app=create_local_app(home,tmp/"refs.db")
    with TestClient(app) as client:
        store = app.state.corpus_store
        counter=Counter()
        def send(q, mode="AUTO", stream=False, wanted=(), why=None, session=None):
            payload=dict(query=q,archetype_mode=mode,stream=stream)
            if session:
                payload["session_id"]=session
            r=client.post("/api/v1/chat",json=payload)
            assert r.status_code==200,(q,mode,r.status_code)
            if stream:
                frames=[json.loads(x[6:]) for x in r.text.splitlines() if x.startswith("data: {")]
                assert r.text.strip().endswith("data: [DONE]")
                assert not any(f["type"] in ("error","symbolic_anchor") for f in frames)
                text="".join(f["content"] for f in frames if f["type"]=="answer")
                t,=[f["data"] for f in frames if f["type"]=="telemetry"]
                provs=[f["data"] for f in frames if f["type"]=="provenance"]
                assert provs
                provs.append(t["final_provenance"])
            else:
                a=r.json()
                text,t,provs=a["answer"],a["telemetry"],[a["provenance"]]
            assert not t["raw_llm_used"]
            sid=provs[-1]["session_id"]
            saved=app.state.session_store.get_recent_turns(sid,limit=2)[0]
            assert saved["role"]=="assistant" and saved["content"]==text
            provs.append(json.loads(saved["provenance_json"]))
            for p in provs:
                actual=[d["doc_id"] for d in p["statutory_hits"]+p["textbook_hits"]]
                assert sorted(actual)==sorted(wanted),(q,actual,wanted)
                if why:
                    assert p["retrieval_telemetry"]["reference_status"]==why,(q,why,p["retrieval_telemetry"])
                if not wanted:
                    assert t["outcome"]=="abstain" and not p["claim_links"] and not p["verified_parts"]["source_ids"]
                    assert not p["verified_parts"]["textbook_ids"]
                    assert all(not row["source_id"] for row in p.get("statement_results",[]))
                    assert not text.startswith(("ĐÚNG.","SAI."))
            counter["sse" if stream else "json"]+=1
            return text,provs[-1]

        for q,why in [(BAD,"LABEL_MISMATCH"),(BAD.replace("đ ","d "),"REVIEW"),
                      ("Điểm g khoản 2 Điều 174 BLHS","REPEAL"),(LAWS,"DATE_REQUIRED"),
                      ("Điều 174 quy định gì?","LAW_REQUIRED"),(CONFLICT,"CONFLICT"),
                      ("Theo khoản 2 Điều 119 BLDS 2015, giao dịch dân sự có thể được xác lập bằng lời nói.","CONFLICT"),
                      ("Khoản 99 Điều 174 BLDS 2015 quy định gì?","BAD_REFERENCE"),
                      ("Điều 10 BLHS 2015 quy định gì?","REVIEW")]:
            for mode in ["AUTO","TRUE_FALSE","GENERAL_THEORY","FREE_CHAT"]:
                a,p=send(q,mode,False,why=why)
                z,_=send(q,mode,True,why=why)
                assert z==a
        for stream in (True,False):
            a,p=send(GOOD,stream=stream,wanted=(CODE,),why="LOOKUP")
            assert p["statutory_hits"][0]["content"].startswith("1. Những người")
            assert "\n> 1. Những người" in a
            assert "Con chưa thành niên" in a and "Con thành niên mà" not in a
            assert "hai phần ba" in a and "Con thành niên mà" not in p["statutory_hits"][0]["content"]
            a,p=send(OTHER,stream=stream,wanted=("BLDS2015_D174",),why="LOOKUP")
            assert "xây dựng" in a
            a,p=send(CIVIL+" (Điều 16 BLDS 2015).",stream=stream,wanted=("BLDS2015_D16",))
            assert a.startswith("ĐÚNG.") and "Khoản 2 Điều 16" in a
            a,p=send(BATCH,stream=stream,wanted=(ORIGIN.code,"BLDS2015_D21"))
            assert [s["source_id"] for s in p["statement_results"]]==[ORIGIN.code,None,"BLDS2015_D21"]
            assert "điểm đ" in a and "điểm đ" not in a.split("### Câu 2")[0]
            sid=p["session_id"]
            a,p=send("Điều 119 BLDS 2015 quy định gì?",stream=stream,session=sid,wanted=("BLDS2015_D119",))
            assert p["session_id"]==sid and "lời nói" in a
            a,p=send("1. "+BAD+"\n2. "+CONFLICT,stream=stream)
            assert a.count(GAP)==2 and len(p["statement_results"])==2

        for stream in (False,True):
            for q,code,keyword in [
                ("Bản chất của nhà nước là gì?", "TH_CH01_SEC02_STATE_NATURE","quyền lực công"),
                ("Vì sao Nhà nước chỉ có tính xã hội?","TH_CH01_SEC02_STATE_NATURE","loại bỏ"),
                ("Nhà nước có mấy chức năng?","TH_CH01_SEC04_STATE_FUNCTIONS","đối ngoại"),
                ("Quy phạm pháp luật gồm mấy bộ phận?","TH_CH04_SEC01_QPPL_STRUCTURE","chế tài"),
                ("Có bao nhiêu hình thức thực hiện pháp luật?","TH_CH05_SEC01_LAW_IMPLEMENTATION","thi hành"),
            ]:
                a,p=send(q,stream=stream,wanted=(code,))
                assert p["mode"]=="GENERAL_THEORY" and not p.get("statement_results") and keyword in a
                assert "Ví dụ" in a and "Điều " not in a
                assert ("chưa đúng" in a)==("chỉ có" in q)
            for q in ("Điều 12 BLHS quy định gì?", "Điều 123 Bộ luật Hình sự nói gì?"):
                send(q,stream=stream,why="REVIEW")
            a,p=send("Các nhận định sau đây đúng hay sai? Giải thích và cho ví dụ.\n"
                     "1. Nhà nước có tính xã hội.\n2. Nhà nước chỉ có tính giai cấp.",
                     stream=stream,wanted=("TH_CH01_SEC02_STATE_NATURE",))
            assert [s["verdict"] for s in p["statement_results"]]==["ĐÚNG.","SAI."]
            a,p=send("Người 16 tuổi được tự mình xác lập mọi giao dịch dân sự. Đúng hay sai?",
                     stream=stream,wanted=("BLDS2015_D21",))
            assert a.startswith("SAI.") and "Khoản 4 Điều 21" in a
        saved=store.get_doc_by_id(CODE,"article")
        for field,value in [("content",saved.content+"!"),("law_code","BLHS2015"),("article_number",174),
                            ("source_doc","wrong"),("effective_date","2000-01-01"),("is_active",False),
                            ("verification_status","unverified")]:
            with patch.object(store,"get_doc_by_id",return_value=saved.model_copy(update={field:value})):
                send(GOOD,stream=True,why="SOURCE_CHANGED")
        index=source_index(home)
        for n in map(str,range(1,690)):
            raw=store.get_doc_by_id("BLDS2015_D"+n,"article")
            item,err=excerpt(Reference("LOOKUP","BLDS2015",n),store,index)
            if item:
                counter["whole_articles"]+=1
                assert item.doc_id==raw.doc_id and item.content==raw.content and not err
                for k,pt in index[n][1]:
                    if k=="0":
                        continue
                    d,reason=excerpt(Reference("LOOKUP","BLDS2015",n,k,pt),store,index)
                    if d:
                        counter["points" if pt else "clauses"]+=1
                        assert d.doc_id==raw.doc_id and not reason
                        if pt:
                            assert d.content.startswith(k+".")
                            assert ("\n"+pt+")") in d.content
                        else:
                            assert d.content.startswith(k+".")
                    else:
                        assert reason in ("BAD_REFERENCE","SOURCE_CHANGED")
                        counter["unit_hold"]+=1
            else:
                assert err in ("REVIEW","SOURCE_CHANGED")
                counter["article_hold"]+=1
        assert counter["whole_articles"]==641 and counter["article_hold"]==48 and not app.state.llm_client.calls
        print(json.dumps(dict(**counter,model=app.state.llm_client.calls)))
    return counter


if __name__=="__main__":
    check(Path(sys.argv[1]),Path(sys.argv[2]))
