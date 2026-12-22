# Đo chất lượng Cloud V2

## Luồng người dùng

Khởi động backend và model, đặt một DB phiên thử riêng và dùng thư mục output mới. Chạy từ gốc repo.

```powershell
py -3.11 -m VietLawAssist_Cloud_V2.eval.benchmark_chat_quality --base-url http://127.0.0.1:8012 --mini-gate --output-dir ./quality-mini24
```

Runner gửi mỗi ca qua `POST /api/v1/chat` với `archetype_mode=AUTO`, đọc đáp án cuối từ SSE và so trạng thái phân phối với kỳ vọng. Bỏ `--mini-gate` để chạy toàn bộ holdout. Bản holdout khác cần đi kèm `--sha-file` đúng phiên bản. Tệp nguồn holdout không bị sửa. Runner ghi một dòng cho mỗi ca vào `outputs.jsonl` và mẫu số tổng hợp vào `run_meta.json`. Mã thoát 1 cho biết có ca chưa đạt trạng thái đầu ra kỳ vọng. Mã 0 chỉ xác nhận điều kiện phân phối và còn cần chấm nội dung.

Runner loại riêng lỗi mạng, thiếu `[DONE]`, câu trống, bị cắt token, fallback và yêu cầu làm rõ ngoài kỳ vọng. Những ca này vẫn góp vào mẫu số. “Đã trả lời” xác nhận có câu hoàn chỉnh và chưa nói gì về tính đúng của kết luận pháp lý. Export/import barem dùng các ca chấm được và thêm điểm 0 cho ca không có đầu ra phù hợp.

Chỉ dùng câu hỏi tổng hợp hoặc dữ liệu đã được duyệt để đưa vào công cụ đánh giá. Output giữ câu hỏi và câu trả lời hiển thị để người chấm đối chiếu. Runner không sao chép session ID, mẩu suy luận thô hoặc DB phiên vào hồ sơ chấm.

Mỗi dòng có thể có `citation_failures` với mã luật, số điều, số khoản và lý do kiểm thất bại. `MISSING_IN_CORPUS` là không tìm thấy điều hoặc khoản trong văn bản đang hoạt động. `OUTSIDE_CONTEXT` là kho có căn cứ nhưng lượt sinh không nhận căn cứ đó. `AMBIGUOUS_REFERENCE` là còn nhiều văn bản phù hợp và `UNRESOLVED_LAW` là không xác định được phạm vi luật để đối chiếu. Trường này không chứa nguyên văn trích dẫn từ bản nháp. Các lý do giúp chọn tầng cần kiểm tiếp. Muốn chấm nhận định pháp lý vẫn phải đọc nội dung căn cứ và lời giải.

## Đối chứng model và solver

- Dùng `eval.run_ablation` để so prompt/model trên cùng bộ câu. Luồng này dùng mode của nhãn và có thể bỏ qua lỗi định tuyến AUTO.
- `run_spec.json` ghim phạm vi, model, corpus, holdout, giới hạn sinh, phiên bản mã và digest adapter khi được cung cấp. Với chạy thật, truyền `--model-sha256` ngay từ lần đầu để có thể `--resume --output-dir <thư-mục-cũ>`. Chỉ dùng resume khi artifact của model và cấu hình ban đầu còn nguyên. Dòng lỗi đã ghi là một phép đo thất bại. Muốn đo lại, mở lượt mới.
- Dùng `eval.benchmark_slot_json_mode` để so kết quả nghiệp vụ từ JSON theo từng người. Comparator đối chiếu tên chuẩn hóa, quan hệ, phân số và số tiền với kết quả từ slot tham chiếu. Lượt `--dry-run` chỉ kiểm comparator và solver trên slot tham chiếu. Kết quả mới dùng bộ so v2 nên cần ghi phiên bản comparator khi đặt cạnh kết quả lịch sử.
