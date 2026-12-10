# Ma trận bằng chứng bảo vệ PBL6

VietLawAssist Cloud V2, mốc đối chiếu 11/12/2026 GMT+7. Rubric dự kiến 1–3–2–2–2. Điểm quá trình 40%, bảo vệ 60%. [Kế hoạch 5 ngày](../../docs/learning/demo-pbl6/KE_HOACH_5_NGAY.md)

| Tiêu chí | Điểm | Bằng chứng có thể trình bày | Điều kiện còn mở |
|---|---:|---|---|
| Cấp thiết và ứng dụng | 1 | Slide 2, 10 và phụ lục A, D. D1 mở Điều 651 để đối chiếu phép chia. Ca BLIND_AGE_04 hỏi lại khi thiếu khoản hoặc khung hình phạt. [Ảnh Edge M4](../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/e2e/d1-desktop.png) · [Phiếu M4](../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/blind40_manual_audit.json) | Bằng chứng local lịch sử. Còn thiếu số liệu người dùng thử. |
| Kết quả giải quyết nhiệm vụ | 3 | Slide 3–9 và phụ lục A–C. FTS/Hybrid cùng kho M4. Kiểm độc lập P6-05 đạt 33/33. Có phép đo FTS kho mới, chấm hai ca gốc bằng 7B thật, Docker build và smoke TLS/SSE/lưu phiên. [Biên bản 04:03](../../docs/learning/demo-pbl6/WARROOM_20261211.md) · [OPS](../../VietLawAssist_Cloud_V2/deploy/evidence_20261211/README.md) | Cần chấm đầu ra 7B trên bản giao và thử phần mềm, phần cứng, mạng theo cùng định danh. Cần HTTPS ngoài LAN qua model thật. |
| Am hiểu giải pháp | 2 | Slide 3, 4, 6 và 8. Giải thích FTS/dense/RRF/reranker, Fraction, ca Điều 134/138, khoản 5 Điều 630, QLoRA và loss masking. [Hai đầu ra lỗi](../../VietLawAssist_Cloud_V2/eval/overnight_20261211/m4_two_cases_raw.json) · [Snapshot và nguồn luật](../../VietLawAssist_Cloud_V2/data/canonical_2026/p605_snapshot_2026-12-11.json) | Fixture CPU đã thử quy trình. Tác dụng adapter cần chấm cặp C2/C3b. |
| Chất lượng quyển báo cáo | 2 | [Báo cáo thống nhất](Bao_Cao_PBL6_VietLawAssist_Cloud_V2.docx) và phụ lục A–D bổ sung bảng truy xuất, phiếu chấm, hai lỗi, ảnh thật và ba lớp kiểm thử. [Báo cáo cũ](../reports/Bao_Cao_Do_An_VietLawAssist_Unified.docx) · [Phụ lục](Phu_Luc_Minh_Chung_VietLawAssist.docx) | Rà bìa, thông tin sinh viên và phần việc cá nhân theo đăng ký đã xác nhận. Khi chốt release, bổ sung SHA, URL và kết quả cùng phiên bản. |
| Thuyết trình và demo | 2 | Slide 10 và lời dẫn gồm D1, mở căn cứ, tải lại phiên và đề thiếu dữ kiện. [Slide](Slide_Bao_Ve_VietLawAssist.pptx) · [Edge M4](../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/e2e/e2e-d1-d4.json) | Hai lượt diễn tập, thử laptop và điện thoại từ mạng ngoài, bản local và video dự phòng cùng phiên bản. |

## Đối soát số liệu

| Hạng mục | Số đo và phạm vi | Hiện vật |
|---|---|---|
| M4, chấm tay | 273/35 = 7,80/10 ngoài bẫy. 323/40 = 8,075/10 toàn bộ. 28/35 đạt ≥7, 5/5 bẫy từ chối đúng, 2/40 lỗi nghiêm trọng. Cổng Blind40 FAIL. Mini24 23/24 theo tiêu chí vận hành. | [Phiếu gốc](../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/blind40_manual_audit.json) · [Tính lại](../../VietLawAssist_Cloud_V2/eval/overnight_20261211/m4_verified.json) · [Mini24](../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/mini24/run_meta.json) |
| M4, truy xuất | FTS → Hybrid. Holdout100 59,23% → 71,86% trên 93 câu có nhãn. Blind40 65,71% → 81,90% trên 35 câu có nhãn. | [Hồ sơ M4](../../docs/learning/phu-luc/kiem-dinh/README.md) |
| P6-05, kho và test | Corpus logic SHA-256 **1e676f00e1adb9eb911b237e57963231ca1907c28cbb19b73076eda561b6d3cd**. DB SHA-256 **6da5ca0d1c654703f9dae8bd40f33285776fe7707d01d810aafe08294cb0e89d**. Kiểm độc lập 33/33 pháp lý và đóng gói, exit 0. | [Snapshot](../../VietLawAssist_Cloud_V2/data/canonical_2026/p605_snapshot_2026-12-11.json) · [Lệnh và kết quả](../../docs/learning/demo-pbl6/WARROOM_20261211.md) |
| FTS ngày 11/12 | A/B thay đổi cả kho và định tuyến. Holdout 77,78% → 81,94% trên 12/14 câu. Hồi quy 56,25% → 85,42% trên 8/8 câu. | [Holdout A](../../VietLawAssist_Cloud_V2/eval/overnight_20261211/retrieval_fts_baseline_holdout.json) · [Holdout B](../../VietLawAssist_Cloud_V2/eval/overnight_20261211/retrieval_fts_candidate_holdout.json) · [Hồi quy A](../../VietLawAssist_Cloud_V2/eval/overnight_20261211/retrieval_fts_baseline_regression.json) · [Hồi quy B](../../VietLawAssist_Cloud_V2/eval/overnight_20261211/retrieval_fts_candidate_regression.json) |
| Hai ca gốc, 7B thật với FTS local | A chấm VPPL_01 0/10, TF_03 2/10. B chấm VPPL_01 8/10 (đúng Điều 134, còn thiếu căn cứ khung), TF_03 0/10 (chỉ nguồn dù Điều 630 lên hạng 1). Hai vế đều trả lời 1/2, exit 1, cổng FAIL. Một người chấm tạm biết cấu hình. | [Raw A](../../VietLawAssist_Cloud_V2/eval/overnight_20261211/fts_baseline_originals/outputs.jsonl) · [Raw B](../../VietLawAssist_Cloud_V2/eval/overnight_20261211/fts_candidate_originals/outputs.jsonl) · [Phiếu chấm](../../VietLawAssist_Cloud_V2/eval/overnight_20261211/barem_fts_originals.json) |
| LAW chốt, 7B thật | VPPL_01 đúng Điều 134, 7/10. TF_03 chỉ hiện nguồn, 0/10 dù Điều 630 hạng 1. A/B đều trả lời 1/2, exit 1, cổng FAIL. | [Phiếu LAW chốt](../../VietLawAssist_Cloud_V2/eval/overnight_20261211/barem_fts_final_originals.json) |
| 7B và vận hành | EVAL có 7B thật sinh “OK” ở local. OPS dùng FTS, corpus M4, TLS CA local và fixture trên loopback. Readiness 200 → 503 → 200. Volume giữ 6/6 lượt sau restart, tmpfs 0/6 theo thiết kế. | [Smoke 7B local](../../VietLawAssist_Cloud_V2/eval/overnight_20261211/model_smoke.json) · [Volume](../../VietLawAssist_Cloud_V2/deploy/evidence_20261211/loopback-persistent.log) · [Tmpfs](../../VietLawAssist_Cloud_V2/deploy/evidence_20261211/loopback-ephemeral.log) · [Runbook](../../VietLawAssist_Cloud_V2/deploy/DEMO_RUNBOOK.md) |
| Huấn luyện | Pack v2.2 SFT 1.020/135, DPO 267/43. Audit strict pass trên hai overlay. Fixture CPU và T4 mỗi lượt chạy hai bước. Pilot 7B hoàn tất ba bước trên 12/6 mẫu và nạp lại adapter, chưa có đánh giá C2/C3b. [Biên nhận pilot](../../VietLawAssist_Cloud_V2/training/overnight_20261211/pilot_output/verified_receipt.json) | [Audit pack](../../VietLawAssist_Cloud_V2/training/overnight_20261211/pack_checks.json) · [Audit strict](../../VietLawAssist_Cloud_V2/training/overnight_20261211/audit_original.json) · [Smoke CPU](../../VietLawAssist_Cloud_V2/training/overnight_20261211/cpu_smoke.json) |

## Cổng nộp và xác nhận học vụ

| Cổng | Trạng thái |
|---|---|
| Báo cáo và slide | Có bản tiếng Việt. Cần chốt thông tin bìa và diễn tập hai lượt. |
| Mã nguồn | Baseline ca trực 07b3006. Cần SHA hoặc tag bản giao và dựng từ checkout sạch. |
| Dữ liệu và model | Có manifest theo phép thử. Cần chốt quyền dùng, kho/index, model phục vụ và adapter nếu dùng. |
| Chương trình chạy | Có bằng chứng local. Cần URL HTTPS mạng ngoài qua 7B thật, bản local và video cùng release. |
| Xác nhận học vụ | Xác nhận đăng ký cá nhân, hai biên nhận tiến độ, khối lượng thực hiện và chữ ký GVHD trước bảo vệ. |
