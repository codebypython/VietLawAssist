# DANH MỤC THAM CHIẾU KHO LUẬT ĐÓNG BĂNG (VIETLAW_V2 CLEAN 2026) CHO BIÊN SOẠN HẠT GIỐNG V2.2

- **Corpus SHA-256:** `e67df632f17d7924e8f7840e2b1e41270e941f393a74a62a883dfc3eb609d2b9`
- **Tổng số điều luật (`articles`):** `263` (248 đang hiệu lực, 15 hết hiệu lực lịch sử)
- **Tổng số khoản/điểm (`article_clauses`):** `998`
- **Tổng số mục giáo trình (`textbook_chunks`):** `71`
- **Tập kiểm thử đóng băng (`holdout_v2.json`):** `100` chủ đề cấm trùng lặp
- **Nguyên tắc biên soạn LIMA v2.2:** Không sao chép/paraphrase các chủ đề trong Mục 4; mỗi `scenario_family_id` tối đa `3` biến thể; đảm bảo `VPPL_ELEMENTS` có `>= 25%` ca không cấu thành VPPL (Điều 20, 21, 22, 23 BLHS 2015, chưa đủ tuổi) và `CIVIL_INHERIT` không viện dẫn Điều 644 khi không có di chúc.

---

## 1. Thống kê 17 Văn bản Pháp luật trong `vietlaw_v2.db`

| Mã văn bản (`law_code`) | Tên văn bản | Tổng điều | Hiệu lực |
| :--- | :--- | :---: | :---: |
| `BLDS2015` | Bộ luật Dân sự năm 2015 | 78 | 78 |
| `BLHS2015` | Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017 và Luật số 86/2025/QH15) | 72 | 72 |
| `BLLD2019` | Bộ luật Lao động năm 2019 | 19 | 19 |
| `BLTTHS2015` | Bộ luật Tố tụng hình sự năm 2015 | 1 | 1 |
| `HNGD2014` | Luật Hôn nhân và Gia đình năm 2014 | 19 | 19 |
| `HP2013` | Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam năm 2013 | 33 | 33 |
| `LDD2013` | Luật Đất đai năm 2013 (đã hết hiệu lực bởi Luật Đất đai 2024) | 1 | 0 |
| `LDD2024` | Luật Đất đai năm 2024 | 2 | 2 |
| `ND1442021` | Nghị định 144/2021/NĐ-CP (đã hết hiệu lực bởi Nghị định 282/2025/NĐ-CP) | 5 | 0 |
| `ND1682024` | Nghị định 168/2024/NĐ-CP quy định xử phạt vi phạm hành chính về trật tự, an toàn giao thông trong lĩnh vực giao thông đường bộ | 1 | 1 |
| `ND2822025` | Nghị định 282/2025/NĐ-CP quy định xử phạt vi phạm hành chính trong lĩnh vực an ninh, trật tự, an toàn xã hội; phòng, chống tệ nạn xã hội; phòng, chống bạo lực gia đình | 2 | 2 |
| `PCTN2018` | Luật Phòng, chống tham nhũng năm 2018 | 4 | 4 |
| `TCTAND2024` | Luật Tổ chức Tòa án nhân dân năm 2024 (sửa đổi, bổ sung năm 2025 theo Luật số 81/2025/QH15) | 1 | 1 |
| `TTATGTDB2024` | Luật Trật tự, an toàn giao thông đường bộ năm 2024 | 2 | 2 |
| `VBQPPL2015` | Luật Ban hành văn bản quy phạm pháp luật năm 2015 (đã hết hiệu lực bởi Luật số 64/2025/QH15) | 9 | 0 |
| `VBQPPL2025` | Luật Ban hành văn bản quy phạm pháp luật năm 2025 (sửa đổi, bổ sung bởi Luật số 87/2025/QH15) | 3 | 3 |
| `XLVPHC2012` | Luật Xử lý vi phạm hành chính năm 2012 (sửa đổi, bổ sung năm 2020) | 11 | 11 |

---

## 2. Danh mục Đầy đủ 263 Điều luật (`articles`)

| Mã ID (`doc_id`) | Mã luật | Điều | Hiệu lực | Tiêu đề điều | Tóm tắt 1 dòng |
| :--- | :--- | :---: | :---: | :--- | :--- |
| `BLDS2015_D1` | `BLDS2015` | 1 | ACTIVE | Điều 1. Phạm vi điều chỉnh | Bộ luật này quy định địa vị pháp lý, chuẩn mực pháp lý về cách ứng xử của cá nhân, pháp nhân; quyền, nghĩa vụ về... |
| `BLDS2015_D3` | `BLDS2015` | 3 | ACTIVE | Điều 3. Các nguyên tắc cơ bản của pháp luật dân sự | 1. Mọi cá nhân, pháp nhân đều bình đẳng, không được lấy bất kỳ lý do nào để phân biệt đối xử. 2. Cá nhân, pháp... |
| `BLDS2015_D5` | `BLDS2015` | 5 | ACTIVE | Điều 5. Áp dụng tập quán | 1. Tập quán là quy tắc xử sự có nội dung rõ ràng để xác định quyền, nghĩa vụ của cá nhân, pháp nhân trong quan hệ... |
| `BLDS2015_D16` | `BLDS2015` | 16 | ACTIVE | Điều 16. Năng lực pháp luật dân sự của cá nhân | 1. Năng lực pháp luật dân sự của cá nhân là khả năng của cá nhân có quyền dân sự và nghĩa vụ dân sự. 2. Mọi cá... |
| `BLDS2015_D19` | `BLDS2015` | 19 | ACTIVE | Điều 19. Năng lực hành vi dân sự của cá nhân | Năng lực hành vi dân sự của cá nhân là khả năng của cá nhân bằng hành vi của mình xác lập, thực hiện quyền, nghĩa... |
| `BLDS2015_D20` | `BLDS2015` | 20 | ACTIVE | Điều 20. Người thành niên | 1. Người thành niên là người từ đủ mười tám tuổi trở lên. 2. Người thành niên có năng lực hành vi dân sự đầy đủ... |
| `BLDS2015_D21` | `BLDS2015` | 21 | ACTIVE | Điều 21. Người chưa thành niên | 1. Người chưa thành niên là người chưa đủ mười tám tuổi. 2. Giao dịch dân sự của người chưa đủ sáu tuổi do người... |
| `BLDS2015_D22` | `BLDS2015` | 22 | ACTIVE | Điều 22. Mất năng lực hành vi dân sự | 1. Khi một người do bị bệnh tâm thần hoặc mắc bệnh khác mà không thể nhận thức, làm chủ được hành vi thì theo yêu... |
| `BLDS2015_D23` | `BLDS2015` | 23 | ACTIVE | Điều 23. Người có khó khăn trong nhận thức, làm chủ hành vi | 1. Người thành niên do tình trạng thể chất hoặc tinh thần mà không đủ khả năng nhận thức, làm chủ hành vi nhưng... |
| `BLDS2015_D24` | `BLDS2015` | 24 | ACTIVE | Điều 24. Hạn chế năng lực hành vi dân sự | 1. Người nghiện ma túy, nghiện các chất kích thích khác dẫn đến phá tán tài sản của gia đình thì theo yêu cầu của... |
| `BLDS2015_D34` | `BLDS2015` | 34 | ACTIVE | Điều 34. Quyền được bảo vệ danh dự, nhân phẩm, uy tín | 1. Danh dự, nhân phẩm, uy tín của cá nhân là bất khả xâm phạm và được pháp luật bảo vệ. 2. Cá nhân có quyền yêu... |
| `BLDS2015_D74` | `BLDS2015` | 74 | ACTIVE | Điều 74. Pháp nhân | 1. Một tổ chức được công nhận là pháp nhân khi có đủ các điều kiện sau đây: a) Được thành lập theo quy định của Bộ... |
| `BLDS2015_D87` | `BLDS2015` | 87 | ACTIVE | Điều 87. Trách nhiệm dân sự của pháp nhân | 1. Pháp nhân phải chịu trách nhiệm dân sự về việc thực hiện quyền, nghĩa vụ dân sự do người đại diện xác lập, thực... |
| `BLDS2015_D105` | `BLDS2015` | 105 | ACTIVE | Điều 105. Tài sản | 1. Tài sản là vật, tiền, giấy tờ có giá và quyền tài sản. 2. Tài sản bao gồm bất động sản và động sản. Bất động... |
| `BLDS2015_D116` | `BLDS2015` | 116 | ACTIVE | Điều 116. Giao dịch dân sự | Giao dịch dân sự là hợp đồng hoặc hành vi pháp lý đơn phương làm phát sinh, thay đổi hoặc chấm dứt quyền, nghĩa vụ... |
| `BLDS2015_D117` | `BLDS2015` | 117 | ACTIVE | Điều 117. Điều kiện có hiệu lực của giao dịch dân sự | 1. Giao dịch dân sự có hiệu lực khi có đủ các điều kiện sau đây: a) Chủ thể có năng lực pháp luật dân sự, năng lực... |
| `BLDS2015_D122` | `BLDS2015` | 122 | ACTIVE | Điều 122. Giao dịch dân sự vô hiệu | Giao dịch dân sự không có một trong các điều kiện được quy định tại Điều 117 của Bộ luật này thì vô hiệu, trừ... |
| `BLDS2015_D123` | `BLDS2015` | 123 | ACTIVE | Điều 123. Giao dịch dân sự vô hiệu do vi phạm điều cấm của luật, trái đạo đức xã hội | Giao dịch dân sự có mục đích, nội dung vi phạm điều cấm của luật, trái đạo đức xã hội thì vô hiệu. Điều cấm của... |
| `BLDS2015_D124` | `BLDS2015` | 124 | ACTIVE | Điều 124. Giao dịch dân sự vô hiệu do giả tạo | 1. Khi các bên xác lập giao dịch dân sự một cách giả tạo nhằm che giấu một giao dịch dân sự khác thì giao dịch dân... |
| `BLDS2015_D125` | `BLDS2015` | 125 | ACTIVE | Điều 125. Giao dịch dân sự vô hiệu do người chưa thành niên, người mất năng lực hành vi... | 1. Khi giao dịch dân sự do người chưa thành niên, người mất năng lực hành vi dân sự, người có khó khăn trong nhận... |
| `BLDS2015_D126` | `BLDS2015` | 126 | ACTIVE | Điều 126. Giao dịch dân sự vô hiệu do bị nhầm lẫn | 1. Trường hợp giao dịch dân sự được xác lập có sự nhầm lẫn làm cho một bên hoặc các bên không đạt được mục đích... |
| `BLDS2015_D127` | `BLDS2015` | 127 | ACTIVE | Điều 127. Giao dịch dân sự vô hiệu do bị lừa dối, đe dọa, cưỡng ép | Khi một bên tham gia giao dịch dân sự do bị lừa dối hoặc bị đe dọa, cưỡng ép thì có quyền yêu cầu Tòa án tuyên bố... |
| `BLDS2015_D128` | `BLDS2015` | 128 | ACTIVE | Điều 128. Giao dịch dân sự vô hiệu do người xác lập không nhận thức và làm chủ được hành... | Người có năng lực hành vi dân sự nhưng đã xác lập giao dịch vào đúng thời điểm không nhận thức và làm chủ được... |
| `BLDS2015_D129` | `BLDS2015` | 129 | ACTIVE | Điều 129. Giao dịch dân sự vô hiệu do không tuân thủ quy định về hình thức | Giao dịch dân sự vi phạm quy định điều kiện có hiệu lực về hình thức thì vô hiệu, trừ trường hợp sau đây: 1. Giao... |
| `BLDS2015_D130` | `BLDS2015` | 130 | ACTIVE | Điều 130. Giao dịch dân sự vô hiệu từng phần | Giao dịch dân sự vô hiệu từng phần khi một phần nội dung của giao dịch dân sự vô hiệu nhưng không ảnh hưởng đến... |
| `BLDS2015_D131` | `BLDS2015` | 131 | ACTIVE | Điều 131. Hậu quả pháp lý của giao dịch dân sự vô hiệu | 1. Giao dịch dân sự vô hiệu không làm phát sinh, thay đổi, chấm dứt quyền, nghĩa vụ dân sự của các bên kể từ thời... |
| `BLDS2015_D132` | `BLDS2015` | 132 | ACTIVE | Điều 132. Thời hiệu yêu cầu Tòa án tuyên bố giao dịch dân sự vô hiệu | 1. Thời hiệu yêu cầu Tòa án tuyên bố giao dịch dân sự vô hiệu quy định tại các điều 125, 126, 127, 128 và 129 của... |
| `BLDS2015_D133` | `BLDS2015` | 133 | ACTIVE | Điều 133. Bảo vệ quyền lợi của người thứ ba ngay tình khi giao dịch dân sự vô hiệu | 1. Trường hợp giao dịch dân sự vô hiệu nhưng đối tượng của giao dịch là tài sản không phải đăng ký đã được chuyển... |
| `BLDS2015_D158` | `BLDS2015` | 158 | ACTIVE | Điều 158. Quyền sở hữu | Quyền sở hữu bao gồm quyền chiếm hữu, quyền sử dụng và quyền định đoạt tài sản của chủ sở hữu theo quy định của... |
| `BLDS2015_D179` | `BLDS2015` | 179 | ACTIVE | Điều 179. Khái niệm chiếm hữu | 1. Chiếm hữu là việc chủ thể nắm giữ, chi phối tài sản một cách trực tiếp hoặc gián tiếp như chủ thể có quyền đối... |
| `BLDS2015_D186` | `BLDS2015` | 186 | ACTIVE | Điều 186. Quyền chiếm hữu của người không phải là chủ sở hữu | Người không phải là chủ sở hữu có quyền chiếm hữu tài sản theo thỏa thuận với chủ sở hữu hoặc theo quy định của... |
| `BLDS2015_D189` | `BLDS2015` | 189 | ACTIVE | Điều 189. Quyền sử dụng | Quyền sử dụng là quyền khai thác công dụng, hưởng hoa lợi, lợi tức từ tài sản. Quyền sử dụng có thể được chuyển... |
| `BLDS2015_D192` | `BLDS2015` | 192 | ACTIVE | Điều 192. Quyền định đoạt | Quyền định đoạt là quyền chuyển giao quyền sở hữu tài sản, từ bỏ quyền sở hữu, tiêu dùng hoặc tiêu hủy tài sản. |
| `BLDS2015_D385` | `BLDS2015` | 385 | ACTIVE | Điều 385. Khái niệm hợp đồng | Hợp đồng là sự thỏa thuận giữa các bên về việc xác lập, thay đổi hoặc chấm dứt quyền, nghĩa vụ dân sự. |
| `BLDS2015_D407` | `BLDS2015` | 407 | ACTIVE | Điều 407. Hợp đồng vô hiệu | 1. Quy định về giao dịch dân sự vô hiệu từ Điều 123 đến Điều 133 của Bộ luật này cũng được áp dụng đối với hợp... |
| `BLDS2015_D408` | `BLDS2015` | 408 | ACTIVE | Điều 408. Hợp đồng vô hiệu do có đối tượng không thể thực hiện được | 1. Trường hợp ngay từ khi giao kết, hợp đồng có đối tượng không thể thực hiện được thì hợp đồng này bị vô hiệu. 2... |
| `BLDS2015_D463` | `BLDS2015` | 463 | ACTIVE | Điều 463. Hợp đồng vay tài sản | Hợp đồng vay tài sản là sự thỏa thuận giữa các bên, theo đó bên cho vay giao tài sản cho bên vay; khi đến hạn trả... |
| `BLDS2015_D468` | `BLDS2015` | 468 | ACTIVE | Điều 468. Lãi suất | 1. Lãi suất vay do các bên thỏa thuận. Trường hợp các bên có thỏa thuận về lãi suất thì lãi suất theo thỏa thuận... |
| `BLDS2015_D584` | `BLDS2015` | 584 | ACTIVE | Điều 584. Căn cứ phát sinh trách nhiệm bồi thường thiệt hại | 1. Người nào có hành vi xâm phạm tính mạng, sức khỏe, danh dự, nhân phẩm, uy tín, tài sản, quyền, lợi ích hợp pháp... |
| `BLDS2015_D585` | `BLDS2015` | 585 | ACTIVE | Điều 585. Nguyên tắc bồi thường thiệt hại | 1. Thiệt hại thực tế phải được bồi thường toàn bộ và kịp thời. Các bên có thể thỏa thuận về mức bồi thường, hình... |
| `BLDS2015_D586` | `BLDS2015` | 586 | ACTIVE | Điều 586. Năng lực chịu trách nhiệm bồi thường thiệt hại của cá nhân | 1. Người từ đủ mười tám tuổi trở lên gây thiệt hại thì phải tự bồi thường. 2. Người chưa đủ mười lăm tuổi gây... |
| `BLDS2015_D588` | `BLDS2015` | 588 | ACTIVE | Điều 588. Thời hiệu khởi kiện yêu cầu bồi thường thiệt hại | Thời hiệu khởi kiện yêu cầu bồi thường thiệt hại là 03 năm, kể từ ngày người có quyền yêu cầu biết hoặc phải biết... |
| `BLDS2015_D589` | `BLDS2015` | 589 | ACTIVE | Điều 589. Thiệt hại do tài sản bị xâm phạm | Thiệt hại do tài sản bị xâm phạm bao gồm: 1. Tài sản bị mất, bị hủy hoại hoặc bị hư hỏng. 2. Lợi ích gắn liền với... |
| `BLDS2015_D590` | `BLDS2015` | 590 | ACTIVE | Điều 590. Thiệt hại do sức khỏe bị xâm phạm | 1. Thiệt hại do sức khỏe bị xâm phạm bao gồm: Chi phí hợp lý cho việc cứu chữa, bồi dưỡng, phục hồi sức khỏe; Thu... |
| `BLDS2015_D592` | `BLDS2015` | 592 | ACTIVE | Điều 592. Thiệt hại do danh dự, nhân phẩm, uy tín bị xâm phạm | 1. Thiệt hại do danh dự, nhân phẩm, uy tín bị xâm phạm bao gồm: a) Chi phí hợp lý để hạn chế, khắc phục thiệt hại... |
| `BLDS2015_D609` | `BLDS2015` | 609 | ACTIVE | Điều 609. Quyền thừa kế | Cá nhân có quyền lập di chúc để định đoạt tài sản của mình; để lại tài sản của mình cho người thừa kế theo pháp... |
| `BLDS2015_D611` | `BLDS2015` | 611 | ACTIVE | Điều 611. Thời điểm, địa điểm mở thừa kế | 1. Thời điểm mở thừa kế là thời điểm người có tài sản chết. Trường hợp Tòa án tuyên bố một người là đã chết thì... |
| `BLDS2015_D612` | `BLDS2015` | 612 | ACTIVE | Điều 612. Di sản | Di sản bao gồm tài sản riêng của người chết, phần tài sản của người chết trong tài sản chung với người khác. |
| `BLDS2015_D613` | `BLDS2015` | 613 | ACTIVE | Điều 613. Người thừa kế | Người thừa kế là cá nhân phải là người còn sống vào thời điểm mở thừa kế hoặc sinh ra và còn sống sau thời điểm mở... |
| `BLDS2015_D614` | `BLDS2015` | 614 | ACTIVE | Điều 614. Thời điểm phát sinh quyền và nghĩa vụ của người thừa kế | Kể từ thời điểm mở thừa kế, những người thừa kế có các quyền, nghĩa vụ tài sản do người chết để lại. |
| `BLDS2015_D615` | `BLDS2015` | 615 | ACTIVE | Điều 615. Thực hiện nghĩa vụ tài sản do người chết để lại | 1. Những người hưởng thừa kế có trách nhiệm thực hiện nghĩa vụ tài sản trong phạm vi di sản do người chết để lại... |
| `BLDS2015_D617` | `BLDS2015` | 617 | ACTIVE | Điều 617. Nghĩa vụ của người quản lý di sản | 1. Người quản lý di sản có nghĩa vụ sau đây: Lập danh mục di sản; bảo quản di sản; không được bán, trao đổi, tặng... |
| `BLDS2015_D620` | `BLDS2015` | 620 | ACTIVE | Điều 620. Từ chối nhận di sản | 1. Người thừa kế có quyền từ chối nhận di sản, trừ trường hợp việc từ chối nhằm trốn tránh việc thực hiện nghĩa vụ... |
| `BLDS2015_D621` | `BLDS2015` | 621 | ACTIVE | Điều 621. Người không được quyền hưởng di sản | 1. Những người sau đây không được quyền hưởng di sản: a) Người bị kết án về hành vi cố ý xâm phạm tính mạng, sức... |
| `BLDS2015_D622` | `BLDS2015` | 622 | ACTIVE | Điều 622. Tài sản không có người thừa kế thuộc về Nhà nước | Trường hợp không có người thừa kế theo di chúc, theo pháp luật hoặc có nhưng không được quyền hưởng di sản, từ... |
| `BLDS2015_D623` | `BLDS2015` | 623 | ACTIVE | Điều 623. Thời hiệu thừa kế | 1. Thời hiệu để người thừa kế yêu cầu chia di sản là 30 năm đối với bất động sản, 10 năm đối với động sản, kể từ... |
| `BLDS2015_D624` | `BLDS2015` | 624 | ACTIVE | Điều 624. Di chúc | Di chúc là sự thể hiện ý chí của cá nhân nhằm chuyển tài sản của mình cho người khác sau khi chết. |
| `BLDS2015_D625` | `BLDS2015` | 625 | ACTIVE | Điều 625. Người lập di chúc | 1. Người thành niên có đủ điều kiện quy định tại điểm a khoản 1 Điều 630 của Bộ luật này có quyền lập di chúc để... |
| `BLDS2015_D626` | `BLDS2015` | 626 | ACTIVE | Điều 626. Quyền của người lập di chúc | Người lập di chúc có quyền sau đây: 1. Chỉ định người thừa kế; truất quyền hưởng di sản của người thừa kế. 2. Phân... |
| `BLDS2015_D629` | `BLDS2015` | 629 | ACTIVE | Điều 629. Di chúc miệng | 1. Trường hợp tính mạng một người bị cái chết đe dọa và không thể lập di chúc bằng văn bản thì có thể lập di chúc... |
| `BLDS2015_D630` | `BLDS2015` | 630 | ACTIVE | Điều 630. Di chúc hợp pháp | 1. Di chúc hợp pháp phải có đủ các điều kiện sau đây: a) Người lập di chúc minh mẫn, sáng suốt trong khi lập di... |
| `BLDS2015_D633` | `BLDS2015` | 633 | ACTIVE | Điều 633. Di chúc bằng văn bản không có người làm chứng | Người lập di chúc phải tự viết và ký vào bản di chúc. Việc lập di chúc bằng văn bản không có người làm chứng phải... |
| `BLDS2015_D635` | `BLDS2015` | 635 | ACTIVE | Điều 635. Người không được công chứng, chứng thực di chúc | Công chứng viên, người có thẩm quyền của Ủy ban nhân dân cấp xã không được công chứng, chứng thực di chúc nếu... |
| `BLDS2015_D640` | `BLDS2015` | 640 | ACTIVE | Điều 640. Sửa đổi, bổ sung, thay thế, hủy bỏ di chúc | 1. Người lập di chúc có thể sửa đổi, bổ sung, thay thế, hủy bỏ di chúc đã lập vào bất cứ lúc nào. 2. Trường hợp... |
| `BLDS2015_D643` | `BLDS2015` | 643 | ACTIVE | Điều 643. Hiệu lực của di chúc | 1. Di chúc có hiệu lực từ thời điểm mở thừa kế. 5. Khi một người để lại nhiều bản di chúc đối với một tài sản thì... |
| `BLDS2015_D644` | `BLDS2015` | 644 | ACTIVE | Điều 644. Người thừa kế không phụ thuộc vào nội dung của di chúc | 1. Những người sau đây vẫn được hưởng phần di sản bằng hai phần ba suất của một người thừa kế theo pháp luật nếu... |
| `BLDS2015_D645` | `BLDS2015` | 645 | ACTIVE | Điều 645. Di sản dùng vào việc thờ cúng | 1. Trường hợp người lập di chúc để lại một phần di sản dùng vào việc thờ cúng thì phần di sản đó không được chia... |
| `BLDS2015_D646` | `BLDS2015` | 646 | ACTIVE | Điều 646. Di tặng | 1. Di tặng là việc người lập di chúc dành một phần di sản để tặng cho người khác. Việc di tặng phải được ghi rõ... |
| `BLDS2015_D650` | `BLDS2015` | 650 | ACTIVE | Điều 650. Những trường hợp thừa kế theo pháp luật | 1. Thừa kế theo pháp luật được áp dụng trong trường hợp sau đây: a) Không có di chúc; b) Di chúc không hợp pháp... |
| `BLDS2015_D651` | `BLDS2015` | 651 | ACTIVE | Điều 651. Người thừa kế theo pháp luật | 1. Những người thừa kế theo pháp luật được quy định theo thứ tự sau đây: a) Hàng thừa kế thứ nhất gồm: vợ, chồng... |
| `BLDS2015_D652` | `BLDS2015` | 652 | ACTIVE | Điều 652. Thừa kế thế vị | Trường hợp con của người để lại di sản chết trước hoặc cùng một thời điểm với người để lại di sản thì cháu được... |
| `BLDS2015_D653` | `BLDS2015` | 653 | ACTIVE | Điều 653. Quan hệ thừa kế giữa con nuôi và cha nuôi, mẹ nuôi và cha đẻ, mẹ đẻ | Con nuôi và cha nuôi, mẹ nuôi được thừa kế di sản của nhau và còn được thừa kế di sản theo quy định tại Điều 651... |
| `BLDS2015_D654` | `BLDS2015` | 654 | ACTIVE | Điều 654. Quan hệ thừa kế giữa con riêng và bố dượng, mẹ kế | Con riêng và bố dượng, mẹ kế nếu có quan hệ chăm sóc, nuôi dưỡng nhau như cha con, mẹ con thì được thừa kế di sản... |
| `BLDS2015_D655` | `BLDS2015` | 655 | ACTIVE | Điều 655. Việc thừa kế trong trường hợp vợ, chồng đã chia tài sản chung; vợ, chồng đang... | 1. Trường hợp vợ, chồng đã chia tài sản chung khi hôn nhân còn tồn tại mà sau đó một người chết thì người còn sống... |
| `BLDS2015_D658` | `BLDS2015` | 658 | ACTIVE | Điều 658. Thứ tự ưu tiên thanh toán nghĩa vụ tài sản | Các nghĩa vụ tài sản và các khoản chi phí liên quan đến thừa kế được thanh toán theo thứ tự sau đây: 1. Chi phí... |
| `BLDS2015_D659` | `BLDS2015` | 659 | ACTIVE | Điều 659. Phân chia di sản theo di chúc | 1. Việc phân chia di sản được thực hiện theo ý chí của người để lại di chúc; nếu di chúc không xác định rõ phần... |
| `BLDS2015_D660` | `BLDS2015` | 660 | ACTIVE | Điều 660. Phân chia di sản theo pháp luật | 1. Khi phân chia di sản, nếu có người thừa kế cùng hàng đã thành thai nhưng chưa sinh ra thì phải dành lại một... |
| `BLDS2015_D661` | `BLDS2015` | 661 | ACTIVE | Điều 661. Hạn chế phân chia di sản | Trường hợp theo ý chí của người lập di chúc hoặc theo thỏa thuận của tất cả những người thừa kế, di sản chỉ được... |
| `BLHS2015_D1` | `BLHS2015` | 1 | ACTIVE | Điều 1. Nhiệm vụ của Bộ luật hình sự | Bộ luật hình sự có nhiệm vụ bảo vệ chủ quyền quốc gia, an ninh của đất nước, bảo vệ chế độ xã hội chủ nghĩa, quyền... |
| `BLHS2015_D2` | `BLHS2015` | 2 | ACTIVE | Điều 2. Cơ sở của trách nhiệm hình sự | 1. Chỉ người nào phạm một tội đã được Bộ luật hình sự quy định mới phải chịu trách nhiệm hình sự. 2. Chỉ pháp nhân... |
| `BLHS2015_D3` | `BLHS2015` | 3 | ACTIVE | Điều 3. Nguyên tắc xử lý | 1. Đối với người phạm tội: a) Mọi hành vi phạm tội do người thực hiện phải được phát hiện kịp thời, xử lý nhanh... |
| `BLHS2015_D7` | `BLHS2015` | 7 | ACTIVE | Điều 7. Hiệu lực của Bộ luật Hình sự về thời gian | 1. Điều luật được áp dụng đối với một hành vi phạm tội là điều luật đang có hiệu lực thi hành tại thời điểm mà... |
| `BLHS2015_D8` | `BLHS2015` | 8 | ACTIVE | Điều 8. Khái niệm tội phạm | 1. Tội phạm là hành vi nguy hiểm cho xã hội được quy định trong Bộ luật hình sự, do người có năng lực trách nhiệm... |
| `BLHS2015_D9` | `BLHS2015` | 9 | ACTIVE | Điều 9. Phân loại tội phạm | 1. Căn cứ vào tính chất và mức độ nguy hiểm cho xã hội của hành vi phạm tội được quy định trong Bộ luật này, tội... |
| `BLHS2015_D10` | `BLHS2015` | 10 | ACTIVE | Điều 10. Cố ý phạm tội | Cố ý phạm tội là phạm tội trong những trường hợp sau đây: 1. Người phạm tội nhận thức rõ hành vi của mình là nguy... |
| `BLHS2015_D11` | `BLHS2015` | 11 | ACTIVE | Điều 11. Vô ý phạm tội | Vô ý phạm tội là phạm tội trong những trường hợp sau đây: 1. Người phạm tội tuy thấy trước hành vi của mình có thể... |
| `BLHS2015_D12` | `BLHS2015` | 12 | ACTIVE | Điều 12. Tuổi chịu trách nhiệm hình sự | 1. Người từ đủ 16 tuổi trở lên phải chịu trách nhiệm hình sự về mọi tội phạm, trừ những tội phạm mà Bộ luật này có... |
| `BLHS2015_D13` | `BLHS2015` | 13 | ACTIVE | Điều 13. Tình trạng không có năng lực trách nhiệm hình sự | 1. Người thực hiện hành vi nguy hiểm cho xã hội trong khi đang mắc bệnh tâm thần, một bệnh khác làm mất khả năng... |
| `BLHS2015_D14` | `BLHS2015` | 14 | ACTIVE | Điều 14. Chuẩn bị phạm tội | 1. Chuẩn bị phạm tội là tìm kiếm, sửa soạn công cụ, phương tiện hoặc tạo ra những điều kiện khác để thực hiện tội... |
| `BLHS2015_D15` | `BLHS2015` | 15 | ACTIVE | Điều 15. Phạm tội chưa đạt | Phạm tội chưa đạt là cố ý thực hiện tội phạm nhưng không thực hiện được đến cùng vì những nguyên nhân ngoài ý muốn... |
| `BLHS2015_D16` | `BLHS2015` | 16 | ACTIVE | Điều 16. Tự ý nửa chừng chấm dứt việc phạm tội | Tự ý nửa chừng chấm dứt việc phạm tội là tự mình không thực hiện tội phạm đến cùng, tuy không có gì ngăn cản... |
| `BLHS2015_D17` | `BLHS2015` | 17 | ACTIVE | Điều 17. Đồng phạm | 1. Đồng phạm là trường hợp có hai người trở lên cố ý cùng thực hiện một tội phạm. 2. Phạm tội có tổ chức là hình... |
| `BLHS2015_D20` | `BLHS2015` | 20 | ACTIVE | Điều 20. Sự kiện bất ngờ | Người thực hiện hành vi gây hậu quả nguy hại cho xã hội trong trường hợp không thể thấy trước hoặc không buộc phải... |
| `BLHS2015_D21` | `BLHS2015` | 21 | ACTIVE | Điều 21. Tình trạng không có năng lực trách nhiệm hình sự | Người thực hiện hành vi nguy hiểm cho xã hội trong khi đang mắc bệnh tâm thần, một bệnh khác làm mất khả năng nhận... |
| `BLHS2015_D22` | `BLHS2015` | 22 | ACTIVE | Điều 22. Phòng vệ chính đáng | 1. Phòng vệ chính đáng là hành vi của người vì bảo vệ quyền hoặc lợi ích chính đáng của mình, của người khác hoặc... |
| `BLHS2015_D23` | `BLHS2015` | 23 | ACTIVE | Điều 23. Tình thế cấp thiết | 1. Tình thế cấp thiết là tình thế của người vì muốn tránh gây thiệt hại cho quyền, lợi ích chính đáng của mình... |
| `BLHS2015_D24` | `BLHS2015` | 24 | ACTIVE | Điều 24. Rủi ro trong nghiên cứu, thử nghiệm, áp dụng tiến bộ khoa học, kỹ thuật và công... | 1. Hành vi gây ra thiệt hại trong khi thực hiện việc nghiên cứu, thử nghiệm, áp dụng tiến bộ khoa học, kỹ thuật và... |
| `BLHS2015_D25` | `BLHS2015` | 25 | ACTIVE | Điều 25. Thi hành mệnh lệnh của người chỉ huy hoặc của cấp trên | 1. Người thực hiện hành vi gây thiệt hại trong khi thi hành mệnh lệnh của người chỉ huy hoặc của cấp trên trong... |
| `BLHS2015_D26` | `BLHS2015` | 26 | ACTIVE | Điều 26. Sự kiện bất ngờ | Người thực hiện hành vi gây hậu quả nguy hại cho xã hội trong trường hợp không thể thấy trước hoặc không buộc phải... |
| `BLHS2015_D27` | `BLHS2015` | 27 | ACTIVE | Điều 27. Thời hiệu truy cứu trách nhiệm hình sự | 1. Thời hiệu truy cứu trách nhiệm hình sự là thời hạn do Bộ luật này quy định mà khi hết thời hạn đó thì người... |
| `BLHS2015_D30` | `BLHS2015` | 30 | ACTIVE | Điều 30. Mục đích của hình phạt | Hình phạt không chỉ nhằm trừng trị người, pháp nhân thương mại phạm tội mà còn giáo dục họ ý thức tuân theo pháp... |
| `BLHS2015_D32` | `BLHS2015` | 32 | ACTIVE | Điều 32. Các hình phạt đối với người phạm tội | 1. Hình phạt chính bao gồm: a) Cảnh cáo; b) Phạt tiền; c) Cải tạo không giam giữ; d) Trục xuất; đ) Tù có thời hạn... |
| `BLHS2015_D40` | `BLHS2015` | 40 | ACTIVE | Điều 40. Tử hình (đã sửa đổi theo Luật số 86/2025/QH15) | 1. Tử hình là hình phạt đặc biệt chỉ áp dụng đối với người phạm tội đặc biệt nghiêm trọng thuộc một trong nhóm các... |
| `BLHS2015_D58` | `BLHS2015` | 58 | ACTIVE | Điều 58. Quyết định hình phạt trong trường hợp đồng phạm | Khi quyết định hình phạt đối với những người đồng phạm, Tòa án phải xét đến tính chất của đồng phạm, tính chất và... |
| `BLHS2015_D65` | `BLHS2015` | 65 | ACTIVE | Điều 65. Án treo | 1. Khi xử phạt tù không quá 03 năm, căn cứ vào nhân thân của người phạm tội và các tình tiết giảm nhẹ, nếu xét... |
| `BLHS2015_D91` | `BLHS2015` | 91 | ACTIVE | Điều 91. Nguyên tắc xử lý đối với người dưới 18 tuổi phạm tội | 1. Việc xử lý người dưới 18 tuổi phạm tội phải bảo đảm lợi ích tốt nhất của người dưới 18 tuổi và chủ yếu nhằm mục... |
| `BLHS2015_D101` | `BLHS2015` | 101 | ACTIVE | Điều 101. Mức phạt tù có thời hạn áp dụng đối với người dưới 18 tuổi phạm tội | 1. Đối với người từ đủ 16 tuổi đến dưới 18 tuổi khi phạm tội, nếu điều luật được áp dụng quy định hình phạt tù... |
| `BLHS2015_D108` | `BLHS2015` | 108 | ACTIVE | Điều 108. Tội phản bội Tổ quốc | 1. Công dân Việt Nam nào câu kết với nước ngoài nhằm gây nguy hại cho độc lập, chủ quyền, thống nhất và toàn vẹn... |
| `BLHS2015_D123` | `BLHS2015` | 123 | ACTIVE | Điều 123. Tội giết người | 1. Người nào giết người thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 12 năm đến 20 năm, tù chung thân... |
| `BLHS2015_D128` | `BLHS2015` | 128 | ACTIVE | Điều 128. Tội vô ý làm chết người | 1. Người nào vô ý làm chết người, thì bị phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 01 năm đến 05 năm... |
| `BLHS2015_D129` | `BLHS2015` | 129 | ACTIVE | Điều 129. Tội vô ý làm chết người do vi phạm quy tắc nghề nghiệp hoặc quy tắc hành chính | 1. Người nào vô ý làm chết người do vi phạm quy tắc nghề nghiệp hoặc quy tắc hành chính, thì bị phạt tù từ 01 năm... |
| `BLHS2015_D132` | `BLHS2015` | 132 | ACTIVE | Điều 132. Tội không cứu giúp người đang ở trong tình trạng nguy hiểm đến tính mạng | 1. Người nào thấy người khác đang ở trong tình trạng nguy hiểm đến tính mạng, tuy có điều kiện mà không cứu giúp... |
| `BLHS2015_D133` | `BLHS2015` | 133 | ACTIVE | Điều 133. Tội đe dọa giết người | 1. Người nào đe dọa giết người, nếu có căn cứ làm cho người bị đe dọa lo sợ rằng lời đe dọa đó sẽ được thực hiện... |
| `BLHS2015_D134` | `BLHS2015` | 134 | ACTIVE | Điều 134. Tội cố ý gây thương tích hoặc gây tổn hại cho sức khỏe của người khác | 1. Người nào cố ý gây thương tích hoặc gây tổn hại cho sức khỏe của người khác mà tỷ lệ tổn thương cơ thể từ 11%... |
| `BLHS2015_D138` | `BLHS2015` | 138 | ACTIVE | Điều 138. Tội vô ý gây thương tích hoặc gây tổn hại cho sức khỏe của người khác | 1. Người nào vô ý gây thương tích hoặc gây tổn hại cho sức khỏe của người khác mà tỷ lệ tổn thương cơ thể từ 31%... |
| `BLHS2015_D141` | `BLHS2015` | 141 | ACTIVE | Điều 141. Tội hiếp dâm | 1. Người nào dùng vũ lực, đe dọa dùng vũ lực hoặc lợi dụng tình trạng không thể tự vệ được của nạn nhân hoặc thủ... |
| `BLHS2015_D142` | `BLHS2015` | 142 | ACTIVE | Điều 142. Tội hiếp dâm người dưới 16 tuổi | 1. Người nào thực hiện một trong các hành vi sau đây, thì bị phạt tù từ 07 năm đến 15 năm: a) Dùng vũ lực, đe dọa... |
| `BLHS2015_D143` | `BLHS2015` | 143 | ACTIVE | Điều 143. Tội cưỡng dâm | 1. Người nào dùng mọi thủ đoạn khiến người lệ thuộc mình hoặc người đang ở trong tình trạng quẫn bách phải miễn... |
| `BLHS2015_D144` | `BLHS2015` | 144 | ACTIVE | Điều 144. Tội cưỡng dâm người từ đủ 13 tuổi đến dưới 16 tuổi | 1. Người nào dùng mọi thủ đoạn khiến người từ đủ 13 tuổi đến dưới 16 tuổi đang ở trong tình trạng lệ thuộc mình... |
| `BLHS2015_D150` | `BLHS2015` | 150 | ACTIVE | Điều 150. Tội mua bán người | 1. Người nào dùng vũ lực, đe dọa dùng vũ lực, lừa gạt hoặc thủ đoạn khác thực hiện một trong các hành vi chuyển... |
| `BLHS2015_D151` | `BLHS2015` | 151 | ACTIVE | Điều 151. Tội mua bán người dưới 16 tuổi | 1. Người nào thực hiện hành vi chuyển giao hoặc tiếp nhận người dưới 16 tuổi để giao, nhận tiền, tài sản hoặc lợi... |
| `BLHS2015_D155` | `BLHS2015` | 155 | ACTIVE | Điều 155. Tội làm nhục người khác | 1. Người nào xúc phạm nghiêm trọng nhân phẩm, danh dự của người khác, thì bị phạt cảnh cáo, phạt tiền từ... |
| `BLHS2015_D156` | `BLHS2015` | 156 | ACTIVE | Điều 156. Tội vu khống | 1. Người nào thực hiện một trong các hành vi sau đây, thì bị phạt tiền từ 10.000.000 đồng đến 50.000.000 đồng... |
| `BLHS2015_D168` | `BLHS2015` | 168 | ACTIVE | Điều 168. Tội cướp tài sản | 1. Người nào dùng vũ lực, đe dọa dùng vũ lực ngay tức khắc hoặc có hành vi khác làm cho người bị tấn công lâm vào... |
| `BLHS2015_D169` | `BLHS2015` | 169 | ACTIVE | Điều 169. Tội bắt cóc nhằm chiếm đoạt tài sản | 1. Người nào bắt cóc người khác làm con tin nhằm chiếm đoạt tài sản, thì bị phạt tù từ 02 năm đến 07 năm. 2. Phạm... |
| `BLHS2015_D170` | `BLHS2015` | 170 | ACTIVE | Điều 170. Tội cưỡng đoạt tài sản | 1. Người nào đe dọa sẽ dùng vũ lực hoặc có thủ đoạn khác uy hiếp tinh thần người khác nhằm chiếm đoạt tài sản, thì... |
| `BLHS2015_D171` | `BLHS2015` | 171 | ACTIVE | Điều 171. Tội cướp giật tài sản | 1. Người nào cướp giật tài sản của người khác, thì bị phạt tù từ 01 năm đến 05 năm. 2. Phạm tội thuộc một trong... |
| `BLHS2015_D173` | `BLHS2015` | 173 | ACTIVE | Điều 173. Tội trộm cắp tài sản | 1. Người nào trộm cắp tài sản của người khác trị giá từ 2.000.000 đồng đến dưới 50.000.000 đồng hoặc dưới... |
| `BLHS2015_D174` | `BLHS2015` | 174 | ACTIVE | Điều 174. Tội lừa đảo chiếm đoạt tài sản | 1. Người nào bằng thủ đoạn gian dối chiếm đoạt tài sản của người khác trị giá từ 2.000.000 đồng đến dưới... |
| `BLHS2015_D175` | `BLHS2015` | 175 | ACTIVE | Điều 175. Tội lạm dụng tín nhiệm chiếm đoạt tài sản | 1. Người nào thực hiện một trong các hành vi sau đây chiếm đoạt tài sản của người khác trị giá từ 4.000.000 đồng... |
| `BLHS2015_D178` | `BLHS2015` | 178 | ACTIVE | Điều 178. Tội hủy hoại hoặc cố ý làm hư hỏng tài sản | 1. Người nào hủy hoại hoặc cố ý làm hư hỏng tài sản của người khác trị giá từ 2.000.000 đồng đến dưới 50.000.000... |
| `BLHS2015_D248` | `BLHS2015` | 248 | ACTIVE | Điều 248. Tội sản xuất trái phép chất ma túy | 1. Người nào sản xuất trái phép chất ma túy dưới bất kỳ hình thức nào, thì bị phạt tù từ 02 năm đến 07 năm. 2... |
| `BLHS2015_D249` | `BLHS2015` | 249 | ACTIVE | Điều 249. Tội tàng trữ trái phép chất ma túy | 1. Người nào tàng trữ trái phép chất ma túy mà không nhằm mục đích mua bán, vận chuyển, sản xuất trái phép chất ma... |
| `BLHS2015_D250` | `BLHS2015` | 250 | ACTIVE | Điều 250. Tội vận chuyển trái phép chất ma túy (sửa đổi theo Luật số 86/2025/QH15) | 1. Người nào vận chuyển trái phép chất ma túy mà không nhằm mục đích sản xuất, mua bán, tàng trữ trái phép chất ma... |
| `BLHS2015_D251` | `BLHS2015` | 251 | ACTIVE | Điều 251. Tội mua bán trái phép chất ma túy | 1. Người nào mua bán trái phép chất ma túy, thì bị phạt tù từ 02 năm đến 07 năm. 2. Phạm tội thuộc một trong các... |
| `BLHS2015_D252` | `BLHS2015` | 252 | ACTIVE | Điều 252. Tội chiếm đoạt chất ma túy | 1. Người nào chiếm đoạt chất ma túy dưới bất kỳ hình thức nào thuộc một trong các trường hợp luật định (như... |
| `BLHS2015_D256` | `BLHS2015` | 256 | ACTIVE | Điều 256. Tội chứa chấp việc sử dụng trái phép chất ma túy | 1. Người nào cho thuê, cho mượn địa điểm hoặc có bất kỳ hành vi nào khác chứa chấp việc sử dụng trái phép chất ma... |
| `BLHS2015_D265` | `BLHS2015` | 265 | ACTIVE | Điều 265. Tội tổ chức đua xe trái phép | 1. Người nào tổ chức trái phép việc đua xe ô tô, xe máy hoặc các loại xe khác có gắn động cơ, thì bị phạt tiền từ... |
| `BLHS2015_D266` | `BLHS2015` | 266 | ACTIVE | Điều 266. Tội đua xe trái phép | 1. Người nào đua trái phép xe ô tô, xe máy hoặc các loại xe khác có gắn động cơ gây thiệt hại cho người khác hoặc... |
| `BLHS2015_D286` | `BLHS2015` | 286 | ACTIVE | Điều 286. Tội phát tán chương trình tin học gây hại cho hoạt động của mạng máy tính, mạng... | 1. Người nào cố ý phát tán chương trình tin học gây hại cho mạng máy tính, mạng viễn thông, phương tiện điện tử... |
| `BLHS2015_D287` | `BLHS2015` | 287 | ACTIVE | Điều 287. Tội cản trở hoặc gây rối loạn hoạt động của mạng máy tính, mạng viễn thông... | 1. Người nào tự ý xóa, làm tổn hại hoặc thay đổi phần mềm, dữ liệu điện tử hoặc ngăn chặn trái phép việc truyền... |
| `BLHS2015_D289` | `BLHS2015` | 289 | ACTIVE | Điều 289. Tội xâm nhập trái phép vào mạng máy tính, mạng viễn thông hoặc phương tiện điện... | 1. Người nào cố ý vượt qua cảnh báo, mã truy cập, tường lửa, sử dụng quyền quản trị của người khác hoặc bằng... |
| `BLHS2015_D290` | `BLHS2015` | 290 | ACTIVE | Điều 290. Tội sử dụng mạng máy tính, mạng viễn thông, phương tiện điện tử thực hiện hành... | 1. Người nào sử dụng mạng máy tính, mạng viễn thông hoặc phương tiện điện tử thực hiện một trong các hành vi chiếm... |
| `BLHS2015_D299` | `BLHS2015` | 299 | ACTIVE | Điều 299. Tội khủng bố | 1. Người nào nhằm gây ra tình trạng hoảng sợ trong công chúng mà xâm phạm tính mạng của người khác hoặc phá hủy... |
| `BLHS2015_D303` | `BLHS2015` | 303 | ACTIVE | Điều 303. Tội phá hủy công trình, cơ sở, phương tiện quan trọng về an ninh quốc gia | 1. Người nào phá hủy công trình, cơ sở hoặc phương tiện giao thông vận tải, thông tin - liên lạc, công trình điện... |
| `BLHS2015_D304` | `BLHS2015` | 304 | ACTIVE | Điều 304. Tội chế tạo, tàng trữ, vận chuyển, sử dụng, mua bán trái phép hoặc chiếm đoạt... | 1. Người nào chế tạo, tàng trữ, vận chuyển, sử dụng, mua bán trái phép hoặc chiếm đoạt vũ khí quân dụng, phương... |
| `BLHS2015_D330` | `BLHS2015` | 330 | ACTIVE | Điều 330. Tội chống người thi hành công vụ | 1. Người nào dùng vũ lực, đe dọa dùng vũ lực hoặc dùng thủ đoạn khác cản trở người thi hành công vụ thực hiện công... |
| `BLHS2015_D352` | `BLHS2015` | 352 | ACTIVE | Điều 352. Khái niệm tội phạm về chức vụ | 1. Các tội phạm về chức vụ là những hành vi xâm phạm hoạt động đúng đắn của cơ quan, tổ chức do người có chức vụ... |
| `BLHS2015_D353` | `BLHS2015` | 353 | ACTIVE | Điều 353. Tội tham ô tài sản (sửa đổi theo Luật số 86/2025/QH15) | 1. Người nào lợi dụng chức vụ, quyền hạn chiếm đoạt tài sản mà mình có trách nhiệm quản lý trị giá từ 2.000.000... |
| `BLHS2015_D354` | `BLHS2015` | 354 | ACTIVE | Điều 354. Tội nhận hối lộ (sửa đổi theo Luật số 86/2025/QH15) | 1. Người nào lợi dụng chức vụ, quyền hạn trực tiếp hoặc qua trung gian nhận hoặc sẽ nhận bất kỳ lợi ích nào cho... |
| `BLLD2019_D13` | `BLLD2019` | 13 | ACTIVE | Điều 13. Hợp đồng lao động | 1. Hợp đồng lao động là sự thỏa thuận giữa người lao động và người sử dụng lao động về việc làm có trả công, tiền... |
| `BLLD2019_D17` | `BLLD2019` | 17 | ACTIVE | Điều 17. Hành vi người sử dụng lao động không được làm khi giao kết, thực hiện hợp đồng... | 1. Giữ bản chính giấy tờ tùy thân, văn bằng, chứng chỉ của người lao động. 2. Yêu cầu người lao động phải thực... |
| `BLLD2019_D20` | `BLLD2019` | 20 | ACTIVE | Điều 20. Loại hợp đồng lao động | 1. Hợp đồng lao động phải được giao kết theo một trong các loại sau đây: a) Hợp đồng lao động không xác định thời... |
| `BLLD2019_D25` | `BLLD2019` | 25 | ACTIVE | Điều 25. Thời gian thử việc | Thời gian thử việc do hai bên thỏa thuận căn cứ vào tính chất và mức độ phức tạp của công việc nhưng chỉ được thử... |
| `BLLD2019_D26` | `BLLD2019` | 26 | ACTIVE | Điều 26. Tiền lương thử việc | Tiền lương của người lao động trong thời gian thử việc do hai bên thỏa thuận nhưng ít nhất phải bằng 85% mức lương... |
| `BLLD2019_D30` | `BLLD2019` | 30 | ACTIVE | Điều 30. Tạm hoãn thực hiện hợp đồng lao động | 1. Các trường hợp tạm hoãn thực hiện hợp đồng lao động bao gồm: Người lao động thực hiện nghĩa vụ quân sự; Người... |
| `BLLD2019_D35` | `BLLD2019` | 35 | ACTIVE | Điều 35. Quyền đơn phương chấm dứt hợp đồng lao động của người lao động | 1. Người lao động có quyền đơn phương chấm dứt hợp đồng lao động nhưng phải báo trước cho người sử dụng lao động... |
| `BLLD2019_D36` | `BLLD2019` | 36 | ACTIVE | Điều 36. Quyền đơn phương chấm dứt hợp đồng lao động của người sử dụng lao động | 1. Người sử dụng lao động có quyền đơn phương chấm dứt hợp đồng lao động trong trường hợp sau đây: a) Người lao... |
| `BLLD2019_D98` | `BLLD2019` | 98 | ACTIVE | Điều 98. Tiền lương làm thêm giờ, làm việc vào ban đêm | 1. Người lao động làm thêm giờ được trả lương tính theo đơn giá tiền lương hoặc tiền lương thực trả theo công việc... |
| `BLLD2019_D105` | `BLLD2019` | 105 | ACTIVE | Điều 105. Thời giờ làm việc bình thường | 1. Thời giờ làm việc bình thường không quá 08 giờ trong 01 ngày và không quá 48 giờ trong 01 tuần. 2. Người sử... |
| `BLLD2019_D112` | `BLLD2019` | 112 | ACTIVE | Điều 112. Nghỉ dịp lễ, tết | 1. Người lao động được nghỉ làm việc, hưởng nguyên lương trong những ngày lễ, tết sau đây: a) Tết Dương lịch: 01... |
| `BLLD2019_D122` | `BLLD2019` | 122 | ACTIVE | Điều 122. Nguyên tắc, trình tự, thủ tục xử lý kỷ luật lao động | 1. Người sử dụng lao động phải chứng minh được lỗi của người lao động; 2. Phải có sự tham gia của tổ chức đại diện... |
| `BLLD2019_D125` | `BLLD2019` | 125 | ACTIVE | Điều 125. Áp dụng hình thức xử lý kỷ luật sa thải | Hình thức xử lý kỷ luật sa thải được người sử dụng lao động áp dụng trong trường hợp sau đây: 1. Người lao động có... |
| `BLLD2019_D127` | `BLLD2019` | 127 | ACTIVE | Điều 127. Các hành vi bị nghiêm cấm khi xử lý kỷ luật lao động | 1. Xâm phạm sức khỏe, danh dự, tính mạng, uy tín, nhân phẩm của người lao động. 2. Phạt tiền, cắt lương thay việc... |
| `BLLD2019_D143` | `BLLD2019` | 143 | ACTIVE | Điều 143. Sử dụng lao động chưa thành niên | 1. Người lao động chưa thành niên là người lao động dưới 18 tuổi. 2. Người từ đủ 15 tuổi đến chưa đủ 18 tuổi không... |
| `BLLD2019_D169` | `BLLD2019` | 169 | ACTIVE | Điều 169. Tuổi nghỉ hưu | 1. Người lao động bảo đảm điều kiện về thời gian đóng bảo hiểm xã hội theo quy định của pháp luật về bảo hiểm xã... |
| `BLLD2019_D188` | `BLLD2019` | 188 | ACTIVE | Điều 188. Trình tự, thủ tục hòa giải tranh chấp lao động cá nhân của hòa giải viên lao... | 1. Tranh chấp lao động cá nhân phải được giải quyết thông qua thủ tục hòa giải của hòa giải viên lao động trước... |
| `BLLD2019_D198` | `BLLD2019` | 198 | ACTIVE | Điều 198. Đình công | Đình công là sự ngừng việc tạm thời, tự nguyện và có tổ chức của người lao động nhằm đạt được yêu cầu trong quá... |
| `BLLD2019_D204` | `BLLD2019` | 204 | ACTIVE | Điều 204. Các trường hợp đình công bất hợp pháp | 1. Không thuộc trường hợp được đình công quy định tại Điều 199 của Bộ luật này. 2. Không do tổ chức đại diện người... |
| `BLTTHS2015_D417` | `BLTTHS2015` | 417 | ACTIVE | Điều 417. Xác định tuổi của người bị buộc tội, người bị hại là người dưới 18 tuổi | 1. Việc xác định tuổi của người bị buộc tội, người bị hại là người dưới 18 tuổi do cơ quan có thẩm quyền tiến hành... |
| `HNGD2014_D2` | `HNGD2014` | 2 | ACTIVE | Điều 2. Những nguyên tắc cơ bản của chế độ hôn nhân và gia đình | 1. Hôn nhân tự nguyện, tiến bộ, một vợ một chồng, vợ chồng bình đẳng. 2. Hôn nhân giữa công dân Việt Nam thuộc các... |
| `HNGD2014_D5` | `HNGD2014` | 5 | ACTIVE | Điều 5. Bảo vệ chế độ hôn nhân và gia đình | 1. Quan hệ hôn nhân và gia đình được xác lập, thực hiện theo quy định của Luật này được tôn trọng và được pháp... |
| `HNGD2014_D8` | `HNGD2014` | 8 | ACTIVE | Điều 8. Điều kiện kết hôn | 1. Nam, nữ kết hôn với nhau phải tuân theo các điều kiện sau đây: a) Nam từ đủ 20 tuổi trở lên, nữ từ đủ 18 tuổi... |
| `HNGD2014_D9` | `HNGD2014` | 9 | ACTIVE | Điều 9. Đăng ký kết hôn | 1. Việc kết hôn phải được đăng ký và do cơ quan nhà nước có thẩm quyền thực hiện theo quy định của Luật này và... |
| `HNGD2014_D10` | `HNGD2014` | 10 | ACTIVE | Điều 10. Người có quyền yêu cầu hủy việc kết hôn trái pháp luật | 1. Người bị cưỡng ép kết hôn, bị lừa dối kết hôn, theo quy định của pháp luật về tố tụng dân sự, có quyền tự mình... |
| `HNGD2014_D11` | `HNGD2014` | 11 | ACTIVE | Điều 11. Xử lý việc kết hôn trái pháp luật | 1. Xử lý việc kết hôn trái pháp luật do Tòa án thực hiện theo quy định của Luật này và pháp luật về tố tụng dân... |
| `HNGD2014_D12` | `HNGD2014` | 12 | ACTIVE | Điều 12. Hậu quả pháp lý của việc hủy kết hôn trái pháp luật | 1. Khi việc kết hôn trái pháp luật bị hủy thì hai bên kết hôn phải chấm dứt quan hệ như vợ chồng. 2. Quyền, nghĩa... |
| `HNGD2014_D17` | `HNGD2014` | 17 | ACTIVE | Điều 17. Bình đẳng về quyền, nghĩa vụ giữa vợ, chồng | Vợ, chồng bình đẳng với nhau, có quyền, nghĩa vụ ngang nhau về mọi mặt trong gia đình, trong việc thực hiện các... |
| `HNGD2014_D19` | `HNGD2014` | 19 | ACTIVE | Điều 19. Tình nghĩa vợ chồng | 1. Vợ chồng có nghĩa vụ thương yêu, chung thủy, tôn trọng, quan tâm, chăm sóc, giúp đỡ nhau; cùng nhau chia sẻ... |
| `HNGD2014_D33` | `HNGD2014` | 33 | ACTIVE | Điều 33. Tài sản chung của vợ chồng | 1. Tài sản chung của vợ chồng gồm tài sản do vợ, chồng tạo ra, thu nhập do lao động, hoạt động sản xuất, kinh... |
| `HNGD2014_D43` | `HNGD2014` | 43 | ACTIVE | Điều 43. Tài sản riêng của vợ, chồng | 1. Tài sản riêng của vợ, chồng gồm tài sản mà mỗi người có trước khi kết hôn; tài sản được thừa kế riêng, được... |
| `HNGD2014_D51` | `HNGD2014` | 51 | ACTIVE | Điều 51. Quyền yêu cầu giải quyết ly hôn | 1. Vợ, chồng hoặc cả hai người có quyền yêu cầu Tòa án giải quyết ly hôn. 2. Cha, mẹ, người thân thích khác có... |
| `HNGD2014_D55` | `HNGD2014` | 55 | ACTIVE | Điều 55. Thuận tình ly hôn | Trong trường hợp vợ chồng cùng yêu cầu ly hôn, nếu xét thấy hai bên thật sự tự nguyện ly hôn và đã thỏa thuận về... |
| `HNGD2014_D56` | `HNGD2014` | 56 | ACTIVE | Điều 56. Ly hôn theo yêu cầu của một bên | 1. Khi vợ hoặc chồng yêu cầu ly hôn mà hòa giải tại Tòa án không thành thì Tòa án giải quyết cho ly hôn nếu có căn... |
| `HNGD2014_D59` | `HNGD2014` | 59 | ACTIVE | Điều 59. Nguyên tắc giải quyết tài sản của vợ chồng khi ly hôn | 1. Trong trường hợp chế độ tài sản của vợ chồng theo luật định thì việc giải quyết tài sản do các bên thỏa thuận... |
| `HNGD2014_D65` | `HNGD2014` | 65 | ACTIVE | Điều 65. Thời điểm chấm dứt hôn nhân | Hôn nhân chấm dứt kể từ thời điểm vợ hoặc chồng chết. Trong trường hợp Tòa án tuyên bố vợ hoặc chồng là đã chết... |
| `HNGD2014_D69` | `HNGD2014` | 69 | ACTIVE | Điều 69. Nghĩa vụ và quyền của cha mẹ | 1. Thương yêu con, tôn trọng ý kiến của con; chăm lo việc học tập, giáo dục để con phát triển lành mạnh về thể... |
| `HNGD2014_D70` | `HNGD2014` | 70 | ACTIVE | Điều 70. Nghĩa vụ và quyền của con | 1. Được cha mẹ thương yêu, tôn trọng, thực hiện các quyền, lợi ích hợp pháp về nhân thân và tài sản theo quy định... |
| `HNGD2014_D81` | `HNGD2014` | 81 | ACTIVE | Điều 81. Việc trông nom, chăm sóc, nuôi dưỡng, giáo dục con sau khi ly hôn | 1. Sau khi ly hôn, cha mẹ vẫn có quyền, nghĩa vụ trông nom, chăm sóc, nuôi dưỡng, giáo dục con chưa thành niên... |
| `HP2013_D1` | `HP2013` | 1 | ACTIVE | Điều 1. Nước Cộng hòa xã hội chủ nghĩa Việt Nam | Nước Cộng hòa xã hội chủ nghĩa Việt Nam là một nước độc lập, có chủ quyền, thống nhất và toàn vẹn lãnh thổ, bao... |
| `HP2013_D2` | `HP2013` | 2 | ACTIVE | Điều 2. Nhà nước pháp quyền xã hội chủ nghĩa | 1. Nhà nước Cộng hòa xã hội chủ nghĩa Việt Nam là nhà nước pháp quyền xã hội chủ nghĩa của Nhân dân, do Nhân dân... |
| `HP2013_D3` | `HP2013` | 3 | ACTIVE | Điều 3. Bản chất Nhà nước Cộng hòa xã hội chủ nghĩa Việt Nam | Nhà nước bảo đảm và phát huy quyền làm chủ của Nhân dân; công nhận, tôn trọng, bảo vệ và bảo đảm quyền con người... |
| `HP2013_D4` | `HP2013` | 4 | ACTIVE | Điều 4. Đảng Cộng sản Việt Nam | 1. Đảng Cộng sản Việt Nam - Đội tiên phong của giai cấp công nhân, đồng thời là đội tiên phong của Nhân dân lao... |
| `HP2013_D5` | `HP2013` | 5 | ACTIVE | Điều 5. Bình đẳng dân tộc và chính sách dân tộc | 1. Nước Cộng hòa xã hội chủ nghĩa Việt Nam là quốc gia thống nhất của các dân tộc cùng sinh sống trên đất nước... |
| `HP2013_D6` | `HP2013` | 6 | ACTIVE | Điều 6. Hình thức thực hiện quyền lực nhân dân | Nhân dân thực hiện quyền lực nhà nước bằng dân chủ trực tiếp, bằng dân chủ đại diện thông qua Quốc hội, Hội đồng... |
| `HP2013_D8` | `HP2013` | 8 | ACTIVE | Điều 8. Nguyên tắc tổ chức và hoạt động của bộ máy nhà nước | 1. Nhà nước được tổ chức và hoạt động theo Hiến pháp và pháp luật, quản lý xã hội bằng Hiến pháp và pháp luật... |
| `HP2013_D12` | `HP2013` | 12 | ACTIVE | Điều 12. Đường lối đối ngoại của Nhà nước | Nước Cộng hòa xã hội chủ nghĩa Việt Nam thực hiện nhất quán đường lối đối ngoại độc lập, tự chủ, hòa bình, hữu... |
| `HP2013_D14` | `HP2013` | 14 | ACTIVE | Điều 14. Quyền con người, quyền công dân | 1. Ở nước Cộng hòa xã hội chủ nghĩa Việt Nam, các quyền con người, quyền công dân về chính trị, dân sự, kinh tế... |
| `HP2013_D15` | `HP2013` | 15 | ACTIVE | Điều 15. Quyền và nghĩa vụ công dân | 1. Quyền công dân không tách rời nghĩa vụ công dân. 2. Mọi người có nghĩa vụ tôn trọng quyền của người khác. 3... |
| `HP2013_D16` | `HP2013` | 16 | ACTIVE | Điều 16. Bình đẳng trước pháp luật | 1. Mọi người đều bình đẳng trước pháp luật. 2. Không ai bị phân biệt đối xử trong đời sống chính trị, dân sự, kinh... |
| `HP2013_D19` | `HP2013` | 19 | ACTIVE | Điều 19. Quyền sống | Mọi người có quyền sống. Tính mạng con người được pháp luật bảo hộ. Không ai bị tước đoạt tính mạng trái luật. |
| `HP2013_D20` | `HP2013` | 20 | ACTIVE | Điều 20. Quyền bất khả xâm phạm về thân thể | 1. Mọi người có quyền bất khả xâm phạm về thân thể, được pháp luật bảo hộ về sức khoẻ, danh dự và nhân phẩm; không... |
| `HP2013_D21` | `HP2013` | 21 | ACTIVE | Điều 21. Quyền bất khả xâm phạm về đời sống riêng tư | 1. Mọi người có quyền bất khả xâm phạm về đời sống riêng tư, bí mật cá nhân và bí mật gia đình; có quyền bảo vệ... |
| `HP2013_D22` | `HP2013` | 22 | ACTIVE | Điều 22. Quyền bất khả xâm phạm về chỗ ở | 1. Công dân có quyền có nơi ở hợp pháp. 2. Mọi người có quyền bất khả xâm phạm về chỗ ở. Không ai được tự ý vào... |
| `HP2013_D24` | `HP2013` | 24 | ACTIVE | Điều 24. Quyền tự do tín ngưỡng, tôn giáo | 1. Mọi người có quyền tự do tín ngưỡng, tôn giáo, theo hoặc không theo một tôn giáo nào. Các tôn giáo bình đẳng... |
| `HP2013_D25` | `HP2013` | 25 | ACTIVE | Điều 25. Quyền tự do ngôn luận, tự do báo chí, tiếp cận thông tin | Công dân có quyền tự do ngôn luận, tự do báo chí, tiếp cận thông tin, hội họp, lập hội, biểu tình. Việc thực hiện... |
| `HP2013_D27` | `HP2013` | 27 | ACTIVE | Điều 27. Quyền bầu cử và ứng cử | Công dân đủ mười tám tuổi trở lên có quyền bầu cử và đủ hai mươi mốt tuổi trở lên có quyền ứng cử vào Quốc hội... |
| `HP2013_D31` | `HP2013` | 31 | ACTIVE | Điều 31. Nguyên tắc suy đoán vô tội | 1. Người bị buộc tội được coi là không có tội cho đến khi được chứng minh theo trình tự luật định và có bản án kết... |
| `HP2013_D32` | `HP2013` | 32 | ACTIVE | Điều 32. Quyền sở hữu tư nhân và quyền thừa kế | 1. Mọi người có quyền sở hữu về thu nhập hợp pháp, của cải để dành, nhà ở, tư liệu sinh hoạt, tư liệu sản xuất... |
| `HP2013_D44` | `HP2013` | 44 | ACTIVE | Điều 44. Nghĩa vụ trung thành với Tổ quốc | Công dân có nghĩa vụ trung thành với Tổ quốc. Phản bội Tổ quốc là tội nặng nhất. |
| `HP2013_D65` | `HP2013` | 65 | ACTIVE | Điều 65. Lực lượng vũ trang nhân dân | Lực lượng vũ trang nhân dân tuyệt đối trung thành với Tổ quốc, Nhân dân, với Đảng và Nhà nước, có nhiệm vụ bảo vệ... |
| `HP2013_D69` | `HP2013` | 69 | ACTIVE | Điều 69. Vị trí, chức năng của Quốc hội | Quốc hội là cơ quan đại biểu cao nhất của Nhân dân, cơ quan quyền lực nhà nước cao nhất của nước Cộng hòa xã hội... |
| `HP2013_D73` | `HP2013` | 73 | ACTIVE | Điều 73. Ủy ban thường vụ Quốc hội | Ủy ban thường vụ Quốc hội là cơ quan thường trực của Quốc hội. Ủy ban thường vụ Quốc hội gồm Chủ tịch Quốc hội... |
| `HP2013_D74` | `HP2013` | 74 | ACTIVE | Điều 74. Nhiệm vụ và quyền hạn của Ủy ban thường vụ Quốc hội | Ủy ban thường vụ Quốc hội có những nhiệm vụ và quyền hạn sau đây: Ra pháp lệnh về những vấn đề được Quốc hội giao... |
| `HP2013_D86` | `HP2013` | 86 | ACTIVE | Điều 86. Vị trí của Chủ tịch nước | Chủ tịch nước là người đứng đầu Nhà nước, thay mặt nước Cộng hòa xã hội chủ nghĩa Việt Nam về đối nội và đối ngoại. |
| `HP2013_D88` | `HP2013` | 88 | ACTIVE | Điều 88. Nhiệm vụ và quyền hạn của Chủ tịch nước | Chủ tịch nước có những nhiệm vụ và quyền hạn sau đây: Công bố Hiến pháp, luật, pháp lệnh; thống lĩnh lực lượng vũ... |
| `HP2013_D94` | `HP2013` | 94 | ACTIVE | Điều 94. Vị trí của Chính phủ | Chính phủ là cơ quan hành chính nhà nước cao nhất của nước Cộng hòa xã hội chủ nghĩa Việt Nam, thực hiện quyền... |
| `HP2013_D102` | `HP2013` | 102 | ACTIVE | Điều 102. Vị trí, chức năng của Tòa án nhân dân | 1. Tòa án nhân dân là cơ quan xét xử của nước Cộng hòa xã hội chủ nghĩa Việt Nam, thực hiện quyền tư pháp. 2. Tòa... |
| `HP2013_D107` | `HP2013` | 107 | ACTIVE | Điều 107. Viện kiểm sát nhân dân | 1. Viện kiểm sát nhân dân thực hành quyền công tố, kiểm sát hoạt động tư pháp. 2. Viện kiểm sát nhân dân có nhiệm... |
| `HP2013_D113` | `HP2013` | 113 | ACTIVE | Điều 113. Hội đồng nhân dân | 1. Hội đồng nhân dân là cơ quan quyền lực nhà nước ở địa phương, đại diện cho ý chí, nguyện vọng và quyền làm chủ... |
| `HP2013_D114` | `HP2013` | 114 | ACTIVE | Điều 114. Ủy ban nhân dân | 1. Ủy ban nhân dân ở cấp chính quyền địa phương do Hội đồng nhân dân cùng cấp bầu là cơ quan chấp hành của Hội... |
| `HP2013_D119` | `HP2013` | 119 | ACTIVE | Điều 119. Hiệu lực tối cao của Hiến pháp | 1. Hiến pháp là luật cơ bản của nước Cộng hòa xã hội chủ nghĩa Việt Nam, có hiệu lực pháp lý cao nhất. Mọi văn bản... |
| `LDD2013_D202` | `LDD2013` | 202 | INACTIVE | Điều 202. Hòa giải tranh chấp đất đai | 1. Nhà nước khuyến khích các bên tranh chấp đất đai tự hòa giải hoặc giải quyết tranh chấp đất đai thông qua hòa... |
| `LDD2024_D12` | `LDD2024` | 12 | ACTIVE | Điều 12. Sở hữu đất đai | Đất đai thuộc sở hữu toàn dân do Nhà nước đại diện chủ sở hữu và thống nhất quản lý. Nhà nước trao quyền sử dụng... |
| `LDD2024_D236` | `LDD2024` | 236 | ACTIVE | Điều 236. Thẩm quyền giải quyết tranh chấp đất đai | 1. Tranh chấp đất đai mà các bên tranh chấp hoặc một trong các bên tranh chấp có Giấy chứng nhận quyền sử dụng... |
| `ND1442021_D5` | `ND1442021` | 5 | INACTIVE | Điều 5. Vi phạm quy định về nếp sống văn minh | 1. Phạt cảnh cáo hoặc phạt tiền từ 300.000 đồng đến 500.000 đồng đối với hành vi không mặc quần áo hoặc mặc quần... |
| `ND1442021_D7` | `ND1442021` | 7 | INACTIVE | Điều 7. Vi phạm quy định về trật tự công cộng (đã hết hiệu lực từ 15/12/2025) | 1. Phạt cảnh cáo hoặc phạt tiền từ 300.000 đồng đến 500.000 đồng đối với hành vi gây mất trật tự ở nơi công cộng... |
| `ND1442021_D15` | `ND1442021` | 15 | INACTIVE | Điều 15. Vi phạm quy định về gây thiệt hại đến tài sản của tổ chức, cá nhân | 1. Phạt tiền từ 2.000.000 đồng đến 3.000.000 đồng đối với một trong những hành vi sau đây: a) Trộm cắp tài sản... |
| `ND1442021_D21` | `ND1442021` | 21 | INACTIVE | Điều 21. Vi phạm quy định về phòng ngừa, ngăn chặn hành vi bạo lực gia đình | Phạt tiền từ 5.000.000 đồng đến 10.000.000 đồng đối với hành vi cản trở người khác phát hiện, khai báo hành vi bạo... |
| `ND1442021_D54` | `ND1442021` | 54 | INACTIVE | Điều 54. Hành vi xúc phạm danh dự, nhân phẩm của thành viên gia đình | 1. Phạt tiền từ 5.000.000 đồng đến 10.000.000 đồng đối với hành vi lăng mạ, chì chiết, xúc phạm danh dự, nhân phẩm... |
| `ND1682024_D7` | `ND1682024` | 7 | ACTIVE | Điều 7. Xử phạt người điều khiển xe mô tô, xe gắn máy vi phạm quy tắc giao thông đường bộ | 1. Phạt tiền từ 400.000 đồng đến 600.000 đồng đối với người điều khiển xe không đội mũ bảo hiểm cho người đi mô... |
| `ND2822025_D5` | `ND2822025` | 5 | ACTIVE | Điều 5. Thời hiệu xử phạt vi phạm hành chính và hình thức xử phạt | 1. Thời hiệu xử phạt vi phạm hành chính trong lĩnh vực an ninh, trật tự, an toàn xã hội là 01 năm; đối với vi phạm... |
| `ND2822025_D7` | `ND2822025` | 7 | ACTIVE | Điều 7. Vi phạm quy định về trật tự công cộng | 1. Phạt cảnh cáo hoặc phạt tiền đối với hành vi gây mất trật tự tại khu dân cư, rạp hát, rạp chiếu phim, nhà văn... |
| `PCTN2018_D2` | `PCTN2018` | 2 | ACTIVE | Điều 2. Các hành vi tham nhũng | 1. Các hành vi tham nhũng trong khu vực nhà nước do người có chức vụ, quyền hạn trong cơ quan, tổ chức, đơn vị khu... |
| `PCTN2018_D3` | `PCTN2018` | 3 | ACTIVE | Điều 3. Giải thích từ ngữ | Trong Luật này, các từ ngữ dưới đây được hiểu như sau: 1. Tham nhũng là hành vi của người có chức vụ, quyền hạn đã... |
| `PCTN2018_D7` | `PCTN2018` | 7 | ACTIVE | Điều 7. Trách nhiệm của cơ quan, tổ chức, đơn vị và người có chức vụ, quyền hạn | 1. Cơ quan, tổ chức, đơn vị, trong phạm vi nhiệm vụ, quyền hạn của mình, có trách nhiệm sau đây: a) Áp dụng các... |
| `PCTN2018_D8` | `PCTN2018` | 8 | ACTIVE | Điều 8. Các hành vi bị nghiêm cấm trong phòng, chống tham nhũng | 1. Các hành vi tham nhũng quy định tại Điều 2 của Luật này. 2. Đe dọa, trả thù, trù dập người phát hiện, báo cáo... |
| `TCTAND2024_D4` | `TCTAND2024` | 4 | ACTIVE | Điều 4. Tổ chức của Tòa án nhân dân (cập nhật mô hình 3 cấp theo Luật số 81/2025/QH15) | 1. Tổ chức của Tòa án nhân dân bao gồm: a) Tòa án nhân dân tối cao; b) Tòa án nhân dân tỉnh, thành phố trực thuộc... |
| `TTATGTDB2024_D9` | `TTATGTDB2024` | 9 | ACTIVE | Điều 9. Quy tắc chung | 1. Người tham gia giao thông đường bộ phải đi bên phải theo chiều đi của mình, đi đúng làn đường, phần đường quy... |
| `TTATGTDB2024_D33` | `TTATGTDB2024` | 33 | ACTIVE | Điều 33. Người lái xe, người được chở trên xe mô tô, xe gắn máy | 1. Người lái xe mô tô hai bánh, xe mô tô ba bánh, xe gắn máy chỉ được chở một người, trừ trường hợp chở người bệnh... |
| `VBQPPL2015_D2` | `VBQPPL2015` | 2 | INACTIVE | Điều 2. Văn bản quy phạm pháp luật | Văn bản quy phạm pháp luật là văn bản có chứa quy phạm pháp luật, được ban hành theo đúng thẩm quyền, hình thức... |
| `VBQPPL2015_D3` | `VBQPPL2015` | 3 | INACTIVE | Điều 3. Giải thích từ ngữ | Trong Luật này, các từ ngữ dưới đây được hiểu như sau: 1. Quy phạm pháp luật là quy tắc xử sự chung, có hiệu lực... |
| `VBQPPL2015_D4` | `VBQPPL2015` | 4 | INACTIVE | Điều 4. Hệ thống văn bản quy phạm pháp luật | 1. Hiến pháp. 2. Bộ luật, luật, nghị quyết của Quốc hội. 3. Pháp lệnh, nghị quyết của Ủy ban thường vụ Quốc hội... |
| `VBQPPL2015_D151` | `VBQPPL2015` | 151 | INACTIVE | Điều 151. Thời điểm có hiệu lực của văn bản quy phạm pháp luật | 1. Thời điểm có hiệu lực của toàn bộ hoặc một phần văn bản quy phạm pháp luật được quy định tại văn bản đó nhưng... |
| `VBQPPL2015_D152` | `VBQPPL2015` | 152 | INACTIVE | Điều 152. Hiệu lực trở về trước của văn bản quy phạm pháp luật | 1. Chỉ trong trường hợp thật cần thiết để bảo đảm lợi ích chung của xã hội, thực hiện các quyền, lợi ích của con... |
| `VBQPPL2015_D153` | `VBQPPL2015` | 153 | INACTIVE | Điều 153. Ngưng hiệu lực văn bản quy phạm pháp luật | 1. Văn bản quy phạm pháp luật bị ngưng hiệu lực toàn bộ hoặc một phần cho đến khi có quyết định xử lý của cơ quan... |
| `VBQPPL2015_D154` | `VBQPPL2015` | 154 | INACTIVE | Điều 154. Trường hợp văn bản quy phạm pháp luật hết hiệu lực | Văn bản quy phạm pháp luật hết hiệu lực toàn bộ hoặc một phần trong các trường hợp sau đây: 1. Hết thời hạn có... |
| `VBQPPL2015_D155` | `VBQPPL2015` | 155 | INACTIVE | Điều 155. Hiệu lực về không gian và đối tượng áp dụng | 1. Văn bản quy phạm pháp luật của các cơ quan nhà nước ở trung ương có hiệu lực trong phạm vi cả nước và được áp... |
| `VBQPPL2015_D156` | `VBQPPL2015` | 156 | INACTIVE | Điều 156. Áp dụng văn bản quy phạm pháp luật | 1. Văn bản quy phạm pháp luật được áp dụng từ thời điểm có hiệu lực. Văn bản quy phạm pháp luật được áp dụng đối... |
| `VBQPPL2025_D4` | `VBQPPL2025` | 4 | ACTIVE | Điều 4. Hệ thống văn bản quy phạm pháp luật | Hệ thống văn bản quy phạm pháp luật gồm: 1. Hiến pháp. 2. Bộ luật, luật, nghị quyết của Quốc hội. 3. Pháp lệnh... |
| `VBQPPL2025_D53` | `VBQPPL2025` | 53 | ACTIVE | Điều 53. Thời điểm có hiệu lực của văn bản quy phạm pháp luật | 1. Thời điểm có hiệu lực của toàn bộ hoặc một phần văn bản quy phạm pháp luật được quy định tại văn bản đó nhưng... |
| `VBQPPL2025_D58` | `VBQPPL2025` | 58 | ACTIVE | Điều 58. Áp dụng văn bản quy phạm pháp luật | 1. Văn bản quy phạm pháp luật được áp dụng từ thời điểm bắt đầu có hiệu lực. 2. Văn bản quy phạm pháp luật được áp... |
| `XLVPHC2012_D2` | `XLVPHC2012` | 2 | ACTIVE | Điều 2. Giải thích từ ngữ | 1. Vi phạm hành chính là hành vi có lỗi do cá nhân, tổ chức thực hiện, vi phạm quy định của pháp luật về quản lý... |
| `XLVPHC2012_D3` | `XLVPHC2012` | 3 | ACTIVE | Điều 3. Nguyên tắc xử lý vi phạm hành chính | 1. Nguyên tắc xử phạt vi phạm hành chính bao gồm: a) Mọi vi phạm hành chính phải được phát hiện, ngăn chặn kịp... |
| `XLVPHC2012_D5` | `XLVPHC2012` | 5 | ACTIVE | Điều 5. Đối tượng bị xử lý vi phạm hành chính | 1. Các đối tượng bị xử phạt vi phạm hành chính bao gồm: a) Người từ đủ 14 tuổi đến dưới 16 tuổi bị xử phạt vi phạm... |
| `XLVPHC2012_D6` | `XLVPHC2012` | 6 | ACTIVE | Điều 6. Thời hiệu xử lý vi phạm hành chính | 1. Thời hiệu xử phạt vi phạm hành chính được quy định như sau: a) Thời hiệu xử phạt vi phạm hành chính là 01 năm... |
| `XLVPHC2012_D9` | `XLVPHC2012` | 9 | ACTIVE | Điều 9. Tình tiết giảm nhẹ | Những tình tiết sau đây là tình tiết giảm nhẹ: 1. Người vi phạm hành chính đã có hành vi ngăn chặn, làm giảm bớt... |
| `XLVPHC2012_D10` | `XLVPHC2012` | 10 | ACTIVE | Điều 10. Tình tiết tăng nặng | Những tình tiết sau đây là tình tiết tăng nặng: 1. Vi phạm hành chính có tổ chức; 2. Vi phạm hành chính nhiều lần... |
| `XLVPHC2012_D11` | `XLVPHC2012` | 11 | ACTIVE | Điều 11. Những trường hợp không xử phạt vi phạm hành chính | Không xử phạt vi phạm hành chính đối với các trường hợp sau đây: 1. Thực hiện hành vi vi phạm hành chính trong... |
| `XLVPHC2012_D21` | `XLVPHC2012` | 21 | ACTIVE | Điều 21. Các hình thức xử phạt và nguyên tắc áp dụng | 1. Các hình thức xử phạt vi phạm hành chính bao gồm: a) Cảnh cáo; b) Phạt tiền; c) Tước quyền sử dụng giấy phép... |
| `XLVPHC2012_D22` | `XLVPHC2012` | 22 | ACTIVE | Điều 22. Cảnh cáo | Cảnh cáo được áp dụng đối với cá nhân, tổ chức vi phạm hành chính không nghiêm trọng, có tình tiết giảm nhẹ và... |
| `XLVPHC2012_D23` | `XLVPHC2012` | 23 | ACTIVE | Điều 23. Phạt tiền | 1. Mức phạt tiền trong xử phạt vi phạm hành chính từ 50.000 đồng đến 1.000.000.000 đồng đối với cá nhân, từ... |
| `XLVPHC2012_D119` | `XLVPHC2012` | 119 | ACTIVE | Điều 119. Các biện pháp ngăn chặn và bảo đảm xử lý vi phạm hành chính | Trong trường hợp cần ngăn chặn kịp thời vi phạm hành chính hoặc để bảo đảm việc xử lý vi phạm hành chính, người có... |

---

## 3. Danh mục Đầy đủ 71 Mục Giáo trình (`textbook_chunks`)

| `chunk_id` | Chương | Tên chương | Tiêu đề mục | Từ khóa / Tóm tắt |
| :--- | :---: | :--- | :--- | :--- |
| `PR_GT_PLDC_CH0_GENERAL` | 0 | Chương Tổng quan: Lý luận chung về Nhà nước và Pháp luật | Khung lý luận mở rộng môn Pháp luật đại cương | GENERAL_THEORY |
| `PR_GT_PLDC_CH1_QPPL` | 1 | Chương 1: Nguồn và Quy phạm pháp luật | Cơ cấu 3 bộ phận của Quy phạm pháp luật | QPPL_STRUCT |
| `PR_GT_PLDC_TRUE_FALSE_METHOD` | 1 | Chương 1: Những vấn đề lý luận chung về Nhà nước và Pháp luật | Phương pháp luận giải câu hỏi Nhận định Đúng / Sai | TRUE_FALSE |
| `PR_TMU_PLDC_CH1_NHA_NUOC` | 1 | Chương 1: Những vấn đề lý luận cơ bản về nhà nước - Nhà nước CHXHCN VN | Lý luận về Nhà nước và Nhà nước CHXHCN Việt Nam (ĐH Thương Mại) | GENERAL_THEORY |
| `TB_CH01_1.1.1` | 1 | Chương 1: Một số vấn đề lý luận cơ bản về nhà nước - Nhà nước CHXHCN... | Nguồn gốc của Nhà nước (Quan niệm phi Mác-xít và Học thuyết Mác - Lênin) | nguồn gốc nhà nước, thuyết thần học, thuyết gia trưởng, thuyết bạo lực, khế ước xã hội, mác... |
| `TB_CH01_1.1.2_1.1.3` | 1 | Chương 1: Một số vấn đề lý luận cơ bản về nhà nước - Nhà nước CHXHCN... | Khái niệm, Bản chất và Đặc điểm của Nhà nước | khái niệm nhà nước, bản chất nhà nước, tính giai cấp, tính xã hội, đặc điểm nhà nước, 5 đặc... |
| `TB_CH01_1.1.4_1.1.5_1.1.6` | 1 | Chương 1: Một số vấn đề lý luận cơ bản về nhà nước - Nhà nước CHXHCN... | Hình thức Nhà nước, Chức năng Nhà nước và Các kiểu Nhà nước | hình thức nhà nước, hình thức chính thể, quân chủ, cộng hòa, cấu trúc nhà nước, đơn nhất, liên... |
| `TB_CH01_1.1.7` | 1 | Chương 1: Một số vấn đề lý luận cơ bản về nhà nước - Nhà nước CHXHCN... | Phân biệt Quyền lực Nhà nước và Quyền lực Xã hội trong thị tộc nguyên thủy | quyền lực nhà nước và quyền lực xã hội, quyền lực nhà nước, quyền lực xã hội, giống nhau, khác... |
| `TB_CH01_1.2.1_1.2.3` | 1 | Chương 1: Một số vấn đề lý luận cơ bản về nhà nước - Nhà nước CHXHCN... | Nhà nước CHXHCN Việt Nam và Bộ máy Nhà nước theo Hiến pháp 2013 | bộ máy nhà nước việt nam, quốc hội, chính phủ, chủ tịch nước, tòa án, viện kiểm sát, hiến pháp... |
| `TH_CH01_SEC01_STATE_ORIGIN` | 1 | Chương 1: Nguồn gốc, Bản chất, Chức năng và Hình thức của Nhà nước | Nguồn gốc của Nhà nước theo quan điểm Chủ nghĩa Mác - Lênin | nguồn gốc nhà nước, mác lênin, công xã nguyên thủy, thị tộc, bộ lạc, ba lần đại phân công lao... |
| `TH_CH01_SEC02_STATE_NATURE` | 1 | Chương 1: Nguồn gốc, Bản chất, Chức năng và Hình thức của Nhà nước | Bản chất của Nhà nước: Tính Giai cấp và Tính Xã hội | bản chất nhà nước, tính giai cấp, tính xã hội, công cụ chuyên chính, bạo lực có tổ chức, quản... |
| `TH_CH01_SEC03_STATE_CHARACTERISTICS` | 1 | Chương 1: Nguồn gốc, Bản chất, Chức năng và Hình thức của Nhà nước | Năm đặc trưng cơ bản phân biệt Nhà nước với các tổ chức khác | đặc trưng nhà nước, phân biệt nhà nước, đơn vị hành chính lãnh thổ, quyền lực công cộng đặc... |
| `TH_CH01_SEC04_STATE_FUNCTIONS` | 1 | Chương 1: Nguồn gốc, Bản chất, Chức năng và Hình thức của Nhà nước | Chức năng của Nhà nước: Chức năng Đối nội và Chức năng Đối ngoại | chức năng nhà nước, đối nội, đối ngoại, phương diện hoạt động, bảo vệ tổ quốc, phát triển kinh... |
| `TH_CH01_SEC05_STATE_FORMS` | 1 | Chương 1: Nguồn gốc, Bản chất, Chức năng và Hình thức của Nhà nước | Hình thức Nhà nước: Chính thể, Cấu trúc và Chế độ Chính trị | hình thức nhà nước, hình thức chính thể, hình thức cấu trúc, chế độ chính trị, quân chủ, cộng... |
| `TH_CH01_SEC06_STATE_TYPES` | 1 | Chương 1: Nguồn gốc, Bản chất, Chức năng và Hình thức của Nhà nước | Kiểu Nhà nước và Quy luật Phát triển Lịch sử | kiểu nhà nước, hình thái kinh tế xã hội, 4 kiểu nhà nước, chủ nô, phong kiến, tư sản, xã hội... |
| `PR_GT_PLDC_CH2_TRUE_FALSE` | 2 | Chương 2: Vi phạm pháp luật và Trách nhiệm pháp lý | Phương pháp giải câu hỏi Nhận định Đúng / Sai | TRUE_FALSE |
| `PR_GT_PLDC_CH2_VPPL` | 2 | Chương 2: Vi phạm pháp luật và Trách nhiệm pháp lý | Bốn yếu tố cấu thành Vi phạm pháp luật | VPPL_4_ELEMENTS |
| `PR_GT_PLDC_QPPL_STRUCTURE` | 2 | Chương 2: Quy phạm pháp luật và Quan hệ pháp luật | Cơ cấu ba bộ phận của Quy phạm pháp luật (QPPL) | QPPL_STRUCTURE |
| `PR_TMU_PLDC_CH2_PHAP_LUAT` | 2 | Chương 2: Một số vấn đề lý luận cơ bản về pháp luật | Lý luận cơ bản về Pháp luật và Hệ thống VBQPPL (ĐH Thương Mại) | GENERAL_THEORY |
| `TB_CH02_2.1.1_2.1.4` | 2 | Chương 2: Một số vấn đề lý luận cơ bản về pháp luật | Khái niệm, Nguồn gốc, Bản chất và 4 Đặc trưng của Pháp luật | khái niệm pháp luật, nguồn gốc pháp luật, bản chất pháp luật, 4 đặc trưng pháp luật, tính... |
| `TB_CH02_2.2.1_2.2.2` | 2 | Chương 2: Một số vấn đề lý luận cơ bản về pháp luật | Mối quan hệ biện chứng giữa Nhà nước và Pháp luật | mối quan hệ giữa nhà nước và pháp luật, nhà nước và pháp luật, nhà nước không cần pháp luật... |
| `TB_CH02_2.3.1_2.3.3` | 2 | Chương 2: Một số vấn đề lý luận cơ bản về pháp luật | Ba hình thức Pháp luật và Hệ thống VBQPPL Việt Nam | hình thức pháp luật, tập quán pháp, tiền lệ pháp, án lệ, văn bản quy phạm pháp luật, hệ thống... |
| `TB_CH02_2.3.4_2.3.5` | 2 | Chương 2: Một số vấn đề lý luận cơ bản về pháp luật | Hiệu lực của VBQPPL và Nguyên tắc Áp dụng Văn bản | hiệu lực văn bản, hiệu lực thời gian, hiệu lực hồi tố, nguyên tắc áp dụng văn bản, điều ước... |
| `TH_CH02_SEC01_APPARATUS_PRINCIPLES` | 2 | Chương 2: Bộ máy Nhà nước Cộng hòa Xã hội Chủ nghĩa Việt Nam | Khái niệm và Nguyên tắc Tổ chức Bộ máy Nhà nước CHXHCN Việt Nam | bộ máy nhà nước việt nam, nguyên tắc tổ chức, quyền lực nhà nước là thống nhất, phân công phối... |
| `TH_CH02_SEC02_PARLIAMENT_POWER` | 2 | Chương 2: Bộ máy Nhà nước Cộng hòa Xã hội Chủ nghĩa Việt Nam | Hệ thống Cơ quan Quyền lực Nhà nước: Quốc hội và Hội đồng Nhân dân | cơ quan quyền lực nhà nước, quốc hội, hội đồng nhân dân, cơ quan đại biểu cao nhất, quyền lập... |
| `TH_CH02_SEC03_STATE_PRESIDENT` | 2 | Chương 2: Bộ máy Nhà nước Cộng hòa Xã hội Chủ nghĩa Việt Nam | Chủ tịch nước Cộng hòa Xã hội Chủ nghĩa Việt Nam | chủ tịch nước, nguyên thủ quốc gia, thay mặt đối nội đối ngoại, thống lĩnh lực lượng vũ trang... |
| `TH_CH02_SEC04_GOVERNMENT_ADMIN` | 2 | Chương 2: Bộ máy Nhà nước Cộng hòa Xã hội Chủ nghĩa Việt Nam | Hệ thống Cơ quan Hành chính Nhà nước: Chính phủ và Ủy ban Nhân dân | chính phủ, ủy ban nhân dân, cơ quan hành chính nhà nước, quyền hành pháp, cơ quan chấp hành... |
| `TH_CH02_SEC05_JUDICIAL_COURTS` | 2 | Chương 2: Bộ máy Nhà nước Cộng hòa Xã hội Chủ nghĩa Việt Nam | Hệ thống Cơ quan Xét xử: Tòa án Nhân dân (Mô hình 3 cấp 2025) | Hiến pháp 2013 (Điều 102), Luật Tổ chức TAND 2024 (Điều 4), Luật số 81/2025/QH15 |
| `TH_CH02_SEC06_PROCURACY_SYSTEM` | 2 | Chương 2: Bộ máy Nhà nước Cộng hòa Xã hội Chủ nghĩa Việt Nam | Hệ thống Cơ quan Kiểm sát: Viện Kiểm sát Nhân dân | viện kiểm sát nhân dân, quyền công tố, kiểm sát hoạt động tư pháp, vksnd tối cao, vksnd cấp... |
| `PR_GT_PLDC_CH3_INHERIT` | 3 | Chương 3: Pháp luật Dân sự - Thừa kế | Quy trình 6 bước giải bài tập Chia di sản thừa kế | CIVIL_INHERIT |
| `PR_GT_PLDC_VPPL_ELEMENTS` | 3 | Chương 3: Vi phạm pháp luật và Trách nhiệm pháp lý | Bốn yếu tố cấu thành Vi phạm pháp luật (VPPL) | VPPL_ELEMENTS |
| `PR_TMU_PLDC_CH3_QPPL` | 3 | Chương 3: Quy phạm pháp luật và Thực hiện pháp luật | Cơ cấu Quy phạm và 4 Hình thức Thực hiện Pháp luật (ĐH Thương Mại) | QPPL_STRUCT |
| `TB_CH03_3.1.1_3.1.2` | 3 | Chương 3: Quy phạm pháp luật và Thực hiện pháp luật | Khái niệm và Cơ cấu 3 bộ phận của Quy phạm pháp luật (Giả định - Quy định - Chế tài) | quy phạm pháp luật, cơ cấu quy phạm, 3 bộ phận, giả định, quy định, chế tài |
| `TB_CH03_3.2.1_3.2.2` | 3 | Chương 3: Quy phạm pháp luật và Thực hiện pháp luật | Bốn hình thức Thực hiện pháp luật và Áp dụng pháp luật | thực hiện pháp luật, 4 hình thức thực hiện, tuân thủ, thi hành, sử dụng, áp dụng pháp luật... |
| `TH_CH03_SEC01_LAW_ORIGIN_NATURE` | 3 | Chương 3: Nguồn gốc, Bản chất, Thuộc tính và Hình thức (Nguồn) của... | Nguồn gốc và Bản chất của Pháp luật | nguồn gốc pháp luật, bản chất pháp luật, tính giai cấp của pháp luật, tính xã hội của pháp... |
| `TH_CH03_SEC02_LAW_ATTRIBUTES` | 3 | Chương 3: Nguồn gốc, Bản chất, Thuộc tính và Hình thức (Nguồn) của... | Ba Thuộc tính Cơ bản của Pháp luật | thuộc tính pháp luật, tính quy phạm phổ biến, tính xác định chặt chẽ về hình thức, tính được... |
| `TH_CH03_SEC03_LAW_AND_MORALS` | 3 | Chương 3: Nguồn gốc, Bản chất, Thuộc tính và Hình thức (Nguồn) của... | Mối quan hệ giữa Pháp luật với Đạo đức và Quy phạm Xã hội | so sánh pháp luật và đạo đức, quy phạm đạo đức, quy phạm pháp luật, cưỡng chế, dư luận xã hội... |
| `TH_CH03_SEC04_LAW_SOURCES` | 3 | Chương 3: Nguồn gốc, Bản chất, Thuộc tính và Hình thức (Nguồn) của... | Các Hình thức (Nguồn) của Pháp luật và Phân biệt VBQPPL | nguồn pháp luật, hình thức pháp luật, tập quán pháp, tiền lệ pháp, án lệ, văn bản quy phạm... |
| `PR_GT_PLDC_CH4_CRIMINAL_AGE` | 4 | Chương 4: Pháp luật Hình sự - Năng lực TNHS theo Độ tuổi | Barem xác định Năng lực Trách nhiệm hình sự theo Độ tuổi | CRIMINAL_AGE |
| `PR_GT_PLDC_CIVIL_INHERITANCE` | 4 | Chương 4: Luật Dân sự và Tố tụng Dân sự | Thuật toán 5 bước giải bài tập Phân chia di sản thừa kế (Bộ luật Dân sự 2015) | CIVIL_INHERIT |
| `PR_TMU_PLDC_CH4_QHPL` | 4 | Chương 4: Quan hệ pháp luật | Cấu thành Quan hệ pháp luật và Sự kiện pháp lý (ĐH Thương Mại) | GENERAL_THEORY |
| `TB_CH04_4.1_4.2` | 4 | Chương 4: Quan hệ pháp luật | Khái niệm, Đặc điểm và Cơ cấu 3 yếu tố của Quan hệ pháp luật | quan hệ pháp luật, cơ cấu quan hệ pháp luật, chủ thể, khách thể, nội dung, năng lực pháp luật... |
| `TB_CH04_4.3` | 4 | Chương 4: Quan hệ pháp luật | Sự kiện pháp lý (Khái niệm, Sự biến pháp lý và Hành vi pháp lý) | sự kiện pháp lý, sự biến pháp lý, hành vi pháp lý, hợp pháp, bất hợp pháp, sự kiện đơn giản... |
| `TH_CH04_SEC01_QPPL_STRUCTURE` | 4 | Chương 4: Quy phạm Pháp luật và Quan hệ Pháp luật | Khái niệm và Cơ cấu 3 Bộ phận của Quy phạm Pháp luật | cấu trúc qppl, cơ cấu 3 bộ phận quy phạm pháp luật, giả định, quy định, chế tài, ai trong hoàn... |
| `TH_CH04_SEC02_QPPL_EXPRESSION` | 4 | Chương 4: Quy phạm Pháp luật và Quan hệ Pháp luật | Bốn Phương thức Thể hiện của QPPL trong Văn bản Luật | Luật TTATGTĐB 2024 (Điều 33), Nghị định 168/2024/NĐ-CP (Điều 7) |
| `TH_CH04_SEC03_QHPL_ELEMENTS` | 4 | Chương 4: Quy phạm Pháp luật và Quan hệ Pháp luật | Quan hệ Pháp luật: Điều kiện Phát sinh và Cơ cấu 3 Thành phần | quan hệ pháp luật, điều kiện phát sinh qhpl, cơ cấu 3 thành phần qhpl, chủ thể, khách thể, nội... |
| `TH_CH04_SEC04_LEGAL_EVENTS` | 4 | Chương 4: Quy phạm Pháp luật và Quan hệ Pháp luật | Sự kiện Pháp lý: Hành vi Pháp lý và Sự biến Pháp lý | sự kiện pháp lý, hành vi pháp lý, sự biến pháp lý, phát sinh thay đổi chấm dứt qhpl, ý chí con... |
| `PR_GT_PLDC_CRIMINAL_AGE_LIABILITY` | 5 | Chương 5: Luật Hình sự và Tố tụng Hình sự | Độ tuổi chịu Trách nhiệm hình sự (Điều 12 BLHS 2015 sđ 2017) | CRIMINAL_AGE |
| `PR_TMU_PLDC_CH5_VPPL_TNPL` | 5 | Chương 5: Vi phạm pháp luật và Trách nhiệm pháp lý | Cấu thành 4 yếu tố VPPL và Phân loại Trách nhiệm pháp lý (ĐH Thương Mại) | VPPL_4_ELEMENTS |
| `TB_CH05_5.1_5.2` | 5 | Chương 5: Vi phạm pháp luật và Trách nhiệm pháp lý | Bốn dấu hiệu, Cấu thành 4 yếu tố của VPPL và 4 loại Trách nhiệm pháp lý | vi phạm pháp luật, 4 dấu hiệu vppl, cấu thành vppl, mặt khách quan, mặt chủ quan, yếu tố lỗi... |
| `TB_CH05_5.3` | 5 | Chương 5: Vi phạm pháp luật và Trách nhiệm pháp lý | Phân biệt 4 hình thức lỗi trong vi phạm pháp luật (Cố ý trực tiếp, Cố ý gián tiếp... | so sánh lỗi cố ý trực tiếp và cố ý gián tiếp, cố ý trực tiếp và cố ý gián tiếp, lỗi cố ý trực... |
| `TB_CH05_5.4` | 5 | Chương 5: Vi phạm pháp luật và Trách nhiệm pháp lý | Mặt khách quan của vi phạm pháp luật và Dấu hiệu thiệt hại thực tế | thiệt hại thực tế xảy ra cho xã hội là dấu hiệu bắt buộc, thiệt hại thực tế, mặt khách quan... |
| `TH_CH05_SEC01_LAW_IMPLEMENTATION` | 5 | Chương 5: Thực hiện Pháp luật, Vi phạm Pháp luật và Cấu thành Vi phạm... | Bốn Hình thức Thực hiện Pháp luật | thực hiện pháp luật, 4 hình thức thực hiện pháp luật, tuân thủ pháp luật, chấp hành thi hành... |
| `TH_CH05_SEC02_VPPL_SIGNS` | 5 | Chương 5: Thực hiện Pháp luật, Vi phạm Pháp luật và Cấu thành Vi phạm... | Khái niệm và Bốn Dấu hiệu Cơ bản của Vi phạm Pháp luật | vi phạm pháp luật, dấu hiệu vppl, hành vi xác định của con người, tính trái pháp luật, có lỗi... |
| `TH_CH05_SEC03_VPPL_FOUR_ELEMENTS` | 5 | Chương 5: Thực hiện Pháp luật, Vi phạm Pháp luật và Cấu thành Vi phạm... | Bốn Yếu tố Cấu thành Vi phạm Pháp luật (Khung Barem ĐHBK Đà Nẵng) | cấu thành vi phạm pháp luật, 4 yếu tố cấu thành vppl, mặt khách quan, mặt chủ quan, khách thể... |
| `TH_CH05_SEC04_ERROR_CLASSIFICATION` | 5 | Chương 5: Thực hiện Pháp luật, Vi phạm Pháp luật và Cấu thành Vi phạm... | Bốn Dạng Lỗi trong Mặt Chủ quan của Vi phạm Pháp luật | 4 dạng lỗi, lỗi cố ý trực tiếp, lỗi cố ý gián tiếp, lỗi vô ý vì quá tự tin, lỗi vô ý do cẩu... |
| `TH_CH05_SEC05_CASE_STUDIES` | 5 | Chương 5: Thực hiện Pháp luật, Vi phạm Pháp luật và Cấu thành Vi phạm... | Các Ví dụ Tình huống Cấu thành Vi phạm Pháp luật Điển hình | ví dụ cấu thành vppl, vụ án đỗ thị kim duân, công ty vedan sông thị vải, trộm cắp nguyễn t... |
| `PR_TMU_PLDC_CH6_DAN_SU` | 6 | Chương 6: Một số nội dung cơ bản của Luật Dân sự | Pháp nhân, Giao dịch dân sự, Quyền sở hữu và Thừa kế (ĐH Thương Mại) | CIVIL_INHERIT |
| `TB_CH06_6.2_6.3` | 6 | Chương 6: Một số nội dung cơ bản của Luật Dân sự | Giao dịch dân sự, Điều kiện có hiệu lực và Hợp đồng dân sự vô hiệu | giao dịch dân sự, hợp đồng dân sự, điều kiện có hiệu lực, giao dịch vô hiệu, hợp đồng vô hiệu... |
| `TB_CH06_6.4_6.5` | 6 | Chương 6: Một số nội dung cơ bản của Luật Dân sự | Tài sản, Quyền sở hữu và Thừa kế theo BLDS 2015 | tài sản điều 105, quyền sở hữu, chiếm hữu, sử dụng, định đoạt, thừa kế, di sản điều 612, điều... |
| `TH_CH06_SEC01_LEGAL_LIABILITY` | 6 | Chương 6: Trách nhiệm Pháp lý và Pháp chế Xã hội Chủ nghĩa | Khái niệm và Bốn Loại Trách nhiệm Pháp lý | trách nhiệm pháp lý, 4 loại trách nhiệm pháp lý, trách nhiệm hình sự, trách nhiệm hành chính... |
| `TH_CH06_SEC02_EXCLUSIONS` | 6 | Chương 6: Trách nhiệm Pháp lý và Pháp chế Xã hội Chủ nghĩa | Các Trường hợp Loại trừ Trách nhiệm Pháp lý | loại trừ trách nhiệm pháp lý, phòng vệ chính đáng, tình thế cấp thiết, sự kiện bất ngờ, không... |
| `TH_CH06_SEC03_SOCIALIST_LEGALITY` | 6 | Chương 6: Trách nhiệm Pháp lý và Pháp chế Xã hội Chủ nghĩa | Pháp chế Xã hội Chủ nghĩa và Nguyên tắc Tối cao của Hiến pháp, Pháp luật | pháp chế xã hội chủ nghĩa, thượng tôn pháp luật, tính tối cao của hiến pháp, bình đẳng trước... |
| `PR_TMU_PLDC_CH7_HINH_SU` | 7 | Chương 7: Một số nội dung cơ bản của Luật Hình sự | Tội phạm, Phân loại, Đồng phạm và Loại trừ TNHS (ĐH Thương Mại) | GENERAL_THEORY |
| `TB_CH07_7.1` | 7 | Chương 7: Một số nội dung cơ bản của Luật Hình sự | Khái niệm, Đối tượng và Phương pháp điều chỉnh, Các nguyên tắc cơ bản và Nguồn của... | luật hình sự, khái niệm luật hình sự, đối tượng điều chỉnh luật hình sự, phương pháp điều... |
| `TB_CH07_7.2` | 7 | Chương 7: Một số nội dung cơ bản của Luật Hình sự | Khái niệm tội phạm và Bốn yếu tố cấu thành tội phạm | tội phạm, khái niệm tội phạm, cấu thành tội phạm, dấu hiệu tội phạm, mặt khách quan tội phạm... |
| `TB_CH07_7.2_7.3` | 7 | Chương 7: Một số nội dung cơ bản của Luật Hình sự | Tội phạm, Đồng phạm, Phòng vệ chính đáng, Tình thế cấp thiết và Hệ thống hình phạt | tội phạm điều 8, phân loại tội phạm điều 9, đồng phạm điều 17, phòng vệ chính đáng điều 22... |
| `PR_TMU_PLDC_CH8_HANH_CHINH` | 8 | Chương 8: Một số nội dung cơ bản của Luật Hành chính | Quản lý hành chính nhà nước và Xử phạt VPHC (ĐH Thương Mại) | GENERAL_THEORY |
| `TB_CH08_8.1_8.3` | 8 | Chương 8: Một số nội dung cơ bản của Luật Hành chính | Quản lý hành chính nhà nước, Vi phạm hành chính và Xử phạt VPHC | luật hành chính, quản lý hành chính, phương pháp quyền uy, quan hệ hành chính dọc ngang, vi... |
| `PR_TMU_PLDC_CH9_THAM_NHUNG` | 9 | Chương 9: Pháp luật về Phòng, chống tham nhũng | Dấu hiệu tham nhũng và Các biện pháp phòng ngừa (ĐH Thương Mại) | GENERAL_THEORY |
| `TB_CH09_9.1_9.2` | 9 | Chương 9: Một số nội dung cơ bản của pháp luật về Phòng, chống tham... | Khái niệm, Dấu hiệu tham nhũng, 12 Hành vi tham nhũng và Các biện pháp phòng ngừa | phòng chống tham nhũng, tham nhũng là gì, 3 dấu hiệu tham nhũng, 12 hành vi tham nhũng, biện... |

---

## 4. Danh sách Chủ đề / Từ khóa `holdout_v2.json` CẦN TRÁNH TRÙNG LẶP (100 câu)

> **Lưu ý chống rò rỉ dữ liệu:** Bảng dưới chỉ liệt kê mã nhận diện, chế độ, nhãn chủ đề, điều luật đích và từ khóa tình huống để Chatbot/người biên soạn **né tránh** kịch bản trùng; tuyệt đối không chứa đáp án mẫu.

| Holdout ID | Mode | Abstain? | Căn cứ liên quan | Tags chủ đề | Từ khóa tình huống cần tránh |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `HOLD_V2_QPPL_001` | `QPPL_STRUCTURE` | NO | `BLHS2015_D123` | quy_dinh_ngam, hinh_su | tội, giết |
| `HOLD_V2_QPPL_002` | `QPPL_STRUCTURE` | NO | `BLHS2015_D173` | quy_dinh_ngam, hinh_su | chế, tội, trộm, cắp |
| `HOLD_V2_QPPL_003` | `QPPL_STRUCTURE` | NO | `HNGD2014_D8` | khong_co_che_tai, hon_nhan | kiện, kết |
| `HOLD_V2_QPPL_004` | `QPPL_STRUCTURE` | NO | `BLDS2015_D117` | khong_co_che_tai, dan_su | kiện, hiệu, lực, giao, dịch |
| `HOLD_V2_QPPL_005` | `QPPL_STRUCTURE` | NO | `BLLD2019_D35` | khong_co_che_tai, lao_dong | chế, quyền, đơn, chấm, dứt, hợp |
| `HOLD_V2_QPPL_006` | `QPPL_STRUCTURE` | NO | `BLHS2015_D168` | quy_dinh_ngam, hinh_su | tội, cướp |
| `HOLD_V2_QPPL_007` | `QPPL_STRUCTURE` | NO | `HP2013_D27` | khong_co_che_tai, hien_phap | quyền, bầu, ứng, công |
| `HOLD_V2_QPPL_008` | `QPPL_STRUCTURE` | NO | `ND2822025_D7` | quy_dinh_ngam, hanh_chinh | chế, Nghị, trật, công |
| `HOLD_V2_QPPL_009` | `QPPL_STRUCTURE` | NO | `BLDS2015_D584` | dan_su, boi_thuong | căn, phát, sinh, bồi, thiệt, hại |
| `HOLD_V2_QPPL_010` | `QPPL_STRUCTURE` | NO | `BLHS2015_D353` | quy_dinh_ngam, tham_nhung | tội, tham |
| `HOLD_V2_QPPL_011` | `QPPL_STRUCTURE` | NO | `BLLD2019_D25` | khong_co_che_tai, lao_dong | thời, gian, thử, việc |
| `HOLD_V2_QPPL_012` | `QPPL_STRUCTURE` | YES | - | abstain_trap, out_of_corpus_law | Đất, đai, kiện, quyền, chuyển, nhượng |
| `HOLD_V2_QHPL_001` | `QHPL_STRUCTURE` | NO | `BLDS2015_D16`, `BLDS2015_D20`, `BLDS2015_D385` | dan_su, hop_dong | hợp, mua, chiếc, máy, hàng |
| `HOLD_V2_QHPL_002` | `QHPL_STRUCTURE` | NO | `BLLD2019_D13`, `BLLD2019_D20`, `TH_CH04_SEC03_QHPL_ELEMENTS` | lao_dong | năng, lực, giao, kết, hợp, thời, hạn, Công, TNHH |
| `HOLD_V2_QHPL_003` | `QHPL_STRUCTURE` | NO | `HNGD2014_D8`, `HNGD2014_D9`, `HNGD2014_D17` | hon_nhan | năng, lực, đăng, kết, hợp, UBND |
| `HOLD_V2_QHPL_004` | `QHPL_STRUCTURE` | NO | `BLDS2015_D20`, `BLDS2015_D468`, `TB_CH04_4.1_4.2` | dan_su, vay_tai_san | vay, triệu, suất, hợp, bằng, văn, bản |
| `HOLD_V2_QHPL_005` | `QHPL_STRUCTURE` | NO | `XLVPHC2012_D3`, `XLVPHC2012_D5`, `ND2822025_D7` | hanh_chinh | phạt, Chiến, CSGT, lập, biên, bản, quyết, gây, rối, trật |
| `HOLD_V2_QHPL_006` | `QHPL_STRUCTURE` | NO | `BLDS2015_D21`, `BLDS2015_D125`, `BLDS2015_D16` | dan_su, chua_thanh_nien | mua, chiếc, điện, thoại, triệu, hàng, cha, năng, lực, trường |
| `HOLD_V2_QHPL_007` | `QHPL_STRUCTURE` | NO | `BLDS2015_D584`, `BLDS2015_D586`, `BLDS2015_D589` | dan_su, boi_thuong | bồi, thiệt, hại, ngoài, hợp, năng, lực, làm, kính, triệu |
| `HOLD_V2_QHPL_008` | `QHPL_STRUCTURE` | NO | `BLDS2015_D16`, `BLDS2015_D20`, `BLDS2015_D192` | dan_su, tang_cho | NLHVDS, lập, hợp, tặng, quyền, căn, nhà, thuộc, hữu, gái |
| `HOLD_V2_QHPL_009` | `QHPL_STRUCTURE` | NO | `HP2013_D102`, `BLDS2015_D74`, `BLDS2015_D20` | to_tung, toa_an | Tòa, xét, tranh, chấp, hợp, Công, NLHVDS |
| `HOLD_V2_QHPL_010` | `QHPL_STRUCTURE` | NO | `BLDS2015_D22`, `BLDS2015_D16`, `BLDS2015_D20` | dan_su, mat_nlhvds | Tòa, tuyên, mất, năng, lực, làm, giám, hợp, bán |
| `HOLD_V2_QHPL_011` | `QHPL_STRUCTURE` | NO | `HP2013_D114`, `BLDS2015_D20`, `TH_CH04_SEC03_QHPL_ELEMENTS` | hanh_chinh, cong_dan | UBND, Hoàng, NLHVDS, thủ, tục, đăng, nghĩa, khiếu, nại, quyết |
| `HOLD_V2_QHPL_012` | `QHPL_STRUCTURE` | NO | `BLHS2015_D2`, `BLHS2015_D12`, `BLHS2015_D171` | hinh_su | phát, sinh, năng, lực, TNHS, cướp, giật, tra, khởi |
| `HOLD_V2_VPPL_001` | `VPPL_ELEMENTS` | NO | `BLHS2015_D134`, `BLHS2015_D10`, `TH_CH05_SEC03_VPPL_FOUR_ELEMENTS` | hinh_su, co_y_truc_tiep | mâu, thuẫn, gậy, đánh |
| `HOLD_V2_VPPL_002` | `VPPL_ELEMENTS` | NO | `BLHS2015_D129`, `BLHS2015_D11`, `TB_CH05_5.3` | hinh_su, vo_y | Bác, kiểm, tra, kết, quả, thử, ứng, thuốc, tiêm, nhầm |
| `HOLD_V2_VPPL_003` | `VPPL_ELEMENTS` | NO | `BLHS2015_D173`, `BLHS2015_D10`, `PR_GT_PLDC_VPPL_ELEMENTS` | hinh_su, trom_cap | lén, lút, phòng, trọ, bạn, lấy, trộm, chiếc, laptop, triệu |
| `HOLD_V2_VPPL_004` | `VPPL_ELEMENTS` | NO | `ND2822025_D7`, `XLVPHC2012_D2`, `XLVPHC2012_D5` | hanh_chinh | tập, cùng, nhóm, bạn, hát, karaoke, bằng, loa, kéo, gây |
| `HOLD_V2_VPPL_005` | `VPPL_ELEMENTS` | NO | `BLDS2015_D584`, `BLDS2015_D589`, `TB_CH05_5.1_5.2` | dan_su | hợp, thuê, căn, nhưng, trả, suốt, tháng, làm, hỏng, thất |
| `HOLD_V2_VPPL_006` | `VPPL_ELEMENTS` | NO | `BLLD2019_D125`, `BLLD2019_D122`, `TH_CH06_SEC01_LEGAL_LIABILITY` | ky_luat | viên, nghỉ, việc, ngày, liên, tiếp, tháng, đáng, công, quyết |
| `HOLD_V2_VPPL_007` | `VPPL_ELEMENTS` | NO | `BLHS2015_D353`, `PCTN2018_D2`, `BLHS2015_D10` | hinh_su, tham_nhung | toán, trưởng, nhà, nước, lợi, chức, lập, chứng, chiếm, đoạt |
| `HOLD_V2_VPPL_008` | `VPPL_ELEMENTS` | NO | `BLHS2015_D21`, `TH_CH05_SEC02_VPPL_SIGNS`, `TH_CH06_SEC02_EXCLUSIONS` | khong_phai_vppl, tam_than | mắc, bệnh, tâm, thần, mất, khả, năng, khiển, giám, gạch |
| `HOLD_V2_VPPL_009` | `VPPL_ELEMENTS` | NO | `BLHS2015_D123`, `BLHS2015_D10`, `TB_CH05_5.3` | hinh_su, co_y_gian_tiep | đặt, điện, quanh, chống, trộm, biết, gây, chết, nhưng, nghĩ |
| `HOLD_V2_VPPL_010` | `VPPL_ELEMENTS` | NO | `BLHS2015_D156`, `BLDS2015_D34`, `BLDS2015_D592` | hinh_su, vu_khong | đăng, thông, tin, bịa, đặt, mạng, lừa, đảo, chiếm, đoạt |
| `HOLD_V2_VPPL_011` | `VPPL_ELEMENTS` | NO | `BLHS2015_D132`, `TH_CH05_SEC03_VPPL_FOUR_ELEMENTS` | hinh_su, khong_hanh_dong | thấy, nạn, giao, thông, bất, đường, vắng, máy, nhưng, cứu |
| `HOLD_V2_VPPL_012` | `VPPL_ELEMENTS` | NO | `BLHS2015_D22`, `TH_CH06_SEC02_EXCLUSIONS` | khong_phai_vppl, phong_ve_chinh_dang | tên, cướp, cầm, dao, đâm, liên, tiếp, bảo, mạng, giật |
| `HOLD_V2_VPPL_013` | `VPPL_ELEMENTS` | NO | `ND2822025_D5`, `XLVPHC2012_D2`, `XLVPHC2012_D5` | hanh_chinh, gia_dinh | bạo, lực, đánh, đập, xúc, chồng, nhưng, truy, cứu |
| `HOLD_V2_VPPL_014` | `VPPL_ELEMENTS` | NO | `BLHS2015_D175`, `BLHS2015_D10` | hinh_su, lam_dung_tin_nhiem | mượn, máy, triệu, bạn, rồi, nảy, sinh, chiếm, đoạt, mang |
| `HOLD_V2_VPPL_015` | `VPPL_ELEMENTS` | NO | `BLHS2015_D178`, `BLHS2015_D11`, `TB_CH05_5.3` | vo_y_qua_tu_tin, dan_su | đốt, rơm, sát, kho, hàng, khác, ngày, gió, lớn, thấy |
| `HOLD_V2_VPPL_016` | `VPPL_ELEMENTS` | YES | - | abstain_trap, missing_article | đối, toàn, trụ |
| `HOLD_V2_INHERIT_001` | `CIVIL_INHERIT` | NO | `BLDS2015_D612`, `BLDS2015_D650`, `BLDS2015_D651` | co_ban, hang_1 | chung, chết, chúc, Hàng, thừa, thứ, nhất, niên, chia |
| `HOLD_V2_INHERIT_002` | `CIVIL_INHERIT` | NO | `BLDS2015_D612`, `BLDS2015_D615`, `BLDS2015_D658`, `BLDS2015_D651` | edge_case_divorced, no_rieng | riêng, triệu, phí, táng, hợp, hết, chết, chúc, thừa, gái |
| `HOLD_V2_INHERIT_003` | `CIVIL_INHERIT` | NO | `BLDS2015_D612`, `BLDS2015_D615`, `BLDS2015_D651` | edge_case_debt_exceeds_joint | chung, triệu, nhưng, chồng, riêng, chết, chúc, Chia |
| `HOLD_V2_INHERIT_004` | `CIVIL_INHERIT` | NO | `BLDS2015_D644`, `BLDS2015_D651`, `BLDS2015_D659` | dieu_644, di_chuc | riêng, triệu, chết, lập, chúc, hợp, toàn, bạn, Hàng, thừa |
| `HOLD_V2_INHERIT_005` | `CIVIL_INHERIT` | NO | `BLDS2015_D651`, `BLDS2015_D652`, `BLDS2015_D660` | the_vi_652 | riêng, chết, chúc, Hàng, thừa, gồm, gái, sống, trai, chia |
| `HOLD_V2_INHERIT_006` | `CIVIL_INHERIT` | NO | `BLDS2015_D620`, `BLDS2015_D651` | tu_choi_620 | riêng, triệu, chết, chúc, Hàng, thừa, thứ, nhất, Tuy, nhiên |
| `HOLD_V2_INHERIT_007` | `CIVIL_INHERIT` | NO | `BLDS2015_D621`, `BLDS2015_D651` | khong_duoc_huong_621, hamilton_rounding | riêng, chết, chúc, Hàng, thừa, gồm, niên, Biết, Tòa, kết |
| `HOLD_V2_INHERIT_008` | `CIVIL_INHERIT` | NO | `BLDS2015_D612`, `BLDS2015_D650`, `BLDS2015_D651`, `BLDS2015_D659` | ket_hop_di_chuc_va_phap_luat | chung, chết, phí, táng, hết, triệu, chúc, hợp, đoạt, Hàng |
| `HOLD_V2_INHERIT_009` | `CIVIL_INHERIT` | NO | `BLDS2015_D644`, `BLDS2015_D651`, `BLDS2015_D659` | dieu_644, thanh_nien_khong_huong_644 | riêng, triệu, lập, chúc, hợp, trưởng, toàn, Hàng, thừa, gồm |
| `HOLD_V2_INHERIT_010` | `CIVIL_INHERIT` | NO | `BLDS2015_D644`, `BLDS2015_D651` | dieu_644, mat_kha_nang_lao_dong | độc, thân, riêng, triệu, lập, chúc, hợp, trai, ruột, toàn |
| `HOLD_V2_INHERIT_011` | `CIVIL_INHERIT` | NO | `BLDS2015_D612`, `BLDS2015_D615`, `BLDS2015_D651` | tai_san_chung_rieng_no_chung | chung, triệu, Ngoài, riêng, chết, chúc, hàng, thừa, gồm, chia |
| `HOLD_V2_INHERIT_012` | `CIVIL_INHERIT` | NO | `BLDS2015_D644`, `BLDS2015_D650`, `BLDS2015_D651`, `BLDS2015_D659` | dieu_644_topup | riêng, lập, chúc, hợp, tặng, triệu, thiện, đoạt, Hàng, thừa |
| `HOLD_V2_INHERIT_013` | `CIVIL_INHERIT` | NO | `BLDS2015_D613`, `BLDS2015_D651`, `BLDS2015_D22` | mat_nlhvds_van_duoc_huong | riêng, chết, chúc, Hàng, thừa, thứ, nhất, gồm, mất, năng |
| `HOLD_V2_INHERIT_014` | `CIVIL_INHERIT` | NO | `BLDS2015_D615`, `BLDS2015_D658` | edge_case_insolvent_estate, dieu_658 | độc, thân, riêng, triệu, nhưng, phí, táng, chết, chúc, nghĩa |
| `HOLD_V2_INHERIT_015` | `CIVIL_INHERIT` | NO | `BLDS2015_D651`, `BLDS2015_D653` | con_nuoi_653 | chung, hai, bên, qua, đời, chồng, nuôi, hợp, chết, chúc |
| `HOLD_V2_INHERIT_016` | `CIVIL_INHERIT` | NO | `BLDS2015_D643`, `BLDS2015_D650`, `BLDS2015_D651` | di_chuc_khong_hieu_luc_643 | riêng, lập, chúc, hợp, toàn, bạn, Tuy, nhiên, chết, hàng |
| `HOLD_V2_AGE_001` | `CRIMINAL_AGE` | NO | `BLHS2015_D9`, `BLHS2015_D12`, `BLHS2015_D171` | 14_to_16, not_liable_severity | cướp, giật, tội, nghiêm, phạt, chịu |
| `HOLD_V2_AGE_002` | `CRIMINAL_AGE` | NO | `BLHS2015_D9`, `BLHS2015_D12`, `BLHS2015_D123` | 14_to_16, liable | giết, tội, đặc, biệt, nghiêm, chịu |
| `HOLD_V2_AGE_003` | `CRIMINAL_AGE` | NO | `BLHS2015_D12`, `BLHS2015_D173` | under_14, not_liable | tháng, trộm, cắp, triệu, thuộc, khung, rất, nghiêm, chịu |
| `HOLD_V2_AGE_004` | `CRIMINAL_AGE` | NO | `BLHS2015_D9`, `BLHS2015_D12`, `BLHS2015_D173`, `BLHS2015_D91` | 16_plus, liable | tháng, trộm, cắp, tội, nghiêm, chịu |
| `HOLD_V2_AGE_005` | `CRIMINAL_AGE` | NO | `BLHS2015_D9`, `BLHS2015_D12`, `BLHS2015_D174` | 14_to_16, not_in_28_catalog | lừa, đảo, chiếm, đoạt, tội, rất, nghiêm, chịu |
| `HOLD_V2_AGE_006` | `CRIMINAL_AGE` | NO | `BLHS2015_D9`, `BLHS2015_D12`, `BLHS2015_D128` | 14_to_16, unintentional | làm, chết, phạt, tối, chịu |
| `HOLD_V2_AGE_007` | `CRIMINAL_AGE` | NO | `BLTTHS2015_D417`, `BLHS2015_D9`, `BLHS2015_D12`, `BLHS2015_D134` | art_417_bltths, liable | can, sinh, ngày, tháng, gây, thuộc, BLHS, tội, rất, nghiêm |
| `HOLD_V2_AGE_008` | `CRIMINAL_AGE` | NO | `BLTTHS2015_D417`, `BLHS2015_D9`, `BLHS2015_D12`, `BLHS2015_D330` | art_417_bltths, boundary_age_16 | sinh, tháng, ngày, chống, công, BLHS, tội, nghiêm, chịu |
| `HOLD_V2_AGE_009` | `CRIMINAL_AGE` | NO | `BLHS2015_D9`, `BLHS2015_D12`, `BLHS2015_D142` | 14_to_16, liable | tháng, hiếp, dâm, tội, đặc, biệt, nghiêm, chịu |
| `HOLD_V2_AGE_010` | `CRIMINAL_AGE` | NO | `BLHS2015_D9`, `BLHS2015_D12`, `BLHS2015_D286` | 14_to_16, cybercrime_286 | tháng, phát, tán, độc, gây, hại, mạng, máy, thuộc, BLHS |
| `HOLD_V2_AGE_011` | `CRIMINAL_AGE` | NO | `BLHS2015_D9`, `BLHS2015_D12`, `BLHS2015_D354` | 14_to_16, not_in_28_catalog | tội, rất, nghiêm, chịu |
| `HOLD_V2_AGE_012` | `CRIMINAL_AGE` | NO | `BLHS2015_D12`, `BLHS2015_D40`, `BLHS2015_D101`, `BLHS2015_D168` | 16_to_18, art_40_101 | cướp, khung, phạt, chịu |
| `HOLD_V2_TF_001` | `TRUE_FALSE` | NO | `TH_CH05_SEC02_VPPL_SIGNS`, `BLHS2015_D21` | universal_quantifier_trap | trái |
| `HOLD_V2_TF_002` | `TRUE_FALSE` | NO | `TH_CH04_SEC01_QPPL_STRUCTURE`, `TH_CH04_SEC02_QPPL_EXPRESSION` | universal_quantifier_trap, qppl | chế, cùng |
| `HOLD_V2_TF_003` | `TRUE_FALSE` | NO | `BLHS2015_D12` | criminal_age, universal_quantifier_trap | chịu, tội, rất, nghiêm, đặc, biệt |
| `HOLD_V2_TF_004` | `TRUE_FALSE` | NO | `BLDS2015_D651` | inheritance, hang_1 | dâu, luôn, thuộc, hàng, thừa, thứ, nhất, cha, chồng |
| `HOLD_V2_TF_005` | `TRUE_FALSE` | NO | `BLDS2015_D16`, `BLDS2015_D20` | qhpl, nlpl_vs_nlhv | Năng, lực, xuất |
| `HOLD_V2_TF_006` | `TRUE_FALSE` | NO | `TH_CH03_SEC04_LAW_SOURCES`, `TB_CH02_2.3.1_2.3.3` | nguon_phap_luat | nguồn, duy, nhất, yếu, Việt |
| `HOLD_V2_TF_007` | `TRUE_FALSE` | NO | `HP2013_D119`, `VBQPPL2025_D4` | hien_phap | văn, bản, hiệu, lực, cao, nhất, thống, Việt |
| `HOLD_V2_TF_008` | `TRUE_FALSE` | NO | `BLDS2015_D626`, `BLDS2015_D644` | inheritance, dieu_644 | trường, hợp, lập, chúc, toàn, quyền, đoạt, bất, giới, hạn |
| `HOLD_V2_TF_009` | `TRUE_FALSE` | NO | `VBQPPL2025_D58`, `BLHS2015_D7` | vbqppl, hoi_to | Văn, bản, luôn, hiệu, lực, trở, đối, xảy, ngày |
| `HOLD_V2_TF_010` | `TRUE_FALSE` | NO | `TB_CH04_4.3`, `TH_CH04_SEC04_LEGAL_EVENTS` | su_kien_phap_ly | biến, kiện, phát, sinh, hoàn, toàn, phụ, thuộc, tiếp, tham |
| `HOLD_V2_TF_011` | `TRUE_FALSE` | NO | `BLDS2015_D584`, `TH_CH06_SEC01_LEGAL_LIABILITY` | trach_nhiem_phap_ly | vừa, chịu, bồi, thiệt, hại, cùng, tội |
| `HOLD_V2_TF_012` | `TRUE_FALSE` | NO | `BLLD2019_D25` | lao_dong, universal_quantifier_trap | thời, gian, thử, việc, đối, loại, công, tối, ngày |
| `HOLD_V2_TF_013` | `TRUE_FALSE` | NO | `TB_CH03_3.2.1_3.2.2`, `TH_CH05_SEC01_LAW_IMPLEMENTATION` | thuc_hien_phap_luat | nhà, nước, thẩm, quyền |
| `HOLD_V2_TF_014` | `TRUE_FALSE` | NO | `BLDS2015_D652`, `BLDS2015_D622` | inheritance, universal_quantifier_trap | thừa, chết, trường, hợp, thuộc, Nhà, nước |
| `HOLD_V2_TF_015` | `TRUE_FALSE` | YES | - | abstain_trap, out_of_corpus_law | Doanh, nghiệp, công, bắt, buộc, nhất, sáng, lập |
| `HOLD_V2_TF_016` | `TRUE_FALSE` | YES | - | abstain_trap, out_of_corpus_law | Đầu, nước, ngoài, xin, chấp, thuận, trương, Thủ, tướng, phủ |
| `HOLD_V2_THEORY_001` | `GENERAL_THEORY` | NO | `TH_CH01_SEC05_STATE_FORMS`, `TB_CH01_1.1.4_1.1.5_1.1.6` | nha_nuoc, so_sanh | sánh, nhà, nước, đơn, nhất, liên, bang |
| `HOLD_V2_THEORY_002` | `GENERAL_THEORY` | NO | `TH_CH01_SEC03_STATE_CHARACTERISTICS`, `TB_CH01_1.1.2_1.1.3` | nha_nuoc, dac_trung | đặc, trưng, bản, Nhà, nước, biệt, chức, khác |
| `HOLD_V2_THEORY_003` | `GENERAL_THEORY` | NO | `TH_CH03_SEC02_LAW_ATTRIBUTES`, `TB_CH02_2.1.1_2.1.4` | phap_luat, thuoc_tinh | bản, thuộc |
| `HOLD_V2_THEORY_004` | `GENERAL_THEORY` | NO | `TH_CH05_SEC01_LAW_IMPLEMENTATION`, `TB_CH03_3.2.1_3.2.2` | thuc_hien_phap_luat, so_sanh | sánh, bốn, thủ |
| `HOLD_V2_THEORY_005` | `GENERAL_THEORY` | NO | `TB_CH05_5.3`, `TH_CH05_SEC04_ERROR_CLASSIFICATION` | loi, so_sanh | biệt, bốn, lỗi, mặt, tiếp, gián, quá, tin, thả |
| `HOLD_V2_THEORY_006` | `GENERAL_THEORY` | NO | `TH_CH03_SEC03_LAW_AND_MORALS` | phap_luat_va_dao_duc | đạo, đức |
| `HOLD_V2_THEORY_007` | `GENERAL_THEORY` | NO | `TH_CH06_SEC01_LEGAL_LIABILITY`, `TB_CH05_5.1_5.2` | trach_nhiem_phap_ly | khái, niệm, biệt, loại, phổ, biến, Việt |
| `HOLD_V2_THEORY_008` | `GENERAL_THEORY` | NO | `HP2013_D69`, `HP2013_D94`, `HP2013_D102`, `TCTAND2024_D4`, `TH_CH02_SEC01_APPARATUS_PRINCIPLES`, `TH_CH02_SEC05_JUDICIAL_COURTS` | bo_may_nha_nuoc | khái, niệm, chức, năng, Quốc, phủ, Tòa, máy, nhà, nước |
| `HOLD_V2_THEORY_009` | `GENERAL_THEORY` | NO | `VBQPPL2025_D4`, `VBQPPL2025_D58`, `TB_CH02_2.3.1_2.3.3` | vbqppl | biệt, thống, văn, bản, Việt, thứ, bậc, hiệu, lực, quyền |
| `HOLD_V2_THEORY_010` | `GENERAL_THEORY` | YES | - | abstain_trap, out_of_corpus_law | sánh, chế, phạt, hợp, bồi, thiệt, hại |
| `HOLD_V2_FREE_001` | `FREE_CHAT` | NO | `TB_CH05_5.3`, `TH_CH05_SEC04_ERROR_CLASSIFICATION` | on_tap, loi | ngắn, gọn, hiểu, khác, nhau, lỗi, gián, tiếp, quá, tin |
| `HOLD_V2_FREE_002` | `FREE_CHAT` | NO | `TH_CH04_SEC01_QPPL_STRUCTURE`, `TH_CH04_SEC02_QPPL_EXPRESSION` | on_tap, qppl | tôi, mẹo, biệt, nhanh, ngầm, làm, bài, tập, QPPL |
| `HOLD_V2_FREE_003` | `FREE_CHAT` | NO | `BLDS2015_D16`, `BLDS2015_D24` | on_tap, dan_su | hạn, chế, năng, lực |
| `HOLD_V2_FREE_004` | `FREE_CHAT` | NO | `PCTN2018_D2`, `TB_CH09_9.1_9.2` | on_tap, tham_nhung | Tóm, tham, nhũng, phổ, biến, Phòng, chống, sinh, viên, nhớ |
| `HOLD_V2_FREE_005` | `FREE_CHAT` | YES | - | abstain_trap, out_of_corpus_law | giúp, tôi, giảm, trừ, cảnh, bậc, thuế, thu, nhập, nhất |
| `HOLD_V2_FREE_006` | `FREE_CHAT` | YES | - | abstain_trap, off_domain | tiết, công, nấu, phở, chuẩn, bằng, suất |

---

## 5. Quy chuẩn Định dạng Tệp Hạt giống `raw_seeds/*.jsonl` cho `compile_human_llm_seeds.py`

Mỗi dòng trong `VietLawAssist_Cloud_V2/training/raw_seeds/*.jsonl` là một đối tượng JSON theo một trong 2 mẫu sau:

### 5.1. Mẫu Hạt giống SFT (`seed_type: "sft"`)
```json
{
  "seed_type": "sft",
  "mode": "VPPL_ELEMENTS",
  "scenario_family_id": "vppl_non_vppl_art22_self_defense_shop",
  "is_vppl": false,
  "question": "Tình huống mới hoàn toàn (khác holdout_v2)...",
  "oracle_doc_ids": ["BLHS2015_D22", "TH_CH06_SEC02_EXCLUSIONS"],
  "hard_distractor_ids": ["BLHS2015_D134", "BLHS2015_D23"],
  "think": "Áp dụng Điều 22 BLHS 2015 vì ... Loại trừ Điều 134 (cố ý gây thương tích) và Điều 23 (tình thế cấp thiết) vì ...",
  "answer": "**Phần 1: ...**\n...\n**Phần 2: ...**\n...\n**Phần 3: ...**"
}
```
- Với `CIVIL_INHERIT`: truyền thêm `"case_state": {...}` (đúng schema `InheritanceCaseState`); trình biên dịch tự chạy `solve_inheritance()` khóa 100% số học, bảng Markdown và chỉ dẫn Điều 644 khi `has_valid_will=true`.
- Với `CRIMINAL_AGE`: truyền thêm `"age_input": {...}` (và tùy chọn `"art_417_applied": true/false`, `"offense_date"`, `"birth_year"`); trình biên dịch tự chạy `solve_criminal_age()` khóa 100% kết luận và mức độ tiếng Việt.
- Với `ABSTAIN`: đặt `"is_abstain": true`, `"abstain_reason": "ABSTAIN_OUT_OF_CORPUS_LAW"` (hoặc `"ABSTAIN_MISSING_ARTICLE"`), `"oracle_doc_ids": []`.

### 5.2. Mẫu Hạt giống DPO (`seed_type: "dpo"`)
```json
{
  "seed_type": "dpo",
  "mode": "CIVIL_INHERIT",
  "scenario_family_id": "dpo_inherit_wrong_644_intestate_hoa",
  "error_category": "INHERIT_ART644_MISAPPLICATION",
  "rejected_source": "llm_counterfactual",
  "question": "Ông Hải và bà Lan có tài sản chung...",
  "case_state": {...},
  "oracle_doc_ids": ["BLDS2015_D612", "BLDS2015_D651"],
  "hard_distractor_ids": ["BLDS2015_D644"],
  "rejected": "... (bắt buộc sai trực tiếp trên chính nhân vật Ông Hải, bà Lan và số tiền của đề bài này; CẤM tiền tố [DPO] )"
}
```
- Với các mode không chạy solver (`VPPL_ELEMENTS`, `QHPL_STRUCTURE`, `QPPL_STRUCTURE`, `TRUE_FALSE`, `GENERAL_THEORY`, `FREE_CHAT`), mẫu `dpo` bắt buộc kèm trường `"answer"` (hoặc `"chosen"`) làm đáp án chuẩn.
- Hỗ trợ nhập trực tiếp `"rejected_source": "on_policy_c3b"` từ log lỗi thực tế của checkpoint `C3b`.

### 5.3. Mục tiêu Khối lượng Tinh gọn LIMA v2.1
- **SFT:** `1,200 - 1,500` mẫu (`~1,350` mẫu: 90% Train / 10% Val tách rời tuyệt đối theo `scenario_family_id`).
- **DPO:** `~400` cặp tương phản (`0%` tiền tố `[DPO] `, `0%` số tiền tĩnh hardcode).
- **Ngân sách độ dài:** `p50 <= 1,300 tokens` (mục tiêu `1,150 - 1,250 tokens`), `truncated_pct <= 5%` ở `max_seq_len=2048`.
