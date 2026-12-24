"""Modal L4 Full-Pipeline QA-50 Evaluator (Hybrid RAG + Symbolic LLM Slot + AWQ + Guided Repair).

Usage:
  modal run --profile vietlawassist-research VietLawAssist_Cloud_V2/eval/eval_qa50_modal.py --model-path /vol/checkpoints/dpo_m4_awq --tag dpo_m4_qa50
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional

import modal

_FILE = Path(__file__).resolve()
ROOT = _FILE.parents[2] if len(_FILE.parents) > 2 else _FILE.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

APP_NAME = "vietlaw-m4-qa50-eval"
VOL_NAME = "vietlaw-v32-vol"
QA50_PATH = Path(r"D:\VietLawAssist_QA_50\Cau_hoi.txt")
OUT_DIR = ROOT / "VietLawAssist_Cloud_V2" / "eval" / "runs" / "m4_qa50"

app = modal.App(APP_NAME)
vol = modal.Volume.from_name(VOL_NAME, create_if_missing=True)

_IGNORE_DIRS = [
    "frontend/node_modules",
    "frontend/dist",
    "training/artifacts",
    "training/artifacts_v21",
    "training/artifacts_v22",
    "training/artifacts_v32",
    "training/artifacts_m3",
    "training/artifacts_m4",
    "eval/runs",
    "runtime_data/sessions.db*",
    "runtime_data/vietlaw_v2.db*",
    "**/__pycache__",
]

eval_image = (
    modal.Image.debian_slim(python_version="3.11")
    .pip_install(
        "vllm==0.6.6.post1",
        "transformers==4.47.1",
        "pydantic>=2.0",
        "pyvi",
        "rank-bm25",
        "httpx",
        "sentencepiece",
        "protobuf",
    )
    .env({
        "HF_HOME": "/vol/hf_cache",
        "HUGGINGFACE_HUB_CACHE": "/vol/hf_cache/hub",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    .add_local_dir("VietLawAssist_Cloud_V2", remote_path="/app/VietLawAssist_Cloud_V2", ignore=_IGNORE_DIRS)
)


def _strip_think(raw: str) -> str:
    text = (raw or "").strip()
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    if "<think>" in cleaned:
        before, _, after = cleaned.partition("<think>")
        cleaned = before.strip() if before.strip() else after.strip()
    return cleaned


@app.function(
    image=eval_image,
    gpu=["L4", "A10G"],
    timeout=1800,
    volumes={"/vol": vol},
)
def run_qa50_remote(questions: List[str], model_path: str, tag: str) -> List[Dict[str, Any]]:
    sys.path.insert(0, "/app")
    import httpx

    from VietLawAssist_Cloud_V2.backend.guided_repair import (
        build_self_repair_messages,
        inspect_answer_defects,
        sanitize_unverified_citations,
    )
    from VietLawAssist_Cloud_V2.backend.prompts import build_messages, detect_archetype_mode
    from VietLawAssist_Cloud_V2.backend.symbolic_bridge import run_hybrid_symbolic_analysis
    from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
    from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder, DenseIndex
    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
    from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
    from VietLawAssist_Cloud_V2.rag.reranker import BgeRerankerV2M3

    db_path = Path("/vol/data/vietlaw_v2.db")
    idx_dir = Path("/vol/data/indices")
    store = CorpusStore(db_path)
    dense_idx = DenseIndex.load(idx_dir, store.corpus_sha256)
    encoder = BgeM3Encoder()
    reranker = BgeRerankerV2M3()
    rag = RAGPipelineV2(store, dense_index=dense_idx, encoder=encoder, reranker=reranker)

    cmd = [
        "python3", "-m", "vllm.entrypoints.openai.api_server",
        "--model", model_path,
        "--served-model-name", tag,
        "--host", "127.0.0.1",
        "--port", "8043",
        "--quantization", "awq_marlin",
        "--dtype", "half",
        "--max-model-len", "8192",
        "--max-num-seqs", "8",
        "--gpu-memory-utilization", "0.72",
        "--enable-prefix-caching",
        "--enforce-eager",
        "--disable-log-requests",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)

    class _SyncClient:
        def chat_sync(self, messages: List[Dict[str, str]], *, temperature: float = 0.05, max_tokens: int = 1200) -> str:
            r = httpx.post(
                "http://127.0.0.1:8043/v1/chat/completions",
                json={
                    "model": tag,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    "frequency_penalty": 0.15,
                    "stream": False,
                },
                timeout=120.0,
            )
            r.raise_for_status()
            return str((r.json()["choices"][0]["message"] or {}).get("content") or "")

    try:
        deadline = time.time() + 180
        ready = False
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"vLLM exited with code {proc.returncode}")
            try:
                if httpx.get("http://127.0.0.1:8043/health", timeout=2.0).status_code == 200:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(1.5)
        if not ready:
            raise RuntimeError("vLLM startup timeout")

        client = _SyncClient()
        results: List[Dict[str, Any]] = []
        for idx, q in enumerate(questions, start=1):
            t_q = time.time()
            mode = detect_archetype_mode(q, "AUTO")
            bundle = rag.retrieve(q, mode=mode, top_k=6)
            symbolic_anchor = None
            conditional_guidance = None
            symbolic_status = "NOT_APPLICABLE"

            if not bundle.abstain.should_abstain and mode in {ArchetypeMode.CIVIL_INHERIT, ArchetypeMode.CRIMINAL_AGE}:
                hyb = run_hybrid_symbolic_analysis(
                    mode, q, db_path=db_path, llm_client=client, allow_llm_extractor=True
                )
                symbolic_status = hyb["status"]
                if hyb["status"] == "VERIFIED":
                    symbolic_anchor = hyb["v2_result"]
                elif hyb["status"] == "CONDITIONAL":
                    conditional_guidance = hyb["conditional_guidance"]

            if bundle.abstain.should_abstain:
                final_ans = bundle.abstain.message_vi
                repaired = False
                defects = {"unverified_citations": [], "barem_issues": []}
            elif (
                mode == ArchetypeMode.CIVIL_INHERIT
                and isinstance(symbolic_anchor, dict)
                and symbolic_anchor.get("status") == "VERIFIED"
                and symbolic_anchor.get("rendered_5step_answer")
            ):
                final_ans = str(symbolic_anchor["rendered_5step_answer"])
                repaired = False
                defects = inspect_answer_defects(
                    final_ans,
                    mode=mode.value,
                    store=store,
                    symbolic_anchor=symbolic_anchor,
                    abstained=False,
                    allowed_doc_ids=[d.doc_id for d in bundle.evidence],
                )
            else:
                msgs = build_messages(
                    query=q,
                    mode=mode,
                    evidence_bundle=bundle,
                    symbolic_anchor=symbolic_anchor,
                    conditional_guidance=conditional_guidance,
                )
                max_toks = 800 if mode == ArchetypeMode.TRUE_FALSE else 1400
                draft = _strip_think(client.chat_sync(msgs, temperature=0.05, max_tokens=max_toks))
                allowed_ids = [d.doc_id for d in bundle.evidence]
                defects = inspect_answer_defects(
                    draft,
                    mode=mode.value,
                    store=store,
                    symbolic_anchor=symbolic_anchor,
                    abstained=False,
                    allowed_doc_ids=allowed_ids,
                )
                final_ans = draft
                repaired = False
                if defects["unverified_citations"] or defects["barem_issues"]:
                    rep_msgs = build_self_repair_messages(
                        msgs,
                        draft,
                        defects,
                        allowed_doc_ids=allowed_ids,
                    )
                    rep = _strip_think(client.chat_sync(rep_msgs, temperature=0.0, max_tokens=max_toks))
                    rep_def = inspect_answer_defects(
                        rep,
                        mode=mode.value,
                        store=store,
                        symbolic_anchor=symbolic_anchor,
                        abstained=False,
                        allowed_doc_ids=allowed_ids,
                    )
                    if len(rep_def["unverified_citations"]) <= len(defects["unverified_citations"]):
                        final_ans = rep
                        defects = rep_def
                        repaired = True
                if defects["unverified_citations"]:
                    sanitized, _ = sanitize_unverified_citations(final_ans, store)
                    if sanitized and len(sanitized) >= 120:
                        final_ans = sanitized
                        defects = inspect_answer_defects(
                            final_ans,
                            mode=mode.value,
                            store=store,
                            symbolic_anchor=symbolic_anchor,
                            abstained=False,
                            allowed_doc_ids=allowed_ids,
                        )

            results.append({
                "id": f"QA50_{idx:02d}",
                "index": idx,
                "question": q,
                "mode": mode.value,
                "abstained": bool(bundle.abstain.should_abstain),
                "abstain_reason": bundle.abstain.reason.value,
                "symbolic_status": symbolic_status,
                "symbolic_anchor": symbolic_anchor,
                "evidence_ids": [d.doc_id for d in bundle.evidence],
                "repaired": repaired,
                "unverified_citations": defects["unverified_citations"],
                "barem_issues": defects["barem_issues"],
                "answer": final_ans,
                "latency_sec": round(time.time() - t_q, 2),
            })
            print(
                f"[QA50 {idx:02d}/50] mode={mode.value} sym={symbolic_status} "
                f"abstain={bundle.abstain.should_abstain} unv={len(defects['unverified_citations'])} "
                f"barem={len(defects['barem_issues'])} {round(time.time()-t_q, 1)}s",
                flush=True,
            )
        store.close()
        return results
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


def _grade_qa50_locally(items: List[Dict[str, Any]], tag: str) -> Dict[str, Any]:
    from VietLawAssist_Cloud_V2.eval.router_judge import JUDGE_MODELS, call_9router

    graded: List[Dict[str, Any]] = []

    def _judge_one(it: Dict[str, Any]) -> Dict[str, Any]:
        sys_msg = (
            "Bạn là Giám khảo chấm thi môn Pháp luật Đại cương (ĐH Bách Khoa Đà Nẵng). "
            "Chấm câu trả lời theo thang 0-10 dựa trên: (1) Đúng kết luận & đúng luật VN, "
            "(2) Đủ căn cứ pháp lý (không bịa điều luật), (3) Đúng cấu trúc barem, (4) Đúng số học thừa kế/tuổi TNHS. "
            'Trả về DUY NHẤT JSON: {"score_10": float, "conclusion_correct": bool, "sufficient_evidence": bool, "fabricated_count": int, "notes": str}.'
        )
        user_msg = (
            f"Dạng bài: {it['mode']}\nCâu hỏi: {it['question']}\n"
            f"Số lỗi trích dẫn tự động: {len(it['unverified_citations'])}\n"
            f"Neo bộ giải: {json.dumps(it.get('symbolic_anchor'), ensure_ascii=False) if it.get('symbolic_anchor') else 'Không'}\n\n"
            f"Bài làm:\n{it['answer']}"
        )
        res = call_9router(
            [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
            models=JUDGE_MODELS,
            temperature=0.0,
            max_tokens=400,
        )
        raw = res["content"].strip()
        s, e = raw.find("{"), raw.rfind("}")
        obj = json.loads(raw[s : e + 1])
        return {**it, "judge": obj}

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(_judge_one, it): it["id"] for it in items}
        for fut in as_completed(futs):
            try:
                graded.append(fut.result())
            except Exception as exc:
                graded.append({"id": futs[fut], "judge_error": str(exc)})

    graded.sort(key=lambda x: x.get("index", 999))
    valid = [g for g in graded if "judge" in g]
    n = len(valid) or 1
    mean_score = round(sum(float(g["judge"]["score_10"]) for g in valid) / n, 2)
    pass_8 = sum(1 for g in valid if float(g["judge"]["score_10"]) >= 8.0)
    conc_ok = sum(1 for g in valid if g["judge"].get("conclusion_correct"))
    ev_ok = sum(1 for g in valid if g["judge"].get("sufficient_evidence"))
    fab_total = sum(int(g["judge"].get("fabricated_count", 0)) for g in valid)
    unv_total = sum(len(g.get("unverified_citations", [])) for g in items)
    summary = {
        "tag": tag,
        "total": len(items),
        "judged": len(valid),
        "mean_score_10": mean_score,
        "pass_ge_8_count": pass_8,
        "pass_ge_8_pct": round(100.0 * pass_8 / n, 1),
        "conclusion_correct_pct": round(100.0 * conc_ok / n, 1),
        "sufficient_evidence_pct": round(100.0 * ev_ok / n, 1),
        "fabricated_judge_total": fab_total,
        "unverified_guardrail_total": unv_total,
        "abstain_count": sum(1 for x in items if x.get("abstained")),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / f"graded_{tag}.json").write_text(
        json.dumps({"summary": summary, "items": graded}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return summary


@app.local_entrypoint()
def main(model_path: str = "/vol/checkpoints/dpo_m4_awq", tag: str = "dpo_m4_qa50", grade: bool = True):
    questions = [l.strip() for l in QA50_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    results = run_qa50_remote.remote(questions, model_path, tag)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    raw_path = OUT_DIR / f"{tag}.json"
    raw_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved raw QA-50 outputs to {raw_path}")
    if grade and os.getenv("VLA_JUDGE_ROUTER_TOKEN"):
        summary = _grade_qa50_locally(results, tag)
        print("QA-50 GRADED SUMMARY:", json.dumps(summary, ensure_ascii=False, indent=2))
