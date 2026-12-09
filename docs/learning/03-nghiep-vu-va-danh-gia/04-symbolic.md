# Bài 4 · Trích xuất, solver và barem

**35–45 phút.** Theo dõi ba đầu ra riêng: dữ kiện có cấu trúc, phép giải của solver và lời giải theo barem.

## Ca thực tế và bài tự kiểm

- **Ca đạt ở bản sửa.** HOLD_V2_AGE_001 kết luận K 15 tuổi không chịu TNHS với tình huống thuộc Khoản 1 Điều 171. Lời giải có Điều 9 và Khoản 2 Điều 12 BLHS. [Đầu ra từng ca](../phu-luc/kiem-dinh/ban-sua/mini24-3b/outputs.jsonl)
- **Ca lỗi hoặc giới hạn.** Lượt replay của bridge cũ khớp 6/18 ca thừa kế và hỏi làm rõ 12/18. Độ phủ của bộ tính trên slot chuẩn và độ phủ khi hỏi bằng văn bản cần đo riêng. [Hồ sơ bản sửa](../phu-luc/kiem-dinh/ket-qua-ban-sua.md)
- **Lab nhanh.** Giữ nguyên đề tuổi, bỏ khoản và khung hình phạt. Kiểm máy có hỏi đủ dữ kiện không. Với thừa kế, so phân bổ theo từng tên trước khi cộng tổng.

## Dự đoán

Với bộ dữ kiện tham chiếu của bài 1, đổi rõ “Quang là con của người mất, 12 tuổi” thành “Quang là con của người mất, 19 tuổi, khỏe mạnh”. Khi mọi trường khác giữ nguyên, dự đoán ai còn thuộc diện cần kiểm theo Điều 644.

## Xem mẫu và làm lab

```powershell
py -3.11 -m pytest VietLawAssist_Cloud_V2/tests/test_inheritance_v2.py -q -k 'forced_heir or hamilton'
py -3.11 -m pytest VietLawAssist_Cloud_V2/tests/test_criminal_age_v2.py -q
```

Đọc đầu vào và assertion của hai test thừa kế trước khi xem số ca qua. Solver dùng phân số chính xác, sau đó dùng phương pháp phần dư lớn nhất để phân bổ đồng lẻ và bảo toàn tổng. Với tuổi chịu TNHS, lần ca biên qua tuổi, tội danh, khoản và khung hình phạt để thấy vai trò của Điều 9 và Điều 12 BLHS 2015.

## Đổi một biến

Trong đoạn Python của bài 1, trước khi gọi `model_validate`, tạo bản sao `reference_slots` bằng `copy.deepcopy`. Sửa người có `id == "c2"` thành `age = 19` và `is_minor = False`, giữ quan hệ `CHILD` và các trường còn lại. Chạy solver với hai bản. Ghi cờ Điều 644, phần của vợ, phần Quang, phần theo di chúc và kiểm tổng. Thử bằng ca đã làm rõ quan hệ trong đề để loại bỏ điểm mơ hồ của benchmark.

Để chấm lời giải, đánh dấu từng bước của barem thừa kế: di sản ròng, suất theo luật, phần bắt buộc, phân bổ theo di chúc và tổng kết. Với `VPPL_ELEMENTS`, kiểm xác định vi phạm, bốn yếu tố cấu thành và loại vi phạm. Với `TRUE_FALSE`, kiểm kết luận, căn cứ và giải thích hoặc phản ví dụ phù hợp.

**Tự kiểm.** Nếu kết quả solver đúng với dữ kiện thực tế nhưng lời giải bỏ một bước barem, chỉ số nào cần giảm và phép thử nào chứng minh phần tính vẫn đúng? [Gợi ý bài 4](../phu-luc/goi-y.md#bài-4)

**Ca kiểm API.** `W4_INH_09` có di sản 500 triệu và đề nói không còn người thừa kế hợp lệ. Cùng API, gửi `query` thì xuất hiện hai người nhận mỗi người 250 triệu, còn gửi `case_state` chuẩn thì toàn bộ thuộc Nhà nước theo benchmark. Cả hai phép chia đều bảo toàn tổng. So dữ kiện ở từng nhánh trước khi đọc phép tính. [Phản hồi từng ca](../phu-luc/kiem-dinh/bang-chung/verification-api.json)

**Ca kiểm lời giải.** Trong `HOLD_V2_INHERIT_001`, anchor live tính 600 triệu di sản và 150 triệu mỗi người, nhưng lời giải hiển thị chia 1,2 tỷ và cho 300 triệu mỗi người. So hai trường `payloads.symbolic_anchor` và `answer` để tìm tầng đầu tiên sai về số tiền. [Trace SSE](../phu-luc/kiem-dinh/bang-chung/cloud-sse.jsonl)

**Sau bản sửa.** Cùng ca trên, lời giải được dựng từ kết quả solver và cả bốn người nhận đúng 150 triệu. Hãy so với ca mà hệ thống hỏi lại vì thiếu dữ kiện để thấy hai điều kiện khác nhau của cùng đường xử lý. [Bằng chứng trước/sau](../phu-luc/kiem-dinh/ket-qua-ban-sua.md)

Đọc sâu [solver thừa kế](../../../VietLawAssist_Cloud_V2/symbolic/inheritance_v2.py) và [solver tuổi chịu TNHS](../../../VietLawAssist_Cloud_V2/symbolic/criminal_age_v2.py). Sang [bài 5](05-evaluation.md).
