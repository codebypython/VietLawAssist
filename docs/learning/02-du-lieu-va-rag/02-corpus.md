# Bài 2 · CSDL Pháp luật & Độ minh bạch Nguồn

**Thời lượng:** 10–15 phút · **Mục tiêu:** Hiểu kiến trúc Dual-DB (`?mode=ro` vs `WAL`), cơ chế khóa hash `corpus_sha256`, và tại sao phải gắn nhãn `verified_official` vs `curated_unverified`.

## 1. Bản chất & Sơ đồ trực quan

Cloud V2 tách cứng kho luật bất biến khỏi DB lịch sử người dùng để không bao giờ xảy ra khóa ghi SQLite khi nhiều request đọc cùng lúc:

```mermaid
flowchart LR
    C[canonical_statutes_2026.json] --> B[build_databases.py]
    B --> DB1[(vietlaw_v2.db · ?mode=ro)]
    B --> IDX[(embeddings_bge_m3.npy · SHA-256)]
    API[FastAPI Backend] -->|Đọc bất biến| DB1
    API -->|Ghi WAL| DB2[(sessions.db · WAL)]
```

- **Chống lệch chỉ mục (`CorpusSyncError`):** Mỗi lần dựng DB, `compute_corpus_sha256` băm toàn bộ nội dung bảng `articles`, `article_clauses`, `textbook_chunks`. Khi nạp `DenseIndex`, hệ thống bắt buộc `dense_index_meta.json["corpus_sha256"] == vietlaw_v2.db` — lệch 1 dấu phẩy là từ chối nạp.
- **Minh bạch nguồn (`verification_status`):** Sau khi kiểm định M1 phát hiện Điều 13 bị gán nhầm Điều 21 và Điều 26 bị gán nhầm Điều 20 trong kho cũ, schema mới ([corpus_schema.sql](../../../VietLawAssist_Cloud_V2/contracts/corpus_schema.sql)) lưu rõ `verified_official` (đã đối chiếu PDF ký / Luật 86/2025/QH15) vs `curated_unverified`.

## 2. Bằng chứng thật từ đợt dựng Corpus (M1)

- **11 điều BLHS `verified_official`:** Điều 13, 20, 21, 26, 134, 173, 174, 175, 250, 252, 287 (tổng 263 điều, **1.154 khoản/điểm**, 71 đoạn giáo trình, `corpus_sha256: 3ee90b8b...`).
- **Giới hạn hiện tại:** **252 điều còn lại** vẫn mang nhãn `curated_unverified` trên API `/api/v1/corpus/lookup` và ngăn kéo [StatuteDrawer.tsx](../../../VietLawAssist_Cloud_V2/frontend/src/components/StatuteDrawer.tsx), giúp người dùng và hội đồng thấy rõ ranh giới đã kiểm chứng.

## 3. Thực hành 1 lệnh

```powershell
.\.venv\Scripts\python.exe docs/learning/scripts/run_lab.py --lab 2
```

**Bài tập đổi 1 biến:** Mở [source_audit_2026-12-09.json](../../../VietLawAssist_Cloud_V2/data/canonical_2026/source_audit_2026-12-09.json), đối chiếu sự khác biệt giữa Điều 250 (Luật 86/2025/QH15, hiệu lực 01/07/2025) và bản BLHS 2015 cũ.

## 4. Câu hỏi tự vấn (Phỏng vấn & Bảo vệ PBL6)

1. Vì sao kết nối `vietlaw_v2.db` bằng URI `?mode=ro` và `journal_mode=DELETE`, còn `sessions.db` lại dùng `WAL`?
2. Nếu chỉ sửa 1 chữ trong `canonical_statutes_2026.json` mà không chạy lại `--build-dense`, điều gì xảy ra khi khởi động RAG?
3. Khi hội đồng hỏi "263 điều đã đối chiếu 100% văn bản ký gốc chưa?", bạn trả lời trung thực thế nào dựa trên `verification_status`?
