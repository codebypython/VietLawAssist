"""Forty original true/false families for the V2 development splits.

The V2 exporter assigns family IDs from the locked registry. Each row records
its own application date and cites the provision needed to decide the claim.
"""

from __future__ import annotations


_CURRENT = "2026-12-14"


def _case(slug, correct, question, sources, explanation, example, *, split, as_of=_CURRENT):
    verdict = "Đúng" if correct else "Sai"
    illustration = "Ví dụ" if correct else "Phản ví dụ"
    return {
        "id": f"v2-tf-{slug}",
        "mode": "TRUE_FALSE",
        "split": split,
        "question": question,
        "gold": f"{verdict}.\n\nCăn cứ và giải thích\n{explanation}\n\n{illustration}\n{example}",
        "required_sources": list(sources),
        "rubric": [
            f"Nêu kết luận {verdict} ở dòng đầu.",
            explanation,
            f"{illustration} làm rõ điều kiện áp dụng. {example}",
        ],
        "as_of": as_of,
        "oracle": {"action": "answer", "numeric": [], "tf_verdict": "true" if correct else "false"},
    }


_TRAIN = (
    (
        "tu-bao-ve-tuong-xung", False,
        "Chủ một xưởng bị hàng xóm chắn lối giao hàng. Chủ xưởng nói mình có thể tự bảo vệ quyền dân sự bằng bất kỳ biện pháp nào, miễn lấy lại được lối đi. Nhận định ấy đúng hay sai?",
        ("BLDS2015_D12",),
        "Điều 12 BLDS 2015 yêu cầu biện pháp tự bảo vệ phù hợp với tính chất, mức độ xâm phạm và không trái các nguyên tắc cơ bản của pháp luật dân sự.",
        "Việc bị che lối đi không trao cho chủ xưởng quyền tùy ý phá tài sản khác của hàng xóm.",
    ),
    (
        "bao-quan-hoa-mau-nguoi-vang-mat", True,
        "Người được Tòa án giao quản lý tài sản của người vắng mặt tại nơi cư trú phát hiện lô nông sản của người đó sắp hỏng. Theo BLDS, họ có nghĩa vụ bán ngay lô hàng có nguy cơ hư hỏng. Nhận định này đúng hay sai?",
        ("BLDS2015_D66_K2",),
        "Khoản 2 Điều 66 BLDS 2015 buộc người quản lý tài sản của người vắng mặt bán ngay hoa màu hoặc sản phẩm khác có nguy cơ hư hỏng.",
        "Người được giao quản lý bán ngay số quả đã thu hoạch đang có nguy cơ hỏng, thay vì để nguyên đến lúc người vắng mặt quay về.",
    ),
    (
        "phap-nhan-tai-san-doc-lap", False,
        "Một tổ chức do các thành viên thành lập hợp pháp, đã có cơ cấu tổ chức và nhân danh mình tham gia quan hệ pháp luật. Tổ chức cho rằng như vậy là đủ tư cách pháp nhân dù không có tài sản độc lập. Có đúng không?",
        ("BLDS2015_D74_K1_Pc",),
        "Điểm c khoản 1 Điều 74 BLDS 2015 còn yêu cầu tổ chức có tài sản độc lập với cá nhân, pháp nhân khác và tự chịu trách nhiệm bằng tài sản của mình.",
        "Một tổ chức chỉ dùng tài sản riêng của từng thành viên, không có tài sản độc lập, chưa đáp ứng đủ điều kiện tại Điều 74 BLDS 2015.",
    ),
    (
        "to-hop-tac-khong-uy-quyen", True,
        "Một thành viên của tổ hợp tác không có tư cách pháp nhân tự mình giao kết giao dịch và không được các thành viên khác ủy quyền đại diện. Người ấy là chủ thể của quan hệ dân sự do mình xác lập. Đúng hay sai?",
        ("BLDS2015_D101_K1",),
        "Khoản 1 Điều 101 BLDS 2015 xác định thành viên không được các thành viên còn lại ủy quyền làm đại diện là chủ thể của quan hệ dân sự do mình xác lập, thực hiện.",
        "Một thành viên tự đặt mua thùng đựng hàng và không được tổ hợp tác ủy quyền. Chính thành viên là chủ thể của giao dịch mình xác lập.",
    ),
    (
        "cong-nhan-giao-dich-sai-hinh-thuc", True,
        "Một giao dịch đủ các điều kiện nội dung được lập bằng văn bản nhưng thiếu công chứng bắt buộc. Một bên đã thực hiện ít nhất hai phần ba nghĩa vụ trong giao dịch. Khi bên đó yêu cầu, Tòa án có thể công nhận hiệu lực theo ngoại lệ của BLDS. Đúng hay sai?",
        ("BLDS2015_D129_K2",),
        "Khoản 2 Điều 129 BLDS 2015 áp dụng khi giao dịch đã lập bằng văn bản, vi phạm yêu cầu công chứng hoặc chứng thực và một hoặc các bên đã thực hiện ít nhất hai phần ba nghĩa vụ. Tòa án ra quyết định công nhận theo yêu cầu, sau đó các bên không phải thực hiện công chứng, chứng thực.",
        "Các bên đã ký văn bản, đã đáp ứng mức thực hiện nghĩa vụ theo luật và một bên nộp yêu cầu. Giao dịch có thể được Tòa án công nhận theo ngoại lệ về hình thức.",
    ),
    (
        "hoa-loi-thu-ngay-tinh", False,
        "Nhận định “Giao dịch vô hiệu thì mọi hoa lợi, lợi tức thu được đều phải hoàn trả, kể cả phần một bên đã thu ngay tình” đúng hay sai?",
        ("BLDS2015_D131_K3",),
        "Khoản 3 Điều 131 BLDS 2015 quy định bên ngay tình khi thu hoa lợi, lợi tức được giữ phần hoa lợi, lợi tức đã thu ngay tình. Quy tắc này tồn tại cùng nghĩa vụ hoàn trả những gì các bên đã nhận theo khoản 2.",
        "Nếu một bên đã thu quả từ cây trong thời gian ngay tình, việc giao dịch vô hiệu không buộc họ hoàn trả phần quả thu ngay tình theo khoản 3.",
    ),
    (
        "vo-hieu-do-dieu-cam-khong-gioi-han", False,
        "Có ý kiến cho rằng yêu cầu Tòa tuyên giao dịch vô hiệu vì mục đích vi phạm điều cấm của luật cũng mất quyền yêu cầu sau thời hiệu hai năm. Ý kiến ấy đúng hay sai?",
        ("BLDS2015_D123", "BLDS2015_D132_K3"),
        "Điều 123 BLDS 2015 quy định giao dịch có mục đích hoặc nội dung vi phạm điều cấm của luật thì vô hiệu. Khoản 3 Điều 132 BLDS 2015 quy định thời hiệu yêu cầu tuyên bố vô hiệu đối với trường hợp này không bị hạn chế.",
        "Việc đã qua ba năm kể từ ngày xác lập giao dịch có mục đích vi phạm điều cấm không làm yêu cầu bị loại chỉ vì mốc hai năm.",
    ),
    (
        "bao-ve-nguoi-chiem-huu", True,
        "Người thuê máy đang chiếm hữu hợp pháp trong thời hạn thuê. Một người ngoài lấy máy trái phép. Người đang thuê có thể yêu cầu người xâm phạm trả lại, dù quyền sở hữu máy thuộc bên cho thuê. Kết luận đúng hay sai?",
        ("BLDS2015_D185",),
        "Điều 185 BLDS 2015 bảo vệ việc chiếm hữu bị xâm phạm. Người chiếm hữu có thể yêu cầu chấm dứt hành vi, khôi phục tình trạng ban đầu, trả tài sản và bồi thường thiệt hại hoặc yêu cầu cơ quan có thẩm quyền bảo vệ.",
        "Khi người ngoài lấy máy trái phép, người thuê đang chiếm hữu có thể yêu cầu trả máy để tiếp tục sử dụng trong thời hạn thuê.",
    ),
    (
        "sap-nhap-khong-phan-biet-chinh-phu", True,
        "Hai cơ sở thỏa thuận sáp nhập hai bộ phận thuộc sở hữu riêng của họ. Vật tạo thành không chia được và không xác định được vật chính, vật phụ. Kết luận vật mới thuộc sở hữu chung của hai cơ sở có đúng không?",
        ("BLDS2015_D225_K1",),
        "Khoản 1 Điều 225 BLDS 2015 xác định vật mới thuộc sở hữu chung nếu tài sản được sáp nhập tạo thành vật không chia được và không thể phân biệt vật chính với vật phụ.",
        "Hai cơ sở góp hai bộ phận có vai trò ngang nhau để tạo một thiết bị không thể tách. Với các dữ kiện này, thiết bị là tài sản chung.",
    ),
    (
        "nhat-duoc-biet-dia-chi", False,
        "Nhặt được ví bỏ quên có thẻ ghi địa chỉ người đánh rơi, Tân cho rằng mình chỉ cần giữ ví và chờ người đó tự đến hỏi. Nhận định của Tân đúng hay sai?",
        ("BLDS2015_D230_K1",),
        "Khoản 1 Điều 230 BLDS 2015 yêu cầu người phát hiện tài sản bị đánh rơi, bỏ quên phải thông báo hoặc trả lại nếu biết địa chỉ người đánh rơi hoặc bỏ quên.",
        "Tân có thể liên hệ với chủ ví để thông báo. Chỉ cất ví và chờ họ tự tìm tới chưa thực hiện nghĩa vụ theo điều luật.",
    ),
    (
        "chiem-huu-kin-khong-huong-thoi-hieu", True,
        "Một người đã chiếm hữu động sản không có căn cứ pháp luật suốt 10 năm, nhưng luôn giữ bí mật việc chiếm hữu. Chỉ riêng thời gian 10 năm chưa đủ để xác lập quyền sở hữu theo thời hiệu. Đúng hay sai?",
        ("BLDS2015_D236",),
        "Điều 236 BLDS 2015 đòi hỏi chiếm hữu hoặc được lợi ngay tình, liên tục và công khai trong thời hạn luật định. Thời gian 10 năm đối với động sản chỉ là một trong các điều kiện, và điều luật còn bảo lưu trường hợp luật có quy định khác.",
        "Một người giữ kín một vật trong kho riêng trong mười năm không thể chỉ dựa vào thời gian để chứng minh đã chiếm hữu công khai.",
    ),
    (
        "hai-cong-trinh-ve-cung-chu", True,
        "Quyền thoát nước của công trình thứ nhất qua công trình liền kề đã được xác lập hợp pháp khi hai công trình thuộc hai chủ khác nhau. Sau đó Hà trở thành chủ sở hữu cả hai công trình. Quyền đối với bất động sản liền kề trước đó chấm dứt. Nhận định đúng hay sai?",
        ("BLDS2015_D256_K1",),
        "Khoản 1 Điều 256 BLDS 2015 quy định quyền đối với bất động sản liền kề chấm dứt khi bất động sản hưởng quyền và bất động sản chịu hưởng quyền cùng thuộc sở hữu một người.",
        "Nếu chủ một nhà xưởng mua luôn nhà xưởng bên cạnh mà công trình của họ có quyền thoát nước hợp pháp qua, việc cùng chủ sở hữu làm chấm dứt quyền đối với bất động sản liền kề đã xác lập trước đó.",
    ),
    (
        "huong-dung-phap-nhan-ba-muoi", False,
        "Các bên thỏa thuận xác lập quyền hưởng dụng trong 35 năm cho một pháp nhân là người hưởng dụng đầu tiên. Có ý kiến nói thời hạn 35 năm có hiệu lực đầy đủ chỉ vì pháp nhân dự kiến hoạt động lâu hơn. Đúng hay sai?",
        ("BLDS2015_D260_K1",),
        "Khoản 1 Điều 260 BLDS 2015 giới hạn quyền hưởng dụng của pháp nhân hưởng dụng đầu tiên đến khi pháp nhân chấm dứt tồn tại và tối đa 30 năm. Thỏa thuận về thời hạn chịu cả hai giới hạn.",
        "Dù pháp nhân tiếp tục tồn tại sau năm thứ 30, điều khoản ghi 35 năm không kéo dài quyền hưởng dụng qua giới hạn luật định.",
    ),
    (
        "tai-san-bao-dam-hinh-thanh-sau", True,
        "Một doanh nghiệp dự kiến hình thành dây chuyền thuộc sở hữu của mình trong tương lai và xác định được dây chuyền theo hợp đồng. Việc tài sản chưa hình thành tại ngày giao kết không tự loại trừ khả năng dùng nó làm tài sản bảo đảm. Đúng hay sai?",
        ("BLDS2015_D295_K3",),
        "Khoản 3 Điều 295 BLDS 2015 cho phép dùng tài sản hiện có hoặc tài sản hình thành trong tương lai. Giao dịch cụ thể vẫn phải đáp ứng các điều kiện khác áp dụng cho tài sản và biện pháp bảo đảm.",
        "Một dây chuyền dự kiến hình thành được nhận diện bằng hồ sơ hợp đồng có thể được xem xét làm tài sản bảo đảm, dù dây chuyền chưa tồn tại tại ngày ký.",
    ),
    (
        "xu-ly-ngay-van-phai-thong-bao", False,
        "Tài sản bảo đảm đã đến lúc xử lý và có nguy cơ hư hỏng làm giảm giá trị. Bên nhận bảo đảm nói được xử lý ngay và được miễn việc thông báo cho các bên liên quan. Nhận định đúng hay sai?",
        ("BLDS2015_D300_K1",),
        "Khoản 1 Điều 300 BLDS 2015 cho phép xử lý ngay tài sản có nguy cơ hỏng dẫn đến giảm sút hoặc mất toàn bộ giá trị. Bên nhận bảo đảm đồng thời phải thông báo cho bên bảo đảm và các bên nhận bảo đảm khác.",
        "Khi lô hàng bảo đảm có nguy cơ giảm giá trị vì hỏng, bên nhận bảo đảm có thể xử lý ngay, đồng thời thông báo việc xử lý cho bên bảo đảm và các bên nhận bảo đảm khác.",
    ),
    (
        "huy-de-nghi-sau-khi-da-gui-chap-nhan", False,
        "Một đề nghị giao kết có bảo lưu quyền hủy. Bên được đề nghị gửi thông báo chấp nhận trước khi nhận thông báo hủy, nhưng bên đề nghị chưa nhận được thư chấp nhận. Khẳng định bên đề nghị vẫn hủy được theo Điều 390 BLDS đúng hay sai?",
        ("BLDS2015_D390",),
        "Điều 390 BLDS 2015 yêu cầu bên được đề nghị nhận thông báo hủy trước khi chính họ gửi thông báo chấp nhận. Việc bên đề nghị chưa nhận thư chấp nhận không thay được mốc này.",
        "Bên được đề nghị gửi chấp nhận lúc 09 giờ và nhận thông báo hủy lúc 10 giờ. Điều kiện thời điểm nhận thông báo hủy chưa được đáp ứng, dù thư chấp nhận đến bên đề nghị muộn hơn.",
    ),
    (
        "qua-han-mat-muc-dich-hop-dong", True,
        "Theo hợp đồng, vật trang trí phải đến trước khi hội thảo mở cửa và giao trễ sẽ làm mất mục đích hợp đồng. Người cung ứng không giao đúng hạn. Bên có quyền có thể hủy theo BLDS mà không cần ấn định thêm một thời hạn thực hiện hợp lý. Đúng hay sai?",
        ("BLDS2015_D424_K2",),
        "Khoản 2 Điều 424 BLDS 2015 cho phép hủy khi do tính chất hợp đồng hoặc ý chí các bên, thực hiện sau thời hạn sẽ không đạt mục đích và bên có nghĩa vụ đã không thực hiện đúng hạn. Không phải làm bước yêu cầu thực hiện thêm theo khoản 1.",
        "Phông hội trường đặt riêng để dùng trong buổi sáng không được giao trước giờ khai mạc như thời hạn thiết yếu hai bên đã xác định. Bên thuê dịch vụ có thể hủy theo ngoại lệ này.",
    ),
    (
        "thoa-thuan-lao-dong-ten-khac", True,
        "Cửa hàng gọi văn bản đã ký là thỏa thuận cộng tác. Văn bản quy định công việc được trả lương và cửa hàng quản lý, điều hành, giám sát người thực hiện. Về bản chất, thỏa thuận này được coi là hợp đồng lao động. Đúng hay sai?",
        ("BLLD2019_D13_K1",),
        "Khoản 1 Điều 13 BLLĐ 2019 coi thỏa thuận dưới tên gọi khác là hợp đồng lao động nếu chứa nội dung về việc làm có trả công hoặc tiền lương và sự quản lý, điều hành, giám sát của một bên.",
        "Một cửa hàng trả lương cố định cho người bán hàng, phân ca và giám sát công việc. Tên gọi cộng tác viên trên văn bản không làm mất các dấu hiệu của hợp đồng lao động.",
    ),
    (
        "tiep-tuc-lam-qua-ba-muoi-ngay", True,
        "Hợp đồng lao động xác định thời hạn hết hạn. Người lao động vẫn tiếp tục làm việc trong hơn 30 ngày và hai bên chưa ký hợp đồng mới. Có đúng là hợp đồng cũ chuyển thành hợp đồng không xác định thời hạn?",
        ("BLLD2019_D20_K2_Pb",),
        "Điểm b khoản 2 Điều 20 BLLĐ 2019 quy định loại hợp đồng này chuyển thành hợp đồng không xác định thời hạn nếu hết 30 ngày kể từ ngày hết hạn mà người lao động tiếp tục làm việc và chưa ký hợp đồng mới.",
        "Nhân viên tiếp tục đi làm theo lịch cũ trong 35 ngày kể từ lúc hợp đồng hết hạn. Hai bên không ký hợp đồng mới trong 30 ngày, nên hợp đồng cũ đã chuyển loại.",
    ),
    (
        "thu-viec-lan-hai-cung-viec", False,
        "Sau khi đã thử việc một lần cho đúng vị trí nhân viên nghiệp vụ, doanh nghiệp đề nghị thử việc lần thứ hai cho công việc ấy. Lý do là tổng số ngày của hai lần chưa vượt trần. Có đúng là như vậy thì hợp lệ?",
        ("BLLD2019_D25",),
        "Điều 25 BLLĐ 2019 vừa đặt giới hạn thời gian theo loại công việc vừa chỉ cho phép thử việc một lần đối với một công việc. Thời gian của lần đầu ngắn không cho phép thử việc lần hai cùng công việc.",
        "Bộ phận bán hàng đã thử việc Bình cho đúng công việc nghiệp vụ trong 10 ngày. Một đợt thử việc mới cho chính công việc đó không hợp lệ chỉ vì tổng thời gian vẫn dưới 30 ngày.",
    ),
    (
        "luong-thu-viec-bang-tam-muoi-phan-tram", False,
        "Mức lương của công việc đã xác định. Người lao động đồng ý nhận 80% mức này trong thời gian thử việc. Sự đồng ý của hai bên làm mức 80% phù hợp với BLLĐ. Đúng hay sai?",
        ("BLLD2019_D26",),
        "Điều 26 BLLĐ 2019 cho phép thỏa thuận tiền lương thử việc với mức thấp nhất bằng 85% mức lương của công việc đó.",
        "Với công việc có lương 10 triệu đồng một tháng, thỏa thuận thử việc 8 triệu đồng một tháng thấp hơn mức tối thiểu 8,5 triệu đồng.",
    ),
    (
        "tam-hoan-van-co-the-thoa-thuan-luong", True,
        "Trong thời gian tạm hoãn hợp đồng lao động hợp pháp, hai bên vẫn có thể thỏa thuận người lao động được hưởng một phần lương. Nhận định này đúng hay sai?",
        ("BLLD2019_D30_K2",),
        "Khoản 2 Điều 30 BLLĐ 2019 mặc định người lao động không hưởng lương và các quyền, lợi ích đã giao kết trong thời gian tạm hoãn. Điều luật bảo lưu trường hợp hai bên có thỏa thuận hoặc pháp luật quy định khác.",
        "Khi ký văn bản tạm hoãn, doanh nghiệp và nhân viên thỏa thuận trả 30% lương trong thời gian đó. Thỏa thuận về hưởng lương thuộc ngoại lệ điều luật dự liệu.",
    ),
    (
        "nghi-khong-bao-truoc-khi-bi-nguoc-dai", True,
        "Người lao động làm việc theo hợp đồng không xác định thời hạn bị người sử dụng lao động ngược đãi. Người lao động có quyền đơn phương chấm dứt hợp đồng mà không phải báo trước. Kết luận đúng hay sai?",
        ("BLLD2019_D35_K2_Pc",),
        "Điểm c khoản 2 Điều 35 BLLĐ 2019 cho phép người lao động đơn phương chấm dứt không cần báo trước khi bị người sử dụng lao động ngược đãi, đánh đập hoặc thuộc những trường hợp khác được liệt kê tại điểm này.",
        "Nếu việc quản lý đánh đập người lao động đã được xác định, người đó có thể chấm dứt hợp đồng theo ngoại lệ không cần báo trước.",
    ),
    (
        "mot-hanh-vi-hai-hinh-thuc-ky-luat", False,
        "Công ty đã chứng minh lỗi của nhân viên. Công ty cho rằng có thể áp dụng đồng thời khiển trách và kéo dài thời hạn nâng lương đối với đúng một hành vi vi phạm kỷ luật. Có đúng không?",
        ("BLLD2019_D122_K2",),
        "Khoản 2 Điều 122 BLLĐ 2019 cấm áp dụng nhiều hình thức xử lý kỷ luật lao động đối với một hành vi vi phạm kỷ luật lao động.",
        "Dù một lần vi phạm đã được xác minh, công ty không thể vừa khiển trách vừa kéo dài thời hạn nâng lương đối với chính hành vi đó.",
    ),
    (
        "sa-thai-nghi-co-ly-do-chinh-dang", False,
        "Nhân viên vắng năm ngày cộng dồn trong 30 ngày vì ốm và có xác nhận hợp lệ của cơ sở khám bệnh, chữa bệnh có thẩm quyền. Công ty cho rằng đủ số ngày là có thể sa thải vì tự ý bỏ việc. Đúng hay sai?",
        ("BLLD2019_D125_K4",),
        "Khoản 4 Điều 125 BLLĐ 2019 đòi hỏi đạt số ngày tự ý bỏ việc trong khoảng thời gian luật định và không có lý do chính đáng. Bản thân ốm có xác nhận của cơ sở có thẩm quyền là lý do chính đáng.",
        "Nếu cả năm ngày vắng đều thuộc thời gian ốm đã được xác nhận hợp lệ, công ty không thể dựa vào riêng số ngày đó để sa thải theo căn cứ tự ý bỏ việc.",
    ),
    (
        "luat-hinh-su-moi-co-loi", True,
        "Một người đã thực hiện hành vi trước ngày điều luật mới có hiệu lực. Điều luật mới quy định hình phạt nhẹ hơn cho chính hành vi đó. Có đúng là quy định nhẹ hơn được áp dụng cho hành vi đã thực hiện trước đó?",
        ("BLHS2015_D7_K3",),
        "Khoản 3 Điều 7 BLHS 2015 cho áp dụng điều luật quy định hình phạt nhẹ hơn và các quy định có lợi được nêu tại khoản này đối với hành vi đã thực hiện trước khi điều luật có hiệu lực.",
        "Một quy định mới có hiệu lực hạ hình phạt cho hành vi đang được xét xử. Tòa án áp dụng quy định nhẹ hơn đối với hành vi xảy ra trước ngày điều luật mới có hiệu lực.",
    ),
    (
        "tu-dung-khi-da-co-toi-khac", False,
        "Người thực hiện tự nguyện dừng tội định phạm khi không có gì cản trở. Phần hành vi đã làm đủ yếu tố cấu thành một tội khác. Nhận định người này được miễn trách nhiệm hình sự về cả hai tội đúng hay sai?",
        ("BLHS2015_D16",),
        "Điều 16 BLHS 2015 miễn trách nhiệm hình sự về tội định phạm khi đáp ứng điều kiện tự ý nửa chừng chấm dứt. Nếu hành vi đã thực hiện đủ yếu tố cấu thành tội khác, người đó vẫn chịu trách nhiệm hình sự về tội khác.",
        "Trong tình huống giả định, người đó tự ý dừng tội dự định nhưng một hành vi đã hoàn tất cấu thành một tội độc lập. Việc dừng chỉ miễn trách nhiệm về tội dự định.",
    ),
    (
        "nguoi-thuc-hanh-vuot-qua", False,
        "Trong một vụ đồng phạm, người thực hành tự thực hiện thêm hành vi vượt quá nội dung cùng cố ý của nhóm. Nhận định rằng người giúp sức đương nhiên chịu trách nhiệm hình sự cả về phần vượt quá ấy có đúng không?",
        ("BLHS2015_D17_K4",),
        "Khoản 4 Điều 17 BLHS 2015 quy định người đồng phạm không chịu trách nhiệm hình sự về hành vi vượt quá của người thực hành. Trách nhiệm đối với phần mà họ cùng cố ý vẫn được xem xét.",
        "Hai người chỉ cùng cố ý thực hiện tội danh đã xác định. Nếu người thực hành tự làm thêm hành vi thực sự vượt quá phạm vi đó, người giúp sức không chịu trách nhiệm về phần vượt quá.",
    ),
    (
        "su-kien-bat-ngo-khong-the-thay-truoc", True,
        "Một hành vi gây hậu quả nguy hại nhưng đề bài xác định người thực hiện không thể thấy trước và cũng không buộc phải thấy trước hậu quả. Với dữ kiện này, họ không phải chịu trách nhiệm hình sự về hậu quả đó. Đúng hay sai?",
        ("BLHS2015_D20",),
        "Điều 20 BLHS 2015 loại trừ trách nhiệm hình sự trong trường hợp người thực hiện không thể thấy trước hoặc không buộc phải thấy trước hậu quả nguy hại do hành vi gây ra.",
        "Trong bài tập, mọi kiểm tra hợp lý đã được thực hiện và có kết luận sự cố ẩn hoàn toàn không thể được phát hiện trước. Hậu quả thuộc trường hợp sự kiện bất ngờ theo Điều 20 BLHS 2015 theo giả thiết.",
    ),
    (
        "benh-tam-than-chua-mat-nang-luc", False,
        "Giấy xác nhận có bệnh tâm thần tự nó luôn loại trừ trách nhiệm hình sự, kể cả khi người thực hiện vẫn có khả năng nhận thức và điều khiển hành vi tại thời điểm xảy ra sự việc. Đúng hay sai?",
        ("BLHS2015_D21",),
        "Điều 21 BLHS 2015 đòi bệnh làm mất khả năng nhận thức hoặc khả năng điều khiển hành vi trong lúc thực hiện hành vi nguy hiểm cho xã hội.",
        "Một người có chẩn đoán bệnh nhưng được xác định còn cả hai khả năng khi thực hiện hành vi. Chẩn đoán riêng lẻ không đủ để áp dụng Điều 21.",
    ),
    (
        "rui-ro-thu-nghiem-du-phong-ngua", True,
        "Trong thử nghiệm công nghệ mới, thiệt hại vẫn xảy ra mặc dù đơn vị đã tuân thủ đúng quy trình, quy phạm và áp dụng đầy đủ biện pháp phòng ngừa. Hành vi thuộc trường hợp Điều 25 BLHS quy định không phải tội phạm. Đúng hay sai?",
        ("BLHS2015_D25",),
        "Điều 25 BLHS 2015 đặt điều kiện tuân thủ đúng quy trình, quy phạm và áp dụng đầy đủ biện pháp phòng ngừa khi nghiên cứu, thử nghiệm hoặc áp dụng tiến bộ mới.",
        "Nhóm thử nghiệm cảm biến đã thực hiện đúng quy trình và áp dụng mọi biện pháp phòng ngừa bắt buộc. Nếu thử nghiệm vẫn gây thiệt hại theo đúng giả thiết, hành vi không phải là tội phạm theo Điều 25 BLHS 2015.",
    ),
    (
        "giam-nhe-ca-nhan-trong-dong-pham", True,
        "Trong vụ đồng phạm, một tình tiết giảm nhẹ thuộc riêng một người. Tòa án chỉ áp dụng tình tiết ấy cho người có tình tiết. Phát biểu này đúng hay sai?",
        ("BLHS2015_D58",),
        "Điều 58 BLHS 2015 yêu cầu xem xét tính chất đồng phạm và mức độ tham gia của mỗi người. Tình tiết giảm nhẹ, tăng nặng hoặc loại trừ trách nhiệm hình sự thuộc ai chỉ áp dụng cho người đó.",
        "Nếu một người có tình tiết giảm nhẹ đã được xác nhận do hành động riêng của mình, tình tiết đó không tự động áp dụng cho những người cùng vụ.",
    ),
    (
        "quoc-hoi-quyen-lap-hien-lap-phap", True,
        "Có đúng không khi nói Quốc hội thực hiện cả quyền lập hiến và quyền lập pháp theo Hiến pháp 2013?",
        ("HP2013_D69",),
        "Điều 69 Hiến pháp 2013 xác định Quốc hội là cơ quan đại biểu cao nhất của Nhân dân, cơ quan quyền lực nhà nước cao nhất và thực hiện quyền lập hiến, quyền lập pháp.",
        "Việc Quốc hội sửa đổi Hiến pháp và việc Quốc hội ban hành một đạo luật lần lượt minh họa cho thực hiện quyền lập hiến và quyền lập pháp.",
    ),
    (
        "toa-an-thuc-hien-quyen-tu-phap", False,
        "Một sơ đồ phân loại Tòa án nhân dân vào nhóm cơ quan thực hiện quyền hành pháp vì Tòa án áp dụng pháp luật khi xét xử. Sơ đồ này phù hợp Hiến pháp 2013. Đúng hay sai?",
        ("HP2013_D102_K1",),
        "Khoản 1 Điều 102 Hiến pháp 2013 xác định Tòa án nhân dân là cơ quan xét xử và thực hiện quyền tư pháp. Áp dụng pháp luật trong xét xử không thay đổi chức năng hiến định ấy.",
        "Khi Tòa án xét xử tranh chấp dân sự và ra bản án, Tòa thực hiện quyền tư pháp theo Hiến pháp.",
    ),
    (
        "hoi-to-trach-nhiem-nang-hon", False,
        "Ngày 14/12/2026, một dự thảo văn bản quy phạm pháp luật của cơ quan trung ương viện lý do lợi ích chung để đặt trách nhiệm pháp lý nặng hơn cho hành vi đã xảy ra. Lý do ấy làm việc hồi tố hợp lệ. Đúng hay sai?",
        ("VBQPPL2025_D55_K1", "VBQPPL2025_D55_K2", "VBQPPL2025_D55_K2_Pb"),
        "Điểm b khoản 2 Điều 55 Luật Ban hành văn bản quy phạm pháp luật 2025 cấm quy định hiệu lực trở về trước để đặt trách nhiệm pháp lý nặng hơn. Khoản 1 đặt điều kiện thật cần thiết để bảo đảm lợi ích chung của xã hội hoặc thực hiện các quyền, lợi ích được quy định trong luật, nghị quyết của Quốc hội. Dù đáp ứng khoản 1, văn bản vẫn chịu lệnh cấm theo khoản 2.",
        "Giả sử một cơ sở nộp báo cáo chậm vào năm 2025, khi mức phạt tối đa cho hành vi đó là 5 triệu đồng. Dự thảo năm 2026 không được dùng điều khoản hồi tố để áp dụng mức phạt 10 triệu đồng cho lần chậm nộp ấy, kể cả với mục tiêu bảo đảm lợi ích chung.",
    ),
    (
        "van-ban-quy-dinh-chi-tiet-tiep-tuc", True,
        "Khi văn bản quy phạm pháp luật được thay thế, một văn bản quy định chi tiết được công bố tiếp tục có hiệu lực một phần theo đúng thủ tục. Có đúng là phần được công bố có thể tiếp tục có hiệu lực?",
        ("VBQPPL2025_D57_K2",),
        "Khoản 2 Điều 57 Luật Ban hành văn bản quy phạm pháp luật 2025 quy định văn bản quy định chi tiết hết hiệu lực khi văn bản được quy định bị thay thế hoặc sửa đổi, bổ sung, trừ khi được công bố tiếp tục có hiệu lực toàn bộ hoặc một phần. Văn bản hành chính công bố phải được đăng tải theo luật.",
        "Cơ quan có thẩm quyền công bố đúng thủ tục rằng một phần văn bản hướng dẫn vẫn được áp dụng. Phần đã được công bố có thể tiếp tục có hiệu lực.",
    ),
)

_VALIDATION = (
    (
        "chi-phi-hop-ly-khi-khong-dat-ket-qua", True,
        "Trong một việc đáp ứng điều kiện thực hiện công việc không có ủy quyền, người thực hiện bàn giao lại và chứng minh các khoản chi hợp lý. Chủ công việc vẫn phải thanh toán các khoản đó dù kết quả không như họ mong muốn. Nhận định đúng hay sai?",
        ("BLDS2015_D576_K1",),
        "Khoản 1 Điều 576 BLDS 2015 buộc người có công việc được thực hiện tiếp nhận khi bàn giao và thanh toán chi phí hợp lý, kể cả khi kết quả không đạt ý muốn. Khoản chi hợp lý được xem xét riêng với thù lao.",
        "Người tự nguyện lo che chắn tài sản của chủ vắng mặt đã bỏ khoản chi hợp lý và sau đó bàn giao công việc. Che chắn không đạt kết quả mà chủ tài sản mong muốn vẫn phải được thanh toán các chi phí hợp lý.",
    ),
    (
        "dinh-cong-thieu-to-chuc-co-quyen", False,
        "Một nhóm người lao động ngừng việc tự nguyện và có tổ chức trong tranh chấp lao động tập thể. Không có tổ chức đại diện người lao động có quyền đứng ra tổ chức và lãnh đạo. Kết luận vẫn đương nhiên là cuộc đình công hợp pháp đúng hay sai?",
        ("BLLD2019_D198", "BLLD2019_D204_K2"),
        "Điều 198 BLLĐ 2019 quy định đình công do tổ chức đại diện người lao động có quyền thương lượng tập thể và là một bên tranh chấp tập thể tổ chức, lãnh đạo. Khoản 2 Điều 204 BLLĐ 2019 xác định thiếu tổ chức có quyền tổ chức và lãnh đạo là trường hợp đình công bất hợp pháp.",
        "Sự tự nguyện của một nhóm tự phát không thay cho điều kiện chủ thể. Nếu không có tổ chức đại diện có quyền đứng ra tổ chức và lãnh đạo, không thể kết luận đình công hợp pháp.",
    ),
    (
        "an-treo-khong-tu-dong", False,
        "Một bản án tuyên hai năm tù. Chỉ cần mức tù dưới ba năm thì Tòa án bắt buộc cho hưởng án treo. Nhận định đúng hay sai?",
        ("BLHS2015_D65_K1",),
        "Khoản 1 Điều 65 BLHS 2015 đặt ngưỡng xử phạt tù không quá ba năm. Tòa còn căn cứ nhân thân, tình tiết giảm nhẹ và đánh giá có cần buộc chấp hành hình phạt tù hay không.",
        "Người bị tuyên hai năm tù vẫn có thể phải chấp hành hình phạt tù nếu Tòa án đánh giá không đủ căn cứ cho hưởng án treo.",
    ),
    (
        "nhap-dia-gioi-va-van-ban-cu", True,
        "Ngày 27/08/2026, hai đơn vị hành chính cùng cấp nhập thành một. Đơn vị mới chưa quyết định việc áp dụng hoặc bãi bỏ văn bản cũ và chưa ban hành văn bản quy phạm pháp luật mới về vấn đề đó. Văn bản còn hiệu lực của mỗi đơn vị cũ tiếp tục có hiệu lực trong địa giới cũ. Đúng hay sai?",
        ("VBQPPL2025_D54_K2_Pb",),
        "Điểm b khoản 2 Điều 54 Luật Ban hành văn bản quy phạm pháp luật 2025 giữ hiệu lực của văn bản của đơn vị được nhập trong phạm vi cũ đến khi đơn vị mới có quyết định áp dụng, bãi bỏ hoặc ban hành văn bản quy phạm pháp luật mới.",
        "Sau khi nhập hai đơn vị cùng cấp A và B, một văn bản đang có hiệu lực của A có thể tiếp tục được áp dụng trong địa giới A cũ nếu đơn vị mới chưa xử lý văn bản đó theo điều luật.",
    ),
)

CASE_ROWS = (
    *(_case(*entry, split="train") for entry in _TRAIN),
    *(_case(*entry, split="validation", as_of="2026-08-27") for entry in _VALIDATION),
)
