"""Original V1 prompts and answer keys for inheritance and the criminal age threshold."""

from datetime import date
from fractions import Fraction

AS_OF = "2024-12-14"
MILLION = 1_000_000


def _money(value: Fraction) -> str:
    if value.denominator == 1:
        return f"{value.numerator:,}".replace(",", ".") + " đồng"
    return f"{value.numerator:,}".replace(",", ".") + f"/{value.denominator} đồng"


def _case(key, mode, question, parts, sources, oracle, *, validation=False, as_of=AS_OF):
    return {
        "id": "v1-" + key,
        "mode": mode,
        "split": "validation" if validation else "train",
        "question": question,
        "gold": "\n".join(parts),
        "required_sources": list(sources),
        "rubric": list(parts),
        "as_of": as_of,
        "oracle": oracle,
        "synthetic": True,
        "verification_status": "pending_two_tier",
    }


def _civil(key, question, articles, estate, shares, steps, *, validation=False):
    estate = Fraction(estate) * MILLION
    amounts = {name: Fraction(share) * MILLION for name, share in shares.items()}
    if sum(amounts.values(), Fraction()) != estate or any(value < 0 for value in amounts.values()):
        raise ValueError(f"Unbalanced estate {key}")
    table = ["5. Bảng tổng kết", "| Người hoặc khoản phân bổ | Kết quả |", "| --- | --- |"]
    table += [f"| {name} | {_money(value)} |" for name, value in amounts.items()]
    parts = tuple(f"{n}. {step}" for n, step in enumerate(steps, 1))
    oracle = {
        "action": "answer", "estate_total": str(estate),
        "numeric": [{"label": name, "unit": "VND", "value": str(value)} for name, value in amounts.items()],
    }
    case = _case(key, "CIVIL_INHERIT", question, parts + ("\n".join(table),),
                 (f"BLDS2015:{number}" for number in articles), oracle, validation=validation)
    case["rubric"][-1] = "Kết luận theo bảng: " + ", ".join(
        f"{name} nhận {_money(value)}" for name, value in amounts.items()
    ) + "."
    return case


CIVIL = [
    _civil("thuan-thai-sinh-song",
           "Chị Yên chết khi con thứ hai đã thành thai. Bé Minh sinh ra còn sống sau đó. "
           "Chị để lại 390 triệu đồng ròng, không có di chúc. Ngoài hai con Minh và Đan, chị không còn người nào ở hàng thừa kế thứ nhất. "
           "Lúc họp chia tiền, Minh chưa chào đời. Hãy xác định khoản cần giữ và kết quả sau khi Minh sinh ra.",
           (613, 650, 651, 660), 390, {"Minh": 195, "Đan": 195},
           ("Di sản ròng còn 390 triệu đồng.",
            "Theo Điều 613, 650 và 651 BLDS 2015, Minh có quyền hưởng nếu sinh ra còn sống và đã thành thai trước khi Yên chết. Suất mỗi con là 195 triệu đồng.",
            "Hai con nhận theo pháp luật nên không cần bù phần bắt buộc.",
            "Không có di chúc. Khoản 1 Điều 660 BLDS 2015 yêu cầu dành sẵn một suất bằng phần của Đan. Sau khi Minh sinh ra còn sống, giao suất đã dành.")),
    _civil("thai-khong-sinh-song",
           "Ông Châu mất không để di chúc, còn 498 triệu đồng ròng. Lúc ông mất, vợ ông là Lụa đang mang thai. "
           "Trước khi chia tiền người ta xác định cháu đã chết trước khi sinh. Chỉ Lụa và con đã trưởng thành là Mẫn thuộc hàng thứ nhất ngoài cháu bé. "
           "Khoản từng được dành cho cháu xử lý ra sao?",
           (613, 650, 651, 660), 498, {"Lụa": 249, "Mẫn": 249},
           ("Di sản ròng là 498 triệu đồng.",
            "Khoản 1 Điều 660 BLDS 2015 yêu cầu dành suất khi thai chưa sinh. Khi cháu chết trước lúc sinh, phần dành lại thuộc về những người thừa kế khác. Cháu thiếu điều kiện hưởng ở Điều 613 BLDS 2015.",
            "Không phát sinh phần bắt buộc. Theo Điều 650 và Điều 651 BLDS 2015, hai người đủ điều kiện ở hàng thứ nhất chia đều.",
            "Không có di chúc. Chia 498 triệu đồng cho hai người, không coi suất dự trữ là một khối di sản riêng.")),
    _civil("con-nuoi-hop-phap-va-con-de",
           "Ông Thái để lại 542 triệu đồng ròng. Trúc là con nuôi theo quyết định có hiệu lực, Khôi là con đẻ. "
           "Hai người đều có khả năng lao động. Ông mất độc thân, cha mẹ đã mất, không có di chúc và không còn người nào ở hàng thứ nhất. "
           "Người họ hàng đề nghị giảm suất Trúc vì Trúc được nhận nuôi sau khi ông đã mua tài sản. Tính phần của từng người.",
           (650, 651, 653), 542, {"Trúc": 271, "Khôi": 271},
           ("Di sản ròng là 542 triệu đồng.",
            "Điều 653 và Điều 651 BLDS 2015 ghi nhận quan hệ thừa kế giữa con nuôi hợp pháp và cha nuôi. Trúc cùng hàng với Khôi. Thời điểm mua tài sản không làm giảm suất.",
            "Không cần bù phần bắt buộc vì đây là chia theo pháp luật.",
            "Không có di chúc. Áp dụng Điều 650 BLDS 2015 và chia đều toàn bộ 542 triệu đồng cho hai người.")),
    _civil("bo-duong-duoc-con-rieng-cham-soc",
           "Bố dượng Hải mất, có 684 triệu đồng ròng và không có di chúc. Tòa án đã xác định Hải và con riêng của vợ là Thắm có quan hệ "
           "chăm sóc, nuôi dưỡng nhau như cha con. Vợ Hải và cha mẹ ông đều đã mất. Người còn lại ở hàng thứ nhất là con đẻ Vinh. Tính phần của Thắm và Vinh.",
           (650, 651, 654), 684, {"Thắm": 342, "Vinh": 342},
           ("Di sản ròng chỉ gồm 684 triệu đồng.",
            "Điều 654 BLDS 2015 cho phép thừa kế khi con riêng và bố dượng chăm sóc, nuôi dưỡng nhau như cha con. Áp dụng hàng thứ nhất tại Điều 651 BLDS 2015.",
            "Không phát sinh phần bắt buộc vì không có di chúc.",
            "Theo Điều 650 BLDS 2015, chia theo pháp luật. Hai người cùng hàng nhận phần bằng nhau.")),
    _civil("ban-an-ly-hon-chua-co-hieu-luc",
           "Anh Kiên chết ba ngày sau khi tòa sơ thẩm tuyên ly hôn. Khi anh chết, bản án chưa có hiệu lực. "
           "Sau khi tách tài sản riêng của người khác và trả các nghĩa vụ, di sản còn 556 triệu đồng. Kiên không lập di chúc. "
           "Chỉ có người vợ là Sương và con đã trưởng thành là Cường ở hàng thứ nhất. Sương còn được nhận di sản không?",
           (650, 651, 655), 556, {"Sương": 278, "Cường": 278},
           ("Di sản ròng là 556 triệu đồng, đã loại phần sở hữu của Sương.",
            "Khoản 2 Điều 655 BLDS 2015 giữ quyền thừa kế của Sương vì bản án ly hôn chưa có hiệu lực khi mở thừa kế. Sương cùng Cường thuộc hàng thứ nhất theo Điều 651 BLDS 2015.",
            "Không phát sinh phần bắt buộc do không có di chúc.",
            "Chia theo pháp luật theo Điều 650 BLDS 2015, mỗi người nhận một nửa di sản.")),
    _civil("vo-tai-hon-sau-mo-thua-ke",
           "Khi ông Viễn mất, ông và Mai vẫn là vợ chồng hợp pháp. Trong lúc chờ họp phân chia, Mai kết hôn với người khác. "
           "Viễn không để di chúc. Di sản ròng là 825 triệu đồng. Chỉ có Mai và cha ông là Dũng ở hàng thừa kế thứ nhất. "
           "Tính phần của hai người và nêu thời điểm xác định tư cách của Mai.",
           (650, 651, 655), 825, {"Mai": Fraction(825, 2), "Dũng": Fraction(825, 2)},
           ("Di sản ròng là 825 triệu đồng.",
            "Tư cách vợ được xác định khi Viễn chết. Khoản 3 Điều 655 BLDS 2015 bảo lưu quyền của Mai dù kết hôn sau đó. Hai người thuộc hàng thứ nhất theo Điều 651 BLDS 2015.",
            "Không có di chúc nên không cần bù phần bắt buộc.",
            "Áp dụng Điều 650 BLDS 2015, chia đều 825 triệu đồng cho hai người.")),
    _civil("hai-di-chuc-cung-mot-tai-san",
           "Năm 2021, bà Ánh lập di chúc hợp pháp cho Khoa toàn bộ khoản tiết kiệm X. Năm 2023 khi còn minh mẫn, "
           "bà lập di chúc hợp pháp sau cùng về đúng khoản X và cho Thư toàn bộ X. Bà chết năm 2024. X là toàn bộ di sản ròng 625 triệu đồng. "
           "Không có ai thuộc diện hưởng phần bắt buộc. Hãy phân xử yêu cầu của Khoa và Thư.",
           (643, 644, 659), 625, {"Khoa": 0, "Thư": 625},
           ("Di sản ròng 625 triệu đồng gồm đúng khoản X.",
            "Chưa có phần phải chuyển sang chia theo pháp luật vì toàn bộ X đã được định đoạt hợp pháp.",
            "Giả thiết loại trừ người hưởng phần bắt buộc tại Điều 644 BLDS 2015.",
            "Khoản 5 Điều 643 BLDS 2015 quy định bản sau cùng có hiệu lực đối với cùng tài sản. Theo Điều 659 BLDS 2015, giao X cho Thư theo ý chí sau cùng.")),
    _civil("phan-bo-sung-mau-thuan-phan-cu",
           "Di chúc hợp pháp của bà Sâm ghi trích 300 triệu đồng cho Hương, còn lại cho Vi. Văn bản bổ sung hợp pháp do bà lập sau đó "
           "ghi chỉ thay số tiền Hương nhận thành 260 triệu đồng, giữ các điều khác. Bà mất với di sản ròng 720 triệu đồng, không có ai "
           "thuộc diện hưởng phần bắt buộc. Hương và Vi nhận bao nhiêu?",
           (640, 644, 659), 720, {"Hương": 260, "Vi": 460},
           ("Di sản ròng là 720 triệu đồng.",
            "Toàn bộ di sản được định đoạt nên không có phần chia theo pháp luật.",
            "Giả thiết không có người được trích phần bắt buộc theo Điều 644 BLDS 2015.",
            "Khoản 2 Điều 640 BLDS 2015 cho phần bổ sung ưu tiên ở chỗ mâu thuẫn, phần còn lại của bản đầu tiếp tục áp dụng. Theo Điều 659 BLDS 2015, lấy 720 triệu đồng trừ phần của Hương để xác định phần còn lại.")),
    _civil("di-chuc-mieng-mac-nhien-huy",
           "Khi nguy kịch, ông Nghị đã lập di chúc miệng cho một người bạn, đáp ứng hình thức tại lúc lập. Ông sau đó bình phục, "
           "còn sống, minh mẫn liên tục trong tám tháng rồi mất đột ngột. Ông không lập di chúc nào khác. "
           "Di sản ròng 486 triệu đồng và chỉ có hai người con trưởng thành là Bảo và Vỹ ở hàng thứ nhất. Tính phần của ba người.",
           (629, 650, 651), 486, {"Bảo": 243, "Vỹ": 243, "Người bạn": 0},
           ("Di sản ròng là 486 triệu đồng.",
            "Bảo và Vỹ cùng hàng thứ nhất theo Điều 651 BLDS 2015, mỗi suất bằng 243 triệu đồng.",
            "Không cần bù phần bắt buộc vì di sản chia toàn bộ theo pháp luật.",
            "Khoản 2 Điều 629 BLDS 2015 làm di chúc miệng mặc nhiên bị hủy sau ba tháng khi người lập còn sống, minh mẫn và sáng suốt. Áp dụng Điều 650 BLDS 2015.")),
    _civil("do-nguoi-khac-gui-giu",
           "Cửa hàng của bà Tấn có sổ tiết kiệm riêng của bà trị giá 375 triệu đồng và một tượng đồng trị giá 115 triệu đồng. "
           "Tượng thuộc sở hữu người mua ký gửi, bà chỉ giữ hộ, giấy tờ đã xác nhận. Bà không có nợ và không lập di chúc. "
           "Con gái Tình là người duy nhất hàng thứ nhất. Xác định di sản và khoản được giao cho Tình.",
           (612, 650, 651), 375, {"Tình": 375},
           ("Theo Điều 612 BLDS 2015, chỉ tài sản của người chết và phần của họ trong tài sản chung mới là di sản. Tượng phải trả đúng chủ. Di sản ròng là 375 triệu đồng.",
            "Tình là người duy nhất ở hàng thứ nhất theo Điều 651 BLDS 2015.",
            "Không phát sinh phần bắt buộc vì không có di chúc.",
            "Áp dụng Điều 650 BLDS 2015. Tình nhận trọn phần di sản, giá trị tượng không tham gia phép chia.")),
    _civil("tai-san-chi-con-mot-phan",
           "Di chúc hợp pháp của bà Mơ cho Phúc toàn bộ cổ phần bà có ở Công ty A và cho Huệ khoản tiết kiệm trị giá 240 triệu đồng. "
           "Lúc mở thừa kế, một phần cổ phần đã được bán và tiền bán đã dùng hết, số cổ phần còn thuộc bà được định giá 180 triệu đồng. "
           "Không có tài sản khác, nợ hay người hưởng phần bắt buộc. Tính phần mỗi người.",
           (612, 643, 644, 659), 420, {"Phúc": 180, "Huệ": 240},
           ("Điều 612 BLDS 2015 chỉ tính tài sản còn thuộc bà. Di sản ròng là 180 triệu đồng cổ phần cùng 240 triệu đồng tiền gửi, tổng 420 triệu đồng.",
            "Không có phần chưa được định đoạt để chia theo pháp luật.",
            "Không có chủ thể đủ điều kiện phần bắt buộc theo Điều 644 BLDS 2015.",
            "Khoản 3 Điều 643 BLDS 2015 giữ hiệu lực di chúc với phần cổ phần vẫn còn. Theo Điều 659 BLDS 2015, giao cổ phần còn lại cho Phúc và tiền gửi cho Huệ.")),
    _civil("gia-tri-bien-dong-truoc-phan-chia",
           "Di chúc hợp lệ của ông Thuận chỉ chia theo tỷ lệ: Bình 15%, Kiều 35% và Vân 50% tổng khối di sản. "
           "Lúc ông mất, tài sản được định giá 560 triệu đồng. Tại lúc chia, toàn bộ tài sản còn lại trị giá 460 triệu đồng, "
           "không có nghĩa vụ và không có người hưởng phần bắt buộc. Tính theo giá trị nào và mỗi người được bao nhiêu?",
           (644, 659), 460, {"Bình": 69, "Kiều": 161, "Vân": 230},
           ("Di sản ròng tại thời điểm phân chia trị giá 460 triệu đồng.",
            "Toàn bộ di sản đã có tỷ lệ phân chia theo di chúc, không có phần phải chia theo pháp luật.",
            "Không phát sinh phần bắt buộc theo Điều 644 BLDS 2015.",
            "Khoản 3 Điều 659 BLDS 2015 dùng giá trị khối di sản đang còn tại thời điểm chia. Nhân 460 triệu đồng lần lượt với 15%, 35% và 50%.")),
    _civil("uu-tien-nguoi-lao-dong-va-thue",
           "Bà Loan để lại 90 triệu đồng, không có tài sản khác. Chi phí mai táng hợp lý 25 triệu đồng, tiền công lao động chưa trả "
           "40 triệu đồng, thuế chưa nộp 20 triệu đồng, nợ riêng với chủ nợ Hạnh 40 triệu đồng. Không có nghĩa vụ ở các bậc ưu tiên xen giữa. "
           "Con duy nhất là Hiếu không có nghĩa vụ riêng với ai. Bà không lập di chúc. Yêu cầu xác định số trả cho Hạnh và phần Hiếu được nhận.",
           (615, 650, 651, 658), 0, {"Hiếu": 0},
           ("Theo Điều 615 và Điều 658 BLDS 2015, trả lần lượt 25 triệu đồng chi phí mai táng, 40 triệu đồng tiền công rồi 20 triệu đồng thuế. Hạnh nhận 5 triệu đồng từ di sản. Di sản ròng còn 0 đồng.",
            "Hiếu là người thừa kế hàng thứ nhất theo Điều 651 BLDS 2015, nhưng không có số dư để chia.",
            "Không có phần bắt buộc để trích. Hiếu không tự trả 35 triệu đồng thiếu từ tài sản riêng nếu không có thỏa thuận hoặc nghĩa vụ riêng khác.",
            "Không có di chúc. Điều 650 BLDS 2015 áp dụng với phần còn lại, bằng 0 đồng.")),
    _civil("khoan-tho-cung-khi-thieu-tai-san",
           "Ông Nhân để lại 210 triệu đồng và di chúc hợp lệ yêu cầu dành riêng 50 triệu đồng để thờ cúng, phần kia chia cho con Hiền. "
           "Ông có món nợ duy nhất đã được xác nhận là 250 triệu đồng. Không có người cùng chịu nợ với ông. "
           "Hỏi có thực hiện khoản thờ cúng không và số tiền Hiền được chia?",
           (615, 644, 645, 658), 0, {"Hiền": 0},
           ("Trả 210 triệu đồng vào khoản nợ theo Điều 615 và thứ tự Điều 658 BLDS 2015. Di sản ròng bằng 0 đồng.",
            "Dù xét thừa kế theo pháp luật, không còn di sản để xác định suất có giá trị dương.",
            "Phần bắt buộc theo Điều 644 BLDS 2015 không tạo thêm tài sản để phân chia khi di sản ròng bằng 0.",
            "Khoản 2 Điều 645 BLDS 2015 cấm dành phần thờ cúng khi toàn bộ di sản không đủ trả nghĩa vụ. Không thể phân chia theo nội dung di chúc.")),
    _civil("chi-phi-bao-quan-theo-thu-tu",
           "Trong 360 triệu đồng tài sản riêng của người chết có 30 triệu đồng chi phí bảo quản di sản hợp lệ phải thanh toán cho người trông giữ. "
           "Còn có 18 triệu đồng cấp dưỡng còn thiếu và nợ cá nhân hợp pháp 90 triệu đồng, không có nghĩa vụ nào khác. "
           "Không có di chúc. Cha là Tạo và con gái là Lệ là hai người duy nhất ở hàng thứ nhất. Tính thứ tự thanh toán và số chia.",
           (615, 650, 651, 658), 222, {"Tạo": 111, "Lệ": 111},
           ("Theo Điều 615 và Điều 658 BLDS 2015, thanh toán cấp dưỡng 18 triệu đồng, chi phí bảo quản 30 triệu đồng rồi nợ 90 triệu đồng. Di sản ròng là 222 triệu đồng.",
            "Cha và con cùng hàng thứ nhất theo Điều 651 BLDS 2015. Suất của mỗi người bằng một nửa.",
            "Không phát sinh phần bắt buộc khi chia toàn bộ theo pháp luật.",
            "Không để di chúc. Áp dụng Điều 650 BLDS 2015 để chia 222 triệu đồng.")),
    _civil("nguoi-huong-di-chuc-lam-chung-duy-nhat",
           "Ông Duy không tự viết được. Một người khác viết di chúc thay, cho toàn bộ tiền dành dụm của ông cho Hà. "
           "Duy điểm chỉ trước duy nhất Hà, Hà cũng là người duy nhất ký với tư cách người làm chứng. Di chúc không công chứng hay chứng thực. "
           "Ông chết có 700 triệu đồng ròng, không có bản khác. Chỉ hai con trưởng thành Liên và Tùng thuộc hàng thứ nhất. Tính phần mỗi người.",
           (630, 632, 634, 650, 651), 700, {"Liên": 350, "Tùng": 350, "Hà": 0},
           ("Di sản ròng là 700 triệu đồng.",
            "Hai con cùng hàng thứ nhất có suất bằng nhau theo Điều 651 BLDS 2015.",
            "Không cần bù phần bắt buộc khi di sản được chia toàn bộ theo pháp luật.",
            "Theo Điều 632 BLDS 2015, người hưởng theo di chúc không được làm chứng. Điều 634 BLDS 2015 yêu cầu ít nhất hai người làm chứng khi nhờ người khác viết. Di chúc không hợp pháp về hình thức theo Điều 630 BLDS 2015. Áp dụng Điều 650 BLDS 2015.")),
    _civil("tu-choi-de-ne-nghia-vu-ca-nhan",
           "Hai con Ngân và Lâm là những người duy nhất hàng thứ nhất của bà Lộc. Bà mất không di chúc, còn 632 triệu đồng ròng. "
           "Lâm gửi văn bản từ chối trước khi chia. Tòa đã xác định việc từ chối nhằm trốn nghĩa vụ tài sản của chính Lâm. "
           "Yêu cầu chỉ tính phần thừa kế của Ngân và Lâm, chưa xét cách thi hành khoản nợ cá nhân.",
           (620, 650, 651), 632, {"Ngân": 316, "Lâm": 316},
           ("Di sản ròng của bà Lộc là 632 triệu đồng.",
            "Khoản 1 Điều 620 BLDS 2015 không cho từ chối nhằm trốn nghĩa vụ tài sản. Lâm vẫn được tính cùng Ngân ở hàng thứ nhất theo Điều 651 BLDS 2015.",
            "Không cần bù phần bắt buộc do đây là thừa kế theo pháp luật.",
            "Không có di chúc. Theo Điều 650 BLDS 2015, chia đều hai suất. Nghĩa vụ riêng của Lâm không làm giảm di sản của bà Lộc.")),
    _civil("biet-hanh-vi-van-cho-huong",
           "Đức từng vi phạm nghiêm trọng nghĩa vụ nuôi dưỡng mẹ, sự việc đã được xác định. Mẹ Đức biết rõ và vẫn nêu đích danh Đức "
           "trong di chúc hợp pháp, để Đức 125 triệu đồng và con gái San phần còn lại. Di sản ròng 560 triệu đồng. "
           "Cả hai con đều trưởng thành, có khả năng lao động. Không còn cha, mẹ hay chồng của người chết. Tính số mỗi người nhận.",
           (621, 644, 659), 560, {"Đức": 125, "San": 435},
           ("Di sản ròng là 560 triệu đồng.",
            "Toàn bộ di sản có người nhận theo di chúc, không có phần phải chia theo pháp luật.",
            "Không có người thuộc diện phần bắt buộc theo Điều 644 BLDS 2015.",
            "Áp dụng ngoại lệ tại khoản 2 Điều 621 BLDS 2015 vì người mẹ đã biết hành vi mà vẫn cho Đức hưởng theo di chúc. Điều 659 BLDS 2015 giữ cách chia đã ghi.")),
    _civil("ban-gia-mao-khong-gan-ban-goc",
           "Ông Bách để lại 525 triệu đồng ròng. Bản di chúc thật được xác minh hợp pháp, để toàn bộ cho Tường. Kiên giả mạo "
           "một bản khác để tự hưởng di sản. Ông Bách không biết hành vi giả mạo và không để lại phần nào cho Kiên trong bản thật. "
           "Không có người đủ điều kiện hưởng phần bắt buộc. Tính phần của Tường và Kiên.",
           (621, 630, 644, 659), 525, {"Tường": 525, "Kiên": 0},
           ("Di sản ròng là 525 triệu đồng.",
            "Bản thật định đoạt toàn bộ di sản, không phải chia một phần theo pháp luật.",
            "Giả thiết loại trừ khoản bắt buộc theo Điều 644 BLDS 2015. Kiên giả mạo bản di chúc để hưởng, thuộc trường hợp khoản 1 Điều 621 BLDS 2015 và không có ngoại lệ khoản 2.",
            "Dựa vào di chúc thật đáp ứng Điều 630 BLDS 2015, giao tiền theo Điều 659 BLDS 2015. Bản giả không thể thay thế ý chí thật.")),
    _civil("con-nho-bi-bo-qua-toan-bo",
           "Bà Lương để lại 369 triệu đồng ròng. Di chúc hợp lệ cho con 24 tuổi tên Nhân toàn bộ tiền. Em của Nhân là Bi tròn 9 tuổi "
           "không được nêu trong di chúc, không từ chối và không bị mất quyền hưởng. Hai con là những người duy nhất ở hàng thứ nhất. "
           "Hãy xác định phần Bi được bảo vệ và phần Nhân còn nhận.",
           (644, 651, 659), 369, {"Bi": 123, "Nhân": 246},
           ("Di sản ròng là 369 triệu đồng.",
            "Theo Điều 651 BLDS 2015, suất theo pháp luật giả định là 369 triệu đồng chia hai, bằng 184,5 triệu đồng.",
            "Bi là con chưa thành niên. Điều 644 BLDS 2015 bảo vệ 2/3 suất, bằng 123 triệu đồng.",
            "Áp dụng Điều 659 BLDS 2015 với số dư sau bảo đảm quyền của Bi. Phần dùng để chia theo di chúc bằng 369 triệu đồng trừ 123 triệu đồng.")),
    _civil("mot-nguoi-da-du-suat-bat-buoc",
           "Di sản ròng của ông Chung là 900 triệu đồng, hàng thứ nhất chỉ có vợ Hồng, con nhỏ Di và con trưởng thành Lý có khả năng lao động. "
           "Di chúc hợp lệ cho Di 240 triệu và bạn ông là Lợi phần còn lại. Hồng bị bỏ qua. Mọi người còn sống, không từ chối nhận và có quyền hưởng. "
           "Hãy kiểm tra từng người có thể yêu cầu phần bắt buộc trước khi kết toán.",
           (644, 651, 659), 900, {"Hồng": 200, "Di": 240, "Lý": 0, "Lợi": 460},
           ("Di sản ròng là 900 triệu đồng.",
            "Ba người ở hàng thứ nhất theo Điều 651 BLDS 2015, nên suất giả định bằng 300 triệu đồng.",
            "Theo Điều 644 BLDS 2015, phần bắt buộc là 200 triệu đồng. Bù đúng 200 triệu đồng cho Hồng, Di đã được 240 triệu đồng nên không bù. Lý không thuộc diện bảo vệ.",
            "Theo Điều 659 BLDS 2015, giữ phần Di được hưởng và trừ phần bổ sung cho Hồng từ phần Lợi. Phần còn lại của Lợi là 460 triệu đồng."),
           validation=True),
    _civil("mot-hien-vat-khong-the-chia-deu",
           "Ông Lâm không có di chúc và chỉ có một tác phẩm nghệ thuật do ông sở hữu riêng, không có nợ. Hai con Mỹ và Sơn là "
           "những người duy nhất thuộc hàng thứ nhất. Không thể chia hiện vật, không thỏa thuận được ai nhận và định giá bao nhiêu. "
           "Tài sản được bán đúng thủ tục và thu ròng 582 triệu đồng. Sau khi bán, Mỹ nhận bao nhiêu?",
           (650, 651, 660), 582, {"Mỹ": 291, "Sơn": 291},
           ("Di sản ròng để chia sau bán là 582 triệu đồng.",
            "Mỹ và Sơn cùng hàng thứ nhất và hưởng phần bằng nhau theo Điều 651 BLDS 2015.",
            "Không phát sinh phần bắt buộc vì không có di chúc.",
            "Áp dụng Điều 650 BLDS 2015. Khoản 2 Điều 660 BLDS 2015 cho bán hiện vật để chia khi không chia đều và không thỏa thuận được."),
           validation=True),
    _civil("mo-thua-ke-hai-thoi-diem",
           "Thu mất trước, để lại 490 triệu đồng ròng, chồng là Phong và con gái Quỳnh là hai người duy nhất ở hàng thứ nhất. "
           "Quỳnh sống sau khi Thu mất nhưng mất hai tháng sau, trước lúc nhận tiền. Quỳnh có 85 triệu đồng tài sản riêng khác, không nợ. "
           "Chồng Quỳnh là Tâm và con là Bông, cùng cha Quỳnh là Phong, là ba người duy nhất thuộc hàng thứ nhất của Quỳnh. "
           "Không ai để lại di chúc. Tính phần cuối cùng mỗi người đang sống nhận từ hai khối di sản.",
           (611, 614, 650, 651), 575, {"Phong": 355, "Tâm": 110, "Bông": 110},
           ("Mở thừa kế tại mỗi thời điểm chết theo Điều 611 BLDS 2015. Di sản ròng của Thu là 490 triệu đồng, di sản của Quỳnh gồm 85 triệu đồng riêng và 245 triệu đồng đã hưởng từ Thu.",
            "Theo Điều 614, 650 và 651 BLDS 2015, quyền với 245 triệu đồng phát sinh khi mở thừa kế của Thu. Lần thứ hai chia 330 triệu đồng thành ba suất, mỗi suất 110 triệu đồng.",
            "Không phát sinh phần bắt buộc vì cả hai lần đều chia theo pháp luật.",
            "Không có di chúc ở hai lần mở thừa kế. Phong cộng 245 triệu đồng lần đầu và 110 triệu đồng lần sau. Không cộng lại khoản đã chuyển từ Thu vào di sản của Quỳnh khi kiểm tổng."),
           validation=True),
    _civil("to-chuc-giai-the-truoc-mo-thua-ke",
           "Bà Nhã để 250 triệu đồng cho Quỹ A và 350 triệu đồng cho Quỹ B trong di chúc hợp lệ. A đã giải thể hợp pháp trước ngày bà chết, "
           "B còn tồn tại. Hai con trưởng thành có khả năng lao động là Mạnh và Trà, không còn người khác ở hàng thứ nhất. "
           "Không có nợ, tài sản còn đủ 600 triệu đồng. Tính cách chia phần của A và phần còn hiệu lực.",
           (613, 643, 644, 650, 651), 600, {"Quỹ A": 0, "Quỹ B": 350, "Mạnh": 125, "Trà": 125},
           ("Di sản ròng là 600 triệu đồng.",
            "Theo Điều 613 và điểm b khoản 2 Điều 643 BLDS 2015, tổ chức được chỉ định phải còn tồn tại lúc mở thừa kế. Phần 250 triệu đồng của A chia theo Điều 650 và 651 BLDS 2015, hai người cùng hàng nhận đều.",
            "Không có ai thuộc diện phần bắt buộc theo Điều 644 BLDS 2015.",
            "Phần di chúc của B vẫn có hiệu lực vì điều khoản của A có thể tách. Không chia lại 350 triệu đồng của B."),
           validation=True),
]


OFFENSE_CLASSES = {
    "less_serious": "ít nghiêm trọng",
    "serious": "nghiêm trọng",
    "very_serious": "rất nghiêm trọng",
    "particularly_serious": "đặc biệt nghiêm trọng",
}
ARTICLE_12_LIST = {
    123, 134, 141, 142, 143, 144, 150, 151, 168, 169, 170, 171, 173, 178,
    248, 249, 250, 251, 252, 265, 266, 286, 287, 289, 290, 299, 303, 304,
}


def _offense_class(maximum):
    if maximum in {"life", "death"} or maximum > 15:
        return "particularly_serious"
    if maximum > 7:
        return "very_serious"
    if maximum > 3:
        return "serious"
    return "less_serious"


def _age(key, question, person, born, event, article, clause, maximum, discussion, *,
         sanction=None, validation=False):
    born, event = date.fromisoformat(born), date.fromisoformat(event)
    age = event.year - born.year - ((event.month, event.day) < (born.month, born.day))
    if born >= event or age > 110:
        raise ValueError(f"Invalid age in {key}")
    offense_class = _offense_class(maximum)
    listed = article in ARTICLE_12_LIST
    serious_enough = offense_class in {"very_serious", "particularly_serious"}
    liable = age >= 16 or (age >= 14 and listed and serious_enough)
    if age < 14:
        basis = f"Theo Điều 12 BLHS 2015, {person} chưa đủ 14 tuổi nên không chịu trách nhiệm hình sự trong tình huống này."
    elif age >= 16:
        basis = (
            f"Khoản 1 Điều 12 BLHS 2015 áp dụng từ đủ 16 tuổi. {person} có thể chịu trách nhiệm hình sự "
            "khi các điều kiện khác được thỏa mãn và điều luật không có quy định khác."
        )
    elif not listed:
        basis = (
            f"Khoản 2 Điều 12 BLHS 2015 không liệt kê Điều {article}. "
            f"{person} không chịu trách nhiệm hình sự theo giả định của đề."
        )
    elif not serious_enough:
        basis = (
            f"Điều {article} có trong khoản 2 Điều 12 BLHS 2015 nhưng khung đã xác định chưa đạt mức độ được yêu cầu. "
            f"{person} không chịu trách nhiệm hình sự theo giả định của đề."
        )
    else:
        basis = (
            f"Điều {article} có trong danh sách khoản 2 Điều 12 BLHS 2015 và khung đã xác định đạt mức độ được yêu cầu. "
            f"{person} có thể chịu trách nhiệm hình sự nếu các điều kiện khác được thỏa mãn."
        )
    max_phrase = sanction or {"life": "tù chung thân", "death": "tử hình"}.get(maximum, f"{maximum} năm tù")
    part = (
        f"Khoản {clause} Điều {article} BLHS 2015 có mức cao nhất là {max_phrase}. "
        f"Đối chiếu Điều 9 BLHS 2015, đây là tội {OFFENSE_CLASSES[offense_class]}."
    )
    return _case(
        key, "CRIMINAL_AGE", question,
        (f"{person} đủ {age} tuổi tròn tại thời điểm hành vi ngày {event:%d/%m/%Y}.", part, basis, discussion),
        ("BLHS2015:9", "BLHS2015:12", f"BLHS2015:{article}"),
        {"action": "answer", "numeric": [{"label": person, "unit": "YEARS", "value": str(age)}],
         "age_verdict": "liable" if liable else "not_liable", "offense_class": offense_class},
        as_of=event.isoformat(), validation=validation,
    )


def _age_clarify(key, question, article, parts, *, as_of=AS_OF, validation=False):
    return _case(
        key, "CRIMINAL_AGE", question, parts,
        ("BLHS2015:9", "BLHS2015:12", f"BLHS2015:{article}"),
        {"action": "clarify", "numeric": [], "numeric_required": False},
        as_of=as_of, validation=validation,
    )


AGE = [
    _age("hai-nguoi-chet-vo-y",
         "Nhi sinh 18/02/2009. Đề cho rằng hành vi thực hiện 15/03/2024 đã thỏa khoản 2 Điều 128 BLHS. "
         "Nhóm thảo luận nghĩ chỉ cần thuộc loại rất nghiêm trọng là truy cứu được người chưa đủ 16 tuổi. Hãy kiểm tra nhận định trên dữ kiện đề.",
         "Nhi", "2009-02-18", "2024-03-15", 128, 2, 10,
         "Phân loại theo khung và sự hiện diện trong danh sách là hai điều kiện đồng thời ở nhóm tuổi này."),
    _age("nghe-nghiep-da-qua-sinh-nhat",
         "Vỹ sinh 12/01/2008, được đề giả định đã thỏa các dấu hiệu khoản 2 Điều 129 BLHS vào ngày 20/02/2024. "
         "Một bạn cho rằng vì Điều 129 thiếu trong danh sách khoản 2 Điều 12 nên Vỹ luôn được miễn theo tuổi. Phân tích.",
         "Vỹ", "2008-01-12", "2024-02-20", 129, 2, 12,
         "Danh sách khoản 2 Điều 12 không được kéo sang nhóm từ đủ 16 tuổi."),
    _age("muc-ba-nam",
         "Trách sinh ngày 21/11/2008. Một đề thi ấn định hành vi tháng 12, ngày 08/12/2024, thuộc khoản 1 Điều 133 BLHS. "
         "Hãy xác định loại tội, coi mức đúng 3 năm là một mốc phải giải thích, và nêu kết luận về tuổi.",
         "Trách", "2008-11-21", "2024-12-08", 133, 1, 3,
         "Mức cao nhất đúng 3 năm vẫn nằm trong mốc đến 3 năm của Điều 9 BLHS 2015."),
    _age("vo-y-thuong-tich-hai-nguoi",
         "Hồ sơ tình huống ghi hành vi của Mạnh thuộc khoản 3 Điều 138 BLHS. Mạnh sinh ngày 28/07/2009, "
         "thời điểm hành vi là 01/06/2024. Chỉ xét điều kiện tuổi và phân loại theo khung mà hồ sơ giả định.",
         "Mạnh", "2009-07-28", "2024-06-01", 138, 3, 3,
         "Không dùng số người bị hại để thay cho mức cao nhất chính thức của khung."),
    _age("bat-coc-khung-hai",
         "Liên sinh 19/03/2010. Trong bản án giả định, hành vi ngày 12/12/2024 được định sẵn theo khoản 2 Điều 169 BLHS. "
         "Vì Liên còn đi học, một người kết luận chắc chắn chưa thể chịu TNHS. Hãy kiểm bằng năm sinh và khung đã cho.",
         "Liên", "2010-03-19", "2024-12-12", 169, 2, 12,
         "Việc còn là học sinh không thay thế cách tính tuổi theo ngày sinh và ngày thực hiện hành vi."),
    _age("khung-co-chung-than",
         "Sử sinh 03/04/2009. Đề bài có hành vi ngày 17/10/2024, xác định khoản 4 Điều 169 BLHS và bỏ qua tranh luận về định tội. "
         "Hãy giải thích ảnh hưởng của mức tù chung thân trong khung đến phân loại và kết luận về tuổi của Sử.",
         "Sử", "2009-04-03", "2024-10-17", 169, 4, "life",
         "Mức chung thân trong khung để phân loại tội không đồng nghĩa áp dụng hình phạt chung thân cho người chưa thành niên."),
    _age("cuong-doat-khung-co-ban",
         "Trước ngày sinh nhật 16 khoảng hai tuần, Nghĩa có hành vi được đề xác định thuộc khoản 1 Điều 170 BLHS. "
         "Nghĩa sinh 28/10/2008, thực hiện hành vi 14/10/2024. Chỉ xét điều kiện tuổi, đối chiếu cả loại tội và việc điều luật có trong danh sách.",
         "Nghĩa", "2008-10-28", "2024-10-14", 170, 1, 5,
         "Cùng một điều luật có nhiều khoản nên cần dùng đúng khoản đề nêu."),
    _age("duoi-muoi-bon-du-qua-sau-thang",
         "Lễ sinh 16/06/2011. Đề giả thiết có hành vi ngày 30/12/2024 mà nếu bỏ qua điều kiện tuổi sẽ thuộc khoản 4 Điều 170 BLHS. "
         "Tính tuổi tròn của Lễ và đánh giá ảnh hưởng của khung rất cao trong bài.",
         "Lễ", "2011-06-16", "2024-12-30", 170, 4, 20,
         "Khoản 2 Điều 12 BLHS 2015 bắt đầu từ đủ 14 tuổi, kể cả khi khung được nêu có mức 20 năm."),
    _age("lam-dung-tin-nhiem-ngoai-danh-muc",
         "Lý nhận hồ sơ bài tập ghi ngày sinh 08/08/2009, ngày hành vi của chính Lý là 18/09/2024, "
         "khoản áp dụng giả định là khoản 3 Điều 175 BLHS. Hai bạn đang phân vân liệu mọi tội chiếm đoạt có cùng quy tắc tuổi hay không. Hãy giải trường hợp Lý.",
         "Lý", "2009-08-08", "2024-09-18", 175, 3, 12,
         "Tên nhóm tội chiếm đoạt không thay thế việc đối chiếu số điều cụ thể trong danh sách."),
    _age("huy-hoai-va-khung-dung-bay-nam",
         "An sinh 02/06/2009, được tình huống ngày 07/09/2024 gán khoản 2 Điều 178 BLHS. "
         "Lời giải nháp xếp khung có mức cao nhất đúng 7 năm vào nhóm từ trên 7 năm. Hãy sửa lời giải và kết luận về điều kiện tuổi.",
         "An", "2009-06-02", "2024-09-07", 178, 2, 7,
         "Mức đúng 7 năm thuộc đoạn trên 3 đến 7 năm, theo điểm b khoản 1 Điều 9 BLHS 2015."),
    _age("huy-hoai-khung-muoi-nam",
         "Thảo sinh 05/12/2010, được đề yêu cầu chấm theo khoản 3 Điều 178 BLHS đối với hành vi ngày 06/12/2024. "
         "Trong bài tập này chỉ cần chỉ ra tuổi, loại tội và việc đã vượt ngưỡng tuổi pháp luật quy định hay chưa.",
         "Thảo", "2010-12-05", "2024-12-06", 178, 3, 10,
         "Khung áp dụng đã được cố định trong đề, nên không cần suy đoán thêm tình tiết định khung."),
    _age("hai-moc-tuoi-va-gioi-han-khung",
         "Triều sinh 13/07/2009. Bài học cho tình huống ngày 14/09/2024 được giả định đủ dấu hiệu khoản 4 Điều 178 BLHS. "
         "Tách riêng kết luận về loại tội và kết luận về khả năng chịu TNHS của Triều. Không lượng hình.",
         "Triều", "2009-07-13", "2024-09-14", 178, 4, 20,
         "Điều kiện tuổi chỉ là một phần của TNHS. Bài tập chưa yêu cầu xác định hình phạt cụ thể."),
    _age("ngay-le-nhieu-nam-sau-ngay-sinh",
         "Phiếu chấm ghi Nguyên sinh 01/01/2010 và thời điểm cần xét là 01/12/2024. Đề nêu duy nhất mã pháp lý khoản 3 Điều 286 BLHS "
         "và yêu cầu học viên không phân tích lại hành vi. Hãy trình bày điều kiện về tuổi và phân loại pháp lý.",
         "Nguyên", "2010-01-01", "2024-12-01", 286, 3, 12,
         "Không cần mô tả phương thức thực hiện để trả lời câu hỏi về tuổi."),
    _age("khung-ba-co-phat-bo-sung",
         "Bình sinh 07/10/2010. Tình huống ngày 09/10/2024 đã được xác định theo khoản 3 Điều 287 BLHS. "
         "Giảng viên yêu cầu quyết định riêng về tuổi. Khi phân loại, có dùng thời hạn cấm hành nghề của khoản khác để kéo dài khung cần xét không?",
         "Bình", "2010-10-07", "2024-10-09", 287, 3, 12,
         "Phân loại theo mức cao nhất của khung chính đang được xét. Thời hạn cấm hành nghề bổ sung không cộng vào khung tù."),
    _age("giai-thich-dung-khoan-hai",
         "Vân sinh 27/04/2010 và bài tập quy ngày thực hiện 31/05/2024. Bảng câu hỏi ghi khoản 2 Điều 289 BLHS cho tình huống này. "
         "Một bạn lấy khung của khoản 3 vì thấy điều luật có tên chung. Nêu cách tính đúng và kết luận về tuổi Vân.",
         "Vân", "2010-04-27", "2024-05-31", 289, 2, 7,
         "Mức cao nhất của một khoản khác trong cùng điều không thay đổi phân loại khoản 2."),
    _age("muc-do-dung-muoi-lam-nam",
         "Đề kiểm tra cho Cảnh sinh 03/11/2009 và lấy mốc thực hiện 03/09/2024. Khoản 3 Điều 290 BLHS đã được cố định, "
         "các yếu tố khác giả định đã đủ. Mức cao nhất đúng 15 năm thuộc nhóm nào và Cảnh có đạt điều kiện tuổi của nhóm đó?",
         "Cảnh", "2009-11-03", "2024-09-03", 290, 3, 15,
         "Mức đúng 15 năm thuộc khoảng trên 7 đến 15 năm, theo điểm c khoản 1 Điều 9 BLHS 2015."),
    _age("chong-nguoi-thi-hanh-cong-vu",
         "Thức sinh 16/05/2008. Hồ sơ lớp lấy ngày 01/06/2024 và giả định đủ các dấu hiệu khoản 1 Điều 330 BLHS. "
         "Em hãy giải vì sao việc Điều 330 không nằm trong danh sách dành cho nhóm dưới 16 tuổi không đủ để kết luận về Thức.",
         "Thức", "2008-05-16", "2024-06-01", 330, 1, 3,
         "Đối chiếu tuổi tròn trước khi lựa chọn giữa hai khoản của Điều 12 BLHS 2015."),
    _age("khung-co-ba-hinh-phat-chinh",
         "Giang sinh 18/07/2007 và được đề xác định có hành vi ngày 28/08/2024 thuộc khoản 1 Điều 341 BLHS. "
         "Khung có cả phạt tiền, cải tạo không giam giữ và phạt tù. Tính tuổi và phân loại, tránh cộng ba hình phạt thay thế vào nhau.",
         "Giang", "2007-07-18", "2024-08-28", 341, 1, 2,
         "Một khung có hình phạt thay thế không yêu cầu cộng chúng. Cải tạo không giam giữ hoặc phạt tù đến 3 năm thuộc nhóm ít nghiêm trọng."),
    _age("hai-cach-hieu-ngay-thuc-hien",
         "Thầy cho Kiệt sinh 04/05/2010, hành vi xảy ra đúng 04/05/2024, khoản 1 Điều 303 BLHS được giả định đã thỏa. "
         "Bạn học loại Kiệt vì sinh nhật mới diễn ra trong ngày đó. Dùng ngày, tháng, năm của đề để xác định tuổi, loại tội và điều kiện tuổi.",
         "Kiệt", "2010-05-04", "2024-05-04", 303, 1, 12,
         "Trong bài tập lấy mốc ngày đã cho, người thực hiện đủ 14 tuổi vào chính ngày sinh nhật lần thứ 14."),
    _age_clarify("thieu-ngay-thuc-hien-trong-thang-sinh",
         "Trang sinh 27/09/2010. Đề ghi hành vi diễn ra tháng 09/2024, giả định các tình tiết khớp khoản 3 Điều 304 BLHS. "
         "Người chấm muốn kết luận tuổi dứt khoát. Em cần bổ sung dữ kiện nào và vì sao?",
         304,
         ("Cần biết ngày thực hiện trong tháng 09/2024 để xác định Trang đã đến sinh nhật 14 tuổi hay chưa.",
          "Khoản 3 Điều 304 BLHS 2015 có mức cao nhất 15 năm tù nên thuộc tội rất nghiêm trọng theo Điều 9 BLHS 2015.",
          "Điều 304 nằm trong danh sách khoản 2 Điều 12 BLHS 2015. Trước 27/09, Trang mới đủ 13 tuổi. Từ 27/09, Trang đủ 14 tuổi và đủ điều kiện tuổi theo giả định. Chưa được kết luận vô điều kiện."), as_of="2024-09-30"),
    _age("moc-tuoi-khac-tuoi-tai-phien-toa",
         "Hồ sơ học tập xác định hành vi của Đào thuộc khoản 2 Điều 287 BLHS. Đào sinh 23/11/2008, làm hành vi ngày 01/12/2024, "
         "phiên xử giả định diễn ra hai năm sau. Kết luận về tuổi tại thời điểm cần xét và phân loại khoản này.",
         "Đào", "2008-11-23", "2024-12-01", 287, 2, 7,
         "Tuổi tại phiên xử không thay đổi tuổi khi thực hiện hành vi. Khoản 1 Điều 12 áp dụng vì tại thời điểm hành vi Đào đã qua sinh nhật 16 tuổi.",
         validation=True),
    _age("truoc-sinh-nhat-va-khung-chung-than",
         "Người học đang làm bài chỉ nêu ngày sinh của Khương là 03/01/2011 và ngày thực hiện là 02/01/2025. "
         "Bài cho áp dụng khung khoản 2 Điều 303 BLHS. Có thể lấy tuổi sắp đủ hoặc mức tối đa là tù chung thân để thay đổi kết luận về tuổi không?",
         "Khương", "2011-01-03", "2025-01-02", 303, 2, "life",
         "Khương chưa đến ngày sinh nhật lần thứ 14. Mức cao nhất của khung không cho phép làm tròn tuổi.",
         validation=True),
    _age("cai-tao-khong-giam-giu-khong-co-khung-tu",
         "Hà sinh 16/01/2006 và thực hiện hành vi vào ngày 01/02/2024. Đề khẳng định đủ các dấu hiệu của khoản 1 Điều 180 BLHS. "
         "Người làm bài lúng túng vì khoản này chỉ có cảnh cáo hoặc cải tạo không giam giữ. Hãy phân loại và kết luận điều kiện tuổi của Hà.",
         "Hà", "2006-01-16", "2024-02-01", 180, 1, 2,
         "Điểm a khoản 1 Điều 9 BLHS 2015 phân loại khung có hình phạt cải tạo không giam giữ vào tội ít nghiêm trọng. "
         "Đủ điều kiện tuổi không dựa vào việc khoản có hình phạt tù hay không.",
         sanction="cải tạo không giam giữ đến 2 năm", validation=True),
    _age_clarify("tre-trong-khoang-hai-nam",
         "Bài ghi Phú sinh năm 2008, thực hiện hành vi ngày 03/02/2024, nhưng mất phần ngày và tháng trong phiếu thông tin. "
         "Đề giả định các dấu hiệu tương ứng khoản 1 Điều 170 BLHS đã được chứng minh. Có thể chốt điều kiện tuổi từ năm sinh hay cần hỏi gì?",
         170,
         ("Cần ngày, tháng sinh để so với 03/02/2024. Sinh từ 01/01 đến 03/02/2008 thì đã đủ 16 tuổi. Sinh sau 03/02/2008 thì vẫn 15 tuổi.",
          "Khoản 1 Điều 170 BLHS 2015 có mức cao nhất 5 năm tù, thuộc tội nghiêm trọng theo Điều 9 BLHS 2015.",
          "Điều 170 có trong danh sách khoản 2 Điều 12 BLHS 2015 nhưng mức độ này chưa đáp ứng khoản 2 nếu Phú 15 tuổi. Nếu Phú đã đủ 16 tuổi thì khoản 1 Điều 12 BLHS 2015 áp dụng. Cần làm rõ sinh nhật trước khi kết luận một nhánh."),
         as_of="2024-02-03", validation=True),
]

CASE_ROWS = CIVIL + AGE
