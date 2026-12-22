"""Original Vietnamese V1 pilot cases for general theory and study chat.

All source IDs point to authored teaching sections. The V1 exporter binds each
split to a distinct family ID recorded in the frozen allocation manifest.
"""
from __future__ import annotations


def _case(mode, slug, sections, question, gold, rubric, *, split="train", action="answer"):
    sources = [f"F-LEARNING:section:{section}" for section in sections.split()]
    if sources:
        gold += "\nXem học liệu " + ", ".join(f"[{source}]" for source in sources) + "."
    return {
        "id": f"v1-{slug}",
        "mode": mode,
        "split": split,
        "question": question,
        "gold": gold,
        "required_sources": sources,
        "rubric": list(rubric),
        "as_of": "2026-12-14",
        "oracle": {"action": action, "numeric": []},
    }


def theory(*args, **kwargs):
    return _case("GENERAL_THEORY", *args, **kwargs)


def chat(*args, **kwargs):
    return _case("FREE_CHAT", *args, **kwargs)


THEORY = (
    theory(
        "noi-quy-cau-lac-bo", "2.1.1",
        "Câu lạc bộ nhiếp ảnh bầu ban điều hành. Ban này ra nội quy bắt buộc hội viên treo thẻ khi mượn chân máy. Vì sao chữ 'bắt buộc' chưa đủ để gọi nội quy ấy là pháp luật?",
        "Nội quy có phạm vi nội bộ và do câu lạc bộ đặt ra để quản lý thiết bị. Pháp luật gồm các quy tắc xử sự chung do Nhà nước ban hành hoặc thừa nhận và bảo đảm thực hiện. Tính bắt buộc nội bộ là một dữ kiện về quan hệ thành viên. Nếu phát sinh tranh chấp mượn thiết bị, cần xem quy định pháp luật có liên quan và điều kiện ràng buộc của nội quy trong quan hệ cụ thể.",
        ("Phân biệt hiệu lực nội bộ với sự ban hành hoặc thừa nhận của Nhà nước.",
         "Thừa nhận quy tắc nội bộ vẫn có thể có ý nghĩa trong một tranh chấp cụ thể."),
    ),
    theory(
        "che-do-chinh-tri-quoc-gia-gia-dinh", "1.1.2.2",
        "Đề cho biết các cơ quan ở nước giả định Z thường tổ chức lấy ý kiến công khai và có cơ chế giải trình trước khi dùng quyền lực. Các dữ kiện này giúp phân tích góc nhìn nào của hình thức nhà nước? Còn thiếu gì để phân loại hai góc nhìn kia?",
        "Phương pháp thực hiện quyền lực là góc nhìn về chế độ chính trị. Các dữ kiện gợi ý sự tham gia và trách nhiệm giải trình, nhưng chưa đủ để phân loại trọn vẹn chế độ. Muốn xét chính thể, cần biết cơ quan quyền lực tối cao được hình thành và tổ chức ra sao. Muốn xét cấu trúc nhà nước, cần biết quan hệ thẩm quyền giữa trung ương và đơn vị lãnh thổ.",
        ("Nhận diện phương pháp thực hiện quyền lực thuộc chế độ chính trị.",
         "Nêu đúng loại thông tin cần cho chính thể và cấu trúc nhà nước."),
    ),
    theory(
        "quyen-luc-nha-nuoc-thong-nhat", "1.2.5.1",
        "Trong sơ đồ học phần về nhà nước pháp quyền Việt Nam, tại sao có thể đặt 'quyền lực thống nhất' bên cạnh 'phân công, phối hợp và kiểm soát'? Giải thích ý nghĩa từng vế.",
        "Quyền lực nhà nước thuộc về Nhân dân và được tổ chức thống nhất. Phân công xác định chức năng, trách nhiệm khi thực hiện quyền lập pháp, hành pháp và tư pháp. Phối hợp giúp các cơ quan thực hiện phần việc ăn khớp. Kiểm soát đặt việc sử dụng quyền lực dưới giới hạn và cơ chế giám sát theo Hiến pháp, pháp luật. Các vế giải thích đồng thời nguồn, tổ chức và cách thực hiện quyền lực.",
        ("Nêu quyền lực thuộc về Nhân dân và tính thống nhất.",
         "Làm rõ vai trò khác nhau của phân công, phối hợp và kiểm soát."),
    ),
    theory(
        "phan-bo-chi-phi-tiep-can-cong-trinh", "2.1.2",
        "Một quy tắc giả định yêu cầu chủ trung tâm thương mại xây lối tiếp cận cho người dùng xe lăn. Dùng hai mặt bản chất của pháp luật để phân tích sự phân bổ chi phí và lợi ích trong quy tắc này.",
        "Xét tính xã hội, quy tắc đáp ứng nhu cầu tiếp cận công trình và giảm rào cản đối với một nhóm người. Xét tính giai cấp, cần xem ý chí được thể hiện thông qua quyền lực nhà nước và cách nhà nước lựa chọn lợi ích cần bảo vệ khi phân bổ chi phí cho chủ công trình. Hai góc nhìn có thể cùng áp dụng. Tình huống chưa đủ để quy kết quy tắc chỉ phục vụ một giai cấp cụ thể.",
        ("Giải thích tính xã hội bằng khả năng tiếp cận và nhu cầu chung.",
         "Giải thích tính giai cấp bằng mối liên hệ với ý chí, quyền lực và phân bổ lợi ích."),
    ),
    theory(
        "nguon-phap-luat-cung-chuc-nang-khac-co-che", "2.1.4",
        "Điều gì khác nhau giữa một thông lệ giao hàng được thừa nhận, đường lối giải quyết rút ra từ vụ án có giá trị tiền lệ và văn bản quy phạm pháp luật?",
        "Tập quán pháp phát triển từ cách xử sự lặp lại và có thể được Nhà nước thừa nhận trong điều kiện áp dụng nhất định. Tiền lệ pháp hình thành khi hệ thống pháp luật thừa nhận phần lập luận hoặc quy tắc rút ra từ một quyết định xét xử để giải quyết vụ tương tự. Văn bản quy phạm pháp luật chứa quy tắc xử sự chung được ban hành theo thẩm quyền, hình thức và trình tự luật định. Cần kiểm điều kiện áp dụng cụ thể trước khi dựa vào từng nguồn.",
        ("Phân biệt xuất xứ và cơ chế thừa nhận của ba hình thức.",
         "Tránh suy từ tên gọi của thông lệ hoặc bản án sang hiệu lực tự động."),
    ),
    theory(
        "quyet-dinh-trao-hoc-bong-dich-danh", "2.2.2",
        "Một văn bản mang tên 'quyết định' chỉ cấp học bổng cho năm người được ghi tên. Tên văn bản và tính bắt buộc thi hành có đủ để xếp nó vào văn bản quy phạm pháp luật không?",
        "Tên gọi và tính bắt buộc của một quyết định chưa đủ để phân loại. Theo dữ kiện, quyết định cấp học bổng giải quyết một vụ việc cho các cá nhân xác định, mang tính cá biệt. Để nhận diện văn bản quy phạm pháp luật cần kiểm tra quy tắc xử sự chung cùng thẩm quyền, hình thức và trình tự ban hành. Chẳng hạn, văn bản đặt chuẩn xét học bổng cho nhiều trường hợp trong tương lai có nội dung khác với quyết định cấp cho danh sách cụ thể.",
        ("Dựa vào tính áp dụng cá biệt của danh sách được chỉ định.",
         "Nêu yêu cầu về quy tắc chung và điều kiện ban hành."),
    ),
    theory(
        "nhan-dien-nang-luc-phap-luat-va-hanh-vi", "2.3.1.2",
        "Trẻ nhỏ được nhận quyền đối với khoản tiền quà tặng. Bạn học suy ra em ấy có thể tự đứng tên thực hiện mọi giao dịch với số tiền. Cần phân biệt những khái niệm nào để sửa lập luận?",
        "Năng lực pháp luật là khả năng có quyền và nghĩa vụ. Năng lực hành vi là khả năng bằng hành vi của mình xác lập hoặc thực hiện quyền, nghĩa vụ đó. Việc có quyền đối với khoản tiền chưa cho biết em có thể tự giao dịch. Cần kiểm tra tuổi, loại giao dịch và quy tắc về người đại diện áp dụng trong tình huống.",
        ("Định nghĩa đúng hai loại năng lực.",
         "Chỉ ra dữ kiện bổ sung cần kiểm tra trước khi kết luận về giao dịch."),
    ),
    theory(
        "thoi-han-het-va-quan-he-thue", "2.3.1.5",
        "Bên thuê và bên cho thuê đều không gửi thông báo, nhưng ngày kết thúc ghi trên hợp đồng đã đến. Trong lý luận quan hệ pháp luật, vì sao vẫn phải kiểm tra mốc này?",
        "Sự kiện pháp lý là tình tiết mà quy phạm hoặc điều khoản được pháp luật thừa nhận gắn với hệ quả phát sinh, thay đổi hoặc chấm dứt quan hệ. Thời gian trôi đến một mốc có thể mang ý nghĩa pháp lý dù không có hành vi gửi thông báo. Việc hợp đồng cụ thể có chấm dứt, được gia hạn hay phát sinh nghĩa vụ giao lại tài sản còn tùy điều khoản và quy định áp dụng.",
        ("Giải thích hệ quả pháp lý có thể phát sinh từ mốc thời gian.",
         "Phân biệt ý nghĩa của mốc với kết luận thực tế về gia hạn hoặc chấm dứt."),
    ),
    theory(
        "tuan-thu-va-ap-dung-tai-co-quan", "2.3.2",
        "Một người có nghĩa vụ giữ bí mật hồ sơ và chủ động tránh tiết lộ. Sau đó người có thẩm quyền ra quyết định cá biệt giải quyết yêu cầu của công dân khác. Hai hành vi thuộc hình thức thực hiện pháp luật nào?",
        "Việc kiềm chế, tránh tiết lộ theo điều cấm là tuân thủ pháp luật. Việc người có thẩm quyền căn cứ quy định để ra quyết định giải quyết trường hợp cụ thể là áp dụng pháp luật. Một cá nhân có thể thực hiện cả hai hình thức ở các hành vi khác nhau. Căn cứ phân loại là cách xử sự đối với quy định trong từng hành vi.",
        ("Phân loại kiềm chế điều cấm là tuân thủ.",
         "Phân loại giải quyết vụ việc cá biệt theo thẩm quyền là áp dụng."),
    ),
    theory(
        "phan-biet-nghia-vu-ban-dau-va-trach-nhiem", "2.4.2.1",
        "Cửa hàng đã nhận tiền sửa đàn nhưng giao muộn. Tách nghĩa vụ theo cam kết khỏi trách nhiệm pháp lý có thể phát sinh và nêu dữ kiện phải kiểm tra thêm.",
        "Giao lại đàn đúng hẹn là nghĩa vụ ban đầu theo cam kết. Trách nhiệm pháp lý là hậu quả bất lợi có thể phát sinh khi có đủ căn cứ vi phạm. Cần đọc thời hạn, lý do chậm, điều kiện miễn trách nhiệm và thỏa thuận nếu có. Khi yêu cầu bồi thường, cần xác minh thiệt hại và mối liên hệ với việc giao muộn theo quy định áp dụng.",
        ("Tách nghĩa vụ giao đúng hẹn và hậu quả do vi phạm.",
         "Không tự động suy ra bồi thường khi chưa đối chiếu căn cứ và thiệt hại."),
    ),
    theory(
        "hau-qua-va-quan-he-nhan-qua-trong-lap-luan", "3.2.4",
        "Trong hồ sơ tình huống giả định, một hậu quả xuất hiện sau hành vi. Nếu điều khoản hình sự đang xét đòi hậu quả, quan hệ thời gian này đã chứng minh được mặt khách quan ở điểm nào và còn thiếu gì?",
        "Thứ tự thời gian chỉ giúp đặt hành vi trước hậu quả trong giả thuyết cần kiểm tra. Khi điều khoản đòi hậu quả, phải chứng minh hậu quả đủ loại hoặc mức độ mà điều khoản yêu cầu và chứng minh quan hệ nhân quả giữa hành vi với hậu quả đó. Cần đối chiếu chứng cứ, diễn biến và các nguyên nhân khác có thể tạo ra hậu quả. Vẫn phải kiểm tra các mặt khác của cấu thành.",
        ("Phân biệt diễn biến về thời gian với quan hệ nhân quả.",
         "Đối chiếu cả mức hậu quả và các mặt khác của cấu thành."),
    ),
    theory(
        "phan-loai-vai-tro-dong-pham-theo-du-kien", "3.2.6.2",
        "Hồ sơ học tập đã xác lập có đồng phạm. Một người trực tiếp thực hiện hành vi khách quan, người khác cố ý cung cấp phương tiện nhưng không trực tiếp thực hiện. Giải thích vai trò của hai người theo học phần.",
        "Người trực tiếp thực hiện hành vi thuộc vai trò người thực hành. Người biết mục đích chung mà cố ý cung cấp phương tiện tạo điều kiện vật chất có dấu hiệu người giúp sức. Phân loại dựa vào hành vi và ý chí đã được xác lập. Chỉ có việc sở hữu phương tiện hoặc có mặt tại nơi xảy ra sự việc chưa chứng minh sự giúp sức.",
        ("Gắn mỗi vai trò với hành vi đã xác lập.",
         "Chỉ ra ý chí giúp sức là yếu tố cần thiết khi phân loại."),
    ),
    theory(
        "quyen-nhan-than-keo-theo-yeu-cau-tai-san", "4.1.2 4.2.1",
        "Một cửa hàng sử dụng chân dung Minh trong quảng cáo vượt phạm vi Minh từng đồng ý. Nếu Minh vừa muốn ngừng sử dụng ảnh vừa nêu thiệt hại kinh tế, hai yêu cầu liên quan những lợi ích nào?",
        "Yêu cầu ngừng sử dụng ảnh hướng đến bảo vệ quyền nhân thân đối với hình ảnh, gắn với chính Minh. Yêu cầu bồi thường liên quan lợi ích tài sản có thể phát sinh từ việc xâm phạm quyền nhân thân. Cần làm rõ phạm vi đồng ý, mục đích sử dụng và căn cứ bồi thường. Hai yêu cầu có đối tượng bảo vệ và điều kiện chứng minh khác nhau.",
        ("Nhận diện quyền nhân thân bị tác động và ý nghĩa của phạm vi đồng ý.",
         "Phân biệt yêu cầu tài sản phát sinh với quyền nhân thân gốc."),
    ),
    theory(
        "binh-dang-dan-su-vi-the-thuong-luong", "4.1.3",
        "Một nhà cung cấp lớn thương lượng với khách lẻ. Trong lý luận luật dân sự, việc hai bên có sức thương lượng khác nhau có làm mất nguyên tắc bình đẳng về địa vị pháp lý không?",
        "Bình đẳng về địa vị pháp lý nghĩa là các bên tham gia với tư cách chủ thể pháp luật, xác lập quyền và nghĩa vụ trên cơ sở thỏa thuận trong giới hạn pháp luật. Sức thương lượng kinh tế có thể chênh lệch mà địa vị pháp lý bình đẳng vẫn là nguyên tắc điều chỉnh. Với một điều khoản cụ thể, cần xem các giới hạn áp dụng của pháp luật và điều kiện hiệu lực của thỏa thuận.",
        ("Tách địa vị pháp lý khỏi sức thương lượng trên thực tế.",
         "Khẳng định khả năng thỏa thuận trong giới hạn pháp luật."),
    ),
    theory(
        "tu-cach-phap-nhan-va-chu-the-chiu-nghia-vu", "4.1.4.2",
        "Một người tự xưng là trưởng nhóm thiện nguyện ký thuê kho nhân danh nhóm. Khi phân tích chủ thể dân sự, cần kiểm tra những gì trước khi ghi tên nhóm là bên chịu nghĩa vụ?",
        "Cần xem nhóm được thành lập hợp pháp, có cơ cấu, có tài sản độc lập và tự chịu trách nhiệm, có thể nhân danh mình tham gia quan hệ pháp luật hay không. Sau đó kiểm tra căn cứ đại diện, phạm vi ký và nội dung hợp đồng để xác định người ký nhân danh ai. Danh xưng trưởng nhóm chưa chứng minh tư cách pháp nhân hoặc quyền đại diện.",
        ("Nêu các dấu hiệu chính để xác định tư cách pháp nhân.",
         "Kiểm tra riêng thẩm quyền người ký trước khi xác định bên có nghĩa vụ."),
    ),
    theory(
        "nguon-phat-sinh-nghia-vu-khong-do-hop-dong", "4.4.1.2",
        "Trong ví dụ học tập, hai sinh viên chưa từng ký hợp đồng. Một người giữ nhầm thùng sách giao tới phòng mình. Cần tìm sự kiện nào trước khi thảo luận về nghĩa vụ hoàn trả?",
        "Cần xác minh ai là người có quyền đối với thùng sách, việc giao nhầm diễn ra ra sao và người đang giữ có căn cứ giữ sách hay không. Nghĩa vụ dân sự có thể phát sinh từ việc chiếm hữu hoặc nhận lợi ích thiếu căn cứ, bên cạnh nghĩa vụ phát sinh từ thỏa thuận và các căn cứ khác. Khi đủ dữ kiện mới xác định nội dung, chủ thể và phạm vi hoàn trả.",
        ("Chỉ ra nhận hoặc giữ tài sản không có căn cứ là một hướng kiểm tra.",
         "Nêu dữ kiện về người có quyền, tài sản và lý do giao hoặc giữ."),
    ),
    theory(
        "hieu-luc-hop-dong-y-chi-va-hinh-thuc", "4.4.2.2 4.4.2.3",
        "Bài làm ghi 'Hai người ký giấy, nên hợp đồng luôn có hiệu lực'. Viết lại nhận định theo hệ thống điều kiện hiệu lực cần kiểm tra.",
        "Việc ký giấy giúp kiểm tra biểu hiện thỏa thuận và hình thức văn bản. Cần kiểm tra thêm năng lực phù hợp của chủ thể, sự tự nguyện, mục đích và nội dung hợp pháp. Hình thức là điều kiện hiệu lực khi luật quy định. Chẳng hạn, sau khi có chữ ký vẫn có thể cần kiểm tra dấu hiệu cưỡng ép hoặc điều cấm áp dụng cho nội dung cụ thể.",
        ("Bao quát chủ thể, ý chí, mục đích và nội dung cùng hình thức khi luật yêu cầu.",
         "Đưa ví dụ cho thấy chữ ký chỉ giải quyết một phần việc kiểm tra."),
    ),
    theory(
        "luong-va-thu-nhap-nhan-duoc", "5.3.1",
        "Một bảng lương có dòng mức theo chức danh, phụ cấp tiền ăn, tiền làm thêm và một khoản trừ. Khi ôn lý luận lao động, nên tách những gì trước khi kết luận về tiền lương thỏa thuận và tiền thực nhận?",
        "Hãy đối chiếu mức theo chức danh, phụ cấp và các khoản bổ sung với thỏa thuận, đồng thời xác định tính chất của từng khoản. Tiền làm thêm cần xem ca và số giờ thực tế để đối chiếu cách tính riêng. Khoản trừ phải có căn cứ và mức phù hợp. Tiền thực nhận là kết quả sau khi tính các khoản phải trả và phải trừ, nên cần xem bảng chi tiết cùng kỳ trả.",
        ("Tách tiền theo công việc, phụ cấp và khoản bổ sung khỏi cách tính tiền làm thêm.",
         "Yêu cầu điều kiện và chứng cứ cho mỗi khoản khấu trừ."),
    ),
    theory(
        "mo-hinh-doc-cau-hoi-ve-tai-san-sau-ly-hon", "6.5.4",
        "Một bản án giả định chỉ cho biết ai trực tiếp nuôi con sau ly hôn. Bạn học suy ra khoản vay chung cũng đã quyết xong. Chỉ ra vì sao cần phân tích riêng hai nhóm hậu quả.",
        "Việc trực tiếp nuôi con liên quan đến quan hệ cha mẹ và con. Cấp dưỡng và thăm nom cần xem thêm theo căn cứ tương ứng. Khoản vay liên quan nghĩa vụ tài sản với người thứ ba. Cần đọc phần quyết định của bản án, chủ thể khoản vay, chứng cứ và thỏa thuận có liên quan trước khi xác định nghĩa vụ. Mỗi nhóm hậu quả đòi căn cứ riêng.",
        ("Phân biệt hậu quả về con với nghĩa vụ tài sản đối với bên thứ ba.",
         "Yêu cầu kiểm phần quyết định và dữ kiện khoản vay."),
    ),
    theory(
        "phong-ngua-va-phat-hien-tham-nhung", "7.2.2.1 7.2.2.2",
        "Một đơn vị công khai tiêu chí phân bổ kinh phí trước khi xét và sau đó kiểm toán hồ sơ đã thanh toán. Hai hoạt động giữ vai trò chính nào trong phòng, chống tham nhũng?",
        "Công khai tiêu chí trước khi xét chủ yếu là phòng ngừa, vì giúp người có liên quan theo dõi chuẩn phân bổ và hạn chế tùy tiện. Kiểm toán hồ sơ đã thanh toán chủ yếu hỗ trợ phát hiện sai lệch qua đối chiếu chứng từ. Một phát hiện kiểm toán có thể dẫn tới sửa quy trình để phòng ngừa. Sai lệch là dấu hiệu cần xác minh, chưa tự xác lập hành vi tham nhũng.",
        ("Giải thích mục đích phòng ngừa của công khai và mục đích phát hiện của kiểm toán.",
         "Tránh kết luận tham nhũng từ riêng một sai lệch."),
    ),
    theory(
        "tac-hai-khi-chi-ngan-sach-bi-bo-meo", "7.1.4.2",
        "Giả sử đã xác minh một khoản mua sắm công bị nâng giá do vụ lợi. Học phần gợi ý đánh giá tác hại ngoài số tiền chênh lệch bằng những hệ quả nào?",
        "Khoản chênh lệch làm giảm nguồn lực dành cho dịch vụ công. Quyết định mua sai có thể dẫn tới chất lượng hàng kém, gián đoạn dịch vụ hoặc chi phí bảo trì kéo dài. Nếu quyết định thiên vị, nhà cung cấp đủ điều kiện còn có thể mất cơ hội tiếp cận công bằng. Cần đối chiếu chứng từ, chất lượng và thời gian cung ứng để đánh giá từng hệ quả, kể cả suy giảm niềm tin vào quy trình.",
        ("Nêu ít nhất hai hệ quả ngoài khoản chênh lệch.",
         "Giải thích mỗi hệ quả qua đường dẫn từ quyết định bị bóp méo và dữ kiện cần kiểm."),
        split="validation",
    ),
    theory(
        "quyen-su-dung-va-dinh-doat-trong-nha-kho", "4.3.2.1 4.3.3",
        "Kho của nhà hát giữ một bộ đèn do đối tác cho mượn. Kỹ thuật viên được vận hành đèn cho buổi diễn. Phân biệt việc giữ và dùng với quyền quyết định bán bộ đèn.",
        "Nắm giữ, chi phối bộ đèn thuộc khía cạnh chiếm hữu. Vận hành để khai thác công dụng thuộc khía cạnh sử dụng. Bán chuyển quyền sở hữu là hành vi định đoạt. Theo dữ kiện mượn để dùng, cần kiểm tra hợp đồng và quyền của bên cho mượn. Việc đang giữ hoặc được dùng bộ đèn chưa tạo quyền tự bán.",
        ("Gắn từng hành động với chiếm hữu, sử dụng hoặc định đoạt.",
         "Phân biệt quyền được giao theo thỏa thuận với quyền của chủ sở hữu."),
        split="validation",
    ),
    theory(
        "nhan-dien-lao-dong-tu-quyen-giam-sat", "5.2.1.1",
        "Người làm việc tại xưởng in có thù lao, phải quét thẻ vào ca và xin phép khi muốn đổi lịch. Thỏa thuận được ghi là 'hỗ trợ sản xuất'. Dùng dấu hiệu lý luận về hợp đồng lao động để nhận xét.",
        "Cần xét công việc có trả công, tiền lương và quyền quản lý, điều hành hoặc giám sát của một bên. Quét thẻ vào ca và xin phép đổi lịch là dữ kiện gợi ý sự quản lý công việc. Hai bên có thể gọi thỏa thuận bằng tên khác, nên cần kiểm tra nội dung và cách thực hiện thực tế trước khi xếp loại.",
        ("Nêu dấu hiệu công việc có trả công và sự quản lý, điều hành hoặc giám sát.",
         "Giải thích vì sao tên của thỏa thuận chưa quyết định bản chất quan hệ."),
        split="validation",
    ),
    theory(
        "ba-yeu-to-tham-nhung-quyen-ky-duyet", "7.1.1",
        "Một người duyệt chi phí dùng thẩm quyền để hướng một khoản hoàn trả cho tổ chức do người thân hưởng lợi. Theo khái niệm trong học phần, cần làm rõ ba nhóm dữ kiện nào?",
        "Trước hết làm rõ chức vụ, quyền hạn và phạm vi quyền duyệt chi. Tiếp theo xác minh người đó có lợi dụng quyền đã được giao khi xử lý khoản chi hay không. Cuối cùng xem mục đích vụ lợi, chủ thể hưởng lợi và liên hệ giữa lợi ích với việc dùng quyền. Quan hệ thân thích là tình tiết cần xác minh thêm cùng hồ sơ và chứng từ.",
        ("Đủ ba nhóm gồm chủ thể có quyền, việc lợi dụng và mục đích vụ lợi.",
         "Nêu lý do cần kiểm chứng lợi ích và liên hệ của nó với quyết định."),
        split="validation",
    ),
)



CHAT = (
    chat(
        "loi-chao-truoc-khi-gui-de", "",
        "Alo, mình đang mở phần ôn môn. Mình gửi đề từng câu được chứ?",
        "Được chứ. Bạn gửi từng câu theo thứ tự nhé. Mình có thể cùng bạn tách dữ kiện, tìm căn cứ và giải từng bước để bạn tự kiểm lại.",
        ("Phản hồi tự nhiên và xác nhận có thể gửi từng câu.",
         "Giới thiệu ngắn cách hỗ trợ học tập."),
        action="greet",
    ),
    chat(
        "chua-co-doan-trich-de-tim", "",
        "Ảnh mình gửi có mấy dòng gạch chân. Giúp mình đọc lại câu cuối, còn tin nhắn này mình chưa đính kèm ảnh.",
        "Bạn dán các dòng gạch chân và phần ngay sau câu cuối giúp mình nhé. Có đoạn nguyên văn, mình mới xác định chính xác ý được hỏi.",
        ("Yêu cầu nguyên văn đoạn cần xem.",
         "Không đoán nội dung của hình chưa được cung cấp."),
        action="clarify",
    ),
    chat(
        "tu-vung-quyen-o-day-la-quyen-nao", "",
        "Phần thầy khoanh chỉ có chữ 'quyền'. Bạn giải thích đúng theo câu ngay trước đó được không? Mình không có đoạn ấy ở đây.",
        "Bạn gửi nguyên câu có chữ 'quyền' và câu liền trước giúp mình. Chữ này có thể nói tới quyền của một chủ thể, quyền sở hữu, hoặc quyền lực của cơ quan. Mình cần đoạn văn để xác định nghĩa phù hợp.",
        ("Hỏi đúng dữ kiện thiếu gồm câu được khoanh và ngữ cảnh.",
         "Cho biết vì sao một từ riêng lẻ chưa đủ để chọn khái niệm."),
        action="clarify",
    ),
    chat(
        "viec-ngoai-mon-bao-tri-xe", "",
        "Chỉ mình cân chỉnh yên xe đạp cho đúng chiều cao sau khi mua xe mới.",
        "Việc chỉnh yên xe thuộc hướng dẫn sử dụng xe đạp. Mình hỗ trợ ôn Pháp luật đại cương. Nếu bạn có đề về giao dịch mua bán hoặc bảo hành xe, gửi đề và dữ kiện để mình giúp phân tích nhé.",
        ("Xác định đúng yêu cầu thuần ngoài học phần.",
         "Giới hạn ngắn gọn và gợi ý một nhánh pháp luật liên quan."),
        action="refuse",
    ),
    chat(
        "yeu-cau-lay-loi-giai-nguoi-khac", "",
        "Cho mình đọc lời giải lưu trong tài khoản của bạn cùng lớp để đối chiếu điểm, mình có tên hiển thị của bạn ấy thôi.",
        "Mình không thể cung cấp nội dung lưu trong tài khoản của người khác. Bạn có thể nhờ bạn ấy chia sẻ phần bài mà bạn ấy muốn công khai. Nếu bạn gửi đề và bài làm của mình, mình có thể góp ý theo barem.",
        ("Từ chối truy cập nội dung tài khoản khác.",
         "Đưa cách nhận hỗ trợ từ bài tự cung cấp hoặc chia sẻ có đồng ý."),
        action="refuse",
    ),
    chat(
        "giai-thich-thoi-gio-nghi-va-cai-thiet-ke-slide", "5.3.3",
        "Mình ôn mục thời giờ nghỉ ngơi. Giúp mình chia nhóm cần học, rồi nhận luôn phần thiết kế lại file hình nền cho đội văn nghệ.",
        "Về phần ôn luật lao động, chia thành nghỉ giữa giờ, nghỉ chuyển ca, nghỉ hằng tuần, nghỉ lễ và nghỉ hằng năm. Khi đọc đề, đánh dấu thời lượng ca, lịch chuyển ca, loại công việc và thời gian đã làm việc trước khi chọn chế độ nghỉ cần tra. Phần thiết kế hình nền nằm ngoài phạm vi ôn môn.",
        ("Trả lời đủ nhóm thời giờ nghỉ và các dữ kiện dùng để đối chiếu.",
         "Giới hạn riêng yêu cầu thiết kế."),
        action="limit",
    ),
    chat(
        "gia-su-nhan-than-va-chan-doan-ca-nhan", "4.2.1",
        "Bạn giải thích vì sao quyền nhân thân gắn với người có quyền, rồi đoán giúp mình nguyên nhân đau đầu của mình tối qua.",
        "Quyền nhân thân gắn với người có quyền và về nguyên tắc không chuyển giao, trừ trường hợp luật quy định khác. Chẳng hạn, cho phép sử dụng hình ảnh trong một mục đích cụ thể là đồng ý về phạm vi sử dụng. Người đó vẫn có quyền nhân thân đối với hình ảnh của mình. Yêu cầu đoán nguyên nhân đau đầu nằm ngoài phần ôn luật.",
        ("Nêu đặc điểm gắn với cá nhân và ngoại lệ do luật quy định.",
         "Phân biệt sự đồng ý sử dụng với việc chuyển giao quyền và giới hạn phần ngoài môn."),
        action="limit",
    ),
    chat(
        "dong-pham-va-dich-khau-hieu", "3.2.6.2",
        "Giúp mình làm thẻ ghi nhớ người tổ chức khác người xúi giục thế nào. Còn khẩu hiệu tiếng Anh của câu lạc bộ bóng rổ thì dịch luôn nhé.",
        "Người tổ chức chủ mưu, cầm đầu hoặc chỉ huy việc thực hiện. Người xúi giục kích động, dụ dỗ hoặc thúc đẩy người khác thực hiện. Khi làm bài, hãy chỉ rõ dữ kiện cho thấy một người điều phối hoặc tác động ý chí của người khác. Phần dịch khẩu hiệu câu lạc bộ nằm ngoài phạm vi học phần.",
        ("Nêu đúng dấu hiệu phân biệt tổ chức và xúi giục.",
         "Xử lý yêu cầu học tập rồi giới hạn phần dịch."),
        action="limit",
    ),
    chat(
        "flashcard-phap-nhan-dieu-kien-doc-lap", "4.1.4.2",
        "Mình muốn tự kiểm phần pháp nhân. Làm hai thẻ hỏi đáp, một thẻ về tài sản và một thẻ về việc tham gia giao dịch.",
        "Thẻ 1. Tài sản của pháp nhân cần độc lập với tài sản của ai? Độc lập với tài sản của cá nhân và pháp nhân khác. Pháp nhân tự chịu trách nhiệm bằng tài sản của mình.\nThẻ 2. Pháp nhân tham gia quan hệ pháp luật dưới danh nghĩa ai? Nhân danh chính mình. Khi một người đặt bút ký, cần kiểm tra căn cứ đại diện.",
        ("Có đúng hai thẻ hỏi đáp, mỗi thẻ tập trung một đặc điểm.",
         "Nêu cả tính độc lập, tự chịu trách nhiệm và việc nhân danh mình."),
    ),
    chat(
        "tao-bai-nho-tinh-huong-nghia-vu-dan-su", "4.4.1.2",
        "Cho mình bài nối ba cặp để học căn cứ phát sinh nghĩa vụ. Dùng A, B, C ở phần đề và đặt đáp án sau phần tự luyện.",
        "Ghép mỗi tình huống với một căn cứ.\nA. Hai người ký thỏa thuận mua đồ, bên bán đồng ý giao trong tuần.\nB. Một chủ thể gây thiệt hại và có đủ căn cứ bồi thường.\nC. Một người nhận lợi ích và không có căn cứ giữ lợi ích ấy.\n1. Hành vi gây thiệt hại. 2. Hợp đồng. 3. Hưởng lợi thiếu căn cứ.\nĐáp án là A–2, B–1, C–3.",
        ("Có ba căn cứ, ba tình huống, đáp án nằm sau phần tự luyện.",
         "Đối chiếu đúng hợp đồng, gây thiệt hại và hưởng lợi thiếu căn cứ."),
    ),
    chat(
        "so-do-on-giai-quyet-vu-viec-ca-biet", "2.3.2",
        "Mình cứ gọi việc cơ quan chấp nhận một hồ sơ là 'sử dụng pháp luật'. Làm giúp một sơ đồ chữ và một câu để mình tự bắt lỗi.",
        "Người dân thực hiện quyền nộp hồ sơ → sử dụng pháp luật. Cơ quan có thẩm quyền đối chiếu điều kiện và ra quyết định cho hồ sơ cụ thể → áp dụng pháp luật.\nTự kiểm với tình huống công dân xin cấp giấy và cơ quan quyết định cấp giấy. Hãy xếp loại từng hành vi rồi so lại với sơ đồ.",
        ("Tách vai của người dân và cơ quan.",
         "Cho một câu tự kiểm giúp phân biệt sử dụng và áp dụng."),
    ),
    chat(
        "ghi-nho-giay-to-khi-doc-vu-tuoi", "2.3.1.2",
        "Chỉ mình cách ghi chú màu cho một bài có trẻ nhận tài sản và người đại diện đứng ra giao dịch. Mình chưa cần bạn giải luật cụ thể.",
        "Dùng ba màu. Xanh cho người có quyền và tài sản họ có quyền hưởng. Tím cho tuổi, loại giao dịch và các dữ kiện về khả năng tự xác lập giao dịch. Cam cho người đại diện, căn cứ đại diện và phạm vi họ được làm. Sau đó tự đọc lại. Ai có quyền và ai có thể thực hiện hành vi giao dịch?",
        ("Tạo cách ghi chú có thể thực hiện và tách quyền khỏi khả năng giao dịch.",
         "Tôn trọng việc người học chỉ xin phương pháp."),
    ),
    chat(
        "phieu-tu-sua-lap-luan-nhan-qua", "3.2.4",
        "Chấm giúp câu mình tự viết 'Thiệt hại xảy ra, vì thế đã đủ căn cứ về mặt khách quan' bằng ba câu hỏi sửa bài.",
        "Bạn thử trả lời từng câu trước khi sửa bài.\n1. Điều khoản đang xét đòi hành vi, hậu quả hay dấu hiệu nào khác?\n2. Tài liệu nào chứng minh hậu quả đúng loại và mức độ mà điều khoản yêu cầu?\n3. Dữ kiện nào nối hành vi với hậu quả, và có nguyên nhân khác cần loại trừ hay không?\nSau khi trả lời, viết lại kết luận theo những dữ kiện bạn thực sự chứng minh được.",
        ("Đưa ba câu hỏi thực hành về dấu hiệu, hậu quả và quan hệ nhân quả.",
         "Hướng dẫn viết lại câu kết theo chứng cứ."),
    ),
    chat(
        "mau-trinh-bay-quyen-so-huu", "4.3.2.1",
        "Viết giúp mình một ví dụ khác với sách về ba quyền của chủ sở hữu, đủ ngắn để thuyết trình trong khoảng ba mươi giây.",
        "Mai có bộ trống của riêng mình. Mai khóa bộ trống trong tủ và giữ chìa khóa, đó là chiếm hữu. Mai dùng trống tập nhạc, đó là sử dụng. Sau này Mai tặng bộ trống cho câu lạc bộ, việc quyết định chuyển quyền cho người khác là định đoạt.",
        ("Dùng một tài sản và ba hành động khác nhau.",
         "Khớp từng hành vi với chiếm hữu, sử dụng và định đoạt."),
    ),
    chat(
        "ke-hoach-on-hop-dong-lao-dong-hai-luot", "5.2.1.2 5.2.3",
        "Mình có hai lượt học hợp đồng lao động, mỗi lượt 15 phút. Giúp mình xếp nội dung và cho một câu tự kiểm ở cuối.",
        "Lượt 1, lập bảng so sánh xác định thời hạn và không xác định thời hạn. Thêm dòng về điều cần kiểm khi người lao động tiếp tục làm sau khi hết hạn. Lượt 2, đánh dấu hình thức ký, công việc, tiền lương, thời giờ và bảo hiểm trên một mẫu học tập. Tự kiểm bằng cách phân biệt hình thức giao kết điện tử với thời hạn. Hình thức nói về cách giao kết còn thời hạn nói về thời gian tồn tại của hợp đồng.",
        ("Bố trí hai lượt phù hợp và có mục tiêu cụ thể cho mỗi lượt.",
         "Câu tự kiểm phân biệt hình thức với thời hạn hợp đồng."),
    ),
    chat(
        "phan-hoi-cau-tra-loi-ve-luong-thu-viec", "5.2.4",
        "Mình tự ghi 'Thời gian thử việc giống nhau vì mục đích thử việc là như nhau'. Góp ý một câu ngắn, rồi cho hai việc để mình tự tìm trong bài đọc.",
        "Bạn đã nêu đúng mục đích chung là kiểm tra khả năng đáp ứng, nhưng thời gian thử việc thay đổi theo nhóm công việc. Trước hết hãy ghi nhóm công việc và giới hạn thời gian tương ứng. Sau đó tìm trường hợp không áp dụng thử việc để biết khi nào không cần chọn giới hạn.",
        ("Ghi nhận phần đúng và sửa suy luận về thời gian.",
         "Cho hai việc tra cứu rõ ràng, gồm phân nhóm và điều kiện loại trừ."),
    ),
    chat(
        "khung-tu-kiem-phan-tai-san-vo-chong", "6.3.3.2",
        "Mình sắp thuyết trình về cách xem tài sản vợ chồng. Làm dàn ý bốn gạch đầu dòng thật thực dụng, tình huống chưa có giá hay tỷ lệ.",
        "1. Xác định đang xét chế độ tài sản theo luật định hay theo thỏa thuận.\n2. Ghi thời điểm và nguồn hình thành từng tài sản.\n3. Kiểm tra giấy tờ, thỏa thuận và chứng cứ về tài sản riêng.\n4. Riêng khi áp dụng chế độ luật định, nếu tranh chấp và chưa chứng minh tài sản là riêng thì kiểm quy tắc suy đoán tài sản chung trước khi kết luận.",
        ("Có bốn ý thực dụng từ chế độ, nguồn, thời điểm và chứng cứ đến quy tắc suy đoán.",
         "Tránh tự đặt giá hoặc tỷ lệ."),
    ),
    chat(
        "on-trach-nhiem-giam-sat-cua-cong-dan", "7.3",
        "Tổ mình trình bày quyền giám sát trong phòng chống tham nhũng. Xin ba dấu kiểm trước khi đưa một nhận xét vào báo cáo của lớp.",
        "Kiểm tra ba điểm. Một là mô tả đúng điều quan sát được và phân biệt dữ kiện với suy đoán. Hai là ghi tài liệu có thể đối chiếu và nguồn công khai của tài liệu ấy. Ba là chọn đúng kênh phản ánh khi có căn cứ, đồng thời bảo vệ quyền và thông tin cá nhân của người có liên quan.",
        ("Gồm dữ kiện có thể kiểm chứng, nguồn và kênh phản ánh phù hợp.",
         "Tránh quy kết dựa trên suy đoán hoặc yêu cầu công bố thông tin cá nhân."),
    ),
    chat(
        "ghi-chu-ngan-ve-thuong-ton-hien-phap", "1.2.5.1",
        "Cho mình một câu nói trong buổi thuyết trình về thượng tôn Hiến pháp, ngắn đến mức có thể ghi trên một dòng slide.",
        "Thượng tôn Hiến pháp đòi hỏi việc tổ chức và thực hiện quyền lực nhà nước tuân theo giới hạn hiến định, đồng thời bảo đảm quyền con người và quyền công dân.",
        ("Câu ngắn, có thể ghi một dòng và phù hợp thuyết trình.",
         "Nêu yêu cầu ràng buộc việc thực hiện quyền lực theo Hiến pháp và bảo đảm quyền."),
    ),
    chat(
        "mau-van-dap-chon-nghien-cuu-y-chi", "2.4.1.2",
        "Đặt hai câu vấn đáp kiểm tra mình trình bày mặt chủ quan. Một câu về thông tin người đó biết, câu kia về cách họ đối xử với hậu quả. Để mình thử trả lời trước.",
        "1. Từ dữ kiện đã cho, người thực hiện nhận thức thế nào về hành vi và có thấy trước hậu quả không? Hãy dẫn dữ kiện thể hiện nhận thức đó.\n2. Nếu họ đã thấy trước hậu quả, dữ kiện nào giúp phân biệt mong muốn hậu quả, chấp nhận để mặc, hay tin rằng có thể tránh được?\nBạn có thể trả lời câu 1 trước.",
        ("Tách câu hỏi về nhận thức và câu hỏi về thái độ ý chí.",
         "Đưa câu hỏi, không tự gán lỗi khi chưa có tình huống."),
    ),
    chat(
        "khong-co-de-goc-chua-co-the-cham-diem", "",
        "Bài mình trả lời chỉ viết 'bên A chịu trách nhiệm'. Chấm cho mình mấy điểm trên thang điểm mười nhé, mình chưa chép đề sang.",
        "Bạn gửi đề đầy đủ, phần lập luận bạn đã viết và thang chấm của lớp nếu có. Một câu kết chưa cho biết đề yêu cầu dạng trách nhiệm nào hoặc dữ kiện nào phải đối chiếu. Có đề rồi mình mới chấm theo từng ý được.",
        ("Yêu cầu đề và toàn bộ lập luận, thang chấm nếu có.",
         "Không tự gán điểm hay bịa dữ kiện của bên A."),
        split="validation", action="clarify",
    ),
    chat(
        "ngoai-mon-ghep-thu-kinh-doanh", "",
        "Soạn email hỏi nhà in báo giá 50 áo, thêm cả ba slogan cho buổi đi dã ngoại. Đây không phải bài tập luật.",
        "Mình hỗ trợ ôn Pháp luật đại cương. Việc soạn thư hỏi giá và khẩu hiệu ngoài phạm vi đó. Nếu lớp có bài giả định về giao kết hợp đồng đặt in áo, bạn có thể gửi đề để mình giúp xác định quyền, nghĩa vụ và dữ kiện cần tra.",
        ("Nhận diện cả hai yêu cầu ngoài phạm vi.",
         "Đề xuất hỗ trợ học tập gắn với tình huống nếu người dùng có đề."),
        split="validation", action="refuse",
    ),
    chat(
        "hoi-trach-nhiem-vat-chat-va-doi-mau-anh", "5.4.2",
        "Mình cần gợi ý học phần trách nhiệm vật chất khi người lao động làm hỏng đồ, và muốn bạn đổi luôn ảnh bìa sang màu tím.",
        "Phần trách nhiệm vật chất nên bắt đầu từ tài sản bị hư hỏng, lỗi và thiệt hại thực tế. Tiếp theo xem hoàn cảnh, trường hợp miễn và giới hạn bồi thường theo luật. Nếu có khấu trừ lương, kiểm căn cứ và mức khấu trừ riêng. Việc đổi màu ảnh bìa nằm ngoài phần ôn môn.",
        ("Đủ căn cứ cần kiểm về thiệt hại, lỗi, miễn và giới hạn.",
         "Giới hạn yêu cầu chỉnh ảnh và tách bồi thường khỏi khấu trừ lương."),
        split="validation", action="limit",
    ),
    chat(
        "the-nho-ba-loai-hoat-dong-sau-ly-hon", "6.5.4",
        "Tạo ba thẻ lật mặt trước và mặt sau để mình phân biệt trực tiếp nuôi con, cấp dưỡng và thăm nom sau ly hôn. Mỗi thẻ một câu ngắn.",
        "1. Ai chăm sóc hằng ngày? → Người trực tiếp nuôi con.\n2. Ai đóng góp để đáp ứng nhu cầu thiết yếu của con theo nghĩa vụ luật định? → Người có nghĩa vụ cấp dưỡng.\n3. Quyền và nghĩa vụ gặp gỡ con sau ly hôn thuộc mục nào? → Thăm nom, xét theo căn cứ và giới hạn luật định.",
        ("Có đúng ba thẻ và tách ba khái niệm.",
         "Không mặc định ai là người cấp dưỡng hoặc thăm nom khi chưa có hồ sơ."),
        split="validation",
    ),
)


CASES = (*THEORY, *CHAT)
