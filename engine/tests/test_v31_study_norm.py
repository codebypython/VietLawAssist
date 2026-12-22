"""Keep classroom conduct separate from consequences for violating a rule."""
import pytest

from VietLawAssist_Cloud_V2.backend.study_norm import norm_guidance, norm_issue


QUESTION = "Chỉ mình cách ôn cấu trúc quy phạm pháp luật bằng một ví dụ và bảng từ khóa."


@pytest.mark.parametrize("question", [
    QUESTION,
    "Lập bảng ôn QPPL, quan hệ pháp luật và vi phạm pháp luật, gạch dưới từ khóa nào?",
    "Làm sao phân biệt quy định và chế tài khi phân tích QPPL?",
    "Cho ví dụ phần giả định, quy định, chế tài và chỉ cách nhận diện.",
    "Dấu hiệu nhận biết chế tài trong quy phạm pháp luật?",
])
def test_study_guidance_distinguishes_conduct_and_consequence(question):
    text = norm_guidance(question)
    assert text and "hậu quả" in text and "dẫn chiếu" in text
    assert "không được" in text and "quy định" in text


@pytest.mark.parametrize("answer", [
    "Ví dụ mượn tài liệu, giả định là khi hết hạn, quy định là phải trả và chế tài là không được giữ quá hạn.",
    'Trong ví dụ giao thông, chế tài chính là “nghiêm cấm đi ngược chiều”.',
    "Không được hút thuốc trong kho là chế tài.",
    "Chế tài gồm cấm xả rác trong khuôn viên.",
    "Chế tài là người mua bị nghiêm cấm sử dụng hàng hóa chưa thanh toán.",
    "Chế tài (nếu có): không được dựng rào.",
    "Việc không được vào nơi nguy hiểm được coi là một chế tài.",
    "Quy định: phải dùng cửa chính. Chế tài: không được trèo rào.",
    "- **Chế tài:** Không được để xe ở lối thoát hiểm.",
    "### Chế tài\n\nKhông được giữ bản gốc sau thời hạn.",
    "- **Chế tài**\n\nKhông được dùng cửa phụ.",
    "| Bộ phận | Nội dung |\n| --- | --- |\n| Chế tài | Cấm dựng lều trên vỉa hè |",
    "| Giả định | Quy định | Chế tài |\n| --- | --- | --- |\n| Hết hạn | Phải trả | Không được giữ quá hạn |",
    "Chế tài là không được lấy hàng, nếu vi phạm thì bị phạt tiền.",
    "Không có chế tài ở câu đầu, nhưng ở ví dụ này chế tài là cấm giữ đồ.",
    "Không được hút thuốc là một chế tài, còn việc xử phạt được nêu ở đoạn sau.",
    "Chế tài là phải trả tài liệu đúng giờ.",
    "Chế tài: có quyền vào khu vực công cộng.",
    "Chế tài: người điều khiển không được đi ngược chiều.",
    "Bộ phận quy định là nghĩa vụ quay lại đúng giờ, còn chế tài là lệnh cấm đến muộn.",
])
def test_labelled_conduct_triggers_repair(answer):
    assert norm_issue(QUESTION, answer)


@pytest.mark.parametrize("answer", [
    "Quy định là không được giữ tài liệu quá hạn. Câu này chưa nêu chế tài.",
    "Không được giữ tài liệu quá hạn không phải là chế tài.",
    "Không được giữ tài liệu quá hạn có phải là chế tài? Đây là quy định.",
    "Chế tài là không được giữ tài liệu quá hạn à? Không, đây là quy định.",
    "Nói rằng “chế tài là không được giữ tài liệu quá hạn” là sai.",
    "Không thể nói chế tài là không được hút thuốc. Câu đó quy định cách xử sự.",
    "Ví dụ quy định là không được hút thuốc, chế tài là bị phạt tiền nếu vi phạm.",
    "Chế tài là tước quyền hành nghề sáu tháng nếu tái phạm.",
    "Chế tài: Khi tái phạm thì không được mượn tài liệu trong 30 ngày.",
    "Chế tài: Nếu vi phạm thì phải hoàn trả khoản đã nhận.",
    "Chế tài là cấm hành nghề trong 2 năm khi bị xử lý.",
    "Chế tài: cấm đảm nhiệm chức vụ kể từ khi có quyết định xử lý.",
    "Chế tài: người tái phạm không được đăng ký dự thi trong 2 năm kể từ ngày xử lý.",
    "Chế tài là không được tham gia kỳ thi trong 2 năm nếu gian lận.",
    "Chế tài là bị cấm đảm nhiệm chức vụ trong thời hạn do quyết định nêu.",
    "Chế tài là buộc hoặc phải bồi thường thiệt hại khi vi phạm.",
    "Chế tài: phải nộp phạt 500.000 đồng nếu vi phạm.",
    "Chế tài: không được nêu trực tiếp. Nội dung dẫn chiếu cần xem ở điều khác.",
    "Chế tài là xử lý theo điều khoản được dẫn chiếu.",
    "Giả định A bị cấm ra vào sau khi tái phạm, đó là chế tài của nội quy giả định.",
    "Nếu vi phạm, không được hành nghề trong 3 tháng, đây là chế tài.",
    "Chế tài là không được hưởng ưu đãi trong 12 tháng kể từ ngày có quyết định xử lý.",
    "| Giả định | Quy định | Chế tài |\n| --- | --- | --- |\n| Hết hạn | Không được giữ quá hạn | Chưa nêu |",
    "Chế tài: Nếu người mượn không được phép giữ sách quá hạn nhưng vẫn giữ, họ bị phạt tiền.",
    "Không phải mọi quy phạm đều có chế tài. Ví dụ cấm giữ sách quá hạn chỉ nêu cách xử sự.",
    "Chế tài có phải là 'không được hút thuốc' hay đó là quy định?",
])
def test_accepts_distinct_consequence_and_teaching_corrections(answer):
    assert norm_issue(QUESTION, answer) is None


@pytest.mark.parametrize("question", [
    "Cơ quan nào có thẩm quyền phạt tiền?",
    "Tóm tắt ví dụ hợp đồng đặt cọc và bồi thường.",
    "Phân biệt pháp luật với đạo đức bằng ví dụ.",
    "Tóm tắt pháp luật về giao thông.",
    "Cho ví dụ các hình thức thực hiện pháp luật.",
    "QPPL là gì?",
])
def test_does_not_claim_other_topics(question):
    assert norm_guidance(question) is None
    assert norm_issue(question, "Chế tài là cấm xả rác.") is None
