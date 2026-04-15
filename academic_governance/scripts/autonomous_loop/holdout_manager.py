"""
VietLawAssist Unified -- Frozen Holdout Manager with SHA-256 Lock
=================================================================
Manages academic_governance/dataset_gold/test_holdout.json and its cryptographic
lockfile test_holdout.sha256. Refuses evaluation if holdout integrity fails or if
any leakage exists against gold_train / gold_val.
"""

import argparse
import hashlib
import json
import random
import re
import sys
from pathlib import Path
from typing import Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

GOLD_DIR = PROJECT_ROOT / "academic_governance" / "dataset_gold"
HOLDOUT_PATH = GOLD_DIR / "test_holdout.json"
HOLDOUT_SHA256_PATH = GOLD_DIR / "test_holdout.sha256"
TRAIN_PATH = GOLD_DIR / "sft_vietlaw_gold_train.json"
VAL_PATH = GOLD_DIR / "sft_vietlaw_gold_val.json"
EXAM_DROPBOX_HOLDOUT_DIR = PROJECT_ROOT / "data" / "exam_dropbox" / "holdout_exams"


def normalize_for_hash(text: str) -> str:
    t = (text or "").lower().strip()
    t = re.sub(r"\[.*?\]", "", t)
    t = re.sub(r"[^\w\s]", "", t)
    return "".join(t.split())


def compute_md5(text: str) -> str:
    return hashlib.md5(normalize_for_hash(text).encode("utf-8")).hexdigest()


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_seed_unseen_holdout() -> list[dict]:
    """
    25 stratified out-of-dataset DUT-style unseen exam items (5 per archetype).
    Strictly disjoint from sft_vietlaw_gold_train.json and sft_vietlaw_gold_val.json.
    """
    return [
        # --- TRUE_FALSE (5) ---
        {
            "sample_id": "HOLDOUT_TF_001",
            "archetype": "TRUE_FALSE",
            "query": "Nhận định sau đây đúng hay sai: Mọi hành vi vi phạm pháp luật đều bắt buộc phải có hậu quả thiệt hại vật chất thực tế xảy ra cho xã hội.",
            "expected_conclusion": "SAI",
            "expected_articles": [],
            "required_keywords": ["cấu thành hình thức", "hành vi trái pháp luật"],
        },
        {
            "sample_id": "HOLDOUT_TF_002",
            "archetype": "TRUE_FALSE",
            "query": "Nhận định sau đây đúng hay sai: Theo Điều 644 Bộ luật Dân sự 2015, con đã thành niên nhưng mất khả năng lao động vẫn được hưởng ít nhất 2/3 suất thừa kế theo pháp luật nếu bị người lập di chúc truất quyền.",
            "expected_conclusion": "ĐÚNG",
            "expected_articles": [644],
            "required_keywords": ["644", "2/3"],
        },
        {
            "sample_id": "HOLDOUT_TF_003",
            "archetype": "TRUE_FALSE",
            "query": "Nhận định sau đây đúng hay sai: Theo Bộ luật Hình sự 2015, người từ đủ 14 tuổi đến dưới 16 tuổi phải chịu trách nhiệm hình sự đối với mọi loại tội phạm ít nghiêm trọng.",
            "expected_conclusion": "SAI",
            "expected_articles": [12],
            "required_keywords": ["12", "rất nghiêm trọng", "đặc biệt nghiêm trọng"],
        },
        {
            "sample_id": "HOLDOUT_TF_004",
            "archetype": "TRUE_FALSE",
            "query": "Nhận định sau đây đúng hay sai: Nghị định của Chính phủ và Thông tư của Bộ trưởng đều thuộc hệ thống văn bản quy phạm pháp luật Việt Nam.",
            "expected_conclusion": "ĐÚNG",
            "expected_articles": [],
            "required_keywords": ["văn bản quy phạm pháp luật", "chính phủ"],
        },
        {
            "sample_id": "HOLDOUT_TF_005",
            "archetype": "TRUE_FALSE",
            "query": "Nhận định sau đây đúng hay sai: Người nghiện ma túy dẫn đến phá tán tài sản gia đình bị Tòa án tuyên bố là người mất năng lực hành vi dân sự.",
            "expected_conclusion": "SAI",
            "expected_articles": [24],
            "required_keywords": ["hạn chế năng lực hành vi dân sự", "24"],
        },
        # --- THEORY_CONCEPT (5) ---
        {
            "sample_id": "HOLDOUT_TH_001",
            "archetype": "THEORY_CONCEPT",
            "query": "Phân biệt sự khác nhau giữa hình thức tuân thủ pháp luật và hình thức thi hành pháp luật. Cho ví dụ minh họa.",
            "expected_articles": [],
            "required_keywords": ["không hành động", "hành động", "cấm"],
        },
        {
            "sample_id": "HOLDOUT_TH_002",
            "archetype": "THEORY_CONCEPT",
            "query": "Trình bày cơ cấu ba bộ phận của quy phạm pháp luật (Giả định, Quy định, Chế tài) và phân tích ý nghĩa từng bộ phận.",
            "expected_articles": [],
            "required_keywords": ["giả định", "quy định", "chế tài"],
        },
        {
            "sample_id": "HOLDOUT_TH_003",
            "archetype": "THEORY_CONCEPT",
            "query": "So sánh lỗi vô ý vì quá tự tin và lỗi vô ý do cẩu thả về mặt lý trí và mặt ý chí.",
            "expected_articles": [11],
            "required_keywords": ["lý trí", "ý chí", "thấy trước"],
        },
        {
            "sample_id": "HOLDOUT_TH_004",
            "archetype": "THEORY_CONCEPT",
            "query": "Phân biệt năng lực pháp luật dân sự và năng lực hành vi dân sự của cá nhân theo Bộ luật Dân sự 2015.",
            "expected_articles": [16, 19],
            "required_keywords": ["sinh ra", "hành vi", "16", "19"],
        },
        {
            "sample_id": "HOLDOUT_TH_005",
            "archetype": "THEORY_CONCEPT",
            "query": "Trình bày ba yếu tố cấu thành quan hệ pháp luật: Chủ thể, Khách thể và Nội dung.",
            "expected_articles": [],
            "required_keywords": ["chủ thể", "khách thể", "nội dung"],
        },
        # --- SITUATION_VPPL (5) ---
        {
            "sample_id": "HOLDOUT_VP_001",
            "archetype": "SITUATION_VPPL",
            "query": "Anh Kiên (24 tuổi, nhận thức bình thường) do mâu thuẫn nợ nần đã cố ý dùng búa đập vỡ toàn bộ tủ kính cửa hàng của chị Hoa trị giá 12 triệu đồng. Hãy xác định vi phạm pháp luật và phân tích cấu thành 4 mặt của anh Kiên.",
            "expected_articles": [178],
            "required_keywords": ["về lý trí", "về ý chí", "178"],
        },
        {
            "sample_id": "HOLDOUT_VP_002",
            "archetype": "SITUATION_VPPL",
            "query": "Anh Minh (30 tuổi) điều khiển xe mô tô vượt đèn đỏ tại ngã tư Nguyễn Văn Linh (Đà Nẵng) dù không gây va chạm với ai nhưng bị CSGT lập biên bản. Phân tích cấu thành vi phạm pháp luật của anh Minh.",
            "expected_articles": [],
            "required_keywords": ["về lý trí", "về ý chí", "hành chính"],
        },
        {
            "sample_id": "HOLDOUT_VP_003",
            "archetype": "SITUATION_VPPL",
            "query": "Bác sĩ T (35 tuổi) trong ca phẫu thuật do bất cẩn không kiểm tra lại dụng cụ đã để quên gạc y tế trong bụng bệnh nhân gây tổn hại sức khỏe 40%. Phân tích cấu thành vi phạm pháp luật của bác sĩ T.",
            "expected_articles": [],
            "required_keywords": ["về lý trí", "về ý chí", "vô ý"],
        },
        {
            "sample_id": "HOLDOUT_VP_004",
            "archetype": "SITUATION_VPPL",
            "query": "Chị Vy (26 tuổi) đăng tải thông tin bịa đặt lên mạng xã hội xúc phạm nghiêm trọng danh dự, nhân phẩm của đồng nghiệp là chị Thảo. Phân tích vi phạm pháp luật và trách nhiệm pháp lý của chị Vy.",
            "expected_articles": [34, 592],
            "required_keywords": ["về lý trí", "về ý chí"],
        },
        {
            "sample_id": "HOLDOUT_VP_005",
            "archetype": "SITUATION_VPPL",
            "query": "Anh Dũng (22 tuổi, đủ năng lực trách nhiệm pháp lý) lén lút trộm cắp xe máy trị giá 35 triệu đồng tại ký túc xá. Hãy xác định VPPL, phân tích cấu thành 4 mặt và loại trách nhiệm pháp lý.",
            "expected_articles": [173],
            "required_keywords": ["về lý trí", "về ý chí", "173"],
        },
        # --- INHERIT_MATH (5) ---
        {
            "sample_id": "HOLDOUT_IH_001",
            "archetype": "INHERIT_MATH",
            "query": "Ông Sơn và bà Hạnh có tài sản chung là 4.8 tỷ đồng. Hai người có 3 người con chung: Long (25 tuổi), Phụng (14 tuổi) và Quy (20 tuổi). Ông Sơn qua đời để lại di chúc hợp pháp cho anh Long toàn bộ di sản. Hãy chia di sản thừa kế của ông Sơn.",
            "expected_articles": [644, 651],
            "required_keywords": ["2,400,000,000", "644"],
        },
        {
            "sample_id": "HOLDOUT_IH_002",
            "archetype": "INHERIT_MATH",
            "query": "Ông Đạt và bà Thu có tài sản chung 3.0 tỷ đồng. Ông Đạt có tài sản riêng 300 triệu đồng và nợ ngân hàng 200 triệu đồng. Hai người có 2 con chung là Khoa (24 tuổi) và Nhi (12 tuổi). Ông Đạt chết không để lại di chúc. Chia di sản của ông Đạt.",
            "expected_articles": [651, 658],
            "required_keywords": ["1,600,000,000"],
        },
        {
            "sample_id": "HOLDOUT_IH_003",
            "archetype": "INHERIT_MATH",
            "query": "Bà Nga có tài sản riêng 1.2 tỷ đồng (không có chồng, cha mẹ đã mất). Bà Nga có 2 người con là Nam (19 tuổi) và Bắc (15 tuổi). Bà Nga qua đời lập di chúc tặng toàn bộ di sản cho hội từ thiện. Hãy chia di sản thừa kế của bà Nga.",
            "expected_articles": [644, 651],
            "required_keywords": ["1,200,000,000", "400,000,000"],
        },
        {
            "sample_id": "HOLDOUT_IH_004",
            "archetype": "INHERIT_MATH",
            "query": "Ông Phúc và bà Lộc có tài sản chung 2.4 tỷ đồng. Hai người có 2 con chung là Tài (26 tuổi) và Phát (28 tuổi, không mất khả năng lao động). Ông Phúc chết để lại di chúc hợp pháp cho bà Lộc hưởng toàn bộ di sản. Hãy chia di sản thừa kế của ông Phúc.",
            "expected_articles": [644, 651],
            "required_keywords": ["1,200,000,000"],
        },
        {
            "sample_id": "HOLDOUT_IH_005",
            "archetype": "INHERIT_MATH",
            "query": "Ông Hải và bà Yến có tài sản chung 6.0 tỷ đồng. Hai người có 2 con chung: Duy (17 tuổi) và My (23 tuổi). Ông Hải mất có di chúc hợp pháp giao toàn bộ di sản cho anh Duy. Hãy chia di sản thừa kế của ông Hải.",
            "expected_articles": [644, 651],
            "required_keywords": ["3,000,000,000"],
        },
        # --- CRIMINAL_AGE (5) ---
        {
            "sample_id": "HOLDOUT_CA_001",
            "archetype": "CRIMINAL_AGE",
            "query": "Trần Văn Bảo sinh ngày 10/08/2011. Ngày 15/09/2024, Bảo lấy trộm xe đạp điện trị giá 12 triệu đồng. Hỏi Bảo có phải chịu trách nhiệm hình sự không?",
            "expected_liable": False,
            "expected_articles": [12],
            "required_keywords": ["không", "12"],
        },
        {
            "sample_id": "HOLDOUT_CA_002",
            "archetype": "CRIMINAL_AGE",
            "query": "Lê Quốc Cường sinh ngày 05/03/2009. Ngày 10/06/2024, Cường (15 tuổi) thực hiện hành vi cướp tài sản có vũ khí theo Điều 168 Bộ luật Hình sự (tội rất nghiêm trọng). Hỏi Cường có phải chịu trách nhiệm hình sự không?",
            "expected_liable": True,
            "expected_articles": [12, 168],
            "required_keywords": ["12", "168"],
        },
        {
            "sample_id": "HOLDOUT_CA_003",
            "archetype": "CRIMINAL_AGE",
            "query": "Phạm Thị Dung sinh ngày 01/02/2007. Ngày 10/05/2024, Dung (17 tuổi) phạm tội trộm cắp tài sản theo Khoản 1 Điều 173 BLHS. Hỏi Dung có phải chịu trách nhiệm hình sự không?",
            "expected_liable": True,
            "expected_articles": [12, 173],
            "required_keywords": ["12", "173"],
        },
        {
            "sample_id": "HOLDOUT_CA_004",
            "archetype": "CRIMINAL_AGE",
            "query": "Hoàng Văn Em sinh ngày 20/11/2009. Ngày 12/04/2024, Em (14 tuổi) thực hiện hành vi trộm cắp tài sản ít nghiêm trọng trị giá 5 triệu đồng theo Khoản 1 Điều 173 BLHS. Hỏi Em có phải chịu trách nhiệm hình sự không?",
            "expected_liable": False,
            "expected_articles": [12, 173],
            "required_keywords": ["không", "12"],
        },
        {
            "sample_id": "HOLDOUT_CA_005",
            "archetype": "CRIMINAL_AGE",
            "query": "Ngô Minh Gia sinh ngày 14/06/2009. Ngày 20/08/2024, Gia (15 tuổi) thực hiện hành vi cố ý gây thương tích thuộc trường hợp rất nghiêm trọng theo Điều 134 BLHS. Hỏi Gia có phải chịu trách nhiệm hình sự không?",
            "expected_liable": True,
            "expected_articles": [12, 134],
            "required_keywords": ["12", "134"],
        },
    ]


def verify_disjoint_from_train_val(holdout_items: list[dict], train_path: Path = TRAIN_PATH, val_path: Path = VAL_PATH) -> list[str]:
    """Ensure zero MD5 hash overlap with train and val."""
    ref_hashes: set[str] = set()
    for p in (train_path, val_path):
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            for row in data:
                ref_hashes.add(compute_md5(row.get("input") or row.get("query") or ""))

    collisions = []
    for item in holdout_items:
        h = compute_md5(item.get("query") or item.get("input") or "")
        if h in ref_hashes:
            collisions.append(item.get("sample_id", h))
    return collisions


def initialize_holdout(
    force: bool = False,
    holdout_path: Path = HOLDOUT_PATH,
    sha_path: Path = HOLDOUT_SHA256_PATH,
) -> tuple[Path, str]:
    """Create initial frozen test_holdout.json and test_holdout.sha256 if absent (or force=True)."""
    if holdout_path.exists() and sha_path.exists() and not force:
        verify_holdout_integrity(holdout_path=holdout_path, sha_path=sha_path)
        return holdout_path, sha_path.read_text(encoding="utf-8").strip().split()[0]

    items = build_seed_unseen_holdout()
    collisions = verify_disjoint_from_train_val(items)
    if collisions:
        raise ValueError(f"Holdout seed overlaps with train/val: {collisions}")

    holdout_path.parent.mkdir(parents=True, exist_ok=True)
    holdout_path.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    digest = compute_file_sha256(holdout_path)
    sha_path.write_text(f"{digest}  {holdout_path.name}\n", encoding="utf-8")
    return holdout_path, digest


def verify_holdout_integrity(
    holdout_path: Path = HOLDOUT_PATH,
    sha_path: Path = HOLDOUT_SHA256_PATH,
) -> list[dict]:
    """Verify SHA-256 lock and return frozen holdout items. Raises ValueError on mismatch."""
    if not holdout_path.exists() or not sha_path.exists():
        raise FileNotFoundError(
            f"Missing frozen holdout or lockfile ({holdout_path} / {sha_path}). Run holdout_manager.py --init."
        )
    expected = sha_path.read_text(encoding="utf-8").strip().split()[0].lower()
    actual = compute_file_sha256(holdout_path).lower()
    if expected != actual:
        raise ValueError(
            f"HOLD-OUT INTEGRITY VIOLATION: {holdout_path.name} SHA-256 mismatch! expected={expected}, actual={actual}"
        )
    data = json.loads(holdout_path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("Holdout file is empty or malformed.")
    return data


def get_eval_subset(
    tier: str = "inner",
    inner_size: int = 25,
    seed: int = 42,
    holdout_path: Path = HOLDOUT_PATH,
    sha_path: Path = HOLDOUT_SHA256_PATH,
) -> list[dict]:
    """
    Return stratified eval questions from verified frozen holdout:
    - tier='inner': deterministic stratified subset (25-30 items)
    - tier='full':  100% of frozen holdout
    """
    items = verify_holdout_integrity(holdout_path=holdout_path, sha_path=sha_path)
    if tier == "full" or len(items) <= inner_size:
        return items

    by_arch: dict[str, list[dict]] = {}
    for it in items:
        by_arch.setdefault(it.get("archetype", "OTHER"), []).append(it)

    rng = random.Random(seed)
    per_arch = max(1, inner_size // max(1, len(by_arch)))
    selected: list[dict] = []
    leftovers: list[dict] = []
    for arch in sorted(by_arch.keys()):
        bucket = list(by_arch[arch])
        rng.shuffle(bucket)
        selected.extend(bucket[:per_arch])
        leftovers.extend(bucket[per_arch:])

    if len(selected) < inner_size and leftovers:
        rng.shuffle(leftovers)
        selected.extend(leftovers[: inner_size - len(selected)])

    return selected[:inner_size]


def lock_holdout_file(holdout_path: Path = HOLDOUT_PATH, sha_path: Path = HOLDOUT_SHA256_PATH) -> str:
    """Recompute and write SHA-256 lock after authorized manual holdout update."""
    items = json.loads(holdout_path.read_text(encoding="utf-8"))
    collisions = verify_disjoint_from_train_val(items)
    if collisions:
        raise ValueError(f"Refusing to lock holdout due to train/val MD5 collisions: {collisions}")
    digest = compute_file_sha256(holdout_path)
    sha_path.write_text(f"{digest}  {holdout_path.name}\n", encoding="utf-8")
    return digest


def main() -> int:
    parser = argparse.ArgumentParser(description="VietLawAssist Frozen Holdout Manager")
    parser.add_argument("--init", action="store_true", help="Initialize seed test_holdout.json and lock SHA-256")
    parser.add_argument("--force", action="store_true", help="Force re-init even if holdout exists")
    parser.add_argument("--verify", action="store_true", help="Verify SHA-256 lock and leakage check")
    parser.add_argument("--relock", action="store_true", help="Re-lock test_holdout.sha256 after manual exam addition")
    args = parser.parse_args()

    if args.init:
        path, digest = initialize_holdout(force=args.force)
        print(f"[OK] Frozen holdout ready: {path} (sha256={digest[:16]}...)")
        return 0
    if args.relock:
        digest = lock_holdout_file()
        print(f"[OK] Re-locked test_holdout.sha256: {digest}")
        return 0

    items = verify_holdout_integrity()
    collisions = verify_disjoint_from_train_val(items)
    if collisions:
        print(f"[FAIL] Leakage detected against train/val: {collisions}")
        return 1
    print(f"[OK] Holdout verified: {len(items)} frozen questions, 0 train/val collisions.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
