# Bài 5 · Đánh giá và ablation

**35–45 phút.** Thiết kế phép so sánh trả lời được “thay đổi nào làm hệ thống tốt hơn?” và hiểu vì sao kết quả trên một bộ nhỏ có sai số.

## Ca thực tế và bài tự kiểm

- **Ca đạt ở mini-gate 3B.** HOLD_V2_QPPL_012 được từ chối đúng theo nhãn vì thiếu Điều 45 trong kho. [Đầu ra mini-gate](../phu-luc/kiem-dinh/ban-sua/mini24-3b/outputs.jsonl)
- **Ca lỗi hoặc giới hạn.** HOLD_V2_QPPL_002 được runner tính là đã trả lời nhưng gọi khung hình phạt là quy định và ghi chế tài không có. Đọc Khoản 1 Điều 173 để chấm lại. [Đầu ra mini-gate](../phu-luc/kiem-dinh/ban-sua/mini24-3b/outputs.jsonl)
- **Đối chứng ca Điều 173.** So bản sinh sai dù đã nhận đúng khoản với bản dựng trực tiếp từ nguồn đã đối chiếu. Tự chấm giả định, quy định và chế tài rồi mở ngăn căn cứ trên ảnh chạy thật để kiểm ngưỡng và khung phạt. [Bản sinh](../phu-luc/kiem-dinh/snapshot-134-173-174/clause-probe/outputs.jsonl) · [Bản dựng từ nguồn](../phu-luc/kiem-dinh/snapshot-134-173-174/qppl-reviewed/outputs.jsonl) · [Ngăn căn cứ](../phu-luc/kiem-dinh/snapshot-134-173-174/qppl-reviewed/source.png)
- **Lab nhanh.** Từ 24 dòng, đếm 12 answer, 5 abstain và 7 fallback. Giữ mẫu số 24, rồi chấm ba cột riêng cho câu 002 gồm kết luận, căn cứ và barem.

## Dự đoán

Hai lần chạy 24 ca có cùng tên model, điểm trung bình 2,688 và 7,000. Bạn cần kiểm những trường nào trước khi gán phần tăng cho RAG?

## Xem mẫu và làm lab

So sánh phần đầu của [C1](../../../VietLawAssist_Cloud_V2/eval/runs/C1_mini24/decision_gate_report.md) và [C2](../../../VietLawAssist_Cloud_V2/eval/runs/C2_v2_mini24/decision_gate_report.md). Chép hai corpus hash, holdout hash, cấu hình, điểm theo mode và số lần từ chối đúng/sai. Khoanh dòng cho thấy hai snapshot corpus khác nhau.

```powershell
py -3.11 -m pytest VietLawAssist_Cloud_V2/tests/test_eval_pipeline.py -q
```

Chọn hai câu trong output C2, tự chấm theo barem rồi tìm cùng ID trong tệp chấm. Ghi lý do nếu lệch, chẳng hạn trích dẫn tồn tại nhưng chưa đủ hỗ trợ kết luận. Bộ fixture kiểm runner và cách nhập/chấm kết quả. Chất lượng mỗi cấu hình cần được đo trên output thực. [Output C2](../../../VietLawAssist_Cloud_V2/eval/runs/C2_v2_mini24/outputs.jsonl) · [Rubric](../../../VietLawAssist_Cloud_V2/contracts/eval_rubric_schema.json) · [Điểm judge](../../../VietLawAssist_Cloud_V2/eval/judge_replies/C2_v2_mini24/)

## Đổi một biến

Thiết kế A/B dùng cùng câu hỏi, model, corpus, tham số sinh, prompt, solver và người chấm. Chỉ bật/tắt reranker. Ghi cả Recall@5, điểm barem theo dạng đề, tỉ lệ đạt, kết quả từ chối và độ trễ. Giữ câu hỏi ngoài corpus làm nhóm riêng. Khi mẫu nhỏ, ghi số đếm như `5/5` cạnh phần trăm.

C1 là zero-shot, C2 dùng tuyến RAG và symbolic đầy đủ, C3a mô phỏng tuyến FTS cũ, C3b và C4 dùng tuyến đầy đủ với checkpoint tương ứng do người chạy truyền vào. Khi so sánh checkpoint, xác nhận model ID và trọng số thật sự được phục vụ. Luyện thiết kế trên bộ dev trước, sau đó đánh giá cấu hình đã chốt trên holdout cố định.

**Tự kiểm.** Nếu 5/5 câu ngoài corpus được từ chối nhưng 8/19 câu có căn cứ cũng bị từ chối, precision và recall từ chối là bao nhiêu? [Gợi ý bài 5](../phu-luc/goi-y.md#bài-5)

**Kiểm người chấm.** Cả 33 ca slot tham chiếu qua comparator bản sửa. Ở `W4_INH_10`, tráo tên Hùng và Minh làm sai người nhận 300 và 500 triệu. Comparator trong hồ sơ cũ bỏ sót, còn bản sửa bắt được lỗi khi so theo từng người. Viết tiêu chí ghép danh tính trước khi tính sai số. [Replay gốc](../phu-luc/kiem-dinh/bang-chung/slot-replay-33.json) · [Hồ sơ bản sửa](../phu-luc/kiem-dinh/ket-qua-ban-sua.md)

**Kiểm ngân sách sinh.** Lượt mini-gate chạy thật có 0 lỗi runner, nhưng 12/19 ca gọi model chưa có `answer` vì đã chạm giới hạn 160 token sinh. Đếm riêng request thành công, câu trả lời có nội dung và câu đã chấm được theo barem. [Mini-gate 24 ca](../phu-luc/kiem-dinh/bang-chung/c2-mini24-live.jsonl)

Đọc sâu [runner ablation](../../../VietLawAssist_Cloud_V2/eval/run_ablation.py) và [quy trình chấm](../../../VietLawAssist_Cloud_V2/eval/PHASE_3B_MANUAL_GUIDE.md). Sang [bài 6](../04-huan-luyen/06-training-data.md).
