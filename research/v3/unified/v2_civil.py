"""Additional synthetic CIVIL_INHERIT families for VietLawAssist V2.

Amounts in the declarations are in millions of đồng. The case contract,
reference answers and deterministic oracle use exact fractions of a đồng.
"""

from fractions import Fraction

from .pilot_civil import MILLION, _money


def _case(key, question, articles, estate, shares, steps, *, day="2025-10-15", validation=False):
    estate_vnd = Fraction(estate) * MILLION
    amounts = {name: Fraction(share) * MILLION for name, share in shares.items()}
    if estate_vnd != sum(amounts.values()) or any(amount < 0 for amount in amounts.values()):
        raise ValueError(f"Invalid allocation in {key}")
    sections = (
        "Di sản ròng", "Suất theo pháp luật", "Phần bắt buộc", "Phân chia theo di chúc",
    )
    parts = [f"{i}. {title}. {text}" for i, (title, text) in enumerate(zip(sections, steps, strict=True), 1)]
    summary = "Kết quả phân bổ. " + ", ".join(
        f"{name} {_money(amount)}" for name, amount in amounts.items()
    ) + "."
    table = [
        "5. Bảng tổng kết",
        "| Người hoặc khoản phân bổ | Kết quả |",
        "| --- | --- |",
        *(f"| {name} | {_money(amount)} |" for name, amount in amounts.items()),
    ]
    opening = f"Ngày mở thừa kế là {day[8:]}/{day[5:7]}/{day[:4]}."
    return {
        "id": f"v2-{key}",
        "mode": "CIVIL_INHERIT",
        "split": "validation" if validation else "train",
        "question": f"{question} {opening}",
        "gold": "\n\n".join([*parts, "\n".join(table)]),
        "required_sources": [f"BLDS2015:{article}" for article in articles],
        "rubric": [*steps, summary],
        "oracle": {
            "action": "answer",
            "estate_total": str(estate_vnd),
            "numeric": [{"label": name, "value": str(amount), "unit": "VND"} for name, amount in amounts.items()],
        },
        "as_of": day,
        "synthetic": True,
        "verification_status": "pending_two_tier",
    }


CASE_ROWS = [
    _case(
        "di-chuc-mieng-xac-nhan-qua-han",
        "Khi cấp cứu, ông Bảng không thể viết và dặn để toàn bộ sổ gửi cho hội cựu học sinh. "
        "Hai người làm chứng đủ tư cách lập biên bản ngay và cùng ký. Chữ ký được cơ quan có thẩm quyền "
        "xác nhận ở ngày làm việc thứ bảy kể từ lúc dặn. Ông qua đời ngay trong đêm lập biên bản. "
        "Sổ gửi 420 triệu đồng là di sản ròng. Tước là người con duy nhất ở hàng thứ nhất. Ai nhận khoản tiền?",
        (629, 630, 650, 651), 420, {"Tước": 420, "Hội cựu học sinh": 0},
        ("Tài sản để chia sau khi đã trừ các nghĩa vụ là 420 triệu đồng.",
         "Áp dụng Điều 650 và Điều 651 BLDS 2015 nếu lời dặn không hợp pháp. Suất duy nhất bằng toàn bộ di sản.",
         "Khi chia toàn bộ theo pháp luật, không có khoản trích bổ sung.",
         "Điều 629 BLDS 2015 cho phép lập di chúc miệng trong hoàn cảnh đề cho. Tuy nhiên "
         "khoản 5 Điều 630 BLDS 2015 đòi xác nhận trong 05 ngày làm việc. Xác nhận ở ngày làm việc "
         "thứ bảy quá hạn, dù biên bản đã được lập ngay."),
    ),
    _case(
        "nguoi-muoi-bay-tuoi-thieu-y-kien-dong-y",
        "Vĩnh Lộc 17 tuổi tự viết và ký giấy dành tiền riêng cho một bạn học. Lộc hỏi nhưng cả cha lẫn mẹ "
        "đều không đồng ý việc lập di chúc và Lộc không có người giám hộ. Khi Lộc mất, tiền ròng còn 174 triệu. "
        "Hai người duy nhất thuộc hàng thứ nhất là cha Quang và mẹ Vân. Giấy đó làm thay đổi cách chia ra sao?",
        (625, 630, 650, 651), 174, {"Quang": 87, "Vân": 87, "Bạn học": 0},
        ("Toàn bộ di sản ròng là 174 triệu đồng.",
         "Cha và mẹ ở cùng hàng theo Điều 651 BLDS 2015, mỗi suất bằng một nửa.",
         "Toàn bộ khoản tiền được chia theo pháp luật, không có phần bắt buộc cần bù.",
         "Điều 625 và khoản 2 Điều 630 BLDS 2015 đòi văn bản và sự đồng ý về việc lập di chúc. "
         "Chữ ký của người lập không khắc phục được việc thiếu sự đồng ý. Áp dụng Điều 650 BLDS 2015."),
    ),
    _case(
        "khong-biet-chu-thieu-chung-thuc",
        "Bà Son không biết chữ, nhờ một người làm chứng lập di chúc bằng văn bản cho người hàng xóm. "
        "Bà điểm chỉ và có hai chữ ký làm chứng hợp lệ. Văn bản được cất trong két tới lúc bà mất, "
        "chưa từng công chứng hoặc chứng thực. Bà không có di chúc khác. Tiết kiệm ròng 350 triệu đồng, "
        "người thừa kế hàng thứ nhất duy nhất là con gái Tú Mai. Giải hồ sơ này.",
        (630, 650, 651), 350, {"Tú Mai": 350, "Người hàng xóm": 0},
        ("Khoản tiết kiệm ròng là 350 triệu đồng.",
         "Suất theo Điều 651 BLDS 2015 bằng toàn bộ di sản vì hàng thứ nhất chỉ có một người.",
         "Không cần bù phần bắt buộc khi không phân chia theo di chúc.",
         "Khoản 3 Điều 630 BLDS 2015 đòi cả văn bản do người làm chứng lập và công chứng hoặc chứng thực. "
         "Vì thiếu điều kiện sau, dùng Điều 650 BLDS 2015 để chia theo pháp luật."),
    ),
    _case(
        "di-chuc-viet-tay-khong-ra-phuong",
        "Ông Vi tự viết trọn bản di chúc, ký tên, ghi đủ nội dung, sáng suốt và tự nguyện. "
        "Giấy có một trang và để tài sản ròng 480 triệu đồng cho Hội Thư viện đang hoạt động. "
        "Ông không có thân nhân thuộc diện phần bắt buộc. Một người cho rằng vì chưa mang giấy ra phường nên "
        "phải bỏ bản đó. Xác định bên hưởng và số tiền.",
        (630, 633, 644, 659), 480, {"Hội Thư viện": 480},
        ("Giá trị ròng đã xác định là 480 triệu đồng.",
         "Khoản tiền đã được định đoạt toàn bộ. Không mở phần chia theo pháp luật.",
         "Theo đề, không có người được bảo vệ theo Điều 644 BLDS 2015.",
         "Điều 633 BLDS 2015 cho lập bản tự viết và tự ký không cần người làm chứng. "
         "Các dữ kiện đáp ứng khoản 4 Điều 630 BLDS 2015. Giao theo ý chí hợp pháp ở Điều 659 BLDS 2015."),
    ),
    _case(
        "xac-nhan-di-chuc-quan-nhan-tai-ngu",
        "Trung sĩ Quý đang làm nhiệm vụ tại đơn vị xa và không thể yêu cầu công chứng hoặc chứng thực. "
        "Anh lập văn bản đủ nội dung, tự nguyện và sáng suốt. Đại đội trưởng xác nhận văn bản. "
        "Khi anh mất còn 520 triệu đồng ròng. Di chúc dành tất cả cho em ruột Bành còn sống. "
        "Các bên xác nhận không có người hưởng phần bắt buộc. Giải yêu cầu của Bành.",
        (638, 644, 659), 520, {"Bành": 520},
        ("Khối tài sản sau khi đã trừ các nghĩa vụ là 520 triệu đồng.",
         "Toàn bộ tiền được định đoạt qua bản di chúc đủ điều kiện. Không chia theo pháp luật.",
         "Không có người đủ điều kiện Điều 644 BLDS 2015 theo đề bài.",
         "Khoản 1 Điều 638 BLDS 2015 thừa nhận xác nhận của thủ trưởng từ cấp đại đội "
         "khi quân nhân tại ngũ không thể yêu cầu công chứng hoặc chứng thực. "
         "Thi hành khoản định đoạt theo Điều 659 BLDS 2015."),
    ),
    _case(
        "buoc-ky-di-chuc-de-duoc-ve-nha",
        "Một bản di chúc ghi cho người trông giữ toàn bộ số tiền, có đủ chữ ký, ngày tháng và hình thức. "
        "Tòa xác định ông Thực bị người ấy đe dọa tại lúc ký. Không có di chúc khác. "
        "Hai người duy nhất cùng hàng thứ nhất là con Mỹ Kim và con Ngọc Thức, "
        "còn 332 triệu đồng ròng. Họ có được chia theo pháp luật không?",
        (630, 650, 651), 332, {"Mỹ Kim": 166, "Ngọc Thức": 166},
        ("Di sản ròng là 332 triệu đồng.",
         "Khi áp dụng Điều 650 BLDS 2015, hai người con cùng hàng thứ nhất theo Điều 651 BLDS 2015 "
         "nên mỗi suất bằng 166 triệu đồng.",
         "Phân chia theo pháp luật cho toàn bộ di sản. Điều kiện bù phần bắt buộc không đặt ra.",
         "Điểm a khoản 1 Điều 630 BLDS 2015 đòi ý chí tự nguyện lúc lập. "
         "Phán quyết về đe dọa làm di chúc không hợp pháp dù thủ tục bề ngoài đầy đủ."),
    ),
    _case(
        "di-chuc-danh-may-du-hai-nhan-chung",
        "Bà Sửu tự đánh máy di chúc, đọc lại rồi ký trước mặt hai đồng nghiệp trưởng thành. Hai người này không "
        "có quyền lợi liên quan, xác nhận chữ ký của bà và cùng ký văn bản. Việc lập di chúc tự nguyện, bà sáng suốt "
        "và văn bản đủ nội dung. Bà dành 200 triệu đồng ròng cho bạn Trinh, không có người hưởng phần bắt buộc. "
        "Việc không tự viết tay có khiến Trinh mất phần này không?",
        (630, 634, 644, 659), 200, {"Trinh": 200},
        ("Di sản ròng gồm đúng 200 triệu đồng trong đề.",
         "Di chúc định đoạt đủ khối tiền, không còn phần chia theo pháp luật.",
         "Đề xác nhận không có chủ thể Điều 644 BLDS 2015.",
         "Điều 634 BLDS 2015 cho tự đánh máy nếu có đủ hai người làm chứng hợp lệ, ký và xác nhận đúng thủ tục. "
         "Bản di chúc đáp ứng Điều 630 BLDS 2015 và được thi hành theo Điều 659 BLDS 2015."),
    ),
    _case(
        "nguoi-chung-thuc-co-con-la-ben-huong",
        "Trong một buổi chứng thực, người có thẩm quyền cấp xã chứng thực văn bản dành 300 triệu đồng "
        "cho chính con mình là An Bình. Văn bản do người khác viết hộ và không có hai người làm chứng. "
        "Bên lập di chúc qua đời, không có bản khác. Mẹ là bà Đường là người duy nhất ở hàng thứ nhất. "
        "300 triệu đồng này là di sản ròng. Bà Đường yêu cầu chia theo luật. Xác định số tiền từng bên.",
        (634, 637, 650, 651), 300, {"Đường": 300, "An Bình": 0},
        ("Di sản ròng là 300 triệu đồng.",
         "Bà mẹ là người duy nhất đủ điều kiện ở hàng thứ nhất theo Điều 651 BLDS 2015.",
         "Không cần bù phần bắt buộc vì toàn bộ di sản được chia theo pháp luật.",
         "Khoản 2 Điều 637 BLDS 2015 cấm chứng thực khi con của người chứng thực là người hưởng. "
         "Văn bản viết hộ cũng không đủ người làm chứng theo Điều 634 BLDS 2015. Áp dụng Điều 650 BLDS 2015."),
    ),
    _case(
        "thieu-ngay-tren-ban-di-chuc-duy-nhat",
        "Bản viết tay đề tên người bạn Lanh, có chữ ký thật và ghi rõ di sản, nhưng hoàn toàn không ghi ngày, "
        "tháng, năm lập. Đề cho rằng cũng không có chứng cứ xác định được thời điểm lập, và tòa xác định thiếu "
        "nội dung chủ yếu theo luật. Sau khi ông Chức mất, còn 410 triệu đồng ròng. Chỉ có mẹ là Ngà "
        "và cha là Xuân thuộc hàng thứ nhất. Xác định phần từng bên.",
        (630, 631, 650, 651), 410, {"Ngà": 205, "Xuân": 205, "Lanh": 0},
        ("Khối tiền ròng có giá trị 410 triệu đồng.",
         "Hai người thuộc hàng thứ nhất theo Điều 651 BLDS 2015 có hai suất đều nhau.",
         "Không có phần bắt buộc phải bù trong cách chia toàn bộ theo pháp luật.",
         "Điểm a khoản 1 Điều 631 BLDS 2015 yêu cầu ngày, tháng, năm lập. "
         "Theo dữ kiện về kết luận của tòa, Điều 630 và Điều 650 BLDS 2015 dẫn tới chia theo luật."),
    ),
    _case(
        "huy-bo-toan-bo-di-chuc-khong-lap-thay-the",
        "Chú Quảng đã có một di chúc hợp pháp cho cháu Kiệm. Sau đó ông lập văn bản hợp lệ tuyên bố hủy toàn bộ "
        "di chúc và không định đoạt gì mới. Bản cũ vẫn còn trong ngăn kéo khi mở thừa kế. "
        "Ông có 314 triệu đồng ròng. Hàng thứ nhất chỉ có con nuôi đã đăng ký hợp pháp tên Hào. Chia khoản tiền.",
        (640, 650, 651, 653), 314, {"Hào": 314, "Kiệm": 0},
        ("Di sản ròng là 314 triệu đồng.",
         "Điều 651 và Điều 653 BLDS 2015 bảo đảm quyền của con nuôi hợp pháp. "
         "Chỉ có một suất ở hàng thứ nhất.",
         "Không phát sinh việc bù phần bắt buộc trong cách chia theo pháp luật.",
         "Khoản 1 Điều 640 BLDS 2015 cho phép hủy bỏ. Việc vẫn còn giấy cũ không khôi phục "
         "hiệu lực. Không còn di chúc để thi hành, áp dụng Điều 650 BLDS 2015."),
    ),
    _case(
        "tim-duoc-di-chuc-sau-khi-da-chia",
        "Tháng 11/2025, do thất lạc di chúc nên hai con trưởng thành có khả năng lao động là Liên Chi "
        "và Đào Giang đã chia theo luật mỗi người một nửa của 550 triệu đồng. Tháng 7/2026 tìm được bản gốc "
        "di chúc hợp pháp quy định Liên Chi lấy 30% và Đào Giang lấy 70%. Đào Giang yêu cầu chia lại ngay. "
        "Khi mất, người lập không có người hưởng phần bắt buộc. Xác định kết quả cuối.",
        (623, 642, 644, 659), 550, {"Liên Chi": 165, "Đào Giang": 385},
        ("Khối tiền ròng còn nguyên giá trị 550 triệu đồng.",
         "Suất ban đầu khi chưa có bản di chúc bằng một nửa. Theo Điều 623 BLDS 2015, yêu cầu đối với "
         "động sản này vẫn trong thời hiệu 10 năm.",
         "Không trích phần bắt buộc vì giả thiết loại trừ người thuộc Điều 644 BLDS 2015.",
         "Khoản 3 Điều 642 BLDS 2015 cho chia lại theo bản tìm được khi người hưởng theo di chúc yêu cầu "
         "trong thời hiệu. Lấy 30% và 70% theo Điều 659 BLDS 2015."),
    ),
    _case(
        "tu-ngu-khong-giai-thich-duoc-mot-phan",
        "Di chúc của bà Tiên xác định chắc chắn 140 triệu đồng thuộc về đồng nghiệp cũ Tân. "
        "Đoạn riêng về 240 triệu còn lại viết tên một quỹ bằng cách diễn đạt có nhiều cách hiểu. "
        "Sau khi những người liên quan không thống nhất, tòa kết luận đoạn đó không thể giải thích và "
        "tách được khỏi phần đầu. Hai con trưởng thành có khả năng lao động, Nam Anh và Bình An, là "
        "toàn bộ hàng thứ nhất. Không có nợ hoặc người hưởng phần bắt buộc. Tính phần từng người.",
        (644, 648, 650, 651, 659), 380, {"Tân": 140, "Nam Anh": 120, "Bình An": 120},
        ("Tiền ròng gồm hai khoản, tổng 380 triệu đồng.",
         "Đoạn không được giải thích để lại 240 triệu đồng chia theo Điều 650 BLDS 2015. "
         "Hai suất bằng nhau theo Điều 651 BLDS 2015.",
         "Giả thiết không có người được hưởng phần bắt buộc theo Điều 644 BLDS 2015.",
         "Theo Điều 648 BLDS 2015, chỉ phần không giải thích được mất hiệu lực nếu có thể tách. "
         "Giữ phần đã định đoạt rõ theo Điều 659 BLDS 2015."),
    ),
    _case(
        "nguoi-bi-ket-an-vi-co-y-xam-hai",
        "Bà Quất mất không có di chúc. Khoản tiền ròng 630 triệu đồng. Luân và Mộng là hai con của bà. "
        "Luân bị kết án có hiệu lực vì cố ý xâm phạm sức khỏe chính bà Quất. Mộng đủ điều kiện hưởng, "
        "không có người nào khác ở hàng thứ nhất. Chia di sản trên dữ kiện bản án.",
        (621, 650, 651), 630, {"Luân": 0, "Mộng": 630},
        ("Di sản ròng là 630 triệu đồng.",
         "Điểm a khoản 1 Điều 621 BLDS 2015 loại người bị kết án về hành vi cố ý xâm phạm sức khỏe "
         "người để lại di sản. Do đó chỉ còn một suất ở hàng thứ nhất theo Điều 651 BLDS 2015.",
         "Việc chia theo luật không phát sinh phần bắt buộc dưới một di chúc.",
         "Không có di chúc cho hưởng dù biết hành vi, nên không phát sinh ngoại lệ của Điều 621 BLDS 2015. "
         "Chia toàn bộ theo Điều 650 BLDS 2015."),
    ),
    _case(
        "hang-thu-ba-om-cu-va-di",
        "Ông Bình Phước chết độc thân, không có con hay di chúc. Người ở hai hàng trước đều đã mất. "
        "Duy nhất còn cụ ngoại Bích Tuyền, dì ruột Yên Thư và một người anh họ cùng đời. "
        "Di sản ròng 738 triệu đồng. Xác định ai được tính vào hàng hưởng và kết quả.",
        (650, 651), 738, {"Bích Tuyền": 369, "Yên Thư": 369, "Anh họ": 0},
        ("Giá trị di sản ròng là 738 triệu đồng.",
         "Điểm c khoản 1 và khoản 3 Điều 651 BLDS 2015 đưa cụ ngoại và dì ruột vào hàng thứ ba "
         "khi hai hàng trước không còn ai. Anh họ không có tên trong hàng này.",
         "Không có khoản di chúc làm phát sinh phần bắt buộc.",
         "Chia theo Điều 650 và khoản 2 Điều 651 BLDS 2015, hai người đủ điều kiện có phần bằng nhau."),
    ),
    _case(
        "chat-the-vi-hai-doi-mot-nhanh",
        "Cụ Nhung có 630 triệu đồng ròng và không lập di chúc. Người con Nghi còn sống. "
        "Người con Toàn và con duy nhất của Toàn đều chết trước cụ Nhung. "
        "Hai con của người cháu đã mất là Thành Ý và Viên Ngọc, đều còn sống. "
        "Hồ sơ xác nhận cha mẹ, chồng của cụ và mọi người khác ở hàng thứ nhất không còn ai. Chia di sản.",
        (650, 651, 652), 630, {"Nghi": 315, "Thành Ý": Fraction(315, 2), "Viên Ngọc": Fraction(315, 2)},
        ("Di sản ròng là 630 triệu đồng.",
         "Điều 651 BLDS 2015 cho hai suất theo hai nhánh con. Theo Điều 652 BLDS 2015, "
         "các chắt thế vị khi cả con và cháu ở nhánh thứ hai đều chết trước, cùng hưởng suất nhánh đó.",
         "Không có nội dung di chúc để xét trích bổ sung phần bắt buộc.",
         "Theo Điều 650 BLDS 2015, phân 315 triệu đồng cho mỗi nhánh, rồi chia phần nhánh thứ hai làm hai."),
    ),
    _case(
        "nguoi-lap-di-chuc-truat-quyen-em-ruot",
        "Người lập di chúc muốn để 225 triệu đồng ròng cho bạn Phước và ghi rõ truất quyền hưởng của em ruột Võ. "
        "Võ không thuộc diện hưởng phần bắt buộc. Người mất độc thân, cha mẹ đã mất và không có con. "
        "Di chúc hợp lệ. Võ lập luận rằng mình thuộc hàng thứ hai nên vẫn được tối thiểu 2/3 suất. Giải lập luận.",
        (626, 644, 651, 659), 225, {"Phước": 225, "Võ": 0},
        ("Toàn bộ di sản ròng là 225 triệu đồng.",
         "Em ruột thuộc hàng thứ hai theo Điều 651 BLDS 2015. Giả định thừa kế theo luật không "
         "biến em ruột thành người được hưởng phần bắt buộc.",
         "Điều 644 BLDS 2015 không bao gồm em ruột. Không có khoản 2/3 suất để trích trong đề.",
         "Điều 626 BLDS 2015 cho phép chỉ định và truất quyền theo giới hạn của luật. "
         "Căn cứ Điều 659 BLDS 2015 để thi hành bản hợp lệ."),
    ),
    _case(
        "toan-bo-thuyen-khong-thuoc-nguoi-chet",
        "Sổ đăng ký và thỏa thuận góp vốn ghi ông Thiệp sở hữu 3/8 con thuyền, phần kia thuộc người góp vốn sống. "
        "Thuyền được định giá 880 triệu đồng. Không có tài sản hoặc nghĩa vụ nào khác. Không có di chúc. "
        "Chỉ có mẹ là Lệ Cầm và con là Nguyên Hạnh thuộc hàng thứ nhất. Chia phần được thừa kế.",
        (209, 612, 650, 651), 330, {"Lệ Cầm": 165, "Nguyên Hạnh": 165},
        ("Điều 209 và Điều 612 BLDS 2015 chỉ đưa phần sở hữu 3/8 của người chết vào di sản. "
         "Di sản ròng trị giá 330 triệu đồng. Các phần quyền sở hữu còn lại không tham gia phép chia.",
         "Một người là mẹ, một người là con, cùng hàng thứ nhất theo Điều 651 BLDS 2015. Chia hai suất.",
         "Không cần trích phần bắt buộc do không chia theo di chúc.",
         "Áp dụng Điều 650 BLDS 2015 để xác định giá trị quyền thừa kế mỗi người."),
    ),
    _case(
        "di-chuc-neu-ten-khong-an-dinh-suat",
        "Văn bản hợp lệ của ông Khoái nêu ba người bạn tín Yết, Bạch Hồng và Đông Nhi cùng thừa kế "
        "toàn bộ 280 triệu đồng, nhưng không ấn định số tiền hay tỷ lệ của từng người. "
        "Cả ba sống khi ông qua đời, chưa có thỏa thuận nào khác. Không ai thuộc diện hưởng phần bắt buộc. "
        "Ghi chính xác số tiền mỗi người có quyền nhận.",
        (644, 659), 280, {"Yết": Fraction(280, 3), "Bạch Hồng": Fraction(280, 3), "Đông Nhi": Fraction(280, 3)},
        ("Khoản tiền đã trừ mọi nghĩa vụ là 280 triệu đồng.",
         "Không còn phần phải chia theo pháp luật vì di chúc định đoạt cả khối tiền.",
         "Theo giả thiết, không có người hưởng phần bắt buộc của Điều 644 BLDS 2015.",
         "Khoản 1 Điều 659 BLDS 2015 cho chia đều giữa người được chỉ định khi không rõ phần của từng người "
         "và không có thỏa thuận khác. Giữ mỗi suất đúng bằng một phần ba 280 triệu đồng."),
    ),
    _case(
        "loi-tuc-hien-vat-truoc-ngay-chia",
        "Bà Viễn ghi trong di chúc hợp lệ rằng đem giao dàn máy đang cho thuê cho Quỳnh Trang và "
        "trả sổ gửi 240 triệu đồng cho Uy Nhã. Giá trị dàn máy tại ngày phân chia là 360 triệu đồng. "
        "Từ ngày mở thừa kế đến hôm bàn giao, bên thuê đã trả thêm 24 triệu đồng lợi tức ròng từ chính dàn máy. "
        "Không có nghĩa vụ hay người hưởng phần bắt buộc. Tính tổng giá trị giao cho mỗi người.",
        (644, 659), 624, {"Quỳnh Trang": 384, "Uy Nhã": 240},
        ("Khối để phân bổ gồm hiện vật trị giá 360 triệu đồng, lợi tức ròng 24 triệu đồng và "
         "sổ gửi 240 triệu đồng, tổng 624 triệu đồng.",
         "Hai tài sản được định đoạt rõ. Lợi tức đi theo hiện vật. Không chia phần này theo pháp luật.",
         "Không trích phần bắt buộc theo Điều 644 BLDS 2015 do không có người đủ điều kiện.",
         "Khoản 2 Điều 659 BLDS 2015 cho người nhận hiện vật nhận lợi tức đến lúc chia. "
         "Cộng 24 triệu vào 360 triệu đồng của dàn máy, giao riêng sổ gửi theo di chúc."),
    ),
    _case(
        "moc-ba-nam-khong-phai-thoi-hieu-chia-sau-tam-nam",
        "Di sản chỉ gồm số dư 704 triệu đồng trong tài khoản được phong tỏa chờ giải quyết thừa kế, "
        "không có nợ hoặc di chúc. Con là Bình Giang và cha là Vinh Lân đủ điều kiện ở hàng thứ nhất, "
        "không còn ai khác. Tháng 8/2026 họ yêu cầu chia. Bên giữ tài khoản đề nghị từ chối vì đã quá 3 năm. "
        "Giải thích tính đúng hạn và mỗi người nhận bao nhiêu.",
        (623, 650, 651), 704, {"Bình Giang": 352, "Vinh Lân": 352},
        ("Di sản ròng bằng 704 triệu đồng.",
         "Khoản 1 Điều 623 BLDS 2015 áp dụng thời hiệu 10 năm đối với yêu cầu chia động sản "
         "tính từ ngày mở thừa kế. Mốc 03 năm tại khoản 3 dành cho yêu cầu thực hiện nghĩa vụ tài sản. "
         "Yêu cầu trong năm 2026 vẫn trong hạn. Có hai suất bằng nhau theo Điều 651 BLDS 2015.",
         "Phần bắt buộc không phát sinh trong trường hợp này.",
         "Không có di chúc, nên chia theo Điều 650 BLDS 2015."),
        day="2018-06-05",
    ),
    _case(
        "doi-nguoi-quan-ly-quy-tho-cung",
        "Cụ Hường có di chúc hợp lệ để 90 triệu đồng làm quỹ thờ cúng và giao con Chu quản lý. "
        "Khoản 270 triệu đồng còn lại di chúc chia đều cho Chu và Sang. Chu không thực hiện đúng nghĩa vụ "
        "quản lý, những người thừa kế đã thống nhất bằng văn bản giao cho người khác quản lý quỹ. "
        "Tổng khối 360 triệu đồng đã trừ hết nợ. Không có người hưởng phần bắt buộc. Lập bảng phân bổ.",
        (644, 645, 659), 360, {"Chu": 135, "Sang": 135, "Quỹ thờ cúng": 90},
        ("Toàn bộ di sản sau nghĩa vụ có giá trị 360 triệu đồng.",
         "Di chúc định đoạt cả phần để thờ cúng và khoản phân cho hai người. Không áp dụng suất theo luật.",
         "Đề loại trường hợp hưởng phần bắt buộc ở Điều 644 BLDS 2015.",
         "Điều 645 BLDS 2015 cho thay người quản lý quỹ khi người được chỉ định không thực hiện đúng. "
         "Khoản 90 triệu đồng vẫn dùng để thờ cúng, không thành phần hưởng riêng của người quản lý. "
         "Chia 270 triệu còn lại theo Điều 659 BLDS 2015."),
    ),
    _case(
        "di-tang-bu-mon-thieu-nghia-vu",
        "Bản di chúc hợp lệ dành 190 triệu đồng di tặng Quỹ Ánh Đèn đang hoạt động, định phần còn lại cho "
        "con trưởng thành Tùng Bách có khả năng lao động. Người chết có đúng 300 triệu đồng tiền riêng và "
        "một khoản nợ hợp pháp 170 triệu đồng. Không có người hưởng phần bắt buộc, tài sản hay nghĩa vụ khác. "
        "Tính phần còn lại của từng bên sau khi trả nợ.",
        (615, 644, 646, 659), 130, {"Quỹ Ánh Đèn": 130, "Tùng Bách": 0},
        ("Điều 615 và khoản 3 Điều 646 BLDS 2015 yêu cầu thanh toán nghĩa vụ trước. "
         "Ngoài khoản di tặng chỉ có 110 triệu đồng. Dùng hết 110 triệu đồng đó và 60 triệu đồng từ phần di tặng, "
         "nên di sản ròng sau trả nợ còn 130 triệu đồng.",
         "Không có phần khác để áp dụng chia theo pháp luật.",
         "Không người nào hưởng phần bắt buộc theo Điều 644 BLDS 2015 trên dữ kiện đề.",
         "Thi hành di chúc trong phạm vi số dư còn lại theo Điều 659 BLDS 2015. "
         "Người hưởng phần còn lại không có số dư dương."),
    ),
    _case(
        "thanh-toan-boi-thuong-truoc-no-khac",
        "Tài sản riêng còn 165 triệu đồng. Gánh nặng gồm bản án bồi thường dân sự 95 triệu đồng "
        "và món nợ hợp pháp không có bảo đảm 83 triệu đồng. Không có chi phí hoặc nghĩa vụ nào khác trước hai khoản này. "
        "Con duy nhất Vạn Thư nhận thừa kế theo pháp luật, không có cam kết cá nhân với hai bên. "
        "Tính số giải quyết cho từng khoản và phần thừa kế.",
        (615, 650, 651, 658), 0, {"Vạn Thư": 0},
        ("Theo Điều 615 và Điều 658 BLDS 2015, trả đủ bồi thường 95 triệu đồng trước, rồi trả 70 triệu đồng "
         "vào khoản nợ khác. Di sản sau thanh toán bằng 0 đồng. Phần 13 triệu đồng còn thiếu không chuyển "
         "thành nghĩa vụ riêng của người hưởng trong tình huống đã cho.",
         "Theo Điều 651 BLDS 2015, chỉ có một người ở hàng thứ nhất, nhưng giá trị mỗi suất bằng 0 đồng.",
         "Không có phần dương để trích.",
         "Không có di chúc, dùng Điều 650 BLDS 2015 đối với phần còn lại bằng 0 đồng."),
    ),
    _case(
        "thoa-thuan-cua-cac-thua-ke-ve-cach-chia",
        "Người mất để 600 triệu đồng tiền ròng, không lập di chúc. Hai người có quyền hưởng là hai con "
        "đã thành niên Liên Hà và Đoàn Phú, có đầy đủ năng lực và không ảnh hưởng quyền lợi bên khác. "
        "Sau thông báo mở thừa kế, hai con cùng ký thỏa thuận hợp lệ để Liên Hà nhận 1/3, Đoàn Phú nhận 2/3. "
        "Người phân chia cần giao mỗi người bao nhiêu?",
        (650, 651, 656, 657), 600, {"Liên Hà": 200, "Đoàn Phú": 400},
        ("Di sản ròng là 600 triệu đồng.",
         "Nếu chia theo suất mặc định, Điều 650 và Điều 651 BLDS 2015 cho mỗi người 300 triệu đồng.",
         "Không có di chúc, nên không phát sinh phần bắt buộc dưới di chúc.",
         "Văn bản thống nhất về cách chia theo Điều 656 BLDS 2015 có hiệu lực trong giả thiết. "
         "Người phân chia theo thỏa thuận theo Điều 657 BLDS 2015, dùng tỷ lệ 1/3 và 2/3."),
    ),
    _case(
        "di-san-khong-co-nguoi-nhan-thuoc-nha-nuoc",
        "Một người chết để lại 380 triệu đồng trong tài khoản. Sau khi xác minh đầy đủ, không có di chúc "
        "và không có bất cứ người thừa kế nào trong các hàng. Có 20 triệu đồng chi phí mai táng hợp lý "
        "và 60 triệu đồng nợ đã được xác nhận. Hỏi phần cuối cùng còn lại xử lý cho chủ thể nào?",
        (615, 622, 658), 300, {"Nhà nước": 300},
        ("Theo Điều 615 và Điều 658 BLDS 2015, trả chi phí mai táng rồi thanh toán khoản nợ. "
         "Phép tính 380 - 20 - 60 cho số dư 300 triệu đồng.",
         "Không xác định suất thừa kế vì giả thiết không có người hưởng theo pháp luật.",
         "Không có ai nhận phần bắt buộc.",
         "Do không có di chúc và không có người thừa kế, Điều 622 BLDS 2015 quy định phần còn lại "
         "sau khi thực hiện nghĩa vụ thuộc về Nhà nước."),
    ),
    _case(
        "bat-buoc-bi-loai-khi-tu-choi-hop-le",
        "Bà Soan mất còn 525 triệu đồng ròng, cho toàn bộ số tiền cho quỹ Bút Xanh trong di chúc hợp pháp. "
        "Hàng thứ nhất chỉ có cha là Bùi Lương và một con đã lớn, có khả năng lao động. "
        "Bùi Lương tự nguyện từ chối bằng văn bản, gửi đầy đủ đúng thời điểm, không nhằm trốn nghĩa vụ. "
        "Quỹ tồn tại lúc mở thừa kế. Cha có phải nhận tối thiểu 2/3 suất rồi mới chuyển cho quỹ không?",
        (620, 644, 651, 659), 525, {"Quỹ Bút Xanh": 525, "Bùi Lương": 0},
        ("Di sản ròng là 525 triệu đồng.",
         "Điều 651 BLDS 2015 xác định cha thuộc hàng thứ nhất. Tư cách hàng thứ nhất không làm "
         "mất hiệu lực của việc từ chối hợp lệ.",
         "Điều 620 và khoản 2 Điều 644 BLDS 2015 loại người từ chối hợp lệ khỏi phần bắt buộc. "
         "Người con có khả năng lao động đã thành niên cũng không thuộc diện này.",
         "Không cần thực hiện một bước chuyển tiếp qua người cha. Thi hành Điều 659 BLDS 2015, "
         "giao cho quỹ theo di chúc."),
    ),
    _case(
        "an-dinh-ngay-chia-trong-di-chuc",
        "Ông Lục ghi trong di chúc hợp pháp rằng hai bạn là Trầm và Mạch nhận lần lượt 2/5 và 3/5 "
        "khoản tiền ròng 675 triệu đồng, chỉ được chia từ ngày 16/04/2027. Không có người hưởng "
        "phần bắt buộc. Hai tháng sau ngày mất, Trầm muốn được giao phần ngay. Giả định khoản tiền "
        "giữ nguyên giá trị. Chốt thời điểm được chia và quyền hưởng theo di chúc.",
        (644, 659, 661), 675, {"Trầm": 270, "Mạch": 405},
        ("Đề cho di sản ròng 675 triệu đồng ở thời điểm phân chia.",
         "Di chúc đã định đoạt đủ, không có suất phải chia theo pháp luật.",
         "Không phát sinh phần bắt buộc tại Điều 644 BLDS 2015.",
         "Điều 661 BLDS 2015 tôn trọng thời hạn do người lập ấn định. Đến ngày 16/04/2027, "
         "mới đem chia theo tỷ lệ ở Điều 659 BLDS 2015. Các số ở bảng là quyền hưởng khi được chia, "
         "chưa phải tiền được giao sau hai tháng."),
    ),
    _case(
        "nguoi-thua-ke-moi-duoc-tra-bang-tien",
        "Di sản không có di chúc là danh mục tài sản có giá 960 triệu đồng tại lúc chia. Hai con trưởng thành "
        "Thanh Sâm và Hoàng Trúc đã nhận hiện vật ngang giá. Sau đó tòa xác định Thiên Long cũng là con "
        "và đủ điều kiện ở hàng thứ nhất tại lúc mở thừa kế, không còn ai khác. Nay tài sản đã tăng giá. "
        "Không có thỏa thuận đặc biệt. Tính phần ròng theo giá tại thời điểm chia và số hai người phải trả thêm.",
        (650, 651, 662), 960, {"Thanh Sâm": 320, "Hoàng Trúc": 320, "Thiên Long": 320},
        ("Di sản ròng tính theo giá trị tại lúc chia là 960 triệu đồng.",
         "Ba người ở hàng thứ nhất cùng suất 320 triệu đồng theo Điều 651 BLDS 2015.",
         "Không áp dụng phần bắt buộc do chia theo pháp luật.",
         "Áp dụng Điều 650 và khoản 1 Điều 662 BLDS 2015. Hai bên đã nhận ngang nhau nên mỗi bên "
         "thanh toán 160 triệu đồng, tổng 320 triệu đồng cho người mới. Không chia lại hiện vật và không lấy giá hiện tại."),
    ),
    _case(
        "bi-bac-quyen-sau-khi-phan-chia-hien-vat",
        "Một khối tài sản có giá trị ròng 660 triệu đồng tại ngày chia theo pháp luật. "
        "Khi đó Tương và Cát Hoa mỗi người đã nhận hiện vật trị giá 330 triệu đồng. Sau này bản án có hiệu lực "
        "bác bỏ quyền thừa kế của Tương, xác định chỉ Cát Hoa ở hàng thứ nhất. Hai bên không có thỏa thuận khác "
        "và chọn hoàn lại bằng tiền. Hiện vật của Tương nay tăng giá. Hỏi số tiền phải hoàn và phần cuối cùng.",
        (650, 651, 662), 660, {"Tương": 0, "Cát Hoa": 660},
        ("Lấy tổng giá trị ròng tại lúc chia làm mốc, bằng 660 triệu đồng.",
         "Sau khi bản án bác quyền của một người, người còn lại hưởng suất duy nhất theo Điều 651 BLDS 2015.",
         "Không có di chúc nên không áp dụng phần bắt buộc.",
         "Theo khoản 2 Điều 662 BLDS 2015, khoản hoàn là 330 triệu đồng theo giá tại ngày chia. "
         "Việc tăng giá sau đó không đổi mốc tính. Phân bổ cuối cùng theo Điều 650 BLDS 2015."),
    ),
    _case(
        "con-thanh-nien-khong-co-kha-nang-lao-dong",
        "Ông Nhiên có 700 triệu đồng ròng và để cả khoản cho bạn Mẫn Nhi theo di chúc hợp pháp. "
        "Hai người con là Từ và Quế, cả hai đều đã trưởng thành. Hồ sơ xác nhận Từ không có khả năng lao động "
        "tại ngày mở thừa kế, Quế có khả năng lao động. Ông không có vợ hoặc cha mẹ còn sống. Hai con vẫn "
        "đủ quyền hưởng và không từ chối. Xác định phần chính xác của mỗi người.",
        (644, 651, 659), 700, {"Từ": Fraction(700, 3), "Quế": 0, "Mẫn Nhi": Fraction(1400, 3)},
        ("Số dư để chia sau nghĩa vụ là 700 triệu đồng.",
         "Hai suất giả định theo Điều 651 BLDS 2015, mỗi suất 350 triệu đồng.",
         "Điều 644 BLDS 2015 bảo vệ con thành niên không có khả năng lao động. Suất bắt buộc "
         "là 350 triệu đồng nhân 2/3, bằng 700/3 triệu đồng. Người con còn lại không thuộc nhóm được bảo vệ.",
         "Lấy 700 triệu đồng trừ lần bổ sung 700/3 triệu đồng. Chia khoản 1400/3 triệu đồng còn lại "
         "theo Điều 659 BLDS 2015. Bảng giữ phân số chính xác."),
    ),
    _case(
        "du-muoi-tam-truoc-ngay-chia-sau-ngay-mo",
        "Bà Tố qua đời trước sinh nhật thứ 18 của con là Đức Hiệp đúng một tuần. Đến ngày phân chia, "
        "Đức Hiệp đã đủ 18 tuổi và có khả năng lao động. Hàng thứ nhất chỉ có Hiệp và anh trai trưởng thành "
        "có khả năng lao động tên Đan Hải. Hai người không từ chối và không bị loại. Di chúc hợp pháp dành "
        "toàn bộ 642 triệu đồng ròng cho Đan Hải. Lấy mốc tuổi nào và tính số tiền?",
        (611, 614, 644, 651, 659), 642, {"Đức Hiệp": 214, "Đan Hải": 428},
        ("Di sản ròng là 642 triệu đồng.",
         "Khoản tiền chia theo luật giả định làm hai suất bằng 321 triệu đồng theo Điều 651 BLDS 2015.",
         "Áp dụng Điều 611 và Điều 614 BLDS 2015, quyền phát sinh tại thời điểm mở thừa kế. "
         "Người con khi đó chưa thành niên, nên Điều 644 BLDS 2015 bảo vệ 2/3 suất. "
         "Tính 321 triệu đồng nhân 2/3 được 214 triệu đồng.",
         "Theo Điều 659 BLDS 2015, phần theo di chúc còn 642 - 214 = 428 triệu đồng."),
    ),
    _case(
        "dang-ky-tang-cho-xong-truoc-khi-chet",
        "Trước khi chết, bà Du đã hoàn tất tặng cho đất bằng hợp đồng hợp lệ và đăng ký sang tên cho người dì. "
        "Hồ sơ xác nhận quyền sử dụng đất trị giá 900 triệu đồng đã chuyển trước ngày mở thừa kế. "
        "Chỉ còn 470 triệu đồng tiền riêng sau trả nợ. Bà không có di chúc. Hai con trưởng thành là Đan Mai "
        "và Tâm Lễ duy nhất ở hàng thứ nhất. Tính phần hai con, chỉ xét trên dữ kiện đăng ký đã hoàn thành.",
        (459, 612, 650, 651), 470, {"Đan Mai": 235, "Tâm Lễ": 235},
        ("Điều 459 BLDS 2015 gắn hiệu lực của hợp đồng tặng cho tài sản phải đăng ký với thời điểm "
         "đăng ký. Đất đã ra khỏi phần tài sản của bà trước khi chết, không thuộc Điều 612 BLDS 2015. "
         "Di sản ròng chỉ còn 470 triệu đồng.",
         "Theo Điều 651 BLDS 2015, hai người con cùng hàng được chia bằng nhau.",
         "Không có phần bắt buộc cần trích.",
         "Áp dụng Điều 650 BLDS 2015, dùng đúng số tiền còn lại để chia."),
    ),
    _case(
        "bu-phan-bat-buoc-khi-chia-ket-hop",
        "Di sản ròng của ông Cương là 1.080 triệu đồng. Di chúc hợp pháp dành 480 triệu đồng cho bạn "
        "Thiện Hạnh, để trống việc định đoạt 600 triệu đồng còn lại. Hàng thứ nhất có con trai trưởng thành "
        "có khả năng lao động là Việt Cường và vợ là Lan Hương. Hai người đều đủ điều kiện hưởng. "
        "Tính phần phải bổ sung cho vợ nếu có, sau đó lập bảng chia.",
        (644, 650, 651, 659), 1080, {"Thiện Hạnh": 420, "Việt Cường": 300, "Lan Hương": 360},
        ("Di sản ròng bằng 1.080 triệu đồng.",
         "Phần không định đoạt 600 triệu đồng chia theo Điều 650 và Điều 651 BLDS 2015, mỗi người một nửa. "
         "Suất pháp luật giả định nếu chia toàn bộ di sản bằng 540 triệu đồng.",
         "Điều 644 BLDS 2015 bảo đảm tối thiểu 360 triệu đồng đối với vợ. "
         "Vì 300 triệu đồng từ phần theo luật chưa đủ, cần bù thêm 60 triệu đồng.",
         "Chiếu Điều 659 BLDS 2015 với phần định đoạt sau khi bù. Người được chỉ định nhận 420 "
         "triệu đồng, phần người vợ đạt 360 triệu đồng và người con giữ 300 triệu đồng."),
    ),
    _case(
        "phan-tay-xoa-khong-ky-xac-nhan",
        "Một bản di chúc có hai khoản riêng. Khoản gửi 155 triệu đồng cho Ngân vẫn nguyên vẹn và hợp lệ. "
        "Khoản 265 triệu đồng ghi bên hưởng bị tẩy xóa mà người lập và người làm chứng không ký cạnh chỗ sửa. "
        "Tòa xác định khoản thứ hai không hợp pháp, có thể tách khỏi khoản đầu và không còn chỉ định người hưởng nào "
        "cho khoản đó. Con duy nhất là Vỹ Sơn đã trưởng thành, có khả năng lao động. Không có người hưởng phần bắt buộc. "
        "420 triệu đồng là giá trị ròng. Chia theo kết luận của tòa.",
        ("631:3", "643:4", 644, 650, 651), 420, {"Ngân": 155, "Vỹ Sơn": 265},
        ("Hai khoản tiền sau nghĩa vụ cộng lại là 420 triệu đồng.",
         "Chiếu Điều 650 và Điều 651 BLDS 2015, phần không hợp pháp chuyển sang thừa kế theo pháp luật "
         "và có một suất duy nhất.",
         "Không phát sinh phần bắt buộc theo Điều 644 BLDS 2015.",
         "Theo khoản 3 Điều 631 và khoản 4 Điều 643 BLDS 2015, thiếu chữ ký cạnh chỗ tẩy xóa "
         "trong giả thiết chỉ làm khoản đó không có hiệu lực. Giữ phần 155 triệu đồng rõ ràng."),
    ),
    _case(
        "cong-bo-ban-luu-sao-gui-day-du",
        "Di chúc hợp pháp lưu tại tổ chức hành nghề công chứng chia tiền ròng 850 triệu đồng, "
        "Ngọc San nhận 14% và Công Chánh nhận số dư. Người nhà tự chụp một trang rồi bảo không cần "
        "công chứng viên công bố nữa. Người được nhận bản sao nghi ngờ trang chép sai. "
        "Không có người hưởng phần bắt buộc. Ai phải công bố, có quyền kiểm tra gì và kết quả chia bao nhiêu?",
        (644, 647, 659), 850, {"Ngọc San": 119, "Công Chánh": 731},
        ("Phần tiền ròng để chia là 850 triệu đồng.",
         "Văn bản đã định đoạt đủ, không có số dư phải áp dụng thừa kế theo pháp luật.",
         "Đề loại trừ khoản trích theo Điều 644 BLDS 2015.",
         "Theo Điều 647 BLDS 2015, công chứng viên công bố di chúc lưu tại tổ chức hành nghề công chứng, "
         "người công bố sao gửi người liên quan. Người nhận bản sao được yêu cầu đối chiếu bản gốc. "
         "Chia 14% và phần dư theo Điều 659 BLDS 2015."),
    ),
    _case(
        "chi-con-man-giay-khong-xac-dinh-duoc-y-nguyen",
        "Hộp giấy cháy sau khi người lập đã qua đời. Bản di chúc giấy còn vài chữ chưa thể hiện ý chí, không có bản sao "
        "hay chứng cứ nào chứng minh được nội dung đích thực. Khoản tài sản ròng còn nguyên là 1.020 triệu đồng. "
        "Hàng thứ nhất chỉ có con Hoài Giang, con Luân Nhi và chồng Lưu Sơn. Cả ba còn sống và đủ điều kiện. "
        "Tính phần từng người khi không thể phục hồi nội dung bản giấy.",
        (642, 650, 651), 1020, {"Hoài Giang": 340, "Luân Nhi": 340, "Lưu Sơn": 340},
        ("Tổng số ròng để chia là 1.020 triệu đồng.",
         "Điều 651 BLDS 2015 xác định ba người ở cùng hàng thứ nhất, suất mỗi người là 340 triệu đồng.",
         "Không dùng cơ chế bù phần bắt buộc khi di sản được chia toàn bộ theo luật.",
         "Áp dụng khoản 1 Điều 642 BLDS 2015 coi như không có di chúc vì không thể biết ý chí và "
         "không có bằng chứng khác. Điều 650 BLDS 2015 dẫn tới dùng các suất pháp luật."),
    ),
    _case(
        "nguoi-vo-du-dien-hinh-thuc-nhung-mat-quyen",
        "Sau khi Nghĩa Tài chết, bản án có hiệu lực xác định vợ ông là Tâm Thi bị kết án về hành vi cố ý xâm phạm "
        "tính mạng người con của ông nhằm hưởng phần di sản mà người con có quyền hưởng. Người con vẫn còn sống lúc mở thừa kế. Ông không biết hành vi đó và đã lập "
        "di chúc hợp pháp dành hết di sản ròng 606 triệu đồng cho người con trưởng thành có khả năng lao động tên "
        "Thu Vân. Không còn người nào khác được hưởng phần bắt buộc. Tâm Thi dựa vào tư cách vợ để đòi phần.",
        (621, 644, 651, 659), 606, {"Tâm Thi": 0, "Thu Vân": 606},
        ("Di sản ròng là 606 triệu đồng.",
         "Tư cách vợ có thể xếp vào hàng thứ nhất theo Điều 651 BLDS 2015, nhưng người bị kết án theo "
         "điểm c khoản 1 Điều 621 BLDS 2015 không có quyền hưởng trong giả thiết.",
         "Khoản 2 Điều 644 BLDS 2015 loại trường hợp không có quyền hưởng. "
         "Người lập không cho hưởng với hiểu biết về hành vi nên ngoại lệ của Điều 621 BLDS 2015 không phát sinh.",
         "Theo Điều 659 BLDS 2015, thi hành di chúc hợp pháp với toàn bộ số dư."),
        validation=True,
    ),
    _case(
        "nhan-ca-xuong-va-thanh-toan-chenh-lech",
        "Sau khi trừ nợ, di sản chỉ là căn nhà xưởng trị giá 940 triệu đồng và sổ gửi 180 triệu đồng. "
        "Không có di chúc, hai chị em Thanh Hòa và Vân Ca là toàn bộ hàng thứ nhất. "
        "Cả hai lập văn bản đồng ý Thanh Hòa nhận cả xưởng, Vân Ca lấy sổ gửi và Thanh Hòa trả "
        "khoản chênh lệch bằng tiền riêng để hai phần bằng nhau. Tính khoản chênh lệch và giá trị ròng của mỗi suất.",
        (650, 651, 656, 660), 1120, {"Thanh Hòa": 560, "Vân Ca": 560},
        ("Di sản ròng có giá trị 940 + 180 = 1.120 triệu đồng.",
         "Hai người cùng hàng thứ nhất có suất bằng 560 triệu đồng theo Điều 651 BLDS 2015.",
         "Không phát sinh phần bắt buộc.",
         "Điều 650 BLDS 2015 áp dụng do không có di chúc. Theo Điều 656 và khoản 2 Điều 660 BLDS 2015, "
         "thực hiện thỏa thuận về hiện vật. Khoản chênh lệch là 940 - 560 = 380 triệu đồng, "
         "bù cùng 180 triệu đồng trong sổ gửi để đủ suất thứ hai."),
        validation=True,
    ),
    _case(
        "tam-hoan-chia-de-bao-dam-doi-song-gia-dinh",
        "Ông Trần Dương không lập di chúc. Vợ là Thư Anh và con là Cẩm Vân là những người duy nhất ở "
        "hàng thứ nhất, đều đủ điều kiện hưởng. Sau khi đã tách tài sản của người vợ và trừ nghĩa vụ, "
        "di sản còn một căn nhà có giá trị ròng 1.360 triệu đồng. Tòa xác định việc chia ngay ảnh hưởng "
        "nghiêm trọng đời sống gia đình người vợ và quyết định hạn chế chia đúng 3 năm từ ngày mở thừa kế. "
        "Cẩm Vân đòi lấy phần ngay khi tòa xác định xong. Tính các suất và cho biết điều kiện gia hạn.",
        (650, 651, 661), 1360, {"Thư Anh": 680, "Cẩm Vân": 680},
        ("Chỉ tính giá trị di sản của người chết, bằng 1.360 triệu đồng.",
         "Chia theo Điều 650 và Điều 651 BLDS 2015. Mỗi người có quyền với một nửa, bằng 680 triệu đồng.",
         "Không áp dụng phần bắt buộc khi không có di chúc.",
         "Theo Điều 661 BLDS 2015, việc xác định suất tách khỏi việc giao tài sản. "
         "Hạn ban đầu bằng 3 năm tính từ ngày mở thừa kế. Người vợ có thể xin gia hạn một lần tối đa 3 năm "
         "nếu tại lúc đó vẫn chứng minh được ảnh hưởng nghiêm trọng. Bảng thể hiện giá trị quyền hưởng."),
        validation=True,
    ),
    _case(
        "thu-lao-cua-nguoi-phan-chia-da-thoa-thuan",
        "Quang Thịnh và Vân Xuân cùng là con của người mất, không còn thân nhân khác ở hàng thứ nhất. "
        "Người mất không lập di chúc. Sau mọi khoản nợ pháp lý, còn 372 triệu đồng. Hai người cùng ký "
        "giấy cử bà Tịch phân chia và trả 12 triệu đồng thù lao từ khoản còn lại. Việc phân chia đã thực hiện. "
        "Không có chi phí nào nữa. Mỗi người cuối cùng được bao nhiêu?",
        (650, 651, 656, 657), 360, {"Quang Thịnh": 180, "Vân Xuân": 180},
        ("Từ 372 triệu đồng còn lại sau nợ, trừ thù lao 12 triệu đồng đã được thỏa thuận. "
         "Còn 360 triệu đồng để chia.",
         "Theo Điều 651 BLDS 2015, hai con có hai suất bằng nhau.",
         "Không áp dụng phần bắt buộc do hoàn toàn chia theo pháp luật.",
         "Điều 656 và Điều 657 BLDS 2015 điều chỉnh việc cử người phân chia, nghĩa vụ và thù lao "
         "theo văn bản thỏa thuận. Phần còn lại chia theo Điều 650 BLDS 2015."),
        validation=True,
    ),

]
