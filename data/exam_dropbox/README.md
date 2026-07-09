# Exam Drop-Box (`data/exam_dropbox/`)

## 1. Training Enrichment Drop-Box (`data/exam_dropbox/`)
Place raw exam sheets (`.txt`, `.md`, `.json`, `.jsonl`, `.docx`) directly in this folder (excluding `holdout_exams/`).
When `data_enrichment.py` runs:
- Multi-question files are split via `query_preprocessor.split_multi_questions`.
- Deterministic archetypes (`INHERIT_MATH`, `CRIMINAL_AGE`) are auto-solved and verified by `two_pass_engine` / `criminal_age_solver`.
- Every candidate passes the 3-layer anti-leakage gate (MD5 + char 5-gram Jaccard >= 0.65 + word-TF Cosine >= 0.78) against `sft_vietlaw_gold_train.json`, `sft_vietlaw_gold_val.json`, and frozen `test_holdout.json`.

## 2. Unseen Holdout Exam Placement (`data/exam_dropbox/holdout_exams/`)
Place unseen official exam files in `data/exam_dropbox/holdout_exams/`.
Files inside `holdout_exams/` are STRICTLY excluded from training enrichment (`data_enrichment.py`).
After adding curated unseen holdout questions to `academic_governance/dataset_gold/test_holdout.json`, re-lock the cryptographic checksum with:

```powershell
.venv\Scripts\python.exe academic_governance/scripts/autonomous_loop/holdout_manager.py --relock
```
