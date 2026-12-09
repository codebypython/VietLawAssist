"""Measure served top-five retrieval against article and textbook IDs."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean

from VietLawAssist_Cloud_V2.backend.prompts import detect_archetype_mode
from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder, DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.rag.reranker import BgeRerankerV2M3


def summarize(rows: list[dict]) -> dict:
    scored = [row for row in rows if row["recall_at_5"] is not None]
    return {
        "count": len(rows),
        "recall_denominator": len(scored),
        "recall_at_5": mean(row["recall_at_5"] for row in scored) if scored else None,
        "mrr": mean(row["rr"] for row in scored) if scored else None,
        "true_abstain": sum(row["expect_abstain"] and row["abstain"] for row in rows),
        "false_abstain": sum(not row["expect_abstain"] and row["abstain"] for row in rows),
        "mode_match": sum(row["mode"] == row["resolved_mode"] for row in rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--index-dir", type=Path, help="Enable dense retrieval and reranking")
    parser.add_argument("--labeled-mode", action="store_true", help="Use expected modes to isolate retrieval from routing")
    args = parser.parse_args()
    with args.out.open("x", encoding="utf-8") as report, CorpusStore(args.db) as store:
        stack = {}
        if args.index_dir:
            stack = {
                "dense_index": DenseIndex.load(args.index_dir, store.corpus_sha256),
                "encoder": BgeM3Encoder(),
                "reranker": BgeRerankerV2M3(),
            }
        rag = RAGPipelineV2(store, **stack)
        case_bytes = args.cases.read_bytes()
        items = json.loads(case_bytes)["items"]
        rows = []
        for item in items:
            mode = detect_archetype_mode(item["question"], item["mode"] if args.labeled_mode else "AUTO")
            bundle = rag.retrieve(item["question"], mode=mode, top_k=5)
            ids = [doc.doc_id for doc in bundle.evidence]
            gold = set(item["expected_citations"])
            expect_abstain = item.get("expect_abstain", False)
            ranks = [rank for rank, doc_id in enumerate(ids, start=1) if doc_id in gold]
            rows.append({
                "id": item["id"],
                "mode": item["mode"],
                "resolved_mode": mode.value,
                "expected_citations": sorted(gold),
                "retrieved_ids": ids,
                "recall_at_5": len(ranks) / len(gold) if gold and not expect_abstain else None,
                "rr": 1 / ranks[0] if ranks else 0.0,
                "expect_abstain": expect_abstain,
                "abstain": bundle.abstain.should_abstain,
                "abstain_reason": bundle.abstain.reason.value,
                "latency_ms": bundle.telemetry["latency_ms"],
            })
        mode_metrics = {
            mode: summarize([row for row in rows if row["mode"] == mode])
            for mode in sorted({row["mode"] for row in rows})
        }
        output = {
            "corpus_sha256": store.corpus_sha256,
            "cases_sha256": sha256(case_bytes).hexdigest(),
            "pipeline_sha256": sha256(Path(__file__).parents[1].joinpath("rag/pipeline.py").read_bytes()).hexdigest(),
            "configuration": "hybrid_rerank" if stack else "fts_only",
            "routing": "labeled" if args.labeled_mode else "AUTO",
            "summary": summarize(rows),
            "by_mode": mode_metrics,
            "rows": rows,
        }
        json.dump(output, report, ensure_ascii=False, indent=2)
        report.write("\n")
        print(json.dumps({"summary": output["summary"], "by_mode": mode_metrics}, indent=2))


if __name__ == "__main__":
    main()
