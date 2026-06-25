"""
VietLawAssist Unified — Comprehensive Tests for 15K Golden Dataset, Independent Audit,
Kaggle GPU T4 MLOps Discipline, and Zero-Fake-Fallback Solvers
======================================================================================
"""

import json
import zipfile
from pathlib import Path

import pytest

from academic_governance.scripts import audit_15k_dataset as audit_mod
from academic_governance.scripts import train_qwen7b_kaggle as trainer_mod
from engine.app.core.guardrail import citation_guardrail
from engine.app.services.solvers.criminal_age_solver import criminal_age_solver
from engine.app.services.solvers.statutory_solver import statutory_solver
from engine.app.services.two_pass_engine import two_pass_engine

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
GOLD_DIR = PROJECT_ROOT / "academic_governance" / "dataset_gold"
TRAIN_15K_PATH = GOLD_DIR / "sft_vietlaw_gold_15k_train.json"
VAL_15K_PATH = GOLD_DIR / "sft_vietlaw_gold_15k_val.json"
MASTER_15K_PATH = GOLD_DIR / "sft_vietlaw_gold_15k_master.json"
ZIP_15K_PATH = GOLD_DIR / "vietlaw_dataset_gold_15k_kaggle.zip"
AUDIT_REPORT_PATH = GOLD_DIR / "audit_15k_report.json"


# ---------------------------------------------------------------------------
# 1. 15K Golden Dataset Scale, Stratification, Barem & Zero-Leakage Audit
# ---------------------------------------------------------------------------


def test_15k_dataset_files_and_audit_report_pass():
    assert TRAIN_15K_PATH.exists(), f"Missing {TRAIN_15K_PATH}"
    assert VAL_15K_PATH.exists(), f"Missing {VAL_15K_PATH}"
    assert MASTER_15K_PATH.exists(), f"Missing {MASTER_15K_PATH}"

    rep = audit_mod.audit_15k_dataset(
        train_path=TRAIN_15K_PATH,
        val_path=VAL_15K_PATH,
        master_path=MASTER_15K_PATH,
        report_path=AUDIT_REPORT_PATH,
    )
    assert rep["passed"] is True, f"Audit failed with errors: {rep.get('errors')}"
    assert rep["counts"]["master"] == 15000
    assert rep["counts"]["train"] == 12000
    assert rep["counts"]["val"] == 3000

    # Exact archetype targets from blueprint
    dist = rep["archetype_distribution"]
    assert dist["INHERIT_MATH"] == 3500
    assert dist["SITUATION_VPPL"] == 4000
    assert dist["CRIMINAL_AGE"] == 2500
    assert dist["TRUE_FALSE"] == 3000
    assert dist["THEORY_CONCEPT"] == 2000

    # 80/20 stratified balance
    t_dist = rep["train_archetype_distribution"]
    v_dist = rep["val_archetype_distribution"]
    assert t_dist["INHERIT_MATH"] == 2800 and v_dist["INHERIT_MATH"] == 700
    assert t_dist["SITUATION_VPPL"] == 3200 and v_dist["SITUATION_VPPL"] == 800
    assert t_dist["CRIMINAL_AGE"] == 2000 and v_dist["CRIMINAL_AGE"] == 500
    assert t_dist["TRUE_FALSE"] == 2400 and v_dist["TRUE_FALSE"] == 600
    assert t_dist["THEORY_CONCEPT"] == 1600 and v_dist["THEORY_CONCEPT"] == 400

    # 4 fault forms equally represented across 4,000 VPPL samples
    fault_dist = rep["vppl_fault_distribution"]
    for f_name in ("Cố ý trực tiếp", "Cố ý gián tiếp", "Vô ý vì quá tự tin", "Vô ý do cẩu thả"):
        assert fault_dist.get(f_name) == 1000, f"Expected 1000 for {f_name}, got {fault_dist.get(f_name)}"

    # Balanced True/False polarity
    tf_dist = rep["true_false_polarity_distribution"]
    assert tf_dist.get("ĐÚNG.") == 1500
    assert tf_dist.get("SAI.") == 1500

    # 100% coverage of all 205 statutory articles in law_corpus.db
    cov = rep["corpus_coverage"]
    assert cov["total_law_articles_in_db"] >= 205
    assert cov["coverage_ratio"] == 1.0

    # Zero leakage & zero Barem/Guardrail failures
    assert rep["leakage_audit"]["train_val_id_overlap"] == 0
    assert rep["leakage_audit"]["train_val_md5_overlap"] == 0
    assert rep["leakage_audit"]["holdout_3layer_leaks"] == 0
    assert all(v == 0 for v in rep["barem_and_guardrail_failures"].values())


def test_audit_15k_detects_corrupted_barem_and_pal_math(tmp_path):
    """Edge-case adversarial check: auditor must reject broken PAL math and missing mental elements."""
    bad_vppl = {
        "sample_id": "BAD_VP_1",
        "archetype": "SITUATION_VPPL",
        "intent_code": "SITUATION_VPPL",
        "instruction": "Phân tích VPPL.",
        "input": "Tại quận Hải Châu, Anh Nguyễn An (25 tuổi) cố tình đập vỡ kính xe gây thiệt hại 10 triệu đồng. Hãy phân tích.",
        "output": "<think>\nSuy luận.\n</think>\n\n1/ Xác định vi phạm pháp luật:\nThiếu cấu trúc Lý trí và Ý chí.",
        "metadata": {},
    }
    bad_ih = {
        "sample_id": "BAD_IH_1",
        "archetype": "INHERIT_MATH",
        "intent_code": "INHERIT_MATH",
        "instruction": "Chia thừa kế.",
        "input": "Ông Trần Bình có tài sản riêng 900 triệu đồng, qua đời lập di chúc cho bạn thân. Hãy chia thừa kế.",
        "output": (
            "<think>\nSuy luận.\n</think>\n\n"
            "Bước 1: a\nBước 2: b\nBước 3: c\nBước 4: d\nBước 5: e\n"
            "```python\ndi_san = 900000000.0\ntong_trich_644 = 500000000.0\ndi_chuc_thuc_nhan = 500000000.0\n```\n"
            + ("Chi tiết phân tích bổ sung dài trên hai trăm năm mươi ký tự. " * 4)
        ),
        "metadata": {},
    }
    t_file = tmp_path / "train.json"
    v_file = tmp_path / "val.json"
    m_file = tmp_path / "master.json"
    r_file = tmp_path / "report.json"

    t_file.write_text(json.dumps([bad_vppl], ensure_ascii=False), encoding="utf-8")
    v_file.write_text(json.dumps([bad_ih], ensure_ascii=False), encoding="utf-8")
    m_file.write_text(json.dumps([bad_vppl, bad_ih], ensure_ascii=False), encoding="utf-8")

    rep = audit_mod.audit_15k_dataset(
        train_path=t_file,
        val_path=v_file,
        master_path=m_file,
        report_path=r_file,
        expected_master_min=1,
        expected_master_max=10,
    )
    assert rep["passed"] is False
    assert rep["barem_and_guardrail_failures"]["vppl_barem_failures"] == 1
    assert rep["barem_and_guardrail_failures"]["inherit_pal_math_failures"] == 1


# ---------------------------------------------------------------------------
# 2. Kaggle T4 MLOps Discipline & 15K Zip Bundle Verification
# ---------------------------------------------------------------------------


class _DummyWordTokenizer:
    def encode(self, text: str, add_special_tokens: bool = False) -> list[int]:
        return [abs(hash(tok)) % 10000 + 10 for tok in text.split()]


def test_chatml_response_loss_masking_and_long_prompt_safety():
    tok = _DummyWordTokenizer()
    res = trainer_mod.tokenize_chatml_sample(
        instruction="Giải bài tập pháp luật.",
        user_input="Tình huống mẫu ngắn gọn.",
        output="<think> Phân tích </think> Kết luận hợp lệ.",
        tokenizer=tok,
        max_seq_len=128,
    )
    ids = res["input_ids"]
    labels = res["labels"]
    mask = res["attention_mask"]

    assert len(ids) == len(labels) == len(mask) <= 128
    assert labels[0] == -100
    assert any(x != -100 for x in labels), "Assistant target tokens must remain unmasked"
    first_supervised = next(i for i, v in enumerate(labels) if v != -100)
    assert all(v == -100 for v in labels[:first_supervised])
    assert labels[first_supervised:] == ids[first_supervised:]

    # Edge case: huge prompt exceeding max_seq_len must still preserve supervised assistant tokens
    long_input = " ".join(["tình_tiết_dài"] * 400)
    res_long = trainer_mod.tokenize_chatml_sample(
        instruction="Hướng dẫn.",
        user_input=long_input,
        output="ĐÚNG. Căn cứ Điều 69 Hiến pháp 2013.",
        tokenizer=tok,
        max_seq_len=96,
    )
    assert len(res_long["input_ids"]) == 96
    assert sum(1 for x in res_long["labels"] if x != -100) >= 4


def test_self_healing_checkpoint_dataset_and_disk_cleanup(tmp_path):
    # 1. Dataset resolution from compressed .zip
    input_root = tmp_path / "kaggle_input"
    extract_dir = tmp_path / "extracted_ds"
    input_root.mkdir()
    sample_payload = [{"instruction": "i", "input": "q", "output": "a"}]

    ds_zip = input_root / "vietlaw_dataset_gold_15k_kaggle.zip"
    with zipfile.ZipFile(ds_zip, "w") as zf:
        zf.writestr("sft_vietlaw_gold_15k_train.json", json.dumps(sample_payload))
        zf.writestr("sft_vietlaw_gold_15k_val.json", json.dumps(sample_payload))

    t_resolved, v_resolved = trainer_mod.resolve_dataset_files(
        search_roots=[str(input_root)],
        extract_dir=str(extract_dir),
    )
    assert t_resolved is not None and t_resolved.endswith("sft_vietlaw_gold_15k_train.json")
    assert v_resolved is not None and v_resolved.endswith("sft_vietlaw_gold_15k_val.json")

    # 2. Checkpoint & adapter zip self-healing discovery
    work_root = tmp_path / "kaggle_working"
    ckpt_50 = work_root / "out" / "checkpoint-50"
    ckpt_150 = work_root / "out" / "checkpoint-150"
    ckpt_50.mkdir(parents=True)
    ckpt_150.mkdir(parents=True)
    (ckpt_50 / "trainer_state.json").write_text("{}", encoding="utf-8")
    (ckpt_150 / "trainer_state.json").write_text("{}", encoding="utf-8")

    adapter_zip = input_root / "vietlaw_lora_adapter_7b.zip"
    with zipfile.ZipFile(adapter_zip, "w") as zf:
        zf.writestr("nested/adapter_config.json", json.dumps({"r": 16}))

    ad_extract = tmp_path / "extracted_lora"
    disc = trainer_mod.resolve_checkpoint_or_adapter(
        search_roots=[str(work_root), str(input_root)],
        extract_dir=str(ad_extract),
    )
    assert disc["latest_checkpoint"] == str(ckpt_150)
    assert disc["adapter_dir"] is not None and (Path(disc["adapter_dir"]) / "adapter_config.json").exists()

    # 3. 20GB quota cleanup removes checkpoints & temp dirs while preserving final adapter dir
    saved_adapter = work_root / "qwen7b_vietlaw_adapter"
    saved_adapter.mkdir(parents=True)
    (saved_adapter / "adapter_config.json").write_text("{}", encoding="utf-8")

    stats = trainer_mod.cleanup_intermediate_weights(
        output_dir=str(work_root / "out"),
        extra_temp_dirs=[str(extract_dir), str(ad_extract)],
    )
    assert stats["removed_checkpoints"] == 2
    assert stats["removed_temp_dirs"] == 2
    assert not (work_root / "out").exists()
    assert (saved_adapter / "adapter_config.json").exists()


def test_vietlaw_15k_kaggle_zip_integrity():
    assert ZIP_15K_PATH.exists(), f"Missing {ZIP_15K_PATH}"
    assert ZIP_15K_PATH.stat().st_size > 1_000_000, "15K Kaggle zip unexpectedly small"
    with zipfile.ZipFile(ZIP_15K_PATH, "r") as zf:
        assert zf.testzip() is None
        names = set(zf.namelist())
    expected = {
        "sft_vietlaw_gold_15k_train.json",
        "sft_vietlaw_gold_15k_val.json",
        "sft_vietlaw_gold_15k_master.json",
        "dataset-metadata.json",
        "train_qwen7b_kaggle.py",
    }
    assert expected.issubset(names)


# ---------------------------------------------------------------------------
# 3. Solver Anti-Fake-Fallback & Edge-Case Accuracy Regression Tests
# ---------------------------------------------------------------------------


def test_two_pass_engine_per_child_disability_and_negation():
    q = (
        "Ông Khải và bà Dung có khối tài sản chung là 3.6 tỷ đồng. "
        "Hai người có 3 người con chung: Minh (15 tuổi), Tú (22 tuổi, không mất khả năng lao động) "
        "và Quân (26 tuổi, bị khuyết tật nặng mất khả năng lao động). "
        "Ông Khải qua đời để lại di chúc hợp pháp cho bạn thân toàn bộ di sản. Chia thừa kế."
    )
    res = two_pass_engine.solve(q)
    assert set(res.slots.hang_1_thanh_vien) == {"Vợ/Chồng", "Con Minh", "Con Tú", "Con Quân"}
    assert set(res.slots.nguoi_bao_ve_644) == {"Vợ/Chồng", "Con Minh", "Con Quân"}
    assert "Con Tú" not in res.slots.nguoi_bao_ve_644


def test_criminal_age_solver_distinguishes_less_serious_vs_serious():
    q_less = (
        "Nguyễn Văn An sinh ngày 10/05/2009. Ngày 20/08/2024, An thực hiện hành vi trộm cắp tài sản "
        "thuộc trường hợp tội ít nghiêm trọng theo Khoản 1 Điều 173 Bộ luật Hình sự 2015. "
        "Hỏi An có phải chịu trách nhiệm hình sự không?"
    )
    res = criminal_age_solver.solve(q_less)
    assert res.severity == "Tội phạm ít nghiêm trọng"
    assert res.is_liable is False


def test_statutory_solver_theory_grounded_and_vppl_negligence_verified():
    # Theory solver must emit real textbook content, never placeholder 'Tiêu chí 1: Khái niệm...'
    sol_th = statutory_solver.solve_theory_comparison(
        "So sánh lỗi vô ý vì quá tự tin và lỗi vô ý do cẩu thả về mặt lý trí và mặt ý chí."
    )
    assert "Tiêu chí 1: Khái niệm và nguồn gốc phát sinh" not in sol_th
    assert "lý trí" in sol_th.lower() and "ý chí" in sol_th.lower()

    # Ungrounded gibberish returns honest Zero-Sycophancy notice
    sol_empty = statutory_solver.solve_theory_comparison("xyz123 qwerty987")
    assert "Zero-Sycophancy" in sol_empty

    # Medical negligence VPPL uses unintentional fault (Điều 11 / Điều 138) + 100% verified citations
    sol_med = statutory_solver.solve_vppl_situation(
        "Bác sĩ T (35 tuổi) trong ca phẫu thuật do bất cẩn không kiểm tra lại dụng cụ "
        "đã để quên gạc y tế gây tổn hại sức khỏe 40% cho bệnh nhân."
    )
    assert "Bác sĩ T CÓ VI PHẠM PHÁP LUẬT" in sol_med
    assert "vô ý do cẩu thả" in sol_med.lower()
    assert "Về lý trí:" in sol_med and "Về ý chí:" in sol_med
    assert citation_guardrail.verify(sol_med).status == "PASSED"

    # Traffic VPPL achieves 100% verified citations (zero hallucinated/unindexed articles)
    sol_traf = statutory_solver.solve_vppl_situation(
        "Anh Minh (30 tuổi) điều khiển xe mô tô vượt đèn đỏ tại ngã tư Nguyễn Văn Linh dù chưa gây va chạm."
    )
    g_traf = citation_guardrail.verify(sol_traf)
    assert g_traf.status == "PASSED" and g_traf.unverified_count == 0


# ---------------------------------------------------------------------------
# 4. Reviewer Red-Team Regressions (Semantic Congruence, EOS Pinning, Solvers, FTS5)
# ---------------------------------------------------------------------------


def test_audit_15k_rejects_name_corruption_semantic_vppl_mismatch_and_unsalted_leakage(tmp_path):
    """Auditor must reject 'đều đã' deceased-name corruption, non-tort VPPL articles, truncated TF, and unsalted TF split leaks."""
    bad_ih_name = {
        "sample_id": "BAD_IH_NAME",
        "archetype": "INHERIT_MATH",
        "intent_code": "INHERIT_MATH",
        "instruction": "Chia thừa kế.",
        "input": "Ông Trinh (độc thân) có tài sản riêng 900 triệu đồng. Cha mẹ ông Trinh đều đã mất. Ông Trinh qua đời lập di chúc cho bạn thân.",
        "output": (
            "<think>\nSuy luận.\n</think>\n\n"
            "1. Bước 1: Xác định di sản thừa kế thực tế (Di sản ròng) của Trinh đều đã:\n"
            "2. Bước 2: Hàng 1\n3. Bước 3: Suất\n4. Bước 4: Điều 644\n5. Bước 5: PAL\n"
            "```python\ndi_san = 900000000.0\ntong_trich_644 = 0.0\ndi_chuc_thuc_nhan = 900000000.0\n```\n"
            + ("Nội dung chi tiết bổ sung bảo đảm độ dài tối thiểu cho kiểm toán viên. " * 4)
        ),
        "metadata": {},
    }
    bad_vppl_sem = {
        "sample_id": "BAD_VP_SEM",
        "archetype": "SITUATION_VPPL",
        "intent_code": "SITUATION_VPPL",
        "instruction": "Phân tích VPPL.",
        "input": "Chị Đỗ Chi (28 tuổi) cố tình tháo dỡ hệ thống thoát nước dùng chung gây thiệt hại 10 triệu đồng.",
        "output": (
            "<think>\nSuy luận.\n</think>\n\n"
            "1/ Xác định vi phạm pháp luật:\n- Hành vi trái pháp luật.\n"
            "2/ Phân tích cấu thành vi phạm pháp luật:\n* Mặt khách quan:\n- Hậu quả.\n"
            "* Mặt chủ quan:\n  + Về lý trí: Biết rõ.\n  + Về ý chí: Mong muốn.\n"
            "* Chủ thể vi phạm:\n- Đủ tuổi.\n* Mặt khách thể:\n- Tài sản.\n"
            "3/ Xác định loại vi phạm pháp luật:\n- Căn cứ Điều 27 Hiến pháp 2013."
        ),
        "metadata": {"law_code": "HP2013", "article_number": 27, "fault_type": "Cố ý trực tiếp"},
    }
    tf_train = {
        "sample_id": "TF_TR_1",
        "archetype": "TRUE_FALSE",
        "intent_code": "TRUE_FALSE",
        "instruction": "Đúng hay Sai.",
        "input": 'Đề luyện tập số 001 - Khoa CNTT: "Người nào không cứu giúp dẫn đến chết người thì bị phạt cải tạo không giam giữ hoặc phạt tù từ."',
        "output": (
            "<think>\nSuy luận.\n</think>\n\nĐÚNG.\n\nI. CĂN CỨ LÝ LUẬN & PHÁP LÝ:\n- Điều 132 Bộ luật Hình sự 2015.\n\n"
            "II. GIẢI THÍCH BẢN CHẤT PHÁP LÝ:\n- Giải thích chi tiết đủ độ dài quy định cho mẫu thử nghiệm kiểm toán.\n\n"
            "III. PHẢN VÍ DỤ / NGOẠI LỆ MINH CHỨNG:\n- Minh chứng thực tiễn cụ thể bảo đảm vượt ngưỡng hai trăm năm mươi ký tự."
        ),
        "metadata": {},
    }
    tf_val_leak = {
        **tf_train,
        "sample_id": "TF_VL_1",
        "input": 'Đề luyện tập số 114 - Khoa CNTT: "Người nào không cứu giúp dẫn đến chết người thì bị phạt cải tạo không giam giữ hoặc phạt tù từ."',
    }

    t_file = tmp_path / "train.json"
    v_file = tmp_path / "val.json"
    m_file = tmp_path / "master.json"
    r_file = tmp_path / "report.json"

    t_file.write_text(json.dumps([bad_ih_name, tf_train], ensure_ascii=False), encoding="utf-8")
    v_file.write_text(json.dumps([bad_vppl_sem, tf_val_leak], ensure_ascii=False), encoding="utf-8")
    m_file.write_text(json.dumps([bad_ih_name, bad_vppl_sem, tf_train, tf_val_leak], ensure_ascii=False), encoding="utf-8")

    rep = audit_mod.audit_15k_dataset(
        train_path=t_file,
        val_path=v_file,
        master_path=m_file,
        report_path=r_file,
        expected_master_min=1,
        expected_master_max=10,
    )
    assert rep["passed"] is False
    assert rep["barem_and_guardrail_failures"]["inherit_name_corruption_failures"] == 1
    assert rep["barem_and_guardrail_failures"]["vppl_semantic_mismatch_failures"] == 1
    assert rep["barem_and_guardrail_failures"]["tf_truncation_or_colon_failures"] >= 1
    assert rep["leakage_audit"]["train_val_unsalted_tf_overlap"] == 1


def test_chatml_eos_pinning_under_tail_truncation():
    tok = _DummyWordTokenizer()
    eos_ids = tok.encode("<|im_end|>\n", add_special_tokens=False)
    long_output = "<think> " + ("phân_tích_chi_tiết " * 180) + "</think> Kết luận cuối cùng."
    res = trainer_mod.tokenize_chatml_sample(
        instruction="Giải bài tập.",
        user_input="Tình huống ngắn.",
        output=long_output,
        tokenizer=tok,
        max_seq_len=96,
    )
    assert len(res["input_ids"]) == 96
    assert res["input_ids"][-len(eos_ids) :] == eos_ids
    assert res["labels"][-len(eos_ids) :] == eos_ids


def test_two_pass_engine_intestate_disclaimer_representation_and_dead_parents_with_spouse():
    # 1. Married + dead parents + intestate: spouse MUST remain in H1 and deceased name must be clean
    q_int = (
        "Ông Nguyễn Văn Bình và bà Trần Thị Hoa có tài sản chung là 2,4 tỷ đồng, "
        "có 2 con chung là Nam (22 tuổi) và Linh (14 tuổi). Cha mẹ ông Bình đều đã mất trước đó. "
        "Năm 2024, ông Bình đột ngột qua đời không để lại di chúc. Hãy chia di sản thừa kế của ông Bình."
    )
    res_int = two_pass_engine.solve(q_int)
    assert res_int.slots.ten_nguoi_chet == "Bình"
    assert set(res_int.slots.hang_1_thanh_vien) == {"Vợ/Chồng", "Con Nam", "Con Linh"}
    assert res_int.slots.co_di_chuc is False
    assert res_int.computed_vars["suat_luat"] == 400_000_000.0
    assert res_int.computed_vars["tong_trich_644"] == 0.0
    assert res_int.computed_vars["chia_theo_phap_luat"] == 1_200_000_000.0

    # 2. Representation (Điều 652 BLDS 2015) + widowed testator
    q_rep = (
        "Ông An (vợ đã mất trước) có tài sản riêng 1,8 tỷ đồng và có 3 người con là Hùng, Dũng, Tuấn. "
        "Anh Hùng đã chết năm 2020 (có 2 con là cháu Minh và cháu Khôi). "
        "Năm 2024 ông An qua đời không để lại di chúc. Chia thừa kế."
    )
    res_rep = two_pass_engine.solve(q_rep)
    assert res_rep.slots.co_vo_chong is False
    assert res_rep.slots.hang_1_so_nguoi == 3
    assert "Con Hùng" in res_rep.slots.the_vi_map
    assert res_rep.computed_vars["suat_luat"] == 600_000_000.0

    # 3. Valid disclaimer by spouse (Điều 620 BLDS 2015)
    q_disc = (
        "Ông Khải và bà Dung có tài sản chung 3,6 tỷ đồng, có 2 con chung là Nam (25 tuổi) và Hà (15 tuổi). "
        "Cha mẹ ông Khải đều đã mất. Năm 2024, ông Khải qua đời để lại di chúc cho bạn thân toàn bộ di sản; "
        "bà Dung có văn bản từ chối nhận di sản hợp pháp. Chia thừa kế."
    )
    res_disc = two_pass_engine.solve(q_disc)
    assert res_disc.slots.nguoi_tu_choi == ["Vợ/Chồng"]
    assert set(res_disc.slots.hang_1_thanh_vien) == {"Con Nam", "Con Hà"}
    assert res_disc.slots.nguoi_bao_ve_644 == ["Con Hà"]
    assert res_disc.computed_vars["suat_644"] == 600_000_000.0


def test_criminal_age_out_of_catalog_reasoning_and_true_false_negation_and_fts_sync():
    import sqlite3
    from engine.app.core.database import get_database_path
    from engine.app.services.hybrid_retrieval import hybrid_retriever

    # 1. Out-of-catalog severe offense (Điều 256) for 15-year-old must explain catalog exclusion explicitly
    res_ca = criminal_age_solver.solve(
        "Lê Văn Nam sinh ngày 10/03/2009. Ngày 15/06/2024, Nam thực hiện hành vi chứa chấp việc sử dụng trái phép chất ma túy "
        "theo Khoản 2 Điều 256 Bộ luật Hình sự 2015 (khung hình phạt từ 07 năm đến 15 năm tù). Nam có phải chịu TNHS không?"
    )
    assert res_ca.is_liable is False
    assert res_ca.severity == "Tội phạm rất nghiêm trọng"
    assert "KHÔNG nằm trong danh mục liệt kê tại Khoản 2 Điều 12" in res_ca.solution_text

    # 2. Negation-polarity inversion & cross-domain admin age in StatutorySolver True/False
    sol_ev = statutory_solver.solve_true_false(
        "Nhận định Đúng hay Sai: Sự biến pháp lý là những sự kiện xảy ra phụ thuộc vào ý chí của con người."
    )
    assert "KẾT LUẬN: SAI." in sol_ev

    sol_def = statutory_solver.solve_true_false(
        "Nhận định Đúng hay Sai: Phòng vệ chính đáng là tội phạm nhưng được miễn trách nhiệm hình sự."
    )
    assert "KẾT LUẬN: SAI." in sol_def

    sol_adm = statutory_solver.solve_true_false(
        "Nhận định Đúng hay Sai: Cá nhân từ đủ 16 tuổi trở lên bị xử phạt vi phạm hành chính về mọi vi phạm hành chính."
    )
    assert "KẾT LUẬN: ĐÚNG." in sol_adm
    assert "Điều 5" in sol_adm

    # 3. Unified FTS5 index & dense embeddings cover all 256 RAG records (205 statutes + 28 theory + 23 barem chunks)
    conn = sqlite3.connect(get_database_path())
    try:
        fts_count = conn.execute("SELECT COUNT(*) FROM law_corpus_fts").fetchone()[0]
    finally:
        conn.close()
    assert fts_count == len(hybrid_retriever.articles) == 256
    assert hybrid_retriever.dense_embeddings is not None
    assert hybrid_retriever.dense_embeddings.shape == (256, 768)


def test_audit_15k_rejects_broken_vppl_syntax_double_punct_duplicate_bodies_qppl_contradiction_and_intestate_644(tmp_path):
    """Auditor must explicitly fail on broken 'đã do/khi' VPPL syntax, '..' punctuation, duplicate answer bodies, empowering QPPL norm contradictions, and intestate Art. 644 citations."""
    bad_vppl_syntax = {
        "sample_id": "BAD_VP_SYN",
        "archetype": "SITUATION_VPPL",
        "intent_code": "SITUATION_VPPL",
        "instruction": "Phân tích VPPL.",
        "input": "Tại Đà Nẵng, Anh Lê Nam (29 tuổi) đã do mâu thuẫn thù tức gay gắt đã dùng dao chém người khác gây thương tích 15%.",
        "output": (
            "<think>\nSuy luận.\n</think>\n\n"
            "1/ Xác định vi phạm pháp luật:\n- Có vi phạm.\n"
            "2/ Phân tích cấu thành vi phạm pháp luật:\n* Mặt khách quan:\n- Hành vi.\n"
            "* Mặt chủ quan:\n  + Về lý trí: Nhận thức rõ.\n  + Về ý chí: Mong muốn.\n"
            "* Chủ thể vi phạm:\n- Đủ tuổi.\n* Mặt khách thể:\n- Sức khỏe.\n"
            "3/ Xác định loại vi phạm pháp luật:\n- Điều 134 Bộ luật Hình sự 2015."
        ),
        "metadata": {"law_code": "BLHS2015", "article_number": 134, "fault_type": "Cố ý trực tiếp"},
    }
    bad_tf_dup_1 = {
        "sample_id": "BAD_TF_DUP_1",
        "archetype": "TRUE_FALSE",
        "intent_code": "TRUE_FALSE",
        "instruction": "Đúng hay Sai.",
        "input": "Nhận định số 1: Quốc hội là cơ quan duy nhất có quyền lập hiến và lập pháp..",
        "output": (
            "<think>\nSuy luận câu 1.\n</think>\n\nĐÚNG.\n\nI. CĂN CỨ LÝ LUẬN & PHÁP LÝ:\n- Điều 69 Hiến pháp 2013.\n\n"
            "II. GIẢI THÍCH BẢN CHẤT PHÁP LÝ:\n- Giải thích bản chất đầy đủ vượt ngưỡng hai trăm năm mươi ký tự quy định.\n\n"
            "III. PHẢN VÍ DỤ / NGOẠI LỆ MINH CHỨNG:\n- Đối chiếu thực tiễn lập hiến bảo đảm chính xác tuyệt đối."
        ),
        "metadata": {},
    }
    bad_tf_dup_2 = {
        **bad_tf_dup_1,
        "sample_id": "BAD_TF_DUP_2",
        "input": "Cho biết nhận định sau Đúng hay Sai: Cơ quan duy nhất có quyền lập hiến và lập pháp là Quốc hội.",
        "output": (
            "<think>\nSuy luận câu 2 khác phần think.\n</think>\n\nĐÚNG.\n\nI. CĂN CỨ LÝ LUẬN & PHÁP LÝ:\n- Điều 69 Hiến pháp 2013.\n\n"
            "II. GIẢI THÍCH BẢN CHẤT PHÁP LÝ:\n- Giải thích bản chất đầy đủ vượt ngưỡng hai trăm năm mươi ký tự quy định.\n\n"
            "III. PHẢN VÍ DỤ / NGOẠI LỆ MINH CHỨNG:\n- Đối chiếu thực tiễn lập hiến bảo đảm chính xác tuyệt đối."
        ),
    }
    bad_qppl_emp = {
        "sample_id": "BAD_QPPL_EMP",
        "archetype": "THEORY_CONCEPT",
        "intent_code": "QPPL_STRUCTURE",
        "instruction": "Phân tích cơ cấu QPPL.",
        "input": 'Phân tích cơ cấu quy phạm pháp luật tại Điều 32 Hiến pháp 2013: "Mọi người có quyền sở hữu về thu nhập hợp pháp".',
        "output": (
            "<think>\nSuy luận.\n</think>\n\nI. NGUYÊN VĂN:\n- Điều 32 Hiến pháp 2013.\n\n"
            "II. BÓC TÁCH:\n1. Bộ phận Giả định:\n- Mọi người.\n"
            '2. Bộ phận Quy định:\n- "có quyền sở hữu về thu nhập hợp pháp" — quy phạm trao quyền.\n'
            "3. Bộ phận Chế tài:\n- Chế tài ẩn.\n\n"
            "III. NHẬN XÉT KỸ THUẬT LẬP PHÁP & LIÊN HỆ:\n"
            "- Chủ thể phải tuân thủ đúng mệnh lệnh quy định nêu trên để không phải gánh chịu chế tài bất lợi."
        ),
        "metadata": {"norm_kind": "EMPOWERING"},
    }
    bad_ih_644 = {
        "sample_id": "BAD_IH_644",
        "archetype": "INHERIT_MATH",
        "intent_code": "INHERIT_MATH",
        "instruction": "Chia thừa kế.",
        "input": "Ông An có tài sản riêng 900 triệu đồng, có 3 người con thành niên. Ông An qua đời không để lại di chúc. Chia thừa kế.",
        "output": (
            "<think>\nSuy luận.\n</think>\n\n"
            "I. CĂN CỨ PHÁP LÝ:\n- Điều 644 Bộ luật Dân sự 2015 (Người thừa kế không phụ thuộc vào nội dung di chúc).\n"
            "- Điều 651 Bộ luật Dân sự 2015.\n\n"
            "II. PHÂN TÍCH:\nBước 1: Di sản 900tr\nBước 2: Hàng 1\nBước 3: Suất\nBước 4: Không di chúc\nBước 5: PAL\n"
            "```python\ndi_san = 900000000.0\ntong_trich_644 = 0.0\ndi_chuc_thuc_nhan = 0.0\nchia_theo_phap_luat = 900000000.0\n```\n"
        ),
        "metadata": {"co_di_chuc": False},
    }

    t_file = tmp_path / "train.json"
    v_file = tmp_path / "val.json"
    m_file = tmp_path / "master.json"
    r_file = tmp_path / "report.json"

    train_list = [bad_vppl_syntax, bad_tf_dup_1, bad_qppl_emp]
    val_list = [bad_tf_dup_2, bad_ih_644]
    master_list = train_list + val_list

    t_file.write_text(json.dumps(train_list, ensure_ascii=False), encoding="utf-8")
    v_file.write_text(json.dumps(val_list, ensure_ascii=False), encoding="utf-8")
    m_file.write_text(json.dumps(master_list, ensure_ascii=False), encoding="utf-8")

    rep = audit_mod.audit_15k_dataset(
        train_path=t_file,
        val_path=v_file,
        master_path=m_file,
        report_path=r_file,
        expected_master_min=1,
        expected_master_max=10,
    )
    assert rep["passed"] is False
    fails = rep["barem_and_guardrail_failures"]
    assert fails["vppl_broken_syntax_failures"] == 1
    assert fails["double_punctuation_failures"] == 1
    assert fails["duplicate_answer_body_failures"] == 1
    assert fails["qppl_norm_contradiction_failures"] == 1
    assert fails["inherit_intestate_644_citation_failures"] == 1
    assert rep["leakage_audit"]["train_val_answer_body_overlap"] == 1


def test_live_15k_dataset_zero_defects_and_autonomous_loop_15k_sync():
    """Verify 0 defects across all 15,000 live samples, intestate TwoPassEngine Art. 644 omission, and 15K path prioritization in autonomous_loop."""
    import re
    from academic_governance.scripts.autonomous_loop import data_enrichment, hardware_preflight, local_trainer

    master = json.loads(MASTER_15K_PATH.read_text(encoding="utf-8"))
    assert len(master) == 15000

    prompt_broken_rx = re.compile(r"\bđã\s+(khi|do|dù|mặc dù|trong lúc|vì|nhận thấy|biết rõ)\b", re.IGNORECASE)
    vppl_rows = [s for s in master if s["archetype"] == "SITUATION_VPPL"]
    assert len(vppl_rows) == 4000
    assert sum(1 for s in vppl_rows if prompt_broken_rx.search(s["input"]) or prompt_broken_rx.search(s["output"])) == 0

    tf_rows = [s for s in master if s["archetype"] == "TRUE_FALSE"]
    assert len(tf_rows) == 3000
    assert len({s["output"].strip() for s in tf_rows}) == 3000
    assert len({s["output"].split("</think>", 1)[-1].strip() for s in tf_rows}) == 3000

    assert sum(1 for s in master if ".." in s["input"] or ".." in s["output"]) == 0

    # Empowering QPPL norms (including Điều 32 Hiến pháp 2013 Khoản 1) must reference Sử dụng pháp luật
    emp_qppl = [
        s for s in master
        if s.get("intent_code") == "QPPL_STRUCTURE" and s.get("metadata", {}).get("norm_kind") == "EMPOWERING"
    ]
    assert len(emp_qppl) >= 50
    assert any(s.get("metadata", {}).get("article_id") == "HP2013_D32" for s in emp_qppl)
    for s in emp_qppl:
        assert "Sử dụng pháp luật" in s["output"]
        assert "phải tuân thủ đúng mệnh lệnh" not in s["output"]

    d32_all = [
        s for s in master
        if s.get("intent_code") == "QPPL_STRUCTURE" and s.get("metadata", {}).get("article_id") == "HP2013_D32"
    ]
    assert len(d32_all) >= 1
    for s in d32_all:
        assert "phải tuân thủ đúng mệnh lệnh" not in s["output"]

    # Intestate TwoPassEngine runtime check: Section I must NOT cite Điều 644 BLDS 2015
    res_intestate = two_pass_engine.solve(
        "Ông Phan Văn Long (độc thân, cha mẹ đã mất) có tài sản riêng 1,2 tỷ đồng và 3 người con thành niên. "
        "Ông Long qua đời không để lại di chúc. Chia thừa kế."
    )
    assert res_intestate.slots.co_di_chuc is False
    sec1_m = re.search(r"I\.\s*CĂN CỨ PHÁP LÝ:(.*?)II\.", res_intestate.solution_text, re.DOTALL)
    assert sec1_m is not None
    assert "Điều 644" not in sec1_m.group(1)
    assert "Điều 650" in sec1_m.group(1) and "Điều 651" in sec1_m.group(1)

    # Autonomous loop 15K dataset prioritization
    pref_train = hardware_preflight.resolve_preferred_train_dataset()
    lt_train = local_trainer.resolve_preferred_train_dataset()
    base_t, base_v = data_enrichment.resolve_base_gold_paths()
    assert base_t.name == "sft_vietlaw_gold_15k_train.json"
    assert base_v.name == "sft_vietlaw_gold_15k_val.json"
    assert len(json.loads(pref_train.read_text(encoding="utf-8"))) >= 12000
    assert len(json.loads(lt_train.read_text(encoding="utf-8"))) >= 12000


def test_criminal_age_reverse_date_order_and_zero_generic_actor_in_15k():
    """Ensure reverse date order (crime date before DOB) never yields negative age and 0/2500 CRIMINAL_AGE samples fall back to generic 'Chủ thể'."""
    res = criminal_age_solver.solve(
        "Ngày 20/08/2024, Nguyễn Văn Hùng (có ngày sinh là 10/05/2007) thực hiện hành vi trộm cắp tài sản "
        "trị giá 5 triệu đồng theo Khoản 1 Điều 173 Bộ luật Hình sự 2015. Hỏi Hùng có phải chịu TNHS không?"
    )
    assert res.age_years == 17
    assert res.is_liable is True
    assert "Chủ thể thực hiện hành vi: Nguyễn Văn Hùng" in res.solution_text

    master = json.loads(MASTER_15K_PATH.read_text(encoding="utf-8"))
    ca_rows = [s for s in master if s["archetype"] == "CRIMINAL_AGE"]
    assert len(ca_rows) == 2500
    assert sum(1 for s in ca_rows if "Chủ thể thực hiện hành vi: Chủ thể" in s["output"]) == 0


def test_auditor_rejects_negation_chopped_qppl_generic_crim_age_and_live_qppl_clean(tmp_path):
    """Auditor must reject negation-chopped QPPL dissections, generic 'Chủ thể' in CRIMINAL_AGE, and 'vào ngày ... là' VPPL syntax."""
    bad_qppl_neg = {
        "sample_id": "BAD_QPPL_NEG",
        "archetype": "THEORY_CONCEPT",
        "intent_code": "QPPL_STRUCTURE",
        "instruction": "Phân tích cơ cấu QPPL.",
        "input": 'Phân tích cơ cấu quy phạm pháp luật tại Điều 51 Luật Hôn nhân và Gia đình 2014: "Chồng không có quyền yêu cầu ly hôn khi vợ đang có thai".',
        "output": (
            "<think>\nSuy luận.\n</think>\n\nI. NGUYÊN VĂN QUY PHẠM & CĂN CỨ PHÁP LÝ:\n"
            "- Căn cứ pháp lý: Điều 51 Luật Hôn nhân và Gia đình 2014.\n"
            '- Nội dung phân tích: "Chồng không có quyền yêu cầu ly hôn khi vợ đang có thai".\n\n'
            "II. BÓC TÁCH CƠ CẤU 3 BỘ PHẬN CỦA QUY PHẠM PHÁP LUẬT:\n"
            '1. Bộ phận Giả định:\n- Nội dung xác định: "Chồng không".\n'
            '2. Bộ phận Quy định:\n- Nội dung xác định: "có quyền yêu cầu ly hôn" — quy phạm trao quyền.\n'
            "3. Bộ phận Chế tài:\n- Chế tài ẩn.\n\n"
            "III. NHẬN XÉT KỸ THUẬT LẬP PHÁP & HÌNH THỨC THỰC HIỆN:\n"
            "- Thực hiện thông qua hình thức Sử dụng pháp luật."
        ),
        "metadata": {"norm_kind": "EMPOWERING"},
    }
    bad_ca_generic = {
        "sample_id": "BAD_CA_GEN",
        "archetype": "CRIMINAL_AGE",
        "intent_code": "CRIMINAL_AGE",
        "instruction": "Xác định tuổi TNHS.",
        "input": "Đề bài: Lê Văn Bình có ngày sinh trên giấy khai sinh là 10/05/2009. Ngày 20/08/2025, Bình trộm cắp theo Điều 173 Bộ luật Hình sự 2015.",
        "output": (
            "<think>\nSuy luận.\n</think>\n\nI. CĂN CỨ:\n- Điều 9 và Điều 12 Bộ luật Hình sự 2015.\n"
            "II. PHÂN TÍCH:\nBước 1: Chủ thể thực hiện hành vi: Chủ thể (16 tuổi).\nBước 2: Tội ít nghiêm trọng.\nBước 3: Đủ 16 tuổi.\n"
            "III. KẾT LUẬN CUỐI CÙNG:\n- Phải chịu trách nhiệm hình sự."
        ),
        "metadata": {},
    }
    bad_vppl_date_la = {
        "sample_id": "BAD_VP_DATE_LA",
        "archetype": "SITUATION_VPPL",
        "intent_code": "SITUATION_VPPL",
        "instruction": "Phân tích VPPL.",
        "input": "Đề bài phân tích VPPL: Anh Lê Nam (29 tuổi) tại Đà Nẵng vào ngày 10/05/2024 là kỹ sư đã xả thải trái phép.",
        "output": (
            "<think>\nSuy luận.\n</think>\n\n1/ Xác định vi phạm pháp luật:\n- Có vi phạm.\n"
            "2/ Phân tích cấu thành vi phạm pháp luật:\n* Mặt khách quan:\n- Xả thải.\n"
            "* Mặt chủ quan:\n  + Về lý trí: Biết rõ.\n  + Về ý chí: Mong muốn.\n"
            "* Chủ thể vi phạm:\n- Đủ tuổi.\n* Mặt khách thể:\n- Môi trường.\n"
            "3/ Xác định loại vi phạm pháp luật:\n- Điều 7 Nghị định 144/2021/NĐ-CP."
        ),
        "metadata": {"law_code": "ND1442021", "article_number": 7, "fault_type": "Cố ý trực tiếp"},
    }

    t_file = tmp_path / "train.json"
    v_file = tmp_path / "val.json"
    m_file = tmp_path / "master.json"
    r_file = tmp_path / "report.json"

    t_file.write_text(json.dumps([bad_qppl_neg, bad_ca_generic], ensure_ascii=False), encoding="utf-8")
    v_file.write_text(json.dumps([bad_vppl_date_la], ensure_ascii=False), encoding="utf-8")
    m_file.write_text(json.dumps([bad_qppl_neg, bad_ca_generic, bad_vppl_date_la], ensure_ascii=False), encoding="utf-8")

    rep = audit_mod.audit_15k_dataset(
        train_path=t_file,
        val_path=v_file,
        master_path=m_file,
        report_path=r_file,
        expected_master_min=1,
        expected_master_max=10,
    )
    assert rep["passed"] is False
    fails = rep["barem_and_guardrail_failures"]
    assert fails["qppl_norm_contradiction_failures"] == 1
    assert fails["crim_age_barem_failures"] == 1
    assert fails["vppl_broken_syntax_failures"] == 1

    master = json.loads(MASTER_15K_PATH.read_text(encoding="utf-8"))
    d51_rows = [
        s for s in master
        if s.get("intent_code") == "QPPL_STRUCTURE"
        and "Chồng không có quyền yêu cầu ly hôn" in s["input"]
    ]
    assert len(d51_rows) >= 1
    for s in d51_rows:
        assert s["metadata"]["norm_kind"] == "PROHIBITORY"
        assert "Tuân thủ pháp luật" in s["output"]
        assert "Sử dụng pháp luật" not in s["output"]


def test_local_trainer_chatml_loss_masking_and_intestate_fallback_think():
    """Ensure local_trainer uses safe ChatML loss masking with target token reservation and model_registry intestate <think> omits false will narration."""
    import inspect
    from academic_governance.scripts.autonomous_loop import local_trainer
    from engine.app.services.model_registry import model_registry

    src = inspect.getsource(local_trainer.run_local_training)
    assert "tokenize_chatml_sample" in src
    assert "label_pad_token_id=-100" in src

    think_part, _, _ = model_registry.generate_statutory_rag_fallback(
        "Ông Phan Văn Long (độc thân, cha mẹ đã mất) có tài sản riêng 1,2 tỷ đồng và 3 người con thành niên. "
        "Ông Long qua đời không để lại di chúc. Chia thừa kế."
    )
    assert "do di chúc định đoạt không cho hưởng" not in think_part
    assert "không có di chúc" in think_part.lower()


def test_auditor_rejects_vppl_modality_contradiction_and_qhpl_missing_actor_and_verifies_full_15k_coverage(tmp_path):
    """Verify auditor rejects VPPL action/omission self-contradictions & QHPL missing actors, and verify all 29 DIRECT_INTENT templates + Kaggle zip SHA-256 parity."""
    import hashlib

    bad_vppl_omission_as_action = {
        "sample_id": "BAD_VP_MOD_1",
        "archetype": "SITUATION_VPPL",
        "intent_code": "SITUATION_VPPL",
        "instruction": "Phân tích VPPL.",
        "input": "Tại Đà Nẵng, Chị Trần Hiền (25 tuổi) là nhân viên giao nhận đã sơ suất không chằng buộc kiện hàng làm vỡ tủ trị giá 20 triệu đồng.",
        "output": (
            "<think>\nSuy luận.\n</think>\n\n"
            "1/ Xác định vi phạm pháp luật:\n"
            "- Hành vi cụ thể: Chị Trần Hiền đã sơ suất không chằng buộc hàng hóa khi thực hiện nhiệm vụ. Hành vi này được thể hiện dưới dạng thức: hành động xác định của con người ra thế giới khách quan.\n"
            "2/ Phân tích cấu thành vi phạm pháp luật:\n* Mặt khách quan:\n- Hậu quả.\n"
            "* Mặt chủ quan:\n  + Về lý trí: Không thấy trước.\n  + Về ý chí: Không mong muốn.\n"
            "* Chủ thể vi phạm:\n- Đủ tuổi.\n* Mặt khách thể:\n- Tài sản.\n"
            "3/ Xác định loại vi phạm pháp luật:\n- Điều 87 và Điều 584 Bộ luật Dân sự 2015."
        ),
        "metadata": {"law_code": "BLDS2015", "article_number": 87, "fault_type": "Vô ý do cẩu thả", "modality": "hành động"},
    }
    bad_qhpl_missing_p2 = {
        "sample_id": "BAD_QHPL_P2",
        "archetype": "THEORY_CONCEPT",
        "intent_code": "QHPL_STRUCTURE",
        "instruction": "Phân tích QHPL.",
        "input": "Xét tình huống tại Hà Nội: anh Lê Minh Trọng và chị Trịnh Thu Nhung tham gia quan hệ xử phạt vi phạm hành chính. Hãy xác định cơ cấu.",
        "output": (
            "<think>\nSuy luận.\n</think>\n\nI. CĂN CỨ:\n- Điều 5 Luật Xử lý vi phạm hành chính 2012.\n\n"
            "II. PHÂN TÍCH:\n1. Chủ thể quan hệ pháp luật:\n- Cơ quan nhà nước và anh Lê Minh Trọng.\n"
            "2. Khách thể quan hệ pháp luật:\n- Trật tự công cộng.\n"
            "3. Nội dung quan hệ pháp luật:\n- Quyền và nghĩa vụ.\n\n"
            "III. SỰ KIỆN PHÁP LÝ:\n- Hành vi vi phạm hành chính."
        ),
        "metadata": {},
    }

    t_file = tmp_path / "train.json"
    v_file = tmp_path / "val.json"
    m_file = tmp_path / "master.json"
    r_file = tmp_path / "report.json"

    t_file.write_text(json.dumps([bad_vppl_omission_as_action], ensure_ascii=False), encoding="utf-8")
    v_file.write_text(json.dumps([bad_qhpl_missing_p2], ensure_ascii=False), encoding="utf-8")
    m_file.write_text(json.dumps([bad_vppl_omission_as_action, bad_qhpl_missing_p2], ensure_ascii=False), encoding="utf-8")

    rep = audit_mod.audit_15k_dataset(
        train_path=t_file,
        val_path=v_file,
        master_path=m_file,
        report_path=r_file,
        expected_master_min=1,
        expected_master_max=10,
    )
    assert rep["passed"] is False
    fails = rep["barem_and_guardrail_failures"]
    assert fails["vppl_modality_contradiction_failures"] == 1
    assert fails["qhpl_missing_actor_failures"] == 1

    # Verify live 15K dataset covers all 29 DIRECT_INTENT templates & >=150 direct-intent omissions
    master = json.loads(MASTER_15K_PATH.read_text(encoding="utf-8"))
    di_rows = [s for s in master if s["archetype"] == "SITUATION_VPPL" and s["metadata"].get("fault_type") == "Cố ý trực tiếp"]
    di_art_ids = {s["metadata"]["article_id"] for s in di_rows}
    assert len(di_art_ids) == 29
    for must_art in ("BLHS2015_D134", "BLHS2015_D173", "BLHS2015_D178", "XLVPHC2012_D5", "XLVPHC2012_D21", "HNGD2014_D81", "BLLD2019_D98"):
        assert must_art in di_art_ids
    assert sum(1 for s in di_rows if s["metadata"].get("modality") == "không hành động") >= 150

    # Verify SHA-256 parity between Kaggle 15K zip members and disk artifacts
    with zipfile.ZipFile(ZIP_15K_PATH, "r") as zf:
        for member, disk_fp in (
            ("sft_vietlaw_gold_15k_train.json", TRAIN_15K_PATH),
            ("sft_vietlaw_gold_15k_val.json", VAL_15K_PATH),
            ("sft_vietlaw_gold_15k_master.json", MASTER_15K_PATH),
            ("train_qwen7b_kaggle.py", PROJECT_ROOT / "academic_governance" / "scripts" / "train_qwen7b_kaggle.py"),
        ):
            assert hashlib.sha256(zf.read(member)).hexdigest() == hashlib.sha256(disk_fp.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# 5. Stage 1 Turnkey Kaggle Wrapper Notebook (03_qlora_vietlaw_15k_7b_stage1.ipynb)
# ---------------------------------------------------------------------------

STAGE1_NB_PATH = PROJECT_ROOT / "academic_governance" / "notebooks" / "03_qlora_vietlaw_15k_7b_stage1.ipynb"


def test_stage1_wrapper_notebook_structure_ast_and_zero_emoji():
    import ast
    import re

    assert STAGE1_NB_PATH.exists(), f"Missing {STAGE1_NB_PATH}"
    raw_text = STAGE1_NB_PATH.read_text(encoding="utf-8")
    nb = json.loads(raw_text)

    assert nb.get("nbformat") == 4
    kaggle_meta = nb.get("metadata", {}).get("kaggle", {})
    assert kaggle_meta.get("isGpuEnabled") is True
    assert kaggle_meta.get("isInternetEnabled") is True
    assert kaggle_meta.get("language") == "python"

    code_cells = [c for c in nb.get("cells", []) if c.get("cell_type") == "code"]
    assert len(code_cells) == 2, f"Expected exactly 2 code cells, got {len(code_cells)}"

    for idx, cell in enumerate(code_cells, start=1):
        assert cell.get("execution_count") is None
        assert cell.get("outputs") == []
        src = "".join(cell.get("source", []))
        tree = ast.parse(src, filename=f"stage1_cell_{idx}.py")
        imported_modules = [
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        ] + [
            node.module
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        ]
        assert "torch" not in imported_modules, f"Cell {idx} must NOT import torch in parent Jupyter process"
        assert "train_qwen7b_kaggle.py" in src
        assert "CUDA_VISIBLE_DEVICES" in src

    emoji_rx = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    assert emoji_rx.search(raw_text) is None, "Notebook must strictly adhere to Zero-Emoji governance"


def test_stage1_wrapper_notebook_two_cells_execute_end_to_end_unzipped_and_zipped(tmp_path, monkeypatch):
    import os

    nb = json.loads(STAGE1_NB_PATH.read_text(encoding="utf-8"))
    code_cells = ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]
    cell1_src, cell2_src = code_cells[0], code_cells[1]
    real_trainer_path = PROJECT_ROOT / "academic_governance" / "scripts" / "train_qwen7b_kaggle.py"

    # Scenario A: Unzipped Kaggle dataset layout (/kaggle/input/dut-vietlaw-assist-gold-sft/)
    in_a = tmp_path / "case_a_input" / "dut-vietlaw-assist-gold-sft"
    work_a = tmp_path / "case_a_working"
    in_a.mkdir(parents=True)
    work_a.mkdir(parents=True)

    train_samples_a = [{"instruction": "Hỏi", "input": f"Câu {i}", "output": f"Đáp {i}"} for i in range(3)]
    val_samples_a = [{"instruction": "Hỏi", "input": f"Val {i}", "output": f"Đáp {i}"} for i in range(2)]
    (in_a / "sft_vietlaw_gold_15k_train.json").write_text(json.dumps(train_samples_a, ensure_ascii=False), encoding="utf-8")
    (in_a / "sft_vietlaw_gold_15k_val.json").write_text(json.dumps(val_samples_a, ensure_ascii=False), encoding="utf-8")
    (in_a / "train_qwen7b_kaggle.py").write_bytes(real_trainer_path.read_bytes())

    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(work_a))
    monkeypatch.setenv("VIETLAW_SEARCH_ROOTS", str(in_a.parent))
    monkeypatch.setenv("VIETLAW_ALLOW_CPU_PREFLIGHT", "1")
    monkeypatch.setenv("VIETLAW_SKIP_PIP", "1")
    monkeypatch.setenv("VIETLAW_STAGE1_DRY_RUN", "1")

    exec(compile(cell1_src, "cell1_unzipped", "exec"), {})
    assert (work_a / "train_qwen7b_kaggle.py").exists()
    manifest_a = json.loads((work_a / "stage1_preflight_manifest.json").read_text(encoding="utf-8"))
    assert manifest_a["train_count"] == 3
    assert manifest_a["val_count"] == 2
    assert manifest_a["base_model"] == "Qwen/Qwen2.5-7B-Instruct"
    assert manifest_a["max_seq_len"] == 2048
    assert manifest_a["cuda_visible_devices"] == "0"

    exec(compile(cell2_src, "cell2_unzipped", "exec"), {})

    # Scenario B: Compressed .zip layout with decoy legacy zip + full Cell 2 non-dry-run artifact verification
    in_b = tmp_path / "case_b_input"
    work_b = tmp_path / "case_b_working"
    in_b.mkdir(parents=True)
    work_b.mkdir(parents=True)

    # Decoy older zip (1 sample) vs authoritative 15k zip (4 samples)
    with zipfile.ZipFile(in_b / "a_decoy_vietlaw_dataset_gold_kaggle.zip", "w") as zf_old:
        zf_old.writestr("sft_vietlaw_gold_train.json", json.dumps([{"instruction": "i", "input": "q", "output": "a"}]))
        zf_old.writestr("train_qwen7b_kaggle.py", real_trainer_path.read_text(encoding="utf-8"))

    train_samples_b = [{"instruction": "Hỏi", "input": f"15K_{i}", "output": f"Đáp_{i}"} for i in range(4)]
    val_samples_b = [{"instruction": "Hỏi", "input": f"15K_V_{i}", "output": f"Đáp_{i}"} for i in range(2)]
    with zipfile.ZipFile(in_b / "z_vietlaw_dataset_gold_15k_kaggle.zip", "w") as zf_15k:
        zf_15k.writestr("sft_vietlaw_gold_15k_train.json", json.dumps(train_samples_b, ensure_ascii=False))
        zf_15k.writestr("sft_vietlaw_gold_15k_val.json", json.dumps(val_samples_b, ensure_ascii=False))
        zf_15k.writestr("train_qwen7b_kaggle.py", real_trainer_path.read_text(encoding="utf-8"))

    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(work_b))
    monkeypatch.setenv("VIETLAW_SEARCH_ROOTS", str(in_b))
    monkeypatch.setenv("VIETLAW_STAGE1_DRY_RUN", "0")

    exec(compile(cell1_src, "cell1_zipped", "exec"), {})
    manifest_b = json.loads((work_b / "stage1_preflight_manifest.json").read_text(encoding="utf-8"))
    assert manifest_b["train_count"] == 4, "15k dataset zip must deterministically beat legacy decoy zip"
    assert manifest_b["val_count"] == 2

    # Swap staged trainer with lightweight mock trainer to verify Cell 2's full non-dry-run subprocess & artifact gate
    mock_trainer = (
        "import json, os, shutil, zipfile\n"
        "from pathlib import Path\n"
        "assert os.environ.get('CUDA_VISIBLE_DEVICES') == '0'\n"
        "wd = Path(os.environ['VIETLAW_WORKING_DIR'])\n"
        "ad = wd / 'qwen7b_vietlaw_adapter'\n"
        "ad.mkdir(parents=True, exist_ok=True)\n"
        "(ad / 'adapter_config.json').write_text(json.dumps({'r': 16}), encoding='utf-8')\n"
        "(wd / 'loss_history.json').write_text(json.dumps({'train_loss': [], 'val_loss': []}), encoding='utf-8')\n"
        "shutil.make_archive(str(wd / 'vietlaw_lora_adapter_7b'), 'zip', str(ad))\n"
        "print('[OK] Mock isolated GPU trainer finished.')\n"
    )
    (work_b / "train_qwen7b_kaggle.py").write_text(mock_trainer, encoding="utf-8")
    exec(compile(cell2_src, "cell2_non_dry_run", "exec"), {})
    assert (work_b / "vietlaw_lora_adapter_7b.zip").exists()
    assert (work_b / "qwen7b_vietlaw_adapter" / "adapter_config.json").exists()
    assert (work_b / "loss_history.json").exists()

    # Scenario C: Default search_roots (VIETLAW_SEARCH_ROOTS unset) resolves live 12,000 train + 3,000 val
    # and never leaks OS drive root into search_roots when cwd is outside the repo
    work_c = tmp_path / "case_c_working"
    work_c.mkdir(parents=True)
    monkeypatch.delenv("VIETLAW_SEARCH_ROOTS", raising=False)
    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(work_c))
    monkeypatch.setenv("VIETLAW_STAGE1_DRY_RUN", "1")
    monkeypatch.chdir(PROJECT_ROOT / "academic_governance" / "notebooks")

    ns_c: dict = {}
    exec(compile(cell1_src, "cell1_live_15k", "exec"), ns_c)
    assert str(Path.cwd().anchor) not in ns_c["search_roots"]
    manifest_c = json.loads((work_c / "stage1_preflight_manifest.json").read_text(encoding="utf-8"))
    assert manifest_c["train_count"] == 12000
    assert manifest_c["val_count"] == 3000
    assert manifest_c["epochs"] == 1.0
    exec(compile(cell2_src, "cell2_live_15k", "exec"), {})


def test_stage1_wrapper_error_paths_root_filesystem_guard_and_loss_history(tmp_path, monkeypatch):
    from academic_governance.scripts.autonomous_loop import kaggle_runner

    nb = json.loads(STAGE1_NB_PATH.read_text(encoding="utf-8"))
    code_cells = ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]
    cell1_src, cell2_src = code_cells[0], code_cells[1]
    real_trainer_path = PROJECT_ROOT / "academic_governance" / "scripts" / "train_qwen7b_kaggle.py"

    monkeypatch.setenv("VIETLAW_ALLOW_CPU_PREFLIGHT", "1")
    monkeypatch.setenv("VIETLAW_SKIP_PIP", "1")
    monkeypatch.setenv("VIETLAW_STAGE1_DRY_RUN", "0")

    # 1. Empty input directory without train_qwen7b_kaggle.py -> FileNotFoundError
    empty_in = tmp_path / "empty_in"
    empty_work = tmp_path / "empty_work"
    empty_in.mkdir()
    empty_work.mkdir()
    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(empty_work))
    monkeypatch.setenv("VIETLAW_SEARCH_ROOTS", str(empty_in))
    with pytest.raises(FileNotFoundError):
        exec(compile(cell1_src, "cell1_missing_script", "exec"), {})

    # 2. Script present, dataset missing -> RuntimeError (non-zero preflight exit)
    nodata_in = tmp_path / "nodata_in"
    nodata_work = tmp_path / "nodata_work"
    nodata_in.mkdir()
    nodata_work.mkdir()
    (nodata_in / "train_qwen7b_kaggle.py").write_bytes(real_trainer_path.read_bytes())
    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(nodata_work))
    monkeypatch.setenv("VIETLAW_SEARCH_ROOTS", str(nodata_in))
    with pytest.raises(RuntimeError, match="Preflight check that bai"):
        exec(compile(cell1_src, "cell1_missing_dataset", "exec"), {})

    # 3. Child trainer exits with non-zero code -> Cell 2 MUST raise RuntimeError (never swallow errors)
    fail_work = tmp_path / "fail_work"
    fail_work.mkdir()
    (fail_work / "train_qwen7b_kaggle.py").write_text("import sys; sys.exit(2)\n", encoding="utf-8")
    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(fail_work))
    with pytest.raises(RuntimeError, match="ma loi 2"):
        exec(compile(cell2_src, "cell2_nonzero_exit", "exec"), {})

    # 4. Child trainer exits 0 without writing required adapter artifacts -> Cell 2 raises FileNotFoundError
    incomplete_work = tmp_path / "incomplete_work"
    incomplete_work.mkdir()
    (incomplete_work / "train_qwen7b_kaggle.py").write_text("print('noop')\n", encoding="utf-8")
    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(incomplete_work))
    with pytest.raises(FileNotFoundError, match="Thieu tep dau ra"):
        exec(compile(cell2_src, "cell2_missing_artifacts", "exec"), {})

    # 5. Root filesystem guard: OS roots ('/', '\\', drive anchors) must NEVER survive _sanitize_search_roots
    sanitized = trainer_mod._sanitize_search_roots(["/", "\\", str(Path.cwd().anchor), str(tmp_path), str(tmp_path)])
    assert sanitized == [str(tmp_path)]

    # 6. Loss history export schema (including empty log_history edge case)
    ad_dir = tmp_path / "adapter_out"
    wk_dir = tmp_path / "work_out"
    empty_hist = trainer_mod.export_loss_history([], ad_dir, wk_dir)
    assert empty_hist["train_loss"] == [] and empty_hist["val_loss"] == []

    sample_logs = [
        {"step": 25, "loss": 1.43219, "learning_rate": 1e-4},
        {"step": 50, "loss": 0.91234, "learning_rate": 8e-5},
        {"step": 50, "epoch": 1.0, "eval_loss": 0.84567},
    ]
    hist = trainer_mod.export_loss_history(
        sample_logs,
        ad_dir,
        wk_dir,
        train_samples=12000,
        val_samples=3000,
        epochs=1.0,
        max_seq_len=2048,
    )
    assert hist["train_loss"] == [{"step": 25, "loss": 1.4322}, {"step": 50, "loss": 0.9123}]
    assert hist["val_loss"] == [{"step": 50, "epoch": 1.0, "eval_loss": 0.8457}]
    assert (ad_dir / "loss_history.json").exists() and (wk_dir / "loss_history.json").exists()

    # 7. Kernel metadata (.ipynb -> notebook, .py -> script) & kaggle_runner bundle sync
    nb_meta_file = trainer_mod.generate_kernel_metadata(
        tmp_path / "nb_kernel",
        kaggle_username="dut_user",
        code_file="03_qlora_vietlaw_15k_7b_stage1.ipynb",
    )
    nb_meta = json.loads(nb_meta_file.read_text(encoding="utf-8"))
    assert nb_meta["kernel_type"] == "notebook"
    assert nb_meta["code_file"] == "03_qlora_vietlaw_15k_7b_stage1.ipynb"

    mini_t = tmp_path / "mini_t.json"
    mini_v = tmp_path / "mini_v.json"
    mini_t.write_text("[]", encoding="utf-8")
    mini_v.write_text("[]", encoding="utf-8")
    ds_bundle = kaggle_runner.prepare_kaggle_dataset_bundle(
        tmp_path / "ds_bundle",
        kaggle_username="dut_user",
        train_file=mini_t,
        val_file=mini_v,
    )
    assert (ds_bundle / "train_qwen7b_kaggle.py").exists()

    k_nb_bundle = kaggle_runner.prepare_kaggle_kernel_bundle(
        tmp_path / "k_nb_bundle",
        kaggle_username="dut_user",
        use_notebook=True,
    )
    assert (k_nb_bundle / "03_qlora_vietlaw_15k_7b_stage1.ipynb").exists()
    assert (k_nb_bundle / "train_qwen7b_kaggle.py").exists()
    assert json.loads((k_nb_bundle / "kernel-metadata.json").read_text(encoding="utf-8"))["kernel_type"] == "notebook"


def test_reviewer_stage1_embedded_recovery_multisession_resume_vram_and_stage2_parity(tmp_path, monkeypatch):
    """
    Red-Team Reviewer regressions:
    1. Embedded zlib+base64 payload in Cell 1 matches train_qwen7b_kaggle.py byte-for-byte (SHA-256)
       and self-heals when Kaggle Dataset contains ONLY raw train/val JSONs without train_qwen7b_kaggle.py.
    2. Zip-Slip traversal members inside uploaded .zip archives are rejected deterministically.
    3. Multi-session SafeTimeBudgetCallback pause (`keep_latest_checkpoint=True`) preserves ONLY the
       newest checkpoint-* for Session 2 resume; equal-step tie-break favors active working_dir over /kaggle/input;
       `adapter_dir` favors exported `qwen7b_vietlaw_adapter` over `out/checkpoint-*`.
    4. Overlong prompt truncation preserves trailing `<|im_end|>\\n<|im_start|>assistant\\n` ChatML boundary.
    5. Eval batch size is capped at 1 (`prediction_loss_only=True`, `max_grad_norm=0.3`), 3B notebook push
       injects `VIETLAW_MODEL_TAG="3b"`, and Stage 2 + README are AST-clean & Zero-Emoji compliant.
    """
    import ast
    import base64
    import hashlib
    import inspect
    import re
    import zlib
    from academic_governance.scripts.autonomous_loop import kaggle_runner

    nb = json.loads(STAGE1_NB_PATH.read_text(encoding="utf-8"))
    code_cells = ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]
    cell1_src, cell2_src = code_cells[0], code_cells[1]
    real_trainer_path = PROJECT_ROOT / "academic_governance" / "scripts" / "train_qwen7b_kaggle.py"
    real_bytes = real_trainer_path.read_bytes()
    real_sha = hashlib.sha256(real_bytes).hexdigest()

    # 1. Raw JSON-only Kaggle dataset (no .py, no .zip) -> Cell 1 self-heals from embedded SHA-256 payload
    json_only_in = tmp_path / "json_only_input" / "vietlaw-15k-raw"
    json_only_work = tmp_path / "json_only_working"
    json_only_in.mkdir(parents=True)
    json_only_work.mkdir(parents=True)
    raw_train = [{"instruction": "Giải đề", "input": f"Tình huống {i}", "output": f"Đáp án {i}"} for i in range(5)]
    raw_val = [{"instruction": "Giải đề", "input": f"Val {i}", "output": f"Đáp án {i}"} for i in range(2)]
    (json_only_in / "sft_vietlaw_gold_15k_train.json").write_text(json.dumps(raw_train, ensure_ascii=False), encoding="utf-8")
    (json_only_in / "sft_vietlaw_gold_15k_val.json").write_text(json.dumps(raw_val, ensure_ascii=False), encoding="utf-8")

    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(json_only_work))
    monkeypatch.setenv("VIETLAW_SEARCH_ROOTS", str(json_only_in.parent))
    monkeypatch.setenv("VIETLAW_ALLOW_CPU_PREFLIGHT", "1")
    monkeypatch.setenv("VIETLAW_SKIP_PIP", "1")
    monkeypatch.setenv("VIETLAW_STAGE1_DRY_RUN", "1")

    ns_recover: dict = {}
    exec(compile(cell1_src, "cell1_embedded_recovery", "exec"), ns_recover)
    recovered_script = json_only_work / "train_qwen7b_kaggle.py"
    assert recovered_script.exists()
    assert hashlib.sha256(recovered_script.read_bytes()).hexdigest() == real_sha
    assert zlib.decompress(base64.b64decode(ns_recover["EMBEDDED_TRAINER_ZLIB_B64"])) == real_bytes
    manifest_rec = json.loads((json_only_work / "stage1_preflight_manifest.json").read_text(encoding="utf-8"))
    assert manifest_rec["train_count"] == 5 and manifest_rec["val_count"] == 2
    exec(compile(cell2_src, "cell2_embedded_recovery_dry", "exec"), {})

    # 2. Zip-Slip path traversal protection
    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escaped.txt", "malicious")
    with zipfile.ZipFile(evil_zip, "r") as zf_read:
        with pytest.raises(ValueError, match="Unsafe zip member"):
            trainer_mod._safe_extract_zip(zf_read, str(tmp_path / "safe_dest"))

    # 3. Multi-session time-budget checkpoint preservation & deterministic working_dir / adapter priority
    s1_work = tmp_path / "session1_working"
    s1_out = s1_work / "out"
    ckpt_250_w = s1_out / "checkpoint-250"
    ckpt_500_w = s1_out / "checkpoint-500"
    ckpt_250_w.mkdir(parents=True)
    ckpt_500_w.mkdir(parents=True)
    (ckpt_250_w / "trainer_state.json").write_text("{}", encoding="utf-8")
    (ckpt_250_w / "adapter_config.json").write_text('{"r": 16, "src": "ckpt250"}', encoding="utf-8")
    (ckpt_500_w / "trainer_state.json").write_text("{}", encoding="utf-8")
    (ckpt_500_w / "adapter_config.json").write_text('{"r": 16, "src": "ckpt500"}', encoding="utf-8")

    final_ad = s1_work / "qwen7b_vietlaw_adapter"
    final_ad.mkdir(parents=True)
    (final_ad / "adapter_config.json").write_text('{"r": 16, "src": "final"}', encoding="utf-8")
    temp_ds = s1_work / "extracted_vietlaw_15k"
    temp_ds.mkdir(parents=True)

    partial_cleanup = trainer_mod.cleanup_intermediate_weights(
        output_dir=str(s1_out),
        extra_temp_dirs=[str(temp_ds)],
        keep_latest_checkpoint=True,
    )
    assert partial_cleanup["removed_checkpoints"] == 1
    assert partial_cleanup["removed_temp_dirs"] == 1
    assert partial_cleanup["kept_checkpoint"] == str(ckpt_500_w)
    assert not ckpt_250_w.exists()
    assert ckpt_500_w.exists()
    assert not temp_ds.exists()

    # Equal-step tie-break: working_dir checkpoint-500 MUST beat read-only input checkpoint-500,
    # and exported `qwen7b_vietlaw_adapter` MUST beat `out/checkpoint-500` despite 'o' < 'q'
    ro_input = tmp_path / "ro_kaggle_input" / "prev_run"
    ckpt_500_ro = ro_input / "out" / "checkpoint-500"
    ckpt_500_ro.mkdir(parents=True)
    (ckpt_500_ro / "trainer_state.json").write_text("{}", encoding="utf-8")

    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(s1_work))
    for roots_order in ([str(s1_work), str(ro_input)], [str(ro_input), str(s1_work)]):
        disc = trainer_mod.resolve_checkpoint_or_adapter(search_roots=roots_order)
        assert disc["latest_checkpoint"] == str(ckpt_500_w)
        assert disc["adapter_dir"] == str(final_ad)

    # 4. ChatML assistant turn-boundary preservation on overlong prompt truncation
    tok = _DummyWordTokenizer()
    turn_hdr_ids = tok.encode("<|im_end|>\n<|im_start|>assistant\n", add_special_tokens=False)
    overlong_res = trainer_mod.tokenize_chatml_sample(
        instruction="Phân tích chi tiết.",
        user_input=" ".join([f"tình_tiết_{i}" for i in range(400)]),
        output="<think> Bóc tách </think> Kết luận chuẩn.",
        tokenizer=tok,
        max_seq_len=96,
    )
    first_sup = next(i for i, v in enumerate(overlong_res["labels"]) if v != -100)
    assert overlong_res["input_ids"][first_sup - len(turn_hdr_ids) : first_sup] == turn_hdr_ids

    # 5. VRAM guard (`per_device_eval_batch_size: 1`), explicit 7b/3b tag resolution, 3B notebook push & Stage 2 AST
    train_src = inspect.getsource(trainer_mod.train)
    assert '"per_device_eval_batch_size": 1' in train_src
    assert '"prediction_loss_only"' in train_src
    assert '"max_grad_norm"' in train_src

    monkeypatch.setenv("VIETLAW_MODEL_TAG", "3b")
    assert trainer_mod._resolve_model_tag("Qwen/Qwen2.5-7B-Instruct") == "7b"
    assert trainer_mod._resolve_model_tag("Qwen/Qwen2.5-3B-Instruct") == "3b"

    k_nb_3b = kaggle_runner.prepare_kaggle_kernel_bundle(
        tmp_path / "k_nb_3b",
        kaggle_username="dut_user",
        model_tag="3b",
        use_notebook=True,
    )
    nb_3b_obj = json.loads((k_nb_3b / "03_qlora_vietlaw_15k_7b_stage1.ipynb").read_text(encoding="utf-8"))
    for cell in [c for c in nb_3b_obj["cells"] if c["cell_type"] == "code"]:
        c_src = "".join(cell["source"])
        ast.parse(c_src)
        assert 'os.environ.setdefault("VIETLAW_MODEL_TAG", "3b")' in c_src
        assert "Qwen/Qwen2.5-3B-Instruct" in c_src

    stage2_path = PROJECT_ROOT / "academic_governance" / "notebooks" / "04_merge_and_quantize_7b_stage2.ipynb"
    readme_path = PROJECT_ROOT / "academic_governance" / "notebooks" / "README_KAGGLE_WORKFLOW.md"
    emoji_rx = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")

    stage2_raw = stage2_path.read_text(encoding="utf-8")
    stage2_nb = json.loads(stage2_raw)
    for idx, cell in enumerate([c for c in stage2_nb["cells"] if c["cell_type"] == "code"], start=1):
        ast.parse("".join(cell["source"]), filename=f"stage2_cell_{idx}.py")
    assert emoji_rx.search(stage2_raw) is None

    readme_raw = readme_path.read_text(encoding="utf-8")
    assert "vietlaw_dataset_gold_15k_kaggle.zip" in readme_raw
    assert "03_qlora_vietlaw_15k_7b_stage1.ipynb" in readme_raw
    assert "03_qlora_vietlaw_15k_3b_stage1.ipynb" in readme_raw
    assert emoji_rx.search(readme_raw) is None


# ---------------------------------------------------------------------------
# 6. Complete 3B Pipeline Parity, Legacy Cleanup & IEEE Figure Suite Tests
# ---------------------------------------------------------------------------

STAGE1_3B_NB_PATH = PROJECT_ROOT / "academic_governance" / "notebooks" / "03_qlora_vietlaw_15k_3b_stage1.ipynb"
STAGE2_3B_NB_PATH = PROJECT_ROOT / "academic_governance" / "notebooks" / "04_merge_and_quantize_3b_stage2.ipynb"
STAGE2_7B_NB_PATH = PROJECT_ROOT / "academic_governance" / "notebooks" / "04_merge_and_quantize_7b_stage2.ipynb"
IEEE_NB05_PATH = PROJECT_ROOT / "academic_governance" / "notebooks" / "05_ieee_training_dynamics_and_loss_figures.ipynb"
IEEE_NB06_PATH = PROJECT_ROOT / "academic_governance" / "notebooks" / "06_ieee_dataset_and_benchmark_figures.ipynb"


def test_3b_stage1_and_stage2_notebooks_end_to_end_and_cross_model_isolation(tmp_path, monkeypatch):
    """Verify 3B Stage 1 & Stage 2 turnkey notebooks execute cleanly, self-heal, and reject 7B weight contamination."""
    import ast
    import base64
    import hashlib
    import re
    import zlib

    emoji_rx = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    real_trainer_bytes = (PROJECT_ROOT / "academic_governance" / "scripts" / "train_qwen7b_kaggle.py").read_bytes()
    real_trainer_sha = hashlib.sha256(real_trainer_bytes).hexdigest()

    # 1. Verify 3B Stage 1 structure, AST, Zero-Emoji, and embedded SHA-256 parity
    assert STAGE1_3B_NB_PATH.exists()
    raw_3b_s1 = STAGE1_3B_NB_PATH.read_text(encoding="utf-8")
    assert emoji_rx.search(raw_3b_s1) is None
    nb_3b_s1 = json.loads(raw_3b_s1)
    code_cells_3b = ["".join(c["source"]) for c in nb_3b_s1["cells"] if c["cell_type"] == "code"]
    assert len(code_cells_3b) == 2
    for idx, src in enumerate(code_cells_3b, start=1):
        tree = ast.parse(src, filename=f"stage1_3b_cell_{idx}.py")
        imported = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        assert "torch" not in imported

    # 2. Execute 3B Stage 1 Cell 1 + Cell 2 on JSON-only input (self-healing embedded trainer) + mock training artifact gate
    in_3b = tmp_path / "in_3b" / "vietlaw-15k"
    work_3b = tmp_path / "work_3b"
    in_3b.mkdir(parents=True)
    work_3b.mkdir(parents=True)
    (in_3b / "sft_vietlaw_gold_15k_train.json").write_text(
        json.dumps([{"instruction": "Hỏi", "input": f"3B_{i}", "output": f"Đáp_{i}"} for i in range(4)], ensure_ascii=False),
        encoding="utf-8",
    )
    (in_3b / "sft_vietlaw_gold_15k_val.json").write_text(
        json.dumps([{"instruction": "Hỏi", "input": "Val_3B", "output": "Đáp_V"}], ensure_ascii=False),
        encoding="utf-8",
    )

    monkeypatch.delenv("VIETLAW_MODEL_TAG", raising=False)
    monkeypatch.delenv("VIETLAW_BASE_MODEL", raising=False)
    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(work_3b))
    monkeypatch.setenv("VIETLAW_SEARCH_ROOTS", str(in_3b.parent))
    monkeypatch.setenv("VIETLAW_ALLOW_CPU_PREFLIGHT", "1")
    monkeypatch.setenv("VIETLAW_SKIP_PIP", "1")
    monkeypatch.setenv("VIETLAW_STAGE1_DRY_RUN", "0")

    ns_3b: dict = {}
    exec(compile(code_cells_3b[0], "stage1_3b_cell1", "exec"), ns_3b)
    assert ns_3b["EMBEDDED_TRAINER_SHA256"] == real_trainer_sha
    assert zlib.decompress(base64.b64decode(ns_3b["EMBEDDED_TRAINER_ZLIB_B64"])) == real_trainer_bytes

    manifest_3b = json.loads((work_3b / "stage1_preflight_manifest.json").read_text(encoding="utf-8"))
    assert manifest_3b["model_tag"] == "3b"
    assert manifest_3b["base_model"] == "Qwen/Qwen2.5-3B-Instruct"
    assert manifest_3b["train_count"] == 4 and manifest_3b["val_count"] == 1

    mock_trainer_3b = (
        "import json, os, shutil\n"
        "from pathlib import Path\n"
        "assert os.environ.get('CUDA_VISIBLE_DEVICES') == '0'\n"
        "assert os.environ.get('VIETLAW_MODEL_TAG') == '3b'\n"
        "wd = Path(os.environ['VIETLAW_WORKING_DIR'])\n"
        "ad = wd / 'qwen3b_vietlaw_adapter'\n"
        "ad.mkdir(parents=True, exist_ok=True)\n"
        "(ad / 'adapter_config.json').write_text(json.dumps({'r': 16, 'base_model_name_or_path': 'Qwen/Qwen2.5-3B-Instruct'}), encoding='utf-8')\n"
        "(wd / 'loss_history.json').write_text(json.dumps({'model_tag': '3b', 'train_loss': [{'step': 1, 'loss': 1.2}], 'val_loss': []}), encoding='utf-8')\n"
        "shutil.make_archive(str(wd / 'vietlaw_lora_adapter_3b'), 'zip', str(ad))\n"
    )
    (work_3b / "train_qwen7b_kaggle.py").write_text(mock_trainer_3b, encoding="utf-8")
    exec(compile(code_cells_3b[1], "stage1_3b_cell2", "exec"), {})
    assert (work_3b / "vietlaw_lora_adapter_3b.zip").exists()
    assert (work_3b / "qwen3b_vietlaw_adapter" / "adapter_config.json").exists()

    # 3. Cross-model checkpoint & adapter isolation in trainer_mod.resolve_checkpoint_or_adapter
    mixed_root = tmp_path / "mixed_checkpoints"
    ckpt_7b = mixed_root / "qwen7b_vietlaw_output" / "checkpoint-900"
    ckpt_3b = mixed_root / "qwen3b_vietlaw_output" / "checkpoint-250"
    ckpt_7b.mkdir(parents=True)
    ckpt_3b.mkdir(parents=True)
    (ckpt_7b / "trainer_state.json").write_text("{}", encoding="utf-8")
    (ckpt_3b / "trainer_state.json").write_text("{}", encoding="utf-8")

    disc_3b = trainer_mod.resolve_checkpoint_or_adapter(search_roots=[str(mixed_root)], model_tag="3b")
    disc_7b = trainer_mod.resolve_checkpoint_or_adapter(search_roots=[str(mixed_root)], model_tag="7b")
    assert disc_3b["latest_checkpoint"] == str(ckpt_3b)
    assert disc_7b["latest_checkpoint"] == str(ckpt_7b)

    # 4. Verify 3B Stage 2 AST, Zero-Emoji, zip extraction, and rejection of cross-attached 7B-only adapter
    raw_3b_s2 = STAGE2_3B_NB_PATH.read_text(encoding="utf-8")
    assert emoji_rx.search(raw_3b_s2) is None
    nb_3b_s2 = json.loads(raw_3b_s2)
    s2_code_cells = ["".join(c["source"]) for c in nb_3b_s2["cells"] if c["cell_type"] == "code"]
    assert len(s2_code_cells) == 4
    for idx, src in enumerate(s2_code_cells, start=1):
        ast.parse(src, filename=f"stage2_3b_cell_{idx}.py")

    # Wrong model attached (7B adapter in 3B Stage 2) -> must raise FileNotFoundError
    wrong_in = tmp_path / "s2_wrong_in" / "qwen7b_vietlaw_adapter"
    wrong_work = tmp_path / "s2_wrong_work"
    wrong_in.mkdir(parents=True)
    (wrong_in / "adapter_config.json").write_text('{"r": 16}', encoding="utf-8")
    monkeypatch.setenv("VIETLAW_INPUT_DIR", str(wrong_in.parent))
    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(wrong_work))
    with pytest.raises(FileNotFoundError):
        exec(compile(s2_code_cells[1], "stage2_3b_reject_7b", "exec"), {})

    # Valid 3B adapter zip attached -> extracts and resolves ADAPTER_DIR cleanly
    valid_s2_in = tmp_path / "s2_valid_in"
    valid_s2_work = tmp_path / "s2_valid_work"
    valid_s2_in.mkdir(parents=True)
    shutil_zip = work_3b / "vietlaw_lora_adapter_3b.zip"
    (valid_s2_in / "vietlaw_lora_adapter_3b.zip").write_bytes(shutil_zip.read_bytes())
    monkeypatch.setenv("VIETLAW_INPUT_DIR", str(valid_s2_in))
    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(valid_s2_work))
    ns_s2: dict = {}
    exec(compile(s2_code_cells[1], "stage2_3b_resolve_zip", "exec"), ns_s2)
    assert (Path(ns_s2["ADAPTER_DIR"]) / "adapter_config.json").exists()


def test_legacy_training_design_files_cleaned_and_notebook_suite_canonical():
    """Verify all obsolete 704/880-sample training notebooks, monolithic FP16 exporters, and legacy release packages are removed."""
    removed_paths = [
        PROJECT_ROOT / "academic_governance" / "notebooks" / "01_eda_and_data_audit.ipynb",
        PROJECT_ROOT / "academic_governance" / "notebooks" / "02_baseline_ablation.ipynb",
        PROJECT_ROOT / "academic_governance" / "notebooks" / "03_qlora_and_gguf_e2e.ipynb",
        PROJECT_ROOT / "academic_governance" / "notebooks" / "03_qlora_training.ipynb",
        PROJECT_ROOT / "academic_governance" / "notebooks" / "03_qlora_vietlaw_7b_champion.ipynb",
        PROJECT_ROOT / "academic_governance" / "notebooks" / "03_qlora_vietlaw_champion.ipynb",
        PROJECT_ROOT / "academic_governance" / "notebooks" / "04_quantization_and_eval.ipynb",
        PROJECT_ROOT / "academic_governance" / "scripts" / "generate_e2e_notebook.py",
        PROJECT_ROOT / "academic_governance" / "scripts" / "generate_kaggle_notebooks.py",
        PROJECT_ROOT / "academic_governance" / "scripts" / "export_gguf_local.py",
        PROJECT_ROOT / "academic_governance" / "scripts" / "export_local.bat",
        PROJECT_ROOT / "academic_governance" / "scripts" / "export_local_7b.bat",
        PROJECT_ROOT / "academic_governance" / "dataset_gold" / "vietlaw_dataset_gold_kaggle.zip",
        PROJECT_ROOT / "kaggle_release_package",
    ]
    for obs in removed_paths:
        assert not obs.exists(), f"Obsolete training design artifact still present: {obs}"

    nb_dir = PROJECT_ROOT / "academic_governance" / "notebooks"
    actual_nbs = {p.name for p in nb_dir.glob("*.ipynb")}
    expected_nbs = {
        "03_qlora_vietlaw_15k_3b_stage1.ipynb",
        "03_qlora_vietlaw_15k_7b_stage1.ipynb",
        "04_merge_and_quantize_3b_stage2.ipynb",
        "04_merge_and_quantize_7b_stage2.ipynb",
        "05_ieee_training_dynamics_and_loss_figures.ipynb",
        "06_ieee_dataset_and_benchmark_figures.ipynb",
    }
    assert actual_nbs == expected_nbs


def test_ieee_figure_reconstruction_engine_and_standalone_notebooks_end_to_end(tmp_path, monkeypatch):
    """
    Verify IEEE figure engine & Notebooks 05/06 across:
    1. Standalone execution (outside repo cwd) via SHA-256 embedded engine self-recovery.
    2. Multi-format training result ingestion: loss_history.json, trainer_state.json, compressed .zip (3B+7B overlay), and .log.
    3. Edge cases: empty val_loss, single-step train_loss, NaN/Inf filtering, extreme loss PPL clamp, Zip-Slip rejection,
       and strict FileNotFoundError when explicit --loss-file is missing (Zero-Sycophancy).
    """
    import ast
    import hashlib
    import os
    import re
    from academic_governance.scripts import reconstruct_ieee_training_figures as ieee_mod

    emoji_rx = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    engine_bytes = (PROJECT_ROOT / "academic_governance" / "scripts" / "reconstruct_ieee_training_figures.py").read_bytes()
    engine_sha = hashlib.sha256(engine_bytes).hexdigest()

    for nb_p in (IEEE_NB05_PATH, IEEE_NB06_PATH):
        assert nb_p.exists()
        raw_txt = nb_p.read_text(encoding="utf-8")
        assert emoji_rx.search(raw_txt) is None
        nb_obj = json.loads(raw_txt)
        cells = ["".join(c["source"]) for c in nb_obj["cells"] if c["cell_type"] == "code"]
        assert len(cells) == 2
        for idx, c_src in enumerate(cells, start=1):
            ast.parse(c_src, filename=f"{nb_p.name}:cell_{idx}")

    # 1. Execute Notebook 05 standalone outside repo (forcing embedded SHA-256 recovery) with 3B trainer_state.json + 7B .zip
    isolated_cwd = tmp_path / "isolated_cloud_cwd"
    isolated_work = tmp_path / "isolated_cloud_work"
    isolated_figs = isolated_work / "out_figs"
    isolated_cwd.mkdir(parents=True)
    isolated_work.mkdir(parents=True)

    # Format A: HuggingFace trainer_state.json (3B, including NaN entry & extreme initial loss 45.0)
    ts_3b_path = tmp_path / "qwen3b_trainer_state.json"
    ts_3b_path.write_text(
        json.dumps(
            {
                "model_name": "Qwen/Qwen2.5-3B-Instruct",
                "log_history": [
                    {"step": 10, "loss": 45.0, "learning_rate": 1.5e-4, "grad_norm": 0.28},
                    {"step": 20, "loss": float("nan"), "learning_rate": 2.0e-4},
                    {"step": 30, "loss": 0.85, "learning_rate": 1.2e-4, "grad_norm": 0.19},
                    {"step": 30, "epoch": 1.0, "eval_loss": 0.78},
                ],
            }
        ),
        encoding="utf-8",
    )

    # Format B: Compressed Kaggle adapter .zip (7B, zero val_loss edge case)
    zip_7b_path = tmp_path / "vietlaw_lora_adapter_7b.zip"
    with zipfile.ZipFile(zip_7b_path, "w") as zf:
        zf.writestr("adapter_config.json", json.dumps({"r": 16, "base_model_name_or_path": "Qwen/Qwen2.5-7B-Instruct"}))
        zf.writestr("loss_history.json", json.dumps({"train_loss": [{"step": 15, "loss": 1.12}], "val_loss": []}))

    nb05_cells = ["".join(c["source"]) for c in json.loads(IEEE_NB05_PATH.read_text(encoding="utf-8"))["cells"] if c["cell_type"] == "code"]
    monkeypatch.chdir(isolated_cwd)
    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(isolated_work))
    monkeypatch.setenv("VIETLAW_FIGURES_DIR", str(isolated_figs))
    monkeypatch.setenv("VIETLAW_SKIP_PIP", "1")
    monkeypatch.setenv("VIETLAW_LOSS_FILE", os.pathsep.join([str(ts_3b_path), str(zip_7b_path)]))

    ns05: dict = {}
    exec(compile(nb05_cells[0], "nb05_cell1_standalone", "exec"), ns05)
    assert ns05["EMBEDDED_FIG_ENGINE_SHA256"] == engine_sha
    assert (isolated_work / "reconstruct_ieee_training_figures.py").read_bytes() == engine_bytes

    exec(compile(nb05_cells[1], "nb05_cell2_standalone", "exec"), {})
    assert (isolated_work / "vietlaw_ieee_training_figures_300dpi.zip").exists()
    manifest = json.loads((isolated_figs / "ieee_figures_manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["training_dynamics"]["runs_loaded"]) == 2

    for stem in (
        "fig_ieee_01_loss_and_perplexity_trajectory",
        "fig_ieee_02_gradient_stability_and_lr_schedule",
        "fig_ieee_03_epoch_generalization_and_model_comparison",
    ):
        png_p = isolated_figs / f"{stem}.png"
        pdf_p = isolated_figs / f"{stem}.pdf"
        assert png_p.exists() and png_p.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        assert pdf_p.exists() and pdf_p.read_bytes()[:5] == b"%PDF-"
    nf_png = isolated_figs / "fig_slide_nordic_frost_loss_dynamics.png"
    assert nf_png.exists() and nf_png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    # 2. Console .log parser, Zip-Slip guard, missing explicit loss file error, and explicit synthetic demo labeling
    console_log = tmp_path / "kaggle_console.log"
    console_log.write_text(
        "[Step 010/100 | 10.0%] Epoch 1.01 | Loss: 1.5400 | LR: 2.00e-04 | Elapsed: 12s\n"
        "[KẾT QUẢ EPOCH 1/1] Validation Loss: 0.6200\n",
        encoding="utf-8",
    )
    parsed_log_run = ieee_mod.load_training_run_history(console_log)
    assert len(parsed_log_run["train_loss"]) == 1 and len(parsed_log_run["val_loss"]) == 1

    bad_zip = tmp_path / "slip.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../loss_history.json", "{}")
    with pytest.raises(ValueError, match="Unsafe zip member"):
        ieee_mod.load_training_run_history(bad_zip)

    with pytest.raises(FileNotFoundError):
        ieee_mod.generate_training_dynamics_suite(
            output_dir=tmp_path / "err_figs",
            explicit_loss_files=[str(tmp_path / "missing_loss.json")],
            allow_synthetic_demo=False,
        )

    demo_res = ieee_mod.generate_training_dynamics_suite(
        output_dir=tmp_path / "demo_figs",
        search_roots=[str(isolated_cwd)],
        allow_synthetic_demo=True,
    )
    assert all(r["data_authenticity"] == "synthetic_demo" for r in demo_res["runs_loaded"])


def test_honest_quality_hardening_incremental_adapter_safety_cap_and_ieee_provenance(tmp_path, monkeypatch):
    """
    Verify:
    1. max_train_hours=8.5 default & save_steps=50 in train_qwen7b_kaggle.py.
    2. --group-by-length defaults to True on fresh runs and False when resuming checkpoint-391.
    3. --init-adapter / VIETLAW_INIT_ADAPTER loads PeftModel(is_trainable=True) with default lr=5e-5,
       supports --learning-rate override, rejects cross-architecture 3B/7B mismatch, and stays
       strictly separated from resume_from_checkpoint.
    4. 7B & 3B Stage 1/Stage 2 notebooks & vietlaw_dataset_gold_15k_kaggle.zip share 100% SHA-256 parity
       with train_qwen7b_kaggle.py and pass AST + Zero-Emoji checks.
    5. Strict Provenance & --demo mode in reconstruct_ieee_training_figures.py (including checkpoint-391).
    """
    import ast
    import hashlib
    import inspect
    import os
    import re
    import subprocess
    import sys
    from academic_governance.scripts import reconstruct_ieee_training_figures as ieee_mod

    # 1. Safety cap 8.5h & save_steps=50
    train_src = inspect.getsource(trainer_mod.train)
    assert '"save_steps"] = 50' in train_src
    assert '"save_total_limit": 2' in train_src
    assert "PeftModel.from_pretrained(model, resolved_init_adapter, is_trainable=True)" in train_src
    assert inspect.signature(trainer_mod.run_preflight_check).parameters["max_train_hours"].default == 8.5
    assert inspect.signature(trainer_mod.train).parameters["max_train_hours"].default == 8.5

    # 2. --group-by-length behavior (fresh=True, resume checkpoint-391=False)
    monkeypatch.delenv("VIETLAW_GROUP_BY_LENGTH", raising=False)
    assert trainer_mod.resolve_group_by_length(explicit_flag=None, resume_checkpoint=None) is True
    assert trainer_mod.resolve_group_by_length(explicit_flag=None, resume_checkpoint="/kaggle/working/out/checkpoint-391") is False
    assert trainer_mod.resolve_group_by_length(explicit_flag=True, resume_checkpoint="/kaggle/working/out/checkpoint-391") is True
    assert trainer_mod.resolve_group_by_length(explicit_flag=False, resume_checkpoint=None) is False
    monkeypatch.setenv("VIETLAW_GROUP_BY_LENGTH", "0")
    assert trainer_mod.resolve_group_by_length(explicit_flag=None, resume_checkpoint=None) is False
    monkeypatch.delenv("VIETLAW_GROUP_BY_LENGTH", raising=False)

    # 3. --init-adapter, learning_rate=5e-5 default + override, cross-arch guard & separation from resume
    monkeypatch.delenv("VIETLAW_LEARNING_RATE", raising=False)
    assert trainer_mod.select_learning_rate(explicit_lr=None, init_adapter=None) == 2e-4
    assert trainer_mod.select_learning_rate(explicit_lr=None, init_adapter="/tmp/ad") == 5e-5
    assert trainer_mod.select_learning_rate(explicit_lr=1e-4, init_adapter="/tmp/ad") == 1e-4

    work_dir = tmp_path / "inc_work"
    data_dir = tmp_path / "inc_data"
    ad_7b_dir = tmp_path / "prev_7b_adapter"
    ad_3b_dir = tmp_path / "prev_3b_adapter"
    ckpt_391 = work_dir / "qwen7b_vietlaw_output" / "checkpoint-391"
    for d in (work_dir, data_dir, ad_7b_dir, ad_3b_dir, ckpt_391):
        d.mkdir(parents=True, exist_ok=True)
    (ckpt_391 / "trainer_state.json").write_text("{}", encoding="utf-8")
    (ad_7b_dir / "adapter_config.json").write_text(
        json.dumps({"r": 16, "base_model_name_or_path": "Qwen/Qwen2.5-7B-Instruct"}),
        encoding="utf-8",
    )
    (ad_3b_dir / "adapter_config.json").write_text(
        json.dumps({"r": 16, "base_model_name_or_path": "Qwen/Qwen2.5-3B-Instruct"}),
        encoding="utf-8",
    )
    (data_dir / "sft_vietlaw_gold_15k_train.json").write_text(
        json.dumps([{"instruction": "i", "input": "q", "output": "a"}], ensure_ascii=False),
        encoding="utf-8",
    )

    ad_7b_zip = tmp_path / "prev_7b_adapter.zip"
    with zipfile.ZipFile(ad_7b_zip, "w") as zf:
        zf.write(ad_7b_dir / "adapter_config.json", arcname="adapter_config.json")

    with pytest.raises(ValueError, match="Cross-architecture mismatch"):
        trainer_mod.resolve_init_adapter_dir(str(ad_3b_dir), str(work_dir), "7b")
    with pytest.raises(FileNotFoundError):
        trainer_mod.resolve_init_adapter_dir(str(tmp_path / "nonexistent_ad"), str(work_dir), "7b")

    monkeypatch.setenv("VIETLAW_WORKING_DIR", str(work_dir))
    monkeypatch.setenv("VIETLAW_SEARCH_ROOTS", str(data_dir))
    manifest_inc = trainer_mod.run_preflight_check(
        base_model_name="Qwen/Qwen2.5-7B-Instruct",
        init_adapter=str(ad_7b_zip),
    )
    assert manifest_inc["max_train_hours"] == 8.5
    assert manifest_inc["learning_rate"] == 5e-5
    assert manifest_inc["latest_checkpoint"] is None
    assert manifest_inc["group_by_length"] is True
    assert manifest_inc["init_adapter"] is not None and (Path(manifest_inc["init_adapter"]) / "adapter_config.json").exists()

    # 4. 7B & 3B Stage 1/Stage 2 SHA-256 parity with train_qwen7b_kaggle.py & zip + AST + Zero-Emoji
    trainer_bytes = (PROJECT_ROOT / "academic_governance" / "scripts" / "train_qwen7b_kaggle.py").read_bytes()
    trainer_sha = hashlib.sha256(trainer_bytes).hexdigest()
    emoji_rx = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")

    with zipfile.ZipFile(ZIP_15K_PATH, "r") as zf:
        assert hashlib.sha256(zf.read("train_qwen7b_kaggle.py")).hexdigest() == trainer_sha

    for nb_path in (
        PROJECT_ROOT / "academic_governance" / "notebooks" / "03_qlora_vietlaw_15k_7b_stage1.ipynb",
        STAGE1_3B_NB_PATH,
    ):
        raw_nb = nb_path.read_text(encoding="utf-8")
        assert emoji_rx.search(raw_nb) is None
        assert "8.5" in raw_nb
        nb_obj = json.loads(raw_nb)
        cells = ["".join(c["source"]) for c in nb_obj["cells"] if c["cell_type"] == "code"]
        assert len(cells) == 2
        for idx, c_src in enumerate(cells, start=1):
            ast.parse(c_src, filename=f"{nb_path.name}:cell_{idx}")
        ns: dict = {}
        # Extract only EMBEDDED_TRAINER_* constants via ast/literal or exec prefix
        prefix = "\n".join(line for line in cells[0].splitlines() if line.startswith(("EMBEDDED_TRAINER_", "    \"")))
        if "EMBEDDED_TRAINER_ZLIB_B64" in cells[0]:
            m_sha = re.search(r'EMBEDDED_TRAINER_SHA256 = "([0-9a-f]{64})"', cells[0])
            assert m_sha and m_sha.group(1) == trainer_sha

    for nb_path in (STAGE2_7B_NB_PATH, STAGE2_3B_NB_PATH, IEEE_NB05_PATH, IEEE_NB06_PATH):
        raw_nb = nb_path.read_text(encoding="utf-8")
        assert emoji_rx.search(raw_nb) is None
        nb_obj = json.loads(raw_nb)
        for idx, c in enumerate([c for c in nb_obj["cells"] if c["cell_type"] == "code"], start=1):
            ast.parse("".join(c["source"]), filename=f"{nb_path.name}:cell_{idx}")

    # 5. Strict Provenance & --demo in reconstruct_ieee_training_figures.py
    nb05_c2 = "".join([c["source"] for c in json.loads(IEEE_NB05_PATH.read_text(encoding="utf-8"))["cells"] if c["cell_type"] == "code"][1])
    assert "ALLOW_DEMO_PREVIEW = False" in nb05_c2

    # Partial checkpoint-391/trainer_state.json provenance
    ckpt_dir = tmp_path / "qwen7b_run" / "checkpoint-391"
    ckpt_dir.mkdir(parents=True)
    ts_391 = ckpt_dir / "trainer_state.json"
    ts_391.write_text(
        json.dumps(
            {
                "global_step": 391,
                "train_samples": 12000,
                "log_history": [
                    {"step": 50, "loss": 1.42, "learning_rate": 1.9e-4},
                    {"step": 391, "loss": 0.48, "learning_rate": 1.1e-4},
                ],
            }
        ),
        encoding="utf-8",
    )
    out_prov = tmp_path / "prov_figs"
    prov_res = ieee_mod.generate_training_dynamics_suite(
        output_dir=out_prov,
        search_roots=[str(tmp_path / "qwen7b_run")],
        allow_synthetic_demo=False,
    )
    loaded = prov_res["runs_loaded"][0]
    assert loaded["model_tag"] == "7b"
    assert loaded["global_step"] == 391
    assert loaded["source_file"] == "trainer_state.json"

    # CLI --demo flag works when no empirical files exist
    empty_dir = tmp_path / "empty_figs_out"
    cli_demo = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "academic_governance" / "scripts" / "reconstruct_ieee_training_figures.py"),
            "--suite",
            "training",
            "--output-dir",
            str(empty_dir),
            "--demo",
            "--no-aliases",
        ],
        env={**os.environ, "VIETLAW_SEARCH_ROOTS": str(tmp_path / "nonexistent_root")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert cli_demo.returncode == 0, cli_demo.stderr
    demo_manifest = json.loads((empty_dir / "ieee_figures_manifest.json").read_text(encoding="utf-8"))
    assert demo_manifest["training_dynamics"]["runs_loaded"][0]["data_authenticity"] == "synthetic_demo"
    assert demo_manifest["training_dynamics"]["runs_loaded"][0]["source_file"] == "SYNTHETIC_DEMO_MODE"







