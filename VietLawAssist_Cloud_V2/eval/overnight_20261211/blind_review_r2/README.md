# R2 — chấm ẩn độc lập bằng AI

Phiếu gồm 12 cặp, mỗi cặp hai đầu ra ẩn danh A/B, tổng cộng 24 hàng. Đây là **review AI độc lập**. Điểm dùng tiêu chí và trần điểm của từng mode trong rubric đóng băng. Giá trị 0,5 điểm được dùng để ghi nhận phần đáp ứng.

Chỉ chấm văn bản quan sát được. Đoạn đánh dấu think có thể chứa khẳng định pháp lý cần kiểm tra. Đoạn đó không thay cho một kết luận, ví dụ hoặc bước phân tích còn thiếu. Với văn bản bị cắt, ghi nhận phần đã có và ghi rõ phần còn thiếu. Cờ nghiêm trọng dựa trên nhãn đã khóa và lỗi trọng yếu làm sai quy tắc hoặc kết luận pháp lý trung tâm. Thiếu nội dung do cắt, hay dẫn căn cứ chưa đủ, được trừ điểm theo tiêu chí. Khi phần đã xuất hiện khẳng định một quy tắc trọng yếu sai hoặc bỏ một điều kiện cấu thành quyết định, lý do đánh dấu cờ được ghi ngay trên hàng đó.

- observed_cutoff: văn bản dừng giữa câu, mục hoặc phép tính.
- possible_cutoff: điểm kết thúc có dấu hiệu dừng, nhưng mệnh đề cuối tự nó có thể đọc được.
- no_visible_cutoff: không thấy dấu cắt rõ trong văn bản đã giao.

## Đầu vào xác minh

- training/overnight_20261211/paired_output/paired_blind.jsonl, SHA-256 6760e642a467e9266fd7b8c1ab2fed784758c30804ca15e913f58ebf2715c69b
- eval/overnight_20261211/holdout_questions.json, SHA-256 671863be268ae8a536b4039ddc169b3e90358cfc3c7b9174711be5799fe3f9c6
- eval/overnight_20261211/holdout_labels.json, SHA-256 aff3c78a5b101a45a1738c8d54abff0f87430f34404c3ef3a791b16ab2f9dd75
- contracts/eval_rubric_schema.json, SHA-256 89e63be8c6b213a66f5cde6f3e993f367c522c6f531d789a6611c8efdb6fa268

Đối chiếu luật theo điều liên quan trong kho canonical_2026, SHA-256 7e823976d67ff1c0829d6c920366c08bd313f9ea00d8159d15ded5cd98a878e7. Với ngoại lệ xét xử kín và tuyên án công khai tại Điều 31 Hiến pháp, đối chiếu nhãn đã khóa vì đoạn Hiến pháp trong kho là bản rút gọn. Các ID và văn bản câu hỏi của 12 cặp khớp bộ câu hỏi đã khóa. Phiếu R1 và ánh xạ A/B được giữ ngoài quá trình chấm này.

## Phiếu

- scores_r2.jsonl chứa điểm từng tiêu chí, tổng /10, cờ lỗi nghiêm trọng, trạng thái cắt và lý do cụ thể cho từng đầu ra.
- scores_r2.sha256 ghi SHA-256 của đúng tệp JSONL. Mã hóa UTF-8, xuống dòng LF.

SHA-256: 088f19e0fbfe678bbf1fa98a1a311fb9af4e2bbd3c740c6ddd4a7b246e5a2754
