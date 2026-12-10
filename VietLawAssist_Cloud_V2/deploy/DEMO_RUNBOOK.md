# Triển khai demo VietLawAssist Cloud V2

Chạy Compose trên một máy Linux đã được phê duyệt. Caddy chấm dứt TLS và chuyển lưu lượng đến FastAPI trong mạng Compose. Cổng mặc định chỉ bind loopback. Dịch vụ dùng FTS, một worker và model đã cấu hình ở upstream. [Kết quả thử Windows và các giới hạn](evidence_20261211/README.md)

| Thành phần | Cấu hình và quyền |
|---|---|
| Caddy | Khách được mời dùng Basic Auth qua HTTPS. Proxy chuyển tiếp danh sách route học tập và từ chối route ngoài danh sách. Yêu cầu ghi phải gửi Origin đúng site. |
| FastAPI | Cổng 8012 chỉ hoạt động trong mạng Compose. Người vận hành kiểm tra từ máy chủ bằng quyền Docker được cấp. API chạy UID/GID 10001 với filesystem chỉ đọc và tắt access log. |
| Model | Chỉ chọn endpoint được phép, đã nạp đúng model ID. URL dùng HTTPS cho máy từ xa hoặc mạng riêng được kiểm soát. Tệp credential được mount chỉ đọc và chỉ inject vào tiến trình API. |
| Corpus | Mount riêng bản SQLite đã chốt ở chế độ chỉ đọc. Lưu hash tệp, hash logic trả về từ health-ready và bản thay thế để rollback. |
| Phiên | Mặc định dùng tmpfs riêng 64 MiB. Tùy chọn riêng tư dùng một named volume mới theo tên Compose project. Cả hai bắt đầu với dữ liệu demo tổng hợp. |

## Chuẩn bị và khởi động

1. Kiểm Docker Engine và Compose v2.24.4 trở lên, dung lượng trống, cổng 80/443 và quyền dùng DNS/VM. Giữ bind loopback khi thử tại máy chủ. Để mời người thử bên ngoài, dùng tên DNS dành riêng cho demo, cấu hình DNS và firewall rồi đổi bind sang IP của giao diện đã được phép. Xác minh 8012 và cổng model không thể truy cập trực tiếp từ mạng ngoài.
2. Trỏ đến một bản SQLite đã checkpoint, chứa corpus được phép công bố. Đặt tệp credential upstream ngoài repo, có quyền đọc giới hạn cho UID 10001. Trên Linux dùng mode 0400 với chủ sở hữu 10001, quyền ghi chỉ dành cho người vận hành. Tệp chứa duy nhất credential của upstream và dùng LF nếu có dòng kết thúc. Tạo hash bcrypt bằng lệnh tương tác dưới đây và lưu ngoài repo dưới dạng một dòng chứa tên người dùng, một khoảng trắng và hash. Cấp quyền đọc tệp hash cho Caddy, chỉ người vận hành có quyền ghi.

   ~~~sh
   docker run --rm -it --network none --entrypoint caddy caddy:2.10.2-alpine hash-password
   ~~~

3. Đặt các thông số dưới đây trong tệp do người vận hành quản lý. Đặt tên model đúng theo phản hồi /v1/models. Ví dụ minh họa dùng miền .invalid để tránh trỏ nhầm tới một đích đang hoạt động.

   ~~~dotenv
   VIETLAW_DEMO_HOST=demo.example.invalid
   VIETLAW_DEMO_BIND_IP=127.0.0.1
   VIETLAW_DEMO_MODEL_URL=https://model.example.invalid/v1
   VIETLAW_DEMO_MODEL=Qwen/Qwen2.5-7B-Instruct-AWQ
   VIETLAW_DEMO_CORPUS_FILE=/srv/vietlaw-demo/releases/approved/vietlaw_v2.db
   VIETLAW_DEMO_MODEL_KEY_FILE=/srv/vietlaw-demo/secrets/model-key
   VIETLAW_DEMO_AUTH_FILE=/srv/vietlaw-demo/secrets/demo-users
   ~~~

   Để kiểm cục bộ bằng CA riêng, dùng VIETLAW_DEMO_HOST=localhost thay cho miền. Caddy giữ CA trong volume riêng. Trích root.crt của CA này cho client kiểm TLS bằng --cacert. Để mở demo với DNS đã cấp, Caddy tự xin chứng thư qua ACME khi 80/443 đến được máy và DNS trỏ đúng. Giữ volume Caddy qua các lần nâng cấp.

4. Chạy từ gốc repo sau khi pin HEAD và snapshot corpus. Cú pháp Bash dưới đây dùng tệp thông số ngoài repo.

   ~~~sh
   compose=(docker compose --env-file /srv/vietlaw-demo/demo.env \
     -p vietlaw-private-demo \
     -f VietLawAssist_Cloud_V2/deploy/compose.demo.yaml)
   "${compose[@]}" config --quiet
   "${compose[@]}" build api
   "${compose[@]}" up -d --wait
   "${compose[@]}" ps
   ~~~

   Giữ hai lớp lưu trữ tách biệt. Giao diện lưu lịch sử trong browser localStorage theo origin. Dùng hồ sơ trình duyệt demo mới khi chiếu hoặc ghi hình. DB phiên phía server mặc định mất khi container API dừng hoặc restart. Với một nhóm demo đã định danh và có yêu cầu giữ dữ liệu tổng hợp sau restart, thêm tệp -f VietLawAssist_Cloud_V2/deploy/compose.demo.persistent.yaml sau cấu hình cơ sở và dùng project riêng chưa có volume sessions. Compose tạo volume từ thư mục thuộc UID 10001. Quyền truy cập demo cấp theo nhóm được mời. App dùng ID phiên phía client, vì vậy dùng một stack riêng cho mỗi nhóm hoặc buổi có yêu cầu cách ly, với hồ sơ và dữ liệu giả lập riêng.

## Nghiệm thu tại đích

- Kiểm HTTP chuyển sang HTTPS, chứng thư hợp lệ với hostname và một yêu cầu HTTPS chưa đăng nhập trả 401. Kiểm sau đăng nhập rằng wake, stop, switch, telemetry và docs đều trả 404. Màn hình quản trị bên trong bundle hiện có thể còn hiển thị đường dẫn hoặc nút, quyền thao tác được kiểm ở proxy.
- Chạy health-live và health-ready từ máy chủ hoặc qua HTTPS đã xác thực. Kiểm WAL, hash corpus và model ID. Mở Điều 644 từ chính API corpus. Mở giao diện từ laptop và điện thoại dùng mạng ngoài. Gửi một đề thử, quan sát SSE trả provenance trước khi có câu trả lời, thấy [DONE], mở căn cứ và tải lại tab. Thử gửi cùng origin và xác nhận yêu cầu ghi từ origin khác bị từ chối.
- Xác minh model thật bằng một câu có answer_source=llm và thu TTFT, tổng thời gian, model ID, SHA, thiết bị và loại mạng. Diễn tập gián đoạn trên upstream thử hoặc trong cửa sổ đã được phép. Khi upstream mất, liveness cần 200, readiness 503, chat phát sự kiện lỗi và tra cứu corpus vẫn hoạt động.
- Khi cần số liệu phần cứng ở máy đích, lưu lscpu, free -h, df -h, docker stats và đầu ra nvidia-smi ở máy inference do người vận hành có quyền, ở trạng thái rỗi và lúc sinh. Ghi rõ vị trí từng máy, loại mạng và số lượt mẫu.

## Dừng và quay lui

Ghi digest image, hash dữ liệu và cấu hình đang chạy trước khi thay phiên bản. Khi rollback, chuyển cả image và corpus về bản đã kiểm, chạy lại Compose với cùng project và cấu hình phiên đã chọn. Với named volume, sao lưu DB bằng SQLite Backup API trước thay đổi schema và kiểm restore trên một volume mới. Lệnh Compose down mặc định giữ volume. Xác minh chứng thư, liveness, readiness, truy vấn Điều 644 và một lượt SSE trước khi mở lại cho nhóm thử.
