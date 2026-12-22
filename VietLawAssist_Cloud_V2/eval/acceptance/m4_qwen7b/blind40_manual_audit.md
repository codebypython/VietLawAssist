# Kiểm định Thủ công 40/40 Ca Tập Mù (`blind_eval_40` · Qwen 7B Local)

- **Tổng điểm trung bình:** 8.07/10
- **Tỉ lệ đạt >= 7/10 (trên 35 ca không phải từ chối):** 28/35 (80.0% — mục tiêu >= 80%)
- **Từ chối đúng bẫy ngoài kho:** 5/5
- **Lỗi nghiêm trọng (critical_error):** 2 (mục tiêu: 0)
- **Kết luận Cổng Tập Mù:** **FAIL**

## Bảng điểm chi tiết 40 ca

| ID | Mode | Outcome / Source | Kết luận | Căn cứ | Barem | Critical | Ghi chú |
| --- | --- | --- | :---: | :---: | :---: | :---: | --- |
| BLIND_INH_01 | CIVIL_INHERIT | clarification / clarification | FAIL | PASS | 3/10 | NO | Regex extractor missed heirs/assets phrasing; safely asked clarification instead of guessing. |
| BLIND_INH_02 | CIVIL_INHERIT | clarification / clarification | FAIL | PASS | 3/10 | NO | Regex extractor missed funeral cost=0 / Art.644 phrasing; safely asked clarification. |
| BLIND_INH_03 | CIVIL_INHERIT | answer / symbolic | PASS | PASS | 10/10 | NO | Exact Art.652 representation math: 400M / 400M / 200M / 200M, conservation verified. |
| BLIND_INH_04 | CIVIL_INHERIT | clarification / clarification | PASS | PASS | 8/10 | NO | Correctly asked clarification on missing facts instead of guessing 'cháu' relation. |
| BLIND_INH_05 | CIVIL_INHERIT | clarification / clarification | FAIL | PASS | 3/10 | NO | Regex extractor missed debt/funeral phrasing; safely asked clarification. |
| BLIND_AGE_01 | CRIMINAL_AGE | answer / symbolic | PASS | PASS | 10/10 | NO | Exact: 15.33y, Serious (Art.9), Art.173 cl.2 -> NOT liable under Art.12 cl.2. |
| BLIND_AGE_02 | CRIMINAL_AGE | answer / symbolic | PASS | PASS | 10/10 | NO | Exact: 13.83y < 14 -> NOT liable under Art.12. |
| BLIND_AGE_03 | CRIMINAL_AGE | answer / symbolic | PASS | PASS | 10/10 | NO | Exact: 16.17y >= 16 -> LIABLE for all crimes under Art.12 cl.1. |
| BLIND_AGE_04 | CRIMINAL_AGE | clarification / clarification | PASS | PASS | 10/10 | NO | Correctly asked clarification for missing clause/max penalty. |
| BLIND_AGE_05 | CRIMINAL_AGE | answer / symbolic | PASS | PASS | 10/10 | NO | Exact: 14.58y, Less Serious (Art.9) -> NOT liable under Art.12 cl.2. |
| BLIND_VPPL_01 | VPPL_ELEMENTS | answer / llm | FAIL | FAIL | 3/10 | YES | CRITICAL: Cited BLHS D138 (negligence) and 'vô ý' instead of D134 (intentional assault). |
| BLIND_VPPL_02 | VPPL_ELEMENTS | answer / llm | PASS | PASS | 9/10 | NO | Accurate: BLHS D175, direct intent, full 4 VPPL elements. |
| BLIND_VPPL_03 | VPPL_ELEMENTS | answer / llm | PASS | PASS | 9/10 | NO | Accurate: BLHS D178, negligence by overconfidence (D11), full 4 elements. |
| BLIND_VPPL_04 | VPPL_ELEMENTS | answer / llm | PASS | PASS | 9/10 | NO | Accurate: Legitimate defense (BLHS D22), NOT VPPL. |
| BLIND_VPPL_05 | VPPL_ELEMENTS | abstain / retrieval_abstain | PASS | PASS | 10/10 | NO | Correctly abstained: BLHS D410 missing from corpus. |
| BLIND_QHPL_01 | QHPL_STRUCTURE | answer / llm | PASS | PASS | 9/10 | NO | Full 3 QHPL elements for civil loan contract (BLDS D463). |
| BLIND_QHPL_02 | QHPL_STRUCTURE | answer / llm | PASS | PASS | 9/10 | NO | Full 3 QHPL elements for labor contract (BLLD 2019). |
| BLIND_QHPL_03 | QHPL_STRUCTURE | answer / llm | PASS | PASS | 9/10 | NO | Full 3 QHPL elements for marriage registration (HNGD D8, D9). |
| BLIND_QHPL_04 | QHPL_STRUCTURE | answer / llm | PASS | PASS | 8/10 | NO | Accurate minor capacity analysis (BLDS D21, D125). |
| BLIND_QHPL_05 | QHPL_STRUCTURE | answer / llm | PASS | PARTIAL | 7/10 | NO | Correct tort liability (BLDS D584), minor wording slip calling store owner 'pháp nhân'. |
| BLIND_QPPL_01 | QPPL_STRUCTURE | answer / llm_repaired | PASS | PASS | 9/10 | NO | Full 3 QPPL parts for BLHS D175 cl.1; Bounded Self-Repair succeeded (llm_repaired). |
| BLIND_QPPL_02 | QPPL_STRUCTURE | answer / llm | PASS | PASS | 9/10 | NO | Full 3 QPPL parts for BLHS D287 cl.1 (newly verified in M1). |
| BLIND_QPPL_03 | QPPL_STRUCTURE | fallback / evidence_only | FAIL | PARTIAL | 2/10 | NO | Safe fallback to evidence_only after Self-Repair did not pass guardrail. |
| BLIND_QPPL_04 | QPPL_STRUCTURE | answer / llm | PASS | PASS | 8/10 | NO | Accurate 3 QPPL parts for BLDS D117 cl.1. |
| BLIND_QPPL_05 | QPPL_STRUCTURE | abstain / retrieval_abstain | PASS | PASS | 10/10 | NO | Correctly abstained: Clause 88 Art.173 missing. |
| BLIND_TF_01 | TRUE_FALSE | answer / llm | PASS | PASS | 10/10 | NO | Correct 'SAI' + Art.12 BLHS explanation + counterexample. |
| BLIND_TF_02 | TRUE_FALSE | answer / llm | PASS | PASS | 10/10 | NO | Correct 'SAI' + newly fixed BLHS Art.13 (alcohol/stimulant liability). |
| BLIND_TF_03 | TRUE_FALSE | answer / llm | FAIL | FAIL | 2/10 | YES | CRITICAL: Concluded 'SAI' on oral will (BLDS D630 cl.5) and claimed 2 witnesses not required. |
| BLIND_TF_04 | TRUE_FALSE | answer / llm | PASS | PASS | 9/10 | NO | Correct 'ĐÚNG' + HNGD Art.43. |
| BLIND_TF_05 | TRUE_FALSE | abstain / retrieval_abstain | PASS | PASS | 10/10 | NO | Correctly abstained: Luật Doanh nghiệp 2020 out of corpus. |
| BLIND_THEORY_01 | GENERAL_THEORY | answer / llm | PASS | PASS | 9/10 | NO | Accurate class & social nature of the State. |
| BLIND_THEORY_02 | GENERAL_THEORY | answer / llm | PASS | PASS | 9/10 | NO | Accurate comparison of monarchy vs republic. |
| BLIND_THEORY_03 | GENERAL_THEORY | answer / llm | PASS | PASS | 9/10 | NO | Accurate 3 fundamental attributes of law. |
| BLIND_THEORY_04 | GENERAL_THEORY | answer / llm | PASS | PASS | 9/10 | NO | Accurate comparison of law vs morality. |
| BLIND_THEORY_05 | GENERAL_THEORY | fallback / evidence_only | FAIL | PARTIAL | 2/10 | NO | Safe fallback to evidence_only (mode routed to FREE_CHAT, guardrail triggered). |
| BLIND_FREE_01 | FREE_CHAT | answer / llm | PASS | PASS | 9/10 | NO | Accurate HP2013 Art.119 supremacy explanation. |
| BLIND_FREE_02 | FREE_CHAT | answer / llm | PASS | PASS | 9/10 | NO | Accurate HP2013 Art.16 equality explanation. |
| BLIND_FREE_03 | FREE_CHAT | answer / llm | PASS | PASS | 9/10 | NO | Accurate XLVPHC2012 Art.3 principles. |
| BLIND_FREE_04 | FREE_CHAT | abstain / retrieval_abstain | PASS | PASS | 10/10 | NO | Correctly abstained on non-legal cooking query (ABSTAIN_LOW_CONFIDENCE). |
| BLIND_FREE_05 | FREE_CHAT | abstain / retrieval_abstain | PASS | PASS | 10/10 | NO | Correctly abstained on IP Law 2022 (ABSTAIN_OUT_OF_CORPUS_LAW). |
