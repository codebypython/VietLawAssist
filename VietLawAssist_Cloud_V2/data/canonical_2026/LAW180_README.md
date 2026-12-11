# LAW-180 · corpus-only

Worktree `task/pbl6-law-180` từ `ecd1136179e570e58ced6041d0536bc032d82577`. DB B đã chấm được mở chỉ đọc, đối chiếu byte SHA-256 `6da5ca0d1c654703f9dae8bd40f33285776fe7707d01d810aafe08294cb0e89d` trước và sau replay. Seed Enterprise tại `af8613adcd34865067314a6c0bc50e0a3dbaaffe` có Điều 180, còn DB B có Điều 178 và thiếu Điều 180. Enterprise được dùng để tìm chênh lệch. Nội dung thêm lấy từ văn bản chính thức.

## Căn cứ và phạm vi pháp lý

- Khoản 1 Điều 180 áp dụng đối với hành vi vô ý gây thiệt hại tài sản của người khác từ 100 triệu đồng đến dưới 500 triệu đồng. Hình phạt là cảnh cáo hoặc cải tạo không giam giữ đến 2 năm. Khoản 2 từ 500 triệu đồng trở lên, tù 3 tháng đến 2 năm. Cần xét cả lỗi, quan hệ nhân quả, tài sản của người khác và các dấu hiệu cấu thành liên quan.
- Điều 10 gồm mong muốn hậu quả hoặc tuy không mong muốn nhưng có ý thức để mặc. Điều 11 gồm đã thấy trước nhưng tin hậu quả không xảy ra hoặc ngăn được, hoặc không thấy trước dù phải và có thể thấy trước. Mệnh đề phủ định cố ý hay số tiền thiệt hại riêng lẻ chưa đủ xác định vô ý.
- Điều 178 là căn cứ cho hủy hoại hoặc cố ý làm hư hỏng tài sản. Bản ký 12/2017/QH14, Điều 1 mục 36, thay các khoản 1–4 từ 01/01/2018 theo Điều 3 trang PDF 127. Khoản 1 từ 2 đến dưới 50 triệu đồng, hoặc dưới 2 triệu nếu có một trong các tình tiết ở điểm a–đ. Khoản 2 còn có trường hợp định tính và mốc thiệt hại từ 50 đến dưới 200 triệu, khoản 3 từ 200 đến dưới 500 triệu, khoản 4 từ 500 triệu. Các khung tiền không thay thế dấu hiệu lỗi. Giữ nguyên văn bản Điều 178 đã phát hành trong B.
- URL, hash bản tải, ngày rà và phạm vi Luật 86/2025/QH15 ghi riêng trong [audit nguồn](law180_source_audit.json). Lượt này kiểm toàn văn gốc và hai luật sửa đổi nêu trong audit.

## Bảo toàn và prompt

| Bảng | B | LAW-180 | Hàng cũ khớp SHA theo khóa |
| --- | ---: | ---: | ---: |
| Điều luật | 263 | 264 | 263 |
| Khoản | 1.160 | 1.162 | 1.160 |
| Đoạn giáo trình | 71 | 71 | 71 |

Khóa mới là `BLHS2015_D180`, `BLHS2015_D180_K1`, `BLHS2015_D180_K2`. Logical corpus SHA ứng viên `f6f419e4a4245d468ac60d22badfa05d8c4a73c4232c951a2bdfb6d01cf4f562`. Byte SHA của lần dựng đã đo `80a7a260bbf75e8c87eea15f940696b6be4f75a1ce36909ffff213fa7bc947ad`. SHA tập ca khóa trước sửa `e91cfa1c8cd6a1bdb0b983f85cfe46e229bf353e59e36fced9f8a66de596b90e`.

| Ca khóa | Điều 178 B → ứng viên | Điều 180 B → ứng viên | Điều 180 vào prompt thật |
| --- | --- | --- | --- |
| Cố ý | 1 → 1 | vắng → 2 | Có |
| Vô ý do cẩu thả | 1 → 1 | vắng → 2 | Có |
| Phủ định cố ý, thấy trước nhưng tin ngăn được | vắng → vắng | vắng → vắng | Không |
| Chưa rõ lỗi | 1 → 1 | vắng → 2 | Có |
| Câu hỏi dân sự và dưới ngưỡng | 2 → 3 | vắng → 1 | Có |
| Ngoài phạm vi | vắng → vắng | vắng → vắng | Không |

Hai đối chứng di chúc và thương tích giữ nguyên thứ tự toàn bộ tài liệu và SHA system prompt. Ca ngoài phạm vi cũng giữ nguyên hai dấu vết này, vẫn gọi stub một lần ở cả hai bản. Việc Điều 180 vào prompt ở ca dân sự hoặc chưa rõ lỗi chỉ chứng minh nguồn khả dụng, chưa nói được hệ thống kết luận đúng. Điều 178 vẫn đứng trước Điều 180 ở ca cẩu thả, còn ca phủ định cố ý chưa truy ra Điều 180. Truy xuất và kiểm luận cứ giữ nguyên mã tại baseline.

## Tái lập

Chạy trong worktree với Python 3.11 trên CPU; chỉ dùng các đường dẫn dưới `runtime_data/law180_evidence` để ghi.

```powershell
$ev = 'VietLawAssist_Cloud_V2/runtime_data/law180_evidence'
python -m VietLawAssist_Cloud_V2.data.build_databases --out-dir "$ev/candidate"
python -m VietLawAssist_Cloud_V2.data.audit_law180_replay --baseline <DB-B-6da5ca0d> --candidate "$ev/candidate/vietlaw_v2.db" --fixture engine/tests/fixtures/law180_development.json --out "$ev/replay"
python -m pytest -q engine/tests/test_cloud_v2_law180.py engine/tests/test_cloud_v2_p605_legal_grounding.py VietLawAssist_Cloud_V2/tests/test_rag_v2.py VietLawAssist_Cloud_V2/tests/test_rag_citation_integrity.py VietLawAssist_Cloud_V2/tests/test_holdout_and_freeze.py
```

Log pha đỏ, xanh, hồi quy và replay lưu trong thư mục bằng chứng riêng. Replay lưu hạng và đoạn thực gửi tới stub qua `/api/v1/chat`, đối chiếu SHA hàng theo khóa. Phạm vi thử nghiệm là FTS CPU và ngữ cảnh phục vụ. Chất lượng sinh thật và dense index chờ lượt độc lập.


Bộ hồi quy 67 test đạt exit 0. Các test freeze dùng DEFAULT_DB_PATH trỏ tới DB ứng viên trong riêng tiến trình pytest. Lần gọi đầu thiếu DB mặc định ở worktree mới, ghi 63 pass và 4 FileNotFoundError; log gốc giữ trong bằng chứng. Để tái lập trên checkout sạch, đặt DEFAULT_DB_PATH của module freeze_holdout trước khi import test, hoặc dựng DB mặc định trong chính worktree cô lập đó.
