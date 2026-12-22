"""Verified editions of laws on legislation, procedure and court organization."""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import re
import subprocess

from research.v3.knowledge.official import ParagraphParser, SUBDIVISIONS, decode_html
from research.v3.knowledge.special_laws import GovernmentParser, government_body
from .law_social import CHECKED_THROUGH, GOV_PDF, MOJ, Publication, _content_hash, _sha


NEWS = "https://xaydungchinhsach.chinhphu.vn/"
SOURCES = {
    "legislation": Publication("80-2015.pdf", GOV_PDF + "2015/07/80-qh-13.signed.pdf",
                               "3c7685e34d39eda4df2a89ce8bf7d1fec82abb711443ea13551f74fddfa216b9"),
    "amend_2020": Publication("63-2020.pdf", GOV_PDF + "2020/07/63.signed.pdf",
                              "3544c9a2d9a0c520282f67c18bf4987997e27ed1ab6dc3309ff284c856cd65d8"),
    "legislation_2025": Publication("64-2025.html", NEWS + "toan-van-luat-so-64-2025-qh15-ban-hanh-van-ban-quy-pham-phap-luat-119250311155839688.htm",
                                    "289f5a15369215430b863ade17ac28a0d1e0b55606593353504bed79839e668d"),
    "amend_2025": Publication("87-2025.pdf", GOV_PDF + "2025/7/87-2025-qh15.pdf",
                              "9611ab855396f3bf198578f5df9f162c8a23b46cdca6b4db604ea7f498174ea9"),
    "court": Publication("34-2024.pdf", GOV_PDF + "2024/9/34-2024-qh15.pdf",
                         "93563b0c26b6f1d596b7f7a3c5d3a654796245d5abe1265920be52cd1ff6553e"),
    "court_amended": Publication("81-2025.pdf", GOV_PDF + "2025/7/81qh.signed.pdf",
                                 "8dde2d587feabb8ec6431f1399c18c1671c6bd88cd15ebdfa885d8e0a60a087a"),
    "criminal": Publication("2015-blhs-moj.json", MOJ + "96122",
                             "8e7d633047979089f22082056ce4d7d9bb9e380d284c99f9d00711060a074ad7"),
    "procedure": Publication("417-moj.json", MOJ + "96172",
                              "4c91ab674d183e6e1e56bf8fc8471beffde5dc75a62850802e14e8b11550f3c7"),
    "juvenile": Publication("../legal-criminal/59-2024.pdf", GOV_PDF + "2025/01/luat59_tiep.pdf",
                             "9db62d53abc5196f5e4562adaa87cdef68650cb5b7d48658e62c835f6001915f"),
    "criminal_amended": Publication("../legal-criminal/12-2017.pdf", GOV_PDF + "2017/07/12.signed.pdf",
                                     "c46d7309658740541c1de33771ab12c19a6a0254eebd18e788ab89b0f2e17c97"),
    "criminal_effectivity": Publication("../legal-criminal/41-2017.pdf", GOV_PDF + "2017/07/41.signed.pdf",
                                         "c4e82d5cfc5bee5302dea386c4e8cd341c244d464f92a3e9a2d6ae080928cfa1"),
}
RECEIPT = "unified/legal-procedure/verified.json"
RECEIPT_SHA256 = "e2f38d177a374caf2d662abc298d1cd6447cdf9ee7c3fb319e6c6dcd2aa1ca52"
HISTORICAL = "Kiểm quy định chuyển tiếp theo thời điểm của hồ sơ và hành vi."
LEGISLATION_NOTE = "Đối chiếu Điều 71–72 Luật 64/2025/QH15 nếu hồ sơ thuộc phạm vi chuyển tiếp."
COURT_NOTE = "Kiểm Điều 2 Luật 81/2025/QH15 về xử lý chuyển tiếp."

# Literal transcriptions where the pinned official PDF has no legal-text layer.
# Each value records the printed heading and text. Newlines preserve legal units.
OLD_LEGISLATION = {
    2: (1, 1, """Điều 2. Văn bản quy phạm pháp luật
Văn bản quy phạm pháp luật là văn bản có chứa quy phạm pháp luật, được ban hành theo đúng thẩm quyền, hình thức, trình tự, thủ tục quy định trong Luật này.
Văn bản có chứa quy phạm pháp luật nhưng được ban hành không đúng thẩm quyền, hình thức, trình tự, thủ tục quy định trong Luật này thì không phải là văn bản quy phạm pháp luật."""),
    3: (1, 1, """Điều 3. Giải thích từ ngữ
Trong Luật này, các từ ngữ dưới đây được hiểu như sau:
1. Quy phạm pháp luật là quy tắc xử sự chung, có hiệu lực bắt buộc chung, được áp dụng lặp đi lặp lại nhiều lần đối với cơ quan, tổ chức, cá nhân trong phạm vi cả nước hoặc đơn vị hành chính nhất định, do cơ quan nhà nước, người có thẩm quyền quy định trong Luật này ban hành và được Nhà nước bảo đảm thực hiện.
2. Đối tượng chịu sự tác động trực tiếp của văn bản quy phạm pháp luật là cơ quan, tổ chức, cá nhân có quyền, nghĩa vụ, trách nhiệm chịu ảnh hưởng trực tiếp từ việc áp dụng văn bản đó sau khi được ban hành.
3. Giải thích Hiến pháp, luật, pháp lệnh là việc Ủy ban thường vụ Quốc hội làm rõ tinh thần, nội dung của điều, khoản, điểm trong Hiến pháp, luật, pháp lệnh để có nhận thức, thực hiện, áp dụng đúng, thống nhất pháp luật."""),
    4: (1, 2, """Điều 4. Hệ thống văn bản quy phạm pháp luật
1. Hiến pháp.
2. Bộ luật, luật (sau đây gọi chung là luật), nghị quyết của Quốc hội.
3. Pháp lệnh, nghị quyết của Ủy ban thường vụ Quốc hội; nghị quyết liên tịch giữa Ủy ban thường vụ Quốc hội với Đoàn Chủ tịch Ủy ban trung ương Mặt trận Tổ quốc Việt Nam.
4. Lệnh, quyết định của Chủ tịch nước.
5. Nghị định của Chính phủ; nghị quyết liên tịch giữa Chính phủ với Đoàn Chủ tịch Ủy ban trung ương Mặt trận Tổ quốc Việt Nam.
6. Quyết định của Thủ tướng Chính phủ.
7. Nghị quyết của Hội đồng Thẩm phán Tòa án nhân dân tối cao.
8. Thông tư của Chánh án Tòa án nhân dân tối cao; thông tư của Viện trưởng Viện kiểm sát nhân dân tối cao; thông tư của Bộ trưởng, Thủ trưởng cơ quan ngang bộ; thông tư liên tịch giữa Chánh án Tòa án nhân dân tối cao với Viện trưởng Viện kiểm sát nhân dân tối cao; thông tư liên tịch giữa Bộ trưởng, Thủ trưởng cơ quan ngang bộ với Chánh án Tòa án nhân dân tối cao, Viện trưởng Viện kiểm sát nhân dân tối cao; quyết định của Tổng Kiểm toán nhà nước.
9. Nghị quyết của Hội đồng nhân dân tỉnh, thành phố trực thuộc trung ương (sau đây gọi chung là cấp tỉnh).
10. Quyết định của Ủy ban nhân dân cấp tỉnh.
11. Văn bản quy phạm pháp luật của chính quyền địa phương ở đơn vị hành chính - kinh tế đặc biệt.
12. Nghị quyết của Hội đồng nhân dân huyện, quận, thị xã, thành phố thuộc tỉnh, thành phố thuộc thành phố trực thuộc trung ương (sau đây gọi chung là cấp huyện).
13. Quyết định của Ủy ban nhân dân cấp huyện.
14. Nghị quyết của Hội đồng nhân dân xã, phường, thị trấn (sau đây gọi chung là cấp xã).
15. Quyết định của Ủy ban nhân dân cấp xã."""),
    151: (71, 71, """Điều 151. Thời điểm có hiệu lực của văn bản quy phạm pháp luật
1. Thời điểm có hiệu lực của toàn bộ hoặc một phần văn bản quy phạm pháp luật được quy định tại văn bản đó nhưng không sớm hơn 45 ngày kể từ ngày thông qua hoặc ký ban hành đối với văn bản quy phạm pháp luật của cơ quan nhà nước trung ương; không sớm hơn 10 ngày kể từ ngày ký ban hành đối với văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân cấp tỉnh; không sớm hơn 7 ngày kể từ ngày ký ban hành đối với văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân cấp huyện và cấp xã.
2. Văn bản quy phạm pháp luật được ban hành theo trình tự, thủ tục rút gọn thì có thể có hiệu lực kể từ ngày thông qua hoặc ký ban hành, đồng thời phải được đăng ngay trên Cổng thông tin điện tử của cơ quan ban hành và phải được đưa tin trên phương tiện thông tin đại chúng; đăng Công báo nước Cộng hòa xã hội chủ nghĩa Việt Nam hoặc Công báo tỉnh, thành phố trực thuộc trung ương chậm nhất là sau 03 ngày kể từ ngày công bố hoặc ký ban hành."""),
    152: (72, 72, """Điều 152. Hiệu lực trở về trước của văn bản quy phạm pháp luật
1. Chỉ trong trường hợp thật cần thiết để bảo đảm lợi ích chung của xã hội, thực hiện các quyền, lợi ích của tổ chức, cá nhân được quy định trong luật, nghị quyết của Quốc hội, văn bản quy phạm pháp luật của cơ quan trung ương mới được quy định hiệu lực trở về trước.
2. Không được quy định hiệu lực trở về trước đối với các trường hợp sau đây:
a) Quy định trách nhiệm pháp lý mới đối với hành vi mà vào thời điểm thực hiện hành vi đó pháp luật không quy định trách nhiệm pháp lý;
b) Quy định trách nhiệm pháp lý nặng hơn.
3. Văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân các cấp, chính quyền địa phương ở đơn vị hành chính - kinh tế đặc biệt không được quy định hiệu lực trở về trước."""),
    153: (72, 72, """Điều 153. Ngưng hiệu lực văn bản quy phạm pháp luật
1. Văn bản quy phạm pháp luật ngưng hiệu lực toàn bộ hoặc một phần cho đến khi có quyết định xử lý của cơ quan nhà nước có thẩm quyền trong các trường hợp sau đây:
a) Bị đình chỉ việc thi hành theo quy định tại khoản 3 Điều 164, khoản 2 Điều 165, khoản 2 và khoản 3 Điều 166, khoản 2 và khoản 3 Điều 167 của Luật này. Trường hợp cơ quan nhà nước có thẩm quyền ra quyết định bãi bỏ thì văn bản hết hiệu lực; nếu không ra quyết định bãi bỏ thì văn bản tiếp tục có hiệu lực;
b) Cơ quan có thẩm quyền ban hành văn bản quy phạm pháp luật quyết định ngưng hiệu lực của văn bản đó trong một thời hạn nhất định để giải quyết các vấn đề kinh tế - xã hội phát sinh.
2. Thời điểm ngưng hiệu lực, tiếp tục có hiệu lực của văn bản hoặc hết hiệu lực của văn bản phải được quy định rõ tại văn bản quy phạm pháp luật của cơ quan nhà nước có thẩm quyền.
3. Quyết định đình chỉ việc thi hành, quyết định xử lý văn bản quy phạm pháp luật phải đăng Công báo, đưa tin trên các phương tiện thông tin đại chúng chậm nhất là 03 ngày kể từ ngày ra quyết định."""),
    154: (72, 72, """Điều 154. Trường hợp văn bản quy phạm pháp luật hết hiệu lực
Văn bản quy phạm pháp luật hết hiệu lực toàn bộ hoặc một phần trong các trường hợp sau đây:
1. Hết thời hạn có hiệu lực đã được quy định trong văn bản;
2. Được sửa đổi, bổ sung hoặc thay thế bằng văn bản quy phạm pháp luật mới của chính cơ quan nhà nước đã ban hành văn bản đó;
3. Bị bãi bỏ bằng một văn bản của cơ quan nhà nước có thẩm quyền;
4. Văn bản quy phạm pháp luật hết hiệu lực thì văn bản quy phạm pháp luật quy định chi tiết thi hành văn bản đó cũng đồng thời hết hiệu lực."""),
    155: (73, 73, """Điều 155. Hiệu lực về không gian
1. Văn bản quy phạm pháp luật của các cơ quan nhà nước ở trung ương có hiệu lực trong phạm vi cả nước và được áp dụng đối với mọi cơ quan, tổ chức, cá nhân, trừ trường hợp văn bản quy phạm pháp luật của cơ quan nhà nước cấp trên có thẩm quyền hoặc điều ước quốc tế mà Cộng hòa xã hội chủ nghĩa Việt Nam là thành viên có quy định khác.
2. Văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân ở đơn vị hành chính nào thì có hiệu lực trong phạm vi đơn vị hành chính đó và phải được quy định cụ thể ngay trong văn bản đó.
Trường hợp có sự thay đổi về địa giới hành chính thì hiệu lực về không gian và đối tượng áp dụng của văn bản quy phạm pháp luật của chính quyền địa phương được xác định như sau:
a) Trường hợp một đơn vị hành chính được chia thành nhiều đơn vị hành chính mới cùng cấp thì văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân của đơn vị hành chính được chia vẫn có hiệu lực đối với đơn vị hành chính mới cho đến khi Hội đồng nhân dân, Ủy ban nhân dân của đơn vị hành chính mới ban hành văn bản quy phạm pháp luật thay thế;
b) Trường hợp nhiều đơn vị hành chính được nhập thành một đơn vị hành chính mới cùng cấp thì văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân của đơn vị hành chính được nhập vẫn có hiệu lực đối với đơn vị hành chính đó cho đến khi Hội đồng nhân dân, Ủy ban nhân dân của đơn vị hành chính mới ban hành văn bản quy phạm pháp luật thay thế;
c) Trường hợp một phần địa phận và dân cư của đơn vị hành chính được điều chỉnh về một đơn vị hành chính khác thì văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân của đơn vị hành chính được mở rộng có hiệu lực đối với phần địa phận và bộ phận dân cư được điều chỉnh."""),
    156: (73, 74, """Điều 156. Áp dụng văn bản quy phạm pháp luật
1. Văn bản quy phạm pháp luật được áp dụng từ thời điểm bắt đầu có hiệu lực.
Văn bản quy phạm pháp luật được áp dụng đối với hành vi xảy ra tại thời điểm mà văn bản đó đang có hiệu lực. Trong trường hợp quy định của văn bản quy phạm pháp luật có hiệu lực trở về trước thì áp dụng theo quy định đó.
2. Trong trường hợp các văn bản quy phạm pháp luật có quy định khác nhau về cùng một vấn đề thì áp dụng văn bản có hiệu lực pháp lý cao hơn.
3. Trong trường hợp các văn bản quy phạm pháp luật do cùng một cơ quan ban hành có quy định khác nhau về cùng một vấn đề thì áp dụng quy định của văn bản quy phạm pháp luật ban hành sau.
4. Trong trường hợp văn bản quy phạm pháp luật mới không quy định trách nhiệm pháp lý hoặc quy định trách nhiệm pháp lý nhẹ hơn đối với hành vi xảy ra trước ngày văn bản có hiệu lực thì áp dụng văn bản mới.
5. Việc áp dụng văn bản quy phạm pháp luật trong nước không được cản trở việc thực hiện điều ước quốc tế mà Cộng hòa xã hội chủ nghĩa Việt Nam là thành viên. Trong trường hợp văn bản quy phạm pháp luật trong nước và điều ước quốc tế mà Cộng hòa xã hội chủ nghĩa Việt Nam là thành viên có quy định khác nhau về cùng một vấn đề thì áp dụng quy định của điều ước quốc tế đó, trừ Hiến pháp."""),
}

REVISED_151 = """1. Thời điểm có hiệu lực của toàn bộ hoặc một phần văn bản quy phạm pháp luật được quy định tại văn bản đó nhưng không sớm hơn 45 ngày kể từ ngày thông qua hoặc ký ban hành đối với văn bản quy phạm pháp luật của cơ quan nhà nước ở trung ương; không sớm hơn 10 ngày kể từ ngày thông qua hoặc ký ban hành đối với văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân cấp tỉnh; không sớm hơn 07 ngày kể từ ngày thông qua hoặc ký ban hành đối với văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân cấp huyện và cấp xã.
2. Văn bản quy phạm pháp luật được ban hành theo trình tự, thủ tục rút gọn thì có thể có hiệu lực kể từ ngày thông qua hoặc ký ban hành, đồng thời phải được đăng ngay trên cổng thông tin điện tử của cơ quan ban hành và phải được đưa tin trên phương tiện thông tin đại chúng; đăng Công báo nước Cộng hòa xã hội chủ nghĩa Việt Nam chậm nhất là 03 ngày kể từ ngày công bố hoặc ký ban hành đối với văn bản quy phạm pháp luật của cơ quan nhà nước ở trung ương; đăng Công báo tỉnh, thành phố trực thuộc trung ương chậm nhất là 03 ngày kể từ ngày thông qua hoặc ký ban hành đối với văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân cấp tỉnh."""

REVISED_153 = """1. Văn bản quy phạm pháp luật ngưng hiệu lực toàn bộ hoặc một phần cho đến khi có quyết định xử lý của cơ quan nhà nước có thẩm quyền trong các trường hợp sau đây:
a) Bị đình chỉ việc thi hành theo quy định tại khoản 3 Điều 164, khoản 2 Điều 165, khoản 2 và khoản 3 Điều 166, khoản 2 và khoản 3 Điều 167, khoản 1 Điều 170 của Luật này. Trường hợp cơ quan nhà nước có thẩm quyền ra quyết định bãi bỏ thì văn bản hết hiệu lực; nếu không ra quyết định bãi bỏ thì văn bản tiếp tục có hiệu lực;
b) Cơ quan có thẩm quyền ban hành văn bản quy phạm pháp luật quyết định ngưng hiệu lực toàn bộ hoặc một phần của văn bản đó để kịp thời bảo vệ lợi ích của Nhà nước, quyền, lợi ích hợp pháp của tổ chức, cá nhân."""

REVISED_COURT = """1. Tổ chức của Tòa án nhân dân bao gồm:
a) Tòa án nhân dân tối cao;
b) Tòa án nhân dân tỉnh, thành phố (sau đây gọi là Tòa án nhân dân cấp tỉnh);
c) Tòa án nhân dân khu vực;
d) Tòa án chuyên biệt tại Trung tâm tài chính quốc tế (sau đây gọi là Tòa án chuyên biệt);
đ) Tòa án quân sự trung ương, Tòa án quân sự quân khu và tương đương, Tòa án quân sự khu vực (sau đây gọi chung là Tòa án quân sự).
2. Thẩm quyền thành lập, giải thể Tòa án nhân dân cấp tỉnh, Tòa án nhân dân khu vực; phạm vi thẩm quyền theo lãnh thổ của một số Tòa án nhân dân cấp tỉnh, của Tòa án nhân dân khu vực và Tòa án quân sự được quy định như sau:
a) Ủy ban Thường vụ Quốc hội quyết định thành lập, giải thể Tòa án nhân dân cấp tỉnh, Tòa án nhân dân khu vực; quy định về phạm vi thẩm quyền theo lãnh thổ của Tòa án nhân dân khu vực theo đề nghị của Chánh án Tòa án nhân dân tối cao;
b) Ủy ban Thường vụ Quốc hội quy định về phạm vi thẩm quyền theo lãnh thổ của một số Tòa án nhân dân cấp tỉnh đối với yêu cầu hủy phán quyết trọng tài, đăng ký phán quyết trọng tài vụ việc theo đề nghị của Chánh án Tòa án nhân dân tối cao;
c) Ủy ban Thường vụ Quốc hội quy định về phạm vi thẩm quyền theo lãnh thổ của một số Tòa án nhân dân khu vực giải quyết vụ việc phá sản; vụ việc dân sự, kinh doanh, thương mại, vụ án hành chính về sở hữu trí tuệ, chuyển giao công nghệ theo đề nghị của Chánh án Tòa án nhân dân tối cao;
d) Ủy ban Thường vụ Quốc hội quyết định thành lập, giải thể và quy định về phạm vi thẩm quyền theo lãnh thổ của Tòa án quân sự quân khu và tương đương, Tòa án quân sự khu vực theo đề nghị của Chánh án Tòa án nhân dân tối cao sau khi thống nhất với Bộ trưởng Bộ Quốc phòng."""

REVISED_91_2 = """2. Người dưới 18 tuổi phạm tội thuộc một trong các trường hợp sau đây và có nhiều tình tiết giảm nhẹ, tự nguyện khắc phục phần lớn hậu quả, nếu không thuộc trường hợp quy định tại Điều 29 của Bộ luật này, thì có thể được miễn trách nhiệm hình sự và áp dụng một trong các biện pháp quy định tại Mục 2 Chương này:
a) Người từ đủ 16 tuổi đến dưới 18 tuổi phạm tội ít nghiêm trọng, phạm tội nghiêm trọng, trừ tội phạm quy định tại các điều 134, 141, 171, 248, 249, 250, 251 và 252 của Bộ luật này;
b) Người từ đủ 14 tuổi đến dưới 16 tuổi phạm tội rất nghiêm trọng quy định tại khoản 2 Điều 12 của Bộ luật này, trừ tội phạm quy định tại các điều 123, 134, 141, 142, 144, 150, 151, 168, 171, 248, 249, 250, 251 và 252 của Bộ luật này;
c) Người dưới 18 tuổi là người đồng phạm có vai trò không đáng kể trong vụ án."""

SCOPE = {"VBQPPL2015": set(OLD_LEGISLATION), "VBQPPL2025": {4},
         "TCTAND2024": {4}, "BLHS2015": {91, 101}, "BLTTHS2015": {417}}


def _row(law, number, title, body, start, end, source, instrument, locator, note):
    publication = SOURCES[source]
    return {
        "law": law, "article": number, "title": title, "content": body,
        "start": start, "end": end, "instrument": instrument, "url": publication.url,
        "method": "PINNED_OFFICIAL_PUBLICATION", "evidence_journal": RECEIPT,
        "locator": {"publication_sha256": publication.sha256, **locator},
        "text_sha256": _content_hash(body), "applicability_note": note,
    }


def _source_manifest():
    return {name: {"url": p.url, "sha256": p.sha256} for name, p in SOURCES.items()}


def _article(paragraphs, number, government=False):
    heading = re.compile(rf"^Điều {number}\.\s")
    starts = [i for i, p in enumerate(paragraphs) if heading.match(p.text)
              and ("h4" if government else "prov-article") in p.classes]
    if len(starts) != 1:
        raise ValueError(f"Expected one heading for article {number}")
    index = starts[0]
    header = paragraphs[index]
    lines = []
    for p in paragraphs[index + 1:]:
        if p.classes & (SUBDIVISIONS | {"prov-article", "h3", "h4"}):
            break
        if p.text:
            lines.append(p.text)
    if not lines:
        raise ValueError(f"Empty article {number}")
    return header.text, "\n".join(lines), {"heading_ordinal": index + 1, "heading_id": header.id}


def _moj(raw, reference, number):
    doc = json.loads(raw)["data"]
    if doc["docNum"] != reference or doc["effFrom"] != "2018-01-01T00:00:00":
        raise ValueError("MOJ document number or effective date differs")
    parser = ParagraphParser()
    parser.feed(doc["documentContent"]["content"])
    parser.close()
    return _article(parser.paragraphs, number)


def _pdf_text(path, first, last, executable):
    return subprocess.run(
        [executable, "-f", str(first), "-l", str(last), "-layout", "-enc", "UTF-8", str(path), "-"],
        check=True, capture_output=True, text=True, encoding="utf8", timeout=45,
    ).stdout


def _court_original(path, executable):
    text = _pdf_text(path, 2, 3, executable)
    text = re.sub(r"(?m)^.*CÔNG BÁO/Số 977 \+ 978/Ngày 24-8-2024.*$", "", text)
    match = re.search(r"(?ms)^\s*(Điều 4\.[^\n]*)\n(.*?)^\s*Điều 5\.", text)
    if not match:
        raise ValueError("Court Gazette article boundary missing")
    body = " ".join(match[2].split())
    body = re.sub(r" (?=(?:[12]\.|[a-eđ]\)) )", "\n", body)
    if "Tòa án nhân dân cấp cao" not in body or "Tòa án nhân dân sơ thẩm chuyên biệt" not in body:
        raise ValueError("Court Gazette article lacks required text")
    return match[1].strip(), body


def _old_legislation():
    rows = []
    changes = {
        4: (1, 1, "khoản 1 Điều 1"),
        151: (26, 26, "khoản 48 Điều 1"),
        153: (27, 27, "khoản 49 Điều 1"),
    }
    for n, (first, last, article) in OLD_LEGISLATION.items():
        title, body = article.split("\n", 1)
        rows.append(_row(
            "VBQPPL2015", n, title, body, "2016-07-01", "2021-01-01" if n in changes else "2025-04-01",
            "legislation", "80/2015/QH13", {"pdf_pages": list(range(first, last + 1)),
            "effectivity": "Điều 172; khoản 3 Điều 71 Luật 64/2025/QH15"}, LEGISLATION_NOTE,
        ))
        if n not in changes:
            continue
        p1, p2, operation = changes[n]
        if n == 4:
            original = body.splitlines()
            original[2] = original[2][:-1] + "; nghị quyết liên tịch giữa Ủy ban thường vụ Quốc hội, Chính phủ, Đoàn Chủ tịch Ủy ban trung ương Mặt trận Tổ quốc Việt Nam."
            original[7:8] = [
                "8. Thông tư của Chánh án Tòa án nhân dân tối cao; thông tư của Viện trưởng Viện kiểm sát nhân dân tối cao; thông tư của Bộ trưởng, Thủ trưởng cơ quan ngang bộ; quyết định của Tổng Kiểm toán nhà nước.",
                "8a. Thông tư liên tịch giữa Chánh án Tòa án nhân dân tối cao, Viện trưởng Viện kiểm sát nhân dân tối cao, Tổng Kiểm toán nhà nước, Bộ trưởng, Thủ trưởng cơ quan ngang bộ. Không ban hành thông tư liên tịch giữa Bộ trưởng, Thủ trưởng cơ quan ngang bộ.",
            ]
            revision = "\n".join(original)
        elif n == 151:
            revision = REVISED_151
        else:
            revision = REVISED_153 + "\n2. " + body.split("\n2. ", 1)[1]
        rows.append(_row(
            "VBQPPL2015", n, title, revision, "2021-01-01", "2025-04-01", "amend_2020",
            "80/2015/QH13 + 63/2020/QH14",
            {"pdf_pages": list(range(p1, p2 + 1)), "amendment": operation, "effectivity": "Điều 2",
             "base_pdf_pages": list(range(first, last + 1)), "base_sha256": SOURCES["legislation"].sha256},
            LEGISLATION_NOTE,
        ))
    return rows


def build_receipt(source_dir: Path, executable: str = "pdftotext") -> bytes:
    raw = {key: (source_dir / item.filename).read_bytes() for key, item in SOURCES.items()}
    for key, data in raw.items():
        if _sha(data) != SOURCES[key].sha256:
            raise ValueError(f"Unexpected bytes for {key}")
    parser = GovernmentParser()
    parser.feed(government_body(decode_html(raw["legislation_2025"])))
    parser.close()
    parser.finish()
    title, body, loc = _article(parser.paragraphs, 4, government=True)
    _, application, _ = _article(parser.paragraphs, 71, government=True)
    if not all(phrase in application for phrase in ("01 tháng 4 năm 2025", "80/2015/QH13")):
        raise ValueError("Missing legislation effective and replacement dates")
    rows = _old_legislation()
    rows.append(_row("VBQPPL2025", 4, title, body, "2025-04-01", "2025-07-01",
                     "legislation_2025", "64/2025/QH15", loc, LEGISLATION_NOTE))
    official = body.splitlines()
    if len(official) != 14 or not official[11].startswith("12. Văn bản"):
        raise ValueError("Government article does not match the reviewed original")
    revised = "\n".join([
        *official[:9], "10. Nghị quyết của Hội đồng nhân dân tỉnh, thành phố (sau đây gọi chung là cấp tỉnh).",
        official[10], "12. Quyết định của Chủ tịch Ủy ban nhân dân cấp tỉnh.",
        "13." + official[11][3:],
        "14. Nghị quyết của Hội đồng nhân dân xã, phường, đặc khu trực thuộc cấp tỉnh (sau đây gọi chung là cấp xã).",
        "15. Quyết định của Ủy ban nhân dân cấp xã.",
    ])
    rows.append(_row(
        "VBQPPL2025", 4, title, revised, "2025-07-01", None, "amend_2025",
        "64/2025/QH15 + 87/2025/QH15", {"pdf_pages": [1, 2], "amendment": "khoản 1 Điều 1",
        "effective_date_pdf_page": 11, "effectivity": "Điều 2"}, "Xem quy định chuyển tiếp riêng tại Điều 3 Luật 87/2025/QH15."
    ))
    court_source = source_dir / SOURCES["court"].filename
    court_dates = _pdf_text(court_source, 69, 72, executable)
    if "ngày 01 tháng 01 năm 2025" not in court_dates or "Điều 151. Hiệu lực thi hành" not in court_dates:
        raise ValueError("Court Gazette effective-date proof missing")
    title, body = _court_original(court_source, executable)
    rows.extend([
        _row("TCTAND2024", 4, title, body, "2025-01-01", "2025-07-01", "court", "34/2024/QH15",
             {"pdf_pages": [2, 3], "effectivity": "Điều 151"}, COURT_NOTE),
        _row("TCTAND2024", 4, title, REVISED_COURT, "2025-07-01", None, "court_amended", "34/2024/QH15 + 81/2025/QH15",
             {"pdf_pages": [1, 2], "amendment": "khoản 1 Điều 1", "effectivity": "Điều 3", "effective_date_pdf_page": 25}, COURT_NOTE),
    ])
    juvenile = _pdf_text(source_dir / SOURCES["juvenile"].filename, 7, 12, executable)
    if not all(s in juvenile for s in ("Bãi bỏ chương XII", "Bãi bỏ chương XXVIII", "ngày 01 tháng 01 năm 2026")):
        raise ValueError("Historical juvenile repeal basis missing")
    for law, number, reference, key, chapter in (
        ("BLHS2015", 91, "100/2015/QH13", "criminal", "XII"),
        ("BLHS2015", 101, "100/2015/QH13", "criminal", "XII"),
        ("BLTTHS2015", 417, "101/2015/QH13", "procedure", "XXVIII"),
    ):
        title, body, loc = _moj(raw[key], reference, number)
        loc.update(repeal=f"Điều 177 Luật 59/2024/QH15, bãi bỏ chương {chapter}",
                   repeal_effectivity="Điều 178 Luật 59/2024/QH15",
                   repeal_sha256=SOURCES["juvenile"].sha256,
                   initial_effectivity="Điều 1 Nghị quyết 41/2017/QH14")
        if number == 91:
            body, count = re.subn(r"(?ms)^2\..*?(?=^3\.)", REVISED_91_2 + "\n", body)
            if count != 1:
                raise ValueError("Original criminal article has no unique second clause")
            loc = {**loc, "amendment": "khoản 14 Điều 1 Luật 12/2017/QH14",
                   "amendment_pdf_pages": [5, 6], "base_sha256": SOURCES[key].sha256}
            reference += " + 12/2017/QH14"
            key = "criminal_amended"
        rows.append(_row(law, number, title, body, "2018-01-01", "2026-01-01", key, reference, loc, HISTORICAL))
    payload = {"schema": 1, "checked_through": CHECKED_THROUGH, "sources": _source_manifest(), "editions": rows}
    receipt = (json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf8")
    if _sha(receipt) != RECEIPT_SHA256:
        raise ValueError("Publication receipt differs from reviewed bytes")
    return receipt


def load_editions(path: Path) -> dict[tuple[str, str], list[dict]]:
    receipt = path.read_bytes()
    if _sha(receipt) != RECEIPT_SHA256:
        raise ValueError("Publication receipt SHA256 differs from reviewed bytes")
    data = json.loads(receipt)
    if data["schema"] != 1 or data["checked_through"] != CHECKED_THROUGH or data["sources"] != _source_manifest():
        raise ValueError("Unexpected publication manifest")
    editions: dict[tuple[str, str], list[dict]] = {}
    for row in data["editions"]:
        key = row["law"], str(row["article"])
        start = date.fromisoformat(row["start"])
        end = date.fromisoformat(row["end"]) if row["end"] else date.max
        if row["article"] not in SCOPE.get(row["law"], ()) or not start < end:
            raise ValueError(f"Unexpected article or interval for {key}")
        if row["text_sha256"] != _content_hash(row["content"]) or not any(
            item.url == row["url"] and item.sha256 == row["locator"]["publication_sha256"]
            for item in SOURCES.values()
        ):
            raise ValueError(f"Unverified text or source for {key}")
        editions.setdefault(key, []).append(row)
    if editions.keys() != {(code, str(n)) for code, articles in SCOPE.items() for n in articles}:
        raise ValueError("Missing requested provisions")
    for rows in editions.values():
        if any(left["end"] != right["start"] for left, right in zip(rows, rows[1:])):
            raise ValueError("Noncontiguous edition chain")
    return editions


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--pdftotext", default="pdftotext")
    args = parser.parse_args()
    receipt = build_receipt(args.inputs, args.pdftotext)
    with args.output.open("xb") as file:
        file.write(receipt)
    print(_sha(receipt))


if __name__ == "__main__":
    main()
