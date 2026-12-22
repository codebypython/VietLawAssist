import collections,json,os,time
from pathlib import Path
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.contracts.solver_models import InheritanceCaseState
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance
root=Path("VietLawAssist_Cloud_V2")
out=Path(os.environ["VIETLAW_AUDIT_DIR"])
data=json.loads((root/"contracts/holdout_v2.json").read_text(encoding="utf-8"))
rag=RAGPipelineV2(CorpusStore(root/"runtime_data/vietlaw_v2.db"))
rows=[]
for item in data["items"]:
 start=time.perf_counter()
 mode = detect_archetype_mode(item["question"],"AUTO")
 bundle=rag.retrieve(item["question"],mode=mode,top_k=5)
 ids=[d.doc_id for d in bundle.evidence]
 gold=set(item["expected_citations"])
 ranks=[i+1 for i,x in enumerate(ids) if x in gold]
 rows.append({"id":item["id"],"mode":item["mode"],"detected":mode.value,"expected_abstain":item["expect_abstain"],"abstain":bundle.abstain.should_abstain,"reason":bundle.abstain.reason,"expected_citations":sorted(gold),"top5":ids,"recall_at_5":len(set(ids)&gold)/len(gold) if gold and not item["expect_abstain"] else None,"rr":1/ranks[0] if ranks else 0,"ms":round((time.perf_counter()-start)*1000,2)})
(out/"rag-holdout-100.json").write_text(json.dumps(rows,ensure_ascii=True,indent=2),encoding="utf-8")
groups={m:[r for r in rows if r["mode"]==m] for m in {*[r["mode"] for r in rows],"ALL"}}
groups["ALL"]=rows
for mode,head in sorted(groups.items()):
 ev=[r for r in head if r["recall_at_5"] is not None]
 print(mode,len(head),"gold",len(ev),"Recall",round(sum(r["recall_at_5"] for r in ev)/len(ev),4) if ev else None,"MRR",round(sum(r["rr"] for r in ev)/len(ev),4) if ev else None,collections.Counter((r["expected_abstain"],r["abstain"]) for r in head),"mode_match",sum(r["detected"]==r["mode"] for r in head))
slotroot=root/"eval"
case=next(r for r in json.loads((slotroot/"slot_json_benchmark_33.json").read_text(encoding="utf-8"))["cases"] if r["id"]=="W4_INH_02")
saved=next(r for r in map(json.loads,(slotroot/"runs/C2_v22_slot_json33/outputs.jsonl").read_text(encoding="utf-8").splitlines()) if r["id"]==case["id"])
model=InheritanceCaseState.model_validate(saved["extracted_slots"])
spouse=model.heirs[0].model_copy(update={"status":type(model.heirs[0].status).ALIVE})
fix=model.model_copy(update={"heirs":[spouse,*model.heirs[1:]]})
ref=InheritanceCaseState.model_validate(case["reference_slots"])
for label,state in (("saved_slots",model),("only_spouse_alive",fix),("reference_slots",ref)):
 ans=solve_inheritance(state)
 print(label,ans.art_644_applied,[(a.heir_id,a.amount_vnd) for a in ans.allocations],ans.conservation_verified)

