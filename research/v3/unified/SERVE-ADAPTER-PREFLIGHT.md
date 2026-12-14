# Đọc lại phép đo D80 của ứng viên C3 hoặc C4

Chạy công cụ sau khi ma trận D80 đã chọn C3 hoặc C4 và giám khảo độc lập đã chấm cả ba định dạng phục vụ. Công cụ này đọc hồ sơ ở máy điều phối, không kết nối Modal hoặc mở T80/S32. Báo cáo ghi kết quả so sánh D80 và giữ `acceptance_evidence=false`. Quy trình `release_check` hiện còn cần nối phép đo adapter với staging và kiểm thử tải.

## Tệp cấu hình

Dùng đường dẫn tuyệt đối, JSON UTF-8 và SHA-256 chữ thường. Giữ mã băm từ từng bước phát sinh, tách khỏi cây tệp kết quả.

| Nhóm khóa | Nội dung |
| --- | --- |
| `matrix`, `matrix_sha256` | Thư mục ma trận đã chấm và mã băm matrix.json |
| `package`, `manifest_sha256` | Gói ứng dụng đã khóa và mã băm manifest.json |
| `base_inventory`, `adapter_receipt`, `worker_source` | Mỗi mục có `path`, `sha256`. Dùng cùng inventory gốc và biên nhận adapter của nhánh thắng. |
| `merged`, `awq` | Mỗi mục có `model` trỏ tới thư mục trọng số và `path`, `sha256` cho inventory tương ứng |
| `calibration_sha256`, `decoding_sha256` | Mã hiệu chuẩn đã khóa và mã cấu hình giải mã thực tế của cả ba định dạng |
| `collections` | Ba mục `detached`, `merged`, `awq` gồm `folder`, `sha256` của collection.json, `grades` và danh sách `worker_logs` có `path`, `sha256` lấy độc lập từ điều phối |
| `ablation_prompts` | `path`, `sha256` của JSON khóa trước khi đo, gồm `schema=vietlaw-adapter-ablation-prompts/1`, `arm`, `runtime_sha256` của adapter rời và danh sách `prompt_sha256` chứa tối đa 16 mã token prompt khác nhau |

## Yêu cầu với bộ thu Modal

1. Đăng ký theo runtime từ `serve_adapter_runtime.bind_variants`. Gọi `identity` bằng app ID xác thực từ Modal. Gọi `generate` và giữ biên nhận gốc mỗi lượt thật. Từng app thuộc `vietlawassist-research/vla-v3-staging`, đo tuần tự và xác nhận dừng bằng `stage_close`. Mỗi worker log pin riêng cho một app và một tiến trình. Giữ một app khác nếu cần chia lô.
2. Ghi worker log JSON có đúng năm khóa `identity`, `teardown`, `generations`, `relay`, `ablation`. `generations` lưu trực tiếp `receipt` từ RPC. `relay` ánh xạ RPC ID đến `request_sha256` của payload đã xác thực và `visible_text_sha256`. Lấy chữ từ chính trường `text` của RPC, chạy qua bộ lọc hiển thị của Portal, rồi strip và chuẩn hóa NFC trước khi băm UTF-8. Ghi biên nhận tháo và nạp lại trên chính worker đã xác thực. Kiểm thử SHA prompt, ba lượt gọi và kết quả trước khi dừng app.
3. Thu đủ 80 lượt trên Portal, gồm cả trường hợp hệ thống hỏi lại hoặc giới hạn kết luận. Dùng trường quan sát như `serve_collect.project` và giữ định danh adapter thật khi có lượt gọi. Mỗi `attempts[]` ghi thêm `prompt_tokens_sha256`, `output_tokens_sha256`, `request_sha256`, `visible_text_sha256`. Các hash token lấy từ biên nhận vLLM, hash request và chữ lấy từ kênh Portal sau khi xác minh RPC. Có thể xuất cả lỗi để chẩn đoán. Một lượt chấm đủ phải khớp từng lần thử có biên nhận hoàn tất. Giữ nguyên predicted_mode, model_eligible và answer_source trong quan sát Portal để đối chiếu với hồ sơ chấm.
4. Ghi `collection.json` kèm danh mục `files` ánh xạ tên tệp đến SHA-256. Bắt buộc observations.jsonl, draft.predictions.jsonl và final.predictions.jsonl. Thêm repair.predictions.jsonl khi có sửa. Các trường còn lại gồm `schema=vietlaw-adapter-serving-d80/1`, `arm`, `format`, `runtime_sha256`, `manifest_sha256`, `model_revision`, `dispatch_sha256`, `cohort_sha256`, `p18` với sáu mã từ P18, `cases=80`, `origin=modal_l4`, `simulation=false`, `acceptance_evidence=false` và `worker_logs` theo thứ tự mã tệp log đã giữ ở bước 2.
5. Chấm từng giai đoạn bằng đúng giám khảo và danh mục nguồn của ma trận D80. Thư mục grades của mỗi định dạng chứa thư mục con theo giai đoạn có xuất lời giải. Mỗi thư mục con dùng grades.jsonl và summary.json chuẩn của `judge --live`.

~~~
python -B -m research.v3.unified.adapter_serving_preflight D:/evidence/adapter-serving.json --sha256 <sha-da-khoa> --out D:/evidence/adapter-serving-d80-report.json
~~~

Khi so sánh đã đủ, mã thoát 0 cho biết hai phép so sánh AWQ qua ngưỡng, mã 1 cho biết ít nhất một phép không đạt. Mã 2 báo hồ sơ đầu vào thiếu hoặc sai. Cần lấy nhật ký từ kênh RPC và trạng thái app thật. SHA-256 bảo toàn các tệp đã thu, không xác thực nguồn gốc một tệp tự khai.
