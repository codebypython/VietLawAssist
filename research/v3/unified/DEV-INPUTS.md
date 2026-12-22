# Chuẩn bị ngữ cảnh D80

Ba nhánh dùng cùng câu hỏi, ngày áp dụng, prompt hệ thống và ngân sách sinh 2.048 token.

| Nhánh | Ngữ cảnh |
| --- | --- |
| C0 | Trống |
| C1 | Nguồn được tìm bằng `UnifiedRetriever` với chế độ suy ra từ nội dung câu hỏi. Dùng cấu hình truy xuất từ khóa của gói 004. |
| Oracle | Nguyên văn các nguồn được chỉ định trong bản chấm khóa. Các điều luật lấy theo phiên bản có hiệu lực tại ngày áp dụng. Nguồn học liệu lấy theo mã trong danh mục. |

Cả ba dùng bộ đếm token của mẫu hội thoại Qwen đã khóa. Mỗi ca giữ tối đa 5 nguồn và 3.072 token ngữ cảnh trong cửa sổ 8.192 token. C0 và C1 dùng đúng câu hỏi nguyên văn của bản gốc. Oracle chỉ dùng mã nguồn từ bản chấm. Mã ca và họ dùng để đối chiếu ngoài prompt.

```powershell
& $api -B -m research.v3.unified.dev_inputs `
  --package "$out/stage-v3-final-004" --manifest-sha256 $pin `
  --dispatch "$out/dev/d80.jsonl" `
  --scoring "$out/regrade-legal-final-003/d80_scoring_errata_3.jsonl" `
  --output "$out/matrix-prep-005/input"
```

`$api` là Python trong môi trường backend và `$out` là thư mục `unified` của phiên. `$pin` là mã băm gói 004 đã kiểm tra độc lập. Thư mục đích phải mới. Công cụ kiểm mã băm gói, kho luật, học liệu, tokenizer và hai bản D80. Tệp Python dùng để chuẩn bị phải trùng byte với bản trong gói. Các tệp `C0.jsonl`, `C1.jsonl` và `Oracle.jsonl` chứa prompt và các đoạn nguồn sau cắt. `receipt.json` giữ mã băm cùng tổng hợp số ca.

C1 có 78 ca nhận được nguồn. Với hai ca mà hệ truy xuất thiếu định danh dẫn chiếu, trường `input_issue` ghi `evidence_unavailable` và prompt giữ nguyên câu hỏi với ngữ cảnh trống để không làm lệch danh sách D80. Khi phân tích, tính hai ca này vào cả mẫu số toàn bộ và nhóm lỗi truy xuất riêng. Oracle có 77 ca nhận nguồn và ba ca có danh sách nguồn rỗng theo bản chấm.

Điều phối viên cần dùng chung cấu hình giải mã và seed cho C0, C1 và Oracle. Bộ chuẩn bị chưa chạy mô hình, chưa đo chất lượng câu trả lời và chưa tạo kết quả nghiệm thu.
