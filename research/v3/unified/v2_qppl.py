"""Authored V2 extension for structural analysis of applied legal norms."""

from __future__ import annotations


_REFERENCE_DATE = "2026-12-14"
_STRUCTURE = "F-LEARNING:section:2.2.1"

# Each row is a separate statutory scenario. The last four are reserved for validation.
# A narrow statutory span is listed when it alone supports the requested analysis.
_NORMS = (
    (
        "giam-dinh-va-tuyen-bo", ("BLDS2015:22:1",),
        "Gia đình có kết luận giám định pháp y tâm thần xác nhận ông Khoa không thể nhận thức, làm chủ hành vi. Chưa ai yêu cầu Tòa án. Đọc đoạn đầu khoản 1 Điều 22 BLDS 2015 và phân tích cấu trúc quy phạm về việc tuyên bố mất năng lực hành vi dân sự. Kết luận giám định đã thay thế được quyết định của Tòa án chưa?",
        "Giả định gồm tình trạng do bệnh khiến người đó không thể nhận thức, làm chủ hành vi, yêu cầu của người có quyền, lợi ích liên quan hoặc cơ quan, tổ chức hữu quan và kết luận giám định pháp y tâm thần làm cơ sở.",
        "Quy định giao Tòa án ra quyết định tuyên bố mất năng lực hành vi dân sự khi có đủ điều kiện. Kết luận giám định là căn cứ chuyên môn. Gia đình mới có căn cứ này, chưa có quyết định tuyên bố.",
        "Chế tài xử lý vi phạm không được nêu. Tuyên bố của Tòa án xác lập tình trạng pháp lý theo điều kiện luật định.",
    ),
    (
        "tin-xau-vo-danh", ("BLDS2015:34:4",),
        "Một cá nhân bị ảnh hưởng uy tín vì tin đăng không xác định được người đưa. Chỉ xét khoản 4 Điều 34 BLDS 2015. Hãy tách điều kiện, quyền được trao và xác định khoản này có ấn định một hình thức phạt tiền hay không.",
        "Giả định là có tin làm ảnh hưởng xấu đến danh dự, nhân phẩm hoặc uy tín cá nhân và không xác định được người đưa tin.",
        "Quy định trao cho người bị đưa tin quyền yêu cầu Tòa án tuyên bố thông tin đó là không đúng. Người bị đưa tin có thể thực hiện quyền yêu cầu.",
        "Chế tài phạt người đưa tin không xuất hiện trong khoản 4. Khoản này quy định một cơ chế bảo vệ qua Tòa án.",
    ),
    (
        "quyen-con-va-tinh-trang-hon-nhan", ("BLDS2015:39:1",),
        "Hai trẻ cùng được xác định là con của một người cha. Cha mẹ của một trẻ đã kết hôn, cha mẹ của trẻ kia chưa kết hôn. Phân tích câu cuối khoản 1 Điều 39 BLDS 2015 theo giả định, quy định và chế tài. Tình trạng hôn nhân làm thay đổi địa vị của hai trẻ với cha mẹ theo câu này thế nào?",
        "Giả định là quan hệ giữa con với cha, mẹ đã được xác định. Quy phạm bao quát cả trường hợp cha mẹ đã kết hôn lẫn chưa kết hôn.",
        "Quy định là các con có quyền và nghĩa vụ như nhau đối với cha, mẹ. Tình trạng hôn nhân của cha mẹ không tạo ra sự phân biệt trong phạm vi quy tắc này.",
        "Chế tài đối với hành vi xâm phạm quyền của con chưa được nêu trong câu trích.",
    ),
    (
        "giam-sat-quan-ly-tai-san", ("BLDS2015:51:1",),
        "Hạnh đồng ý giám sát việc giám hộ. Cô cư trú ở xã M, người giám hộ cư trú ở xã N và người được giám hộ cư trú ở xã P. Kế hoạch giám sát bao gồm quản lý tài sản của người được giám hộ. Tách điều kiện làm phát sinh nghĩa vụ đăng ký và yêu cầu xử sự trong khoản 1 Điều 51 BLDS 2015.",
        "Giả định của nghĩa vụ đăng ký là việc giám sát giám hộ có liên quan đến quản lý tài sản của người được giám hộ. Hạnh đã đồng ý làm người giám sát.",
        "Quy định buộc người giám sát đăng ký tại Ủy ban nhân dân cấp xã nơi người được giám hộ cư trú. Trong tình huống này Hạnh phải đăng ký tại xã P.",
        "Chế tài do không đăng ký không được ấn định trong khoản 1 Điều 51.",
    ),
    (
        "doi-nguoi-giam-ho-tu-nguyen", ("BLDS2015:60:1:d",),
        "Người đang làm giám hộ chủ động đề nghị được thay vì chuyển nơi làm việc. Một người khác nhận làm giám hộ. Nếu chỉ phân tích điểm d khoản 1 Điều 60 BLDS 2015, hai sự kiện này nằm ở bộ phận nào và việc thay đổi có phải là một hình thức xử phạt?",
        "Giả định tại điểm d gồm hai điều kiện đồng thời. Người giám hộ hiện tại đề nghị được thay đổi và có người khác nhận làm giám hộ.",
        "Quy định cho phép thay đổi người giám hộ khi có đủ hai điều kiện của điểm d. Điểm d không tự xác định toàn bộ thủ tục thay thế.",
        "Chế tài xử phạt không xuất hiện. Việc thay đổi theo đề nghị và sự chấp nhận thuộc cơ chế tổ chức giám hộ.",
    ),
    (
        "mat-tich-thieu-ngay-cuoi", ("BLDS2015:68:1",),
        "Tin tức xác thực cuối cùng về Tín thuộc tháng 11/2024, không rõ ngày. Các biện pháp thông báo, tìm kiếm theo luật đã được thực hiện đầy đủ, vẫn không rõ Tín còn sống hay đã chết. Ngày 14/12/2026 người có quyền, lợi ích liên quan nộp yêu cầu. Phân tích quy phạm tại khoản 1 Điều 68 BLDS 2015 và xác định lúc nào bắt đầu tính hai năm biệt tích.",
        "Giả định gồm biệt tích từ hai năm liền trở lên, đã thông báo và tìm kiếm đúng luật mà không có tin tức xác thực, cùng yêu cầu của người có quyền, lợi ích liên quan. Vì chỉ biết tháng có tin cuối, thời hạn tính từ 01/12/2024. Đến 14/12/2026 đã đủ mốc thời gian.",
        "Quy định trao cho Tòa án thẩm quyền có thể tuyên bố Tín mất tích trên yêu cầu này. Đủ mốc hai năm không làm phát sinh tuyên bố tự động.",
        "Chế tài không được nêu. Tuyên bố mất tích là quyết định xác lập tình trạng pháp lý.",
    ),
    (
        "huy-tuyen-bo-chet-va-hon-nhan-moi", ("BLDS2015:73:2",),
        "Sau khi người vợ được tuyên bố chết, người chồng đã kết hôn hợp pháp với người khác. Người vợ trở về và Tòa án hủy quyết định tuyên bố chết. Từ khoản 2 Điều 73 BLDS 2015, hãy phân tích cấu trúc quy phạm và tác dụng của ngoại lệ trong trường hợp này.",
        "Giả định chung là Tòa án đã hủy quyết định tuyên bố một người là đã chết. Giả định riêng của ngoại lệ là vợ hoặc chồng người đó đã kết hôn với người khác.",
        "Quy định chung khôi phục quan hệ nhân thân. Theo ngoại lệ, việc kết hôn hợp pháp sau vẫn có hiệu lực. Vì vậy hôn nhân cũ không được khôi phục trong tình huống này.",
        "Chế tài không được ấn định. Đây là hậu quả pháp lý về tình trạng nhân thân, có quy tắc riêng để bảo toàn hôn nhân hợp pháp sau.",
    ),
    (
        "giao-vat-phu-cung-vat-chinh", ("BLDS2015:110:3",),
        "Máy may là vật chính, bàn đạp đi kèm đã xác định là vật phụ có thể tháo rời. Hợp đồng buộc giao máy và không có thỏa thuận loại bàn đạp. Hãy phân tích khoản 3 Điều 110 BLDS 2015 và giải thích bàn đạp có thuộc phạm vi nghĩa vụ giao không.",
        "Giả định là bên có nghĩa vụ thực hiện việc chuyển giao vật chính có vật phụ, trong khi các bên không có thỏa thuận khác.",
        "Quy định buộc giao cả vật phụ khi giao vật chính. Trong dữ kiện đã xác định, bên giao phải giao bàn đạp cùng máy. Thỏa thuận khác có thể làm thay đổi quy tắc mặc định.",
        "Chế tài hay biện pháp xử lý đối với việc giao thiếu chưa được nêu tại khoản 3.",
    ),
    (
        "nham-lan-khac-phuc-ngay", ("BLDS2015:126:2",),
        "Khi ký hợp đồng thuê kho, hai bên nhầm mã cửa. Họ phát hiện và sửa ngay. Kho đúng vẫn đáp ứng nguyên vẹn mục đích xác lập hợp đồng của các bên. Phân tích quy phạm tại khoản 2 Điều 126 BLDS 2015 và xác định nhầm mã có làm hợp đồng vô hiệu do nhầm lẫn không.",
        "Giả định là giao dịch được xác lập có nhầm lẫn, nhưng mục đích của các bên đã đạt hoặc sai sót có thể được khắc phục ngay để vẫn đạt mục đích. Việc sửa mã ngay đáp ứng nhánh thứ hai.",
        "Quy định giữ hiệu lực của giao dịch xét theo căn cứ vô hiệu do nhầm lẫn. Trong tình huống, nhầm mã được khắc phục ngay và không làm mất mục đích thuê.",
        "Chế tài không được đặt ra tại khoản 2. Khoản này giới hạn căn cứ làm giao dịch vô hiệu do nhầm lẫn.",
    ),
    (
        "hoan-tra-khi-het-hien-vat", ("BLDS2015:131:2",),
        "Hai bên đã nhận đối giá và vật tư từ một giao dịch bị tuyên vô hiệu. Vật tư đã tiêu hao hết, không thể hoàn trả bằng hiện vật. Theo khoản 2 Điều 131 BLDS 2015, hãy phân tích vai trò của điều kiện không thể hoàn trả hiện vật và biện pháp khôi phục.",
        "Giả định chung là giao dịch dân sự vô hiệu và các bên đã nhận tài sản hoặc lợi ích. Điều kiện để dùng giá trị bằng tiền là hiện vật không thể hoàn trả.",
        "Quy định về cách xử lý là khôi phục tình trạng ban đầu, hoàn trả cho nhau phần đã nhận. Vật tư đã tiêu hao phải được trị giá thành tiền để hoàn trả.",
        "Ở góc độ quy phạm hậu quả của giao dịch vô hiệu, hoàn trả là hậu quả dân sự mang tính khôi phục. Khoản 2 không đặt mức phạt hoặc mặc nhiên buộc bồi thường.",
    ),
    (
        "mot-thang-gian-doan", ("BLDS2015:146:1:c",),
        "Hợp đồng cho đơn vị sử dụng phòng theo nhiều đợt rời nhau, cộng tổng thời hạn 'một tháng', không quy định riêng cách đếm. Hãy xác định giả định, quy định và chế tài trong quy tắc ở điểm c khoản 1 Điều 146 BLDS 2015. Tháng dương lịch dài 31 ngày có buộc phải dùng 31 ngày không?",
        "Giả định là các bên thỏa thuận thời hạn một tháng và các khoảng thời gian diễn ra không liền nhau. Điều kiện không liền nhau là yếu tố quyết định.",
        "Quy định về cách quy đổi là một tháng tính bằng 30 ngày trong phạm vi này. Số ngày của tháng dương lịch cụ thể không thay đổi kết quả đó.",
        "Chế tài chưa được nêu. Quy tắc xác định cách tính thời hạn.",
    ),
    (
        "loai-ngay-dau-cua-han", ("BLDS2015:147:2",),
        "Giấy giao nhận ấn định thời hạn ba ngày tính từ ngày nhận phiếu 14/12/2026. Chỉ xét mốc bắt đầu tính theo khoản 2 Điều 147 BLDS 2015. Phân tích cấu trúc quy phạm và cho biết ngày nào là ngày thứ nhất.",
        "Giả định là thời hạn được xác định theo ngày, tuần, tháng hoặc năm. Ở đây thời hạn được ấn định bằng ngày và ngày nhận phiếu là mốc xác định.",
        "Quy định loại ngày 14/12 khỏi phép đếm. Ngày 15/12/2026, ngày kế tiếp liền kề, là ngày thứ nhất.",
        "Chế tài chậm thực hiện không được quy định tại khoản 2. Khoản này chỉ xác định mốc khởi đầu.",
    ),
    (
        "han-theo-su-kien", ("BLDS2015:144:2",),
        "Hợp đồng mô tả thời hạn bằng mốc ban quản lý nghiệm thu xong, một sự kiện có thể xảy ra, thay vì điền số ngày. Theo khoản 2 Điều 144 BLDS 2015, phân tích cấu trúc quy phạm cho phép xác định thời hạn theo sự kiện.",
        "Giả định là cần xác định thời hạn và có một sự kiện có thể sẽ xảy ra làm mốc.",
        "Quy định cho phép xác định thời hạn theo đơn vị thời gian hoặc theo sự kiện có thể xảy ra. Nghiệm thu xong là dạng mốc sự kiện trong đề.",
        "Chế tài không xuất hiện. Khoản này không quy định hậu quả khi sự kiện dự kiến không thành.",
    ),
    (
        "tu-bao-ve-trong-gioi-han", ("BLDS2015:164:1",),
        "Chủ máy phát hiện quyền của mình đang bị xâm phạm. Chủ máy muốn ngăn chặn bằng một biện pháp đã cho là trái pháp luật. Phân tích cấu trúc khoản 1 Điều 164 BLDS 2015 và xác định giới hạn của quyền tự bảo vệ.",
        "Giả định là chủ sở hữu hoặc người có quyền khác đối với tài sản cần ngăn người có hành vi xâm phạm quyền của mình.",
        "Quy định cho phép chủ thể tự bảo vệ, ngăn chặn bằng biện pháp hợp pháp. Biện pháp đã được xác định trái luật nằm ngoài phạm vi quyền này.",
        "Chế tài áp dụng đối với hành vi xâm phạm hay đối với người dùng biện pháp trái luật chưa được khoản 1 quy định.",
    ),
    (
        "yeu-cau-cham-dut-can-tro", ("BLDS2015:169",),
        "Một người đang thực hiện hợp pháp quyền sở hữu thì gặp hành vi cản trở đã được xác định trái pháp luật. Phân tích Điều 169 BLDS 2015 theo ba bộ phận. Người đó có những đường yêu cầu nào để dừng cản trở?",
        "Giả định là chủ thể đang thực hiện quyền sở hữu hoặc quyền khác đối với tài sản và gặp hành vi cản trở trái pháp luật.",
        "Quy định trao quyền yêu cầu trực tiếp người cản trở chấm dứt, hoặc yêu cầu Tòa án hay cơ quan nhà nước có thẩm quyền khác buộc họ chấm dứt.",
        "Chấm dứt hành vi là biện pháp bảo vệ, khắc phục cản trở. Điều 169 không quy định tiền phạt hay tự động bồi thường.",
    ),
    (
        "vi-tri-dao-gieng", ("BLDS2015:177:2",),
        "Một chủ công trình chuẩn bị đào giếng gần mốc giới. Đề cho khoản 2 Điều 177 BLDS 2015 và không cho quy định xây dựng chuyên ngành. Hãy phân tích cấu trúc quy phạm, làm rõ có thể ghi chính xác một khoảng cách tối thiểu bằng mét hay chưa.",
        "Giả định ở câu đầu là chủ công trình đào giếng, đào ao hoặc xây dựng công trình dưới mặt đất gần mốc giới.",
        "Quy định buộc đặt công trình cách mốc giới theo khoảng cách do pháp luật về xây dựng quy định. Khoản này dẫn chiếu nên chưa đủ để chốt con số mét.",
        "Chế tài khi vi phạm khoảng cách không xuất hiện trong khoản 2.",
    ),
    (
        "cua-quay-ra-duong-chung", ("BLDS2015:178:1",),
        "Chủ nhà dự định làm cửa sổ quay ra đường đi chung và cho rằng chỉ cần các hộ bên cạnh đồng ý. Từ khoản 1 Điều 178 BLDS 2015, hãy chỉ ra giả định, quy định và giới hạn kết luận từ đoạn luật này.",
        "Giả định là chủ sở hữu nhà dự định trổ cửa ra vào hoặc cửa sổ quay sang nhà bên cạnh, nhà đối diện hoặc đường đi chung.",
        "Quy định giới hạn việc trổ cửa theo pháp luật về xây dựng. Đề chưa cho chuẩn xây dựng cụ thể và sự đồng ý của các hộ chưa chứng minh đáp ứng chuẩn đó.",
        "Chế tài không xuất hiện trong khoản 1. Muốn xác định cách xử lý phải tìm căn cứ có liên quan.",
    ),
    (
        "gia-cam-sau-cong-khai", ("BLDS2015:232:1",),
        "Bình bắt được mấy con vịt đi lạc. Bình nuôi giữ một tháng rồi mới thông báo công khai hôm 14/12/2026. Phân tích khoản 1 Điều 232 BLDS 2015 theo giả định, quy định và chế tài. Thời gian nuôi trước thông báo đã làm phát sinh quyền sở hữu chưa?",
        "Giả định ban đầu là gia cầm của người khác bị thất lạc và có người bắt được. Điều kiện chuyển quyền là đã qua một tháng kể từ ngày thông báo công khai mà không có người đến nhận.",
        "Quy định buộc Bình thông báo công khai và xác lập quyền sở hữu đối với gia cầm cùng hoa lợi trong thời gian nuôi giữ khi đủ điều kiện. Tháng nuôi trước ngày 14/12 không tính vào hạn chờ sau thông báo.",
        "Chế tài xử phạt vắng mặt trong khoản 1. Chuyển quyền sau hạn chờ là hậu quả pháp lý của các điều kiện đã nêu.",
    ),
    (
        "tu-bo-quyen-va-moi-truong", ("BLDS2015:239",),
        "Một chủ xưởng muốn công khai tuyên bố từ bỏ tài sản mà việc bỏ lại có thể gây ô nhiễm môi trường. Chỉ phân tích Điều 239 BLDS 2015. Hai đoạn dùng những giả định khác nhau nào và người chủ còn phải tuân theo yêu cầu gì?",
        "Giả định chung là chủ sở hữu muốn từ bỏ quyền sở hữu. Giả định bổ sung là việc từ bỏ có thể gây hại đến trật tự, an toàn xã hội hoặc gây ô nhiễm môi trường.",
        "Quy định chung cho phép từ bỏ bằng tuyên bố công khai hoặc hành vi thể hiện từ bỏ các quyền chiếm hữu, sử dụng và định đoạt. Khi có nguy cơ môi trường theo đề, việc từ bỏ phải tuân theo quy định pháp luật liên quan.",
        "Chế tài cụ thể không xuất hiện tại Điều 239. Điều này không tự xác định cách xử phạt trong lĩnh vực môi trường.",
    ),
    (
        "quyen-lien-ke-theo-di-chuc", ("BLDS2015:246",),
        "Trong bài tập, di chúc hợp pháp đã xác lập quyền đối với bất động sản liền kề. Có ý kiến cho rằng Điều 246 BLDS 2015 đòi đồng thời thêm thỏa thuận và địa thế tự nhiên mới đủ. Phân tích các phần của quy phạm xác lập quyền.",
        "Giả định là có một trong các căn cứ xác lập được xác định trong Điều 246, gồm địa thế tự nhiên, luật, thỏa thuận hoặc di chúc.",
        "Quy định công nhận quyền đối với bất động sản liền kề có thể được xác lập theo từng căn cứ. Di chúc trong đề là một căn cứ độc lập, không phải chứng minh đồng thời cả ba căn cứ còn lại.",
        "Chế tài không được nêu. Điều 246 liệt kê căn cứ xác lập quyền.",
    ),
    (
        "thay-doi-khai-thac-thua-chiu-quyen", ("BLDS2015:249",),
        "Chủ thửa đất chịu hưởng quyền sửa khu sân làm thay đổi cách chủ thửa bên cạnh thực hiện quyền liền kề đã có. Công trình chưa khởi công. Phân tích cấu trúc Điều 249 BLDS 2015. Người sửa sân có nghĩa vụ gì với người hưởng quyền?",
        "Giả định là cách sử dụng, khai thác bất động sản chịu hưởng quyền thay đổi và làm thay đổi cách thực hiện quyền của bất động sản hưởng quyền.",
        "Quy định buộc chủ đất sửa sân thông báo trước trong thời hạn hợp lý cho chủ đất hưởng quyền và tạo điều kiện thuận lợi phù hợp với thay đổi.",
        "Chế tài cụ thể khi chủ đất không thông báo hoặc không tạo điều kiện chưa được Điều 249 ấn định.",
    ),
    (
        "day-lien-lac-va-boi-thuong", ("BLDS2015:255",),
        "Chủ một bất động sản mắc đường dây liên lạc qua đất kế bên và gây hỏng tài sản của chủ đất đó. Từ Điều 255 BLDS 2015, hãy tách cách xử sự được phép, điều kiện bảo đảm và hậu quả khi gây thiệt hại.",
        "Giả định của quyền là chủ sở hữu bất động sản mắc đường dây tải điện hoặc thông tin liên lạc qua bất động sản khác. Giả định làm phát sinh trách nhiệm là việc thực hiện gây thiệt hại.",
        "Quy định cho phép mắc đường dây một cách hợp lý, kèm nghĩa vụ bảo đảm an toàn và thuận tiện cho chủ sở hữu bị ảnh hưởng.",
        "Chế tài dân sự được thể hiện ở nghĩa vụ bồi thường nếu gây thiệt hại. Điều này không xác định mức bồi thường cụ thể.",
    ),
    (
        "quyen-be-mat-khi-tu-choi-nhan", ("BLDS2015:273:2",),
        "Khi quyền bề mặt hết hạn, người có quyền bề mặt vẫn để lại các kệ của mình và hai bên không có thỏa thuận khác. Người có quyền sử dụng đất từ chối nhận, sau đó phải xử lý số kệ. Tách quy định xử sự và các hậu quả có điều kiện trong khoản 2 Điều 273 BLDS 2015.",
        "Giả định của nghĩa vụ ban đầu là quyền bề mặt sắp chấm dứt, tài sản thuộc chủ thể quyền này và không có thỏa thuận khác. Điều kiện phát sinh chi phí là chủ thể quyền sử dụng đất không nhận tài sản chưa xử lý và phải tự xử lý.",
        "Quy định buộc chủ thể quyền bề mặt xử lý tài sản trước khi quyền chấm dứt. Nếu chưa xử lý, quyền sở hữu thông thường chuyển sang người có quyền sử dụng đất từ lúc chấm dứt, trừ khi người này không nhận.",
        "Hậu quả dân sự trong đề là người có quyền bề mặt phải thanh toán chi phí xử lý. Khoản này không ấn định tiền phạt. Từ chối nhận làm loại trừ hệ quả chuyển quyền sở hữu mặc định.",
    ),
    (
        "xu-ly-bao-dam-co-nguy-co", ("BLDS2015:300",),
        "Tài sản bảo đảm sắp hư hỏng đến mức giảm giá trị. Bên nhận bảo đảm đủ điều kiện xử lý tài sản, bán ngay nhưng bỏ qua thông báo và việc bỏ qua này gây thiệt hại cho một bên cùng nhận bảo đảm. Phân tích hai khoản Điều 300 BLDS 2015, chỉ rõ ngoại lệ về thời điểm và hệ quả của việc không thông báo.",
        "Giả định thông thường là bên nhận bảo đảm chuẩn bị xử lý tài sản. Tài sản có nguy cơ hư hỏng làm giảm hoặc mất giá trị là giả định riêng cho xử lý ngay.",
        "Quy định thông thường buộc thông báo bằng văn bản trong một thời hạn hợp lý trước khi xử lý. Khi có nguy cơ theo đề, có thể xử lý ngay nhưng đồng thời phải thông báo cho bên bảo đảm và các bên nhận bảo đảm khác.",
        "Chế tài dân sự là bồi thường khi không thông báo theo khoản 1 và việc đó gây thiệt hại. Đề đã cho quan hệ nhân quả đối với một bên cùng nhận bảo đảm.",
    ),
    (
        "chuan-dinh-gia-bao-dam", ("BLDS2015:306:2",),
        "Đơn vị định giá được các bên thống nhất chọn nhưng lại đề xuất giá dựa trên ưu đãi riêng dành cho một bên, không phù hợp giá thị trường. Chỉ dùng khoản 2 Điều 306 BLDS 2015 và phân tích cấu trúc quy phạm về chuẩn định giá.",
        "Giả định là đang thực hiện việc định giá tài sản bảo đảm. Việc các bên đã đồng ý chọn đơn vị định giá không loại bỏ yêu cầu đối với kết quả định giá.",
        "Quy định đòi định giá khách quan và phù hợp với giá thị trường. Giá theo đặc quyền riêng, đã được xác định không phù hợp giá thị trường, không đáp ứng chuẩn này.",
        "Chế tài cụ thể và điều kiện đòi bồi thường không nằm trong khoản 2.",
    ),
    (
        "thu-tu-thuc-hien-hop-dong-song-vu", ("BLDS2015:410:2",),
        "Trong một hợp đồng song vụ, xưởng cần nhiều ngày để lắp đặt hệ thống còn việc bên kia bàn giao bộ điều khiển có thể hoàn tất ngay. Không có thỏa thuận thứ tự. Đề xác định hai nghĩa vụ không thể thực hiện đồng thời và nghĩa vụ lắp đặt mất nhiều thời gian hơn. Phân tích khoản 2 Điều 410 BLDS 2015 và xác định bên nào phải bắt đầu thực hiện trước.",
        "Giả định chung là hợp đồng song vụ không có thỏa thuận bên nào thực hiện trước. Điểm tách hai nhánh là các nghĩa vụ có thể thực hiện đồng thời hay không.",
        "Quy định chung buộc hai bên thực hiện đồng thời. Khi không thể làm đồng thời, nghĩa vụ mất nhiều thời gian hơn phải được thực hiện trước. Theo dữ kiện, đó là nghĩa vụ lắp đặt của xưởng.",
        "Chế tài khi một bên không thực hiện đúng thứ tự chưa được quy định tại khoản 2.",
    ),
    (
        "vat-dac-dinh-bi-hong", ("BLDS2015:356:1",),
        "Bên có nghĩa vụ không giao chiếc máy đã cá biệt hóa bằng số sê-ri. Chính chiếc máy đó đã bị hư hỏng. Phân tích khoản 1 Điều 356 BLDS 2015. So sánh yêu cầu bên bị vi phạm có thể nêu khi máy còn nguyên với tình huống đã cho.",
        "Giả định chung là nghĩa vụ giao vật đặc định không được thực hiện. Cần xét thêm việc chính vật đó còn và nguyên vẹn, hay đã không còn hoặc bị hư hỏng.",
        "Quy định cho bên bị vi phạm quyền yêu cầu giao đúng vật đặc định nếu còn có thể giao vật đúng yêu cầu. Một chiếc máy khác cùng loại không đương nhiên thay thế được chiếc máy đã cá biệt hóa.",
        "Chế tài dân sự trong nhánh không còn hoặc hư hỏng là bên vi phạm phải thanh toán giá trị của vật. Khoản này không ấn định một mức phạt.",
    ),
    (
        "thay-doi-hoan-canh-da-biet-truoc", ("BLDS2015:420:1",),
        "Đối tác muốn áp dụng khoản 1 Điều 420 BLDS 2015 vì chi phí cung ứng tăng nghiêm trọng. Biến động ấy xảy ra sau khi ký nhưng hai bên đã lường trước lúc ký. Phân tích cấu trúc quy phạm xác định hoàn cảnh thay đổi cơ bản. Làm rõ yêu cầu đồng thời của các điều kiện.",
        "Giả định gồm biến động khách quan sau giao kết, không thể lường trước, đủ lớn để nếu biết trước thì hợp đồng không được ký hoặc có nội dung hoàn toàn khác, tiếp tục thực hiện theo nội dung cũ gây thiệt hại nghiêm trọng, và bên bị ảnh hưởng đã dùng mọi biện pháp cần thiết trong khả năng để ngăn chặn hoặc giảm ảnh hưởng nhưng không được.",
        "Quy định xác định một hoàn cảnh là thay đổi cơ bản khi đủ cả năm điều kiện. Việc hai bên đã lường trước làm thiếu điều kiện, dù chi phí tăng nghiêm trọng.",
        "Chế tài không nêu ở khoản 1. Khoản này định ra tiêu chí, chưa quy định biện pháp xử lý hợp đồng.",
    ),
    (
        "thiet-hai-trong-bao-hanh", ("BLDS2015:449",),
        "Một khuyết tật kỹ thuật của máy bơm gây thiệt hại trong thời hạn bảo hành. Bên mua có điều kiện giảm thiệt hại nhưng đã bỏ qua. Chỉ xét Điều 449 BLDS 2015, hãy phân tích quy phạm và phân biệt điều kiện loại trừ bồi thường với điều kiện giảm mức bồi thường.",
        "Giả định chung là khuyết tật kỹ thuật của vật gây thiệt hại trong thời hạn bảo hành. Hai nhánh riêng là thiệt hại xảy ra do lỗi bên mua được bên bán chứng minh, và bên mua không áp dụng biện pháp ngăn chặn, hạn chế thiệt hại trong khả năng.",
        "Quy định cho bên mua quyền yêu cầu bồi thường bên cạnh biện pháp bảo hành. Bên bán được miễn nếu chứng minh thiệt hại xảy ra do lỗi bên mua. Bỏ qua biện pháp cần thiết trong khả năng là căn cứ giảm mức bồi thường.",
        "Chế tài dân sự là bồi thường với phạm vi được điều chỉnh theo hai nhánh trên. Theo dữ kiện chỉ cho việc bỏ qua biện pháp giảm thiệt hại, chưa có căn cứ khẳng định miễn toàn bộ.",
    ),
    (
        "ban-quyen-doi-no-co-cam-ket", ("BLDS2015:450:2",),
        "Bên bán chuyển nhượng một quyền đòi nợ và cam kết bảo đảm khả năng thanh toán của người mắc nợ. Đến hạn người mắc nợ không trả. Phân tích phạm vi và kết cấu của khoản 2 Điều 450 BLDS 2015. Tác dụng của cam kết là gì?",
        "Giả định gồm đối tượng mua bán là quyền đòi nợ, bên bán có cam kết bảo đảm khả năng thanh toán của người mắc nợ và người mắc nợ không trả khi đến hạn.",
        "Quy định gắn nghĩa vụ liên đới thanh toán của bên bán với chính cam kết và sự kiện không trả đúng hạn. Không suy ra nghĩa vụ này từ mọi giao dịch chuyển nhượng quyền đòi nợ.",
        "Hậu quả dân sự khi đủ điều kiện là bên bán phải liên đới chịu trách nhiệm thanh toán. Khoản 2 không đặt chế tài phạt tiền.",
    ),
    (
        "su-dung-trong-khi-tra-dan", ("BLDS2015:453",),
        "Hai bên mua bán máy công nghiệp trả dần bằng văn bản. Bên mua đã nhận máy, còn nợ kỳ cuối và các bên không có thỏa thuận khác. Hãy tách quy tắc về bảo lưu quyền sở hữu và quy tắc sử dụng, chịu rủi ro theo Điều 453 BLDS 2015.",
        "Giả định là các bên thỏa thuận trả dần sau khi nhận tài sản và chưa trả đủ tiền. Đề không có thỏa thuận làm khác các quy tắc mặc định.",
        "Quy định đòi hợp đồng mua trả dần lập thành văn bản. Bên bán được bảo lưu quyền sở hữu đến khi được trả đủ. Bên mua được sử dụng tài sản đã nhận và phải chịu rủi ro trong thời gian sử dụng.",
        "Chế tài đối với việc chậm trả hay vi phạm hình thức không được Điều 453 ấn định. Bảo lưu quyền sở hữu và chịu rủi ro là các hệ quả của cấu trúc giao dịch trong đề.",
    ),
    (
        "hao-mon-va-hu-hong-tai-san-thue", ("BLDS2015:479:1",),
        "Khi thuê bộ bàn ghế, người thuê làm hỏng một ghế. Các vết mòn trên số ghế còn lại chỉ do sử dụng tự nhiên. Đọc khoản 1 Điều 479 BLDS 2015 rồi chỉ ra giả định, quy định và chế tài. Hai nhóm ghế dẫn tới hậu quả giống nhau không?",
        "Giả định chung là có tài sản thuê do bên thuê quản lý. Giả định bồi thường là bên thuê làm mất hoặc hư hỏng tài sản. Hao mòn tự nhiên do sử dụng thuộc ngoại lệ.",
        "Quy định buộc bên thuê bảo quản, bảo dưỡng và sửa chữa nhỏ đối với tài sản thuê.",
        "Chế tài dân sự là phải bồi thường về chiếc ghế mà bên thuê làm hỏng. Bên thuê không chịu trách nhiệm về các vết mòn tự nhiên được nêu.",
    ),
    (
        "roi-hop-tac-dung-mot-nua", ("BLDS2015:510",),
        "Hợp đồng hợp tác không đặt điều kiện riêng về việc rút. Một thành viên có lý do chính đáng nhưng chỉ đúng một nửa tổng số thành viên đồng ý, rồi vẫn rút. Phân tích điều kiện, quyền và hậu quả theo Điều 510 BLDS 2015.",
        "Giả định của quyền rút là đáp ứng điều kiện đã thỏa thuận, hoặc có lý do chính đáng và được hơn một nửa tổng số thành viên đồng ý. Đúng một nửa chưa đạt yêu cầu của nhánh thứ hai.",
        "Quy định cho thành viên quyền rút khi thuộc một trong hai nhánh. Việc có lý do chính đáng riêng lẻ chưa tạo quyền rút theo dữ kiện.",
        "Chế tài dân sự theo khoản 3 là người rút ngoài các trường hợp khoản 1 bị xác định là bên vi phạm và phải thực hiện trách nhiệm dân sự theo luật liên quan. Không tự đặt số tiền phải trả.",
    ),
    (
        "vat-lieu-con-lai-sau-gia-cong", ("BLDS2015:553",),
        "Xưởng gia công giao xong sản phẩm, hợp đồng chấm dứt nhưng còn một phần vật liệu do khách đưa. Hai bên chưa có thỏa thuận về phần dư. Phân tích cấu trúc Điều 553 BLDS 2015 và tác dụng của cụm từ 'trừ trường hợp có thỏa thuận khác'.",
        "Giả định là hợp đồng gia công chấm dứt và còn nguyên vật liệu. Không có thỏa thuận khác về cách xử lý phần dư.",
        "Quy định buộc bên nhận gia công hoàn trả vật liệu còn lại cho bên đặt gia công. Cụm ngoại lệ cho phép các bên thống nhất cách xử lý khác.",
        "Chế tài cho hành vi chưa hoàn trả không được Điều 553 quy định.",
    ),
    (
        "uy-quyen-thieu-thoa-thuan-ve-han", ("BLDS2015:563",),
        "Hợp đồng ủy quyền có ngày xác lập nhưng không ghi thời hạn. Quy định pháp luật chuyên ngành của tình huống cũng không ấn định thời hạn. Hãy phân tích cấu trúc Điều 563 BLDS 2015. Quy tắc một năm áp dụng từ khi nào?",
        "Giả định của quy tắc bổ sung là hợp đồng ủy quyền không có thỏa thuận về thời hạn và pháp luật cũng không quy định thời hạn. Hai điều kiện cần đồng thời.",
        "Quy định mặc định thời hạn hiệu lực là một năm kể từ ngày xác lập việc ủy quyền. Khi có thỏa thuận hoặc quy định pháp luật về thời hạn, phải xem căn cứ đó.",
        "Chế tài chưa được nêu tại Điều 563. Hết hạn là vấn đề phạm vi hiệu lực theo thời gian.",
    ),
    (
        "dai-dien-tiep-nhan-cong-viec", ("BLDS2015:578:2",),
        "Lâm tự nguyện làm một công việc vì lợi ích của Vy trong trường hợp đủ điều kiện thực hiện công việc không có ủy quyền. Người đại diện hợp pháp của Vy đến và tiếp nhận công việc. Chỉ xét khoản 2 Điều 578 BLDS 2015, hãy phân tích cấu trúc và hậu quả của sự kiện tiếp nhận.",
        "Giả định là công việc đã được thực hiện không có ủy quyền và người có công việc, người thừa kế hoặc người đại diện của người đó tiếp nhận.",
        "Quy định cho việc thực hiện công việc không có ủy quyền chấm dứt khi sự kiện tiếp nhận xảy ra. Người đại diện của Vy thuộc nhóm người tiếp nhận được quy định.",
        "Chế tài chưa được khoản 2 ấn định. Chấm dứt công việc là hậu quả pháp lý của việc tiếp nhận, còn việc quyết toán phải đối chiếu căn cứ khác.",
    ),
    (
        "thu-viec-lan-hai-cung-viec", ("BLLD2019:25",),
        "Một nhân viên nghiệp vụ đã thử việc 25 ngày cho vị trí hiện tại. Doanh nghiệp muốn thỏa thuận một lần thử việc mới 5 ngày cho chính công việc đó. Theo Điều 25 Bộ luật Lao động 2019, hãy phân tích giả định, quy định, chế tài và kết luận về đề xuất.",
        "Giả định là các bên thỏa thuận thử việc cho một công việc thuộc nhóm nhân viên nghiệp vụ. Cần tách số lần thử việc và giới hạn thời gian của một lần.",
        "Quy định chỉ cho thử việc một lần đối với một công việc và giới hạn không quá 30 ngày đối với công việc nhân viên nghiệp vụ. Lần mới không được phép, dù tổng hai đợt chỉ là 30 ngày.",
        "Chế tài khi thử việc hai lần không có trong Điều 25. Điều này đặt ra quy tắc về cách xử sự khi thỏa thuận thử việc.",
    ),
    (
        "luong-thu-viec-thoa-thuan-thap", ("BLLD2019:26",),
        "Doanh nghiệp và người thử việc thống nhất bằng văn bản mức lương thử việc bằng 80% mức lương của chính công việc đó. Không xét số tiền khác. Phân tích cấu trúc Điều 26 Bộ luật Lao động 2019 và giới hạn của quyền thỏa thuận.",
        "Giả định là người lao động đang thử việc và hai bên xác định tiền lương trong thời gian đó, với mức lương của công việc làm mốc so sánh.",
        "Quy định cho phép thỏa thuận nhưng đặt mức sàn bằng 85% tiền lương của công việc. Hai bên đồng ý 80% vẫn không đáp ứng mức tối thiểu.",
        "Chế tài cụ thể đối với trả lương thử việc dưới chuẩn không được nêu tại Điều 26.",
    ),
    (
        "dong-bo-hieu-luc-van-ban-chi-tiet", ("VBQPPL2025:53:2",),
        "Ngày 14/12/2026, một nhóm lập lịch soạn văn bản quy định chi tiết. Nội dung được giao sẽ có hiệu lực sau ngày có hiệu lực chung của văn bản giao, và đề đã xác định lấy mốc của chính nội dung ấy. Theo khoản 2 Điều 53 Luật Ban hành văn bản quy phạm pháp luật 2025, hãy phân tích điều kiện và nghĩa vụ về thời điểm.",
        "Giả định là có văn bản được giao quy định chi tiết. Đề nêu một nội dung được giao có thời điểm hiệu lực riêng.",
        "Quy định buộc ban hành văn bản quy định chi tiết để có hiệu lực đồng thời với văn bản giao hoặc với nội dung được giao. Trong trường hợp đề xác định mốc riêng của nội dung, cần đồng bộ theo mốc của nội dung đó.",
        "Chế tài khi văn bản chi tiết ban hành hoặc có hiệu lực chậm không được nêu trong khoản 2.",
    ),
    (
        "cam-hoi-to-tang-trach-nhiem", ("VBQPPL2025:55:2:b",),
        "Tại ngày 14/12/2026, một dự thảo muốn áp dụng mức trách nhiệm pháp lý nặng hơn cho những hành vi đã thực hiện trước thời điểm dự kiến có hiệu lực. Chỉ xét điểm b khoản 2 Điều 55 Luật Ban hành văn bản quy phạm pháp luật 2025. Phân tích giả định, quy định và chế tài đối với chính đề xuất hồi tố.",
        "Giả định của điểm b là dự kiến cho văn bản hiệu lực trở về trước trong khi văn bản quy định trách nhiệm pháp lý nặng hơn.",
        "Quy định cấm đặt hiệu lực trở về trước đối với mức trách nhiệm nặng hơn. Mức tăng là nội dung làm kích hoạt điều cấm đối với nhà làm văn bản.",
        "Chế tài đối với việc vi phạm điều cấm không được nêu ở điểm b. Mức trách nhiệm nặng hơn là đối tượng của lệnh cấm hồi tố trong quy phạm đang phân tích.",
    ),
)


def _case(index: int, entry: tuple) -> dict:
    slug, sources, question, assumption, disposition, consequence = entry
    rubric = [assumption, disposition, consequence]
    references = [*sources, _STRUCTURE]
    return {
        "id": f"v2-qppl-{slug}",
        "mode": "QPPL_STRUCTURE",
        "split": "train" if index < 36 else "validation",
        "question": question,
        "gold": "\n\n".join([*rubric, "Căn cứ — " + ", ".join(references) + "."]),
        "required_sources": references,
        "rubric": rubric,
        "as_of": _REFERENCE_DATE,
        "oracle": {"action": "answer", "numeric": []},
        "synthetic": True,
        "verification_status": "pending_two_tier",
    }


CASE_ROWS = tuple(_case(index, entry) for index, entry in enumerate(_NORMS))
