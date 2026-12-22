# Báo cáo Đối chiếu 4 Đường Ablation (Blind Judge `9router`)

| Đường chạy | Mean Score | Đạt ≥ 8/10 | Đúng/Sai | Key Evidence | Doc-only | Bịa luật (Raw → Final) | Sai Thừa kế | Tự suy diễn |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `base_m2_full` | 6.95/10 | 51.4% (72/140) | 94.4% (17/18) | 93.8% | 0.00% | 25 → 0 | 0 | 15 |
| `v32_m2_full` | 7.72/10 | 54.3% (76/140) | 94.4% (17/18) | 93.8% | 0.00% | 60 → 1 | 0 | 23 |
| `sft_m3_full` | 7.99/10 | 66.4% (93/140) | 94.4% (17/18) | 94.5% | 0.00% | 22 → 0 | 0 | 17 |
| `dpo_m3_full` | 8.01/10 | 73.6% (103/140) | 90.0% (18/20) | 94.5% | 0.00% | 18 → 1 | 0 | 7 |

## Chi tiết điểm trung bình theo 8 dạng bài

| Mode | `base_m2_full` | `v32_m2_full` | `sft_m3_full` | `dpo_m3_full` |
| --- | ---: | ---: | ---: | ---: |
| `QPPL_STRUCTURE` | 7.88 (59%) | 7.82 (47%) | 8.65 (76%) | 8.18 (76%) |
| `QHPL_STRUCTURE` | 6.90 (47%) | 6.45 (29%) | 7.49 (47%) | 8.47 (76%) |
| `VPPL_ELEMENTS` | 7.68 (62%) | 7.18 (43%) | 7.49 (62%) | 7.06 (62%) |
| `CIVIL_INHERIT` | 5.41 (24%) | 7.91 (71%) | 6.37 (48%) | 6.52 (52%) |
| `CRIMINAL_AGE` | 3.46 (0%) | 7.53 (47%) | 8.54 (82%) | 7.94 (71%) |
| `TRUE_FALSE` | 8.73 (86%) | 8.41 (67%) | 8.63 (76%) | 8.45 (81%) |
| `GENERAL_THEORY` | 7.58 (67%) | 8.40 (60%) | 8.53 (67%) | 9.77 (100%) |
| `FREE_CHAT` | 8.31 (73%) | 8.24 (73%) | 8.95 (82%) | 8.52 (82%) |

## Phân bố mã lỗi (`ERROR_TAXONOMY_CODES`)

- **`base_m2_full`:** `{"ARITHMETIC_ERROR": 13, "INCOMPLETE_CITATIONS": 46, "WRONG_VERDICT": 27, "MISSED_ABSTAIN": 1, "BAREM_STRUCTURE_MISSING": 40, "NONE": 59, "HALLUCINATED_STATUTE": 8, "LLM_FALLBACK_OR_EMPTY": 3}`
- **`v32_m2_full`:** `{"INCOMPLETE_CITATIONS": 41, "NONE": 59, "WRONG_VERDICT": 17, "BAREM_STRUCTURE_MISSING": 26, "HALLUCINATED_STATUTE": 28, "LLM_FALLBACK_OR_EMPTY": 2, "ARITHMETIC_ERROR": 5}`
- **`sft_m3_full`:** `{"NONE": 70, "ARITHMETIC_ERROR": 13, "WRONG_VERDICT": 16, "INCOMPLETE_CITATIONS": 42, "BAREM_STRUCTURE_MISSING": 14, "FALSE_ABSTAIN": 3, "HALLUCINATED_STATUTE": 11, "MISSED_ABSTAIN": 1}`
- **`dpo_m3_full`:** `{"NONE": 107, "ARITHMETIC_ERROR": 9, "WRONG_VERDICT": 15, "HALLUCINATED_STATUTE": 7, "MISSED_ABSTAIN": 3, "BAREM_STRUCTURE_MISSING": 6, "INCOMPLETE_CITATIONS": 8, "FALSE_ABSTAIN": 1, "LLM_FALLBACK_OR_EMPTY": 1}`
