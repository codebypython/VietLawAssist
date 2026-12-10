# Kịch bản bảo vệ VietLawAssist Cloud V2

**Thời lượng dự kiến 8 phút 30 giây.** Dùng [slide tiếng Việt](Slide_Bao_Ve_VietLawAssist.pptx) và [báo cáo](Bao_Cao_PBL6_VietLawAssist_Cloud_V2.docx). Bằng chứng dưới đây thuộc các lần chạy có định danh riêng.

| Thời gian | Slide | Trình bày và thao tác |
|---|---:|---|
| 0:00–0:50 | 1–2 | “Sinh viên cần kiểm được kết luận, căn cứ và phép chia. Đề thiếu dữ kiện cần được hỏi lại.” Nêu đối tượng và phạm vi Cloud V2. |
| 0:50–1:55 | 3–4 | Vẽ theo luồng Web → FastAPI → retrieval/solver → câu trả lời. Giải thích FTS, BGE-M3, RRF và rerank. Nêu 59,23% → 71,86% trên 93 câu Holdout100 có nhãn nguồn. |
| 1:55–3:45 | 5–7 | Nêu M4 273/35 điểm ngoài bẫy, 323/40 toàn bộ và 2 lỗi. Mở VPPL_01 và TF_03. P6-05 có 33/33 test pháp lý/đóng gói. Trong lượt LAW chốt với FTS và 7B, B đạt 7/10 ở ca Điều 134. TF_03 chỉ hiện nguồn dù Điều 630 hạng 1. Mỗi vế trả lời 1/2 ca, cổng FAIL. |
| 3:45–4:45 | 8–9 | C2/C3b giữ chung model nền để đo tác dụng của adapter. Fixture T4 hoàn tất hai bước trên token tổng hợp. Pilot Qwen 7B hoàn tất ba bước trên tập riêng 12/6 mẫu và nạp lại adapter. Hiệu quả C2/C3b còn chờ chấm. Chỉ rõ kết quả TLS loopback dùng fixture. |
| 4:45–7:25 | 10 | Gửi D1. Mở Điều 651 và đối chiếu 600 triệu chia bốn phần bằng nhau. Tải lại phiên. Gửi đề về tuổi TNHS thiếu điều khoản và quan sát câu hỏi làm rõ. |
| 7:25–8:30 | 11 | Kết luận về lợi ích retrieval, lỗi còn mở và phạm vi triển khai. Nêu phần học vụ do GVHD xác nhận và mời hội đồng hỏi về ca sai. |

## Trình diễn trực tiếp

1. Trước giờ trình bày, kiểm phiên bản giao diện, hash corpus và model ID; kiểm readiness và thực hiện một câu khởi động. Chọn đường dùng đúng bằng chứng của phiên. [Runbook](../../VietLawAssist_Cloud_V2/deploy/DEMO_RUNBOOK.md)
2. **D1.** “Ông A và bà B có tài sản chung là 1,2 tỷ đồng. Ông A chết không để lại di chúc. Hàng thừa kế thứ nhất còn vợ là bà B, 2 con thành niên C1, C2 và mẹ đẻ là bà M. Hãy chia di sản thừa kế.” Mở căn cứ Điều 651, đọc bảng 150 triệu đồng/người, kiểm tổng 600 triệu rồi tải lại phiên. [Ảnh và log Edge M4](../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/e2e/e2e-d1-d4.json)
3. **Đề thiếu dữ kiện.** Mở ca BLIND_AGE_04 hoặc gửi lại nguyên văn từ tập đóng băng. Quan sát câu hỏi về khoản hoặc mức cao nhất của khung hình phạt trước khi kết luận tuổi chịu TNHS. [Phiếu M4](../../VietLawAssist_Cloud_V2/eval/acceptance/m4_qwen7b/blind40_manual_audit.json)
4. Mốc OPS đã có một lượt Edge HTTPS loopback qua 7B thật trên P6-05. Ca OPS là tra Điều 644. Nếu demo lỗi, nêu rõ môi trường rồi dùng ảnh Edge M4 và phiếu chấm lịch sử. Cổng ngoài LAN cần đo riêng. [Log 7B localhost](../../VietLawAssist_Cloud_V2/deploy/evidence_20261211/p605-browser-qwen.json)

## Ba câu phản biện

- **Tìm được luật vì sao vẫn sai?** Ca TF_03 có Điều 630 hạng 1 ở B, nhưng mệnh đề mâu thuẫn với căn cứ và self-repair chưa qua, nên giao diện chỉ hiện nguồn. [Phiếu EVAL](../../VietLawAssist_Cloud_V2/eval/overnight_20261211/barem_fts_final_originals.json)
- **33/33 chứng minh điều gì?** Bộ pháp lý/đóng gói đạt trên snapshot được đối chiếu. Chất lượng lời giải cần đánh giá riêng trên đầu ra của 7B. [Biên bản 04:03](../../docs/learning/demo-pbl6/WARROOM_20261211.md)
- **Đã đủ chứng cứ adapter cải thiện chưa?** Cần điểm chấm cặp C2/C3b cùng cấu hình. Hai bước T4 đã hoàn tất trên fixture, và pilot 7B ba bước chỉ kiểm vòng huấn luyện nhỏ, lưu và nạp adapter. [Hồ sơ TRAIN](../../VietLawAssist_Cloud_V2/training/overnight_20261211/README.md)
