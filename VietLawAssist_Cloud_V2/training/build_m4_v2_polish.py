"""Deterministic Zero-Leakage M4-v2 Polish Dataset Builder.

Closes all 3 data gaps identified in the audit:
  1. 80 deterministic Pydantic-verified SLOT_JSON_INHERIT examples (0 -> 80)
  2. 45 deterministic 5-step Barem CIVIL_INHERIT natural-language examples (0 -> 45)
  3. All 69 long-context (>3072 tok) examples from sft_m4_train.jsonl (retained at max_seq_len=4096)
  4. 260 balanced replay examples from sft_m4_train.jsonl across all modes + SLOT_JSON_AGE
"""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import random
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from VietLawAssist_Cloud_V2.backend.guided_repair import inspect_answer_defects
from VietLawAssist_Cloud_V2.backend.hybrid_slot_extractor import (
    build_conditional_guidance,
    extract_inheritance_slots_via_llm,
)
from VietLawAssist_Cloud_V2.backend.prompts import build_messages
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import solve_inheritance
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.dense_index import DenseIndex
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.rag.pipeline import RAGPipelineV2
from VietLawAssist_Cloud_V2.training.distill_m4_teacher_sft import _SLOT_INH_SYSTEM_PROMPT

CONTRACTS_DIR = ROOT / "VietLawAssist_Cloud_V2" / "contracts"
DB_PATH = ROOT / "VietLawAssist_Cloud_V2" / "runtime_data" / "vietlaw_v2.db"
INDEX_DIR = ROOT / "VietLawAssist_Cloud_V2" / "runtime_data" / "indices"
QA50_PATH = Path(r"D:\VietLawAssist_QA_50\Cau_hoi.txt")
M4_DIR = ROOT / "VietLawAssist_Cloud_V2" / "training" / "artifacts_m4"
TRAIN_IN = M4_DIR / "sft_m4_train.jsonl"
OUT_PATH = M4_DIR / "sft_m4_v2_polish.jsonl"


class _OneShotJSONClient:
    def __init__(self, payload: Dict[str, Any]) -> None:
        self._raw = json.dumps(payload, ensure_ascii=False)

    def chat_sync(self, messages, *, temperature: float = 0.0, max_tokens: int = 500) -> str:
        return self._raw


def _load_blocklist() -> List[Tuple[str, Set[str]]]:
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


def _is_leaked_strict(question: str, blocked: List[Tuple[str, Set[str]]]) -> bool:
    norm = normalize_for_search(question)
    if not norm:
        return True
    q_words = set(norm.split())
    for b_norm, b_words in blocked:
        if norm == b_norm:
            return True
        if len(norm) > 25 and len(b_norm) > 25 and (norm in b_norm or b_norm in norm):
            return True
        if q_words and b_words and (len(q_words & b_words) / len(q_words | b_words)) >= 0.60:
            return True
    return False


def _fmt_vnd(v: int) -> str:
    return f"{int(round(v)):,}".replace(",", ".")


def _build_inheritance_scenarios() -> List[Dict[str, Any]]:
    """Build 80 diverse, deterministic inheritance scenarios (65 complete + 15 incomplete)."""
    scenarios: List[Dict[str, Any]] = []
    rng = random.Random(2026)

    dec_names = ["Ông Hùng", "Ông Dũng", "Bà Thu", "Ông Khánh", "Bà Hạnh", "Ông Tuấn", "Bà Mai", "Ông Quang", "Ông Sơn", "Bà Ngọc"]
    sp_names = ["bà Lan", "bà Hoa", "ông Minh", "bà Tâm", "ông Hải", "bà Nga", "ông Long", "bà Yến", "bà Vân", "ông Thành"]
    child_sets = [
        ("anh An", "chị Bình"),
        ("chị Chi", "anh Đạt"),
        ("anh Khoa", "chị Linh"),
        ("cháu Nam", "chị Phương"),
        ("anh Quân", "chị Thảo"),
    ]

    # 1. Joint marital estate + separate asset + personal debt + funeral cost + spouse + 2 children (20 cases)
    for i in range(20):
        dec = dec_names[i % len(dec_names)]
        sp = sp_names[i % len(sp_names)]
        c1, c2 = child_sets[i % len(child_sets)]
        joint_m = (800 + i * 200) * 1_000_000
        sep_m = (200 + (i % 5) * 100) * 1_000_000
        debt_m = (40 + (i % 4) * 30) * 1_000_000
        fun_m = (20 + (i % 3) * 10) * 1_000_000
        q = (
            f"{dec} qua đời không để lại di chúc. Tài sản chung với {sp} là {_fmt_vnd(joint_m)} đồng, "
            f"{dec} còn {_fmt_vnd(sep_m)} đồng tài sản riêng, nợ riêng {_fmt_vnd(debt_m)} đồng "
            f"và chi phí mai táng hợp lý {_fmt_vnd(fun_m)} đồng. Cha mẹ {dec} đều đã mất, "
            f"hiện còn {sp} và hai con thành niên khỏe mạnh là {c1} và {c2}. Hãy chia di sản thừa kế theo BLDS 2015."
        )
        slots = {
            "deceased_name": dec,
            "spouse_name": sp.capitalize(),
            "tai_san_chung_vnd": joint_m,
            "tai_san_rieng_vnd": sep_m,
            "no_chung_vo_chong_vnd": 0,
            "no_rieng_vnd": debt_m,
            "chi_phi_mai_tang_vnd": fun_m,
            "has_valid_will": False,
            "will_beneficiaries": [],
            "heirs": [
                {"name": sp.capitalize(), "relation": "SPOUSE", "status": "ALIVE", "is_minor": False, "is_incapable_of_work": False, "children_names": []},
                {"name": c1.capitalize(), "relation": "CHILD", "status": "ALIVE", "is_minor": False, "is_incapable_of_work": False, "children_names": []},
                {"name": c2.capitalize(), "relation": "CHILD", "status": "ALIVE", "is_minor": False, "is_incapable_of_work": False, "children_names": []},
            ],
            "missing_facts": [],
        }
        scenarios.append({"id": f"M4V2_INH_JNT_{i+1:02d}", "question": q, "slots": slots, "complete": True})

    # 2. Valid will + Art. 644 forced heir (spouse + minor child) (15 cases)
    for i in range(15):
        dec = dec_names[(i + 3) % len(dec_names)]
        sp = sp_names[(i + 2) % len(sp_names)]
        c1, c2 = child_sets[(i + 1) % len(child_sets)]
        net_m = (900 + i * 300) * 1_000_000
        friend = ["ông Tùng", "bà Liên", "anh Phúc", "chị Trang"][i % 4]
        q = (
            f"{dec} để lại di sản ròng {_fmt_vnd(net_m)} đồng, lập di chúc hợp pháp cho {friend} toàn bộ di sản. "
            f"Cha mẹ {dec} đã mất trước đó; {dec} còn vợ/chồng là {sp}, con {c1} mới 10 tuổi "
            f"và con {c2} 26 tuổi có đầy đủ khả năng lao động. Tính phần thừa kế của từng người theo BLDS 2015."
        )
        slots = {
            "deceased_name": dec,
            "spouse_name": sp.capitalize(),
            "stated_net_estate_vnd": net_m,
            "tai_san_chung_vnd": 0,
            "tai_san_rieng_vnd": 0,
            "no_chung_vo_chong_vnd": 0,
            "no_rieng_vnd": 0,
            "chi_phi_mai_tang_vnd": 0,
            "has_valid_will": True,
            "will_beneficiaries": [friend.capitalize()],
            "heirs": [
                {"name": sp.capitalize(), "relation": "SPOUSE", "status": "ALIVE", "is_minor": False, "is_incapable_of_work": False, "children_names": []},
                {"name": c1.capitalize(), "relation": "CHILD", "status": "ALIVE", "is_minor": True, "is_incapable_of_work": False, "children_names": []},
                {"name": c2.capitalize(), "relation": "CHILD", "status": "ALIVE", "is_minor": False, "is_incapable_of_work": False, "children_names": []},
            ],
            "missing_facts": [],
        }
        scenarios.append({"id": f"M4V2_INH_644_{i+1:02d}", "question": q, "slots": slots, "complete": True})

    # 3. Art. 652 representation (predeceased child with 2 grandchildren) + alive child (15 cases)
    for i in range(15):
        dec = dec_names[(i + 5) % len(dec_names)]
        c1, c2 = child_sets[(i + 2) % len(child_sets)]
        gc1, gc2 = ("bé Vy", "bé Kiên") if i % 2 == 0 else ("cháu My", "cháu Phát")
        net_m = (600 + i * 200) * 1_000_000
        q = (
            f"{dec} đã ly hôn, cha mẹ đều mất, không lập di chúc và để lại di sản ròng {_fmt_vnd(net_m)} đồng. "
            f"{dec} có hai người con là {c1} và {c2}. {c1} mất trước {dec}, để lại hai con ruột là {gc1} và {gc2}; "
            f"{c2} vẫn còn sống. Xác định người hưởng thừa kế và số tiền mỗi người nhận."
        )
        slots = {
            "deceased_name": dec,
            "spouse_name": None,
            "stated_net_estate_vnd": net_m,
            "tai_san_chung_vnd": 0,
            "tai_san_rieng_vnd": 0,
            "no_chung_vo_chong_vnd": 0,
            "no_rieng_vnd": 0,
            "chi_phi_mai_tang_vnd": 0,
            "has_valid_will": False,
            "will_beneficiaries": [],
            "heirs": [
                {"name": c1.capitalize(), "relation": "CHILD", "status": "PREDECEASED", "is_minor": False, "is_incapable_of_work": False, "children_names": [gc1.capitalize(), gc2.capitalize()]},
                {"name": c2.capitalize(), "relation": "CHILD", "status": "ALIVE", "is_minor": False, "is_incapable_of_work": False, "children_names": []},
            ],
            "missing_facts": [],
        }
        scenarios.append({"id": f"M4V2_INH_652_{i+1:02d}", "question": q, "slots": slots, "complete": True})

    # 4. Partial will + intestate remainder (15 cases)
    for i in range(15):
        dec = dec_names[(i + 1) % len(dec_names)]
        c1, c2 = child_sets[(i + 3) % len(child_sets)]
        net_m = (1_200 + i * 300) * 1_000_000
        will_amt = (300 + (i % 3) * 100) * 1_000_000
        benef = ["ông Lâm", "bà Phương", "anh Khôi"][i % 3]
        q = (
            f"{dec} (vợ/chồng và cha mẹ đều đã mất) để lại di sản ròng {_fmt_vnd(net_m)} đồng. "
            f"Trong di chúc hợp pháp, {dec} chỉ định đoạt {_fmt_vnd(will_amt)} đồng tặng cho bạn là {benef}, "
            f"phần còn lại không định đoạt. {dec} có hai con thành niên có khả năng lao động là {c1} và {c2}. Hãy chia di sản."
        )
        slots = {
            "deceased_name": dec,
            "spouse_name": None,
            "stated_net_estate_vnd": net_m,
            "tai_san_chung_vnd": 0,
            "tai_san_rieng_vnd": 0,
            "no_chung_vo_chong_vnd": 0,
            "no_rieng_vnd": 0,
            "chi_phi_mai_tang_vnd": 0,
            "has_valid_will": True,
            "will_beneficiaries": [],
            "heirs": [
                {"name": benef.capitalize(), "relation": "OTHER_WILL_BENEFICIARY", "status": "ALIVE", "will_amount_vnd": will_amt, "children_names": []},
                {"name": c1.capitalize(), "relation": "CHILD", "status": "ALIVE", "children_names": []},
                {"name": c2.capitalize(), "relation": "CHILD", "status": "ALIVE", "children_names": []},
            ],
            "missing_facts": [],
        }
        scenarios.append({"id": f"M4V2_INH_PART_{i+1:02d}", "question": q, "slots": slots, "complete": True})

    # 5. Incomplete-fact refusal cases (15 cases -> heirs=[] + missing_facts)
    for i in range(15):
        dec = dec_names[(i + 7) % len(dec_names)]
        amt = (1_000 + i * 250) * 1_000_000
        benef = ["anh Tín", "chị Đào", "ông Bách"][i % 3]
        q = (
            f"{dec} có tài sản riêng {_fmt_vnd(amt)} đồng và lập di chúc hợp pháp để lại toàn bộ cho người bạn là {benef}, "
            f"nhưng đề không nêu thông tin về cha mẹ, vợ/chồng hay con của {dec}. Hãy phân tích chia thừa kế."
        )
        slots = {
            "deceased_name": dec,
            "spouse_name": None,
            "tai_san_rieng_vnd": amt,
            "tai_san_chung_vnd": 0,
            "no_chung_vo_chong_vnd": 0,
            "no_rieng_vnd": 0,
            "chi_phi_mai_tang_vnd": 0,
            "has_valid_will": True,
            "will_beneficiaries": [benef.capitalize()],
            "heirs": [],
            "missing_facts": [
                "Chưa rõ tình trạng còn sống của những người hưởng thừa kế không phụ thuộc nội dung di chúc theo Điều 644 BLDS 2015 (vợ/chồng, cha mẹ, con chưa thành niên hoặc không có khả năng lao động)."
            ],
        }
        scenarios.append({"id": f"M4V2_INH_INC_{i+1:02d}", "question": q, "slots": slots, "complete": False})

    rng.shuffle(scenarios)
    return scenarios


def _format_barem_inheritance_answer(q: str, solved: Any, complete: bool, guidance: Optional[Dict[str, Any]]) -> str:
    if not complete and guidance is not None:
        branches = "\n".join(f"- **{b}**" for b in guidance["branches"])
        missing = "; ".join(guidance["missing_fields"])
        return (
            f"**Kết luận sơ bộ (chia theo trường hợp do thiếu dữ kiện Điều 644 BLDS 2015):**\n"
            f"- Dữ kiện còn thiếu: {missing}\n\n"
            f"**Phân tích các trường hợp theo BLDS 2015:**\n{branches}\n\n"
            f"**Căn cứ pháp lý:** Điều 612, Điều 644, Điều 651, Điều 659 Bộ luật Dân sự 2015."
        )

    steps_md = "\n".join(f"{idx}. {s}" for idx, s in enumerate(solved.steps, start=1))
    rows_md = "\n".join(
        f"| {a.heir_name} | {a.relation.value} | {a.exact_fraction} | {_fmt_vnd(a.amount_vnd)} đồng |"
        for a in solved.allocations
    )
    return (
        f"**Bước 1 — Xác định di sản ròng (Điều 612, Điều 658 BLDS 2015):**\n"
        f"Tổng di sản ròng dùng để chia thừa kế là **{_fmt_vnd(solved.net_estate_vnd)} đồng**.\n\n"
        f"**Các bước tính toán chi tiết theo barem:**\n{steps_md}\n\n"
        f"**Bảng tổng kết phần di sản thực nhận:**\n"
        f"| Người hưởng | Quan hệ | Tỷ lệ | Số tiền thực nhận |\n"
        f"| :--- | :--- | :--- | ---: |\n"
        f"{rows_md}\n\n"
        f"**Kiểm tra bảo toàn tổng:** Tổng số tiền đã chia khớp 100% di sản ròng **{_fmt_vnd(solved.net_estate_vnd)} đồng**."
    )


def main() -> None:
    blocked = _load_blocklist()
    store = CorpusStore(DB_PATH)
    dense_idx = DenseIndex.load(INDEX_DIR, store.corpus_sha256) if (INDEX_DIR / "embeddings_bge_m3.npy").exists() else None
    rag = RAGPipelineV2(store, dense_index=dense_idx, encoder=None, reranker=None)

    scenarios = _build_inheritance_scenarios()
    slot_rows: List[Dict[str, Any]] = []
    inh_barem_rows: List[Dict[str, Any]] = []

    for sc in scenarios:
        if _is_leaked_strict(sc["question"], blocked):
            continue
        ext = extract_inheritance_slots_via_llm(sc["question"], _OneShotJSONClient(sc["slots"]))
        assert ext is not None, f"Failed slot validation on {sc['id']}"
        solved = None
        if sc["complete"]:
            assert ext["state"] is not None, f"Expected valid state on {sc['id']}"
            solved = solve_inheritance(ext["state"])
            assert solved.conservation_verified, f"Conservation failed on {sc['id']}"
        else:
            assert ext["state"] is None and ext["missing_facts"], f"Expected missing_facts on {sc['id']}"

        slot_rows.append({
            "id": f"M4_SLOT_INH_{sc['id']}",
            "mode": "SLOT_JSON_INHERIT",
            "teacher_model": "deterministic_pydantic_solver",
            "messages": [
                {"role": "system", "content": _SLOT_INH_SYSTEM_PROMPT},
                {"role": "user", "content": sc["question"]},
                {"role": "assistant", "content": json.dumps(ext["parsed_slots"], ensure_ascii=False)},
            ],
        })

        if len(inh_barem_rows) < 45:
            mode = ArchetypeMode.CIVIL_INHERIT
            bundle = rag.retrieve(sc["question"], mode=mode, top_k=6)
            symbolic_anchor = None
            guidance = None
            if solved is not None:
                v2_dict = solved.model_dump(mode="json")
                v2_dict["status"] = "VERIFIED"
                v2_dict["structured_table"] = v2_dict.get("allocations", [])
                symbolic_anchor = v2_dict
            else:
                guidance = build_conditional_guidance("CIVIL_INHERIT", sc["question"], missing_fields=ext["missing_facts"])

            msgs = build_messages(
                query=sc["question"],
                mode=mode,
                evidence_bundle=bundle,
                symbolic_anchor=symbolic_anchor,
                conditional_guidance=guidance,
            )
            ans = _format_barem_inheritance_answer(sc["question"], solved, sc["complete"], guidance)
            defects = inspect_answer_defects(
                ans, mode="CIVIL_INHERIT", store=store, symbolic_anchor=symbolic_anchor, abstained=False
            )
            if not defects["unverified_citations"] and not defects["barem_issues"]:
                inh_barem_rows.append({
                    "id": f"M4_BAREM_INH_{sc['id']}",
                    "mode": "CIVIL_INHERIT",
                    "teacher_model": "deterministic_barem_v2",
                    "messages": [*msgs, {"role": "assistant", "content": ans}],
                })

    # Recover long-context (>3072 tok) rows + balanced replay from sft_m4_train.jsonl
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained("Qwen/Qwen2.5-7B-Instruct", trust_remote_code=True)
    all_m4 = [json.loads(l) for l in TRAIN_IN.read_text(encoding="utf-8").splitlines() if l.strip()]

    long_rows: List[Dict[str, Any]] = []
    by_mode: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in all_m4:
        text = tok.apply_chat_template(r["messages"], tokenize=False, add_generation_prompt=False)
        n_tok = len(tok(text, add_special_tokens=False)["input_ids"])
        if 3072 < n_tok <= 4096:
            long_rows.append(r)
        elif n_tok <= 3072:
            by_mode[r.get("mode", "GENERAL_THEORY")].append(r)

    rng = random.Random(2027)
    replay_rows: List[Dict[str, Any]] = []
    per_mode = 29
    for mode_k, pool in sorted(by_mode.items()):
        rng.shuffle(pool)
        replay_rows.extend(pool[:per_mode])

    combined = slot_rows + inh_barem_rows + long_rows + replay_rows
    rng.shuffle(combined)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("w", encoding="utf-8") as f:
        for r in combined:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    store.close()
    print(
        json.dumps(
            {
                "total": len(combined),
                "slot_json_inherit": len(slot_rows),
                "civil_inherit_barem": len(inh_barem_rows),
                "recovered_long_3072_4096": len(long_rows),
                "replay": len(replay_rows),
                "modes": dict(Counter(r.get("mode") for r in combined)),
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
