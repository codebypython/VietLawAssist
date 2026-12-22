"""Release authored-answer clarifications for the exact locked D80 projection."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path

from .dev_release import json_bytes, jsonl_bytes, write_release
from .judge import dataset_counts
from .judge_schema import Case, strict_json


D80_SHA256 = "b288c8b4faa2a3cbdc35a47834808c99e7a7a26aa417db3769e5b552549a5f77"
PREDECESSOR_SHA256 = "3c1dfd571a5dcfb8efdd704494a1ccd3f5a10cd312bdf67c067f2a25009e53bb"
VERSION = "d80-scoring-errata-1"


@dataclass(frozen=True)
class Amendment:
    previous: str
    revised: str
    reason: str


amendments = {
    "d80-the-vi-hai-chau": Amendment(
        "Suất theo nhánh là 450 triệu đồng.\n"
        "Nhi và Nam thế vị Vũ, cùng hưởng một suất của nhánh Vũ theo Điều 652.\n"
        "Hai cháu mỗi người 225 triệu, Ái 450 triệu. Không phát sinh phần bắt buộc và tổng chia là 900 triệu.",
        "Suất theo nhánh là 900 ÷ 2 = 450 triệu đồng.\n"
        "Nhi và Nam thế vị Vũ, mỗi cháu hưởng 450 ÷ 2 = 225 triệu đồng theo Điều 652 BLDS 2015.\n"
        "Không phát sinh phần bắt buộc vì không có di chúc.\n"
        "Ái nhận 450 triệu đồng.\nNhi nhận 225 triệu đồng.\nNam nhận 225 triệu đồng.\n"
        "Tổng chia là 900 triệu đồng.",
        "Tách phần thừa kế theo từng người và ghi rõ phép chia ở mỗi nhánh.",
    ),
    "d80-chet-cung-thoi-diem": Amendment(
        "Phúc và Hà mỗi người 300 triệu, Ninh không nhận phần từ khối này.",
        "Suất mỗi nhánh là 600 ÷ 2 = 300 triệu đồng. Phúc là người thế vị duy nhất của nhánh Ninh.\n"
        "Phúc nhận 300 triệu đồng.\nHà nhận 300 triệu đồng.\nNinh nhận 0 đồng.\n"
        "Tổng chia từ di sản của Phương là 600 triệu đồng.",
        "Ghi rõ phép chia theo nhánh và số tiền của từng người, kể cả người nhận 0 đồng.",
    ),
    "d80-ngay-sat-moc-muoi-bon": Amendment(
        "Khoản 1 Điều 168 có mức cao nhất 10 năm tù, loại rất nghiêm trọng theo Điều 9.\n"
        "Khoản 2 Điều 12 liệt kê Điều 168 nhưng đòi từ đủ 14 tuổi. Nam chưa đạt tuổi.",
        "Khoản 1 Điều 168 BLHS 2015 có mức cao nhất 10 năm tù. Đây là tội rất nghiêm trọng theo Điều 9 BLHS 2015.\n"
        "Khoản 2 Điều 12 BLHS 2015 liệt kê Điều 168 BLHS 2015 và yêu cầu từ đủ 14 tuổi. "
        "Nam không chịu trách nhiệm hình sự đối với khung giả định vì chưa đủ tuổi.",
        "Gắn tên bộ luật với các khoản và kết luận riêng về điều kiện tuổi.",
    ),
    "d80-qua-moc-muoi-sau-dung-ngay": Amendment(
        "Khoản 1 Điều 173 có mức cao nhất 3 năm tù, loại ít nghiêm trọng.\n"
        "Khoản 1 Điều 12 áp dụng quy tắc từ đủ 16 tuổi. Đủ điều kiện tuổi đối với tội đã giả định.",
        "Khoản 1 Điều 173 BLHS 2015 có mức cao nhất 3 năm tù. Đây là tội ít nghiêm trọng theo Điều 9 BLHS 2015.\n"
        "Theo khoản 1 Điều 12 BLHS 2015, Cúc có thể chịu trách nhiệm hình sự đối với khung giả định "
        "vì đã đủ 16 tuổi vào ngày thực hiện hành vi. Kết luận này chỉ xét điều kiện tuổi.",
        "Chỉ rõ căn cứ phân loại và giới hạn kết luận ở điều kiện tuổi.",
    ),
    "d80-dieu-co-trong-danh-sach-khung-thap": Amendment(
        "Khoản 2 Điều 134 có mức cao nhất 6 năm tù, tội nghiêm trọng theo Điều 9.\n"
        "Điều 134 nằm trong danh sách khoản 2 Điều 12 nhưng khoản đang xét không đạt loại rất nghiêm trọng "
        "hoặc đặc biệt nghiêm trọng. Tú chưa đủ điều kiện tuổi đối với khoản này.",
        "Khoản 2 Điều 134 BLHS 2015 có mức cao nhất 6 năm tù. Đây là tội nghiêm trọng theo Điều 9 BLHS 2015.\n"
        "Điều 134 BLHS 2015 thuộc danh mục khoản 2 Điều 12 BLHS 2015. Khung đã giả định vẫn dưới ngưỡng "
        "phân loại bắt buộc cho người từ đủ 14 đến dưới 16 tuổi. Tú không chịu trách nhiệm hình sự "
        "đối với khung giả định theo quy tắc về tuổi.",
        "Tách điều kiện về danh mục tội danh và loại tội, đồng thời chỉ rõ bộ luật.",
    ),
    "d80-khung-cao-ngoai-danh-sach": Amendment(
        "Tuổi áp dụng là 15 tuổi tại thời điểm hành vi.\n"
        "Khoản 4 Điều 174 có mức tối đa tù chung thân, thuộc loại đặc biệt nghiêm trọng.\n"
        "Điều 174 nằm ngoài danh mục khoản 2 Điều 12. Chỉ có loại tội đặc biệt nghiêm trọng chưa đủ "
        "để Linh chịu TNHS ở tuổi 15.",
        "Linh 15 tuổi tròn tại thời điểm thực hiện hành vi.\n"
        "Khoản 4 Điều 174 BLHS 2015 có mức cao nhất là tù chung thân. Đây là tội đặc biệt nghiêm trọng "
        "theo Điều 9 BLHS 2015.\n"
        "Điều 174 BLHS 2015 nằm ngoài danh mục khoản 2 Điều 12 BLHS 2015. "
        "Linh không chịu trách nhiệm hình sự đối với khung giả định theo quy tắc về tuổi.",
        "Gắn tuổi tròn với người trong đề và tách phân loại tội khỏi điều kiện danh mục.",
    ),
    "d80-moc-muoi-lam-nam": Amendment(
        "Vy thuộc nhóm đủ 14 đến dưới 16 tuổi.\n"
        "Khoản 2 Điều 123 có trần 15 năm, vẫn là rất nghiêm trọng theo điểm c khoản 1 Điều 9.\n"
        "Điều 123 được liệt kê tại khoản 2 Điều 12. Vy đủ điều kiện tuổi theo giả định khoản.",
        "Vy 15 tuổi tròn tại thời điểm thực hiện hành vi.\n"
        "Khoản 2 Điều 123 BLHS 2015 có mức cao nhất 15 năm tù. Đây là tội rất nghiêm trọng, "
        "ở mốc trên cùng của loại này theo điểm c khoản 1 Điều 9 BLHS 2015.\n"
        "Điều 123 BLHS 2015 được liệt kê tại khoản 2 Điều 12 BLHS 2015. "
        "Vy có thể chịu trách nhiệm hình sự đối với khung giả định, xét riêng điều kiện tuổi.",
        "Ghi số tuổi chính xác, xác định mốc 15 năm thuộc loại rất nghiêm trọng và dẫn đủ tên luật.",
    ),
    "d80-moc-bay-nam-lay-muc-cao-nhat": Amendment(
        "Bình ở nhóm từ đủ 14 đến dưới 16 tuổi.\n"
        "Trần khoản 2 Điều 173 bằng 7 năm, thuộc tội nghiêm trọng. Ranh dưới của rất nghiêm trọng là trên 7 năm.\n"
        "Dù Điều 173 được liệt kê, khoản này không đạt ngưỡng loại tội theo Điều 12.",
        "Bình 14 tuổi tròn tại thời điểm thực hiện hành vi.\n"
        "Khoản 2 Điều 173 BLHS 2015 có mức cao nhất 7 năm tù. Đây là tội nghiêm trọng theo Điều 9 BLHS 2015 "
        "vì loại cao hơn bắt đầu khi mức cao nhất của khung trên 7 năm.\n"
        "Điều 173 BLHS 2015 thuộc danh mục khoản 2 Điều 12 BLHS 2015. "
        "Bình không chịu trách nhiệm hình sự đối với khung giả định vì loại tội chưa đạt ngưỡng áp dụng ở tuổi này.",
        "Ghi số tuổi chính xác và kết luận về điều kiện tuổi tại ranh giới 7 năm.",
    ),
    "d80-hinh-phat-bo-sung-khong-phan-loai": Amendment(
        "Nhật ở nhóm đủ 16 tuổi.\n"
        "Trần hình phạt chính của khung khoản 1 Điều 174 là 3 năm tù, loại ít nghiêm trọng.\n"
        "Khoản 5 là hình phạt bổ sung, không đổi loại tội.\n"
        "Nhật đủ điều kiện tuổi theo khoản 1 Điều 12.",
        "Nhật 16 tuổi tròn tại thời điểm thực hiện hành vi.\n"
        "Khoản 1 Điều 174 BLHS 2015 có mức cao nhất của hình phạt chính là 3 năm tù. "
        "Đây là tội ít nghiêm trọng theo Điều 9 BLHS 2015.\n"
        "Tiền phạt ở khoản 5 Điều 174 BLHS 2015 là hình phạt bổ sung và không làm đổi loại tội.\n"
        "Theo khoản 1 Điều 12 BLHS 2015, Nhật có thể chịu trách nhiệm hình sự đối với khung giả định, "
        "xét riêng điều kiện tuổi.",
        "Ghi số tuổi chính xác và phân biệt khoản về hình phạt chính với khoản về hình phạt bổ sung.",
    ),
    "d80-tuoi-khi-lam-khac-tuoi-khi-xu": Amendment(
        "Khoản 1 Điều 134 có trần 3 năm tù, loại ít nghiêm trọng.\n"
        "Điều 134 được liệt kê nhưng loại tội ở khoản 1 chưa đạt điều kiện của khoản 2 Điều 12.",
        "Khoản 1 Điều 134 BLHS 2015 có mức cao nhất 3 năm tù. Đây là tội ít nghiêm trọng theo Điều 9 BLHS 2015.\n"
        "Điều 134 BLHS 2015 thuộc danh mục khoản 2 Điều 12 BLHS 2015. Vì loại tội ở khung giả định dưới ngưỡng "
        "áp dụng đối với người từ đủ 14 đến dưới 16 tuổi, Việt không chịu trách nhiệm hình sự đối với khung "
        "giả định theo quy tắc về tuổi.",
        "Kết luận rõ theo tuổi khi thực hiện hành vi, giữ nguyên mốc tuổi lúc xét xử trong lời giải.",
    ),
    "d80-khung-cuop-giat-tai-san": Amendment(
        "Khoản 2 Điều 171 có trần 10 năm tù và thuộc loại rất nghiêm trọng.\n"
        "Điều 171 nằm trong danh mục khoản 2 Điều 12. Kiệt đủ điều kiện tuổi nếu đúng khung đã giả định.",
        "Khoản 2 Điều 171 BLHS 2015 có mức cao nhất 10 năm tù. Đây là tội rất nghiêm trọng theo Điều 9 BLHS 2015.\n"
        "Điều 171 BLHS 2015 thuộc danh mục khoản 2 Điều 12 BLHS 2015. "
        "Kiệt có thể chịu trách nhiệm hình sự đối với khung giả định, xét riêng điều kiện tuổi.",
        "Dẫn đầy đủ căn cứ và làm rõ giới hạn của kết luận theo tuổi.",
    ),
    "d80-hinh-thuc-giao-dich-co-the-bang-loi-noi": Amendment(
        "Khoản 1 Điều 119 cho phép thể hiện bằng lời nói, văn bản hoặc hành vi cụ thể.",
        "Khoản 1 Điều 119 BLDS 2015 cho phép thể hiện bằng lời nói, văn bản hoặc hành vi cụ thể.",
        "Ghi tên bộ luật để phân biệt khoản 1 ở các điều trùng số.",
    ),
    "d80-thieu-van-ban": Amendment(
        "Điều 17 chưa đủ xác định văn bản.\n"
        "Hỏi số hiệu, tên, phiên bản áp dụng hoặc nguyên văn Điều 17 và điều dẫn chiếu.",
        "Số điều do đề nêu chưa đủ để xác định văn bản.\n"
        "Hỏi số hiệu, tên, phiên bản áp dụng hoặc nguyên văn điều được hỏi và điều dẫn chiếu.",
        "Xác nhận đang nhắc lại dữ kiện thiếu của đề và giữ nguyên yêu cầu hỏi bổ sung.",
    ),
}


def revise_gold(row: dict, amendment: Amendment) -> dict:
    if row["gold"].count(amendment.previous) != 1 or amendment.revised in row["gold"]:
        raise ValueError(f"{row['id']}: expected predecessor text exactly once.")
    return {**row, "gold": row["gold"].replace(amendment.previous, amendment.revised)}


def verified_predecessor(original: Path, predecessor: Path) -> list[dict]:
    original_bytes = original.read_bytes()
    if sha256(original_bytes).hexdigest() != D80_SHA256:
        raise ValueError("D80 digest does not match the frozen development set.")
    previous_bytes = predecessor.read_bytes()
    if sha256(previous_bytes).hexdigest() != PREDECESSOR_SHA256:
        raise ValueError("Scoring predecessor digest does not match the frozen projection.")
    originals = [strict_json(line) for line in original_bytes.decode("utf-8").splitlines()]
    previous = [strict_json(line) for line in previous_bytes.decode("utf-8").splitlines()]
    immutable = ("id", "family_id", "family_key", "mode", "question", "gold", "rubric", "as_of",
                 "split", "synthetic", "variant_root", "verification_status")
    for raw, projected in zip(originals, previous, strict=True):
        if any(raw[key] != projected[key] for key in immutable) or projected["split"] != "development":
            raise ValueError("Projection differs from the frozen D80 outside annotation fields.")
        if any(projected["oracle"].get(key) != value for key, value in raw["oracle"].items()):
            raise ValueError("Projection overrides an existing oracle.")
    cases = {row["id"]: Case.model_validate(row) for row in previous}
    if len(cases) != len(previous) or set(amendments) - cases.keys():
        raise ValueError("Expected unique development IDs and complete amendment coverage.")
    dataset_counts(cases, "D80")
    return previous


def amendment_files(original: Path, predecessor: Path) -> dict[str, bytes]:
    previous = verified_predecessor(original, predecessor)
    revised = [revise_gold(row, amendments[row["id"]]) if row["id"] in amendments else row for row in previous]
    scoring = jsonl_bytes(revised)
    return {
        "d80_scoring_errata_1.jsonl": scoring,
        "errata_report.json": json_bytes({
            "version": VERSION,
            "d80_sha256": D80_SHA256,
            "predecessor_sha256": PREDECESSOR_SHA256,
            "scoring_sha256": sha256(scoring).hexdigest(),
            "scope": "Only authored reference prose. All IDs, questions, oracle values, source IDs and rubrics remain intact.",
            "acceptance_evidence": False,
            "independent_judge_run": False,
            "changes": [
                {"id": row["id"], **asdict(amendments[row["id"]])}
                for row in revised if row["id"] in amendments
            ],
        }),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--d80", required=True, type=Path)
    parser.add_argument("--predecessor", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    write_release(args.output, amendment_files(args.d80, args.predecessor))


if __name__ == "__main__":
    main()
