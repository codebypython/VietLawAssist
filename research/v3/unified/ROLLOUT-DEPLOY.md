# Ghi nhận và đối soát hai đợt thử V3

Xác minh báo cáo [nghiệm thu](RELEASE-CHECK.md) sau khi Kiên duyệt chuyển public. Lưu mã băm độc lập của báo cáo kiểm, runtime và biên nhận duyệt. Chỉ dùng cấu hình và worker khớp với runtime đã được duyệt.

## Gắn bộ ghi nhận vào Portal

Từ hàm tạo ASGI của cấu hình đã duyệt, dùng PilotApproval.verify với ba mã băm vừa nêu. Tạo PilotState.from_modal bằng hai Volume riêng đã cấp, một cho lượt nhận và một cho kết quả. Mỗi Volume có một điểm gắn riêng, nằm ngoài Volume lịch sử. Dùng bí mật HMAC tối thiểu 32 byte từ kênh cấu hình riêng. Giữ cùng bí mật, runtime, biên nhận duyệt và cặp Volume cho cả hai đợt. Chỉ gắn một container ghi tại một thời điểm, kể cả khi triển khai lại. Chạy PilotState.initialize đúng một lần khi cả hai ổ còn trống, ở đợt 2 tài khoản. Nếu khởi tạo dở dang, kiểm bản sao ở hai ổ trước khi phục hồi. Hàm dựng từ chối snapshot bị thiếu khi khởi động.

Gọi build_pilot_portal với các đối số Portal đang dùng, kèm state và thời hạn quan sát theo cấu hình. Giá trị VIETLAW_V3_ACCOUNTS phải khớp chính xác nhóm 2 hoặc 10 tài khoản. Giữ vòng đời ASGI bật để khôi phục cả hai SQLite trước khi phục vụ. Giữ nguyên các tuỳ chọn Portal về học liệu, bảo mật tài khoản và lịch sử. Khi đóng gói, khóa mã băm module này cùng các phụ thuộc rollout_ingress, rollout_ledger, rollout_monitor, comparison, comparison_contract và judge_schema trong danh mục triển khai.

SQLite hoạt động trên đĩa tạm riêng trong container. Mỗi lần nhận và kết thúc lượt đều xác nhận snapshot với Volume trước khi truy vấn báo cáo. Khi ghi nhận gặp lỗi, xem các cảnh báo vận hành chỉ có mã sự cố. Xác minh riêng độ trễ và khả năng khôi phục khi container xác lập lại kết nối Volume.

## Đối soát cửa sổ đã đóng

Qua điểm nhận đã xác thực, sổ độc lập ghi mã HMAC tài khoản, mã HMAC yêu cầu và thời điểm nhận đầu tiên. Sổ kết quả lưu thêm thời hạn, trạng thái và các cờ telemetry được phép. Cùng UUID của cùng tài khoản tính một lần, kể cả qua ranh giới hai đợt.

Sau khi cửa sổ đóng và các yêu cầu đã đến hạn, lấy hai bản sao nhất quán trong lúc writer đã dừng. Đối chiếu nhật ký vận hành, các lần đổi container, lỗi ghi, và khoảng thời gian bộ ghi nhận thực sự có mặt trước khi lập biên nhận độ phủ. Các sự kiện xảy ra trước điểm xác thực và các khoảng mất cả hai sổ không thể suy ra từ snapshot. Chỉ đánh dấu complete khi nguồn vận hành độc lập xác nhận toàn cửa sổ.

Biên nhận độ phủ là JSON gồm schema bằng vietlaw-v3-pilot-coverage/1, runtime_sha256, approval_sha256, opens_at và observed_until ISO 8601 có múi giờ, cohort_size và complete. Ghi SHA-256 biên nhận ở nơi độc lập rồi truyền cặp đường dẫn và SHA-256 vào PilotState.build_wave. Nếu thiếu biên nhận, để coverage bằng None. Cổng chỉ xác nhận capture_complete khi biên nhận đúng cửa sổ, cả hai tập mã và thời gian bằng nhau, và mọi lượt trong sổ kết quả đã có kết quả hoặc hết hạn.

Đưa Wave vào Observation cùng mức sử dụng đã đối chiếu, biên nhận rà sự cố, và xác nhận của Kiên. Phép đo với dữ liệu giả mang scope synthetic. Đọc [hướng dẫn tổng hợp](ROLLOUT-MONITOR.md) để kiểm đủ 24 giờ, 50 yêu cầu, và độ tin cậy trước khi đổi nhóm.
