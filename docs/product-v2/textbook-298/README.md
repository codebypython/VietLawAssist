# Bàn giao cho phiên C · Giáo trình Pháp luật đại cương 298 trang

**Bản thử giao diện 4088cb0** · [Điều hướng, PDF cá nhân, Admin và thử tải](READING.md) · [Mở trên máy Kiên, Qwen tắt](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/product/textbook-298/review-4088cb0/Xem-Giao-Trinh.cmd). Giữ nguyên web v14.

**Kết quả sau bàn giao** · [Xem bản thử](REVIEW.html) · [Biên bản chính thức của đợt thử](TRIAL.md) · [Hợp đồng và quay lui](INTEGRATION.md). Mốc ghép 12d7f5a được giữ riêng. Nội dung bên dưới ghi lại nhiệm vụ ban đầu.

**Bản đối chiếu ngày 13/12/2026** · VietLaw sinh viên v14 đang phục vụ, bản ghép 25 `340406d95155c9a1fc5f5fb68d347a56b8f1a796`, A `5b20e8e9b9eb789d085424b38fa877947d414fae`, B `1029875c6987768d0c2d80a0c4aec98473daf2c1`. [Biên bản](../PILOT-2026-12-13.md). Backend và hợp đồng đọc giáo trình giữ nguyên từ v12. C có thể làm việc độc lập. Chỉ tiếp nhận gói kiểm thử riêng. Chưa đưa giáo trình, OCR, chỉ mục hoặc dữ liệu học thuật mới lên production. Giữ nguyên Qwen và cách tạo lời giải.

## 1. Mốc ổn định

**Bàn giao đã nhận lúc 19h10.** [Hồ sơ C](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/textbook-c/README.md) và [hợp đồng](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/textbook-c/CONTRACT.md). C dùng nền riêng bên dưới. B đối chiếu commit `707599977ad9e9c6b716aaf758f05a796848c87b`, mã băm manifest và 20 tệp phát hành. SQLite `textbook-c/1.0` SHA-256 `89c1b3a598aa4243989600525a2c3f1b4f85af6139305c1792bf0095494e3cd7`. Đọc chỉ đọc, kiểm nhanh và khóa ngoại đạt, 298 trang, 7 chương, 1.348 đoạn, 1.323 chờ rà, không có điều luật trong kho này. Chưa có giấy phép phân phối số. Không đưa PDF, OCR hay toàn văn vào Git, web, tệp xuất hoặc dịch vụ bên ngoài. Phiên thử riêng chỉ xử lý tối thiểu ở máy cục bộ. Không nâng trạng thái xác minh trang.

**Nền công việc độc lập của C**

| Thành phần | Git SHA |
|---|---|
| Bản ghép 23 · `codex/vl-v21-23` · Modal `web-f03544da839b` | `f03544da839b6ab147f3c34a8fbe5a9580d686cf` |
| Cha A · máy chủ v11 giữ nguyên | `5b20e8e9b9eb789d085424b38fa877947d414fae` |
| Cha B · giao diện và khôi phục câu trả lời | `3151c66b4195700930f11cfe30f28b3361f94618` |

Đọc mã từ [thư mục bản ghép](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified) ở đúng SHA trên, kể cả khi HEAD của A hoặc B đã đổi. [Hợp đồng do A xác nhận](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/engine/CONTRACT.md) ở mục “Giáo trình 298 trang”. [Biên bản vận hành v12](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/engine/2026-12-13-v21/WEB-V12.md). Các đường dẫn nguồn dưới đây tính từ [VietLawAssist_Cloud_V2](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2).

## 2. Phạm vi sửa đổi

| Phiên | Phụ trách | Giới hạn |
|---|---|---|
| A · [codex/vl-202315](C:/Users/kien1/.codex/worktrees/vl-202315/PBL6_VietLawAssist_Unified) | `backend/**`, `rag/**`, `symbolic/**`, `contracts/**`, `data/**`, `deploy/**`, `training/**`, `eval/**`, kiểm thử backend và AI, mã Python dùng chung, mô hình, lưu trữ và cloud | A giữ hợp đồng, kho luật, cấu hình và bản ghép. Các kênh `engine/` và `integration/` chỉ đọc đối với C. |
| B · [codex/vl-product-v2](C:/Users/kien1/.codex/worktrees/vl-product-v2/PBL6_VietLawAssist_Unified) | `frontend/**` gồm kiểm thử, `engine/tests/test_cloud_v2_product_*.py` và `docs/product-v2/**` tính từ gốc repo, kênh `product/` | B kiểm giao diện, nghiệp vụ, phối hợp bản ghép và bàn giao. |
| C · môi trường riêng | OCR 298 trang, soát văn bản, chuẩn hóa, kho học thuật, ánh xạ trang, chỉ mục thử và kiểm thử dữ liệu | Giữ nguồn gốc, PDF, ảnh, văn bản, DB và chỉ mục ở vùng riêng. Không sửa worktree A, B, bản ghép, cấu hình gốc hay kho phục vụ. Không tái sử dụng dữ liệu người học. |

## 3. Dữ liệu và đường đọc hiện tại

- [DDL SQLite](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/contracts/corpus_schema.sql) tách kho tra cứu chỉ đọc `vietlaw_v2.db` khỏi `sessions.db` ghi hội thoại. Bản sao kho luật kiểm theo cấu hình v12 có schema `2.2.0`, 714 điều, 2.280 khoản và **0 dòng textbook_chunks**. Bảng `corpus_metadata` lưu các cặp khóa và giá trị. `articles`, `article_clauses` và `articles_fts` dành cho luật.
- [Dữ liệu mẫu cũ](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/data/canonical_2026/canonical_curriculum_2026.json) có 71 mục gồm 23 giáo trình, 28 lý thuyết và 20 barem. Không suy ra số trang hay quyền sử dụng của ấn bản 298 trang từ các mục đó.
- `textbook_chunks` có `chunk_id TEXT PRIMARY KEY`, `chapter_number INTEGER`, `chapter_title TEXT`, `section_title TEXT`, `content TEXT`, `content_norm TEXT` và `keywords TEXT`. Năm cột giữa bắt buộc có giá trị. Chỉ mục `IDX_textbook_chapter` theo chương. `textbook_fts` là FTS5 dùng nội dung ngoài nối bằng `rowid`, tokenizer `unicode61 remove_diacritics 0`. Ba trigger đồng bộ khi thêm, xóa, sửa. Mã và số chương không được lập chỉ mục toàn văn.
- [CorpusStore](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/rag/fts_search.py#L321) thử AND, OR rồi OR đã chuẩn hóa, xếp hạng BM25 và gộp theo mã. [Pipeline](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/rag/pipeline.py#L524) có truy xuất giáo trình và một số mã tham chiếu cố định. Trong phản hồi, `textbook_hits[].doc_id` dùng mã đoạn. [Một số quy tắc](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/app.py#L230) còn đối chiếu mã, chương và SHA-256 nội dung đã chuẩn hóa khoảng trắng. Không tái gán mã cũ để nhận nhãn đã xác minh.

| GET sau xác thực | Dữ liệu trả về hiện tại |
|---|---|
| [`/api/v1/curriculum/chapters`](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/app.py#L1628) | `total_chapters`, `total_barem_sections`, `chapters[]` theo số chương rồi mã đoạn. Mỗi chương có `chapter_number`, `chapter_title`, `theory_units[]`, `barem_sections[]`. Mỗi mục có `chunk_id`, `section_title`, `content`, `keywords`. Nếu mã hoặc tiêu đề mục chứa chuỗi “barem” thì API xếp vào barem. |
| [`/api/v1/curriculum/search?q=...&top_k=5`](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/backend/app.py#L1667) | `q` bắt buộc, ít nhất một ký tự. `top_k` từ 1 đến 30, mặc định 5. Trả `query`, `total`, `results[]` gồm các trường của mục, số chương, tên chương và `fts_score`. Giao diện yêu cầu tối đa 20. |

[CurriculumHub](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/frontend/src/views/CurriculumHub.tsx) ở `/curriculum` dùng [client](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/frontend/src/api/client.ts#L359). Khi danh sách chương rỗng, [OpenReader](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/frontend/src/views/OpenReader.tsx) mở tập ôn riêng. Nếu có chương, giao diện hiển thị mục, cho tìm và tạo nháp từ **Hỏi về mục này**. API chương hiện gửi toàn bộ nội dung. A và B cần đo dung lượng và thời gian mở với gói thử trước khi chọn cách tải cho cả cuốn.

## 4. Đầu vào backend

Dùng **một đối tượng JSON UTF-8 với mảng `units`**. [Ví dụ đã thử qua bộ đọc](canonical.example.json) chỉ chứa văn bản giả lập. [Bộ dựng của A](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/data/build_databases.py#L412) đọc `--canonical-curriculum` từ tệp. Đây là đầu vào dựng kho ngoại tuyến. Hai GET ở trên không nhận tệp. C không ghi đè `canonical_curriculum_2026.json` hoặc chạy dựng vào kho đang sử dụng.

| Trường của mỗi mục | Kiểu và ý nghĩa |
|---|---|
| `unit_code` | Chuỗi bắt buộc, ổn định, khác rỗng, duy nhất cả sau chuẩn hóa và cắt khoảng trắng. Ví dụ `GT298_CH01_S001_001`. Giữ đủ chữ số để sắp xếp đúng. Tránh trùng mã luật hoặc học liệu cũ. Mã trùng có thể bị ghi đè âm thầm. |
| `chapter_number` | Số nguyên, dùng để nhóm và sắp xếp. |
| `chapter_title`, `section_title`, `content` | Ba chuỗi bắt buộc. Giữ dấu tiếng Việt và nội dung đã soát. Giữ nguyên tên chương cho cùng số chương. |
| `legal_basis` | Mảng chuỗi tùy chọn. Dùng `[]` khi không có căn cứ. Bộ dựng nối thành `keywords`. Không tự thêm điều luật. |

`schema_version` ở gốc và `unit_type` trên mục theo mẫu JSON cũ là thông tin bổ sung. Bộ đọc hiện ánh xạ `unit_code → chunk_id → doc_id`, làm sạch văn bản và dùng [normalize_for_search](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/data/text_norm.py) cho tên chương, tên mục, nội dung và từ khóa. SQLite hoặc chỉ mục thử có thể bàn giao kèm đường dẫn, phiên bản và hướng dẫn tái lập. Không dùng tệp SQLite đầu ra làm đầu vào DB đời cũ.

**Trang và nguồn**

Giữ [bảng đối chiếu riêng theo unit_code](page-map.example.json). Đây là mẫu đề xuất để lưu thông tin hiện chưa đi qua bộ dựng. Phân biệt số trang PDF tính từ 1 với số in, ghi đầu và cuối khi một đoạn trải nhiều trang. Chưa biết thì để `null`. Giữ mã tài liệu, tác giả, ấn bản, SHA-256 bản gốc, tình trạng rà OCR và quyền sử dụng. Với dữ liệu chưa đối chiếu, để `page_verified=false`.

[CourseSource](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/frontend/src/api/types.ts#L70) có các trường tùy chọn `source_url`, `license`, `page`, `page_verified`, `author`, `edition`. [courseUrl](C:/Users/kien1/.codex/worktrees/vl-v21-23/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/frontend/src/context/evidence.ts#L40) chỉ mở `#page=N` khi có URL HTTPS không chứa thông tin đăng nhập, giấy phép, số trang nguyên dương và xác nhận trang. **Hai API hiện chưa truyền các trường này.** Không công bố PDF, đặt URL giả hoặc nâng trạng thái kiểm chứng để bật liên kết. A và B sẽ thống nhất ánh xạ khi thử tích hợp riêng.

## 5. Giao nhận

Thư mục bàn giao chung do B duy trì là [product/textbook-298/](C:/Users/kien1/.codex/vietlaw-coordination/cloud-v2/product/textbook-298/). C đọc README và hai mẫu ở đây, trả lại cho B và A **đường dẫn nội bộ, phiên bản và mã băm** của gói thử trong vùng riêng. Trong gói riêng ghi cách dựng, số trang đã rà so với 298, chỗ chưa đọc được, đơn vị thiếu hoặc trùng, kết quả tìm kiếm thử và giới hạn sử dụng. Phần kiểm dữ liệu thuộc C. Không gửi bản gốc, bản OCR, khóa, DB hay chỉ mục qua chat, Git hoặc kênh chung.

**Kiểm của B**

[Kịch bản trình duyệt](C:/Users/kien1/.codex/worktrees/vl-product-v2/PBL6_VietLawAssist_Unified/VietLawAssist_Cloud_V2/frontend/tests/portal_curriculum_contract.py) chạy bằng mẫu giả lập trong thư mục tạm. Trên cặp 23, bộ đọc JSON, chương và tìm kiếm FastAPI cục bộ đã hoạt động. Liên kết trang chỉ được thử bằng cách mô phỏng trường bổ sung ở trình duyệt. Đã kiểm khi thiếu trường thì liên kết biến mất và tạo nháp không gửi câu hỏi. Chưa kiểm dữ liệu 298 trang, chưa có quyết định đưa gói lên web.
