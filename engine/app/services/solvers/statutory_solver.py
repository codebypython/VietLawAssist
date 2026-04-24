"""
VietLawAssist Unified — Statutory Legal Solver (statutory_solver.py)
===================================================================
Động cơ suy luận quy chuẩn Barem Điểm 10/10 Khoa CNTT — ĐHBK Đà Nẵng:
- Dạng TRUE_FALSE: Giải quyết các nhận định Đúng/Sai đa câu và đơn câu dựa trên Dynamic RAG Synthesis.
- Dạng THEORY_CONCEPT: So sánh các chế định, hình thức lỗi, thực hiện pháp luật.
- Dạng SITUATION_VPPL: Bóc tách tình huống 3 phần chuẩn sư phạm động (4 dấu hiệu -> 4 mặt -> Ngành luật)
  loại bỏ hoàn toàn mock fallback tĩnh và tên nhân vật gán cứng.
"""

import re
import sqlite3
from typing import Optional
from engine.app.core.database import get_database_path
from engine.app.core.query_preprocessor import query_preprocessor
from engine.app.services.hybrid_retrieval import hybrid_retriever
from engine.app.services.textbook_service import textbook_service

UPPER_VN = "A-ZÀÁẢÃẠÂẦẤẨẪẬĂẰẮẲẴẶÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴĐ"
LOWER_VN = "a-zàáảãạâầấẩẫậăằắẳẵặèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ"
SUBJECT_PREFIX_RX = (
    r"(?:Tổng\s+giám\s+đốc|tổng\s+giám\s+đốc|Phó\s+giám\s+đốc|phó\s+giám\s+đốc|"
    r"Kế\s+toán\s+trưởng|kế\s+toán\s+trưởng|Trưởng\s+phòng|trưởng\s+phòng|"
    r"Chủ\s+tịch|chủ\s+tịch|Quản\s+lý|quản\s+lý|Thanh\s+tra\s+viên|thanh\s+tra\s+viên|"
    r"Chiến\s+sĩ|chiến\s+sĩ|Chủ\s+doanh\s+nghiệp|chủ\s+doanh\s+nghiệp|"
    r"Chủ\s+cửa\s+hàng|chủ\s+cửa\s+hàng|Chủ\s+cơ\s+sở|chủ\s+cơ\s+sở|"
    r"Chủ\s+hộ|chủ\s+hộ|Chủ\s+quán|chủ\s+quán|"
    r"Bác\s+sĩ|bác\s+sĩ|Tài\s+xế|tài\s+xế|Lái\s+xe|lái\s+xe|Sinh\s+viên|sinh\s+viên|"
    r"Nhân\s+viên|nhân\s+viên|Giám\s+đốc|giám\s+đốc|Công\s+nhân|công\s+nhân|Kỹ\s+sư|kỹ\s+sư|"
    r"Học\s+sinh|học\s+sinh|Cán\s+bộ|cán\s+bộ|"
    r"Bà|bà|Ông|ông|Anh|anh|Chị|chị|Cô|cô|Chú|chú|Bác|bác|Cháu|cháu|Em|em|con\s+là)"
)

LAW_FULL_NAMES = {
    "BLHS2015": "Bộ luật Hình sự năm 2015",
    "BLDS2015": "Bộ luật Dân sự năm 2015",
    "BLLD2019": "Bộ luật Lao động năm 2019",
    "HNGD2014": "Luật Hôn nhân và Gia đình năm 2014",
    "HP2013": "Hiến pháp năm 2013",
    "LDD2013": "Luật Đất đai năm 2013",
    "VBQPPL2015": "Luật Ban hành văn bản quy phạm pháp luật năm 2015",
    "XLVPHC2012": "Luật Xử lý vi phạm hành chính năm 2012",
    "ND1442021": "Nghị định 144/2021/NĐ-CP",
    "PCTN2018": "Luật Phòng, chống tham nhũng năm 2018",
    "GIAO_TRINH_PLDC": "Giáo trình Pháp luật Đại cương",
    "GIAO_TRINH_CHUNK": "Giáo trình Pháp luật Đại cương",
}

FAULT_CATALOG = {
    "DIRECT_INTENT": {
        "name": "Lỗi cố ý trực tiếp",
        "statute": "Khoản 1 Điều 10 Bộ luật Hình sự năm 2015",
        "group": "cố ý",
        "ly_tri": "Nhận thức rõ hành vi của mình là nguy hiểm cho xã hội, trái pháp luật và thấy trước hậu quả của hành vi đó tất yếu hoặc có thể xảy ra.",
        "y_chi": "Chủ thể **MONG MUỐN** hậu quả nguy hại cho xã hội phát sinh trên thực tế.",
        "attitude": "Hậu quả thiệt hại là mục đích trực tiếp mà chủ thể hướng tới khi thực hiện hành vi.",
        "example": (
            "Do mâu thuẫn thù tức với anh B, anh A chuẩn bị sẵn dao nhọn phục kích và đâm thẳng vào vùng ngực của anh B làm anh B tử vong. "
            "Về lý trí: A nhận thức rõ hành vi đâm vào vùng hiểm yếu là nguy hiểm chết người và thấy trước B sẽ tử vong. "
            "Về ý chí: A hoàn toàn mong muốn hậu quả tử vong xảy ra (Khoản 1 Điều 10 Bộ luật Hình sự năm 2015)."
        ),
    },
    "INDIRECT_INTENT": {
        "name": "Lỗi cố ý gián tiếp",
        "statute": "Khoản 2 Điều 10 Bộ luật Hình sự năm 2015",
        "group": "cố ý",
        "ly_tri": "Nhận thức rõ hành vi của mình là nguy hiểm cho xã hội, trái pháp luật và thấy trước hậu quả nguy hại có thể xảy ra.",
        "y_chi": "Chủ thể tuy **KHÔNG MONG MUỐN** hậu quả xảy ra, nhưng có ý thức **ĐỂ MẶC** (bỏ mặc, chấp nhận rủi ro) cho hậu quả nguy hại phát sinh.",
        "attitude": "Theo đuổi mục đích khác của cá nhân nhưng thờ ơ, bất chấp hậu quả thiệt hại xảy đến cho xã hội.",
        "example": (
            "Ông X giăng dây điện trần 220V quanh hàng rào vườn cây sát lối đi chung để chống trộm mà không có biển cảnh báo hay người canh gác, làm người đi đường chạm phải tử vong. "
            "Về lý trí: Ông X nhận thức rõ điện 220V gây nguy hiểm chết người và thấy trước hậu quả chết người có thể xảy ra. "
            "Về ý chí: Ông X không mong muốn ai chết nhưng có ý thức bỏ mặc hậu quả xảy ra (Khoản 2 Điều 10 Bộ luật Hình sự năm 2015)."
        ),
    },
    "OVERCONFIDENT_NEGLIGENCE": {
        "name": "Lỗi vô ý vì quá tự tin",
        "statute": "Khoản 1 Điều 11 Bộ luật Hình sự năm 2015",
        "group": "vô ý",
        "ly_tri": "Thấy trước hành vi của mình có thể gây ra hậu quả nguy hại cho xã hội.",
        "y_chi": "Chủ thể **KHÔNG MONG MUỐN** hậu quả xảy ra và **CHỦ QUAN CHO RẰNG** hậu quả đó sẽ không xảy ra hoặc bản thân có thể ngăn ngừa được (nhưng thực tế không ngăn ngừa được).",
        "attitude": "Loại trừ hậu quả trong ý thức dựa trên sự tự tin quá mức thiếu căn cứ chắc chắn vào tay nghề, kinh nghiệm hoặc hoàn cảnh.",
        "example": (
            "Anh K điều khiển xe ô tô phóng nhanh vượt ẩu qua ngã tư vì quá tự tin vào tay lái lâu năm của mình có thể xử lý kịp, nhưng đã va chạm làm người đi đường bị thương nặng. "
            "Về lý trí: K thấy trước việc vượt ẩu có thể gây tai nạn. "
            "Về ý chí: K không mong muốn tai nạn xảy ra và tin rằng mình tránh được, không hề để mặc hậu quả (Khoản 1 Điều 11 Bộ luật Hình sự năm 2015)."
        ),
    },
    "CARELESS_NEGLIGENCE": {
        "name": "Lỗi vô ý do cẩu thả",
        "statute": "Khoản 2 Điều 11 Bộ luật Hình sự năm 2015",
        "group": "vô ý",
        "ly_tri": "Chủ thể **KHÔNG THẤY TRƯỚC** hành vi của mình có thể gây ra hậu quả nguy hại cho xã hội, mặc dù theo quy tắc an toàn/nghĩa vụ pháp lý **PHẢI THẤY TRƯỚC VÀ CÓ THỂ THẤY TRƯỚC** hậu quả đó.",
        "y_chi": "Hoàn toàn không mong muốn và cũng không có ý thức chấp nhận hay để mặc cho hậu quả thiệt hại xảy ra.",
        "attitude": "Xuất phát từ sự lơ là, bất cẩn, thiếu tập trung, vi phạm nghĩa vụ chú ý cần thiết.",
        "example": (
            "Nhân viên kỹ thuật M khi dọn vật liệu trên tầng cao đã bất cẩn đẩy thanh sắt rơi xuống ngõ chung mà không quan sát phía dưới làm người đi đường bị thương nặng. "
            "Về lý trí: M không thấy trước hậu quả lúc đó do cẩu thả, dù buộc phải thấy trước và có thể thấy trước. "
            "Về ý chí: M hoàn toàn không mong muốn hậu quả xảy ra (Khoản 2 Điều 11 Bộ luật Hình sự năm 2015)."
        ),
    },
}


class StatutorySolver:
    """Bộ giải thuật luật thực định và lý luận nhà nước & pháp luật."""

    @classmethod
    def solve_true_false(cls, query: str) -> str:
        """Giải quyết câu hỏi nhận định Đúng/Sai theo chuẩn Barem DUT."""
        # 1. Phát hiện các câu hỏi con được đánh số (1., 2., 3., 4., 5...)
        sub_items = re.findall(r"(?:^|\n)\s*(\d+)[\.\)]\s*(.+?)(?=(?:\n\s*\d+[\.\)])|\Z)", query, re.DOTALL)

        if len(sub_items) >= 2:
            return cls._solve_multi_true_false(sub_items)
        else:
            return cls._solve_single_true_false(query)

    @classmethod
    def _match_canonical_legal_traps(cls, text_lower: str) -> Optional[tuple[str, str, str, str]]:
        """Đối chiếu các nguyên lý lý luận và quy phạm thực định cốt lõi trong Giáo trình PLDC & BLDS/BLHS."""
        # 1. Cấu thành hình thức vs vật chất: hậu quả/thiệt hại vật chất thực tế trong mặt khách quan VPPL
        if (
            any(k in text_lower for k in ["thiệt hại thực tế", "thiệt hại vật chất", "hậu quả thiệt hại"])
            and any(k in text_lower for k in ["khách quan", "bắt buộc", "mọi hành vi vi phạm pháp luật", "mọi vi phạm pháp luật"])
        ):
            return (
                "SAI.",
                "Lý luận chung về Mặt khách quan của Vi phạm pháp luật (Giáo trình Pháp luật Đại cương ĐHBK Đà Nẵng).",
                (
                    "Trong mặt khách quan của vi phạm pháp luật, chỉ có 'hành vi trái pháp luật' là dấu hiệu bắt buộc đối với mọi vi phạm pháp luật. "
                    "Hậu quả nguy hiểm cho xã hội (thiệt hại thực tế) và mối quan hệ nhân quả chỉ bắt buộc đối với các vi phạm có cấu thành vật chất; "
                    "đối với các vi phạm có cấu thành hình thức, chỉ cần chủ thể thực hiện hành vi trái pháp luật bị cấm là vi phạm đã hoàn thành."
                ),
                (
                    "Hành vi vượt đèn đỏ khi tham gia giao thông hoặc hành vi tàng trữ trái phép chất ma túy (Điều 249 Bộ luật Hình sự 2015) "
                    "có cấu thành hình thức, cấu thành vi phạm ngay khi thực hiện hành vi trái pháp luật dù chưa gây thiệt hại vật chất thực tế."
                ),
            )

        # 2. Bốn hình thức thực hiện pháp luật (tuân thủ, thi hành, sử dụng)
        if any(k in text_lower for k in ["tuân thủ", "thi hành", "sử dụng"]) and "không hành động" in text_lower and any(
            w in text_lower for w in ["đều", "cả ba", "mọi"]
        ):
            return (
                "SAI.",
                "Lý luận về Bốn hình thức thực hiện pháp luật (Giáo trình Pháp luật Đại cương — Chương 3).",
                (
                    "Ba hình thức thực hiện pháp luật có dạng thức xử sự khác nhau:\n"
                    "- Tuân thủ pháp luật: Kiềm chế không làm điều pháp luật cấm dưới dạng KHÔNG HÀNH ĐỘNG.\n"
                    "- Thi hành (chấp hành) pháp luật: Thực hiện nghĩa vụ pháp lý bằng HÀNH ĐỘNG tích cực.\n"
                    "- Sử dụng pháp luật: Thực hiện quyền chủ thể dưới dạng HÀNH ĐỘNG hoặc KHÔNG HÀNH ĐỘNG tùy ý chí chủ thể.\n"
                    "Do đó, nhận định cho rằng tất cả đều thực hiện dưới dạng không hành động là sai."
                ),
                "Công dân chủ động nộp thuế đúng hạn là hình thức Thi hành pháp luật bằng hành động tích cực, không phải không hành động.",
            )

        # 3. Hình thức chính thể quân chủ (tuyệt đối vs hạn chế)
        if "quân chủ" in text_lower and any(k in text_lower for k in ["vô hạn", "tuyệt đối"]) and "hạn chế" not in text_lower:
            return (
                "SAI.",
                "Lý luận về Hình thức chính thể nhà nước (Giáo trình Pháp luật Đại cương — Chương 1).",
                (
                    "Hình thức chính thể quân chủ gồm hai biến dạng cơ bản:\n"
                    "- Quân chủ tuyệt đối (chuyên chế): Quyền lực của người đứng đầu nhà nước là vô hạn.\n"
                    "- Quân chủ hạn chế (quân chủ lập hiến / đại nghị): Quyền lực của nguyên thủ bị giới hạn bởi Hiến pháp và Nghị viện."
                ),
                "Tại Vương quốc Anh, Nhật Bản, Thụy Điển, quyền lực của Nhà vua/Nhật hoàng bị hạn chế bởi Hiến pháp và Nghị viện (quân chủ lập hiến).",
            )

        # 3b. Ontology Lý luận Nhà nước: Hình thức chính thể (Quân chủ / Cộng hòa) vs Kiểu nhà nước
        core_prop_lower = (query_preprocessor.extract_core_proposition(text_lower) or text_lower).lower()
        if (
            "quân chủ" in core_prop_lower
            and "cộng hòa" in core_prop_lower
            and "kiểu nhà nước" in core_prop_lower
            and any(v in core_prop_lower for v in ["đổi", "thay đổi", "chuyển", "biến đổi", "khác"])
        ):
            negates_equivalence = any(
                neg in core_prop_lower
                for neg in [
                    "không chắc chắn", "chưa chắc", "không nhất thiết", "không đồng nghĩa",
                    "không tự động", "không phải lúc nào cũng", "không đương nhiên"
                ]
            )
            if negates_equivalence:
                return (
                    "ĐÚNG.",
                    "Giáo trình Pháp luật Đại cương — Chương 1: Hình thức Nhà nước và Các Kiểu Nhà nước.",
                    (
                        "Hình thức chính thể (Quân chủ / Cộng hòa) chỉ phản ánh cách thức tổ chức và trình tự thành lập cơ quan quyền lực nhà nước tối cao, "
                        "còn Kiểu nhà nước phản ánh bản chất giai cấp và hình thái kinh tế - xã hội. "
                        "Vì vậy, sự thay đổi từ chính thể quân chủ sang cộng hòa không đương nhiên làm thay đổi kiểu nhà nước nếu giai cấp thống trị và cơ sở kinh tế - xã hội không đổi."
                    ),
                    (
                        "Ví dụ đối chiếu: Nước Pháp năm 1792 chuyển từ quân chủ lập hiến sang Đệ nhất Cộng hòa nhưng bản chất giai cấp cầm quyền vẫn là giai cấp tư sản "
                        "(vẫn thuộc Kiểu nhà nước Tư sản). Ngược lại, các quốc gia cùng Kiểu nhà nước Tư sản có thể mang chính thể khác nhau (Hoa Kỳ: Cộng hòa tổng thống; Anh, Nhật Bản: Quân chủ lập hiến)."
                    ),
                )
            return (
                "SAI (CHỈ ĐÚNG TRONG ĐIỀU KIỆN NHẤT ĐỊNH khi gắn với cách mạng xã hội làm thay đổi bản chất giai cấp thống trị và hình thái kinh tế - xã hội).",
                "Giáo trình Pháp luật Đại cương — Chương 1: Hình thức Nhà nước và Các Kiểu Nhà nước.",
                (
                    "Thay đổi từ quân chủ sang cộng hòa chỉ là sự biến đổi về HÌNH THỨC CHÍNH THỂ (thuộc phạm trù Hình thức nhà nước), "
                    "không đồng nhất với việc thay đổi KIỂU NHÀ NƯỚC (vốn do bản chất giai cấp thống trị và hình thái kinh tế - xã hội quyết định). "
                    "Nếu giai cấp thống trị không thay đổi, việc chuyển đổi chính thể từ quân chủ sang cộng hòa KHÔNG làm đổi kiểu nhà nước. "
                    "Nhận định khẳng định 'cứ thay đổi từ quân chủ sang cộng hòa là chắc chắn đổi kiểu nhà nước' vì vậy là SAI về mặt tuyệt đối hóa (chỉ đúng khi cuộc chuyển đổi đó gắn liền với cách mạng xã hội thay thế giai cấp cầm quyền)."
                ),
                (
                    "Ví dụ đối chiếu: (1) Đổi chính thể KHÔNG đổi kiểu nhà nước: Nước Pháp năm 1792 chuyển từ quân chủ lập hiến sang cộng hòa nhưng vẫn giữ nguyên Kiểu nhà nước Tư sản; "
                    "hiện nay Hoa Kỳ (Cộng hòa tổng thống) và Vương quốc Anh, Nhật Bản (Quân chủ lập hiến) đều cùng thuộc Kiểu nhà nước Tư sản. "
                    "(2) Đổi kiểu nhà nước gắn với cách mạng xã hội: Cách mạng Tư sản Anh 1688 (từ Kiểu nhà nước Phong kiến sang Tư sản dù vẫn giữ chính thể quân chủ lập hiến) hoặc Nga tháng 10/1917, Việt Nam năm 1945."
                ),
            )

        # 4. Phân biệt Mất năng lực hành vi dân sự (Điều 22) và Hạn chế năng lực hành vi dân sự (Điều 24)
        if "mất năng lực hành vi dân sự" in text_lower and any(k in text_lower for k in ["nghiện", "ma túy", "chất kích thích"]):
            return (
                "SAI.",
                "Điều 22 và Điều 24 Bộ luật Dân sự 2015.",
                (
                    "Theo Điều 22 Bộ luật Dân sự 2015, người mất năng lực hành vi dân sự là người do bị bệnh tâm thần hoặc mắc bệnh khác mà không thể nhận thức, làm chủ được hành vi (có quyết định của Tòa án). "
                    "Trong khi đó, theo Điều 24 Bộ luật Dân sự 2015, người nghiện ma túy, nghiện các chất kích thích khác dẫn đến phá tán tài sản của gia đình thì bị Tòa án tuyên bố là người bị hạn chế năng lực hành vi dân sự, không phải mất năng lực hành vi dân sự."
                ),
                "Người nghiện ma túy dẫn đến phá tán tài sản gia đình bị Tòa án tuyên bố hạn chế năng lực hành vi dân sự theo Điều 24 Bộ luật Dân sự 2015.",
            )

        # 5. Vị trí cơ quan ngang bộ trong bộ máy nhà nước
        if "cơ quan ngang bộ" in text_lower and "quyền lực" in text_lower:
            return (
                "SAI.",
                "Điều 69 và Điều 94 Hiến pháp năm 2013.",
                (
                    "Hệ thống cơ quan quyền lực nhà nước gồm Quốc hội (ở trung ương, theo Điều 69 Hiến pháp 2013) và Hội đồng nhân dân các cấp (ở địa phương). "
                    "Các Bộ và cơ quan ngang bộ thuộc cơ cấu Chính phủ (Điều 94 Hiến pháp 2013), nằm trong hệ thống cơ quan hành chính nhà nước ở trung ương."
                ),
                "Ngân hàng Nhà nước Việt Nam là cơ quan ngang bộ thuộc hệ thống cơ quan hành chính nhà nước, không phải cơ quan quyền lực nhà nước.",
            )

        # 6. Bẫy tuổi chịu TNHS từ đủ 14 đến dưới 16 tuổi (Khoản 2 Điều 12 BLHS 2015)
        if ("14 tuổi" in text_lower and "16 tuổi" in text_lower) and any(
            k in text_lower for k in ["ít nghiêm trọng", "mọi tội phạm", "mọi loại tội phạm"]
        ):
            return (
                "SAI.",
                "Khoản 2 Điều 12 Bộ luật Hình sự 2015.",
                (
                    "Theo Khoản 2 Điều 12 Bộ luật Hình sự 2015 (sửa đổi, bổ sung 2017), người từ đủ 14 tuổi đến dưới 16 tuổi chỉ phải chịu trách nhiệm hình sự "
                    "về tội phạm rất nghiêm trọng hoặc tội phạm đặc biệt nghiêm trọng quy định tại một số điều luật cụ thể (như Điều 123, 134, 168, 173...), "
                    "hoàn toàn không phải chịu trách nhiệm hình sự đối với tội phạm ít nghiêm trọng hay tội phạm nghiêm trọng."
                ),
                "Người 15 tuổi thực hiện hành vi trộm cắp tài sản thuộc trường hợp tội phạm ít nghiêm trọng theo Khoản 1 Điều 173 Bộ luật Hình sự 2015 thì không phải chịu trách nhiệm hình sự theo Điều 12.",
            )

        # 7. Bẫy Sự biến pháp lý vs Hành vi pháp lý (Chương 4: Quan hệ pháp luật)
        if "sự biến pháp lý" in text_lower and "phụ thuộc" in text_lower and "ý chí" in text_lower and "không phụ thuộc" not in text_lower:
            return (
                "SAI.",
                "Giáo trình Pháp luật Đại cương — Chương 4: Quan hệ pháp luật (Sự kiện pháp lý).",
                (
                    "Sự kiện pháp lý được chia thành hai loại dựa trên mối liên hệ với ý chí con người: "
                    "Sự biến pháp lý là những hiện tượng tự nhiên, khách quan xảy ra KHÔNG phụ thuộc vào ý chí của con người (như thiên tai, bão lụt, cái chết tự nhiên) nhưng được pháp luật gắn với việc làm phát sinh, thay đổi, chấm dứt quan hệ pháp luật. "
                    "Còn sự kiện xảy ra phụ thuộc trực tiếp vào ý chí của con người là Hành vi pháp lý."
                ),
                "Cái chết tự nhiên của người để lại tài sản làm phát sinh quan hệ pháp luật thừa kế (Điều 611 Bộ luật Dân sự 2015) là sự biến pháp lý, hoàn toàn nằm ngoài ý chí chủ quan của con người.",
            )

        if "hành vi pháp lý" in text_lower and "không phụ thuộc" in text_lower and "ý chí" in text_lower:
            return (
                "SAI.",
                "Giáo trình Pháp luật Đại cương — Chương 4: Quan hệ pháp luật (Sự kiện pháp lý).",
                (
                    "Hành vi pháp lý là những xử sự (hành động hoặc không hành động) xảy ra PHỤ THUỘC trực tiếp vào ý chí của con người "
                    "và làm phát sinh, thay đổi hoặc chấm dứt quan hệ pháp luật; còn hiện tượng khách quan không phụ thuộc ý chí con người là Sự biến pháp lý."
                ),
                "Việc hai bên tự nguyện ký kết hợp đồng mua bán tài sản (Điều 116 Bộ luật Dân sự 2015) là hành vi pháp lý thể hiện trực tiếp ý chí của các chủ thể.",
            )

        # 8. Bẫy tuổi xử phạt vi phạm hành chính từ đủ 14 đến dưới 16 tuổi (Điểm a Khoản 1 Điều 5 Luật XLVPHC 2012)
        if ("14 tuổi" in text_lower and "16 tuổi" in text_lower) and "hành chính" in text_lower and any(
            k in text_lower for k in ["mọi vi phạm", "vô ý", "cả lỗi cố ý và vô ý"]
        ):
            return (
                "SAI.",
                "Điểm a Khoản 1 Điều 5 Luật Xử lý vi phạm hành chính năm 2012.",
                (
                    "Theo Điểm a Khoản 1 Điều 5 Luật Xử lý vi phạm hành chính năm 2012, người từ đủ 14 tuổi đến dưới 16 tuổi "
                    "CHỈ bị xử phạt vi phạm hành chính về vi phạm hành chính do CỐ Ý; không bị xử phạt đối với vi phạm hành chính do lỗi vô ý. "
                    "Chỉ người từ đủ 16 tuổi trở lên mới bị xử phạt vi phạm hành chính về mọi vi phạm hành chính."
                ),
                "Người 15 tuổi thực hiện hành vi vi phạm hành chính do lỗi vô ý thì không bị xử phạt vi phạm hành chính theo Điểm a Khoản 1 Điều 5 Luật Xử lý vi phạm hành chính 2012.",
            )

        # 9. Bẫy người chưa đủ 14 tuổi / dưới 14 tuổi phải chịu TNHS (Khoản 1 Điều 12 BLHS 2015)
        if any(k in text_lower for k in ["chưa đủ 14 tuổi", "dưới 14 tuổi", "13 tuổi", "12 tuổi"]) and (
            "trách nhiệm hình sự" in text_lower or "tnhs" in text_lower
        ) and not any(neg in text_lower for neg in ["không phải chịu", "không chịu", "miễn"]):
            return (
                "SAI.",
                "Khoản 1 và Khoản 2 Điều 12 Bộ luật Hình sự 2015.",
                (
                    "Theo Điều 12 Bộ luật Hình sự 2015, độ tuổi tối thiểu để chịu trách nhiệm hình sự là từ đủ 14 tuổi trở lên "
                    "(đối với một số tội rất nghiêm trọng, đặc biệt nghiêm trọng tại Khoản 2 Điều 12) và từ đủ 16 tuổi trở lên đối với mọi tội phạm (Khoản 1 Điều 12). "
                    "Do đó, người chưa đủ 14 tuổi hoàn toàn KHÔNG phải chịu trách nhiệm hình sự về bất kỳ tội phạm nào, kể cả tội phạm đặc biệt nghiêm trọng."
                ),
                "Người 13 tuổi thực hiện hành vi nguy hiểm tương ứng tội đặc biệt nghiêm trọng vẫn không phải chịu trách nhiệm hình sự do chưa đủ độ tuổi luật định tại Điều 12 Bộ luật Hình sự 2015.",
            )

        # 10. Kiểm tra tổng quát các mốc định lượng / độ tuổi / tỷ lệ / thời hạn luật thực định
        threshold_res = cls._verify_statutory_thresholds(text_lower)
        if threshold_res is not None:
            return threshold_res

        return None

    @classmethod
    def _verify_statutory_thresholds(cls, text_lower: str) -> Optional[tuple[str, str, str, str]]:
        """Đối chiếu chính xác các ngưỡng định lượng, độ tuổi, thời hạn và tỷ lệ trong BLDS, BLLĐ, Luật HNGĐ, Luật VBQPPL."""
        # A. Độ tuổi người lao động & lao động chưa thành niên (Điều 13, Điều 143 Bộ luật Lao động 2019)
        if ("người lao động" in text_lower or "độ tuổi lao động" in text_lower) and "tuổi" in text_lower:
            if "lao động chưa thành niên" in text_lower:
                m_minor = re.search(r"(?:dưới|chưa\s+đủ)\s*(\d+)\s*tuổi", text_lower)
                if m_minor:
                    lim = int(m_minor.group(1))
                    if lim == 18 and "không phải" not in text_lower:
                        return (
                            "ĐÚNG.",
                            "Khoản 1 Điều 143 Bộ luật Lao động năm 2019.",
                            "Theo Khoản 1 Điều 143 Bộ luật Lao động năm 2019, người lao động chưa thành niên được xác định là người lao động dưới 18 tuổi.",
                            "Người lao động 16 tuổi hoặc 17 tuổi làm việc theo hợp đồng lao động đều thuộc nhóm lao động chưa thành niên và được bảo hộ theo Điều 143 Bộ luật Lao động năm 2019.",
                        )
                    if lim != 18:
                        return (
                            "SAI.",
                            "Khoản 1 Điều 143 Bộ luật Lao động năm 2019.",
                            f"Theo Khoản 1 Điều 143 Bộ luật Lao động năm 2019, người lao động chưa thành niên là người lao động dưới 18 tuổi, không phải dưới {lim} tuổi.",
                            "Người 16 tuổi hoặc 17 tuổi làm việc theo hợp đồng lao động vẫn là người lao động chưa thành niên theo Điều 143 Bộ luật Lao động năm 2019.",
                        )
            elif "người lao động thành niên" not in text_lower:
                is_double_neg_worker = any(
                    neg in text_lower
                    for neg in ["không bắt buộc", "không nhất thiết", "không chỉ", "không phải chỉ", "không phải mọi"]
                )
                if is_double_neg_worker and "18 tuổi" in text_lower:
                    return (
                        "ĐÚNG.",
                        "Điều 13 và Điều 143 Bộ luật Lao động năm 2019.",
                        (
                            "Theo Bộ luật Lao động năm 2019 (Điều 13 và Điều 143), độ tuổi lao động tối thiểu chung là từ đủ 15 tuổi trở lên "
                            "(và người chưa đủ 15 tuổi vẫn được làm một số công việc nhẹ theo Khoản 3 Điều 143). Do đó, khẳng định không phải chỉ người từ đủ 18 tuổi trở lên mới được làm người lao động là hoàn toàn chính xác."
                        ),
                        "Người lao động từ đủ 15 tuổi đến chưa đủ 18 tuổi vẫn được giao kết hợp đồng lao động hợp pháp đối với các công việc không thuộc danh mục cấm theo Điều 143 Bộ luật Lao động năm 2019.",
                    )
                m_worker_age = re.search(
                    r"(?:người\s+lao\s+động\s+là\s+người|độ\s+tuổi\s+lao\s+động\s+tối\s+thiểu[^\d;]{0,60}|người\s+lao\s+động\s+phải|chỉ\s+người)\s*(?:từ\s+đủ\s+|đủ\s+|trên\s+)?(\d+)\s*tuổi",
                    text_lower,
                )
                if m_worker_age:
                    claimed_age = int(m_worker_age.group(1))
                    if claimed_age != 15 and not is_double_neg_worker:
                        return (
                            "SAI.",
                            "Điều 13 và Điều 143 Bộ luật Lao động năm 2019.",
                            (
                                f"Theo quy định của Bộ luật Lao động năm 2019 (chế định hợp đồng lao động tại Điều 13 và sử dụng lao động chưa thành niên tại Điều 143), "
                                f"độ tuổi lao động tối thiểu chung của người lao động là từ đủ 15 tuổi trở lên (trừ một số công việc nhẹ đối với người từ đủ 13 đến chưa đủ 15 tuổi theo Khoản 3 Điều 143), "
                                f"hoàn toàn không bắt buộc phải từ đủ {claimed_age} tuổi trở lên."
                            ),
                            (
                                "Công dân 16 tuổi hoặc 17 tuổi (dưới 18 tuổi) giao kết hợp đồng lao động làm việc có hưởng lương vẫn là người lao động hợp pháp "
                                "(người lao động chưa thành niên theo Khoản 1, Khoản 2 Điều 143 Bộ luật Lao động năm 2019)."
                            ),
                        )
                    if claimed_age == 15 and "từ đủ" in text_lower and not any(k in text_lower for k in ["mọi trường hợp tuyệt đối", "không có ngoại lệ"]):
                        return (
                            "ĐÚNG.",
                            "Điều 13 và Điều 143 Bộ luật Lao động năm 2019.",
                            "Theo Bộ luật Lao động năm 2019, độ tuổi lao động tối thiểu chung của người lao động là đủ 15 tuổi (trừ các công việc nhẹ đặc thù theo Khoản 3 Điều 143 Bộ luật Lao động năm 2019).",
                            "Người từ đủ 15 tuổi trở lên có quyền giao kết hợp đồng lao động phù hợp theo Điều 13 và Điều 143 Bộ luật Lao động năm 2019.",
                        )

        # B. Độ tuổi kết hôn (Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình 2014: nam >= 20, nữ >= 18)
        if "kết hôn" in text_lower and "tuổi" in text_lower:
            if "bước sang tuổi" in text_lower and not any(neg in text_lower for neg in ["không đủ", "chưa đủ", "vi phạm", "trái"]):
                return (
                    "SAI.",
                    "Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014.",
                    (
                        "Theo Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014, độ tuổi kết hôn bắt buộc tính theo tuổi tròn: "
                        "nam từ đủ 20 tuổi trở lên, nữ từ đủ 18 tuổi trở lên. Việc chỉ mới 'bước sang tuổi' (chưa tròn tuổi) không đáp ứng điều kiện kết hôn."
                    ),
                    "Nam 19 tuổi 10 tháng (mới bước sang tuổi 20) chưa đủ 20 tuổi tròn nên chưa đủ điều kiện kết hôn theo Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014.",
                )
            m_male = (
                re.search(r"(?<!nữ\s)\bnam\b(?!\s*nữ)[^\d,;]{0,25}?(\d+)\s*tuổi", text_lower)
                or re.search(r"\b(?:anh|ông)\s+\S+[^\d,;]{0,30}?(\d+)\s*tuổi", text_lower)
            )
            m_fem = (
                re.search(r"(?<!nam\s)\bnữ\b[^\d,;]{0,25}?(\d+)\s*tuổi", text_lower)
                or re.search(r"\b(?:chị|cô|bà)\s+\S+[^\d,;]{0,30}?(\d+)\s*tuổi", text_lower)
            )
            m_both = re.search(r"(?:nam\s*(?:,|và)?\s*nữ|mọi\s+công\s+dân|công\s+dân|hai\s+bên)[^\d]{0,30}?(\d+)\s*tuổi", text_lower)
            claims_invalid = (
                any(neg in text_lower for neg in ["không đủ điều kiện", "chưa đủ điều kiện", "chưa đủ tuổi", "không được kết hôn", "tảo hôn"])
                or bool(re.search(r"(?<!không\s)\bvi\s+phạm\b", text_lower))
            )
            if m_both and not (m_male and m_fem) and not claims_invalid:
                b_age = int(m_both.group(1))
                if b_age < 20:
                    return (
                        "SAI.",
                        "Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014.",
                        (
                            f"Theo Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014, điều kiện độ tuổi kết hôn phân hóa rõ giữa nam và nữ: "
                            f"nam phải từ đủ 20 tuổi trở lên, nữ từ đủ 18 tuổi trở lên. Nhận định đánh đồng mức {b_age} tuổi chung cho cả nam và nữ là sai đối với nam."
                        ),
                        "Nam công dân vừa tròn 18 hoặc 19 tuổi vẫn chưa đủ tuổi kết hôn theo Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014.",
                    )
            if m_male or m_fem:
                male_v = int(m_male.group(1)) if m_male else 20
                fem_v = int(m_fem.group(1)) if m_fem else 18
                if not claims_invalid:
                    if male_v < 20 or fem_v < 18:
                        return (
                            "SAI.",
                            "Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014.",
                            (
                                "Theo Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014, nam phải từ đủ 20 tuổi trở lên và nữ phải từ đủ 18 tuổi trở lên mới đủ tuổi kết hôn. "
                                f"Thông số độ tuổi nêu trong nhận định (nam {male_v} tuổi, nữ {fem_v} tuổi) chưa đạt ngưỡng tối thiểu luật định."
                            ),
                            "Phải đến khi nam tròn đủ 20 tuổi và nữ tròn đủ 18 tuổi (kèm tự nguyện và không vi phạm điều cấm tại Điều 5) mới đủ điều kiện kết hôn.",
                        )
                    if m_male and m_fem and male_v >= 20 and fem_v >= 18 and not any(
                        bad in text_lower for bad in ["cưỡng ép", "giả tạo", "đang có vợ", "đang có chồng", "trực hệ", "ba đời"]
                    ):
                        return (
                            "ĐÚNG.",
                            "Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014.",
                            (
                                f"Theo Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014, điều kiện về độ tuổi kết hôn là nam từ đủ 20 tuổi trở lên và nữ từ đủ 18 tuổi trở lên. "
                                f"Với mức tuổi nam {male_v} tuổi (>= 20) và nữ {fem_v} tuổi (>= 18), hai bên hoàn toàn đáp ứng điều kiện về độ tuổi kết hôn."
                            ),
                            "Nếu nam mới 19 tuổi hoặc nữ mới 17 tuổi (chưa đủ tuổi tròn) thì mới vi phạm điều kiện độ tuổi tại Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014.",
                        )
                elif male_v < 20 or fem_v < 18:
                    return (
                        "ĐÚNG.",
                        "Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014.",
                        f"Theo Điểm a Khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014, nam phải từ đủ 20 tuổi trở lên, nữ phải từ đủ 18 tuổi trở lên; mức tuổi nêu trên (nam {male_v}, nữ {fem_v}) chưa đủ điều kiện độ tuổi kết hôn.",
                        "Chỉ khi nam đạt từ đủ 20 tuổi và nữ đạt từ đủ 18 tuổi mới thỏa mãn điều kiện độ tuổi kết hôn.",
                    )

        # C. Mốc năng lực hành vi dân sự theo độ tuổi (Điều 20, Điều 21, Điều 125 Bộ luật Dân sự 2015)
        if (
            any(k in text_lower for k in ["người thành niên", "năng lực hành vi dân sự đầy đủ"])
            and "chưa thành niên" not in text_lower
            and "tuổi" in text_lower
            and not any(neg in text_lower for neg in ["chưa phải", "không phải", "chưa có năng lực hành vi dân sự đầy đủ"])
        ):
            m_adult = (
                re.search(r"người\s+thành\s+niên\s+là\s+người\s+(?:từ\s+đủ\s+|đủ\s+)?(\d+)\s*tuổi", text_lower)
                or re.search(r"(?:người|cá\s+nhân)\s+(?:từ\s+đủ\s+|đủ\s+)?(\d+)\s*tuổi(?:\s+trở\s+lên)?\s+(?:là\s+người\s+thành\s+niên|có\s+năng\s+lực\s+hành\s+vi\s+dân\s+sự\s+đầy\s+đủ)", text_lower)
            )
            if m_adult:
                a_val = int(m_adult.group(1))
                if a_val != 18:
                    return (
                        "SAI.",
                        "Khoản 1 và Khoản 2 Điều 20 Bộ luật Dân sự năm 2015.",
                        f"Theo Điều 20 Bộ luật Dân sự năm 2015, người thành niên là người từ đủ 18 tuổi trở lên và có năng lực hành vi dân sự đầy đủ (trừ trường hợp mất, hạn chế NLHVDS hoặc có khó khăn trong nhận thức, làm chủ hành vi), không phải mốc {a_val} tuổi.",
                        "Người từ đủ 15 tuổi đến chưa đủ 18 tuổi vẫn là người chưa thành niên theo Khoản 1 và Khoản 4 Điều 21 Bộ luật Dân sự năm 2015.",
                    )
                if a_val == 18 and "từ đủ" in text_lower and not any(k in text_lower for k in ["mọi trường hợp", "tất cả người thành niên đều", "không có ngoại lệ"]):
                    return (
                        "ĐÚNG.",
                        "Khoản 1 Điều 20 Bộ luật Dân sự năm 2015.",
                        "Theo Khoản 1 Điều 20 Bộ luật Dân sự năm 2015, người thành niên là người từ đủ 18 tuổi trở lên.",
                        "Người chưa đủ 18 tuổi là người chưa thành niên theo Khoản 1 Điều 21 Bộ luật Dân sự năm 2015.",
                    )
        if any(k in text_lower for k in ["chưa đủ 6 tuổi", "chưa đủ 06 tuổi", "dưới 6 tuổi", "dưới 06 tuổi"]) and "giao dịch" in text_lower:
            if any(w in text_lower for w in ["tự mình", "sinh hoạt hàng ngày"]) and not any(neg in text_lower for neg in ["không được", "không có", "phải do người đại diện", "đều do người đại diện"]):
                return (
                    "SAI.",
                    "Khoản 2 Điều 21 Bộ luật Dân sự năm 2015.",
                    "Theo Khoản 2 Điều 21 Bộ luật Dân sự năm 2015, giao dịch dân sự của người chưa đủ 06 tuổi do người đại diện theo pháp luật của người đó xác lập, thực hiện (người chưa đủ 06 tuổi không tự mình xác lập giao dịch dân sự).",
                    "Trẻ em 5 tuổi không có năng lực hành vi dân sự để tự xác lập giao dịch; quy định tự xác lập giao dịch phục vụ nhu cầu sinh hoạt hàng ngày chỉ áp dụng cho người từ đủ 06 tuổi trở lên theo Khoản 3 Điều 21 Bộ luật Dân sự năm 2015.",
                )
        if ("6 tuổi" in text_lower or "sáu tuổi" in text_lower) and "15 tuổi" in text_lower and "giao dịch dân sự" in text_lower:
            if any(k in text_lower for k in ["mọi giao dịch", "tất cả các giao dịch", "tất cả giao dịch", "luôn phải được người đại diện", "tự mình xác lập mọi"]):
                return (
                    "SAI.",
                    "Khoản 3 Điều 21 Bộ luật Dân sự năm 2015.",
                    (
                        "Theo Khoản 3 Điều 21 Bộ luật Dân sự năm 2015, người từ đủ 06 tuổi đến chưa đủ 15 tuổi khi xác lập, thực hiện giao dịch dân sự phải được người đại diện theo pháp luật đồng ý, "
                        "TRỪ giao dịch dân sự phục vụ nhu cầu sinh hoạt hàng ngày phù hợp với lứa tuổi."
                    ),
                    "Học sinh 10 tuổi tự mình mua dụng cụ học tập hoặc đồ ăn sáng phù hợp lứa tuổi thì giao dịch hoàn toàn có hiệu lực mà không cần sự đồng ý trước của cha mẹ.",
                )
        if "15 tuổi" in text_lower and "18 tuổi" in text_lower and "giao dịch" in text_lower:
            if any(k in text_lower for k in ["bất động sản", "nhà ở", "quyền sử dụng đất", "động sản phải đăng ký"]) and any(
                w in text_lower for w in ["tự mình", "không cần", "toàn quyền"]
            ) and "không được tự mình" not in text_lower and "phải được người đại diện" not in text_lower:
                return (
                    "SAI.",
                    "Khoản 4 Điều 21 Bộ luật Dân sự năm 2015.",
                    (
                        "Theo Khoản 4 Điều 21 Bộ luật Dân sự năm 2015, người từ đủ 15 tuổi đến chưa đủ 18 tuổi tự mình xác lập, thực hiện giao dịch dân sự, "
                        "TRỪ giao dịch dân sự liên quan đến bất động sản, động sản phải đăng ký và giao dịch khác theo quy định của luật phải được người đại diện theo pháp luật đồng ý."
                    ),
                    "Người 17 tuổi muốn ký hợp đồng bán quyền sử dụng đất hoặc xe ô tô đứng tên mình bắt buộc phải có sự đồng ý của người đại diện theo pháp luật.",
                )
            if any(k in text_lower for k in ["mọi giao dịch dân sự đều phải", "mọi giao dịch đều phải có sự đồng ý"]):
                return (
                    "SAI.",
                    "Khoản 4 Điều 21 Bộ luật Dân sự năm 2015.",
                    "Theo Khoản 4 Điều 21 Bộ luật Dân sự năm 2015, người từ đủ 15 tuổi đến chưa đủ 18 tuổi được tự mình xác lập, thực hiện các giao dịch dân sự thông thường, chỉ trừ bất động sản, động sản phải đăng ký và trường hợp luật định khác.",
                    "Người 16 tuổi tự mình dùng tiền lương hợp pháp mua điện thoại hoặc xe đạp hoàn toàn có hiệu lực mà không cần người đại diện đồng ý.",
                )
        if any(k in text_lower for k in ["15 tuổi", "16 tuổi", "17 tuổi"]) and any(
            prop in text_lower for prop in ["bất động sản", "thửa đất", "quyền sử dụng đất", "nhà ở", "động sản phải đăng ký"]
        ):
            requires_rep = "phải được người đại diện theo pháp luật đồng ý" in text_lower or "phải có sự đồng ý của người đại diện" in text_lower
            bypass_rep = any(w in text_lower for w in ["không cần cha mẹ", "không cần người đại diện", "toàn quyền tự mình"])
            if requires_rep and not bypass_rep:
                return (
                    "ĐÚNG.",
                    "Khoản 4 Điều 21 Bộ luật Dân sự năm 2015.",
                    "Theo Khoản 4 Điều 21 Bộ luật Dân sự năm 2015, người từ đủ 15 tuổi đến chưa đủ 18 tuổi khi xác lập, thực hiện giao dịch dân sự liên quan đến bất động sản hoặc động sản phải đăng ký bắt buộc phải được người đại diện theo pháp luật đồng ý.",
                    "Nếu người từ đủ 15 đến chưa đủ 18 tuổi chỉ xác lập giao dịch dân sự thông thường không phải đăng ký (như mua sách vở, xe đạp) thì được tự mình thực hiện theo Khoản 4 Điều 21 Bộ luật Dân sự năm 2015.",
                )
            if bypass_rep:
                return (
                    "SAI.",
                    "Khoản 4 Điều 21 Bộ luật Dân sự năm 2015.",
                    "Theo Khoản 4 Điều 21 Bộ luật Dân sự năm 2015, giao dịch dân sự liên quan đến bất động sản, động sản phải đăng ký của người từ đủ 15 tuổi đến chưa đủ 18 tuổi bắt buộc phải được người đại diện theo pháp luật đồng ý.",
                    "Giao dịch chuyển nhượng quyền sử dụng đất của người chưa đủ 18 tuổi nếu thiếu sự đồng ý của người đại diện theo pháp luật có thể bị tuyên bố vô hiệu theo Điều 21 và Điều 125 Bộ luật Dân sự năm 2015.",
                )

        # D. Thời gian thử việc & tiền lương thử việc (Điều 25, Điều 26 Bộ luật Lao động 2019)
        if "thử việc" in text_lower:
            if any(k in text_lower for k in ["dưới 01 tháng", "dưới 1 tháng"]) and not any(
                neg in text_lower for neg in ["không áp dụng", "không được", "cấm"]
            ):
                return (
                    "SAI.",
                    "Khoản 3 Điều 25 Bộ luật Lao động năm 2019.",
                    "Theo Khoản 3 Điều 25 Bộ luật Lao động năm 2019, pháp luật quy định rõ: Không áp dụng thử việc đối với người lao động giao kết hợp đồng lao động có thời hạn dưới 01 tháng.",
                    "Hợp đồng lao động thời vụ có thời hạn 20 ngày thì người sử dụng lao động không được phép yêu cầu người lao động thử việc.",
                )
            if any(k in text_lower for k in ["hai lần", "02 lần", "2 lần", "nhiều lần"]) and "một công việc" in text_lower and "không" not in text_lower:
                return (
                    "SAI.",
                    "Điều 25 Bộ luật Lao động năm 2019.",
                    "Theo Điều 25 Bộ luật Lao động năm 2019, người sử dụng lao động và người lao động chỉ được thử việc MỘT LẦN đối với một công việc.",
                    "Sau khi kết thúc thời gian thử việc của cùng một vị trí công việc, doanh nghiệp phải thông báo kết quả và giao kết hợp đồng lao động nếu đạt yêu cầu, không được gia hạn thử việc lần thứ hai.",
                )
            m_days = re.search(r"(\d+)\s*ngày", text_lower)
            if m_days and not any(neg in text_lower for neg in ["không được", "trái", "vi phạm", "vượt quá"]):
                days_v = int(m_days.group(1))
                claims_max_cap = any(k in text_lower for k in ["tối đa là", "không quá", "không được quá"])
                cap_target = None
                cap_basis = "Điều 25 Bộ luật Lao động năm 2019."
                if "quản lý doanh nghiệp" in text_lower:
                    cap_target, cap_basis = 180, "Khoản 1 Điều 25 Bộ luật Lao động năm 2019."
                elif any(k in text_lower for k in ["đại học", "cao đẳng", "kỹ sư", "cử nhân", "thạc sĩ"]):
                    cap_target, cap_basis = 60, "Khoản 2 Điều 25 Bộ luật Lao động năm 2019."
                elif any(k in text_lower for k in ["trung cấp", "công nhân kỹ thuật", "nhân viên nghiệp vụ"]):
                    cap_target, cap_basis = 30, "Khoản 3 Điều 25 Bộ luật Lao động năm 2019."
                elif any(k in text_lower for k in ["công việc khác", "lao động phổ thông"]):
                    cap_target, cap_basis = 6, "Khoản 4 Điều 25 Bộ luật Lao động năm 2019."

                if cap_target is not None:
                    if claims_max_cap:
                        if days_v != cap_target:
                            return (
                                "SAI.",
                                cap_basis,
                                f"Theo {cap_basis}, thời gian thử việc tối đa đối với nhóm công việc này là không quá {cap_target} ngày, không phải {days_v} ngày.",
                                f"Các bên chỉ được thỏa thuận thời gian thử việc tối đa không quá {cap_target} ngày theo {cap_basis}",
                            )
                        return (
                            "ĐÚNG.",
                            cap_basis,
                            f"Theo {cap_basis}, thời gian thử việc tối đa đối với nhóm công việc này là không quá {cap_target} ngày.",
                            f"Mọi thỏa thuận thử việc vượt quá {cap_target} ngày đối với vị trí này đều trái với {cap_basis}",
                        )
                    if days_v > cap_target:
                        return (
                            "SAI.",
                            cap_basis,
                            f"Theo {cap_basis}, thời gian thử việc tối đa đối với nhóm công việc này không quá {cap_target} ngày. Mức {days_v} ngày vượt quá giới hạn tối đa luật định.",
                            f"Các bên chỉ được thỏa thuận thời gian thử việc tối đa {cap_target} ngày trở xuống theo {cap_basis}",
                        )
                    if 1 <= days_v <= cap_target:
                        return (
                            "ĐÚNG.",
                            cap_basis,
                            f"Theo {cap_basis}, thời gian thử việc tối đa đối với vị trí này là không quá {cap_target} ngày; mức thỏa thuận {days_v} ngày nằm trong giới hạn hợp pháp.",
                            f"Nếu doanh nghiệp áp đặt thời gian thử việc vượt quá {cap_target} ngày đối với vị trí này thì mới vi phạm {cap_basis}",
                        )
            m_wage_pct = re.search(r"(\d+)\s*%", text_lower)
            if "lương" in text_lower and m_wage_pct and not any(neg in text_lower for neg in ["không hợp pháp", "trái", "vi phạm", "thấp hơn"]):
                pct_v = int(m_wage_pct.group(1))
                claims_floor = any(k in text_lower for k in ["ít nhất phải bằng", "ít nhất bằng", "tối thiểu là", "mức tối thiểu"])
                if claims_floor:
                    if pct_v != 85:
                        return (
                            "SAI.",
                            "Điều 26 Bộ luật Lao động năm 2019.",
                            f"Theo Điều 26 Bộ luật Lao động năm 2019, mức sàn tiền lương thử việc ít nhất phải bằng 85% mức lương của công việc đó, không phải {pct_v}%.",
                            "Tiền lương trong thời gian thử việc bắt buộc tối thiểu từ 85% mức lương chính thức của công việc đó trở lên theo Điều 26 Bộ luật Lao động năm 2019.",
                        )
                    return (
                        "ĐÚNG.",
                        "Điều 26 Bộ luật Lao động năm 2019.",
                        "Theo Điều 26 Bộ luật Lao động năm 2019, tiền lương của người lao động trong thời gian thử việc do hai bên thỏa thuận nhưng ít nhất phải bằng 85% mức lương của công việc đó.",
                        "Thỏa thuận trả lương thử việc dưới 85% (ví dụ 75%) sẽ vi phạm Điều 26 Bộ luật Lao động năm 2019.",
                    )
                if pct_v < 85:
                    return (
                        "SAI.",
                        "Điều 26 Bộ luật Lao động năm 2019.",
                        f"Theo Điều 26 Bộ luật Lao động năm 2019, tiền lương của người lao động trong thời gian thử việc do hai bên thỏa thuận nhưng ít nhất phải bằng 85% mức lương của công việc đó. Mức {pct_v}% thấp hơn mức sàn luật định.",
                        "Nếu lương chính thức là 10 triệu đồng/tháng thì tiền lương thử việc tối thiểu phải từ 8,5 triệu đồng/tháng (85%) trở lên theo Điều 26 Bộ luật Lao động năm 2019.",
                    )
                if 85 <= pct_v <= 100:
                    return (
                        "ĐÚNG.",
                        "Điều 26 Bộ luật Lao động năm 2019.",
                        f"Theo Điều 26 Bộ luật Lao động năm 2019, tiền lương thử việc do hai bên thỏa thuận nhưng ít nhất phải bằng 85% mức lương của công việc đó. Mức {pct_v}% (>= 85%) hoàn toàn phù hợp quy định pháp luật.",
                        "Chỉ khi doanh nghiệp trả lương thử việc thấp hơn 85% mức lương của công việc đó thì mới vi phạm Điều 26 Bộ luật Lao động năm 2019.",
                    )

        # E. Trần lãi suất vay dân sự (Khoản 1 Điều 468 Bộ luật Dân sự 2015: <= 20%/năm)
        if "lãi suất" in text_lower and any(k in text_lower for k in ["vay", "468", "dân sự"]):
            if any(k in text_lower for k in ["không giới hạn", "tự do thỏa thuận mọi mức", "bất kỳ mức lãi suất nào"]) and "20%" not in text_lower:
                return (
                    "SAI.",
                    "Khoản 1 Điều 468 Bộ luật Dân sự năm 2015.",
                    "Theo Khoản 1 Điều 468 Bộ luật Dân sự năm 2015, các bên được thỏa thuận về lãi suất vay nhưng không được vượt quá 20%/năm của khoản tiền vay (trừ trường hợp luật khác có liên quan quy định khác); phần lãi suất vượt quá không có hiệu lực.",
                    "Hợp đồng vay dân sự thông thường thỏa thuận lãi suất 36%/năm thì phần vượt quá 20%/năm bị vô hiệu theo Khoản 1 Điều 468 Bộ luật Dân sự năm 2015.",
                )
            m_rate = re.search(r"(\d+(?:[\.,]\d+)?)\s*%\s*(?:/\s*năm|một\s+năm)", text_lower)
            if m_rate:
                rate_v = float(m_rate.group(1).replace(",", "."))
                claims_cap = any(k in text_lower for k in ["không được vượt quá", "tối đa là", "trần lãi suất là", "không quá"])
                claims_valid = not any(neg in text_lower for neg in ["vô hiệu", "không có hiệu lực", "trái", "vi phạm", "vượt quá giới hạn"])
                if claims_cap:
                    if abs(rate_v - 20.0) > 1e-6:
                        return (
                            "SAI.",
                            "Khoản 1 Điều 468 Bộ luật Dân sự năm 2015.",
                            f"Theo Khoản 1 Điều 468 Bộ luật Dân sự năm 2015, mức trần lãi suất vay theo thỏa thuận là không vượt quá 20%/năm của khoản tiền vay, không phải {m_rate.group(1)}%/năm.",
                            "Thỏa thuận vay dân sự với mức lãi suất 20%/năm vẫn hoàn toàn hợp pháp theo Khoản 1 Điều 468 Bộ luật Dân sự năm 2015.",
                        )
                    return (
                        "ĐÚNG.",
                        "Khoản 1 Điều 468 Bộ luật Dân sự năm 2015.",
                        "Theo Khoản 1 Điều 468 Bộ luật Dân sự năm 2015, lãi suất vay do các bên thỏa thuận nhưng không được vượt quá 20%/năm của khoản tiền vay, trừ trường hợp luật khác có liên quan quy định khác.",
                        "Nếu các bên thỏa thuận mức lãi suất 30%/năm trong hợp đồng vay dân sự thì phần lãi suất vượt quá 20%/năm không có hiệu lực.",
                    )
                if claims_valid:
                    if rate_v > 20.0:
                        return (
                            "SAI.",
                            "Khoản 1 Điều 468 Bộ luật Dân sự năm 2015.",
                            f"Theo Khoản 1 Điều 468 Bộ luật Dân sự năm 2015, lãi suất vay theo thỏa thuận không được vượt quá 20%/năm của khoản tiền vay; mức {m_rate.group(1)}%/năm vượt quá trần 20%/năm nên phần lãi suất vượt quá không có hiệu lực.",
                            "Trong giao dịch vay dân sự, pháp luật chỉ bảo hộ phần lãi suất thỏa thuận tối đa đến 20%/năm theo Khoản 1 Điều 468 Bộ luật Dân sự năm 2015.",
                        )
                    if 0.0 <= rate_v <= 20.0:
                        return (
                            "ĐÚNG.",
                            "Khoản 1 Điều 468 Bộ luật Dân sự năm 2015.",
                            f"Theo Khoản 1 Điều 468 Bộ luật Dân sự năm 2015, lãi suất vay theo thỏa thuận không được vượt quá 20%/năm của khoản tiền vay. Mức lãi suất {m_rate.group(1)}%/năm (<= 20%/năm) nằm trong giới hạn hợp pháp.",
                            "Chỉ khi mức lãi suất thỏa thuận vượt quá 20%/năm (ví dụ 30%/năm) thì phần lãi suất vượt quá mới không có hiệu lực theo Khoản 1 Điều 468 Bộ luật Dân sự năm 2015.",
                        )

        # F. Kỷ phần bắt buộc không phụ thuộc nội dung di chúc (Điều 644 Bộ luật Dân sự 2015: 2/3 suất)
        if any(
            k in text_lower
            for k in [
                "không phụ thuộc vào nội dung của di chúc",
                "không phụ thuộc nội dung di chúc",
                "điều 644",
                "phần di sản bắt buộc",
                "suất thừa kế bắt buộc",
                "kỷ phần bắt buộc",
            ]
        ) or ("di sản" in text_lower and "suất" in text_lower and any(h in text_lower for h in ["con chưa thành niên", "không có khả năng lao động", "mất khả năng lao động"])):
            wrong_frac = any(
                wf in text_lower
                for wf in ["1/2", "một nửa", "50%", "1/3", "một phần ba", "3/4", "ba phần tư", "toàn bộ một suất", "100% suất"]
            )
            if wrong_frac:
                return (
                    "SAI.",
                    "Khoản 1 Điều 644 Bộ luật Dân sự năm 2015.",
                    "Theo Khoản 1 Điều 644 Bộ luật Dân sự năm 2015, người thừa kế không phụ thuộc vào nội dung của di chúc được hưởng phần di sản bằng HAI PHẦN BA (2/3) suất của một người thừa kế theo pháp luật, không phải tỷ lệ nêu trong nhận định.",
                    "Nếu 1 suất thừa kế theo pháp luật là 300 triệu đồng thì mức bảo vệ bắt buộc theo Điều 644 Bộ luật Dân sự năm 2015 là 2/3 x 300 triệu = 200 triệu đồng.",
                )
            if (
                any(k in text_lower for k in ["con đã thành niên", "con thành niên"])
                and any(w in text_lower for w in ["khỏe mạnh", "có khả năng lao động bình thường", "đều được hưởng", "luôn được hưởng"])
                and "không có khả năng lao động" not in text_lower
            ) or any(rel in text_lower for rel in ["anh, chị, em ruột", "anh chị em ruột", "ông nội, bà nội"]):
                return (
                    "SAI.",
                    "Khoản 1 Điều 644 Bộ luật Dân sự năm 2015.",
                    (
                        "Theo Khoản 1 Điều 644 Bộ luật Dân sự năm 2015, diện người thừa kế không phụ thuộc vào nội dung di chúc chỉ giới hạn gồm: "
                        "con chưa thành niên, cha, mẹ, vợ, chồng; và con thành niên mà KHÔNG có khả năng lao động."
                    ),
                    "Người con đã thành niên (25 tuổi) hoàn toàn khỏe mạnh, có khả năng lao động hoặc anh chị em ruột bị truất quyền hưởng di sản trong di chúc sẽ không được hưởng suất 2/3 theo Điều 644 Bộ luật Dân sự năm 2015.",
                )
            if any(rf in text_lower for rf in ["2/3", "hai phần ba"]) and not any(
                neg in text_lower for neg in ["không được hưởng", "áp dụng cho mọi trường hợp từ chối"]
            ):
                return (
                    "ĐÚNG.",
                    "Khoản 1 Điều 644 Bộ luật Dân sự năm 2015.",
                    "Theo Khoản 1 Điều 644 Bộ luật Dân sự năm 2015, con chưa thành niên, cha, mẹ, vợ, chồng và con thành niên mà không có khả năng lao động vẫn được hưởng phần di sản bằng hai phần ba (2/3) suất của một người thừa kế theo pháp luật nếu không được người lập di chúc cho hưởng di sản hoặc chỉ cho hưởng phần ít hơn hai phần ba suất đó.",
                    "Quy định tại Khoản 1 Điều 644 không áp dụng đối với người từ chối nhận di sản theo Điều 620 hoặc người không có quyền hưởng di sản theo Khoản 1 Điều 621 Bộ luật Dân sự năm 2015.",
                )

        # G. Hạn chế quyền yêu cầu ly hôn của người chồng (Khoản 3 Điều 51 Luật HNGĐ 2014: con < 12 tháng)
        if "ly hôn" in text_lower and any(k in text_lower for k in ["có thai", "mang thai", "tháng tuổi"]):
            if any(k in text_lower for k in ["cả vợ và chồng", "cả vợ lẫn chồng", "cả hai vợ chồng", "người vợ không có quyền"]) and "người vợ vẫn có quyền" not in text_lower:
                return (
                    "SAI.",
                    "Khoản 1 và Khoản 3 Điều 51 Luật Hôn nhân và Gia đình năm 2014.",
                    "Theo Khoản 3 Điều 51 Luật Hôn nhân và Gia đình năm 2014, pháp luật chỉ hạn chế quyền yêu cầu ly hôn của NGƯỜI CHỒNG khi vợ đang có thai, sinh con hoặc đang nuôi con dưới 12 tháng tuổi; người vợ hoàn toàn vẫn có quyền yêu cầu Tòa án giải quyết ly hôn.",
                    "Người vợ đang mang thai hoặc nuôi con 6 tháng tuổi nộp đơn yêu cầu ly hôn thì Tòa án vẫn thụ lý giải quyết theo Khoản 1 Điều 51 Luật Hôn nhân và Gia đình năm 2014.",
                )
            if "chồng" in text_lower:
                husband_restricted = any(
                    k in text_lower
                    for k in ["không có quyền yêu cầu", "không được quyền yêu cầu", "bị hạn chế quyền yêu cầu", "không được yêu cầu"]
                )
                m_months = re.search(r"(?<!dưới\s)(?<!chưa\sđủ\s)(\d+)\s*tháng\s*tuổi", text_lower)
                if m_months:
                    m_val = int(m_months.group(1))
                    if husband_restricted:
                        if m_val < 12:
                            return (
                                "ĐÚNG.",
                                "Khoản 3 Điều 51 Luật Hôn nhân và Gia đình năm 2014.",
                                f"Theo Khoản 3 Điều 51 Luật Hôn nhân và Gia đình năm 2014, chồng không có quyền yêu cầu ly hôn trong trường hợp vợ đang có thai, sinh con hoặc đang nuôi con dưới 12 tháng tuổi. Vì con mới {m_val} tháng tuổi (< 12 tháng) nên người chồng không có quyền yêu cầu ly hôn.",
                                "Tuy nhiên người vợ đang nuôi con dưới 12 tháng tuổi vẫn có quyền yêu cầu Tòa án giải quyết ly hôn theo Khoản 1 Điều 51 Luật Hôn nhân và Gia đình năm 2014.",
                            )
                        return (
                            "SAI.",
                            "Khoản 1 và Khoản 3 Điều 51 Luật Hôn nhân và Gia đình năm 2014.",
                            f"Theo Khoản 3 Điều 51 Luật Hôn nhân và Gia đình năm 2014, người chồng chỉ bị hạn chế quyền yêu cầu ly hôn khi vợ đang có thai, sinh con hoặc đang nuôi con DƯỚI 12 tháng tuổi. Khi con đã {m_val} tháng tuổi (>= 12 tháng tuổi), người chồng có đầy đủ quyền yêu cầu ly hôn.",
                            "Khi con chung đã từ đủ 12 tháng tuổi trở lên, người chồng được quyền nộp đơn yêu cầu Tòa án giải quyết ly hôn theo Khoản 1 Điều 51 Luật Hôn nhân và Gia đình năm 2014.",
                        )
                    if m_val < 12:
                        return (
                            "SAI.",
                            "Khoản 3 Điều 51 Luật Hôn nhân và Gia đình năm 2014.",
                            f"Theo Khoản 3 Điều 51 Luật Hôn nhân và Gia đình năm 2014, chồng không có quyền yêu cầu ly hôn khi vợ đang nuôi con dưới 12 tháng tuổi (con mới {m_val} tháng tuổi < 12 tháng).",
                            "Phải chờ đến khi con từ đủ 12 tháng tuổi trở lên thì người chồng mới có quyền yêu cầu Tòa án giải quyết ly hôn.",
                        )
                    return (
                        "ĐÚNG.",
                        "Khoản 1 và Khoản 3 Điều 51 Luật Hôn nhân và Gia đình năm 2014.",
                        f"Theo Khoản 3 Điều 51 Luật Hôn nhân và Gia đình năm 2014, hạn chế quyền yêu cầu ly hôn đối với người chồng chỉ áp dụng khi con dưới 12 tháng tuổi; khi con đã {m_val} tháng tuổi (>= 12 tháng) thì người chồng có quyền yêu cầu ly hôn.",
                        "Nếu con mới dưới 12 tháng tuổi (ví dụ 6 tháng tuổi) thì người chồng mới bị hạn chế quyền yêu cầu ly hôn theo Khoản 3 Điều 51 Luật Hôn nhân và Gia đình năm 2014.",
                    )

        # H. Hạn chế NLHVDS người nghiện chất kích thích (Khoản 1 Điều 24 Bộ luật Dân sự 2015) & NLPLDS từ khi sinh ra (Điều 16 BLDS 2015)
        if "hạn chế năng lực hành vi dân sự" in text_lower and any(k in text_lower for k in ["nghiện", "ma túy", "chất kích thích"]) and any(
            p in text_lower for p in ["phá tán", "tiêu tán"]
        ) and not any(neg in text_lower for neg in ["không thể", "không bị", "không có quyền"]):
            return (
                "ĐÚNG.",
                "Khoản 1 Điều 24 Bộ luật Dân sự năm 2015.",
                "Theo Khoản 1 Điều 24 Bộ luật Dân sự năm 2015, người nghiện ma túy, nghiện các chất kích thích khác dẫn đến phá tán tài sản của gia đình thì theo yêu cầu của người có quyền, lợi ích liên quan hoặc của cơ quan, tổ chức hữu quan, Tòa án có thể ra quyết định tuyên bố người này là người bị hạn chế năng lực hành vi dân sự.",
                "Cần phân biệt với mất năng lực hành vi dân sự (chỉ áp dụng cho người mắc bệnh tâm thần hoặc bệnh khác không thể nhận thức, làm chủ hành vi theo Điều 22 Bộ luật Dân sự năm 2015).",
            )
        if "năng lực pháp luật dân sự" in text_lower and "sinh ra" in text_lower:
            if any(k in text_lower for k in ["có từ khi người đó sinh ra", "có từ khi sinh ra", "phát sinh từ khi sinh ra"]) and (
                "thành niên" not in text_lower or any(neg in text_lower for neg in ["không phụ thuộc", "không phải", "chứ không"])
            ):
                return (
                    "ĐÚNG.",
                    "Khoản 3 Điều 16 Bộ luật Dân sự năm 2015.",
                    "Theo Khoản 3 Điều 16 Bộ luật Dân sự năm 2015, năng lực pháp luật dân sự của cá nhân có từ khi người đó sinh ra và chấm dứt khi người đó chết, hoàn toàn không phụ thuộc vào độ tuổi thành niên.",
                    "Trẻ sơ sinh vừa chào đời đã có năng lực pháp luật dân sự bình đẳng theo Điều 16 Bộ luật Dân sự năm 2015.",
                )

        # H2. Bảo hộ quyền sở hữu tư nhân và quyền thừa kế (Điều 32 Hiến pháp 2013)
        if "quyền sở hữu tư nhân" in text_lower and "quyền thừa kế" in text_lower and "bảo hộ" in text_lower:
            is_negated = any(neg in text_lower for neg in ["không được", "chỉ bảo hộ quyền sở hữu nhà nước", "bị xóa bỏ"])
            if is_negated:
                return (
                    "SAI.",
                    "Điều 32 Hiến pháp năm 2013.",
                    "Theo Khoản 2 Điều 32 Hiến pháp năm 2013, quyền sở hữu tư nhân và quyền thừa kế được pháp luật bảo hộ.",
                    "Nhà nước công nhận và bảo hộ quyền sở hữu hợp pháp đối với thu nhập, của cải để dành, nhà ở, tư liệu sản xuất của công dân theo Điều 32 Hiến pháp năm 2013.",
                )
            return (
                "ĐÚNG.",
                "Điều 32 Hiến pháp năm 2013.",
                "Theo Khoản 2 Điều 32 Hiến pháp năm 2013, quyền sở hữu tư nhân và quyền thừa kế được pháp luật bảo hộ.",
                "Mọi người có quyền sở hữu thu nhập hợp pháp, của cải để dành, nhà ở và quyền để lại, nhận thừa kế theo quy định tại Điều 32 Hiến pháp năm 2013.",
            )

        # I. Hiệu lực thời gian VBQPPL trung ương (Khoản 1 Điều 151 Luật VBQPPL 2015: >= 45 ngày)
        if any(k in text_lower for k in ["thủ tục thông thường", "văn bản quy phạm pháp luật"]) and any(
            e in text_lower for e in ["hiệu lực thi hành", "thời điểm có hiệu lực", "có hiệu lực không sớm hơn"]
        ):
            m_eff = re.search(r"(?:sau|sớm\s+hơn)\s+(\d+)\s*ngày", text_lower)
            if m_eff:
                d_eff = int(m_eff.group(1))
                claims_bad = any(neg in text_lower for neg in ["trái", "vi phạm", "không được phép"])
                if not claims_bad:
                    if d_eff >= 45:
                        return (
                            "ĐÚNG.",
                            "Khoản 1 Điều 151 Luật Ban hành văn bản quy phạm pháp luật năm 2015.",
                            f"Theo Khoản 1 Điều 151 Luật Ban hành văn bản quy phạm pháp luật năm 2015, văn bản quy phạm pháp luật của cơ quan nhà nước ở trung ương ban hành theo thủ tục thông thường có hiệu lực không sớm hơn 45 ngày kể từ ngày thông qua hoặc ký ban hành. Mốc {d_eff} ngày (>= 45 ngày) hoàn toàn đúng luật.",
                            "Nếu văn bản trung ương ban hành theo thủ tục thông thường nhưng ấn định hiệu lực dưới 45 ngày (ví dụ 20 ngày) kể từ ngày ký thì mới vi phạm Khoản 1 Điều 151 Luật Ban hành văn bản quy phạm pháp luật năm 2015.",
                        )
                    return (
                        "SAI.",
                        "Khoản 1 Điều 151 Luật Ban hành văn bản quy phạm pháp luật năm 2015.",
                        f"Theo Khoản 1 Điều 151 Luật Ban hành văn bản quy phạm pháp luật năm 2015, văn bản quy phạm pháp luật ở trung ương ban hành theo thủ tục thông thường phải có hiệu lực không sớm hơn 45 ngày kể từ ngày thông qua hoặc ký ban hành; mốc {d_eff} ngày (< 45 ngày) là trái quy định.",
                        "Văn bản quy phạm pháp luật trung ương ban hành theo thủ tục thông thường phải quy định thời điểm có hiệu lực từ đủ 45 ngày trở lên theo Khoản 1 Điều 151 Luật Ban hành văn bản quy phạm pháp luật năm 2015.",
                    )

        # J. Tiền lương làm thêm giờ (Khoản 1 Điều 98 Bộ luật Lao động 2019: >=150% / >=200% / >=300%)
        if "làm thêm" in text_lower and "%" in text_lower:
            m_ot = re.search(r"(\d+)\s*%", text_lower)
            if m_ot and not any(neg in text_lower for neg in ["trái", "vi phạm", "thấp hơn"]):
                ot_val = int(m_ot.group(1))
                ot_floor = None
                if any(k in text_lower for k in ["nghỉ lễ", "lễ, tết", "quốc khánh", "nghỉ có hưởng lương"]):
                    ot_floor = 300
                elif "nghỉ hằng tuần" in text_lower:
                    ot_floor = 200
                elif any(k in text_lower for k in ["ngày thường", "ngày làm việc bình thường"]):
                    ot_floor = 150
                if ot_floor is not None:
                    if ot_val >= ot_floor:
                        return (
                            "ĐÚNG.",
                            "Khoản 1 Điều 98 Bộ luật Lao động năm 2019.",
                            f"Theo Khoản 1 Điều 98 Bộ luật Lao động năm 2019, mức tiền lương làm thêm giờ tối thiểu đối với trường hợp này ít nhất bằng {ot_floor}% đơn giá tiền lương hoặc tiền lương thực trả; mức {ot_val}% (>= {ot_floor}%) hoàn toàn đúng quy định pháp luật.",
                            f"Nếu người sử dụng lao động chi trả thấp hơn ngưỡng tối thiểu {ot_floor}% đối với thời gian làm thêm giờ này thì mới vi phạm Khoản 1 Điều 98 Bộ luật Lao động năm 2019.",
                        )
                    return (
                        "SAI.",
                        "Khoản 1 Điều 98 Bộ luật Lao động năm 2019.",
                        f"Theo Khoản 1 Điều 98 Bộ luật Lao động năm 2019, tiền lương làm thêm giờ trong trường hợp này phải được trả ít nhất bằng {ot_floor}%; mức {ot_val}% thấp hơn mức sàn tối thiểu luật định.",
                        f"Người sử dụng lao động bắt buộc phải trả tiền lương làm thêm giờ tối thiểu từ {ot_floor}% trở lên theo Khoản 1 Điều 98 Bộ luật Lao động năm 2019.",
                    )

        # K. Độ tuổi & lỗi xử phạt vi phạm hành chính (Điểm a Khoản 1 Điều 5 Luật XLVPHC 2012)
        if "vi phạm hành chính" in text_lower and "tuổi" in text_lower:
            m_adm_age = re.search(r"(?:đủ|tròn|mới\s+tròn)\s+(\d+)\s*tuổi", text_lower)
            if m_adm_age:
                adm_age = int(m_adm_age.group(1))
                claims_punished = any(k in text_lower for k in ["bị xử phạt", "thuộc đối tượng bị xử phạt", "bị ra quyết định phạt"]) and not any(
                    neg in text_lower for neg in ["không bị xử phạt", "không thuộc đối tượng"]
                )
                if adm_age >= 16 and claims_punished:
                    return (
                        "ĐÚNG.",
                        "Điểm a Khoản 1 Điều 5 Luật Xử lý vi phạm hành chính năm 2012.",
                        f"Theo Điểm a Khoản 1 Điều 5 Luật Xử lý vi phạm hành chính năm 2012, người từ đủ 16 tuổi trở lên bị xử phạt vi phạm hành chính về mọi vi phạm hành chính (bao gồm cả lỗi cố ý và lỗi vô ý). Với độ tuổi {adm_age} tuổi (>= 16 tuổi), chủ thể thuộc đối tượng bị xử phạt.",
                        "Nếu người thực hiện vi phạm hành chính do lỗi vô ý mới từ đủ 14 đến dưới 16 tuổi (ví dụ 15 tuổi) thì mới không bị xử phạt theo Điểm a Khoản 1 Điều 5 Luật Xử lý vi phạm hành chính năm 2012.",
                    )
                if 14 <= adm_age < 16 and "vô ý" in text_lower and claims_punished:
                    return (
                        "SAI.",
                        "Điểm a Khoản 1 Điều 5 Luật Xử lý vi phạm hành chính năm 2012.",
                        f"Theo Điểm a Khoản 1 Điều 5 Luật Xử lý vi phạm hành chính năm 2012, người từ đủ 14 tuổi đến dưới 16 tuổi chỉ bị xử phạt vi phạm hành chính về vi phạm do CỐ Ý; người {adm_age} tuổi vi phạm do lỗi vô ý không bị xử phạt.",
                        "Chỉ người từ đủ 16 tuổi trở lên mới bị xử phạt vi phạm hành chính đối với hành vi thực hiện do lỗi vô ý theo Điểm a Khoản 1 Điều 5 Luật Xử lý vi phạm hành chính năm 2012.",
                    )

        # L. Tài sản tặng cho riêng / thừa kế riêng trong thời kỳ hôn nhân (Điều 33, Điều 43 Luật HNGĐ 2014)
        if any(k in text_lower for k in ["tặng cho riêng", "thừa kế riêng"]) and "hôn nhân" in text_lower:
            if any(k in text_lower for k in ["đương nhiên trở thành tài sản chung", "luôn là tài sản chung", "thuộc tài sản chung hợp nhất của hai vợ chồng trong mọi trường hợp"]):
                return (
                    "SAI.",
                    "Điều 33 và Điều 43 Luật Hôn nhân và Gia đình năm 2014.",
                    "Theo Khoản 1 Điều 33 và Khoản 1 Điều 43 Luật Hôn nhân và Gia đình năm 2014, tài sản được thừa kế riêng hoặc được tặng cho riêng trong thời kỳ hôn nhân là tài sản riêng của vợ hoặc chồng, trừ khi có thỏa thuận nhập vào tài sản chung.",
                    "Người được tặng cho riêng hoặc thừa kế riêng có quyền chiếm hữu, sử dụng, định đoạt riêng tài sản đó theo Điều 43 Luật Hôn nhân và Gia đình năm 2014.",
                )
            if "tài sản riêng" in text_lower and any(k in text_lower for k in ["không nhập vào tài sản chung", "chứ không phải tài sản chung", "trừ khi"]):
                return (
                    "ĐÚNG.",
                    "Điều 33 và Điều 43 Luật Hôn nhân và Gia đình năm 2014.",
                    "Theo Khoản 1 Điều 43 và Khoản 1 Điều 33 Luật Hôn nhân và Gia đình năm 2014, tài sản được tặng cho riêng, thừa kế riêng trong thời kỳ hôn nhân thuộc tài sản riêng hợp pháp của người đó khi không nhập vào tài sản chung.",
                    "Chỉ khi chủ sở hữu tự nguyện thỏa thuận nhập tài sản đó vào tài sản chung thì mới trở thành tài sản chung vợ chồng theo Điều 43 Luật Hôn nhân và Gia đình năm 2014.",
                )

        # M. Thời hiệu truy cứu trách nhiệm hình sự (Khoản 2 Điều 27 Bộ luật Hình sự 2015: 5 / 10 / 15 / 20 năm)
        if "thời hiệu truy cứu trách nhiệm hình sự" in text_lower:
            m_yr27 = re.search(r"(\d+)\s*năm", text_lower)
            if m_yr27:
                yr_v = int(m_yr27.group(1))
                if any(all_k in text_lower for all_k in ["mọi tội phạm", "tất cả các tội phạm", "mọi loại tội phạm"]):
                    return (
                        "SAI.",
                        "Khoản 2 Điều 27 Bộ luật Hình sự năm 2015.",
                        f"Theo Khoản 2 Điều 27 Bộ luật Hình sự năm 2015, thời hiệu truy cứu trách nhiệm hình sự phân hóa thành 04 mức: 05 năm (ít nghiêm trọng), 10 năm (nghiêm trọng), 15 năm (rất nghiêm trọng) và 20 năm (đặc biệt nghiêm trọng), không áp dụng mức {yr_v} năm chung cho mọi tội phạm.",
                        "Đối với tội phạm nghiêm trọng thì thời hiệu truy cứu trách nhiệm hình sự là 10 năm, tội rất nghiêm trọng là 15 năm theo Khoản 2 Điều 27 Bộ luật Hình sự năm 2015.",
                    )
                sev_cap = None
                if "đặc biệt nghiêm trọng" in text_lower:
                    sev_cap = 20
                elif "rất nghiêm trọng" in text_lower:
                    sev_cap = 15
                elif "ít nghiêm trọng" in text_lower:
                    sev_cap = 5
                elif "nghiêm trọng" in text_lower:
                    sev_cap = 10
                if sev_cap is not None:
                    is_elapsed_case = any(ek in text_lower for ek in ["trôi qua", "sau ", "hết thời hiệu"])
                    claims_expired = "hết thời hiệu" in text_lower and "chưa hết thời hiệu" not in text_lower
                    if is_elapsed_case and "hết thời hiệu" in text_lower:
                        if claims_expired and yr_v >= sev_cap and any(c in text_lower for c in ["không phạm tội mới", "không cố tình trốn"]):
                            return (
                                "ĐÚNG.",
                                "Khoản 2 Điều 27 Bộ luật Hình sự năm 2015.",
                                f"Theo Khoản 2 Điều 27 Bộ luật Hình sự năm 2015, thời hiệu truy cứu trách nhiệm hình sự đối với loại tội phạm này là {sev_cap:02d} năm. Khi đã qua {yr_v} năm (>= {sev_cap} năm) mà không phạm tội mới và không trốn nã thì đã hết thời hiệu truy cứu trách nhiệm hình sự.",
                                "Nếu thời gian trôi qua chưa đủ mức luật định hoặc đối tượng phạm tội mới / cố tình trốn tránh có quyết định truy nã thì thời hiệu được tính lại theo Khoản 3 Điều 27 Bộ luật Hình sự năm 2015.",
                            )
                        if claims_expired and yr_v < sev_cap:
                            return (
                                "SAI.",
                                "Khoản 2 Điều 27 Bộ luật Hình sự năm 2015.",
                                f"Theo Khoản 2 Điều 27 Bộ luật Hình sự năm 2015, thời hiệu truy cứu trách nhiệm hình sự đối với loại tội phạm này là {sev_cap:02d} năm; mới qua {yr_v} năm (< {sev_cap} năm) nên vẫn còn thời hiệu truy cứu trách nhiệm hình sự.",
                                f"Phải hết đủ {sev_cap:02d} năm kể từ ngày phạm tội (và không phát sinh căn cứ tính lại thời hiệu) mới hết thời hiệu theo Khoản 2 Điều 27 Bộ luật Hình sự năm 2015.",
                            )
                    else:
                        if yr_v == sev_cap and "không phải" not in text_lower:
                            return (
                                "ĐÚNG.",
                                "Khoản 2 Điều 27 Bộ luật Hình sự năm 2015.",
                                f"Theo Khoản 2 Điều 27 Bộ luật Hình sự năm 2015, thời hiệu truy cứu trách nhiệm hình sự đối với loại tội phạm này là {sev_cap:02d} năm.",
                                "Thời hiệu truy cứu trách nhiệm hình sự phân hóa thành 04 mức (05 năm, 10 năm, 15 năm, 20 năm) tương ứng 04 loại tội phạm tại Khoản 2 Điều 27 Bộ luật Hình sự năm 2015.",
                            )
                        if yr_v != sev_cap:
                            return (
                                "SAI.",
                                "Khoản 2 Điều 27 Bộ luật Hình sự năm 2015.",
                                f"Theo Khoản 2 Điều 27 Bộ luật Hình sự năm 2015, thời hiệu truy cứu trách nhiệm hình sự đối với loại tội phạm này là {sev_cap:02d} năm, không phải {yr_v} năm.",
                                f"Mức thời hiệu đúng theo Khoản 2 Điều 27 Bộ luật Hình sự năm 2015 cho loại tội phạm này là {sev_cap:02d} năm.",
                            )

        # N. Từ chối nhận di sản nhằm trốn tránh nghĩa vụ tài sản (Khoản 1 Điều 620 Bộ luật Dân sự 2015)
        if "từ chối nhận di sản" in text_lower and any(k in text_lower for k in ["trốn tránh", "trốn nợ"]):
            if any(k in text_lower for k in ["không được pháp luật chấp nhận", "không được từ chối", "trừ trường hợp", "bị cấm"]):
                return (
                    "ĐÚNG.",
                    "Khoản 1 Điều 620 Bộ luật Dân sự năm 2015.",
                    "Theo Khoản 1 Điều 620 Bộ luật Dân sự năm 2015, người thừa kế có quyền từ chối nhận di sản, TRỪ trường hợp việc từ chối nhằm trốn tránh việc thực hiện nghĩa vụ tài sản của mình đối với người khác.",
                    "Nếu người thừa kế không có nghĩa vụ nợ hoặc thực hiện đầy đủ nghĩa vụ tài sản bằng tài sản riêng (không nhằm trốn tránh nghĩa vụ) thì việc từ chối nhận di sản hoàn toàn hợp pháp theo Điều 620 Bộ luật Dân sự năm 2015.",
                )
            if any(k in text_lower for k in ["vẫn có quyền tự do", "có quyền từ chối", "được phép từ chối"]):
                return (
                    "SAI.",
                    "Khoản 1 Điều 620 Bộ luật Dân sự năm 2015.",
                    "Theo Khoản 1 Điều 620 Bộ luật Dân sự năm 2015, pháp luật nghiêm cấm việc người thừa kế từ chối nhận di sản nhằm trốn tránh việc thực hiện nghĩa vụ tài sản của mình đối với người khác.",
                    "Văn bản từ chối nhận di sản lập ra nhằm trốn tránh khoản nợ đến hạn đối với chủ nợ không có giá trị pháp lý theo Khoản 1 Điều 620 Bộ luật Dân sự năm 2015.",
                )

        # O. Hòa giải tranh chấp đất đai tại UBND cấp xã (Điều 202 Luật Đất đai 2013)
        if "tranh chấp" in text_lower and "đất" in text_lower and "hòa giải" in text_lower and "cấp xã" in text_lower:
            if any(k in text_lower for k in ["có quyền từ chối không tổ chức hòa giải", "được quyền từ chối hòa giải", "không có trách nhiệm hòa giải"]):
                return (
                    "SAI.",
                    "Điều 202 Luật Đất đai năm 2013.",
                    "Theo Khoản 2 và Khoản 3 Điều 202 Luật Đất đai năm 2013, khi các bên tranh chấp đất đai không tự hòa giải được và gửi đơn đến Ủy ban nhân dân cấp xã nơi có đất tranh chấp, Chủ tịch Ủy ban nhân dân cấp xã có trách nhiệm tổ chức việc hòa giải, không được từ chối.",
                    "Ủy ban nhân dân cấp xã nơi có đất bắt buộc phải phối hợp với Mặt trận Tổ quốc cấp xã và các tổ chức thành viên tổ chức hòa giải tranh chấp đất đai theo Điều 202 Luật Đất đai năm 2013.",
                )
            if "gửi đơn đến ủy ban nhân dân cấp xã" in text_lower and any(k in text_lower for k in ["đúng quy định", "để tổ chức hòa giải", "để hòa giải"]):
                return (
                    "ĐÚNG.",
                    "Điều 202 Luật Đất đai năm 2013.",
                    "Theo Khoản 2 Điều 202 Luật Đất đai năm 2013, tranh chấp đất đai mà các bên không tự hòa giải được thì gửi đơn đến Ủy ban nhân dân cấp xã nơi có đất tranh chấp để hòa giải.",
                    "Nếu các bên tranh chấp đất đai đã tự thương lượng, hòa giải thành một cách hợp pháp thì không bắt buộc phải gửi đơn yêu cầu hòa giải.",
                )

        # P. Mối quan hệ giữa hành vi trái pháp luật và vi phạm pháp luật (Giáo trình PLĐC - 4 dấu hiệu VPPL)
        if "mọi hành vi trái pháp luật" in text_lower and "vi phạm pháp luật" in text_lower and not any(
            neg in text_lower for neg in ["không phải mọi", "không đồng nhất", "không đương nhiên"]
        ):
            return (
                "SAI.",
                "Giáo trình Pháp luật Đại cương (Chương 6: Vi phạm pháp luật và Trách nhiệm pháp lý).",
                "Vi phạm pháp luật luôn là hành vi trái pháp luật, nhưng ngược lại KHÔNG PHẢI mọi hành vi trái pháp luật đều là vi phạm pháp luật. Để cấu thành vi phạm pháp luật phải có đủ 4 dấu hiệu: là hành vi xác định, trái pháp luật, có lỗi, và do chủ thể có năng lực trách nhiệm pháp lý thực hiện.",
                "Hành vi đập phá tài sản của người mất năng lực nhận thức và điều khiển hành vi do bệnh tâm thần nặng là hành vi trái pháp luật nhưng KHÔNG phải vi phạm pháp luật vì thiếu lỗi và thiếu năng lực trách nhiệm pháp lý.",
            )

        # Q. Thời hiệu truy cứu TNHS cố định cho mọi tội phạm (Khoản 2 Điều 27 BLHS 2015)
        if "thời hiệu" in text_lower and any(k in text_lower for k in ["mọi tội phạm", "tất cả các tội phạm"]) and re.search(r"\d+\s*năm", text_lower):
            return (
                "SAI.",
                "Khoản 2 Điều 27 Bộ luật Hình sự năm 2015.",
                "Theo Khoản 2 Điều 27 Bộ luật Hình sự năm 2015, thời hiệu truy cứu trách nhiệm hình sự được phân hóa thành 04 mức theo tính chất tội phạm: 05 năm (ít nghiêm trọng), 10 năm (nghiêm trọng), 15 năm (rất nghiêm trọng), 20 năm (đặc biệt nghiêm trọng) chứ không áp dụng một mức cố định cho mọi tội phạm.",
                "Tội phạm ít nghiêm trọng chỉ có thời hiệu 05 năm, còn tội phạm đặc biệt nghiêm trọng có thời hiệu 20 năm theo Khoản 2 Điều 27 Bộ luật Hình sự năm 2015.",
            )

        # R. Năng lực pháp luật dân sự chỉ phát sinh khi thành niên (Khoản 3 Điều 16 BLDS 2015)
        if "năng lực pháp luật dân sự" in text_lower and "thành niên" in text_lower and not any(
            neg in text_lower for neg in ["không phụ thuộc", "không phải", "chứ không", "từ khi sinh ra"]
        ):
            return (
                "SAI.",
                "Khoản 3 Điều 16 Bộ luật Dân sự năm 2015.",
                "Theo Khoản 3 Điều 16 Bộ luật Dân sự năm 2015, năng lực pháp luật dân sự của cá nhân có từ khi người đó sinh ra và chấm dứt khi người đó chết, không chờ đến khi thành niên (đó là năng lực hành vi dân sự đầy đủ theo Điều 20 BLDS 2015).",
                "Trẻ sơ sinh mới chào đời đã có năng lực pháp luật dân sự (quyền có họ tên, quyền hưởng thừa kế theo di chúc/pháp luật).",
            )

        return None

    @classmethod
    def _solve_multi_true_false(cls, sub_items: list[tuple[str, str]]) -> str:
        blocks = []
        blocks.append("[BÀI GIẢI ĐA NHẬN ĐỊNH ĐÚNG / SAI — CHUẨN BAREM ĐIỂM 10 ĐHBK ĐÀ NẴNG]")
        blocks.append("Căn cứ Barem điểm 10/10: Mỗi nhận định bóc tách độc lập 3 phần (Kết luận dòng 1 -> Căn cứ -> Giải thích & Phản ví dụ):\n")

        for num_str, item_text in sub_items:
            clean_item = item_text.strip()
            matched = cls._match_canonical_legal_traps(clean_item.lower())
            if matched is not None:
                conclusion, legal_basis, explanation, counter_example = matched
            else:
                conclusion, legal_basis, explanation, counter_example = cls._synthesize_dynamic_true_false_from_rag(clean_item)

            sec3_title = (
                "**III. Ví dụ minh họa / Căn cứ thực tiễn:**"
                if conclusion.strip().upper().startswith("ĐÚNG")
                else "**III. Phản ví dụ / Ngoại lệ minh chứng:**"
            )
            item_block = f"""---
### NHẬN ĐỊNH {num_str}: "{clean_item}"
**KẾT LUẬN: {conclusion}**

**I. Căn cứ lý luận & pháp lý:**
- {legal_basis}

**II. Giải thích bản chất pháp lý:**
- {explanation}

{sec3_title}
- {counter_example}"""
            blocks.append(item_block)

        return "\n\n".join(blocks)

    @classmethod
    def _synthesize_dynamic_true_false_from_rag(cls, statement: str) -> tuple[str, str, str, str]:
        """
        Tổng hợp động câu trả lời Đúng/Sai dựa trên kết quả truy xuất Hybrid RAG.
        - Bóc tách mệnh đề cốt lõi bằng extract_core_proposition() chống Query Dilution.
        - Triệt tiêu hoàn toàn đoán mò verdict bằng heuristic match_ratio với các câu mới.
        """
        search_target = query_preprocessor.extract_core_proposition(statement) or statement

        search_res = hybrid_retriever.search(search_target, top_k=3, dense_mode="auto")
        if not search_res.results:
            return (
                "CHƯA XÁC ĐỊNH ĐỦ CĂN CỨ.",
                "Chưa tìm thấy điều luật tương ứng trong CSDL.",
                "Hệ thống không tìm thấy quy định pháp lý đủ tin cậy trong CSDL đối với nhận định này. Tuyệt đối không suy đoán cảm tính theo từ khóa.",
                "Khuyến nghị đối chiếu trực tiếp văn bản quy phạm pháp luật chuyên ngành tương ứng."
            )

        top_doc = search_res.results[0]
        if top_doc.bm25_score == 0.0 and top_doc.dense_score < 0.32:
            return (
                "CHƯA XÁC ĐỊNH ĐỦ CĂN CỨ.",
                f"Mức độ tương đồng tài liệu thấp nhất ({top_doc.title}).",
                "Truy vấn không khớp từ khóa pháp lý hoặc ngữ nghĩa đủ tin cậy với CSDL hiện có (Zero-Sycophancy: không bịa đặt kết luận).",
                "Vui lòng bổ sung bối cảnh pháp lý hoặc tra cứu trực tiếp văn bản chuyên ngành."
            )

        stat_doc = next((r for r in search_res.results if r.article_number > 0), None)
        anchor_doc = stat_doc if stat_doc is not None else top_doc
        law_full = LAW_FULL_NAMES.get(anchor_doc.law_code, anchor_doc.law_code)
        if anchor_doc.article_number > 0:
            legal_basis = f"Điều {anchor_doc.article_number} {law_full} ({anchor_doc.title})"
        else:
            legal_basis = f"{anchor_doc.title} ({law_full})"

        tb_chunks = textbook_service.search_chunks(search_target, top_k=2)
        tb_doc_text = " ".join(f"{c.summary} {c.barem_content}" for c in tb_chunks).lower()
        extra_stat_text = f"{stat_doc.title} {stat_doc.content}".lower() if (stat_doc and stat_doc != top_doc) else ""
        full_doc_text = f"{top_doc.title} {top_doc.content} {extra_stat_text} {tb_doc_text}".lower()
        stmt_lower = search_target.lower()

        stopwords = {"nhận", "định", "sau", "đây", "đúng", "hay", "sai", "ở", "và", "được", "là"}
        clean_tokens = [w for w in re.findall(r"\w+", stmt_lower) if len(w) > 1 and w not in stopwords]
        matched_tokens = [w for w in clean_tokens if w in full_doc_text]
        match_ratio = len(matched_tokens) / max(len(clean_tokens), 1)

        moi_phrases = re.findall(r"\bmọi\s+\w+(?:\s+\w+)?", stmt_lower)
        has_ungrounded_moi = bool(moi_phrases) and any(mp not in full_doc_text for mp in moi_phrases)
        has_absolute_claim = has_ungrounded_moi or any(
            k in stmt_lower for k in ["chỉ", "luôn luôn", "không bao giờ", "đều là", "bắt buộc", "trong mọi trường hợp"]
        )
        has_classification = any(k in full_doc_text for k in ["trừ trường hợp", "ngoại trừ", "nếu", "trừ khi", "đối với", "quy định như sau", "phân loại", "phân hóa", "không phải mọi"])
        has_unsupported_restriction = ("chỉ" in stmt_lower and "chỉ" not in full_doc_text)

        # Kiểm tra đảo cực phủ định & lệch chiều số học theo mệnh đề tương ứng
        doc_clauses = [c.strip() for c in re.split(r"[\.;\n]+", full_doc_text) if len(c.strip()) > 15]
        stmt_token_set = set(clean_tokens)
        best_clause = ""
        best_overlap = 0
        relevant_clauses = []
        for cl in doc_clauses:
            cl_toks = set(re.findall(r"\w+", cl))
            ov = len(stmt_token_set & cl_toks)
            if ov >= 3:
                relevant_clauses.append(cl)
            if ov > best_overlap:
                best_overlap = ov
                best_clause = cl

        stmt_words = re.findall(r"\w+", stmt_lower)
        has_negation_inversion = False
        for i in range(len(stmt_words) - 1):
            bg = f"{stmt_words[i]} {stmt_words[i + 1]}"
            prev_w = stmt_words[i - 1] if i >= 1 else ""
            prev2_w = stmt_words[i - 2] if i >= 2 else ""
            stmt_negated = prev_w in ("không", "chưa", "cấm") or (prev2_w == "không" and prev_w == "phải")
            if stmt_negated:
                continue
            if stmt_words[i] == "là" and i >= 1:
                pred_tail = " ".join(stmt_words[i + 1 : i + 3])
                if any(f"{prev_w} không phải là {pred_tail}" in cl for cl in relevant_clauses):
                    has_negation_inversion = True
                    break
            if best_clause and best_overlap >= 3 and bg in (
                "phụ thuộc", "phải chịu", "là tội", "có quyền", "được phép", "bị xử", "hồi tố", "thuộc diện", "áp dụng"
            ):
                if f"không {bg}" in best_clause or f"không phải {bg}" in best_clause or f"không phải là {bg}" in best_clause:
                    has_negation_inversion = True
                    break

        # Kiểm tra xung đột con số / chiều so sánh định lượng (ví dụ: 'từ đủ 18 tuổi' vs 'dưới 18 tuổi', con số lạ không có trong luật)
        has_numerical_conflict = False
        stmt_stripped_refs = re.sub(r"(?:điều|khoản|mục|chương|năm)\s+\d+", " ", stmt_lower)
        for num_m in re.finditer(r"\b(\d+)\b", stmt_stripped_refs):
            n_str = num_m.group(1)
            n_val = int(n_str)
            if n_val in (144, 2012, 2013, 2014, 2015, 2017, 2018, 2019, 2020, 2021):
                continue
            padded_variants = {n_str, f"{n_val:02d}"}
            word_num_map = {1: "một", 2: "hai", 3: "ba", 6: "sáu", 15: "mười lăm", 18: "mười tám", 20: "hai mươi"}
            if n_val in word_num_map:
                padded_variants.add(word_num_map[n_val])
            if not any(re.search(rf"\b{re.escape(v)}\b", full_doc_text) for v in padded_variants):
                has_numerical_conflict = True
                break
            left_ctx = stmt_stripped_refs[max(0, num_m.start() - 18) : num_m.start()]
            claims_ge = any(op in left_ctx for op in ["từ đủ", "trên", "ít nhất", "tối thiểu"])
            claims_lt = any(op in left_ctx for op in ["dưới", "chưa đủ"])
            if best_clause:
                if claims_ge and any(f"{op} {v}" in best_clause for op in ("dưới", "chưa đủ") for v in padded_variants) and not any(
                    f"từ đủ {v}" in best_clause for v in padded_variants
                ):
                    has_numerical_conflict = True
                    break
                if claims_lt and any(f"từ đủ {v}" in best_clause for v in padded_variants) and not any(
                    f"{op} {v}" in best_clause for op in ("dưới", "chưa đủ") for v in padded_variants
                ):
                    has_numerical_conflict = True
                    break

        # 1. Thời hiệu truy cứu TNHS (Điều 27 BLHS 2015 — chỉ kết luận SAI khi đồng nhất mức cố định cho mọi tội phạm hoặc lệch mức)
        if anchor_doc.law_code == "BLHS2015" and anchor_doc.article_number == 27 and (
            any(k in stmt_lower for k in ["mọi tội phạm", "tất cả các tội phạm"]) or has_numerical_conflict
        ):
            conclusion = "SAI."
            year_match = re.search(r"(\d+)\s*năm", search_target)
            if year_match and any(k in stmt_lower for k in ["mọi tội phạm", "tất cả các tội phạm"]):
                target_year = year_match.group(1)
                claim_phrase = f"cho rằng thời hiệu đối với mọi tội phạm là {target_year} năm"
            else:
                claim_phrase = "nêu không chính xác mức phân hóa thời hiệu truy cứu trách nhiệm hình sự"

            explanation = (
                f"Theo {legal_basis}, thời hiệu truy cứu trách nhiệm hình sự được phân hóa cụ thể theo tính chất và mức độ nguy hiểm của từng loại tội phạm: "
                "05 năm đối với tội phạm ít nghiêm trọng; 10 năm đối với tội phạm nghiêm trọng; 15 năm đối với tội phạm rất nghiêm trọng; "
                f"20 năm đối với tội phạm đặc biệt nghiêm trọng. Do đó, nhận định {claim_phrase} là không chính xác."
            )
            counter_example = (
                "Thời hiệu truy cứu trách nhiệm hình sự không áp dụng mức cố định chung cho mọi trường hợp, "
                "mà phân hóa thành 04 mức tương ứng (05 năm, 10 năm, 15 năm, 20 năm) tùy thuộc loại tội phạm theo Khoản 2 Điều 27 BLHS 2015."
            )
        # 2. Năng lực pháp luật dân sự của cá nhân (Điều 16 BLDS 2015 — chỉ SAI khi gắn phát sinh NLPLDS vào tuổi thành niên)
        elif (
            anchor_doc.law_code == "BLDS2015"
            and anchor_doc.article_number == 16
            and "thành niên" in stmt_lower
            and not any(neg in stmt_lower for neg in ["không phụ thuộc", "không phải", "chứ không"])
        ):
            conclusion = "SAI."
            explanation = (
                f"Theo {legal_basis}, Khoản 3 quy định rõ: 'Năng lực pháp luật dân sự của cá nhân có từ khi người đó sinh ra và chấm dứt khi người đó chết'. "
                "Do đó, năng lực pháp luật dân sự phát sinh ngay từ thời điểm cá nhân sinh ra, không phải chờ đến khi thành niên. "
                "Nhận định đã nhầm lẫn giữa Năng lực pháp luật dân sự (phát sinh từ khi sinh ra) và Năng lực hành vi dân sự (năng lực hành vi đầy đủ mới phát sinh khi thành niên theo Điều 19, 20 BLDS 2015)."
            )
            counter_example = (
                "Trẻ sơ sinh mới chào đời đã có năng lực pháp luật dân sự (như quyền có họ tên, quyền sở hữu tài sản được tặng cho hoặc hưởng thừa kế theo Điều 16 BLDS 2015)."
            )
        # 3. Mối quan hệ giữa hành vi trái pháp luật và vi phạm pháp luật
        elif "mọi hành vi trái pháp luật" in stmt_lower and "vi phạm pháp luật" in stmt_lower:
            conclusion = "SAI."
            explanation = (
                f"Căn cứ {legal_basis}: Vi phạm pháp luật luôn là hành vi trái pháp luật, nhưng ngược lại KHÔNG PHẢI mọi hành vi trái pháp luật đều là vi phạm pháp luật. "
                "Để cấu thành vi phạm pháp luật, hành vi phải thỏa mãn đồng thời cả 4 dấu hiệu bắt buộc: là hành vi xác định của con người, có tính trái pháp luật, có lỗi (cố ý hoặc vô ý), và do chủ thể có năng lực trách nhiệm pháp lý thực hiện."
            )
            counter_example = (
                "Hành vi đập phá tài sản của người mắc bệnh tâm thần nặng làm mất khả năng nhận thức và điều khiển hành vi là hành vi trái pháp luật, "
                "nhưng KHÔNG PHẢI là vi phạm pháp luật do không có lỗi và chủ thể không có năng lực trách nhiệm pháp lý."
            )
        # 4. Nhận định đảo ngược phủ định, sai lệch ngưỡng định lượng hoặc tuyệt đối hóa sai lệch
        elif has_negation_inversion or has_numerical_conflict:
            conclusion = "SAI."
            explanation = (
                f"Đối chiếu trực tiếp {legal_basis}: Nhận định đã nêu sai mốc định lượng/độ tuổi hoặc đảo ngược dấu hiệu pháp lý cốt lõi trong quy định gốc, "
                "làm sai lệch bản chất pháp lý của chế định."
            )
            counter_example = f"Căn cứ nội dung thực định tại {legal_basis}, điều kiện/ngưỡng pháp lý được quy định khác với nội dung nêu trong nhận định."
        elif has_absolute_claim and (has_classification or has_unsupported_restriction):
            conclusion = "SAI."
            explanation = (
                f"Căn cứ nội dung tại {legal_basis}: Nhận định đưa ra mệnh đề mang tính tuyệt đối hóa quy chụp, "
                "trong khi quy định pháp luật điều chỉnh quan hệ này quy định cụ thể các điều kiện giới hạn, các trường hợp phân hóa đối tượng và ngoại lệ loại trừ tương ứng."
            )
            counter_example = f"Theo nội dung {legal_basis}, quy định luôn đi kèm các trường hợp phân loại đối tượng hoặc điều kiện loại trừ cụ thể."
        # 5. Tuyệt đối KHÔNG đoán mò verdict ĐÚNG bằng heuristic match_ratio trên câu chưa có trong Ontology
        else:
            q_flags = query_preprocessor.extract_quantifier_and_polarity_flags(search_target)
            if q_flags.has_universal_quantifier or q_flags.has_restrictive_quantifier:
                conclusion = "CHỈ ĐÚNG TRONG ĐIỀU KIỆN NHẤT ĐỊNH (CẦN ĐỐI CHIẾU NGOẠI LỆ)."
                explanation = (
                    f"Nhận định có chứa từ khóa lượng từ/hạn định ({', '.join(q_flags.matched_quantifiers) or 'tuyệt đối hóa'}). "
                    f"Đối chiếu với tài liệu liên quan nhất tại {legal_basis}: {anchor_doc.content[:260].strip()}..."
                )
                counter_example = f"Cần kiểm tra các trường hợp ngoại lệ, điều kiện áp dụng cụ thể quy định tại {legal_basis}."
            else:
                conclusion = "CHƯA XÁC ĐỊNH ĐỦ CĂN CỨ KHẲNG ĐỊNH TUYỆT ĐỐI."
                explanation = (
                    f"Nhận định chưa nằm trong danh mục quy tắc tất định Tầng 2. "
                    f"Tài liệu RAG gần nhất tìm được là {legal_basis}: {anchor_doc.content[:260].strip()}..."
                )
                counter_example = f"Khuyến nghị đối chiếu nguyên văn {legal_basis} trước khi kết luận dứt khoát Đúng hoặc Sai."

        return conclusion, legal_basis, explanation, counter_example

    @classmethod
    def verify_true_false_grounding(cls, query: str) -> dict:
        """
        Tầng 2 Grounding cho bài TRUE_FALSE (tách biệt chân lý cứng với phỏng đoán):
        - CHỈ set `ground_truth_verdict` khi khớp Ontology chuẩn hoặc `_verify_statutory_thresholds`
          (hoặc nhận định nguyên văn Điều 69 Hiến pháp).
        - Với nhận định mới chưa có trong Ontology: KHÔNG đoán mò verdict, chỉ trả Top-K RAG trung lập,
          `core_proposition`, cờ lượng từ (`quantifier_flags`) và `rag_confidence`.
        """
        core_prop = query_preprocessor.extract_core_proposition(query) or (query or "").strip()
        q_lower = core_prop.lower()
        q_flags = query_preprocessor.extract_quantifier_and_polarity_flags(core_prop)

        matched = cls._match_canonical_legal_traps(q_lower)
        if matched is None:
            matched = cls._match_canonical_legal_traps((query or "").lower())

        rag_res = hybrid_retriever.search(core_prop, top_k=4, dense_mode="auto")
        rag_docs = rag_res.results or []
        top_bm25 = rag_docs[0].bm25_score if rag_docs else 0.0
        top_dense = rag_docs[0].dense_score if rag_docs else 0.0

        external_markers = [
            "tố tụng hình sự", "bltths", "tố tụng dân sự", "blttds", "tố tụng hành chính",
            "luật doanh nghiệp", "luật thương mại", "luật đầu tư", "luật cư trú",
            "luật bảo hiểm xã hội", "luật an ninh mạng", "luật giao thông",
            "nghị định 168", "nghị định 100", "luật tổ chức tòa án", "luật tổ chức viện kiểm sát",
        ]
        mentions_external = any(em in q_lower or em in (query or "").lower() for em in external_markers)
        rag_blob = " ".join(f"{r.title} {r.content}" for r in rag_docs[:2]).lower()
        stop_check = {
            "nhận", "định", "sau", "đây", "đúng", "hay", "sai", "theo", "quy", "định",
            "của", "pháp", "luật", "hiện", "hành", "đối", "với", "tối", "đa", "trong",
            "trường", "hợp", "khi", "nào", "này", "các", "mọi", "việc", "về", "và", "là", "bị", "được",
        }
        key_words = [w for w in re.findall(r"\w+", q_lower) if len(w) >= 3 and w not in stop_check]
        overlap_ratio = (sum(1 for w in key_words if w in rag_blob) / len(key_words)) if key_words else 0.0

        if not rag_docs or (top_bm25 == 0.0 and top_dense < 0.32) or mentions_external or (overlap_ratio < 0.35 and top_dense < 0.55):
            rag_confidence = "LOW"
        elif top_bm25 >= 12.0 or (top_dense >= 0.50 and overlap_ratio >= 0.45):
            rag_confidence = "HIGH"
        else:
            rag_confidence = "MEDIUM"

        if matched is not None:
            conclusion, basis, expl, counter = matched
            return {
                "ontology_matched": True,
                "ground_truth_verdict": conclusion,
                "legal_basis": basis,
                "explanation": expl,
                "counter_example": counter,
                "core_proposition": core_prop,
                "quantifier_flags": q_flags.model_dump(),
                "rag_confidence": rag_confidence,
                "rag_docs": rag_docs,
            }

        if "cơ quan duy nhất có quyền lập hiến và lập pháp" in q_lower or "quốc hội là cơ quan đại biểu cao nhất" in q_lower:
            return {
                "ontology_matched": True,
                "ground_truth_verdict": "ĐÚNG.",
                "legal_basis": "Điều 69 Hiến pháp năm 2013.",
                "explanation": "Nguyên văn Điều 69 Hiến pháp 2013 quy định Quốc hội là cơ quan đại biểu cao nhất của Nhân dân, cơ quan quyền lực nhà nước cao nhất, cơ quan duy nhất có quyền lập hiến và lập pháp.",
                "counter_example": "Không có ngoại lệ; chỉ Quốc hội có quyền lập hiến và lập pháp.",
                "core_proposition": core_prop,
                "quantifier_flags": q_flags.model_dump(),
                "rag_confidence": "HIGH",
                "rag_docs": rag_docs,
            }

        return {
            "ontology_matched": False,
            "ground_truth_verdict": None,
            "legal_basis": "",
            "explanation": "",
            "counter_example": "",
            "core_proposition": core_prop,
            "quantifier_flags": q_flags.model_dump(),
            "rag_confidence": rag_confidence,
            "rag_docs": rag_docs,
        }

    @classmethod
    def _solve_single_true_false(cls, query: str) -> str:
        core_prop = query_preprocessor.extract_core_proposition(query) or query
        q_lower = core_prop.lower()

        matched = cls._match_canonical_legal_traps(q_lower)
        if matched is None:
            matched = cls._match_canonical_legal_traps((query or "").lower())
        if matched is not None:
            conclusion, basis, expl, counter = matched
        elif "cơ quan duy nhất có quyền lập hiến và lập pháp" in q_lower or "quốc hội là cơ quan đại biểu cao nhất" in q_lower:
            conclusion = "ĐÚNG."
            basis = "Điều 69 Hiến pháp năm 2013."
            expl = "Nguyên văn Điều 69 Hiến pháp 2013 quy định: Quốc hội là cơ quan đại biểu cao nhất của Nhân dân, cơ quan quyền lực nhà nước cao nhất của nước Cộng hòa xã hội chủ nghĩa Việt Nam, cơ quan duy nhất có quyền lập hiến và lập pháp."
            counter = "Không có ngoại lệ; chỉ Quốc hội mới có thẩm quyền ban hành Hiến pháp và Luật."
        else:
            conclusion, basis, expl, counter = cls._synthesize_dynamic_true_false_from_rag(core_prop)

        sec3_title = (
            "**III. VÍ DỤ MINH HỌA / CĂN CỨ THỰC TIỄN:**"
            if conclusion.strip().upper().startswith("ĐÚNG")
            else "**III. PHẢN VÍ DỤ / NGOẠI LỆ MINH CHỨNG:**"
        )
        return f"""[BÀI GIẢI NHẬN ĐỊNH ĐÚNG / SAI — CHUẨN BAREM ĐIỂM 10 ĐHBK ĐÀ NẴNG]

**KẾT LUẬN: {conclusion}**

**I. CĂN CỨ LÝ LUẬN & PHÁP LÝ:**
- {basis}

**II. GIẢI THÍCH BẢN CHẤT PHÁP LÝ:**
- {expl}

{sec3_title}
- {counter}"""

    @classmethod
    def solve_theory_comparison(cls, query: str) -> str:
        """Giải bài tập lý luận / cơ cấu QPPL / QHPL / so sánh chế định dựa trên CSDL Giáo trình & Luật thực định."""
        q_lower = query.lower()

        # 1. Phân tích cơ cấu Quy phạm pháp luật (Giả định - Quy định - Chế tài)
        if "quy phạm pháp luật" in q_lower and any(
            k in q_lower for k in ["cơ cấu", "3 bộ phận", "ba bộ phận", "giả định", "quy định", "chế tài"]
        ):
            return cls._solve_qppl_structure_dissection(query)

        # 2. So sánh chuyên sâu Năng lực pháp luật vs Năng lực hành vi / Hành vi pháp lý vs Sự biến pháp lý
        is_compare_ask = any(w in q_lower for w in ["so sánh", "phân biệt", "khác nhau", "giống nhau"])
        if is_compare_ask and "năng lực pháp luật" in q_lower and "năng lực hành vi" in q_lower:
            return cls._solve_compare_subject_capacities()
        if is_compare_ask and "hành vi pháp lý" in q_lower and "sự biến pháp lý" in q_lower:
            return cls._solve_compare_legal_events()

        # 3. Phân tích cơ cấu Quan hệ pháp luật (Chủ thể - Khách thể - Nội dung - Sự kiện pháp lý)
        has_qhpl_structure_cue = any(
            k in q_lower for k in ["cơ cấu", "3 yếu tố", "ba yếu tố", "3 thành phần", "ba thành phần"]
        ) or ("chủ thể" in q_lower and "khách thể" in q_lower)
        if "quan hệ pháp luật" in q_lower and has_qhpl_structure_cue and not is_compare_ask:
            return cls._solve_qhpl_structure_dissection(query)

        # 3. So sánh / Phân biệt các hình thức lỗi (Cố ý trực tiếp, Cố ý gián tiếp, Vô ý vì quá tự tin, Vô ý do cẩu thả)
        has_fault_terms = any(
            k in q_lower
            for k in [
                "cố ý trực tiếp",
                "cố ý gián tiếp",
                "vô ý vì quá tự tin",
                "vô ý quá tự tin",
                "vô ý do cẩu thả",
                "vô ý cẩu thả",
                "4 hình thức lỗi",
                "bốn hình thức lỗi",
            ]
        ) or ("lỗi cố ý" in q_lower and "lỗi vô ý" in q_lower)
        if has_fault_terms and any(w in q_lower for w in ["so sánh", "phân biệt", "khác nhau", "giống nhau", "phân tích"]):
            return cls._solve_fault_comparison(query)

        tb_matches = textbook_service.search_chunks(query, top_k=3)
        search_res = hybrid_retriever.search(query, top_k=3, dense_mode="auto")
        has_lexical_grounding = bool(tb_matches) or any(r.bm25_score > 0.0 for r in search_res.results)

        if not has_lexical_grounding:
            return (
                "[THẨM ĐỊNH LÝ LUẬN PHÁP LUẬT — MINH BẠCH HỌC THUẬT]\n\n"
                "Hệ thống không tìm thấy chuyên đề giáo trình hoặc điều khoản quy phạm pháp luật tương ứng trong CSDL cho truy vấn này.\n"
                "Tuân thủ nguyên tắc Zero-Sycophancy: Không sinh khung dàn ý rỗng hoặc suy diễn thiếu căn cứ."
            )

        basis_lines: list[str] = []
        analysis_blocks: list[str] = []
        summary_lines: list[str] = []

        top_tb_score = float(tb_matches[0].score) if tb_matches else 0.0
        selected_tb = [
            m for idx, m in enumerate(tb_matches[:2])
            if idx == 0 or float(m.score) >= top_tb_score * 0.55
        ]
        for m in selected_tb:
            lb_str = "; ".join(m.legal_basis) if m.legal_basis else m.chapter_title
            basis_lines.append(f"- Giáo trình Pháp luật Đại cương ({m.chapter_title} — {m.section_title}): {lb_str}.")
            analysis_blocks.append(f"### {m.section_title}\n{m.barem_content.strip()}")
            if m.summary:
                summary_lines.append(f"- {m.summary.strip()}")
        if selected_tb:
            summary_lines.append(
                "- Ví dụ & vận dụng thực tiễn: Khi giải quyết câu hỏi tự luận hoặc tình huống liên quan, cần đối chiếu trực tiếp các tiêu chí lý luận nêu trên với quy định pháp luật thực định hiện hành của Nhà nước Cộng hòa xã hội chủ nghĩa Việt Nam."
            )

        for r in search_res.results[:3]:
            if tb_matches and r.bm25_score <= 0.0:
                continue
            if r.law_code in ("GIAO_TRINH_PLDC", "GIAO_TRINH_CHUNK"):
                if not analysis_blocks:
                    analysis_blocks.append(f"### {r.title}\n{r.content.strip()[:1200]}")
                continue
            law_full = LAW_FULL_NAMES.get(r.law_code, r.law_code)
            cite_line = f"- Điều {r.article_number} {law_full} ({r.title})." if r.article_number > 0 else f"- {r.title} ({law_full})."
            if cite_line not in basis_lines:
                basis_lines.append(cite_line)
            snippet = r.content.strip()[:800]
            if len(analysis_blocks) < 3:
                analysis_blocks.append(f"### Quy định thực định — {r.title} ({law_full})\n{snippet}")

        basis_text = "\n".join(basis_lines) if basis_lines else "- Giáo trình Pháp luật Đại cương (Khoa CNTT — ĐHBK Đà Nẵng)."
        analysis_text = "\n\n".join(analysis_blocks)
        summary_text = "\n".join(summary_lines) if summary_lines else "- Khi làm bài thi tự luận cần nêu rõ căn cứ pháp lý, phân tách rạch ròi các tiêu chí lý luận (như Chủ thể, Khách thể, Nội dung hoặc Giả định, Quy định, Chế tài; Lý trí và Ý chí) và lấy ví dụ thực tiễn tương ứng."

        return f"""[BÀI GIẢI LÝ LUẬN PHÁP LUẬT — CHUẨN BAREM ĐIỂM 10 ĐHBK ĐÀ NẴNG]

**I. CĂN CỨ LÝ LUẬN & PHÁP LÝ:**
{basis_text}

**II. NỘI DUNG PHÂN TÍCH & ĐỐI CHIẾU CHUẨN BAREM:**
{analysis_text}

**III. TỔNG HỢP TRỌNG TÂM & VẬN DỤNG THỰC TIỄN:**
{summary_text}"""

    @classmethod
    def _lookup_verified_article(cls, query: str) -> Optional[dict]:
        """Tra cứu điều luật có thật trong CSDL SQLite nếu đề bài dẫn chiếu cụ thể."""
        m_art = re.search(r"Điều\s+(\d+)", query, re.IGNORECASE)
        if not m_art:
            return None
        art_num = int(m_art.group(1))
        q_low = query.lower()

        # Văn bản lịch sử đã hết hiệu lực (1946/1959/1980/1992/1985/1995/1999/2005) không có trong CSDL hiện hành
        if re.search(
            r"(?:bộ\s+luật\s+dân\s+sự|blds)\s*(?:năm\s+)?(?:1995|2005)"
            r"|(?:bộ\s+luật\s+hình\s+sự|blhs)\s*(?:năm\s+)?(?:1985|1999)"
            r"|(?:hiến\s+pháp|hp)\s*(?:năm\s+)?(?:1946|1959|1980|1992)",
            q_low,
        ):
            return None

        code_hint = None
        if any(w in q_low for w in ["blhs", "hình sự"]):
            code_hint = "BLHS2015"
        elif any(w in q_low for w in ["blds", "dân sự"]):
            code_hint = "BLDS2015"
        elif any(w in q_low for w in ["bllđ", "blld", "lao động"]):
            code_hint = "BLLD2019"
        elif any(w in q_low for w in ["hngđ", "hôn nhân"]):
            code_hint = "HNGD2014"
        elif any(w in q_low for w in ["hiến pháp", "hp 2013"]):
            code_hint = "HP2013"
        elif any(w in q_low for w in ["144"]):
            code_hint = "ND1442021"
        elif any(w in q_low for w in ["xlvphc", "vi phạm hành chính"]):
            code_hint = "XLVPHC2012"

        conn = sqlite3.connect(get_database_path())
        conn.row_factory = sqlite3.Row
        try:
            if code_hint:
                row = conn.execute(
                    "SELECT law_code, law_name, article_number, title, content FROM law_articles WHERE law_code=? AND article_number=? LIMIT 1",
                    (code_hint, art_num),
                ).fetchone()
                return dict(row) if row else None
            row = conn.execute(
                "SELECT law_code, law_name, article_number, title, content FROM law_articles WHERE article_number=? LIMIT 1",
                (art_num,),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    @classmethod
    def dissect_qppl_text(cls, clause_text: str, law_label: str = "văn bản quy phạm pháp luật") -> dict[str, str]:
        """
        Bóc tách chuẩn xác 3 bộ phận Giả định - Quy định - Chế tài và hình thức Thực hiện pháp luật
        tương ứng với từng loại quy phạm (cấm đoán, bắt buộc, trao quyền, loại trừ/nguyên tắc).
        """
        clean_c = re.sub(r"\s+", " ", (clause_text or "")).strip().strip("\"'“”").rstrip(".")
        clean_low = clean_c.lower()

        def _make_empowering(gd_str: str, qd_str: str) -> dict[str, str]:
            return {
                "norm_kind": "EMPOWERING",
                "gia_dinh": f"\"{gd_str}\" — xác định chủ thể được ghi nhận quyền và phạm vi quan hệ xã hội tương ứng.",
                "quy_dinh": f"\"{qd_str}\" — quy phạm trao quyền (cho phép), xác lập phạm vi quyền tự do xử sự hợp pháp của chủ thể được Nhà nước công nhận và bảo hộ.",
                "che_tai": f"**Không có** (quy phạm trao quyền không quy định trực tiếp bộ phận chế tài; cơ chế bảo đảm nằm ở các quy phạm xử lý hành vi cản trở hoặc lạm dụng quyền liên quan đến {law_label}).",
                "structure_note": "Quy phạm trao quyền thể hiện trực tiếp 2 bộ phận (Giả định và Quy định); không có bộ phận Chế tài đi kèm trực tiếp.",
                "realization_mode": "Sử dụng pháp luật (chủ thể tự do ý chí lựa chọn thực hiện hoặc không thực hiện quyền chủ thể trong khuôn khổ pháp luật cho phép và được Nhà nước bảo hộ).",
            }

        def _make_prohibitory(gd_str: str, qd_str: str) -> dict[str, str]:
            return {
                "norm_kind": "PROHIBITORY",
                "gia_dinh": f"\"{gd_str}\" — xác định phạm vi chủ thể và hoàn cảnh thực tế chịu sự điều chỉnh.",
                "quy_dinh": f"\"{qd_str}\" — quy định cấm đoán trực tiếp, buộc chủ thể kiềm chế không thực hiện hành vi bị cấm.",
                "che_tai": f"**Không có** trực tiếp trong điều khoản này (viện dẫn hệ thống: nếu chủ thể làm trái điều cấm tại {law_label}, biện pháp xử lý sẽ dẫn chiếu tới chế tài hành chính, kỷ luật, dân sự hoặc hình sự tương ứng).",
                "structure_note": "Quy phạm cấm đoán thể hiện trực tiếp 2 bộ phận (Giả định và Quy định); bộ phận Chế tài thiết kế theo kỹ thuật viện dẫn hệ thống.",
                "realization_mode": "Tuân thủ pháp luật (kiềm chế không làm điều pháp luật cấm).",
            }

        def _make_mandatory(gd_str: str, qd_str: str) -> dict[str, str]:
            return {
                "norm_kind": "MANDATORY",
                "gia_dinh": f"\"{gd_str}\" — xác định chủ thể và điều kiện, hoàn cảnh phát sinh nghĩa vụ pháp lý.",
                "quy_dinh": f"\"{qd_str}\" — mệnh lệnh bắt buộc chỉ rõ nghĩa vụ pháp lý mà chủ thể phải thực hiện bằng hành động tích cực.",
                "che_tai": f"**Không có** trực tiếp trong điều khoản này (viện dẫn hệ thống: nếu chủ thể không thực hiện hoặc thực hiện không đúng nghĩa vụ tại {law_label} sẽ chịu chế tài theo quy định pháp luật liên quan).",
                "structure_note": "Quy phạm bắt buộc thể hiện trực tiếp 2 bộ phận (Giả định và Quy định); không có bộ phận Chế tài trực tiếp.",
                "realization_mode": "Thi hành (chấp hành) pháp luật — chủ thể chủ động thực hiện nghĩa vụ pháp lý bằng hành động tích cực.",
            }

        def _make_civil_sanction(gd_str: str, ct_str: str) -> dict[str, str]:
            return {
                "norm_kind": "CIVIL_SANCTION",
                "gia_dinh": f"\"{gd_str}\" — xác định chủ thể và tình huống giao dịch/hành vi phát sinh.",
                "quy_dinh": f"Đặt ra yêu cầu tuân thủ điều kiện hợp pháp tương ứng của {law_label}.",
                "che_tai": f"\"{ct_str}\" — chế tài dân sự bất lợi (tuyên bố giao dịch vô hiệu hoặc buộc bồi thường khôi phục tình trạng ban đầu).",
                "structure_note": "Quy phạm xác lập điều kiện hợp pháp kết hợp chế tài dân sự trực tiếp.",
                "realization_mode": "Tuân thủ và Thi hành pháp luật khi xác lập, thực hiện giao dịch dân sự hợp pháp.",
            }

        def _make_principle(gd_str: Optional[str], qd_str: str) -> dict[str, str]:
            gd_final = (
                f"\"{gd_str}\" — xác định tình huống, phạm vi đối tượng hoặc hoàn cảnh pháp lý được xem xét."
                if gd_str
                else f"Các cơ quan, tổ chức, cá nhân khi tham gia hoặc giải quyết quan hệ xã hội thuộc phạm vi điều chỉnh của {law_label}."
            )
            return {
                "norm_kind": "PRINCIPLE_OR_DEFINITION",
                "gia_dinh": gd_final,
                "quy_dinh": f"Xác lập chuẩn mực, ngoại lệ pháp lý hoặc nguyên tắc chung: \"{qd_str}\".",
                "che_tai": f"**Không có** (quy phạm nguyên tắc/định nghĩa không quy định trực tiếp chế tài; mọi hành vi làm trái chuẩn mực tại {law_label} được xử lý theo các quy phạm chế tài tương ứng).",
                "structure_note": "Quy phạm định nghĩa/nguyên tắc hoặc loại trừ trách nhiệm (xác lập chuẩn mực pháp lý chung cho hệ thống pháp luật).",
                "realization_mode": "Làm cơ sở nhận thức và bảo đảm thống nhất cho các hình thức Tuân thủ, Thi hành, Sử dụng và Áp dụng pháp luật.",
            }

        # 0. Quy phạm định nghĩa pháp lý (câu đơn xác lập khái niệm "X là ...")
        if "." not in clean_c:
            m_def = re.match(
                r"^([A-ZĐÀ-Ỹ][^;.]{1,65}?)\s+(là\s+(?:khả\s+năng|hành\s+vi|tình\s+thế|sự\s+ngừng\s+việc|"
                r"người\s+do|những\s+quy\s+định|việc\s+|sự\s+kiện|sự\s+thỏa\s+thuận|tổ\s+chức|hình\s+thức|"
                r"biện\s+pháp|chế\s+độ|tài\s+sản|loại\s+|cơ\s+quan\s+).+)$",
                clean_c,
                re.IGNORECASE,
            )
            if m_def:
                return _make_principle(m_def.group(1).strip(), m_def.group(2).strip())

        # 1. Quy phạm cấm đoán hình sự / hành chính có chế tài trực tiếp (không bị phủ định bởi 'không')
        m_punish = re.search(
            r"^(.+?)\s*,?\s*(?<!không\s)(?<!chưa\s)(thì\s+bị\s+phạt\s+.+|bị\s+phạt\s+tiền\s+.+|thì\s+bị\s+xử\s+lý\s+.+|(?:phải\s+)?bị\s+xử\s+phạt\s+.+)$",
            clean_c,
            re.IGNORECASE,
        )
        if m_punish:
            gd = m_punish.group(1).strip().rstrip(",")
            ct = m_punish.group(2).strip()
            if not gd.lower().endswith((" không", " chưa", " chẳng")):
                return {
                    "norm_kind": "PROHIBITORY_PUNITIVE",
                    "gia_dinh": f"\"{gd}\" — xác định chủ thể (người có năng lực trách nhiệm pháp lý) và hoàn cảnh, điều kiện thực hiện hành vi nguy hiểm cho xã hội.",
                    "quy_dinh": "Thể hiện dưới dạng **Quy định ẩn (ngầm định cấm đoán)**: Nhà nước nghiêm cấm mọi chủ thể thực hiện hành vi được mô tả ở bộ phận giả định.",
                    "che_tai": f"\"{ct}\" — nêu trực tiếp biện pháp cưỡng chế nhà nước (hình phạt / chế tài hành chính) dự kiến áp dụng đối với chủ thể vi phạm.",
                    "structure_note": "Quy phạm cấm đoán thể hiện trực tiếp 2 bộ phận (Giả định và Chế tài); bộ phận Quy định được ẩn đi theo kỹ thuật lập pháp rút gọn.",
                    "realization_mode": "Tuân thủ pháp luật (chủ thể kiềm chế không thực hiện hành vi bị pháp luật cấm dưới dạng xử sự không hành động; nếu vi phạm sẽ bị Áp dụng pháp luật xử lý theo chế tài nêu trên).",
                }

        # 2. Quy phạm mở đầu trực tiếp bằng lệnh cấm tuyệt đối ('Nghiêm cấm ...', 'Cấm ...', 'Không ai được ...')
        if clean_low.startswith(("nghiêm cấm ", "cấm ", "không ai được ")):
            return {
                "norm_kind": "PROHIBITORY",
                "gia_dinh": f"Mọi cơ quan, tổ chức, cá nhân khi tham gia quan hệ xã hội thuộc phạm vi điều chỉnh của {law_label} (bộ phận Giả định xác định diện chủ thể phổ quát).",
                "quy_dinh": f"\"{clean_c}\" — quy định cấm đoán trực tiếp, buộc mọi chủ thể kiềm chế không thực hiện hành vi bị pháp luật nghiêm cấm.",
                "che_tai": f"Bộ phận **Chế tài ẩn (viện dẫn hệ thống)**: Chủ thể vi phạm điều cấm tại {law_label} sẽ bị áp dụng chế tài hành chính, kỷ luật, dân sự hoặc hình sự tương ứng.",
                "structure_note": "Quy phạm cấm đoán trực tiếp; bộ phận Chế tài được thiết kế theo kỹ thuật viện dẫn hệ thống.",
                "realization_mode": "Tuân thủ pháp luật (kiềm chế không làm điều pháp luật cấm).",
            }

        # 3. Cấu trúc giả định - hệ quả tường minh qua liên từ 'thì' ('Khi/Trường hợp/Người nào/... thì ...')
        m_thi = re.search(r"^(.{12,}?)\s*,?\s*\bthì\s+(.+)$", clean_c, re.IGNORECASE)
        if m_thi:
            gd_t = m_thi.group(1).strip().rstrip(",")
            rhs_t = m_thi.group(2).strip()
            rhs_low = rhs_t.lower()
            if rhs_low.startswith(("không phải chịu", "không phải là tội phạm", "không bị xử phạt", "không phải bồi thường", "không vô hiệu")):
                return _make_principle(gd_t, f"thì {rhs_t}")
            if re.search(r"^(?:[^,;]{0,45}?\s+)?(?:có\s+quyền|được\s+quyền|được\s+phép|được\s+hưởng)\b", rhs_low) and not re.search(
                r"\bkhông\s+(?:có\s+quyền|được\s+quyền|được\s+phép)\b", rhs_low
            ):
                return _make_empowering(gd_t, rhs_t)
            if rhs_low.startswith(("không có quyền", "không được quyền", "không được ")):
                return _make_prohibitory(gd_t, rhs_t)
            if rhs_low.startswith(("phải ", "có nghĩa vụ ", "có trách nhiệm ")) and not rhs_low.startswith("phải là "):
                if "bồi thường" in rhs_low:
                    return _make_civil_sanction(gd_t, f"thì {rhs_t}")
                return _make_mandatory(gd_t, rhs_t)
            if rhs_low.startswith("vô hiệu") or "bị vô hiệu" in rhs_low:
                return _make_civil_sanction(gd_t, f"thì {rhs_t}")
            return _make_principle(gd_t, f"thì {rhs_t}")

        # 4. Quy phạm loại trừ trách nhiệm / định nghĩa phủ định ('... không phải là tội phạm', '... không phải bồi thường', '... không vô hiệu')
        m_excl = re.search(
            r"^(.+?)\s+(không\s+phải\s+là\s+.+|không\s+phải\s+chịu\s+.+|không\s+bị\s+xử\s+phạt\s+.+|không\s+phải\s+bồi\s+thường\s+.+|không\s+được\s+bồi\s+thường\s+.+|không\s+vô\s+hiệu.+|không\s+áp\s+dụng\s+đối\s+với\s+.+)$",
            clean_c,
            re.IGNORECASE,
        )
        if m_excl:
            gd_e = m_excl.group(1).strip().rstrip(",")
            qd_e = m_excl.group(2).strip()
            # Lưu ý: Nếu sau 'không phải là chủ sở hữu' lại có 'có quyền ...' (vd Điều 186 BLDS) thì tách tại 'có quyền'
            m_emp_after_copula = re.search(r"^(không\s+phải\s+là\s+[^,;]+?)\s+(có\s+quyền\s+.+|được\s+quyền\s+.+|được\s+phép\s+.+)$", qd_e, re.IGNORECASE)
            if m_emp_after_copula:
                return _make_empowering(f"{gd_e} {m_emp_after_copula.group(1)}".strip(), m_emp_after_copula.group(2).strip())
            return _make_principle(gd_e, qd_e)

        # 5. Quy phạm hạn chế / tước quyền ('... không có quyền ...', '... không được quyền ...')
        m_no_right = re.search(
            r"^(.+?)\s+(không\s+có\s+quyền\s+.+|không\s+được\s+quyền\s+.+|không\s+được\s+phép\s+.+)$",
            clean_c,
            re.IGNORECASE,
        )
        if m_no_right:
            gd_nr = m_no_right.group(1).strip().rstrip(",")
            qd_nr = m_no_right.group(2).strip()
            return _make_prohibitory(gd_nr, qd_nr)

        # 6. Quy phạm định nghĩa ('X là ...' ở đầu câu mà không phải mệnh đề chủ thể 'Người nào là...')
        if re.match(r"^(?:Điều\s+cấm\s+của\s+luật|Giao\s+dịch\s+dân\s+sự|Hợp\s+đồng|Tội\s+phạm|Vi\s+phạm|Thời\s+hiệu|Di\s+sản|Thừa\s+kế|Đối\s+tượng\s+chịu\s+sự\s+tác\s+động|Văn\s+bản\s+quy\s+phạm)\b[^,;]{0,45}?\blà\s+", clean_c):
            return _make_principle(None, clean_c)

        # 7. Quy phạm có từ khóa nghĩa vụ / cấm đoán / trao quyền / chế tài dân sự tường minh (bảo vệ ranh giới từ và phủ định)
        m_deontic = re.search(
            r"^(.+?)\s+(?<!nếu\s)(?<!mà\s)(?<!không\s)(?<!chưa\s)(?<!chẳng\s)"
            r"(không\s+được\s+.+|nghiêm\s+cấm\s+.+|(?<!điều\s)cấm\s+.+|phải\s+(?!là\b).+|có\s+nghĩa\s+vụ\s+.+|có\s+trách\s+nhiệm\s+.+|"
            r"có\s+quyền\s+(?!,\s*(?:lợi\s+ích|nghĩa\s+vụ)).+|được\s+quyền\s+.+|được\s+phép\s+.+|được\s+hưởng\s+.+|tự\s+do\s+.+|bị\s+vô\s+hiệu.*)$",
            clean_c,
            re.IGNORECASE,
        )
        if m_deontic:
            gd = m_deontic.group(1).strip().rstrip(",")
            qd = m_deontic.group(2).strip()
            qd_low = qd.lower()
            gd_low = gd.lower()
            if not gd_low.endswith((" không", " chưa", " chẳng", " điều", " vi phạm điều")):
                if qd_low.startswith(("có quyền", "được quyền", "được phép", "được hưởng", "tự do")):
                    return _make_empowering(gd, qd)
                if qd_low.startswith(("không được", "nghiêm cấm", "cấm")):
                    inanimate_starts = ("phần di sản", "tài sản", "thừa kế theo pháp luật", "giao dịch", "nội dung", "văn bản")
                    if gd_low.startswith(inanimate_starts):
                        return _make_principle(None, clean_c)
                    return _make_prohibitory(gd, qd)
                if qd_low.startswith(("phải", "có nghĩa vụ", "có trách nhiệm")):
                    return _make_mandatory(gd, qd)
                if "vô hiệu" in qd_low:
                    return _make_civil_sanction(gd, qd)

        # 8. Quy phạm nhiệm vụ / nguyên tắc Hiến pháp ('Chủ thể ... tuyệt đối trung thành / có nhiệm vụ ...')
        m_const = re.match(
            r"^([A-ZĐÀ-Ỹ][^,;]{3,80}?)\s+((?:tuyệt\s+đối\s+trung\s+thành|có\s+nhiệm\s+vụ|thực\s+hiện\s+nhiệm\s+vụ)\s+.+)$",
            clean_c,
            re.IGNORECASE,
        )
        if m_const:
            return _make_mandatory(m_const.group(1).strip().rstrip(","), m_const.group(2).strip())

        return _make_principle(None, clean_c)

    @classmethod
    def _solve_qppl_structure_dissection(cls, query: str) -> str:
        """Giải bài tập phân tích cơ cấu 3 bộ phận của Quy phạm pháp luật (Giả định - Quy định - Chế tài)."""
        quoted_m = re.search(r"[\"'“‘](.{20,}?)[\"'”’]", query, re.DOTALL)
        verified_art = cls._lookup_verified_article(query)

        if verified_art:
            law_full = LAW_FULL_NAMES.get(verified_art["law_code"], verified_art["law_name"])
            basis_line = f"- Điều {verified_art['article_number']} {law_full} ({verified_art['title']})."
            law_short = f"Điều {verified_art['article_number']} {law_full}"
        else:
            m_ref = re.search(r"\((Điều\s+\d+[^)]+)\)", query, re.IGNORECASE)
            if m_ref:
                ref_label = re.sub(r"\s+", " ", m_ref.group(1)).strip()
                basis_line = (
                    "- Giáo trình Pháp luật Đại cương — Chương 3: Quy phạm pháp luật và Thực hiện pháp luật.\n"
                    f"- Nguồn trích dẫn theo đề bài: {ref_label} (nguyên văn trích dẫn trực tiếp)."
                )
                law_short = ref_label
            else:
                basis_line = "- Giáo trình Pháp luật Đại cương — Chương 3: Quy phạm pháp luật và Thực hiện pháp luật."
                law_short = "quy phạm pháp luật nêu trong đề bài"

        if quoted_m:
            raw_quoted = re.sub(r"\s+", " ", quoted_m.group(1)).strip().rstrip(".")
            cleaned_lead = re.sub(
                r"^(?:[\(\[]\s*)?(?:Điểm\s+[a-zđ]\s+)?(?:Khoản\s+\d+\s+)?Điều\s+\d+[^:—\-]{0,65}?(?:[\)\]]\s*)?[:—\-]\s*",
                "",
                raw_quoted,
                flags=re.IGNORECASE,
            ).strip()
            target_clause = re.sub(
                r"(?:\s*[-–—]\s*|\s*[\(\[])(?:Điểm\s+[a-zđ]\s+)?(?:Khoản|Điều)\s+[^)\]]+[\)\]]?\s*$",
                "",
                cleaned_lead,
                flags=re.IGNORECASE,
            ).strip().rstrip(".")
        elif verified_art:
            first_ln = next(
                (re.sub(r"^\d+[\.\)]\s*", "", ln.strip()) for ln in verified_art["content"].splitlines() if len(ln.strip()) > 25),
                verified_art["content"].strip(),
            )
            target_clause = first_ln.rstrip(".")
        else:
            target_clause = "Người nào vô ý làm chết người, thì bị phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 01 năm đến 05 năm"
            basis_line = (
                "- Giáo trình Pháp luật Đại cương — Chương 3: Quy phạm pháp luật.\n"
                "- Ví dụ minh họa thực định: Khoản 1 Điều 128 Bộ luật Hình sự năm 2015 (Tội vô ý làm chết người)."
            )
            law_short = "Khoản 1 Điều 128 Bộ luật Hình sự năm 2015"

        dis = cls.dissect_qppl_text(target_clause, law_label=law_short)
        norm_kind = dis["norm_kind"]
        if norm_kind == "EMPOWERING":
            practical_example = (
                f"Trong tình huống thực tiễn, khi công dân hoặc tổ chức rơi vào hoàn cảnh nêu tại bộ phận Giả định của {law_short}, "
                "chủ thể hoàn toàn tự do ý chí lựa chọn thực hiện hoặc không thực hiện quyền chủ thể hợp pháp của mình mà không ai được cản trở trái pháp luật."
            )
        elif norm_kind == "MANDATORY":
            practical_example = (
                f"Trong tình huống thực tiễn, khi phát sinh điều kiện nêu tại bộ phận Giả định của {law_short}, "
                "chủ thể bắt buộc phải chủ động thực hiện đầy đủ nghĩa vụ pháp lý bằng hành động tích cực (Thi hành pháp luật); nếu trốn tránh sẽ bị áp dụng chế tài tương ứng."
            )
        elif norm_kind in ("PROHIBITORY_PUNITIVE", "PROHIBITORY"):
            practical_example = (
                f"Ví dụ tình huống thực tiễn: Công dân có đầy đủ năng lực trách nhiệm pháp lý khi gặp hoàn cảnh nêu tại bộ phận Giả định của {law_short} "
                "phải kiềm chế không vi phạm điều cấm (Tuân thủ pháp luật); nếu vẫn thực hiện hành vi trái quy phạm dẫn đến hậu quả luật định thì cơ quan có thẩm quyền sẽ Áp dụng pháp luật để xử lý theo bộ phận Chế tài."
            )
        else:
            practical_example = (
                f"Ví dụ tình huống thực tiễn: Khi cơ quan nhà nước có thẩm quyền xem xét, giải quyết vụ việc phát sinh trong phạm vi điều chỉnh của {law_short}, "
                "chuẩn mực tại bộ phận Quy định là căn cứ bắt buộc để xác định quyền, nghĩa vụ hoặc trách nhiệm pháp lý của các chủ thể liên quan."
            )

        return f"""[BÀI GIẢI PHÂN TÍCH CƠ CẤU QUY PHẠM PHÁP LUẬT — CHUẨN BAREM ĐIỂM 10 ĐHBK ĐÀ NẴNG]

**I. CĂN CỨ LÝ LUẬN & NGUYÊN VĂN QUY PHẠM:**
- Giáo trình Pháp luật Đại cương — Chương 3: Khái niệm và cơ cấu 3 bộ phận của Quy phạm pháp luật.
{basis_line}
- Nội dung quy phạm phân tích: "{target_clause}."

**II. BÓC TÁCH CƠ CẤU 3 BỘ PHẬN CỦA QUY PHẠM PHÁP LUẬT:**
1. **Bộ phận Giả định** *(Trả lời câu hỏi: Ai? Khi nào? Trong điều kiện, hoàn cảnh nào?)*:
   - Nội dung xác định: {dis['gia_dinh']}

2. **Bộ phận Quy định** *(Trả lời câu hỏi: Chủ thể được làm gì, không được làm gì hoặc phải làm gì?)*:
   - Nội dung xác định: {dis['quy_dinh']}

3. **Bộ phận Chế tài** *(Trả lời câu hỏi: Hậu quả pháp lý bất lợi nào dự kiến áp dụng khi vi phạm?)*:
   - Nội dung xác định: {dis['che_tai']}

**III. NHẬN XÉT KỸ THUẬT LẬP PHÁP, HÌNH THỨC THỰC HIỆN & VÍ DỤ VẬN DỤNG:**
- Kỹ thuật lập pháp: {dis['structure_note']}
- Hình thức thực hiện pháp luật tương ứng: {dis['realization_mode']}
- Minh họa vận dụng thực tiễn: {practical_example}"""

    @classmethod
    def _solve_qhpl_structure_dissection(cls, query: str) -> str:
        """Giải bài tập phân tích cơ cấu Quan hệ pháp luật (Chủ thể - Khách thể - Nội dung - Sự kiện pháp lý)."""
        q_low = query.lower()
        org_connectors = r"(?:Cổ\s+phần|cổ\s+phần|TNHH|Trách\s+nhiệm\s+hữu\s+hạn|trách\s+nhiệm\s+hữu\s+hạn|Tư\s+nhân|tư\s+nhân|Thương\s+mại|thương\s+mại|Dịch\s+vụ|dịch\s+vụ|Đại\s+học|đại\s+học|phường|quận|huyện|xã|thành\s+phố|tỉnh|cấp\s+xã)"
        actor_pat = re.compile(
            rf"\b(Ông|ông|Bà|bà|Anh|anh|Chị|chị|Công\s+ty|Doanh\s+nghiệp|Trường|Ủy\s+ban\s+nhân\s+dân)\s+"
            rf"((?:{org_connectors}\s+)*[{UPPER_VN}][{LOWER_VN}0-9]*(?:\s+(?:{org_connectors}|[{UPPER_VN}][{LOWER_VN}0-9]*)){{0,5}})(?:\s*\(([^)]+)\))?"
        )
        actors = []
        actor_spans = []
        seen_a = set()
        for m_act in actor_pat.finditer(query):
            pref, nm, ext = m_act.group(1), m_act.group(2), m_act.group(3) or ""
            key = nm.strip().lower()
            if key in seen_a or key in {"hãy", "phân", "dân", "pháp", "nhà", "đà nẵng", "hà nội"}:
                continue
            seen_a.add(key)
            norm_pref = re.sub(r"\s+", " ", pref.strip())
            norm_pref = norm_pref[0].upper() + norm_pref[1:]
            label = f"{norm_pref} {nm.strip()}" + (f" ({ext.strip()})" if ext.strip() else "")
            actors.append(label)
            actor_spans.append((label, norm_pref.lower(), m_act.start(), m_act.end()))

        money_m = re.search(r"(\d+(?:[\.,]\d+)?\s*(?:tỷ|triệu|nghìn)\s*đồng(?:\s*/\s*tháng)?)", query, re.IGNORECASE)
        dur_m = re.search(r"(\d+\s*(?:tháng|năm|ngày))", query, re.IGNORECASE)
        money_str = money_m.group(1) if money_m else "giá trị thỏa thuận hợp pháp"
        dur_str = f" trong thời hạn {dur_m.group(1)}" if dur_m else ""

        p1 = actors[0] if len(actors) >= 1 else "Bên thứ nhất (cá nhân/tổ chức đủ năng lực chủ thể)"
        p2 = actors[1] if len(actors) >= 2 else "Bên thứ hai (cá nhân/tổ chức đối ứng đủ năng lực chủ thể)"
        between_low = query[actor_spans[0][3] : actor_spans[1][2]].lower() if len(actor_spans) >= 2 else ""

        if any(k in q_low for k in ["thuê nhà", "thuê căn", "thuê mặt bằng", "thuê phòng", "thuê tài sản", "hợp đồng thuê", "cho thuê"]) or bool(
            re.search(r"\bcho\b[^.]{1,45}\bthuê\b", q_low)
        ):
            first_is_landlord = "cho" in between_low and "của" not in between_low
            p_tenant, p_landlord = (p2, p1) if first_is_landlord else (p1, p2)
            domain_lbl = "Quan hệ pháp luật dân sự về hợp đồng thuê tài sản/nhà ở"
            legal_basis = "Điều 16, Điều 19, Điều 20, Điều 116, Điều 117 và Điều 158 Bộ luật Dân sự năm 2015."
            obj_desc = f"Quyền sử dụng hợp pháp đối với nhà ở/tài sản thuê{dur_str} và khoản tiền thuê ({money_str})."
            rights_duties = (
                f"- Đối với bên thuê ({p_tenant}): Có quyền nhận bàn giao và sử dụng ổn định nhà ở/tài sản thuê đúng công năng{dur_str}; "
                f"có nghĩa vụ trả đủ tiền thuê ({money_str}) đúng kỳ hạn, giữ gìn tài sản và hoàn trả khi hết hạn hợp đồng.\n"
                f"   - Đối với bên cho thuê ({p_landlord}): Có quyền nhận tiền thuê ({money_str}) và nhận lại tài sản khi hết hạn; "
                "có nghĩa vụ bàn giao nhà ở/tài sản đúng thỏa thuận và bảo đảm quyền sử dụng hợp pháp cho bên thuê."
            )
            event_desc = f"**Hành vi pháp lý hợp pháp**: Sự kiện {p1} và {p2} tự nguyện giao kết hợp đồng thuê nhà ở/tài sản{dur_str} làm phát sinh quyền và nghĩa vụ dân sự ràng buộc hai bên."
        elif any(k in q_low for k in ["mua bán", "chuyển nhượng", "hợp đồng mua"]) or bool(re.search(r"\b(?:bán|mua)\b[^.]{1,45}\b(?:cho|của)\b", q_low)):
            first_is_seller = any(w in between_low for w in ["bán", "chuyển nhượng"]) and "mua" not in between_low
            p_buyer, p_seller = (p2, p1) if first_is_seller else (p1, p2)
            domain_lbl = "Quan hệ pháp luật dân sự về hợp đồng mua bán tài sản"
            legal_basis = "Điều 16, Điều 19, Điều 20, Điều 116, Điều 117 và Điều 158 Bộ luật Dân sự năm 2015."
            obj_desc = f"Quyền sở hữu đối với tài sản mua bán và khoản tiền thanh toán ({money_str})."
            rights_duties = (
                f"- Bên mua ({p_buyer}): Có quyền nhận tài sản đúng chất lượng thỏa thuận và xác lập quyền sở hữu; có nghĩa vụ thanh toán đủ {money_str}.\n"
                f"   - Bên bán ({p_seller}): Có quyền nhận tiền thanh toán ({money_str}); có nghĩa vụ chuyển giao tài sản và quyền sở hữu hợp pháp cho bên mua."
            )
            event_desc = f"**Hành vi pháp lý hợp pháp**: Hành vi giao kết hợp đồng mua bán tài sản giữa {p1} và {p2}."
        elif any(k in q_low for k in ["vay", "mượn tiền", "tín dụng"]):
            first_is_borrower = ("vay" in between_low or "mượn" in between_low) and "cho" not in between_low
            p_lender, p_borrower = (p2, p1) if first_is_borrower else (p1, p2)
            interest_m = re.search(r"lãi(?:\s+suất)?(?:\s+là)?\s+(\d+(?:[\.,]\d+)?\s*(?:tỷ|triệu|nghìn)\s*đồng(?:\s*/\s*(?:tháng|năm))?)", query, re.IGNORECASE)
            due_m = re.search(r"(?:hẹn|đến\s+hạn|vào)\s+(tháng\s+\d{1,2}/\d{4}|ngày\s+\d{1,2}/\d{1,2}/\d{4})", query, re.IGNORECASE)
            interest_str = interest_m.group(1) if interest_m else ""
            due_str = due_m.group(1) if due_m else (dur_m.group(1) if dur_m else "đúng thời hạn thỏa thuận")
            interest_note = f" và tiền lãi ({interest_str})" if interest_str else " và tiền lãi hợp pháp (nếu có thỏa thuận, không vượt quá 20%/năm theo Điều 468 BLDS 2015)"
            domain_lbl = "Quan hệ pháp luật dân sự về hợp đồng vay tài sản"
            legal_basis = "Điều 16, Điều 19, Điều 20, Điều 116, Điều 117 và Điều 468 Bộ luật Dân sự năm 2015."
            obj_desc = f"Khoản tiền vay ({money_str}){interest_note}; thời hạn hoàn trả: {due_str}."
            rights_duties = (
                f"- Bên cho vay ({p_lender}): Có nghĩa vụ giao đủ tiền vay ({money_str}) theo thỏa thuận; có quyền yêu cầu bên vay hoàn trả đủ nợ gốc ({money_str}){f' cùng tiền lãi ({interest_str})' if interest_str else ' và lãi hợp pháp'} vào thời hạn ({due_str}).\n"
                f"   - Bên vay ({p_borrower}): Có quyền nhận và sử dụng hợp pháp số tiền vay ({money_str}); có nghĩa vụ hoàn trả đủ nợ gốc ({money_str}){f' và lãi ({interest_str})' if interest_str else ' cùng lãi hợp pháp'} đúng hạn ({due_str})."
            )
            event_desc = f"**Hành vi pháp lý hợp pháp**: Giao dịch giao kết hợp đồng vay tài sản giữa {p1} và {p2}."
        elif any(k in q_low for k in ["hợp đồng lao động", "tuyển dụng", "thử việc", "người lao động"]):
            org_prefixes = ("công ty", "doanh nghiệp", "trường", "ủy ban nhân dân")
            first_is_org = len(actor_spans) >= 1 and actor_spans[0][1].startswith(org_prefixes)
            second_is_org = len(actor_spans) >= 2 and actor_spans[1][1].startswith(org_prefixes)
            if first_is_org and not second_is_org:
                p_worker, p_employer = p2, p1
            elif second_is_org and not first_is_org:
                p_worker, p_employer = p1, p2
            elif "tuyển dụng" in between_low:
                p_worker, p_employer = p2, p1
            else:
                p_worker, p_employer = p1, p2
            domain_lbl = "Quan hệ pháp luật lao động"
            legal_basis = "Điều 13, Điều 20 và Điều 105 Bộ luật Lao động năm 2019."
            obj_desc = f"Sức lao động / việc làm chuyên môn được trả công và tiền lương ({money_str}), điều kiện lao động an toàn."
            rights_duties = (
                f"- Người lao động ({p_worker}): Có quyền làm việc trong điều kiện an toàn, hưởng lương ({money_str}) và chế độ bảo hiểm; có nghĩa vụ hoàn thành công việc, chấp hành nội quy lao động.\n"
                f"   - Người sử dụng lao động ({p_employer}): Có quyền điều hành, giám sát lao động hợp pháp; có nghĩa vụ bố trí việc làm, trả lương đầy đủ, đúng hạn."
            )
            event_desc = f"**Hành vi pháp lý hợp pháp**: Sự kiện giao kết hợp đồng lao động tự nguyện, bình đẳng giữa {p_worker} và {p_employer}."
        elif any(k in q_low for k in ["kết hôn", "hôn nhân"]):
            domain_lbl = "Quan hệ pháp luật hôn nhân và gia đình"
            legal_basis = "Điều 8, Điều 9, Điều 17, Điều 19 và Điều 33 Luật Hôn nhân và Gia đình năm 2014."
            obj_desc = "Các lợi ích nhân thân (tình cảm, chung sống) và lợi ích tài sản gắn liền với đời sống vợ chồng hợp pháp."
            rights_duties = f"- Giữa {p1} và {p2} phát sinh các quyền và nghĩa vụ nhân thân bình đẳng (thương yêu, chung thủy, tôn trọng, chăm sóc nhau) và quyền sở hữu chung hợp nhất đối với tài sản phát sinh trong thời kỳ hôn nhân."
            event_desc = f"**Hành vi pháp lý hợp pháp**: Sự kiện {p1} và {p2} tự nguyện đăng ký kết hôn tại cơ quan hộ tịch có thẩm quyền."
        elif any(k in q_low for k in ["qua đời", "chết", "thừa kế", "di sản"]):
            domain_lbl = "Quan hệ pháp luật dân sự về thừa kế di sản"
            legal_basis = "Điều 609, Điều 611, Điều 612 và Điều 613 Bộ luật Dân sự năm 2015."
            obj_desc = f"Khối di sản thừa kế ({money_str}) do người chết để lại."
            rights_duties = "- Người thừa kế có quyền nhận di sản hoặc từ chối nhận di sản hợp lệ, đồng thời có nghĩa vụ thực hiện nghĩa vụ tài sản trong phạm vi di sản do người chết để lại."
            event_desc = "**Sự biến pháp lý**: Cái chết tự nhiên của người để lại di sản (xảy ra khách quan không phụ thuộc ý chí) làm phát sinh quan hệ pháp luật thừa kế tại thời điểm mở thừa kế."
        else:
            domain_lbl = "Quan hệ pháp luật được quy phạm pháp luật điều chỉnh"
            legal_basis = "Điều 16, Điều 19, Điều 20, Điều 105 và Điều 116 Bộ luật Dân sự năm 2015."
            obj_desc = f"Lợi ích vật chất ({money_str}), lợi ích tinh thần hoặc giá trị xã hội mà các chủ thể hướng tới khi tham gia quan hệ pháp luật."
            rights_duties = f"- Tổ hợp các **Quyền chủ thể** (khả năng xử sự được pháp luật cho phép và bảo vệ) và **Nghĩa vụ pháp lý** đối ứng (xử sự bắt buộc phải thực hiện) giữa {p1} và {p2}."
            event_desc = "**Sự kiện pháp lý** (gồm **Hành vi pháp lý** phụ thuộc ý chí như ký kết hợp đồng, hoặc **Sự biến pháp lý** nằm ngoài ý chí như thiên tai, cái chết tự nhiên) gắn với quy phạm pháp luật làm phát sinh, thay đổi, chấm dứt quan hệ."

        return f"""[BÀI GIẢI PHÂN TÍCH CƠ CẤU QUAN HỆ PHÁP LUẬT — CHUẨN BAREM ĐIỂM 10 ĐHBK ĐÀ NẴNG]

**I. CĂN CỨ LÝ LUẬN & PHÁP LÝ:**
- Giáo trình Pháp luật Đại cương — Chương 4: Quan hệ pháp luật (Cơ cấu 3 yếu tố và Sự kiện pháp lý).
- Căn cứ pháp luật thực định: {legal_basis}
- Xác định loại quan hệ: {domain_lbl}.

**II. PHÂN TÍCH CƠ CẤU 3 YẾU TỐ CỦA QUAN HỆ PHÁP LUẬT:**
1. **Chủ thể quan hệ pháp luật:**
   - **{p1}:** Đủ **Năng lực pháp luật** (Điều 16 BLDS 2015) và **Năng lực hành vi** phù hợp quy định (Điều 19, Điều 20 BLDS 2015) => **có năng lực chủ thể đầy đủ**.
   - **{p2}:** Đủ **Năng lực pháp luật** (Điều 16 BLDS 2015) và **Năng lực hành vi** phù hợp quy định (Điều 19, Điều 20 BLDS 2015) => **có năng lực chủ thể đầy đủ**.

2. **Nội dung quan hệ pháp luật (Quyền chủ thể và Nghĩa vụ pháp lý):**
   {rights_duties}

3. **Khách thể quan hệ pháp luật:**
   - Lợi ích thúc đẩy các bên xác lập và thực hiện quan hệ: {obj_desc}

**III. SỰ KIỆN PHÁP LÝ LÀM PHÁT SINH QUAN HỆ PHÁP LUẬT:**
- {event_desc}"""

    @classmethod
    def _solve_compare_subject_capacities(cls) -> str:
        """So sánh Năng lực pháp luật và Năng lực hành vi của chủ thể quan hệ pháp luật theo Barem ĐHBK Đà Nẵng."""
        return """[BÀI THI LÝ LUẬN PHÁP LUẬT — CHUẨN BAREM ĐIỂM 10 ĐHBK ĐÀ NẴNG]
## ĐỀ BÀI: PHÂN BIỆT NĂNG LỰC PHÁP LUẬT VÀ NĂNG LỰC HÀNH VI CỦA CHỦ THỂ QUAN HỆ PHÁP LUẬT

**I. CĂN CỨ LÝ LUẬN & PHÁP LÝ:**
- Giáo trình Pháp luật Đại cương — Chương 4: Quan hệ pháp luật (Năng lực chủ thể).
- Điều 16, Điều 19, Điều 20 và Điều 21 Bộ luật Dân sự năm 2015 (đối với cá nhân); Điều 86 Bộ luật Dân sự năm 2015 (đối với pháp nhân).

---

**II. NỘI DUNG SO SÁNH & PHÂN BIỆT:**

### 1. Điểm giống nhau và mối quan hệ thống nhất:
- Đều là hai thuộc tính pháp lý cấu thành **Năng lực chủ thể** để cá nhân, tổ chức tham gia vào các quan hệ pháp luật.
- Đều do Nhà nước quy định trong các văn bản quy phạm pháp luật (không phải thuộc tính tự nhiên bẩm sinh thuần túy).
- Năng lực pháp luật là tiền đề của năng lực hành vi; năng lực hành vi là điều kiện để chủ thể tự mình hiện thực hóa các quyền, nghĩa vụ trong năng lực pháp luật.

### 2. Điểm khác nhau:

| Tiêu chí phân biệt | Năng lực pháp luật | Năng lực hành vi |
| :--- | :--- | :--- |
| **Khái niệm bản chất** | Khả năng của chủ thể **có được các quyền chủ thể và nghĩa vụ pháp lý** do Nhà nước quy định (khả năng hưởng quyền, gánh vác nghĩa vụ — Điều 16 BLDS 2015). | Khả năng của chủ thể **bằng chính hành vi của mình xác lập, thực hiện quyền và nghĩa vụ pháp lý** một cách độc lập (Điều 19 BLDS 2015). |
| **Thời điểm phát sinh (đối với cá nhân)** | Phát sinh ngay từ thời điểm cá nhân **sinh ra** (Khoản 3 Điều 16 BLDS 2015). | Chỉ phát sinh khi cá nhân đạt đến **độ tuổi nhất định** và có **khả năng nhận thức, làm chủ hành vi** (từ đủ 06 tuổi bắt đầu có NLHV một phần; từ đủ 18 tuổi có NLHVDS đầy đủ theo Điều 20, 21 BLDS 2015). |
| **Thời điểm chấm dứt** | Chỉ chấm dứt khi cá nhân **chết** (đối với pháp nhân: khi chấm dứt tồn tại theo Điều 86 BLDS 2015). | Chấm dứt khi chết hoặc bị Tòa án tuyên bố **mất năng lực hành vi dân sự** do mắc bệnh tâm thần (Điều 22 BLDS 2015). |
| **Tính bình đẳng / Phân hóa** | Mọi cá nhân đều có năng lực pháp luật dân sự **như nhau** (Khoản 2 Điều 16 BLDS 2015). | **Không giống nhau** giữa các cá nhân; phân hóa theo độ tuổi (chưa đủ 6, 6 đến dưới 15, 15 đến dưới 18, từ đủ 18) và khả năng nhận thức. |

---

**III. VÍ DỤ MINH HỌA THỰC TIỄN:**
- **Ví dụ:** Cháu bé M vừa mới chào đời được ông ngoại lập hợp đồng tặng cho một sổ tiết kiệm 500 triệu đồng. Cháu M **đã có năng lực pháp luật dân sự** để đứng tên quyền sở hữu khoản tiền 500 triệu đồng đó (Điều 16 BLDS 2015), nhưng do chưa đủ 06 tuổi nên cháu M **chưa có năng lực hành vi dân sự** để tự mình ký hợp đồng gửi/rút tiền mà phải thông qua cha mẹ là người đại diện theo pháp luật (Khoản 2 Điều 21 BLDS 2015)."""

    @classmethod
    def _solve_compare_legal_events(cls) -> str:
        """So sánh Hành vi pháp lý và Sự biến pháp lý trong Sự kiện pháp lý theo Barem ĐHBK Đà Nẵng."""
        return """[BÀI THI LÝ LUẬN PHÁP LUẬT — CHUẨN BAREM ĐIỂM 10 ĐHBK ĐÀ NẴNG]
## ĐỀ BÀI: SO SÁNH HÀNH VI PHÁP LÝ VÀ SỰ BIẾN PHÁP LÝ TRONG SỰ KIỆN PHÁP LÝ

**I. CĂN CỨ LÝ LUẬN & PHÁP LÝ:**
- Giáo trình Pháp luật Đại cương — Chương 4: Quan hệ pháp luật (Mục Sự kiện pháp lý).
- Các quy định thực định minh họa: Điều 116, Điều 584 và Điều 611 Bộ luật Dân sự năm 2015.

---

**II. NỘI DUNG SO SÁNH & PHÂN BIỆT:**

### 1. Điểm giống nhau:
- Đều là những bộ phận cấu thành của **Sự kiện pháp lý** (những tình huống, hiện tượng thực tế xảy ra trong đời sống).
- Đều được các quy phạm pháp luật dự liệu và gắn với việc **làm phát sinh, thay đổi hoặc chấm dứt quan hệ pháp luật** cụ thể.

### 2. Điểm khác nhau (Tiêu chí cốt lõi: Mối liên hệ với ý chí con người):

| Tiêu chí phân biệt | Hành vi pháp lý | Sự biến pháp lý |
| :--- | :--- | :--- |
| **Dấu hiệu ý chí chủ quan** | Là những xử sự xảy ra **PHỤ THUỘC trực tiếp vào ý chí** của con người (do con người nhận thức, lựa chọn thực hiện). | Là những hiện tượng tự nhiên, khách quan xảy ra **KHÔNG PHỤ THUỘC vào ý chí** chủ quan của con người. |
| **Hình thức biểu hiện** | Thể hiện dưới dạng **hành động** (ký hợp đồng, kết hôn) hoặc **không hành động** (không cứu giúp người nguy kịch). | Thể hiện dưới dạng thiên tai (bão, lũ, sét đánh), dịch bệnh, sự trôi qua của thời gian hoặc sinh tử tự nhiên. |
| **Phân loại nội bộ** | Chia thành **Hành vi hợp pháp** (giao kết hợp đồng — Điều 116 BLDS 2015) và **Hành vi trái pháp luật** (gây thiệt hại ngoài hợp đồng — Điều 584 BLDS 2015). | Chia thành **Sự biến tuyệt đối** (động đất, bão lụt thuần tự nhiên) và **Sự biến tương đối** (khởi phát từ con người nhưng hậu quả nằm ngoài ý chí kiểm soát của chủ thể trong quan hệ đó). |

---

**III. VÍ DỤ MINH HỌA THỰC TIỄN:**
1. **Ví dụ về Hành vi pháp lý:** Anh A và chị B hoàn toàn tự nguyện đến Ủy ban nhân dân phường đăng ký kết hôn hợp pháp (Điều 8, Điều 9 Luật Hôn nhân và Gia đình năm 2014). Hành vi đăng ký kết hôn xuất phát trực tiếp từ ý chí hai bên, làm phát sinh quan hệ pháp luật hôn nhân.
2. **Ví dụ về Sự biến pháp lý:** Ông K đột ngột qua đời do bạo bệnh tự nhiên. Cái chết tự nhiên của ông K nằm ngoài ý chí mong muốn của con người nhưng theo Điều 611 Bộ luật Dân sự năm 2015 là sự biến pháp lý làm phát sinh quan hệ pháp luật thừa kế di sản."""

    @classmethod
    def _solve_fault_comparison(cls, query: str) -> str:
        """So sánh động và chính xác bất kỳ cặp hình thức lỗi nào (không bao giờ trả nhầm đề bài cố định)."""
        q_low = query.lower()
        requested: list[str] = []
        if "cố ý trực tiếp" in q_low:
            requested.append("DIRECT_INTENT")
        if "cố ý gián tiếp" in q_low:
            requested.append("INDIRECT_INTENT")
        if "vô ý vì quá tự tin" in q_low or "vô ý quá tự tin" in q_low:
            requested.append("OVERCONFIDENT_NEGLIGENCE")
        if "vô ý do cẩu thả" in q_low or "vô ý cẩu thả" in q_low:
            requested.append("CARELESS_NEGLIGENCE")

        # Giữ nguyên bài giải chuẩn Barem khi đề hỏi đúng cặp Cố ý trực tiếp vs Cố ý gián tiếp
        if requested == ["DIRECT_INTENT", "INDIRECT_INTENT"]:
            return cls._solve_compare_intentional_faults()

        if len(requested) == 0:
            # Hỏi chung 'lỗi cố ý và lỗi vô ý' hoặc '4 hình thức lỗi'
            requested = ["DIRECT_INTENT", "INDIRECT_INTENT", "OVERCONFIDENT_NEGLIGENCE", "CARELESS_NEGLIGENCE"]
        elif len(requested) == 1:
            only = requested[0]
            pair_default = {
                "DIRECT_INTENT": "INDIRECT_INTENT",
                "INDIRECT_INTENT": "OVERCONFIDENT_NEGLIGENCE",
                "OVERCONFIDENT_NEGLIGENCE": "CARELESS_NEGLIGENCE",
                "CARELESS_NEGLIGENCE": "OVERCONFIDENT_NEGLIGENCE",
            }[only]
            requested.append(pair_default)

        selected = [FAULT_CATALOG[k] for k in requested]
        title_names = " VÀ ".join(f["name"].upper() for f in selected)
        uses_art10 = any(k in ("DIRECT_INTENT", "INDIRECT_INTENT") for k in requested)
        uses_art11 = any(k in ("OVERCONFIDENT_NEGLIGENCE", "CARELESS_NEGLIGENCE") for k in requested)
        statute_lines = []
        if uses_art10:
            statute_lines.append("- Điều 10 Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017) quy định về Cố ý phạm tội.")
        if uses_art11:
            statute_lines.append("- Điều 11 Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017) quy định về Vô ý phạm tội.")
        statute_lines.append("- Giáo trình Pháp luật Đại cương — Chương 5: Vi phạm pháp luật và Trách nhiệm pháp lý (Mặt chủ quan).")
        basis_str = "\n".join(statute_lines)

        # Điểm giống nhau chính xác theo đúng các hình thức lỗi được yêu cầu
        sim_lines = [
            "- Đều là những hình thức biểu hiện tâm lý chủ quan (yếu tố **Lỗi**) phản ánh thái độ tiêu cực của chủ thể đối với hành vi trái pháp luật và hậu quả nguy hại cho xã hội.",
            "- Chủ thể thực hiện hành vi đều là người có đầy đủ năng lực trách nhiệm pháp lý (đạt độ tuổi luật định và có khả năng nhận thức, điều khiển hành vi).",
        ]
        if set(requested) == {"INDIRECT_INTENT", "OVERCONFIDENT_NEGLIGENCE"}:
            sim_lines.append("- **Về mặt lý trí:** Chủ thể đều **thấy trước** hành vi của mình có thể gây ra hậu quả nguy hại cho xã hội.")
            sim_lines.append("- **Về mặt ý chí:** Chủ thể đều **không mong muốn** hậu quả thiệt hại xảy ra trên thực tế.")
        elif set(requested) == {"OVERCONFIDENT_NEGLIGENCE", "CARELESS_NEGLIGENCE"}:
            sim_lines.append("- Đều thuộc nhóm **Lỗi vô ý** (Điều 11 Bộ luật Hình sự năm 2015): Chủ thể hoàn toàn **không mong muốn** và cũng **không để mặc** cho hậu quả nguy hại xảy ra.")

        if len(selected) == 2:
            fa, fb = selected[0], selected[1]
            diff_block = (
                f"| Tiêu chí phân biệt | {fa['name']} ({fa['statute']}) | {fb['name']} ({fb['statute']}) |\n"
                "| :--- | :--- | :--- |\n"
                f"| **Bản chất nhóm lỗi** | Thuộc nhóm lỗi **{fa['group']}**. | Thuộc nhóm lỗi **{fb['group']}**. |\n"
                f"| **Về mặt lý trí** | {fa['ly_tri']} | {fb['ly_tri']} |\n"
                f"| **Về mặt ý chí (Tiêu chí cốt lõi)** | {fa['y_chi']} | {fb['y_chi']} |\n"
                f"| **Thái độ tâm lý / Mục đích** | {fa['attitude']} | {fb['attitude']} |"
            )
        else:
            rows = []
            for f in selected:
                rows.append(f"| **{f['name']}** ({f['statute']}) | {f['ly_tri']} | {f['y_chi']} |")
            diff_block = (
                "| Hình thức lỗi | Về mặt lý trí | Về mặt ý chí |\n"
                "| :--- | :--- | :--- |\n" + "\n".join(rows)
            )

        ex_lines = []
        for idx_e, f in enumerate(selected, 1):
            ex_lines.append(f"{idx_e}. **Ví dụ về {f['name']}:**\n   - {f['example']}")
        ex_str = "\n\n".join(ex_lines)

        return f"""[BÀI THI LÝ LUẬN PHÁP LUẬT — CHUẨN BAREM ĐIỂM 10 ĐHBK ĐÀ NẴNG]
## ĐỀ BÀI: PHÂN BIỆT / SO SÁNH {title_names}

**I. CĂN CỨ PHÁP LÝ & LÝ LUẬN:**
{basis_str}

---

**II. NỘI DUNG SO SÁNH & PHÂN BIỆT:**

### 1. Điểm giống nhau:
{chr(10).join(sim_lines)}

### 2. Điểm khác nhau (Bóc tách rạch ròi Về lý trí và Về ý chí):

{diff_block}

---

**III. VÍ DỤ MINH HỌA THỰC TIỄN:**

{ex_str}"""

    @classmethod
    def _solve_compare_intentional_faults(cls) -> str:
        return """[BÀI THI LÝ LUẬN PHÁP LUẬT — CHUẨN BAREM ĐIỂM 10 ĐHBK ĐÀ NẴNG]
## ĐỀ BÀI: SO SÁNH LỖI CỐ Ý TRỰC TIẾP VÀ CỐ Ý GIÁN TIẾP. CHO VÍ DỤ MINH HỌA.

**I. CĂN CỨ PHÁP LÝ & LÝ LUẬN:**
- Điều 10 Bộ luật Hình sự năm 2015 (sửa đổi, bổ sung năm 2017) quy định về Cố ý phạm tội.
- Giáo trình Pháp luật Đại cương — Khoa CNTT, ĐHBK Đà Nẵng (Chương Vi phạm pháp luật và Trách nhiệm pháp lý: Mặt chủ quan).

---

**II. NỘI DUNG SO SÁNH:**

### 1. Điểm giống nhau:
- **Thuộc cùng hình thức lỗi:** Đều là hai phân nhánh của Lỗi Cố ý trong mặt chủ quan của vi phạm pháp luật.
- **Năng lực chủ thể:** Người thực hiện hành vi đều ở trạng thái tâm lý nhận thức và điều khiển hành vi bình thường, có năng lực trách nhiệm pháp lý.
- **Về mặt lý trí:** 
  + Người vi phạm **nhận thức rõ** hành vi của mình là nguy hiểm cho xã hội, trái với quy định của pháp luật.
  + Người vi phạm **thấy trước** hậu quả nguy hại cho xã hội mà hành vi của mình tất yếu hoặc có thể gây ra.

### 2. Điểm khác nhau (Tiêu chí phân định cốt lõi: Về mặt Ý chí):

| Tiêu chí so sánh | Lỗi Cố ý Trực tiếp (Khoản 1 Điều 10 BLHS) | Lỗi Cố ý Gián tiếp (Khoản 2 Điều 10 BLHS) |
| :--- | :--- | :--- |
| **Thái độ đối với hậu quả (Mặt ý chí)** | Người thực hiện hành vi **MONG MUỐN** hậu quả nguy hại xảy ra. | Người thực hiện hành vi **KHÔNG MONG MUỐN**, nhưng **CÓ Ý THỨC ĐỂ MẶC** (chấp nhận, bỏ mặc) cho hậu quả xảy ra. |
| **Mục đích của hành vi** | Hậu quả nguy hại là mục đích trực tiếp mà chủ thể hướng tới và mong đạt được bằng hành vi của mình. | Hậu quả nguy hại không phải là mục đích chính; mục đích chính là một kết quả khác (nhưng chủ thể chấp nhận rủi ro gây hại cho người khác để đạt mục đích đó). |
| **Mối liên hệ giữa hành vi và hậu quả** | Chủ thể hành động quyết liệt, tập trung mọi thủ đoạn nhằm làm cho hậu quả nhất thiết phải phát sinh. | Chủ thể chỉ quan tâm đạt được lợi ích riêng, thờ ơ, vô trách nhiệm trước hậu quả thiệt hại xảy đến cho xã hội. |

---

**III. VÍ DỤ MINH HỌA THỰC TIỄN:**

1. **Ví dụ về Lỗi Cố ý Trực tiếp:**
   - *Tình huống:* Do có mâu thuẫn thù tức từ trước với anh B, anh A chuẩn bị sẵn một con dao nhọn phục kích ở đoạn đường vắng. Khi anh B đi làm về, A lao ra đâm liên tiếp vào ngực và cổ của anh B cho đến khi anh B tử vong.
   - *Phân tích:* 
     + Về lý trí: A nhận thức rõ dùng dao nhọn đâm vào vùng hiểm yếu (ngực, cổ) là hành vi nguy hiểm chết người, thấy trước anh B sẽ chết.
     + Về ý chí: A mong muốn anh B chết (hậu quả tử vong là mục đích trực tiếp A muốn đạt được). Đây là Lỗi Cố ý Trực tiếp.

2. **Ví dụ về Lỗi Cố ý Gián tiếp:**
   - *Tình huống:* Ông X trồng vườn bưởi đặc sản, do thường xuyên bị mất trộm, ông X đã tự ý kéo dây kim loại trần bao quanh rào vườn rồi đấu nối trực tiếp vào lưới điện sinh hoạt 220V mà không hề có biển cảnh báo nguy hiểm hay che chắn an toàn. Đêm đó, em Y (15 tuổi) đi bắt dế vô tình chạm phải dây điện và bị điện giật tử vong tại chỗ.
   - *Phân tích:* 
     + Về lý trí: Ông X nhận thức rõ dòng điện 220V là nguồn nguy hiểm cao độ, thấy trước việc giăng điện trần có thể làm chết người qua lại.
     + Về ý chí: Mục đích của ông X chỉ là để giữ vườn quả, ông X không mong muốn có người chết. Tuy nhiên, ông X có ý thức để mặc (chấp nhận rủi ro ai chạm vào chết thì mặc kệ). Đây là Lỗi Cố ý Gián tiếp theo Khoản 2 Điều 10 BLHS."""

    @classmethod
    def solve_vppl_situation(cls, query: str) -> str:
        """
        Giải bài tập tình huống Vi phạm pháp luật chuẩn 3 phần Barem ĐHBK Đà Nẵng:
        - Bóc tách thực thể động kèm hợp nhất bí danh (ví dụ: 'Anh Trần Văn Hải' và 'anh Hải' là cùng 1 chủ thể).
        - Trích xuất địa danh chuẩn ranh giới từ (không cắt nhầm từ 'cơ sở kinh doanh' -> 'KINH').
        - Điều hướng chính xác sang Hình sự / Hành chính / Lao động / Dân sự (hành động & không hành động),
          triệt tiêu hoàn toàn lỗi gán cứng 'dùng vũ lực đập phá đồ đạc' cho vi phạm hành chính/không hành động.
        """
        # 1. Trích xuất thực thể nhân vật động & hợp nhất tên gọi rút gọn (Coreference Alias Merging)
        subject_pattern = re.compile(
            rf"\b({SUBJECT_PREFIX_RX})\s+([{UPPER_VN}0-9][{LOWER_VN}0-9]*(?:\s+[{UPPER_VN}0-9][{LOWER_VN}0-9]*)*)(?:\s*\(([^)]+)\))?"
        )
        raw_subjects: list[dict] = []
        non_person_tokens = {
            "đoạn", "những", "các", "này", "kia", "ấy", "sĩ", "xế", "viên", "đốc", "nhân", "sư", "bộ",
            "sở", "cơ", "phố", "quận", "huyện", "tỉnh", "đà", "hà", "hồ", "công", "chi", "xí", "doanh",
            "ủy", "bệnh", "trường", "phòng", "đội", "ban", "trung", "cửa", "nhà", "khách", "xưởng",
        }
        institutional_head_prefixes = (
            "công ty", "doanh nghiệp", "xí nghiệp", "cửa hàng", "chi cục", "cơ quan",
            "ủy ban", "hội đồng", "đoàn ", "nhà nước", "bệnh viện", "trường ", "phòng ",
            "đội ", "trung tâm", "nhà hàng", "khách sạn", "hộ kinh doanh", "quán ", "xưởng ",
        )
        appositive_owner_prefixes = {
            "Chủ cơ sở", "Chủ doanh nghiệp", "Chủ cửa hàng", "Chủ hộ", "Chủ quán",
        }
        role_only_prefixes = {
            "Tổng giám đốc", "Phó giám đốc", "Kế toán trưởng", "Trưởng phòng", "Chủ tịch",
            "Quản lý", "Thanh tra viên", "Chiến sĩ", "Chủ doanh nghiệp", "Chủ cửa hàng",
            "Chủ cơ sở", "Chủ hộ", "Chủ quán",
            "Bác sĩ", "Tài xế", "Lái xe", "Sinh viên", "Nhân viên", "Giám đốc",
            "Công nhân", "Kỹ sư", "Học sinh", "Cán bộ",
        }
        official_role_rx = re.compile(
            r"(?:cán\s+bộ\s+(?:kiểm\s+tra|đội|thuế|phường|xã|quận|huyện|chức\s+năng|công\s+an|tư\s+pháp)|"
            r"thanh\s+tra\s+viên|chiến\s+sĩ\s+công\s+an|đoàn\s+kiểm\s+tra|tổ\s+tuần\s+tra)",
            re.IGNORECASE,
        )
        for m_subj in subject_pattern.finditer(query):
            prefix, name, extra = m_subj.group(1), m_subj.group(2), m_subj.group(3) or ""
            clean_name = name.strip()
            clean_low = clean_name.lower()
            if clean_low in non_person_tokens or clean_low.startswith(institutional_head_prefixes):
                continue
            norm_prefix = re.sub(r"\s+", " ", prefix.strip()).capitalize()
            if norm_prefix == "Con là":
                norm_prefix = "Anh"
            before_subj = query[max(0, m_subj.start() - 30) : m_subj.start()]
            after_subj = query[m_subj.end() : m_subj.end() + 70]
            # Tránh bắt nhầm tên cơ sở kinh doanh sau 'là chủ cơ sở Bình Minh' hoặc chức danh nằm trong ngoặc đơn mô tả nhân thân
            if norm_prefix in appositive_owner_prefixes and re.search(r"\blà\s+$", before_subj, re.IGNORECASE):
                continue
            if norm_prefix in role_only_prefixes and before_subj.count("(") > before_subj.count(")"):
                continue
            is_official = (
                norm_prefix in ("Thanh tra viên", "Chiến sĩ")
                or bool(official_role_rx.search(extra))
                or bool(re.match(r"^\s*(?:\([^)]*\)\s*)?là\s+", after_subj, re.IGNORECASE) and official_role_rx.search(after_subj))
            )
            full_name = f"{norm_prefix} {clean_name}"
            existing_exact = next((s for s in raw_subjects if s["name"].lower() == clean_low), None)
            if existing_exact is None:
                raw_subjects.append({
                    "prefix": norm_prefix,
                    "name": clean_name,
                    "full_name": full_name,
                    "extra": extra.strip() if extra else "",
                    "aliases": {clean_name},
                    "is_official": is_official,
                })
            else:
                if extra and not existing_exact["extra"]:
                    existing_exact["extra"] = extra.strip()
                if is_official:
                    existing_exact["is_official"] = True

        # Bắt thêm tên riêng đứng sau 'tên / tên là' khi không có tiền tố (vd: 'một người tên Đỗ Thị Kim Hoa (43 tuổi)')
        bare_named_rx = re.compile(
            rf"(?:người\s+(?:phụ\s+nữ\s+|đàn\s+ông\s+)?tên(?:\s+là)?|tên(?:\s+là)?)\s+"
            rf"([{UPPER_VN}][{LOWER_VN}]+(?:\s+[{UPPER_VN}][{LOWER_VN}]+){{1,4}})(?:\s*\(([^)]+)\))?"
        )
        for m_bare in bare_named_rx.finditer(query):
            clean_name = m_bare.group(1).strip()
            extra = (m_bare.group(2) or "").strip()
            clean_low = clean_name.lower()
            if clean_low in non_person_tokens or clean_low.startswith(institutional_head_prefixes):
                continue
            existing_exact = next((s for s in raw_subjects if s["name"].lower() == clean_low), None)
            if existing_exact is None:
                raw_subjects.append({
                    "prefix": "",
                    "name": clean_name,
                    "full_name": clean_name,
                    "extra": extra,
                    "aliases": {clean_name},
                    "is_official": False,
                })
            elif extra and not existing_exact["extra"]:
                existing_exact["extra"] = extra

        # Đếm tần suất tên gọi cuối giữa các chủ thể có họ tên đầy đủ (>= 2 từ) để tránh gộp nhầm người trùng tên
        multi_token_given_counts: dict[str, int] = {}
        for rs in raw_subjects:
            toks = rs["name"].lower().split()
            if len(toks) >= 2:
                multi_token_given_counts[toks[-1]] = multi_token_given_counts.get(toks[-1], 0) + 1

        # Hợp nhất chủ thể khi câu sau gọi tắt bằng tên riêng KHI VÀ CHỈ KHI không mơ hồ (duy nhất 1 người mang tên đó)
        female_prefixes = {"Bà", "Chị", "Cô"}
        male_prefixes = {"Ông", "Anh", "Chú"}
        subjects: list[dict] = []
        for cand in raw_subjects:
            c_toks = cand["name"].lower().split()
            last_given = c_toks[-1]
            is_ambiguous_short = len(c_toks) == 1 and multi_token_given_counts.get(last_given, 0) > 1
            if is_ambiguous_short:
                # Đã có >= 2 chủ thể khác nhau trùng tên riêng (vd: 'Nguyễn Hải' và 'Trần Hải') -> không tạo thực thể thứ 3 trùng lặp
                continue

            compatible_prevs = []
            for prev in subjects:
                p_toks = prev["name"].lower().split()
                same_gender_conflict = (
                    (cand["prefix"] in female_prefixes and prev["prefix"] in male_prefixes)
                    or (cand["prefix"] in male_prefixes and prev["prefix"] in female_prefixes)
                )
                if same_gender_conflict:
                    continue
                if (len(c_toks) < len(p_toks) and p_toks[-len(c_toks) :] == c_toks) or (
                    len(p_toks) < len(c_toks) and c_toks[-len(p_toks) :] == p_toks
                ):
                    compatible_prevs.append(prev)

            if len(compatible_prevs) == 1 and multi_token_given_counts.get(last_given, 0) <= 1:
                merged_target = compatible_prevs[0]
                if len(merged_target["name"].split()) < len(c_toks):
                    merged_target["name"] = cand["name"]
                    merged_target["full_name"] = cand["full_name"]
                merged_target["aliases"].add(cand["name"])
                if cand["extra"] and not merged_target["extra"]:
                    merged_target["extra"] = cand["extra"]
                if cand.get("is_official"):
                    merged_target["is_official"] = True
                if cand["prefix"] in female_prefixes:
                    merged_target["gender"] = "F"
                elif cand["prefix"] in male_prefixes:
                    merged_target["gender"] = "M"
            else:
                cand["gender"] = (
                    "F"
                    if (cand["prefix"] in female_prefixes or " thị " in f" {cand['name'].lower()} ")
                    else ("M" if (cand["prefix"] in male_prefixes or " văn " in f" {cand['name'].lower()} ") else "")
                )
                subjects.append(cand)

        final_given_counts: dict[str, int] = {}
        for s in subjects:
            gt = s["name"].lower().split()[-1]
            final_given_counts[gt] = final_given_counts.get(gt, 0) + 1
        for s in subjects:
            gt_orig = s["name"].split()[-1]
            if final_given_counts.get(gt_orig.lower(), 0) == 1:
                s["aliases"].add(gt_orig)

            # Bóc tách độ tuổi & năm sinh từ extra và các cụm ngoặc đơn đi kèm tên chủ thể
            extra_blobs = [s.get("extra", "")]
            for al in s["aliases"]:
                for m_par in re.finditer(rf"(?:{SUBJECT_PREFIX_RX}\s+)?{re.escape(al)}\s*\(([^)]+)\)", query, re.IGNORECASE):
                    extra_blobs.append(m_par.group(1))
            joined_extra = " ; ".join(b for b in extra_blobs if b)
            s["age_years"] = None
            s["is_under_14"] = False
            s["age_label"] = ""
            s["birth_year"] = None
            m_days = re.search(r"(\d+)\s*ngày\s*tuổi", joined_extra, re.IGNORECASE)
            m_months = re.search(r"(\d+)\s*tháng\s*tuổi", joined_extra, re.IGNORECASE)
            m_years = re.search(r"(\d+)\s*tuổi", joined_extra, re.IGNORECASE)
            m_byear = re.search(r"sinh\s+năm\s+(\d{4})", joined_extra, re.IGNORECASE)
            if m_days:
                s["age_years"] = 0.0
                s["is_under_14"] = True
                s["age_label"] = f"{m_days.group(1)} ngày tuổi"
            elif m_months:
                s["age_years"] = int(m_months.group(1)) / 12.0
                s["is_under_14"] = True
                s["age_label"] = f"{m_months.group(1)} tháng tuổi"
            elif m_years:
                yrs = int(m_years.group(1))
                s["age_years"] = float(yrs)
                s["is_under_14"] = yrs < 14
                s["age_label"] = f"{yrs} tuổi"
            if m_byear:
                s["birth_year"] = int(m_byear.group(1))
            if joined_extra and not s["extra"]:
                s["extra"] = extra_blobs[1].strip() if len(extra_blobs) > 1 else ""

        # 2. Nhận diện hành vi không hành động (Omission) & truy xuất căn cứ pháp lý từ Hybrid RAG
        omission_verb_phrases = [
            "không trang bị", "không lắp đặt", "không bố trí", "không niêm yết",
            "không bảo dưỡng", "không kiểm định", "chưa trang bị", "chưa lắp đặt",
            "từ chối trang bị", "từ chối lắp đặt", "không chấp hành", "từ chối chấp hành",
            "không tuân thủ", "không nộp", "chậm nộp", "trốn nộp", "trốn thuế",
            "chưa nộp", "từ chối nộp", "không đóng", "trốn đóng", "chậm đóng",
            "chưa đóng", "từ chối đóng", "không đăng ký", "chưa đăng ký",
            "không kê khai", "chưa kê khai", "không khai báo", "không thông báo",
            "không báo cáo", "không cấp dưỡng", "chưa cấp dưỡng", "từ chối cấp dưỡng",
            "trốn tránh nghĩa vụ cấp dưỡng", "trốn tránh nghĩa vụ",
            "không chi trả", "chưa chi trả", "từ chối chi trả", "không trả lương",
            "chậm trả lương", "trả thiếu tiền lương", "nợ lương",
            "không thanh toán", "từ chối thanh toán", "không trả nợ",
            "không bàn giao", "từ chối bàn giao", "không hoàn trả", "từ chối hoàn trả",
            "không bồi thường", "từ chối bồi thường",
            "không thực hiện", "chưa thực hiện", "từ chối thực hiện",
            "không kiểm tra", "không giám sát", "không ngắt", "không cách ly",
            "không cứu giúp", "từ chối cứu giúp", "bỏ mặc không cứu", "bỏ đi không cứu",
            "không tố giác", "không đội mũ bảo hiểm", "không bật đèn", "không nhường đường",
            "không thắt dây an toàn", "không rọ mõm", "không đeo rọ mõm",
            "quên khóa", "để quên", "bỏ sót bước", "tự ý bỏ việc", "tự ý nghỉ việc",
            "bỏ vị trí trực", "bỏ mặc không", "làm ngơ không", "làm ngơ bỏ mặc",
            "phớt lờ yêu cầu", "phớt lờ thông báo",
        ]

        def _find_omission_matches(text: str) -> list[tuple[int, int, str]]:
            found: list[tuple[int, int, str]] = []
            for phrase in omission_verb_phrases:
                for m_om in re.finditer(rf"(?<!\w){re.escape(phrase)}(?!\w)", text, re.IGNORECASE):
                    before_ctx = text[max(0, m_om.start() - 25) : m_om.start()]
                    after_ctx = text[m_om.end() : m_om.end() + 50]
                    if re.search(r"(?:có\s+hay|hay|hoặc)\s+$", before_ctx, re.IGNORECASE):
                        continue
                    if phrase in ("không thực hiện", "chưa thực hiện") and re.match(
                        r"^\s*(?:hành\s+vi\s+(?:vi\s+phạm|trái\s+pháp\s+luật|xấu|nào)|vi\s+phạm)",
                        after_ctx,
                        re.IGNORECASE,
                    ):
                        continue
                    found.append((m_om.start(), m_om.end(), phrase))
            return found

        omission_matches = _find_omission_matches(query)
        rag_res = hybrid_retriever.search(query, top_k=5, dense_mode="auto")
        retrieved_pairs = {(r.law_code, r.article_number) for r in rag_res.results if r.bm25_score > 0.0}

        unlawful_keywords = [
            "đập phá", "đập vỡ", "đập", "phá hoại", "hủy hoại", "đánh", "chém", "gây thương tích",
            "trộm", "chiếm đoạt", "cướp", "lừa đảo", "đe dọa", "xúc phạm", "nói xấu", "đâm",
            "vượt đèn đỏ", "va chạm", "thương tích", "lấy cắp", "gãy tay", "gãy chân", "bôi nhọ",
            "lăng mạ", "làm nhục", "hư hỏng", "bất cẩn", "sơ suất", "cẩu thả", "để quên",
            "tổn hại sức khỏe", "bịa đặt", "vu khống", "đăng tải",
            "không trang bị", "bình chữa cháy", "phòng cháy", "chữa cháy", "không chấp hành",
            "vi phạm quy định", "xả thải", "xả rác", "gây rối", "trật tự công cộng", "thả rông",
            "tự ý bỏ việc", "tiết lộ bí mật", "thu giữ", "lãi suất", "lấn chiếm", "tàng trữ",
            "ma túy", "chống người thi hành công vụ", "không cứu giúp", "quên khóa",
        ]
        q_lower = query.lower()
        has_unlawful_acts = any(k in q_lower for k in unlawful_keywords) or bool(omission_matches)

        if not has_unlawful_acts:
            return (
                "[THẨM ĐỊNH TÌNH HUỐNG PHÁP LUẬT — MINH BẠCH HỌC THUẬT]\n\n"
                "Hệ thống không tìm thấy căn cứ pháp lý đủ tin cậy hoặc nội dung đầu vào không chứa đựng tình huống vi phạm pháp luật cụ thể.\n"
                "Hệ thống tuân thủ nguyên tắc Zero-Sycophancy: Tuyệt đối không tự ý giả lập nhân vật, địa danh hay hành vi vi phạm không có thật để đối phó.\n\n"
                "Khuyến nghị người dùng cung cấp đề bài tình huống chi tiết bao gồm: Chủ thể tham gia, Hành vi thực tế, Độ tuổi và Hậu quả thiệt hại."
            )

        # 3. Trích xuất bối cảnh địa phương & nơi chốn chuẩn ranh giới từ (chặn lỗi cắt 'cơ sở kinh doanh' -> 'kinh')
        loc_stop_words = (
            r"(?:và|đã|đang|lại|tức\s+giận|dùng|đập|đánh|trộm|lợi\s+dụng|do|là|khi|làm|bị|dù|mặc\s+dù|"
            r"vì|nhưng|không|chưa|vẫn|cố\s+tình|cố\s+ý|tự\s+ý|trốn|từ\s+chối|chậm|quên|bỏ|thấy|nhận|mở|có)"
        )
        stop_after_loc_rx = rf"(?=(?:\s+{loc_stop_words}(?!\w))|[.\n\);]|$)"
        geo_loc_match = re.search(
            rf"(?<!\w)(?:sinh\s+sống\s+tại|cư\s+trú\s+tại|trú\s+tại|tại\s+địa\s+bàn|tại|ở)(?!\w)\s+"
            rf"((?:quận|huyện|thị\s+xã|thành\s+phố|tỉnh|phường|xã|ngã\s+tư|đường)\s+[^.\n\);]+?){stop_after_loc_rx}",
            query,
            re.IGNORECASE,
        )
        if geo_loc_match:
            location_str = geo_loc_match.group(1).strip(" ,;)")
        else:
            fallback_loc_match = re.search(
                rf"(?<!nhà\s)(?<!chỗ\s)(?<!nơi\s)(?<!đất\s)(?<!\w)(?:sinh\s+sống\s+tại|cư\s+trú\s+tại|trú\s+tại|tại|ở)(?!\w)\s+"
                rf"([{UPPER_VN}][^\.,\n\);]+?(?:,\s*(?:thành\s+phố|tỉnh)\s+[^\.,\n\);]+?)?)"
                rf"(?=(?:\s+{loc_stop_words}(?!\w))|[,.\n\);]|$)",
                query,
            )
            location_str = fallback_loc_match.group(1).strip(" ,;)") if fallback_loc_match else "địa bàn xảy ra vụ việc"
        if not location_str or len(location_str) < 2:
            location_str = "địa bàn xảy ra vụ việc"
        if location_str == "địa bàn xảy ra vụ việc":
            m_paren_loc = re.search(
                rf"\((?:[^()]*,\s*)?([{UPPER_VN}][^(),;]{{2,35}},\s*(?:Hà\s+Nội|TP\.?\s*HCM|Hồ\s+Chí\s+Minh|Đà\s+Nẵng|Hải\s+Phòng|Cần\s+Thơ|[{UPPER_VN}][^(),;]{{2,25}}))\)",
                query,
            )
            if m_paren_loc:
                location_str = m_paren_loc.group(1).strip(" ,;)")

        m_time = re.search(r"(?:vào\s+)?(?:sáng\s+|chiều\s+|tối\s+)?ngày\s+(\d{1,2}[/-]\d{1,2}[/-]\d{4})", query, re.IGNORECASE)
        incident_time = m_time.group(1) if m_time else ""
        m_weapon = re.search(
            r"(?:dùng|sử\s+dụng|cầm)\s+((?:chiếc\s+|con\s+|cây\s+|thanh\s+)?(?:kim\s+khâu\s+lốp|dao|kéo|gậy|tuýp\s+sắt|búa|súng|mã\s+tấu|gạch|đá)[^.,;\n]{0,35}?)(?=\s+(?:mang\s+theo|đâm|chém|đánh|đập|tấn\s+công|gây|tìm)|[.,;\n]|$)",
            query,
            re.IGNORECASE,
        )
        weapon_str = m_weapon.group(1).strip() if m_weapon else ""

        # 4. Phân tích hình thức lỗi & dạng thức hành vi (Hành động vs Không hành động — liên kết chặt một nguồn chân lý)
        is_negligence_careless = any(k in q_lower for k in ["bất cẩn", "cẩu thả", "sơ suất", "để quên", "quên khóa", "vô ý do cẩu thả"])
        is_negligence_overconfident = any(k in q_lower for k in ["quá tự tin", "chủ quan tin rằng", "tự tin cho rằng", "vô ý vì quá tự tin"])
        is_unintentional = is_negligence_careless or is_negligence_overconfident or ("vô ý" in q_lower and "cố ý" not in q_lower)
        is_indirect_intent = (not is_unintentional) and any(k in q_lower for k in ["cố ý gián tiếp", "bỏ mặc", "để mặc", "chấp nhận hậu quả"])

        has_theft_kw = any(k in q_lower for k in [
            "trộm", "lén lút", "chiếm đoạt", "cướp", "lấy trộm", "lấy cắp", "lừa đảo", "giật",
            "móc túi", "cưỡng đoạt",
        ])
        has_active_violence_kw = any(k in q_lower for k in ["đánh", "chém", "đâm", "giết", "tấn công", "hành hung"])
        has_destructive_act_kw = any(k in q_lower for k in [
            "đập phá", "đập vỡ", "phá hoại", "hủy hoại", "đốt phá",
        ]) or bool(re.search(r"\bđập\s+(?:xe|đồ|cửa|kính|tài\s+sản|phá)", q_lower))
        has_honor_kw = any(k in q_lower for k in [
            "lăng mạ", "xúc phạm", "bôi nhọ", "làm nhục", "vu khống", "chửi bới", "bịa đặt",
        ])
        has_active_traffic_kw = any(k in q_lower for k in [
            "vượt đèn đỏ", "lạng lách", "đi ngược chiều", "phóng nhanh", "vượt ẩu", "đi sai làn",
        ])
        has_active_other_kw = any(k in q_lower for k in [
            "tàng trữ", "mua bán trái phép", "vận chuyển trái phép", "chống người thi hành công vụ",
            "xả thải", "xả rác", "gây rối", "lấn chiếm", "thu giữ", "tiết lộ bí mật", "áp đặt",
            "xông vào", "khám xét trái phép", "đốt lửa", "đốt pháo", "hàn cắt",
        ])
        has_active_primary_act = (
            has_theft_kw
            or has_active_violence_kw
            or has_destructive_act_kw
            or has_honor_kw
            or has_active_traffic_kw
            or has_active_other_kw
        )
        is_pccc_topic = any(k in q_lower for k in ["bình chữa cháy", "phòng cháy", "chữa cháy"])
        has_rescue_omission_kw = any(
            k in q_lower for k in ["không cứu giúp", "từ chối cứu giúp", "bỏ mặc không cứu", "bỏ đi không cứu"]
        )
        is_rescue_omission = has_rescue_omission_kw and not (has_theft_kw or has_active_violence_kw or has_destructive_act_kw)

        is_omission = (bool(omission_matches) or (is_pccc_topic and not has_active_primary_act)) and not has_active_primary_act
        if is_rescue_omission:
            is_omission = True
        modality_label = "không hành động" if is_omission else "hành động"

        # 5. Phân loại nhóm hành vi vi phạm (Category Dispatching — không bao giờ gán bừa PROPERTY_DAMAGE)
        has_lethal_outcome = any(k in q_lower for k in ["qua đời", "tử vong", "chết", "thiệt mạng"])
        has_homicide_kw = (
            has_lethal_outcome
            and has_active_violence_kw
            and not is_unintentional
            and not has_rescue_omission_kw
        )
        has_harm_kw = has_active_violence_kw or any(k in q_lower for k in [
            "gây thương tích", "thương tích", "gãy tay", "gãy chân",
            "thương tật", "tổn thương cơ thể", "tổn hại cho sức khỏe", "tổn hại sức khỏe", "để quên gạc",
        ])
        has_damage_kw = has_destructive_act_kw or (
            (not is_unintentional)
            and (not is_omission)
            and any(k in q_lower for k in ["hư hỏng", "hư hại", "vỡ yếm", "vỡ kính", "làm vỡ"])
        )
        has_traffic_kw = has_active_traffic_kw or any(k in q_lower for k in [
            "va chạm", "tai nạn giao thông", "giao thông đường bộ", "không đội mũ bảo hiểm",
            "không bật đèn", "không nhường đường", "không thắt dây an toàn",
        ])
        has_family_support_kw = "cấp dưỡng" in q_lower and any(
            k in q_lower for k in ["không cấp dưỡng", "chưa cấp dưỡng", "từ chối cấp dưỡng", "trốn tránh"]
        )
        has_labor_kw = any(k in q_lower for k in [
            "nội quy lao động", "tự ý bỏ việc", "tự ý nghỉ việc", "bỏ vị trí trực",
            "bí mật kinh doanh", "bí mật công nghệ", "hợp đồng lao động", "giữ bản chính",
            "trả thiếu tiền lương", "không chi trả", "chưa chi trả", "từ chối chi trả",
            "không trả lương", "chậm trả lương", "nợ lương",
        ]) or (
            any(k in q_lower for k in ["bảo hiểm xã hội", "bảo hiểm bắt buộc", "bảo hiểm y tế", "tiền lương"])
            and any(
                k in q_lower
                for k in [
                    "trốn đóng", "không đóng", "chậm đóng", "chưa đóng", "từ chối đóng",
                    "không nộp", "chậm nộp", "trốn nộp", "chưa nộp", "từ chối nộp", "không trả",
                ]
            )
        )
        has_civil_kw = any(k in q_lower for k in [
            "lãi suất", "vượt trần", "lấn chiếm", "tràn ngập", "thấm xuống", "quên khóa",
            "không bàn giao", "từ chối bàn giao", "không hoàn trả", "từ chối hoàn trả",
            "không trả nợ", "không thanh toán", "từ chối thanh toán", "không bồi thường", "từ chối bồi thường",
        ]) or (
            (is_omission or is_unintentional)
            and any(k in q_lower for k in ["hư hỏng", "hư hại", "hợp đồng", "nghĩa vụ dân sự", "giao dịch dân sự"])
            and not has_labor_kw
        )
        has_crim_order_kw = is_rescue_omission or any(k in q_lower for k in [
            "ma túy", "chống người thi hành công vụ", "không cứu giúp", "không tố giác",
        ])

        if is_rescue_omission:
            category = "CRIMINAL_PUBLIC_ORDER"
        elif has_theft_kw:
            category = "PROPERTY_THEFT"
        elif has_homicide_kw:
            category = "HOMICIDE"
        elif has_harm_kw:
            category = "BODILY_HARM"
        elif has_damage_kw:
            category = "PROPERTY_DAMAGE"
        elif has_traffic_kw:
            category = "TRAFFIC"
        elif has_honor_kw:
            category = "HONOR_DIGNITY"
        elif has_crim_order_kw:
            category = "CRIMINAL_PUBLIC_ORDER"
        elif has_family_support_kw:
            category = "FAMILY_SUPPORT_OMISSION"
        elif has_labor_kw:
            category = "LABOR_DISCIPLINARY"
        elif has_civil_kw:
            category = "CIVIL_OBLIGATION"
        else:
            category = "ADMIN_REGULATORY"

        # 6. Phân loại vai trò từng chủ thể bằng phân tích tác nhân hành động & không hành động (loại trừ tân ngữ nạn nhân / cơ quan nhắc nhở)
        primary_unlawful_verbs = [
            "đập phá", "đập vỡ", "đập", "phá hoại", "hủy hoại", "đánh", "chém", "đâm",
            "trộm", "chiếm đoạt", "cướp", "lừa đảo", "đe dọa", "xúc phạm nghiêm trọng", "bịa đặt",
            "vu khống", "đăng tải", "lăng mạ", "làm nhục", "vượt đèn đỏ", "va chạm",
            "lấy cắp", "lén lút", "bắt cóc", "vi phạm quy định", "xả thải", "xả rác",
            "gây rối", "thả rông", "tiết lộ bí mật", "thu giữ", "áp đặt", "lấn chiếm",
            "tàng trữ", "mua bán trái phép", "chống người thi hành công vụ",
        ]
        negligent_cue_verbs = ["bất cẩn", "sơ suất", "cẩu thả", "để quên", "quên khóa"]
        fallback_consequence_verbs = ["gây thương tích", "làm hư hỏng", "gây thiệt hại"]
        known_alias_map: dict[str, str] = {}
        capitalized_aliases: list[str] = []
        for s in subjects:
            for al in s["aliases"]:
                known_alias_map[al.lower()] = al.lower()
                if al and al[0].isupper():
                    capitalized_aliases.append(al)

        agent_rx = (
            rf"(?<!nhà\s)(?<!của\s)(?<!từ\s)(?<!về\s)(?<!tới\s)(?<!đến\s)(?<!nghiệp\s)(?<!là\s)"
            rf"(?<!đánh\s)(?<!chém\s)(?<!đâm\s)(?<!cướp\s)(?<!lừa\s)(?<!bị\s)(?<!với\s)(?<!cho\s)(?<!nuôi\s)"
            rf"(?<!thấy\s)(?<!gặp\s)(?<!khiến\s)(?<!làm\s)(?<!cứu\s)(?<!giúp\s)(?<!trình\s)(?<!báo\s)"
            rf"\b{SUBJECT_PREFIX_RX}\s+([{UPPER_VN}0-9][{LOWER_VN}0-9]*(?:\s+[{UPPER_VN}0-9][{LOWER_VN}0-9]*)*)"
        )
        any_mention_rx = re.compile(
            rf"\b{SUBJECT_PREFIX_RX}\s+([{UPPER_VN}0-9][{LOWER_VN}0-9]*(?:\s+[{UPPER_VN}0-9][{LOWER_VN}0-9]*)*)"
        )
        concessive_split_rx = re.compile(
            r"^\s*(?:mặc\s+dù|dù\s+rằng|cho\s+dù|tuy\s+rằng|dù|tuy|bất\s+chấp)\b(.+?)(?:\b(?:nhưng|song)\b|,\s*)(.+)$",
            re.IGNORECASE | re.DOTALL,
        )
        co_offender_join_rx = re.compile(
            r"^\s*(?:\([^)]*\)\s*)?(?:rủ|cùng(?:\s+với)?|phối\s+hợp(?:\s+với)?|bàn\s+bạc\s+với|xúi\s+giục|và)\s*$",
            re.IGNORECASE,
        )

        def _matches_any(subj: dict, tok_set: set[str]) -> bool:
            return any(a.lower() in tok_set for a in subj["aliases"])

        def _extract_mentions(fragment: str) -> set[str]:
            found_m: set[str] = set()
            for m_any in any_mention_rx.finditer(fragment):
                tok = m_any.group(1).strip().lower()
                if not known_alias_map or tok in known_alias_map:
                    found_m.add(tok)
            for cap_al in capitalized_aliases:
                if re.search(rf"(?<!\w){re.escape(cap_al)}(?!\w)", fragment):
                    found_m.add(cap_al.lower())
            return found_m

        def _extract_agents_in_clause(clause_before_verb: str) -> set[str]:
            candidates: list[tuple[int, int, str]] = []
            for m_ag in re.finditer(agent_rx, clause_before_verb):
                cand_tok = m_ag.group(1).strip().lower()
                if not known_alias_map or cand_tok in known_alias_map:
                    candidates.append((m_ag.start(), m_ag.end(), cand_tok))
            for cap_al in capitalized_aliases:
                for m_bare in re.finditer(
                    rf"(?:^|[,;]\s*|\b(?:nhưng|song|tuy\s+nhiên|sau\s+đó|vì\s+vậy|nên|do\s+đó|thế\s+mà)\s+|nhằm\s+|đã\s+)({re.escape(cap_al)})(?!\w)",
                    clause_before_verb,
                ):
                    candidates.append((m_bare.start(1), m_bare.end(1), cap_al.lower()))
            if not candidates:
                return set()
            candidates.sort(key=lambda item: item[1])
            picked = {candidates[-1][2]}
            idx_c = len(candidates) - 1
            while idx_c > 0:
                prev_start, prev_end, prev_tok = candidates[idx_c - 1]
                cur_start, _, _ = candidates[idx_c]
                between_txt = clause_before_verb[prev_end:cur_start]
                if co_offender_join_rx.match(between_txt):
                    picked.add(prev_tok)
                    idx_c -= 1
                else:
                    break
            return picked

        def _collect_agents_at_positions(match_starts: list[int]) -> set[str]:
            found_set: set[str] = set()
            for pos in match_starts:
                preceding_full = query[:pos]
                last_period = max(preceding_full.rfind("."), preceding_full.rfind("\n"))
                sent_before = preceding_full[last_period + 1 :] if last_period != -1 else preceding_full

                after_full = query[pos:]
                next_periods = [idx_p for idx_p in (after_full.find("."), after_full.find("\n")) if idx_p != -1]
                sent_after = after_full[: min(next_periods)] if next_periods else after_full

                conc_m = concessive_split_rx.match(sent_before)
                conc_mentions: set[str] = set()
                main_before = sent_before
                if conc_m and conc_m.group(2).strip():
                    conc_mentions = _extract_mentions(conc_m.group(1))
                    main_before = conc_m.group(2)

                clause_agents = _extract_agents_in_clause(main_before)
                if clause_agents:
                    found_set |= clause_agents
                    continue

                # Kiểm tra mệnh đề nguyên nhân đứng sau động từ không hành động ('... không nộp thuế do anh Hải cố tình chây ỳ')
                causal_m = re.search(r"\b(?:do|vì|bởi)\s+(.+)$", sent_after, re.IGNORECASE)
                if causal_m:
                    post_agents = _extract_agents_in_clause(causal_m.group(1))
                    if post_agents:
                        found_set |= post_agents
                        continue

                # Giải quyết đại từ nhân xưng ('anh ấy', 'ông ta', 'chị ấy', 'bà ấy') hoặc lược chủ ngữ cơ sở kinh doanh
                main_low = main_before.lower()
                wants_male = bool(re.search(r"\b(?:anh\s+ấy|anh\s+ta|ông\s+ấy|ông\s+ta)\b", main_low))
                wants_female = bool(re.search(r"\b(?:chị\s+ấy|chị\s+ta|cô\s+ấy|bà\s+ấy|bà\s+ta)\b", main_low))
                non_conc_non_official = [
                    s for s in subjects if not _matches_any(s, conc_mentions) and not s.get("is_official")
                ]
                if wants_male:
                    gender_filtered = [s for s in non_conc_non_official if s.get("gender") == "M"] or non_conc_non_official
                    if gender_filtered:
                        found_set.add(next(iter(gender_filtered[-1]["aliases"])).lower())
                        continue
                if wants_female:
                    gender_filtered = [s for s in non_conc_non_official if s.get("gender") == "F"] or non_conc_non_official
                    if gender_filtered:
                        found_set.add(next(iter(gender_filtered[-1]["aliases"])).lower())
                        continue
                if conc_mentions and non_conc_non_official:
                    found_set.add(next(iter(non_conc_non_official[-1]["aliases"])).lower())
                    continue
                if conc_mentions and len(subjects) == 1:
                    found_set |= conc_mentions

            return found_set

        def _collect_agents_for_verbs(verb_list: list[str]) -> set[str]:
            starts = [
                m.start()
                for verb in verb_list
                for m in re.finditer(re.escape(verb), query, re.IGNORECASE)
            ]
            return _collect_agents_at_positions(starts)

        action_violating_tokens = _collect_agents_for_verbs(primary_unlawful_verbs)
        omission_violating_tokens = _collect_agents_at_positions([m[0] for m in omission_matches]) if omission_matches else set()
        violating_tokens = action_violating_tokens | omission_violating_tokens
        if not violating_tokens:
            violating_tokens = _collect_agents_for_verbs(negligent_cue_verbs)
        if not violating_tokens:
            violating_tokens = _collect_agents_for_verbs(fallback_consequence_verbs)

        defamation_verbs = ["nói không hay", "nói xấu", "chửi bới"]
        borderline_tokens = _collect_agents_for_verbs(defamation_verbs)

        violating_subjects = [
            s for s in subjects
            if _matches_any(s, violating_tokens) and not s.get("is_under_14")
        ]
        non_borderline_violating = [s for s in violating_subjects if not _matches_any(s, borderline_tokens)]

        if non_borderline_violating:
            offending_subjects = non_borderline_violating
        elif violating_subjects:
            offending_subjects = [violating_subjects[0]]
        else:
            non_off_fallback = [
                s for s in subjects
                if not s.get("is_official") and not s.get("is_under_14")
            ]
            chosen_fb = non_off_fallback[-1] if non_off_fallback else (subjects[0] if subjects else None)
            offending_subjects = [chosen_fb] if chosen_fb else []

        violating_subject = offending_subjects[-1] if offending_subjects else None
        offending_names_all = {s["name"] for s in offending_subjects}
        borderline_subjects = [
            s for s in subjects if _matches_any(s, borderline_tokens) and s["name"] not in offending_names_all
        ]
        borderline_names_final = {s["name"] for s in borderline_subjects}
        passive_subjects = [
            s for s in subjects if s["name"] not in offending_names_all and s["name"] not in borderline_names_final
        ]

        # Trích xuất mô tả hành vi thực tế, khách thể & biện pháp khắc phục đồng bộ 100% với dạng thức hành vi (Hành động / Không hành động)
        admin_object_desc = "Trật tự quản lý hành chính nhà nước và an toàn công cộng"
        admin_remedy_desc = "chấm dứt vi phạm và thực hiện đầy đủ nghĩa vụ pháp lý bắt buộc theo quy định"
        if is_pccc_topic:
            conduct_desc = "không trang bị, lắp đặt đầy đủ phương tiện phòng cháy, chữa cháy theo quy định an toàn bắt buộc đối với cơ sở kinh doanh"
            admin_object_desc = "Trật tự quản lý hành chính nhà nước (về an toàn phòng cháy, chữa cháy, điều kiện kinh doanh và an toàn công cộng)"
            admin_remedy_desc = "trang bị, lắp đặt đầy đủ phương tiện an toàn phòng cháy, chữa cháy đúng quy chuẩn"
        elif any(k in q_lower for k in ["không nộp", "chậm nộp", "trốn nộp", "trốn thuế", "chưa nộp", "từ chối nộp"]):
            if "phạt" in q_lower:
                conduct_desc = "không chấp hành nộp tiền phạt vi phạm hành chính đúng thời hạn theo quyết định của cơ quan có thẩm quyền"
            else:
                conduct_desc = "không nộp hoặc chậm nộp thuế, khoản thu bắt buộc vào ngân sách nhà nước đúng thời hạn theo quy định pháp luật"
            admin_object_desc = "Trật tự quản lý hành chính nhà nước trong lĩnh vực thuế, ngân sách và kỷ cương chấp hành nghĩa vụ tài chính công"
            admin_remedy_desc = "nộp đủ khoản tiền nghĩa vụ còn thiếu và tiền chậm nộp theo quy định pháp luật"
        elif any(k in q_lower for k in ["không đăng ký", "chưa đăng ký"]):
            if "kinh doanh" in q_lower:
                conduct_desc = "không đăng ký kinh doanh với cơ quan nhà nước có thẩm quyền theo quy định bắt buộc của pháp luật"
            elif any(w in q_lower for w in ["tạm trú", "thường trú", "cư trú"]):
                conduct_desc = "không đăng ký cư trú, tạm trú theo quy định bắt buộc của pháp luật về quản lý cư trú"
            else:
                conduct_desc = "không đăng ký theo quy định bắt buộc với cơ quan quản lý nhà nước có thẩm quyền"
            admin_object_desc = "Trật tự quản lý hành chính nhà nước về đăng ký kinh doanh, quản lý cư trú và cấp phép chuyên ngành"
            admin_remedy_desc = "thực hiện đầy đủ thủ tục đăng ký hợp pháp theo quy định"
        elif any(k in q_lower for k in ["không kê khai", "chưa kê khai", "không khai báo", "không thông báo", "không báo cáo", "không niêm yết"]):
            conduct_desc = "không kê khai, khai báo hoặc không thông báo thông tin bắt buộc đúng thời hạn theo quy định pháp luật"
            admin_object_desc = "Trật tự quản lý hành chính nhà nước về kê khai, minh bạch thông tin và giám sát chuyên ngành"
            admin_remedy_desc = "thực hiện đầy đủ nghĩa vụ kê khai, báo cáo đúng quy định pháp luật"
        elif "xả thải" in q_lower or "xả rác" in q_lower:
            conduct_desc = "xả rác thải, chất thải trái quy định gây mất vệ sinh và trật tự công cộng"
            admin_object_desc = "Trật tự quản lý hành chính nhà nước về vệ sinh môi trường và trật tự công cộng"
            admin_remedy_desc = "khôi phục tình trạng vệ sinh ban đầu và chấm dứt hành vi xả thải trái phép"
        elif "thả rông" in q_lower or "rọ mõm" in q_lower:
            if is_omission:
                conduct_desc = "không đeo rọ mõm, không xích giữ an toàn theo quy định bắt buộc khi đưa vật nuôi ra nơi công cộng"
            else:
                conduct_desc = "thả rông động vật nuôi nơi công cộng trái quy định an toàn"
            admin_object_desc = "Trật tự an toàn công cộng và quy tắc quản lý vật nuôi tại khu dân cư"
            admin_remedy_desc = "thực hiện đầy đủ biện pháp rọ mõm, xích giữ an toàn đối với vật nuôi"
        elif "gây rối" in q_lower or "trật tự công cộng" in q_lower:
            conduct_desc = "gây mất trật tự công cộng tại khu dân cư"
            admin_object_desc = "Trật tự công cộng và nếp sống văn minh đô thị"
            admin_remedy_desc = "chấm dứt hành vi gây rối và bảo đảm trật tự chung"
        elif is_omission:
            conduct_desc = "không chấp hành, bỏ mặc nghĩa vụ pháp lý hoặc yêu cầu quản lý bắt buộc theo quy định của pháp luật"
            admin_remedy_desc = "buộc thực hiện đầy đủ nghĩa vụ pháp lý và biện pháp khắc phục hậu quả theo quy định"
        else:
            conduct_desc = "làm trái quy tắc quản lý hành chính nhà nước trong lĩnh vực chuyên ngành"

        # Hàng rào bất biến chống tự mâu thuẫn: nếu mô tả hành vi bắt đầu bằng cụm từ không hành động, bắt buộc dạng thức là 'không hành động'
        if conduct_desc.strip().lower().startswith(
            ("không ", "chưa ", "trốn ", "chậm ", "quên ", "để quên", "từ chối ", "bỏ sót ", "tự ý bỏ việc")
        ):
            is_omission = True
            modality_label = "không hành động"

        # Chi tiết hóa mô tả cho nhóm Lao động / Dân sự / Hình sự công cộng
        if any(k in q_lower for k in ["không chi trả", "chưa chi trả", "từ chối chi trả", "không trả lương", "chậm trả lương", "trả thiếu tiền lương", "nợ lương"]):
            labor_conduct_desc = "không chi trả đầy đủ, đúng thời hạn tiền lương hợp pháp cho người lao động theo quy định của pháp luật lao động"
            labor_statutes_desc = "Điều 13, Điều 98 Bộ luật Lao động năm 2019 và Điều 5, Điều 21, Điều 23 Luật Xử lý vi phạm hành chính năm 2012"
            labor_liability_desc = "**Vi phạm pháp luật lao động / hành chính trong lĩnh vực lao động** (phát sinh trách nhiệm hành chính và buộc trả đủ tiền lương hợp pháp cho người lao động)"
        elif any(
            k in q_lower
            for k in [
                "trốn đóng", "không đóng", "chậm đóng", "chưa đóng", "từ chối đóng",
                "không nộp", "chậm nộp", "trốn nộp", "chưa nộp", "từ chối nộp",
            ]
        ) and "bảo hiểm" in q_lower:
            labor_conduct_desc = "trốn đóng, không đóng nộp bảo hiểm bắt buộc cho người lao động theo quy định của pháp luật"
            labor_statutes_desc = "Điều 13, Điều 17 Bộ luật Lao động năm 2019 và Điều 5, Điều 21, Điều 23 Luật Xử lý vi phạm hành chính năm 2012"
            labor_liability_desc = "**Vi phạm pháp luật lao động / hành chính về bảo hiểm bắt buộc** (bị xử phạt hành chính, buộc truy nộp đủ số tiền bảo hiểm trốn đóng; nếu đủ định lượng luật định có thể bị truy cứu trách nhiệm hình sự)"
        elif any(k in q_lower for k in ["tự ý bỏ việc", "tự ý nghỉ việc", "bỏ vị trí trực"]):
            labor_conduct_desc = "tự ý bỏ việc không có lý do chính đáng, bỏ mặc công việc được giao trái hợp đồng và nội quy lao động"
            labor_statutes_desc = "Điều 122 và Điều 125 Bộ luật Lao động năm 2019"
            labor_liability_desc = "**Vi phạm kỷ luật lao động** (phát sinh trách nhiệm kỷ luật lao động theo Điều 122, Điều 125 Bộ luật Lao động năm 2019)"
        else:
            labor_conduct_desc = (
                "bỏ mặc, không chấp hành đúng nghĩa vụ pháp lý bắt buộc trong quan hệ lao động"
                if is_omission
                else "vi phạm nghĩa vụ lao động hoặc nội quy kỷ luật lao động trong quan hệ lao động"
            )
            labor_statutes_desc = "Điều 17, Điều 122 và Điều 125 Bộ luật Lao động năm 2019"
            labor_liability_desc = "**Vi phạm kỷ luật lao động / pháp luật lao động** (phát sinh trách nhiệm kỷ luật lao động hoặc trách nhiệm hành chính trong lĩnh vực lao động)"

        civil_conduct_desc = (
            "bỏ mặc, không bàn giao/thanh toán hoặc không chấp hành nghĩa vụ dân sự, nghĩa vụ bảo quản an toàn theo thỏa thuận hợp pháp và luật định, xâm phạm quyền tài sản của chủ thể khác"
            if is_omission
            else "xác lập, thực hiện giao dịch dân sự vượt quá giới hạn luật định hoặc tác động xâm phạm quyền dân sự hợp pháp của chủ thể khác"
        )
        crim_order_conduct_desc = (
            "không cứu giúp người khác đang ở trong tình trạng nguy hiểm đến tính mạng dù có đủ điều kiện cứu giúp, dẫn đến hậu quả nạn nhân tử vong"
            if is_rescue_omission
            else "xâm phạm nghiêm trọng trật tự an toàn công cộng, hoạt động công vụ hoặc nghĩa vụ pháp định bị Bộ luật Hình sự nghiêm cấm"
        )

        # 7. Xây dựng bài giải 3 phần chuẩn Barem Điểm 10/10 DUT
        lines = []
        lines.append("[BÀI THI BÀI TẬP TÌNH HUỐNG — CHUẨN BAREM ĐIỂM 10 ĐHBK ĐÀ NẴNG]")
        lines.append(f"## PHÂN TÍCH TÌNH HUỐNG PHÁP LUẬT: {location_str.upper()}\n")
        lines.append("---\n")

        # PHẦN 1: XÁC ĐỊNH CÓ HAY KHÔNG VI PHẠM PHÁP LUẬT
        lines.append("### PHẦN 1: XÁC ĐỊNH CÓ HAY KHÔNG VI PHẠM PHÁP LUẬT CỦA CÁC CHỦ THỂ\n")

        idx_counter = 1
        for s in passive_subjects:
            s_extra = f" ({s['extra']})" if s["extra"] else ""
            lines.append(f"{idx_counter}. **Đối với {s['full_name']}{s_extra}:**")
            lines.append(f"   - **Kết luận:** **{s['full_name']} KHÔNG vi phạm pháp luật.**")
            lines.append(
                f"   - **Giải thích:** {s['full_name']} chỉ tham gia giao tiếp, thực thi công vụ/quyền hợp pháp hoặc là bên chịu tác động trong tình huống; "
                f"không có hành vi xúi giục, kích động hay thực hiện hành vi trái pháp luật. "
                f"Hành vi của {s['full_name']} không xâm phạm bất kỳ quan hệ xã hội nào được pháp luật bảo vệ."
            )
            idx_counter += 1

        for s in borderline_subjects:
            s_extra = f" ({s['extra']})" if s["extra"] else ""
            lines.append(f"{idx_counter}. **Đối với {s['full_name']}{s_extra}:**")
            lines.append("   - **Hành vi:** Có lời nói không hay hoặc bình phẩm tiêu cực về người khác trong đời sống hàng ngày.")
            lines.append("   - **Đánh giá pháp lý:**")
            lines.append(
                "     + *Trường hợp 1:* Nếu những lời nói này chỉ mang tính định kiến, dị nghị sinh hoạt hàng xóm thường nhật, "
                "chưa đến mức xúc phạm nghiêm trọng đến nhân phẩm, danh dự của người khác thì đây thuộc phạm trù quy phạm đạo đức, ứng xử xã hội, **chưa đủ yếu tố cấu thành vi phạm pháp luật**."
            )
            lines.append(
                "     + *Trường hợp 2:* Nếu có hành vi bịa đặt, loan truyền thông tin sai sự thật nhằm xúc phạm nghiêm trọng danh dự, nhân phẩm của người khác "
                "thì hành vi này cấu thành **Vi phạm pháp luật hành chính** (theo Điểm a Khoản 3 Điều 7 Nghị định 144/2021/NĐ-CP) và vi phạm dân sự phát sinh nghĩa vụ bồi thường thiệt hại ngoài hợp đồng (theo Điều 34 và Điều 592 BLDS 2015)."
            )
            idx_counter += 1

        fault_label_dyn = (
            ("vô ý vì quá tự tin" if is_negligence_overconfident else "vô ý do cẩu thả")
            if is_unintentional
            else ("cố ý gián tiếp" if is_indirect_intent else "cố ý trực tiếp")
        )
        pure_omission_co_offenders = [
            s
            for s in offending_subjects
            if _matches_any(s, omission_violating_tokens) and not _matches_any(s, action_violating_tokens)
        ]
        has_mixed_action_and_omission = bool(pure_omission_co_offenders) and len(pure_omission_co_offenders) < len(offending_subjects)

        for v_subj in offending_subjects:
            v_extra = f" ({v_subj['extra']})" if v_subj["extra"] else ""
            lines.append(f"{idx_counter}. **Đối với {v_subj['full_name']}{v_extra}:**")
            lines.append(f"   - **Kết luận:** **{v_subj['full_name']} CÓ VI PHẠM PHÁP LUẬT.**")
            lines.append("   - **Giải thích qua 4 dấu hiệu vi phạm:**")
            subj_is_pure_omission = has_mixed_action_and_omission and v_subj in pure_omission_co_offenders

            if subj_is_pure_omission:
                if has_rescue_omission_kw:
                    lines.append("     + *Hành vi cụ thể:* Thực hiện hành vi không cứu giúp người khác đang ở trong tình trạng nguy hiểm đến tính mạng dù có đủ điều kiện cứu giúp, dẫn đến hậu quả nạn nhân tử vong. Đây là hành vi thể hiện dưới dạng **không hành động**.")
                    lines.append("     + *Trái pháp luật:* Trái quy định của Bộ luật Hình sự năm 2015 (Điều 132 — Tội không cứu giúp người đang ở trong tình trạng nguy hiểm đến tính mạng).")
                else:
                    lines.append(f"     + *Hành vi cụ thể:* Thực hiện hành vi {conduct_desc}. Đây là hành vi thể hiện dưới dạng **không hành động**.")
                    lines.append("     + *Trái pháp luật:* Trái quy định pháp luật về nghĩa vụ bắt buộc phải thực hiện (Điều 2, Điều 5, Điều 21 Luật Xử lý vi phạm hành chính năm 2012).")
                lines.append("     + *Có lỗi:* Lỗi **cố ý trực tiếp** (nhận thức rõ nghĩa vụ pháp lý bắt buộc nhưng cố tình không thực hiện).")
            elif category == "HOMICIDE":
                w_note = f" bằng {weapon_str}" if weapon_str else ""
                lines.append(f"     + *Hành vi cụ thể:* Thực hiện hành vi dùng vũ lực nguy hiểm{w_note} tấn công vào vùng trọng yếu của nạn nhân dẫn đến tử vong. Đây là hành vi thực hiện dưới dạng **hành động**.")
                lines.append("     + *Trái pháp luật:* Trái pháp luật hình sự (Điều 123 Bộ luật Hình sự năm 2015 — Tội giết người), đồng thời xâm phạm quan hệ dân sự về bồi thường thiệt hại do tính mạng bị xâm phạm (Điều 584 Bộ luật Dân sự năm 2015).")
                lines.append(f"     + *Có lỗi:* Lỗi **{fault_label_dyn}** (theo Điều 10 Bộ luật Hình sự năm 2015).")
            elif category == "BODILY_HARM":
                if is_unintentional:
                    bh_mod = "không hành động" if is_omission else "hành động"
                    bh_act = (
                        "Bỏ sót, không thực hiện đầy đủ nghĩa vụ kiểm tra quy tắc an toàn chuyên môn gây thương tích, tổn hại sức khỏe cho nạn nhân"
                        if is_omission
                        else "Thực hiện quy trình chuyên môn/sinh hoạt thiếu cẩn trọng, vi phạm quy tắc an toàn gây thương tích, tổn hại sức khỏe cho nạn nhân"
                    )
                    lines.append(f"     + *Hành vi cụ thể:* {bh_act}. Đây là hành vi thực hiện dưới dạng **{bh_mod}**.")
                    lines.append("     + *Trái pháp luật:* Trái pháp luật hình sự (Điều 138 hoặc Điều 129 Bộ luật Hình sự 2015 tùy hậu quả) hoặc hành chính, đồng thời xâm phạm quan hệ dân sự (Điều 584, Điều 590 Bộ luật Dân sự 2015).")
                    lines.append(f"     + *Có lỗi:* Lỗi **{fault_label_dyn}** (theo Điều 11 Bộ luật Hình sự 2015).")
                elif is_omission:
                    lines.append("     + *Hành vi cụ thể:* Cố tình không lắp đặt, không thực hiện biện pháp che chắn, bảo đảm an toàn bắt buộc dù biết rõ nguy cơ mất an toàn, dẫn đến hậu quả gây thương tích, tổn hại sức khỏe cho nạn nhân. Đây là hành vi thể hiện dưới dạng **không hành động**.")
                    lines.append("     + *Trái pháp luật:* Trái quy định pháp luật hành chính về an toàn, phòng ngừa rủi ro (Điều 5, Điều 21 Luật Xử lý vi phạm hành chính năm 2012) hoặc pháp luật hình sự (Điều 134, Điều 138 Bộ luật Hình sự 2015 tùy tính chất lỗi và hậu quả), đồng thời xâm phạm quan hệ dân sự (Điều 584, Điều 590 Bộ luật Dân sự 2015).")
                    lines.append(f"     + *Có lỗi:* Lỗi **{fault_label_dyn}**.")
                else:
                    lines.append("     + *Hành vi cụ thể:* Tìm đến tận nơi và thực hiện hành vi dùng vũ lực tấn công, đánh đập, gây thương tích cho nạn nhân. Đây là hành vi thực hiện dưới dạng **hành động**.")
                    lines.append("     + *Trái pháp luật:* Trái pháp luật hành chính (Điểm a Khoản 5 Điều 7 Nghị định 144/2021/NĐ-CP) hoặc pháp luật hình sự (Điều 134 BLHS 2015) về bảo vệ tính mạng, sức khỏe công dân, đồng thời xâm phạm quan hệ dân sự (Điều 584, Điều 590 BLDS 2015).")
                    lines.append(f"     + *Có lỗi:* Lỗi **{fault_label_dyn}**.")
            elif category == "PROPERTY_THEFT":
                lines.append("     + *Hành vi cụ thể:* Lén lút, bí mật tiếp cận và thực hiện hành vi chiếm đoạt tài sản của nạn nhân mà không được sự đồng ý của chủ sở hữu. Đây là hành vi thực hiện dưới dạng **hành động**.")
                lines.append("     + *Trái pháp luật:* Trái pháp luật hành chính (Điểm a Khoản 1 Điều 15 Nghị định 144/2021/NĐ-CP) hoặc pháp luật hình sự (Điều 173 BLHS 2015) về bảo vệ quyền sở hữu tài sản của công dân, đồng thời xâm phạm quan hệ dân sự (Điều 584, Điều 589 BLDS 2015).")
                lines.append("     + *Có lỗi:* Lỗi **cố ý trực tiếp**.")
            elif category == "TRAFFIC":
                if is_omission:
                    lines.append("     + *Hành vi cụ thể:* Khi tham gia giao thông đường bộ đã không thực hiện nghĩa vụ bắt buộc theo quy tắc an toàn giao thông (như không đội mũ bảo hiểm, không chấp hành hiệu lệnh hoặc không bật tín hiệu an toàn). Đây là hành vi vi phạm dưới dạng **không hành động**.")
                else:
                    lines.append("     + *Hành vi cụ thể:* Điều khiển phương tiện vi phạm quy tắc an toàn giao thông đường bộ (như vượt đèn đỏ, va chạm, đi sai làn). Đây là hành vi vi phạm dưới dạng **hành động**.")
                lines.append("     + *Trái pháp luật:* Trái quy định pháp luật hành chính về trật tự an toàn giao thông (Điều 5, Điều 21 Luật Xử lý vi phạm hành chính năm 2012); đồng thời xâm phạm quan hệ bồi thường thiệt hại nếu có hậu quả xảy ra (Điều 584, Điều 589, Điều 590 Bộ luật Dân sự 2015).")
                lines.append("     + *Có lỗi:* Lỗi **cố ý đối với hành vi vi phạm quy tắc hành chính; vô ý đối với hậu quả thiệt hại xảy ra**.")
            elif category == "HONOR_DIGNITY":
                lines.append("     + *Hành vi cụ thể:* Thực hiện hành vi đăng tải, bịa đặt hoặc dùng lời lẽ lăng mạ, bôi nhọ, xúc phạm nghiêm trọng đến danh dự, nhân phẩm của người khác. Đây là hành vi thực hiện dưới dạng **hành động**.")
                lines.append("     + *Trái pháp luật:* Trái pháp luật hành chính (Điểm a Khoản 3 Điều 7 Nghị định 144/2021/NĐ-CP) hoặc pháp luật hình sự (Điều 155, Điều 156 BLHS 2015) về bảo vệ danh dự, nhân phẩm công dân, đồng thời xâm phạm quyền nhân thân dân sự (Điều 34, Điều 584, Điều 592 BLDS 2015).")
                lines.append("     + *Có lỗi:* Lỗi **cố ý trực tiếp**.")
            elif category == "PROPERTY_DAMAGE":
                lines.append("     + *Hành vi cụ thể:* Thực hiện hành vi đập phá hoặc gây tác động trực tiếp làm hư hỏng tài sản của người khác. Đây là hành vi thực hiện dưới dạng **hành động**.")
                lines.append("     + *Trái pháp luật:* Trái pháp luật hành chính (Điểm a Khoản 2 Điều 15 Nghị định 144/2021/NĐ-CP) hoặc pháp luật hình sự (Điều 178 BLHS 2015) về bảo vệ tài sản công dân, đồng thời xâm phạm quan hệ dân sự (Điều 584, Điều 589 BLDS 2015).")
                lines.append(f"     + *Có lỗi:* Lỗi **{fault_label_dyn}**.")
            elif category == "FAMILY_SUPPORT_OMISSION":
                lines.append("     + *Hành vi cụ thể:* Thực hiện hành vi trốn tránh, từ chối không cấp dưỡng theo quy định của pháp luật hôn nhân và gia đình dù có khả năng thực tế. Đây là hành vi thể hiện dưới dạng **không hành động**.")
                lines.append("     + *Trái pháp luật:* Trái quy định của pháp luật hôn nhân và gia đình (Điều 5, Điều 69, Điều 70, Điều 81 Luật Hôn nhân và Gia đình năm 2014) và pháp luật hành chính (Điều 5, Điều 21 Luật Xử lý vi phạm hành chính năm 2012).")
                lines.append(f"     + *Có lỗi:* Lỗi **{fault_label_dyn}**.")
            elif category == "LABOR_DISCIPLINARY":
                lines.append(f"     + *Hành vi cụ thể:* Thực hiện hành vi {labor_conduct_desc}. Đây là hành vi thực hiện dưới dạng **{modality_label}**.")
                lines.append(f"     + *Trái pháp luật:* Trái quy định của pháp luật lao động và quản lý lao động ({labor_statutes_desc}).")
                lines.append(f"     + *Có lỗi:* Lỗi **{fault_label_dyn}**.")
            elif category == "CIVIL_OBLIGATION":
                lines.append(f"     + *Hành vi cụ thể:* Thực hiện hành vi {civil_conduct_desc}. Đây là hành vi thể hiện dưới dạng **{modality_label}**.")
                lines.append("     + *Trái pháp luật:* Trái quy định của pháp luật dân sự (Điều 3, Điều 117, Điều 468, Điều 584, Điều 589 Bộ luật Dân sự năm 2015).")
                lines.append(f"     + *Có lỗi:* Lỗi **{fault_label_dyn}**.")
            elif category == "CRIMINAL_PUBLIC_ORDER":
                lines.append(f"     + *Hành vi cụ thể:* Thực hiện hành vi {crim_order_conduct_desc}. Đây là hành vi thể hiện dưới dạng **{modality_label}**.")
                lines.append("     + *Trái pháp luật:* Trái quy định của Bộ luật Hình sự năm 2015 (như Điều 132, Điều 249, Điều 251 hoặc Điều 330 tùy hành vi cụ thể).")
                lines.append(f"     + *Có lỗi:* Lỗi **{fault_label_dyn}**.")
            else:  # ADMIN_REGULATORY
                lines.append(f"     + *Hành vi cụ thể:* Thực hiện hành vi {conduct_desc}. Đây là hành vi thể hiện dưới dạng **{modality_label}**.")
                lines.append("     + *Trái pháp luật:* Trái quy định pháp luật hành chính về quản lý nhà nước, an toàn công cộng và phòng ngừa rủi ro (Điều 2, Điều 5, Điều 21 Luật Xử lý vi phạm hành chính năm 2012).")
                if is_unintentional:
                    lines.append(f"     + *Có lỗi:* Lỗi **{fault_label_dyn}** — chủ thể do thiếu thận trọng, lơ là nên không thực hiện đúng nghĩa vụ pháp lý bắt buộc dù buộc phải biết và có thể thực hiện.")
                else:
                    lines.append(f"     + *Có lỗi:* Lỗi **{fault_label_dyn}** — chủ thể nhận thức được nghĩa vụ pháp lý bắt buộc nhưng vẫn vi phạm.")

            if v_subj.get("age_label") or v_subj.get("birth_year"):
                age_bits = []
                if v_subj.get("age_label"):
                    age_bits.append(v_subj["age_label"])
                if v_subj.get("birth_year"):
                    age_bits.append(f"sinh năm {v_subj['birth_year']}")
                lines.append(f"     + *Năng lực trách nhiệm pháp lý:* Chủ thể ({', '.join(age_bits)}) đủ tuổi chịu trách nhiệm pháp lý theo luật định, có đầy đủ khả năng nhận thức và điều khiển hành vi, không mắc bệnh tâm thần.")
            else:
                lines.append("     + *Năng lực trách nhiệm pháp lý:* Chủ thể là người đã thành niên (hoặc đủ tuổi chịu trách nhiệm theo luật định), có đầy đủ khả năng nhận thức và điều khiển hành vi, không mắc bệnh tâm thần.")
            idx_counter += 1

        lines.append("\n---\n")

        # PHẦN 2: PHÂN TÍCH CẤU THÀNH VI PHẠM PHÁP LUẬT
        v_title = (
            " và ".join(s["full_name"] for s in offending_subjects)
            if offending_subjects
            else "CHỦ THỂ VI PHẠM"
        )
        lines.append(f"### PHẦN 2: PHÂN TÍCH CẤU THÀNH VI PHẠM PHÁP LUẬT CỦA {v_title.upper()}\n")

        lines.append("#### 1. Mặt khách quan:")
        if category == "HOMICIDE":
            w_desc = f" sử dụng {weapon_str}" if weapon_str else ""
            lines.append(f"- **Hành vi trái pháp luật:** {v_title} thực hiện hành vi{w_desc} tấn công vào vùng trọng yếu (đỉnh thóp đầu/cơ thể) của nạn nhân dưới dạng **hành động** trực tiếp, tước đoạt tính mạng của nạn nhân trái pháp luật.")
            lines.append("- **Hậu quả:**")
            lines.append("  + Nạn nhân tử vong (tước đoạt quyền sống của con người).")
            lines.append(f"  + Gây mất an ninh trật tự, an toàn xã hội nghiêm trọng tại địa bàn {location_str}.")
            lines.append(f"- **Mối quan hệ nhân quả:** Hành vi dùng hung khí tấn công của {v_title} là nguyên nhân trực tiếp dẫn đến cái chết của nạn nhân.")
        elif category == "HOMICIDE":
            is_jealous = "ghen" in q_lower or ("vợ của" in q_lower and any(k in q_lower for k in ["quan hệ", "chửi mắng", "ngoại tình"]))
            lines.append("- **Lỗi:** **Lỗi cố ý trực tiếp** (theo Khoản 1 Điều 10 BLHS 2015).")
            lines.append(f"  + *Về lý trí:* {v_title} nhận thức rõ hành vi dùng hung khí nguy hiểm tấn công vào vùng trọng yếu của nạn nhân có khả năng tước đoạt tính mạng và thấy trước hậu quả chết người tất yếu/có thể xảy ra.")
            lines.append(f"  + *Về ý chí:* {v_title} mong muốn hậu quả tử vong xảy ra đối với nạn nhân (hoặc che giấu vết thương để mặc hậu quả chết người xảy ra).")
            if is_jealous:
                lines.append("- **Động cơ:** Ghen tuông, thù tức, mâu thuẫn tình cảm gia đình.")
            else:
                lines.append("- **Động cơ:** Mâu thuẫn cá nhân, thù tức.")
            lines.append("- **Mục đích:** Tước đoạt tính mạng của nạn nhân để trả thù.")
        elif category == "BODILY_HARM":
            bh_mod_2 = "không hành động" if is_omission else "hành động"
            if is_omission:
                lines.append("- **Hành vi trái pháp luật:** Hành vi không thực hiện đầy đủ nghĩa vụ che chắn, kiểm tra và bảo đảm an toàn bắt buộc dẫn đến hậu quả nạn nhân bị thương tích, tổn hại sức khỏe (thể hiện dưới dạng **không hành động**) mà không có căn cứ loại trừ trách nhiệm pháp lý.")
            else:
                lines.append(f"- **Hành vi trái pháp luật:** Hành vi gây thương tích hoặc gây tổn hại sức khỏe cho nạn nhân trái pháp luật (thể hiện dưới dạng **{bh_mod_2}**) mà không có căn cứ loại trừ trách nhiệm pháp lý.")
            if has_mixed_action_and_omission and has_rescue_omission_kw:
                om_names = ", ".join(s["full_name"] for s in pure_omission_co_offenders)
                lines.append(f"  + *Hành vi độc lập kế tiếp:* {om_names} thực hiện hành vi không cứu giúp nạn nhân đang nguy kịch tính mạng dù có điều kiện (thể hiện dưới dạng **không hành động**).")
            lines.append("- **Hậu quả:**")
            lines.append("  + Gây tổn hại sức khỏe, thương tích thân thể đối với nạn nhân.")
            lines.append(f"  + Gây mất an ninh trật tự, an toàn xã hội tại địa bàn {location_str}.")
            lines.append(f"- **Mối quan hệ nhân quả:** Hành vi trái pháp luật của {v_title} là nguyên nhân trực tiếp dẫn đến thương tích và tổn hại sức khỏe của nạn nhân.")
        elif category == "PROPERTY_THEFT":
            lines.append("- **Hành vi trái pháp luật:** Hành vi lén lút, bí mật chuyển dịch tài sản của chủ sở hữu hợp pháp sang quyền kiểm soát bất hợp pháp của mình mà không được sự đồng ý của chủ sở hữu. Hành vi được thực hiện dưới dạng hành động cụ thể.")
            lines.append("- **Hậu quả:**")
            lines.append("  + Làm cho nạn nhân mất quyền chiếm hữu, sử dụng, định đoạt đối với tài sản hợp pháp của mình, gây thiệt hại về giá trị tài sản.")
            lines.append(f"  + Gây mất an ninh trật tự, an toàn xã hội tại địa bàn {location_str}.")
            lines.append(f"- **Mối quan hệ nhân quả:** Hành vi chiếm đoạt tài sản của {v_title} là nguyên nhân trực tiếp làm nạn nhân mất tài sản.")
        elif category == "TRAFFIC":
            if is_omission:
                lines.append("- **Hành vi trái pháp luật:** Hành vi không thực hiện đúng nghĩa vụ bắt buộc về an toàn giao thông đường bộ, thể hiện dưới dạng **không hành động**.")
            else:
                lines.append("- **Hành vi trái pháp luật:** Hành vi điều khiển phương tiện vi phạm quy tắc an toàn giao thông đường bộ (vượt đèn đỏ, va chạm, đi sai phần đường quy định), thực hiện dưới dạng **hành động**.")
            lines.append("- **Hậu quả:**")
            lines.append("  + Tiềm ẩn nguy cơ gây tai nạn hoặc trực tiếp gây thiệt hại về tính mạng, sức khỏe, tài sản của người tham gia giao thông.")
            lines.append(f"  + Gây mất trật tự an toàn giao thông đường bộ tại địa bàn {location_str}.")
            lines.append(f"- **Mối quan hệ nhân quả:** Hành vi vi phạm quy tắc giao thông của {v_title} là nguyên nhân trực tiếp dẫn đến sự cố, va chạm hoặc thiệt hại.")
        elif category == "HONOR_DIGNITY":
            lines.append("- **Hành vi trái pháp luật:** Hành vi dùng lời lẽ, bài viết lăng mạ, bôi nhọ, xúc phạm nghiêm trọng đến nhân phẩm, danh dự của người khác trước cộng đồng.")
            lines.append("- **Hậu quả:**")
            lines.append("  + Làm tổn hại danh dự, nhân phẩm, uy tín của nạn nhân trong mắt cộng đồng; gây ảnh hưởng nghiêm trọng đến đời sống tinh thần và tâm lý.")
            lines.append(f"  + Gây mất trật tự xã hội và nếp sống văn minh tại địa bàn {location_str}.")
            lines.append(f"- **Mối quan hệ nhân quả:** Hành vi lăng mạ, xúc phạm của {v_title} là nguyên nhân trực tiếp làm tổn hại danh dự, nhân phẩm của nạn nhân.")
        elif category == "PROPERTY_DAMAGE":
            lines.append("- **Hành vi trái pháp luật:** Hành vi dùng vũ lực đập phá, phá hoại đồ đạc, tài sản tại nơi xảy ra sự việc mà không được sự đồng ý của chủ sở hữu tài sản. Hành vi được thực hiện dưới dạng hành động cụ thể.")
            lines.append("- **Hậu quả:**")
            lines.append("  + Làm hư hỏng, hư hại hoặc biến dạng, mất giá trị sử dụng các đồ đạc, tài sản của nạn nhân.")
            lines.append(f"  + Gây mất trật tự công cộng và an ninh an toàn xã hội tại địa bàn {location_str}.")
            lines.append(f"- **Mối quan hệ nhân quả:** Hành vi dùng vũ lực đập phá của {v_title} là nguyên nhân trực tiếp dẫn đến hậu quả tài sản bị hư hại.")
        elif category == "FAMILY_SUPPORT_OMISSION":
            lines.append(f"- **Hành vi trái pháp luật:** {v_title} thực hiện hành vi từ chối, trốn tránh không cấp dưỡng nuôi dưỡng người được cấp dưỡng dù có điều kiện thực tế, thể hiện dưới dạng thức **không hành động**.")
            lines.append(f"- **Hậu quả:** Xâm phạm trực tiếp quyền được nuôi dưỡng, chăm sóc hợp pháp của người được cấp dưỡng và tính nghiêm minh của pháp luật tại {location_str}.")
            lines.append(f"- **Mối quan hệ nhân quả:** Hành vi không thực hiện nghĩa vụ cấp dưỡng của {v_title} trực tiếp gây thiệt hại đến quyền lợi hợp pháp của người được cấp dưỡng.")
        elif category == "LABOR_DISCIPLINARY":
            lines.append(f"- **Hành vi trái pháp luật:** {v_title} thực hiện hành vi {labor_conduct_desc}, được thể hiện dưới dạng **{modality_label}**.")
            lines.append("- **Hậu quả:** Xâm hại quyền lợi hợp pháp của người lao động, trật tự quản lý lao động hoặc hoạt động sản xuất kinh doanh trong quan hệ lao động.")
            lines.append(f"- **Mối quan hệ nhân quả:** Hành vi vi phạm của {v_title} là nguyên nhân trực tiếp dẫn đến sự gián đoạn/thiệt hại quyền lợi trong quan hệ lao động.")
        elif category == "CIVIL_OBLIGATION":
            lines.append(f"- **Hành vi trái pháp luật:** {v_title} thực hiện hành vi {civil_conduct_desc}, thể hiện dưới dạng **{modality_label}**.")
            lines.append("- **Hậu quả:** Gây thiệt hại về tài sản hoặc xâm phạm quyền, lợi ích hợp pháp của bên có quyền trong quan hệ dân sự.")
            lines.append(f"- **Mối quan hệ nhân quả:** Hành vi trái pháp luật của {v_title} trực tiếp dẫn đến thiệt hại/hệ quả pháp lý dân sự nêu trên.")
        elif category == "CRIMINAL_PUBLIC_ORDER":
            lines.append(f"- **Hành vi trái pháp luật:** {v_title} thực hiện hành vi {crim_order_conduct_desc}, thể hiện dưới dạng **{modality_label}**.")
            lines.append(f"- **Hậu quả:** Xâm hại trực tiếp tính mạng con người, trật tự an toàn công cộng hoặc hoạt động đúng đắn của cơ quan nhà nước tại {location_str}.")
            lines.append(f"- **Mối quan hệ nhân quả:** Hành vi của {v_title} trực tiếp gây ra nguy hiểm/hậu quả cho xã hội.")
        else:  # ADMIN_REGULATORY
            lines.append(f"- **Hành vi trái pháp luật:** {v_title} thực hiện hành vi {conduct_desc}, thể hiện dưới dạng thức **{modality_label}** trái với quy tắc quản lý hành chính nhà nước.")
            lines.append("- **Hậu quả / Tính nguy hiểm cho xã hội:**")
            lines.append(f"  + Xâm phạm trật tự quản lý hành chính nhà nước, làm phát sinh nguy cơ mất an toàn hoặc xâm hại kỷ cương quản lý công tại {location_str} (vi phạm hành chính có cấu thành hình thức hoàn thành ngay khi chủ thể thực hiện hành vi trái quy định bắt buộc, dù chưa phát sinh thiệt hại vật chất trực tiếp cho cá nhân cụ thể).")
            lines.append(f"- **Mối quan hệ nhân quả:** Xử sự trái quy định của {v_title} trực tiếp tạo ra tình trạng vi phạm trật tự quản lý nhà nước.")

        if incident_time:
            lines.append(f"- **Thời gian:** Ngày {incident_time}.")
        lines.append(f"- **Địa điểm, hoàn cảnh:** Xảy ra tại {location_str} khi phát sinh sự việc.")
        if weapon_str:
            lines.append(f"- **Công cụ, phương tiện (hung khí):** {weapon_str}.")
        lines.append("")

        lines.append("#### 2. Mặt chủ quan:")
        if is_unintentional:
            if is_negligence_overconfident:
                lines.append("- **Lỗi:** **Lỗi vô ý vì quá tự tin** (theo Khoản 1 Điều 11 BLHS 2015).")
                lines.append(f"  + *Về lý trí:* {v_title} thấy trước hành vi của mình có thể gây ra hậu quả nguy hại cho xã hội.")
                lines.append(f"  + *Về ý chí:* {v_title} không mong muốn hậu quả xảy ra và chủ quan cho rằng hậu quả đó sẽ không xảy ra hoặc có thể ngăn ngừa được.")
            else:
                lines.append("- **Lỗi:** **Lỗi vô ý do cẩu thả** (theo Khoản 2 Điều 11 BLHS 2015).")
                lines.append(f"  + *Về lý trí:* {v_title} không thấy trước hành vi của mình có thể gây ra hậu quả nguy hại cho xã hội, mặc dù theo quy tắc nghề nghiệp/xử sự bắt buộc phải thấy trước và có thể thấy trước hậu quả đó.")
                lines.append(f"  + *Về ý chí:* {v_title} hoàn toàn không mong muốn và không có ý thức để mặc cho hậu quả thiệt hại xảy ra.")
            lines.append("- **Động cơ, mục đích:** Do lỗi vô ý (thiếu thận trọng, bất cẩn, chủ quan), chủ thể không có động cơ hay mục đích gây thiệt hại.")
        elif is_indirect_intent:
            lines.append("- **Lỗi:** **Lỗi cố ý gián tiếp** (theo Khoản 2 Điều 10 BLHS 2015).")
            lines.append(f"  + *Về lý trí:* {v_title} nhận thức rõ hành vi của mình là trái pháp luật và nguy hiểm cho xã hội; thấy trước hậu quả thiệt hại có thể xảy ra.")
            lines.append(f"  + *Về ý chí:* {v_title} tuy không trực tiếp mong muốn hậu quả xảy ra nhưng có ý thức bỏ mặc (để mặc) cho hậu quả nguy hại xảy ra.")
            lines.append("- **Động cơ, mục đích:** Theo đuổi lợi ích hoặc mục đích riêng nhưng thờ ơ, chấp nhận rủi ro xâm hại quyền lợi hợp pháp của người khác.")
        elif category == "TRAFFIC":
            lines.append("- **Lỗi:** **Lỗi cố ý đối với hành vi vi phạm hành chính; vô ý đối với hậu quả thiệt hại**.")
            lines.append(f"  + *Về lý trí:* {v_title} nhận thức được hành vi vi phạm quy tắc an toàn giao thông là trái pháp luật; thấy trước hoặc buộc phải thấy trước khả năng gây mất an toàn.")
            lines.append(f"  + *Về ý chí:* {v_title} chủ động thực hiện hành vi vi phạm quy tắc giao thông nhưng không mong muốn hậu quả tai nạn xảy ra.")
            lines.append("- **Động cơ, mục đích:** Xuất phát từ sự vội vã, chủ quan, xem thường quy tắc giao thông đường bộ.")
        elif category == "HOMICIDE":
            is_jealous = "ghen" in q_lower or ("vợ của" in q_lower and any(k in q_lower for k in ["quan hệ", "chửi mắng", "ngoại tình"]))
            lines.append("- **Lỗi:** **Lỗi cố ý trực tiếp** (theo Khoản 1 Điều 10 BLHS 2015).")
            lines.append(f"  + *Về lý trí:* {v_title} nhận thức rõ hành vi dùng hung khí nguy hiểm tấn công vào vùng trọng yếu của nạn nhân có khả năng tước đoạt tính mạng và thấy trước hậu quả chết người tất yếu/có thể xảy ra.")
            lines.append(f"  + *Về ý chí:* {v_title} mong muốn hậu quả tử vong xảy ra đối với nạn nhân (hoặc che giấu vết thương để mặc hậu quả chết người xảy ra).")
            if is_jealous:
                lines.append("- **Động cơ:** Ghen tuông, thù tức, mâu thuẫn tình cảm gia đình.")
            else:
                lines.append("- **Động cơ:** Mâu thuẫn cá nhân, thù tức.")
            lines.append("- **Mục đích:** Tước đoạt tính mạng của nạn nhân để trả thù.")
        elif category == "BODILY_HARM":
            lines.append("- **Lỗi:** **Lỗi cố ý trực tiếp** (theo Điều 10 BLHS 2015).")
            if is_omission:
                lines.append(f"  + *Về lý trí:* {v_title} nhận thức rõ nghĩa vụ bảo đảm an toàn bắt buộc và thấy trước việc không lắp đặt, không thực hiện biện pháp che chắn an toàn có thể dẫn đến hậu quả nạn nhân bị thương tích, tổn hại sức khỏe.")
                lines.append(f"  + *Về ý chí:* {v_title} chủ động cố tình không thực hiện nghĩa vụ bắt buộc dù có đầy đủ điều kiện thực hiện.")
                lines.append("- **Động cơ, mục đích:** Nhằm tiết giảm chi phí, vụ lợi hoặc coi thường quy chuẩn an toàn pháp lý.")
            else:
                lines.append(f"  + *Về lý trí:* {v_title} nhận thức rõ hành vi dùng vũ lực tấn công người khác là trái pháp luật và nguy hiểm cho xã hội; thấy trước hậu quả nạn nhân sẽ bị thương tích, tổn hại sức khỏe.")
                lines.append(f"  + *Về ý chí:* {v_title} hoàn toàn mong muốn hậu quả thương tích xảy ra đối với nạn nhân nhằm giải tỏa cơn tức giận hoặc đạt mục đích cá nhân.")
                lines.append("- **Động cơ:** Xuất phát từ mâu thuẫn, bức xúc, xích mích cá nhân.")
                lines.append("- **Mục đích:** Gây tổn hại thân thể, sức khỏe của nạn nhân để dằn mặt hoặc trả thù.")
        elif category == "PROPERTY_THEFT":
            lines.append("- **Lỗi:** **Lỗi cố ý trực tiếp** (theo Điều 10 BLHS 2015).")
            lines.append(f"  + *Về lý trí:* {v_title} nhận thức rõ hành vi lén lút chiếm đoạt tài sản của người khác là hành vi trái pháp luật; thấy trước hậu quả tài sản sẽ bị dịch chuyển khỏi quyền quản lý của chủ sở hữu.")
            lines.append(f"  + *Về ý chí:* {v_title} hoàn toàn mong muốn chiếm đoạt được tài sản để sử dụng, tiêu xài hoặc làm lợi bất chính cho bản thân.")
            lines.append("- **Động cơ:** Vụ lợi cá nhân, tham lam tài sản của người khác.")
            lines.append("- **Mục đích:** Chiếm đoạt và biến tài sản của nạn nhân thành tài sản của mình.")
        elif category == "HONOR_DIGNITY":
            lines.append("- **Lỗi:** **Lỗi cố ý trực tiếp** (theo Điều 10 BLHS 2015).")
            lines.append(f"  + *Về lý trí:* {v_title} nhận thức rõ hành vi bịa đặt, lăng mạ, bôi nhọ người khác là trái đạo đức và trái pháp luật; thấy trước hậu quả danh dự, nhân phẩm của nạn nhân sẽ bị tổn hại.")
            lines.append(f"  + *Về ý chí:* {v_title} mong muốn hạ thấp uy tín, danh dự của đối phương.")
            lines.append("- **Động cơ:** Thù tức, ghét bỏ, đố kỵ cá nhân.")
            lines.append("- **Mục đích:** Làm nhục, xúc phạm danh dự, uy tín của nạn nhân trước người khác.")
        elif category == "PROPERTY_DAMAGE":
            lines.append("- **Lỗi:** **Lỗi cố ý trực tiếp** (theo Điều 10 BLHS 2015).")
            lines.append(f"  + *Về lý trí:* {v_title} nhận thức rõ hành vi đập phá đồ đạc của người khác là hành vi trái pháp luật; thấy trước hậu quả đồ đạc của nạn nhân sẽ bị hư hỏng, vỡ vụn hoặc mất giá trị.")
            lines.append(f"  + *Về ý chí:* {v_title} hoàn toàn mong muốn hậu quả đồ đạc bị hư hỏng xảy ra nhằm giải tỏa cơn tức giận cá nhân.")
            lines.append("- **Động cơ:** Xuất phát từ sự nóng giận, muốn trả thù và dằn mặt đối phương vì mâu thuẫn phát sinh.")
            lines.append("- **Mục đích:** Phá hoại tài sản của nạn nhân để thỏa mãn cơn giận cá nhân.")
        else:
            lines.append("- **Lỗi:** **Lỗi cố ý trực tiếp** (chủ thể nhận thức rõ quy định bắt buộc của pháp luật nhưng vẫn cố tình không chấp hành hoặc làm trái).")
            lines.append(f"  + *Về lý trí:* {v_title} nhận thức rõ nghĩa vụ pháp lý, quy chuẩn bắt buộc của pháp luật đối với hoạt động/trách nhiệm của mình và thấy trước tính trái pháp luật cũng như hệ quả nguy hại cho xã hội của hành vi.")
            lines.append(f"  + *Về ý chí:* {v_title} chủ động lựa chọn xử sự trái quy định pháp luật (cố tình vi phạm / không thực hiện nghĩa vụ bắt buộc dù có đầy đủ điều kiện thực hiện).")
            lines.append("- **Động cơ, mục đích:** Nhằm tiết giảm chi phí, vụ lợi cá nhân, tìm kiếm sự thuận tiện cục bộ hoặc coi thường kỷ cương pháp luật.")
        lines.append("")

        lines.append("#### 3. Chủ thể vi phạm:")
        if offending_subjects and (offending_subjects[0].get("age_label") or offending_subjects[0].get("birth_year")):
            s0 = offending_subjects[0]
            bits = []
            if s0.get("age_label"):
                bits.append(s0["age_label"])
            if s0.get("birth_year"):
                bits.append(f"sinh năm {s0['birth_year']}")
            lines.append(f"- {v_title} ({', '.join(bits)}) là người đã thành niên, đủ tuổi chịu trách nhiệm hình sự theo Điều 12 Bộ luật Hình sự 2015.")
        else:
            lines.append(f"- {v_title} là người đã thành niên (đủ tuổi chịu trách nhiệm theo luật định).")
        lines.append(f"- {v_title} có đầy đủ năng lực trách nhiệm pháp lý: có khả năng nhận thức và làm chủ được hành vi, không mắc bệnh tâm thần làm mất năng lực nhận thức.")
        lines.append("")

        lines.append("#### 4. Mặt khách thể:")
        lines.append(f"- Hành vi của {v_title} đã trực tiếp xâm phạm đến:")
        if category == "HOMICIDE":
            lines.append("  + **Quyền sống, quyền được pháp luật bảo hộ về tính mạng của công dân** được Điều 19 Hiến pháp 2013 và Bộ luật Hình sự 2015 bảo vệ tuyệt đối.")
            lines.append("  + **Trật tự, an toàn xã hội** tại địa phương.")
        elif category == "BODILY_HARM":
            lines.append("  + **Quyền bất khả xâm phạm về thân thể, được pháp luật bảo hộ về tính mạng, sức khỏe của công dân** theo Điều 20 Hiến pháp 2013 và quy định của Bộ luật Dân sự 2015.")
            lines.append("  + **Trật tự, an toàn xã hội và nếp sống văn minh cộng đồng** tại địa phương.")
        elif category == "PROPERTY_THEFT":
            lines.append("  + **Quyền sở hữu tài sản hợp pháp của công dân** được Điều 32 Hiến pháp 2013 và Điều 158 Bộ luật Dân sự 2015 ghi nhận, bảo hộ.")
            lines.append("  + **Trật tự, an toàn xã hội và nếp sống văn minh cộng đồng** tại địa phương.")
        elif category == "TRAFFIC":
            lines.append("  + **Trật tự an toàn giao thông đường bộ và sự an toàn tính mạng, sức khỏe, tài sản của người tham gia giao thông** được pháp luật bảo vệ.")
            lines.append("  + **Trật tự công cộng** tại địa phương.")
        elif category == "HONOR_DIGNITY":
            lines.append("  + **Quyền được bảo hộ về danh dự, nhân phẩm, uy tín của công dân** được Điều 20 Hiến pháp 2013 và Điều 34 Bộ luật Dân sự 2015 ghi nhận, bảo hộ.")
            lines.append("  + **Trật tự công cộng và nếp sống văn minh cộng đồng** tại địa phương.")
        elif category == "PROPERTY_DAMAGE":
            lines.append("  + **Quyền sở hữu tài sản hợp pháp của công dân** được Điều 32 Hiến pháp 2013 và Điều 158 Bộ luật Dân sự 2015 ghi nhận, bảo hộ.")
            lines.append("  + **Trật tự, an toàn xã hội và nếp sống văn minh cộng đồng** tại địa phương.")
        elif category == "FAMILY_SUPPORT_OMISSION":
            lines.append("  + **Chế độ hôn nhân và gia đình, quyền được chăm sóc, nuôi dưỡng, cấp dưỡng hợp pháp của con và thành viên gia đình** được Điều 5, Điều 69 và Điều 81 Luật Hôn nhân và Gia đình năm 2014 bảo vệ.")
        elif category == "LABOR_DISCIPLINARY":
            lines.append("  + **Trật tự quản lý lao động, nội quy kỷ luật lao động và quyền, lợi ích hợp pháp của các bên trong quan hệ lao động** theo Bộ luật Lao động năm 2019.")
        elif category == "CIVIL_OBLIGATION":
            lines.append("  + **Trật tự giao lưu dân sự và quyền tài sản hợp pháp** được Điều 32 Hiến pháp 2013, Điều 158 và Điều 468 Bộ luật Dân sự 2015 bảo hộ.")
        elif category == "CRIMINAL_PUBLIC_ORDER":
            lines.append("  + **Tính mạng công dân, trật tự an toàn công cộng hoặc hoạt động đúng đắn của cơ quan nhà nước** được Điều 19 Hiến pháp 2013 và Bộ luật Hình sự năm 2015 bảo vệ.")
        else:  # ADMIN_REGULATORY
            lines.append(f"  + **{admin_object_desc}** được Luật Xử lý vi phạm hành chính năm 2012 bảo vệ.")

        lines.append("\n---\n")

        # PHẦN 3: XÁC ĐỊNH LOẠI VI PHẠM PHÁP LUẬT VÀ ĐIỀU LUẬT ÁP DỤNG
        lines.append("### PHẦN 3: XÁC ĐỊNH LOẠI VI PHẠM PHÁP LUẬT VÀ ĐIỀU LUẬT ÁP DỤNG\n")

        if category == "HOMICIDE":
            lines.append(f"Hành vi của {v_title} cấu thành **Vi phạm pháp luật hình sự (Tội phạm)** và làm phát sinh trách nhiệm bồi thường thiệt hại dân sự:\n")
            lines.append("1. **Vi phạm pháp luật hình sự (Tội phạm):**")
            lines.append("   - **Tội danh & Căn cứ áp dụng:** **Tội giết người** theo **Điều 123 Bộ luật Hình sự năm 2015** (sửa đổi, bổ sung năm 2017).\n")
            lines.append("2. **Trách nhiệm dân sự kèm theo:**")
            lines.append(f"   - {v_title} phải chịu **Trách nhiệm bồi thường thiệt hại ngoài hợp đồng do tính mạng bị xâm phạm**:")
            lines.append("   - **Căn cứ áp dụng:** Điều 584 Bộ luật Dân sự năm 2015.")
        elif category == "BODILY_HARM":
            if is_unintentional:
                lines.append(f"Tùy thuộc vào kết luận giám định tỷ lệ tổn thương cơ thể của nạn nhân và tính chất quy tắc nghề nghiệp bị vi phạm, {v_title} sẽ phải chịu các loại trách nhiệm pháp lý sau:\n")
                lines.append("1. **Trường hợp 1 — Tỷ lệ tổn thương cơ thể dưới 31%:**")
                lines.append("   - **Loại vi phạm:** **Vi phạm pháp luật hành chính / kỷ luật chuyên môn.**")
                lines.append("   - **Căn cứ áp dụng:** Luật Xử lý vi phạm hành chính năm 2012 (Điều 5, Điều 21) và quy định xử lý kỷ luật nghề nghiệp tương ứng.\n")
                lines.append("2. **Trường hợp 2 — Tỷ lệ tổn thương cơ thể từ 31% trở lên (do lỗi vô ý):**")
                lines.append("   - **Loại vi phạm:** **Vi phạm pháp luật hình sự (Tội phạm).**")
                lines.append("   - **Căn cứ áp dụng:** Điều 138 Bộ luật Hình sự năm 2015 (Tội vô ý gây thương tích hoặc gây tổn hại cho sức khỏe của người khác), hoặc Điều 128, Điều 129 Bộ luật Hình sự năm 2015 nếu dẫn đến hậu quả chết người.\n")
                lines.append("3. **Trách nhiệm dân sự kèm theo:**")
                lines.append(f"   - {v_title} (hoặc pháp nhân quản lý theo Điều 87 Bộ luật Dân sự 2015) phải chịu **Trách nhiệm bồi thường thiệt hại ngoài hợp đồng do xâm phạm sức khỏe**:")
                lines.append("   - **Căn cứ áp dụng:** Điều 584 và Điều 590 Bộ luật Dân sự năm 2015.")
            else:
                lines.append(f"Tùy thuộc vào kết luận giám định tỷ lệ tổn thương cơ thể của nạn nhân, {v_title} sẽ phải chịu các loại trách nhiệm pháp lý sau:\n")
                lines.append("1. **Trường hợp 1 — Tỷ lệ tổn thương cơ thể dưới 11%** (và không thuộc các tình tiết định khung tăng nặng như dùng hung khí nguy hiểm, có tính chất côn đồ... tại Khoản 1 Điều 134 BLHS):")
                lines.append("   - **Loại vi phạm:** **Vi phạm pháp luật hành chính.**")
                lines.append("   - **Căn cứ áp dụng:** Điểm a Khoản 5 Điều 7 Nghị định 144/2021/NĐ-CP (Cố ý gây thương tích hoặc gây tổn hại cho sức khỏe của người khác nhưng chưa đến mức truy cứu trách nhiệm hình sự). Bị phạt tiền từ 5.000.000 đồng đến 8.000.000 đồng.\n")
                lines.append("2. **Trường hợp 2 — Tỷ lệ tổn thương cơ thể từ 11% trở lên** (hoặc dưới 11% nhưng dùng hung khí nguy hiểm, có tính chất côn đồ...):")
                lines.append("   - **Loại vi phạm:** **Vi phạm pháp luật hình sự (Tội phạm).**")
                lines.append("   - **Căn cứ áp dụng:** Điều 134 Bộ luật Hình sự năm 2015 (Tội cố ý gây thương tích hoặc gây tổn hại cho sức khỏe của người khác). Khung hình phạt cơ bản: Cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm.\n")
                lines.append("3. **Trách nhiệm dân sự kèm theo:**")
                lines.append(f"   - Dù chịu trách nhiệm hành chính hay hình sự, {v_title} bắt buộc phải chịu **Trách nhiệm bồi thường thiệt hại ngoài hợp đồng do xâm phạm sức khỏe**:")
                lines.append("   - **Căn cứ áp dụng:** Điều 584 và Điều 590 Bộ luật Dân sự năm 2015 (Bồi thường chi phí cứu chữa, điều trị, phục hồi sức khỏe, thu nhập thực tế bị mất và bù đắp tổn thất về tinh thần).")
        elif category == "PROPERTY_THEFT":
            lines.append(f"Tùy thuộc vào kết luận định giá tài sản đối với số tài sản bị chiếm đoạt, {v_title} sẽ phải chịu các loại trách nhiệm pháp lý sau:\n")
            lines.append("1. **Trường hợp 1 — Tài sản chiếm đoạt có giá trị dưới 2.000.000 đồng** (và không thuộc các trường hợp đặc biệt tại Khoản 1 Điều 173 BLHS):")
            lines.append("   - **Loại vi phạm:** **Vi phạm pháp luật hành chính.**")
            lines.append("   - **Căn cứ áp dụng:** Điểm a Khoản 1 Điều 15 Nghị định 144/2021/NĐ-CP (Hành vi trộm cắp tài sản nhưng chưa đến mức truy cứu trách nhiệm hình sự). Bị phạt tiền từ 2.000.000 đồng đến 3.000.000 đồng.\n")
            lines.append("2. **Trường hợp 2 — Tài sản chiếm đoạt có giá trị từ 2.000.000 đồng trở lên** (hoặc dưới 2.000.000 đồng nhưng đã bị xử phạt VPHC về hành vi chiếm đoạt hoặc đã bị kết án về tội này chưa xóa án tích):")
            lines.append("   - **Loại vi phạm:** **Vi phạm pháp luật hình sự (Tội phạm).**")
            lines.append("   - **Căn cứ áp dụng:** Điều 173 Bộ luật Hình sự năm 2015 (Tội trộm cắp tài sản). Khung hình phạt cơ bản: Cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm.\n")
            lines.append("3. **Trách nhiệm dân sự kèm theo:**")
            lines.append(f"   - Dù chịu trách nhiệm hành chính hay hình sự, {v_title} bắt buộc phải chịu **Trách nhiệm bồi thường thiệt hại ngoài hợp đồng**:")
            lines.append("   - **Căn cứ áp dụng:** Điều 584 và Điều 589 Bộ luật Dân sự năm 2015 (Buộc trả lại tài sản đã chiếm đoạt hoặc bồi thường toàn bộ giá trị tài sản nếu tài sản bị mất, tiêu hủy).")
        elif category == "TRAFFIC":
            lines.append(f"Tùy thuộc vào tính chất và hậu quả thiệt hại của hành vi vi phạm giao thông, {v_title} sẽ phải chịu các loại trách nhiệm pháp lý sau:\n")
            lines.append("1. **Trường hợp 1 — Hành vi vi phạm hành chính chưa gây ra thiệt hại nghiêm trọng (như vượt đèn đỏ, không đội mũ bảo hiểm chưa gây va chạm):**")
            lines.append("   - **Loại vi phạm:** **Vi phạm pháp luật hành chính.**")
            lines.append("   - **Căn cứ áp dụng:** Điều 2, Điều 5, Điều 21 và Điều 23 Luật Xử lý vi phạm hành chính năm 2012 (về hình thức phạt tiền hành chính trong lĩnh vực giao thông đường bộ).\n")
            lines.append("2. **Trường hợp 2 — Gây hậu quả nghiêm trọng về tính mạng, sức khỏe do lỗi vô ý vi phạm quy tắc an toàn:**")
            lines.append("   - **Loại vi phạm:** **Vi phạm pháp luật hình sự (Tội phạm).**")
            lines.append("   - **Căn cứ áp dụng:** Điều 11, Điều 128 và Điều 138 Bộ luật Hình sự năm 2015 (về vô ý phạm tội xâm phạm tính mạng, sức khỏe).\n")
            lines.append("3. **Trách nhiệm dân sự kèm theo:**")
            lines.append(f"   - Nếu gây thiệt hại về tính mạng, sức khỏe, tài sản của người khác, {v_title} bắt buộc phải bồi thường thiệt hại ngoài hợp đồng:")
            lines.append("   - **Căn cứ áp dụng:** Điều 584, Điều 589 và Điều 590 Bộ luật Dân sự năm 2015.")
        elif category == "HONOR_DIGNITY":
            lines.append(f"Tùy thuộc vào tính chất và mức độ nguy hiểm của hành vi xúc phạm, bịa đặt, {v_title} sẽ phải chịu các loại trách nhiệm pháp lý sau:\n")
            lines.append("1. **Trường hợp 1 — Hành vi xúc phạm danh dự, nhân phẩm chưa đến mức truy cứu trách nhiệm hình sự:**")
            lines.append("   - **Loại vi phạm:** **Vi phạm pháp luật hành chính.**")
            lines.append("   - **Căn cứ áp dụng:** Điểm a Khoản 3 Điều 7 Nghị định 144/2021/NĐ-CP (Hành vi khiêu khích, trêu ghẹo, xúc phạm, lăng mạ, bôi nhọ danh dự, nhân phẩm của người khác). Bị phạt tiền từ 2.000.000 đồng đến 3.000.000 đồng.\n")
            lines.append("2. **Trường hợp 2 — Hành vi xúc phạm nghiêm trọng nhân phẩm, danh dự hoặc bịa đặt vu khống người khác:**")
            lines.append("   - **Loại vi phạm:** **Vi phạm pháp luật hình sự (Tội phạm).**")
            lines.append("   - **Căn cứ áp dụng:** Điều 155 Bộ luật Hình sự năm 2015 (Tội làm nhục người khác) hoặc Điều 156 Bộ luật Hình sự năm 2015 (Tội vu khống).\n")
            lines.append("3. **Trách nhiệm dân sự kèm theo:**")
            lines.append(f"   - {v_title} bắt buộc phải chịu **Trách nhiệm bảo vệ quyền nhân thân và bồi thường thiệt hại do danh dự, nhân phẩm, uy tín bị xâm phạm**:")
            lines.append("   - **Căn cứ áp dụng:** Điều 34, Điều 584 và Điều 592 Bộ luật Dân sự năm 2015 (Buộc chấm dứt hành vi vi phạm, xin lỗi, cải chính công khai và bồi thường tổn thất tinh thần).")
        elif category == "PROPERTY_DAMAGE":
            lines.append(f"Tùy thuộc vào kết luận định giá tài sản đối với số tài sản bị hư hỏng, {v_title} sẽ phải chịu các loại trách nhiệm pháp lý sau:\n")
            lines.append("1. **Trường hợp 1 — Thiệt hại tài sản dưới 2.000.000 đồng** (và không thuộc các trường hợp đặc biệt tại Khoản 1 Điều 178 BLHS):")
            lines.append("   - **Loại vi phạm:** **Vi phạm pháp luật hành chính.**")
            lines.append("   - **Căn cứ áp dụng:** Điểm a Khoản 2 Điều 15 Nghị định 144/2021/NĐ-CP (Hành vi hủy hoại hoặc cố ý làm hư hỏng tài sản của cá nhân, tổ chức). Bị phạt tiền từ 3.000.000 đồng đến 5.000.000 đồng.\n")
            lines.append("2. **Trường hợp 2 — Thiệt hại tài sản trị giá từ 2.000.000 đồng trở lên** (hoặc dưới 2.000.000 đồng nhưng đã bị xử phạt VPHC về hành vi này hoặc gây ảnh hưởng xấu đến an ninh trật tự):")
            lines.append("   - **Loại vi phạm:** **Vi phạm pháp luật hình sự (Tội phạm).**")
            lines.append("   - **Căn cứ áp dụng:** Điều 178 Bộ luật Hình sự năm 2015 (Tội hủy hoại hoặc cố ý làm hư hỏng tài sản). Khung hình phạt cơ bản: Phạt tiền từ 10.000.000 đồng đến 50.000.000 đồng, phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm.\n")
            lines.append("3. **Trách nhiệm dân sự kèm theo:**")
            lines.append(f"   - Dù chịu trách nhiệm hành chính hay hình sự, {v_title} bắt buộc phải chịu **Trách nhiệm bồi thường thiệt hại ngoài hợp đồng** cho nạn nhân:")
            lines.append("   - **Căn cứ áp dụng:** Điều 584 và Điều 589 Bộ luật Dân sự năm 2015 (Bồi thường toàn bộ giá trị tài sản bị hủy hoại, hư hại và chi phí sửa chữa, khôi phục).")
        elif category == "FAMILY_SUPPORT_OMISSION":
            lines.append(f"- **Loại vi phạm:** **Vi phạm pháp luật hành chính và pháp luật hôn nhân - gia đình** (phát sinh trách nhiệm hành chính đối với {v_title} và buộc thực hiện nghĩa vụ cấp dưỡng dân sự; trường hợp cố tình trốn tránh gây hậu quả nghiêm trọng hoặc đã bị xử phạt hành chính mà còn vi phạm có thể bị xem xét trách nhiệm hình sự).")
            lines.append("- **Căn cứ pháp lý áp dụng:** Điều 5, Điều 69, Điều 70 và Điều 81 Luật Hôn nhân và Gia đình năm 2014; kết hợp Điều 2, Điều 5, Điều 21 và Điều 23 Luật Xử lý vi phạm hành chính năm 2012.")
        elif category == "LABOR_DISCIPLINARY":
            lines.append(f"- **Loại vi phạm:** {labor_liability_desc}.")
            lines.append(f"- **Căn cứ áp dụng:** {labor_statutes_desc} (và trách nhiệm bồi thường vật chất nội bộ hoặc dân sự nếu gây thiệt hại thực tế).")
        elif category == "CIVIL_OBLIGATION":
            lines.append(f"- **Loại vi phạm:** **Vi phạm pháp luật dân sự** (phát sinh trách nhiệm dân sự tương ứng đối với {v_title}).")
            lines.append("- **Căn cứ áp dụng:** Điều 3, Điều 117, Điều 123, Điều 468 hoặc Điều 584, Điều 589 Bộ luật Dân sự năm 2015 tùy quan hệ hợp đồng hay bồi thường thiệt hại ngoài hợp đồng.")
        elif category == "CRIMINAL_PUBLIC_ORDER":
            lines.append(f"- **Loại vi phạm:** **Vi phạm pháp luật hình sự (Tội phạm).**")
            if is_rescue_omission:
                lines.append("- **Căn cứ áp dụng:** Điều 132 Bộ luật Hình sự năm 2015 (Tội không cứu giúp người đang ở trong tình trạng nguy hiểm đến tính mạng).")
            else:
                lines.append("- **Căn cứ áp dụng:** Bộ luật Hình sự năm 2015 (Điều 132 đối với hành vi không cứu giúp; Điều 249, Điều 251 đối với hành vi ma túy; hoặc Điều 330 đối với hành vi chống người thi hành công vụ).")
        else:  # ADMIN_REGULATORY
            lines.append(f"- **Loại vi phạm:** **Vi phạm pháp luật hành chính** (phát sinh **Trách nhiệm hành chính** đối với {v_title}).")
            lines.append(f"- **Căn cứ pháp lý áp dụng:** Điều 2, Điều 5, Điều 21 và Điều 23 Luật Xử lý vi phạm hành chính năm 2012 (áp dụng hình thức xử phạt cảnh cáo hoặc phạt tiền hành chính và buộc thực hiện biện pháp khắc phục hậu quả như {admin_remedy_desc}).")
            lines.append("- **Lưu ý về trách nhiệm dân sự:** Do hành vi mới xâm phạm quy tắc quản lý hành chính nhà nước và chưa gây ra thiệt hại thực tế về tài sản, sức khỏe cho chủ thể khác nên **không phát sinh trách nhiệm bồi thường thiệt hại dân sự ngoài hợp đồng**.")

        if has_mixed_action_and_omission and has_rescue_omission_kw:
            om_names = ", ".join(s["full_name"] for s in pure_omission_co_offenders)
            lines.append(
                f"\n- **Đối với hành vi không cứu giúp độc lập của {om_names}:** Cấu thành **Vi phạm pháp luật hình sự** "
                "theo Điều 132 Bộ luật Hình sự năm 2015 (Tội không cứu giúp người đang ở trong tình trạng nguy hiểm đến tính mạng)."
            )

        return "\n".join(lines)


statutory_solver = StatutorySolver()
