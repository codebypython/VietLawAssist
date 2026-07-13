# 📚 Chỉ Mục Ngữ Nghĩa & Không Gian Vector (VietLawAssist Indices)

## 1. Bản Chất Kỹ Thuật (Academic Disclosure)
Theo nguyên tắc minh bạch học thuật của Trường ĐH Bách Khoa (ĐH Đà Nẵng):
- **Sparse Index:** Được lập chỉ mục trực tiếp trong SQLite thông qua bảng ảo FTS5 (`law_corpus_fts`) với bộ tách từ `unicode61 remove_diacritics 2`, hỗ trợ chấm điểm BM25 gốc bằng hàm `bm25(law_corpus_fts)` và truy vấn cụm từ (phrase matching).
- **Dense Vector Space (`dense_embeddings.npy`):** Là ma trận $171 \times 768$ (float32) được sinh bởi kỹ thuật **Feature Hashing Vector Space** (Unigram MD5 kết hợp Bigram SHA256 chiếu modulo 768 chiều, chuẩn hóa Euclidean $L_2$).
  - **Ưu điểm:** Tính toán tất định (deterministic), độ trễ cực thấp (dưới 1ms), không phụ thuộc vào các thư viện học sâu nặng (PyTorch, FAISS, Transformers), tương thích hoàn hảo trên các thiết bị Edge/CPU cấu hình thấp.
  - **Hạn chế:** Không bắt được đồng nghĩa ngữ nghĩa nơ-ron (semantic synonyms) như các mô hình Bi-Encoder Transformer cỡ lớn. Hệ thống bù đắp hạn chế này bằng RRF Fusion kết hợp Native FTS5 BM25 và Domain Intent Booster.
- **FAISS Status:** Dự án **không** sử dụng thư viện `faiss` nhân tạo hay giả lập magic bytes. Tất cả các phép tính khoảng cách Cosine được thực hiện trực tiếp thông qua phép nhân ma trận tối ưu bằng NumPy (`np.dot`).
