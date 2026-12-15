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
