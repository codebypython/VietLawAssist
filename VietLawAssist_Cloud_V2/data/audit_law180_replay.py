"""Replay the frozen LAW-180 cases through FTS and the real chat request path."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient

from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

TRACKED = ("BLHS2015_D10", "BLHS2015_D11", "BLHS2015_D178", "BLHS2015_D180", "BLDS2015_D630", "BLHS2015_D134")
B_SHA = "6da5ca0d1c654703f9dae8bd40f33285776fe7707d01d810aafe08294cb0e89d"
FIXTURE_SHA = "e91cfa1c8cd6a1bdb0b983f85cfe46e229bf353e59e36fced9f8a66de596b90e"
FIXTURE_LF_SHA = "0f23e90fcbe7b9149604cb5a2d3707026caea47688672fa1dcf44168efef1c4e"


def digest(value):
    return hashlib.sha256(value).hexdigest()


def snapshot(path):
    values = {}
    with sqlite3.connect(path.resolve().as_uri()+"?mode=ro&immutable=1", uri=True) as db:
        for table,key in (("articles","id"),("article_clauses","clause_id"),("textbook_chunks","chunk_id")):
            cursor = db.execute(f"select * from {table} order by {key}")
            idx = [column[0] for column in cursor.description].index(key)
            values[table] = {row[idx]:digest(json.dumps(row,ensure_ascii=False,separators=(",",":")).encode()) for row in cursor}
        logical = db.execute("select value from corpus_metadata where key='corpus_sha256'").fetchone()[0]
    return values,logical


def compare(base,candidate):
    old,old_sha=snapshot(base)
    new,new_sha=snapshot(candidate)
    totals={}
    for table,expected in (("articles",{"BLHS2015_D180"}),
                           ("article_clauses",{"BLHS2015_D180_K1","BLHS2015_D180_K2"}),
                           ("textbook_chunks",set())):
        a,b=old[table],new[table]
        assert set(a)<=set(b)
        assert set(b)-set(a)==expected
        assert a=={key:b[key] for key in a}
        canonical=lambda p:digest(json.dumps(p,sort_keys=True,separators=(",",":")).encode())
        totals[table]={"baseline":len(a),"candidate":len(b),"added":sorted(expected),
                       "unchanged_keyed_rows":len(a),"unchanged_row_sha256":canonical(a)}
    return {"baseline_logical_sha256":old_sha,"candidate_logical_sha256":new_sha,"tables":totals}


class CaptureOnly:
    def __init__(self):
        self.calls=[]

    async def stream_chat(self, *, messages, temperature, max_tokens=2048):
        self.calls.append(messages)
        yield {"type":"delta","content":"Đầu ra giả lập để kiểm tra luồng gửi ngữ cảnh."}
        yield {"type":"finish","finish_reason":"stop","done":True}


def replay(path, cases, session_path):
    result=[]
    model=CaptureOnly()
    settings=CloudV2Settings(corpus_db_path=path,sessions_db_path=session_path,load_neural_models=False)
    with CorpusStore(path) as store, TestClient(create_app(settings=settings,llm_client=model)) as client:
        pipeline=RAGPipelineV2(store)
        for case in cases:
            query=case["query"]
            mode=detect_archetype_mode(query)
            bundle=pipeline.retrieve(query,mode=mode)
            ids=[doc.doc_id for doc in bundle.evidence]
            before=len(model.calls)
            response=client.post("/api/v1/chat",json={"query":query,"stream":False})
            assert response.status_code==200
            calls=model.calls[before:]
            system=next((entry["content"] for entry in calls[0] if entry["role"]=="system"),"") if calls else ""
            passages=[]
            for i, doc in enumerate(bundle.evidence,start=1):
                if doc.doc_id in TRACKED:
                    passages.append({"id":doc.doc_id,"rank":i,"actually_sent":bool(system and doc.content in system),
                                     "context_excerpt":doc.content[:540],"context_sha256":digest(doc.content.encode())})
            result.append({"id":case["id"],"fault":case["fault"],"query":query,"mode":str(mode.value),
                           "ids":ids,"ranks":{doc:(ids.index(doc)+1 if doc in ids else None) for doc in TRACKED},
                           "passages":passages,"abstained":bundle.abstain.should_abstain,"http":response.status_code,
                           "calls_captured":len(calls),"system_prompt_sha256":digest(system.encode()) if system else None,
                           "system_prompt":system})
    return result


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--baseline",type=Path,required=True)
    p.add_argument("--candidate",type=Path,required=True)
    p.add_argument("--fixture",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    assert args.baseline.resolve()!=args.candidate.resolve()
    assert digest(args.baseline.read_bytes())==B_SHA
    assert digest(args.fixture.read_bytes().replace(b"\r\n", b"\n"))==FIXTURE_LF_SHA
    case_set=json.loads(args.fixture.read_bytes())["cases"]
    protection=compare(args.baseline,args.candidate)
    args.out.mkdir(parents=True,exist_ok=True)
    baseline=replay(args.baseline,case_set,args.out/"baseline_sessions.db")
    candidate=replay(args.candidate,case_set,args.out/"candidate_sessions.db")
    assert digest(args.baseline.read_bytes())==B_SHA
    assert [x["id"] for x in baseline]==[x["id"] for x in candidate]
    by={x["id"]:x for x in candidate}
    assert any(d["id"]=="BLHS2015_D180" and d["actually_sent"] for d in by["P-CARELESS"]["passages"])
    assert by["P-OFFDOMAIN"]["ranks"]["BLHS2015_D180"] is None
    assert all(by[x]["ranks"]["BLHS2015_D180"] is None for x in ("C-WILL","C-INJURY"))
    controls={x["id"]:{"rank_same":x["ids"]==by[x["id"]]["ids"],
                         "prompt_sha_same":x["system_prompt_sha256"]==by[x["id"]]["system_prompt_sha256"],
                        "abstained_baseline":x["abstained"],"abstained_candidate":by[x["id"]]["abstained"],
                        "calls_baseline":x["calls_captured"],"calls_candidate":by[x["id"]]["calls_captured"]}
              for x in baseline if x["id"] in ("C-WILL","C-INJURY","P-OFFDOMAIN")}
    report={"type":"corpus-only FTS and actual prompt replay with stub generator","baseline_file_sha256":B_SHA,
            "candidate_file_sha256":digest(args.candidate.read_bytes()),"fixture_sha256":FIXTURE_SHA,
            "preservation":protection,"controls":controls,"baseline":baseline,"candidate":candidate}
    (args.out/"law180_replay.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps({"preservation":protection,"controls":controls,"ranks":[
        {"id":a["id"],"b_178":a["ranks"]["BLHS2015_D178"],"v_178":b["ranks"]["BLHS2015_D178"],
         "b_180":a["ranks"]["BLHS2015_D180"],"v_180":b["ranks"]["BLHS2015_D180"],
         "sent_180":any(x["id"]=="BLHS2015_D180" and x["actually_sent"] for x in b["passages"]),
         "b_call":a["calls_captured"],"v_call":b["calls_captured"],"case":b["mode"]}
        for a,b in zip(baseline,candidate)]},ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
