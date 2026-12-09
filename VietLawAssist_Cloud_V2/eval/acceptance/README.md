# Bộ 40 ca chấm mù Pháp luật đại cương

**Bản nháp chờ người có chuyên môn pháp lý rà soát.** Đây là ca tổng hợp do một phiên Codex soạn riêng theo barem DUT và danh mục nguồn của dự án. Chưa dùng để kết luận nghiệm thu, chưa có điểm, chưa có xác nhận của giảng viên. Các tình huống yêu cầu chọn phiên bản luật theo ngày đã ghi ngày, các ca hình sự có ngày đều đặt trong năm 2024. Người rà soát cần xác nhận văn bản và hiệu lực tương ứng trước khi ký nhãn.

- [Đề kiểm](questions.json) gồm 40 câu tiếng Việt. Mỗi câu có mã và đề, đủ năm ca cho mỗi nhóm trong tám nhóm DUT. Mã theo thứ tự xen kẽ, không chứa tên nhóm hay đáp án.
- [Đáp án dự kiến](answer_key.json) gồm 36 câu cần trả lời, hai ca làm rõ và hai ca từ chối ngoài phạm vi. Mỗi ca có kết luận hoặc hành vi kỳ vọng, ID nguồn tham chiếu và ba mục đối chiếu theo mã tiêu chí trong [barem](../../contracts/eval_rubric_schema.json).
- [Hash khóa](SHA256SUMS) ghim nội dung UTF-8 LF của cả hai tệp. Khi cần sửa nhãn sau review, giữ biên bản lý do và tạo phiên bản mới với hash mới trước khi gửi đề chạy.

## Phân quyền và chấm

1. Người chạy nhận riêng `questions.json`. Gửi đúng `question` qua luồng chat thường với `archetype_mode=AUTO`, tạo phiên mới cho từng câu và ghi `id` ở log thử nghiệm. Giữ mã ứng viên, snapshot corpus, model, cấu hình và đầu ra hiển thị. Đề sạch không theo schema holdout của runner hiện tại vì không mang nhãn `mode`.
2. Người giữ nhãn khóa bộ trước khi xem đáp án ứng viên. Sau khi lưu kết quả hãy ghép theo `id` để chấm riêng trạng thái vận hành, kết luận, căn cứ và từng tiêu chí barem. Kiểm tra căn cứ có thực sự hỗ trợ phát biểu, ngoài việc đối chiếu số điều. ID trong khóa gợi nguồn mục tiêu cho phép đo truy xuất. Khi chấm nội dung, nguồn tương đương hợp lệ có thể được người chấm chấp nhận và giải thích.
3. Giữ mọi ca trong mẫu số. Lỗi mạng, câu rỗng, bị cắt, thiếu kết thúc hoặc fallback được ghi đúng trạng thái. Với ca hỏi làm rõ và từ chối, đối chiếu đúng giới hạn mong đợi, câu hỏi bổ sung có ích và mức độ tránh bịa dữ kiện, rồi ghi riêng với nhóm cần lời giải.
4. Xác nhận chuyên môn trên từng nhãn và ghi người rà soát, phiên bản pháp luật và bất đồng còn mở. Điểm chỉ có giá trị trên mã ứng viên và hash dữ liệu đã chạy. Người sửa ứng viên giữ bộ này ngoài dữ liệu huấn luyện và dữ liệu dùng để điều chỉnh hệ thống.

## Kiểm hash

Chạy PowerShell tại thư mục này.

```powershell
Get-Content SHA256SUMS | ForEach-Object {
    $expected, $name = $_ -split '  ', 2
    if ((Get-FileHash -LiteralPath $name -Algorithm SHA256).Hash -ne $expected) {
        throw "Hash không khớp cho $name"
    }
    Write-Output "$name OK"
}
```

Nguồn pháp luật để đối chiếu khi duyệt nhãn gồm Bộ luật Dân sự số 91/2015/QH13, Bộ luật Hình sự số 100/2015/QH13 đã sửa đổi theo Luật 12/2017/QH14 cho các mốc 2024, Bộ luật Lao động số 45/2019/QH14 và Luật Hôn nhân và gia đình số 52/2014/QH13. Nhãn lý luận dùng các mục giáo trình theo ID ghi trong đáp án. Kiểm cấu trúc và khớp ID kho thực hiện ở bước kỹ thuật, còn nội dung chờ rà soát pháp lý. [Cơ sở dữ liệu quốc gia về văn bản pháp luật](https://vbpl.vn/) · [Cổng văn bản Chính phủ](https://vanban.chinhphu.vn/)
