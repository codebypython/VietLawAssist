"""Build ~400 diverse On-Policy DPO prompts from sft_m5_train.jsonl with 0% benchmark leakage audit."""
from __future__ import annotations

import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List

_FILE = Path(__file__).resolve()
ROOT = _FILE.parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search

SFT_TRAIN_PATH = ROOT / "VietLawAssist_Cloud_V2" / "training" / "artifacts_m5" / "sft_m5_train.jsonl"
OUT_PROMPTS_PATH = ROOT / "VietLawAssist_Cloud_V2" / "training" / "artifacts_m5" / "dpo_m51_prompts.jsonl"
AUDIT_OUT_PATH = ROOT / "VietLawAssist_Cloud_V2" / "eval" / "runs" / "phase10_m51" / "anti_leakage_audit.json"

LLM_TEST_PATH = Path(r"C:\Users\kien1\Downloads\llm_finetune_test.jsonl")
RETRIEVAL_TEST_PATH = Path(r"C:\Users\kien1\Downloads\retrieval_test_dataset.json")
QA50_PATH = Path(r"D:\VietLawAssist_QA_50\Cau_hoi.txt")

_TARGET_MODES = (
    "CRIMINAL_AGE",
    "VPPL_ELEMENTS",
    "TRUE_FALSE",
    "QHPL_STRUCTURE",
    "GENERAL_THEORY",
    "CIVIL_INHERIT",
    "QPPL_STRUCTURE",
    "FREE_CHAT",
)


def _extract_user_query(content: str) -> str:
    m = re.search(r"<user_query>\s*(.*?)\s*</user_query>", content or "", flags=re.DOTALL)
    if m:
        return m.group(1).strip()
    return re.sub(r"<context>.*?</context>", "", content or "", flags=re.DOTALL).strip()


def _norm(text: str) -> str:
    return " ".join(normalize_for_search(text or "").split())


def _load_test_benchmarks() -> Dict[str, List[str]]:
    llm_qs: List[str] = []
    for line in LLM_TEST_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        instr = (row.get("instruction") or "").strip()
        inp = (row.get("input") or "").strip()
        q = f"{instr}\n\n{inp}" if (inp and inp not in instr) else instr
        llm_qs.append(_norm(q))
        if inp:
            llm_qs.append(_norm(inp))
        if instr:
            llm_qs.append(_norm(instr))

    ret_items = json.loads(RETRIEVAL_TEST_PATH.read_text(encoding="utf-8"))
    ret_qs = [_norm(it["query"]) for it in ret_items if it.get("query")]

    qa50_qs = [_norm(ln) for ln in QA50_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]

    return {
        "llm_finetune_test_145": [x for x in dict.fromkeys(llm_qs) if len(x) >= 15],
        "retrieval_test_150": [x for x in dict.fromkeys(ret_qs) if len(x) >= 15],
        "qa_50": [x for x in dict.fromkeys(qa50_qs) if len(x) >= 15],
    }


def _has_leakage(norm_q: str, benchmarks: Dict[str, List[str]]) -> List[str]:
    hits: List[str] = []
    if len(norm_q) < 20:
        return hits
    for bname, b_list in benchmarks.items():
        for bq in b_list:
            if norm_q == bq:
                hits.append(f"{bname}:exact")
                break
            if len(norm_q) >= 40 and len(bq) >= 40 and (norm_q in bq or bq in norm_q):
                hits.append(f"{bname}:substring")
                break
    return hits


def main() -> None:
    benchmarks = _load_test_benchmarks()
    raw_rows = [
        json.loads(line)
        for line in SFT_TRAIN_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    by_mode: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    seen_norm: set[str] = set()
    dropped_leakage: List[Dict[str, Any]] = []

    for row in raw_rows:
        mode = str(row.get("mode") or "")
        if mode not in _TARGET_MODES:
            continue
        msgs = row.get("messages") or []
        if len(msgs) < 3:
            continue
        user_q = _extract_user_query(msgs[1].get("content", ""))
        chosen = str(msgs[-1].get("content") or "").strip()
        if len(user_q) < 15 or len(chosen) < 80:
            continue
        nq = _norm(user_q)
        if nq in seen_norm:
            continue
        leaks = _has_leakage(nq, benchmarks)
        if leaks:
            dropped_leakage.append({"id": row.get("id"), "reasons": leaks})
            continue
        seen_norm.add(nq)
        by_mode[mode].append({
            "id": row["id"],
            "mode": mode,
            "query": user_q,
            "prompt_messages": msgs[:-1],
            "chosen": chosen,
        })

    rng = random.Random(20261229)
    quotas = {
        "CRIMINAL_AGE": 80,
        "VPPL_ELEMENTS": 70,
        "TRUE_FALSE": 70,
        "QHPL_STRUCTURE": 60,
        "GENERAL_THEORY": 50,
        "CIVIL_INHERIT": 40,
        "QPPL_STRUCTURE": 20,
        "FREE_CHAT": 30,
    }
    selected: List[Dict[str, Any]] = []
    for mode, cap in quotas.items():
        pool = list(by_mode.get(mode, []))
        rng.shuffle(pool)
        selected.extend(pool[:cap])
    rng.shuffle(selected)

    # Final verification pass: 0% overlap with any benchmark
    final_overlap = 0
    for item in selected:
        if _has_leakage(_norm(item["query"]), benchmarks):
            final_overlap += 1
    assert final_overlap == 0, f"Anti-leakage check failed: {final_overlap} overlaps!"

    OUT_PROMPTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PROMPTS_PATH.open("w", encoding="utf-8") as f:
        for item in selected:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

    AUDIT_OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    audit_report = {
        "source_file": str(SFT_TRAIN_PATH),
        "total_selected": len(selected),
        "mode_distribution": dict(Counter(x["mode"] for x in selected)),
        "benchmarks_checked": {k: len(v) for k, v in benchmarks.items()},
        "dropped_candidates_due_to_overlap": len(dropped_leakage),
        "overlap_count": final_overlap,
        "status": "PASS_ZERO_LEAKAGE",
    }
    AUDIT_OUT_PATH.write_text(json.dumps(audit_report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(audit_report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
