# Hồ sơ Kiểm định & Nghiệm thu Local (Cloud V2 · Qwen 7B)

Tài liệu tổng hợp duy nhất về chất lượng thực tế của **VietLawAssist Cloud V2** trên nhánh `task/cloud-v2-local-acceptance` (dựa trên commit gốc `f56d5dd`), phục vụ học tập kỹ thuật và bảo vệ đồ án PBL6.

## 1. Dấu phiên bản & Toàn vẹn hiện vật

| Thành phần | Giá trị / SHA-256 | Ghi chú |
| :--- | :--- | :--- |
| **Corpus Logic (`vietlaw_v2.db`)** | `3ee90b8b8033057eb45965ff51418e8ca57180034bdf677e72801387b744e16a` | 17 văn bản, 263 điều (11 `verified_official`, 252 `curated_unverified`), 1.154 khoản/điểm, 71 đoạn giáo trình, 334 vector BGE-M3 1024-d |
| **Holdout 100 (`holdout_v2.json`)** | `1969db53aa31974736b202688f0af81770c91bd9700adb415843e8c694be6bc1` | Khớp khóa freeze |
| **Blind 40 (`blind_eval_40.json`)** | `de24b400c94127e7f9035b080d698857e7a48c0cc6ec9c83b408db5c1da21622` | 40 câu mới (5×8 modes), max 5-gram Jaccard `0.2973` vs 1.581 mẫu tham chiếu |
| **Model GGUF (M4)** | `qwen2.5-7b-instruct-q4_k_m.gguf` (`local-7b`, `-ngl 17 -c 4096`) | BGE-M3 + `bge-reranker-v2-m3` chạy trên CPU để không tranh VRAM RTX 3050 |

## 2. Kết quả đo thực tế theo 5 cổng (Zero-Sycophancy)

| Cổng | Kết quả đo thật | Mục tiêu | Trạng thái | Bằng chứng |
| :--- | :--- | :---: | :---: | :--- |
| **1. Kiểm thử tự động** | `218 passed` (Cloud V2 + `test_cloud_v2_*`), `tsc` & `vite build` exit `0` | Exit `0` | **PASS** | M2 / M3 commit `73967d6`, `a065313` |
| **2. RAG Holdout 100** | FTS Recall@5: **59,23%** · Hybrid Recall@5: **71,86%** (MRR **0,7763**, `7/7` abstain TP, `0/93` FP, `100/100` mode) | R@5 >= 70% | **PASS** | [Holdout Hybrid](../../../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/retrieval_holdout_hybrid.json) |
| **3. RAG Blind 40 (chưa từng thấy)** | FTS Recall@5: **65,71%** · Hybrid Recall@5: **81,90%** (MRR **0,8286**, `5/5` abstain TP, `0/35` FP, `37/40` mode) | Đo độc lập | **PASS** | [Blind40 Hybrid](../../../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/retrieval_blind40_hybrid.json) |
| **4. Vận hành Mini24 (Qwen 7B)** | **23/24 (95,83%)** operational pass (`18` answer, `5` abstain, `1` fallback `HOLD_V2_TF_002`), `raw_llm_rate` **91,67%**, p50 `31,0s`, p95 `95,2s` | >= 95% | **PASS** | [Mini24 meta](../../../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/mini24/run_meta.json) |
| **5. E2E Edge (D1–D5)** | Desktop (`1360x900`) & Mobile (`390x844`): 0 page errors; D1 150tr/người; D2 nối session; D3 404/badge chuẩn; D5 offline `/health/ready` 503 & symbolic vẫn sống | 0 lỗi UI/UX | **PASS** | [D1–D4](../../../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/e2e/e2e-d1-d4.json) · [D5](../../../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/e2e/e2e-d5-offline.json) |
| **6. Chất lượng Blind 40 (Chấm tay 40/40)** | Điểm TB **8,07/10**; **28/35 (80,0%)** đạt >= 7/10; **5/5** từ chối đúng; **2 lỗi nghiêm trọng (`critical_error`)** | >= 80% >= 7/10 & **0** lỗi nghiêm trọng | **FAIL** | [Bảng chấm 40 ca](../../../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/blind40_manual_audit.md) |

## 3. Các giới hạn thực tế cần nêu thẳng khi bảo vệ PBL6

1. **2 lỗi nghiêm trọng trên Qwen 7B chưa fine-tune v2.2 (`blind_eval_40`):**
   - `BLIND_VPPL_01`: Đề nêu *"chủ động dùng thanh sắt đánh gây thương tật 20%"*, model vẫn trích `Điều 138 BLHS` (*vô ý*) thay vì `Điều 134` (*cố ý*) — cho thấy guardrail danh tính điều luật không bắt được lỗi **nhầm tội danh có thật trong kho**.
   - `BLIND_TF_03`: Model kết luận `SAI` cho nhận định đúng về di chúc miệng (`Khoản 5 Điều 630 BLDS 2015`).
2. **Độ phủ bộ trích xuất regex thừa kế (`CIVIL_INHERIT`):** Trên 4 ca chia thừa kế cần giải của `blind_eval_40`, 3 ca (`BLIND_INH_01, 02, 05`) có cách diễn đạt mới nên regex từ chối đoán và hỏi làm rõ (`clarification`) thay vì tự tính sai; 1 ca (`BLIND_INH_03` thế vị Điều 652) giải đúng `10/10`.
3. **Độ minh bạch Corpus:** 11 điều BLHS trọng tâm (`13, 20, 21, 26, 134, 173, 174, 175, 250, 252, 287`) đã đối chiếu văn bản chính thức (`verified_official`); 252 điều còn lại mang nhãn `curated_unverified` trên API và UI.
4. **Hạng mục chưa chạy:** Fine-tune Kaggle `C3b`/`C4` trên GPU và pilot Cloud RunPod/Modal (đều đang chờ vòng huấn luyện/triển khai riêng).

## 4. Lịch sử đối chứng (tham khảo thêm)

- [Báo cáo kiểm định gốc (baseline)](bao-cao-ky-thuat.md) · [Bằng chứng gốc](bang-chung)
- [Kiểm chứng bản sửa P0–P1](ket-qua-ban-sua.md) · [Bằng chứng bản sửa](ban-sua)
- [Đợt đối chiếu 3 điều BLHS 134/173/174](snapshot-134-173-174/README.md)
