"""Modal L4 Full-System Baseline Evaluator for VietLawAssist Cloud V2.

Architecture (VRAM-isolated & parallel):
  1. Retrieval Eval (150 queries: FTS-only vs Hybrid+Reranker) -> retrieval_eval_150.json
  2. Precompute Hybrid+Reranker RAG for 145 LLM items -> rag_precomputed_145.json
  3. 4 Parallel Pure-vLLM GPU Workers (no BGE-M3/Reranker co-resident):
     - 14B E2E (m5_14b_awq)
     - 14B Oracle (m5_14b_awq)
     - 7B E2E (m4_v2_awq)
     - 7B Oracle (m4_v2_awq)

Usage:
  .venv\\Scripts\\modal.exe --profile kien1152005 run VietLawAssist_Cloud_V2/eval/eval_baseline_modal.py
"""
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

APP_NAME = "vietlaw-baseline-eval-20261225"
VOL_NAME = "vietlaw-v32-vol"

RETRIEVAL_PATH = Path(r"C:\Users\kien1\Downloads\retrieval_test_dataset.json")
LLM_TEST_PATH = Path(r"C:\Users\kien1\Downloads\llm_finetune_test.jsonl")
OUT_DIR = ROOT / "VietLawAssist_Cloud_V2" / "eval" / "runs" / "baseline_20261225"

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


def _build_tb_map(conn) -> Dict[str, str]:
    tb_map: Dict[str, str] = {}
    for (cid,) in conn.execute("SELECT chunk_id FROM textbook_chunks"):
        if cid.startswith("TB_CH"):
            parts = cid.split("_", 2)
            if len(parts) == 3:
                tb_map[f"TB:{parts[2]}"] = cid
    return tb_map


def _compute_retrieval_summary(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {"count": 0}
    n = len(rows)
    non_oos = [r for r in rows if not r["expect_abstain"]]
    oos = [r for r in rows if r["expect_abstain"]]

    def _mean(vals: List[float]) -> Optional[float]:
        return round(sum(vals) / len(vals), 4) if vals else None

    tp = sum(1 for r in oos if r["abstained"])
    fn = sum(1 for r in oos if not r["abstained"])
    fp = sum(1 for r in non_oos if r["abstained"])
    tn = sum(1 for r in non_oos if not r["abstained"])
    prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0

    latencies = sorted(float(r["latency_ms"]) for r in rows)
    p95_idx = min(len(latencies) - 1, int(0.95 * len(latencies)))
    in_db_recalls = [r["in_db_recall_at_5"] for r in non_oos if r.get("in_db_recall_at_5") is not None]
    return {
        "count": n,
        "non_oos_count": len(non_oos),
        "oos_count": len(oos),
        "recall_at_5": _mean([r["recall_at_5"] for r in non_oos]),
        "recall_at_10": _mean([r["recall_at_10"] for r in non_oos]),
        "in_db_recall_at_5": _mean(in_db_recalls),
        "hit_at_5": _mean([1.0 if r["hit_at_5"] else 0.0 for r in non_oos]),
        "mrr_at_5": _mean([r["rr_at_5"] for r in non_oos]),
        "mrr_at_10": _mean([r["rr_at_10"] for r in non_oos]),
        "true_abstain": tp,
        "false_abstain": fp,
        "missed_abstain": fn,
        "true_negative": tn,
        "abstain_precision": round(prec, 4),
        "abstain_recall": round(rec, 4),
        "abstain_f1": round(f1, 4),
        "latency_ms_mean": round(sum(latencies) / len(latencies), 2),
        "latency_ms_p95": round(latencies[p95_idx], 2),
    }


@app.function(
    image=eval_image,
    gpu=["L4", "A10G"],
    timeout=900,
    volumes={"/vol": vol},
)
def run_retrieval_eval_remote(retrieval_items: List[Dict[str, Any]]) -> Dict[str, Any]:
    sys.path.insert(0, "/app")
    from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
    from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder, DenseIndex
    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
    from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
    from VietLawAssist_Cloud_V2.rag.reranker import BgeRerankerV2M3

    db_path = Path("/app/VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db")
    idx_dir = Path("/app/VietLawAssist_Cloud_V2/runtime_data/indices")
    store = CorpusStore(db_path)

    art_ids = {r[0] for r in store._conn.execute("SELECT id FROM articles")}
    tb_ids = {r[0] for r in store._conn.execute("SELECT chunk_id FROM textbook_chunks")}
    db_doc_ids = art_ids | tb_ids
    tb_map = _build_tb_map(store._conn)

    dense_idx = DenseIndex.load(idx_dir, store.corpus_sha256)
    encoder = BgeM3Encoder()
    reranker = BgeRerankerV2M3()

    configs = {
        "fts_only": RAGPipelineV2(store),
        "hybrid_rerank": RAGPipelineV2(store, dense_index=dense_idx, encoder=encoder, reranker=reranker),
    }

    output: Dict[str, Any] = {
        "corpus_sha256": store.corpus_sha256,
        "db_article_count": len(art_ids),
        "db_textbook_count": len(tb_ids),
        "tb_map": tb_map,
        "configs": {},
    }

    for cfg_name, rag in configs.items():
        rows: List[Dict[str, Any]] = []
        for item in retrieval_items:
            q = item["query"]
            raw_expected = list(item.get("expected_doc_ids") or [])
            norm_expected = [tb_map.get(d, d) for d in raw_expected]
            expect_abstain = item.get("category") == "OUT_OF_KB_NEGATIVE" or item.get("expected_intent") == "OUT_OF_SCOPE"
            missing_docs = [d for d in norm_expected if d not in db_doc_ids]

            if expect_abstain:
                tier = "TIER1_CLEAN_OOS"
            elif not missing_docs:
                tier = "TIER1_CLEAN_IN_DB"
            else:
                tier = "TIER2_KB_GAP"

            mode = detect_archetype_mode(q, "AUTO")
            b6 = rag.retrieve(q, mode=mode, top_k=6)
            b10 = rag.retrieve(q, mode=mode, top_k=10)
            ids5 = [d.doc_id for d in b6.evidence[:5]]
            ids10 = [d.doc_id for d in b10.evidence[:10]]
            gold_set = set(norm_expected)
            in_db_gold = gold_set & db_doc_ids

            if gold_set and not expect_abstain:
                ranks5 = [r for r, did in enumerate(ids5, start=1) if did in gold_set]
                ranks10 = [r for r, did in enumerate(ids10, start=1) if did in gold_set]
                rec5 = len(set(ids5) & gold_set) / len(gold_set)
                rec10 = len(set(ids10) & gold_set) / len(gold_set)
                in_db_rec5 = (len(set(ids5) & in_db_gold) / len(in_db_gold)) if in_db_gold else None
                hit5 = len(ranks5) > 0
                rr5 = (1.0 / ranks5[0]) if ranks5 else 0.0
                rr10 = (1.0 / ranks10[0]) if ranks10 else 0.0
            else:
                rec5 = rec10 = rr5 = rr10 = 0.0
                in_db_rec5 = None
                hit5 = False

            lat_raw = b6.telemetry.get("latency_ms", {})
            lat_total = float(lat_raw.get("total", 0.0)) if isinstance(lat_raw, dict) else float(lat_raw or 0.0)
            rows.append({
                "query_id": item["query_id"],
                "query": q,
                "category": item.get("category"),
                "difficulty": item.get("difficulty"),
                "expected_intent": item.get("expected_intent"),
                "resolved_mode": mode.value,
                "tier": tier,
                "expect_abstain": expect_abstain,
                "raw_expected_doc_ids": raw_expected,
                "norm_expected_doc_ids": norm_expected,
                "missing_doc_ids": missing_docs,
                "retrieved_top5": ids5,
                "retrieved_top10": ids10,
                "abstained": bool(b6.abstain.should_abstain),
                "abstain_reason": b6.abstain.reason.value,
                "recall_at_5": round(rec5, 4),
                "recall_at_10": round(rec10, 4),
                "in_db_recall_at_5": round(in_db_rec5, 4) if in_db_rec5 is not None else None,
                "hit_at_5": hit5,
                "rr_at_5": round(rr5, 4),
                "rr_at_10": round(rr10, 4),
                "latency_ms": lat_total,
            })

        tiers = {
            "TIER1_CLEAN_101": _compute_retrieval_summary([r for r in rows if r["tier"] != "TIER2_KB_GAP"]),
            "TIER1_CLEAN_IN_DB_86": _compute_retrieval_summary([r for r in rows if r["tier"] == "TIER1_CLEAN_IN_DB"]),
            "TIER1_CLEAN_OOS_15": _compute_retrieval_summary([r for r in rows if r["tier"] == "TIER1_CLEAN_OOS"]),
            "TIER2_KB_GAP_49": _compute_retrieval_summary([r for r in rows if r["tier"] == "TIER2_KB_GAP"]),
            "ALL_150": _compute_retrieval_summary(rows),
        }
        by_cat = {
            cat: _compute_retrieval_summary([r for r in rows if r["category"] == cat])
            for cat in sorted({str(r["category"]) for r in rows})
        }
        output["configs"][cfg_name] = {"tiers": tiers, "by_category": by_cat, "rows": rows}

    store.close()
    return output


@app.function(
    image=eval_image,
    gpu=["L4", "A10G"],
    timeout=600,
    volumes={"/vol": vol},
)
def precompute_rag_llm_remote(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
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

    prepared: List[Dict[str, Any]] = []
    t0 = time.time()
    for idx, item in enumerate(items, start=1):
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
        prepared.append({
            "sample_id": item["sample_id"],
            "solving_q": solving_q,
            "retrieval_q": retrieval_q,
            "history": history,
            "mode": mode.value,
            "bundle": bundle.model_dump(mode="json"),
        })
        if idx % 30 == 0:
            print(f"[RAG PRECOMPUTE] {idx}/{len(items)} elapsed={round(time.time()-t0, 1)}s", flush=True)
    store.close()
    print(f"[RAG PRECOMPUTE] Done {len(items)} items in {round(time.time()-t0, 1)}s", flush=True)
    return prepared


def _start_vllm_server(model_path: str, tag: str) -> subprocess.Popen:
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
        "--max-num-seqs", "16",
        "--gpu-memory-utilization", "0.85",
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
    timeout=2400,
    volumes={"/vol": vol},
)
def run_llm_e2e_only_remote(
    precomputed: List[Dict[str, Any]],
    items: List[Dict[str, Any]],
    model_path: str,
    tag: str,
) -> List[Dict[str, Any]]:
    sys.path.insert(0, "/app")
    from VietLawAssist_Cloud_V2.backend.guided_repair import (
        build_self_repair_messages,
        inspect_answer_defects,
        sanitize_unverified_citations,
    )
    from VietLawAssist_Cloud_V2.backend.prompts import build_messages
    from VietLawAssist_Cloud_V2.backend.symbolic_bridge import run_hybrid_symbolic_analysis
    from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
    from VietLawAssist_Cloud_V2.rag.pipeline import EvidenceBundle

    db_path = Path("/app/VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db")
    store = CorpusStore(db_path)
    store_lock = threading.Lock()
    item_by_id = {it["sample_id"]: it for it in items}

    proc = _start_vllm_server(model_path, tag)
    client = _SyncVllmClient(tag)

    try:
        def _run_one(prep: Dict[str, Any]) -> Dict[str, Any]:
            t0 = time.time()
            sid = prep["sample_id"]
            item = item_by_id[sid]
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
                        )
                    if len(rep_def["unverified_citations"]) <= len(defects["unverified_citations"]):
                        final_ans = rep
                        defects = rep_def
                        repaired = True
                if defects["unverified_citations"]:
                    with store_lock:
                        sanitized, _ = sanitize_unverified_citations(final_ans, store)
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
                            )

            return {
                "sample_id": sid,
                "corpus_role": item.get("corpus_role"),
                "intent_code": item.get("intent_code"),
                "task_type": item.get("task_type"),
                "taxonomy_group": item.get("taxonomy_group"),
                "is_multiturn": len(item.get("messages") or []) >= 5,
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
                "answer": final_ans,
                "latency_sec": round(time.time() - t0, 2),
            }

        results: List[Dict[str, Any]] = []
        t_start = time.time()
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(_run_one, p) for p in precomputed]
            for cnt, fut in enumerate(as_completed(futs), start=1):
                results.append(fut.result())
                if cnt % 25 == 0 or cnt == len(precomputed):
                    print(f"[{tag} E2E] {cnt}/{len(precomputed)} elapsed={round(time.time()-t_start, 1)}s", flush=True)

        idx_order = {it["sample_id"]: i for i, it in enumerate(items)}
        results.sort(key=lambda r: idx_order.get(r["sample_id"], 9999))
        store.close()
        return results
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


@app.function(
    image=eval_image,
    gpu=["L4", "A10G"],
    timeout=2400,
    volumes={"/vol": vol},
)
def run_llm_oracle_only_remote(
    items: List[Dict[str, Any]],
    model_path: str,
    tag: str,
) -> List[Dict[str, Any]]:
    sys.path.insert(0, "/app")
    from VietLawAssist_Cloud_V2.backend.guided_repair import inspect_answer_defects
    from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
    from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

    db_path = Path("/app/VietLawAssist_Cloud_V2/runtime_data/vietlaw_v2.db")
    store = CorpusStore(db_path)
    store_lock = threading.Lock()
    proc = _start_vllm_server(model_path, tag)
    client = _SyncVllmClient(tag)

    try:
        def _run_one(item: Dict[str, Any]) -> Dict[str, Any]:
            t0 = time.time()
            oracle_msgs = list(item["messages"][:-1])
            raw_ans = _strip_think(client.chat_sync(oracle_msgs, temperature=0.05, max_tokens=1400))
            mode = detect_archetype_mode((item.get("instruction") or "").strip(), "AUTO")
            with store_lock:
                defects = inspect_answer_defects(
                    raw_ans,
                    mode=mode.value,
                    store=store,
                    symbolic_anchor=None,
                    abstained=False,
                    allowed_doc_ids=[],
                )
            return {
                "sample_id": item["sample_id"],
                "corpus_role": item.get("corpus_role"),
                "intent_code": item.get("intent_code"),
                "task_type": item.get("task_type"),
                "taxonomy_group": item.get("taxonomy_group"),
                "is_multiturn": len(item.get("messages") or []) >= 5,
                "mode": mode.value,
                "unverified_citations": defects["unverified_citations"],
                "barem_issues": defects["barem_issues"],
                "answer": raw_ans,
                "latency_sec": round(time.time() - t0, 2),
            }

        results: List[Dict[str, Any]] = []
        t_start = time.time()
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(_run_one, it) for it in items]
            for cnt, fut in enumerate(as_completed(futs), start=1):
                results.append(fut.result())
                if cnt % 25 == 0 or cnt == len(items):
                    print(f"[{tag} ORACLE] {cnt}/{len(items)} elapsed={round(time.time()-t_start, 1)}s", flush=True)

        idx_order = {it["sample_id"]: i for i, it in enumerate(items)}
        results.sort(key=lambda r: idx_order.get(r["sample_id"], 9999))
        store.close()
        return results
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


@app.local_entrypoint()
def main():
    retrieval_items = json.loads(RETRIEVAL_PATH.read_text(encoding="utf-8"))
    llm_items = [
        json.loads(line)
        for line in LLM_TEST_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    print(f"Loaded {len(retrieval_items)} retrieval items, {len(llm_items)} LLM items.")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    ret_path = OUT_DIR / "retrieval_eval_150.json"
    pre_path = OUT_DIR / "rag_precomputed_145.json"

    f_ret = None if ret_path.exists() else run_retrieval_eval_remote.spawn(retrieval_items)
    if pre_path.exists():
        precomputed = json.loads(pre_path.read_text(encoding="utf-8"))
        print(f"Loaded cached {pre_path.name}")
    else:
        precomputed = precompute_rag_llm_remote.remote(llm_items)
        pre_path.write_text(json.dumps(precomputed, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Saved {pre_path.name}", flush=True)

    if f_ret is not None:
        ret_res = f_ret.get()
        ret_path.write_text(json.dumps(ret_res, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Saved {ret_path.name}", flush=True)

    f_14b_e2e = run_llm_e2e_only_remote.spawn(precomputed, llm_items, "/vol/checkpoints/m5_14b_awq", "m5_14b_awq")
    f_14b_ora = run_llm_oracle_only_remote.spawn(llm_items, "/vol/checkpoints/m5_14b_awq", "m5_14b_awq")
    f_7b_e2e = run_llm_e2e_only_remote.spawn(precomputed, llm_items, "/vol/checkpoints/m4_v2_awq", "m4_v2_awq")
    f_7b_ora = run_llm_oracle_only_remote.spawn(llm_items, "/vol/checkpoints/m4_v2_awq", "m4_v2_awq")

    e2e_14b = f_14b_e2e.get()
    ora_14b = f_14b_ora.get()
    (OUT_DIR / "llm_m5_14b_awq_145.json").write_text(
        json.dumps({"tag": "m5_14b_awq", "model_path": "/vol/checkpoints/m5_14b_awq", "e2e_system": e2e_14b, "oracle_context": ora_14b}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("Saved llm_m5_14b_awq_145.json", flush=True)

    e2e_7b = f_7b_e2e.get()
    ora_7b = f_7b_ora.get()
    (OUT_DIR / "llm_m4_v2_awq_145.json").write_text(
        json.dumps({"tag": "m4_v2_awq", "model_path": "/vol/checkpoints/m4_v2_awq", "e2e_system": e2e_7b, "oracle_context": ora_7b}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("Saved llm_m4_v2_awq_145.json", flush=True)
