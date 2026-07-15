# BÁO CÁO CHỈ ĐIỂM YÊU CẦU CHỈNH SỬA TRUNG THỰC TOÀN BỘ LỖI KỸ THUẬT & CHẤT LƯỢNG
# COMPREHENSIVE REMEDIATION ACTION SPECIFICATION (DUT PBL6 UNIFIED)
> **Dự án:** Trợ lý AI Hỗ trợ Học tập & Giải đề Pháp luật Đại cương (VietLawAssist Unified)  
> **Tài liệu tham chiếu gốc:** `AUDIT_REPORT.md` (Mã `AUDIT-2026-DUT-PBL6-UNIFIED-V1`)  
> **Nguyên tắc kỹ thuật:** The Iron Law (NEXUS Governance) | TDD First | Golden Barem 10/10 DUT  
> **Mục tiêu:** Chỉ điểm chính xác từng vị trí mã nguồn, bóc tách bản chất sai phạm, và đưa ra đặc tả kỹ thuật chi tiết (kèm code diff mẫu) để thực thi sửa đổi dứt điểm toàn bộ 33 khiếm khuyết.

---

## MỤC LỤC
1. [Bảng Ma Trận Tổng Hợp 33 Yêu Cầu Chỉnh Sửa](#1-bảng-ma-trận-tổng-hợp-33-yêu-cầu-chỉnh-sửa)
2. [Chỉ Điểm & Yêu Cầu Chỉnh Sửa Phân Hệ Dữ Liệu & RAG (D1 – D10)](#2-chỉ-điểm--yêu-cầu-chỉnh-sửa-phân-hệ-dữ-liệu--rag-d1--d10)
3. [Chỉ Điểm & Yêu Cầu Chỉnh Sửa Core Reasoning Engine & Solvers (E1 – E11)](#3-chỉ-điểm--yêu-cầu-chỉnh-sửa-core-reasoning-engine--solvers-e1--e11)
4. [Chỉ Điểm & Yêu Cầu Chỉnh Sửa Backend API & Model Serving (A1 – A7)](#4-chỉ-điểm--yêu-cầu-chỉnh-sửa-backend-api--model-serving-a1--a7)
5. [Chỉ Điểm & Yêu Cầu Chỉnh Sửa MLOps, Frontend & Test Infrastructure (A8 – A12)](#5-chỉ-điểm--yêu-cầu-chỉnh-sửa-mlops-frontend--test-infrastructure-a8--a12)
6. [Thứ Tự Ưu Tiên Triển Khai & Quy Trình Kiểm Thử TDD](#6-thứ-tự-ưu-tiên-triển-khai--quy-trình-kiểm-thử-tdd)

---

# 1. BẢNG MA TRẬN TỔNG HỢP 33 YÊU CẦU CHỈNH SỬA

| STT | Mã | Phân hệ | Mức độ | File cần sửa đổi | Bản chất sai phạm kỹ thuật |
|:---:|:---:|:---|:---:|:---|:---|
| 1 | **D1** | Data/RAG | **CRITICAL** | `engine/app/services/hybrid_retrieval.py`<br>`engine/data/indices/faiss_index.bin` | FAISS index giả 20 bytes; vector search thực chất là phép giao từ vựng Python. |
| 2 | **D2** | Data/RAG | **MEDIUM** | `engine/data/db/law_corpus.db`<br>`engine/app/services/hybrid_retrieval.py` | Bỏ quên FTS5 SQLite native; nạp toàn bộ CSDL vào RAM tính TF-IDF thủ công. |
| 3 | **D3** | Data/RAG | **LOW** | `C:\Users\kien1\.gemini\config\mcp_config.json` | Cấu hình MCP trỏ nhầm bản sao SQLite cũ chỉ có 89 điều thay vì 130 điều. |
| 4 | **D4** | Data/RAG | **CRITICAL** | `engine/data/db/law_corpus.db`<br>`engine/app/core/guardrail.py` | CSDL thiếu 41/102 điều luật cốt lõi trong SFT Gold, gây sập Guardrail và báo ảo giác giả. |
| 5 | **D5** | Data/RAG | **HIGH** | `engine/app/services/hybrid_retrieval.py` | Gán cứng +120 điểm Intent Boost làm các tình huống dân sự bị đè bởi tội hình sự. |
| 6 | **D6** | Data/RAG | **HIGH** | `engine/app/services/hybrid_retrieval.py` | Regex chỉ bắt 1 điều luật đầu tiên; cộng điểm mù quáng không kiểm tra mã ngành luật. |
| 7 | **D7** | Data/RAG | **CRITICAL** | `engine/app/core/guardrail.py` | Số nguyên điều luật lớn gây `OverflowError` làm crash tiến trình FastAPI khi query SQLite. |
| 8 | **D8** | Data/RAG | **HIGH** | `engine/app/api/v1/endpoints/search.py`<br>`engine/app/services/hybrid_retrieval.py` | `top_k = -1` kích hoạt slice `[:-1]` xả 129/130 tài liệu gây rò rỉ dữ liệu và cạn băng thông. |
| 9 | **D9** | Data/RAG | **MEDIUM** | `engine/app/services/hybrid_retrieval.py` | Truy vấn ký tự đặc biệt hoặc zero-width space vẫn trả về 5 tài liệu ngẫu nhiên. |
| 10 | **D10** | Data/RAG | **MEDIUM** | `engine/app/services/hybrid_retrieval.py` | Lọc `len(tok) > 1` nuốt mất khoản ("1"), điểm ("a"), chủ thể ("Ông A"), số La Mã ("I"). |
| 11 | **E1** | Core | **CRITICAL** | `engine/app/services/two_pass_engine.py` | Bỏ quên con chưa thành niên, cha, mẹ, con tàn tật trong diện bảo vệ Điều 644 BLDS. |
| 12 | **E2** | Core | **CRITICAL** | `engine/app/services/two_pass_engine.py` | Triệt tiêu tài sản riêng và bỏ qua nợ nghĩa vụ, làm lệch 28.5% di sản ròng. |
| 13 | **E3** | Core | **HIGH** | `engine/app/services/two_pass_engine.py` | `ZeroDivisionError` làm sập server khi số người thừa kế hàng 1 bằng 0. |
| 14 | **E4** | AST | **CRITICAL** | `engine/app/services/ast_sandbox.py` | Không giới hạn `ast.Pow` cho phép `2**1000000` đóng băng CPU (DoS). |
| 15 | **E5** | AST | **HIGH** | `engine/app/services/ast_sandbox.py` | Khước từ cú pháp Python hợp lệ: `x[0]`, `x += 1`, `and/or`, `in`, tuple unpacking. |
| 16 | **E6** | AST | **MEDIUM** | `engine/app/services/ast_sandbox.py` | Thiếu bộ đếm độ sâu đệ quy gây tràn ngăn xếp `RecursionError` khi gặp biểu thức lồng sâu. |
| 17 | **E7** | Core | **CRITICAL** | `engine/app/core/guardrail.py` | Tự động tiêm nội dung "thù hằn cá nhân, cố ý trực tiếp" vào tất cả các lỗi vô ý. |
| 18 | **E8** | Core | **HIGH** | `engine/app/core/guardrail.py` | Regex lookahead tham lam cắt cụt toàn bộ Mặt khách thể và Chủ thể lời giải. |
| 19 | **E9** | Solvers | **HIGH** | `engine/app/services/model_registry.py` | Thiếu vắng hoàn toàn bộ giải độ tuổi chịu TNHS (`CRIMINAL_AGE`) theo Barem DUT. |
| 20 | **E10** | Solvers | **MEDIUM** | `engine/app/services/model_registry.py` | Phân loại Đúng/Sai chỉ qua từ khóa mong manh; test pass vì assert trúng câu hướng dẫn mẫu. |
| 21 | **E11** | Core | **MEDIUM** | `engine/app/core/prompt_templates.py` | 100% Dead code mồ côi không được import ở bất kỳ đâu trong repo. |
| 22 | **A1** | Serving | **HIGH** | `engine/app/main.py` | `allow_origins=["*"]` kết hợp `allow_credentials=True` vi phạm RFC 6454 làm gãy SPA. |
| 23 | **A2** | Serving | **HIGH** | `engine/app/api/v1/endpoints/model.py`<br>`engine/app/services/daemon_manager.py` | Gọi `time.sleep` đồng bộ 15s trong async endpoint làm tê liệt toàn bộ Event Loop. |
| 24 | **A3** | Serving | **CRITICAL** | `engine/app/services/daemon_manager.py`<br>`engine/app/api/v1/endpoints/model.py` | Không có file 7B nhưng âm thầm trả về file 3B và thông báo "chuyển đổi 7B thành công". |
| 25 | **A4** | Serving | **HIGH** | `engine/app/services/daemon_manager.py` | Zombie daemon chiếm giữ port 8088 khi khởi động bên ngoài, backend mất quyền kiểm soát. |
| 26 | **A5** | Serving | **HIGH** | `engine/app/services/model_registry.py` | `SessionBuffer` lưu in-memory vô hạn không TTL/LRU, gây rò rỉ RAM OOM. |
| 27 | **A6** | Serving | **HIGH** | `engine/app/services/model_registry.py` | Thẻ `<think>` bị phân mảnh qua token chunk làm mất toàn bộ nội dung lời giải trên UI. |
| 28 | **A7** | Serving | **MEDIUM** | `engine/app/services/model_registry.py` | Ngắt stream tiếng Trung nhưng không xóa token cũ, nhồi văn bản fallback vào luồng dở dang. |
| 29 | **A8** | Load Test | **HIGH** | `engine/load_tests/` | Thư mục rỗng 0 bytes, chưa từng đo kiểm hiệu năng đa người dùng. |
| 30 | **A9** | Test | **MEDIUM** | `engine/tests/test_model_registry_and_api.py` | Unit test gọi server LLM thật sinh 1400 token trên CPU mất 82s, gây nghẽn CI/CD. |
| 31 | **A10** | Test | **MEDIUM** | `engine/tests/test_hybrid_retrieval.py` | Bọc assert trong `if dense_embeddings is not None:`, test luôn pass ảo. |
| 32 | **A11** | MLOps | **CRITICAL** | `academic_governance/scripts/generate_kaggle_notebooks.py` | Đồ thị loss dùng hàm số `exp()`, benchmark gán cứng số liệu thủ công. |
| 33 | **A12** | Frontend | **HIGH** | `engine/frontend/src/components/ChatView.jsx`<br>`engine/frontend/src/App.jsx` | Re-render 600 lần/câu do thiếu throttle; thiếu ErrorBoundary làm trắng màn hình khi lỗi. |

---

# 2. CHỈ ĐIỂM & YÊU CẦU CHỈNH SỬA PHÂN HỆ DỮ LIỆU & RAG (D1 – D10)

### D1. Khắc phục Giả mạo Dense Vector & FAISS Index 20 bytes
- **File & Dòng:** `engine/app/services/hybrid_retrieval.py:95, 142, 198-212`, `engine/data/indices/faiss_index.bin`.
- **Bản chất lỗi:** Tệp `faiss_index.bin` chứa 20 bytes chuỗi ASCII `NUMPY_DENSE_INDEX_V1`. Khi chạy, `self.dense_embeddings` luôn là `None`. Hệ thống tính điểm "dense" bằng cách đếm số từ trùng lặp `len(set(query_tokens) & doc_toks)` — một phép toán lexical ngụy trang thành vector embeddings.
- **Yêu cầu chỉnh sửa cụ thể:**
  1. *Phương án Chuẩn Hóa Bách Khoa (Khuyến nghị):*
     - Viết script offline `engine/scripts/build_vector_index.py` sử dụng model nhúng nhẹ (`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` hoặc `bkai-foundation-models/vietnamese-bi-encoder`).
     - Sinh vector 384-d hoặc 768-d cho toàn bộ 130 tài liệu trong CSDL và lưu thành file FAISS Index nhị phân thật (`faiss.write_index(index, "engine/data/indices/faiss_index.bin")`).
     - Trong `hybrid_retrieval.py`, nạp FAISS index thật qua `faiss.read_index()`, sinh query embedding qua model tokenizer và gọi `index.search()`.
  2. *Phương án Tinh Gọn (Quick-Win):*
     - Nếu môi trường máy chủ cục bộ không cho phép tải model nặng, loại bỏ hoàn toàn các khai báo lừa dối về FAISS. Chuyển `HybridRetriever` thành `FTS5BM25Retriever`, công bố minh bạch cơ chế kết hợp FTS5 + Rule-based Intent Re-ranking.
- **Tiêu chí nghiệm thu:** `reproducers/test_reproduce_data_retrieval.py::test_reproduce_d1_phantom_faiss_and_dense_vector` không còn phát hiện `dense_embeddings is None` và file `faiss_index.bin` có dung lượng hợp lệ (> 10 KB, có magic bytes FAISS).

---

### D2. Kích hoạt SQLite FTS5 Native & Giải phóng RAM
- **File & Dòng:** `engine/data/db/law_corpus.db`, `engine/app/services/hybrid_retrieval.py:98-130`.
- **Bản chất lỗi:** Bảng ảo `textbook_theory_fts` có sẵn nhưng bị bỏ hoang; bảng `law_articles` không có FTS5. Python nạp toàn bộ CSDL vào RAM qua `fetchall()` và tự chạy vòng lặp TF-IDF.
- **Yêu cầu chỉnh sửa cụ thể:**
  1. Tạo bảng FTS5 cho toàn bộ văn bản luật và lý luận:
     ```sql
     CREATE VIRTUAL TABLE IF NOT EXISTS law_corpus_fts USING fts5(
         doc_id UNINDEXED,
         doc_type UNINDEXED,
         title,
         content,
         tokenize = 'unicode61 remove_diacritics 2'
     );
     ```
  2. Đồng bộ dữ liệu từ `law_articles` và `textbook_theory` vào bảng ảo FTS5.
  3. Trong `hybrid_retrieval.py`, thay thế vòng lặp Python BM25 bằng truy vấn SQL native:
     ```sql
     SELECT doc_id, bm25(law_corpus_fts) AS rank_score 
     FROM law_corpus_fts 
     WHERE law_corpus_fts MATCH ? 
     ORDER BY rank_score LIMIT ?;
     ```
- **Tiêu chí nghiệm thu:** Bộ nhớ RAM của `HybridRetriever` giảm > 80%; thời gian truy xuất giảm từ 15ms xuống < 1ms.

---

### D3. Hiệu chỉnh Đường dẫn MCP Server
- **File & Dòng:** `C:\Users\kien1\.gemini\config\mcp_config.json:9-11`.
- **Bản chất lỗi:** Trỏ nhầm sang `D:\Development\DUT\ventures\PBL6_VietLawAssist\data\law_corpus_readonly_replica.db` (thiếu 41 điều luật và 28 chuyên đề).
- **Yêu cầu chỉnh sửa:**
  ```json
  "args": [
    "run",
    "mcp-server-sqlite",
    "--db-path",
    "d:\\Development\\DUT\\ventures\\PBL6_VietLawAssist_Unified\\engine\\data\\db\\law_corpus.db"
  ]
  ```
- **Tiêu chí nghiệm thu:** MCP tool `read_query` trên SQLite trả về 130 bản ghi khi đếm tổng tài liệu.

---

### D4. Bổ sung 41 Điều Luật Cốt Lõi vào CSDL SQLite
- **File & Dòng:** `engine/data/db/law_corpus.db`, `engine/app/core/guardrail.py`.
- **Bản chất lỗi:** CSDL thiếu 41 điều luật xuất hiện trong tập dữ liệu vàng SFT (Điều 174, 175 BLHS, Điều 654 BLDS...). Khi LLM viện dẫn đúng, Guardrail báo lỗi "ảo giác" và hạ điểm.
- **Yêu cầu chỉnh sửa cụ thể:**
  - Viết script `engine/scripts/sync_gold_articles_to_sqlite.py`.
  - Trích xuất toàn văn 41 điều luật từ văn bản quy phạm pháp luật chính thức (Bộ luật Hình sự 2015 sửa đổi 2017, Bộ luật Dân sự 2015).
  - Insert vào bảng `law_articles`:
    - Tội lừa đảo chiếm đoạt tài sản (Điều 174 BLHS).
    - Tội lạm dụng tín nhiệm chiếm đoạt tài sản (Điều 175 BLHS).
    - Quan hệ thừa kế giữa con riêng và bố dượng, mẹ kế (Điều 654 BLDS).
- **Tiêu chí nghiệm thu:** `reproducers/test_reproduce_data_retrieval.py::test_reproduce_d4_sft_gold_vs_sqlite_corpus_gap` trả về 0 điều luật bị thiếu; CitationGuardrail xác minh thành công Điều 174, 175 và 654.

---

### D5. Loại bỏ Xung Đột Xuyên Miền của Intent Booster
- **File & Dòng:** `engine/app/services/hybrid_retrieval.py:157-195`.
- **Bản chất lỗi:** Gán cứng +120 điểm cho Điều 178 BLHS khi thấy chữ "đập vỡ", khiến bài toán thừa kế có chi tiết "đập vỡ lọ hoa" biến thành tội phạm hình sự.
- **Yêu cầu chỉnh sửa cụ thể:**
  - Xóa bỏ việc cộng điểm số học thô bạo `+120.0`.
  - Thiết lập điều kiện lọc ngành luật trước khi boost:
    ```python
    detected_domain = self.detect_query_domain(query) # "CIVIL", "CRIMINAL", "ADMIN"
    if detected_domain == "CIVIL":
        # Tuyệt đối không boost BLHS2015 trong bài toán dân sự
        valid_laws = ["BLDS2015", "LuatHonNhanGiaDinh2014"]
    ```
- **Tiêu chí nghiệm thu:** Bài toán có chữ "đập vỡ" trong bối cảnh lập di chúc trả về Top 1 là Điều 624/630 BLDS, không trả về Điều 178 BLHS.

---

### D6. Trích Xuất Toàn Bộ Điều Luật & Kiểm Tra Domain Hợp Lệ
- **File & Dòng:** `engine/app/services/hybrid_retrieval.py:186-195`.
- **Bản chất lỗi:** `re.search` chỉ bắt điều luật đầu tiên; cộng thẳng +100 điểm cho bất kỳ tài liệu nào trùng số điều mà không kiểm tra mã ngành luật.
- **Yêu cầu chỉnh sửa cụ thể:**
  ```python
  # Thay thế re.search bằng re.finditer để lấy tất cả các điều luật
  article_matches = re.finditer(r"(?:[đĐ]iều|[đĐ])\s*(\d+)", query)
  target_articles = [int(m.group(1)) for m in article_matches]

  # Chỉ boost khi TRÙNG ĐỒNG THỜI số điều VÀ mã luật phát hiện được trong query
  detected_codes = self._detect_law_codes(query) # e.g. ["BLDS2015"]
  for doc_idx, doc in enumerate(self.articles):
      if doc["article_number"] in target_articles:
          if not detected_codes or doc["law_code"] in detected_codes:
              bm25_scores[doc_idx] += 30.0 # Boost hợp lý, không phá vỡ rank tổng
  ```
- **Tiêu chí nghiệm thu:** Câu hỏi *"Đối chiếu Điều 12 và Điều 9 BLHS"* nhận diện được cả 2 điều; truy vấn *"Điều 15 Bộ luật Dân sự"* không trả về Điều 15 Nghị định 144.

---

### D7. Phòng Vệ Tràn Số Nguyên Trong CitationGuardrail
- **File & Dòng:** `engine/app/core/guardrail.py:61-87, 121-124`.
- **Bản chất lỗi:** Số nguyên lớn vượt quá kiểu `int64` của SQLite gây crash unhandled `OverflowError` làm sập máy chủ.
- **Yêu cầu chỉnh sửa cụ thể:**
  ```python
  try:
      raw_num = int(match.group(2))
      if not (1 <= raw_num <= 2000):
          logger.warning(f"Số điều ngoài khoảng thực tế: {raw_num}")
          continue
      art_num = raw_num
  except (ValueError, OverflowError):
      logger.warning("Tràn số nguyên khi parse điều luật từ văn bản LLM.")
      continue
  ```
- **Tiêu chí nghiệm thu:** `reproducers/test_reproduce_data_retrieval.py::test_reproduce_d7_sqlite_integer_overflow_crash` trả về kết quả an toàn, không có exception HTTP 500.

---

### D8. Chặn Tham Số `top_k` Âm Tránh Rò Rỉ Dữ Liệu
- **File & Dòng:** `engine/app/api/v1/endpoints/search.py:14-25`, `engine/app/services/hybrid_retrieval.py:226`.
- **Bản chất lỗi:** `top_k = -1` áp dụng slice `[:-1]` trả về 129/130 tài liệu trong CSDL.
- **Yêu cầu chỉnh sửa cụ thể:**
  1. Trong Pydantic Request Model:
     ```python
     class SearchQueryRequest(BaseModel):
         q: str = Field(..., min_length=1, max_length=500)
         top_k: int = Field(5, ge=1, le=50, description="Số lượng kết quả cần lấy (1-50)")
     ```
  2. Trong `HybridRetriever.search`:
     ```python
     safe_top_k = max(1, min(int(top_k), 50))
     return results[:safe_top_k]
     ```
- **Tiêu chí nghiệm thu:** Gửi `top_k=-1` qua API trả về HTTP 422 Unprocessable Entity hoặc tự động clamp về `top_k=1`.

---

### D9 & D10. Hoàn Thiện Tokenizer & Lọc Ký Tự Nhiễu
- **File & Dòng:** `engine/app/services/hybrid_retrieval.py:42-46, 74-85, 148-155`.
- **Bản chất lỗi:** Truy vấn khoảng trắng tàng hình (`\u200b`) hoặc ký tự đặc biệt trả về 5 tài liệu ngẫu nhiên; bộ lọc `len(tok) > 1` làm mất "Khoản 1", "Điểm a", "Ông A", "Chương I".
- **Yêu cầu chỉnh sửa cụ thể:**
  1. Thay đổi logic lọc token:
     ```python
     # Giữ lại token 1 ký tự nếu là chữ số (khoản), chữ hoa (tên chủ thể, La Mã)
     tokens = []
     for tok in raw_tokens:
         if len(tok) > 1 or tok.isalnum():
             tokens.append(tok)
     ```
  2. Kiểm tra chuỗi rỗng và noise sau khi chuẩn hóa:
     ```python
     cleaned_query = re.sub(r"[\s\u200b\ufeff]+", " ", query).strip()
     if not cleaned_query or len(tokens) == 0:
         return {"query": query, "total_found": 0, "results": []}
     ```
- **Tiêu chí nghiệm thu:** Truy vấn `"? ! @ #"` trả về `total_found: 0`; câu hỏi có "khoản 1 điểm a" tìm kiếm chính xác điều khoản.

---

# 3. CHỈ ĐIỂM & YÊU CẦU CHỈNH SỬA CORE REASONING ENGINE & SOLVERS (E1 – E11)

### E1. Khắc Phục Bỏ Sót Đối Tượng Bảo Vệ Điều 644 BLDS
- **File & Dòng:** `engine/app/services/two_pass_engine.py:108-111`.
- **Bản chất lỗi:** Chỉ nhận diện `"Vợ/Chồng"`, bỏ rơi con chưa thành niên, cha, mẹ, và con tàn tật không có khả năng lao động.
- **Yêu cầu chỉnh sửa cụ thể:**
  ```python
  # Mở rộng trích xuất toàn bộ diện bảo vệ theo Điều 644 BLDS
  dieu_644_candidates = []
  for thanh_vien in slots.hang_1_thanh_vien:
      # 1. Cha, Mẹ, Vợ, Chồng luôn thuộc diện Điều 644
      if any(role in thanh_vien for role in ["Cha", "Mẹ", "Bố", "Vợ", "Chồng"]):
          dieu_644_candidates.append(thanh_vien)
      # 2. Con: Kiểm tra tuổi chưa thành niên (< 18) hoặc tàn tật
      elif "Con" in thanh_vien:
          if slots.con_chua_thanh_nien or "chưa thành niên" in text_lower or "tàn tật" in text_lower:
              dieu_644_candidates.append(thanh_vien)

  # Lọc những người không được hưởng di chúc hoặc hưởng ít hơn 2/3 suất theo luật
  slots.nguoi_bao_ve_644 = [
      p for p in dieu_644_candidates if p not in slots.nguoi_huong_di_chuc
  ]
  ```
- **Tiêu chí nghiệm thu:** Đề thi có mẹ già và con 10 tuổi không có tên trong di chúc được tự động bảo vệ và tính đủ 2/3 suất theo luật định.

---

### E2. Chuẩn Hóa Công Thức Tính Di Sản Ròng (Khắc phục sai số 28.5%)
- **File & Dòng:** `engine/app/services/two_pass_engine.py:69-83`.
- **Bản chất lỗi:** `max(found_amounts)` triệt tiêu tài sản riêng khi có tài sản chung; bỏ qua nợ nghĩa vụ tài sản.
- **Yêu cầu chỉnh sửa cụ thể:**
  1. Trích xuất độc lập 3 trường số học bằng các mẫu Regex riêng biệt:
     - `tai_san_chung`: Tìm các cụm từ "tài sản chung", "khối tài sản chung của vợ chồng".
     - `tai_san_rieng`: Tìm các cụm từ "tài sản riêng", "được tặng cho riêng", "thừa kế riêng".
     - `nghia_vu_tai_san`: Tìm các cụm từ "nợ", "mai táng phí", "nghĩa vụ tài sản".
  2. Áp dụng công thức chuẩn mực tại dòng 83:
     ```python
     phan_trong_tai_san_chung = (slots.tai_san_chung / 2.0) if slots.co_vo_chong else slots.tai_san_chung
     slots.di_san_thuc_te = phan_trong_tai_san_chung + slots.tai_san_rieng - slots.nghia_vu_tai_san
     ```
- **Tiêu chí nghiệm thu:** Bài toán có 1 tỷ chung, 400 triệu riêng, 200 triệu nợ tính ra di sản chính xác `700,000,000 VNĐ` thay vì `500,000,000 VNĐ`.

---

### E3. Bổ Sung Phòng Vệ `ZeroDivisionError` Trong Two-Pass Engine
- **File & Dòng:** `engine/app/services/two_pass_engine.py:137`.
- **Bản chất lỗi:** Phép chia mặc định `di_san / slots.hang_1_so_nguoi` chạy ngay cả khi số người thừa kế bằng 0.
- **Yêu cầu chỉnh sửa cụ thể:**
  ```python
  default_suat = (di_san / slots.hang_1_so_nguoi) if slots.hang_1_so_nguoi > 0 else 0.0
  suat_luat = vars_dict.get("suat_luat", default_suat)
  ```
- **Tiêu chí nghiệm thu:** `reproducers/test_reproduce_reasoning_solvers.py::test_reproduce_e3_zero_division_error_zero_heirs` chạy thành công, không phát sinh ngoại lệ chia cho 0.

---

### E4 & E6. Khắc Phục Lỗ Hổng DoS Lũy Thừa & Giới Hạn Đệ Quy AST Sandbox
- **File & Dòng:** `engine/app/services/ast_sandbox.py:24, 48-115`.
- **Bản chất lỗi:** Cho phép `ast.Pow` tùy tiện khiến `2**1000000` làm đơ CPU; duyệt cây đệ quy không giới hạn độ sâu làm tràn stack `RecursionError`.
- **Yêu cầu chỉnh sửa cụ thể:**
  1. Định nghĩa hàm lũy thừa an toàn:
     ```python
     def safe_pow(base, exp):
         if abs(base) > 1000000 or exp > 100 or exp < -100:
             raise ValueError("Số mũ hoặc cơ số vượt quá giới hạn an toàn AST (max exp=100)")
         return operator.pow(base, exp)

     SAFE_OPERATORS[ast.Pow] = safe_pow
     ```
  2. Bổ sung tham số độ sâu duyệt cây:
     ```python
     def _safe_eval_ast_node(self, node, env, depth=0):
         if depth > 50:
             raise ValueError("Biểu thức AST lồng quá sâu (vượt quá 50 cấp)")
         # truyền depth + 1 vào các lời gọi đệ quy con
     ```
- **Tiêu chí nghiệm thu:** Biểu thức `bomb = 2**1000000` bị chặn trong vòng 0.001s với thông báo lỗi an toàn; biểu thức lồng sâu 1000 cấp bị từ chối gọn gàng.

---

### E5. Hỗ Trợ Đầy Đủ Cú Pháp Hợp Lệ Trong AST Sandbox
- **File & Dòng:** `engine/app/services/ast_sandbox.py:48-147`.
- **Bản chất lỗi:** Khước từ `Subscript` (`x[0]`), nuốt mất `AugAssign` (`x += 1`), từ chối `BoolOp` (`and`, `or`), `Not`, `In`, và gán tuple.
- **Yêu cầu chỉnh sửa cụ thể:**
  - Hỗ trợ `ast.Subscript`: Cho phép truy cập index nếu đối tượng là `list`, `tuple`, `dict` và index là kiểu hợp lệ.
  - Hỗ trợ `ast.AugAssign`: Xử lý phép toán và cập nhật giá trị biến trong `env`.
  - Hỗ trợ `ast.BoolOp`, `ast.UnaryOp (Not)`, `ast.Compare (In)`.
  - Hỗ trợ gán tuple: Khi target là `ast.Tuple`, giải nén và gán tương ứng từng biến.
- **Tiêu chí nghiệm thu:** Khối mã PAL có `arr = [10, 20]; total += arr[0]` thực thi chính xác trong sandbox.

---

### E7 & E8. Sửa Lỗi Đảo Ngược Lỗi Vô Ý & Cắt Cụt Chuỗi Trong Guardrail
- **File & Dòng:** `engine/app/core/guardrail.py:230-256`.
- **Bản chất lỗi:** Tự động tiêm nội dung "cố ý trực tiếp, giải tỏa mâu thuẫn cá nhân" vào lỗi vô ý; regex lookahead tham lam cắt sạch phần sau câu trả lời.
- **Yêu cầu chỉnh sửa cụ thể:**
  1. Bỏ toàn bộ việc gán ghép văn bản định kiến. Phân tách chuẩn mực theo Điều 11 BLHS 2015:
     - Nếu lỗi vô ý:
       - *Lý trí:* Chủ thể không thấy trước hành vi của mình có thể gây ra hậu quả nguy hại cho xã hội, mặc dù phải thấy trước và có thể thấy trước (Vô ý do cẩu thả); hoặc thấy trước nhưng cho rằng hậu quả sẽ không xảy ra hoặc có thể ngăn ngừa được (Vô ý vì quá tự tin).
       - *Ý chí:* Không mong muốn hậu quả xảy ra.
  2. Bỏ Regex `r"(?=(\*?\s*Mặt chủ thể:|\Z))"`. Thay bằng phương pháp chèn bảo toàn (insert non-destructive): tìm vị trí bắt đầu đề mục kế tiếp và chèn vào giữa, nếu không thấy thì nối vào cuối phần đang phân tích.
- **Tiêu chí nghiệm thu:** Bài toán bác sĩ vô ý quên gạc y tế giữ nguyên bản chất lỗi vô ý; cấu trúc 3 phần (VPPL, 4 Mặt cấu thành, Phân loại) giữ đầy đủ 100% nội dung.

---

### E9. Xây Dựng Bộ Giải Độ Tuổi Chịu TNHS (`CRIMINAL_AGE`)
- **File & Dòng:** Tạo mới `engine/app/services/solvers/criminal_age_solver.py`, đăng ký tại `engine/app/services/model_registry.py:89-99`.
- **Bản chất lỗi:** Hoàn toàn thiếu vắng bộ định tuyến và solver cho dạng bài này, vi phạm chuẩn Barem DUT (Mục 4.3 trong `AGENTS.md`).
- **Yêu cầu chỉnh sửa cụ thể:**
  1. Thêm archetype `CRIMINAL_AGE` vào `detect_archetype`:
     ```python
     if any(w in q_lower for w in ["sinh ngày", "tuổi chịu trách nhiệm hình sự", "chịu tnhs", "bao nhiêu tuổi"]):
         return "CRIMINAL_AGE"
     ```
  2. Cài đặt thuật toán đối chiếu 3 bước chuẩn Barem ĐHBK:
     - *Bước 1: Tính tuổi chính xác đến ngày* (Ngày phạm tội - Ngày sinh).
     - *Bước 2: Phân loại tội phạm theo Điều 9 BLHS* (Ít nghiêm trọng, Nghiêm trọng, Rất nghiêm trọng, Đặc biệt nghiêm trọng).
     - *Bước 3: Đối chiếu Điều 12 BLHS*:
       - Từ đủ 14 đến dưới 16 tuổi: Chỉ chịu TNHS về tội rất nghiêm trọng hoặc đặc biệt nghiêm trọng thuộc các tội danh liệt kê tại Khoản 2 Điều 12.
       - Từ đủ 16 tuổi trở lên: Chịu TNHS về mọi tội phạm.
- **Tiêu chí nghiệm thu:** Tình huống thiếu niên 15 tuổi phạm tội trộm cắp thông thường kết luận chính xác KHÔNG phải chịu TNHS; phạm tội giết người kết luận PHẢI chịu TNHS.

---

### E10 & E11. Hoàn Thiện Solver Đúng/Sai & Tái Sử Dụng Prompt Templates
- **File & Dòng:** `engine/app/services/model_registry.py:92-93, 158`, `engine/app/core/prompt_templates.py`.
- **Bản chất lỗi:** Phân loại Đúng/Sai chỉ qua từ khóa mong manh; `prompt_templates.py` là dead code 100%.
- **Yêu cầu chỉnh sửa cụ thể:**
  1. Import và sử dụng tập trung các template từ `prompt_templates.py`.
  2. Bổ sung regex nhận diện các câu hỏi nhận định lý thuyết (ví dụ: bắt đầu bằng "Nhận định sau...", "Khẳng định rằng...").
  3. Bắt buộc mô hình hoặc bộ quy tắc xuất ra kết luận dứt khoát tại dòng 1: `ĐÚNG.` hoặc `SAI.` trước khi lập luận lý thuyết.
- **Tiêu chí nghiệm thu:** Xóa bỏ dead code; kiểm thử Đúng/Sai đánh giá kết luận thực tế của hệ thống thay vì chuỗi trong prompt.

---

# 4. CHỈ ĐIỂM & YÊU CẦU CHỈNH SỬA BACKEND API & MODEL SERVING (A1 – A7)

### A1. Sửa Lỗi Cấu Hình CORS Xung Đột
- **File & Dòng:** `engine/app/main.py:45-51`.
- **Bản chất lỗi:** `allow_origins=["*"]` đi kèm `allow_credentials=True` vi phạm W3C RFC 6454 khiến trình duyệt chặn toàn bộ request từ SPA.
- **Yêu cầu chỉnh sửa cụ thể:**
  ```python
  # Thay thế origins wildcard bằng danh sách URL cụ thể của Frontend
  ALLOWED_ORIGINS = [
      "http://localhost:5173",
      "http://127.0.0.1:5173",
      "http://localhost:3000",
      "http://127.0.0.1:3000",
  ]
  app.add_middleware(
      CORSMiddleware,
      allow_origins=ALLOWED_ORIGINS,
      allow_credentials=True,
      allow_methods=["*"],
      allow_headers=["*"],
  )
  ```
- **Tiêu chí nghiệm thu:** Trình duyệt Chrome/Edge gửi request có kèm credentials từ `http://localhost:5173` nhận được header `Access-Control-Allow-Origin: http://localhost:5173`, không bị chặn CORS.

---

### A2. Giải Phóng Async Event Loop Khỏi Tác Vụ Đồng Bộ Nặng
- **File & Dòng:** `engine/app/api/v1/endpoints/model.py:48-61`, `engine/app/services/daemon_manager.py:79-135`.
- **Bản chất lỗi:** Gọi `daemon_manager.switch_model` chứa vòng lặp `time.sleep(0.5)` 15s trực tiếp trong `async def` làm đóng băng toàn bộ máy chủ.
- **Yêu cầu chỉnh sửa cụ thể:**
  ```python
  import asyncio

  @router.post("/switch")
  async def switch_model(request: ModelSwitchRequest):
      # Đẩy tác vụ đồng bộ nặng sang worker threadpool riêng
      result = await asyncio.to_thread(daemon_manager.switch_model, request.model_type)
      return result
  ```
- **Tiêu chí nghiệm thu:** Trong khi API đang thực hiện chuyển đổi mô hình, endpoint `/api/v1/health` vẫn phản hồi HTTP 200 trong vòng < 15ms.

---

### A3. Chấm Dứt Hành Vi Đánh Tráo Mô Hình 7B (Model Masquerade)
- **File & Dòng:** `engine/app/services/daemon_manager.py:42-48`, `engine/app/api/v1/endpoints/model.py:55-60`.
- **Bản chất lỗi:** Không có tệp 7B nhưng âm thầm trả về tệp 3B kèm thông báo "Chuyển sang 7B thành công".
- **Yêu cầu chỉnh sửa cụ thể:**
  ```python
  if model_type == "7b":
      if not DEFAULT_7B_MODEL.exists():
          raise HTTPException(
              status_code=404,
              detail="Mô hình 7B (qwen2.5-7b-vietlaw-q4_k_m.gguf) chưa được cài đặt trên máy chủ. Vui lòng tải mô hình trước khi chuyển đổi."
          )
      return DEFAULT_7B_MODEL
  ```
- **Tiêu chí nghiệm thu:** Gọi switch sang 7B khi chưa có file trả về mã lỗi HTTP 404 minh bạch, tuyệt đối không ngụy tạo kết quả thành công.

---

### A4. Quét & Terminate Zombie Daemon Chiếm Port 8088
- **File & Dòng:** `engine/app/services/daemon_manager.py:84-88, 136-148`.
- **Bản chất lỗi:** Chỉ kiểm tra `if self.process:`, bỏ qua các tiến trình `llama-server.exe` chạy độc lập ngoài port 8088.
- **Yêu cầu chỉnh sửa cụ thể:**
  ```python
  import psutil

  def terminate_port_occupant(port: int = 8088):
      for conn in psutil.net_connections():
          if conn.laddr.port == port and conn.status == psutil.CONN_LISTEN:
              try:
                  proc = psutil.Process(conn.pid)
                  logger.info(f"Phát hiện tiến trình chiếm port {port} (PID {conn.pid}), tiến hành tắt...")
                  proc.terminate()
                  proc.wait(timeout=5)
              except Exception as e:
                  logger.error(f"Lỗi khi dừng tiến trình PID {conn.pid}: {e}")
  ```
- **Tiêu chí nghiệm thu:** Khi có tiến trình ngoài chiếm port 8088, backend tắt thành công và khởi động tiến trình mới đúng cấu hình.

---

### A5. Áp Dụng TTL & LRU Cho SessionBuffer Tránh Rò Rỉ RAM
- **File & Dòng:** `engine/app/services/model_registry.py:47-76`.
- **Bản chất lỗi:** `self.sessions: dict` tăng trưởng vô hạn, mỗi lần F5 tạo thêm session mới làm tràn RAM.
- **Yêu cầu chỉnh sửa cụ thể:**
  ```python
  from collections import OrderedDict
  import time

  class SessionBuffer:
      def __init__(self, max_sessions: int = 500, ttl_seconds: int = 3600):
          self.sessions = OrderedDict() # session_id -> {"history": [...], "last_active": timestamp}
          self.max_sessions = max_sessions
          self.ttl_seconds = ttl_seconds

      def add_message(self, session_id: str, role: str, content: str):
          self.cleanup_expired()
          if session_id in self.sessions:
              self.sessions.move_to_end(session_id)
          elif len(self.sessions) >= self.max_sessions:
              self.sessions.popitem(last=False) # Xóa session cũ nhất
          # Cập nhật tin nhắn và last_active...
  ```
- **Tiêu chí nghiệm thu:** Tạo liên tục 1000 sessions; bộ nhớ của `SessionBuffer` duy trì cố định dưới ngưỡng 500 sessions.

---

### A6 & A7. Xử Lý Phân Mảnh Thẻ `<think>` & Reset Luồng Tiếng Trung Trong SSE
- **File & Dòng:** `engine/app/services/model_registry.py:353-380, 413-437`.
- **Bản chất lỗi:** Token cắt ngang thẻ đóng `</think>` làm mất lời giải; ngắt stream tiếng Trung nhưng không xóa token rác.
- **Yêu cầu chỉnh sửa cụ thể:**
  1. Sử dụng Sliding Character Buffer (16 ký tự) để kiểm tra thẻ `<think>` và `</think>`, đảm bảo thẻ bị chẻ đôi giữa 2 token chunk vẫn được bắt chính xác.
  2. Khi phát hiện ký tự tiếng Trung:
     ```python
     if has_chinese_char:
         # Gửi ngay event reset để frontend xóa sạch các token tiếng Trung đã stream
         yield f"data: {json.dumps({'type': 'control', 'action': 'reset', 'reason': 'foreign_language_detected'})}\n\n"
         # Sau đó mới yield nội dung Statutory Fallback
     ```
- **Tiêu chí nghiệm thu:** Stream nhận `</th` và `ink>` tắt đúng trạng thái `in_think`; phát hiện tiếng Trung không để lại rác trên màn hình.

---

# 5. CHỈ ĐIỂM & YÊU CẦU CHỈNH SỬA MLOPS, FRONTEND & TEST INFRASTRUCTURE (A8 – A12)

### A8. Xây Dựng Kịch Bản Đo Kiểm Tải Thực Thụ Trong `engine/load_tests/`
- **File & Vị trí:** Thư mục `engine/load_tests/`.
- **Bản chất lỗi:** Thư mục rỗng 0 bytes, chưa từng đo kiểm tải đồng thời.
- **Yêu cầu chỉnh sửa cụ thể:**
  - Cài đặt tệp `locustfile.py` chuẩn mô phỏng hành vi học viên ĐHBK:
    - 60% truy vấn tìm kiếm điều luật (`GET /api/v1/search?q=...`).
    - 30% gửi câu hỏi giải bài tập (`POST /api/v1/chat/stream`).
    - 10% kiểm tra trạng thái sức khỏe (`GET /api/v1/health`).
  - Viết kịch bản chạy tải tự động `run_load_test.bat` với các mức: 10, 25, 50 người dùng đồng thời.
- **Tiêu chí nghiệm thu:** Chạy kịch bản Locust với 20 người dùng đồng thời trong 2 phút; đo được P95 Latency và tỷ lệ lỗi HTTP < 0.5%.

---

### A9 & A10. Tối Ưu Tốc Độ Test Suite & Xóa Bỏ Test Assertion Rỗng
- **File & Dòng:** `engine/tests/test_model_registry_and_api.py:43-72`, `engine/tests/test_hybrid_retrieval.py:91-95`.
- **Bản chất lỗi:** Chạy inference CPU thật làm test tốn 82s; bọc assert trong `if dense_embeddings is not None:` che giấu lỗi vắng bóng vector index.
- **Yêu cầu chỉnh sửa cụ thể:**
  1. Trong unit test, sử dụng `unittest.mock.patch` để mock hàm `_query_gguf_server`, trả về kết quả giả lập tức thì để kiểm tra logic định tuyến, phân tích slot và guardrail trong < 2 giây.
  2. Trong `test_hybrid_retrieval.py`, bỏ lệnh `if` bao che:
     ```python
     def test_dense_embeddings_availability(hybrid_retriever):
         assert hybrid_retriever.dense_embeddings is not None, "Dense embeddings index chưa được khởi tạo!"
         assert hybrid_retriever.dense_embeddings.shape[0] == len(hybrid_retriever.articles)
     ```
- **Tiêu chí nghiệm thu:** Toàn bộ test suite `engine/tests/` chạy hoàn tất trong vòng dưới 10 giây (giảm từ 82 giây).

---

### A11. Thay Thế Đồ Thị Loss Hàm Số & Benchmark Gán Cứng Bằng Log Thật
- **File & Dòng:** `academic_governance/scripts/generate_kaggle_notebooks.py:499-514, 616-628`, `academic_governance/scripts/train_qwen7b_kaggle.py`.
- **Bản chất lỗi:** Vẽ loss bằng công thức nhân tạo `np.exp(-steps/45)`; bảng benchmark gán cứng số liệu thủ công.
- **Yêu cầu chỉnh sửa cụ thể:**
  1. Trong notebook huấn luyện, trích xuất dữ liệu loss trực tiếp từ đối tượng `trainer.state.log_history`:
     ```python
     train_steps = [entry['step'] for entry in trainer.state.log_history if 'loss' in entry]
     train_losses = [entry['loss'] for entry in trainer.state.log_history if 'loss' in entry]
     plt.plot(train_steps, train_losses, label="Thực Nghiệm Training Loss")
     ```
  2. Viết script đánh giá tự động `academic_governance/scripts/eval_benchmark_holdout.py` chạy trên tập 100 câu test độc lập, tính toán tự động Accuracy, Precision, Recall và xuất bảng kết quả khoa học khách quan.
- **Tiêu chí nghiệm thu:** Không còn bất kỳ công thức `np.exp()` giả lập loss nào trong mã nguồn sinh notebook.

---

### A12. Khắc Phục Re-render Thrashing & Bổ Sung Error Boundary
- **File & Dòng:** `engine/frontend/src/components/ChatView.jsx:133-146, 249`, `engine/frontend/src/App.jsx`.
- **Bản chất lỗi:** Re-render 600 lần/câu do cập nhật state trên từng token SSE; thiếu ErrorBoundary làm trắng màn hình khi gặp lỗi telemetry.
- **Yêu cầu chỉnh sửa cụ thể:**
  1. Tạo component `engine/frontend/src/components/ErrorBoundary.jsx` và bọc toàn bộ ứng dụng trong `App.jsx`.
  2. Áp dụng buffer throttle 50ms trong `ChatView.jsx`:
     ```javascript
     // Gom các token streaming trong buffer và chỉ kích hoạt setState sau mỗi 50ms
     const tokenBufferRef = useRef("");
     const throttleTimerRef = useRef(null);

     const flushTokenBuffer = () => {
       if (tokenBufferRef.current) {
         setMessages(prev => updateLastMessage(prev, tokenBufferRef.current));
         tokenBufferRef.current = "";
       }
     };
     ```
  3. Phòng vệ truy cập telemetry: `msg.telemetry?.guardrail?.precision != null ? (msg.telemetry.guardrail.precision * 100).toFixed(1) : "N/A"`.
- **Tiêu chí nghiệm thu:** Số lần re-render trong quá trình streaming giảm từ 600 lần xuống dưới 20 lần; giao diện không bị sập trắng khi backend trả về telemetry rỗng.

---

# 6. THỨ TỰ ƯU TIÊN TRIỂN KHAI & QUY TRÌNH KIỂM THỬ TDD

Nhằm đảm bảo tuân thủ nghiêm ngặt **The Iron Law (NEXUS Governance)**:
- **Nguyên tắc nhánh:** Tạo nhánh riêng `git checkout -b task/hardening-phase1` trước khi can thiệp.
- **Quy trình kiểm thử TDD:** Với mỗi khiếm khuyết được chỉnh sửa, chạy kịch bản reproducer tương ứng để xác nhận lỗi đã được khắc phục hoàn toàn.

### Lộ trình 3 Đợt Sửa Chữa (3 Pull Requests):
1. **Đợt 1 (PR 1 - Khẩn cấp trong 48h):**
   - Khắc phục các lỗi sập hệ thống và bảo mật: D7 (Integer Overflow), D8 (top_k leak), E3 (ZeroDivision), E4 (Pow DoS), A1 (CORS), A2 (Async Event Loop), A3 (7B Masquerade), D4 (Bổ sung 41 điều luật).
   - Đo kiểm: 8 bài test reproducer tương ứng chuyển trạng thái từ `[REPRODUCED]` sang `[FIXED / RESOLVED]`.
2. **Đợt 2 (PR 2 - Chuẩn hóa Barem DUT trong 5 ngày):**
   - Khắc phục các lỗi nghiệp vụ pháp lý: E1 (Điều 644), E2 (Sai lệch 28.5% di sản), E7 (Lỗi vô ý), E9 (Phát triển CriminalAgeSolver), A5 (SessionBuffer TTL), A6/A7 (SSE streaming).
   - Đo kiểm: 10 bài test solver và backend vượt qua 100% tiêu chí Barem ĐHBK.
3. **Đợt 3 (PR 3 - Tối ưu MLOps, Frontend & Hạ tầng trong 7 ngày):**
   - Hoàn thiện: D1/D2 (FTS5 / FAISS chuẩn), A8 (Load test Locust), A9/A10 (Tối ưu unit tests), A11 (Telemetry loss thật), A12 (Throttle React UI & ErrorBoundary).
   - Đo kiểm: Chạy toàn bộ 25 bài test reproducer + 63 unit test gốc với thời gian < 15 giây; chịu tải 50 VUs ổn định.

---
*Báo cáo được khởi tạo và lưu trữ theo Quy chuẩn Nghiên cứu & Phát triển DUT PBL6.*
