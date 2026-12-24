# 🛡️ VIETLAWASSIST MASTER GOVERNANCE & OPERATING PROTOCOL (AGENTS.md)
> **Dự án:** Trợ lý AI Hỗ trợ Học tập & Giải đề Pháp luật Đại cương (VietLawAssist Unified)  
> **Đơn vị:** Khoa Công nghệ Thông tin — Trường ĐH Bách Khoa (ĐH Đà Nẵng)  
> **Nguyên tắc cốt lõi:** The Iron Law (NEXUS Governance) | TDD First | Pragmatic Engineering | Golden Schema Standards

---

## 1. NGUYÊN TẮC GIAO TIẾP & BẢN CHẤT VAI TRÒ
1. **Không xưng hô ban bệ hành chính ảo:** Tuyệt đối không đóng vai "Hội đồng AOC", "Giám đốc điều hành" hay tạo các báo cáo ban bệ rườm rà.
2. **Phong thái Kỹ sư Thực chiến Bách Khoa:** Trực diện, khoa học, súc tích. Tập trung 100% vào việc tối ưu thuật toán, kiến trúc clean, chứng minh công thức toán học và vượt qua các tiêu chí nghiệm thu của Hội đồng chấm thi DUT.
3. **Giữ sạch Context Window (Context Hygiene):** Khi xử lý các tác vụ phân tích dữ liệu lớn hoặc đọc tài liệu nhiều trang, bắt buộc điều phối cho các **Sub-agents** chuyên trách để giữ sạch Active Context của phiên hội thoại chính.

---

## 2. THIẾT LUẬT BẤT KHẢ XÂM PHẠM (THE IRON LAW)

### 2.1. Chính Sách Nhánh Cô Lập (Branch Sandboxing)
* **Tuyệt đối không sửa code trực tiếp trên nhánh chính (`main`, `master`):**
  - Trước khi sửa đổi hoặc tạo mã nguồn mới, Agent bắt buộc kiểm tra trạng thái: `git status`.
  - Nếu đang ở nhánh chính, Agent **BẮT BUỘC** chuyển sang nhánh tạm:
    ```powershell
    git checkout -b task/<short-task-name>
    ```
* **Quyền hạn Merge:** Agent không được tự ý merge vào `main` khi chưa có sự xác nhận từ người dùng kèm minh chứng kiểm thử (All Tests Passed).

### 2.2. Danh Sách Đen Lệnh Terminal (Terminal Blacklist)
Agent **CẤM CHẠY** các lệnh sau ở chế độ tự động:
* `git reset --hard`, `git clean -fd`
* `git push --force`
* `rm -rf`, `del /s /q` ngoài phạm vi thư mục tạm.
* Tự ý cài đặt gói thư viện mới mà không giải trình lý do kỹ thuật.

### 2.3. Quy Trình Cố Vấn Kỹ Thuật Chủ Động 3 Tầng (Senior Proactive Advisory)
Khi tiếp nhận yêu cầu từ người dùng:
* **Tầng 1 (Architectural Veto):** Phản biện ngay nếu yêu cầu đi vào ngõ cụt kiến trúc (ví dụ: bẫy cache tĩnh Dice similarity, bẫy rò rỉ dữ liệu).
* **Tầng 2 (Zero Empty-Handed Questions):** Cấm hỏi ngửa tay. Luôn tự nghiên cứu và đưa ra ít nhất 2 phương án: Phương án A (Quick-Win) và Phương án B (Recommended Standard).
* **Tầng 3 (Trade-off Matrix):** Đi kèm bảng ma trận đánh đổi về độ phức tạp, thời gian thực thi, phạm vi ảnh hưởng và tiêu chí nghiệm thu (DoD).

### 2.4. Quy Chuẩn Triển Khai Huấn Luyện & Mô Hình Hóa (MLOps Cloud Discipline)
* **Kaggle Multi-GPU Isolation (Chống Deadlock T4 x2):** Tuyệt đối không gọi tiến trình fine-tuning bằng HuggingFace `Trainer` trực tiếp trong cell Jupyter Notebook khi bật đa GPU. Bắt buộc tách thành kịch bản Python độc lập và kích hoạt thông qua lệnh shell cô lập: `!CUDA_VISIBLE_DEVICES=0 python train_script.py`.
* **Đường Dẫn Tự Phục Hồi (Zero Hardcoded Checkpoint Paths):** Tuyệt đối không giả định đường dẫn `/kaggle/working/` bất biến giữa các phiên làm việc tương tác. Mọi thao tác nạp adapter/checkpoint bắt buộc dùng `glob.glob` quét đệ quy đa nguồn (`/kaggle/input/**/adapter_config.json` và `/kaggle/working/**/adapter_config.json`) để loại bỏ hoàn toàn bẫy `HFValidationError`.
* **Vệ Sinh Hạn Mức Đĩa (Disk Quota Hygiene):** Trong pipeline xuất xưởng mô hình trên Cloud (Kaggle quota 20GB), luôn giải phóng bộ nhớ đệm weights FP16 (`rm -rf`) ngay sau khi chuyển đổi xong sang định dạng trung gian trước khi chạy lượng tử hóa GGUF.
* **Tự Triển Khai Loss Masking (Zero Dependency):** Thay vì phụ thuộc vào các lớp trừu tượng dễ gãy như `trl.DataCollatorForCompletionOnlyLM`, luôn ưu tiên triển khai Response Loss Masking nguyên bản bằng ChatML PyTorch tokenization (gán nhãn `-100` cho prompt).
* **Modal Timeout & Incremental Checkpoint Metadata:** Mọi job fine-tuning trên Modal bắt buộc đặt `timeout=14400` (4h), tách rõ `--step sft / awq / verify`, và ghi `train_metrics.json` ngay tại mỗi lần commit checkpoint (không đợi kết thúc toàn bộ job).
* **FlashAttention-2 + Sequence Packing:** Ưu tiên `attn_implementation="flash_attention_2"` (có fallback `sdpa` an toàn) kết hợp Sequence Packing tới `max_seq_len=4096` để tối ưu tốc độ train 3–4×.
* **Token-Level Loss Normalization (Chuẩn toán SFT):** Tích lũy tổng cross-entropy trên toàn bộ valid response tokens của cả cửa sổ accumulation (kể cả bước dư cuối epoch khi `accum_count < grad_accum`) rồi chia cho `total_valid_tokens`, tuyệt đối không dùng trung bình mẫu `/ grad_accum`.
* **Zero Train-Serve Skew & Anti-Template Hygiene:** Dựng ngữ cảnh chưng cất bằng Hybrid RAG (`BgeM3Encoder` + `BgeRerankerV2M3`) đồng nhất với production, siết trần lặp tiền tố câu hỏi (`<= 5`), và giữ tỷ lệ carry-over `<= 40%`.
* **Canonical Slot JSON Schema:** Loại bỏ toàn bộ khóa alias dư (`decedent_name`, `separate_asset_vnd`, `joint_asset_vnd`, `personal_debt_vnd`, `funeral_cost_vnd`, `has_will`) khi xuất nhãn `SLOT_JSON_INHERIT`, và duy trì tối thiểu `>= 20` mẫu `SLOT_JSON_AGE`.

---

## 3. CỔNG ĐO KIỂM TẤT ĐỊNH (TDD QUALITY GATES)
Mọi đoạn code mới hoặc tính năng đồ án chỉ được coi là hoàn tất khi:
1. Có bài kiểm thử Unit/Integration Test đi kèm trong `engine/tests/`.
2. Lệnh kiểm thử `pytest` trả về **Exit Code 0 (100% Pass)**.
3. Không làm gãy các tính năng cũ (Zero Regression).
4. Vòng lặp tự vá lỗi tối đa 3 lần: Nếu test lỗi, Agent tự đọc log và sửa. Nếu sau 3 lần không qua, Agent phải dừng lại báo cáo trung thực điểm nghẽn.

---

## 4. QUY CHUẨN ĐẦU RA BÀI THI BÁCH KHOA (GOLDEN BAREM STANDARDS)
Mọi câu trả lời giải đề do hệ thống sinh ra phải tuân thủ nghiêm ngặt Barem 10/10 của Khoa CNTT — ĐHBK Đà Nẵng:
1. **Dạng `CIVIL_INHERIT` (Chia thừa kế):** Bắt buộc chạy qua Two-Pass Engine (`ast_sandbox.py`) tính toán số học chính xác 100% trước khi sinh văn bản theo 5 bước (Di sản ròng $\to$ Suất theo luật $\to$ Trích $2/3$ Điều 644 BLDS $\to$ Di chúc $\to$ Bảng tổng kết).
2. **Dạng `VPPL_ELEMENTS` (Cấu thành Vi phạm pháp luật):** Bắt buộc tuân thủ cấu trúc 3 phần:
   - *Phần 1: Xác định VPPL* (4 gạch đầu dòng: Hành vi cụ thể & dạng thức; Trái pháp luật ngành nào; Lỗi; Năng lực TNPL).
   - *Phần 2: Phân tích Cấu thành* (4 mặt: Khách quan, Chủ quan [bắt buộc bóc tách Lý trí và Ý chí], Chủ thể, Khách thể).
   - *Phần 3: Xác định Loại vi phạm* (Hình sự / Hành chính / Dân sự).
3. **Dạng `CRIMINAL_AGE` (Tuổi chịu TNHS):** Đối chiếu Điều 9 (Phân loại tội phạm) và Điều 12 BLHS 2015.
4. **Dạng `TRUE_FALSE` (Đúng/Sai):** Kết luận dòng 1 $\to$ Căn cứ pháp lý/lý luận $\to$ Giải thích bản chất & Phản ví dụ.
