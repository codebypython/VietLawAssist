# Xác minh trọng số của adapter trên worker phục vụ

Worker này dùng cho thử nghiệm phục vụ tại Modal L4 trong workspace nghiên cứu, môi trường `vla-v3-staging`. Công cụ điều phối lấy cấu hình từ kết quả D80, kiểm ngân sách và khóa một runtime cho mỗi định dạng. Mỗi runtime dùng tiến trình vLLM riêng, một GPU, không có container chờ thường trực. Worker khóa seed 3407 và trả lời sau khi đã xác minh đầu ra hoàn chỉnh. Các phép đo thời gian ở worker này dành cho thử nghiệm trọng số. Phép thử đồng thời của web cần chạy bằng runtime phục vụ sau khi khóa lựa chọn.

## Khóa định dạng

1. Gọi `serve_adapter_runtime.bind_variants` với biên nhận adapter đã chọn, inventory mô hình nền, bản gộp, bản AWQ, SHA hiệu chuẩn và SHA của gói web. Dùng `dev_worker.file_pin(serve_adapter_worker.SOURCE)` và `serve_adapter_worker.decoding_sha256()` làm hai mã khóa tương ứng.
2. Đưa các trọng số và inventory đã xác minh lên Volume riêng của staging. Giữ inventory mỗi định dạng ở ngoài thư mục chứa trọng số. `register` nhận đường dẫn tương đối với Volume và ID Volume đã xác thực. Dùng handle tạo bằng `modal.Volume.from_name(..., environment_name="vla-v3-staging", create_if_missing=False)` và đã hydrate. Volume được gắn chỉ đọc. Truyền `adapter_dir` cho duy nhất định dạng `detached`.
3. Điều phối xác minh workspace, hạn mức, thời hạn và danh tính app. Sau khi vào phạm vi `app.run(detach=False)`, lấy `app.app_id` từ Modal rồi gọi `worker.identity.remote(app.app_id)`. Dùng `serve_adapter_worker.verify_identity` với đúng `Variant` và ID app đã lấy. Truyền ID task quan sát độc lập nếu có. RPC chỉ dùng nội bộ.
4. Gọi `worker.generate.remote(app_id, request_id, payload)` với UUID của yêu cầu và payload của Portal. Dùng `verify_reply` để kiểm `request_sha256` của payload chính tắc, SHA runtime và biên nhận worker trước khi đưa văn bản vào Portal. `PortalRelay` chuyển lời đáp đã xác minh thành giao diện generator của Portal và có thể chuyển toàn bộ phản hồi đã xác minh qua `on_verified`.
5. Đối với định dạng `detached`, dùng `worker.ablate_prompt.remote(app_id, payload)` trên các prompt đối chứng đã khóa. Một RPC chạy ba lượt với cùng prompt và seed, theo thứ tự có LoRA, bỏ LoRA khỏi yêu cầu, rồi gắn LoRA trở lại. Xác minh nhóm biên nhận bằng `serve_adapter_runtime.verify_ablation`. Mã `prompt_sha256` và `output_tokens_sha256` được tính trên ID token thực tế. Ba lượt phải cùng app, task và tiến trình.
6. Sau mỗi lượt đo, điều phối xác nhận dừng app và số tác vụ bằng không bằng `stage_close`. Giữ các biên nhận, kết quả D80 riêng cho từng định dạng và báo cáo chấm độc lập. Chưa có chứng cứ Modal thật của worker này. Cổng phát hành hiện có tiếp tục yêu cầu quy trình gắn kết đánh giá, kiểm thử tải và triển khai riêng.

## Tệp tích hợp

- `research/v3/unified/serve_adapter_worker.py` chứa worker, xác minh RPC và cầu nối Portal.
- `engine/tests/test_v3_serve_adapter_worker.py` kiểm thử bằng vLLM và Modal mô phỏng.
- Worker đóng gói các mô-đun xác minh hiện có trực tiếp từ worktree khi đăng ký.
