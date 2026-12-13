# Đối chiếu dạng bài cho phiên C

**Cập nhật 18h54 ngày 13/12.** Web sinh viên v13 đang dùng cặp 24, `30e302de6ec3016e296e71cb761f904c67a5f411`. Mã backend, cấu trúc dữ liệu và cách truy xuất giữ nguyên từ cặp 23. C tiếp tục dùng mốc v12 đã chốt dưới đây. [Biên bản bản ghép mới](C:/Users/kien1/.codex/worktrees/vl-product-v2/PBL6_VietLawAssist_Unified/docs/product-v2/PILOT-2026-12-13.md).

Ngày 13/12/2026. C đã xác nhận làm việc ở môi trường độc lập. Nền dữ liệu thống nhất là cặp 23, v12, `f03544da839b6ab147f3c34a8fbe5a9580d686cf`. A phụ trách backend và triển khai. B giữ giao diện và tài liệu [README](README.md). C giữ chỉ mục, dữ liệu và kết quả kiểm riêng. Trong kênh chung, C dùng [textbook-c](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/textbook-c/) để báo đường dẫn nội bộ và mã băm. B giữ `product/textbook-298/` để bàn giao hợp đồng và mẫu.

| Dạng học trên web | Giá trị `archetype_mode` cho đề mẫu chung |
|---|---|
| Đúng / Sai | `TRUE_FALSE` |
| So sánh | `AUTO` |
| Lý thuyết | `GENERAL_THEORY` |
| Quan hệ pháp luật | `QHPL_STRUCTURE` |
| Vi phạm pháp luật | `VPPL_ELEMENTS` |
| Quy phạm pháp luật | `QPPL_STRUCTURE` |
| Chia thừa kế | `CIVIL_INHERIT` |
| Tuổi chịu trách nhiệm hình sự | `CRIMINAL_AGE` |

Nguồn đối chiếu gồm [bộ đề mẫu của giao diện](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/frontend/src/views/reasoning/constants.ts) và [enum backend](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/contracts/solver_models.py#L11). `AUTO` tự phân loại, nên giữ nhãn “So sánh” riêng khi cần thống kê học thuật. API hiện không có mã riêng cho dạng này. Mẫu theo điều luật của Quy phạm pháp luật cũng có thể dùng `AUTO`. `FREE_CHAT` là chế độ tường minh bổ sung của API. Không tự suy mã dạng bài từ một mục giáo trình. Bộ đọc JSON không bắt buộc mã nhiệm vụ.

Giữ nguồn `textbook_2023` tách biệt với luật hiện hành. C có thể lưu tọa độ khung trên trang kèm đơn vị và quy ước gốc tọa độ, trang in, trang PDF và trạng thái duyệt trong hồ sơ riêng của C. Chưa dùng các trường này để phát sinh căn cứ, bật truy xuất mới hay thay đổi production.
