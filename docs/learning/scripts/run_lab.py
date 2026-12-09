"""Unified interactive CLI lab runner for VietLawAssist Ultimate (Cloud V2)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

V2_ROOT = ROOT / "VietLawAssist_Cloud_V2"
DB_PATH = V2_ROOT / "runtime_data" / "vietlaw_v2.db"
M4_DIR = V2_ROOT / "eval" / "acceptance" / "m4_qwen7b"


def lab_1_trace() -> None:
    print("=== LAB 1: TRACE MOT CA CHIA THUA KE & SELF-REPAIR ===")
    outputs = [json.loads(l) for l in (M4_DIR / "blind40/outputs.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    for cid in ("BLIND_INH_03", "BLIND_QPPL_01", "BLIND_INH_01"):
        r = next(x for x in outputs if x["id"] == cid)
        print(f"- {cid} | mode={r['detected_mode']} | outcome={r['outcome']} | source={r['answer_source']}")
        print(f"  retrieved={r['retrieved_ids']}")
        print(f"  preview={r['answer'][:160].replace(chr(10), ' ')}...")


def lab_2_corpus() -> None:
    print("=== LAB 2: KIEM TRA CSDL & TRANSPARENCY (VERIFIED VS CURATED) ===")
    with sqlite3.connect(f"{DB_PATH.resolve().as_uri()}?mode=ro", uri=True) as con:
        print("PRAGMA quick_check:", con.execute("PRAGMA quick_check").fetchone()[0])
        counts = con.execute("SELECT verification_status, COUNT(*) FROM articles GROUP BY verification_status").fetchall()
        print("Verification status counts:", counts)
        d13 = con.execute("SELECT id, title, verification_status, verification_source FROM articles WHERE id='BLHS2015_D13'").fetchone()
        d250 = con.execute("SELECT id, title, length(content), verification_status FROM articles WHERE id='BLHS2015_D250'").fetchone()
        print("D13:", d13)
        print("D250:", d250)


def lab_3_rag() -> None:
    print("=== LAB 3: DO TRUY XUAT FTS5 VS HYBRID (HOLDOUT 100 & BLIND 40) ===")
    for name in ("retrieval_holdout_fts.json", "retrieval_holdout_hybrid.json", "retrieval_blind40_fts.json", "retrieval_blind40_hybrid.json"):
        data = json.loads((M4_DIR / name).read_text(encoding="utf-8"))
        s = data["summary"]
        print(f"- {name}: Recall@5={s['recall_at_5']:.4f} | MRR={s['mrr']:.4f} | abstain={s['true_abstain']} TP / {s['false_abstain']} FP")


def lab_4_symbolic() -> None:
    print("=== LAB 4: TWO-PASS SYMBOLIC SOLVER (FRACTION & CRIMINAL AGE) ===")
    from VietLawAssist_Cloud_V2.backend.symbolic_bridge import run_criminal_age_verification, run_inheritance_verification

    q_inh = "Bà Cúc có tài sản riêng 1,2 tỷ đồng và qua đời không để lại di chúc. Hàng thừa kế thứ nhất gồm chồng là ông Đạt, con gái là chị Mai. Người con trai cả là anh Phúc đã mất trước bà Cúc nhưng anh Phúc có hai con đẻ là cháu Bảo và cháu Châu. Hãy chia di sản của bà Cúc."
    res_inh = run_inheritance_verification(query=q_inh)
    print("Inheritance allocations:", [(a["heir_name"], a["amount_vnd"], a["exact_fraction"]) for a in res_inh["v2_result"]["allocations"]])

    q_age = "Phúc (15 tuổi 4 tháng) thực hiện hành vi trộm cắp tài sản thuộc khoản 2 Điều 173 Bộ luật Hình sự 2015 có khung hình phạt tù từ 02 năm đến 07 năm."
    res_age = run_criminal_age_verification(query=q_age, db_path=DB_PATH)
    print("Criminal age:", res_age["age_str"], "| severity:", res_age["severity"], "| liable:", res_age["is_liable"])


def lab_5_eval() -> None:
    print("=== LAB 5: KET QUA CHAM THU CONG 40 CA TAP MU (QWEN 7B) ===")
    audit = json.loads((M4_DIR / "blind40_manual_audit.json").read_text(encoding="utf-8"))
    print(json.dumps(audit["summary"], ensure_ascii=False, indent=2))


def lab_6_training_data() -> None:
    print("=== LAB 6: KIEM TRA MANIFEST DU LIEU HUAN LUYEN V2.2 ===")
    manifest = json.loads((V2_ROOT / "training/artifacts_v22/dataset_manifest.json").read_text(encoding="utf-8"))
    print("SFT:", manifest["sft"]["train_count"], "train /", manifest["sft"]["val_count"], "val | families:", manifest["sft"]["unique_families"])
    print("DPO:", manifest["dpo"]["train_count"], "train /", manifest["dpo"]["val_count"], "val | rejected_sources:", manifest["dpo"]["rejected_sources"])


def lab_7_post_training() -> None:
    print("=== LAB 7: CHATML LOSS MASKING (-100) DEMO ===")
    from VietLawAssist_Cloud_V2.training.train_raft_sft_v2 import format_chatml_prompt_and_target

    msgs = [
        {"role": "system", "content": "Bạn là trợ lý pháp luật."},
        {"role": "user", "content": "Điều 13 BLHS quy định gì?"},
        {"role": "assistant", "content": "Người phạm tội do dùng rượu, bia vẫn phải chịu TNHS."},
    ]
    prompt_str, target_str = format_chatml_prompt_and_target(msgs)
    print("Prompt chars (masked -100):", len(prompt_str), "| Target chars (loss computed):", len(target_str))
    print("Target preview:", target_str[:120].replace("\n", "\\n"))


def lab_8_serving() -> None:
    print("=== LAB 8: DO TRE PHUC VU & E2E OFFLINE (M4) ===")
    meta = json.loads((M4_DIR / "mini24/run_meta.json").read_text(encoding="utf-8"))
    d5 = json.loads((M4_DIR / "e2e/e2e-d5-offline.json").read_text(encoding="utf-8"))
    print("Mini24 Qwen 7B:", {k: meta[k] for k in ("operational_pass_count", "total_items", "raw_llm_rate", "first_visible_p50_ms", "total_ms_p95")})
    print("D5 Offline E2E:", d5)


def lab_9_capstone() -> None:
    print("=== LAB 9: CAPSTONE — PHAN TICH CA LOI THUC TE TREN BLIND 40 ===")
    outputs = {r["id"]: r for r in (json.loads(l) for l in (M4_DIR / "blind40/outputs.jsonl").read_text(encoding="utf-8").splitlines() if l.strip())}
    for cid in ("BLIND_VPPL_01", "BLIND_TF_03"):
        r = outputs[cid]
        print(f"- {cid}: outcome={r['outcome']} | retrieved={r['retrieved_ids']}")
        print(f"  answer={r['answer'][:220].replace(chr(10), ' ')}...")


LABS = {
    1: lab_1_trace,
    2: lab_2_corpus,
    3: lab_3_rag,
    4: lab_4_symbolic,
    5: lab_5_eval,
    6: lab_6_training_data,
    7: lab_7_post_training,
    8: lab_8_serving,
    9: lab_9_capstone,
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=int, choices=range(1, 10))
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    if args.all:
        for num in range(1, 10):
            LABS[num]()
        return 0
    if args.lab:
        LABS[args.lab]()
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
