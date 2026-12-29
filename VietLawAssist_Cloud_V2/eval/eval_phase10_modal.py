"""Modal L4 Phase 10C E2E Evaluator for M5.1 (145 LLM test + QA-50) -> eval/runs/phase10_m51/."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional

import modal

_FILE = Path(__file__).resolve()
ROOT = _FILE.parents[2] if len(_FILE.parents) > 2 else _FILE.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

APP_NAME = "vietlaw-phase10-m51-eval"
VOL_NAME = "vietlaw-v32-vol"

M51_AWQ_PATH = "/vol/checkpoints/m5_14b_dpo_awq"
LLM_TEST_PATH = Path(r"C:\Users\kien1\Downloads\llm_finetune_test.jsonl")
QA50_PATH = Path(r"D:\VietLawAssist_QA_50\Cau_hoi.txt")
OUT_DIR = ROOT / "VietLawAssist_Cloud_V2" / "eval" / "runs" / "phase10_m51"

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
    "training/artifacts_m5",
    "eval/runs",
    "eval/overnight_20261211",
    "runtime_data/sessions.db*",
    "runtime_data/p605-law-20261211",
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
        "numpy",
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

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")


def _strip_think(raw: str) -> str:
    text = (raw or "").strip()
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    if "<think>" in cleaned:
        before, _, after = cleaned.partition("<think>")
        cleaned = before.strip() if before.strip() else after.strip()
    return cleaned


def _extract_user_query_block(content: str) -> str:
    m = re.search(r"<user_query>\s*(.*?)\s*</user_query>", content or "", flags=re.DOTALL)
    if m:
        return m.group(1).strip()
    return re.sub(r"<context>.*?</context>", "", content or "", flags=re.DOTALL).strip()


def _start_vllm_server(model_path: str, tag: str, *, gpu_util: float = 0.85, max_num_seqs: int = 12) -> subprocess.Popen:
    import httpx

    cmd = [
        "python3", "-m", "vllm.entrypoints.openai.api_server",
        "--model", model_path,
        "--served-model-name", tag,
        "--host", "127.0.0.1",
        "--port", "8043",
        "--quantization", "awq_marlin",
        "--dtype", "half",
        "--max-model-len", "8192",
        "--max-num-seqs", str(max_num_seqs),
        "--gpu-memory-utilization", str(gpu_util),
        "--enable-prefix-caching",
        "--enforce-eager",
        "--disable-log-requests",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    deadline = time.time() + 240
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"vLLM exited with code {proc.returncode}")
        try:
            if httpx.get("http://127.0.0.1:8043/health", timeout=2.0).status_code == 200:
                return proc
        except Exception:
            pass
        time.sleep(1.5)
    proc.terminate()
    raise RuntimeError("vLLM startup timeout")


class _SyncVllmClient:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def chat_sync(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.05,
        max_tokens: int = 1400,
    ) -> str:
        import httpx

        for attempt, cur_max in enumerate((max_tokens, 900)):
            r = httpx.post(
                "http://127.0.0.1:8043/v1/chat/completions",
                json={
                    "model": self.tag,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": cur_max,
                    "frequency_penalty": 0.15,
                    "stream": False,
                },
                timeout=180.0,
            )
            if r.status_code < 400:
                return str((r.json()["choices"][0]["message"] or {}).get("content") or "")
            if attempt == 0 and r.status_code in {400, 500}:
                continue
            r.raise_for_status()
        return ""


@app.function(
    image=eval_image,
    gpu=["L4", "A10G"],
    timeout=1200,
    volumes={"/vol": vol},
)
def precompute_rag_for_145_and_qa50(items_145: List[Dict[str, Any]], qa50_questions: List[str]) -> Dict[str, Any]:
    sys.path.insert(0, "/app")
    from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
    from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder, DenseIndex
    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
    from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
    from VietLawAssist_Cloud_V2.rag.reranker import BgeRerankerV2M3

    db_path = Path("/app/VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db")
    idx_dir = Path("/app/VietLawAssist_Cloud_V2/runtime_data/indices")
    store = CorpusStore(db_path)
    dense_idx = DenseIndex.load(idx_dir, store.corpus_sha256)
    rag = RAGPipelineV2(store, dense_index=dense_idx, encoder=BgeM3Encoder(), reranker=BgeRerankerV2M3())

    prep_145: List[Dict[str, Any]] = []
    for item in items_145:
        msgs_raw = item.get("messages") or []
        if len(msgs_raw) >= 5:
            t1_q = _extract_user_query_block(msgs_raw[1]["content"])
            t1_a = msgs_raw[2]["content"]
            t2_q = _extract_user_query_block(msgs_raw[3]["content"]) or (item.get("instruction") or "").strip()
            history: Optional[List[Dict[str, str]]] = [
                {"role": "user", "content": t1_q},
                {"role": "assistant", "content": t1_a},
            ]
            solving_q = t2_q
            retrieval_q = f"{t1_q}\n{t2_q}"
        else:
            instr = (item.get("instruction") or "").strip()
            inp = (item.get("input") or "").strip()
            solving_q = f"{instr}\n\n{inp}" if (inp and inp not in instr) else instr
            retrieval_q = solving_q
            history = None
        mode = detect_archetype_mode(retrieval_q, "AUTO")
        bundle = rag.retrieve(retrieval_q, mode=mode, top_k=6)
        prep_145.append({
            "sample_id": item["sample_id"],
            "solving_q": solving_q,
            "history": history,
            "mode": mode.value,
            "bundle": bundle.model_dump(mode="json"),
        })

    prep_qa50: List[Dict[str, Any]] = []
    for idx, q in enumerate(qa50_questions, start=1):
        mode = detect_archetype_mode(q, "AUTO")
        bundle = rag.retrieve(q, mode=mode, top_k=6)
        prep_qa50.append({
            "qa_index": idx,
            "solving_q": q,
            "history": None,
            "mode": mode.value,
            "bundle": bundle.model_dump(mode="json"),
        })

    store.close()
    return {"prep_145": prep_145, "prep_qa50": prep_qa50}


@app.function(
    image=eval_image,
    gpu=["L4", "A10G"],
    timeout=2400,
    volumes={"/vol": vol},
)
def run_m51_e2e_remote(
    prep_145: List[Dict[str, Any]],
    items_145: List[Dict[str, Any]],
    prep_qa50: List[Dict[str, Any]],
    model_path: str = M51_AWQ_PATH,
    tag: str = "vietlaw-m51-14b",
) -> Dict[str, Any]:
    sys.path.insert(0, "/app")
    from VietLawAssist_Cloud_V2.backend.guided_repair import (
        build_self_repair_messages,
        inspect_answer_defects,
        sanitize_unverified_citations,
    )
    from VietLawAssist_Cloud_V2.backend.prompts import build_messages
    from VietLawAssist_Cloud_V2.backend.symbolic_bridge import run_hybrid_symbolic_analysis
    from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
    from VietLawAssist_Cloud_V2.rag.abstain_gate import AbstainReason
    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
    from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle

    db_path = Path("/app/VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db")
    store = CorpusStore(db_path)
    store_lock = threading.Lock()
    item_by_id = {it["sample_id"]: it for it in items_145}
    proc = _start_vllm_server(model_path, tag, gpu_util=0.85, max_num_seqs=12)
    client = _SyncVllmClient(tag)

    def _run_one(prep: Dict[str, Any]) -> Dict[str, Any]:
        t0 = time.time()
        mode = ArchetypeMode(prep["mode"])
        bundle = EvidenceBundle.model_validate(prep["bundle"])
        solving_q = prep["solving_q"]
        history = prep["history"]

        symbolic_anchor = None
        conditional_guidance = None
        symbolic_status = "NOT_APPLICABLE"
        if not bundle.abstain.should_abstain and mode in {ArchetypeMode.CIVIL_INHERIT, ArchetypeMode.CRIMINAL_AGE}:
            hyb = run_hybrid_symbolic_analysis(
                mode, solving_q, db_path=db_path, llm_client=client, allow_llm_extractor=True
            )
            symbolic_status = hyb["status"]
            if hyb["status"] == "VERIFIED":
                symbolic_anchor = hyb["v2_result"]
            elif hyb["status"] == "CONDITIONAL":
                conditional_guidance = hyb["conditional_guidance"]

        allowed_ids = [d.doc_id for d in bundle.evidence]
        is_user_doc = bundle.abstain.reason == AbstainReason.PASS_USER_PROVIDED_DOCUMENT
        user_doc_text = solving_q if is_user_doc else None

        if bundle.abstain.should_abstain:
            final_ans = bundle.abstain.message_vi
            repaired = False
            sanitized_applied = False
            defects = {"unverified_citations": [], "barem_issues": []}
        elif (
            mode == ArchetypeMode.CIVIL_INHERIT
            and isinstance(symbolic_anchor, dict)
            and symbolic_anchor.get("status") == "VERIFIED"
            and symbolic_anchor.get("rendered_5step_answer")
        ):
            final_ans = str(symbolic_anchor["rendered_5step_answer"])
            repaired = False
            sanitized_applied = False
            with store_lock:
                defects = inspect_answer_defects(
                    final_ans,
                    mode=mode.value,
                    store=store,
                    symbolic_anchor=symbolic_anchor,
                    abstained=False,
                    allowed_doc_ids=allowed_ids,
                    is_user_provided_doc=is_user_doc,
                    user_provided_text=user_doc_text,
                )
        else:
            msgs = build_messages(
                query=solving_q,
                mode=mode,
                evidence_bundle=bundle,
                symbolic_anchor=symbolic_anchor,
                history=history,
                conditional_guidance=conditional_guidance,
            )
            max_toks = 800 if mode == ArchetypeMode.TRUE_FALSE else 1400
            draft = _strip_think(client.chat_sync(msgs, temperature=0.05, max_tokens=max_toks))
            with store_lock:
                defects = inspect_answer_defects(
                    draft,
                    mode=mode.value,
                    store=store,
                    symbolic_anchor=symbolic_anchor,
                    abstained=False,
                    allowed_doc_ids=allowed_ids,
                    is_user_provided_doc=is_user_doc,
                    user_provided_text=user_doc_text,
                )
            final_ans = draft
            repaired = False
            sanitized_applied = False
            if defects["unverified_citations"] or defects["barem_issues"]:
                rep_msgs = build_self_repair_messages(
                    msgs, draft, defects, allowed_doc_ids=allowed_ids
                )
                rep = _strip_think(client.chat_sync(rep_msgs, temperature=0.0, max_tokens=max_toks))
                with store_lock:
                    rep_def = inspect_answer_defects(
                        rep,
                        mode=mode.value,
                        store=store,
                        symbolic_anchor=symbolic_anchor,
                        abstained=False,
                        allowed_doc_ids=allowed_ids,
                        is_user_provided_doc=is_user_doc,
                        user_provided_text=user_doc_text,
                    )
                if len(rep_def["unverified_citations"]) <= len(defects["unverified_citations"]) and len(rep) >= 80:
                    final_ans = rep
                    defects = rep_def
                    repaired = True
            if defects["unverified_citations"] or any("tiếng Trung" in b for b in defects["barem_issues"]):
                with store_lock:
                    sanitized, _ = sanitize_unverified_citations(
                        final_ans,
                        store,
                        allowed_doc_ids=allowed_ids,
                        user_provided_text=user_doc_text,
                    )
                    if sanitized and len(sanitized) >= 120:
                        final_ans = sanitized
                        sanitized_applied = True
                        defects = inspect_answer_defects(
                            final_ans,
                            mode=mode.value,
                            store=store,
                            symbolic_anchor=symbolic_anchor,
                            abstained=False,
                            allowed_doc_ids=allowed_ids,
                            is_user_provided_doc=is_user_doc,
                            user_provided_text=user_doc_text,
                        )

        cjk_chars = len(_CJK_RE.findall(final_ans))
        base = {
            "mode": mode.value,
            "abstained": bool(bundle.abstain.should_abstain),
            "abstain_reason": bundle.abstain.reason.value,
            "symbolic_status": symbolic_status,
            "symbolic_anchor": symbolic_anchor,
            "evidence_ids": allowed_ids,
            "repaired": repaired,
            "sanitized": sanitized_applied,
            "unverified_citations": defects["unverified_citations"],
            "barem_issues": defects["barem_issues"],
            "cjk_chars": cjk_chars,
            "answer": final_ans,
            "latency_sec": round(time.time() - t0, 2),
        }
        if "sample_id" in prep:
            sid = prep["sample_id"]
            item = item_by_id[sid]
            base.update({
                "sample_id": sid,
                "corpus_role": item.get("corpus_role"),
                "intent_code": item.get("intent_code"),
                "task_type": item.get("task_type"),
                "taxonomy_group": item.get("taxonomy_group"),
                "is_multiturn": len(item.get("messages") or []) >= 5,
            })
        else:
            base.update({"qa_index": prep["qa_index"], "question": solving_q})
        return base

    try:
        rows_145: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=10) as ex:
            futs = [ex.submit(_run_one, p) for p in prep_145]
            for fut in as_completed(futs):
                rows_145.append(fut.result())
        rows_145.sort(key=lambda r: r["sample_id"])

        rows_qa50: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(_run_one, p) for p in prep_qa50]
            for fut in as_completed(futs):
                rows_qa50.append(fut.result())
        rows_qa50.sort(key=lambda r: r["qa_index"])
        return {"rows_145": rows_145, "rows_qa50": rows_qa50}
    finally:
        store.close()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:
                proc.kill()


@app.local_entrypoint()
def main(ablation: bool = False) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    items_145 = [
        json.loads(line)
        for line in LLM_TEST_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    qa50_qs = [ln.strip() for ln in QA50_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]

    model_path = "/vol/checkpoints/m5_14b_awq" if ablation else M51_AWQ_PATH
    tag = "vietlaw-m5-14b" if ablation else "vietlaw-m51-14b"

    prep = precompute_rag_for_145_and_qa50.remote(items_145, qa50_qs)
    res = run_m51_e2e_remote.remote(prep["prep_145"], items_145, prep["prep_qa50"], model_path=model_path, tag=tag)

    rows_145 = res["rows_145"]
    rows_qa50 = res["rows_qa50"]

    out_145 = OUT_DIR / ("llm_m5_plus_10ab_145.json" if ablation else "llm_m51_14b_awq_145.json")
    out_145.write_text(json.dumps({"model": model_path, "e2e_system": rows_145}, ensure_ascii=False, indent=2), encoding="utf-8")

    out_qa50 = OUT_DIR / ("sft_m5_plus_10ab_qa50.json" if ablation else "sft_m51_14b_awq_qa50.json")
    out_qa50.write_text(json.dumps({"model": model_path, "results": rows_qa50}, ensure_ascii=False, indent=2), encoding="utf-8")

    summary = {
        "145_total": len(rows_145),
        "145_repaired": sum(1 for r in rows_145 if r["repaired"]),
        "145_repair_rate": round(sum(1 for r in rows_145 if r["repaired"]) / max(1, len(rows_145)), 4),
        "145_unverified_citations_rows": sum(1 for r in rows_145 if r["unverified_citations"]),
        "145_cjk_rows": sum(1 for r in rows_145 if r["cjk_chars"] > 0),
        "145_symbolic_verified": sum(1 for r in rows_145 if r["symbolic_status"] == "VERIFIED"),
        "145_symbolic_conditional": sum(1 for r in rows_145 if r["symbolic_status"] == "CONDITIONAL"),
        "qa50_total": len(rows_qa50),
        "qa50_repaired": sum(1 for r in rows_qa50 if r["repaired"]),
        "qa50_unverified_citations_rows": sum(1 for r in rows_qa50 if r["unverified_citations"]),
        "qa50_cjk_rows": sum(1 for r in rows_qa50 if r["cjk_chars"] > 0),
        "qa50_inherit_verified": sum(1 for r in rows_qa50 if r["mode"] == "CIVIL_INHERIT" and r["symbolic_status"] == "VERIFIED"),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
