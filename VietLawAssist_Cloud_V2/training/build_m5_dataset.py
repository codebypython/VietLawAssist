"""Phase 5B (M5) Targeted High-Difficulty Dataset Builder (Zero-Leakage + Barem Verified).

Generates ~670 new targeted examples addressing M4-v2 Blind Judge gaps:
  - QHPL_STRUCTURE (~180): procedural vs substantive, role direction, court/state authority, full citations
  - GENERAL_THEORY (~140): VBQPPL hierarchy, constitutional organs (QH/CP/TAND/VKSND), state forms
  - VPPL_ELEMENTS (~140): 4-element + Ly tri/Y chi + multi-liability & exact classification
  - TRUE_FALSE (~130): adjacent-clause traps (D16-21 BLDS, D14/18/145/162 BLLD, D119/122/129, D644/651/652) + unnumbered articles
  - SLOT_JSON_INHERIT (~80): deterministic Pydantic-verified slot JSON matching updated hybrid_slot_extractor.py

Merges with deduplicated, de-templated M4/M4-v2 carry-over -> ~1,900 train + ~120 val rows.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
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
    _LLMInheritanceSlots,
    _extract_json_block,
)
from VietLawAssist_Cloud_V2.backend.prompts import build_messages
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import audit_citations_against_corpus
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.eval.router_judge import call_9router
from VietLawAssist_Cloud_V2.rag.dense_index import DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2

CONTRACTS_DIR = ROOT / "VietLawAssist_Cloud_V2" / "contracts"
DB_PATH = ROOT / "VietLawAssist_Cloud_V2" / "runtime_data" / "vietlaw_v2.db"
INDEX_DIR = ROOT / "VietLawAssist_Cloud_V2" / "runtime_data" / "indices"
QA50_PATH = Path(r"D:\VietLawAssist_QA_50\Cau_hoi.txt")
M4_DIR = ROOT / "VietLawAssist_Cloud_V2" / "training" / "artifacts_m4"
OUT_DIR = ROOT / "VietLawAssist_Cloud_V2" / "training" / "artifacts_m5"

M5_TEACHER_MODELS = (
    "combo-quan-su-strategic",
    "combo-red-teamer-audit",
    "combo-worker-code",
    "api-gemini/models/gemma-4-26b-a4b-it",
)

_LOCK = threading.Lock()

_SLOT_INH_SYSTEM_PROMPT = (
    "Bạn là bộ trích xuất dữ kiện thừa kế JSON. "
    "QUY TẮC BẮT BUỘC:\n"
    "1. Chỉ trích xuất dữ kiện có rõ trong đề bài; trường nào đề KHÔNG nêu phải để null hoặc danh sách rỗng, "
    "TUYỆT ĐỐI KHÔNG tự suy diễn thêm vợ/chồng/con/cha mẹ nếu đề không nhắc.\n"
    "2. Nếu di chúc cho số tiền cụ thể bằng VNĐ (vd '300 triệu cho bạn X', '100 triệu cho vợ B và 800 triệu cho bạn X'), "
    "điền `will_amount_vnd` (số nguyên VNĐ) cho đúng người hưởng đó và để `will_share_fraction=null`.\n"
    "3. Nếu đề đếm người thừa kế không đặt tên (vd 'vợ và hai con', 'cha mẹ đều còn sống', 'một con đẻ và một con nuôi'), "
    "phải tạo đủ từng phần tử trong `heirs` ('Vợ', 'Con thứ nhất', 'Con thứ hai', 'Cha', 'Mẹ', 'Con đẻ', 'Con nuôi') với đúng `relation` — KHÔNG đưa vào `missing_facts`.\n"
    "4. Nếu con chết trước/chết cùng và có con ('có hai con là D và E'), đặt `status='PREDECEASED'` và `children_names=['D', 'E']`.\n"
    "5. Giữ đúng `relation='SIBLING'` cho anh/chị/em ruột và `relation='OTHER_WILL_BENEFICIARY'` cho bạn/người ngoài, KHÔNG gán thành `CHILD` hay `SPOUSE`.\n"
    "6. Nếu đề cho sẵn di sản ròng ('di sản ròng 900 triệu', '600 triệu sau khi trả nợ'), điền `stated_net_estate_vnd`.\n"
    "7. Nếu đề nêu đang mang thai / đã thành thai, đặt `has_unborn_child=true` và KHÔNG thêm thai nhi vào `heirs`.\n"
    "Trả về DUY NHẤT 1 JSON object theo mẫu:\n"
    '{"deceased_name": str, "spouse_name": str|null, "tai_san_rieng_vnd": int|null, "tai_san_chung_vnd": int|null, '
    '"no_chung_vo_chong_vnd": int, "no_rieng_vnd": int, "chi_phi_mai_tang_vnd": int, "stated_net_estate_vnd": int|null, '
    '"has_valid_will": bool|null, "has_unborn_child": bool, "will_beneficiaries": [str], '
    '"heirs": [{"name": str, "relation": "SPOUSE|CHILD|FATHER|MOTHER|SIBLING|OTHER_WILL_BENEFICIARY", '
    '"status": "ALIVE|PREDECEASED|DISCLAIMED_620|DISINHERITED|UNWORTHY_621", "is_minor": bool, "is_incapable_of_work": bool, '
    '"will_share_fraction": str|null, "will_amount_vnd": int|null, "children_names": [str]}], '
    '"missing_facts": [str]}'
)

# Diverse prompt specs: (mode, batch_tag, target_count, generation_instruction)
_QUESTION_SPECS: List[Tuple[str, str, int, str]] = [
    (
        "QHPL_STRUCTURE", "qhpl_civil_sale_loan", 45,
        "Sinh 45 tình huống đa dạng về quan hệ pháp luật dân sự (mua bán tài sản, vay tiền có/không lãi, thuê nhà, tặng cho có điều kiện, nhặt được tài sản đánh rơi Điều 230 BLDS, bồi thường thiệt hại ngoài hợp đồng) "
        "với các nhân vật có độ tuổi khác nhau (16 tuổi, 19 tuổi, 25 tuổi, pháp nhân công ty), yêu cầu phân tích Chủ thể (năng lực chủ thể), Khách thể, Nội dung (quyền & nghĩa vụ từng bên) và Sự kiện pháp lý."
    ),
    (
        "QHPL_STRUCTURE", "qhpl_proc_crim_admin", 45,
        "Sinh 45 tình huống phân tích quan hệ pháp luật hình sự, tố tụng hình sự, tố tụng dân sự, hành chính và lao động "
        "(ví dụ: vụ án dân sự có Tòa án nhân dân xét xử; quan hệ giữa Nhà nước và người phạm tội trộm cắp/hủy hoại tài sản; xử phạt VPHC giao thông; giao kết hợp đồng lao động với người 14-17 tuổi hoặc giúp việc gia đình). "
        "Yêu cầu phân biệt rõ chủ thể mang quyền lực nhà nước (Nhà nước / Tòa án / Cơ quan công an) và phân tích đủ 4 yếu tố QHPL."
    ),
    (
        "QHPL_STRUCTURE", "qhpl_inherit_family", 45,
        "Sinh 45 tình huống quan hệ pháp luật hôn nhân gia đình và thừa kế (đăng ký kết hôn tại UBND cấp xã theo Điều 17 LHT 2014, quan hệ thừa kế theo di chúc/pháp luật, chia tài sản chung vợ chồng, nhận con nuôi), "
        "yêu cầu xác định đúng loại QHPL, năng lực chủ thể, khách thể, quyền-nghĩa vụ và sự kiện pháp lý."
    ),
    (
        "QHPL_STRUCTURE", "qhpl_mixed_compare", 45,
        "Sinh 45 câu hỏi tình huống phân tích cơ cấu QHPL có kèm yếu tố hợp đồng điện tử/lời nói/bằng văn bản (Điều 119 BLDS 2015, Điều 14 BLLĐ 2019), "
        "thời điểm chuyển quyền sở hữu (Điều 161 BLDS 2015), năng lực chủ thể người chưa thành niên (Điều 20, 21 BLDS 2015)."
    ),
    (
        "GENERAL_THEORY", "theory_vbqppl_state", 50,
        "Sinh 50 câu hỏi tự nhiên về Lý luận Nhà nước & Pháp luật: thứ bậc hiệu lực hệ thống văn bản quy phạm pháp luật Việt Nam (Hiến pháp, Luật, Nghị quyết Quốc hội, Pháp lệnh/Nghị quyết UBTVQH, Nghị định, Quyết định, Thông tư), "
        "hình thức nhà nước đơn nhất vs liên bang, hình thức chính thể cộng hòa vs quân chủ, các chức năng của Nhà nước."
    ),
    (
        "GENERAL_THEORY", "theory_organs_hp2013", 45,
        "Sinh 45 câu hỏi về bộ máy nhà nước CHXHCN Việt Nam theo Hiến pháp 2013: phân biệt vị trí, chức năng và thẩm quyền của Quốc hội, Chính phủ, Tòa án nhân dân và Viện kiểm sát nhân dân; "
        "so sánh quyền lập pháp, hành pháp, tư pháp; thẩm quyền ban hành văn bản và quyết định cá biệt."
    ),
    (
        "GENERAL_THEORY", "theory_norms_sources", 45,
        "Sinh 45 câu hỏi lý luận pháp luật đại cương: nguồn của pháp luật (tập quán pháp, tiền lệ pháp, VBQPPL), "
        "phân biệt quy phạm pháp luật với quy phạm đạo đức/tập quán, so sánh áp dụng pháp luật với tuân thủ/thi hành/sử dụng pháp luật, phân biệt năng lực pháp luật và năng lực hành vi."
    ),
    (
        "VPPL_ELEMENTS", "vppl_criminal_vs_civil", 50,
        "Sinh 50 tình huống phân tích cấu thành vi phạm pháp luật và xác định loại trách nhiệm pháp lý (Hình sự, Hành chính, Dân sự, Kỷ luật) "
        "liên quan đến: phòng vệ chính đáng & vượt quá phòng vệ chính đáng (Điều 22 BLHS, Điều 594 BLDS), không cứu giúp người đang nguy hiểm (Điều 132 BLHS), "
        "hủy hoại tài sản (Điều 178 BLHS), trộm cắp tài sản (Điều 173 BLHS), trốn thuế (Điều 200 BLHS)."
    ),
    (
        "VPPL_ELEMENTS", "vppl_negligence_intent", 45,
        "Sinh 45 tình huống có bẫy tinh tế về Mặt chủ quan (phân biệt cố ý trực tiếp, cố ý gián tiếp, vô ý vì quá tự tin, vô ý do cẩu thả — tách rõ Lý trí và Ý chí; không tự suy diễn động cơ nếu đề không nêu) "
        "và phân biệt công cụ/phương tiện phạm tội với điều kiện hoàn cảnh khách quan, hành vi không hành động."
    ),
    (
        "VPPL_ELEMENTS", "vppl_labor_admin", 45,
        "Sinh 45 tình huống vi phạm kỷ luật lao động (Điều 124 BLLĐ 2019), vi phạm hành chính giao thông/môi trường, và trường hợp loại trừ trách nhiệm pháp lý (tình thế cấp thiết, sự kiện bất ngờ, mất năng lực nhận thức Điều 21 BLHS)."
    ),
    (
        "TRUE_FALSE", "tf_civil_capacity", 45,
        "Sinh 45 câu nhận định Đúng/Sai bẫy tinh tế về năng lực pháp luật dân sự (Điều 16, 17 BLDS 2015), năng lực hành vi dân sự (Điều 19, 20, 21, 22, 23 BLDS 2015 — phân biệt rõ các mốc dưới 6, đủ 6 đến dưới 15, đủ 15 đến dưới 18), "
        "giao dịch dân sự vô hiệu, hình thức giao dịch (Điều 117, 119 BLDS 2015)."
    ),
    (
        "TRUE_FALSE", "tf_labor_inherit_crim", 45,
        "Sinh 45 câu nhận định Đúng/Sai về hợp đồng lao động (Điều 14, 18, 20, 145, 162 BLLĐ 2019 — trường hợp dưới 1 tháng vẫn bắt buộc bằng văn bản), "
        "thừa kế (Điều 613, 620, 621, 644, 651, 652 BLDS 2015), tuổi chịu TNHS & hình phạt (Điều 9, 12, 40, 91 BLHS 2015), đăng ký kết hôn (Điều 17 LHT 2014)."
    ),
    (
        "TRUE_FALSE", "tf_theory_qppl", 40,
        "Sinh 40 câu nhận định Đúng/Sai về lý luận nhà nước pháp luật (sự biến pháp lý vs hành vi pháp lý, mọi quy tắc xử sự có phải QPPL không, mọi VPPL đều là tội phạm, cơ cấu 3 bộ phận QPPL có luôn xuất hiện trong một điều luật, cách dẫn điều không chia khoản như Điều 19 BLDS 2015)."
    ),
    (
        "SLOT_JSON_INHERIT", "slot_inherit_diverse", 80,
        "Sinh 80 đề bài chia thừa kế tự nhiên đa dạng theo BLDS 2015 (KHÔNG có ghi chú hướng dẫn, viết như đề thi thật), bao gồm đều: "
        "(a) tài sản chung vợ chồng + tài sản riêng + nợ riêng/mai táng; (b) di chúc cho số tiền cụ thể VND + phần còn lại chia theo luật; "
        "(c) con chết trước có cháu thế vị (Điều 652); (d) người thừa kế không đặt tên ('vợ và hai con', 'cha mẹ còn sống'); "
        "(e) vợ đang mang thai (Điều 613); (f) di chúc cho anh/em ruột hoặc bạn ngoài, có người hưởng bắt buộc Điều 644."
    ),
]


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


def _is_leaked(question: str, blocked: List[Tuple[str, Set[str]]], threshold: float = 0.55) -> bool:
    norm = normalize_for_search(question)
    if not norm:
        return True
    q_words = set(norm.split())
    for b_norm, b_words in blocked:
        if norm == b_norm:
            return True
        if len(norm) > 28 and len(b_norm) > 28 and (norm in b_norm or b_norm in norm):
            return True
        if q_words and b_words:
            jaccard = len(q_words & b_words) / len(q_words | b_words)
            if jaccard >= threshold:
                return True
    return False


def _generate_questions_batch(
    mode: str,
    batch_tag: str,
    target_n: int,
    spec_prompt: str,
    blocked: List[Tuple[str, Set[str]]],
    used_norms: Set[str],
    cache_dir: Path,
) -> List[Dict[str, Any]]:
    cache_file = cache_dir / f"q_{batch_tag}.json"
    if cache_file.exists():
        cached = json.loads(cache_file.read_text(encoding="utf-8"))
        kept_cached: List[Dict[str, Any]] = []
        for it in cached:
            norm = normalize_for_search(it["question"])
            if norm not in used_norms and not _is_leaked(it["question"], blocked):
                used_norms.add(norm)
                kept_cached.append(it)
        if len(kept_cached) >= int(target_n * 0.7):
            print(f"[QGen {batch_tag}] loaded cache={len(kept_cached)}/{target_n}", flush=True)
            return kept_cached

    items: List[Dict[str, Any]] = []
    attempts = 0
    while len(items) < target_n and attempts < 4:
        attempts += 1
        need = min(30, target_n - len(items) + 5)
        sys_msg = (
            "Bạn là giảng viên ra đề môn Pháp luật Đại cương (ĐH Bách Khoa Đà Nẵng). "
            f"Hãy sinh đúng {need} câu hỏi thi tự nhiên, đa dạng văn phong, KHÔNG lặp lại cùng một mở đầu, "
            "KHÔNG đánh số 'Câu 1:', 'Câu 2:'. Trả về DUY NHẤT 1 JSON array gồm các chuỗi câu hỏi: [\"...\", \"...\"]."
        )
        try:
            res = call_9router(
                [{"role": "system", "content": sys_msg}, {"role": "user", "content": spec_prompt}],
                models=M5_TEACHER_MODELS,
                temperature=0.65,
                max_tokens=3600,
                timeout_sec=120.0,
            )
            raw = res["content"].strip()
            s, e = raw.find("["), raw.rfind("]")
            if s != -1 and e != -1 and e > s:
                arr = json.loads(raw[s : e + 1])
                for q in arr:
                    if not isinstance(q, str):
                        continue
                    q_clean = re.sub(r"^\s*(?:Câu|Bài)\s*\d+\s*[:.)\-]\s*", "", q.strip(), flags=re.IGNORECASE)
                    if len(q_clean) < 28 or len(q_clean) > 1400:
                        continue
                    with _LOCK:
                        norm = normalize_for_search(q_clean)
                        if norm in used_norms or _is_leaked(q_clean, blocked):
                            continue
                        used_norms.add(norm)
                    items.append({"id": f"M5_{batch_tag}_{len(items)+1:03d}", "mode": mode, "question": q_clean})
                    if len(items) >= target_n:
                        break
        except Exception as exc:
            print(f"[QGen {batch_tag} try={attempts}] warning: {exc}", flush=True)
    cache_file.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[QGen {batch_tag}] generated={len(items)}/{target_n}", flush=True)
    return items


_ALIAS_SLOT_INH_KEYS = frozenset({
    "decedent_name",
    "separate_asset_vnd",
    "joint_asset_vnd",
    "personal_debt_vnd",
    "funeral_cost_vnd",
    "has_will",
})


def _canonical_slot_inh_dict(parsed: _LLMInheritanceSlots) -> Dict[str, Any]:
    raw = parsed.model_dump(mode="json")
    return {k: v for k, v in raw.items() if k not in _ALIAS_SLOT_INH_KEYS}


def _distill_one(
    item: Dict[str, Any],
    rag: RAGPipelineV2,
    store: CorpusStore,
    idx: int = 0,
) -> Tuple[Optional[Dict[str, Any]], str]:
    mode_str = item["mode"]
    q = item["question"]
    rotated_models = (
        ("combo-quan-su-strategic", "combo-red-teamer-audit", "combo-worker-code", "api-gemini/models/gemma-4-26b-a4b-it")
        if idx % 2 == 0
        else ("combo-red-teamer-audit", "combo-worker-code", "combo-quan-su-strategic", "api-gemini/models/gemma-4-26b-a4b-it")
    )

    if mode_str == "SLOT_JSON_INHERIT":
        try:
            res = call_9router(
                [{"role": "system", "content": _SLOT_INH_SYSTEM_PROMPT}, {"role": "user", "content": q}],
                models=rotated_models,
                temperature=0.0,
                max_tokens=800,
                timeout_sec=60.0,
            )
            parsed = _LLMInheritanceSlots.model_validate(_extract_json_block(res["content"]))
            if not parsed.heirs:
                return None, "slot_empty"
            clean_json = json.dumps(_canonical_slot_inh_dict(parsed), ensure_ascii=False)
            return {
                "id": item["id"],
                "mode": "SLOT_JSON_INHERIT",
                "source": "m5_slot_inherit",
                "question": q,
                "messages": [
                    {"role": "system", "content": _SLOT_INH_SYSTEM_PROMPT},
                    {"role": "user", "content": q},
                    {"role": "assistant", "content": clean_json},
                ],
            }, "kept"
        except Exception:
            return None, "slot_error"

    mode = ArchetypeMode(mode_str)
    bundle = rag.retrieve(q, mode=mode, top_k=5)
    if bundle.abstain.should_abstain:
        return None, "abstained"

    msgs = build_messages(
        query=q,
        mode=mode,
        evidence_bundle=bundle,
        symbolic_anchor=None,
    )
    allowed_ids = [d.doc_id for d in bundle.evidence]
    teacher_msgs = [
        {
            "role": "system",
            "content": (
                msgs[0]["content"]
                + "\n\n[YÊU CẦU CHẤT LƯỢNG CAO NHẤT]\n"
                "- Trả lời súc tích, đầy đủ ý chính theo barem trong khoảng 400–750 từ.\n"
                "- Viện dẫn ĐẦY ĐỦ các điều luật liên quan có trong [CĂN CỨ PHÁP LÝ & GIÁO TRÌNH TRUY XUẤT], "
                "tuyệt đối KHÔNG bịa thêm điều luật ngoài ngữ cảnh, KHÔNG nhầm khoản liền kề."
            ),
        },
        msgs[1],
    ]
    try:
        res = call_9router(
            teacher_msgs,
            models=rotated_models,
            temperature=0.15,
            max_tokens=1200,
            timeout_sec=90.0,
        )
        ans = (res["content"] or "").strip()
        if len(ans) < 160 or len(ans) > 8500:
            return None, "too_long"
        defects = inspect_answer_defects(
            ans,
            mode=mode.value,
            store=store,
            abstained=False,
            allowed_doc_ids=allowed_ids,
        )
        if defects["unverified_citations"]:
            return None, "unverified"
        if defects["barem_issues"]:
            return None, "barem"
        total_chars = sum(len(m["content"]) for m in msgs) + len(ans)
        if total_chars > 16500:
            return None, "too_long"
        return {
            "id": item["id"],
            "mode": mode.value,
            "source": "m5_teacher_distill",
            "question": q,
            "messages": [msgs[0], msgs[1], {"role": "assistant", "content": ans}],
        }, "kept"
    except Exception:
        return None, "error"


def main() -> None:
    parser = argparse.ArgumentParser(description="Build clean zero-leakage M5 SFT dataset")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--skip-qgen", action="store_true")
    parser.add_argument("--hybrid-rag", action="store_true", help="Enable BgeM3Encoder + BgeRerankerV2M3 (recommended on GPU)")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cache_dir = OUT_DIR / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    blocked = _load_eval_blocklist()
    used_norms: Set[str] = set()

    # 1. Generate diverse targeted questions (parallelized across batches)
    all_questions: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(6, len(_QUESTION_SPECS))) as q_ex:
        q_futs = [
            q_ex.submit(
                _generate_questions_batch,
                mode,
                batch_tag,
                target_n,
                spec_prompt,
                blocked,
                used_norms,
                cache_dir,
            )
            for mode, batch_tag, target_n, spec_prompt in _QUESTION_SPECS
        ]
        for fut in as_completed(q_futs):
            all_questions.extend(fut.result())
    print(f"[M5] Total new unique non-leaked questions: {len(all_questions)}", flush=True)

    # 2. Distill with Hybrid RAG + Barem + Citation Gate (checkpointed)
    distill_ckpt = cache_dir / "distilled_m5.jsonl"
    done_ids: Set[str] = set()
    distilled_rows: List[Dict[str, Any]] = []
    if distill_ckpt.exists():
        with distill_ckpt.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    row = json.loads(line)
                    done_ids.add(row["id"])
                    distilled_rows.append(row)
        print(f"[M5] Resumed distilled rows from checkpoint: {len(distilled_rows)}", flush=True)

    pending = [q for q in all_questions if q["id"] not in done_ids]
    if pending:
        store = CorpusStore(DB_PATH)
        dense_idx = DenseIndex.load(INDEX_DIR, store.corpus_sha256)
        encoder = None
        reranker = None
        if args.hybrid_rag:
            from VietLawAssist_Cloud_V2.rag.dense_index import BgeM3Encoder
            from VietLawAssist_Cloud_V2.rag.reranker import BgeRerankerV2M3
            encoder = BgeM3Encoder()
            reranker = BgeRerankerV2M3()
        rag = RAGPipelineV2(store, dense_index=dense_idx, encoder=encoder, reranker=reranker)
        kept_new = 0
        drop_counts: Counter[str] = Counter()
        with distill_ckpt.open("a", encoding="utf-8") as fout:
            with ThreadPoolExecutor(max_workers=args.workers) as ex:
                futs = {ex.submit(_distill_one, item, rag, store, idx): item for idx, item in enumerate(pending)}
                for i, fut in enumerate(as_completed(futs), 1):
                    row, reason = fut.result()
                    drop_counts[reason] += 1
                    if row is not None:
                        with _LOCK:
                            fout.write(json.dumps(row, ensure_ascii=False) + "\n")
                            fout.flush()
                            distilled_rows.append(row)
                            kept_new += 1
                    if i % 40 == 0 or i == len(pending):
                        print(
                            f"[Distill] {i}/{len(pending)} processed, kept_new={kept_new}, "
                            f"total={len(distilled_rows)}, stats={dict(drop_counts)}",
                            flush=True,
                        )
        store.close()

    # 3. Merge with curated de-templated M4 carry-over (<= 40% when distilled >= 400, prefix cap <= 5, >= 20 SLOT_JSON_AGE)
    rng = random.Random(20261224)
    carry_pool: List[Dict[str, Any]] = []
    slot_age_pool: List[Dict[str, Any]] = []
    seen_q_norms: Set[str] = {normalize_for_search(r.get("question") or r["messages"][-2]["content"]) for r in distilled_rows}
    prefix_counts: Counter[str] = Counter()

    for m4_file in (M4_DIR / "sft_m4_v2_polish.jsonl", M4_DIR / "sft_m4_train.jsonl"):
        if not m4_file.exists():
            continue
        with m4_file.open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                row = json.loads(line)
                msgs = row.get("messages") or []
                if len(msgs) < 3:
                    continue
                q_text = row.get("question") or msgs[-2]["content"]
                q_norm = normalize_for_search(q_text)
                if not q_norm or q_norm in seen_q_norms or _is_leaked(q_text, blocked):
                    continue
                total_chars = sum(len(m.get("content", "")) for m in msgs)
                if total_chars > 16500:
                    continue
                if row.get("mode") == "SLOT_JSON_AGE":
                    seen_q_norms.add(q_norm)
                    slot_age_pool.append(row)
                    continue
                prefix = q_norm[:48]
                if prefix_counts[prefix] >= 5:
                    continue
                prefix_counts[prefix] += 1
                seen_q_norms.add(q_norm)
                carry_pool.append(row)

    rng.shuffle(carry_pool)
    rng.shuffle(slot_age_pool)
    reserved_slot_age = slot_age_pool[:25]
    max_carry = int(len(distilled_rows) * (0.40 / 0.60)) if len(distilled_rows) >= 400 else 800
    carry_selected = reserved_slot_age + carry_pool[: max(0, max_carry - len(reserved_slot_age))]

    combined = distilled_rows + carry_selected
    rng.shuffle(combined)

    # Stratified split: ~120 val, rest train
    by_mode: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in combined:
        by_mode[str(r.get("mode") or "OTHER")].append(r)

    val_rows: List[Dict[str, Any]] = []
    train_rows: List[Dict[str, Any]] = []
    for mode_k, group in sorted(by_mode.items()):
        n_val = max(2, min(14, round(len(group) * 0.06)))
        val_rows.extend(group[:n_val])
        train_rows.extend(group[n_val:])

    rng.shuffle(train_rows)
    rng.shuffle(val_rows)

    train_out = OUT_DIR / "sft_m5_train.jsonl"
    val_out = OUT_DIR / "sft_m5_val.jsonl"
    with train_out.open("w", encoding="utf-8") as f:
        for r in train_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with val_out.open("w", encoding="utf-8") as f:
        for r in val_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # Final leakage verification
    leak_hits = 0
    for r in train_rows + val_rows:
        q_t = r.get("question") or r["messages"][-2]["content"]
        if _is_leaked(q_t, blocked, threshold=0.65):
            leak_hits += 1

    print("\n=== M5 DATASET READY ===", flush=True)
    print(f"New distilled rows: {len(distilled_rows)}", flush=True)
    print(f"Curated carry-over: {len(carry_selected)}", flush=True)
    print(f"Train total: {len(train_rows)} -> {train_out}", flush=True)
    print(f"Val total:   {len(val_rows)} -> {val_out}", flush=True)
    print(f"Leakage hits (Jaccard>=0.65 / substr / exact vs blind40+holdout+QA50): {leak_hits}", flush=True)
    print("Train mode distribution:", dict(Counter(r.get("mode", "UNK") for r in train_rows)), flush=True)


if __name__ == "__main__":
    main()
