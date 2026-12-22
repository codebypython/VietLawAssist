# Báo cáo Đối chiếu 4 Đường Ablation (Blind Judge `9router`)

| Đường chạy | Mean Score | Đạt ≥ 8/10 | Đúng/Sai | Key Evidence | Doc-only | Bịa luật (Raw → Final) | Sai Thừa kế | Tự suy diễn |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `base_pure` | 2.97/10 | 1.4% (2/140) | 88.9% (16/18) | N/A (pure) | 0.00% | 218 → 218 | 0 | 57 |
| `v32_pure` | 2.60/10 | 0.7% (1/140) | 75.0% (15/20) | N/A (pure) | 0.00% | 146 → 146 | 0 | 55 |
| `base_full` | 5.74/10 | 35.0% (49/140) | 89.5% (17/19) | 93.8% | 0.00% | 30 → 2 | 0 | 25 |
| `v32_full` | 6.57/10 | 47.1% (66/140) | 84.2% (16/19) | 93.8% | 0.00% | 76 → 0 | 0 | 35 |

## Chi tiết điểm trung bình theo 8 dạng bài

| Mode | `base_pure` | `v32_pure` | `base_full` | `v32_full` |
| --- | ---: | ---: | ---: | ---: |
| `QPPL_STRUCTURE` | 1.56 (0%) | 1.35 (0%) | 6.44 (47%) | 6.53 (41%) |
| `QHPL_STRUCTURE` | 4.97 (0%) | 4.47 (0%) | 6.21 (35%) | 6.07 (18%) |
| `VPPL_ELEMENTS` | 2.78 (0%) | 2.29 (0%) | 6.81 (43%) | 5.91 (33%) |
| `CIVIL_INHERIT` | 2.20 (0%) | 1.54 (0%) | 4.49 (14%) | 6.83 (62%) |
| `CRIMINAL_AGE` | 1.74 (0%) | 2.00 (0%) | 2.39 (0%) | 6.97 (41%) |
| `TRUE_FALSE` | 4.05 (5%) | 3.36 (5%) | 6.79 (57%) | 6.57 (52%) |
| `GENERAL_THEORY` | 3.47 (0%) | 3.88 (0%) | 6.98 (40%) | 8.05 (80%) |
| `FREE_CHAT` | 3.04 (9%) | 2.00 (0%) | 5.71 (45%) | 5.50 (55%) |

## Phân bố mã lỗi (`ERROR_TAXONOMY_CODES`)

- **`base_pure`:** `{"HALLUCINATED_STATUTE": 102, "ARITHMETIC_ERROR": 14, "BAREM_STRUCTURE_MISSING": 89, "INCOMPLETE_CITATIONS": 51, "WRONG_VERDICT": 29, "MISSED_ABSTAIN": 13, "NONE": 7}`
- **`v32_pure`:** `{"HALLUCINATED_STATUTE": 102, "ARITHMETIC_ERROR": 14, "BAREM_STRUCTURE_MISSING": 93, "WRONG_VERDICT": 38, "INCOMPLETE_CITATIONS": 45, "MISSED_ABSTAIN": 14, "NONE": 4, "LLM_FALLBACK_OR_EMPTY": 1}`
- **`base_full`:** `{"ARITHMETIC_ERROR": 12, "INCOMPLETE_CITATIONS": 44, "WRONG_VERDICT": 23, "BAREM_STRUCTURE_MISSING": 39, "MISSED_ABSTAIN": 14, "NONE": 52, "HALLUCINATED_STATUTE": 19, "LLM_FALLBACK_OR_EMPTY": 1, "WRONG_MODE_ROUTING": 1}`
- **`v32_full`:** `{"NONE": 50, "BAREM_STRUCTURE_MISSING": 23, "INCOMPLETE_CITATIONS": 32, "MISSED_ABSTAIN": 14, "WRONG_VERDICT": 22, "HALLUCINATED_STATUTE": 39, "LLM_FALLBACK_OR_EMPTY": 3, "WRONG_MODE_ROUTING": 1, "ARITHMETIC_ERROR": 7}`
