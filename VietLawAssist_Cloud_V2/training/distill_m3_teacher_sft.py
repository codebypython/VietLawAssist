"""Mốc 3 Grounded Teacher Distillation + Rejection Sampling via 9router ($0 Modal GPU).

Produces zero-leakage, barem-verified training data aligned 100% with the Mốc 2
Model-First prompt format (RAG + Symbolic Anchor / ConditionalGuidance):
  - VietLawAssist_Cloud_V2/training/artifacts_m3/sft_m3_train.jsonl
  - VietLawAssist_Cloud_V2/training/artifacts_m3/sft_m3_val.jsonl
  - VietLawAssist_Cloud_V2/training/artifacts_m3/dpo_prompts_m3.jsonl
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import random
import re
import sys
import threading
from typing import Any, Dict, List, Optional, Set

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from VietLawAssist_Cloud_V2.backend.guided_repair import (
    extract_tf_verdict,
    inspect_answer_defects,
)
from VietLawAssist_Cloud_V2.backend.prompts import build_messages, detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import run_hybrid_symbolic_analysis
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.eval.router_judge import TEACHER_MODELS, call_9router
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

CONTRACTS_DIR = ROOT / "VietLawAssist_Cloud_V2" / "contracts"
DB_PATH = ROOT / "VietLawAssist_Cloud_V2" / "runtime_data" / "vietlaw_v2.db"
V32_DIR = ROOT / "VietLawAssist_Cloud_V2" / "training" / "artifacts_v32"
OUT_DIR = ROOT / "VietLawAssist_Cloud_V2" / "training" / "artifacts_m3"

_LOCK = threading.Lock()

TRAIN_QUOTAS: Dict[str, int] = {
    "CIVIL_INHERIT": 90,
    "CRIMINAL_AGE": 80,
    "VPPL_ELEMENTS": 80,
    "QHPL_STRUCTURE": 80,
    "QPPL_STRUCTURE": 60,
    "TRUE_FALSE": 80,
    "GENERAL_THEORY": 30,
    "FREE_CHAT": 20,
}
VAL_QUOTAS: Dict[str, int] = {
    "CIVIL_INHERIT": 10,
    "CRIMINAL_AGE": 8,
    "VPPL_ELEMENTS": 8,
    "QHPL_STRUCTURE": 8,
    "QPPL_STRUCTURE": 8,
    "TRUE_FALSE": 10,
    "GENERAL_THEORY": 4,
    "FREE_CHAT": 4,
}
DPO_QUOTAS: Dict[str, int] = {
    "CIVIL_INHERIT": 22,
    "CRIMINAL_AGE": 18,
    "VPPL_ELEMENTS": 18,
    "QHPL_STRUCTURE": 18,
    "QPPL_STRUCTURE": 15,
    "TRUE_FALSE": 20,
    "GENERAL_THEORY": 6,
    "FREE_CHAT": 3,
}

# Synthetic incomplete-fact templates to ensure strong conditional branching (TH1/TH2) without hallucination
_CONDITIONAL_SEED_PROMPTS: List[Dict[str, str]] = [
    {
        "id": "SYN_COND_INH_01",
        "mode": "CIVIL_INHERIT",
        "question": "Ông Nam có tài sản riêng 1,5 tỷ đồng, lập di chúc hợp pháp để lại toàn bộ cho người bạn là ông Bình. Hãy chia di sản thừa kế của ông Nam.",
    },
    {
        "id": "SYN_COND_INH_02",
        "mode": "CIVIL_INHERIT",
        "question": "Bà Lan và ông Tuấn có tài sản chung 3 tỷ đồng. Bà Lan qua đời để lại di chúc hợp pháp cho cháu họ là anh Minh toàn bộ phần di sản của mình. Hãy chia di sản của bà Lan.",
    },
    {
        "id": "SYN_COND_INH_03",
        "mode": "CIVIL_INHERIT",
        "question": "Ông Vinh để lại tài sản riêng 2 tỷ đồng nhưng không rõ có lập di chúc hay không, hàng thừa kế thứ nhất được biết có vợ là bà Mai và một con gái thành niên là chị Hạnh. Hãy chia di sản của ông Vinh.",
    },
    {
        "id": "SYN_COND_AGE_01",
        "mode": "CRIMINAL_AGE",
        "question": "Hùng (15 tuổi 2 tháng) thực hiện hành vi cố ý gây thương tích theo Điều 134 BLHS 2015 nhưng chưa rõ tỷ lệ thương tật hay khoản áp dụng. Hỏi Hùng có phải chịu trách nhiệm hình sự không?",
    },
    {
        "id": "SYN_COND_AGE_02",
        "mode": "CRIMINAL_AGE",
        "question": "Long (14 tuổi 9 tháng) thực hiện hành vi trộm cắp tài sản theo Điều 173 BLHS 2015 nhưng đề bài không nêu giá trị tài sản hay khung hình phạt. Long có phải chịu trách nhiệm hình sự không?",
    },
]


def _load_eval_blocklist() -> Set[str]:
    blocked: Set[str] = set()
    for fname in ("blind_eval_40.json", "holdout_v2.json"):
        data = json.loads((CONTRACTS_DIR / fname).read_text(encoding="utf-8"))
        for item in data["items"]:
            blocked.add(normalize_for_search(item["question"]))
    return blocked


def _is_leaked(question: str, blocked: Set[str]) -> bool:
    norm = normalize_for_search(question)
    if norm in blocked:
        return True
    for b in blocked:
        if len(norm) > 40 and (norm in b or b in norm):
            return True
    return False


def _sample_pool(
    jsonl_path: Path,
    quotas: Dict[str, int],
    blocked: Set[str],
    used_norms: Set[str],
    *,
    seed: int,
    extra_items: Optional[List[Dict[str, str]]] = None,
) -> List[Dict[str, Any]]:
    by_mode: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    if extra_items:
        for ex in extra_items:
            norm = normalize_for_search(ex["question"])
            if norm not in used_norms and not _is_leaked(ex["question"], blocked):
                by_mode[ex["mode"]].append(ex)

    with jsonl_path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            msgs = row.get("messages") or []
            if len(msgs) < 2:
                continue
            q = (msgs[-2].get("content") or "").strip()
            if not q or len(q) > 2000:
                continue
            norm = normalize_for_search(q)
            if norm in used_norms or _is_leaked(q, blocked):
                continue
            mode = row.get("mode") or detect_archetype_mode(q, "AUTO").value
            by_mode[mode].append({
                "id": row.get("id") or f"M3_{len(by_mode[mode])}",
                "mode": mode,
                "question": q,
            })

    rng = random.Random(seed)
    selected: List[Dict[str, Any]] = []
    for mode, target_n in quotas.items():
        pool = by_mode.get(mode, [])
        # Keep deterministic extra_items first, shuffle the rest
        fixed = [x for x in pool if str(x.get("id", "")).startswith("SYN_")]
        rest = [x for x in pool if not str(x.get("id", "")).startswith("SYN_")]
        rng.shuffle(rest)
        picked = (fixed + rest)[:target_n]
        for p in picked:
            norm = normalize_for_search(p["question"])
            if norm not in used_norms:
                used_norms.add(norm)
                selected.append(p)
    return selected


def distill_split(
    items: List[Dict[str, Any]],
    out_path: Path,
    *,
    is_dpo_prompt_split: bool = False,
    max_workers: int = 6,
) -> Dict[str, Any]:
    """Build Model-First messages, call 9router Teacher, and apply Rejection Sampling."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    existing: Dict[str, Dict[str, Any]] = {}
    if out_path.exists():
        for line in out_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                existing[obj["id"]] = obj

    store = CorpusStore(DB_PATH)
    rag = RAGPipelineV2(store)
    prepared: List[Dict[str, Any]] = []
    for it in items:
        if it["id"] in existing:
            continue
        q = it["question"]
        resolved_mode = detect_archetype_mode(q, "AUTO")
        bundle = rag.retrieve(q, mode=resolved_mode, top_k=6)
        symbolic_anchor = None
        conditional_guidance = None
        if not bundle.abstain.should_abstain and resolved_mode in {ArchetypeMode.CIVIL_INHERIT, ArchetypeMode.CRIMINAL_AGE}:
            hyb = run_hybrid_symbolic_analysis(
                resolved_mode, q, db_path=DB_PATH, llm_client=None, allow_llm_extractor=False
            )
            if hyb["status"] == "VERIFIED":
                symbolic_anchor = hyb["v2_result"]
            elif hyb["status"] == "CONDITIONAL":
                conditional_guidance = hyb["conditional_guidance"]

        msgs = build_messages(
            query=q,
            mode=resolved_mode,
            evidence_bundle=bundle,
            symbolic_anchor=symbolic_anchor,
            conditional_guidance=conditional_guidance,
        )
        prepared.append({
            **it,
            "resolved_mode": resolved_mode.value,
            "messages": msgs,
            "symbolic_anchor": symbolic_anchor,
            "conditional_guidance": conditional_guidance,
            "abstained": bool(bundle.abstain.should_abstain),
        })

    print(f"[{out_path.name}] Total={len(items)}, cached={len(existing)}, todo={len(prepared)}")
    if not prepared:
        store.close()
        return {"written": len(existing), "rejected": 0}

    rejected_cnt = 0
    done_cnt = 0

    def _distill_one(prep: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if prep["abstained"]:
            answer = (
                "**[TỪ CHỐI TRẢ LỜI — NGOÀI PHẠM VI CĂN CỨ XÁC THỰC]**\n\n"
                "- Văn bản pháp luật được hỏi hiện chưa có trong kho dữ liệu pháp luật đại cương cục bộ. "
                "Hệ thống từ chối suy đoán để tránh bịa đặt điều luật."
            )
            teacher_model = "deterministic_abstain"
        else:
            teacher_msgs = list(prep["messages"])
            answer = ""
            teacher_model = ""
            for attempt in range(2):
                res = call_9router(teacher_msgs, models=TEACHER_MODELS, temperature=0.1, max_tokens=1300)
                cand = re.sub(r"<think>.*?</think>", "", res["content"], flags=re.DOTALL).strip()
                defects = inspect_answer_defects(
                    cand,
                    mode=prep["resolved_mode"],
                    store=store,
                    symbolic_anchor=prep["symbolic_anchor"],
                    abstained=False,
                )
                if not defects["unverified_citations"] and not defects["barem_issues"]:
                    answer = cand
                    teacher_model = res["model"]
                    break
                if attempt == 0:
                    teacher_msgs = [
                        *teacher_msgs,
                        {"role": "assistant", "content": cand},
                        {
                            "role": "user",
                            "content": (
                                f"Lỗi kiểm định: {defects['repair_instruction']}. "
                                "Hãy viết lại câu trả lời chuẩn barem 10/10, chỉ trích dẫn điều luật có trong ngữ cảnh."
                            ),
                        },
                    ]
            if not answer:
                return None

        if is_dpo_prompt_split:
            return {
                "id": prep["id"],
                "mode": prep["resolved_mode"],
                "question": prep["question"],
                "prompt_messages": prep["messages"],
                "chosen": answer,
                "teacher_model": teacher_model,
                "symbolic_anchor": prep["symbolic_anchor"],
                "abstained": prep["abstained"],
            }
        return {
            "id": prep["id"],
            "mode": prep["resolved_mode"],
            "teacher_model": teacher_model,
            "messages": [*prep["messages"], {"role": "assistant", "content": answer}],
        }

    def _flush() -> None:
        ordered = [existing[it["id"]] for it in items if it["id"] in existing]
        with out_path.open("w", encoding="utf-8") as f:
            for obj in ordered:
                f.write(json.dumps(obj, ensure_ascii=False) + "\n")

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(_distill_one, p): p["id"] for p in prepared}
        for fut in as_completed(futures):
            try:
                out_obj = fut.result()
            except Exception as exc:
                print(f"[{out_path.name}] Warning item {futures[fut]} failed: {exc}", flush=True)
                out_obj = None
            with _LOCK:
                done_cnt += 1
                if out_obj is None:
                    rejected_cnt += 1
                else:
                    existing[out_obj["id"]] = out_obj
                if done_cnt % 10 == 0 or done_cnt == len(prepared):
                    _flush()
                    print(f"[{out_path.name}] Progress {done_cnt}/{len(prepared)} (kept={len(existing)}, rejected={rejected_cnt})", flush=True)

    _flush()
    store.close()
    return {"written": len(existing), "rejected": rejected_cnt}


def main() -> None:
    parser = argparse.ArgumentParser(description="Mốc 3 Teacher Distillation CLI")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    blocked = _load_eval_blocklist()
    used_norms: Set[str] = set()

    train_items = _sample_pool(
        V32_DIR / "train_sft_v2.jsonl",
        TRAIN_QUOTAS,
        blocked,
        used_norms,
        seed=42,
        extra_items=_CONDITIONAL_SEED_PROMPTS,
    )
    val_items = _sample_pool(V32_DIR / "val_sft_v2.jsonl", VAL_QUOTAS, blocked, used_norms, seed=43)
    dpo_items = _sample_pool(V32_DIR / "train_sft_v2.jsonl", DPO_QUOTAS, blocked, used_norms, seed=44)

    if args.limit:
        train_items = train_items[: args.limit]
        val_items = val_items[: max(2, args.limit // 5)]
        dpo_items = dpo_items[: max(2, args.limit // 3)]

    s1 = distill_split(train_items, OUT_DIR / "sft_m3_train.jsonl", max_workers=args.workers)
    s2 = distill_split(val_items, OUT_DIR / "sft_m3_val.jsonl", max_workers=args.workers)
    s3 = distill_split(dpo_items, OUT_DIR / "dpo_prompts_m3.jsonl", is_dpo_prompt_split=True, max_workers=args.workers)
    print(json.dumps({"train": s1, "val": s2, "dpo_prompts": s3}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
