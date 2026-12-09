# Bài 8 · Từ model server đến sản phẩm

**30–45 phút.** Đọc một trace streaming và phân biệt độ trễ do truy xuất, model, mạng hay trạng thái hạ tầng.

## Ca thực tế và bài tự kiểm

- **Ca đạt ở bản sửa.** Edge desktop và mobile đều nhận lời giải thừa kế qua HTTP 200, khớp bốn phần 150 triệu, không phát sinh page error trong lần kiểm đó. [Kết quả trình duyệt](../phu-luc/kiem-dinh/ban-sua/candidate-browser.json)
- **Ca lỗi hoặc giới hạn.** Hồ sơ gốc cho thấy liveness, readiness và SSE có thể báo các trạng thái khác nhau. Bản sửa yêu cầu readiness trả 503 khi model không sẵn sàng. [Trace lỗi gốc](../phu-luc/kiem-dinh/bang-chung/cloud-offline.json) · [Kiểm bản sửa](../phu-luc/kiem-dinh/ket-qua-ban-sua.md)
- **Lab nhanh.** Đo riêng HTTP, outcome, marker [DONE] và thời gian đến câu hiển thị. Chạy lại một câu cần model trên bản thử nghiệm trỏ đến cổng loopback đóng.

## Dự đoán

Giao diện chờ 15 giây mới có chữ đầu tiên. Cần mốc thời gian nào để xác định công đoạn gây chậm? Viết đường đi của một request trước khi xem code.

## Xem mẫu và làm lab

Lần từ `POST /api/v1/chat` qua pipeline và model client đến sự kiện SSE. SSE là luồng sự kiện do máy chủ gửi để giao diện cập nhật dần. Xác định sự kiện chứa nguồn, sự kiện chứa phần trả lời và nơi ghi telemetry. Dùng fixture để xem luồng bình thường và đường lỗi khi LLM ngừng phục vụ.

```powershell
py -3.11 -m pytest VietLawAssist_Cloud_V2/tests/test_backend_v2.py -q -k 'sse_v2'
```

Đọc test trước khi chạy và ghi thứ tự sự kiện cùng điều kiện đưa ra fallback. Sau đó đọc [metadata của một lần chạy thật](../../../VietLawAssist_Cloud_V2/eval/runs/C2_v22_mini24/run_meta.json). Ghi rõ dữ liệu nào do fixture cung cấp và dữ liệu nào đã đo trên endpoint thật.

## Đổi một biến

Khi đã có endpoint thử nghiệm sẵn, giữ câu hỏi và cấu hình cố định rồi đo cold/warm hoặc mức đồng thời 1/4. Ghi thời gian đến token đầu tiên, thời gian hoàn tất p50/p95, lỗi, fallback và điều kiện đo. Nếu chưa có endpoint, vẽ cách đặt mốc đo trên trace đã đọc và ghi phần cần đo lại khi có môi trường. Với số mẫu nhỏ, lưu từng thời gian cùng thống kê tổng hợp.

Đối chiếu đường phục vụ GGUF bằng llama.cpp và đường Cloud V2. Ghi backend suy luận, định dạng model, cách kiểm readiness và cách phát hiện trích dẫn sai. Nếu có chi phí, tính theo mỗi câu hoàn thành và ghi thêm số câu lỗi.

**Tự kiểm.** Nếu phần sinh của model nhanh nhưng người dùng vẫn chờ lâu, cần kiểm công đoạn nào trước và mốc đo nào giúp xác nhận? [Gợi ý bài 8](../phu-luc/goi-y.md#bài-8)

**Đường model offline đã chạy.** HTTP readiness là 200 với `ready=true`, trong khi `cloud_llm.ready=false`. Chat phát sự kiện `LLM_UNREACHABLE` và một anchor di sản 0 đồng cho câu tóm tắt Điều 644. Đọc trace và chỉ ra endpoint kiểm sống, trạng thái model và nội dung fallback báo ba việc khác nhau thế nào. [Dấu vết SSE](../phu-luc/kiem-dinh/bang-chung/cloud-offline.json) · [Lượt giao diện có model](../phu-luc/kiem-dinh/bao-cao-ky-thuat.md)

Đọc sâu [API](../../../VietLawAssist_Cloud_V2/backend/app.py), [runbook Cloud](../../../VietLawAssist_Cloud_V2/deploy/RUNPOD_RUNBOOK.md) và [engine cục bộ](../../../engine/app/main.py). Sang [bài 9](09-capstone.md).
