# Đối chiếu căn cứ thực sự được cấp cho mô hình trên D80

Lệnh chạy 80 ca phát triển tổng hợp qua endpoint ASGI trong gói staging đã kiểm SHA-256. Mỗi yêu cầu chọn chế độ AUTO và dùng ngày áp dụng đã khóa cho ca. Backend truy xuất hai kho, chạy bộ giải và đóng gói tin nhắn bằng mã phục vụ thật. Bộ sinh giả chèn một trích dẫn sai để đi qua bước hậu kiểm và sửa một lần. Python chặn DNS, kết nối ngoài loopback và gọi tiến trình con trong phép đo.

Bộ đo đọc trực tiếp các tin nhắn chuyển vào lần gọi mô hình. Nó kiểm số token Qwen trên toàn bộ mẫu chat, đối chiếu ID và số token của lần soạn với telemetry của backend, rồi kiểm lại tiền tố và phần bổ sung khi sửa. Nguồn phải nằm trong trường căn cứ truy xuất. Một ID xuất hiện trong lời nhắc, nháp lỗi, dữ kiện hay phần lịch sử không được tính. Khi kỳ vọng nêu khoản hoặc điểm, đoạn trích phải chứa mục được chỉ định. Báo cáo giữ ID và mã băm, số token, cờ bộ giải và số tin nhắn lịch sử được cấp. Nội dung câu hỏi, tin nhắn, đoạn trích và phần trả lời chỉ tồn tại trong tiến trình kiểm thử.

Phép đo dùng ba tệp D80 đã khóa. Qrels ràng buộc từng ID học liệu cũ với ID mục giáo trình tương ứng cho đúng ca. Báo cáo tách số lần khớp đúng ID và khớp nhờ các ràng buộc đã xác minh. Phần lấy từ luật dùng đúng mã điều và kiểm đoạn con khi có yêu cầu. Không thay đổi bảng nối hoặc kỳ vọng để tăng điểm của bản dựng.

## Lệnh chạy cục bộ

Từ worktree, dùng Python 3.11 với môi trường backend, các thư viện đã khóa trong môi trường tokenizer CPU và phụ thuộc soạn đáp án E07. Dùng tiến trình mới để tải đúng webroot và tokenizer từng gói.

~~~powershell
$coord = "$HOME/.codex/vietlaw-v3"
$out = "$coord/unified"
$api = "$coord/04-execution/envs/backend/Scripts/python.exe"
$env:PYTHONPATH = "$coord/03-knowledge/envs/tokenizer-cpu/Lib/site-packages;$coord/04-execution/artifacts/E07/001/venv/Lib/site-packages;$PWD"
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
& $api -B -m research.v3.unified.dev_prompt_audit `
  --package "$out/stage-v3-final-005" `
  --dispatch "$out/dev/d80.jsonl" `
  --scoring "$out/regrade-legal-final-003/d80_scoring_errata_3.jsonl" `
  --qrels "$out/dev/d80_corpus_qrels.jsonl" `
  --output "$out/ops-007/rag/d80-full-prompt-next.json"
~~~

Mặc định dùng SHA-256 manifest của 005. Khi đo bản dựng khác, truyền thêm tham số --manifest-sha256 với SHA-256 của manifest staging đã xác minh. Luôn dùng tên đầu ra mới. Chạy riêng cho hai bản dựng để tránh giữ lại module hay cấu hình đã nạp.

## Cách đọc báo cáo

| Mẫu số | Các yêu cầu được tính |
|---|---|
| all | 80 ca, kể cả 10 ca mà hệ thống chủ động xử lý ngoài mô hình |
| eligible | Các ca backend xác định đủ điều kiện gọi mô hình |
| expected_answer | Các ca oracle D80 kỳ vọng một lời giải |
| called_repair | Các ca thực sự gọi mô hình lần hai |
| initial_direct và repair_direct | Chỉ khớp ID nguồn trực tiếp trên cùng mẫu số |

Bản 005 nhận diện đúng chế độ AUTO ở 80/80 ca. Cả 70 ca đủ điều kiện đều gọi bộ sinh giả ở hai bước. Trong mỗi bước, có 171/171 nguồn kỳ vọng sau khi áp dụng bảng nối, gồm 129 nguồn luật khớp trực tiếp và 42 lượt nhắc đến học liệu qua ID cũ đã được ràng buộc. Trên đủ 80 ca là 171/191. Bốn nhóm kết quả có cùng cách đếm ở lần soạn và sửa vì backend giữ nguyên phần căn cứ khi thêm yêu cầu sửa. Prompt dài nhất ở hai bước lần lượt có 4.442 và 4.858 token, với 2.048 token dành cho đầu ra.

Kết quả nằm tại ops-007/rag/d80-full-prompt-002.json và có SHA-256 076e95f84ea71a50bdcac2b9e03ff3883e640656ecdfbf5ae6d11c5e3b033376c. Bản 001 chỉ tính khớp ID trực tiếp trước khi bổ sung đối chiếu qrels. D80 trong phép đo này dùng một lượt hỏi cho mỗi phiên, không có lịch sử dài. Kết quả xác nhận việc cấp đoạn trích và ngưỡng token ở backend cho các ca đã đo. Chất lượng giải đề, mức đầy đủ của nội dung trích, hiệu năng Qwen và nghiệm thu bằng T80/S32 cần phép đo riêng.
