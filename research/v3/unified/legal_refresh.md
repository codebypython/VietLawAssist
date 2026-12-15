# Rà soát thay đổi văn bản pháp luật

Khi có văn bản ban hành mới, sửa đổi, bổ sung, thay thế, đình chỉ hoặc bãi bỏ, Kiên lưu bản công bố chính thức của Việt Nam và cập nhật các điều khoản bị ảnh hưởng. VietLawAssist tiếp tục dùng phiên bản đã lưu phù hợp với ngày áp dụng. Mốc đối chiếu kho cho biết nguồn đã được rà đến ngày nào.

## Chuẩn bị hồ sơ

- Lấy văn bản từ Cơ sở dữ liệu quốc gia về văn bản pháp luật, Công báo hoặc Cổng thông tin điện tử Chính phủ. Đọc văn bản ký chính thức và kiểm chính xác điều khoản hiệu lực, chuyển tiếp và ngoại lệ. Với bản scan, kiểm ảnh trang gốc cùng phần OCR.
- Giữ bản gốc, URL, SHA-256, số hiệu và vị trí đoạn làm căn cứ. Kho lưu trích đoạn theo Điều, khoản, điểm.
- Lập hai tệp UTF-8 có cùng phạm vi danh mục. Tệp trước là danh sách đã ghi nhận. Tệp mới gồm các bản ghi tiếp tục theo dõi và văn bản mới. Giữ các dòng còn theo dõi khi chỉ bổ sung một văn bản. Điều này phân biệt văn bản thêm với dòng biến mất khỏi danh mục. Ghi ngày quan sát theo ngày Việt Nam.
- Mỗi mục có một số hiệu ổn định duy nhất. SHA-256 là mã băm byte của tệp gốc làm chứng. Khi chưa xác định được phạm vi sửa, để changes là mảng rỗng.

Ví dụ dưới đây dùng số hiệu và mã băm giả lập.

~~~json
{
  "schema": 1,
  "index_url": "https://congbao.chinhphu.vn/",
  "observed_on": "2026-12-15",
  "entries": [
    {
      "instrument": "1/SYNTHETIC",
      "issued_on": "2026-12-15",
      "url": "https://datafiles.chinhphu.vn/cpp/files/vbpq/example.pdf",
      "sha256": "1111111111111111111111111111111111111111111111111111111111111111",
      "changes": [
        {
          "article_id": "BLDS2015_D458",
          "clause": "1",
          "point": "đ",
          "action": "sua_doi",
          "effective_from": "2027-01-01",
          "effective_to": null,
          "locator": "Trang 3, Điều 1 khoản 2 và trang 5, điều hiệu lực"
        }
      ]
    }
  ]
}
~~~

Dùng null cho khoản hoặc điểm khi chưa đến cấp đó. Giá trị action gồm bo_sung, sua_doi, thay_the, dinh_chi, bai_bo. effective_to là ngày kết thúc loại trừ nếu biết. Khi ngày có hiệu lực đứng trước ngày ban hành, báo cáo gắn before_publication để rà riêng căn cứ hồi tố.

## So sánh hai lượt quan sát

Chạy từ worktree với Python của môi trường backend. Dùng mã băm đã ghi cùng mỗi biên nhận khi lưu hồ sơ và chọn tệp kết quả mới.

~~~powershell
$python = "$env:USERPROFILE/.codex/vietlaw-v3/04-execution/envs/backend/Scripts/python.exe"
& $python -B -m research.v3.unified.legal_refresh --baseline $baselinePath --baseline-sha256 $baselinePin --observed $observedPath --observed-sha256 $observedPin --output $reviewOut
~~~

| Giá trị event | Việc cần rà |
|---|---|
| new_publication | Đọc văn bản và đối chiếu tọa độ, kể cả văn bản công bố trước ngày hiệu lực. |
| changed_record | So nguồn và SHA cũ/mới. Kiểm đính chính và xác định thay đổi thực chất. |
| missing_record | Kiểm lại bộ lọc danh mục, phân trang và nguồn chính thức. Một mục mất khỏi danh mục chưa xác nhận bãi bỏ. |
| known_boundary | Kiểm ngày hiệu lực đã bước qua kể từ biên nhận trước, gồm cả ngày hết đình chỉ nếu có. |

Báo cáo chỉ ghi các mục cần rà. Công cụ kiểm tính toàn vẹn của hai hồ sơ đầu vào, URL từ danh mục nguồn chính thức và cấu trúc tọa độ. Người phụ trách đối chiếu SHA của tệp gốc và đoạn tại mỗi vị trí dẫn chứng. Có thể chạy định kỳ bằng hồ sơ mới. Mỗi lần chạy chỉ đọc đầu vào và ghi báo cáo riêng.

## Cập nhật phiên bản sau khi rà

1. Ghi ngày hiệu lực riêng cho từng thay đổi. Đóng khoảng phiên bản cũ ở ngày hiệu lực đã biết và giữ bản cũ cho ngày trước đó. Khi thay một khoản, dựng lại bản Điều đầy đủ và giữ nguyên các khoản còn lại. Nếu bãi bỏ, kết thúc phiên bản đã lưu tại ngày bãi bỏ. Với đình chỉ có thời hạn, giữ khoảng không áp dụng và ghi lại bản được khôi phục dựa trên căn cứ công bố.
2. Dùng mô-đun nguồn đã áp dụng cho luật đó và giữ biên nhận trích dẫn theo cấu trúc legal_editions, legal_units và legal_transition. Với 01/03/2027 của Luật 52/2026/QH16, xem hồ sơ rà Điều 112, Điều 143 và dẫn chiếu liên quan. [Hồ sơ thay đổi BLLĐ](../knowledge/labor_amendment.py) · [Trình rà nguồn xã hội](law_social.py)
3. Dựng CSDL vào thư mục ứng viên riêng rồi so với bản đang dùng. Kiểm ngày ngay trước, đúng ngày và sau từng chuyển tiếp, trích dẫn ở cấp khoản/điểm và những điều khoản hết hiệu lực. Chạy lại bộ phát triển và kiểm gói staging. Ghim SHA của nguồn, biên nhận và CSDL mới.
4. Kiên cập nhật bản ứng viên đã xác nhận. Chỉ ghi mốc đối chiếu mới theo phạm vi đã thực sự rà. RAG chọn phiên bản đã nhập cho đúng ngày áp dụng. Với bản thay thế chưa có văn bản đã xác minh trong kho, phản hồi nêu phạm vi kho và phần thiếu căn cứ.

## Phát hiện thay đổi trên nguồn công khai

Chạy từ thư mục gốc dự án với Python 3.11. Dùng biến `$knowledge` cho thư mục chứa hồ sơ gốc `03-knowledge` và `unified`. Trỏ `$receipts` tới thư mục lưu biên nhận ngoài Git.

~~~powershell
python -B -m research.v3.unified.official_content --knowledge $knowledge --output $receipts --check
~~~

Khi cần kiểm tra định kỳ, thêm `--interval-hours 24` hoặc khoảng giờ phù hợp. Tiến trình chạy ở cửa sổ hiện tại tới khi người vận hành dừng bằng Ctrl+C. Website vẫn giải bài độc lập với tiến trình này. Chạy không có `--check` chỉ kiểm hồ sơ cục bộ, không kết nối mạng.

Công cụ chỉ gửi yêu cầu GET tới trang chủ Công báo, trang VBPL của BLDS và Luật 52/2026/QH16, cùng PDF 135/VBHN-VPQH trên Cổng Thông tin điện tử Chính phủ. So nội dung từng điều đã chuẩn hóa trên VBPL và so toàn bộ byte của PDF. Các mục liên kết trên trang chủ Công báo được so với lần đọc thành công trước. Phạm vi này có thể bỏ sót văn bản giữa hai lượt kiểm tra, văn bản nằm ở trang khác và thay đổi chỉ xuất hiện ở một văn bản sửa đổi. Cần rà danh mục đầy đủ trước khi thay mốc chung của kho.

Mỗi lượt tạo một biên nhận JSON mới có ngày giờ, nguồn và thay đổi cần xem. Chạy một lượt trả mã 0 khi khớp hoặc mới lập mốc danh mục, 1 khi có thay đổi cần rà, 2 khi có nguồn chưa thể xác minh. Nếu một nguồn lỗi, lần sau tiếp tục so với lần đọc được gần nhất. Việc đổi liên kết hoặc tiêu đề chỉ là tín hiệu để đọc lại văn bản. Dùng quy trình phía trên để ghi nhận thay đổi theo điều, khoản và điểm. Công cụ không chỉnh CSDL, không dịch ngày đối chiếu và không huấn luyện lại mô hình.
