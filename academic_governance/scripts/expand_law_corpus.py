"""
VietLawAssist Unified — Legal Corpus Expansion Script
=====================================================
Bổ sung 62 điều luật trọng điểm vào law_corpus.db (đạt 205 điều luật),
cập nhật bảng ảo law_corpus_fts, và đồng bộ bản sao sang engine/app/data/law_corpus.db.
"""

import sqlite3
import shutil
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
PRIMARY_DB_PATH = PROJECT_ROOT / "engine" / "data" / "db" / "law_corpus.db"
REPLICA_DB_PATH = PROJECT_ROOT / "engine" / "app" / "data" / "law_corpus.db"

ARTICLES_TO_ADD = [
    # --- HIẾN PHÁP 2013 ---
    {
        "article_id": "HP2013_D3",
        "law_code": "HP2013",
        "law_name": "Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam năm 2013",
        "chapter": "Chương I: Chế độ chính trị",
        "section": "",
        "article_number": 3,
        "title": "Điều 3. Bản chất Nhà nước Cộng hòa xã hội chủ nghĩa Việt Nam",
        "content": (
            "Nhà nước bảo đảm và phát huy quyền làm chủ của Nhân dân; công nhận, tôn trọng, bảo vệ "
            "và bảo đảm quyền con người, quyền công dân; thực hiện mục tiêu dân giàu, nước mạnh, dân chủ, "
            "công bằng, văn minh, mọi người có cuộc sống ấm no, tự do, hạnh phúc, có điều kiện phát triển toàn diện."
        ),
        "effective_date": "01/01/2014"
    },
    {
        "article_id": "HP2013_D5",
        "law_code": "HP2013",
        "law_name": "Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam năm 2013",
        "chapter": "Chương I: Chế độ chính trị",
        "section": "",
        "article_number": 5,
        "title": "Điều 5. Bình đẳng dân tộc và chính sách dân tộc",
        "content": (
            "1. Nước Cộng hòa xã hội chủ nghĩa Việt Nam là quốc gia thống nhất của các dân tộc cùng sinh sống trên đất nước Việt Nam.\n"
            "2. Các dân tộc bình đẳng, đoàn kết, tôn trọng và giúp nhau cùng phát triển; nghiêm cấm mọi hành vi kỳ thị, chia rẽ dân tộc.\n"
            "3. Ngôn ngữ quốc gia là tiếng Việt. Các dân tộc có quyền dùng tiếng nói, chữ viết, giữ gìn bản sắc dân tộc, phát huy phong tục, tập quán, truyền thống và văn hóa tốt đẹp của mình.\n"
            "4. Nhà nước thực hiện chính sách phát triển toàn diện và tạo điều kiện để các dân tộc thiểu số phát huy nội lực, cùng phát triển với đất nước."
        ),
        "effective_date": "01/01/2014"
    },
    {
        "article_id": "HP2013_D12",
        "law_code": "HP2013",
        "law_name": "Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam năm 2013",
        "chapter": "Chương I: Chế độ chính trị",
        "section": "",
        "article_number": 12,
        "title": "Điều 12. Đường lối đối ngoại của Nhà nước",
        "content": (
            "Nước Cộng hòa xã hội chủ nghĩa Việt Nam thực hiện nhất quán đường lối đối ngoại độc lập, tự chủ, hòa bình, hữu nghị, "
            "hợp tác và phát triển; đa phương hóa, đa dạng hóa quan hệ, chủ động và tích cực hội nhập, hợp tác quốc tế trên cơ sở "
            "tôn trọng độc lập, chủ quyền và toàn vẹn lãnh thổ, không can thiệp vào công việc nội bộ của nhau, bình đẳng, cùng có lợi; "
            "tuân thủ Hiến chương Liên hợp quốc và điều ước quốc tế mà Cộng hòa xã hội chủ nghĩa Việt Nam là thành viên; "
            "là bạn, là đối tác tin cậy và thành viên có trách nhiệm trong cộng đồng quốc tế, vì lợi ích quốc gia, dân tộc, "
            "góp phần vào sự nghiệp hòa bình, độc lập dân tộc, dân chủ và tiến bộ xã hội trên thế giới."
        ),
        "effective_date": "01/01/2014"
    },
    {
        "article_id": "HP2013_D14",
        "law_code": "HP2013",
        "law_name": "Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam năm 2013",
        "chapter": "Chương II: Quyền con người, quyền và nghĩa vụ cơ bản của công dân",
        "section": "",
        "article_number": 14,
        "title": "Điều 14. Tôn trọng, bảo vệ quyền con người, quyền công dân",
        "content": (
            "1. Ở nước Cộng hòa xã hội chủ nghĩa Việt Nam, các quyền con người, quyền công dân về chính trị, dân sự, kinh tế, văn hóa, "
            "xã hội được công nhận, tôn trọng, bảo vệ, bảo đảm theo Hiến pháp và pháp luật.\n"
            "2. Quyền con người, quyền công dân chỉ có thể bị hạn chế theo quy định của luật trong trường hợp cần thiết vì lý do "
            "quốc phòng, an ninh quốc gia, trật tự, an toàn xã hội, đạo đức xã hội, sức khỏe của cộng đồng."
        ),
        "effective_date": "01/01/2014"
    },
    {
        "article_id": "HP2013_D15",
        "law_code": "HP2013",
        "law_name": "Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam năm 2013",
        "chapter": "Chương II: Quyền con người, quyền và nghĩa vụ cơ bản của công dân",
        "section": "",
        "article_number": 15,
        "title": "Điều 15. Quyền và nghĩa vụ công dân",
        "content": (
            "1. Quyền công dân không tách rời nghĩa vụ công dân.\n"
            "2. Mọi người có nghĩa vụ tôn trọng quyền của người khác.\n"
            "3. Công dân có trách nhiệm thực hiện nghĩa vụ đối với Nhà nước và xã hội.\n"
            "4. Việc thực hiện quyền con người, quyền công dân không được xâm phạm lợi ích quốc gia, dân tộc, quyền và lợi ích hợp pháp của người khác."
        ),
        "effective_date": "01/01/2014"
    },
    {
        "article_id": "HP2013_D24",
        "law_code": "HP2013",
        "law_name": "Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam năm 2013",
        "chapter": "Chương II: Quyền con người, quyền và nghĩa vụ cơ bản của công dân",
        "section": "",
        "article_number": 24,
        "title": "Điều 24. Quyền tự do tín ngưỡng, tôn giáo",
        "content": (
            "1. Mọi người có quyền tự do tín ngưỡng, tôn giáo, theo hoặc không theo một tôn giáo nào. Các tôn giáo bình đẳng trước pháp luật.\n"
            "2. Nhà nước tôn trọng và bảo hộ quyền tự do tín ngưỡng, tôn giáo.\n"
            "3. Không ai được xâm phạm tự do tín ngưỡng, tôn giáo hoặc lợi dụng tín ngưỡng, tôn giáo để vi phạm pháp luật."
        ),
        "effective_date": "01/01/2014"
    },
    {
        "article_id": "HP2013_D25",
        "law_code": "HP2013",
        "law_name": "Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam năm 2013",
        "chapter": "Chương II: Quyền con người, quyền và nghĩa vụ cơ bản của công dân",
        "section": "",
        "article_number": 25,
        "title": "Điều 25. Quyền tự do ngôn luận, tự do báo chí, tiếp cận thông tin",
        "content": (
            "Công dân có quyền tự do ngôn luận, tự do báo chí, tiếp cận thông tin, hội họp, lập hội, biểu tình. "
            "Việc thực hiện các quyền này do pháp luật quy định."
        ),
        "effective_date": "01/01/2014"
    },
    {
        "article_id": "HP2013_D32",
        "law_code": "HP2013",
        "law_name": "Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam năm 2013",
        "chapter": "Chương II: Quyền con người, quyền và nghĩa vụ cơ bản của công dân",
        "section": "",
        "article_number": 32,
        "title": "Điều 32. Quyền sở hữu tư nhân và quyền thừa kế",
        "content": (
            "1. Mọi người có quyền sở hữu về thu nhập hợp pháp, của cải để dành, nhà ở, tư liệu sinh hoạt, tư liệu sản xuất, "
            "phần vốn góp trong doanh nghiệp hoặc trong các tổ chức kinh tế khác.\n"
            "2. Quyền sở hữu tư nhân và quyền thừa kế được pháp luật bảo hộ.\n"
            "3. Trường hợp thật cần thiết vì lý do quốc phòng, an ninh hoặc vì lợi ích quốc gia, tình trạng khẩn cấp, "
            "phòng, chống thiên tai, Nhà nước trưng mua hoặc trưng dụng có bồi thường tài sản của tổ chức, cá nhân theo giá thị trường."
        ),
        "effective_date": "01/01/2014"
    },
    {
        "article_id": "HP2013_D119",
        "law_code": "HP2013",
        "law_name": "Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam năm 2013",
        "chapter": "Chương XI: Hiệu lực của Hiến pháp và việc sửa đổi Hiến pháp",
        "section": "",
        "article_number": 119,
        "title": "Điều 119. Hiệu lực tối cao của Hiến pháp",
        "content": (
            "1. Hiến pháp là luật cơ bản của nước Cộng hòa xã hội chủ nghĩa Việt Nam, có hiệu lực pháp lý cao nhất. "
            "Mọi văn bản quy phạm pháp luật khác phải phù hợp với Hiến pháp. Mọi hành vi vi phạm Hiến pháp đều bị xử lý.\n"
            "2. Quốc hội, các cơ quan của Quốc hội, Chủ tịch nước, Chính phủ, Tòa án nhân dân, Viện kiểm sát nhân dân, "
            "các cơ quan khác của Nhà nước và toàn thể Nhân dân có trách nhiệm bảo vệ Hiến pháp. Cơ chế bảo vệ Hiến pháp do luật định."
        ),
        "effective_date": "01/01/2014"
    },

    # --- LUẬT BAN HÀNH VĂN BẢN QUY PHẠM PHÁP LUẬT 2015 (SỬA ĐỔI 2020) ---
    {
        "article_id": "VBQPPL2015_D2",
        "law_code": "VBQPPL2015",
        "law_name": "Luật Ban hành văn bản quy phạm pháp luật 2015",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 2,
        "title": "Điều 2. Văn bản quy phạm pháp luật",
        "content": (
            "Văn bản quy phạm pháp luật là văn bản có chứa quy phạm pháp luật, được ban hành theo đúng thẩm quyền, "
            "hình thức, trình tự, thủ tục quy định trong Luật này. Văn bản có chứa quy phạm pháp luật nhưng được ban hành "
            "không đúng thẩm quyền, hình thức, trình tự, thủ tục quy định trong Luật này thì không phải là văn bản quy phạm pháp luật."
        ),
        "effective_date": "01/07/2016"
    },
    {
        "article_id": "VBQPPL2015_D3",
        "law_code": "VBQPPL2015",
        "law_name": "Luật Ban hành văn bản quy phạm pháp luật 2015",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 3,
        "title": "Điều 3. Giải thích từ ngữ",
        "content": (
            "Trong Luật này, các từ ngữ dưới đây được hiểu như sau:\n"
            "1. Quy phạm pháp luật là quy tắc xử sự chung, có hiệu lực bắt buộc chung, được áp dụng lặp đi lặp lại nhiều lần "
            "đối với cơ quan, tổ chức, cá nhân trong phạm vi cả nước hoặc đơn vị hành chính nhất định, do cơ quan nhà nước, "
            "người có thẩm quyền quy định trong Luật này ban hành và được Nhà nước bảo đảm thực hiện.\n"
            "2. Đối tượng chịu sự tác động trực tiếp của văn bản quy phạm pháp luật là cơ quan, tổ chức, cá nhân có quyền, "
            "nghĩa vụ, trách nhiệm chịu ảnh hưởng trực tiếp từ việc áp dụng văn bản đó sau khi được ban hành."
        ),
        "effective_date": "01/07/2016"
    },
    {
        "article_id": "VBQPPL2015_D4",
        "law_code": "VBQPPL2015",
        "law_name": "Luật Ban hành văn bản quy phạm pháp luật 2015",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 4,
        "title": "Điều 4. Hệ thống văn bản quy phạm pháp luật",
        "content": (
            "1. Hiến pháp.\n"
            "2. Bộ luật, luật, nghị quyết của Quốc hội.\n"
            "3. Pháp lệnh, nghị quyết của Ủy ban thường vụ Quốc hội; nghị quyết liên tịch giữa Ủy ban thường vụ Quốc hội với Đoàn Chủ tịch Ủy ban Trung ương Mặt trận Tổ quốc Việt Nam; nghị quyết liên tịch giữa Ủy ban thường vụ Quốc hội, Chính phủ, Đoàn Chủ tịch Ủy ban Trung ương Mặt trận Tổ quốc Việt Nam.\n"
            "4. Lệnh, quyết định của Chủ tịch nước.\n"
            "5. Nghị định của Chính phủ; nghị quyết liên tịch giữa Chính phủ với Đoàn Chủ tịch Ủy ban Trung ương Mặt trận Tổ quốc Việt Nam.\n"
            "6. Quyết định của Thủ tướng Chính phủ.\n"
            "7. Nghị quyết của Hội đồng Thẩm phán Tòa án nhân dân tối cao.\n"
            "8. Thông tư của Chánh án Tòa án nhân dân tối cao; thông tư của Viện trưởng Viện kiểm sát nhân dân tối cao; thông tư của Bộ trưởng, Thủ trưởng cơ quan ngang bộ; quyết định của Tổng Kiểm toán nhà nước.\n"
            "8a. Thông tư liên tịch giữa Chánh án Tòa án nhân dân tối cao, Viện trưởng Viện kiểm sát nhân dân tối cao, Tổng Kiểm toán nhà nước, Bộ trưởng, Thủ trưởng cơ quan ngang bộ. Không ban hành thông tư liên tịch giữa các Bộ trưởng, Thủ trưởng cơ quan ngang bộ.\n"
            "9. Nghị quyết của Hội đồng nhân dân tỉnh, thành phố trực thuộc trung ương.\n"
            "10. Quyết định của Ủy ban nhân dân cấp tỉnh.\n"
            "11. Văn bản quy phạm pháp luật của chính quyền địa phương ở đơn vị hành chính - kinh tế đặc biệt.\n"
            "12. Nghị quyết của Hội đồng nhân dân huyện, quận, thị xã, thành phố thuộc tỉnh, thành phố thuộc thành phố trực thuộc trung ương.\n"
            "13. Quyết định của Ủy ban nhân dân cấp huyện.\n"
            "14. Nghị quyết của Hội đồng nhân dân xã, phường, thị trấn.\n"
            "15. Quyết định của Ủy ban nhân dân cấp xã."
        ),
        "effective_date": "01/07/2016"
    },
    {
        "article_id": "VBQPPL2015_D151",
        "law_code": "VBQPPL2015",
        "law_name": "Luật Ban hành văn bản quy phạm pháp luật 2015",
        "chapter": "Chương XIII: Hiệu lực của văn bản quy phạm pháp luật",
        "section": "",
        "article_number": 151,
        "title": "Điều 151. Thời điểm có hiệu lực của văn bản quy phạm pháp luật",
        "content": (
            "1. Thời điểm có hiệu lực của toàn bộ hoặc một phần văn bản quy phạm pháp luật được quy định tại văn bản đó nhưng "
            "không sớm hơn 45 ngày kể từ ngày thông qua hoặc ký ban hành đối với văn bản quy phạm pháp luật của cơ quan nhà nước ở trung ương; "
            "không sớm hơn 10 ngày kể từ ngày thông qua hoặc ký ban hành đối với văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân cấp tỉnh; "
            "không sớm hơn 07 ngày kể từ ngày thông qua hoặc ký ban hành đối với văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân cấp huyện và cấp xã.\n"
            "2. Văn bản quy phạm pháp luật được ban hành theo trình tự, thủ tục rút gọn thì có thể có hiệu lực kể từ ngày thông qua hoặc ký ban hành, "
            "đồng thời phải được đăng ngay trên Cổng thông tin điện tử của cơ quan ban hành và phải được đưa tin trên phương tiện thông tin đại chúng."
        ),
        "effective_date": "01/07/2016"
    },
    {
        "article_id": "VBQPPL2015_D154",
        "law_code": "VBQPPL2015",
        "law_name": "Luật Ban hành văn bản quy phạm pháp luật 2015",
        "chapter": "Chương XIII: Hiệu lực của văn bản quy phạm pháp luật",
        "section": "",
        "article_number": 154,
        "title": "Điều 154. Trường hợp văn bản quy phạm pháp luật hết hiệu lực",
        "content": (
            "Văn bản quy phạm pháp luật hết hiệu lực toàn bộ hoặc một phần trong các trường hợp sau đây:\n"
            "1. Hết thời hạn có hiệu lực đã được quy định trong văn bản;\n"
            "2. Được sửa đổi, bổ sung hoặc thay thế bằng văn bản quy phạm pháp luật mới của chính cơ quan nhà nước đã ban hành văn bản đó;\n"
            "3. Bị bãi bỏ bằng một văn bản của cơ quan nhà nước có thẩm quyền;\n"
            "4. Văn bản quy phạm pháp luật hết hiệu lực thì văn bản quy phạm pháp luật quy định chi tiết thi hành văn bản đó cũng đồng thời hết hiệu lực."
        ),
        "effective_date": "01/07/2016"
    },
    {
        "article_id": "VBQPPL2015_D156",
        "law_code": "VBQPPL2015",
        "law_name": "Luật Ban hành văn bản quy phạm pháp luật 2015",
        "chapter": "Chương XIII: Hiệu lực của văn bản quy phạm pháp luật",
        "section": "",
        "article_number": 156,
        "title": "Điều 156. Áp dụng văn bản quy phạm pháp luật",
        "content": (
            "1. Văn bản quy phạm pháp luật được áp dụng từ thời điểm có hiệu lực. Văn bản quy phạm pháp luật được áp dụng đối với hành vi được thực hiện tại thời điểm mà văn bản đó đang có hiệu lực. Trong trường hợp quy định của văn bản quy phạm pháp luật có hiệu lực trở về trước thì áp dụng theo quy định đó.\n"
            "2. Trong trường hợp các văn bản quy phạm pháp luật có quy định khác nhau về cùng một vấn đề thì áp dụng văn bản có hiệu lực pháp lý cao hơn.\n"
            "3. Trong trường hợp các văn bản quy phạm pháp luật do cùng một cơ quan ban hành có quy định khác nhau về cùng một vấn đề thì áp dụng quy định của văn bản quy phạm pháp luật ban hành sau.\n"
            "4. Trong trường hợp văn bản quy phạm pháp luật mới không quy định trách nhiệm pháp lý hoặc quy định trách nhiệm pháp lý nhẹ hơn đối với hành vi xảy ra trước ngày văn bản có hiệu lực thì áp dụng văn bản mới.\n"
            "5. Việc áp dụng văn bản quy phạm pháp luật trong nước không được cản trở việc thực hiện điều ước quốc tế mà Cộng hòa xã hội chủ nghĩa Việt Nam là thành viên."
        ),
        "effective_date": "01/07/2016"
    },

    # --- LUẬT XỬ LÝ VI PHẠM HÀNH CHÍNH 2012 (SỬA ĐỔI 2020) ---
    {
        "article_id": "XLVPHC2012_D3",
        "law_code": "XLVPHC2012",
        "law_name": "Luật Xử lý vi phạm hành chính 2012 (sửa đổi, bổ sung 2020)",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 3,
        "title": "Điều 3. Nguyên tắc xử lý vi phạm hành chính",
        "content": (
            "1. Nguyên tắc xử phạt vi phạm hành chính bao gồm:\n"
            "a) Mọi vi phạm hành chính phải được phát hiện, ngăn chặn kịp thời và phải bị xử lý nghiêm minh, mọi hậu quả do vi phạm hành chính gây ra phải được khắc phục theo đúng quy định của pháp luật;\n"
            "b) Việc xử phạt vi phạm hành chính được tiến hành nhanh chóng, công khai, khách quan, đúng thẩm quyền, bảo đảm công bằng, đúng quy định của pháp luật;\n"
            "c) Việc xử phạt vi phạm hành chính phải căn cứ vào tính chất, mức độ, hậu quả vi phạm, đối tượng vi phạm và tình tiết giảm nhẹ, tình tiết tăng nặng;\n"
            "d) Chỉ xử phạt vi phạm hành chính khi có hành vi vi phạm hành chính do pháp luật quy định. Một hành vi vi phạm hành chính chỉ bị xử phạt một lần. Nhiều người cùng thực hiện một hành vi vi phạm hành chính thì mỗi người vi phạm đều bị xử phạt về hành vi đó. Một người thực hiện nhiều hành vi vi phạm hành chính hoặc vi phạm hành chính nhiều lần thì bị xử phạt về từng hành vi vi phạm;\n"
            "e) Người có thẩm quyền xử phạt có trách nhiệm chứng minh vi phạm hành chính. Cá nhân, tổ chức bị xử phạt có quyền tự mình hoặc thông qua người đại diện hợp pháp chứng minh mình không vi phạm hành chính;\n"
            "g) Đối với cùng một hành vi vi phạm hành chính thì mức phạt tiền đối với tổ chức bằng 02 lần mức phạt tiền đối với cá nhân."
        ),
        "effective_date": "01/07/2013"
    },
    {
        "article_id": "XLVPHC2012_D6",
        "law_code": "XLVPHC2012",
        "law_name": "Luật Xử lý vi phạm hành chính 2012 (sửa đổi, bổ sung 2020)",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 6,
        "title": "Điều 6. Thời hiệu xử lý vi phạm hành chính",
        "content": (
            "1. Thời hiệu xử phạt vi phạm hành chính được quy định như sau:\n"
            "a) Thời hiệu xử phạt vi phạm hành chính là 01 năm, trừ các trường hợp sau đây:\n"
            "Vi phạm hành chính về kế toán; hóa đơn; phí, lệ phí; kinh doanh bảo hiểm; quản lý giá; chứng khoán; sở hữu trí tuệ; xây dựng; thủy sản; lâm nghiệp; "
            "điều tra, quy hoạch, thăm dò, khai thác, sử dụng nguồn tài nguyên nước; hoạt động dầu khí và hoạt động khoáng sản khác; bảo vệ môi trường; "
            "năng lượng nguyên tử; quản lý, phát triển nhà và công sở; đất đai; đê điều; báo chí; xuất bản; sản xuất, xuất khẩu, nhập khẩu, kinh doanh hàng hóa; "
            "sản xuất, buôn bán hàng cấm, hàng giả; quản lý lao động ngoài nước thì thời hiệu xử phạt vi phạm hành chính là 02 năm.\n"
            "Vi phạm hành chính về thuế thì thời hiệu xử phạt vi phạm hành chính theo quy định của pháp luật về quản lý thuế;\n"
            "b) Thời điểm để tính thời hiệu xử phạt vi phạm hành chính quy định tại điểm a khoản này được quy định như sau:\n"
            "Đối với vi phạm hành chính đã kết thúc thì thời hiệu được tính từ thời điểm chấm dứt hành vi vi phạm.\n"
            "Đối với vi phạm hành chính đang được thực hiện thì thời hiệu được tính từ thời điểm phát hiện hành vi vi phạm."
        ),
        "effective_date": "01/07/2013"
    },
    {
        "article_id": "XLVPHC2012_D9",
        "law_code": "XLVPHC2012",
        "law_name": "Luật Xử lý vi phạm hành chính 2012 (sửa đổi, bổ sung 2020)",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 9,
        "title": "Điều 9. Tình tiết giảm nhẹ",
        "content": (
            "Những tình tiết sau đây là tình tiết giảm nhẹ:\n"
            "1. Người vi phạm hành chính đã có hành vi ngăn chặn, làm giảm bớt tác hại của vi phạm hoặc tự nguyện khắc phục hậu quả, bồi thường thiệt hại;\n"
            "2. Người vi phạm hành chính đã tự nguyện khai báo, thành thật hối lỗi; tích cực giúp đỡ cơ quan chức năng phát hiện vi phạm hành chính, xử lý vi phạm hành chính;\n"
            "3. Vi phạm hành chính trong tình trạng bị kích động về tinh thần do hành vi trái pháp luật của người khác gây ra; vượt quá giới hạn phòng vệ chính đáng; vượt quá yêu cầu của tình thế cấp thiết;\n"
            "4. Vi phạm hành chính do bị ép buộc hoặc bị lệ thuộc về vật chất hoặc tinh thần;\n"
            "5. Người vi phạm hành chính là phụ nữ mang thai, người già yếu, người có bệnh hoặc khuyết tật làm hạn chế khả năng nhận thức hoặc khả năng điều khiển hành vi của mình;\n"
            "6. Vi phạm hành chính vì hoàn cảnh đặc biệt khó khăn mà không do mình gây ra;\n"
            "7. Vi phạm hành chính do trình độ lạc hậu."
        ),
        "effective_date": "01/07/2013"
    },
    {
        "article_id": "XLVPHC2012_D10",
        "law_code": "XLVPHC2012",
        "law_name": "Luật Xử lý vi phạm hành chính 2012 (sửa đổi, bổ sung 2020)",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 10,
        "title": "Điều 10. Tình tiết tăng nặng",
        "content": (
            "Những tình tiết sau đây là tình tiết tăng nặng:\n"
            "1. Vi phạm hành chính có tổ chức;\n"
            "2. Vi phạm hành chính nhiều lần hoặc tái phạm;\n"
            "3. Xúi giục, lôi kéo, sử dụng người chưa thành niên vi phạm; ép buộc người bị lệ thuộc vào mình về vật chất, tinh thần thực hiện hành vi vi phạm hành chính;\n"
            "4. Sử dụng người biết rõ là đang bị bệnh tâm thần hoặc bệnh khác làm mất khả năng nhận thức hoặc khả năng điều khiển hành vi để vi phạm hành chính;\n"
            "5. Lăng mạ, phỉ báng người đang thi hành công vụ; vi phạm hành chính có tính chất côn đồ;\n"
            "6. Lợi dụng chức vụ, quyền hạn để vi phạm hành chính;\n"
            "7. Lợi dụng hoàn cảnh chiến tranh, thiên tai, thảm họa, dịch bệnh hoặc những khó khăn đặc biệt khác của xã hội để vi phạm hành chính;\n"
            "8. Vi phạm trong thời gian đang chấp hành hình phạt của bản án hình sự hoặc đang chấp hành quyết định áp dụng biện pháp xử lý hành chính;\n"
            "9. Tiếp tục thực hiện hành vi vi phạm hành chính mặc dù người có thẩm quyền đã yêu cầu chấm dứt hành vi đó;\n"
            "10. Sau khi vi phạm đã có hành vi trốn tránh, che giấu vi phạm hành chính;\n"
            "11. Vi phạm hành chính có quy mô lớn, số lượng hoặc trị giá hàng hóa lớn;\n"
            "12. Vi phạm hành chính đối với nhiều người, trẻ em, người già, người khuyết tật, phụ nữ mang thai."
        ),
        "effective_date": "01/07/2013"
    },
    {
        "article_id": "XLVPHC2012_D11",
        "law_code": "XLVPHC2012",
        "law_name": "Luật Xử lý vi phạm hành chính 2012 (sửa đổi, bổ sung 2020)",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 11,
        "title": "Điều 11. Những trường hợp không xử phạt vi phạm hành chính",
        "content": (
            "Không xử phạt vi phạm hành chính đối với các trường hợp sau đây:\n"
            "1. Thực hiện hành vi vi phạm hành chính trong tình thế cấp thiết;\n"
            "2. Thực hiện hành vi vi phạm hành chính do phòng vệ chính đáng;\n"
            "3. Thực hiện hành vi vi phạm hành chính do sự kiện bất ngờ;\n"
            "4. Thực hiện hành vi vi phạm hành chính do sự kiện bất khả kháng;\n"
            "5. Người thực hiện hành vi vi phạm hành chính không có năng lực trách nhiệm hành chính; "
            "người thực hiện hành vi vi phạm hành chính chưa đủ tuổi bị xử phạt vi phạm hành chính theo quy định tại điểm a khoản 1 Điều 5 của Luật này."
        ),
        "effective_date": "01/07/2013"
    },
    {
        "article_id": "XLVPHC2012_D21",
        "law_code": "XLVPHC2012",
        "law_name": "Luật Xử lý vi phạm hành chính 2012 (sửa đổi, bổ sung 2020)",
        "chapter": "Chương II: Hình thức xử phạt và biện pháp khắc phục hậu quả",
        "section": "",
        "article_number": 21,
        "title": "Điều 21. Các hình thức xử phạt và nguyên tắc áp dụng",
        "content": (
            "1. Các hình thức xử phạt vi phạm hành chính bao gồm:\n"
            "a) Cảnh cáo;\n"
            "b) Phạt tiền;\n"
            "c) Tước quyền sử dụng giấy phép, chứng chỉ hành nghề có thời hạn hoặc đình chỉ hoạt động có thời hạn;\n"
            "d) Tịch thu tang vật vi phạm hành chính, phương tiện được sử dụng để vi phạm hành chính;\n"
            "e) Trục xuất.\n"
            "2. Hình thức xử phạt cảnh cáo và phạt tiền chỉ được quy định và áp dụng là hình thức xử phạt chính.\n"
            "Hình thức xử phạt tước quyền sử dụng giấy phép, chứng chỉ hành nghề, đình chỉ hoạt động, tịch thu tang vật, phương tiện và trục xuất có thể được quy định là hình thức xử phạt bổ sung hoặc hình thức xử phạt chính."
        ),
        "effective_date": "01/07/2013"
    },
    {
        "article_id": "XLVPHC2012_D22",
        "law_code": "XLVPHC2012",
        "law_name": "Luật Xử lý vi phạm hành chính 2012 (sửa đổi, bổ sung 2020)",
        "chapter": "Chương II: Hình thức xử phạt và biện pháp khắc phục hậu quả",
        "section": "",
        "article_number": 22,
        "title": "Điều 22. Cảnh cáo",
        "content": (
            "Cảnh cáo được áp dụng đối với cá nhân, tổ chức vi phạm hành chính không nghiêm trọng, có tình tiết giảm nhẹ "
            "và theo quy định thì bị áp dụng hình thức xử phạt cảnh cáo hoặc đối với mọi hành vi vi phạm hành chính do "
            "người chưa thành niên từ đủ 14 tuổi đến dưới 16 tuổi thực hiện. Cảnh cáo được quyết định bằng văn bản."
        ),
        "effective_date": "01/07/2013"
    },
    {
        "article_id": "XLVPHC2012_D23",
        "law_code": "XLVPHC2012",
        "law_name": "Luật Xử lý vi phạm hành chính 2012 (sửa đổi, bổ sung 2020)",
        "chapter": "Chương II: Hình thức xử phạt và biện pháp khắc phục hậu quả",
        "section": "",
        "article_number": 23,
        "title": "Điều 23. Phạt tiền",
        "content": (
            "1. Mức phạt tiền trong xử phạt vi phạm hành chính từ 50.000 đồng đến 1.000.000.000 đồng đối với cá nhân, "
            "từ 100.000 đồng đến 2.000.000.000 đồng đối với tổ chức, trừ trường hợp quy định tại khoản 3 Điều 24 của Luật này.\n"
            "2. Mức phạt tiền cụ thể đối với một hành vi vi phạm hành chính là mức trung bình của khung tiền phạt được quy định đối với hành vi đó; "
            "nếu có tình tiết giảm nhẹ thì mức phạt có thể giảm xuống nhưng không được thấp hơn mức tối thiểu của khung tiền phạt; "
            "nếu có tình tiết tăng nặng thì mức phạt có thể tăng lên nhưng không được vượt quá mức tối đa của khung tiền phạt."
        ),
        "effective_date": "01/07/2013"
    },

    # --- NGHỊ ĐỊNH 144/2021/NĐ-CP ---
    {
        "article_id": "ND1442021_D5",
        "law_code": "ND1442021",
        "law_name": "Nghị định 144/2021/NĐ-CP (Xử phạt vi phạm hành chính trong lĩnh vực an ninh, trật tự)",
        "chapter": "Chương II: Hành vi vi phạm hành chính, hình thức, mức xử phạt và biện pháp khắc phục hậu quả",
        "section": "",
        "article_number": 5,
        "title": "Điều 5. Vi phạm quy định về nếp sống văn minh",
        "content": (
            "1. Phạt cảnh cáo hoặc phạt tiền từ 300.000 đồng đến 500.000 đồng đối với hành vi không mặc quần áo hoặc mặc quần áo lót ở nơi công cộng.\n"
            "2. Phạt tiền từ 500.000 đồng đến 1.000.000 đồng đối với một trong những hành vi sau đây:\n"
            "a) Khắc, vẽ, viết lên các di tích lịch sử, văn hóa, danh lam thắng cảnh;\n"
            "b) Có lời nói, cử chỉ thô thiển, khiêu dâm ở nơi công cộng."
        ),
        "effective_date": "01/01/2022"
    },
    {
        "article_id": "ND1442021_D21",
        "law_code": "ND1442021",
        "law_name": "Nghị định 144/2021/NĐ-CP (Xử phạt vi phạm hành chính trong lĩnh vực an ninh, trật tự)",
        "chapter": "Chương II: Hành vi vi phạm hành chính, hình thức, mức xử phạt và biện pháp khắc phục hậu quả",
        "section": "",
        "article_number": 21,
        "title": "Điều 21. Vi phạm quy định về phòng ngừa, ngăn chặn hành vi bạo lực gia đình",
        "content": (
            "Phạt tiền từ 5.000.000 đồng đến 10.000.000 đồng đối với hành vi cản trở người khác phát hiện, khai báo hành vi bạo lực gia đình "
            "hoặc cản trở người thi hành công vụ trong việc ngăn chặn, xử lý hành vi bạo lực gia đình."
        ),
        "effective_date": "01/01/2022"
    },
    {
        "article_id": "ND1442021_D54",
        "law_code": "ND1442021",
        "law_name": "Nghị định 144/2021/NĐ-CP (Xử phạt vi phạm hành chính trong lĩnh vực an ninh, trật tự)",
        "chapter": "Chương II: Hành vi vi phạm hành chính, hình thức, mức xử phạt và biện pháp khắc phục hậu quả",
        "section": "",
        "article_number": 54,
        "title": "Điều 54. Hành vi xúc phạm danh dự, nhân phẩm của thành viên gia đình",
        "content": (
            "1. Phạt tiền từ 5.000.000 đồng đến 10.000.000 đồng đối với hành vi lăng mạ, chì chiết, xúc phạm danh dự, nhân phẩm thành viên gia đình.\n"
            "2. Phạt tiền từ 10.000.000 đồng đến 20.000.000 đồng đối với một trong những hành vi sau đây:\n"
            "a) Tiết lộ hoặc phát tán tư liệu, tài liệu thuộc bí mật đời tư của thành viên gia đình nhằm xúc phạm danh dự, nhân phẩm;\n"
            "b) Sử dụng các phương tiện thông tin nhằm xúc phạm danh dự, nhân phẩm thành viên gia đình;\n"
            "c) Phổ biến, phát tán tờ rơi, bài viết, hình ảnh nhằm xúc phạm danh dự, nhân phẩm của nạn nhân.\n"
            "3. Biện pháp khắc phục hậu quả: Buộc xin lỗi công khai khi nạn nhân có yêu cầu đối với hành vi quy định tại các khoản 1 và 2 Điều này."
        ),
        "effective_date": "01/01/2022"
    },

    # --- LUẬT PHÒNG, CHỐNG THAM NHŨNG 2018 ---
    {
        "article_id": "PCTN2018_D2",
        "law_code": "PCTN2018",
        "law_name": "Luật Phòng, chống tham nhũng năm 2018",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 2,
        "title": "Điều 2. Các hành vi tham nhũng",
        "content": (
            "1. Các hành vi tham nhũng trong khu vực nhà nước do người có chức vụ, quyền hạn trong cơ quan, tổ chức, đơn vị khu vực nhà nước xác lập bao gồm:\n"
            "a) Tham ô tài sản;\n"
            "b) Nhận hối lộ;\n"
            "c) Lạm dụng chức vụ, quyền hạn chiếm đoạt tài sản;\n"
            "d) Lợi dụng chức vụ, quyền hạn trong khi thi hành nhiệm vụ, công vụ vì vụ lợi;\n"
            "đ) Lạm quyền trong khi thi hành nhiệm vụ, công vụ vì vụ lợi;\n"
            "e) Lợi dụng chức vụ, quyền hạn gây ảnh hưởng đối với người khác để trục lợi;\n"
            "g) Giả mạo trong công tác vì vụ lợi;\n"
            "h) Đưa hối lộ, môi giới hối lộ để giải quyết công việc của cơ quan, tổ chức, đơn vị hoặc địa phương vì vụ lợi;\n"
            "i) Lợi dụng chức vụ, quyền hạn sử dụng trái phép tài sản công vì vụ lợi;\n"
            "k) Nhũng nhiễu vì vụ lợi;\n"
            "l) Không thực hiện, thực hiện không đúng hoặc không đầy đủ nhiệm vụ, công vụ vì vụ lợi;\n"
            "m) Lợi dụng chức vụ, quyền hạn để bao che cho người có hành vi vi phạm pháp luật vì vụ lợi; cản trở, can thiệp trái pháp luật vào việc giám sát, kiểm tra, thanh tra, kiểm toán, điều tra, truy tố, xét xử, thi hành án vì vụ lợi.\n"
            "2. Các hành vi tham nhũng trong khu vực ngoài nhà nước do người có chức vụ, quyền hạn trong doanh nghiệp, tổ chức khu vực ngoài nhà nước xác lập bao gồm:\n"
            "a) Tham ô tài sản;\n"
            "b) Nhận hối lộ;\n"
            "c) Đưa hối lộ, môi giới hối lộ để giải quyết công việc của doanh nghiệp, tổ chức mình vì vụ lợi."
        ),
        "effective_date": "01/07/2019"
    },
    {
        "article_id": "PCTN2018_D3",
        "law_code": "PCTN2018",
        "law_name": "Luật Phòng, chống tham nhũng năm 2018",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 3,
        "title": "Điều 3. Giải thích từ ngữ",
        "content": (
            "Trong Luật này, các từ ngữ dưới đây được hiểu như sau:\n"
            "1. Tham nhũng là hành vi của người có chức vụ, quyền hạn đã lợi dụng chức vụ, quyền hạn đó vì vụ lợi.\n"
            "2. Người có chức vụ, quyền hạn là người do bổ nhiệm, do bầu cử, do tuyển dụng, do hợp đồng hoặc do một hình thức khác, có hưởng lương hoặc không hưởng lương, được giao thực hiện nhiệm vụ, công vụ nhất định và có quyền hạn nhất định trong khi thực hiện nhiệm vụ, công vụ đó, bao gồm:\n"
            "a) Cán bộ, công chức, viên chức;\n"
            "b) Sĩ quan, quân nhân chuyên nghiệp, công nhân, viên chức quốc phòng trong cơ quan, đơn vị thuộc Quân đội nhân dân; sĩ quan, hạ sĩ quan nghiệp vụ, sĩ quan, hạ sĩ quan chuyên môn kỹ thuật, công nhân công an trong cơ quan, đơn vị thuộc Công an nhân dân;\n"
            "c) Người đại diện phần vốn nhà nước tại doanh nghiệp;\n"
            "d) Người giữ chức danh, chức vụ quản lý trong doanh nghiệp, tổ chức;\n"
            "đ) Những người khác được giao thực hiện nhiệm vụ, công vụ và có quyền hạn trong khi thực hiện nhiệm vụ, công vụ đó.\n"
            "7. Vụ lợi là việc người có chức vụ, quyền hạn đã lợi dụng chức vụ, quyền hạn nhằm đạt được lợi ích vật chất hoặc lợi ích phi vật chất không chính đáng."
        ),
        "effective_date": "01/07/2019"
    },
    {
        "article_id": "PCTN2018_D7",
        "law_code": "PCTN2018",
        "law_name": "Luật Phòng, chống tham nhũng năm 2018",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 7,
        "title": "Điều 7. Trách nhiệm của cơ quan, tổ chức, đơn vị và người có chức vụ, quyền hạn",
        "content": (
            "1. Cơ quan, tổ chức, đơn vị, trong phạm vi nhiệm vụ, quyền hạn của mình, có trách nhiệm sau đây:\n"
            "a) Áp dụng các biện pháp phòng ngừa tham nhũng; kịp thời phát hiện, xử lý người có hành vi tham nhũng và xử lý tài sản tham nhũng theo quy định của pháp luật; phối hợp với cơ quan nhà nước có thẩm quyền trong việc phòng, chống tham nhũng;\n"
            "b) Bảo đảm quyền và lợi ích hợp pháp của người phát hiện, tố giác, tố cáo, báo cáo về hành vi tham nhũng;\n"
            "c) Tuyên truyền, phổ biến, giáo dục pháp luật về phòng, chống tham nhũng.\n"
            "2. Người đứng đầu cơ quan, tổ chức, đơn vị có trách nhiệm áp dụng các biện pháp phòng ngừa, phát hiện tham nhũng; kịp thời xử lý người có hành vi tham nhũng và chịu trách nhiệm khi để xảy ra tham nhũng trong cơ quan, tổ chức, đơn vị do mình quản lý, phụ trách."
        ),
        "effective_date": "01/07/2019"
    },
    {
        "article_id": "PCTN2018_D8",
        "law_code": "PCTN2018",
        "law_name": "Luật Phòng, chống tham nhũng năm 2018",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 8,
        "title": "Điều 8. Các hành vi bị nghiêm cấm trong phòng, chống tham nhũng",
        "content": (
            "1. Các hành vi tham nhũng quy định tại Điều 2 của Luật này.\n"
            "2. Đe dọa, trả thù, trù dập người phát hiện, báo cáo, tố giác, tố cáo, cung cấp thông tin về hành vi tham nhũng.\n"
            "3. Lợi dụng việc phản ánh, tố giác, báo cáo, tố cáo về hành vi tham nhũng để vu khống cơ quan, tổ chức, đơn vị, cá nhân khác.\n"
            "4. Bao che hành vi tham nhũng; cản trở, can thiệp trái pháp luật vào việc phát hiện, xử lý tham nhũng và các hành vi khác vi phạm pháp luật về phòng, chống tham nhũng."
        ),
        "effective_date": "01/07/2019"
    },

    # --- BỘ LUẬT HÌNH SỰ 2015 (SỬA ĐỔI 2017) ---
    {
        "article_id": "BLHS2015_D13",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương II: Thời hiệu thi hành bản án, miễn trách nhiệm hình sự, miễn hình phạt",
        "section": "",
        "article_number": 13,
        "title": "Điều 13. Tình trạng không có năng lực trách nhiệm hình sự",
        "content": (
            "1. Người thực hiện hành vi nguy hiểm cho xã hội trong khi đang mắc bệnh tâm thần, một bệnh khác làm mất khả năng "
            "nhận thức hoặc khả năng điều khiển hành vi của mình, thì không phải chịu trách nhiệm hình sự.\n"
            "2. Đối với người quy định tại khoản 1 Điều này, phải áp dụng biện pháp bắt buộc chữa bệnh."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D14",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương III: Tội phạm",
        "section": "",
        "article_number": 14,
        "title": "Điều 14. Chuẩn bị phạm tội",
        "content": (
            "1. Chuẩn bị phạm tội là tìm kiếm, sửa soạn công cụ, phương tiện hoặc tạo ra những điều kiện khác để thực hiện tội phạm "
            "hoặc thành lập, tham gia nhóm tội phạm, trừ trường hợp thành lập hoặc tham gia băng nhóm quy định tại Điều 109, "
            "điểm a khoản 2 Điều 113 hoặc điểm a khoản 2 Điều 299 của Bộ luật này.\n"
            "2. Người chuẩn bị phạm tội quy định tại một trong các điều 108, 109, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119, 120, 121, "
            "123, 134, 168, 169, 207, 299, 300, 301, 302, 303 và 324 của Bộ luật này thì phải chịu trách nhiệm hình sự.\n"
            "3. Người từ đủ 14 tuổi đến dưới 16 tuổi chuẩn bị phạm tội quy định tại Điều 123, Điều 168 của Bộ luật này thì phải chịu trách nhiệm hình sự."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D16",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương III: Tội phạm",
        "section": "",
        "article_number": 16,
        "title": "Điều 16. Tự ý nửa chừng chấm dứt việc phạm tội",
        "content": (
            "Tự ý nửa chừng chấm dứt việc phạm tội là tự mình không thực hiện tội phạm đến cùng, tuy không có gì ngăn cản. "
            "Người tự ý nửa chừng chấm dứt việc phạm tội được miễn trách nhiệm hình sự về tội định phạm; nếu hành vi thực tế đã thực hiện "
            "có đủ yếu tố cấu thành của một tội khác, thì người đó phải chịu trách nhiệm hình sự về tội này."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D24",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương IV: Những trường hợp loại trừ trách nhiệm hình sự",
        "section": "",
        "article_number": 24,
        "title": "Điều 24. Rủi ro trong nghiên cứu, thử nghiệm, áp dụng tiến bộ khoa học, kỹ thuật và công nghệ",
        "content": (
            "1. Hành vi gây ra thiệt hại trong khi thực hiện việc nghiên cứu, thử nghiệm, áp dụng tiến bộ khoa học, kỹ thuật và công nghệ mới "
            "mặc dù đã tuân thủ đúng quy trình, quy chuẩn, áp dụng đầy đủ biện pháp phòng ngừa thì không phải là tội phạm.\n"
            "2. Người nào không áp dụng đúng quy trình, quy chuẩn, không áp dụng đầy đủ biện pháp phòng ngừa mà gây thiệt hại thì vẫn phải chịu trách nhiệm hình sự."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D25",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương IV: Những trường hợp loại trừ trách nhiệm hình sự",
        "section": "",
        "article_number": 25,
        "title": "Điều 25. Thi hành mệnh lệnh của người chỉ huy hoặc của cấp trên",
        "content": (
            "1. Người thực hiện hành vi gây thiệt hại trong khi thi hành mệnh lệnh của người chỉ huy hoặc của cấp trên trong lực lượng vũ trang nhân dân "
            "để thực hiện nhiệm vụ quốc phòng, an ninh nếu đã thực hiện đầy đủ quy trình báo cáo người ra mệnh lệnh nhưng người ra mệnh lệnh vẫn yêu cầu chấp hành "
            "mệnh lệnh đó, thì không phải chịu trách nhiệm hình sự. Trong trường hợp này người ra mệnh lệnh phải chịu trách nhiệm hình sự.\n"
            "2. Quy định tại khoản 1 Điều này không áp dụng đối với các trường hợp quy định tại khoản 2 Điều 421, khoản 2 Điều 422, khoản 2 Điều 423 của Bộ luật này."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D26",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương IV: Những trường hợp loại trừ trách nhiệm hình sự",
        "section": "",
        "article_number": 26,
        "title": "Điều 26. Sự kiện bất ngờ",
        "content": (
            "Người thực hiện hành vi gây hậu quả nguy hại cho xã hội trong trường hợp không thể thấy trước hoặc không buộc phải thấy trước "
            "hậu quả của hành vi đó, thì không phải chịu trách nhiệm hình sự."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D27",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương V: Thời hiệu thi hành bản án, miễn trách nhiệm hình sự, miễn hình phạt",
        "section": "",
        "article_number": 27,
        "title": "Điều 27. Thời hiệu truy cứu trách nhiệm hình sự",
        "content": (
            "1. Thời hiệu truy cứu trách nhiệm hình sự là thời hạn do Bộ luật này quy định mà khi hết thời hạn đó thì người phạm tội không bị truy cứu trách nhiệm hình sự.\n"
            "2. Thời hiệu truy cứu trách nhiệm hình sự được quy định như sau:\n"
            "a) 05 năm đối với tội phạm ít nghiêm trọng;\n"
            "b) 10 năm đối với tội phạm nghiêm trọng;\n"
            "c) 15 năm đối với tội phạm rất nghiêm trọng;\n"
            "d) 20 năm đối với tội phạm đặc biệt nghiêm trọng.\n"
            "3. Thời hiệu truy cứu trách nhiệm hình sự được tính từ ngày tội phạm được thực hiện."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D32",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương VI: Hình phạt",
        "section": "",
        "article_number": 32,
        "title": "Điều 32. Các hình phạt đối với người phạm tội",
        "content": (
            "1. Hình phạt chính bao gồm:\n"
            "a) Cảnh cáo;\n"
            "b) Phạt tiền;\n"
            "c) Cải tạo không giam giữ;\n"
            "d) Trục xuất;\n"
            "đ) Tù có thời hạn;\n"
            "e) Tù chung thân;\n"
            "g) Tử hình.\n"
            "2. Hình phạt bổ sung bao gồm:\n"
            "a) Cấm đảm nhiệm chức vụ, cấm hành nghề hoặc làm công việc nhất định;\n"
            "b) Cấm cư trú;\n"
            "c) Quản chế;\n"
            "d) Tước một số quyền công dân;\n"
            "đ) Tịch thu tài sản;\n"
            "e) Phạt tiền, khi không áp dụng là hình phạt chính;\n"
            "g) Trục xuất, khi không áp dụng là hình phạt chính.\n"
            "3. Đối với mỗi tội phạm, người phạm tội chỉ bị áp dụng một hình phạt chính và có thể bị áp dụng một hoặc một số hình phạt bổ sung."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D65",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương X: Các biện pháp giám sát, giáo dục",
        "section": "",
        "article_number": 65,
        "title": "Điều 65. Án treo",
        "content": (
            "1. Khi xử phạt tù không quá 03 năm, căn cứ vào nhân thân của người phạm tội và các tình tiết giảm nhẹ, "
            "nếu xét thấy không cần phải bắt chấp hành hình phạt tù, thì Tòa án cho hưởng án treo và ấn định thời gian thử thách "
            "từ 01 năm đến 05 năm và thực hiện các nghĩa vụ trong thời gian thử thách theo quy định của Luật thi hành án hình sự.\n"
            "2. Trong thời gian thử thách, Tòa án giao người được hưởng án treo cho cơ quan, tổ chức nơi người đó làm việc "
            "hoặc chính quyền địa phương nơi người đó cư trú để giám sát, giáo dục."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D141",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương XIV: Các tội xâm phạm tính mạng, sức khỏe, nhân phẩm, danh dự của con người",
        "section": "",
        "article_number": 141,
        "title": "Điều 141. Tội hiếp dâm",
        "content": (
            "1. Người nào dùng vũ lực, đe dọa dùng vũ lực hoặc lợi dụng tình trạng không thể tự vệ được của nạn nhân hoặc thủ đoạn khác "
            "giao cấu hoặc thực hiện hành vi quan hệ tình dục khác trái với ý muốn của nạn nhân, thì bị phạt tù từ 02 năm đến 07 năm.\n"
            "2. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 07 năm đến 15 năm:\n"
            "a) Nhiều người hiếp một người;\n"
            "b) Đối với người mà người phạm tội có trách nhiệm chăm sóc, giáo dục, chữa bệnh;\n"
            "c) Đối với người từ đủ 16 tuổi đến dưới 18 tuổi;\n"
            "d) Gây thương tích, gây tổn hại cho sức khỏe hoặc gây rối loạn tâm thần và hành vi của nạn nhân mà tỷ lệ tổn thương cơ thể từ 31% đến 60%..."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D169",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương XVI: Các tội xâm phạm sở hữu",
        "section": "",
        "article_number": 169,
        "title": "Điều 169. Tội bắt cóc nhằm chiếm đoạt tài sản",
        "content": (
            "1. Người nào bắt cóc người khác làm con tin nhằm chiếm đoạt tài sản, thì bị phạt tù từ 02 năm đến 07 năm.\n"
            "2. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 05 năm đến 10 năm:\n"
            "a) Có tổ chức;\n"
            "b) Có tính chất chuyên nghiệp;\n"
            "c) Đối với người dưới 16 tuổi;\n"
            "d) Sử dụng vũ khí, phương tiện hoặc thủ đoạn nguy hiểm khác;\n"
            "đ) Chiếm đoạt tài sản trị giá từ 50.000.000 đồng đến dưới 200.000.000 đồng..."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D170",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương XVI: Các tội xâm phạm sở hữu",
        "section": "",
        "article_number": 170,
        "title": "Điều 170. Tội cưỡng đoạt tài sản",
        "content": (
            "1. Người nào đe dọa sẽ dùng vũ lực hoặc có thủ đoạn khác uy hiếp tinh thần người khác nhằm chiếm đoạt tài sản, "
            "thì bị phạt tù từ 01 năm đến 05 năm.\n"
            "2. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 03 năm đến 10 năm:\n"
            "a) Có tổ chức;\n"
            "b) Có tính chất chuyên nghiệp;\n"
            "c) Chiếm đoạt tài sản trị giá từ 50.000.000 đồng đến dưới 200.000.000 đồng;\n"
            "d) Gây ảnh hưởng xấu đến an ninh, trật tự, an toàn xã hội..."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D249",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương XX: Các tội phạm về ma túy",
        "section": "",
        "article_number": 249,
        "title": "Điều 249. Tội tàng trữ trái phép chất ma túy",
        "content": (
            "1. Người nào tàng trữ trái phép chất ma túy mà không nhằm mục đích mua bán, vận chuyển, sản xuất trái phép chất ma túy "
            "thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 01 năm đến 05 năm: đã bị kết án hoặc bị xử lý hành chính về hành vi này mà còn vi phạm; "
            "nhựa thuốc phiện, nhựa cần sa có khối lượng từ 01 gam đến dưới 500 gam; Heroine, Cocaine có khối lượng từ 0,1 gam đến dưới 05 gam...\n"
            "2. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 05 năm đến 10 năm: có tổ chức; phạm tội 02 lần trở lên; "
            "Heroine, Cocaine, Methamphetamine có khối lượng từ 05 gam đến dưới 30 gam..."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D250",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương XX: Các tội phạm về ma túy",
        "section": "",
        "article_number": 250,
        "title": "Điều 250. Tội vận chuyển trái phép chất ma túy",
        "content": (
            "1. Người nào vận chuyển trái phép chất ma túy mà không nhằm mục đích sản xuất, mua bán, tàng trữ trái phép chất ma túy "
            "thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 02 năm đến 07 năm...\n"
            "2. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 07 năm đến 15 năm: có tổ chức; phạm tội 02 lần trở lên; "
            "vận chuyển qua biên giới; Heroine, Cocaine, Methamphetamine có khối lượng từ 05 gam đến dưới 30 gam..."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D251",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương XX: Các tội phạm về ma túy",
        "section": "",
        "article_number": 251,
        "title": "Điều 251. Tội mua bán trái phép chất ma túy",
        "content": (
            "1. Người nào mua bán trái phép chất ma túy, thì bị phạt tù từ 02 năm đến 07 năm.\n"
            "2. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 07 năm đến 15 năm:\n"
            "a) Có tổ chức;\n"
            "b) Phạm tội 02 lần trở lên;\n"
            "c) Đối với 02 người trở lên;\n"
            "d) Heroine, Cocaine, Methamphetamine, Amphetamine, MDMA có khối lượng từ 05 gam đến dưới 30 gam..."
        ),
        "effective_date": "01/01/2018"
    },
    {
        "article_id": "BLHS2015_D252",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017)",
        "chapter": "Chương XX: Các tội phạm về ma túy",
        "section": "",
        "article_number": 252,
        "title": "Điều 252. Tội chiếm đoạt chất ma túy",
        "content": (
            "1. Người nào chiếm đoạt chất ma túy dưới bất kỳ hình thức nào thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 01 năm đến 05 năm...\n"
            "2. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 05 năm đến 10 năm: có tổ chức; phạm tội 02 lần trở lên; "
            "sử dụng vũ khí, phương tiện nguy hiểm; Heroine, Cocaine có khối lượng từ 05 gam đến dưới 30 gam..."
        ),
        "effective_date": "01/01/2018"
    },

    # --- BỘ LUẬT DÂN SỰ 2015 ---
    {
        "article_id": "BLDS2015_D116",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự năm 2015",
        "chapter": "Chương VII: Giao dịch dân sự",
        "section": "",
        "article_number": 116,
        "title": "Điều 116. Giao dịch dân sự",
        "content": (
            "Giao dịch dân sự là hợp đồng hoặc hành vi pháp lý đơn phương làm phát sinh, thay đổi hoặc chấm dứt quyền, nghĩa vụ dân sự."
        ),
        "effective_date": "01/01/2017"
    },
    {
        "article_id": "BLDS2015_D123",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự năm 2015",
        "chapter": "Chương VII: Giao dịch dân sự",
        "section": "",
        "article_number": 123,
        "title": "Điều 123. Giao dịch dân sự vô hiệu do vi phạm điều cấm của luật, trái đạo đức xã hội",
        "content": (
            "Giao dịch dân sự có mục đích, nội dung vi phạm điều cấm của luật, trái đạo đức xã hội thì vô hiệu.\n"
            "Điều cấm của luật là những quy định của luật không cho phép chủ thể thực hiện những hành vi nhất định.\n"
            "Đạo đức xã hội là những chuẩn mực ứng xử chung trong đời sống xã hội, được cộng đồng thừa nhận và tôn trọng."
        ),
        "effective_date": "01/01/2017"
    },
    {
        "article_id": "BLDS2015_D124",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự năm 2015",
        "chapter": "Chương VII: Giao dịch dân sự",
        "section": "",
        "article_number": 124,
        "title": "Điều 124. Giao dịch dân sự vô hiệu do giả tạo",
        "content": (
            "1. Khi các bên xác lập giao dịch dân sự một cách giả tạo nhằm che giấu một giao dịch dân sự khác thì giao dịch dân sự "
            "giả tạo vô hiệu, còn giao dịch dân sự bị che giấu vẫn có hiệu lực, trừ trường hợp giao dịch đó cũng vô hiệu theo quy định "
            "của Bộ luật này hoặc luật khác có liên quan.\n"
            "2. Trường hợp xác lập giao dịch dân sự giả tạo nhằm trốn tránh nghĩa vụ với người thứ ba thì giao dịch dân sự đó vô hiệu."
        ),
        "effective_date": "01/01/2017"
    },
    {
        "article_id": "BLDS2015_D125",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự năm 2015",
        "chapter": "Chương VII: Giao dịch dân sự",
        "section": "",
        "article_number": 125,
        "title": "Điều 125. Giao dịch dân sự vô hiệu do người chưa thành niên, người mất năng lực hành vi dân sự... xác lập, thực hiện",
        "content": (
            "1. Khi giao dịch dân sự do người chưa thành niên, người mất năng lực hành vi dân sự, người có khó khăn trong nhận thức, làm chủ hành vi "
            "hoặc người bị hạn chế năng lực hành vi dân sự xác lập, thực hiện thì theo yêu cầu của người đại diện của người đó, Tòa án tuyên bố "
            "giao dịch đó vô hiệu nếu theo quy định của pháp luật giao dịch này phải do người đại diện của họ xác lập, thực hiện hoặc đồng ý, "
            "trừ trường hợp quy định tại khoản 2 Điều này.\n"
            "2. Giao dịch dân sự của người quy định tại khoản 1 Điều này không bị vô hiệu trong trường hợp sau đây:\n"
            "a) Giao dịch dân sự của người chưa đủ sáu tuổi, người mất năng lực hành vi dân sự nhằm đáp ứng nhu cầu thiết yếu hàng ngày của người đó;\n"
            "b) Giao dịch dân sự chỉ làm phát sinh quyền hoặc chỉ miễn trừ nghĩa vụ cho người chưa thành niên, người mất năng lực hành vi dân sự, "
            "người có khó khăn trong nhận thức, làm chủ hành vi, người bị hạn chế năng lực hành vi dân sự với người đã xác lập, thực hiện giao dịch với họ;\n"
            "c) Giao dịch dân sự được người xác lập giao dịch thừa nhận hiệu lực sau khi đã thành niên hoặc sau khi khôi phục năng lực hành vi dân sự."
        ),
        "effective_date": "01/01/2017"
    },
    {
        "article_id": "BLDS2015_D126",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự năm 2015",
        "chapter": "Chương VII: Giao dịch dân sự",
        "section": "",
        "article_number": 126,
        "title": "Điều 126. Giao dịch dân sự vô hiệu do bị nhầm lẫn",
        "content": (
            "1. Trường hợp giao dịch dân sự được xác lập có sự nhầm lẫn làm cho một bên hoặc các bên không đạt được mục đích của việc xác lập giao dịch "
            "thì có quyền yêu cầu Tòa án tuyên bố giao dịch dân sự vô hiệu, trừ trường hợp quy định tại khoản 2 Điều này.\n"
            "2. Giao dịch dân sự bị nhầm lẫn không vô hiệu trong trường hợp mục đích của các bên đã đạt được hoặc các bên có thể khắc phục ngay được "
            "sự nhầm lẫn làm cho mục đích của việc xác lập giao dịch vẫn đạt được."
        ),
        "effective_date": "01/01/2017"
    },
    {
        "article_id": "BLDS2015_D127",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự năm 2015",
        "chapter": "Chương VII: Giao dịch dân sự",
        "section": "",
        "article_number": 127,
        "title": "Điều 127. Giao dịch dân sự vô hiệu do bị lừa dối, đe dọa, cưỡng ép",
        "content": (
            "Khi một bên tham gia giao dịch dân sự do bị lừa dối hoặc bị đe dọa, cưỡng ép thì có quyền yêu cầu Tòa án tuyên bố giao dịch dân sự đó là vô hiệu.\n"
            "Lừa dối trong giao dịch dân sự là hành vi cố ý của một bên hoặc của người thứ ba nhằm làm cho bên kia hiểu sai lệch về chủ thể, "
            "tính chất của đối tượng hoặc nội dung của giao dịch dân sự nên đã xác lập giao dịch đó.\n"
            "Đe dọa, cưỡng ép trong giao dịch dân sự là hành vi cố ý của một bên hoặc của người thứ ba làm cho bên kia buộc phải thực hiện giao dịch dân sự "
            "nhằm tránh thiệt hại về tính mạng, sức khỏe, danh dự, uy tín, nhân phẩm, tài sản của mình hoặc của người thân thích của mình."
        ),
        "effective_date": "01/01/2017"
    },
    {
        "article_id": "BLDS2015_D128",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự năm 2015",
        "chapter": "Chương VII: Giao dịch dân sự",
        "section": "",
        "article_number": 128,
        "title": "Điều 128. Giao dịch dân sự vô hiệu do người xác lập không nhận thức và làm chủ được hành vi của mình",
        "content": (
            "Người có năng lực hành vi dân sự nhưng đã xác lập giao dịch vào đúng thời điểm không nhận thức và làm chủ được hành vi của mình "
            "thì có quyền yêu cầu Tòa án tuyên bố giao dịch dân sự đó vô hiệu."
        ),
        "effective_date": "01/01/2017"
    },
    {
        "article_id": "BLDS2015_D129",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự năm 2015",
        "chapter": "Chương VII: Giao dịch dân sự",
        "section": "",
        "article_number": 129,
        "title": "Điều 129. Giao dịch dân sự vô hiệu do không tuân thủ quy định về hình thức",
        "content": (
            "Giao dịch dân sự vi phạm quy định điều kiện có hiệu lực về hình thức thì vô hiệu, trừ trường hợp sau đây:\n"
            "1. Giao dịch dân sự đã được xác lập theo quy định phải bằng văn bản nhưng văn bản không đúng quy định của luật mà một bên hoặc các bên "
            "đã thực hiện ít nhất hai phần ba nghĩa vụ trong giao dịch thì theo yêu cầu của một bên hoặc các bên, Tòa án ra quyết định công nhận hiệu lực của giao dịch đó.\n"
            "2. Giao dịch dân sự đã được xác lập bằng văn bản nhưng vi phạm quy định bắt buộc về công chứng, chứng thực mà một bên hoặc các bên "
            "đã thực hiện ít nhất hai phần ba nghĩa vụ trong giao dịch thì theo yêu cầu của một bên hoặc các bên, Tòa án ra quyết định công nhận hiệu lực của giao dịch đó."
        ),
        "effective_date": "01/01/2017"
    },
    {
        "article_id": "BLDS2015_D468",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự năm 2015",
        "chapter": "Chương XVI: Hợp đồng vay tài sản",
        "section": "",
        "article_number": 468,
        "title": "Điều 468. Lãi suất",
        "content": (
            "1. Lãi suất vay do các bên thỏa thuận. Trường hợp các bên có thỏa thuận về lãi suất thì lãi suất theo thỏa thuận "
            "không được vượt quá 20%/năm của khoản tiền vay, trừ trường hợp luật khác có liên quan quy định khác... "
            "Trường hợp lãi suất theo thỏa thuận vượt quá lãi suất giới hạn được quy định tại khoản này thì mức lãi suất vượt quá không có hiệu lực.\n"
            "2. Trường hợp các bên có thỏa thuận về việc trả lãi, nhưng không xác định rõ lãi suất và có tranh chấp về lãi suất "
            "thì lãi suất được xác định bằng 50% mức lãi suất giới hạn quy định tại khoản 1 Điều này tại thời điểm trả nợ."
        ),
        "effective_date": "01/01/2017"
    },
    {
        "article_id": "BLDS2015_D653",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự năm 2015",
        "chapter": "Chương XXIII: Thừa kế theo pháp luật",
        "section": "",
        "article_number": 653,
        "title": "Điều 653. Quan hệ thừa kế giữa con nuôi và cha nuôi, mẹ nuôi và cha đẻ, mẹ đẻ",
        "content": (
            "Con nuôi và cha nuôi, mẹ nuôi được thừa kế di sản của nhau và còn được thừa kế di sản theo quy định tại Điều 651 và Điều 652 của Bộ luật này."
        ),
        "effective_date": "01/01/2017"
    },
    {
        "article_id": "BLDS2015_D655",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự năm 2015",
        "chapter": "Chương XXIII: Thừa kế theo pháp luật",
        "section": "",
        "article_number": 655,
        "title": "Điều 655. Việc thừa kế trong trường hợp vợ, chồng đã chia tài sản chung; vợ, chồng đang xin ly hôn hoặc đã kết hôn với người khác",
        "content": (
            "1. Trường hợp vợ, chồng đã chia tài sản chung khi hôn nhân còn tồn tại mà sau đó một người chết thì người còn sống vẫn được thừa kế di sản.\n"
            "2. Trường hợp vợ, chồng xin ly hôn mà chưa được hoặc đã được Tòa án cho ly hôn bằng bản án hoặc quyết định chưa có hiệu lực pháp luật, "
            "nếu một người chết thì người còn sống vẫn được thừa kế di sản.\n"
            "3. Người đang là vợ hoặc chồng của một người tại thời điểm người đó chết thì dù sau đó đã kết hôn với người khác vẫn được thừa kế di sản."
        ),
        "effective_date": "01/01/2017"
    },

    # --- LUẬT HÔN NHÂN VÀ GIA ĐÌNH 2014 ---
    {
        "article_id": "HNGD2014_D5",
        "law_code": "HNGD2014",
        "law_name": "Luật Hôn nhân và Gia đình năm 2014",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 5,
        "title": "Điều 5. Bảo vệ chế độ hôn nhân và gia đình",
        "content": (
            "1. Quan hệ hôn nhân và gia đình được xác lập, thực hiện theo quy định của Luật này được tôn trọng và được pháp luật bảo vệ.\n"
            "2. Cấm các hành vi sau đây:\n"
            "a) Kết hôn giả tạo, ly hôn giả tạo;\n"
            "b) Tảo hôn, cưỡng ép kết hôn, lừa dối kết hôn, cản trở kết hôn;\n"
            "c) Người đang có vợ, có chồng mà kết hôn hoặc chung sống như vợ chồng với người khác hoặc chưa có vợ, chưa có chồng "
            "mà kết hôn hoặc chung sống như vợ chồng với người đang có chồng, có vợ;\n"
            "d) Kết hôn hoặc chung sống như vợ chồng giữa những người cùng dòng máu về trực hệ; giữa những người có họ trong phạm vi ba đời; "
            "giữa cha, mẹ nuôi với con nuôi; giữa người đã từng là cha, mẹ nuôi với con nuôi, cha chồng với con dâu, mẹ vợ với con rể, "
            "cha dượng với con riêng của vợ, mẹ kế với con riêng của chồng;\n"
            "đ) Yêu sách của cải trong kết hôn;\n"
            "e) Cưỡng ép ly hôn, lừa dối ly hôn, cản trở ly hôn;\n"
            "g) Thực hiện sinh con bằng kỹ thuật hỗ trợ sinh sản vì mục đích thương mại, mang thai hộ vì mục đích thương mại, "
            "lựa chọn giới tính thai nhi, sinh sản vô tính;\n"
            "h) Bạo lực gia đình;\n"
            "i) Lợi dụng việc thực hiện quyền về hôn nhân và gia đình để mua bán người, bóc lột sức lao động, xâm phạm tình dục "
            "hoặc có hành vi khác nhằm mục đích trục lợi."
        ),
        "effective_date": "01/01/2015"
    },
    {
        "article_id": "HNGD2014_D10",
        "law_code": "HNGD2014",
        "law_name": "Luật Hôn nhân và Gia đình năm 2014",
        "chapter": "Chương II: Kết hôn",
        "section": "",
        "article_number": 10,
        "title": "Điều 10. Người có quyền yêu cầu hủy việc kết hôn trái pháp luật",
        "content": (
            "1. Người bị cưỡng ép kết hôn, bị lừa dối kết hôn, theo quy định của pháp luật về tố tụng dân sự, có quyền tự mình yêu cầu "
            "hoặc đề nghị cá nhân, tổ chức quy định tại khoản 2 Điều này yêu cầu Tòa án hủy việc kết hôn trái pháp luật do vi phạm quy định tại điểm b khoản 1 Điều 8 của Luật này.\n"
            "2. Cá nhân, cơ quan, tổ chức sau đây, theo quy định của pháp luật về tố tụng dân sự, có quyền yêu cầu Tòa án hủy việc kết hôn trái pháp luật "
            "do vi phạm quy định tại các điểm a, c và d khoản 1 Điều 8 của Luật này: vợ, chồng, cha, mẹ, con, người giám hộ; "
            "cơ quan quản lý nhà nước về gia đình; cơ quan quản lý nhà nước về trẻ em; Hội liên hiệp phụ nữ."
        ),
        "effective_date": "01/01/2015"
    },
    {
        "article_id": "HNGD2014_D11",
        "law_code": "HNGD2014",
        "law_name": "Luật Hôn nhân và Gia đình năm 2014",
        "chapter": "Chương II: Kết hôn",
        "section": "",
        "article_number": 11,
        "title": "Điều 11. Xử lý việc kết hôn trái pháp luật",
        "content": (
            "1. Xử lý việc kết hôn trái pháp luật do Tòa án thực hiện theo quy định của Luật này và pháp luật về tố tụng dân sự.\n"
            "2. Trong trường hợp tại thời điểm Tòa án giải quyết yêu cầu hủy việc kết hôn trái pháp luật mà cả hai bên kết hôn đã có đủ các điều kiện kết hôn "
            "theo quy định tại Điều 8 của Luật này và hai bên yêu cầu công nhận quan hệ hôn nhân thì Tòa án công nhận quan hệ hôn nhân đó từ thời điểm "
            "các bên kết hôn có đủ điều kiện kết hôn theo quy định của Luật này."
        ),
        "effective_date": "01/01/2015"
    },
    {
        "article_id": "HNGD2014_D12",
        "law_code": "HNGD2014",
        "law_name": "Luật Hôn nhân và Gia đình năm 2014",
        "chapter": "Chương II: Kết hôn",
        "section": "",
        "article_number": 12,
        "title": "Điều 12. Hậu quả pháp lý của việc hủy kết hôn trái pháp luật",
        "content": (
            "1. Khi việc kết hôn trái pháp luật bị hủy thì hai bên kết hôn phải chấm dứt quan hệ như vợ chồng.\n"
            "2. Quyền, nghĩa vụ của cha, mẹ, con được giải quyết theo quy định về quyền, nghĩa vụ của cha, mẹ, con khi ly hôn.\n"
            "3. Quan hệ tài sản, nghĩa vụ và hợp đồng giữa các bên được giải quyết theo quy định tại Điều 16 của Luật này."
        ),
        "effective_date": "01/01/2015"
    },
    {
        "article_id": "HNGD2014_D55",
        "law_code": "HNGD2014",
        "law_name": "Luật Hôn nhân và Gia đình năm 2014",
        "chapter": "Chương IV: Chấm dứt hôn nhân",
        "section": "",
        "article_number": 55,
        "title": "Điều 55. Thuận tình ly hôn",
        "content": (
            "Trong trường hợp vợ chồng cùng yêu cầu ly hôn, nếu xét thấy hai bên thật sự tự nguyện ly hôn và đã thỏa thuận về việc chia tài sản, "
            "việc trông nom, nuôi dưỡng, chăm sóc, giáo dục con trên cơ sở bảo đảm quyền lợi chính đáng của vợ và con thì Tòa án công nhận thuận tình ly hôn; "
            "nếu không thỏa thuận được hoặc có thỏa thuận nhưng không bảo đảm quyền lợi chính đáng của vợ và con thì Tòa án giải quyết việc ly hôn."
        ),
        "effective_date": "01/01/2015"
    },
    {
        "article_id": "HNGD2014_D59",
        "law_code": "HNGD2014",
        "law_name": "Luật Hôn nhân và Gia đình năm 2014",
        "chapter": "Chương IV: Chấm dứt hôn nhân",
        "section": "",
        "article_number": 59,
        "title": "Điều 59. Nguyên tắc giải quyết tài sản của vợ chồng khi ly hôn",
        "content": (
            "1. Trong trường hợp chế độ tài sản của vợ chồng theo luật định thì việc giải quyết tài sản do các bên thỏa thuận; nếu không thỏa thuận được "
            "thì theo yêu cầu của vợ, chồng hoặc của cả hai vợ chồng, Tòa án giải quyết theo quy định tại các khoản 2, 3, 4 và 5 Điều này "
            "và tại các điều 60, 61, 62, 63 và 64 của Luật này.\n"
            "2. Tài sản chung của vợ chồng được chia đôi nhưng có tính đến các yếu tố sau đây:\n"
            "a) Hoàn cảnh của gia đình và của vợ, chồng;\n"
            "b) Công sức đóng góp của vợ, chồng vào việc tạo lập, duy trì và phát triển khối tài sản chung. Lao động của vợ, chồng trong gia đình được coi như lao động có thu nhập;\n"
            "c) Bảo vệ lợi ích chính đáng của mỗi bên trong sản xuất, kinh doanh và nghề nghiệp để các bên có điều kiện tiếp tục lao động tạo thu nhập;\n"
            "d) Lỗi của mỗi bên trong vi phạm quyền, nghĩa vụ của vợ chồng.\n"
            "3. Tài sản chung của vợ chồng được chia bằng hiện vật, nếu không chia được bằng hiện vật thì chia theo giá trị; bên nào nhận phần tài sản "
            "bằng hiện vật có giá trị lớn hơn phần mình được hưởng thì phải thanh toán cho bên kia phần chênh lệch.\n"
            "4. Tài sản riêng của vợ, chồng thuộc quyền sở hữu của người đó, trừ trường hợp tài sản riêng đã nhập vào tài sản chung theo quy định của Luật này."
        ),
        "effective_date": "01/01/2015"
    },
]


def expand_database(db_path: Path):
    """Bổ sung các điều luật mới vào CSDL SQLite và cập nhật FTS5."""
    print(f"Connecting to database: {db_path}")
    conn = sqlite3.connect(str(db_path))
    cursor = conn.cursor()

    # Bật WAL Mode
    cursor.execute("PRAGMA journal_mode = WAL;")

    added_count = 0
    skipped_count = 0

    for art in ARTICLES_TO_ADD:
        # Kiểm tra xem article_id đã có chưa
        cursor.execute("SELECT id FROM law_articles WHERE article_id = ?", (art["article_id"],))
        existing = cursor.fetchone()
        if existing:
            skipped_count += 1
            continue

        full_text = f"{art['title']}\n{art['content']}"
        word_count = len(full_text.split())

        cursor.execute(
            """
            INSERT INTO law_articles (
                article_id, law_code, law_name, chapter, section,
                article_number, title, content, full_text, effective_date,
                source_url, word_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                art["article_id"],
                art["law_code"],
                art["law_name"],
                art.get("chapter", ""),
                art.get("section", ""),
                art["article_number"],
                art["title"],
                art["content"],
                full_text,
                art.get("effective_date", ""),
                "https://thuvienphapluat.vn",
                word_count
            )
        )

        # Cập nhật vào law_corpus_fts
        cursor.execute(
            """
            INSERT INTO law_corpus_fts (
                doc_id, doc_type, law_code, article_number, title, content
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                art["article_id"],
                "STATUTORY",
                art["law_code"],
                art["article_number"],
                art["title"],
                art["content"]
            )
        )
        added_count += 1

    conn.commit()

    # Kiểm tra số lượng sau khi nạp
    cursor.execute("SELECT count(*) FROM law_articles")
    total_articles = cursor.fetchone()[0]
    cursor.execute("SELECT count(*) FROM law_corpus_fts")
    total_fts = cursor.fetchone()[0]

    conn.close()

    print(f"[OK] Added: {added_count}, Skipped (Already existed): {skipped_count}")
    print(f"[STATUS] Total law_articles: {total_articles}")
    print(f"[STATUS] Total law_corpus_fts: {total_fts}")
    return total_articles, total_fts


def main():
    print("=" * 60)
    print("EXPANDING LEGAL CORPUS (MILESTONE 1)")
    print("=" * 60)

    # 1. Cập nhật Primary DB
    total_articles, total_fts = expand_database(PRIMARY_DB_PATH)

    # 2. Đồng bộ sang Replica DB
    if REPLICA_DB_PATH.parent.exists():
        print(f"Syncing to replica: {REPLICA_DB_PATH}")
        shutil.copy2(str(PRIMARY_DB_PATH), str(REPLICA_DB_PATH))
        print("[OK] Replica synchronized.")

    print("=" * 60)
    print("LEGAL CORPUS EXPANSION COMPLETED SUCCESSFULLY")
    print("=" * 60)


if __name__ == "__main__":
    main()
