"""Prepare 5 blinded judge shards (29 items each) comparing 14B_M51_E2E vs 14B_E2E (Phase 2.1)."""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
P10_DIR = ROOT / "VietLawAssist_Cloud_V2" / "eval" / "runs" / "phase10_m51"
P2_DIR = ROOT / "VietLawAssist_Cloud_V2" / "eval" / "runs" / "phase2_20261225"
LLM_TEST_PATH = Path(r"C:\Users\kien1\Downloads\llm_finetune_test.jsonl")

_INTENT_TO_RUBRIC = {
    "QPPL_STRUCT": "QPPL_STRUCTURE",
    "VPPL_4_ELEMENTS": "VPPL_ELEMENTS",
    "CIVIL_INHERIT": "CIVIL_INHERIT",
    "CRIMINAL_AGE": "CRIMINAL_AGE",
    "TRUE_FALSE": "TRUE_FALSE",
    "DEFINITION": "GENERAL_THEORY",
    "GENERAL_THEORY": "GENERAL_THEORY",
    "THEORY_EXAM": "GENERAL_THEORY",
    "COMPARISON": "GENERAL_THEORY",
    "EXPLAIN_LAW": "FREE_CHAT",
    "PRACTICAL_CONSULT": "FREE_CHAT",
    "CASE_ANALYSIS": "FREE_CHAT",
    "CIVIL_CONTRACT": "FREE_CHAT",
    "FAMILY_LAW": "FREE_CHAT",
    "OUT_OF_SCOPE": "FREE_CHAT",
}


def _clip(text: str, max_chars: int = 3200) -> str:
    t = (text or "").strip()
    if len(t) <= max_chars:
        return t
    return t[: max_chars - 30] + "\n...[truncated]..."


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ablation", action="store_true")
    args = parser.parse_args()

    gold_items = [
        json.loads(line)
        for line in LLM_TEST_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    cand_name = "14B_M5_PLUS_10AB" if args.ablation else "14B_M51_E2E"
    cand_file = P10_DIR / ("llm_m5_plus_10ab_145.json" if args.ablation else "llm_m51_14b_awq_145.json")
    shards_dir = P10_DIR / ("judge_shards_ablation" if args.ablation else "judge_shards")
    key_file = P10_DIR / ("blind_key_ablation.json" if args.ablation else "blind_key.json")

    f_cand = json.loads(cand_file.read_text(encoding="utf-8"))
    f_m5 = json.loads((P2_DIR / "llm_m5_14b_awq_145.json").read_text(encoding="utf-8"))

    by_run = {
        cand_name: {r["sample_id"]: r for r in f_cand["e2e_system"]},
        "14B_E2E": {r["sample_id"]: r for r in f_m5["e2e_system"]},
    }

    rng = random.Random(20261229 if not args.ablation else 20261230)
    blind_key: Dict[str, Dict[str, str]] = {}
    packed_items: List[Dict[str, Any]] = []
    run_names = [cand_name, "14B_E2E"]
    sys_labels = ["SYS_A", "SYS_B"]

    for g in gold_items:
        sid = g["sample_id"]
        perm = list(run_names)
        rng.shuffle(perm)
        blind_key[sid] = {lbl: rn for lbl, rn in zip(sys_labels, perm)}

        instr = (g.get("instruction") or "").strip()
        inp = (g.get("input") or "").strip()
        q = f"{instr}\n\n{inp}" if (inp and inp not in instr) else instr

        candidates: Dict[str, Dict[str, Any]] = {}
        for lbl, rn in zip(sys_labels, perm):
            row = by_run[rn][sid]
            candidates[lbl] = {
                "answer": _clip(row.get("answer") or "", 3200),
                "auto_unverified_citations": row.get("unverified_citations") or [],
                "abstained": bool(row.get("abstained", False)),
                "symbolic_status": row.get("symbolic_status"),
            }

        packed_items.append({
            "sample_id": sid,
            "cohort": "train_aug_56" if g.get("corpus_role") == "train_aug" else "clean_core_89",
            "intent_code": g.get("intent_code"),
            "task_type": g.get("task_type"),
            "rubric_mode": _INTENT_TO_RUBRIC.get(g.get("intent_code", ""), "FREE_CHAT"),
            "expect_abstain": (g.get("intent_code") == "OUT_OF_SCOPE") or (g.get("corpus_role") == "qlora_anti_hallucination"),
            "question": _clip(q, 1800),
            "gold_output": _clip(g.get("output") or "", 2800),
            "candidates": candidates,
        })

    shards_dir.mkdir(parents=True, exist_ok=True)
    key_file.write_text(json.dumps(blind_key, ensure_ascii=False, indent=2), encoding="utf-8")

    num_shards = 5
    shard_size = (len(packed_items) + num_shards - 1) // num_shards
    for i in range(num_shards):
        chunk = packed_items[i * shard_size : (i + 1) * shard_size]
        p = shards_dir / f"input_shard_{i+1:02d}.json"
        p.write_text(json.dumps({"shard": i + 1, "items": chunk}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Prepared {num_shards} shards in {shards_dir} for {len(packed_items)} items.")


if __name__ == "__main__":
    main()
