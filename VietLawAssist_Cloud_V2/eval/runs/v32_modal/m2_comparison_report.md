# Báo cáo Đối chiếu 4 Đường Ablation (Blind Judge `9router`)

| Đường chạy | Mean Score | Đạt ≥ 8/10 | Đúng/Sai | Key Evidence | Doc-only | Bịa luật (Raw → Final) | Sai Thừa kế | Tự suy diễn |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `base_full` | 5.74/10 | 35.0% (49/140) | 89.5% (17/19) | 93.8% | 0.00% | 30 → 2 | 0 | 25 |
| `v32_full` | 6.57/10 | 47.1% (66/140) | 84.2% (16/19) | 93.8% | 0.00% | 76 → 0 | 0 | 35 |
| `base_m2_full` | 6.95/10 | 51.4% (72/140) | 94.4% (17/18) | 93.8% | 0.00% | 25 → 0 | 0 | 15 |
| `v32_m2_full` | 7.72/10 | 54.3% (76/140) | 94.4% (17/18) | 93.8% | 0.00% | 60 → 1 | 0 | 23 |

## Chi tiết điểm trung bình theo 8 dạng bài

| Mode | `base_full` | `v32_full` | `base_m2_full` | `v32_m2_full` |
| --- | ---: | ---: | ---: | ---: |
| `QPPL_STRUCTURE` | 6.44 (47%) | 6.53 (41%) | 7.88 (59%) | 7.82 (47%) |
| `QHPL_STRUCTURE` | 6.21 (35%) | 6.07 (18%) | 6.90 (47%) | 6.45 (29%) |
| `VPPL_ELEMENTS` | 6.81 (43%) | 5.91 (33%) | 7.68 (62%) | 7.18 (43%) |
| `CIVIL_INHERIT` | 4.49 (14%) | 6.83 (62%) | 5.41 (24%) | 7.91 (71%) |
| `CRIMINAL_AGE` | 2.39 (0%) | 6.97 (41%) | 3.46 (0%) | 7.53 (47%) |
| `TRUE_FALSE` | 6.79 (57%) | 6.57 (52%) | 8.73 (86%) | 8.41 (67%) |
| `GENERAL_THEORY` | 6.98 (40%) | 8.05 (80%) | 7.58 (67%) | 8.40 (60%) |
| `FREE_CHAT` | 5.71 (45%) | 5.50 (55%) | 8.31 (73%) | 8.24 (73%) |

## Phân bố mã lỗi (`ERROR_TAXONOMY_CODES`)

- **`base_full`:** `{"ARITHMETIC_ERROR": 12, "INCOMPLETE_CITATIONS": 44, "WRONG_VERDICT": 23, "BAREM_STRUCTURE_MISSING": 39, "MISSED_ABSTAIN": 14, "NONE": 52, "HALLUCINATED_STATUTE": 19, "LLM_FALLBACK_OR_EMPTY": 1, "WRONG_MODE_ROUTING": 1}`
- **`v32_full`:** `{"NONE": 50, "BAREM_STRUCTURE_MISSING": 23, "INCOMPLETE_CITATIONS": 32, "MISSED_ABSTAIN": 14, "WRONG_VERDICT": 22, "HALLUCINATED_STATUTE": 39, "LLM_FALLBACK_OR_EMPTY": 3, "WRONG_MODE_ROUTING": 1, "ARITHMETIC_ERROR": 7}`
- **`base_m2_full`:** `{"ARITHMETIC_ERROR": 13, "INCOMPLETE_CITATIONS": 46, "WRONG_VERDICT": 27, "MISSED_ABSTAIN": 1, "BAREM_STRUCTURE_MISSING": 40, "NONE": 59, "HALLUCINATED_STATUTE": 8, "LLM_FALLBACK_OR_EMPTY": 3}`
- **`v32_m2_full`:** `{"INCOMPLETE_CITATIONS": 41, "NONE": 59, "WRONG_VERDICT": 17, "BAREM_STRUCTURE_MISSING": 26, "HALLUCINATED_STATUTE": 28, "LLM_FALLBACK_OR_EMPTY": 2, "ARITHMETIC_ERROR": 5}`
