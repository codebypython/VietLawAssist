import json,os,time,torch
from pathlib import Path
from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.eval.run_ablation import select_holdout_items
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.dense_index import DenseIndex,BgeM3Encoder
from VietLawAssist_Cloud_V2.rag.reranker import BgeRerankerV2M3
torch.set_num_threads(4)
root=Path("VietLawAssist_Cloud_V2")
out=Path(os.environ["VIETLAW_AUDIT_DIR"])/"rag-ablation-24.jsonl"
items=select_holdout_items(json.loads((root/"contracts/holdout_v2.json").read_text(encoding="utf-8"))["items"],mini_gate=True)
store=CorpusStore(root/"runtime_data/vietlaw_v2.db")
index=DenseIndex.load(root/"runtime_data/indices",store.corpus_sha256)
encoder=BgeM3Encoder(device="cpu")
reranker=BgeRerankerV2M3(device="cpu")
configs=[("fts",RAGPipelineV2(store)),("dense",RAGPipelineV2(store,dense_index=index,encoder=encoder)),("rerank",RAGPipelineV2(store,dense_index=index,encoder=encoder,reranker=reranker))]
for item in items:
 q=item["question"]; mode=detect_archetype_mode(q)
 for name,rag in configs:
    t=time.perf_counter()
    b=rag.retrieve(q,mode=mode,top_k=5)
    r={"id":item["id"],"config":name,"mode":mode.value,"expected":item["expected_citations"],"expectedAbstain":item["expect_abstain"],"abstain":b.abstain.should_abstain,"avail":[not b.telemetry["dense_degraded"],not b.telemetry["reranker_degraded"]],"top5":[d.doc_id for d in b.evidence],"ms":round((time.perf_counter()-t)*1000,1)}
    with out.open("a",encoding="utf-8") as f: f.write(json.dumps(r,ensure_ascii=True)+"\n")
    print(r["id"],name,r["ms"],flush=True)

