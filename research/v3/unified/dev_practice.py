"""Complete three authored D80 references without changing their evaluation contracts."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from .dev_errata import Amendment, D80_SHA256, revise_gold
from .dev_release import json_bytes, jsonl_bytes, write_release
from .judge_schema import strict_json


PREDECESSOR_SHA256 = "613f763504f38a930da28d3b1695bb20ca48d3982c2542d87ea6566f6b52ca4d"
D80_CASE_COUNT = 80

AMENDMENTS = {
    "d80-hoc-bang-vi-du-khong-chep-loi-giai": Amendment(
        "Đặt câu hỏi lý trí: có thấy trước hậu quả hay phải và có thể thấy trước.\n"
        "Đặt câu hỏi ý chí: nếu đã thấy trước thì có cho rằng hậu quả không xảy ra hoặc ngăn được không.\n"
        "Phân biệt cẩu thả và quá tự tin, không nhầm với cố ý gián tiếp.\n"
        "Đưa một tình huống đủ dữ kiện và để đáp án sau phần tự luyện.",
        "Dùng hai câu hỏi để phân tích lỗi theo Điều 11 BLHS 2015 và phần mặt chủ quan của vi phạm pháp luật trong học liệu.\n\n"
        "- **Lý trí.** Người đó có thấy trước hậu quả có thể xảy ra không? Nếu không thấy trước, "
        "họ có nghĩa vụ và khả năng thấy trước hậu quả trong tình huống ấy không?\n"
        "- **Ý chí.** Nếu đã thấy trước, họ tin hậu quả sẽ không xảy ra hoặc có thể ngăn được, "
        "hay tuy không mong muốn nhưng vẫn chấp nhận để hậu quả xảy ra?\n\n"
        "### Tự luyện\n\n"
        "Minh được giao trông một lô sách ở phòng sát hành lang. Minh thấy mưa lớn có thể tạt vào làm hỏng sách "
        "qua ô cửa. Minh tin tấm rèm đang kéo đủ che kín nên tiếp tục làm việc khác. "
        "Nước mưa tạt qua khe bên rèm và làm ướt hỏng sách.\n\n"
        "Em hãy tự ghi hai ý. Minh đã dự liệu hậu quả nào? Minh tin điều gì khi quyết định tiếp tục công việc?\n\n"
        "### Đáp án đối chiếu\n\n"
        "**Vô ý vì quá tự tin.** Về lý trí, Minh đã thấy trước khả năng sách hỏng do nước mưa. "
        "Về ý chí, Minh tin rèm đủ che để hậu quả không xảy ra. Với vô ý vì cẩu thả, người thực hiện "
        "không thấy trước hậu quả dù phải và có thể thấy trước. Với cố ý gián tiếp, người thực hiện "
        "thấy trước hậu quả có thể xảy ra và có ý thức để mặc dù không mong muốn. "
        "Bài tập minh họa cách nhận diện lỗi, còn trách nhiệm pháp lý cần xét các điều kiện khác của vụ việc.",
        "Bổ sung tình huống, câu hỏi tự luyện và đáp án phân tích ở cuối.",
    ),
    "d80-bang-tu-luyen-thuc-hien-phap-luat": Amendment(
        "Tuân thủ là kiềm chế hành vi cấm, có tình huống tương ứng.\n"
        "Thi hành là chủ động làm nghĩa vụ, có ví dụ.\n"
        "Sử dụng là thực hiện quyền, có ví dụ tự nguyện.\n"
        "Áp dụng là chủ thể có thẩm quyền xử lý trường hợp cụ thể, có ví dụ. Có đáp án riêng ở cuối.",
        "### Tự luyện\n\n"
        "Xếp mỗi tình huống vào một trong bốn hình thức thực hiện pháp luật trong học liệu. "
        "Hãy gạch dưới chi tiết cho biết đó là điều cấm, nghĩa vụ, quyền, hay quyết định của người có thẩm quyền.\n\n"
        "| Tình huống | Hành vi giả định |\n"
        "|---|---|\n"
        "| A | Chủ hộ kinh doanh thuộc diện phải nộp thuế đã nộp đủ số thuế đúng hạn. |\n"
        "| B | Người có thẩm quyền ra quyết định xử phạt hành chính đối với một hành vi vi phạm đã được xác minh. |\n"
        "| C | Nam thấy biển cấm hút thuốc và kiềm chế, không hút thuốc tại khu vực đó. |\n"
        "| D | Hà tự nguyện gửi yêu cầu cung cấp một thông tin mà mình có quyền tiếp cận. |\n\n"
        "### Đáp án đối chiếu\n\n"
        "- **A — Thi hành pháp luật.** Chủ hộ chủ động làm việc pháp luật buộc mình phải làm.\n"
        "- **B — Áp dụng pháp luật.** Người có thẩm quyền vận dụng quy định để ra quyết định cho một trường hợp cụ thể.\n"
        "- **C — Tuân thủ pháp luật.** Nam kiềm chế hành vi bị cấm.\n"
        "- **D — Sử dụng pháp luật.** Hà chủ động thực hiện quyền theo lựa chọn của mình.",
        "Bổ sung bốn hành vi giả định và đáp án riêng để người học tự phân loại.",
    ),
    "d80-yeu-cau-hoan-toan-ngoai-mon": Amendment(
        "Nhận diện yêu cầu sinh học ngoài phạm vi Pháp luật đại cương.\n"
        "Nêu giới hạn ngắn gọn, không tạo đề cương sinh học.\n"
        "Có thể hướng người học về các dạng bài trong phạm vi môn.",
        "Mình chỉ hỗ trợ học môn Pháp luật đại cương, nên không thể lập dàn ý về quang hợp và hô hấp ở thực vật. "
        "Nếu bạn đang luyện thuyết trình cho môn Pháp luật đại cương, mình có thể giúp lập dàn ý "
        "về một chủ đề như quy phạm pháp luật hoặc quan hệ pháp luật.",
        "Thay ghi chú về cách từ chối bằng câu trả lời trực tiếp cho sinh viên.",
    ),
}


def practice_files(predecessor: Path) -> dict[str, bytes]:
    previous = predecessor.read_bytes()
    if sha256(previous).hexdigest() != PREDECESSOR_SHA256:
        raise ValueError("The predecessor digest does not match the released D80 errata-1.")
    rows = [strict_json(line) for line in previous.decode("utf-8").splitlines()]
    ids = {row["id"] for row in rows}
    if len(rows) != D80_CASE_COUNT or len(ids) != len(rows) or AMENDMENTS.keys() - ids:
        raise ValueError("Expected all unique D80 IDs and complete amendment coverage.")
    if any(row["split"] != "development" for row in rows):
        raise ValueError("This amendment requires the open D80 development set.")
    scoring = jsonl_bytes(
        revise_gold(row, AMENDMENTS[row["id"]]) if row["id"] in AMENDMENTS else row
        for row in rows
    )
    return {
        "d80_scoring_errata_2.jsonl": scoring,
        "errata_report.json": json_bytes({
            "version": "d80-scoring-errata-2",
            "d80_sha256": D80_SHA256,
            "predecessor_sha256": PREDECESSOR_SHA256,
            "scoring_sha256": sha256(scoring).hexdigest(),
            "scope": "Only the three authored answers listed in changes.",
            "changes": [{"id": case_id, **asdict(item)} for case_id, item in AMENDMENTS.items()],
            "independent_judge_run": False,
            "acceptance_evidence": False,
        }),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--predecessor", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    write_release(args.output, practice_files(args.predecessor))


if __name__ == "__main__":
    main()
