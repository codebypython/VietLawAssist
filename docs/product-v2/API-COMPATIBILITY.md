> Cập nhật ngày 13/12/2026. Xem [bản dùng thử và quyết định phát hành](PILOT-2026-12-13.md) để xem tình trạng web, số liệu thử tải và kịch bản sáu phút mới nhất. Phần dưới lưu mốc phát triển trước đó.

# Tương thích API

Bản nền `94383308ef3ac013dd3dbd4b6e34759b78b92e14` dùng hợp đồng 1.0.0. B hỗ trợ các phần mở rộng tùy chọn 1.1.0 từ `2dd6473`. Phiên bản dịch vụ trên /health độc lập với phiên bản hợp đồng. Tham chiếu [client](../../VietLawAssist_Cloud_V2/frontend/src/api/client.ts), [kiểu dữ liệu](../../VietLawAssist_Cloud_V2/frontend/src/api/types.ts) và [phiên](../../VietLawAssist_Cloud_V2/frontend/src/api/session.ts).

## Luồng giải đề

`POST /api/v1/chat` gửi JSON UTF-8. Ví dụ cho lần đầu trên 1.0.0

```json
{"session_id":null,"query":"So sánh quy phạm và quan hệ pháp luật.","messages":[],"archetype_mode":"AUTO","inheritance_case_action":"auto","model_type":"cloud-v2","stream":true}
```

| Dạng | Giá trị gửi |
|---|---|
| Đúng / Sai, So sánh | TRUE_FALSE, AUTO |
| Lý thuyết, Quan hệ pháp luật | GENERAL_THEORY, QHPL_STRUCTURE |
| Vi phạm, Quy phạm pháp luật | VPPL_ELEMENTS, QPPL_STRUCTURE |
| Chia thừa kế, Tuổi chịu TNHS | CIVIL_INHERIT, CRIMINAL_AGE |

Có thể chọn AUTO hoặc FREE_CHAT. So sánh đi qua AUTO vì v1 chưa có mode riêng. Giữ mã phiên do máy chủ chấp nhận. Gửi tối đa bốn cặp hỏi đáp hoàn tất trước đó, loại lượt lỗi và dự phòng. Chỉ có một yêu cầu chat đang chờ trên mỗi phiên. Dữ kiện thừa kế dùng auto, continue hoặc new. Nếu cờ ghép tắt, dùng auto và nhắc nhập lại đề đầy đủ.

Bộ đọc fetch xử lý chunk UTF-8, LF, CRLF và chú thích SSE. Nhận provenance và symbolic_anchor theo cả hai thứ tự. Một answer nguyên khối, telemetry, thông tin nguồn có mã phiên nhất quán và [DONE] mới đủ điều kiện kết thúc. Ưu tiên final_provenance. Phân biệt error, empty, truncated, clarification, abstain và fallback. Không ghép từng token hay công bố câu trả lời dang dở. Bỏ qua think. Từ chối sai MIME, JSON hỏng, loại sự kiện không hỗ trợ, answer hoặc telemetry trùng và mã phiên lệch. Cho phép thêm trường dữ liệu. Nếu A thêm loại sự kiện cần kiểm lại parser.

## Nguồn và chức năng phụ

| Đường dẫn tương đối | Dùng cho |
|---|---|
| GET /health, /health/ready, /api/v1/model/status | Cờ tính năng, trạng thái từng phụ thuộc kể cả 503, thông tin mô hình chỉ đọc |
| GET /api/v1/corpus/codes, /corpus/articles và /corpus/articles/{id} dưới /api/v1 | Duyệt luật, tìm và mở văn bản theo mã |
| POST /api/v1/search | Nguồn liên quan, phân biệt article với textbook |
| GET /api/v1/curriculum/chapters và /api/v1/curriculum/search | Chương, mục, tìm kiếm |
| POST /api/v1/verify/{inheritance,criminal-age,guardrail,preprocess} | Tách kết quả kiểm chứng khỏi lượt chat |
| POST /api/v1/feedback | Gửi rating ±1, đề, mã phiên, mã lượt cuối, mode và ghi chú nếu có |
| DELETE /api/v1/chat/session/{id} | Sau xác nhận, kiểm tra deleted và mã phiên trước khi gỡ bản cục bộ |

Chỉ gắn nhãn đối soát khi có mã trong verified_parts.source_ids. Khoản lấy từ trích dẫn đã xác nhận cho lời đáp, bỏ kết quả kiểm tra bản bị loại. Nếu chỉ có mã mà thiếu loại tài liệu, hiển thị mã dạng chữ. Tình trạng văn bản dựa vào verification_status, is_active và cảnh báo trong dữ liệu. Không tính lại số tiền hay suy ra trách nhiệm từ điều kiện tuổi.

## Gián đoạn và tương thích ngược

Chat chờ tối đa 180 giây, JSON thường 20 giây. Ngắt nhận chỉ đóng kết nối phía trình duyệt. Không tự gửi lại. Với 1.0 hoặc mất khóa, kiểm tra lịch sử và xác nhận trước khi gửi lại cùng đề. Có thể mở đề trong bài mới nếu hết phiên.

Khi /health công bố features.session_status và trình duyệt có Web Crypto trong ngữ cảnh an toàn, tạo khóa ngẫu nhiên 32 byte mã hex. session_id là sess_ ghép SHA-256 trên chuỗi hex đó. Chỉ dùng khóa trong RAM của tab cho header X-VietLaw-Session-Key ở GET /api/v1/chat/session/{id}/status cùng origin, không cache và không chuyển hướng. Tải lại sẽ mất khóa. Pending hoặc complete có mã lớn hơn mã lượt đã nhận sẽ chặn gửi lại trong phiên. Complete chỉ chứng tỏ máy chủ đã ghi lượt. Gateway của A từ `ce8f420` có quy tắc chuyển tiếp riêng cho GET này.

V1 không có API tải lại toàn bộ lịch sử. Trên máy dùng `vietlaw_cloud_v2_sessions_v3`, giữ khóa cũ để đọc khi chưa có v3. Mock dùng hậu tố `_mock`. Lịch sử và JSON xuất có thể chứa đề và mã phiên. Chỉ dùng dữ kiện đã ẩn danh khi trình chiếu. Xóa ở v3 không xóa bản sao cũ trước chuyển đổi.
