# Kho Hạt giống Biên soạn Dữ liệu Huấn luyện v2.1 (`raw_seeds/`)

Thư mục này chứa các tệp hạt giống `.jsonl` (từ đề thi thực tế ĐHBK Đà Nẵng và dữ liệu do người dùng / Chatbot ngoài sinh theo `VietLawAssist_Cloud_V2/training/docs/CORPUS_CATALOG_252_FOR_CURATION.md`).

- `sample_raw_seeds.jsonl`: Bộ hạt giống mẫu (62 dòng) phục vụ kiểm thử tự động `pytest` và kiểm chứng 8 Cổng Chống Học Vẹt.
- Khi bạn thu thập xong các lô dữ liệu thật (mục tiêu LIMA: `1,200 - 1,500` SFT + `~400` DPO), chỉ cần đặt các tệp `*.jsonl` (không bắt đầu bằng `sample_`) vào thư mục này và chạy:

```powershell
.\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.training.compile_human_llm_seeds --package-zip
```

Hoặc kiểm thử ngay trên bộ mẫu:

```powershell
.\.venv\Scripts\python.exe -m VietLawAssist_Cloud_V2.training.compile_human_llm_seeds --seed-files VietLawAssist_Cloud_V2/training/raw_seeds/sample_raw_seeds.jsonl --package-zip
```
