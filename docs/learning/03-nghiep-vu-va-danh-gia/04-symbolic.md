# Bài 4 · Two-Pass Symbolic & Bounded Self-Repair

**Thời lượng:** 10–15 phút · **Mục tiêu:** Hiểu tại sao tách tính toán khỏi LLM bằng `Fraction`/Hamilton, cách thiết kế Bounded 1-Turn Self-Repair và giới hạn của regex slot extractor.

## 1. Bản chất kỹ thuật & Sơ đồ trực quan

LLM rất giỏi diễn đạt tiếng Việt nhưng yếu số học phân số và dễ bịa điều luật. Cloud V2 khóa hai điểm yếu này bằng 2 cơ chế:

1. **Two-Pass Symbolic (`CIVIL_INHERIT` & `CRIMINAL_AGE`):**
   - Dùng `fractions.Fraction` (số hữu tỉ chính xác tuyệt đối, không dùng `float` tránh sai số `0.333333`) + thuật toán **Largest Remainder (Hamilton)** khi làm tròn về VNĐ để tổng các phần chia luôn bằng đúng di sản ròng $E$.
   - Với `CRIMINAL_AGE`, kiểm tra chéo tuổi tại thời điểm phạm tội với Điều 9 (mức cao nhất của khung) và danh mục khoản 2 Điều 12 BLHS 2015. Thiếu khoản/khung → ép `clarification`.
2. **Corpus Expansion + Bounded 1-Turn Self-Repair ([symbolic_bridge.py](../../../VietLawAssist_Cloud_V2/backend/symbolic_bridge.py), [app.py](../../../VietLawAssist_Cloud_V2/backend/app.py)):**
   - Nếu LLM trích điều luật **có thật và đang hiệu lực trong `vietlaw_v2.db`** dù nằm ngoài top-5 → ghi nhận `CORPUS_VERIFIED_EXPANDED` và đính kèm vào `provenance.expanded_evidence`.
   - Nếu trích điều không tồn tại / mơ hồ / mâu thuẫn Điều 644 → hệ thống ép **tối đa 1 lượt tự sửa**. Vẫn sai → hạ về `fallback` (`evidence_only`).

## 2. Bằng chứng thật từ M4 (Qwen 7B)

- **Thành công (`BLIND_INH_03` & `BLIND_QPPL_01`):** `BLIND_INH_03` chia thế vị `400tr / 400tr / 200tr / 200tr` khớp tuyệt đối; `BLIND_QPPL_01` được Self-Repair cứu từ bản nháp lỗi sang `llm_repaired` (**9/10**). `BLIND_AGE_01..05` đạt **5/5**.
- **Giới hạn thật:**
  - Trên `blind_eval_40`, 3/4 ca thừa kế có thể giải (`BLIND_INH_01, 02, 05`) đi vào `clarification` vì regex trích slot chưa hiểu các cách diễn đạt mới.
  - Guardrail chỉ kiểm **danh tính điều luật tồn tại**, chưa kiểm được lỗi **chọn nhầm tội danh có thật** (`BLIND_VPPL_01`: chọn `Điều 138` thay vì `Điều 134`).

## 3. Thực hành 1 lệnh

```powershell
.\.venv\Scripts\python.exe docs/learning/scripts/run_lab.py --lab 4
```

**Bài tập đổi 1 biến:** Sửa một câu hỏi thử trong `run_lab.py` (hoặc Python inline) từ `"không để lại di chúc"` thành `"lập di chúc cho bạn toàn bộ di sản"` với vợ và con chưa thành niên, rồi quan sát `art_644_applied` và `allocations`.

## 4. Câu hỏi tự vấn (Phỏng vấn & Bảo vệ PBL6)

1. Tại sao dùng `Fraction` + Hamilton Largest Remainder thay vì `round(amount, 0)` cho từng người hưởng thừa kế?
2. Tại sao giới hạn Self-Repair đúng **1 lượt** (bounded) thay vì vòng lặp sửa vô hạn?
3. Nếu một bài giải trích đúng `Điều 138 BLHS` (có thật trong DB) cho hành vi cố ý gây thương tích (`Điều 134`), tầng nào bắt được và tầng nào không bắt được?
