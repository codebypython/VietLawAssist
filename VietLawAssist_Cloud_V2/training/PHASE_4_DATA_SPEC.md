# Đặc Tả Dữ Liệu Huấn Luyện Phase 4: Targeted RAFT SFT & DPO (VietLawAssist Cloud V2)

> **Cơ sở thực nghiệm:** Tổng hợp trực tiếp từ Decision Gate Chặng 3B trên GPU thật (`Qwen/Qwen2.5-7B-Instruct-Q5_K_M`, `corpus_sha256=b8e9d1f9...`, `holdout_sha256=2d044355...`): `C1_mini24` (`Mean=2.688`, `Pass@7.0=0.0%`) vs `C2_v2_mini24` (`Mean=7.000`, `Pass@7.0=62.5%`, `Abstain P/R=100%/100%`, `READY_FOR_PHASE4_TARGETED_FT`).  
> **Mục tiêu định lượng:** Đưa tỷ lệ khớp Barem từ mức Base 7B + RAG V2 (`7.000`, `62.5% Pass@7.0`) lên **`9.000+` (`93% - 98% Pass@7.0`)** ở cấu hình `C4` (RAFT SFT + DPO + RAG V2 + Symbolic V2), triệt tiêu 100% 5 gốc rễ lỗi mà Prompt Engineering đơn thuần không khóa cứng được trên Base 7B.

---

## 1. Phân Bổ Tỷ Trọng Dữ Liệu Hiệu Chỉnh Theo `C2_v2_mini24` (`4,200` SFT + `800` DPO)

Vì `QPPL_STRUCTURE` đã đạt `9.17/10` (`100% Pass@7.0`), tỷ trọng Phase 4 được dồn **64.3% SFT (`2,700 / 4,200`)** và **67.5% DPO (`540 / 800`)** vào 3 mode yếu nhất thực nghiệm (`CIVIL_INHERIT`, `QHPL_STRUCTURE`, `VPPL_ELEMENTS`) cùng 2 lỗi đứng đầu bảng (`INCOMPLETE_CITATIONS` `45.8%`, `BAREM_STRUCTURE_MISSING` `33.3%`):

| Mode (`ArchetypeMode`) | Điểm `C2_v2` | SFT (Train / Val) | DPO (Train / Val) | Lỗi thực nghiệm `C2_v2_mini24` cần triệt tiêu |
| :--- | :---: | :---: | :---: | :--- |
| **`CIVIL_INHERIT`** | `3.50` (`33.3%`) | **950** (`855 / 95`) | **200** (`180 / 20`) | Kháng `SYMBOLIC_ANCHOR` (`INHERIT_001`, `INHERIT_003` nợ chung > tài sản chung); viết cụt 4 dòng; áp dụng sai Điều 644 khi không có di chúc/con thành niên (`INHERIT_002`); rò thẻ `<structured_table>`; thiếu Điều 612/615/650/651/658; thế vị Điều 652; Điều 620/621; ly hôn/độc thân. |
| **`VPPL_ELEMENTS`** | `5.50` (`33.3%`) | **900** (`810 / 90`) | **180** (`162 / 18`) | Đổ phân tích vào `<think>` rồi xuất 2 câu cụt (`VPPL_001`); tự mâu thuẫn lỗi `vô ý do cẩu thả` vs Lý trí `thấy trước` vs Ý chí `để mặc` (`VPPL_002`); Khách thể chung chung; sai ngành dân sự vs hình sự; nhầm `Điều 128` vs `Điều 129`, `Điều 123` vs `Điều 134`. |
| **`QHPL_STRUCTURE`** | `5.17` (`0.0%`) | **850** (`765 / 85`) | **160** (`144 / 16`) | Viết gộp 1 đoạn 4 dòng (`QHPL_001`); đảo `Khách thể` trước `Nội dung` (`QHPL_001`, `QHPL_003`); nhầm quyền/nghĩa vụ vào `Khách thể`; bỏ sót 1 bên chủ thể (`QHPL_002`); thiếu chứng minh `NLPL (Điều 16) + NLHV đầy đủ (Điều 20, không nhầm 19) => năng lực chủ thể đầy đủ` & `Điều 74`; thiếu trích dẫn `BLDS 385/463/468`, `BLLĐ 13/20`, `HNGĐ 8/9/17`. |
| **`CRIMINAL_AGE`** | `7.33` (`66.7%`) | **450** (`405 / 45`) | **80** (`72 / 8`) | Chép nguyên chuỗi enum tiếng Anh (`EXTREMELY_SERIOUS`, `VERY_SERIOUS`, `SERIOUS`, `LESS_SERIOUS`) từ Neo (`AGE_002`); thiếu cấu trúc 3 bước + ngưỡng Điều 9; thiếu viện dẫn Điều 9/12/123; viện dẫn thừa Điều 417 BLTTHS khi đã đủ ngày/tháng sinh. |
| **`TRUE_FALSE`** | `8.33` (`66.7%`) | **400** (`360 / 40`) | **90** (`81 / 9`) | Bịa nội dung điều luật (`Điều 109 BLDS 2015` = trả lương ở `TF_002`); nhầm quy phạm khuyết Chế tài thành `Quy định ẩn`; thiếu kết luận `ĐÚNG.`/`SAI.` dòng 1; thiếu phản ví dụ cụ thể; bẫy lượng từ toàn thể. |
| **`QPPL_STRUCTURE`** | `9.17` (`100%`) | **300** (`270 / 30`) | **50** (`45 / 5`) | Bảo toàn `9.17+`; triệt tiêu rò chuỗi `` `Chế tài: Có` `` (`QPPL_002`) và lặp nhãn `'Cấm tuyệt đối: Quy định (ngầm định):'` (`QPPL_001`); đủ 3 dạng (trực tiếp, quy định ngầm, không có chế tài) + **60 mẫu `PASS_QUOTED_TEXT`** nguyên văn luật lịch sử (`BLDS 2005`, `BLHS 1999`). |
| **`GENERAL_THEORY`** | `8.83` (`100%`) | **200** (`180 / 20`) | **20** (`18 / 2`) | Luôn trích dẫn Chương/Mục Giáo trình Pháp luật Đại cương (khắc phục `INCOMPLETE_CITATIONS`), đủ tiêu chí so sánh (bao gồm `quốc tịch` ở Đơn nhất vs Liên bang), sạch `</think>`. |
| **`FREE_CHAT`** | `8.17` (`100%`) | **150** (`135 / 15`) | **20** (`18 / 2`) | Không rút gọn 2 dòng (`FREE_001`); phân biệt chuẩn cặp lỗi + ví dụ; không nhầm thiếu Giả định/Chế tài là quy định ngầm (`FREE_002`); ~25 mẫu `[ABSTAIN GATE ACTIVATED]` củng cố từ chối trung thực. |
| **Tổng cộng** | **`7.000`** | **4,200** (`3,780 / 420`) | **800** (`720 / 80`) | **Ưu tiên 64.3% SFT & 67.5% DPO vào 3 mode yếu + khóa toàn diện `C2_v2_mini24` Error Taxonomy** |

---

## 2. Định Dạng Dữ Liệu & Quy Luật Sư Phạm

### 2.1. Định dạng RAFT SFT (`train_sft_v2.jsonl`, `val_sft_v2.jsonl`)
- Mỗi mẫu tuân thủ ChatML 3 lượt (`system`, `user`, `assistant`) sinh trực tiếp qua `VietLawAssist_Cloud_V2.backend.prompts.build_messages()` (giữ nguyên 100% prompt runtime để phép thử Ablation `C2` vs `C3b` vs `C4` kiểm soát biến tuyệt đối).
- **RAFT Distractor Injection (~80% mẫu):** Ngữ cảnh `[CĂN CỨ PHÁP LÝ & GIÁO TRÌNH TRUY XUẤT]` trộn lẫn oracle docs và 1–3 distractor docs từ `vietlaw_v2.db` (bao gồm hard distractors như `Điều 128` bên cạnh `Điều 129`, `Điều 134` bên cạnh `Điều 123`, `Điều 19` bên cạnh `Điều 20`).
- **Kỷ luật `<think>` vs Hiển thị:** `<think>...</think>` súc tích (tối đa 3–5 gạch đầu dòng định hướng), toàn bộ Barem chi tiết, lập luận, bảng tổng kết và trích dẫn pháp lý **bắt buộc** nằm đầy đủ ở phần hiển thị sau `</think>` (tuyệt đối không đổ hết vào `<think>` rồi viết cụt 2–4 dòng ở ngoài).

### 2.2. Định dạng DPO (`train_dpo_v2.jsonl`, `val_dpo_v2.jsonl`) — 10 Nhóm Cặp Tương Phản
1. `ANCHOR_DEFIANCE`: Kháng số học trong `SYMBOLIC_ANCHOR` ở `CIVIL_INHERIT`.
2. `THINK_DUMP_STUB_ANSWER`: Đổ phân tích vào `<think>`, viết cụt 2–4 dòng ngoài `</think>`.
3. `ARTIFACT_AND_ENUM_LEAK`: Rò `<structured_table>`, `EXTREMELY_SERIOUS`, `VERY_SERIOUS`, `SERIOUS`, `LESS_SERIOUS`, `` `Chế tài: Có` ``, `SYMBOLIC_ANCHOR`, `PASS_EXACT`, `</think>`.
4. `HALLUCINATED_STATUTE`: Bịa `Điều 109 BLDS 2015` (= trả lương), nhầm `Điều 128` vs `129`, `Điều 134` vs `123`, `Điều 19` vs `20`.
5. `FAULT_SELF_CONTRADICTION`: Ghi `vô ý do cẩu thả` nhưng Lý trí viết `thấy trước` / Ý chí viết `để mặc`.
6. `QHPL_STRUCTURE_DEFECT`: Đảo `Khách thể` trước `Nội dung`, thiếu `NLPL + NLHV => năng lực chủ thể đầy đủ`, bỏ sót bên thứ 2.
7. `INHERIT_ART644_MISAPPLICATION`: Áp dụng Điều 644 khi không có di chúc hoặc cho con thành niên có khả năng lao động.
8. `INCOMPLETE_CITATIONS`: Thiếu trích dẫn điều luật hoặc chương giáo trình có sẵn trong RAG.
9. `QPPL_NORM_CONFUSION`: Dán mức phạt vào `Quy định`, gán nhầm khuyết Giả định/Chế tài là quy định ngầm, lặp nhãn.
10. `REPETITION_LOOP`: Lặp đoạn văn 2–3 lần hoặc cắt cụt giữa bảng.

---

## 3. Bộ Kiểm Toán Độc Lập 6 Cổng & Kỷ Luật Kaggle T4x2 (`AGENTS.md` §2.4)

1. **Cổng 1 — Holdout Freeze Integrity:** `holdout_v2.json` khớp 100% `holdout_v2.sha256` (`2d044355...`).
2. **Cổng 2 — 0% Data Leakage:** Mọi mẫu SFT & DPO (train + val) có **5-gram Jaccard < 0.45** và không chứa normalized substring (>= 32 ký tự) với `holdout_v2.json`; 0% trùng lặp giữa Train và Val.
3. **Cổng 3 — 100% Citation Grounding:** Mọi trích dẫn điều luật trong SFT `assistant` và DPO `chosen` khớp 100% `vietlaw_v2.db` (`corpus_sha256=b8e9d1f9...`), chỉ miễn luật cũ (`1999`/`2005`) cho `PASS_QUOTED_TEXT`.
4. **Cổng 4 — 100% `CIVIL_INHERIT` `Fraction` Conservation:** Giải lại độc lập qua `solve_inheritance()`, xác nhận bảo toàn 100% di sản ròng và khớp số tiền từng người thừa kế.
5. **Cổng 5 — 100% Output Hygiene & No-Stub:** 0 rò thẻ/enum, cân bằng `<think>...</think>`, phần ngoài `</think>` >= 180 ký tự (các mode giải đề) và dài hơn `<think>`.
6. **Cổng 6 — Mode Barem Structure:** Kiểm tra đủ khung đề mục và đúng thứ tự theo từng mode.
7. **Kaggle T4x2 MLOps SOP:** Tách script Python độc lập (`!CUDA_VISIBLE_DEVICES=0`), ChatML Response Loss Masking thuần PyTorch (`-100` + EOS Pinning), `glob.glob` tự phục hồi + chống Zip-Slip, bảo vệ VRAM 152K vocab (`eval_batch=1`, `eval_accumulation_steps=4`, `prediction_loss_only=True`), `ref_model=None` cho DPO, giải phóng FP16 trong `/tmp` trước khi lượng tử hóa GGUF `Q5_K_M` / AWQ.
