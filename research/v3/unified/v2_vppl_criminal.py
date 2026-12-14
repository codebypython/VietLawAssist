"""Original Vietnamese V2 exercises on criminal violations and justifications."""

from __future__ import annotations


def rows(build_case):
    """Build training rows using the shared three-part VPPL answer format."""
    return (
        build_case(
            "dat-cho-san-thuong-mai-gian-doi",
            "Ngày 14/12/2026, An, người thành niên đủ năng lực trách nhiệm hình sự, "
            "tự nhận là đại diện ban tổ chức và đưa ra thông tin sai về một hội chợ không tồn tại. "
            "Một cơ sở gốm tin lời nên chuyển 18 triệu đồng tiền giữ gian. "
            "An đã định lấy khoản tiền ngay từ trước khi liên hệ và giữ tiền cho mình. "
            "Đề không có tình tiết định khung khác. Xác định loại vi phạm và phân tích bốn mặt.",
            ("BLHS2015:174:1", "BLHS2015:10:1"),
            act="Hành động đưa thông tin gian dối từ trước khi cơ sở gốm giao tiền và chiếm đoạt tiền.",
            law="Khoản 1 Điều 174 BLHS 2015 quy định tội lừa đảo chiếm đoạt tài sản bằng thủ đoạn gian dối "
            "khi giá trị tài sản thuộc ngưỡng điều luật. Khoản tiền 18 triệu đồng thuộc ngưỡng này.",
            capacity="An thành niên và đủ năng lực trách nhiệm hình sự theo đề.",
            objective="Cơ sở gốm tin thông tin giả và vì vậy chuyển 18 triệu đồng cho An. An chiếm đoạt khoản tiền. "
            "Trình tự gian dối, tin nhầm, giao tiền và chiếm đoạt thể hiện liên hệ nhân quả.",
            intellect="An biết hội chợ không tồn tại và hiểu rằng lời nói dối sẽ khiến cơ sở gốm giao tiền.",
            intent="An mong muốn có tiền nhờ thông tin giả. Đây là cố ý trực tiếp theo khoản 1 Điều 10 BLHS 2015.",
            subject="An trực tiếp đưa thông tin gian dối và chiếm đoạt tiền.",
            protected="Quyền sở hữu tài sản của cơ sở gốm.",
            conclusion="Có vi phạm hình sự về tội lừa đảo chiếm đoạt tài sản theo khoản 1 Điều 174 BLHS 2015.",
        ),
        build_case(
            "nhan-thue-dung-muc-dich-roi-gian-doi",
            "Ngày 14/12/2026, Minh, người thành niên đủ năng lực trách nhiệm hình sự, thuê một thiết bị âm thanh "
            "trị giá 28 triệu đồng. Khi ký và nhận thiết bị, Minh thực sự định dùng trong buổi biểu diễn rồi trả. "
            "Sau buổi diễn, Minh mới nảy ý chiếm đoạt. Khi chủ thiết bị sắp đến nhận, Minh bảo đã giao thiết bị "
            "cho đơn vị do chủ chỉ định dù việc giao chưa từng xảy ra. Chủ tin lời nên không đến lấy. "
            "Minh nhờ đó bán thiết bị, giữ tiền cho mình. Đề không có tình tiết định khung khác. Phân tích cấu thành.",
            ("BLHS2015:175:1:a", "BLHS2015:10:1"),
            act="Gian dối để chiếm đoạt thiết bị sau khi nhận hợp pháp qua hợp đồng thuê.",
            law="Điểm a khoản 1 Điều 175 BLHS 2015 điều chỉnh hành vi nhận tài sản qua hợp đồng rồi gian dối để chiếm đoạt. Giá trị 28 triệu đồng thuộc ngưỡng của khoản này.",
            capacity="Minh thành niên và đủ năng lực trách nhiệm hình sự.",
            objective="Minh nói dối sau khi đã nhận thiết bị. Chủ tin lời nên không đến lấy. Minh nhờ đó bán thiết bị và chiếm tiền.",
            intellect="Minh biết mình chỉ được dùng thiết bị tạm thời và chưa trả.",
            intent="Minh gian dối để giữ tiền bán thiết bị, có lỗi cố ý trực tiếp theo khoản 1 Điều 10 BLHS 2015.",
            subject="Minh là bên thuê trực tiếp gian dối và chiếm đoạt.",
            protected="Quyền sở hữu thiết bị của bên cho thuê.",
            conclusion="Có vi phạm hình sự về tội lạm dụng tín nhiệm chiếm đoạt tài sản. Ý định và thủ đoạn gian dối đều xuất hiện sau khi Minh đã nhận thiết bị hợp pháp.",
        ),
        build_case(
            "huy-tac-pham-khong-phai-tai-san-cua-minh",
            "Ngày 14/12/2026, người quản lý một phòng trưng bày đã thành niên và có đủ năng lực trách nhiệm hình sự. "
            "Biết một tác phẩm thủ công vẫn thuộc sở hữu của người cho mượn, người này tự ý hủy hoàn toàn tác phẩm vì "
            "muốn trả đũa. Kết luận định giá xác định tài sản bị hủy trị giá 24 triệu đồng. "
            "Đề không có căn cứ loại trừ trách nhiệm hoặc tình tiết định khung khác. Phân tích cấu thành và loại vi phạm.",
            ("BLHS2015:178:1", "BLHS2015:10:1"),
            act="Hành động hủy hoại hoàn toàn một tài sản của người khác.",
            law="Khoản 1 Điều 178 BLHS 2015 quy định hành vi hủy hoại hoặc cố ý làm hư hỏng tài sản "
            "của người khác. Giá trị tài sản bị hủy 24 triệu đồng thuộc ngưỡng của khoản này.",
            capacity="Người quản lý đủ tuổi và có năng lực trách nhiệm hình sự theo đề.",
            objective="Tác phẩm bị hủy hoàn toàn do chính hành vi của người quản lý. "
            "Giá trị 24 triệu đồng có căn cứ định giá. Việc quản lý hiện vật không trao quyền hủy tài sản.",
            intellect="Người quản lý biết tác phẩm thuộc người cho mượn và thấy trước việc tác phẩm sẽ bị hủy.",
            intent="Người quản lý chủ động gây kết quả hủy hoại vì muốn trả đũa. Đây là cố ý trực tiếp "
            "theo khoản 1 Điều 10 BLHS 2015.",
            subject="Người quản lý trực tiếp thực hiện việc hủy tài sản.",
            protected="Quyền sở hữu đối với tác phẩm của người cho mượn.",
            conclusion="Có vi phạm hình sự về tội hủy hoại hoặc cố ý làm hư hỏng tài sản theo khoản 1 Điều 178 BLHS 2015. "
            "Hành vi cụ thể trong đề là hủy hoại tài sản.",
        ),
        build_case(
            "dung-tai-lieu-gia-de-lam-viec-trai-luat",
            "Ngày 14/12/2026, Lan, người thành niên đủ năng lực trách nhiệm hình sự, biết giấy xác nhận đủ "
            "điều kiện hành nghề mang tên cơ quan có thẩm quyền là giả. Lan nộp giấy đó và thực tế cung cấp "
            "dịch vụ mà luật bắt buộc phải có đúng giấy xác nhận hợp lệ mới được thực hiện. "
            "Lan không làm ra giấy giả. Đề xác định không có tình tiết định khung khác. Phân tích loại vi phạm.",
            ("BLHS2015:341:1", "BLHS2015:10:1"),
            act="Hành động sử dụng giấy tờ giả của cơ quan để thực hiện việc hành nghề trái pháp luật.",
            law="Khoản 1 Điều 341 BLHS 2015 bao gồm cả hành vi sử dụng giấy tờ giả của cơ quan, tổ chức để "
            "thực hiện hành vi trái pháp luật. Đề đã xác định điều kiện hành nghề bắt buộc.",
            capacity="Lan đủ tuổi và năng lực trách nhiệm hình sự.",
            objective="Lan dùng giấy giả và thực tế cung cấp dịch vụ thuộc diện phải có giấy xác nhận hợp lệ. "
            "Hành vi được phân tích là sử dụng giấy giả để làm việc trái pháp luật. "
            "Khoản 1 không đòi chứng minh Lan tự làm giả hoặc có thiệt hại vật chất.",
            intellect="Lan hiểu giấy là giả và biết mình cần giấy hợp lệ để thực hiện dịch vụ.",
            intent="Lan muốn sử dụng giấy giả để hành nghề khi chưa đủ điều kiện. Đây là cố ý trực tiếp "
            "theo khoản 1 Điều 10 BLHS 2015.",
            subject="Lan là người trực tiếp sử dụng giấy tờ giả.",
            protected="Trật tự quản lý hành chính đối với giấy tờ của cơ quan, tổ chức.",
            conclusion="Có vi phạm hình sự theo khoản 1 Điều 341 BLHS 2015 đối với hành vi sử dụng giấy tờ giả "
            "của cơ quan, tổ chức để thực hiện hành vi trái pháp luật.",
        ),
        build_case(
            "bia-dat-pham-toi-truoc-co-quan",
            "Ngày 14/12/2026, Bình, người thành niên đủ năng lực trách nhiệm hình sự, biết Hân chưa hề lấy tiền "
            "của khách. Vì muốn Hân bị điều tra, Bình tự dựng chuyện Hân đã trộm tiền và nộp tố cáo về tội đó "
            "tại cơ quan có thẩm quyền. Cơ quan tiếp nhận tố cáo. Đề không có tình tiết định khung khác. "
            "Phân tích cấu thành theo các dữ kiện đã cho.",
            ("BLHS2015:156:1:b", "BLHS2015:10:1"),
            act="Hành động bịa đặt Hân phạm tội và tố cáo Hân trước cơ quan có thẩm quyền.",
            law="Điểm b khoản 1 Điều 156 BLHS 2015 quy định trường hợp bịa đặt người khác phạm tội "
            "và tố cáo họ trước cơ quan có thẩm quyền.",
            capacity="Bình đủ tuổi và năng lực trách nhiệm hình sự.",
            objective="Nội dung quy kết Hân trộm tiền là bịa đặt. Bình đã đưa nội dung đó đến đúng cơ quan có thẩm quyền. "
            "Dấu hiệu này có thể được xác lập ngay cả khi chưa có quyết định khởi tố Hân.",
            intellect="Bình biết rõ Hân không lấy tiền và hiểu việc tố cáo có thể ảnh hưởng đến Hân.",
            intent="Bình cố ý gửi điều bịa đặt để Hân bị điều tra, thể hiện cố ý trực tiếp theo khoản 1 Điều 10 BLHS 2015.",
            subject="Bình trực tiếp dựng nội dung và nộp tố cáo.",
            protected="Danh dự, nhân phẩm và quyền, lợi ích hợp pháp của Hân.",
            conclusion="Có vi phạm hình sự về tội vu khống theo điểm b khoản 1 Điều 156 BLHS 2015.",
        ),
        build_case(
            "nhan-loi-ich-phi-vat-chat-de-lam-theo-yeu-cau",
            "Ngày 14/12/2026, Hà, người thành niên đủ năng lực trách nhiệm hình sự, được bổ nhiệm "
            "và có quyền giải quyết việc ghi nhận kết quả kiểm tra. Một bên đề nghị trao danh hiệu danh dự "
            "ngoài tiêu chuẩn, không kèm tiền hay tài sản, nếu Hà xác nhận hồ sơ theo yêu cầu của họ. "
            "Hà đồng ý sẽ nhận danh hiệu để làm việc đó và thực tế đã xác nhận. "
            "Đề xác định danh hiệu là lợi ích phi vật chất và không có tình tiết định khung khác. Phân tích cấu thành.",
            ("BLHS2015:352:2", "BLHS2015:354:1:b"),
            act="Hành động thỏa thuận sẽ nhận danh hiệu phi vật chất để thực hiện một việc theo yêu cầu của bên đề nghị, "
            "qua việc lợi dụng quyền hạn.",
            law="Khoản 2 Điều 352 BLHS 2015 mô tả người có chức vụ, quyền hạn. "
            "Điểm b khoản 1 Điều 354 BLHS 2015 bao gồm lợi ích phi vật chất trong hành vi nhận hoặc sẽ nhận "
            "lợi ích để làm hoặc không làm một việc theo điều kiện luật định.",
            capacity="Hà là người thành niên đủ năng lực trách nhiệm hình sự và được giao quyền hạn cụ thể.",
            objective="Có thỏa thuận đổi danh hiệu lấy việc xác nhận hồ sơ. Hà có quyền giải quyết và dùng quyền đó "
            "để xác nhận theo yêu cầu. Với lợi ích phi vật chất được xác định, không cần quy đổi thành tiền.",
            intellect="Hà hiểu danh hiệu được hứa để đổi lấy cách giải quyết hồ sơ bằng quyền được giao.",
            intent="Hà tự nguyện đồng ý sẽ nhận danh hiệu để làm theo yêu cầu, thể hiện lỗi cố ý.",
            subject="Hà là chủ thể có chức vụ, quyền hạn theo quyết định bổ nhiệm và trực tiếp thực hiện việc xác nhận.",
            protected="Hoạt động đúng đắn, liêm chính của cơ quan và việc thực thi nhiệm vụ được giao.",
            conclusion="Có vi phạm hình sự về tội nhận hối lộ theo điểm b khoản 1 Điều 354 BLHS 2015.",
        ),
        build_case(
            "tham-o-tai-san-doanh-nghiep-ngoai-nha-nuoc",
            "Ngày 14/12/2026, phó giám đốc một doanh nghiệp tư nhân là người thành niên có đủ năng lực "
            "trách nhiệm hình sự. Doanh nghiệp giao bằng văn bản cho người này quyền phê duyệt chi và trách nhiệm "
            "trực tiếp quản lý khoản tiền phục vụ sửa chữa. Người này lợi dụng quyền đã được giao, lấy 36 triệu đồng "
            "từ chính khoản tiền mình quản lý để chiếm đoạt cho bản thân. "
            "Đề loại trừ tình tiết định khung khác. Phân tích cấu thành.",
            ("BLHS2015:352:2", "BLHS2015:353:1", "BLHS2015:353:6"),
            act="Hành động lợi dụng chức vụ, quyền hạn để chiếm đoạt tài sản do chính mình có trách nhiệm quản lý.",
            law="Khoản 2 Điều 352 BLHS 2015 xác định người có chức vụ, quyền hạn. Khoản 1 Điều 353 BLHS 2015 "
            "quy định chiếm đoạt tài sản mình quản lý trong ngưỡng giá trị luật định. Khoản 6 Điều 353 BLHS 2015 "
            "áp dụng điều này với người có chức vụ, quyền hạn tại doanh nghiệp, tổ chức ngoài Nhà nước.",
            capacity="Chủ thể thành niên, đủ năng lực trách nhiệm hình sự và được giao quyền hạn thực tế.",
            objective="Nguồn tiền do doanh nghiệp giao chính người này quản lý. Người này dùng quyền phê duyệt để "
            "chiếm đoạt 36 triệu đồng. Thiệt hại về tài sản phát sinh trực tiếp từ việc chiếm đoạt.",
            intellect="Người quản lý biết tiền của doanh nghiệp và biết quyền phê duyệt chỉ phục vụ nhiệm vụ được giao.",
            intent="Người này chủ động lợi dụng quyền quản lý để lấy tiền cho bản thân, thể hiện lỗi cố ý trực tiếp.",
            subject="Phó giám đốc có quyền hạn thực tế và trách nhiệm quản lý trực tiếp đối với chính tài sản bị chiếm đoạt.",
            protected="Hoạt động đúng đắn của doanh nghiệp và quyền sở hữu đối với tiền của doanh nghiệp.",
            conclusion="Có vi phạm hình sự về tội tham ô tài sản theo khoản 1 và khoản 6 Điều 353 BLHS 2015.",
        ),
        build_case(
            "bo-mac-nguoi-nguy-hiem-khi-co-the-goi-cuu",
            "Ngày 14/12/2026, Phong, một khách tham quan thành niên đủ năng lực trách nhiệm hình sự, "
            "thấy một người đang trong tình trạng nguy hiểm đến tính mạng. Phong hiểu rõ nguy cơ và tự chọn bỏ đi "
            "dù có thể báo ngay cho tổ cấp cứu ở cạnh đó, an toàn và không có trở ngại. "
            "Người gặp nạn chết. Kết luận giám định và các chứng cứ trong đề xác nhận việc không báo cấp cứu "
            "kịp thời dẫn đến cái chết. Phong không gây ra nguy hiểm và không có nghĩa vụ nghề nghiệp hay nghĩa vụ "
            "pháp luật riêng phải cứu giúp. Phân tích cấu thành.",
            ("BLHS2015:132:1",),
            act="Không cứu giúp người ở tình trạng nguy hiểm đến tính mạng dù có điều kiện báo cấp cứu an toàn.",
            law="Khoản 1 Điều 132 BLHS 2015 đòi hỏi người thực hiện thấy tình trạng nguy hiểm đến tính mạng, "
            "có điều kiện nhưng không cứu giúp và việc không cứu giúp dẫn đến nạn nhân chết.",
            capacity="Phong thành niên, đủ năng lực trách nhiệm hình sự và có điều kiện báo tin thực tế.",
            objective="Phong thấy nạn nhân gặp nguy hiểm nhưng không báo tổ cấp cứu. Nạn nhân chết và đề xác định "
            "quan hệ nhân quả qua chứng cứ về cơ hội cứu giúp đã bị bỏ qua.",
            intellect="Phong nhận thức nguy hiểm đến tính mạng và biết mình có thể báo ngay.",
            intent="Phong biết và lựa chọn không cứu giúp. Đề thể hiện sự cố ý trong việc bỏ mặc. "
            "Việc muốn hoặc mong nạn nhân chết không phải là dấu hiệu cần suy ra ở đây.",
            subject="Phong là người có điều kiện cứu giúp. Đề không đặt Phong vào nhóm có nghĩa vụ chuyên biệt.",
            protected="Quyền sống của người gặp nạn.",
            conclusion="Có vi phạm hình sự về tội không cứu giúp người đang ở trong tình trạng nguy hiểm đến tính mạng "
            "theo khoản 1 Điều 132 BLHS 2015.",
        ),
        build_case(
            "vo-y-qua-tu-tin-gay-thiet-hai-tai-san",
            "Ngày 14/12/2026, Dung, người thành niên đủ năng lực trách nhiệm hình sự, đang tự chuyển đồ cá nhân "
            "ra khỏi kho dùng chung. Dung được cảnh báo việc di chuyển có thể làm hỏng tài sản kế bên. "
            "Dung thấy nguy cơ nhưng quá tin mình ngăn được, rồi tự di chuyển và gây hư hại tài sản của người khác. "
            "Kết luận định giá xác định thiệt hại trực tiếp 160 triệu đồng. Đề loại trừ trường hợp miễn trách nhiệm "
            "và điều luật hình sự chuyên biệt. Phân tích bốn mặt và loại vi phạm.",
            ("BLHS2015:11:1", "BLHS2015:180:1"),
            act="Hành động di chuyển đồ gây thiệt hại cho tài sản của người khác do quá tự tin.",
            law="Khoản 1 Điều 180 BLHS 2015 quy định tội vô ý gây thiệt hại cho tài sản của người khác từ "
            "100 triệu đồng đến dưới 500 triệu đồng. Khoản 1 Điều 11 BLHS 2015 xác định dạng lỗi khi đã thấy trước "
            "hậu quả có thể xảy ra nhưng cho rằng có thể ngăn ngừa.",
            capacity="Dung đủ tuổi và năng lực trách nhiệm hình sự theo đề.",
            objective="Việc di chuyển của Dung trực tiếp làm hư hại tài sản của người khác. "
            "Thiệt hại được định giá 160 triệu đồng và đáp ứng ngưỡng của khoản 1.",
            intellect="Dung đã thấy trước khả năng làm hỏng tài sản kế bên.",
            intent="Dung không muốn tài sản hư hại và quá tin mình ngăn được hậu quả. "
            "Đây là vô ý vì quá tự tin theo khoản 1 Điều 11 BLHS 2015.",
            subject="Dung là người trực tiếp thực hiện việc di chuyển gây thiệt hại.",
            protected="Quyền sở hữu tài sản của người bị thiệt hại.",
            conclusion="Có vi phạm hình sự về tội vô ý gây thiệt hại cho tài sản theo khoản 1 Điều 180 BLHS 2015.",
        ),
        build_case(
            "gay-thiet-hai-nho-trong-tinh-the-cap-thiet",
            "Ngày 14/12/2026, trong một nhà kính xảy ra sự cố khiến hai người đối diện nguy hiểm ngay "
            "đến tính mạng. Thảo, người thành niên đủ năng lực trách nhiệm hình sự, chỉ có một cách "
            "giúp họ thoát ra kịp thời là làm hỏng một tấm vách thuộc tài sản của người khác. "
            "Chứng cứ xác nhận thiệt hại do làm hỏng tấm vách nhỏ hơn rõ ràng so với thiệt hại cần ngăn ngừa "
            "và Thảo không còn cách nào khác. Thảo chủ động làm hỏng vách và mọi người thoát ra. "
            "Đánh giá từ góc độ hình sự.",
            ("BLHS2015:23:1",),
            act="Hành động chủ động làm hỏng vách của người khác để giải thoát người gặp nguy hiểm.",
            law="Khoản 1 Điều 23 BLHS 2015 loại trừ tính chất tội phạm trong tình thế cấp thiết nếu không còn cách khác "
            "ngoài gây thiệt hại nhỏ hơn thiệt hại cần ngăn ngừa để bảo vệ quyền, lợi ích hợp pháp.",
            capacity="Thảo đủ tuổi và năng lực trách nhiệm hình sự. Tiêu chí quyết định ở đây là tình thế cấp thiết.",
            objective="Nguy hiểm đến tính mạng đang xảy ra. Làm hỏng vách là cách duy nhất kịp thời mà đề xác định "
            "và thiệt hại tài sản nhỏ hơn thiệt hại cần ngăn ngừa.",
            intellect="Thảo biết việc can thiệp sẽ làm hỏng vách và nhận thức nguy hiểm với những người bên trong.",
            intent="Thảo chủ động gây thiệt hại nhỏ để ngăn thiệt hại lớn hơn. "
            "Nhận thức và ý chí làm hỏng vách cần được đánh giá cùng căn cứ loại trừ.",
            subject="Thảo là người trực tiếp hành động trong tình thế cấp thiết.",
            protected="Quyền sở hữu tấm vách được đặt trong tương quan với quyền sống của những người gặp nguy hiểm.",
            conclusion="Không có vi phạm hình sự trong tình huống này vì hành vi thuộc khoản 1 Điều 23 BLHS 2015.",
        ),
    )
