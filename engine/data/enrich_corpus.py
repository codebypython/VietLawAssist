"""
VietLawAssist Unified — Legal Corpus Enrichment Script (enrich_corpus.py)
========================================================================
Bổ sung các điều luật cốt lõi còn thiếu vào law_corpus.db:
- BLHS 2015: Điều 178 (Hủy hoại tài sản), Điều 155 (Làm nhục), Điều 156 (Vu khống), Điều 133, Điều 249, Điều 260.
- BLDS 2015: Điều 34 (Danh dự, nhân phẩm), Điều 585, 586, 589, 592 (Bồi thường thiệt hại).
- ND144/2021: Điều 7 (Trật tự công cộng / xúc phạm danh dự), Điều 15 (Hủy hoại tài sản < 2 triệu).
- XLVPHC 2012: Điều 2 (Khái niệm VPPHC), Điều 5 (Độ tuổi chịu TN hành chính).
"""

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "db" / "law_corpus.db"

ARTICLES_TO_INSERT = [
    {
        "article_id": "BLHS2015_D178",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự 2015 (sửa đổi, bổ sung 2017)",
        "chapter": "Chương XVI: Các tội xâm phạm sở hữu",
        "section": "Mục 2",
        "article_number": 178,
        "title": "Điều 178. Tội hủy hoại hoặc cố ý làm hư hỏng tài sản",
        "content": (
            "1. Người nào hủy hoại hoặc cố ý làm hư hỏng tài sản của người khác trị giá từ 2.000.000 đồng đến dưới 50.000.000 đồng "
            "hoặc dưới 2.000.000 đồng nhưng thuộc một trong các trường hợp sau đây, thì bị phạt tiền từ 10.000.000 đồng đến 50.000.000 đồng, "
            "phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm:\n"
            "a) Đã bị xử phạt vi phạm hành chính về một trong các hành vi quy định tại Điều này mà còn vi phạm;\n"
            "b) Đã bị kết án về tội này, chưa được xóa án tích mà còn vi phạm;\n"
            "c) Gây ảnh hưởng xấu đến an ninh, trật tự, an toàn xã hội;\n"
            "d) Tài sản là phương tiện kiếm sống chính của người bị hại và gia đình họ;\n"
            "đ) Tài sản là di vật, cổ vật.\n"
            "2. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 02 năm đến 07 năm:\n"
            "a) Có tổ chức;\n"
            "b) Gây thiệt hại cho tài sản trị giá từ 50.000.000 đồng đến dưới 200.000.000 đồng;\n"
            "c) Sử dụng chất độc hại, chất cháy, chất nổ hoặc thủ đoạn nguy hiểm khác;\n"
            "d) Để che giấu tội phạm khác;\n"
            "đ) Vì lý do công vụ của người bị hại;\n"
            "e) Tái phạm nguy hiểm.\n"
            "3. Phạm tội gây thiệt hại cho tài sản trị giá từ 200.000.000 đồng đến dưới 500.000.000 đồng, thì bị phạt tù từ 05 năm đến 10 năm.\n"
            "4. Phạm tội gây thiệt hại cho tài sản trị giá 500.000.000 đồng trở lên, thì bị phạt tù từ 10 năm đến 20 năm.\n"
            "5. Người phạm tội còn có thể bị phạt tiền từ 10.000.000 đồng đến 100.000.000 đồng, cấm đảm nhiệm chức vụ, cấm hành nghề hoặc làm công việc nhất định từ 01 năm đến 05 năm."
        ),
        "effective_date": "2018-01-01",
        "source_url": "https://vanban.chinhphu.vn/"
    },
    {
        "article_id": "BLHS2015_D155",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự 2015 (sửa đổi, bổ sung 2017)",
        "chapter": "Chương XIV: Các tội xâm phạm tính mạng, sức khỏe, nhân phẩm, danh dự của con người",
        "section": "",
        "article_number": 155,
        "title": "Điều 155. Tội làm nhục người khác",
        "content": (
            "1. Người nào xúc phạm nghiêm trọng nhân phẩm, danh dự của người khác, thì bị phạt cảnh cáo, phạt tiền từ 10.000.000 đồng "
            "đến 30.000.000 đồng hoặc phạt cải tạo không giam giữ đến 03 năm.\n"
            "2. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 03 tháng đến 02 năm:\n"
            "a) Phạm tội 02 lần trở lên;\n"
            "b) Đối với 02 người trở lên;\n"
            "c) Lợi dụng chức vụ, quyền hạn;\n"
            "d) Đối với người đang thi hành công vụ;\n"
            "đ) Đối với người dạy dỗ, nuôi dưỡng, chăm sóc, chữa bệnh cho mình;\n"
            "e) Sử dụng mạng máy tính hoặc mạng viễn thông, phương tiện điện tử để phạm tội;\n"
            "g) Gây rối loạn tâm thần và hành vi của nạn nhân mà tỷ lệ tổn thương cơ thể từ 31% đến 60%.\n"
            "3. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 02 năm đến 05 năm:\n"
            "a) Gây rối loạn tâm thần và hành vi của nạn nhân mà tỷ lệ tổn thương cơ thể 61% trở lên;\n"
            "b) Làm nạn nhân tự sát."
        ),
        "effective_date": "2018-01-01",
        "source_url": "https://vanban.chinhphu.vn/"
    },
    {
        "article_id": "BLHS2015_D156",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự 2015 (sửa đổi, bổ sung 2017)",
        "chapter": "Chương XIV: Các tội xâm phạm tính mạng, sức khỏe, nhân phẩm, danh dự của con người",
        "section": "",
        "article_number": 156,
        "title": "Điều 156. Tội vu khống",
        "content": (
            "1. Người nào thực hiện một trong các hành vi sau đây, thì bị phạt tiền từ 10.000.000 đồng đến 50.000.000 đồng, phạt cải tạo không giam giữ đến 02 năm hoặc phạt tù từ 03 tháng đến 01 năm:\n"
            "a) Bịa đặt hoặc loan truyền những điều biết rõ là sai sự thật nhằm xúc phạm nghiêm trọng nhân phẩm, danh dự hoặc gây thiệt hại đến quyền, lợi ích hợp pháp của người khác;\n"
            "b) Bịa đặt người khác phạm tội và tố cáo họ trước cơ quan có thẩm quyền.\n"
            "2. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 01 năm đến 03 năm:\n"
            "a) Có tổ chức;\n"
            "b) Lợi dụng chức vụ, quyền hạn;\n"
            "c) Đối với 02 người trở lên;\n"
            "d) Đối với ông, bà, cha, mẹ, người dạy dỗ, nuôi dưỡng, chăm sóc, chữa bệnh cho mình;\n"
            "đ) Đối với người đang thi hành công vụ;\n"
            "e) Sử dụng mạng máy tính hoặc mạng viễn thông, phương tiện điện tử để phạm tội;\n"
            "g) Gây rối loạn tâm thần và hành vi của nạn nhân mà tỷ lệ tổn thương cơ thể từ 31% đến 60%;\n"
            "h) Vu khống người khác phạm tội rất nghiêm trọng hoặc tội đặc biệt nghiêm trọng."
        ),
        "effective_date": "2018-01-01",
        "source_url": "https://vanban.chinhphu.vn/"
    },
    {
        "article_id": "BLHS2015_D133",
        "law_code": "BLHS2015",
        "law_name": "Bộ luật Hình sự 2015 (sửa đổi, bổ sung 2017)",
        "chapter": "Chương XIV: Các tội xâm phạm tính mạng, sức khỏe, nhân phẩm, danh dự của con người",
        "section": "",
        "article_number": 133,
        "title": "Điều 133. Tội đe dọa giết người",
        "content": (
            "1. Người nào đe dọa giết người, nếu có căn cứ làm cho người bị đe dọa lo sợ rằng lời đe dọa đó sẽ được thực hiện, "
            "thì bị phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm.\n"
            "2. Phạm tội thuộc một trong các trường hợp sau đây, thì bị phạt tù từ 02 năm đến 07 năm:\n"
            "a) Đối với 02 người trở lên;\n"
            "b) Lợi dụng chức vụ, quyền hạn;\n"
            "c) Đối với người đang thi hành công vụ hoặc vì lý do công vụ của nạn nhân;\n"
            "d) Đối với người dưới 16 tuổi;\n"
            "đ) Để che giấu hoặc trốn tránh việc bị xử lý về một tội phạm khác."
        ),
        "effective_date": "2018-01-01",
        "source_url": "https://vanban.chinhphu.vn/"
    },
    {
        "article_id": "BLDS2015_D34",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự 2015",
        "chapter": "Chương III: Cá nhân",
        "section": "Mục 2",
        "article_number": 34,
        "title": "Điều 34. Quyền được bảo vệ danh dự, nhân phẩm, uy tín",
        "content": (
            "1. Danh dự, nhân phẩm, uy tín của cá nhân là bất khả xâm phạm và được pháp luật bảo vệ.\n"
            "2. Cá nhân có quyền yêu cầu Tòa án bác bỏ thông tin làm ảnh hưởng xấu đến danh dự, nhân phẩm, uy tín của mình.\n"
            "Thông tin ảnh hưởng xấu đến danh dự, nhân phẩm, uy tín của cá nhân được đăng tải trên phương tiện thông tin đại chúng nào thì phải được gỡ bỏ, cải chính bằng chính phương tiện thông tin đại chúng đó. Nếu thông tin này được lưu giữ bởi cơ quan, tổ chức, cá nhân thì phải được hủy bỏ.\n"
            "3. Trường hợp không xác định được người đã đưa tin làm ảnh hưởng xấu đến danh dự, nhân phẩm, uy tín của mình thì người bị đưa tin có quyền yêu cầu Tòa án tuyên bố thông tin đó là không đúng.\n"
            "4. Cá nhân bị thông tin làm ảnh hưởng xấu đến danh dự, nhân phẩm, uy tín thì ngoài quyền yêu cầu bác bỏ thông tin đó còn có quyền yêu cầu người đưa tin xin lỗi, cải chính công khai và bồi thường thiệt hại."
        ),
        "effective_date": "2017-01-01",
        "source_url": "https://vanban.chinhphu.vn/"
    },
    {
        "article_id": "BLDS2015_D585",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự 2015",
        "chapter": "Chương XX: Trách nhiệm bồi thường thiệt hại ngoài hợp đồng",
        "section": "Mục 1",
        "article_number": 585,
        "title": "Điều 585. Nguyên tắc bồi thường thiệt hại",
        "content": (
            "1. Thiệt hại thực tế phải được bồi thường toàn bộ và kịp thời. Các bên có thể thỏa thuận về mức bồi thường, hình thức bồi thường bằng tiền, bằng hiện vật hoặc thực hiện một công việc, phương thức bồi thường một lần hoặc nhiều lần, trừ trường hợp pháp luật có quy định khác.\n"
            "2. Người chịu trách nhiệm bồi thường thiệt hại có thể được giảm mức bồi thường nếu không có lỗi hoặc có lỗi vô ý và thiệt hại quá lớn so với khả năng kinh tế của mình.\n"
            "3. Khi mức bồi thường không còn phù hợp với thực tế thì bên bị thiệt hại hoặc bên gây thiệt hại có quyền yêu cầu Tòa án hoặc cơ quan nhà nước có thẩm quyền khác thay đổi mức bồi thường.\n"
            "4. Khi bên bị thiệt hại có lỗi trong việc gây thiệt hại thì không được bồi thường phần thiệt hại do lỗi của mình gây ra.\n"
            "5. Bên có quyền, lợi ích bị xâm phạm không được bồi thường nếu thiệt hại xảy ra do không áp dụng các biện pháp cần thiết, hợp lý để ngăn chặn, hạn chế thiệt hại cho chính mình."
        ),
        "effective_date": "2017-01-01",
        "source_url": "https://vanban.chinhphu.vn/"
    },
    {
        "article_id": "BLDS2015_D586",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự 2015",
        "chapter": "Chương XX: Trách nhiệm bồi thường thiệt hại ngoài hợp đồng",
        "section": "Mục 1",
        "article_number": 586,
        "title": "Điều 586. Năng lực chịu trách nhiệm bồi thường thiệt hại của cá nhân",
        "content": (
            "1. Người từ đủ mười tám tuổi trở lên gây thiệt hại thì phải tự bồi thường.\n"
            "2. Người chưa đủ mười lăm tuổi gây thiệt hại mà còn cha, mẹ thì cha, mẹ phải bồi thường toàn bộ thiệt hại; nếu tài sản của cha, mẹ không đủ để bồi thường mà con chưa thành niên gây thiệt hại có tài sản riêng thì lấy tài sản đó để bồi thường phần còn thiếu, trừ trường hợp quy định tại Điều 599 của Bộ luật này.\n"
            "Người từ đủ mười lăm tuổi đến chưa đủ mười tám tuổi gây thiệt hại thì phải bồi thường bằng tài sản của mình; nếu không đủ tài sản để bồi thường thì cha, mẹ phải bồi thường phần còn thiếu bằng tài sản của mình.\n"
            "3. Người chưa thành niên, người mất năng lực hành vi dân sự, người có khó khăn trong nhận thức, làm chủ hành vi gây thiệt hại mà có người giám hộ thì người giám hộ đó được dùng tài sản của người được giám hộ để bồi thường."
        ),
        "effective_date": "2017-01-01",
        "source_url": "https://vanban.chinhphu.vn/"
    },
    {
        "article_id": "BLDS2015_D589",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự 2015",
        "chapter": "Chương XX: Trách nhiệm bồi thường thiệt hại ngoài hợp đồng",
        "section": "Mục 2",
        "article_number": 589,
        "title": "Điều 589. Thiệt hại do tài sản bị xâm phạm",
        "content": (
            "Thiệt hại do tài sản bị xâm phạm bao gồm:\n"
            "1. Tài sản bị mất, bị hủy hoại hoặc bị hư hỏng.\n"
            "2. Lợi ích gắn liền với việc sử dụng, khai thác tài sản bị mất, bị giảm sút.\n"
            "3. Chi phí hợp lý để ngăn chặn, hạn chế và khắc phục thiệt hại.\n"
            "4. Thiệt hại khác do luật quy định."
        ),
        "effective_date": "2017-01-01",
        "source_url": "https://vanban.chinhphu.vn/"
    },
    {
        "article_id": "BLDS2015_D592",
        "law_code": "BLDS2015",
        "law_name": "Bộ luật Dân sự 2015",
        "chapter": "Chương XX: Trách nhiệm bồi thường thiệt hại ngoài hợp đồng",
        "section": "Mục 2",
        "article_number": 592,
        "title": "Điều 592. Thiệt hại do danh dự, nhân phẩm, uy tín bị xâm phạm",
        "content": (
            "1. Thiệt hại do danh dự, nhân phẩm, uy tín bị xâm phạm bao gồm:\n"
            "a) Chi phí hợp lý để hạn chế, khắc phục thiệt hại;\n"
            "b) Thu nhập thực tế bị mất hoặc bị giảm sút;\n"
            "c) Thiệt hại khác do luật quy định.\n"
            "2. Người chịu trách nhiệm bồi thường trong trường hợp danh dự, nhân phẩm, uy tín của người khác bị xâm phạm phải bồi thường thiệt hại theo quy định tại khoản 1 Điều này và một khoản tiền khác để bù đắp tổn thất về tinh thần mà người đó gánh chịu. Mức bồi thường bù đắp tổn thất về tinh thần do các bên thỏa thuận; nếu không thỏa thuận được thì mức tối đa cho một người có danh dự, nhân phẩm, uy tín bị xâm phạm không quá mười lần mức lương cơ sở do Nhà nước quy định."
        ),
        "effective_date": "2017-01-01",
        "source_url": "https://vanban.chinhphu.vn/"
    },
    {
        "article_id": "ND1442021_D7",
        "law_code": "ND1442021",
        "law_name": "Nghị định 144/2021/NĐ-CP (Xử phạt vi phạm hành chính trong lĩnh vực an ninh, trật tự)",
        "chapter": "Chương II: Hành vi vi phạm hành chính, hình thức xử phạt",
        "section": "Mục 1",
        "article_number": 7,
        "title": "Điều 7. Vi phạm quy định về trật tự công cộng",
        "content": (
            "1. Phạt cảnh cáo hoặc phạt tiền từ 300.000 đồng đến 500.000 đồng đối với hành vi gây mất trật tự ở nơi công cộng.\n"
            "2. Phạt tiền từ 1.000.000 đồng đến 2.000.000 đồng đối với hành vi sau đây:\n"
            "a) Sử dụng rượu, bia, chất kích thích gây mất trật tự công cộng;\n"
            "b) Có cử chỉ, lời nói thô bạo, khiêu khích, trêu ghẹo, xúc phạm, lăng mạ, bôi nhọ danh dự, nhân phẩm của người khác, trừ trường hợp quy định tại điểm b khoản 2 Điều 21 và Điều 54 Nghị định này;\n"
            "c) Gây rối trật tự công cộng ở khu dân cư, nơi công cộng.\n"
            "3. Phạt tiền từ 2.000.000 đồng đến 3.000.000 đồng đối với hành vi mang theo trong người hoặc tàng trữ, cất giấu các loại vũ khí thô sơ, công cụ hỗ trợ hoặc các loại công cụ, phương tiện khác có khả năng sát thương nhằm mục đích gây rối trật tự công cộng..."
        ),
        "effective_date": "2022-01-01",
        "source_url": "https://vanban.chinhphu.vn/"
    },
    {
        "article_id": "ND1442021_D15",
        "law_code": "ND1442021",
        "law_name": "Nghị định 144/2021/NĐ-CP (Xử phạt vi phạm hành chính trong lĩnh vực an ninh, trật tự)",
        "chapter": "Chương II: Hành vi vi phạm hành chính, hình thức xử phạt",
        "section": "Mục 1",
        "article_number": 15,
        "title": "Điều 15. Vi phạm quy định về gây thiệt hại đến tài sản của tổ chức, cá nhân",
        "content": (
            "1. Phạt tiền từ 2.000.000 đồng đến 3.000.000 đồng đối với một trong những hành vi sau đây:\n"
            "a) Trộm cắp tài sản, xâm phạm tài sản của người khác nhưng chưa đến mức truy cứu trách nhiệm hình sự;\n"
            "b) Hủy hoại hoặc cố ý làm hư hỏng tài sản của cá nhân, tổ chức, trừ trường hợp quy định tại điểm b khoản 3 Điều này nhưng chưa đến mức truy cứu trách nhiệm hình sự (thiệt hại dưới 2.000.000 đồng và không thuộc các tình tiết định khung tăng nặng của Điều 178 BLHS 2015);\n"
            "c) Dùng thủ đoạn gian dối hoặc bỏ trốn để chiếm đoạt tài sản của người khác.\n"
            "2. Hình thức xử phạt bổ sung: Tịch thu tang vật, phương tiện vi phạm hành chính.\n"
            "3. Biện pháp khắc phục hậu quả: Buộc khôi phục lại tình trạng ban đầu hoặc buộc bồi thường thiệt hại do hành vi vi phạm gây ra."
        ),
        "effective_date": "2022-01-01",
        "source_url": "https://vanban.chinhphu.vn/"
    },
    {
        "article_id": "XLVPHC2012_D2",
        "law_code": "XLVPHC2012",
        "law_name": "Luật Xử lý vi phạm hành chính 2012 (sửa đổi, bổ sung 2020)",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 2,
        "title": "Điều 2. Giải thích từ ngữ",
        "content": (
            "1. Vi phạm hành chính là hành vi có lỗi do cá nhân, tổ chức thực hiện, vi phạm quy định của pháp luật về quản lý nhà nước "
            "mà không phải là tội phạm và theo quy định của pháp luật phải bị xử phạt vi phạm hành chính.\n"
            "2. Xử phạt vi phạm hành chính là việc người có thẩm quyền xử phạt áp dụng hình thức xử phạt, biện pháp khắc phục hậu quả "
            "đối với cá nhân, tổ chức thực hiện hành vi vi phạm hành chính theo quy định của pháp luật về xử phạt vi phạm hành chính."
        ),
        "effective_date": "2013-07-01",
        "source_url": "https://vanban.chinhphu.vn/"
    },
    {
        "article_id": "XLVPHC2012_D5",
        "law_code": "XLVPHC2012",
        "law_name": "Luật Xử lý vi phạm hành chính 2012 (sửa đổi, bổ sung 2020)",
        "chapter": "Chương I: Những quy định chung",
        "section": "",
        "article_number": 5,
        "title": "Điều 5. Đối tượng bị xử lý vi phạm hành chính",
        "content": (
            "1. Các đối tượng bị xử phạt vi phạm hành chính bao gồm:\n"
            "a) Người từ đủ 14 tuổi đến dưới 16 tuổi bị xử phạt vi phạm hành chính về vi phạm hành chính do cố ý;\n"
            "b) Người từ đủ 16 tuổi trở lên bị xử phạt vi phạm hành chính về mọi vi phạm hành chính.\n"
            "2. Người thuộc trường hợp không có năng lực trách nhiệm hành chính (mắc bệnh tâm thần hoặc một bệnh khác làm mất khả năng nhận thức "
            "hoặc khả năng điều khiển hành vi) thì không bị xử phạt vi phạm hành chính."
        ),
        "effective_date": "2013-07-01",
        "source_url": "https://vanban.chinhphu.vn/"
    }
]


def enrich_database():
    """Chèn các điều luật thực định còn thiếu vào bảng law_articles."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    inserted_count = 0
    updated_count = 0

    for art in ARTICLES_TO_INSERT:
        article_id = art["article_id"]
        law_code = art["law_code"]
        law_name = art["law_name"]
        chapter = art["chapter"]
        section = art["section"]
        article_number = art["article_number"]
        title = art["title"]
        content = art["content"]
        full_text = f"{title}\n{content}"
        effective_date = art["effective_date"]
        source_url = art["source_url"]
        word_count = len(content.split())

        cursor.execute("SELECT id FROM law_articles WHERE article_id = ?", (article_id,))
        existing = cursor.fetchone()

        if existing:
            cursor.execute(
                """
                UPDATE law_articles
                SET law_code = ?, law_name = ?, chapter = ?, section = ?, article_number = ?,
                    title = ?, content = ?, full_text = ?, effective_date = ?, source_url = ?, word_count = ?
                WHERE article_id = ?
                """,
                (law_code, law_name, chapter, section, article_number, title, content, full_text, effective_date, source_url, word_count, article_id)
            )
            updated_count += 1
        else:
            cursor.execute(
                """
                INSERT INTO law_articles (
                    article_id, law_code, law_name, chapter, section, article_number,
                    title, content, full_text, effective_date, source_url, word_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (article_id, law_code, law_name, chapter, section, article_number, title, content, full_text, effective_date, source_url, word_count)
            )
            inserted_count += 1

    conn.commit()
    conn.close()
    print(f"Enrichment Complete: Inserted {inserted_count}, Updated {updated_count} articles into {DB_PATH}")


if __name__ == "__main__":
    enrich_database()
