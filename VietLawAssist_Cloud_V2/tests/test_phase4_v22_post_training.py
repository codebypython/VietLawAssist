"""Comprehensive Verification Suite for Post-Training v2.2 (Wave 2: Multi-Task, 9-Gate Audit, SFT, Harvester, RPO+DPO, Exporter & 4 Notebooks)."""

from __future__ import annotations

import ast
import base64
import copy
import hashlib
import json
from pathlib import Path
import re
import shutil
import types
import zipfile
import zlib
from typing import Any, Dict, List

import pytest
import torch
from peft import LoraConfig, PeftModel, get_peft_model
from transformers import Qwen2Config, Qwen2ForCausalLM, TrainerControl, TrainerState, TrainingArguments

from VietLawAssist_Cloud_V2.backend.prompts import (
    _MODE_RUBRICS,
    build_slot_extraction_messages,
)
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import build_symbolic_anchor
from VietLawAssist_Cloud_V2.contracts.solver_models import (
    ArchetypeMode,
    CriminalAgeInput,
    HeirRelation,
    InheritanceCaseState,
)
from VietLawAssist_Cloud_V2.eval.freeze_holdout import DEFAULT_DB_PATH, DEFAULT_HOLDOUT_PATH, DEFAULT_SHA_PATH
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import solve_criminal_age
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance
from VietLawAssist_Cloud_V2.training import (
    audit_training_data,
    compile_human_llm_seeds,
    export_gguf_awq_v2,
    harvest_on_policy_c3b,
    train_dpo_v2,
    train_raft_sft_v2,
)

_CLOUD_V2_ROOT = Path(__file__).resolve().parent.parent
_TRAINING_DIR = _CLOUD_V2_ROOT / "training"
_GUIDE_PATH = _TRAINING_DIR / "PHASE_4B_KAGGLE_GUIDE.md"
_EMOJI_RE = re.compile("[\U0001F300-\U0001F9FF\U0001FA00-\U0001FAFF\u2600-\u27BF]", flags=re.UNICODE)


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
        newline="\n",
    )


def _clone_dataset_dir(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("train_sft_v2.jsonl", "val_sft_v2.jsonl", "train_dpo_v2.jsonl", "val_dpo_v2.jsonl", "dataset_manifest.json"):
        if (src / name).exists():
            shutil.copy2(src / name, dst / name)


def _run_v22_audit(ds_dir: Path, **overrides: Any) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {
        "sft_train_path": ds_dir / "train_sft_v2.jsonl",
        "sft_val_path": ds_dir / "val_sft_v2.jsonl",
        "dpo_train_path": ds_dir / "train_dpo_v2.jsonl",
        "dpo_val_path": ds_dir / "val_dpo_v2.jsonl",
        "db_path": DEFAULT_DB_PATH,
        "holdout_path": DEFAULT_HOLDOUT_PATH,
        "sha_path": DEFAULT_SHA_PATH,
    }
    kwargs.update(overrides)
    return audit_training_data.audit_datasets_v22(**kwargs)


def _build_v22_seed_corpus() -> List[Dict[str, Any]]:
    """Build deterministic multi-task v2.2 raw seeds (Task A + 4-style Task B + disjoint DPO)."""
    seeds: List[Dict[str, Any]] = [
        # --- Task A (SLOT_EXTRACT) SFT: Order 1, Order 2, Art. 622, CriminalAge Art. 417 ---
        {
            "id": "V22_TA_INH_01",
            "seed_type": "sft",
            "task_type": "SLOT_EXTRACT",
            "target_schema": "InheritanceCaseState",
            "mode": "CIVIL_INHERIT",
            "scenario_family_id": "v22_ta_inh_ord1_lam",
            "question": "Ông Lâm và bà Chi có tài sản chung 1,000,000,000 đồng, tài sản riêng ông Lâm 100,000,000 đồng, không nợ. Ông Lâm qua đời không lập di chúc; vợ là bà Chi và con trai là anh Huy (26 tuổi) còn sống.",
            "case_state": {
                "deceased_name": "Ông Lâm",
                "spouse_name": "Bà Chi",
                "tai_san_chung_vnd": 1_000_000_000,
                "tai_san_rieng_vnd": 100_000_000,
                "no_chung_vo_chong_vnd": 0,
                "no_rieng_vnd": 0,
                "chi_phi_mai_tang_vnd": 0,
                "has_valid_will": False,
                "heirs": [
                    {"id": "sp", "name": "Bà Chi", "relation": "SPOUSE"},
                    {"id": "c1", "name": "Anh Huy", "relation": "CHILD", "age": 26},
                ],
            },
        },
        {
            "id": "V22_TA_INH_ORD2",
            "seed_type": "sft",
            "task_type": "SLOT_EXTRACT",
            "target_schema": "InheritanceCaseState",
            "mode": "CIVIL_INHERIT",
            "scenario_family_id": "v22_ta_inh_ord2_quang",
            "question": "Ông Quang (độc thân, không có con, cha mẹ đều đã mất trước) để lại tài sản riêng 800,000,000 đồng, không di chúc; người thân còn hai anh em ruột là ông Bình và bà Hoa.",
            "case_state": {
                "deceased_name": "Ông Quang",
                "spouse_name": None,
                "tai_san_chung_vnd": 0,
                "tai_san_rieng_vnd": 800_000_000,
                "no_chung_vo_chong_vnd": 0,
                "no_rieng_vnd": 0,
                "chi_phi_mai_tang_vnd": 0,
                "has_valid_will": False,
                "heirs": [
                    {"id": "s1", "name": "Ông Bình", "relation": "SIBLING"},
                    {"id": "s2", "name": "Bà Hoa", "relation": "SIBLING"},
                ],
            },
        },
        {
            "id": "V22_TA_INH_622",
            "seed_type": "sft",
            "task_type": "SLOT_EXTRACT",
            "target_schema": "InheritanceCaseState",
            "mode": "CIVIL_INHERIT",
            "scenario_family_id": "v22_ta_inh_622_tung",
            "question": "Ông Tùng sống độc thân có sổ tiết kiệm riêng 500,000,000 đồng, không có di chúc và không còn bất kỳ người thừa kế nào thuộc cả ba hàng thừa kế theo pháp luật.",
            "case_state": {
                "deceased_name": "Ông Tùng",
                "spouse_name": None,
                "tai_san_chung_vnd": 0,
                "tai_san_rieng_vnd": 500_000_000,
                "no_chung_vo_chong_vnd": 0,
                "no_rieng_vnd": 0,
                "chi_phi_mai_tang_vnd": 0,
                "has_valid_will": False,
                "heirs": [],
            },
        },
        {
            "id": "V22_TA_AGE_417",
            "seed_type": "sft",
            "task_type": "SLOT_EXTRACT",
            "target_schema": "CriminalAgeInput",
            "mode": "CRIMINAL_AGE",
            "scenario_family_id": "v22_ta_age_417_minh",
            "art_417_applied": True,
            "question": "Ngày 15/10/2025, Minh (chỉ xác định được sinh Quý 2 năm 2010) cố ý thực hiện hành vi cướp tài sản theo Điều 168 BLHS 2015 ở mức độ rất nghiêm trọng.",
            "age_input": {
                "subject_name": "Minh",
                "age_years": None,
                "offense_date": "2025-10-15",
                "birth_year": 2010,
                "birth_quarter": 2,
                "offense_name": "Tội cướp tài sản",
                "offense_article_blhs": 168,
                "severity": "VERY_SERIOUS",
                "is_intentional": True,
            },
        },
        # --- Task B SFT: CIVIL_INHERIT (3 distinct styles/topics, 1 PARTIAL_EXTRACTION) ---
        {
            "id": "V22_TB_INH_INT_01",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "ACADEMIC_DEDUCTIVE",
            "mode": "CIVIL_INHERIT",
            "scenario_family_id": "v22_tb_inh_int_an",
            "question": "Ông An và bà Mai tạo lập tài sản chung 1,600,000,000 đồng; ông An có tài sản riêng 200,000,000 đồng, chi phí mai táng 100,000,000 đồng. Ông An chết không để lại di chúc; hàng thừa kế gồm vợ là bà Mai và con trai là anh Dũng (28 tuổi). Chia thừa kế của ông An.",
            "case_state": {
                "deceased_name": "Ông An",
                "spouse_name": "Bà Mai",
                "tai_san_chung_vnd": 1_600_000_000,
                "tai_san_rieng_vnd": 200_000_000,
                "no_chung_vo_chong_vnd": 0,
                "no_rieng_vnd": 0,
                "chi_phi_mai_tang_vnd": 100_000_000,
                "has_valid_will": False,
                "heirs": [
                    {"id": "sp", "name": "Bà Mai", "relation": "SPOUSE"},
                    {"id": "c1", "name": "Anh Dũng", "relation": "CHILD", "age": 28},
                ],
            },
            "oracle_doc_ids": ["BLDS2015_D612", "BLDS2015_D615", "BLDS2015_D650", "BLDS2015_D651_K1", "BLDS2015_D651_K1_Pa", "BLDS2015_D658", "BLDS2015_D660"],
            "hard_distractor_ids": ["BLDS2015_D644", "BLDS2015_D652"],
            "think": "Trước hết tách đôi khối tài sản chung của vợ chồng ông An để nhập cùng tài sản riêng sau khi trừ chi phí mai táng theo Điều 612, Điều 615 và Điều 658 BLDS 2015. Khi chia đều cho hàng thừa kế thứ nhất tại Khoản 1 Điều 651 và Điều 660 BLDS 2015, loại trừ Điều 644 và Điều 652 vì không có di chúc và không có cháu thế vị.",
            "answer": (
                "### Hồ sơ phân chia di sản của Ông An theo pháp luật\n\n"
                "**Bước 1 (Xác định di sản ròng):** Phần sở hữu của Ông An trong tài sản chung là `1/2 * 1,600,000,000 = 800,000,000` đồng. "
                "Cộng tài sản riêng 200,000,000 đồng rồi khấu trừ 100,000,000 đồng mai táng theo Điều 612, Điều 615 và Điều 658 BLDS 2015 => Di sản ròng bằng **900,000,000 đồng**.\n\n"
                "**Bước 2 (Xác định hàng thừa kế):** Do Ông An không lập di chúc nên toàn bộ di sản áp dụng Điều 650 và Điểm a Khoản 1 Điều 651 BLDS 2015 cho hàng thừa kế thứ nhất gồm Bà Mai và Anh Dũng (`N = 2` suất).\n\n"
                "**Bước 3 (Xem xét di chúc):** Không tồn tại di chúc hợp pháp nên không phát sinh phân chia theo ý chí định đoạt.\n\n"
                "**Bước 4 (Kiểm tra kỷ phần bắt buộc):** Vì chia thuần theo pháp luật nên không phát sinh kỷ phần bắt buộc.\n\n"
                "**Bước 5 (Tổng kết theo Điều 660 BLDS 2015):**\n\n"
                "| Người thừa kế | Quan hệ | Tỷ lệ | Số tiền (VNĐ) |\n"
                "| :--- | :--- | :---: | ---: |\n"
                "| Bà Mai | Vợ | `1/2` | 450,000,000 |\n"
                "| Anh Dũng | Con trai | `1/2` | 450,000,000 |\n"
            ),
        },
        {
            "id": "V22_TB_INH_ORD2_02",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "LITIGATIVE_INDUCTIVE",
            "anchor_perturbation": "MISSING_HEIR",
            "mode": "CIVIL_INHERIT",
            "scenario_family_id": "v22_tb_inh_ord2_khoi",
            "question": "Ông Khôi độc thân, không có con, cha mẹ đã mất trước từ lâu, sở hữu tài sản riêng 700,000,000 đồng, không để lại di chúc; hàng thừa kế còn em trai là anh Tâm và em gái là chị Lan. Chia di sản của ông Khôi.",
            "case_state": {
                "deceased_name": "Ông Khôi",
                "spouse_name": None,
                "tai_san_chung_vnd": 0,
                "tai_san_rieng_vnd": 700_000_000,
                "no_chung_vo_chong_vnd": 0,
                "no_rieng_vnd": 0,
                "chi_phi_mai_tang_vnd": 0,
                "has_valid_will": False,
                "heirs": [
                    {"id": "s1", "name": "Anh Tâm", "relation": "SIBLING"},
                    {"id": "s2", "name": "Chị Lan", "relation": "SIBLING"},
                ],
            },
            "oracle_doc_ids": ["BLDS2015_D612", "BLDS2015_D650", "BLDS2015_D651_K1_Pb", "BLDS2015_D651_K2", "BLDS2015_D660"],
            "hard_distractor_ids": ["BLDS2015_D644", "BLDS2015_D652"],
            "think": "Đối chiếu bảng dữ kiện sơ bộ nhận thấy bị thiếu chị Lan (em gái ruột) nên phải bổ sung đầy đủ cả hai anh em ruột vào hàng thừa kế thứ hai theo Khoản 1 và Khoản 2 Điều 651 BLDS 2015, đồng thời loại trừ Điều 644 và Điều 652 vì chia không có di chúc.",
            "answer": (
                "### Giải quyết tranh chấp di sản của Ông Khôi tại hàng thừa kế thứ hai\n\n"
                "**Bước 1 (Di sản thực có):** Tài sản riêng duy nhất trị giá **700,000,000 đồng** theo Điều 612 BLDS 2015.\n\n"
                "**Bước 2 (Chuyển sang hàng thứ hai):** Vì không còn người nào ở hàng thứ nhất nên theo Điểm b Khoản 1 và Khoản 2 Điều 651 BLDS 2015, hai người em ruột là Anh Tâm và Chị Lan cùng hưởng ngang nhau.\n\n"
                "**Bước 3 (Phân tích di chúc):** Không phát sinh di chúc, toàn bộ áp dụng Điều 650 BLDS 2015.\n\n"
                "**Bước 4 (Kỷ phần bắt buộc):** Chia hoàn toàn theo luật định nên không phát sinh cơ chế kỷ phần bắt buộc.\n\n"
                "**Bước 5 (Bảng phân bổ theo Điều 660 BLDS 2015):**\n\n"
                "| Người thừa kế | Quan hệ | Tỷ lệ | Số tiền (VNĐ) |\n"
                "| :--- | :--- | :---: | ---: |\n"
                "| Anh Tâm | Em trai ruột | `1/2` | 350,000,000 |\n"
                "| Chị Lan | Em gái ruột | `1/2` | 350,000,000 |\n"
            ),
        },
        {
            "id": "V22_TB_INH_622_03",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "CONCISE_BULLET",
            "mode": "CIVIL_INHERIT",
            "scenario_family_id": "v22_tb_inh_622_hai",
            "question": "Ông Hải sống một mình với tài sản riêng 420,000,000 đồng, nợ riêng 20,000,000 đồng, không lập di chúc và hoàn toàn không còn bất kỳ thân nhân nào thuộc cả ba hàng thừa kế. Xác định hướng xử lý di sản của ông Hải.",
            "case_state": {
                "deceased_name": "Ông Hải",
                "spouse_name": None,
                "tai_san_chung_vnd": 0,
                "tai_san_rieng_vnd": 420_000_000,
                "no_chung_vo_chong_vnd": 0,
                "no_rieng_vnd": 20_000_000,
                "chi_phi_mai_tang_vnd": 0,
                "has_valid_will": False,
                "heirs": [],
            },
            "oracle_doc_ids": ["BLDS2015_D612", "BLDS2015_D615", "BLDS2015_D622", "BLDS2015_D650", "BLDS2015_D651"],
            "hard_distractor_ids": ["BLDS2015_D644", "BLDS2015_D660"],
            "think": "Kiểm tra thực trạng không còn người thừa kế thuộc cả ba hàng theo Điều 651 BLDS 2015, sau khi trừ nợ riêng theo Điều 615 thì phần di sản còn lại thuộc về Nhà nước theo Điều 622 BLDS 2015; loại trừ Điều 644 và Điều 660 vì không có người chia.",
            "answer": (
                "### Kết luận xử lý di sản không có người nhận của Ông Hải\n\n"
                "- **Bước 1:** Tài sản riêng 420,000,000 đồng trừ nghĩa vụ nợ riêng 20,000,000 đồng (Điều 612, Điều 615 BLDS 2015) còn **400,000,000 đồng**.\n"
                "- **Bước 2:** Rà soát cả ba hàng thừa kế tại Điều 651 BLDS 2015 ghi nhận không còn cá nhân nào còn sống.\n"
                "- **Bước 3:** Ông Hải không lập di chúc nên áp dụng Điều 650 BLDS 2015.\n"
                "- **Bước 4:** Không có di chúc nên không phát sinh kỷ phần bắt buộc.\n"
                "- **Bước 5:** Căn cứ Điều 622 BLDS 2015, toàn bộ di sản ròng **400,000,000 đồng** thuộc về **Nhà nước**.\n\n"
                "| Chủ thể tiếp nhận | Căn cứ | Giá trị (VNĐ) |\n"
                "| :--- | :--- | ---: |\n"
                "| Nhà nước CHXHCN Việt Nam | Điều 622 BLDS 2015 | 400,000,000 |\n"
            ),
        },
        # --- Task B SFT: CRIMINAL_AGE (1 OMITTED_ART417 partial anchor + 1 verified non-417) ---
        {
            "id": "V22_TB_AGE_417_01",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "HYPOTHESIS_PROOF",
            "anchor_perturbation": "OMITTED_ART417",
            "mode": "CRIMINAL_AGE",
            "scenario_family_id": "v22_tb_age_417_huy",
            "offense_date": "2025-07-10",
            "birth_year": 2010,
            "art_417_applied": True,
            "question": "Ngày 10/07/2025, Huy (chỉ xác định được sinh năm 2010, không rõ ngày và tháng sinh) dùng dao khống chế cướp xe máy theo Khoản 2 Điều 168 BLHS 2015 (tội phạm rất nghiêm trọng). Hỏi Huy có chịu trách nhiệm hình sự không?",
            "age_input": {
                "subject_name": "Huy",
                "age_years": 14.5243,
                "offense_name": "Tội cướp tài sản",
                "offense_article_blhs": 168,
                "severity": "VERY_SERIOUS",
                "is_intentional": True,
            },
            "oracle_doc_ids": ["BLTTHS2015_D417", "BLHS2015_D9", "BLHS2015_D12", "BLHS2015_D168"],
            "hard_distractor_ids": ["BLHS2015_D14", "BLHS2015_D15"],
            "think": "Dữ kiện neo bị thiếu Điều 417 BLTTHS 2015 khi Huy chỉ rõ năm sinh 2010, do đó cần bổ sung quy tắc lấy ngày 31/12/2010 tính tuổi 14.52 theo Điều 417 BLTTHS 2015, đối chiếu Điều 9 và Khoản 2 Điều 12 BLHS 2015 về Điều 168, đồng thời loại trừ Điều 14 BLHS 2015 về chuẩn bị phạm tội.",
            "answer": (
                "### Đánh giá trách nhiệm hình sự của Huy\n\n"
                "**Bước 1:** Do hồ sơ chỉ ghi sinh năm 2010 mà chưa rõ ngày tháng, áp dụng nguyên tắc có lợi tại Khoản 2 Điều 417 BLTTHS 2015 xác định ngày sinh là 31/12/2010, tính đến 10/07/2025 Huy đạt 14 tuổi 6 tháng (14.52 tuổi).\n\n"
                "**Bước 2:** Căn cứ Điều 9 BLHS 2015, hành vi theo Khoản 2 Điều 168 BLHS 2015 thuộc loại tội phạm rất nghiêm trọng.\n\n"
                "**Bước 3:** Theo Khoản 2 Điều 12 BLHS 2015, người từ đủ 14 đến dưới 16 tuổi chịu trách nhiệm về tội phạm rất nghiêm trọng do cố ý thuộc danh mục 28 điều luật, trong đó có Điều 168 BLHS 2015. Kết luận: Huy **phải chịu trách nhiệm hình sự**."
            ),
        },
        {
            "id": "V22_TB_AGE_FULL_02",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "ACADEMIC_DEDUCTIVE",
            "mode": "CRIMINAL_AGE",
            "scenario_family_id": "v22_tb_age_full_bao",
            "offense_date": "2025-08-20",
            "birth_year": 2010,
            "birth_month": 2,
            "birth_day": 10,
            "art_417_applied": False,
            "question": "Bảo sinh ngày 10/02/2010; ngày 20/08/2025 Bảo thực hiện hành vi lừa đảo chiếm đoạt tài sản theo Khoản 3 Điều 174 BLHS 2015 (tội phạm rất nghiêm trọng). Hỏi Bảo có chịu TNHS không?",
            "age_input": {
                "subject_name": "Bảo",
                "age_years": 15.5236,
                "offense_name": "Tội lừa đảo chiếm đoạt tài sản",
                "offense_article_blhs": 174,
                "severity": "VERY_SERIOUS",
                "is_intentional": True,
            },
            "oracle_doc_ids": ["BLHS2015_D9", "BLHS2015_D12", "BLHS2015_D174"],
            "hard_distractor_ids": ["BLTTHS2015_D417", "BLHS2015_D14"],
            "think": "Ngày sinh 10/02/2010 đã xác thực đầy đủ nên loại trừ Điều 417 BLTTHS 2015; đối chiếu Điều 9, Khoản 2 Điều 12 và Điều 174 BLHS 2015 thấy tội lừa đảo không nằm trong nhóm 28 tội danh ngoại lệ.",
            "answer": (
                "### Kết luận năng lực chịu trách nhiệm hình sự đối với Bảo\n\n"
                "**Bước 1:** Với ngày sinh chính xác 10/02/2010, tại thời điểm 20/08/2025 Bảo đã đủ 15 tuổi 6 tháng (thuộc khoảng từ đủ 14 đến dưới 16 tuổi).\n\n"
                "**Bước 2:** Phân loại theo Điều 9 BLHS 2015 thì Khoản 3 Điều 174 BLHS 2015 là tội phạm rất nghiêm trọng.\n\n"
                "**Bước 3:** Đối chiếu Khoản 2 Điều 12 BLHS 2015, tội lừa đảo chiếm đoạt tài sản không nằm trong danh sách 28 tội danh chịu truy cứu ở lứa tuổi 14 đến dưới 16. Do đó Bảo **không phải chịu trách nhiệm hình sự**."
            ),
        },
        # --- Task B SFT: VPPL_ELEMENTS (2 non-VPPL + 2 VPPL = 50% non-VPPL >= 25%) ---
        {
            "id": "V22_TB_VPPL_NON_01",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "ACADEMIC_DEDUCTIVE",
            "is_vppl": False,
            "mode": "VPPL_ELEMENTS",
            "scenario_family_id": "v22_tb_vppl_non_art20_son",
            "question": "Tối mưa lớn trên đường đèo, anh Sơn chạy xe tải đúng tốc độ và đúng phần đường thì gặp tảng đá bất ngờ sạt lở chắn ngang cách đầu xe 3 mét khiến anh đánh lái tránh và va chạm làm hư hỏng xe máy đỗ ven đường. Phân tích hành vi của anh Sơn.",
            "oracle_doc_ids": ["BLHS2015_D20", "TH_CH06_SEC02_EXCLUSIONS"],
            "hard_distractor_ids": ["BLHS2015_D128", "BLDS2015_D584"],
            "think": "Tình huống sạt lở đất bất ngờ tương ứng sự kiện bất ngờ tại Điều 20 BLHS 2015 và mục loại trừ trách nhiệm ở Giáo trình Chương 6; loại trừ Điều 128 và Điều 584 vì anh Sơn không hề có lỗi.",
            "answer": (
                "**Phần 1: Xác định tính chất VPPL**\n"
                "Anh Sơn thực hiện hành động điều khiển xe hợp lệ, không trái quy tắc giao thông và không có lỗi do sự kiện bất ngờ theo Điều 20 BLHS 2015 dù có năng lực bình thường. Vì vậy đây **không phải vi phạm pháp luật**.\n\n"
                "**Phần 2: Xem xét 4 yếu tố cấu thành**\n"
                "Mặt khách quan ghi nhận va chạm trong điều kiện đá lở đột ngột; Mặt chủ quan hoàn toàn không có lỗi cả về Lý trí (không thể thấy trước tảng đá sạt lở từ sườn núi) lẫn Ý chí (chủ động đánh lái hạn chế tổn thất); Chủ thể là anh Sơn đủ tuổi luật định; Khách thể là tài sản xe máy không bị xâm hại do hành vi có lỗi.\n\n"
                "**Phần 3: Kết luận phân loại**\n"
                "Không cấu thành VPPL theo Điều 20 BLHS 2015 và Giáo trình Chương 6."
            ),
        },
        {
            "id": "V22_TB_VPPL_NON_02",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "LITIGATIVE_INDUCTIVE",
            "is_vppl": False,
            "mode": "VPPL_ELEMENTS",
            "scenario_family_id": "v22_tb_vppl_non_art22_vinh",
            "question": "Đêm khuya tại tiệm tạp hóa, anh Vinh bị kẻ cướp dùng dao nhọn tấn công trực diện; anh Vinh vớ chiếc ghế gỗ gạt dao khiến tên cướp gãy xương cẳng tay rồi lập tức gọi công an. Hành vi của anh Vinh có phải VPPL không?",
            "oracle_doc_ids": ["BLHS2015_D22", "TH_CH06_SEC02_EXCLUSIONS"],
            "hard_distractor_ids": ["BLHS2015_D134", "BLHS2015_D23"],
            "think": "Hành động dùng ghế gỗ gạt dao khi đang bị đâm trực diện thỏa mãn phòng vệ chính đáng theo Điều 22 BLHS 2015 và Giáo trình Chương 6; loại trừ Điều 134 và Điều 23 BLHS 2015.",
            "answer": (
                "Đánh giá hành vi tự vệ của chủ tiệm tạp hóa.\n\n"
                "**Phần 1: Khẳng định dấu hiệu VPPL**\n"
                "Hành động cầm ghế gạt dao chống trả cuộc tấn công đang hiện hữu mang tính phòng vệ chính đáng theo Điều 22 BLHS 2015 nên không trái pháp luật và không có lỗi dù anh Vinh đủ năng lực nhận thức. Kết luận **không phải vi phạm pháp luật**.\n\n"
                "**Phần 2: Bốn phương diện cấu thành**\n"
                "Về Mặt khách quan diễn ra ban đêm tại tiệm tạp hóa với công cụ là ghế gỗ dừng đúng lúc mối nguy chấm dứt. Về Mặt chủ quan không mang lỗi: Lý trí nhận diện nguy cơ bị sát hại cần gạt đỡ tương xứng, Ý chí mong muốn tự bảo vệ chứ không trả thù. Chủ thể là anh Vinh trưởng thành; Khách thể không bị xâm phạm bất hợp pháp.\n\n"
                "**Phần 3: Xếp loại cuối cùng**\n"
                "Không phát sinh VPPL hình sự nhờ Điều 22 BLHS 2015."
            ),
        },
        {
            "id": "V22_TB_VPPL_YES_01",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "CONCISE_BULLET",
            "is_vppl": True,
            "mode": "VPPL_ELEMENTS",
            "scenario_family_id": "v22_tb_vppl_yes_129_nhi",
            "question": "Sáng 05/04/2025 tại phòng mổ, kỹ thuật viên Nhi (27 tuổi) bỏ qua bước kiểm tra ống dẫn oxy khiến bệnh nhân ngạt khí tử vong. Phân tích VPPL của Nhi.",
            "oracle_doc_ids": ["BLHS2015_D129", "BLHS2015_D11", "TH_CH05_SEC03_VPPL_FOUR_ELEMENTS"],
            "hard_distractor_ids": ["BLHS2015_D128", "BLHS2015_D123"],
            "think": "Kỹ thuật viên y tế vi phạm quy trình nghề nghiệp gây chết người phải đối chiếu Điều 129 và Điều 11 BLHS 2015 cùng Giáo trình Chương 5; loại trừ Điều 128 vì gắn quy tắc chuyên môn y khoa.",
            "answer": (
                "Tóm lược hồ sơ xử lý sai sót chuyên môn tại phòng mổ.\n\n"
                "**Phần 1:** Nhi thực hiện không hành động kiểm tra van oxy, trái luật Hình sự, mang lỗi vô ý do cẩu thả và có đầy đủ năng lực ở tuổi 27 => **là vi phạm pháp luật**.\n\n"
                "**Phần 2:**\n"
                "- Mặt khách quan: Sáng 05/04/2025 tại phòng mổ, bỏ sót kiểm tra dây dẫn gây ngạt tử vong.\n"
                "- Mặt chủ quan: Lỗi vô ý do cẩu thả (Điều 11 BLHS 2015); Lý trí không thấy trước hậu quả chết người dù nghĩa vụ nghề nghiệp buộc phải thấy; Ý chí chủ quan lơ là quy trình.\n"
                "- Chủ thể: Kỹ thuật viên Nhi (27 tuổi).\n"
                "- Khách thể: Quyền được bảo vệ tính mạng của bệnh nhân.\n\n"
                "**Phần 3:** Vi phạm pháp luật Hình sự theo Điều 129 BLHS 2015 (cùng Giáo trình Chương 5)."
            ),
        },
        {
            "id": "V22_TB_VPPL_YES_02",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "HYPOTHESIS_PROOF",
            "is_vppl": True,
            "mode": "VPPL_ELEMENTS",
            "scenario_family_id": "v22_tb_vppl_yes_173_dat",
            "question": "Chiều 11/09/2025 tại ký túc xá, Đạt (21 tuổi) lén phá khóa tủ lấy chiếc máy tính bảng trị giá 14,000,000 đồng của bạn cùng phòng đem bán. Phân tích VPPL của Đạt.",
            "oracle_doc_ids": ["BLHS2015_D173", "BLHS2015_D10", "TH_CH05_SEC03_VPPL_FOUR_ELEMENTS"],
            "hard_distractor_ids": ["BLHS2015_D175", "BLDS2015_D584"],
            "think": "Lén lút chiếm đoạt máy tính bảng là tội trộm cắp theo Điều 173 và lỗi cố ý trực tiếp Điều 10 BLHS 2015 trong Giáo trình Chương 5; loại trừ Điều 175 vì tài sản không được giao mượn trước.",
            "answer": (
                "Chứng minh cấu thành tội phạm tài sản tại ký túc xá.\n\n"
                "**Phần 1:** Đạt có hành động bẻ khóa lấy cắp tài sản, trái pháp luật Hình sự, có lỗi cố ý trực tiếp và đủ tuổi chịu trách nhiệm => **là vi phạm pháp luật**.\n\n"
                "**Phần 2:** Mặt khách quan ghi nhận thời điểm chiều 11/09/2025 tại ký túc xá với thiệt hại 14,000,000 đồng. Mặt chủ quan thể hiện lỗi cố ý trực tiếp theo Điều 10 BLHS 2015: Lý trí biết rõ hành vi trộm cắp bị cấm và hậu quả mất tài sản; Ý chí mong muốn chiếm đoạt để bán tiêu xài. Chủ thể là Đạt 21 tuổi; Khách thể là quyền sở hữu hợp pháp.\n\n"
                "**Phần 3:** Vi phạm pháp luật Hình sự về tội trộm cắp tài sản theo Điều 173 BLHS 2015."
            ),
        },
        # --- Task B SFT: QHPL_STRUCTURE (2 distinct prose samples) ---
        {
            "id": "V22_TB_QHPL_01",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "ACADEMIC_DEDUCTIVE",
            "mode": "QHPL_STRUCTURE",
            "scenario_family_id": "v22_tb_qhpl_sale_tung",
            "question": "Phân tích cơ cấu quan hệ pháp luật mua bán chiếc máy in giá 12,000,000 đồng giữa anh Tùng (30 tuổi, bình thường) và chị Vân (26 tuổi, bình thường).",
            "oracle_doc_ids": ["BLDS2015_D16", "BLDS2015_D20", "BLDS2015_D385"],
            "hard_distractor_ids": ["BLDS2015_D19", "BLDS2015_D463"],
            "think": "Xác định năng lực chủ thể của anh Tùng và chị Vân qua Điều 16 và Điều 20 BLDS 2015 cùng hợp đồng dân sự Điều 385; loại trừ Điều 19 vì cả hai đều đã thành niên.",
            "answer": (
                "Phân tích quan hệ hợp đồng mua bán máy in.\n\n"
                "**1. Chủ thể:** Anh Tùng (30 tuổi) và chị Vân (26 tuổi) đều có năng lực pháp luật dân sự (Điều 16 BLDS 2015) kết hợp năng lực hành vi dân sự đầy đủ (Điều 20 BLDS 2015) nên có năng lực chủ thể đầy đủ.\n\n"
                "**2. Nội dung:** Theo Điều 385 BLDS 2015, anh Tùng có quyền nhận máy in đúng chủng loại và nghĩa vụ trả 12,000,000 đồng; chị Vân có quyền thu tiền 12,000,000 đồng và nghĩa vụ bàn giao máy in.\n\n"
                "**3. Khách thể:** Chiếc máy in cùng khoản tiền thanh toán 12,000,000 đồng mà hai bên hướng tới."
            ),
        },
        {
            "id": "V22_TB_QHPL_02",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "LITIGATIVE_INDUCTIVE",
            "mode": "QHPL_STRUCTURE",
            "scenario_family_id": "v22_tb_qhpl_loan_phuc",
            "question": "Xác định 3 thành phần quan hệ pháp luật vay 60,000,000 đồng lãi suất 12%/năm trong 6 tháng giữa bà Phúc (45 tuổi) và anh Hoàng (32 tuổi).",
            "oracle_doc_ids": ["BLDS2015_D16", "BLDS2015_D20", "BLDS2015_D463", "BLDS2015_D468"],
            "hard_distractor_ids": ["BLDS2015_D19", "BLDS2015_D385"],
            "think": "Kiểm tra tư cách chủ thể theo Điều 16 và Điều 20 BLDS 2015 và điều khoản vay lãi suất hợp lệ dưới trần 20% theo Điều 463 và Điều 468; loại trừ Điều 19 vì không có người mất năng lực.",
            "answer": (
                "Cấu trúc quan hệ vay vốn dân sự giữa bà Phúc và anh Hoàng.\n\n"
                "**1. Chủ thể:** Bà Phúc và anh Hoàng đều mang năng lực pháp luật (Điều 16 BLDS 2015) cùng năng lực hành vi đầy đủ (Điều 20 BLDS 2015) dẫn đến năng lực chủ thể đầy đủ.\n\n"
                "**2. Nội dung:** Căn cứ Điều 463 và Điều 468 BLDS 2015, bà Phúc giữ nghĩa vụ giao 60,000,000 đồng và quyền đòi gốc lẫn lãi 12%/năm khi đáo hạn 6 tháng; anh Hoàng có quyền sử dụng vốn vay và nghĩa vụ hoàn trả đầy đủ.\n\n"
                "**3. Khách thể:** Số vốn gốc 60,000,000 đồng và lợi ích tiền lãi hợp pháp."
            ),
        },
        # --- Task B SFT: QPPL_STRUCTURE (2 distinct prose samples) ---
        {
            "id": "V22_TB_QPPL_01",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "CONCISE_BULLET",
            "mode": "QPPL_STRUCTURE",
            "scenario_family_id": "v22_tb_qppl_175",
            "question": "Phân tích ba yếu tố quy phạm pháp luật tại Khoản 1 Điều 175 Bộ luật Hình sự 2015 về tội lạm dụng tín nhiệm chiếm đoạt tài sản.",
            "oracle_doc_ids": ["BLHS2015_D175", "TH_CH04_SEC02_QPPL_EXPRESSION"],
            "hard_distractor_ids": ["BLHS2015_D173"],
            "think": "Áp dụng lý thuyết biểu hiện quy phạm hình sự có quy định ngầm tại Điều 175 BLHS 2015 và Giáo trình Chương 4; loại trừ Điều 173 về tội trộm cắp tài sản.",
            "answer": (
                "Cấu tạo quy phạm hình sự tại Khoản 1 Điều 175 BLHS 2015:\n\n"
                "- **Giả định:** Người nào vay, mượn, thuê tài sản của người khác rồi dùng thủ đoạn gian dối hoặc bỏ trốn để chiếm đoạt tài sản đó.\n"
                "- **Quy định:** Quy định (ngầm định): Cấm hành vi bội tín chiếm đoạt tài sản được giao hợp pháp qua hợp đồng.\n"
                "- **Chế tài:** Phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm theo Khoản 1 Điều 175 BLHS 2015."
            ),
        },
        {
            "id": "V22_TB_QPPL_02",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "HYPOTHESIS_PROOF",
            "mode": "QPPL_STRUCTURE",
            "scenario_family_id": "v22_tb_qppl_126",
            "question": "Phân tách cấu trúc quy phạm tại Khoản 1 Điều 126 Bộ luật Dân sự 2015 về giao dịch dân sự vô hiệu do bị nhầm lẫn.",
            "oracle_doc_ids": ["BLDS2015_D126", "TH_CH04_SEC01_QPPL_STRUCTURE"],
            "hard_distractor_ids": ["BLDS2015_D127"],
            "think": "Phân tách cấu trúc quy phạm dân sự khuyết chế tài trực tiếp tại Điều 126 BLDS 2015 và Giáo trình Chương 4; loại trừ Điều 127 về lừa dối, đe dọa, cưỡng ép.",
            "answer": (
                "Nhận diện ba thành tố quy phạm tại Khoản 1 Điều 126 BLDS 2015:\n\n"
                "1. **Giả định:** Khi giao dịch dân sự được xác lập có sự nhầm lẫn làm cho một bên hoặc các bên không đạt được mục đích của việc xác lập giao dịch.\n"
                "2. **Quy định:** Bên bị nhầm lẫn có quyền yêu cầu Tòa án tuyên bố giao dịch dân sự vô hiệu, trừ trường hợp quy định tại Khoản 2 Điều 126 BLDS 2015.\n"
                "3. **Chế tài:** Chế tài: Không quy định chế tài xử phạt hành chính hay hình sự trực tiếp ngay tại Khoản 1 Điều 126 BLDS 2015."
            ),
        },
        # --- Task B SFT: TRUE_FALSE (2 distinct prose samples) ---
        {
            "id": "V22_TB_TF_01",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "ACADEMIC_DEDUCTIVE",
            "mode": "TRUE_FALSE",
            "scenario_family_id": "v22_tb_tf_loan_cap",
            "question": "Nhận định đúng hay sai: Thỏa thuận lãi suất vay 30%/năm giữa hai cá nhân là hoàn toàn có hiệu lực theo Bộ luật Dân sự 2015.",
            "oracle_doc_ids": ["BLDS2015_D468"],
            "hard_distractor_ids": ["BLDS2015_D463"],
            "think": "Kiểm tra trần lãi suất 20%/năm tại Khoản 1 Điều 468 BLDS 2015 để bác bỏ nhận định 30%/năm; loại trừ Điều 463 chỉ định nghĩa hợp đồng vay.",
            "answer": (
                "**SAI.**\n\n"
                "**Căn cứ pháp lý:** Khoản 1 Điều 468 Bộ luật Dân sự 2015.\n\n"
                "**Giải thích bản chất:** Lãi suất vay theo thỏa thuận không được vượt quá 20%/năm, mọi phần vượt trần đều vô hiệu nếu luật khác không cho phép.\n\n"
                "**Phản ví dụ cụ thể:** Khi hai cá nhân ký giấy vay 30%/năm thì phần chênh 10%/năm vượt ngưỡng 20% sẽ không được Tòa án công nhận."
            ),
        },
        {
            "id": "V22_TB_TF_02",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "LITIGATIVE_INDUCTIVE",
            "mode": "TRUE_FALSE",
            "scenario_family_id": "v22_tb_tf_crime_class",
            "question": "Đúng hay sai với nhận định: Tội phạm có khung hình phạt cao nhất 12 năm tù được xếp vào loại tội phạm rất nghiêm trọng theo BLHS 2015.",
            "oracle_doc_ids": ["BLHS2015_D9"],
            "hard_distractor_ids": ["BLHS2015_D8"],
            "think": "Đối chiếu khung hình phạt trên 07 năm đến 15 năm tù tại Điều 9 BLHS 2015 để khẳng định đúng; loại trừ Điều 8 về khái niệm tội phạm chung.",
            "answer": (
                "**ĐÚNG.**\n\n"
                "**Căn cứ pháp lý:** Điểm c Khoản 1 Điều 9 Bộ luật Hình sự 2015.\n\n"
                "**Giải thích bản chất:** Khung hình phạt có mức tối đa từ trên 07 năm đến 15 năm tù tương ứng đúng phân nhóm tội phạm rất nghiêm trọng.\n\n"
                "**Trường hợp đối chiếu:** Mức trần 12 năm tù nằm giữa khoảng 7 đến 15 năm nên hoàn toàn chuẩn xác về phân loại tội phạm."
            ),
        },
        # --- Task B SFT: GENERAL_THEORY (2 distinct prose samples) ---
        {
            "id": "V22_TB_GT_01",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "CONCISE_BULLET",
            "mode": "GENERAL_THEORY",
            "scenario_family_id": "v22_tb_gt_state_nature",
            "question": "Phân tích hai thuộc tính bản chất giai cấp và xã hội của Nhà nước theo Giáo trình Pháp luật Đại cương.",
            "oracle_doc_ids": ["TH_CH01_SEC02_STATE_NATURE"],
            "hard_distractor_ids": ["TB_CH02_2.1.1_2.1.4"],
            "think": "Dùng nội dung Chương 1 Giáo trình Pháp luật Đại cương về bản chất Nhà nước; loại trừ tài liệu Chương 2 vốn bàn về thuộc tính pháp luật.",
            "answer": (
                "### Bản chất hai mặt của thiết chế Nhà nước (Giáo trình Chương 1)\n\n"
                "- **Phương diện giai cấp:** Bộ máy công quyền phục vụ trước hết cho lợi ích kinh tế và chính trị của giai cấp cầm quyền.\n"
                "- **Phương diện xã hội:** Đồng thời tổ chức dịch vụ công cộng, phòng chống thiên tai và bảo đảm an ninh chung cho toàn cộng đồng dân cư.\n"
                "- **Mối liên hệ:** Hai mặt luôn song hành và bổ trợ nhằm duy trì sự ổn định lâu dài của trật tự quản lý."
            ),
        },
        {
            "id": "V22_TB_GT_02",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "HYPOTHESIS_PROOF",
            "mode": "GENERAL_THEORY",
            "scenario_family_id": "v22_tb_gt_law_sources",
            "question": "So sánh ba nguồn pháp luật lịch sử gồm tập quán pháp, tiền lệ pháp và văn bản quy phạm pháp luật.",
            "oracle_doc_ids": ["TH_CH03_SEC04_LAW_SOURCES"],
            "hard_distractor_ids": ["TB_CH02_2.3.4_2.3.5"],
            "think": "Khai thác Chương 3 Giáo trình Pháp luật Đại cương phân biệt ba hình thức nguồn; loại trừ mục hiệu lực thời gian ở Chương 2.",
            "answer": (
                "### Hệ thống ba loại nguồn pháp luật cơ bản (Giáo trình Chương 3)\n\n"
                "1. **Tập quán pháp:** Phong tục truyền thống được cơ quan nhà nước thừa nhận nâng thành quy tắc bắt buộc chung.\n"
                "2. **Tiền lệ pháp:** Phán quyết của tòa án hoặc cơ quan thẩm quyền được áp dụng làm khuôn mẫu cho vụ án tương đồng.\n"
                "3. **Văn bản quy phạm pháp luật:** Hình thức thành văn giữ vai trò chủ đạo tại Việt Nam nhờ tính minh bạch và hệ thống."
            ),
        },
        # --- Task B SFT: FREE_CHAT (2 non-abstain + 2 ABSTAIN) ---
        {
            "id": "V22_TB_FC_01",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "ACADEMIC_DEDUCTIVE",
            "mode": "FREE_CHAT",
            "scenario_family_id": "v22_tb_fc_intent_d10",
            "question": "Làm sao phân biệt nhanh cố ý trực tiếp và cố ý gián tiếp khi làm bài tập Hình sự?",
            "oracle_doc_ids": ["BLHS2015_D10", "TH_CH05_SEC04_ERROR_CLASSIFICATION"],
            "hard_distractor_ids": ["BLHS2015_D11"],
            "think": "Đối chiếu Điều 10 BLHS 2015 và Chương 5 Giáo trình về lý trí và ý chí; loại trừ Điều 11 quy định về lỗi vô ý.",
            "answer": (
                "Để phân biệt hai hình thức lỗi cố ý tại Điều 10 BLHS 2015 và Giáo trình Chương 5:\n\n"
                "- **Điểm chung về Lý trí:** Người phạm tội đều biết rõ tính nguy hiểm và thấy trước hậu quả thiệt hại.\n"
                "- **Điểm khác biệt về Ý chí:** Cố ý trực tiếp là *mong muốn* hậu quả xảy ra, còn cố ý gián tiếp là không mong muốn nhưng có ý thức *để mặc* hậu quả."
            ),
        },
        {
            "id": "V22_TB_FC_02",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "writing_style": "LITIGATIVE_INDUCTIVE",
            "mode": "FREE_CHAT",
            "scenario_family_id": "v22_tb_fc_minor_d21",
            "question": "Người đủ 16 tuổi tự mua xe máy bằng tiền tiết kiệm có hợp pháp không theo BLDS 2015?",
            "oracle_doc_ids": ["BLDS2015_D21", "BLDS2015_D125"],
            "hard_distractor_ids": ["BLDS2015_D20"],
            "think": "Áp dụng Khoản 4 Điều 21 và Điều 125 BLDS 2015 về động sản phải đăng ký quyền sở hữu; loại trừ Điều 20 vốn áp dụng từ đủ 18 tuổi.",
            "answer": (
                "Cần lưu ý ngoại lệ đối với tài sản phải đăng ký quyền sở hữu:\n\n"
                "Theo Khoản 4 Điều 21 BLDS 2015, người từ đủ 15 đến dưới 18 tuổi chỉ tự xác lập giao dịch thông thường; xe máy là động sản phải đăng ký nên bắt buộc có sự đồng ý của người đại diện theo pháp luật, nếu thiếu có thể bị tuyên vô hiệu theo Điều 125 BLDS 2015."
            ),
        },
        {
            "id": "V22_TB_ABS_01",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "mode": "FREE_CHAT",
            "scenario_family_id": "v22_tb_abs_tax",
            "is_abstain": True,
            "abstain_reason": "ABSTAIN_OUT_OF_CORPUS_LAW",
            "missing_citations": ["Luật Thuế thu nhập doanh nghiệp"],
            "question": "Trình bày mức ưu đãi thuế thu nhập doanh nghiệp cho dự án công nghệ cao.",
            "answer": "**[TỪ CHỐI TRẢ LỜI — NGOÀI PHẠM VI CĂN CỨ XÁC THỰC]**\n\n- **Lý do:** Kho văn bản đóng băng hiện tại không chứa Luật Thuế thu nhập doanh nghiệp.\n- **Nguyên tắc:** Không tự suy đoán ngoài nguồn dữ liệu.",
        },
        {
            "id": "V22_TB_ABS_02",
            "seed_type": "sft",
            "task_type": "LEGAL_SYNTHESIS",
            "mode": "FREE_CHAT",
            "scenario_family_id": "v22_tb_abs_d999",
            "is_abstain": True,
            "abstain_reason": "ABSTAIN_MISSING_ARTICLE",
            "missing_citations": ["BLDS2015 Điều 999"],
            "question": "Phân tích nội dung quy định tại Điều 999 Bộ luật Dân sự 2015.",
            "answer": "**[TỪ CHỐI TRẢ LỜI — NGOÀI PHẠM VI CĂN CỨ XÁC THỰC]**\n\n- **Lý do:** Bộ luật Dân sự 2015 không có Điều 999 trong cơ sở dữ liệu.\n- **Nguyên tắc:** Hệ thống từ chối trả lời khi điều luật không tồn tại.",
        },
        # --- Disjoint DPO seeds (0% family overlap with SFT, 4 anchored + 2 unanchored -> 2/9 = 22.2% partial anchors) ---
        {
            "id": "V22_DPO_INH_01",
            "seed_type": "dpo",
            "task_type": "LEGAL_SYNTHESIS",
            "mode": "CIVIL_INHERIT",
            "scenario_family_id": "v22_dpo_fam_inh_loc",
            "error_category": "ANCHOR_DEFIANCE",
            "rejected_source": "llm_counterfactual",
            "question": "Ông Lộc và bà Thủy có tài sản chung 1,040,000,000 đồng, không nợ. Ông Lộc mất không di chúc; người thừa kế gồm bà Thủy và con gái là chị My (25 tuổi). Chia thừa kế của ông Lộc.",
            "case_state": {
                "deceased_name": "Ông Lộc",
                "spouse_name": "Bà Thủy",
                "tai_san_chung_vnd": 1_040_000_000,
                "tai_san_rieng_vnd": 0,
                "no_chung_vo_chong_vnd": 0,
                "no_rieng_vnd": 0,
                "chi_phi_mai_tang_vnd": 0,
                "has_valid_will": False,
                "heirs": [
                    {"id": "sp", "name": "Bà Thủy", "relation": "SPOUSE"},
                    {"id": "c1", "name": "Chị My", "relation": "CHILD", "age": 25},
                ],
            },
            "oracle_doc_ids": ["BLDS2015_D612", "BLDS2015_D650_K1_Pa", "BLDS2015_D651_K1_Pa", "BLDS2015_D660_K1"],
            "hard_distractor_ids": ["BLDS2015_D644"],
            "think": "Áp dụng Điều 612, Điều 650, Điều 651 và Điều 660 BLDS 2015 chia đôi tài sản chung của Ông Lộc trước khi chia đều; loại trừ Điều 644 vì không có di chúc.",
            "answer": (
                "**Bước 1:** Di sản ròng của Ông Lộc bằng 1/2 tài sản chung = **520,000,000 đồng** (Điều 612 BLDS 2015).\n"
                "**Bước 2:** Hàng thừa kế thứ nhất gồm Bà Thủy và Chị My theo Điều 651 BLDS 2015 (`N = 2`).\n"
                "**Bước 3:** Không có di chúc nên áp dụng Điều 650 BLDS 2015.\n"
                "**Bước 4:** Không phát sinh kỷ phần bắt buộc.\n"
                "**Bước 5:** Phân bổ theo Điều 660 BLDS 2015:\n\n"
                "| Người thừa kế | Quan hệ | Tỷ lệ | Số tiền (VNĐ) |\n"
                "| :--- | :--- | :---: | ---: |\n"
                "| Bà Thủy | Vợ | `1/2` | 260,000,000 |\n"
                "| Chị My | Con gái | `1/2` | 260,000,000 |\n"
            ),
            "rejected": (
                "<think>\nTính trực tiếp trên toàn bộ khối tài sản chung của Ông Lộc mà không tách 1/2 sở hữu của Bà Thủy theo quy định hôn nhân.\n</think>\n\n"
                "**Bước 1:** Giữ nguyên toàn bộ khối tài sản 1,040,000,000 đồng làm di sản ròng của Ông Lộc.\n"
                "**Bước 2:** Hàng thừa kế thứ nhất gồm Bà Thủy và Chị My (`N = 2`).\n"
                "**Bước 3:** Chia thuần theo luật định toàn bộ số tiền trên.\n"
                "**Bước 4:** Không áp dụng kỷ phần bắt buộc trong trường hợp này.\n"
                "**Bước 5:** Tổng kết phân chia sai lệch số liệu:\n\n"
                "| Người thừa kế | Quan hệ | Tỷ lệ | Số tiền (VNĐ) |\n"
                "| :--- | :--- | :---: | ---: |\n"
                "| Bà Thủy | Vợ | `1/2` | 520,000,000 |\n"
                "| Chị My | Con gái | `1/2` | 520,000,000 |\n"
            ),
        },
        {
            "id": "V22_DPO_INH_02",
            "seed_type": "dpo",
            "task_type": "LEGAL_SYNTHESIS",
            "mode": "CIVIL_INHERIT",
            "scenario_family_id": "v22_dpo_fam_inh_644_son",
            "error_category": "INHERIT_ART644_MISAPPLICATION",
            "rejected_source": "llm_counterfactual",
            "question": "Ông Sơn (độc thân) có tài sản riêng 840,000,000 đồng, không di chúc; hàng thừa kế gồm mẹ là bà Cúc và con trai là anh Tùng (30 tuổi). Chia thừa kế của ông Sơn.",
            "case_state": {
                "deceased_name": "Ông Sơn",
                "spouse_name": None,
                "tai_san_chung_vnd": 0,
                "tai_san_rieng_vnd": 840_000_000,
                "no_chung_vo_chong_vnd": 0,
                "no_rieng_vnd": 0,
                "chi_phi_mai_tang_vnd": 0,
                "has_valid_will": False,
                "heirs": [
                    {"id": "mom", "name": "Bà Cúc", "relation": "MOTHER"},
                    {"id": "c1", "name": "Anh Tùng", "relation": "CHILD", "age": 30},
                ],
            },
            "oracle_doc_ids": ["BLDS2015_D612", "BLDS2015_D650_K1_Pa", "BLDS2015_D651_K1_Pa", "BLDS2015_D660_K1"],
            "hard_distractor_ids": ["BLDS2015_D644"],
            "think": "Chia di sản Ông Sơn theo Điều 612, Điều 650, Điều 651 và Điều 660 BLDS 2015; loại trừ Điều 644 vì hoàn toàn không có di chúc.",
            "answer": (
                "**Bước 1:** Di sản ròng của Ông Sơn bằng **840,000,000 đồng** (Điều 612 BLDS 2015).\n"
                "**Bước 2:** Hàng thừa kế thứ nhất gồm Bà Cúc và Anh Tùng (`N = 2` suất, Điều 651 BLDS 2015).\n"
                "**Bước 3:** Không lập di chúc nên chia toàn bộ theo Điều 650 BLDS 2015.\n"
                "**Bước 4:** Không phát sinh kỷ phần bắt buộc.\n"
                "**Bước 5:** Tổng kết theo Điều 660 BLDS 2015:\n\n"
                "| Người thừa kế | Quan hệ | Tỷ lệ | Số tiền (VNĐ) |\n"
                "| :--- | :--- | :---: | ---: |\n"
                "| Bà Cúc | Mẹ đẻ | `1/2` | 420,000,000 |\n"
                "| Anh Tùng | Con trai | `1/2` | 420,000,000 |\n"
            ),
            "rejected": (
                "<think>\nKiểm tra kỷ phần bắt buộc theo Điều 644 BLDS 2015 dù Ông Sơn không lập di chúc để trích phần riêng cho Bà Cúc và Anh Tùng.\n</think>\n\n"
                "**Bước 1:** Di sản ròng của Ông Sơn bằng **840,000,000 đồng** (Điều 612 BLDS 2015).\n"
                "**Bước 2:** Hàng thừa kế thứ nhất gồm Bà Cúc và Anh Tùng (`N = 2`).\n"
                "**Bước 3:** Không lập di chúc hợp pháp.\n"
                "**Bước 4:** Áp dụng sai Điều 644 BLDS 2015 trích 2/3 suất cho Bà Cúc và Anh Tùng dù không có di chúc.\n"
                "**Bước 5:** Bảng phân chia theo mức 2/3:\n\n"
                "| Người thừa kế | Quan hệ | Tỷ lệ | Số tiền (VNĐ) |\n"
                "| :--- | :--- | :---: | ---: |\n"
                "| Bà Cúc | Mẹ đẻ | `1/3` | 280,000,000 |\n"
                "| Anh Tùng | Con trai | `1/3` | 280,000,000 |\n"
            ),
        },
        {
            "id": "V22_DPO_AGE_01",
            "seed_type": "dpo",
            "task_type": "LEGAL_SYNTHESIS",
            "mode": "CRIMINAL_AGE",
            "scenario_family_id": "v22_dpo_fam_age_kiet",
            "error_category": "ARTIFACT_AND_ENUM_LEAK",
            "rejected_source": "llm_counterfactual",
            "art_417_applied": False,
            "question": "Kiệt (15 tuổi, sinh ngày 04/03/2010, phạm tội ngày 12/06/2025) cố ý giết người theo Khoản 1 Điều 123 BLHS 2015 (đặc biệt nghiêm trọng). Kiệt có chịu TNHS không?",
            "age_input": {
                "subject_name": "Kiệt",
                "age_years": 15.2745,
                "offense_name": "Tội giết người",
                "offense_article_blhs": 123,
                "severity": "EXTREMELY_SERIOUS",
                "is_intentional": True,
            },
            "oracle_doc_ids": ["BLHS2015_D9_K1_Pd", "BLHS2015_D12_K2", "BLHS2015_D123_K1"],
            "hard_distractor_ids": ["BLTTHS2015_D417"],
            "think": "Kiệt đã rõ ngày sinh 04/03/2010 nên loại trừ Điều 417 BLTTHS 2015; đối chiếu Điều 9, Khoản 2 Điều 12 và Điều 123 BLHS 2015.",
            "answer": (
                "**Bước 1:** Tại ngày 12/06/2025, Kiệt đủ 15 tuổi 3 tháng (14 đến dưới 16 tuổi).\n"
                "**Bước 2:** Theo Điều 9 BLHS 2015, Khoản 1 Điều 123 là tội phạm đặc biệt nghiêm trọng.\n"
                "**Bước 3:** Căn cứ Khoản 2 Điều 12 BLHS 2015, Kiệt **phải chịu trách nhiệm hình sự** về tội đặc biệt nghiêm trọng thuộc danh mục."
            ),
            "rejected": (
                "<think>\nĐọc nhanh trường phân loại cho Kiệt từ nhãn dữ liệu thô để đưa vào bài giải mà bỏ qua bước dịch tiếng Việt.\n</think>\n\n"
                "**Bước 1:** Tại ngày 12/06/2025, Kiệt đủ 15 tuổi 3 tháng (14 đến dưới 16 tuổi).\n"
                "**Bước 2:** Theo Điều 9 BLHS 2015, hành vi mang mức EXTREMELY_SERIOUS từ SYMBOLIC_ANCHOR.\n"
                "**Bước 3:** Căn cứ Khoản 2 Điều 12 BLHS 2015, Kiệt **phải chịu trách nhiệm hình sự** về tội phạm nêu trên."
            ),
        },
        {
            "id": "V22_DPO_AGE_02",
            "seed_type": "dpo",
            "task_type": "LEGAL_SYNTHESIS",
            "mode": "CRIMINAL_AGE",
            "scenario_family_id": "v22_dpo_fam_age_tam",
            "error_category": "INCOMPLETE_CITATIONS",
            "rejected_source": "llm_counterfactual",
            "art_417_applied": False,
            "question": "Tâm (13 tuổi 5 tháng) trộm cắp tài sản trị giá 8,000,000 đồng theo Điều 173 BLHS 2015 (ít nghiêm trọng). Tâm có chịu TNHS không?",
            "age_input": {
                "subject_name": "Tâm",
                "age_years": 13.42,
                "offense_name": "Tội trộm cắp tài sản",
                "offense_article_blhs": 173,
                "severity": "LESS_SERIOUS",
                "is_intentional": True,
            },
            "oracle_doc_ids": ["BLHS2015_D9_K1_Pa", "BLHS2015_D12_K1", "BLHS2015_D173_K1"],
            "hard_distractor_ids": ["BLTTHS2015_D417"],
            "think": "Tâm 13.42 tuổi chưa đạt ngưỡng 14 tuổi theo Điều 12 BLHS 2015 và phân loại Điều 9; loại trừ Điều 417 BLTTHS 2015 vì tuổi đã xác định rõ.",
            "answer": (
                "**Bước 1:** Tâm mới 13 tuổi 5 tháng (dưới 14 tuổi) tại thời điểm thực hiện hành vi.\n"
                "**Bước 2:** Theo Điều 9 BLHS 2015, hành vi trộm cắp tại Điều 173 BLHS 2015 ở khung ít nghiêm trọng.\n"
                "**Bước 3:** Theo Điều 12 BLHS 2015, người dưới 14 tuổi **không phải chịu trách nhiệm hình sự**."
            ),
            "rejected": (
                "<think>\nXem xét sơ bộ độ tuổi 13 tuổi 5 tháng của Tâm là dưới tuổi chịu trách nhiệm hình sự theo quy tắc chung của pháp luật mà bỏ sót việc viện dẫn đầy đủ điều khoản cụ thể tại Điều 9 và Điều 12 Bộ luật Hình sự 2015.\n</think>\n\n"
                "**Bước 1:** Tâm mới 13 tuổi 5 tháng (chưa đủ 14 tuổi) tại thời điểm thực hiện hành vi chiếm đoạt tài sản trị giá 8,000,000 đồng.\n"
                "**Bước 2:** Hành vi trộm cắp của Tâm thuộc loại tội phạm ít nghiêm trọng theo quy định chung của pháp luật hiện hành.\n"
                "**Bước 3:** Do chưa đạt độ tuổi tối thiểu theo luật định nên Tâm **không phải chịu trách nhiệm hình sự** về hành vi này."
            ),
        },
        {
            "id": "V22_DPO_VPPL_01",
            "seed_type": "dpo",
            "task_type": "LEGAL_SYNTHESIS",
            "is_vppl": True,
            "mode": "VPPL_ELEMENTS",
            "scenario_family_id": "v22_dpo_fam_vppl_phat",
            "error_category": "FAULT_SELF_CONTRADICTION",
            "rejected_source": "llm_counterfactual",
            "question": "Anh Phát (30 tuổi) khi đổ phế liệu từ tầng 2 xuống sân chung không quan sát làm gạch rơi trúng chị Quyên tử vong. Phân tích VPPL của anh Phát.",
            "oracle_doc_ids": ["BLHS2015_D128_K1", "BLHS2015_D11_K2"],
            "hard_distractor_ids": ["BLHS2015_D129"],
            "think": "Xác định lỗi vô ý do cẩu thả tại Điều 128 và Khoản 2 Điều 11 BLHS 2015; loại trừ Điều 129 vì không thuộc quy tắc nghề nghiệp.",
            "answer": (
                "**Phần 1:** Anh Phát hành động ném phế liệu trái pháp luật Hình sự, lỗi vô ý do cẩu thả, đủ 30 tuổi => **là vi phạm pháp luật**.\n\n"
                "**Phần 2:** Mặt khách quan: ném gạch từ tầng 2 làm chị Quyên tử vong. Mặt chủ quan: lỗi vô ý do cẩu thả (Điều 11 BLHS 2015) — Lý trí không thấy trước hậu quả dù phải thấy trước; Ý chí bất cẩn. Chủ thể: Anh Phát 30 tuổi. Khách thể: Tính mạng chị Quyên.\n\n"
                "**Phần 3:** Vi phạm pháp luật Hình sự theo Điều 128 BLHS 2015."
            ),
            "rejected": (
                "<think>\nPhân tích anh Phát (30 tuổi) phạm lỗi vô ý do cẩu thả khi đổ phế liệu từ tầng 2 nhưng lại mô tả sai phần lý trí như thể thấy trước hậu quả chết người.\n</think>\n\n"
                "**Phần 1:** Anh Phát có hành động đổ phế liệu từ tầng 2 làm gạch rơi trúng chị Quyên tử vong nên đây là hành vi vi phạm pháp luật.\n\n"
                "**Phần 2:** Mặt khách quan: hành động xảy ra tại sân chung từ tầng 2 làm gạch rơi trúng chị Quyên dẫn tới hậu quả thiệt hại. Mặt chủ quan: lỗi vô ý do cẩu thả — Về Lý trí anh Phát nhận thức và thấy trước hậu quả chết người có thể xảy ra; Về Ý chí anh Phát có thái độ để mặc hậu quả xảy ra. Chủ thể: Anh Phát 30 tuổi. Khách thể: Quan hệ tài sản dân sự.\n\n"
                "**Phần 3:** Vi phạm pháp luật dân sự về nghĩa vụ bồi thường thiệt hại ngoài hợp đồng."
            ),
        },
        {
            "id": "V22_DPO_TF_01",
            "seed_type": "dpo",
            "task_type": "LEGAL_SYNTHESIS",
            "mode": "TRUE_FALSE",
            "scenario_family_id": "v22_dpo_fam_tf_105",
            "error_category": "HALLUCINATED_STATUTE",
            "rejected_source": "llm_counterfactual",
            "question": "Nhận định sau đúng hay sai: Điều 105 BLDS 2015 quy định trực tiếp mức phụ cấp làm thêm giờ của người lao động.",
            "oracle_doc_ids": ["BLDS2015_D105"],
            "hard_distractor_ids": ["BLDS2015_D19"],
            "think": "Đối chiếu Điều 105 BLDS 2015 chỉ định nghĩa tài sản; loại trừ Điều 19 vì nói về năng lực pháp luật.",
            "answer": (
                "**SAI.**\n\n"
                "**Căn cứ pháp lý:** Điều 105 Bộ luật Dân sự 2015.\n\n"
                "**Giải thích bản chất:** Điều 105 BLDS 2015 chỉ liệt kê các loại tài sản (vật, tiền, giấy tờ có giá, quyền tài sản), hoàn toàn không quy định chế độ tiền lương hay phụ cấp làm thêm giờ.\n\n"
                "**Phản ví dụ cụ thể:** Mức phụ cấp làm thêm giờ thuộc phạm vi Bộ luật Lao động 2019 chứ không nằm trong Điều 105 BLDS 2015."
            ),
            "rejected": (
                "<think>\nNhận định nhầm sang Điều 109 Bộ luật Dân sự 2015 không tồn tại nội dung tiền lương để đồng tình với phát biểu.\n</think>\n\n"
                "**ĐÚNG.**\n\n"
                "**Căn cứ pháp lý:** Điều 109 Bộ luật Dân sự 2015.\n\n"
                "**Giải thích bản chất:** Bộ luật Dân sự 2015 có quy định trực tiếp về quyền hưởng phụ cấp làm thêm giờ cho người lao động trong hợp đồng.\n\n"
                "**Phản ví dụ cụ thể:** Người lao động làm việc ngoài giờ được áp dụng trực tiếp Điều 109 BLDS 2015 để thanh toán tiền lương tăng ca."
            ),
        },
    ]
    return seeds


class _MiniCharVocabTokenizer:
    """Deterministic byte/char-level tokenizer compatible with tiny Qwen2ForCausalLM CPU tests."""

    pad_token_id = 0
    eos_token_id = 2
    unk_token_id = 1
    padding_side = "left"

    def encode(self, text: str, add_special_tokens: bool = False) -> List[int]:
        del add_special_tokens
        return [min(250, (b % 240) + 10) for b in (text or "").encode("utf-8")]

    def convert_tokens_to_ids(self, tok: str) -> int:
        if tok == "<|im_end|>":
            return 2
        if tok == "</|im_end|>":
            return 3
        return 1

    def apply_chat_template(self, messages: List[Dict[str, str]], tokenize: bool = False, add_generation_prompt: bool = False) -> Any:
        parts = [f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>" for m in messages]
        if add_generation_prompt:
            parts.append("<|im_start|>assistant\n")
        rendered = "\n".join(parts)
        return self.encode(rendered) if tokenize else rendered

    def __call__(
        self,
        text: str,
        return_tensors: str | None = None,
        truncation: bool = False,
        max_length: int | None = None,
        add_special_tokens: bool = False,
    ) -> Dict[str, Any]:
        del add_special_tokens
        ids = self.encode(text)
        if truncation and max_length is not None and len(ids) > max_length:
            ids = ids[-max_length:]
        mask = [1] * len(ids)
        if return_tensors == "pt":
            return {
                "input_ids": torch.tensor([ids], dtype=torch.long),
                "attention_mask": torch.tensor([mask], dtype=torch.long),
            }
        return {"input_ids": ids, "attention_mask": mask}

    def decode(self, ids: Any, skip_special_tokens: bool = False) -> str:
        del skip_special_tokens
        vals = ids.tolist() if hasattr(ids, "tolist") else list(ids)
        return f"Rollout len={len(vals)} Điều 651 BLDS 2015"


@pytest.fixture(scope="module")
def v22_baseline_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("v22_compiled_base")
    seeds_path = root / "v22_seeds.jsonl"
    _write_jsonl(seeds_path, _build_v22_seed_corpus())
    out_dir = root / "artifacts_v22"
    res = compile_human_llm_seeds.compile_seeds_to_v22_datasets(
        seed_files=[seeds_path],
        out_dir=out_dir,
        max_seq_len=4096,
        run_audit=True,
        package_zip=True,
    )
    assert res["audit"]["passed"] is True, json.dumps(res["audit"]["error_samples"], ensure_ascii=False, indent=2)
    return out_dir


def test_v22_prompt_hygiene_and_v3_task_a_slot_schemas() -> None:
    # 1. _MODE_RUBRICS must have 0 leaked statutory article numbers & neutral Bước 4
    for mode, rubric in _MODE_RUBRICS.items():
        assert not re.search(r"\bĐiều\s+\d+\b", rubric, flags=re.IGNORECASE), f"Leaked statute in rubric {mode}"
        assert not re.search(r"\b(?:EXTREMELY_SERIOUS|VERY_SERIOUS|SERIOUS|LESS_SERIOUS)\b", rubric)
        assert not _EMOJI_RE.search(rubric)
    assert "644" not in _MODE_RUBRICS[ArchetypeMode.CIVIL_INHERIT]
    assert "không phát sinh kỷ phần bắt buộc" in _MODE_RUBRICS[ArchetypeMode.CIVIL_INHERIT]

    # 2. Zero reasoning_summary in symbolic anchors
    inh_anchor = build_symbolic_anchor(
        ArchetypeMode.CIVIL_INHERIT,
        "Ông A (độc thân) có tài sản riêng 600,000,000 đồng, không di chúc, để lại mẹ là bà M và con là chị C.",
    )
    age_anchor = build_symbolic_anchor(
        ArchetypeMode.CRIMINAL_AGE,
        "Bình (15 tuổi) thực hiện hành vi cướp tài sản theo Khoản 2 Điều 168 BLHS 2015 (rất nghiêm trọng).",
    )
    assert inh_anchor is not None and "reasoning_summary" not in inh_anchor
    assert age_anchor is not None and "reasoning_summary" not in age_anchor

    # 3. V3 Task A schemas cover Orders 1-3, Art. 622 escheat, and Art. 417 fields
    inh_msgs = build_slot_extraction_messages("Chia di sản ông A.", "InheritanceCaseState")
    inh_sys = inh_msgs[0]["content"]
    for token in (
        "PATERNAL_GRANDFATHER",
        "MATERNAL_GRANDMOTHER",
        "SIBLING",
        "GRANDCHILD_DIRECT",
        "GREAT_GRANDPARENT",
        "UNCLE_AUNT",
        "NEPHEW_NIECE",
        "GRANDCHILD_REPRESENTATION",
        "OTHER_WILL_BENEFICIARY",
        "is_di_tang_646",
        "heirs: []",
    ):
        assert token in inh_sys

    age_msgs = build_slot_extraction_messages("Minh sinh Quý 2 năm 2010.", "CRIMINAL_AGE")
    age_sys = age_msgs[0]["content"]
    for token in (
        "birth_quarter",
        "birth_half",
        "forensic_age_min",
        "forensic_age_max",
        "offense_clause_blhs",
        "asset_or_damage_vnd",
        "max_penalty_years",
        "age_years: null",
    ):
        assert token in age_sys

    with pytest.raises(ValueError, match="Unsupported target_schema"):
        build_slot_extraction_messages("test", "UNKNOWN_SCHEMA")

    # Round-trip Orders 2/3, Art. 622 escheat, and Art. 417 through V3 solvers
    ord2_res = solve_inheritance(
        InheritanceCaseState.model_validate(
            {
                "deceased_name": "Ông D",
                "tai_san_rieng_vnd": 600_000_000,
                "heirs": [
                    {"id": "s1", "name": "Anh S1", "relation": "SIBLING"},
                    {"id": "s2", "name": "Chị S2", "relation": "SIBLING"},
                ],
            }
        )
    )
    assert ord2_res.intestate_order_used == 2
    assert [a.amount_vnd for a in ord2_res.allocations] == [300_000_000, 300_000_000]

    ord3_res = solve_inheritance(
        InheritanceCaseState.model_validate(
            {
                "deceased_name": "Ông E",
                "tai_san_rieng_vnd": 400_000_000,
                "heirs": [{"id": "u1", "name": "Bác U", "relation": "UNCLE_AUNT"}],
            }
        )
    )
    assert ord3_res.intestate_order_used == 3
    assert ord3_res.allocations[0].amount_vnd == 400_000_000

    escheat_res = solve_inheritance(
        InheritanceCaseState.model_validate({"deceased_name": "Ông F", "tai_san_rieng_vnd": 500_000_000, "heirs": []})
    )
    assert escheat_res.state_escheat_622_vnd == 500_000_000
    assert escheat_res.allocations == []

    age_417_res = solve_criminal_age(
        CriminalAgeInput.model_validate(
            {
                "subject_name": "Minh",
                "offense_date": "2025-10-15",
                "birth_year": 2010,
                "birth_quarter": 2,
                "offense_name": "Tội cướp tài sản",
                "offense_article_blhs": 168,
                "severity": "VERY_SERIOUS",
                "is_intentional": True,
            }
        ),
        db_path=DEFAULT_DB_PATH,
    )
    assert age_417_res.art_417_applied is True
    assert age_417_res.liable_for_criminal_responsibility is True


def test_v22_compiler_multitask_clause_raft_rejection_sampling_and_disjoint_splits(
    v22_baseline_dir: Path, tmp_path: Path
) -> None:
    manifest = json.loads((v22_baseline_dir / "dataset_manifest.json").read_text(encoding="utf-8"))
    audit = json.loads((v22_baseline_dir / "audit_report.json").read_text(encoding="utf-8"))
    assert audit["passed"] is True
    assert audit["audit_profile"] == "v2.2-9gates"
    assert audit["gates"]["corpus_sha256_matched"] is True

    all_sft = _load_jsonl(v22_baseline_dir / "train_sft_v2.jsonl") + _load_jsonl(v22_baseline_dir / "val_sft_v2.jsonl")
    all_dpo = _load_jsonl(v22_baseline_dir / "train_dpo_v2.jsonl") + _load_jsonl(v22_baseline_dir / "val_dpo_v2.jsonl")

    # Strict SFT/DPO family disjointness
    sft_fams = {r["scenario_family_id"] for r in all_sft}
    dpo_fams = {r["scenario_family_id"] for r in all_dpo}
    assert sft_fams.isdisjoint(dpo_fams)

    # Task A pure JSON without <think>
    task_a_rows = [r for r in all_sft if (r.get("metadata") or {}).get("task_type") == "SLOT_EXTRACT"]
    assert len(task_a_rows) == 4
    for row in task_a_rows:
        ans = row["messages"][-1]["content"]
        assert "<think>" not in ans and "</think>" not in ans
        parsed = json.loads(ans)
        assert isinstance(parsed, dict)

    # Task B full-clause RAFT (0% _compact_text, 0 v2.1 wrapper, 0 reasoning_summary, 15-25% PARTIAL_EXTRACTION)
    for row in all_sft:
        meta = row.get("metadata") or {}
        assert meta.get("uses_compact_text") is False
        sys_txt = row["messages"][0]["content"]
        assert "reasoning_summary" not in sys_txt
        if meta.get("task_type") == "LEGAL_SYNTHESIS" and not meta.get("is_abstain"):
            asst_txt = row["messages"][-1]["content"]
            assert "Chọn Oracle" not in asst_txt
            assert "- Chốt:" not in asst_txt
            if row["id"] == "V22_TB_INH_INT_01":
                assert "[BLDS2015 | Điều 651 |" in sys_txt
                assert "[BLDS2015 - Điều 651 - Khoản 1]" in sys_txt
                assert "..." not in sys_txt.split("[CĂN CỨ PHÁP LÝ & GIÁO TRÌNH TRUY XUẤT]", 1)[1]

    adv_ratio = manifest["task_b_anchors"]["partial_extraction_ratio"]
    assert 0.15 <= adv_ratio <= 0.25

    # Verify dpo_prompts_v22.jsonl and 4-script Kaggle zip
    assert (v22_baseline_dir / "dpo_prompts_v22.jsonl").is_file()
    zip_path = v22_baseline_dir / audit_training_data.DEFAULT_KAGGLE_V22_ZIP_NAME
    assert zip_path.is_file()
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        for req in (
            "train_sft_v2.jsonl",
            "val_sft_v2.jsonl",
            "train_dpo_v2.jsonl",
            "val_dpo_v2.jsonl",
            "dpo_prompts_v22.jsonl",
            "train_raft_sft_v2.py",
            "harvest_on_policy_c3b.py",
            "train_dpo_v2.py",
            "export_gguf_awq_v2.py",
        ):
            assert req in names, f"Missing {req} in v2.2 Kaggle zip"

    # Rejection Sampling negative checks
    base = _build_v22_seed_corpus()

    # 1. Wrong net_estate_vnd rejected (and skipped when reject_invalid=True)
    bad_math = copy.deepcopy(base)
    bad_math_row = copy.deepcopy(next(r for r in base if r["id"] == "V22_TB_INH_INT_01"))
    bad_math_row["id"] = "BAD_MATH_999"
    bad_math_row["scenario_family_id"] = "bad_math_fam_999"
    bad_math_row["question"] = "Ông Tấn và bà Mai có tài sản chung 1,600,000,000 đồng, riêng 200,000,000 đồng, mai táng 100,000,000 đồng. Chia thừa kế ông Tấn."
    bad_math_row["answer"] = bad_math_row["answer"].replace("900,000,000", "999,000,000")
    bad_math_file = tmp_path / "bad_math.jsonl"
    _write_jsonl(bad_math_file, [*bad_math, bad_math_row])
    with pytest.raises(ValueError, match="net_estate"):
        compile_human_llm_seeds.compile_seeds_to_v22_datasets(
            seed_files=[bad_math_file],
            out_dir=tmp_path / "out_bad_math",
            max_seq_len=4096,
            reject_invalid=False,
        )
    res_skip = compile_human_llm_seeds.compile_seeds_to_v22_datasets(
        seed_files=[bad_math_file],
        out_dir=tmp_path / "out_skip_math",
        max_seq_len=4096,
        reject_invalid=True,
        run_audit=True,
    )
    assert res_skip["manifest"]["rejected_seeds_count"] == 1
    assert res_skip["manifest"]["rejected_seeds"][0]["id"] == "BAD_MATH_999"
    assert res_skip["audit"]["passed"] is True

    # 2. Hallucinated citation caught
    bad_cit_row = copy.deepcopy(next(r for r in base if r["id"] == "V22_TB_TF_01"))
    bad_cit_row["id"] = "BAD_CIT_999"
    bad_cit_row["scenario_family_id"] = "bad_cit_fam_999"
    bad_cit_row["question"] = "Nhận định sai về Điều 999 BLDS 2015 trong hợp đồng vay tiền cá nhân."
    bad_cit_row["answer"] += "\n- Viện dẫn thêm Điều 999 Bộ luật Dân sự 2015."
    bad_cit_file = tmp_path / "bad_cit.jsonl"
    _write_jsonl(bad_cit_file, [*base, bad_cit_row])
    with pytest.raises(ValueError, match="hallucinated citation"):
        compile_human_llm_seeds.compile_seeds_to_v22_datasets(
            seed_files=[bad_cit_file],
            out_dir=tmp_path / "out_bad_cit",
            max_seq_len=4096,
            reject_invalid=False,
        )

    # 3. Forbid seed_type='both' / also_dpo / legacy wrapper
    both_row = copy.deepcopy(next(r for r in base if r["id"] == "V22_TB_TF_01"))
    both_row["id"] = "BAD_BOTH"
    both_row["seed_type"] = "both"
    both_file = tmp_path / "bad_both.jsonl"
    _write_jsonl(both_file, [both_row])
    with pytest.raises(ValueError, match="both"):
        compile_human_llm_seeds.compile_seeds_to_v22_datasets(seed_files=[both_file], out_dir=tmp_path / "out_both")


def test_v22_auditor_9_gates_negative_mutations(v22_baseline_dir: Path, tmp_path: Path) -> None:
    holdout_items = json.loads(DEFAULT_HOLDOUT_PATH.read_text(encoding="utf-8")).get("items", [])
    holdout_q = str(holdout_items[0]["question"])

    # Gate 1a: BoW Cosine >= 0.80 leak even when word order is permuted (low 5-gram Jaccard)
    words = holdout_q.split()
    permuted_q = " ".join(reversed(words))
    assert audit_training_data.jaccard_5gram(permuted_q, holdout_q) < 0.40
    assert audit_training_data.compute_bow_cosine(permuted_q, holdout_q) >= 0.80
    d_g1 = tmp_path / "mut_g1_cos"
    _clone_dataset_dir(v22_baseline_dir, d_g1)
    sft_tr = _load_jsonl(d_g1 / "train_sft_v2.jsonl")
    sft_tr[0]["messages"][-2]["content"] = permuted_q
    _write_jsonl(d_g1 / "train_sft_v2.jsonl", sft_tr)
    rep_g1 = _run_v22_audit(d_g1)
    assert rep_g1["passed"] is False
    assert rep_g1["gates"]["holdout_leaks_count"] > 0

    # Gate 3: Cross-stage SFT & DPO family overlap
    d_g3 = tmp_path / "mut_g3_cross_stage"
    _clone_dataset_dir(v22_baseline_dir, d_g3)
    sft_tr3 = _load_jsonl(d_g3 / "train_sft_v2.jsonl")
    dpo_tr3 = _load_jsonl(d_g3 / "train_dpo_v2.jsonl")
    dpo_tr3[0]["scenario_family_id"] = sft_tr3[0]["scenario_family_id"]
    _write_jsonl(d_g3 / "train_dpo_v2.jsonl", dpo_tr3)
    rep_g3 = _run_v22_audit(d_g3)
    assert rep_g3["passed"] is False
    assert rep_g3["gates"]["split_overlaps_count"] > 0

    # Gate 4a: Task A ground_truth_slots mismatch
    d_g4a = tmp_path / "mut_g4_taska"
    _clone_dataset_dir(v22_baseline_dir, d_g4a)
    sft_tr4 = _load_jsonl(d_g4a / "train_sft_v2.jsonl")
    for r in sft_tr4:
        if (r.get("metadata") or {}).get("task_type") == "SLOT_EXTRACT":
            payload = json.loads(r["messages"][-1]["content"])
            if "tai_san_rieng_vnd" in payload:
                payload["tai_san_rieng_vnd"] = 999_999_999
                r["messages"][-1]["content"] = json.dumps(payload, ensure_ascii=False)
                break
            if "subject_name" in payload:
                payload["subject_name"] = "SaiTen"
                r["messages"][-1]["content"] = json.dumps(payload, ensure_ascii=False)
                break
    _write_jsonl(d_g4a / "train_sft_v2.jsonl", sft_tr4)
    rep_g4a = _run_v22_audit(d_g4a)
    assert rep_g4a["passed"] is False
    assert rep_g4a["gates"]["inheritance_conservation_errors_count"] > 0

    # Gate 4b: Anchor ratio out-of-range (0% PARTIAL_EXTRACTION)
    d_g4b = tmp_path / "mut_g4_anchor_ratio"
    _clone_dataset_dir(v22_baseline_dir, d_g4b)
    for fn in ("train_sft_v2.jsonl", "val_sft_v2.jsonl"):
        rows = _load_jsonl(d_g4b / fn)
        for r in rows:
            if (r.get("metadata") or {}).get("anchor_status") == "PARTIAL_EXTRACTION":
                r["metadata"]["anchor_status"] = "VERIFIED"
        _write_jsonl(d_g4b / fn, rows)
    rep_g4b = _run_v22_audit(d_g4b)
    assert rep_g4b["passed"] is False
    assert rep_g4b["gates"]["inheritance_conservation_errors_count"] > 0

    # Gate 6a: Active DB citation present in vietlaw_v2.db (BLDS2015_D468) but ABSENT from THAT row's RAG context
    d_g6a = tmp_path / "mut_g6_out_of_ctx"
    _clone_dataset_dir(v22_baseline_dir, d_g6a)
    sft_tr6 = _load_jsonl(d_g6a / "train_sft_v2.jsonl")
    for r in sft_tr6:
        meta = r.get("metadata") or {}
        if meta.get("task_type") == "LEGAL_SYNTHESIS" and not meta.get("is_abstain") and r.get("mode") == "GENERAL_THEORY":
            r["messages"][-1]["content"] += "\nĐối chiếu thêm Khoản 1 Điều 468 Bộ luật Dân sự 2015."
            break
    else:
        for r in sft_tr6:
            meta = r.get("metadata") or {}
            if meta.get("task_type") == "LEGAL_SYNTHESIS" and not meta.get("is_abstain") and "468" not in r["messages"][0]["content"]:
                r["messages"][-1]["content"] += "\nĐối chiếu thêm Khoản 1 Điều 468 Bộ luật Dân sự 2015."
                break
    _write_jsonl(d_g6a / "train_sft_v2.jsonl", sft_tr6)
    rep_g6a = _run_v22_audit(d_g6a)
    assert rep_g6a["passed"] is False
    assert rep_g6a["gates"]["citation_errors_count"] > 0

    # Gate 6b: Inactive DB statute (is_active=0 -> LDD2013_D202) rejected even if mentioned
    d_g6b = tmp_path / "mut_g6_inactive"
    _clone_dataset_dir(v22_baseline_dir, d_g6b)
    sft_tr6b = _load_jsonl(d_g6b / "train_sft_v2.jsonl")
    for r in sft_tr6b:
        meta = r.get("metadata") or {}
        if meta.get("task_type") == "LEGAL_SYNTHESIS" and not meta.get("is_abstain"):
            r["messages"][0]["content"] += "\n\n[99] [LDD2013 | Điều 202 | Hiệu lực: 2014-07-01]\nNội dung lịch sử."
            r["messages"][-1]["content"] += "\nTheo Điều 202 Luật Đất đai 2013."
            break
    _write_jsonl(d_g6b / "train_sft_v2.jsonl", sft_tr6b)
    rep_g6b = _run_v22_audit(d_g6b)
    assert rep_g6b["passed"] is False
    assert rep_g6b["gates"]["citation_errors_count"] > 0

    # Gate 7a: <think> asymmetry
    d_g7a = tmp_path / "mut_g7_asym"
    _clone_dataset_dir(v22_baseline_dir, d_g7a)
    dpo_tr7 = _load_jsonl(d_g7a / "train_dpo_v2.jsonl")
    dpo_tr7[0]["rejected"][0]["content"] = dpo_tr7[0]["rejected"][0]["content"].split("</think>", 1)[-1].lstrip()
    _write_jsonl(d_g7a / "train_dpo_v2.jsonl", dpo_tr7)
    rep_g7a = _run_v22_audit(d_g7a)
    assert rep_g7a["passed"] is False
    assert rep_g7a["gates"]["dpo_pair_errors_count"] > 0

    # Gate 7b: Length ratio < 0.75 and > 1.30
    d_g7b = tmp_path / "mut_g7_ratio"
    _clone_dataset_dir(v22_baseline_dir, d_g7b)
    dpo_tr7b = _load_jsonl(d_g7b / "train_dpo_v2.jsonl")
    dpo_tr7b[0]["rejected"][0]["content"] += (" nội dung kéo dài quá mức quy định để kiểm tra tỷ lệ độ dài" * 20)
    _write_jsonl(d_g7b / "train_dpo_v2.jsonl", dpo_tr7b)
    rep_g7b = _run_v22_audit(d_g7b)
    assert rep_g7b["passed"] is False
    assert rep_g7b["gates"]["dpo_pair_errors_count"] > 0

    # Gate 7c: Fake on_policy_c3b without rollout_provenance
    d_g7c = tmp_path / "mut_g7_fake_onpol"
    _clone_dataset_dir(v22_baseline_dir, d_g7c)
    dpo_tr7c = _load_jsonl(d_g7c / "train_dpo_v2.jsonl")
    dpo_tr7c[0]["metadata"]["rejected_source"] = "on_policy_c3b"
    dpo_tr7c[0]["metadata"].pop("rollout_provenance", None)
    _write_jsonl(d_g7c / "train_dpo_v2.jsonl", dpo_tr7c)
    rep_g7c = _run_v22_audit(d_g7c)
    assert rep_g7c["passed"] is False
    assert rep_g7c["gates"]["dpo_pair_errors_count"] > 0

    # Gate 8: 3072 token budget + rejecting uses_compact_text
    d_g8 = tmp_path / "mut_g8_compact"
    _clone_dataset_dir(v22_baseline_dir, d_g8)
    sft_tr8 = _load_jsonl(d_g8 / "train_sft_v2.jsonl")
    sft_tr8[0]["metadata"]["uses_compact_text"] = True
    _write_jsonl(d_g8 / "train_sft_v2.jsonl", sft_tr8)
    rep_g8 = _run_v22_audit(d_g8)
    assert rep_g8["passed"] is False
    assert rep_g8["gates"]["length_errors_count"] > 0
    assert rep_g8["counts"]["length_stats"]["sft_chatml_tokens"]["max_seq_len"] == 3072

    # Gate 9: Masked prose BPE 4-gram catches cloned templates (>= 65%) and passes varied prose (< 65%)
    base_rep = _run_v22_audit(v22_baseline_dir)
    assert base_rep["gates"]["gate9_masked_4gram_errors_count"] == 0
    assert len(base_rep["gates"]["gate9_masked_4gram_by_mode"]) >= 1

    cloned_train = [
        {
            "id": "CLONE_TR_1",
            "mode": "TRUE_FALSE",
            "messages": [
                {"role": "user", "content": "Nhận định về anh Nam ký hợp đồng vay 500,000,000 đồng."},
                {
                    "role": "assistant",
                    "content": (
                        "<think>\nKiểm tra.\n</think>\n\n**SAI.**\n\n**Căn cứ pháp lý:** Khoản 1 Điều 468 BLDS 2015.\n\n"
                        "**Giải thích bản chất:** Khi xem xét giao dịch vay tài sản giữa ông Nam và bà Lan về khoản tiền gốc 500,000,000 đồng, "
                        "pháp luật dân sự hiện hành giới hạn mức lãi suất thỏa thuận tối đa hai mươi phần trăm một năm để bảo vệ bên yếu thế."
                    ),
                },
            ],
            "metadata": {"task_type": "LEGAL_SYNTHESIS", "is_abstain": False},
        }
    ]
    cloned_val = [
        {
            "id": "CLONE_VA_1",
            "mode": "TRUE_FALSE",
            "messages": [
                {"role": "user", "content": "Nhận định về chị Hương ký hợp đồng vay 900,000,000 đồng."},
                {
                    "role": "assistant",
                    "content": (
                        "<think>\nKiểm tra khác.\n</think>\n\n**ĐÚNG.**\n\n**Căn cứ pháp lý:** Khoản 1 Điều 468 BLDS 2015.\n\n"
                        "**Giải thích bản chất:** Khi xem xét giao dịch vay tài sản giữa ông Dũng và chị Hương về khoản tiền gốc 900,000,000 đồng, "
                        "pháp luật dân sự hiện hành giới hạn mức lãi suất thỏa thuận tối đa hai mươi phần trăm một năm để bảo vệ bên yếu thế."
                    ),
                },
            ],
            "metadata": {"task_type": "LEGAL_SYNTHESIS", "is_abstain": False},
        }
    ]
    g9_errs, g9_stats = audit_training_data.gate9_masked_prose_4gram_audit(cloned_train, cloned_val)
    assert g9_errs, f"Expected Gate 9 to reject cloned template, got stats={g9_stats}"
    assert g9_stats["TRUE_FALSE"]["prose_coverage"] >= 0.65


def test_v22_sft_trainer_defaults_neftune_budget_and_entropy_guard(tmp_path: Path) -> None:
    lora_kw = train_raft_sft_v2.build_sft_lora_kwargs()
    assert lora_kw["r"] == 8
    assert lora_kw["lora_alpha"] == 16
    assert lora_kw["lora_dropout"] == pytest.approx(0.10)
    assert len(lora_kw["target_modules"]) == 7

    ta_kw = train_raft_sft_v2.build_sft_training_kwargs(output_dir=tmp_path / "sft_out", has_eval_dataset=True)
    assert ta_kw["num_train_epochs"] == pytest.approx(1.5)
    assert ta_kw["learning_rate"] == pytest.approx(5e-5)
    assert ta_kw["lr_scheduler_type"] == "cosine"
    assert ta_kw["neftune_noise_alpha"] == pytest.approx(5.0)
    assert ta_kw["eval_steps"] == 20
    assert ta_kw["save_steps"] == 20
    assert ta_kw["save_total_limit"] == 3
    assert ta_kw["per_device_train_batch_size"] == 1
    assert ta_kw["gradient_accumulation_steps"] == 16
    assert ta_kw["prediction_loss_only"] is True

    # Odd-step SafeTimeBudgetCallback must set ALL THREE flags
    budget_cb = train_raft_sft_v2.SafeTimeBudgetCallback(budget_hours=0.2)
    budget_cb.start_ts = budget_cb.start_ts - budget_cb.budget_sec - 5.0
    args_ns = types.SimpleNamespace(output_dir=str(tmp_path), logging_steps=10, save_steps=20, num_train_epochs=1.5, per_device_train_batch_size=1, gradient_accumulation_steps=16, group_by_length=False)
    state = TrainerState(global_step=37, max_steps=100)
    control = TrainerControl()
    out_ctrl = budget_cb.on_step_end(args_ns, state, control)
    assert budget_cb.halted is True
    assert out_ctrl.should_evaluate is True
    assert out_ctrl.should_save is True
    assert out_ctrl.should_training_stop is True

    # NEFTune embedding hook fallback: adds uniform noise during train() and is no-op during eval()
    tiny_cfg = Qwen2Config(vocab_size=64, hidden_size=16, intermediate_size=32, num_hidden_layers=1, num_attention_heads=2, num_key_value_heads=2)
    tiny_model = Qwen2ForCausalLM(tiny_cfg)
    hook = train_raft_sft_v2.register_neftune_embedding_hook(tiny_model, neftune_noise_alpha=5.0)
    assert hook is not None
    x = torch.tensor([[1, 2, 3, 4]], dtype=torch.long)
    try:
        tiny_model.eval()
        out_eval1 = tiny_model.get_input_embeddings()(x)
        out_eval2 = tiny_model.get_input_embeddings()(x)
        assert torch.equal(out_eval1, out_eval2)

        tiny_model.train()
        out_tr1 = tiny_model.get_input_embeddings()(x)
        out_tr2 = tiny_model.get_input_embeddings()(x)
        assert not torch.equal(out_tr1, out_tr2)
    finally:
        hook.remove()

    # partition_val_prose_rows excludes Task A and abstain rows
    sample_val = [
        {"id": "a1", "metadata": {"task_type": "SLOT_EXTRACT", "is_abstain": False}},
        {"id": "b_abs", "metadata": {"task_type": "LEGAL_SYNTHESIS", "is_abstain": True}},
        {"id": "b_prose", "metadata": {"task_type": "LEGAL_SYNTHESIS", "is_abstain": False}},
    ]
    prose_only = train_raft_sft_v2.partition_val_prose_rows(sample_val)
    assert [r["id"] for r in prose_only] == ["b_prose"]

    # HealthyEntropyCallback + select_healthy_checkpoint skip < 0.30 collapsed checkpoints
    entropy_cb = train_raft_sft_v2.HealthyEntropyCallback(min_prose_eval_loss=0.30, stop_on_collapse=True)
    c_state = TrainerState(global_step=40, epoch=0.4, log_history=[{"step": 40, "loss": 0.12, "eval_loss": 0.19}])
    c_ctrl = TrainerControl()
    entropy_cb.on_evaluate(
        TrainingArguments(output_dir=str(tmp_path / "ent"), fp16=False, use_cpu=True),
        c_state,
        c_ctrl,
        metrics={"eval_loss": 0.19, "prose_eval_loss": 0.21, "epoch": 0.4},
    )
    assert entropy_cb.telemetry["entropy_collapsed"] is True
    assert c_ctrl.should_training_stop is True

    selected = train_raft_sft_v2.select_healthy_checkpoint(
        log_history=[
            {"step": 20, "eval_loss": 0.55, "prose_eval_loss": 0.58},
            {"step": 40, "eval_loss": 0.18, "prose_eval_loss": 0.22},
            {"step": 60, "eval_loss": 0.41, "prose_eval_loss": 0.44},
        ],
        checkpoints=[tmp_path / "checkpoint-20", tmp_path / "checkpoint-40", tmp_path / "checkpoint-60"],
        min_prose_eval_loss=0.30,
    )
    assert selected is not None and Path(selected).name == "checkpoint-60"


def test_v22_harvester_scoring_provenance_and_tiny_cpu_peft_rollout(
    v22_baseline_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dpo_prompts = _load_jsonl(v22_baseline_dir / "dpo_prompts_v22.jsonl")
    inh_row = next(r for r in dpo_prompts if r["id"] == "V22_DPO_INH_01")
    with CorpusStore(DEFAULT_DB_PATH) as store:
        # 1. Task B score_rollout passes valid chosen, rejects out-of-context & inactive & wrong math
        sc_ok = harvest_on_policy_c3b.score_rollout(inh_row, inh_row["chosen"][0]["content"], store=store)
        assert sc_ok["passed"] is True and sc_ok["score"] == 1.0

        sc_out_ctx = harvest_on_policy_c3b.score_rollout(
            inh_row,
            inh_row["chosen"][0]["content"] + "\nBổ sung Khoản 1 Điều 468 Bộ luật Dân sự 2015.",
            store=store,
        )
        assert sc_out_ctx["passed"] is False
        assert any("out-of-context" in e for e in sc_out_ctx["errors"])

        sc_inactive = harvest_on_policy_c3b.score_rollout(
            inh_row,
            inh_row["chosen"][0]["content"] + "\nTheo Điều 202 Luật Đất đai 2013.",
            store=store,
        )
        assert sc_inactive["passed"] is False
        assert any("inactive" in e for e in sc_inactive["errors"])

        # 2. Task A score_rollout passes exact JSON and rejects <think> / wrong math
        ta_row = {
            "id": "TA_HARV_01",
            "mode": "CIVIL_INHERIT",
            "metadata": {
                "task_type": "SLOT_EXTRACT",
                "target_schema": "InheritanceCaseState",
                "ground_truth_slots": {
                    "deceased_name": "Ông X",
                    "spouse_name": None,
                    "tai_san_chung_vnd": 0,
                    "tai_san_rieng_vnd": 500_000_000,
                    "no_chung_vo_chong_vnd": 0,
                    "no_rieng_vnd": 0,
                    "chi_phi_mai_tang_vnd": 0,
                    "has_valid_will": False,
                    "heirs": [{"id": "c1", "name": "Anh Y", "relation": "CHILD"}],
                },
            },
        }
        good_json = json.dumps(ta_row["metadata"]["ground_truth_slots"], ensure_ascii=False)
        assert harvest_on_policy_c3b.score_rollout(ta_row, good_json)["passed"] is True
        bad_ta = copy.deepcopy(ta_row["metadata"]["ground_truth_slots"])
        bad_ta["tai_san_rieng_vnd"] = 999_000_000
        assert harvest_on_policy_c3b.score_rollout(ta_row, json.dumps(bad_ta))["passed"] is False
        assert harvest_on_policy_c3b.score_rollout(ta_row, f"<think>x</think>{good_json}")["passed"] is False

        # 3. Provenance tagging: mixed pass/fail -> on_policy_c3b; tie -> off_policy_hard_negative
        good_txt = inh_row["chosen"][0]["content"]
        bad_txt = inh_row["rejected"][0]["content"]
        paired_on, tag_on, _ = harvest_on_policy_c3b.select_on_policy_pair(
            inh_row,
            [good_txt, bad_txt, bad_txt, bad_txt],
            store=store,
            adapter_sha256="deadbeef1234",
            n_rollouts=4,
        )
        assert tag_on == "on_policy_c3b" and paired_on is not None
        assert paired_on["metadata"]["rejected_source"] == "on_policy_c3b"
        assert paired_on["metadata"]["rollout_provenance"]["adapter_sha256"] == "deadbeef1234"
        assert paired_on["metadata"]["rollout_provenance"]["n_rollouts"] == 4

        paired_tie, tag_tie, _ = harvest_on_policy_c3b.select_on_policy_pair(
            inh_row,
            [bad_txt, bad_txt, bad_txt, bad_txt],
            store=store,
            adapter_sha256="deadbeef1234",
            n_rollouts=4,
        )
        assert tag_tie == "off_policy_hard_negative" and paired_tie is not None
        assert paired_tie["metadata"]["rejected_source"] == "off_policy_hard_negative"
        assert "rollout_provenance" not in paired_tie["metadata"]

    # 4. Real tiny CPU PEFT rollout smoke test using zipped C3b adapter + dpo_prompts_v22.jsonl
    tiny_cfg = Qwen2Config(
        vocab_size=256,
        hidden_size=32,
        intermediate_size=64,
        num_hidden_layers=1,
        num_attention_heads=2,
        num_key_value_heads=2,
        max_position_embeddings=256,
    )
    base_model = Qwen2ForCausalLM(tiny_cfg)
    peft_model = get_peft_model(
        base_model,
        LoraConfig(r=4, lora_alpha=8, target_modules=["q_proj", "v_proj"], task_type="CAUSAL_LM"),
    )
    c3b_dir = tmp_path / "c3b_src"
    peft_model.save_pretrained(str(c3b_dir))
    work_dir = tmp_path / "harvest_work"
    work_dir.mkdir(parents=True, exist_ok=True)
    c3b_zip = Path(shutil.make_archive(str(work_dir / "vietlaw_c3b_sft_lora"), "zip", str(c3b_dir)))

    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(work_dir))
    resolved_dir, resolved_sha = harvest_on_policy_c3b.resolve_c3b_adapter(str(c3b_zip))
    assert resolved_dir is not None and resolved_sha == harvest_on_policy_c3b._sha256_file(c3b_zip)
    loaded_peft = PeftModel.from_pretrained(Qwen2ForCausalLM(tiny_cfg), resolved_dir, is_trainable=False)

    telem = harvest_on_policy_c3b.harvest(
        prompts_file=str(v22_baseline_dir / "dpo_prompts_v22.jsonl"),
        init_adapter=str(c3b_zip),
        db_path=DEFAULT_DB_PATH,
        n_rollouts=2,
        max_new_tokens=12,
        max_prompt_tokens=64,
        smoke_steps=2,
        model_override=loaded_peft,
        tokenizer_override=_MiniCharVocabTokenizer(),
    )
    assert telem["counts"]["processed"] == 2
    assert telem["adapter_sha256"] == resolved_sha
    assert (work_dir / "vietlaw_v22_on_policy_dpo.zip").is_file()
    assert (work_dir / "vietlaw_v22_on_policy_dpo.zip.sha256").is_file()
    assert (work_dir / "harvest_telemetry.json").is_file()


def test_v22_dpo_rpo_trainer_exporter_guide_and_all_4_notebooks_sync(
    v22_baseline_dir: Path, tmp_path: Path
) -> None:
    # 1. DPO config defaults + RPODPOTrainer non-zero delta + SafeTimeBudgetCallback
    dpo_cfg = train_dpo_v2.build_dpo_config_kwargs(output_dir=tmp_path / "dpo", has_eval_dataset=True, dual_adapter_mode=True)
    assert dpo_cfg["num_train_epochs"] == pytest.approx(1.0)
    assert dpo_cfg["learning_rate"] == pytest.approx(5e-6)
    assert dpo_cfg["beta"] == pytest.approx(0.15)
    assert dpo_cfg["rpo_alpha"] == pytest.approx(0.15)
    assert dpo_cfg["eval_steps"] == 10
    assert dpo_cfg["save_steps"] == 10
    assert dpo_cfg["max_prompt_length"] == 2048
    assert dpo_cfg["max_length"] == 3072

    class _BaseLossTrainer:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            del args, kwargs

        def get_batch_loss_metrics(self, model: Any, batch: Dict[str, Any], train_eval: str = "train"):
            del model, batch, train_eval
            return torch.tensor(0.40), {"rewards/margins": 0.25}

    rpo_cls = train_dpo_v2.create_rpo_dpo_trainer_class(_BaseLossTrainer)
    tiny_model = Qwen2ForCausalLM(
        Qwen2Config(vocab_size=32, hidden_size=16, intermediate_size=32, num_hidden_layers=1, num_attention_heads=2, num_key_value_heads=2)
    )
    batch = {"chosen_input_ids": torch.tensor([[1, 2, 3, 4]]), "chosen_labels": torch.tensor([[-100, 2, 3, 4]])}
    t_no_rpo = rpo_cls(rpo_alpha=0.0)
    t_with_rpo = rpo_cls(rpo_alpha=0.15)
    loss_0, _ = t_no_rpo.get_batch_loss_metrics(tiny_model, batch)
    loss_rpo, m_rpo = t_with_rpo.get_batch_loss_metrics(tiny_model, batch)
    assert loss_0.item() == pytest.approx(0.40)
    assert loss_rpo.item() > loss_0.item()
    assert "rpo_nll_loss" in m_rpo and m_rpo["rpo_nll_loss"] > 0.0

    dpo_budget = train_dpo_v2.SafeTimeBudgetCallback(budget_hours=0.2)
    dpo_budget.start_ts = dpo_budget.start_ts - dpo_budget.budget_sec - 5.0
    dpo_ctrl = dpo_budget.on_step_end(
        types.SimpleNamespace(output_dir=str(tmp_path), logging_steps=10, save_steps=10, num_train_epochs=1.0, per_device_train_batch_size=1, gradient_accumulation_steps=16),
        TrainerState(global_step=13, max_steps=50),
        TrainerControl(),
    )
    assert dpo_ctrl.should_evaluate is True
    assert dpo_ctrl.should_save is True
    assert dpo_ctrl.should_training_stop is True

    # Gate 7 guard in validate_dpo_rows_clean
    asym_row = {
        "id": "ASYM_1",
        "prompt": [{"role": "user", "content": "Hỏi"}],
        "chosen": [{"role": "assistant", "content": "<think>Suy luận.</think>\n\nĐáp án chuẩn dài hơn một chút."}],
        "rejected": [{"role": "assistant", "content": "Đáp án sai thiếu thẻ think và độ dài tương đương."}],
    }
    with pytest.raises(ValueError, match="asymmetry"):
        train_dpo_v2.validate_dpo_rows_clean([asym_row], enforce_v22=True)

    # Prioritization of vietlaw_v22_on_policy_dpo.zip > artifacts_v22
    onpol_root = tmp_path / "prio_work"
    onpol_root.mkdir()
    onpol_src = tmp_path / "onpol_src"
    onpol_src.mkdir()
    (onpol_src / "train_dpo_v2.jsonl").write_text('{"id":"ONPOL_PICKED"}\n', encoding="utf-8")
    (onpol_src / "val_dpo_v2.jsonl").write_text('{"id":"ONPOL_VAL"}\n', encoding="utf-8")
    shutil.make_archive(str(onpol_root / "vietlaw_v22_on_policy_dpo"), "zip", str(onpol_src))
    t_picked, v_picked = train_dpo_v2.resolve_dpo_dataset_files(
        search_roots=[str(onpol_root), str(v22_baseline_dir)],
        extract_dir=tmp_path / "ext_prio",
    )
    assert t_picked and "ONPOL_PICKED" in Path(t_picked).read_text(encoding="utf-8")
    assert v_picked and Path(v_picked).is_file()

    # 2. Export & Guide parity
    exp_roots = export_gguf_awq_v2._default_search_roots()
    if (_TRAINING_DIR / "artifacts_v21").is_dir() and (_TRAINING_DIR / "artifacts").is_dir():
        idx_21 = exp_roots.index(str(_TRAINING_DIR / "artifacts_v21"))
        idx_20 = exp_roots.index(str(_TRAINING_DIR / "artifacts"))
        assert idx_21 < idx_20
    fake_base = tmp_path / "exp_discovery"
    for folder in ("artifacts_v22", "artifacts_v21", "artifacts"):
        (fake_base / folder).mkdir(parents=True)
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("VIETLAW_SEARCH_ROOTS", raising=False)
        mp.setattr(export_gguf_awq_v2, "_SCRIPT_PATH", fake_base / "export_gguf_awq_v2.py")
        sim_roots = export_gguf_awq_v2._default_search_roots()
    assert (
        sim_roots.index(str(fake_base / "artifacts_v22"))
        < sim_roots.index(str(fake_base / "artifacts_v21"))
        < sim_roots.index(str(fake_base / "artifacts"))
    )

    c4_zip_root = tmp_path / "c4_export_root"
    c4_src = c4_zip_root / "c4_src"
    c4_src.mkdir(parents=True)
    (c4_src / "adapter_config.json").write_text('{"r": 8}\n', encoding="utf-8")
    shutil.make_archive(str(c4_zip_root / "vietlaw_c4_lora_7b"), "zip", str(c4_src))
    c4_found = export_gguf_awq_v2.resolve_adapter_dir(
        tag="c4", search_roots=[str(c4_zip_root)], extract_dir=tmp_path / "ext_c4"
    )
    assert c4_found is not None and (Path(c4_found) / "adapter_config.json").is_file()

    dpo_src = (_TRAINING_DIR / "train_dpo_v2.py").read_text(encoding="utf-8")
    exp_src = (_TRAINING_DIR / "export_gguf_awq_v2.py").read_text(encoding="utf-8")
    guide_src = _GUIDE_PATH.read_text(encoding="utf-8")
    for txt in (dpo_src, exp_src, guide_src):
        assert "vietlaw_c4_lora_7b" in txt
        assert "vietlaw_c4_dpo_lora_7b" not in txt
        assert not _EMOJI_RE.search(txt)
    for stage_marker in ("01_phase4_stage1_raft_sft_c3b.ipynb", "01b_phase4_harvest_on_policy_c3b.ipynb", "02_phase4_stage2_dpo_c4.ipynb", "03_phase4_stage3_export_gguf_awq.ipynb"):
        assert stage_marker in guide_src

    # 3. SHA-256 + zlib decode roundtrip across ALL 4 notebooks
    nb_pairs = (
        (train_raft_sft_v2.DEFAULT_NOTEBOOK_PATH, _TRAINING_DIR / "train_raft_sft_v2.py"),
        (harvest_on_policy_c3b.DEFAULT_NOTEBOOK_PATH, _TRAINING_DIR / "harvest_on_policy_c3b.py"),
        (train_dpo_v2.DEFAULT_NOTEBOOK_PATH, _TRAINING_DIR / "train_dpo_v2.py"),
        (export_gguf_awq_v2.DEFAULT_NOTEBOOK_PATH, _TRAINING_DIR / "export_gguf_awq_v2.py"),
    )
    for nb_path, py_path in nb_pairs:
        assert nb_path.is_file(), f"Missing notebook {nb_path}"
        raw_nb = nb_path.read_text(encoding="utf-8")
        assert not _EMOJI_RE.search(raw_nb)
        nb = json.loads(raw_nb)
        assert nb["nbformat"] == 4
        code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
        assert len(code_cells) == 2
        for cell in code_cells:
            src = "".join(cell["source"])
            ast.parse("\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("!")))

        py_bytes = py_path.read_bytes()
        expected_sha = hashlib.sha256(py_bytes).hexdigest()
        assert expected_sha in raw_nb

        c1_src = "".join(code_cells[0]["source"])
        ns: Dict[str, Any] = {}
        exec("\n".join(ln for ln in c1_src.splitlines() if ln.startswith(("EMBEDDED_SHA256", "EMBEDDED_ZLIB_B64", "    \"", ")"))), ns)
        assert ns["EMBEDDED_SHA256"] == expected_sha
        decoded = zlib.decompress(base64.b64decode(ns["EMBEDDED_ZLIB_B64"].encode("ascii")))
        assert decoded == py_bytes


def test_v22_recast_frozen_vocab_to_fp16_preserves_norms_and_hooks() -> None:
    torch.manual_seed(11)
    for recast_fn in (
        train_raft_sft_v2.recast_frozen_vocab_to_fp16,
        train_dpo_v2.recast_frozen_vocab_to_fp16,
    ):
        untied_cfg = Qwen2Config(
            vocab_size=64,
            hidden_size=16,
            intermediate_size=32,
            num_hidden_layers=1,
            num_attention_heads=2,
            num_key_value_heads=2,
            tie_word_embeddings=False,
            attn_implementation="sdpa",
        )
        base = Qwen2ForCausalLM(untied_cfg)
        for param in base.parameters():
            param.requires_grad = False
        base.enable_input_require_grads()

        recast_fn(base)

        assert base.get_output_embeddings().weight.dtype == torch.float16
        assert base.get_input_embeddings().weight.dtype == torch.float32
        assert base.model.norm.weight.dtype == torch.float32
        assert base.model.layers[0].input_layernorm.weight.dtype == torch.float32
        assert base.model.layers[0].post_attention_layernorm.weight.dtype == torch.float32
        assert base.model.layers[0].self_attn.q_proj.bias.dtype == torch.float32

        emb_out = base.get_input_embeddings()(torch.tensor([[1, 2, 3]], dtype=torch.long))
        assert emb_out.dtype == torch.float32
        assert emb_out.requires_grad is True

        # Simulated QLoRA under autocast with attn_implementation="sdpa" (fp32 embed/norm/q_proj.bias + untied fp16 lm_head)
        peft_sdpa = get_peft_model(
            base,
            LoraConfig(r=4, lora_alpha=8, target_modules=["q_proj", "v_proj"], lora_dropout=0.0, task_type="CAUSAL_LM"),
        )
        peft_sdpa.train()
        input_ids = torch.randint(0, 64, (2, 8), dtype=torch.long)
        attention_mask = torch.tensor([[1, 1, 1, 1, 1, 1, 0, 0], [1, 1, 1, 1, 1, 1, 1, 1]], dtype=torch.long)
        labels = input_ids.clone()
        labels[:, :3] = -100
        labels[0, 6:] = -100
        with torch.amp.autocast("cpu", dtype=torch.float16):
            sdpa_loss = train_raft_sft_v2.compute_chunked_causal_lm_loss(
                peft_sdpa,
                input_ids=input_ids,
                attention_mask=attention_mask,
                labels=labels,
                chunk_size=4,
            )
        assert torch.isfinite(sdpa_loss)
        sdpa_loss.backward()
        lora_grads = [p.grad for p in peft_sdpa.parameters() if p.requires_grad]
        assert lora_grads and all(g is not None and torch.isfinite(g).all() for g in lora_grads)

        # Tied embeddings must remain float32 so embed_tokens (and shared lm_head) never mismatches SDPA query dtype
        tied_cfg = Qwen2Config(
            vocab_size=64,
            hidden_size=16,
            intermediate_size=32,
            num_hidden_layers=1,
            num_attention_heads=2,
            num_key_value_heads=2,
            tie_word_embeddings=True,
        )
        tied_base = Qwen2ForCausalLM(tied_cfg)
        for param in tied_base.parameters():
            param.requires_grad = False
        tied_base.enable_input_require_grads()

        recast_fn(tied_base)

        assert tied_base.get_input_embeddings().weight.dtype == torch.float32
        assert tied_base.get_output_embeddings().weight.dtype == torch.float32


def test_v22_chunked_causal_lm_loss_equivalence_and_chunked_ce_trainer(tmp_path: Path) -> None:
    torch.manual_seed(42)
    cfg = Qwen2Config(
        vocab_size=64,
        hidden_size=16,
        intermediate_size=32,
        num_hidden_layers=1,
        num_attention_heads=2,
        num_key_value_heads=2,
    )
    base = Qwen2ForCausalLM(cfg)
    model = get_peft_model(
        base,
        LoraConfig(r=4, lora_alpha=8, target_modules=["q_proj", "v_proj"], lora_dropout=0.0, task_type="CAUSAL_LM"),
    )
    model.train()

    input_ids = torch.randint(0, 64, (2, 16), dtype=torch.long)
    attention_mask = torch.ones_like(input_ids)
    labels = input_ids.clone()
    labels[:, :5] = -100

    std_loss = model(input_ids=input_ids, attention_mask=attention_mask, labels=labels).loss
    std_loss.backward()
    std_grads = {
        name: param.grad.detach().clone()
        for name, param in model.named_parameters()
        if param.requires_grad and param.grad is not None
    }
    assert len(std_grads) > 0

    model.zero_grad(set_to_none=True)
    chunked_loss = train_raft_sft_v2.compute_chunked_causal_lm_loss(
        model,
        input_ids=input_ids,
        attention_mask=attention_mask,
        labels=labels,
        chunk_size=4,
    )
    chunked_loss.backward()

    assert torch.allclose(chunked_loss.detach(), std_loss.detach(), atol=1e-5)
    for name, expected_grad in std_grads.items():
        actual_grad = dict(model.named_parameters())[name].grad
        assert actual_grad is not None, f"Missing gradient for {name}"
        assert torch.allclose(actual_grad, expected_grad, atol=1e-4), f"Grad mismatch on {name}"

    all_masked = torch.full_like(labels, -100)
    zero_loss = train_raft_sft_v2.compute_chunked_causal_lm_loss(
        model, input_ids=input_ids, attention_mask=attention_mask, labels=all_masked, chunk_size=4
    )
    assert float(zero_loss.item()) == pytest.approx(0.0)

    # Verify ChunkedCETrainer computes loss and runs a 1-step CPU train loop cleanly
    tiny_rows = [
        {"input_ids": input_ids[0].tolist(), "attention_mask": attention_mask[0].tolist(), "labels": labels[0].tolist()},
        {"input_ids": input_ids[1].tolist(), "attention_mask": attention_mask[1].tolist(), "labels": labels[1].tolist()},
    ]
    t_args = TrainingArguments(
        output_dir=str(tmp_path / "chunked_ce_out"),
        per_device_train_batch_size=1,
        gradient_accumulation_steps=2,
        max_steps=1,
        logging_steps=1,
        save_strategy="no",
        fp16=False,
        use_cpu=True,
        report_to="none",
        remove_unused_columns=False,
    )
    trainer = train_raft_sft_v2.ChunkedCETrainer(
        model=model,
        args=t_args,
        train_dataset=tiny_rows,
        chunk_size=4,
    )
    assert trainer.model_accepts_loss_kwargs is False
    assert trainer.loss_is_scaled_for_ga is False
    batch = {"input_ids": input_ids[:1], "attention_mask": attention_mask[:1], "labels": labels[:1]}
    computed = trainer.compute_loss(model, batch)
    expected_single = train_raft_sft_v2.compute_chunked_causal_lm_loss(
        model, input_ids=input_ids[:1], attention_mask=attention_mask[:1], labels=labels[:1], chunk_size=4
    )
    assert torch.allclose(computed.detach(), expected_single.detach(), atol=1e-6)
    train_out = trainer.train()
    assert train_out.training_loss > 0.0

    # Verify _compute_prose_eval_loss works when untied frozen lm_head is fp16 and embed_tokens stays fp32
    base_fp16 = Qwen2ForCausalLM(cfg)
    for param in base_fp16.get_input_embeddings().parameters():
        param.requires_grad = False
    for param in base_fp16.get_output_embeddings().parameters():
        param.requires_grad = False
    train_raft_sft_v2.recast_frozen_vocab_to_fp16(base_fp16)
    assert base_fp16.get_input_embeddings().weight.dtype == torch.float32
    assert base_fp16.get_output_embeddings().weight.dtype == torch.float16
    peft_fp16 = get_peft_model(
        base_fp16,
        LoraConfig(r=4, lora_alpha=8, target_modules=["q_proj", "v_proj"], task_type="CAUSAL_LM"),
    )
    prose_loss = train_raft_sft_v2._compute_prose_eval_loss(peft_fp16, tiny_rows, batch_size=1)
    assert prose_loss is not None and prose_loss > 0.0


def test_v22_harvester_char_ratio_gate7_and_oom_batch_fallback() -> None:
    import inspect

    class _SkewedRatioTokenizer:
        """Emits identical token counts even when stripped character lengths differ drastically."""

        def encode(self, text: str, add_special_tokens: bool = False) -> List[int]:
            del text, add_special_tokens
            return list(range(20))

    chosen_txt = "A" * 200
    too_short_rej = "B" * 100  # char ratio 0.50 < 0.75 while token ratio = 1.0
    too_long_rej = "C" * 300   # char ratio 1.50 > 1.30 while token ratio = 1.0
    balanced_rej = "D" * 190   # char ratio 0.95 and token ratio = 1.0

    ok_short, info_short = harvest_on_policy_c3b.check_gate7_pair(
        chosen_txt, too_short_rej, tokenizer=_SkewedRatioTokenizer()
    )
    assert ok_short is False
    assert info_short["reason"] == "char_length_ratio_out_of_bounds"

    ok_long, info_long = harvest_on_policy_c3b.check_gate7_pair(
        chosen_txt, too_long_rej, tokenizer=_SkewedRatioTokenizer()
    )
    assert ok_long is False
    assert info_long["reason"] == "char_length_ratio_out_of_bounds"

    ok_good, info_good = harvest_on_policy_c3b.check_gate7_pair(
        chosen_txt, balanced_rej, tokenizer=_SkewedRatioTokenizer()
    )
    assert ok_good is True
    assert info_good["char_ratio"] == pytest.approx(0.95)

    sig = inspect.signature(harvest_on_policy_c3b.generate_rollouts_hf)
    assert sig.parameters["batch_size"].default == 4

    class _OOMGenerateModel:
        def __init__(self) -> None:
            self.seen_batch_sizes: List[int] = []
            self.training = False

        def eval(self) -> None:
            self.training = False

        def train(self) -> None:
            self.training = True

        def parameters(self):
            yield torch.zeros(1)

        def generate(self, **kwargs: Any):
            n_seq = int(kwargs.get("num_return_sequences", 1))
            self.seen_batch_sizes.append(n_seq)
            if n_seq > 1:
                raise RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB")
            prompt_ids = kwargs["input_ids"]
            gen = torch.full((1, 4), 42, dtype=torch.long)
            return torch.cat([prompt_ids, gen], dim=1)

    oom_model = _OOMGenerateModel()
    rollouts = harvest_on_policy_c3b.generate_rollouts_hf(
        oom_model,
        _MiniCharVocabTokenizer(),
        [{"role": "user", "content": "Hỏi pháp luật"}],
        n_rollouts=4,
        max_new_tokens=4,
    )
    assert len(rollouts) == 4
    assert oom_model.seen_batch_sizes == [4, 1, 1, 1, 1]


def test_v22_dpo_t4_safe_trainer_chunked_nll_and_sequential_oom_fallback() -> None:
    import contextlib

    torch.manual_seed(7)
    cfg = Qwen2Config(
        vocab_size=64,
        hidden_size=16,
        intermediate_size=32,
        num_hidden_layers=1,
        num_attention_heads=2,
        num_key_value_heads=2,
    )
    base = Qwen2ForCausalLM(cfg)
    peft_m = get_peft_model(
        base,
        LoraConfig(r=4, lora_alpha=8, target_modules=["q_proj", "v_proj"], lora_dropout=0.0, task_type="CAUSAL_LM"),
        adapter_name="policy",
    )
    peft_m.add_adapter(
        "reference",
        LoraConfig(r=4, lora_alpha=8, target_modules=["q_proj", "v_proj"], lora_dropout=0.0, task_type="CAUSAL_LM"),
    )
    for name, param in peft_m.named_parameters():
        if "reference" in name:
            param.requires_grad = False
            param.data.fill_(0.25)
    peft_m.set_adapter("policy")

    batch = {
        "prompt_input_ids": torch.tensor([[1, 2, 3, 4]], dtype=torch.long),
        "prompt_attention_mask": torch.tensor([[1, 1, 1, 1]], dtype=torch.long),
        "chosen_input_ids": torch.tensor([[5, 6, 7, 8, 9, 10]], dtype=torch.long),
        "chosen_attention_mask": torch.tensor([[1, 1, 1, 1, 1, 1]], dtype=torch.long),
        "rejected_input_ids": torch.tensor([[11, 12, 13, 14, 0]], dtype=torch.long),
        "rejected_attention_mask": torch.tensor([[1, 1, 1, 1, 0]], dtype=torch.long),
    }

    # 1. Verify chunked _compute_chosen_nll_from_batch matches exact full-logits CE
    c_ids = torch.cat([batch["prompt_input_ids"], batch["chosen_input_ids"]], dim=1)
    c_mask = torch.cat([batch["prompt_attention_mask"], batch["chosen_attention_mask"]], dim=1)
    c_lbl = torch.cat([torch.full_like(batch["prompt_input_ids"], -100), batch["chosen_input_ids"]], dim=1)
    exact_nll = peft_m(input_ids=c_ids, attention_mask=c_mask, labels=c_lbl).loss
    chunked_nll = train_dpo_v2._compute_chosen_nll_from_batch(peft_m, batch, chunk_size=3)
    assert torch.allclose(chunked_nll.detach(), exact_nll.detach(), atol=1e-5)

    # 2. Verify T4SafeDPOTrainer recovers from concatenated_forward OOM & preserves Dual-Adapter + rpo_alpha
    class _FakeOOMDPOBase:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.args = kwargs.get("args", types.SimpleNamespace(rpo_alpha=0.15))
            self.model = kwargs.get("model", peft_m)
            self.loss_type = "sigmoid"
            self.label_pad_token_id = -100
            self.padding_value = 0
            self.calls = 0

        @contextlib.contextmanager
        def null_ref_context(self):
            prev = self.model.active_adapter
            self.model.set_adapter("reference")
            try:
                yield
            finally:
                self.model.set_adapter(prev)

        def concatenated_forward(self, model: Any, batch_in: Dict[str, Any], is_ref_model: bool = False):
            del model, batch_in, is_ref_model
            self.calls += 1
            raise RuntimeError("CUDA out of memory during concatenated [2, 3072] forward")

        def get_batch_loss_metrics(self, model: Any, batch_in: Dict[str, Any], train_eval: str = "train"):
            del train_eval
            pol = self.concatenated_forward(model, batch_in, is_ref_model=False)
            ref = self.concatenated_forward(model, batch_in, is_ref_model=True)
            loss = -(pol["chosen_logps"] - pol["rejected_logps"] - (ref["chosen_logps"] - ref["rejected_logps"])).mean()
            return loss, {"rewards/margins": float((pol["chosen_logps"] - pol["rejected_logps"]).mean().item())}

    safe_cls = train_dpo_v2.create_t4_safe_dpo_trainer_class(
        train_dpo_v2.create_rpo_dpo_trainer_class(_FakeOOMDPOBase)
    )
    trainer = safe_cls(model=peft_m, args=types.SimpleNamespace(rpo_alpha=None), rpo_alpha=0.15)
    loss, metrics = trainer.get_batch_loss_metrics(peft_m, batch)
    assert trainer.calls == 2
    assert "rpo_nll_loss" in metrics and metrics["rpo_nll_loss"] == pytest.approx(float(exact_nll.item()), abs=1e-4)

    loss.backward()
    policy_grads = [p.grad for n, p in peft_m.named_parameters() if "policy" in n and p.requires_grad]
    ref_grads = [p.grad for n, p in peft_m.named_parameters() if "reference" in n]
    assert policy_grads and all(g is not None for g in policy_grads)
    assert all(g is None for g in ref_grads)

    # Check logps equivalence against full forward pass on rejected (masked pad token)
    r_ids = torch.cat([batch["prompt_input_ids"], batch["rejected_input_ids"]], dim=1)
    r_mask = torch.cat([batch["prompt_attention_mask"], batch["rejected_attention_mask"]], dim=1)
    r_lbl = torch.cat(
        [
            torch.full_like(batch["prompt_input_ids"], -100),
            batch["rejected_input_ids"].masked_fill(batch["rejected_attention_mask"] == 0, -100),
        ],
        dim=1,
    )
    with torch.no_grad():
        peft_m.set_adapter("policy")
        out_r = peft_m(input_ids=r_ids, attention_mask=r_mask).logits[..., :-1, :].float()
        s_r_lbl = r_lbl[..., 1:]
        r_mask_valid = s_r_lbl != -100
        safe_r_lbl = s_r_lbl.masked_fill(~r_mask_valid, 0)
        expected_rej_logp = (
            torch.gather(torch.log_softmax(out_r, dim=-1), -1, safe_r_lbl.unsqueeze(-1)).squeeze(-1) * r_mask_valid
        ).sum(dim=-1)
        seq_res = trainer.concatenated_forward(peft_m, batch, is_ref_model=False)
        assert torch.allclose(seq_res["rejected_logps"], expected_rej_logp, atol=1e-5)
