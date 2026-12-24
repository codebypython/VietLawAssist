"""Phase 2 (M4) Grounded Teacher Distillation + Rejection Sampling via 9router.

Produces zero-leakage, barem-verified training data aligned 100% with the
Model-First prompt format (RAG + Symbolic Anchor / ConditionalGuidance + Slot JSON):
  - VietLawAssist_Cloud_V2/training/artifacts_m4/sft_m4_train.jsonl (~1,400-1,600)
  - VietLawAssist_Cloud_V2/training/artifacts_m4/sft_m4_val.jsonl   (~80-100)
  - VietLawAssist_Cloud_V2/training/artifacts_m4/dpo_prompts_m4.jsonl (~250-280)
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import random
import re
import sys
import threading
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from VietLawAssist_Cloud_V2.backend.guided_repair import inspect_answer_defects
from VietLawAssist_Cloud_V2.backend.hybrid_slot_extractor import (
    extract_criminal_age_slots_via_llm,
    extract_inheritance_slots_via_llm,
)
from VietLawAssist_Cloud_V2.backend.prompts import build_messages, detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    run_hybrid_symbolic_analysis,
    solve_criminal_age,
    solve_inheritance,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.eval.router_judge import call_9router

M4_TEACHER_MODELS = (
    "combo-quan-su-strategic",
    "combo-worker-code",
    "combo-worker-fast",
    "api-gemini/models/gemma-4-26b-a4b-it",
)
from VietLawAssist_Cloud_V2.rag.dense_index import DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

CONTRACTS_DIR = ROOT / "VietLawAssist_Cloud_V2" / "contracts"
DB_PATH = ROOT / "VietLawAssist_Cloud_V2" / "runtime_data" / "vietlaw_v2.db"
INDEX_DIR = ROOT / "VietLawAssist_Cloud_V2" / "runtime_data" / "indices"
QA50_PATH = Path(r"D:\VietLawAssist_QA_50\Cau_hoi.txt")
V32_DIR = ROOT / "VietLawAssist_Cloud_V2" / "training" / "artifacts_v32"
M3_DIR = ROOT / "VietLawAssist_Cloud_V2" / "training" / "artifacts_m3"
OUT_DIR = ROOT / "VietLawAssist_Cloud_V2" / "training" / "artifacts_m4"

_LOCK = threading.Lock()

# Track A incremental quotas (added on top of ~510 clean M3 carry-over + ~200 Track B + ~100 Track C)
TRACK_A_TRAIN_QUOTAS: Dict[str, int] = {
    "CIVIL_INHERIT": 120,
    "CRIMINAL_AGE": 110,
    "VPPL_ELEMENTS": 110,
    "QHPL_STRUCTURE": 100,
    "QPPL_STRUCTURE": 80,
    "TRUE_FALSE": 120,
    "GENERAL_THEORY": 50,
    "FREE_CHAT": 30,
}
TRACK_A_VAL_QUOTAS: Dict[str, int] = {
    "CIVIL_INHERIT": 10,
    "CRIMINAL_AGE": 10,
    "VPPL_STRUCTURE": 0,
    "VPPL_ELEMENTS": 10,
    "QHPL_STRUCTURE": 10,
    "QPPL_STRUCTURE": 8,
    "TRUE_FALSE": 12,
    "GENERAL_THEORY": 5,
    "FREE_CHAT": 3,
}
TRACK_A_DPO_QUOTAS: Dict[str, int] = {
    "CIVIL_INHERIT": 26,
    "CRIMINAL_AGE": 22,
    "VPPL_ELEMENTS": 24,
    "QHPL_STRUCTURE": 22,
    "QPPL_STRUCTURE": 18,
    "TRUE_FALSE": 28,
    "GENERAL_THEORY": 8,
    "FREE_CHAT": 4,
}

_SLOT_INH_SYSTEM_PROMPT = (
    "Bạn là bộ trích xuất dữ kiện thừa kế JSON. "
    "QUY TẮC BẮT BUỘC: Chỉ trích xuất dữ kiện có rõ trong đề bài; trường nào đề KHÔNG nêu phải để null hoặc danh sách rỗng, "
    "TUYỆT ĐỐI KHÔNG tự suy diễn thêm vợ/chồng/con/cha mẹ nếu đề không nhắc. "
    "Trả về DUY NHẤT 1 JSON object theo mẫu:\n"
    '{"deceased_name": str, "spouse_name": str|null, "tai_san_rieng_vnd": int|null, "tai_san_chung_vnd": int|null, '
    '"no_chung_vo_chong_vnd": int, "no_rieng_vnd": int, "chi_phi_mai_tang_vnd": int, "stated_net_estate_vnd": int|null, '
    '"has_valid_will": bool|null, "will_beneficiaries": [str], '
    '"heirs": [{"name": str, "relation": "SPOUSE|CHILD|FATHER|MOTHER|SIBLING|OTHER_WILL_BENEFICIARY", '
    '"status": "ALIVE|PREDECEASED|DISCLAIMED_620|DISINHERITED|UNWORTHY_621", "is_minor": bool, "is_incapable_of_work": bool, '
    '"will_share_fraction": str|null, "children_names": [str]}], '
    '"missing_facts": [str]}'
)

_SLOT_AGE_SYSTEM_PROMPT = (
    "Bạn là bộ trích xuất dữ kiện tuổi chịu trách nhiệm hình sự (JSON). "
    "QUY TẮC BẮT BUỘC: Chỉ trích xuất dữ kiện có rõ trong đề; trường nào đề KHÔNG nêu phải để null. "
    "Trả về DUY NHẤT 1 JSON object theo mẫu:\n"
    '{"subject_name": str, "age_years": float|null, "offense_name": str|null, "offense_article_blhs": int|null, '
    '"offense_clause_blhs": int|null, "max_penalty_years": int|null, "is_life_or_death": bool, "missing_facts": [str]}'
)

_TRACK_B_SPECS: List[Tuple[str, str, int]] = [
    (
        "TRUE_FALSE",
        "Sinh 30 câu nhận định Đúng/Sai bẫy lượng từ (mọi, luôn, chỉ, bắt buộc) về: "
        "BLDS 2015 (Điều 16, 19, 20, 21, 119, 230, 466, 594, 623, 644, 651), "
        "BLHS 2015 sửa đổi 2017 (Điều 12, 75, 76, 200), BLLĐ 2019 (Điều 14, 18, 124, 145, 162), "
        "Luật Hộ tịch 2014 (Điều 17) và lý luận nhà nước pháp luật.",
        30,
    ),
    (
        "VPPL_ELEMENTS",
        "Sinh 30 tình huống phân tích cấu thành vi phạm pháp luật (yêu cầu đủ 4 mặt, Lý trí & Ý chí, nhiều loại trách nhiệm pháp lý nếu có) "
        "liên quan đến: hủy hoại tài sản (Điều 178 BLHS), không cứu giúp người đang ở tình trạng nguy hiểm (Điều 132 BLHS), "
        "trốn thuế (Điều 200 BLHS), vi phạm kỷ luật lao động (Điều 124 BLLĐ), bồi thường thiệt hại dân sự, vượt quá phòng vệ chính đáng (Điều 594 BLDS).",
        30,
    ),
    (
        "QHPL_STRUCTURE",
        "Sinh 25 tình huống phân tích cấu thành quan hệ pháp luật (chủ thể, khách thể, nội dung quyền-nghĩa vụ đối ứng, sự kiện pháp lý) "
        "về hợp đồng vay (Điều 466 BLDS), hợp đồng lao động (Điều 14, 18, 145, 162 BLLĐ), đăng ký kết hôn (Điều 17 LHT 2014), "
        "tài sản đánh rơi bỏ quên (Điều 230 BLDS), mua bán/thuê tài sản.",
        25,
    ),
    (
        "QPPL_STRUCTURE",
        "Sinh 25 câu phân tích cơ cấu 3 bộ phận (giả định, quy định, chế tài) từ các điều luật cụ thể: "
        "Điều 14, 18, 124 BLLĐ 2019; Điều 119, 230, 466, 594 BLDS 2015; Điều 75, 132, 178, 200 BLHS 2015 (gồm cả câu hỏi về quy phạm khuyết chế tài trực tiếp).",
        25,
    ),
    (
        "CIVIL_INHERIT",
        "Sinh 35 bài toán chia thừa kế tự nhiên đa dạng theo BLDS 2015 (có tài sản chung vợ chồng, nợ riêng/mai táng, con nuôi/con đẻ/thai nhi, "
        "thừa kế thế vị Điều 652, kỷ phần bắt buộc Điều 644, di chúc định đoạt một phần + phần còn lại chia theo luật, và 5 câu thiếu dữ kiện có chủ đích).",
        35,
    ),
    (
        "CRIMINAL_AGE",
        "Sinh 30 bài toán xét tuổi chịu trách nhiệm hình sự tự nhiên theo Điều 9 và Điều 12 BLHS 2015 sửa đổi 2017 "
        "(đủ 13 tuổi 11 tháng, vừa đủ 14 đến dưới 16 phạm tội ít nghiêm trọng/nghiêm trọng vs rất/đặc biệt nghiêm trọng thuộc hoặc không thuộc khoản 2 Điều 12, "
        "đủ 16 tuổi, phân biệt mức án tòa tuyên với mức cao nhất của khung hình phạt).",
        30,
    ),
    (
        "GENERAL_THEORY",
        "Sinh 25 câu hỏi lý thuyết pháp luật đại cương rõ ràng (nguồn pháp luật, hình thức nhà nước, bộ máy nhà nước, "
        "năng lực hành vi dân sự theo Điều 19-21 BLDS 2015, thẩm quyền đăng ký hộ tịch Điều 17 LHT 2014, kỷ luật lao động Điều 124 BLLĐ 2019).",
        25,
    ),
]


class _OneShotJSONClient:
    def __init__(self, raw: str) -> None:
        self._raw = raw

    def chat_sync(self, messages, *, temperature: float = 0.0, max_tokens: int = 500) -> str:
        return self._raw


def _load_eval_blocklist() -> List[Tuple[str, Set[str]]]:
    blocked: List[Tuple[str, Set[str]]] = []
    for fname in ("blind_eval_40.json", "holdout_v2.json"):
        p = CONTRACTS_DIR / fname
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            for item in data["items"]:
                norm = normalize_for_search(item["question"])
                blocked.append((norm, set(norm.split())))
    if QA50_PATH.exists():
        for line in QA50_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                norm = normalize_for_search(line)
                blocked.append((norm, set(norm.split())))
    return blocked


def _is_leaked(question: str, blocked: List[Tuple[str, Set[str]]]) -> bool:
    norm = normalize_for_search(question)
    if not norm:
        return True
    q_words = set(norm.split())
    for b_norm, b_words in blocked:
        if norm == b_norm:
            return True
        if len(norm) > 30 and len(b_norm) > 30 and (norm in b_norm or b_norm in norm):
            return True
        if q_words and b_words:
            jaccard = len(q_words & b_words) / len(q_words | b_words)
            if jaccard >= 0.65:
                return True
    return False


def _generate_track_b_questions(
    blocked: List[Tuple[str, Set[str]]],
    used_norms: Set[str],
) -> List[Dict[str, Any]]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = OUT_DIR / "track_b_questions.json"
    if cache_path.exists():
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        for item in cached:
            used_norms.add(normalize_for_search(item["question"]))
        print(f"[Track B] loaded cached={len(cached)}", flush=True)
        return cached
    generated: List[Dict[str, Any]] = []
    for idx, (mode, spec_prompt, target_n) in enumerate(_TRACK_B_SPECS, start=1):
        sys_msg = (
            "Bạn là giảng viên môn Pháp luật Đại cương (ĐH Bách Khoa). "
            "Hãy tạo danh sách câu hỏi thi tự nhiên, rõ ràng, không trùng lặp khuôn mẫu. "
            "Trả về DUY NHẤT JSON array gồm các chuỗi câu hỏi: [\"câu 1\", \"câu 2\", ...]."
        )
        try:
            res = call_9router(
                [{"role": "system", "content": sys_msg}, {"role": "user", "content": spec_prompt}],
                models=M4_TEACHER_MODELS,
                temperature=0.6,
                max_tokens=3200,
                timeout_sec=120.0,
            )
            raw = res["content"].strip()
            s, e = raw.find("["), raw.rfind("]")
            if s != -1 and e != -1 and e > s:
                arr = json.loads(raw[s : e + 1])
                kept = 0
                for q in arr:
                    if not isinstance(q, str):
                        continue
                    q_clean = q.strip()
                    if len(q_clean) < 25 or len(q_clean) > 1500:
                        continue
                    norm = normalize_for_search(q_clean)
                    if norm in used_norms or _is_leaked(q_clean, blocked):
                        continue
                    used_norms.add(norm)
                    generated.append({
                        "id": f"M4_TB_{idx}_{kept+1}",
                        "mode": mode,
                        "question": q_clean,
                    })
                    kept += 1
                    if kept >= target_n:
                        break
            print(f"[Track B {mode}] generated={kept}/{target_n}", flush=True)
        except Exception as exc:
            print(f"[Track B {mode}] warning: {exc}", flush=True)
    cache_path.write_text(json.dumps(generated, ensure_ascii=False, indent=2), encoding="utf-8")
    return generated


def _sample_track_a_pool(
    jsonl_path: Path,
    quotas: Dict[str, int],
    blocked: List[Tuple[str, Set[str]]],
    used_norms: Set[str],
    *,
    seed: int,
    prefix: str,
) -> List[Dict[str, Any]]:
    by_mode: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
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
                "id": f"{prefix}_{row.get('id') or len(by_mode[mode])}",
                "mode": mode,
                "question": q,
            })

    rng = random.Random(seed)
    selected: List[Dict[str, Any]] = []
    for mode, target_n in quotas.items():
        if target_n <= 0:
            continue
        pool = list(by_mode.get(mode, []))
        rng.shuffle(pool)
        picked = 0
        for p in pool:
            norm = normalize_for_search(p["question"])
            if norm not in used_norms:
                used_norms.add(norm)
                selected.append(p)
                picked += 1
                if picked >= target_n:
                    break
    return selected


def _build_track_c_slot_examples(
    sft_rows: List[Dict[str, Any]],
    max_workers: int = 8,
) -> List[Dict[str, Any]]:
    """Build ~100 deterministic Pydantic-verified JSON slot-extraction SFT examples."""
    inh_qs: List[Tuple[str, str]] = []
    age_qs: List[Tuple[str, str]] = []
    for r in sft_rows:
        msgs = r.get("messages") or []
        if len(msgs) < 2:
            continue
        user_txt = msgs[-2].get("content") or ""
        m = re.search(r"Câu hỏi:\s*(.+?)(?:\n\n(?:Tài liệu|Căn cứ|Ghi chú|Hướng dẫn)|$)", user_txt, flags=re.DOTALL)
        q = (m.group(1) if m else user_txt).strip()
        if not q or len(q) > 1200:
            continue
        if r.get("mode") == "CIVIL_INHERIT" and len(inh_qs) < 60:
            inh_qs.append((r["id"], q))
        elif r.get("mode") == "CRIMINAL_AGE" and len(age_qs) < 55:
            age_qs.append((r["id"], q))

    results: List[Dict[str, Any]] = []

    def _distill_inh(item: Tuple[str, str]) -> Optional[Dict[str, Any]]:
        rid, q = item
        try:
            res = call_9router(
                [{"role": "system", "content": _SLOT_INH_SYSTEM_PROMPT}, {"role": "user", "content": q}],
                models=M4_TEACHER_MODELS,
                temperature=0.0,
                max_tokens=700,
            )
            ext = extract_inheritance_slots_via_llm(q, _OneShotJSONClient(res["content"]))
            if not ext:
                return None
            if ext.get("state") is not None:
                solved = solve_inheritance(ext["state"])
                if not solved.conservation_verified:
                    return None
            elif not ext.get("missing_facts"):
                return None
            return {
                "id": f"M4_SLOT_INH_{rid}",
                "mode": "SLOT_JSON_INHERIT",
                "teacher_model": res["model"],
                "messages": [
                    {"role": "system", "content": _SLOT_INH_SYSTEM_PROMPT},
                    {"role": "user", "content": q},
                    {"role": "assistant", "content": json.dumps(ext["parsed_slots"], ensure_ascii=False)},
                ],
            }
        except Exception:
            return None

    def _distill_age(item: Tuple[str, str]) -> Optional[Dict[str, Any]]:
        rid, q = item
        try:
            res = call_9router(
                [{"role": "system", "content": _SLOT_AGE_SYSTEM_PROMPT}, {"role": "user", "content": q}],
                models=M4_TEACHER_MODELS,
                temperature=0.0,
                max_tokens=450,
            )
            ext = extract_criminal_age_slots_via_llm(q, _OneShotJSONClient(res["content"]))
            if not ext:
                return None
            if ext.get("input") is not None:
                solved = solve_criminal_age(ext["input"], db_path=DB_PATH)
                if solved.liable_for_criminal_responsibility is None:
                    return None
            elif not ext.get("missing_facts"):
                return None
            return {
                "id": f"M4_SLOT_AGE_{rid}",
                "mode": "SLOT_JSON_AGE",
                "teacher_model": res["model"],
                "messages": [
                    {"role": "system", "content": _SLOT_AGE_SYSTEM_PROMPT},
                    {"role": "user", "content": q},
                    {"role": "assistant", "content": json.dumps(ext["parsed_slots"], ensure_ascii=False)},
                ],
            }
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [pool.submit(_distill_inh, x) for x in inh_qs] + [pool.submit(_distill_age, x) for x in age_qs]
        for fut in as_completed(futs):
            obj = fut.result()
            if obj is not None:
                results.append(obj)
    print(f"[Track C Slot JSON] kept={len(results)} / {len(inh_qs) + len(age_qs)}", flush=True)
    return results


def _carry_over_m3(
    m3_path: Path,
    store: CorpusStore,
    blocked: List[Tuple[str, Set[str]]],
    used_norms: Set[str],
    *,
    is_dpo: bool = False,
) -> List[Dict[str, Any]]:
    kept: List[Dict[str, Any]] = []
    if not m3_path.exists():
        return kept
    for line in m3_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if is_dpo:
            q = (row.get("question") or "").strip()
            ans = (row.get("chosen") or "").strip()
        else:
            msgs = row.get("messages") or []
            if len(msgs) < 2:
                continue
            user_txt = msgs[-2].get("content") or ""
            m = re.search(r"Câu hỏi:\s*(.+?)(?:\n\n(?:Tài liệu|Căn cứ|Ghi chú|Hướng dẫn)|$)", user_txt, flags=re.DOTALL)
            q = (m.group(1) if m else user_txt).strip()
            ans = (msgs[-1].get("content") or "").strip()
        if not q or not ans or _is_leaked(q, blocked):
            continue
        norm = normalize_for_search(q)
        if norm in used_norms:
            continue
        defects = inspect_answer_defects(
            ans,
            mode=row.get("mode", "GENERAL_THEORY"),
            store=store,
            symbolic_anchor=row.get("symbolic_anchor"),
            abstained=bool(row.get("abstained", False)),
        )
        if defects["unverified_citations"] or defects["barem_issues"]:
            continue
        used_norms.add(norm)
        kept.append(row)
    print(f"[Carry-over {m3_path.name}] kept={len(kept)}", flush=True)
    return kept


def distill_split(
    items: List[Dict[str, Any]],
    out_path: Path,
    *,
    carry_over_rows: Optional[List[Dict[str, Any]]] = None,
    extra_sft_rows: Optional[List[Dict[str, Any]]] = None,
    is_dpo_prompt_split: bool = False,
    max_workers: int = 8,
) -> Dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    existing: Dict[str, Dict[str, Any]] = {}
    if out_path.exists():
        for line in out_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                existing[obj["id"]] = obj
    if carry_over_rows:
        for obj in carry_over_rows:
            existing.setdefault(obj["id"], obj)
    if extra_sft_rows:
        for obj in extra_sft_rows:
            existing.setdefault(obj["id"], obj)

    store = CorpusStore(DB_PATH)
    dense_idx = DenseIndex.load(INDEX_DIR, store.corpus_sha256) if (INDEX_DIR / "embeddings_bge_m3.npy").exists() else None
    rag = RAGPipelineV2(store, dense_index=dense_idx, encoder=None, reranker=None)

    prepared: List[Dict[str, Any]] = []
    for it in items:
        if it["id"] in existing:
            continue
        q = it["question"]
        resolved_mode = detect_archetype_mode(q, it.get("mode") or "AUTO")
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
            "abstained": bool(bundle.abstain.should_abstain),
        })

    print(f"[{out_path.name}] existing={len(existing)}, todo={len(prepared)}", flush=True)
    if not prepared:
        all_rows = list(existing.values())
        with out_path.open("w", encoding="utf-8") as f:
            for obj in all_rows:
                f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        store.close()
        return {"written": len(all_rows), "rejected": 0}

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
                res = call_9router(teacher_msgs, models=M4_TEACHER_MODELS, temperature=0.1, max_tokens=1400)
                cand = re.sub(r"<(?:think|thought)>.*?</(?:think|thought)>", "", res["content"], flags=re.DOTALL).strip()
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
        with out_path.open("w", encoding="utf-8") as f:
            for obj in existing.values():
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
                if done_cnt % 15 == 0 or done_cnt == len(prepared):
                    _flush()
                    print(
                        f"[{out_path.name}] Progress {done_cnt}/{len(prepared)} "
                        f"(total_kept={len(existing)}, rejected={rejected_cnt})",
                        flush=True,
                    )

    _flush()
    store.close()
    return {"written": len(existing), "rejected": rejected_cnt}


def main() -> None:
    parser = argparse.ArgumentParser(description="M4 Teacher Distillation CLI")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()

    blocked = _load_eval_blocklist()
    used_norms: Set[str] = set()
    store = CorpusStore(DB_PATH)

    carry_train = _carry_over_m3(M3_DIR / "sft_m3_train.jsonl", store, blocked, used_norms, is_dpo=False)
    carry_val = _carry_over_m3(M3_DIR / "sft_m3_val.jsonl", store, blocked, used_norms, is_dpo=False)
    carry_dpo = _carry_over_m3(M3_DIR / "dpo_prompts_m3.jsonl", store, blocked, used_norms, is_dpo=True)
    store.close()

    track_b_items = _generate_track_b_questions(blocked, used_norms)
    track_a_train = _sample_track_a_pool(
        V32_DIR / "train_sft_v2.jsonl", TRACK_A_TRAIN_QUOTAS, blocked, used_norms, seed=401, prefix="M4A"
    )
    track_a_val = _sample_track_a_pool(
        V32_DIR / "val_sft_v2.jsonl", TRACK_A_VAL_QUOTAS, blocked, used_norms, seed=402, prefix="M4V"
    )
    track_a_dpo = _sample_track_a_pool(
        V32_DIR / "train_sft_v2.jsonl", TRACK_A_DPO_QUOTAS, blocked, used_norms, seed=403, prefix="M4D"
    )

    s1 = distill_split(
        track_a_train + track_b_items,
        OUT_DIR / "sft_m4_train.jsonl",
        carry_over_rows=carry_train,
        max_workers=args.workers,
    )
    train_all = [json.loads(l) for l in (OUT_DIR / "sft_m4_train.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    slot_rows = _build_track_c_slot_examples(train_all, max_workers=args.workers)
    if slot_rows:
        with (OUT_DIR / "sft_m4_train.jsonl").open("a", encoding="utf-8") as f:
            for r in slot_rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        s1["written"] += len(slot_rows)
        s1["slot_json_added"] = len(slot_rows)

    s2 = distill_split(
        track_a_val,
        OUT_DIR / "sft_m4_val.jsonl",
        carry_over_rows=carry_val,
        max_workers=args.workers,
    )
    s3 = distill_split(
        track_a_dpo,
        OUT_DIR / "dpo_prompts_m4.jsonl",
        carry_over_rows=carry_dpo,
        is_dpo_prompt_split=True,
        max_workers=args.workers,
    )
    print(json.dumps({"train": s1, "val": s2, "dpo_prompts": s3}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
