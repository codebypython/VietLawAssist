"""
VietLawAssist Unified — Tests for Dataset Integrity & Zero Leakage (test_dataset_integrity.py)
=============================================================================================
Audits: 880 Gold Standard samples, 80/20 Stratified Split, 100% Zero Data Leakage,
Pedagogical CoT <think> presence, and 3-Part Barem compliance (Lý trí & Ý chí).
"""

import json
import hashlib
import re
from pathlib import Path
import pytest

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent
GOLD_DIR = WORKSPACE_ROOT / "academic_governance" / "dataset_gold"


@pytest.fixture(scope="module")
def train_data():
    path = GOLD_DIR / "sft_vietlaw_gold_train.json"
    assert path.exists(), f"Không tìm thấy file: {path}"
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def val_data():
    path = GOLD_DIR / "sft_vietlaw_gold_val.json"
    assert path.exists(), f"Không tìm thấy file: {path}"
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def master_data():
    path = GOLD_DIR / "sft_vietlaw_gold_master.json"
    assert path.exists(), f"Không tìm thấy file: {path}"
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def test_dataset_files_exist():
    """Kiểm tra sự tồn tại của 3 tệp dữ liệu vàng."""
    assert (GOLD_DIR / "sft_vietlaw_gold_train.json").exists()
    assert (GOLD_DIR / "sft_vietlaw_gold_val.json").exists()
    assert (GOLD_DIR / "sft_vietlaw_gold_master.json").exists()


def test_train_sample_count(train_data):
    """Kiểm tra số lượng tập Train đạt chuẩn 880 mẫu (80% của 1100 mẫu sau khi bổ sung CRIMINAL_AGE)."""
    assert len(train_data) == 880


def test_val_sample_count(val_data):
    """Kiểm tra số lượng tập Validation đạt chuẩn 220 mẫu (20% của 1100 mẫu sau khi bổ sung CRIMINAL_AGE)."""
    assert len(val_data) == 220


def test_master_sample_count(master_data):
    """Kiểm tra tổng số mẫu Master đạt đúng 1100 mẫu Gold Standard."""
    assert len(master_data) == 1100


def test_train_stratified_balance(train_data):
    """Kiểm tra cân bằng Stratified trong tập Train: Đúng 176 mẫu mỗi archetype."""
    from collections import Counter
    counts = Counter(s["archetype"] for s in train_data)
    for arch in ["TRUE_FALSE", "THEORY_CONCEPT", "SITUATION_VPPL", "INHERIT_MATH", "CRIMINAL_AGE"]:
        assert counts[arch] == 176, f"Train archetype {arch} != 176"


def test_val_stratified_balance(val_data):
    """Kiểm tra cân bằng Stratified trong tập Val: Đúng 44 mẫu mỗi archetype."""
    from collections import Counter
    counts = Counter(s["archetype"] for s in val_data)
    for arch in ["TRUE_FALSE", "THEORY_CONCEPT", "SITUATION_VPPL", "INHERIT_MATH", "CRIMINAL_AGE"]:
        assert counts[arch] == 44, f"Val archetype {arch} != 44"


def test_zero_id_leakage(train_data, val_data):
    """Kiểm toán không có sự trùng lặp sample_id giữa Train và Val."""
    train_ids = {s["sample_id"] for s in train_data}
    val_ids = {s["sample_id"] for s in val_data}
    assert len(train_ids & val_ids) == 0, "Phát hiện trùng lặp sample_id!"


def test_zero_md5_data_leakage(train_data, val_data):
    """Kiểm toán toán học Zero Data Leakage tuyệt đối qua mã băm chuẩn hóa."""
    def norm(t):
        t = t.lower().strip()
        t = re.sub(r"\[.*?\]", "", t)
        t = re.sub(r"[^\w\s]", "", t)
        return "".join(t.split())

    train_hashes = {hashlib.md5(norm(s["input"]).encode("utf-8")).hexdigest() for s in train_data}
    val_hashes = {hashlib.md5(norm(s["input"]).encode("utf-8")).hexdigest() for s in val_data}
    overlap = train_hashes & val_hashes
    assert len(overlap) == 0, f"Phát hiện rò rỉ dữ liệu MD5: {len(overlap)} mẫu trùng lặp!"


def test_all_samples_have_thinking_cot(master_data):
    """Kiểm tra 100% (880/880) mẫu đều chứa khối suy luận sư phạm <think>...</think>."""
    for s in master_data:
        assert s["output"].startswith("<think>"), f"Mẫu {s['sample_id']} thiếu thẻ mở <think>"
        assert "</think>" in s["output"], f"Mẫu {s['sample_id']} thiếu thẻ đóng </think>"


def test_vppl_barem_3_parts_compliance(master_data):
    """Kiểm tra 220 mẫu SITUATION_VPPL đều tuân thủ cấu trúc 3 Phần chuẩn Bách Khoa."""
    vppl_samples = [s for s in master_data if s["archetype"] == "SITUATION_VPPL"]
    assert len(vppl_samples) == 220
    for s in vppl_samples:
        out = s["output"]
        assert "1/ Xác định vi phạm pháp luật:" in out, f"Thiếu Phần 1 tại {s['sample_id']}"
        assert "2/ Phân tích cấu thành vi phạm pháp luật:" in out, f"Thiếu Phần 2 tại {s['sample_id']}"
        assert "3/ Xác định loại vi phạm pháp luật:" in out, f"Thiếu Phần 3 tại {s['sample_id']}"


def test_vppl_barem_mental_elements(master_data):
    """Kiểm tra 220 mẫu SITUATION_VPPL bắt buộc bóc tách độc lập Lý trí và Ý chí."""
    vppl_samples = [s for s in master_data if s["archetype"] == "SITUATION_VPPL"]
    for s in vppl_samples:
        out = s["output"]
        assert "Về lý trí:" in out, f"Thiếu thành tố Lý trí tại {s['sample_id']}"
        assert "Về ý chí:" in out, f"Thiếu thành tố Ý chí tại {s['sample_id']}"


def test_dataset_schema_required_fields(master_data):
    """Kiểm tra tính đầy đủ của schema các trường bắt buộc."""
    required_fields = ["sample_id", "archetype", "intent_code", "instruction", "input", "output"]
    for s in master_data:
        for f in required_fields:
            assert f in s and str(s[f]).strip(), f"Mẫu {s.get('sample_id')} thiếu trường '{f}'"


def test_7b_training_pipeline_artifacts_ready():
    """Kiểm tra toàn bộ các thành phần chuẩn bị cho huấn luyện và xuất xưởng 15K (7B & 3B) sau khi dọn dẹp thiết kế cũ."""
    nb_7b = WORKSPACE_ROOT / "academic_governance" / "notebooks" / "03_qlora_vietlaw_15k_7b_stage1.ipynb"
    nb_3b = WORKSPACE_ROOT / "academic_governance" / "notebooks" / "03_qlora_vietlaw_15k_3b_stage1.ipynb"
    nb_stage2_7b = WORKSPACE_ROOT / "academic_governance" / "notebooks" / "04_merge_and_quantize_7b_stage2.ipynb"
    nb_stage2_3b = WORKSPACE_ROOT / "academic_governance" / "notebooks" / "04_merge_and_quantize_3b_stage2.ipynb"
    script_7b = WORKSPACE_ROOT / "academic_governance" / "scripts" / "train_qwen7b_kaggle.py"
    conv_local = WORKSPACE_ROOT / "academic_governance" / "scripts" / "convert_lora_local.py"
    zip_kaggle_15k = GOLD_DIR / "vietlaw_dataset_gold_15k_kaggle.zip"

    assert nb_7b.exists() and nb_7b.stat().st_size > 1000, "Thiếu hoặc rỗng notebook 7B Stage 1"
    assert nb_3b.exists() and nb_3b.stat().st_size > 1000, "Thiếu hoặc rỗng notebook 3B Stage 1"
    assert nb_stage2_7b.exists() and nb_stage2_7b.stat().st_size > 1000, "Thiếu hoặc rỗng notebook 7B Stage 2"
    assert nb_stage2_3b.exists() and nb_stage2_3b.stat().st_size > 1000, "Thiếu hoặc rỗng notebook 3B Stage 2"
    assert script_7b.exists() and script_7b.stat().st_size > 1000, "Thiếu hoặc rỗng script train_qwen7b_kaggle.py"
    assert conv_local.exists() and conv_local.stat().st_size > 500, "Thiếu script convert_lora_local.py"
    assert zip_kaggle_15k.exists() and zip_kaggle_15k.stat().st_size > 1_000_000, "Thiếu hoặc rỗng gói dữ liệu 15K zip Kaggle"


def test_7b_notebook_json_and_model_id():
    """Kiểm tra notebook Stage 1 (7B & 3B) hợp lệ cú pháp JSON và định danh đúng base model tương ứng."""
    nb_7b_path = WORKSPACE_ROOT / "academic_governance" / "notebooks" / "03_qlora_vietlaw_15k_7b_stage1.ipynb"
    nb_3b_path = WORKSPACE_ROOT / "academic_governance" / "notebooks" / "03_qlora_vietlaw_15k_3b_stage1.ipynb"
    with open(nb_7b_path, "r", encoding="utf-8") as f:
        nb_7b = json.load(f)
    with open(nb_3b_path, "r", encoding="utf-8") as f:
        nb_3b = json.load(f)

    assert len(nb_7b["cells"]) == 3
    assert len(nb_3b["cells"]) == 3
    found_7b = any("Qwen/Qwen2.5-7B-Instruct" in "".join(c.get("source", [])) for c in nb_7b["cells"])
    found_3b = any("Qwen/Qwen2.5-3B-Instruct" in "".join(c.get("source", [])) for c in nb_3b["cells"])
    assert found_7b, "Notebook 7B Stage 1 không chứa định danh model Qwen/Qwen2.5-7B-Instruct"
    assert found_3b, "Notebook 3B Stage 1 không chứa định danh model Qwen/Qwen2.5-3B-Instruct"


def test_native_lora_mlops_scripts_ready():
    """Kiểm tra các script phục vụ Native LoRA Serving: download_base_gguf.py & convert_lora_local.py."""
    dl_script = WORKSPACE_ROOT / "academic_governance" / "scripts" / "download_base_gguf.py"
    conv_script = WORKSPACE_ROOT / "academic_governance" / "scripts" / "convert_lora_local.py"
    nb_stage2 = WORKSPACE_ROOT / "academic_governance" / "notebooks" / "04_merge_and_quantize_7b_stage2.ipynb"

    assert dl_script.exists() and dl_script.stat().st_size > 500, "Thiếu script download_base_gguf.py"
    assert conv_script.exists() and conv_script.stat().st_size > 500, "Thiếu script convert_lora_local.py"

    # Đảm bảo notebook stage 2 là JSON hợp lệ và gọi convert_lora_to_gguf
    with open(nb_stage2, "r", encoding="utf-8") as f:
        nb = json.load(f)
    content = "".join("".join(c.get("source", [])) for c in nb["cells"])
    assert "convert_lora_to_gguf.py" in content, "Notebook Stage 2 thiếu lệnh gọi convert_lora_to_gguf.py"
    assert "vietlaw_lora_7b.gguf" in content, "Notebook Stage 2 thiếu output vietlaw_lora_7b.gguf"

