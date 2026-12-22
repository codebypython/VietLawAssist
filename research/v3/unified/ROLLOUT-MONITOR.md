# Theo dõi hai đợt VietLawAssist V3

Phép thử staging 5 × 10 trong `modal_stage.py` dùng tài khoản giả. Tệp theo dõi public dùng số liệu sau khi Kiên đã duyệt mã băm cấu hình qua các cổng nghiệm thu. Đợt hai mở rộng từ hai lên mười tài khoản sau khi kiểm đợt đầu.

## Ghi nhận tại hệ thống đã xác thực

- Đo từ lúc gửi yêu cầu học tập hợp lệ đến phản hồi cuối hoặc đến khi hết thời hạn. Ghi cả timeout, HTTP 429 và các lỗi khác. Với SSE, cần nhận phản hồi cuối và dấu `[DONE]` trước khi tính hoàn tất. Luồng có thông báo lỗi vẫn tính lỗi dù HTTP đã trả 200.
- Mỗi yêu cầu độc lập có một dòng, kể cả khi hết giờ hoặc bị giới hạn tốc độ. Gộp các lượt kết nối lại cùng yêu cầu rồi ghi nhận đúng một kết quả. Giữ thời gian ban đầu và trạng thái tại thời hạn đã định. Loại các lượt kiểm tra sức khỏe, dữ liệu giả, yêu cầu sai cấu trúc và tài khoản ngoài đợt. Không loại lỗi từ yêu cầu hợp lệ.
- Dùng HMAC-SHA256 cho định danh tài khoản và yêu cầu. Dùng cùng khóa riêng cho hai đợt, không đưa khóa vào hồ sơ. Dùng mã nội bộ ổn định của tài khoản để tạo `account_digest` và kết hợp mã tài khoản với UUID yêu cầu để tạo `request_id`.
- Dùng `project_trace(telemetry)` để giữ cờ mô hình, nguồn trả lời và trạng thái kết quả. Khi lỗi chưa có telemetry, truyền `null` để thể hiện rằng chưa quan sát được. Không suy ra mô hình đã chạy từ HTTP hay độ trễ. Không lưu câu hỏi, câu trả lời, cookie, định danh gốc, hồ sơ pháp lý hay IP.
- Đối chiếu tổng yêu cầu với sổ ghi nhận ở điểm nhận yêu cầu. Đặt `capture_complete` khi đã có toàn bộ kết quả đến hết cửa sổ quan sát. Đặt `incidents_reviewed` sau khi kiểm các sự cố pháp lý và dữ liệu. Ghi mã băm biên bản sự cố nếu đã xác minh.
- Nhập `wave_cost_usd` từ chi phí của website trong đợt, `budget_spent_usd` từ tổng chi phí website theo kỳ ngân sách, và `budget_cap_usd` từ hạn mức đã cấp cho website. Nếu chi phí vẫn đang cập nhật, dùng `cost: null`. Chi phí mỗi lời giải lấy chi phí đợt chia cho số lượt hoàn tất có lời giải pháp luật. Lượt chỉ trả nguồn, yêu cầu làm rõ, từ chối hoặc lời chào không vào mẫu số.

## Hồ sơ JSON và lệnh tổng hợp

Tệp đầu vào có `schema: "vietlaw-v3-pilot-observation/1"`, `scope` là `live` hoặc `synthetic`, `approval` gồm `actor: "kien"`, `runtime_sha256`, `approval_sha256` và mảng `waves`. Các trường đợt và yêu cầu nằm trong `Wave`, `RequestObservation` và `ModelTrace`. Các mốc thời gian dùng ISO 8601 có múi giờ. Cửa sổ tính từ `opens_at` tới trước `observed_until`. Giá USD dùng chuỗi thập phân, tối đa tám chữ số sau dấu chấm.

~~~powershell
python -B -m research.v3.unified.rollout_monitor $receipt --runtime-sha256 $runtimeSha --approval-sha256 $approvalSha --output $output
~~~

Lấy hai mã băm từ gói chạy đã xác minh và biên bản duyệt của Kiên. Giá trị khai báo trong hồ sơ cần khớp với hai nguồn độc lập. Giữ hồ sơ gốc trên máy vận hành. Báo cáo chỉ có số đếm, tỷ lệ, thời gian, chi phí, phạm vi và mã băm.

| Khuyến nghị | Căn cứ |
|---|---|
| `continue_observation` | Cần quan sát thêm để đạt 24 giờ và 50 lượt hợp lệ |
| `hold` | Thiếu đối soát yêu cầu, xác minh sự cố, số liệu chi phí hoặc có bài đủ điều kiện chưa thử gọi Qwen |
| `review_next_wave` | Đợt hai tài khoản đạt các kiểm tra của báo cáo |
| `review_completed_rollout` | Cả hai đợt đạt các kiểm tra của báo cáo |
| `rollback_recommended` | Có lỗi pháp lý nghiêm trọng đã xác nhận, mất hoặc lộ dữ liệu, vượt ngân sách hoặc độ tin cậy dưới 99% sau khi đã ghi đủ 50 lượt |
| `synthetic_only` | Hồ sơ diễn tập với tài khoản giả |

Công cụ tổng hợp ngoại tuyến. Quyết định mở đợt tiếp theo hoặc quay lui thuộc người vận hành theo kế hoạch. Khi quay lui, lưu và đối soát các bài đã xác nhận ghi trước khi đổi cấu hình. Mục tiêu phục hồi trong 60 phút.
