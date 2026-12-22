# Bổ sung Điều 66 Luật Hôn nhân và gia đình năm 2014

Điều 66 giải quyết tài sản của vợ chồng khi một bên chết hoặc bị Tòa án tuyên bố đã chết. Khoản 2 mặc định chia đôi tài sản chung khi có yêu cầu chia di sản, có ngoại lệ khi vợ chồng thỏa thuận về chế độ tài sản. Phần của người chết chia theo pháp luật về thừa kế.

## Nguồn và phạm vi

- Bản toàn văn của Cơ sở dữ liệu quốc gia và bản ghi Bộ Tư pháp số 36870 khớp nguyên văn bốn khoản. Tiêu đề có HTML ID `faf58f24-df57-11f0-88e1-c102b0546ec7`. Bốn đoạn có vị trí 317–320 theo biên nhận `source-units-003/family.json`. Mã băm văn bản sau chuẩn hóa `1dbc00bbc6e3ebeca00e477da89fab506f3bf5838809ebb2f41990d8ea7e3691`. [Toàn văn Điều 66](https://vbpl.vn/van-ban/chi-tiet/luat-hon-nhan-va-gia-dinh-so-52-2014-qh13--36870#faf58f24-df57-11f0-88e1-c102b0546ec7) · [Bản ghi Bộ Tư pháp](https://vbpl-bientap-gateway.moj.gov.vn/api/qtdc/public/doc/36870)
- Đã đối chiếu trực quan cả bốn khoản tại trang PDF và trang in 22 của bản ký. Cơ chế tái lập ghim mã băm PDF và ảnh OCR của 43 trang, dùng OCR để xác minh vị trí và dùng văn bản Bộ Tư pháp để xác lập chữ. Điều 132 ở trang 43 và bản ghi Chính phủ cùng xác nhận hiệu lực 01/01/2015. [Bản ký](https://datafiles.chinhphu.vn/cpp/files/vbpq/2014/08/52_honnhan_gd.signed.pdf#page=22) · [Thông tin ngày hiệu lực](https://vanban.chinhphu.vn/?pageid=27160&docid=175351)
- Bản ghi Bộ Tư pháp trả trạng thái `CHL`, chưa ghi ngày hết hiệu lực và danh sách văn bản liên quan rỗng. Bản tra ngày giữ mốc xác minh 14/12/2026 của kho 037. Điều 131 đặt yêu cầu xét riêng quan hệ xác lập trước 01/01/2015. Trong bài A–B–C–D–E, việc hai người sở hữu mỗi người một nửa là dữ kiện đề đã xác định.

## Dựng và kiểm tra

Từ checkout gốc của mã nguồn hiện hành, mở PowerShell. Đặt thư mục đầu ra mới trên ổ D. Dùng lại hồ sơ đầu vào `unified/legal-family` đã ghim từng byte và bản `civil.db` trong gói 037.

~~~powershell
$handoffHome = 'C:/Users/kien1/.codex/vietlaw-v3'
$python = "$handoffHome/04-execution/envs/backend/Scripts/python.exe"
$base = "$handoffHome/unified/ops-007/integration-037/quality-clean/webroot/civil.db"
$legalSource = "$handoffHome/unified/legal-family"
$output = 'D:/VietLawData/vla-exams-031/estate-edition/rebuilt'
$env:VLA_ESTATE_HOME = $handoffHome
& $python -B -m research.v3.knowledge.estate_edition --base $base --sources $legalSource --output $output
& $python -B -m pytest -q -p no:cacheprovider -o asyncio_default_fixture_loop_scope=function engine/tests/test_v31_estate_edition.py
~~~

Dùng `$output/vietlaw_legal.db` cho tham số `--legal` của trình dựng gói staging. Xác minh mã băm theo trường `candidate_sha256` trong `audit.json`. Xuất bản từ đầu ra đã khóa theo quy trình phát hành hiện hành.

| Kho | Bài luật | Khoản cũ | Phiên bản ngày | Đơn vị phiên bản ngày |
|---|---:|---:|---:|---:|
| 037 | 883 | 3.796 | 910 | 4.831 |
| 037 + Điều 66 | 884 | 3.800 | 911 | 4.836 |

Python backend dùng SQLite 3.45.1. Hai lượt dựng cho cùng mã băm kho `029d49e31d3585931e571df5bd89edbd71736735ded5dc45710d2e7cdbe9130b`. Kiểm thử gồm nhãn khoản, trước và sau mốc hiệu lực, tra cứu bài mẫu ở tháng 03/2025, từ chối ghi đè bản dựng và từ chối kho gốc sai mã băm.
