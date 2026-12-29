"""Modal L4 Retrieval-Only Evaluator for Phase 10B (150 queries -> eval/runs/phase10_m51/retrieval_eval_150.json)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import modal

_FILE = Path(__file__).resolve()
ROOT = _FILE.parents[2] if len(_FILE.parents) > 2 else _FILE.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

APP_NAME = "vietlaw-phase10b-retrieval-eval"
VOL_NAME = "vietlaw-v32-vol"

RETRIEVAL_PATH = Path(r"C:\Users\kien1\Downloads\retrieval_test_dataset.json")
OUT_PATH = ROOT / "VietLawAssist_Cloud_V2" / "eval" / "runs" / "phase10_m51" / "retrieval_eval_150.json"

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
        "transformers==4.47.1",
        "torch>=2.3.0",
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


def _build_id_map(conn) -> Dict[str, str]:
    id_map: Dict[str, str] = {"TTATGT2024_D57": "TTATGTDB2024_D57"}
    for (cid,) in conn.execute("SELECT chunk_id FROM textbook_chunks"):
        if cid.startswith("TB_CH"):
            parts = cid.split("_", 2)
            if len(parts) == 3:
                id_map[f"TB:{parts[2]}"] = cid
    return id_map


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
    id_map = _build_id_map(store._conn)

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
        "id_map": id_map,
        "configs": {},
    }

    for cfg_name, rag in configs.items():
        rows: List[Dict[str, Any]] = []
        for item in retrieval_items:
            q = item["query"]
            raw_expected = list(item.get("expected_doc_ids") or [])
            norm_expected = [id_map.get(d, d) for d in raw_expected]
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
            "TIER1_CLEAN": _compute_retrieval_summary([r for r in rows if r["tier"] != "TIER2_KB_GAP"]),
            "TIER1_CLEAN_IN_DB": _compute_retrieval_summary([r for r in rows if r["tier"] == "TIER1_CLEAN_IN_DB"]),
            "TIER1_CLEAN_OOS": _compute_retrieval_summary([r for r in rows if r["tier"] == "TIER1_CLEAN_OOS"]),
            "TIER2_KB_GAP": _compute_retrieval_summary([r for r in rows if r["tier"] == "TIER2_KB_GAP"]),
            "ALL_150": _compute_retrieval_summary(rows),
        }
        by_category = {
            cat: _compute_retrieval_summary([r for r in rows if r["category"] == cat])
            for cat in sorted({str(r["category"]) for r in rows})
        }
        output["configs"][cfg_name] = {
            "tiers": tiers,
            "by_category": by_category,
            "rows": rows,
        }
    return output


@app.local_entrypoint()
def main() -> None:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    items = json.loads(RETRIEVAL_PATH.read_text(encoding="utf-8"))
    res = run_retrieval_eval_remote.remote(items)
    OUT_PATH.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    hr = res["configs"]["hybrid_rerank"]
    print(json.dumps({
        "ALL_150": hr["tiers"]["ALL_150"],
        "by_category": {k: v.get("recall_at_5") for k, v in hr["by_category"].items()},
    }, indent=2, ensure_ascii=False))
