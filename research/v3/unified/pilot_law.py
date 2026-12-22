"""Authored V1 examples for legal norms and legal relations."""

from __future__ import annotations


_LEARNING = "F-LEARNING:section:"
_QPPL = "QPPL_STRUCTURE"
_QHPL = "QHPL_STRUCTURE"

# Keep the last four families of each mode for validation.
_NORMS = (
    (
        "nguyen-tac-phan-nhom",
        "Đề cho sẵn hai câu mô phỏng: “Hộ có ba người trở lên thuộc nhóm B.” “Nhóm B phải nộp danh sách người ở cùng.” Nếu đề hỏi quy tắc nộp danh sách, em dùng câu đầu ở phần nào của cấu trúc quy phạm pháp luật?",
        "Giả định gồm hộ có ít nhất ba người và vì vậy thuộc nhóm B. Điều kiện được xác định thông qua câu phân nhóm.",
        "Quy định buộc nhóm B nộp danh sách người ở cùng. Câu thứ nhất chỉ xác lập tiêu chí phân nhóm.",
        "Chế tài cho việc không nộp danh sách chưa xuất hiện trong hai câu.",
    ),
    (
        "thoi-diem-gioi-han",
        "Giả sử “Từ ngày 01/7 đến hết ngày 30/9, phương tiện từ 10 chỗ ngồi trở lên phải đi qua cổng phụ.” Hãy chỉ rõ các điều kiện của giả định trong quy phạm mô phỏng.",
        "Giả định đồng thời có thời gian từ 01/7 đến hết 30/9 và phương tiện từ 10 chỗ, bao gồm đúng 10 chỗ.",
        "Quy định buộc đối tượng thỏa hai điều kiện đi qua cổng phụ.",
        "Chế tài vắng mặt trong câu, nên chưa thể kết luận mức xử lý nếu phương tiện đi cổng khác.",
    ),
    (
        "nghia-vu-thay-the",
        "Quy tắc giả định ghi “Người đứng tên lô hàng phải giao bản gốc hoặc bản sao có xác nhận cho bộ phận lưu trữ.” Phân tích cấu trúc quy phạm. Hai bản là hai nghĩa vụ riêng hay phương án thực hiện?",
        "Giả định nói đến người đứng tên lô hàng thuộc diện phải cung cấp giấy tờ cho bộ phận lưu trữ.",
        "Quy định bắt buộc giao tài liệu, với hai phương án thay thế. Bản sao phải có xác nhận. Chữ “hoặc” cho phép chọn một trong hai.",
        "Đoạn trích chưa nêu chế tài.",
    ),
    (
        "bao-luu-quyen-phan-doi",
        "Ở khoản hư cấu này, nếu đơn vị muốn đổi vị trí đặt biển thì tổ dân cư có quyền phản đối bằng văn bản. Tách giả định, quy định và chế tài nếu có trong tình huống này.",
        "Giả định là khi đơn vị muốn đổi vị trí đặt biển và có tổ dân cư thuộc trường hợp áp dụng.",
        "Quy định trao quyền phản đối bằng văn bản cho tổ dân cư. Tổ có quyền lựa chọn việc thực hiện.",
        "Chế tài đối với hành vi cản trở quyền phản đối chưa có trong khoản trích.",
    ),
    (
        "hai-chu-the-ho-tro",
        "Trong đề mô phỏng, khi phiếu xác nhận chưa có chữ ký, người nộp có quyền đề nghị bộ phận tiếp nhận trả lại phiếu để ký bổ sung. Bộ phận tiếp nhận phải hướng dẫn người nộp cách bổ sung chữ ký. Trong cấu trúc quy phạm này, hãy ghép hai chủ thể với từng cách xử sự.",
        "Giả định chung là phiếu xác nhận chưa có chữ ký, trong bối cảnh nộp phiếu tại bộ phận tiếp nhận.",
        "Quy định trao cho người nộp quyền đề nghị nhận lại phiếu để ký bổ sung và buộc bộ phận tiếp nhận hướng dẫn cách bổ sung chữ ký.",
        "Chế tài chưa nêu. Hai cách xử sự có thể nằm trong cùng câu và gắn với hai chủ thể khác nhau.",
    ),
    (
        "hau-qua-thong-bao-truoc",
        "Điều khoản giả định “Khi phát hiện vết nứt trên thân cầu, tổ vận hành phải lập biên bản. Nếu che giấu phát hiện, tổ trưởng bị cảnh cáo.” Tách điều kiện để lập biên bản và điều kiện để cảnh cáo.",
        "Giả định của nghĩa vụ lập biên bản là tổ vận hành phát hiện vết nứt trên thân cầu.",
        "Quy định trực tiếp buộc tổ vận hành lập biên bản. Hành vi che giấu là điều kiện để áp dụng hậu quả xử lý đối với tổ trưởng.",
        "Chế tài được nêu rõ là cảnh cáo tổ trưởng khi có hành vi che giấu. Chưa có dữ kiện để gán cảnh cáo cho bất kỳ sơ suất nào.",
    ),
    (
        "cam-co-phan-dinh-vung",
        "Hãy phân tích ngắn câu giả định “Trong vùng đã có lệnh ưu tiên sơ tán, bỏ lại vật cản trên đường thoát là hành vi bị cấm.” Điều kiện lãnh thổ nằm ở đâu trong cấu trúc quy phạm?",
        "Giả định giới hạn ở vùng đã có lệnh ưu tiên sơ tán.",
        "Quy định cấm bỏ lại vật cản trên đường thoát trong vùng đó. Ranh giới vùng làm rõ nơi quy tắc có thể áp dụng.",
        "Chế tài chưa được ghi. Không thể suy ra cách xử lý đối với hành vi ngoài vùng chỉ từ câu này.",
    ),
    (
        "mieu-ta-nghia-vu-hien-tai",
        "Giả định một điều ghi “Từ lần gia hạn thứ hai, hồ sơ kèm bản kế hoạch hằng quý.” Điều này không viết từ “phải”, nhưng đề đã xác định yêu cầu bắt buộc. Hãy phân tích cấu trúc quy phạm pháp luật.",
        "Giả định là hồ sơ từ lần gia hạn thứ hai trở đi.",
        "Quy định là hồ sơ kèm bản kế hoạch hằng quý. Tính bắt buộc thể hiện qua bối cảnh đề cho, dù câu viết theo lối mô tả.",
        "Chế tài chưa xuất hiện. Đoạn trích cũng chưa xác định hậu quả của việc thiếu kế hoạch.",
    ),
    (
        "quyen-co-quan-thu-hoi",
        "Giả sử có câu “Cơ quan cấp thẻ được thu hồi thẻ khi xác nhận thẻ đã bị sửa trái phép.” Trong ba bộ phận của quy phạm, thu hồi là gì nếu phân tích từ góc độ người sử dụng thẻ?",
        "Giả định áp dụng biện pháp là cơ quan xác nhận thẻ bị sửa trái phép.",
        "Từ phía cơ quan, quy định trao quyền thu hồi. Đoạn trích chưa diễn đạt đầy đủ quy định xử sự ban đầu đối với người sử dụng thẻ.",
        "Từ phía người sử dụng vi phạm, thu hồi thẻ là chế tài hay hậu quả bất lợi theo đề. Cần nêu góc nhìn khi gọi tên bộ phận.",
    ),
    (
        "ly-do-va-yeu-cau",
        "Trong văn bản mô phỏng này, “Để giảm tiếng ồn, đơn vị tổ chức hội chợ trong nhà phải đóng cửa phụ sau 21 giờ.” Mục tiêu giảm tiếng ồn có phải điều kiện thuộc giả định của quy phạm không?",
        "Giả định là đơn vị tổ chức hội chợ trong nhà và thời điểm sau 21 giờ. Cụm giảm tiếng ồn nêu mục đích.",
        "Quy định là nghĩa vụ đóng cửa phụ sau 21 giờ. Đề không đòi đo mức ồn mới áp dụng nghĩa vụ.",
        "Chế tài chưa thể hiện trong đoạn.",
    ),
    (
        "cam-tru-va-quyen-lua",
        "Quy tắc hư cấu “Trước khi hội đồng tiếp nhận biên lai, người đứng tên không được rút bản gốc, nhưng có thể yêu cầu bản scan.” Hãy phân tích cấu trúc quy phạm và phân biệt hai cách xử sự.",
        "Giả định xác định người đứng tên ở giai đoạn trước khi hội đồng tiếp nhận biên lai.",
        "Quy định gồm việc cấm rút bản gốc và quyền yêu cầu bản scan. Nêu đúng tính cấm và tính cho phép.",
        "Chế tài cho hành vi rút bản gốc vào thời điểm này chưa được nêu.",
    ),
    (
        "hai-su-kien-co-the-chon",
        "Giả sử quy định viết “Khi con dấu bị hỏng hoặc đã có quyết định đổi tên, bộ phận văn thư phải lập sổ mới.” Hai sự kiện thuộc giả định hay quy định và có phải cùng xảy ra?",
        "Giả định thiết kế theo điều kiện lựa chọn. Hỏng con dấu hoặc có quyết định đổi tên đều đủ để kích hoạt.",
        "Quy định buộc bộ phận văn thư lập sổ mới khi ít nhất một sự kiện xảy ra.",
        "Chế tài chưa nêu. Không tự ghép các tình huống bằng điều kiện đồng thời.",
    ),
    (
        "nguon-ho-tro-doc-thuoc",
        "Đề cho sẵn đoạn hư cấu “Đơn vị hạ tầng có thể xin hỗ trợ nếu sự cố làm gián đoạn trên 24 giờ và ngân sách dự phòng đã hết.” Hãy tách các bộ phận của quy phạm và áp dụng cho tình huống sự cố kéo dài đúng 24 giờ, dự phòng đã hết.",
        "Giả định gồm cả gián đoạn trên 24 giờ và ngân sách dự phòng đã hết. Đúng 24 giờ chưa đạt điều kiện thứ nhất.",
        "Quy định cho phép xin hỗ trợ khi đủ cả hai điều kiện. Đoạn không cam kết chắc chắn được nhận hỗ trợ.",
        "Chế tài chưa xuất hiện. Không đủ điều kiện đề nghị theo quy tắc này là kết quả áp dụng giới hạn của quyền.",
    ),
    (
        "bien-phap-tich-cuc",
        "Trong bài mô phỏng, “Đơn vị nộp dữ liệu chuẩn vào cuối kỳ được cấp chứng nhận hoàn thành.” Có bạn gọi chứng nhận là chế tài vì nó xuất hiện sau hành vi. Em phân tích ra sao?",
        "Giả định là đơn vị đã nộp dữ liệu đúng chuẩn vào cuối kỳ.",
        "Quy định ghi nhận quyền được cấp chứng nhận hoàn thành khi đáp ứng điều kiện.",
        "Chứng nhận trong câu là hệ quả có lợi. Chế tài xử lý vi phạm chưa được nêu.",
    ),
    (
        "trinh-tu-vi-pham-lan-hai",
        "Giả sử người đã bị nhắc nhở một lần mà tiếp tục tự ý dùng thẻ dự phòng thì bị đình chỉ quyền mượn thẻ 10 ngày. Khi phân tích cấu trúc quy phạm, em cần xử lý lần nhắc nhở trước đó thế nào?",
        "Giả định áp dụng hậu quả gồm đã bị nhắc nhở một lần và sau đó tiếp tục tự ý dùng thẻ dự phòng.",
        "Quy định xử sự cấm tự ý dùng thẻ dự phòng được nhận diện gián tiếp từ hành vi kích hoạt xử lý.",
        "Chế tài ở lần tiếp tục vi phạm là đình chỉ quyền mượn thẻ 10 ngày. Lần nhắc nhở trước là dữ kiện cấu thành điều kiện áp dụng lần này.",
    ),
    (
        "dan-chieu-muc-xu-ly",
        "Đoạn hư cấu nói “Đơn vị làm sai mẫu phiếu phải chịu hậu quả quy định tại Bảng III.” Bài không chép Bảng III. Em đã biết được đến đâu về từng bộ phận của quy phạm, nhất là chế tài?",
        "Giả định của xử lý là đơn vị làm sai mẫu phiếu.",
        "Quy định tuân thủ mẫu phiếu hiện ra gián tiếp. Muốn biết chính xác mẫu phải đọc phần ban hành mẫu.",
        "Quy tắc chỉ dẫn chiếu chế tài đến Bảng III. Cần Bảng III để kết luận loại hoặc mức hậu quả.",
    ),
    (
        "bat-dau-het-thoi-han",
        "Một quy tắc mô phỏng viết “Sau khi ban chuyên môn duyệt, đơn vị được quảng bá nhãn trong 30 ngày.” Thời hạn 30 ngày thuộc bộ phận nào nếu đề phân tích quy phạm về quyền dùng nhãn?",
        "Giả định gồm việc ban chuyên môn đã duyệt. Quyền trong trường hợp này được gắn với mốc duyệt.",
        "Quy định cho phép quảng bá nhãn trong 30 ngày. Thời hạn giới hạn phạm vi thực hiện quyền, nên quảng bá ngoài hạn không được quy tắc này cho phép.",
        "Chế tài đối với quảng bá ngoài thời hạn chưa được đề cung cấp.",
    ),
    (
        "cap-do-nguong",
        "Bài hư cấu ghi “Công trình có dư chấn mức 1 phải đo lại nền. Nếu dư chấn mức 2 trở lên thì đình chỉ khai thác công trình.” Phân tích giả định và quy định ở hai mức. Dư chấn mức 1 đã đủ căn cứ đình chỉ chưa?",
        "Giả định được chia theo hai mức. Mức 1 và mức 2 trở lên dẫn đến cách xử lý hoặc yêu cầu khác nhau.",
        "Quy định bắt buộc đo lại nền ở mức 1. Ở mức 2 trở lên phải đình chỉ khai thác theo trạng thái rủi ro.",
        "Đoạn trích chưa gắn đình chỉ với vi phạm nào, nên chưa xác định chế tài do vi phạm. Mức 1 chưa thỏa điều kiện đình chỉ được nêu.",
    ),
    (
        "quy-dinh-bieu-mau-cham",
        "Trong trích đoạn giả định: “Nếu màn hình hiển thị ‘Đang chờ xác thực’, kho bạc được hoãn xác nhận. Dù vậy, kho bạc phải ghi rõ lý do hoãn.” Trong cấu trúc quy phạm, quyền và nghĩa vụ này thuộc phần nào?",
        "Giả định đầu là màn hình hiển thị ‘Đang chờ xác thực’. Giả định thứ hai là kho bạc đã quyết định hoãn.",
        "Quy định lần lượt trao quyền hoãn xác nhận và buộc ghi rõ lý do nếu sử dụng quyền đó.",
        "Chế tài cho việc hoãn sai điều kiện hoặc không ghi lý do chưa được trích.",
    ),
    (
        "so-quy-tac-vi-pham",
        "Trong điều hư cấu, “Người giữ phiếu vào kho phải ký sổ, còn người giao phiếu phải lưu bản sao. Người giao phiếu vi phạm bị khiển trách.” Khi phân tích cấu trúc quy phạm, xác định có mấy yêu cầu và chế tài đang gắn với ai.",
        "Có hai giả định tương ứng với tư cách người giữ phiếu vào kho và người giao phiếu.",
        "Quy định có hai nghĩa vụ. Người giữ phiếu phải ký sổ và người giao phiếu phải lưu bản sao.",
        "Chế tài khiển trách gắn với vi phạm của người giao phiếu. Đoạn chưa nêu chế tài cho việc người giữ phiếu không ký sổ.",
    ),
    (
        "nhiem-vu-va-pham-vi-quyen",
        "Trong điều cho sẵn “Người giám sát đợt khảo sát phải lập báo cáo, được yêu cầu bên đo giao sổ gốc nếu thấy số liệu mâu thuẫn.” Hãy chỉ rõ giả định và quy định. Điều kiện số liệu mâu thuẫn áp dụng đến đâu?",
        "Giả định chung xác định người giám sát đợt khảo sát. Có thêm điều kiện thấy số liệu mâu thuẫn gắn với quyền yêu cầu sổ.",
        "Quy định buộc người giám sát lập báo cáo và trao quyền yêu cầu bên đo giao sổ gốc khi phát hiện mâu thuẫn.",
        "Chế tài chưa nêu. Báo cáo vẫn là nghĩa vụ trong phạm vi giám sát khi chưa thấy số liệu mâu thuẫn.",
    ),
    (
        "thu-tuc-va-noi-dung",
        "Quy tắc hư cấu “Người đã đăng ký làm tình nguyện viên có thể đăng ký ca đêm bằng phiếu điện tử, sau khi có xác nhận đủ tuổi của điều phối viên.” Hãy tách giả định khỏi phương thức thực hiện quyền trong phần quy định.",
        "Giả định là người đã đăng ký làm tình nguyện viên và được điều phối viên xác nhận đủ tuổi.",
        "Quy định cho phép đăng ký ca đêm bằng phiếu điện tử. Phiếu điện tử mô tả phương thức thực hiện.",
        "Chế tài chưa xuất hiện. Trích đoạn chưa nêu cụ thể ngưỡng tuổi cần xác nhận.",
    ),
    (
        "cua-sau-su-kien",
        "Đề mô phỏng yêu cầu hiểu câu “Mỗi khi lập phiếu chuyển kho, đơn vị phải lưu nhật ký. Hết năm lưu trữ mới được đề nghị hủy nhật ký.” Cần phân tích một hay hai giả định của quy phạm?",
        "Giả định thứ nhất là đơn vị lập phiếu chuyển kho. Giả định thứ hai là đã hết năm lưu trữ nhật ký.",
        "Quy định thứ nhất buộc lưu nhật ký. Quy định thứ hai cho phép đề nghị hủy sau thời hạn, chưa cho phép tự hủy ngay.",
        "Không xuất hiện chế tài cho việc không lưu hoặc hủy khi chưa đủ điều kiện.",
    ),
    (
        "chon-dung-chu-the-che-tai",
        "Đề giả định: “Đơn vị có ca ngoài giờ phải bố trí một người trực. Khi đơn vị không bố trí, trưởng ca bị nhắc nhở theo trình tự riêng.” Tách giả định, quy định và chế tài. Người chịu hậu quả có phải chủ thể trực tiếp của nghĩa vụ?",
        "Giả định của nghĩa vụ là có đơn vị tổ chức ca ngoài giờ. Giả định của xử lý là đơn vị không bố trí người trực.",
        "Quy định buộc đơn vị bố trí một người trực.",
        "Chế tài nêu trong đề là nhắc nhở trưởng ca. Người chịu hậu quả và chủ thể trực tiếp có nghĩa vụ được mô tả khác nhau.",
    ),
)


_RELATIONS = (
    (
        "loi-di-ra-duong",
        "Một thửa đất của Sinh vốn đã bị vây bọc, không đủ lối ra đường công cộng. Chủ đất phía ngoài là Trọng. Hai bên chưa thỏa thuận đền bù. Giả sử việc vây bọc không do chia tách thửa. Hãy nêu chủ thể, khách thể và nội dung của quan hệ pháp luật về lối đi.",
        (254,), "2.3.1",
        "Chủ thể là Sinh, chủ bất động sản hưởng quyền, và Trọng, chủ bất động sản chịu hưởng quyền. Địa thế và các điều kiện tại khoản 1 Điều 254 BLDS 2015 là căn cứ đặt vấn đề về lối đi.",
        "Khách thể là lợi ích đi lại phục vụ khai thác thửa đất bị vây bọc.",
        "Sinh có quyền yêu cầu một lối đi hợp lý, thuận tiện và gây thiệt hại ít nhất xét theo địa điểm. Sinh có nghĩa vụ đền bù cho chủ bất động sản chịu hưởng quyền nếu không có thỏa thuận khác.",
    ),
    (
        "nghia-vu-lien-doi",
        "Phương và Hợp cùng ký cam kết liên đới trả tiền cho Duyên. Đến hạn, Phương đã thanh toán toàn bộ. Hãy tách hai quan hệ pháp luật và nêu quyền, nghĩa vụ trước và sau khi Phương trả.",
        (288,), "2.3.1.3",
        "Chủ thể của nghĩa vụ liên đới ban đầu là Duyên có quyền yêu cầu, còn Phương và Hợp cùng có nghĩa vụ.",
        "Khách thể là lợi ích được thanh toán khoản tiền. Trước khi thanh toán, Duyên được yêu cầu một trong hai người thực hiện toàn bộ nghĩa vụ.",
        "Sau khi đã thanh toán toàn bộ, Phương có quyền yêu cầu Hợp thực hiện phần nghĩa vụ liên đới của Hợp đối với mình theo khoản 2 Điều 288 BLDS 2015.",
    ),
    (
        "giao-nguoi-khac-lam-dich-vu",
        "Lệ thuê Sa chuyển một bản phỏng vấn thành văn bản và giao thẻ nhớ chứa toàn bộ bản ghi. Lệ không đồng ý cho bên khác tham gia. Sa định đưa thẻ cho bạn làm hộ. Phân tích chủ thể, khách thể, quyền và nghĩa vụ từ thỏa thuận.",
        (513, 517), "2.3.1",
        "Chủ thể là Lệ sử dụng dịch vụ và Sa cung ứng dịch vụ. Thỏa thuận xử lý bản ghi có trả tiền làm phát sinh quan hệ.",
        "Khách thể là lợi ích nhận bản chuyển lời đúng yêu cầu và lợi ích tiền công của Sa.",
        "Lệ có quyền yêu cầu công việc đúng thỏa thuận và có nghĩa vụ trả tiền. Sa phải thực hiện, bảo quản thẻ và trả lại khi hoàn thành. Sa không được giao việc cho người khác nếu Lệ không đồng ý.",
    ),
    (
        "chuyen-giao-yeu-cau",
        "Bình được nhận một khoản tiền hàng từ Khôi. Bình thỏa thuận chuyển quyền yêu cầu thanh toán cho Vy, đã thông báo bằng văn bản cho Khôi, và không có cấm chuyển giao. Hãy phân tích sự thay đổi của quan hệ pháp luật và quyền, nghĩa vụ của các bên.",
        (365,), "2.3.1.5",
        "Chủ thể trước chuyển giao là Bình có quyền và Khôi có nghĩa vụ. Thỏa thuận chuyển giao hợp lệ làm Vy trở thành bên có quyền.",
        "Khách thể vẫn là lợi ích được thanh toán tiền hàng. Khôi vẫn là người có nghĩa vụ trả.",
        "Vy có quyền yêu cầu Khôi thanh toán. Theo Điều 365 BLDS 2015, chuyển giao quyền yêu cầu này không cần Khôi đồng ý. Bình đã thực hiện việc thông báo bằng văn bản như đề bài.",
    ),
    (
        "doi-nguoi-thuc-hien",
        "Tân phải giao cho Linh một lô gạch phổ thông. Văn đồng ý nhận chuyển giao nghĩa vụ, Linh cũng đồng ý. Không có điều khoản cấm hay biện pháp bảo đảm. Phân tích chủ thể, khách thể và nội dung sau chuyển giao. Ai phải giao gạch?",
        (370,), "2.3.1.5",
        "Chủ thể ban đầu là Tân có nghĩa vụ và Linh có quyền. Việc Linh đồng ý cho chuyển nghĩa vụ không gắn với nhân thân làm quan hệ thay đổi.",
        "Khách thể vẫn là lợi ích nhận đúng lô gạch theo nghĩa vụ đã xác lập.",
        "Văn trở thành bên có nghĩa vụ giao gạch theo Điều 370 BLDS 2015. Linh có quyền yêu cầu Văn thực hiện nghĩa vụ được chuyển.",
    ),
    (
        "ket-qua-gia-cong",
        "Mai đưa vải cho Thục may bộ rèm theo mẫu và kích thước đã chốt. Hai bên thống nhất giá công và ngày giao. Phân tích chủ thể và khách thể của quan hệ pháp luật, cùng nghĩa vụ với số vải thừa.",
        (542, 544, 546), "2.3.1.4",
        "Chủ thể là Mai đặt gia công và Thục nhận gia công. Thỏa thuận may rèm theo mẫu có trả tiền công xác lập quan hệ.",
        "Khách thể là lợi ích từ bộ rèm đạt mẫu, kích thước đã chốt và khoản tiền công theo thỏa thuận.",
        "Mai có quyền nhận rèm đúng thỏa thuận và có nghĩa vụ cung cấp vải, trả tiền công. Thục có quyền nhận tiền công và phải bảo quản vải, giao rèm đúng thỏa thuận, hoàn trả vải còn lại sau khi hoàn thành.",
    ),
    (
        "tu-lam-viec-cuu-tai-san",
        "Điệp thấy nước mưa tràn vào kho của Tố khi Tố đi xa. Điệp không có nghĩa vụ trông kho, tự nguyện thuê máy bơm với giá hợp lý để bảo vệ hàng. Tố không biết sự việc. Phân tích chủ thể, khách thể và nội dung quan hệ pháp luật khi Điệp bàn giao.",
        (574, 575, 576), "2.3.1.5",
        "Chủ thể là Điệp thực hiện công việc không có ủy quyền và Tố là người có công việc được thực hiện. Hành vi tự nguyện vì lợi ích của Tố khi Tố không biết là căn cứ phát sinh quan hệ.",
        "Khách thể là lợi ích bảo vệ hàng và thanh toán chi phí hợp lý.",
        "Điệp có nghĩa vụ thực hiện công việc phù hợp khả năng, điều kiện của mình và có quyền yêu cầu hoàn phí hợp lý. Tố phải tiếp nhận khi bàn giao, thanh toán phí bơm hợp lý và trả thù lao nếu Điệp thực hiện chu đáo, có lợi cho Tố và không từ chối thù lao.",
    ),
    (
        "loi-hua-cong-khai",
        "Trúc đăng công khai sẽ thưởng cho người giúp phiên âm và bàn giao đủ một tập ghi âm đã nêu, một công việc hợp pháp. Nhi là người duy nhất hoàn thành đúng yêu cầu. Xác định chủ thể, khách thể và nội dung của quan hệ nhận thưởng.",
        (570, 572), "2.3.1",
        "Chủ thể là Trúc, người công khai hứa thưởng, và Nhi, người đã hoàn thành đúng yêu cầu.",
        "Khách thể là lợi ích từ tập phiên âm đối với Trúc và khoản thưởng đối với Nhi.",
        "Lời hứa công khai và việc hoàn thành công việc theo yêu cầu tạo quyền của Nhi đòi thưởng và nghĩa vụ của Trúc trả thưởng.",
    ),
    (
        "bieu-dien-va-giai-thuong",
        "Một nhà văn hóa công bố trước điều kiện, thang điểm và mức giải của cuộc thi kể chuyện. Ban tổ chức đã công bố Hà đoạt giải nhất, nhưng định trả thấp hơn mức công bố. Phân tích chủ thể, khách thể, quyền và nghĩa vụ đối với giải thưởng.",
        (573,), "2.3.1.3",
        "Chủ thể là nhà văn hóa tổ chức thi và Hà, người đã đoạt giải. Kết quả cuộc thi có ý nghĩa pháp lý với giải thưởng đã công bố.",
        "Khách thể là lợi ích được nhận giá trị giải nhất đúng mức công bố trước.",
        "Theo khoản 3 Điều 573 BLDS 2015, Hà có quyền yêu cầu trao phần thưởng đúng mức. Tương ứng là nghĩa vụ của nhà văn hóa trao giải theo mức đã công bố.",
    ),
    (
        "quyen-giu-dung-thoi-diem",
        "Sưởng đã sửa xong xe đạp đúng thỏa thuận và đang giữ xe hợp pháp. Chủ xe đến hạn mà không trả công. Phân tích chủ thể, khách thể, quyền và nghĩa vụ trong quan hệ cầm giữ qua mốc đến hạn và mốc thanh toán.",
        (346, 347, 349, 350), "2.3.1.5",
        "Chủ thể là sưởng sửa xe, bên đang nắm giữ hợp pháp tài sản trong hợp đồng song vụ, và chủ xe, bên có nghĩa vụ trả công.",
        "Khách thể là lợi ích bảo đảm việc thực hiện nghĩa vụ trả công qua việc giữ xe đạp.",
        "Quyền cầm giữ phát sinh khi đến hạn mà chủ xe chưa trả theo Điều 347 BLDS 2015. Sưởng có nghĩa vụ bảo quản xe. Sau khi nghĩa vụ được thực hiện xong, cầm giữ chấm dứt và sưởng phải trả xe.",
    ),
    (
        "bu-tru-cung-den-han",
        "Hường và Đạt đều phải trả cho nhau cùng một khoản tiền theo hai công việc đã hoàn tất. Cả hai khoản cùng đến hạn, không có tranh chấp hay trường hợp cấm bù trừ. Phân tích quan hệ pháp luật sau khi hai khoản đến hạn, gồm sự thay đổi quyền và nghĩa vụ.",
        (378, 379), "2.3.1.5",
        "Chủ thể là Hường và Đạt, mỗi người đều có quyền yêu cầu và có nghĩa vụ trả tiền đối với người kia ở từng quan hệ ban đầu.",
        "Khách thể là lợi ích thanh toán. Hai nghĩa vụ tiền tương đương nhau, cùng đến hạn và không rơi vào trường hợp bị cấm bù trừ.",
        "Điều 378 BLDS 2015 cho phép bù trừ, nên quyền đòi và nghĩa vụ trả tương ứng đều chấm dứt. Đề không có phần chênh lệch phải trả.",
    ),
    (
        "thong-bao-vao-ngay-nao",
        "Hợp đồng dịch vụ cho phép Tiên đơn phương chấm dứt trong trường hợp đã nêu và điều kiện này đã xảy ra. Tiên gửi thông báo thứ hai, bên dịch vụ nhận thứ tư. Một phần công việc đã được thực hiện đúng. Phân tích quan hệ pháp luật, gồm mốc chấm dứt và quyền, nghĩa vụ còn lại.",
        (428,), "2.3.1.5",
        "Chủ thể là Tiên và bên cung cấp dịch vụ. Việc một bên có quyền đơn phương chấm dứt và bên kia nhận thông báo làm thay đổi quan hệ.",
        "Khách thể là lợi ích nhận công việc và được thanh toán cho phần công việc đã thực hiện.",
        "Hợp đồng chấm dứt vào thứ tư khi bên dịch vụ nhận được thông báo. Các bên ngừng tiếp tục thực hiện nghĩa vụ, trừ các thỏa thuận còn tồn tại theo khoản 3 Điều 428 BLDS 2015. Bên đã làm một phần có quyền yêu cầu thanh toán phần đã thực hiện.",
    ),
    (
        "quan-he-voi-nguoi-huong-loi",
        "Hằng thỏa thuận và trả phí cho nhà sách gửi bộ từ điển tới Thi, người được hưởng theo hợp đồng. Hằng và nhà sách không có tranh chấp, nhưng nhà sách chưa gửi. Nêu chủ thể, khách thể và người có quyền yêu cầu giao.",
        (415,), "2.3.1.3",
        "Chủ thể giao kết hợp đồng là Hằng và nhà sách. Thi là người thứ ba được hưởng lợi theo hợp đồng.",
        "Khách thể là lợi ích Thi được nhận bộ từ điển như đã thỏa thuận.",
        "Thi có quyền trực tiếp yêu cầu nhà sách giao từ điển theo Điều 415 BLDS 2015. Hằng cũng có quyền yêu cầu nhà sách thực hiện nghĩa vụ vì lợi ích của Thi.",
    ),
    (
        "bao-quan-vat-cam-co",
        "Nhật đã giao chiếc đàn thuộc sở hữu của mình cho Oanh để bảo đảm một nghĩa vụ. Oanh làm hỏng đàn khi để ngoài trời. Nêu chủ thể, khách thể, quyền và nghĩa vụ trong quan hệ bảo đảm này.",
        (309, 313), "2.3.1",
        "Chủ thể là Nhật cầm cố và Oanh nhận cầm cố. Việc giao chiếc đàn để bảo đảm nghĩa vụ xác lập tình huống cầm cố.",
        "Khách thể là lợi ích bảo đảm thực hiện nghĩa vụ qua chiếc đàn. Chiếc đàn là tài sản cầm cố.",
        "Oanh có nghĩa vụ bảo quản tài sản cầm cố và bồi thường khi làm hỏng đàn. Nhật có quyền yêu cầu khoản bồi thường tương ứng.",
    ),
    (
        "kiem-tra-khong-can-tro",
        "Kha thế chấp máy in công nghiệp thuộc sở hữu của mình cho bên cho vay và vẫn giữ máy sử dụng. Bên cho vay yêu cầu được xem máy trong giờ làm việc. Phân tích chủ thể, khách thể và giới hạn quyền kiểm tra.",
        (317, 323), "2.3.1.3",
        "Chủ thể là Kha thế chấp và bên cho vay nhận thế chấp. Tài sản bảo đảm vẫn do Kha giữ theo dữ kiện đề bài.",
        "Khách thể là lợi ích bảo đảm thực hiện nghĩa vụ bằng máy in, đồng thời quyền khai thác máy được xem xét trong cách thực hiện biện pháp bảo đảm.",
        "Bên nhận thế chấp có quyền xem xét, kiểm tra trực tiếp. Khi kiểm tra, họ không được cản trở hoặc gây khó khăn cho việc sử dụng, khai thác tài sản theo khoản 1 Điều 323 BLDS 2015.",
    ),
    (
        "hanh-khach-va-cuoc-phi",
        "Hạnh mua chỗ trên xe trung chuyển do công ty Sông Mây tổ chức. Vé ghi điểm đón, giờ đi và điểm đến. Trước giờ đón đã phát sinh quan hệ pháp luật nào? Hãy nêu ba yếu tố cấu thành.",
        (522, 524, 526), "2.3.1",
        "Chủ thể là Hạnh với tư cách hành khách và công ty Sông Mây với tư cách bên vận chuyển. Việc thỏa thuận chỗ xe, lịch trình và giá vé làm phát sinh quan hệ vận chuyển hành khách.",
        "Khách thể là lợi ích được chuyên chở an toàn đến địa điểm thỏa thuận và lợi ích cước vận chuyển.",
        "Hạnh có quyền được chuyên chở đúng địa điểm, thời gian và bảo đảm an toàn. Công ty có quyền nhận đủ cước, tương ứng với nghĩa vụ trả cước của Hạnh. Hạnh còn phải có mặt tại điểm xuất phát đúng giờ.",
    ),
    (
        "gui-giu-khong-co-nguoi-nhan",
        "Cường thuê hãng giao hàng chuyển thùng vật tư tới xưởng, chỉ định An nhận. Xe đến đúng nơi, đúng giờ nhưng An vắng mặt. Hãng gửi thùng tại nơi nhận gửi giữ rồi báo ngay cho Cường. Phân tích quan hệ pháp luật này và xác định nghĩa vụ giao đã hoàn thành chưa.",
        (530, 538), "2.3.1.5",
        "Chủ thể hợp đồng vận chuyển là Cường và hãng giao hàng. An là người thứ ba được Cường chỉ định nhận vật tư.",
        "Khách thể là lợi ích vật tư được chuyển đến và bàn giao hoặc được xử lý đúng quy định khi người nhận vắng mặt.",
        "Theo khoản 3 Điều 538 BLDS 2015, việc gửi giữ và thông báo ngay cho Cường khi hàng đã đến đúng nơi, đúng giờ hoàn thành nghĩa vụ giao. Việc chỉ định An thực hiện quyền nhận tài sản chưa làm hãng phải giữ thùng vô thời hạn. Cường hoặc An có nghĩa vụ chịu chi phí gửi giữ hợp lý theo điều khoản đó.",
    ),
    (
        "bo-quen-da-biet-nguoi",
        "Hoàng thấy hộp dụng cụ của Mộc bị bỏ quên. Hoàng biết địa chỉ của Mộc, còn Mộc chưa liên hệ. Hãy xác định chủ thể, khách thể và nghĩa vụ từ sự kiện nhặt được hộp.",
        (230,), "2.3.1.5",
        "Chủ thể là Hoàng, người phát hiện vật bỏ quên, và Mộc, người đã bỏ quên hộp dụng cụ. Sự kiện phát hiện và biết địa chỉ làm phát sinh cách xử sự theo khoản 1 Điều 230 BLDS 2015.",
        "Khách thể là lợi ích của Mộc được biết về hoặc nhận lại hộp dụng cụ.",
        "Hoàng có nghĩa vụ thông báo hoặc trả lại vật cho Mộc. Mộc có quyền nhận lại vật của mình. Đề chưa tạo căn cứ chuyển quyền sở hữu cho Hoàng.",
    ),
    (
        "quyen-phan-chung",
        "Ngọc và Du cùng sở hữu theo phần một chiếc tủ thuộc loại động sản, phần của mỗi người đã xác định. Ngọc chỉ định bán phần quyền của mình. Du biết đề nghị của người ngoài. Phân tích chủ thể, khách thể, quyền và nghĩa vụ khi Ngọc muốn bán phần sở hữu.",
        (218,), "2.3.1.3",
        "Chủ thể là Ngọc và Du, hai đồng chủ sở hữu theo phần.",
        "Khách thể là lợi ích gắn với các phần quyền sở hữu xác định đối với chiếc tủ.",
        "Ngọc có quyền định đoạt phần quyền của mình nhưng có nghĩa vụ thông báo bằng văn bản về việc bán và điều kiện bán. Du có quyền ưu tiên mua với cùng điều kiện. Với động sản, thời hạn ưu tiên là một tháng kể từ khi Du nhận được thông báo theo khoản 3 Điều 218 BLDS 2015.",
    ),
    (
        "lai-cham-tra-tien-dich-vu",
        "Cơ sở làm vườn được giao cắt cành và báo đã hoàn tất, nhưng khách chưa trả tiền dịch vụ đến hạn đã thỏa thuận. Phân tích quan hệ pháp luật còn lại và căn cứ đòi lãi khi chậm trả.",
        (513, 519, 357), "2.3.1.3",
        "Chủ thể là cơ sở làm vườn và người sử dụng dịch vụ. Hợp đồng dịch vụ đã phát sinh và công việc đã hoàn thành.",
        "Khách thể đang xét là lợi ích được nhận khoản tiền dịch vụ đúng hạn.",
        "Cơ sở có quyền đòi tiền công theo thỏa thuận. Bên sử dụng có nghĩa vụ trả tiền dịch vụ và trả lãi tương ứng với số tiền cùng thời gian chậm trả theo Điều 357 BLDS 2015.",
    ),
    (
        "giao-viec-gay-thiet-hai",
        "Trong lúc giao hàng theo nhiệm vụ công ty giao, nhân viên làm vỡ cửa kính nhà ven đường của An. Công ty là pháp nhân, nhân viên có lỗi và không có căn cứ loại trừ trách nhiệm. Tách hai quan hệ pháp luật, nêu chủ thể và khách thể của bồi thường và hoàn trả.",
        (584, 589, 600), "2.3.1",
        "Chủ thể bên ngoài là người bị thiệt hại và công ty có trách nhiệm bồi thường theo Điều 600 BLDS 2015. Nhân viên có lỗi thuộc quan hệ hoàn trả riêng với công ty.",
        "Khách thể là lợi ích khôi phục thiệt hại thực tế đối với cửa kính nhà. Chi phí hợp lý liên quan có thể được xem xét theo Điều 589 BLDS 2015.",
        "Người bị thiệt hại có quyền yêu cầu công ty thực hiện nghĩa vụ bồi thường. Công ty có quyền yêu cầu nhân viên có lỗi hoàn trả một khoản tiền theo quy định.",
    ),
    (
        "tu-choi-ky-sau-dat-coc",
        "Dương giao cho Đan một khoản đặt cọc hợp lệ để bảo đảm giao kết hợp đồng. Đến hẹn, Đan từ chối ký. Hai bên không có thỏa thuận khác. Nêu chủ thể, khách thể, quyền và nghĩa vụ trong quan hệ phát sinh khi Đan từ chối.",
        (328,), "2.3.1.5",
        "Chủ thể là Dương đặt cọc và Đan nhận đặt cọc. Việc từ chối giao kết của Đan là sự kiện làm phát sinh cách xử lý khoản đặt cọc.",
        "Khách thể là lợi ích bảo đảm giao kết và sau đó là lợi ích tài chính từ việc hoàn lại tiền cọc cùng khoản tương đương.",
        "Theo khoản 2 Điều 328 BLDS 2015, Dương có quyền đòi lại tiền cọc và một khoản bằng giá trị tiền cọc. Đan có nghĩa vụ trả cả hai khoản khi không có thỏa thuận khác.",
    ),
    (
        "nguoi-thu-ba-thuc-hien-thay",
        "Vân có nghĩa vụ lắp cánh cửa theo hợp đồng. Chủ nhà đồng ý để Vân nhờ Khánh lắp thay. Hai bên không chuyển giao nghĩa vụ. Khánh không đến lắp. Phân tích chủ thể, khách thể và nội dung. Ai chịu trách nhiệm trước chủ nhà?",
        (283,), "2.3.1.3",
        "Chủ thể của quan hệ nghĩa vụ gốc vẫn là chủ nhà có quyền và Vân có nghĩa vụ. Khánh là người thứ ba được ủy quyền thực hiện thay.",
        "Khách thể là lợi ích từ việc cửa được lắp theo hợp đồng.",
        "Chủ nhà có quyền yêu cầu Vân thực hiện nghĩa vụ. Theo Điều 283 BLDS 2015, Vân vẫn phải chịu trách nhiệm với chủ nhà nếu Khánh không thực hiện hoặc thực hiện không đúng.",
    ),
    (
        "thi-cong-gay-thiet-hai",
        "Mảng vữa từ công trình của bà Tú rơi làm hư mái che nhà ông Mạnh. Bà Tú đang trực tiếp quản lý công trình. Nhà thầu là pháp nhân, có lỗi do thi công sai và lỗi đó làm mảng vữa rơi. Xác định chủ thể, khách thể và nghĩa vụ bồi thường.",
        (589, 605), "2.3.1",
        "Chủ thể gồm ông Mạnh là người bị thiệt hại, bà Tú là chủ sở hữu trực tiếp quản lý công trình và nhà thầu có lỗi thi công.",
        "Khách thể là lợi ích được khôi phục thiệt hại thực tế về mái che. Có thể tính chi phí khắc phục hợp lý theo Điều 589 BLDS 2015.",
        "Bà Tú có nghĩa vụ bồi thường thiệt hại do công trình gây ra. Nhà thầu có lỗi trong việc để công trình gây thiệt hại phải liên đới bồi thường theo Điều 605 BLDS 2015. Ông Mạnh có quyền yêu cầu bồi thường.",
    ),
)


def _case(mode: str, split: str, slug: str, question: str, sources: list[str], rubric: list[str]) -> dict:
    return {
        "id": f"v1-law-{slug}",
        "mode": mode,
        "split": split,
        "question": question,
        "gold": "\n".join(rubric + ["Căn cứ — " + ", ".join(sources) + "."]),
        "required_sources": sources,
        "rubric": rubric,
        "as_of": "2026-12-14",
        "oracle": {"action": "answer", "numeric": []},
        "synthetic": True,
        "verification_status": "pending_two_tier",
    }


def _split(index: int) -> str:
    return "train" if index < 20 else "validation"


CASE_ROWS = (
    *(
        _case(_QPPL, _split(index), slug, question, [_LEARNING + "2.2.1"], rubric)
        for index, (slug, question, *rubric) in enumerate(_NORMS)
    ),
    *(
        _case(_QHPL, _split(index), slug, question,
              [*(f"BLDS2015:{number}" for number in articles), _LEARNING + section], rubric)
        for index, (slug, question, articles, section, *rubric) in enumerate(_RELATIONS)
    ),
)
CASES = CASE_ROWS
