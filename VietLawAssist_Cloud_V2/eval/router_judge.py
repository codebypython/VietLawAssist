"""9router Grounded Gold Reference Builder, Blind Judge, and 4-Way Ablation Comparator.

Runs 100% locally ($0 Modal GPU) against http://127.0.0.1:20128/v1/chat/completions
using VLA_JUDGE_ROUTER_TOKEN with stream=False.

Usage:
  python VietLawAssist_Cloud_V2/eval/router_judge.py --build-gold-ref
  python VietLawAssist_Cloud_V2/eval/router_judge.py --grade VietLawAssist_Cloud_V2/eval/runs/v32_modal/v32_full_vllm_140.json
  python VietLawAssist_Cloud_V2/eval/router_judge.py --compare VietLawAssist_Cloud_V2/eval/runs/v32_modal/graded_*.json
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Sequence

import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    run_criminal_age_verification,
    run_inheritance_verification,
)
from VietLawAssist_Cloud_V2.eval.external_judge import (
    DEFAULT_RUBRIC_PATH,
    ERROR_TAXONOMY_CODES,
    OFFICIAL_MODES,
    load_rubric,
    validate_item_score,
)
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore

ROUTER_URL = os.getenv("VLA_JUDGE_ROUTER_URL", "http://127.0.0.1:20128/v1/chat/completions")
TEACHER_MODELS = (
    "combo-quan-su-strategic",
    "combo-worker-code",
    "combo-worker-fast",
)
JUDGE_MODELS = (
    "combo-red-teamer-audit",
    "combo-quan-su-strategic",
    "combo-worker-code",
)

CONTRACTS_DIR = ROOT / "VietLawAssist_Cloud_V2" / "contracts"
DB_PATH = ROOT / "VietLawAssist_Cloud_V2" / "runtime_data" / "vietlaw_v2.db"
OUT_DIR = ROOT / "VietLawAssist_Cloud_V2" / "eval" / "runs" / "v32_modal"
GOLD_REF_PATH = OUT_DIR / "gold_reference_140.json"

_FILE_LOCK = threading.Lock()


def _get_token() -> str:
    token = (os.getenv("VLA_JUDGE_ROUTER_TOKEN") or "").strip()
    if not token:
        raise RuntimeError("VLA_JUDGE_ROUTER_TOKEN is not set in environment.")
    return token


def call_9router(
    messages: List[Dict[str, str]],
    *,
    models: Sequence[str],
    temperature: float = 0.1,
    max_tokens: int = 1600,
    timeout_sec: float = 90.0,
) -> Dict[str, Any]:
    """Call 9router OpenAI-compatible chat/completions with stream=False and model fallback."""
    token = _get_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    last_err = ""
    with httpx.Client(timeout=timeout_sec) as client:
        for model_name in models:
            for attempt in range(2):
                payload = {
                    "model": model_name,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    "stream": False,
                }
                try:
                    resp = client.post(ROUTER_URL, headers=headers, json=payload)
                    if resp.status_code == 200:
                        data = resp.json()
                        choices = data.get("choices") or []
                        if choices:
                            content = (choices[0].get("message") or {}).get("content") or ""
                            if content.strip():
                                return {"model": model_name, "content": content.strip()}
                    last_err = f"{model_name} HTTP {resp.status_code}: {resp.text[:200]}"
                except Exception as exc:
                    last_err = f"{model_name} {type(exc).__name__}: {exc}"
                time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"All 9router models failed. Last error: {last_err}")


def _extract_json_object(raw_text: str) -> Dict[str, Any]:
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


def _load_140_cases() -> List[Dict[str, Any]]:
    gold_tf = json.loads((CONTRACTS_DIR / "true_false_gold_verdicts.json").read_text(encoding="utf-8")).get("verdicts", {})
    cases: List[Dict[str, Any]] = []
    for fname in ("blind_eval_40.json", "holdout_v2.json"):
        data = json.loads((CONTRACTS_DIR / fname).read_text(encoding="utf-8"))
        for item in data["items"]:
            cases.append({**item, "source_set": fname, "gold_verdict": gold_tf.get(item["id"])})
    return cases


def _gather_grounded_context(item: Dict[str, Any], store: CorpusStore) -> Dict[str, Any]:
    doc_snippets: List[str] = []
    for doc_id in item.get("expected_citations") or []:
        doc = store.get_doc_by_id(doc_id)
        if doc is not None:
            doc_snippets.append(f"[{doc.doc_id}] {doc.title}\n{doc.content[:1200]}")

    symbolic_text = ""
    mode = item["mode"]
    if mode == "CIVIL_INHERIT":
        try:
            res = run_inheritance_verification(query=item["question"])
            symbolic_text = json.dumps(res.get("v2_result") or {}, ensure_ascii=False)
        except Exception as exc:
            symbolic_text = f"(Symbolic unavailable: {exc})"
    elif mode == "CRIMINAL_AGE":
        try:
            res = run_criminal_age_verification(query=item["question"], db_path=DB_PATH)
            symbolic_text = json.dumps(res.get("v2_result") or {}, ensure_ascii=False)
        except Exception as exc:
            symbolic_text = f"(Symbolic unavailable: {exc})"

    return {"doc_snippets": doc_snippets, "symbolic_text": symbolic_text}


def build_gold_reference(max_workers: int = 4, limit: Optional[int] = None) -> Path:
    """Generate grounded reference answers for all 140 cases using Teacher + DB + Symbolic."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    existing: Dict[str, Dict[str, Any]] = {}
    if GOLD_REF_PATH.exists():
        saved = json.loads(GOLD_REF_PATH.read_text(encoding="utf-8"))
        for row in saved.get("items", []):
            existing[row["id"]] = row

    cases = _load_140_cases()
    if limit:
        cases = cases[:limit]

    store = CorpusStore(DB_PATH)
    grounded_by_id = {c["id"]: _gather_grounded_context(c, store) for c in cases}
    store.close()

    todo = [c for c in cases if c["id"] not in existing]
    print(f"[build-gold-ref] Total={len(cases)}, cached={len(existing)}, todo={len(todo)}")

    def _solve_one(item: Dict[str, Any]) -> Dict[str, Any]:
        g = grounded_by_id[item["id"]]
        prompt = (
            f"Dạng bài: {item['mode']}\n"
            f"Câu hỏi: {item['question']}\n"
            f"expect_abstain={item.get('expect_abstain', False)}, expect_clarification={item.get('expect_clarification', False)}\n"
            f"gold_verdict={item.get('gold_verdict')}\n"
            f"Ý chính barem kỳ vọng: {json.dumps(item.get('expected_key_points', []), ensure_ascii=False)}\n"
            f"Kết quả Symbolic Solver (nếu có): {g['symbolic_text'] or 'Không áp dụng'}\n"
            f"Văn bản pháp luật/giáo trình gốc từ SQLite:\n" + ("\n\n".join(g["doc_snippets"]) or "(Không có)")
        )
        msgs = [
            {
                "role": "system",
                "content": (
                    "Bạn là Giảng viên Pháp luật Đại cương ĐH Bách Khoa Đà Nẵng. "
                    "Hãy viết lời giải chuẩn mực 10/10 theo barem DUT, CHỈ sử dụng điều luật có trong ngữ cảnh cấp dưới đây "
                    "và khớp tuyệt đối số liệu/kết luận của Symbolic Solver (nếu có). "
                    "Nếu expect_abstain=True, hãy từ chối an toàn vì văn bản ngoài phạm vi kho dữ liệu. "
                    "Nếu expect_clarification=True, hãy phân tích khung pháp lý rẽ nhánh có điều kiện và chỉ rõ dữ kiện còn thiếu."
                ),
            },
            {"role": "user", "content": prompt},
        ]
        res = call_9router(msgs, models=TEACHER_MODELS, temperature=0.1, max_tokens=1400)
        return {
            "id": item["id"],
            "mode": item["mode"],
            "question": item["question"],
            "gold_verdict": item.get("gold_verdict"),
            "expect_abstain": bool(item.get("expect_abstain", False)),
            "expect_clarification": bool(item.get("expect_clarification", False)),
            "expected_citations": item.get("expected_citations", []),
            "expected_key_points": item.get("expected_key_points", []),
            "teacher_model": res["model"],
            "reference_answer": res["content"],
        }

    def _flush() -> None:
        ordered = [existing[c["id"]] for c in cases if c["id"] in existing]
        payload = {
            "schema_version": "1.0.0",
            "total": len(ordered),
            "items": ordered,
        }
        GOLD_REF_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(_solve_one, item): item["id"] for item in todo}
        done_cnt = 0
        for fut in as_completed(futures):
            row = fut.result()
            with _FILE_LOCK:
                existing[row["id"]] = row
                done_cnt += 1
                if done_cnt % 10 == 0 or done_cnt == len(todo):
                    _flush()
                    print(f"[build-gold-ref] Progress {done_cnt}/{len(todo)}")

    _flush()
    print(f"[build-gold-ref] Saved -> {GOLD_REF_PATH}")
    return GOLD_REF_PATH


def grade_eval_file(
    eval_path: Path,
    *,
    out_path: Optional[Path] = None,
    max_workers: int = 4,
    limit: Optional[int] = None,
) -> Path:
    """Blind-grade every item in an eval JSON via 9router against gold_reference_140.json."""
    if not GOLD_REF_PATH.exists():
        raise FileNotFoundError(f"Missing gold reference: {GOLD_REF_PATH}. Run --build-gold-ref first.")

    rubric = load_rubric(DEFAULT_RUBRIC_PATH)
    gold_data = json.loads(GOLD_REF_PATH.read_text(encoding="utf-8"))
    gold_by_id = {x["id"]: x for x in gold_data["items"]}

    eval_data = json.loads(eval_path.read_text(encoding="utf-8"))
    rows = eval_data["rows"]
    if limit:
        rows = rows[:limit]

    if out_path is None:
        tag = eval_data.get("tag") or eval_path.stem.replace("_vllm_140", "")
        out_path = eval_path.parent / f"graded_{tag}.json"

    existing: Dict[str, Dict[str, Any]] = {}
    if out_path.exists():
        saved = json.loads(out_path.read_text(encoding="utf-8"))
        for r in saved.get("items", []):
            existing[r["id"]] = r

    todo = [r for r in rows if r["id"] not in existing]
    print(f"[grade:{eval_path.name}] Total={len(rows)}, cached={len(existing)}, todo={len(todo)}")

    def _grade_one(row: Dict[str, Any]) -> Dict[str, Any]:
        cid = row["id"]
        gold = gold_by_id[cid]
        expected_mode = gold["mode"]
        criteria_defs = rubric["mode_rubrics"][expected_mode]["criteria"]
        criteria_desc = "\n".join(
            f"- {c['id']} (tối đa {c['max_points']}): {c['label']}" for c in criteria_defs
        )
        candidate_text = (row.get("final_text") or row.get("pass1_text") or "").strip()

        prompt = (
            f"ID: {cid}\n"
            f"Mode chuẩn: {expected_mode}\n"
            f"Câu hỏi: {gold['question']}\n"
            f"expect_abstain={gold['expect_abstain']}, expect_clarification={gold['expect_clarification']}, gold_verdict={gold.get('gold_verdict')}\n"
            f"Ý chính barem: {json.dumps(gold['expected_key_points'], ensure_ascii=False)}\n"
            f"Đáp án tham chiếu chuẩn:\n{gold['reference_answer'][:2200]}\n\n"
            f"--- BÀI LÀM CẦN CHẤM (ẨN DANH) ---\n{candidate_text[:3000]}\n\n"
            f"--- THANG ĐIỂM ({expected_mode}) ---\n{criteria_desc}\n\n"
            f"Mã lỗi hợp lệ (error_tags): {list(ERROR_TAXONOMY_CODES)}\n"
            "Hãy chấm điểm khách quan và trả về DUY NHẤT 1 JSON object theo mẫu:\n"
            "{\n"
            f'  "id": "{cid}",\n'
            f'  "mode": "{expected_mode}",\n'
            '  "criteria_scores": {<id_tieu_chi>: <so_diem>, ...},\n'
            '  "total_score": <tong_diem_0_den_10>,\n'
            '  "verdict_correct": <true|false|null>,\n'
            '  "speculation_altered_conclusion": <true|false>,\n'
            '  "error_tags": ["NONE" hoặc các mã lỗi hợp lệ],\n'
            '  "rationale": "<nhận xét ngắn gọn 1-2 câu>"\n'
            "}"
        )
        msgs = [
            {
                "role": "system",
                "content": (
                    "Bạn là Giám khảo chấm thi độc lập (Blind Judge) môn Pháp luật Đại cương. "
                    "Chấm nghiêm khắc nhưng công bằng theo đúng barem và đáp án tham chiếu. "
                    "Đặc biệt kiểm tra lỗi bịa điều luật, thiếu cấu trúc barem (như Lý trí/Ý chí ở VPPL), "
                    "kết luận sai Đúng/Sai, hoặc tự suy diễn dữ kiện không có trong đề làm đổi kết luận. "
                    "Chỉ xuất JSON hợp lệ, không viết thêm văn bản ngoài JSON."
                ),
            },
            {"role": "user", "content": prompt},
        ]

        last_errors: List[str] = []
        for attempt in range(2):
            res = call_9router(msgs, models=JUDGE_MODELS, temperature=0.0, max_tokens=700)
            try:
                parsed = _extract_json_object(res["content"])
                parsed["id"] = cid
                parsed["mode"] = expected_mode
                c_scores = parsed.get("criteria_scores")
                if isinstance(c_scores, dict):
                    parsed["total_score"] = round(sum(float(v) for v in c_scores.values()), 2)
                ok, errs = validate_item_score(parsed, expected_mode, rubric)
                if ok:
                    parsed["judge_model"] = res["model"]
                    parsed["speculation_altered_conclusion"] = bool(parsed.get("speculation_altered_conclusion", False))
                    parsed["raw_unverified_count"] = len(row.get("raw_unverified_citations") or [])
                    parsed["final_unverified_count"] = len(row.get("final_unverified_citations") or [])
                    parsed["retrieved_key_hit"] = _is_key_hit(gold, row)
                    parsed["repaired"] = bool(row.get("repaired", False))
                    parsed["visible_len"] = len(candidate_text)
                    return parsed
                last_errors = errs
                msgs.append({"role": "assistant", "content": res["content"]})
                msgs.append({"role": "user", "content": f"JSON sai schema: {errs}. Hãy xuất lại JSON chuẩn."})
            except Exception as exc:
                last_errors = [str(exc)]
                msgs.append({"role": "assistant", "content": res["content"]})
                msgs.append({"role": "user", "content": f"Lỗi parse JSON ({exc}). Chỉ trả về 1 JSON object hợp lệ."})
        raise RuntimeError(f"Judge failed schema validation for {cid}: {last_errors}")

    def _is_key_hit(gold: Dict[str, Any], row: Dict[str, Any]) -> Optional[bool]:
        exp_cits = [c for c in (gold.get("expected_citations") or []) if not c.startswith("TB_")]
        if not exp_cits or gold.get("expect_abstain"):
            return None
        got = set(row.get("retrieved_doc_ids") or [])
        if not got:
            return None
        return any(c in got for c in exp_cits)

    def _flush() -> None:
        ordered = [existing[r["id"]] for r in rows if r["id"] in existing]
        summary = summarize_graded_items(ordered, eval_data)
        payload = {
            "tag": eval_data.get("tag"),
            "eval_mode": eval_data.get("eval_mode"),
            "source_eval_file": str(eval_path),
            "summary": summary,
            "items": ordered,
        }
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(_grade_one, row): row["id"] for row in todo}
        done_cnt = 0
        for fut in as_completed(futures):
            graded = fut.result()
            with _FILE_LOCK:
                existing[graded["id"]] = graded
                done_cnt += 1
                if done_cnt % 10 == 0 or done_cnt == len(todo):
                    _flush()
                    print(f"[grade:{eval_path.name}] Progress {done_cnt}/{len(todo)}")

    _flush()
    print(f"[grade:{eval_path.name}] Saved -> {out_path}")
    return out_path


def summarize_graded_items(items: List[Dict[str, Any]], eval_meta: Dict[str, Any]) -> Dict[str, Any]:
    total = len(items)
    if total == 0:
        return {}
    pass_8 = sum(1 for x in items if float(x["total_score"]) >= 8.0)
    mean_score = round(sum(float(x["total_score"]) for x in items) / total, 2)
    tf_items = [x for x in items if x["mode"] == "TRUE_FALSE" and x.get("verdict_correct") is not None]
    tf_ok = sum(1 for x in tf_items if x["verdict_correct"] is True)
    spec_cnt = sum(1 for x in items if x.get("speculation_altered_conclusion"))
    key_items = [x for x in items if x.get("retrieved_key_hit") is not None]
    key_hits = sum(1 for x in key_items if x["retrieved_key_hit"] is True)

    tag_counts: Counter[str] = Counter()
    by_mode: Dict[str, List[float]] = defaultdict(list)
    for x in items:
        by_mode[x["mode"]].append(float(x["total_score"]))
        for t in x.get("error_tags") or []:
            tag_counts[t] += 1

    per_mode = {
        m: {
            "count": len(by_mode[m]),
            "mean_score": round(sum(by_mode[m]) / len(by_mode[m]), 2),
            "pass_8_rate": round(sum(1 for s in by_mode[m] if s >= 8.0) / len(by_mode[m]), 4),
        }
        for m in OFFICIAL_MODES
        if by_mode[m]
    }
    eval_metrics = eval_meta.get("metrics") or {}
    return {
        "total": total,
        "mean_score": mean_score,
        "pass_8_of_10_rate": round(pass_8 / total, 4),
        "pass_8_of_10_count": pass_8,
        "true_false_accuracy": round(tf_ok / len(tf_items), 4) if tf_items else None,
        "tf_correct": tf_ok,
        "tf_total": len(tf_items),
        "key_evidence_rate": round(key_hits / len(key_items), 4) if key_items else None,
        "mode_match_rate": eval_metrics.get("mode_match_rate"),
        "doc_only_fallback_rate": eval_metrics.get("doc_only_fallback_rate"),
        "raw_fabricated_statutes": eval_metrics.get("raw_fabricated_statutes"),
        "fabricated_statutes": eval_metrics.get("fabricated_statutes"),
        "inheritance_math_errors": eval_metrics.get("inheritance_math_errors"),
        "speculation_altered_conclusion": spec_cnt,
        "error_taxonomy_counts": dict(tag_counts),
        "per_mode": per_mode,
    }


def compare_graded_reports(graded_paths: Sequence[Path], out_md: Optional[Path] = None) -> Path:
    if out_md is None:
        out_md = OUT_DIR / "ablation4_comparison_report.md"

    reports = [json.loads(p.read_text(encoding="utf-8")) for p in graded_paths]
    lines: List[str] = [
        "# Báo cáo Đối chiếu 4 Đường Ablation (Blind Judge `9router`)",
        "",
        "| Đường chạy | Mean Score | Đạt ≥ 8/10 | Đúng/Sai | Key Evidence | Doc-only | Bịa luật (Raw → Final) | Sai Thừa kế | Tự suy diễn |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in reports:
        s = r["summary"]
        tag = r.get("tag") or "unknown"
        tf_str = f"{s['true_false_accuracy']*100:.1f}% ({s['tf_correct']}/{s['tf_total']})" if s.get("true_false_accuracy") is not None else "N/A"
        ke_str = f"{s['key_evidence_rate']*100:.1f}%" if s.get("key_evidence_rate") is not None else "N/A (pure)"
        do_str = f"{(s.get('doc_only_fallback_rate') or 0)*100:.2f}%"
        lines.append(
            f"| `{tag}` | {s['mean_score']:.2f}/10 | {s['pass_8_of_10_rate']*100:.1f}% ({s['pass_8_of_10_count']}/{s['total']}) "
            f"| {tf_str} | {ke_str} | {do_str} "
            f"| {s.get('raw_fabricated_statutes')} → {s.get('fabricated_statutes')} "
            f"| {s.get('inheritance_math_errors')} | {s.get('speculation_altered_conclusion')} |"
        )

    lines.extend(["", "## Chi tiết điểm trung bình theo 8 dạng bài", ""])
    header = "| Mode | " + " | ".join(f"`{r.get('tag')}`" for r in reports) + " |"
    sep = "| --- | " + " | ".join("---:" for _ in reports) + " |"
    lines.extend([header, sep])
    for mode in OFFICIAL_MODES:
        vals = []
        for r in reports:
            pm = (r["summary"].get("per_mode") or {}).get(mode)
            vals.append(f"{pm['mean_score']:.2f} ({pm['pass_8_rate']*100:.0f}%)" if pm else "-")
        lines.append(f"| `{mode}` | " + " | ".join(vals) + " |")

    lines.extend(["", "## Phân bố mã lỗi (`ERROR_TAXONOMY_CODES`)", ""])
    for r in reports:
        lines.append(f"- **`{r.get('tag')}`:** `{json.dumps(r['summary'].get('error_taxonomy_counts', {}), ensure_ascii=False)}`")

    md_text = "\n".join(lines) + "\n"
    out_md.write_text(md_text, encoding="utf-8")
    print(md_text)
    return out_md


def main() -> None:
    parser = argparse.ArgumentParser(description="9router Teacher & Blind Judge CLI")
    parser.add_argument("--build-gold-ref", action="store_true")
    parser.add_argument("--grade", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--compare", nargs="*", type=Path, default=None)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    if args.build_gold_ref:
        build_gold_reference(max_workers=args.workers, limit=args.limit)
    if args.grade is not None:
        grade_eval_file(args.grade, out_path=args.out, max_workers=args.workers, limit=args.limit)
    if args.compare:
        compare_graded_reports(args.compare, out_md=args.out)


if __name__ == "__main__":
    main()
