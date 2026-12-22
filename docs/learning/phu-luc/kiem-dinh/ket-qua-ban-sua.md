# Kiểm chứng bản sửa Cloud V2 · 09/12/2026

## Kết quả local

| Phép kiểm | Trước | Sau |
| --- | --- | --- |
| Tra đúng Điều 644 nhưng chỉ định Luật Đất đai | HTTP 200, nội dung BLDS | HTTP 404. Nếu bỏ mã luật và có nhiều ứng viên, UI cho chọn. |
| Yêu cầu Khoản 99 Điều 644 | `PASS_EXACT` | Báo khoản thiếu. |
| Thừa kế `HOLD_V2_INHERIT_001` | Anchor 150 triệu/người, câu trả lời 300 triệu/người | Solver và lời giải cùng 150 triệu/người trên API và Edge desktop/mobile. |
| Trích xuất tuổi chịu TNHS | Có ca mặc định tuổi 15 hoặc mức độ tội | Báo thiếu dữ kiện, dùng khoản đã xác định và trả kết quả từ solver. |
| Luồng trả lời bị cắt | Có thể ghi nhận đã dùng model dù không có đáp án | Phép đo giữ lượt bị cắt, rỗng và fallback trong mẫu số. |

**Truy xuất trên cùng 100 câu, neural tắt.** Recall@5 **49,37% → 54,39%**, MRR **0,5925 → 0,6176**. AUTO **75/100 → 100/100** trên bộ đã đọc khi sửa router. Từ chối đúng **7/7** câu ngoài phạm vi. Hai câu từng được gắn nhãn có thể trả lời yêu cầu khoản còn thiếu trong corpus và nay được từ chối. Mục tiêu Recall@5 70% và đánh giá định tuyến trên tập mới vẫn còn mở.

**SSE AUTO với model 3B cục bộ.** Lượt mini-gate có 24 câu, gồm 12 câu trả lời, 5 từ chối theo nhãn và 7 fallback. Cả 24 có mode khớp nhãn. Chỉ **17/24** đạt kiểm tra vận hành của runner. Lượt này dùng 3B và trần 2.048 token. Baseline cũ dùng 7B và trần 160 token nên hai lượt không tạo thành so sánh điểm chất lượng mô hình. Kết quả chưa qua cổng để mở full100 sinh văn bản hoặc pilot.

**Độ trễ warm local.** 20 lượt cho mỗi endpoint, bỏ lượt làm nóng. p95 lookup Điều 644 **1,72 ms**, tìm kiếm **9,35 ms**, chat thừa kế dựng từ solver **38,41 ms**. Các số đo chạy tuần tự trên loopback với neural tắt.

**Kiểm thử.** Suite Cloud V2 đạt **140 test**, TypeScript và bản build Vite qua. Suite engine ghi **290 đạt, 1 lỗi** khi bắt tay WebSocket của Chrome DevTools. Đã thử cô lập trình duyệt và cổng CDP, lỗi vẫn xảy ra. Phép thử Edge/Playwright riêng đã chạy thành công ca thừa kế trên desktop và mobile. [Cloud pytest](ban-sua/pytest-cloud.txt) · [Engine pytest](ban-sua/pytest-engine.txt)

**Nghiệp vụ.** 33/33 slot tham chiếu qua comparator mới. Tráo tên người nhận trong ca thử làm comparator báo sai. Bộ trích xuất văn bản vẫn có phạm vi hẹp. Replay bridge thừa kế khớp 6/18 ca và hỏi làm rõ 12/18 ca. Kiểm tra Điều 644 hiện phát hiện mẫu phủ định quyền của người phối ngẫu đã tái lập. Với các nhận định khác, cổng trích dẫn kiểm danh tính tham chiếu, còn sự phù hợp ngữ nghĩa cần chấm riêng.

## Bằng chứng và phạm vi

- Ứng viên dựa trên `f56d5dd` và thay đổi đang có trên nhánh công việc. Git không tạo được worktree vì quyền ghi vào `.git` bị giới hạn. Các sửa đổi được thực hiện trên nhánh nhiệm vụ hiện có. Holdout khớp hash đã khóa.
- Model mini-gate là `qwen2.5-3b-vietlaw-q4_k_m.gguf`, SHA-256 `e9f8654b22cd0c9b5aec50e6eb00ec9651c66b94a2d478d82aaf93b2f0d23d13`. Corpus và index của snapshot cũ vẫn là dữ liệu phục vụ. Đối chiếu nguồn đã xác nhận các chỗ thiếu hoặc sai tại Điều 134/173/174. [Đối chiếu nguồn](../../../../VietLawAssist_Cloud_V2/data/canonical_2026/source_audit_2026-12-09.json)
- [Mini-gate và kết quả từng câu](ban-sua/mini24-3b) · [Truy xuất 100 câu](ban-sua/rag-holdout-100.json) · [Edge desktop/mobile](ban-sua/candidate-browser.json) · [Độ trễ warm](ban-sua/warm-latency.json)
- [Cách chạy bộ đo và chấm](../../../../VietLawAssist_Cloud_V2/eval/README.md)

Cổng local còn cần corpus pháp lý được đối chiếu và dựng cùng index mới, nâng độ phủ QHPL/VPPL, mở rộng trích xuất thừa kế và một bộ chấm mù độc lập. Số liệu hiện tại chưa cho phép quy lỗi còn lại cho model. Quyết định huấn luyện và pilot cloud tiếp tục phụ thuộc vào kết quả các cổng đó.
