# Báo Cáo Decision Gate & Error Taxonomy — `C2` (mini-gate-24)

- **Trạng thái Decision Gate:** `READY_FOR_PHASE4_TARGETED_FT`
- **Validity Gate:** `PASS` (`server_online=True`, `raw_llm_rate=1.0`, `is_mock=False`)
- **Model:** `Qwen/Qwen2.5-7B-Instruct-Q5_K_M`
- **Corpus SHA-256:** `b8e9d1f965fe760049586484d2f54cac614ed049df460e2f8aec6f8ca3f652cd`
- **Holdout SHA-256:** `2d044355edc1e0b5d4149def2efad9ca6e1ba732394497938f94f5bcfaeb8207`
- **TTFT p50 / p95:** `2795.58` ms / `3321.58` ms

## 1. Tổng Quan Điểm Số

| Chỉ số | Giá trị |
| :--- | :---: |
| Tổng số câu | 24 |
| Mean Score (/10) | **7.000** |
| Median Score (/10) | 7.500 |
| Pass@7.0 | 15/24 (62.5%) |
| Pass@8.0 | 11/24 (45.8%) |
| Abstain Gate (Precision / Recall) | 100.0% / 100.0% (TP=5, FP=0, FN=0) |

## 2. Phân Tầng Theo 8 Modes DUT

| Mode | Số câu | Mean (/10) | Min / Max | Pass@7.0 | Lỗi chính |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `QPPL_STRUCTURE` | 3 | 9.17 | 8.5 / 10.0 | 100.0% | NONE |
| `QHPL_STRUCTURE` | 3 | 5.17 | 5.0 / 5.5 | 0.0% | BAREM_STRUCTURE_MISSING:3, INCOMPLETE_CITATIONS:3 |
| `VPPL_ELEMENTS` | 3 | 5.50 | 2.5 / 10.0 | 33.3% | BAREM_STRUCTURE_MISSING:1, INCOMPLETE_CITATIONS:2, WRONG_VERDICT:1 |
| `CIVIL_INHERIT` | 3 | 3.50 | 1.0 / 7.0 | 33.3% | ARITHMETIC_ERROR:2, INCOMPLETE_CITATIONS:3, BAREM_STRUCTURE_MISSING:2 |
| `CRIMINAL_AGE` | 3 | 7.33 | 5.0 / 8.5 | 66.7% | BAREM_STRUCTURE_MISSING:1, INCOMPLETE_CITATIONS:1 |
| `TRUE_FALSE` | 3 | 8.33 | 5.5 / 10.0 | 66.7% | HALLUCINATED_STATUTE:1, WRONG_VERDICT:1 |
| `GENERAL_THEORY` | 3 | 8.83 | 7.5 / 10.0 | 100.0% | INCOMPLETE_CITATIONS:1 |
| `FREE_CHAT` | 3 | 8.17 | 7.0 / 10.0 | 100.0% | INCOMPLETE_CITATIONS:1, BAREM_STRUCTURE_MISSING:1 |

## 3. Error Taxonomy (Ưu tiên sinh dữ liệu Phase 4)

| Mã Lỗi | Số lượng | Tỷ lệ | Mẫu ID |
| :--- | :---: | :---: | :--- |
| `INCOMPLETE_CITATIONS` | 11 | 45.8% | HOLD_V2_QHPL_001, HOLD_V2_QHPL_002, HOLD_V2_QHPL_003, HOLD_V2_VPPL_001, HOLD_V2_VPPL_002, HOLD_V2_INHERIT_001, HOLD_V2_INHERIT_002, HOLD_V2_INHERIT_003 |
| `BAREM_STRUCTURE_MISSING` | 8 | 33.3% | HOLD_V2_QHPL_001, HOLD_V2_QHPL_002, HOLD_V2_QHPL_003, HOLD_V2_VPPL_001, HOLD_V2_INHERIT_002, HOLD_V2_INHERIT_003, HOLD_V2_AGE_002, HOLD_V2_FREE_002 |
| `WRONG_VERDICT` | 2 | 8.3% | HOLD_V2_VPPL_002, HOLD_V2_TF_002 |
| `ARITHMETIC_ERROR` | 2 | 8.3% | HOLD_V2_INHERIT_001, HOLD_V2_INHERIT_003 |
| `HALLUCINATED_STATUTE` | 1 | 4.2% | HOLD_V2_TF_002 |

## 4. Kiểm Tra Chéo 20% Thủ Công (Cohen's Kappa)

- Chưa có dữ liệu `human_spotcheck_template.json` đã điền điểm.

## 5. So Sánh Trực Tiếp: `C2` vs `C1`

| Chỉ số | C1 | C2 | Chênh lệch (Delta) |
| :--- | :---: | :---: | :---: |
| Mean Score | 2.688 | 7.000 | +4.312 |
| Pass@7.0 Rate | 0.0% | 62.5% | +62.5% |
