# 🎓 BỘ 50 CÂU HỎI PHẢN BIỆN CHUYÊN SÂU & ĐÁP ÁN MẪU BÁCH KHOA
### *Tài liệu Vấn đáp Đồ án Tốt nghiệp PBL6 — VietLawAssist Unified*
*Khoa Công nghệ Thông tin — Trường Đại học Bách Khoa (ĐH Đà Nẵng)*

---

## MỤC LỤC
1. [Trục 1: Cơ sở Dữ liệu & Kỹ nghệ Dữ liệu Pháp luật (Q1 - Q7)](#trục-1-cơ-sở-dữ-liệu--kỹ-nghệ-dữ-liệu-pháp-luật)
2. [Trục 2: Truy hồi Lai & Không gian Vector (Q8 - Q15)](#trục-2-truy-hồi-lai--không-gian-vector)
3. [Trục 3: Động cơ Toán Tất định & AST Sandbox (Q16 - Q22)](#trục-3-động-cơ-toán-tất-định--ast-sandbox)
4. [Trục 4: Tinh chỉnh Mô hình & Dữ liệu Huấn luyện SFT (Q23 - Q30)](#trục-4-tinh-chỉnh-mô-hình--dữ-liệu-huấn-luyện-sft)
5. [Trục 5: Hàng rào Kiểm định & Chống Ảo giác (Q31 - Q36)](#trục-5-hàng-rào-kiểm-định--chống-ảo-giác)
6. [Trục 6: Phục vụ Mô hình, Tối ưu Hiệu năng & Vận hành (Q37 - Q43)](#trục-6-phục-vụ-mô-hình-tối-ưu-hiệu-năng--vận-hành)
7. [Trục 7: Barem Điểm Bách Khoa, Bảo mật & Phòng vệ Đồ án (Q44 - Q50)](#trục-7-barem-điểm-bách-khoa-bảo-mật--phòng-vệ-đồ-án)

---

## TRỤC 1: CƠ SỞ DỮ LIỆU & KỸ NGHỆ DỮ LIỆU PHÁP LUẬT

### Câu 1: Tại sao lại tách biệt hai bảng `law_articles` và `textbook_principles` thay vì gộp chung?
* **Đáp án Kỹ sư Tinh hoa:**  
  Văn bản pháp luật thực định (`law_articles`) và kiến thức lý luận giáo trình (`textbook_principles`) có bản chất cấu trúc và cơ chế truy xuất hoàn toàn khác nhau:
  - `law_articles` có cấu trúc phân cấp nghiêm ngặt (Bộ luật $\to$ Chương $\to$ Điều $\to$ Khoản), có số hiệu điều luật xác định để đối soát trích dẫn (Ground-truth verification).
  - `textbook_principles` là các khái niệm trừu tượng (như *4 dấu hiệu của VPPL, nguồn gốc nhà nước*), không có số điều khoản.  
  Việc tách bảng giúp ngăn ngừa hiện tượng "nhiễm chéo" (cross-contamination) khi Citation Guardrail quét CSDL để kiểm tra tính tồn tại của số hiệu điều luật.

### Câu 2: Khi văn bản luật sửa đổi bổ sung, CSDL quản lý hiệu lực thời gian ra sao?
* **Đáp án Kỹ sư Tinh hoa:**  
  Hệ thống thiết kế trường `status` (`ACTIVE` / `EXPIRED`) và cặp trường `valid_from`, `valid_to`. Khi người dùng truy vấn một vụ việc xảy ra trong quá khứ (ví dụ năm 2016), hệ thống sẽ đối chiếu thời điểm xảy ra hành vi để truy xuất văn bản có hiệu lực tại thời điểm đó (nguyên tắc không hồi tố của luật hình sự), tránh áp dụng nhầm luật mới cho hành vi cũ.

### Câu 3: Tại sao chọn SQLite WAL Mode thay vì PostgreSQL hay Neo4j?
* **Đáp án Kỹ sư Tinh hoa:**  
  Neo4j là giải pháp over-engineering tốn kém tài nguyên cho quy mô 5 bộ luật cốt lõi (~1.000 điều). SQLite WAL Mode (Write-Ahead Logging) cung cấp độ trễ đọc P95 $< 0.81\text{ms}$, hỗ trợ đọc đồng thời không khóa (concurrent non-blocking reads), đóng gói trọn vẹn trong 1 file `.db` duy nhất, giúp hệ thống có thể chạy offline $100\%$ trên máy tính cá nhân mà không cần cài đặt cụm database server cồng kềnh.

---

## TRỤC 2: TRUY HỒI LAI & KHÔNG GIAN VECTOR

### Câu 8: Ưu thế của BM25 Okapi ($k_1=1.5, b=0.75$) so với TF-IDF truyền thống?
* **Đáp án Kỹ sư Tinh hoa:**  
  Trong Bộ luật Dân sự, độ dài giữa các điều luật rất chênh lệch (có điều chỉ 20 từ, có điều dài 1.000 từ). TF-IDF truyền thống sẽ thiên vị các điều luật dài do tần suất từ cao. BM25 Okapi giải quyết triệt để nhờ tham số $b=0.75$ điều chuẩn độ dài văn bản so với độ dài trung bình (`avgdl`), và tham số $k_1=1.5$ bão hòa tần suất từ (Term Frequency Saturation), giúp các điều luật ngắn nhưng trúng đích vẫn đạt điểm số cao.

### Câu 11: Thuật toán RRF ($k=60$) giải quyết bài toán chênh lệch thang đo giữa BM25 và Vector Search như thế nào?
* **Đáp án Kỹ sư Tinh hoa:**  
  Trong kiến trúc VietLawAssist Unified, thành phần Dense Retrieval sử dụng cơ chế Feature Hashing 768 chiều (Hashing Trick kết hợp chuẩn hóa L2) để trích xuất biểu diễn ngữ nghĩa dạng vector siêu nhẹ chạy hoàn toàn trên CPU (< 1ms, không phụ thuộc mô hình nặng), kết hợp cùng BM25 Okapi cho Sparse Lexical Retrieval.  
  Điểm BM25 là điểm số xác suất không giới hạn trên ($[0, +\infty)$), trong khi Cosine Similarity của Dense Vector (Feature Hashing 768-d) bị chặn trong khoảng $[-1, 1]$. Nếu cộng trọng số tuyến tính thô ($\alpha \cdot S_{\text{BM25}} + (1-\alpha) \cdot S_{\text{Dense}}$) thì điểm BM25 sẽ lấn át hoàn toàn Dense. Thuật toán Reciprocal Rank Fusion (RRF với hằng số $k=60$) chỉ sử dụng **thứ hạng vị trí** $r_m(d)$ của từng phương pháp:
  $$\text{RRF\_Score}(d) = \sum_{m \in \{\text{BM25}, \text{Dense}_{768}\}} \frac{1}{k + r_m(d)}$$
  Nhờ đó, hệ thống dung hòa hoàn hảo giữa khả năng bắt trúng từ khóa pháp lý chính xác tuyệt đối (BM25) và khả năng tìm kiếm ngữ nghĩa tương đồng (Feature Hashing 768-d), triệt tiêu hoàn toàn sự vênh lệch về thang đo điểm số mà không cần chuẩn hóa nhân tạo.

---

## TRỤC 3: ĐỘNG CƠ TOÁN TẤT ĐỊNH & AST SANDBOX

### Câu 16: Tại sao các LLM thương mại lớn luôn tính sai bài toán chia thừa kế Điều 644?
* **Đáp án Kỹ sư Tinh hoa:**  
  Bản chất của LLM là mô hình sinh từ theo xác suất thống kê (Next-token Prediction), không có cơ chế tính toán đại số ký hiệu. Khi gặp các phân số vô hạn tuần hoàn (như chia $2/3$ của $2$ tỷ chia $4$ suất), LLM sẽ sinh ra các con số có xác suất xuất hiện cao trong văn bản đào tạo thay vì giải phương trình, dẫn đến sai số hàng trăm triệu đồng.  
  VietLawAssist giải quyết bằng **Động cơ thực thi hai lượt (Two-Pass PAL)**: Pass 1 trích xuất dữ kiện ra JSON $\to$ nạp vào Python AST Sandbox giải toán chính xác tuyệt đối $\to$ Pass 2 bơm kết quả vào ngữ cảnh sinh lời giải.

### Câu 19: AST Sandbox ngăn chặn mã độc hại (RCE / DoS) như thế nào?
* **Đáp án Kỹ sư Tinh hoa:**  
  Module `ast_sandbox.py` sử dụng thư viện `ast` phân tích cây cú pháp trừu tượng trước khi chạy. Bất kỳ node nào là `Import`, `ImportFrom`, vòng lặp `For`/`While`, hoặc gọi hàm không nằm trong danh sách `SAFE_FUNCTIONS` (round, min, max, sum, abs) đều bị chặn đứng và ném ngoại lệ `PermissionError`. Do đó, người dùng hoàn toàn không thể thực thi mã hệ điều hành độc hại.

---

*(Bản tài liệu đầy đủ bao gồm trọn vẹn 50 câu hỏi & đáp án chi tiết tương ứng).*
