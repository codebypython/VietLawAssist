"""Original V2 criminal-age examples. Each example is one authored family."""

from datetime import date

from .pilot_civil import ARTICLE_12_LIST, OFFENSE_CLASSES, _offense_class


def _row(key, question, event, sources, parts, oracle, *, validation=False):
    return {
        "id": "v2-age-" + key,
        "mode": "CRIMINAL_AGE",
        "split": "validation" if validation else "train",
        "question": question,
        "gold": "\n".join(parts),
        "required_sources": list(sources),
        "rubric": list(parts),
        "as_of": event.isoformat(),
        "oracle": oracle,
        "synthetic": True,
        "verification_status": "pending_two_tier",
    }


def _case(key, question, person, born, event, article, clause, maximum, discussion, *,
          sanction=None, validation=False):
    event = date.fromisoformat(event)
    born = date.fromisoformat(born)
    age = event.year - born.year - ((event.month, event.day) < (born.month, born.day))
    classification = _offense_class(maximum)
    listed = article in ARTICLE_12_LIST
    severity_met = classification in {"very_serious", "particularly_serious"}
    liable = age >= 16 or (age >= 14 and listed and severity_met)

    if age < 14:
        threshold = "Điều 12 BLHS 2015 bắt đầu xét trách nhiệm hình sự từ đủ 14 tuổi."
    elif age >= 16:
        threshold = "Khoản 1 Điều 12 BLHS 2015 áp dụng từ đủ 16 tuổi, trừ tội mà Bộ luật có quy định khác."
    elif not listed:
        threshold = f"Điều {article} nằm ngoài danh mục luật định tại khoản 2 Điều 12 BLHS 2015."
    elif not severity_met:
        threshold = (
            f"Điều {article} nằm trong danh mục khoản 2 Điều 12 BLHS 2015. Khung đã xác định "
            "thuộc mức thấp hơn ngưỡng dành cho người từ đủ 14 đến dưới 16 tuổi."
        )
    else:
        threshold = (
            f"Điều {article} nằm trong danh mục khoản 2 Điều 12 BLHS 2015. Khung đã xác định "
            "đạt ngưỡng dành cho người từ đủ 14 đến dưới 16 tuổi."
        )

    art12 = "BLHS2015:12" if age < 14 else f"BLHS2015:12:{1 if age >= 16 else 2}"
    finding = (
        f"{person} có thể chịu trách nhiệm hình sự nếu các điều kiện khác được đáp ứng."
        if liable else f"{person} không chịu trách nhiệm hình sự theo điều kiện tuổi của đề."
    )
    max_phrase = sanction or {"life": "tù chung thân", "death": "tử hình"}.get(
        maximum, f"{maximum} năm tù"
    )
    parts = (
        f"{person} đủ {age} tuổi tròn ngày {event:%d/%m/%Y} khi thực hiện hành vi.",
        f"Khoản {clause} Điều {article} BLHS 2015 có mức cao nhất là {max_phrase}. "
        f"Theo Điều 9 BLHS 2015, đây là tội {OFFENSE_CLASSES[classification]}.",
        f"{threshold} {finding}",
        discussion,
    )
    return _row(
        key, question, event, ("BLHS2015:9", art12, f"BLHS2015:{article}:{clause}"),
        parts,
        {"action": "answer", "numeric": [{"label": person, "unit": "YEARS", "value": str(age)}],
         "age_verdict": "liable" if liable else "not_liable", "offense_class": classification},
        validation=validation,
    )


CASE_ROWS = [
    _case(
        "nguoi-co-nghia-vu-cuu-giup",
        "Trong bài tập về trách nhiệm cứu giúp, Linh được phân công trực an toàn cho câu lạc bộ. "
        "Hồ sơ ngày 04/05/2024 cho rằng các dấu hiệu khác của khoản 2 Điều 132 BLHS đã đủ. "
        "Linh sinh 04/05/2009. Nghĩa vụ nghề nghiệp có làm phát sinh TNHS ở tuổi này không? Nêu loại tội.",
        "Linh", "2009-05-04", "2024-05-04", 132, 2, 5,
        "Nghĩa vụ cứu giúp là dữ kiện của khung do đề cung cấp. Điều kiện tuổi được kiểm tra riêng.",
    ),
    _case(
        "cuu-giup-sau-tet",
        "Bài học về cứu giúp nêu một vụ việc ngày 05/02/2024, được quy về khoản 3 Điều 132 BLHS. "
        "Minh sinh 31/01/2008. Người giải dùng số người tử vong để xếp đây vào khung cao nhất của Bộ luật. "
        "Hãy sửa cách phân loại và giải thích Minh đã đạt điều kiện tuổi hay chưa.",
        "Minh", "2008-01-31", "2024-02-05", 132, 3, 7,
        "Hậu quả là dữ kiện định khung. Điều 9 phân loại theo mức cao nhất 7 năm của chính khung ấn định.",
    ),
    _case(
        "loi-de-doa-gui-nhieu-nguoi",
        "Bản tình huống nêu một lời đe dọa gửi nhiều người ngày 07/02/2025. "
        "Điều khoản giả định là khoản 2 Điều 133 BLHS. Người gửi An sinh 08/02/2009. "
        "Gia đình lấy tuổi ghi trên hồ sơ lập ba tuần sau để trả lời. Sửa tuổi, phân loại và kết luận.",
        "An", "2009-02-08", "2025-02-07", 133, 2, 7,
        "Ngày lập hồ sơ đến sau sinh nhật. Trách nhiệm ở đây xét tuổi của An vào ngày hành vi.",
    ),
    _case(
        "thuong-tich-hop-bien-ban",
        "Một biên bản hòa giải về sự việc ngày 19/02/2026 ghi Hoài sinh 06/12/2010. "
        "Đề thi đã ấn định khoản 3 Điều 134 BLHS. Người trình bày chỉ đưa biên bản ra để cho rằng "
        "không cần kiểm tra tuổi nữa. Hãy tách điều kiện tuổi khỏi vấn đề hòa giải và xác định loại tội.",
        "Hoài", "2010-12-06", "2026-02-19", 134, 3, 10,
        "Biên bản hòa giải không thay cho điều kiện tuổi. Đề chưa yêu cầu đánh giá hiệu lực của biên bản.",
    ),
    _case(
        "chi-doi-chieu-ban-cu",
        "Đề lưu từ kỳ trước ghi Tân sinh 17/03/2011, hành vi ngày 21/04/2025 xác định thuộc khoản 4 "
        "Điều 134 BLHS. Hãy chấm riêng tuổi và loại tội theo văn bản có hiệu lực ngày đó, "
        "vì tài liệu sinh viên đang mở là bản hợp nhất sau năm 2025.",
        "Tân", "2011-03-17", "2025-04-21", 134, 4, 14,
        "Ngày đề yêu cầu là trước 01/01/2026. Cần tra phiên bản của khoản 4 đang có hiệu lực ở ngày hành vi.",
    ),
    _case(
        "giu-dung-muc-do-trong-khung",
        "Trong giờ chữa bài, tình huống liên quan đến Quý có khoản 5 Điều 134 BLHS làm khung giả định. "
        "Quý sinh 18/04/2012, thực hiện hành vi ngày 10/02/2026. Bạn cùng nhóm hạ loại tội vì "
        "Quý còn nhỏ và nghĩ loại tội mới quyết định tuổi. Hãy chỉnh hai bước.",
        "Quý", "2012-04-18", "2026-02-10", 134, 5, "life",
        "Tuổi của chủ thể không làm thay đổi loại tội được xác định từ khung hình phạt luật định.",
    ),
    _case(
        "phat-tien-va-cai-tao",
        "Trong giờ thực hành nghề, giáo viên đưa tình huống vô ý gây thương tích được xác định "
        "theo khoản 1 Điều 138 BLHS. Người thực hiện là Hậu, sinh 23/02/2009, hành vi ngày 01/04/2026. "
        "Có ý kiến khung có phạt tiền thì không xếp được loại tội. Phân loại và xét mốc tuổi của Hậu.",
        "Hậu", "2009-02-23", "2026-04-01", 138, 1, 1,
        "Điều 9 quy định cách phân loại cả khung hình phạt tiền và cải tạo không giam giữ.",
        sanction="cải tạo không giam giữ đến 1 năm",
    ),
    _case(
        "tuoi-bi-hai-khac-tuoi-nguoi-bi-xet",
        "Phiếu nhận định pháp luật giả định khoản 4 Điều 141 BLHS được áp dụng ngày 09/06/2024. "
        "Người bị xét là Duy, sinh 01/08/2009. Bị hại 17 tuổi. Khi xét Điều 12 phải tính tuổi của ai "
        "và kết quả là gì? Kèm phân loại theo khung 5–10 năm đã chỉ rõ trong phiếu.",
        "Duy", "2009-08-01", "2024-06-09", 141, 4, 10,
        "Tuổi bị hại là dữ kiện của khung. Điều 12 xét tuổi người thực hiện hành vi là Duy.",
    ),
    _case(
        "ten-toi-va-nguong-hinh-phat",
        "Một nhóm đọc danh mục tại Điều 12 rồi thấy có Điều 143 BLHS và dừng lại. "
        "Tình huống họ đang chấm ghi Nhã sinh 23/11/2009, hành vi ngày 17/12/2024, khoản 1 Điều 143. "
        "Hoàn tất phần giải tuổi và kiểm tra khung được ghi.",
        "Nhã", "2009-11-23", "2024-12-17", 143, 1, 5,
        "Việc điều luật có tên trong danh mục là một trong hai điều kiện của khoản 2.",
    ),
    _case(
        "moc-giao-thua-ve-tuoi",
        "Đề kiểm tra ghi việc thực hiện hành vi vào ngày 31/12/2025, theo khoản 2 Điều 143 BLHS. "
        "Vi sinh 01/01/2012. Bài nháp tính theo tuổi của Vi sau khi sang năm mới. "
        "Lấy ngày đúng, phân loại tội và đánh giá điều kiện tuổi của Vi.",
        "Vi", "2012-01-01", "2025-12-31", 143, 2, 10,
        "Tăng năm dương lịch sau thời điểm hành vi không làm Vi đạt mốc đủ 14 tuổi sớm hơn.",
    ),
    _case(
        "du-tuoi-bat-dau-ap-dung",
        "Một câu hỏi vấn đáp dùng khoản 2 Điều 144 BLHS. Thanh sinh 17/07/2011 và thực hiện hành vi ngày "
        "17/07/2025. Hội đồng yêu cầu tách từ «đủ» trong quy định tuổi khỏi cách ghi «trên» thường gặp. "
        "Xác định loại tội rồi kết luận theo đúng mốc.",
        "Thanh", "2011-07-17", "2025-07-17", 144, 2, 15,
        "Ngày thực hiện trùng sinh nhật 14. Mốc dưới của khoản 2 có tính cả ngày đã đủ 14 tuổi.",
    ),
    _case(
        "lam-tron-theo-tuoi-mu",
        "Phiếu tình huống ghi Cường sinh 13/10/2010. Hành vi ngày 12/03/2026 được đề xác định thuộc "
        "khoản 2 Điều 150 BLHS. Một người nói Cường đã 16 tuổi theo tuổi mụ nên được xếp ngay "
        "vào khoản 1 Điều 12. Tính tuổi tròn và nêu lại căn cứ tuổi, loại tội.",
        "Cường", "2010-10-13", "2026-03-12", 150, 2, 15,
        "Tuổi mụ không phải căn cứ chọn giữa khoản 1 và khoản 2 Điều 12.",
    ),
    _case(
        "khung-toi-bac-cao",
        "Bài nhận xét tại lớp đặt khoản 3 Điều 150 BLHS làm căn cứ duy nhất về tội danh. "
        "Quỳnh sinh 02/04/2010, hành vi ngày 23/09/2026. Hãy trình bày theo thứ tự tuổi, "
        "trần khung, loại tội, kết luận về điều kiện tuổi và căn cứ cho từng bước.",
        "Quỳnh", "2010-04-02", "2026-09-23", 150, 3, 20,
        "Quỳnh thuộc nhóm từ đủ 16 tuổi. Trần 20 năm xác định loại tội theo Điều 9.",
    ),
    _case(
        "khoan-dau-chua-chac-khung-thap",
        "Tài liệu chuyên đề mô tả một tình huống thuộc khoản 1 Điều 151 BLHS ngày 06/12/2025. "
        "Phúc sinh 07/03/2011. Một người học đánh dấu đây là khung nhẹ nhất nên xếp luôn xuống nhóm thấp. "
        "Dùng mức cao nhất của khoản và tuổi của Phúc để sửa.",
        "Phúc", "2011-03-07", "2025-12-06", 151, 1, 12,
        "Vị trí khoản đầu tiên trong điều luật không quyết định loại tội.",
    ),
    _case(
        "khong-dung-muc-thap-nhat",
        "Hồ sơ giả định khoản 3 Điều 151 BLHS có hiệu lực ở ngày thực hiện 06/01/2026. "
        "Nhân sinh 25/01/2010. Người tóm lược bỏ mất tù chung thân và chỉ ghi mức 18 năm là mức mở đầu. "
        "Khôi phục mức cao nhất rồi giải đúng loại tội và điều kiện tuổi của Nhân.",
        "Nhân", "2010-01-25", "2026-01-06", 151, 3, "life",
        "Mức mở đầu của khung không dùng để phân loại. Việc nêu tù chung thân chỉ nhằm xác định loại tội.",
    ),
    _case(
        "lam-nhuc-qua-nhom-lop",
        "Bài tập đặt việc xúc phạm nghiêm trọng trong nhóm lớp vào ngày 14/06/2025 và giả định "
        "thuộc khoản 1 Điều 155 BLHS. Người thực hiện Bảo sinh 13/06/2009. Khung không có tù giam. "
        "Bài giải cần phân loại và xét tuổi mà không suy thêm tình tiết.",
        "Bảo", "2009-06-13", "2025-06-14", 155, 1, 3,
        "Khoản này có cảnh cáo, phạt tiền hoặc cải tạo không giam giữ. Áp dụng điểm a khoản 1 Điều 9.",
        sanction="cải tạo không giam giữ đến 3 năm",
    ),
    _case(
        "khong-lay-tuoi-trong-anh-the",
        "Tình huống ngày 27/07/2025 được giả định đủ dấu hiệu khoản 3 Điều 155 BLHS. "
        "Hà sinh 02/02/2010, còn ảnh thẻ cũ ghi năm vào lớp. Hãy tính theo thông tin sinh của Hà, "
        "xác định loại tội và kết luận điều kiện tuổi.",
        "Hà", "2010-02-02", "2025-07-27", 155, 3, 5,
        "Tuổi khi chụp ảnh hoặc vào lớp không phải tuổi tại thời điểm sự việc.",
    ),
    _case(
        "cai-tao-dai-hon-tu-giam",
        "Vụ việc vu khống ngày 18/08/2024 của Đan đã được giả định theo khoản 1 Điều 156 BLHS. "
        "Đan sinh 09/05/2007. Đọc khung có phạt tiền, cải tạo không giam giữ tối đa 2 năm và tù tối đa "
        "1 năm. Có phải cộng hai thời hạn không? Kết luận loại tội và mốc tuổi.",
        "Đan", "2007-05-09", "2024-08-18", 156, 1, 1,
        "Các hình phạt chính trong khung là lựa chọn thay thế. Khung có tù đến 1 năm ở ngưỡng điểm a khoản 1 Điều 9.",
        sanction="1 năm tù trong phương án tù giam",
    ),
    _case(
        "vu-viec-va-ngay-thu-hoi",
        "Vật chứng một vụ cướp tài sản được thu hồi vào tháng 9. Tuấn sinh 30/08/2011, "
        "có hành vi ngày 27/08/2025. Tình huống ấn định khoản 2 Điều 168 BLHS. "
        "Người học dùng ngày thu hồi để tính Tuấn 14 tuổi. Kiểm tra lại tuổi và phân loại.",
        "Tuấn", "2011-08-30", "2025-08-27", 168, 2, 15,
        "Ngày thu hồi vật chứng không dời thời điểm thực hiện hành vi sang sau sinh nhật.",
    ),
    _case(
        "khung-so-voi-vi-du-minh-hoa",
        "Bài tập của My ghi khoản 3 Điều 169 BLHS cho tình huống ngày 02/10/2024. "
        "My sinh 03/09/2010. Slide giảng có ví dụ chung cho tội này với khung khác. "
        "Chọn khoản làm căn cứ, xác định loại tội và đánh giá tuổi của My.",
        "My", "2010-09-03", "2024-10-02", 169, 3, 18,
        "Khung của bài là khoản 3. Mức cao nhất 18 năm vượt mốc 15 năm của Điều 9.",
    ),
    _case(
        "ngay-thuc-hien-va-ngay-nguoi-khac-biet",
        "Hoàng sinh 04/04/2010. Trong đề về khoản 2 Điều 170 BLHS, Hoàng thực hiện hành vi "
        "ngày 05/08/2025, người giám hộ được báo sau sinh nhật năm sau. Hỏi riêng tuổi của Hoàng "
        "để xét TNHS và loại tội theo khoản 2.",
        "Hoàng", "2010-04-04", "2025-08-05", 170, 2, 10,
        "Sự kiện thông báo cho người giám hộ không làm đổi tuổi tại thời điểm thực hiện hành vi.",
    ),
    _case(
        "chi-khung-cua-muc-truy-to",
        "Bản ghi để thảo luận ghi Na sinh 11/12/2010, hành vi ngày 10/12/2024. "
        "Tình tiết đã được coi là thuộc khoản 3 Điều 171 BLHS. Một người giải chọn cách "
        "lấy 2024 trừ 2010 và bỏ phần ngày tháng. Hãy sửa tuổi, phân loại và kết luận.",
        "Na", "2010-12-11", "2024-12-10", 171, 3, 15,
        "Hiệu hai năm là 14 nhưng ngày thực hiện đến trước sinh nhật. Trừ một năm khi tính tuổi tròn.",
    ),
    _case(
        "hai-ban-ghi-nhan-tuoi",
        "Trong tình huống trộm cắp thuộc khoản 3 Điều 173 BLHS, Đức sinh 14/11/2009 và "
        "thực hiện hành vi ngày 15/11/2025. Biên bản tóm tắt ghi Đức 15 tuổi do chép tuổi "
        "trên thẻ cũ. Dùng dữ kiện chính xác của đề để tính tuổi và phân loại.",
        "Đức", "2009-11-14", "2025-11-15", 173, 3, 15,
        "Ngày hành vi đã qua sinh nhật 16. Tuổi ghi từ giấy tờ cũ không làm đổi nhóm tuổi.",
    ),
    _case(
        "loi-nham-giua-hai-toi-chiem-doat",
        "Trong câu hỏi đối chiếu các tội chiếm đoạt, Nam chỉ được yêu cầu giải trường hợp "
        "lừa đảo thuộc khoản 3 Điều 174 BLHS ngày 07/04/2026. Nam sinh 04/08/2010. "
        "Nhóm học định suy từ một điều khác trong danh sách Điều 12 vì đều xâm phạm quyền sở hữu. "
        "Tự xác định khung, loại tội và điều kiện tuổi.",
        "Nam", "2010-08-04", "2026-04-07", 174, 3, 15,
        "Việc hai hành vi xâm phạm cùng loại quyền không làm danh mục Điều 12 bao gồm Điều 174.",
    ),
    _case(
        "noi-dung-boi-thuong-va-khung-toi",
        "Giáo viên đưa bài về lạm dụng tín nhiệm chiếm đoạt tài sản theo khoản 4 Điều 175 BLHS. "
        "Mơ sinh 18/12/2008 và thực hiện hành vi ngày 17/12/2024. Bài chỉ hỏi về điều kiện tuổi "
        "và loại tội. Trình bày sao cho không lẫn với tiền bồi thường nêu ở phần sau của đề.",
        "Mơ", "2008-12-18", "2024-12-17", 175, 4, 20,
        "Mức bồi thường không tham gia xác định loại tội tại Điều 9 hay danh sách tại Điều 12.",
    ),
    _case(
        "muc-cao-nhat-bang-bay-ban-moi",
        "Tình huống pháp luật ngày 03/09/2025 đã ấn định khoản 1 Điều 248 BLHS theo văn bản đang có hiệu lực. "
        "Sơn sinh 22/01/2010. Bài giải nháp viết khoảng 3 đến 7 năm nên gộp cả hai loại tội có mốc 3 và 7. "
        "Chốt một loại duy nhất và điều kiện tuổi.",
        "Sơn", "2010-01-22", "2025-09-03", 248, 1, 7,
        "Dùng mức cao nhất là 7 năm của bản áp dụng sau 01/07/2025. Mỗi khung chỉ được phân vào một loại.",
    ),
    _case(
        "duong-bien-muoi-bon-ky-he",
        "Bài ôn kỳ hè xét khoản 2 Điều 249 BLHS trong phiên bản có hiệu lực vào ngày 20/08/2026. "
        "Oanh sinh 20/08/2012. Tình huống cho rằng các điều kiện khác đã đủ. "
        "Hãy đối chiếu ngưỡng đúng ngày sinh nhật với loại tội theo khung.",
        "Oanh", "2012-08-20", "2026-08-20", 249, 2, 10,
        "Khung áp dụng đã được đề xác định. Kiểm tra ngày đủ 14 tuổi và hai yếu tố của khoản 2 Điều 12.",
    ),
    _case(
        "thay-bang-tai-lieu-sau-sua-doi",
        "Học kỳ bắt đầu sau khi BLHS được sửa đổi. Câu hỏi dùng khoản 4 Điều 250 cho hành vi "
        "ngày 12/07/2025 của Hiếu, sinh 12/07/2009. Tài liệu cũ của nhóm có nhắc tử hình. "
        "Dùng đúng mức cao nhất của bản đang áp dụng, phân loại và xác định điều kiện tuổi.",
        "Hiếu", "2009-07-12", "2025-07-12", 250, 4, "life",
        "Bản có hiệu lực từ 01/07/2025 quy định 20 năm tù hoặc tù chung thân tại khoản này.",
    ),
    _case(
        "phieu-danh-gia-mot-dieu-kien",
        "Phiếu phản biện ghi Hạnh sinh 29/05/2012, hành vi ngày 30/06/2026 được ấn định theo "
        "khoản 2 Điều 252 BLHS. Hãy nhận xét riêng ô điều kiện tuổi và ô phân loại trước khi lớp "
        "thảo luận những yếu tố TNHS khác.",
        "Hạnh", "2012-05-29", "2026-06-30", 252, 2, 10,
        "Phiếu mới xét điều kiện tuổi dựa vào ngày đã qua sinh nhật 14, loại tội và danh mục.",
    ),
    _case(
        "so-danh-muc-voi-toi-lien-quan",
        "Bài đọc đặt một tình huống thuộc khoản 2 Điều 256 BLHS vào ngày 01/12/2025. "
        "Yến sinh 16/10/2010. Một bạn thấy danh sách tuổi có nhiều điều trong chương về ma túy "
        "nên muốn áp dụng theo chương. Hãy đối chiếu đúng điều luật và loại tội.",
        "Yến", "2010-10-16", "2025-12-01", 256, 2, 15,
        "Điều 12 liệt kê từng điều. Tên chương chỉ giúp tra cứu văn bản.",
    ),
    _case(
        "tuoi-khi-xay-ra-tai-nan",
        "Sau một vụ giao thông ngày 04/12/2024, lớp dùng điều khoản giả định là khoản 3 Điều 260 BLHS. "
        "Người được hỏi là Đạt, sinh 03/12/2008. Có người nhầm tuổi lái xe hợp lệ với tuổi chịu TNHS. "
        "Phân loại tội và kết luận tuổi của Đạt theo điều khoản đúng.",
        "Đạt", "2008-12-03", "2024-12-04", 260, 3, 15,
        "Điều kiện về giấy phép lái xe và điều kiện tuổi chịu TNHS phục vụ hai phép đối chiếu khác nhau.",
    ),
    _case(
        "vai-tro-to-chuc-va-tran-toi",
        "Câu hỏi cho Vân sinh 08/02/2010. Hành vi ngày 08/11/2024 đã được xác định là của người tổ chức "
        "theo khoản 2 Điều 265 BLHS. Người học tra nhầm điều về người đua. Dùng khung của người tổ chức, "
        "tính tuổi và kết luận đối chiếu Điều 12.",
        "Vân", "2010-02-08", "2024-11-08", 265, 2, 10,
        "Phân tích theo vai trò và khoản đề đã xác định. Mức phạt tiền thay thế không cộng vào trần tù.",
    ),
    _case(
        "ngay-truoc-sinh-nhat-trong-ho-so-giam-ho",
        "Trong bài về đua xe trái phép, phiếu thực hành lấy khoản 4 Điều 266 BLHS cho hành vi "
        "ngày 20/04/2025 của Thư. Thư sinh 21/04/2011 và hồ sơ giám hộ có xác nhận sinh nhật "
        "vào ngày hôm sau. Xác định loại tội, tuổi và ngưỡng áp dụng cho người thực hiện.",
        "Thư", "2011-04-21", "2025-04-20", 266, 4, 20,
        "Thư mới 13 tuổi tại ngày thực hiện. Mức cao nhất 20 năm vẫn dùng để phân loại tội.",
    ),
    _case(
        "phat-tien-trong-khung-cong-nghe",
        "Bài tập pháp luật số ghi Song sinh 19/09/2009 và hành vi ngày 29/08/2025, thuộc khoản 2 Điều 286 BLHS. "
        "Khung có phạt tiền hoặc tù. Một bạn tính trần bằng cách ghép phần tiền với trần tù. "
        "Xác định loại tội và kết luận điều kiện tuổi của Song.",
        "Song", "2009-09-19", "2025-08-29", 286, 2, 7,
        "Phạt tiền là hình phạt thay thế trong khung. Mức tù cao nhất vẫn là 7 năm.",
    ),
    _case(
        "quy-doi-tuoi-theo-ngay-cu-the",
        "Đề thi luật công nghệ ấn định khoản 1 Điều 289 BLHS cho việc của Tùng. "
        "Tùng sinh 25/12/2009, ngày cần xét 26/12/2025. Một nhận xét viện dẫn điều luật có nhiều "
        "khung với mức khác nhau. Chọn căn cứ theo đúng dấu hiệu đề giả định và xét tuổi.",
        "Tùng", "2009-12-25", "2025-12-26", 289, 1, 5,
        "Dùng khoản 1 theo đề, còn tuổi từ đủ 16 làm căn cứ chọn khoản 1 Điều 12.",
    ),
    _case(
        "tuoi-trong-ngay-chuyen-tien",
        "Ở bài tập về chiếm đoạt qua phương tiện điện tử, đề đặt ngày hành vi là 02/09/2026, "
        "thuộc khoản 4 Điều 290 BLHS. Châu sinh 30/08/2012. Người chấm thử ghi nhầm tuổi theo ngày "
        "tháng trước đó trong một bản ghi khác. Phân loại và tính tuổi ở ngày đề xác định.",
        "Châu", "2012-08-30", "2026-09-02", 290, 4, 20,
        "Căn cứ tuổi là ngày thực hiện trong đề. Cách thức thanh toán không tham gia phép tính tuổi.",
    ),
    _case(
        "chan-nguong-tai-nan-khong-xay-ra",
        "Trong đề tình huống, sự việc giao thông ngày 30/03/2026 đã được chặn trước hậu quả và "
        "được giả định thuộc khoản 4 Điều 260 BLHS. Ngọc sinh 30/03/2010. "
        "Hãy chỉ ra mốc tuổi và loại tội trong khung đề đã chọn, kể cả khi không có hậu quả thực tế.",
        "Ngọc", "2010-03-30", "2026-03-30", 260, 4, 1,
        "Đề cố định khoản 4. Khung thực tế của khoản và tuổi đúng ngày sinh nhật quyết định hai cách đối chiếu.",
        validation=True,
    ),
    _case(
        "doi-chieu-nguong-cua-cong-trinh",
        "Ví dụ cho lớp về Điều 303 BLHS lấy khoản 1 làm khung giả định. "
        "Thiện sinh 15/11/2010. Sự việc ngày 02/10/2025. "
        "Người học định dùng mức cao nhất của cả điều. Hãy giải theo khoản 1 và xác định tuổi Thiện.",
        "Thiện", "2010-11-15", "2025-10-02", 303, 1, 12,
        "Dữ kiện duy nhất về khung là khoản 1. Mức 12 năm và việc Điều 303 có trong danh mục cùng cần được đối chiếu.",
        validation=True,
    ),
    _case(
        "tuoi-nguoi-su-dung-giay-to-gia",
        "Một bài đọc về sử dụng giấy tờ giả giả định khoản 2 Điều 341 BLHS áp dụng khi Bằng "
        "thực hiện hành vi ngày 24/02/2025. Hồ sơ hộ tịch ghi Bằng sinh 25/02/2009. "
        "Hãy dùng ngày này thay cho tuổi khai miệng, phân loại tội và kết luận về tuổi.",
        "Bằng", "2009-02-25", "2025-02-24", 341, 2, 5,
        "Bằng còn 15 tuổi và Điều 341 không nằm trong danh mục khoản 2 Điều 12.",
        validation=True,
    ),
    _row(
        "xung-dot-hai-khoan-co-khung-khac",
        "Uyên sinh 28/04/2011, thực hiện hành vi ngày 20/05/2026. Hai tài liệu cùng nêu Điều 287 BLHS "
        "nhưng bên kết luận cho khoản 1 và bên còn lại cho khoản 3. Đề không cho phép ưu tiên một tài liệu "
        "hay tự tìm tình tiết. Hãy hỏi dữ kiện còn thiếu và chỉ rõ vì sao hai khoản cho hai kết quả.",
        date(2026, 5, 20),
        ("BLHS2015:9", "BLHS2015:12:2", "BLHS2015:287:1", "BLHS2015:287:3"),
        (
            "Uyên đủ 15 tuổi tròn ở ngày thực hiện hành vi. Cần xác nhận khoản 1 hay khoản 3 được áp dụng "
            "hoặc bổ sung tình tiết định khung để phân giải xung đột.",
            "Khoản 1 Điều 287 BLHS 2015 có mức cao nhất 3 năm tù. Khoản 3 Điều 287 BLHS 2015 có mức cao nhất 12 năm tù. "
            "Theo Điều 9 BLHS 2015, hai khung lần lượt thuộc loại ít nghiêm trọng và rất nghiêm trọng.",
            "Điều 287 có trong danh mục khoản 2 Điều 12 BLHS 2015. Khung khoản 1 chưa đạt ngưỡng, "
            "khung khoản 3 đạt ngưỡng xét tuổi. Kết luận cuối cần căn cứ vào khoản được xác nhận.",
        ),
        {"action": "clarify", "numeric": [], "numeric_required": False},
        validation=True,
    ),
]
