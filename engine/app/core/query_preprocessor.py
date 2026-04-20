"""
VietLawAssist Unified — Legal Query Preprocessor & Vietnamese OCR Repair (query_preprocessor.py)
=================================================================================================
Ported & Hardened from phapluatdaicuongchat (PBL6 Unified Standard):
1. Shifted 'đ' OCR Repair: Sửa lỗi scan/OCR đề thi bị trượt dấu cách ('quânđ ội' -> 'quân đội',
   'quyếtđ ịnh' -> 'quyết định', 'laođ ộng' -> 'lao động', 'quanđ ến' -> 'quan đến'...).
2. 30+ Legal Abbreviation Expansions: Chuẩn hóa toàn bộ các từ viết tắt chuyên ngành Pháp luật Đại cương
   (qppl, qhpl, vppl, tnpl, vbqppl, nlplds, nlhvds, btth, tnhs, pvcđ, ttct, bmnn...).
3. Score Noise Cleaning: Khử các ghi chú điểm số rác '(1,0 điểm)', '(2.0 điểm)', '(0,5 điểm)'.
4. Quantifier & Polarity Extraction: Bóc tách lượng từ phổ quát (mọi, tất cả), hạn định (chỉ, duy nhất),
   phủ định (không, chưa), và khả năng (có thể, đôi khi).
5. Multi-Question Splitting (split_multi_questions): Tách bài tập đa ý, nhận diện đánh số 'Câu 1', '1.',
   đồng thời bảo toàn nguyên vẹn bài tập tình huống đơn có cốt truyện nhân vật.
6. Conversational Contextualization: Nhớ ngữ cảnh hội thoại đa lượt, phát hiện hồi chỉ (anaphora).
7. Multi-Query Variants: Sinh biến thể truy vấn tăng độ phủ Recall cho BM25 + Dense RAG.
"""

import re
from typing import Optional
from pydantic import BaseModel, Field

# Bảng chữ cái tiếng Việt đầy đủ (chữ thường và chữ hoa)
VN_LOWER = "a-zàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ"
VN_UPPER = "A-ZÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴĐ"
VN_VOWELS = "aàáảãạăằắẳẵặâầấẩẫậeèéẻẽẹêềếểễệiìíỉĩịoòóỏõọôồốổỗộơờớởỡợuùúủũụưừứửữựyỳýỷỹỵ"
VN_VOWELS_ALL = VN_VOWELS + VN_VOWELS.upper()

# Danh mục 45+ từ viết tắt chuyên ngành Pháp luật Đại cương (chuẩn ĐHBK Đà Nẵng / ĐH Thương Mại)
LEGAL_ABBREVIATIONS: list[tuple[str, str]] = [
    ("qppl", "quy phạm pháp luật"),
    ("qhpl", "quan hệ pháp luật"),
    ("qhxh", "quan hệ xã hội"),
    ("vppl", "vi phạm pháp luật"),
    ("tnpl", "trách nhiệm pháp lý"),
    ("vbqppl", "văn bản quy phạm pháp luật"),
    ("adpl", "áp dụng pháp luật"),
    ("thpl", "thực hiện pháp luật"),
    ("skpl", "sự kiện pháp lý"),
    ("nlplds", "năng lực pháp luật dân sự"),
    ("nlhvds", "năng lực hành vi dân sự"),
    ("nlpl", "năng lực pháp luật"),
    ("nlhv", "năng lực hành vi"),
    ("gdds", "giao dịch dân sự"),
    ("btth", "bồi thường thiệt hại"),
    ("vphc", "vi phạm hành chính"),
    ("tnhs", "trách nhiệm hình sự"),
    ("tnds", "trách nhiệm dân sự"),
    ("tnhc", "trách nhiệm hành chính"),
    ("tnkl", "trách nhiệm kỷ luật"),
    ("pvcđ", "phòng vệ chính đáng"),
    ("pvcd", "phòng vệ chính đáng"),
    ("ttct", "tình thế cấp thiết"),
    ("htpl", "hệ thống pháp luật"),
    ("bmnn", "bộ máy nhà nước"),
    ("qlnn", "quản lý nhà nước"),
    ("pctnh", "phòng chống tham nhũng"),
    ("xhcn", "xã hội chủ nghĩa"),
    ("plđc", "pháp luật đại cương"),
    ("pldc", "pháp luật đại cương"),
    ("blds", "bộ luật dân sự"),
    ("blhs", "bộ luật hình sự"),
    ("blld", "bộ luật lao động"),
    ("hđlđ", "hợp đồng lao động"),
    ("hdld", "hợp đồng lao động"),
    ("hđds", "hợp đồng dân sự"),
    ("hdds", "hợp đồng dân sự"),
    ("ubnd", "ủy ban nhân dân"),
    ("hđnd", "hội đồng nhân dân"),
    ("hdnd", "hội đồng nhân dân"),
    ("tand", "tòa án nhân dân"),
    ("vksnd", "viện kiểm sát nhân dân"),
    ("ctn", "chủ tịch nước"),
    ("qh", "quốc hội"),
    ("cp", "chính phủ"),
]


class QuantifierPolarityFlags(BaseModel):
    """Bóc tách các lượng từ và thuộc tính logic của câu hỏi."""
    has_universal_quantifier: bool = Field(False, description="Mọi, tất cả, luôn, luôn luôn, đều, bất kỳ, bất cứ")
    has_restrictive_quantifier: bool = Field(False, description="Chỉ, duy nhất, bắt buộc phải, hoàn toàn không")
    has_negation: bool = Field(False, description="Không, chưa, chẳng, không phải, không bao giờ, không cần")
    has_possibility: bool = Field(False, description="Có thể, đôi khi, thông thường, nhìn chung")
    matched_quantifiers: list[str] = Field(default_factory=list, description="Danh sách các lượng từ được tìm thấy")


# Ranh giới từ hỗ trợ tiếng Việt có dấu
WB_LEFT = r'(?:^|[\s.,;:?!"\'“”()\[\]\-–—_/\\«»])'
WB_RIGHT = r'(?=$|[\s.,;:?!"\'“”()\[\]\-–—_/\\«»])'

ABBREV_REGEX_LIST = [
    (re.compile(rf"({WB_LEFT}){re.escape(abbr)}({WB_RIGHT})", re.IGNORECASE), expansion)
    for abbr, expansion in LEGAL_ABBREVIATIONS
]


class LegalQueryPreprocessor:
    """Bộ tiền xử lý truy vấn pháp lý và sửa lỗi văn bản OCR chuyên biệt."""

    # Regex sửa chữ 'đ' bị dính vào từ trước và cách rời phần vần phía sau
    # Khái quát hóa toàn bộ các vần tiếng Việt bắt đầu bằng nguyên âm theo quy luật ngữ âm
    # (vì trong tiếng Việt, không bao giờ có từ nào kết thúc bằng phụ âm 'đ'/'Đ')
    # Ví dụ: "quânđ ội" -> "quân đội", "thờiđ iểm" -> "thời điểm", "mụcđ ích" -> "mục đích", "thayđ ổi" -> "thay đổi"...
    SHIFTED_D_PATTERN = re.compile(
        rf"([{VN_LOWER}{VN_UPPER}])([đĐ])\s+([{VN_VOWELS_ALL}][{VN_LOWER}{VN_UPPER}]*)\b"
    )

    # Regex sửa chữ 'đ' đứng cô lập giữa 2 khoảng trắng trước một vần nguyên âm
    # Ví dụ: "quyết đ ịnh" -> "quyết định", "hợp đ ồng" -> "hợp đồng"
    ISOLATED_D_PATTERN = re.compile(
        rf"(?<![a-zA-Z0-9À-ỹ])([đĐ])\s+([{VN_VOWELS_ALL}][{VN_LOWER}{VN_UPPER}]*)\b"
    )

    # Regex làm sạch điểm số trong câu đơn: "(1,0 điểm)", "(2.0 điểm)", "(0,5 điểm)", "( 3 điểm )"
    SCORE_NOISE_PATTERN = re.compile(r"\(\s*\d+(?:[.,]\d+)?\s*điểm\s*\)", re.IGNORECASE)

    @classmethod
    def rewrite_legal_query(cls, query: str) -> str:
        """
        Chuẩn hóa truy vấn:
        1. Sửa lỗi OCR dính chữ 'đ' và tách chữ 'đ' cô lập.
        2. Mở rộng 45+ từ viết tắt chuyên ngành.
        3. Khử nhiễu điểm số đề thi.
        4. Chuẩn hóa khoảng trắng.
        """
        if not query or not isinstance(query, str):
            return ""

        res = query

        # 1. Sửa lỗi OCR dính chữ 'đ' (dính từ trước hoặc đứng cô lập)
        res = cls.SHIFTED_D_PATTERN.sub(r"\1 \2\3", res)
        res = cls.ISOLATED_D_PATTERN.sub(r"\1\2", res)

        # 2. Mở rộng từ viết tắt chuyên ngành
        for rx, expansion in ABBREV_REGEX_LIST:
            res = rx.sub(rf"\1{expansion}\2", res)

        # 3. Khử nhiễu điểm số
        res = cls.SCORE_NOISE_PATTERN.sub(" ", res)

        # 4. Chuẩn hóa khoảng trắng thừa
        res = re.sub(r"\s+", " ", res).strip()

        return res

    @classmethod
    def extract_quantifier_and_polarity_flags(cls, query: str) -> QuantifierPolarityFlags:
        """
        Bóc tách chi tiết lượng từ và phân cực logic.
        Đặc biệt quan trọng cho các câu hỏi Nhận định Đúng/Sai để đối sánh ColBERT / Cross-Encoder.
        """
        if not query or not isinstance(query, str):
            return QuantifierPolarityFlags()

        # Chuẩn hóa xâu kiểm tra: thêm khoảng trắng 2 đầu và thay dấu câu bằng khoảng trắng
        clean_q = re.sub(r'[.,;:?!"\'“”()\[\]\-–—_/\\]', " ", query.lower())
        norm_q = re.sub(r"\s+", " ", clean_q).strip()
        q = f" {norm_q} "
        # Miễn trừ cụm cộng hưởng "không chỉ ... (mà còn)", "chẳng những ..." khỏi cờ hạn định "chỉ" và phủ định "không"
        norm_polarity = re.sub(
            r"(?:^|\s)(?:không\s+chỉ|chẳng\s+chỉ|không\s+những|chẳng\s+những)(?=\s|$)",
            " ",
            norm_q,
        )
        norm_polarity = re.sub(r"\s+", " ", norm_polarity).strip()
        q_polarity = f" {norm_polarity} "

        matched: list[str] = []

        universal_terms = [
            " mọi ", " tất cả ", " bất kỳ ", " bất cứ ", " luôn ",
            " luôn luôn ", " đều ", " bao giờ cũng "
        ]
        restrictive_terms = [
            " chỉ ", " duy nhất ", " bắt buộc phải ", " hoàn toàn không "
        ]
        negation_terms = [
            " không ", " chưa ", " chẳng ", " không phải ",
            " không bao giờ ", " không cần ", " không thể "
        ]
        possibility_terms = [
            " có thể ", " đôi khi ", " thông thường ", " nhìn chung "
        ]

        has_universal = False
        for t in universal_terms:
            if t in q:
                has_universal = True
                matched.append(t.strip())

        has_restrictive = False
        for t in restrictive_terms:
            if t in q_polarity:
                has_restrictive = True
                matched.append(t.strip())

        has_negation = False
        for t in negation_terms:
            if t in q_polarity:
                has_negation = True
                matched.append(t.strip())

        has_possibility = False
        for t in possibility_terms:
            if t in q:
                has_possibility = True
                matched.append(t.strip())

        return QuantifierPolarityFlags(
            has_universal_quantifier=has_universal,
            has_restrictive_quantifier=has_restrictive,
            has_negation=has_negation,
            has_possibility=has_possibility,
            matched_quantifiers=list(dict.fromkeys(matched))
        )

    @classmethod
    def is_case_study_narrative(cls, text: str) -> bool:
        """
        Kiểm tra xem một đoạn văn có phải là phần dẫn chuyện của Bài tập tình huống (Case Study) hay không.
        Bài tập tình huống thực tế luôn có nhân vật/chủ thể cụ thể và chuỗi sự kiện pháp lý thực tế
        (giao dịch, tai nạn, vi phạm, thừa kế, chết, di sản...), khác với câu hỏi tự luận lý thuyết thuần túy.
        """
        t = (text or "").strip()
        if not t or len(t) < 30:
            return False

        tl = t.lower()

        # Dấu hiệu câu hỏi lý luận thuần túy (không phải tình huống)
        is_pure_theory = bool(
            re.search(
                r"^(?:hãy\s+)?(?:phân\s*tích|trình\s*bày|so\s*sánh|nêu\s+khái\s+niệm|thế\s*nào\s*là|cho\s*biết\s*các\s*thuộc\s*tính|mối\s*quan\s*hệ\s*giữa|bản\s*chất\s*của|nguồn\s*gốc\s*của)\b",
                tl,
            )
        )

        has_concrete_actors = bool(
            re.search(r"\b(?:ông|bà|anh|chị|cháu|bác|cô|chú|công ty|doanh nghiệp|nhà máy|cửa hàng|tài xế|bệnh nhân)\s+[A-Za-zĐÁÀẢÃẠÂẤẦẨẪẬĂẮẰẲẴẶÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴđáàảãạâấầẩẫậăắằẳẵặéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵ]", t)
            or re.search(r"\b[A-Z]\s+(?:vay|mượn|bán|mua|thuê|chết|qua đời|lập di chúc|gây tai nạn|lái xe|đâm|chém|đánh|trộm|cướp|kết hôn|chung sống)\b", t)
        )

        has_narrative_events = bool(
            re.search(
                r"\b(?:kết hôn|chung sống|ly hôn|di sản|thừa kế|di chúc|để lại tài sản|vay|mượn|trộm|cướp|đâm|chém|đánh|vượt đèn đỏ|tai nạn|xích mích|xô xát|thương tích|thương tật|tử vong|tình huống|tài sản chung|tài sản riêng|bị bắt quả tang)\b",
                tl,
            )
            or re.search(r"\b\d+\s*(?:triệu|tỷ|nghìn)\s*đồng\b", tl)
        )

        if is_pure_theory and not (has_concrete_actors and has_narrative_events):
            return False

        if has_concrete_actors and has_narrative_events:
            return True

        if len(t) >= 95 and has_concrete_actors:
            return True

        return False

    @classmethod
    def split_multi_questions(cls, query: str) -> list[str]:
        """
        Bộ tách câu hỏi đa ý & Giải song song (Multi-Query Decomposition):
        - Hỗ trợ phân rã cấu trúc đề thi đa phân mục (Phần I, Phần II...).
        - Tự động nhận diện khi người dùng gửi 1 lần nhiều câu hỏi / nhiều nhận định độc lập
          (1. ... 2. ..., Câu 1: ... Câu 2: ..., Nhận định 1 ... Nhận định 2 ..., nhiều câu kết thúc '?').
        - BẢO TOÀN NGUYÊN VẸN nếu đó là 1 bài tập tình huống duy nhất có nhiều ý hỏi con.
        """
        raw = (query or "").strip()
        if not raw or len(raw) < 15:
            return [raw]

        raw_lower = raw.lower()

        # 1. Bảo vệ bài tập 4 câu trích dẫn QPPL kinh điển
        if "điều 39" in raw_lower and ("điểm a khoản 1 điều 8" in raw_lower or "điều 102" in raw_lower or "điều 52" in raw_lower):
            return [raw]

        # 2. Phân tách theo các Phân mục lớn của đề thi (Phần I, Phần II, Mục 1, Mục 2...)
        section_rx = re.compile(
            r"(?=(?:^|\n)\s*(?:phần|mục)\s*(?:[ivx\d]+|\d+)\b)",
            re.IGNORECASE
        )
        sections = [s.strip() for s in section_rx.split(raw) if s.strip()]
        if len(sections) >= 2:
            all_parts: list[str] = []
            for sec in sections:
                parts = cls._split_single_section(sec)
                all_parts.extend(parts)
            if len(all_parts) >= 2:
                return all_parts

        return cls._split_single_section(raw)

    @classmethod
    def _split_single_section(cls, text: str) -> list[str]:
        """Tách các câu hỏi bên trong một phân mục đơn lẻ."""
        raw = (text or "").strip()
        if not raw or len(raw) < 15:
            return [raw]

        def strip_leading_score(t: str) -> str:
            return re.sub(r"^\(?\d+(?:[.,]\d+)?\s*điểm\)?\s*[:.\-–—]?\s*", "", t, flags=re.IGNORECASE).strip()

        def is_section_header_line(line: str) -> bool:
            t = line.strip()
            return bool(
                re.match(r"^(?:phần|mục|i{1,3}|iv|v)\s*(?:[ivx\d]+)?\s*[.:–—\-]\s*(?:nhận\s*định|câu\s*hỏi|lý\s*thuyết|bài\s*tập|tự\s*luận|quan\s*hệ\s*pháp\s*luật|trắc\s*nghiệm)", t, re.IGNORECASE)
                or re.match(r"^phần\s+(?:[ivx]+|\d+)\b", t, re.IGNORECASE)
                or re.match(
                    r"^(?:câu\s*(?:hỏi\s*)?\d+\s*[:.)\-]?\s*(?:\([^)]*điểm[^)]*\)\s*)?)?(?:các\s+)?nhận\s+định\s+sau(?:\s+đây)?(?:\s+là)?\s+đúng\s*(?:hay|hoặc|/)\s*sai\b[^?!]{0,60}(?:giải\s+thích[^:?]*[:?]?|[:?])\s*$",
                    t,
                    re.IGNORECASE,
                )
            )

        def is_pure_score_line(line: str) -> bool:
            t = line.strip()
            return bool(
                re.match(r"^\(?\d+(?:[.,]\d+)?\s*điểm(?:\s*[-–—×x].*)?\)?$", t, re.IGNORECASE)
                or re.match(r"^có\s+thể\s+dùng\s+để\s+luyện\s+đề", t, re.IGNORECASE)
            )

        raw_lines = [l.strip() for l in raw.splitlines() if l.strip()]

        # Kiểm tra nếu toàn bộ phân mục là một bài tập tình huống
        non_header_lines = [l for l in raw_lines if not is_section_header_line(l) and not is_pure_score_line(l)]
        non_header_text = "\n".join(non_header_lines).strip()
        if non_header_text and cls.is_case_study_narrative(non_header_text):
            return [non_header_text]

        # Kiểm tra nhãn rõ ràng: "Câu 1", "Nhận định 1", "Bài 1"
        explicit_cau_rx = re.compile(r"^(?:câu\s*hỏi|câu|nhận\s*định|bài)\s*(\d+)\s*[:.)\-]?\s*(.*)$", re.IGNORECASE)
        explicit_cau_count = sum(1 for l in raw_lines if explicit_cau_rx.match(l))

        # Nếu có từ 2 "Câu X" trở lên -> Chỉ tách theo cấp "Câu X"
        general_item_rx = re.compile(r"^(?:(?:câu\s*hỏi|câu|nhận\s*định|ý|bài)\s*\d+\s*[:.)\-]?|\(?\d{1,2}[.)]|\([a-zA-Z]\)|[a-zA-Z][.)]|[-•*])\s+(.+)$", re.IGNORECASE)
        active_item_rx = explicit_cau_rx if explicit_cau_count >= 2 else general_item_rx

        first_marker_idx = next((idx for idx, l in enumerate(raw_lines) if active_item_rx.match(l)), -1)

        if first_marker_idx != -1:
            preamble_lines = raw_lines[:first_marker_idx]
            non_header_preamble = " ".join([l for l in preamble_lines if not is_section_header_line(l) and not is_pure_score_line(l)]).strip()

            # Nếu trước mục số 1 là đoạn văn tình huống -> Bảo toàn toàn bộ bài tập tình huống!
            if non_header_preamble and cls.is_case_study_narrative(non_header_preamble):
                return [non_header_text if non_header_text else raw]

            current_section_is_tf = bool(re.search(r"đúng\s*hay\s*sai|đúng\s*/\s*sai|nhận\s*định", " ".join(preamble_lines), re.IGNORECASE))

            items: list[tuple[str, bool]] = []
            current_item_lines: list[str] = []
            current_item_tf = current_section_is_tf

            for i in range(first_marker_idx, len(raw_lines)):
                line = raw_lines[i]

                if is_section_header_line(line):
                    if current_item_lines:
                        items.append((strip_leading_score("\n".join(current_item_lines).strip()), current_item_tf))
                        current_item_lines = []
                    current_section_is_tf = bool(re.search(r"nhận\s*định|đúng\s*/?\s*sai|đúng\s+hay\s+sai", line, re.IGNORECASE))
                    current_item_tf = current_section_is_tf
                    continue

                if is_pure_score_line(line):
                    continue

                m = active_item_rx.match(line)
                if m:
                    if current_item_lines:
                        items.append((strip_leading_score("\n".join(current_item_lines).strip()), current_item_tf))
                    body = strip_leading_score(m.group(2) if explicit_cau_count >= 2 else m.group(1))
                    current_item_lines = [body] if body else []
                    current_item_tf = current_section_is_tf
                else:
                    cleaned_l = strip_leading_score(line)
                    if cleaned_l:
                        current_item_lines.append(cleaned_l)

            if current_item_lines:
                items.append((strip_leading_score("\n".join(current_item_lines).strip()), current_item_tf))

            valid_items = [(t, tf) for t, tf in items if len(t) >= 8]
            if len(valid_items) >= 2:
                first_has_actor = cls.is_case_study_narrative(valid_items[0][0])
                second_refers_back = (
                    bool(re.search(r"\b(trên|đó|này|anh\s+[a-z]|ông\s+[a-z]|bà\s+[a-z]|chị\s+[a-z]|tình huống)", valid_items[1][0], re.IGNORECASE))
                    and not bool(re.search(r"\b(là gì|đúng hay sai|nhận định)\b", valid_items[1][0], re.IGNORECASE))
                )

                if not (first_has_actor and second_refers_back):
                    result_list: list[str] = []
                    for txt, is_tf in valid_items[:15]:
                        is_self_essay_or_case = bool(
                            re.search(r"\b(hãy\s+phân\s+biệt|phân\s+biệt|so\s+sánh|hãy\s+xác\s+định|xác\s+định\s*:|phân\s+tích\s*:|trình\s+bày|là\s+gì)\b", txt, re.IGNORECASE)
                            or (re.search(r"\ba[.)]\s+", txt, re.IGNORECASE) and re.search(r"\bb[.)]\s+", txt, re.IGNORECASE))
                        )
                        if is_tf and not is_self_essay_or_case and not re.search(r"đúng\s*hay\s*sai|đúng\s*/\s*sai|nhận\s*định|là\s*gì|\?", txt, re.IGNORECASE):
                            single_line_stmt = re.sub(r"\s+", " ", re.sub(r'^["“”\']+|["“”\']+$', "", txt)).strip()
                            result_list.append(f'Nhận định: "{single_line_stmt}". Nhận định này Đúng hay Sai? Giải thích vì sao.')
                        else:
                            result_list.append(txt)
                    return result_list

        # 2. Đánh số inline trên cùng 1 dòng: "Câu 1: ... Câu 2: ..." hoặc "1. ... 2. ..."
        inline_parts = [
            p.strip() for p in re.split(
                rf"(?:^|\s+)(?=(?:câu\s*\d+\s*[:.)]|nhận\s*định\s*\d+\s*[:.)]|\d{{1,2}}[.)]\s+[{VN_UPPER}\"“]))",
                raw,
                flags=re.IGNORECASE,
            )
            if p.strip()
        ]
        if len(inline_parts) >= 2:
            marker_start = re.compile(r"^(?:câu\s*\d+|nhận\s*định\s*\d+|\d{1,2})[.:)]\s*", re.IGNORECASE)
            marked_count = sum(1 for p in inline_parts if marker_start.search(p))
            if marked_count >= 2 and not cls.is_case_study_narrative(marker_start.sub("", inline_parts[0])):
                cleaned = [
                    strip_leading_score(marker_start.sub("", p).strip())
                    for p in inline_parts
                    if len(marker_start.sub("", p).strip()) >= 10 and not is_section_header_line(p.strip())
                ]
                if len(cleaned) >= 2:
                    return cleaned[:12]

        # 3. Nhiều dòng độc lập không đánh số (mỗi dòng là 1 câu hỏi có dấu ? hoặc 1 nhận định)
        content_lines = [l for l in raw_lines if not is_section_header_line(l) and not is_pure_score_line(l)]
        if 2 <= len(content_lines) <= 8:
            all_lines_substantial = all(len(l) >= 15 and not cls.is_case_study_narrative(l) for l in content_lines)
            question_lines_count = sum(
                1 for l in content_lines
                if l.endswith("?") or re.search(r"\b(là gì|như thế nào|đúng hay sai|phân biệt|so sánh|trình bày|phân tích)\b", l, re.IGNORECASE)
            )
            if all_lines_substantial and question_lines_count >= 2:
                return content_lines

        # 4. Trên cùng 1 dòng nhưng có nhiều dấu '?' hỏi về các chủ đề độc lập
        if "?" in raw:
            q_segments = [s.strip() for s in re.split(r"\?+", raw) if len(s.strip()) >= 12]
            if len(q_segments) >= 2 and not cls.is_case_study_narrative(raw):
                compound_starter = re.compile(
                    r"^(?:hãy\s+|và\s+)?(?:phân\s*tích|cho\s*ví\s*dụ|lấy\s*ví\s*dụ|nêu\s*ví\s*dụ|ví\s*dụ|giải\s*thích|tại\s*sao|vì\s*sao|nêu\s*rõ|trình\s*bày\s*cấu\s*trúc|trình\s*bày\s*đặc\s*điểm|cấu\s*trúc|cơ\s*cấu|đặc\s*điểm|ý\s*nghĩa|vai\s*trò)",
                    re.IGNORECASE,
                )
                independent_questions = [f"{q_segments[0]}?"]

                for i in range(1, len(q_segments)):
                    seg = re.sub(r"^[.,;:\-–—\s]+", "", q_segments[i]).strip()
                    if not seg:
                        continue
                    prev_concept = cls.extract_core_topic_keyword(independent_questions[-1])
                    shares_concept = bool(prev_concept and prev_concept in seg.lower())

                    if compound_starter.search(seg) or shares_concept:
                        independent_questions[-1] += f" {seg}?"
                    elif re.search(r"\b(là gì|như thế nào|đúng hay sai|phân biệt|so sánh|bao nhiêu tuổi|gồm những gì|cơ quan nào|ngành luật nào)\b", seg, re.IGNORECASE):
                        independent_questions.append(f"{seg}?")
                    else:
                        independent_questions[-1] += f" {seg}"

                if len(independent_questions) >= 2:
                    return independent_questions[:8]

        return [raw]

    @classmethod
    def extract_core_topic_keyword(cls, query: str) -> Optional[str]:
        """Trích xuất từ khóa pháp lý cốt lõi để đối chiếu xem 2 vế câu hỏi có cùng chủ đề hay không."""
        q = (query or "").lower()
        core_topics = [
            "quy phạm pháp luật", "quan hệ pháp luật", "vi phạm pháp luật",
            "trách nhiệm pháp lý", "áp dụng pháp luật", "thực hiện pháp luật",
            "bộ máy nhà nước", "hình thức nhà nước", "nguồn của pháp luật",
            "văn bản quy phạm", "thừa kế", "di chúc", "di sản",
            "trách nhiệm hình sự", "tội phạm", "độ tuổi", "lỗi cố ý", "lỗi vô ý",
            "phòng vệ chính đáng", "tình thế cấp thiết", "hợp đồng dân sự",
            "năng lực pháp luật", "năng lực hành vi", "tham nhũng", "quản lý nhà nước"
        ]
        for topic in core_topics:
            if topic in q:
                return topic
        return None

    @classmethod
    def extract_named_entities(cls, text: str) -> list[str]:
        """Trích xuất các thực thể nhân vật xưng hô có tên riêng (vd: 'Ông Minh', 'bà Lan', 'anh Hùng')."""
        if not text:
            return []
        vn_cap = "A-ZĐÁÀẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴ"
        vn_low = "a-zđáàảãạăắằẳẵặâấầẩẫậéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵ"
        pattern = rf"\b(?:ông|bà|anh|chị|em|cháu|cô|chú|bác)\s+[{vn_cap}][{vn_low}]*(?:\s+[{vn_cap}][{vn_low}]*){{0,2}}\b"
        found = []
        seen = set()
        for m in re.finditer(pattern, text, flags=re.IGNORECASE):
            # Bảo đảm chữ cái đầu tên riêng thực sự viết hoa để tránh bắt 'anh ta', 'ông ấy'
            tokens = m.group(0).split()
            if len(tokens) >= 2 and tokens[1][0].isupper():
                cand = " ".join(tokens)
                key = cand.lower()
                if key not in seen:
                    seen.add(key)
                    found.append(cand)
        return found

    @classmethod
    def contextualize_query_with_history(
        cls,
        query: str,
        previous_query: Optional[str] = None,
        prev_structured_state: Optional[dict] = None,
    ) -> dict:
        """
        Nhớ ngữ cảnh hội thoại đa lượt (Multi-turn Contextualization):
        - Phát hiện hồi chỉ (anaphora): 'tội này', 'hành vi này', 'trường hợp đó', 'ông ta', 'anh ta'...
        - Phát hiện câu hỏi nối tiếp tỉnh lược chủ đề & tình huống giả định What-If ('Nếu...', 'Giả sử...', 'Thế còn...', 'Sửa nợ...').
        - Kiểm tra Entity-Overlap Gate có kiểm soát: chỉ ghép với câu nối tiếp ngắn/không hoàn chỉnh, chống rò rỉ chéo chủ đề.
        """
        clean_current = (query or "").strip()
        prev_topic_hint = ""
        if prev_structured_state and isinstance(prev_structured_state, dict):
            prev_topic_hint = str(prev_structured_state.get("topic") or prev_structured_state.get("query") or "").strip()
        effective_prev = (previous_query or "").strip() or prev_topic_hint
        if not effective_prev or not clean_current:
            return {"effective_query": clean_current, "is_contextualized": False, "context_topic": None, "matched_entities": [], "is_what_if": False}

        # Nếu câu hiện tại là danh sách nhiều câu hỏi độc lập hoặc quá dài (> 180 ký tự) thì không ghép
        if len(clean_current) > 180 or len(cls.split_multi_questions(clean_current)) > 1:
            return {"effective_query": clean_current, "is_contextualized": False, "context_topic": None, "matched_entities": [], "is_what_if": False}

        q_lower = clean_current.lower()
        # Không ghép nếu câu mới tự mang đủ dữ kiện của một đề bài độc lập (tài sản + qua đời / tình tiết tự đủ)
        is_standalone_case = (
            ("tài sản chung" in q_lower or "tài sản riêng" in q_lower)
            and any(k in q_lower for k in ["qua đời", "chết", "mất", "chia thừa kế", "chia di sản"])
        )
        if is_standalone_case:
            return {"effective_query": clean_current, "is_contextualized": False, "context_topic": None, "matched_entities": [], "is_what_if": False}

        anaphora_patterns = [
            "tội này", "tội đó", "tội danh này", "tội danh đó",
            "hành vi này", "hành vi đó", "hành vi trên",
            "trường hợp này", "trường hợp đó", "trường hợp trên",
            "tình huống này", "tình huống đó", "tình huống trên",
            "nhận định này", "nhận định đó", "nhận định trên",
            "quy phạm này", "quy phạm đó", "quan hệ này", "quan hệ đó",
            "chế định này", "loại này", "loại đó", "ngành luật này",
            "người này", "người đó", "anh ta", "chị ta", "ông ta", "bà ta", "họ phải",
            "chủ thể này", "khái niệm này", "vấn đề này", "điều luật này", "điều này"
        ]
        has_anaphora = any(p in q_lower for p in anaphora_patterns)

        follow_up_prefixes = [
            "cho ví dụ", "lấy ví dụ", "nêu ví dụ", "ví dụ minh họa", "cho tôi ví dụ", "cho 1 ví dụ", "cho một ví dụ",
            "phân tích kỹ hơn", "giải thích rõ hơn", "giải thích kỹ hơn", "giải thích chi tiết", "nói rõ hơn",
            "tại sao vậy", "vì sao vậy", "tại sao lại thế",
            "còn nếu", "thế còn", "vậy nếu", "vậy còn", "nếu người đó", "nếu chủ thể",
            "còn mặt khách quan", "còn mặt chủ quan", "còn khách thể", "còn chủ thể",
            "còn bộ phận", "còn chế tài", "còn giả định", "còn quy định",
            "hình phạt thế nào", "mức phạt bao nhiêu", "xử lý sao", "xử lý thế nào", "chia thế nào", "chia ra sao", "chia lại"
        ]
        has_follow_up = len(clean_current) < 120 and any(p in q_lower for p in follow_up_prefixes)

        hypothetical_cues = [
            "nếu ", "giả sử", "thế còn", "trường hợp ", "sửa nợ", "nếu nợ", "tăng nợ", "giảm nợ",
            "từ chối nhận", "khước từ", "chết trước", "qua đời trước", "mất trước", "hủy di chúc",
            "không có di chúc", "chia lại", "nếu đổi", "điều chỉnh nợ", "bổ sung nợ"
        ]
        has_hypothetical = len(clean_current) <= 180 and any(c in q_lower for c in hypothetical_cues)

        prev_entities: list[str] = cls.extract_named_entities(effective_prev)
        if prev_structured_state and isinstance(prev_structured_state, dict):
            for ent in (prev_structured_state.get("entities") or []):
                if isinstance(ent, str) and ent.strip():
                    if ent.strip().lower() not in {e.lower() for e in prev_entities}:
                        prev_entities.append(ent.strip())
        curr_entities = cls.extract_named_entities(clean_current)
        curr_ent_lower = {e.lower() for e in curr_entities}
        matched_entities = [e for e in prev_entities if e.lower() in curr_ent_lower or e.lower() in q_lower]
        has_entity_overlap = bool(matched_entities) and len(clean_current) <= 180

        if not has_anaphora and not has_follow_up and not has_hypothetical and not has_entity_overlap:
            return {"effective_query": clean_current, "is_contextualized": False, "context_topic": None, "matched_entities": [], "is_what_if": False}

        # Làm sạch previous_query (loại bỏ hậu tố ngữ cảnh cũ và các từ nghi vấn)
        clean_prev = re.sub(r"\s*\(Ngữ cảnh câu hỏi trước:[\s\S]*?\)\s*$", "", effective_prev, flags=re.IGNORECASE)
        clean_prev = re.sub(r"\s*(?:là gì|như thế nào|đúng hay sai|hãy phân tích|trình bày khái niệm)\s*\??\s*$", "", clean_prev, flags=re.IGNORECASE)
        clean_prev = re.sub(r"\s+", " ", clean_prev).strip()[:600]

        if not clean_prev or clean_prev.lower() == q_lower:
            return {"effective_query": clean_current, "is_contextualized": False, "context_topic": None, "matched_entities": [], "is_what_if": False}

        return {
            "effective_query": f"{clean_current} (Ngữ cảnh câu hỏi trước: {clean_prev})",
            "is_contextualized": True,
            "context_topic": clean_prev,
            "matched_entities": matched_entities,
            "is_what_if": bool(has_hypothetical or has_entity_overlap),
        }

    @classmethod
    def extract_core_proposition(cls, query: str) -> str:
        """
        Trích xuất mệnh đề pháp lý/lý luận cốt lõi từ câu hỏi tự nhiên (chống Query Dilution).
        - Giữ nguyên nguyên văn các bài tập tình huống có nhân vật/hội thoại (case study).
        - Nếu đề bài dạng 'Hãy đánh giá nhận định sau: "..." Nhận định này đúng, sai hay chỉ đúng trong điều kiện nhất định? ...',
          bóc tách đúng phần mệnh đề trong ngoặc kép (hoặc gọt sạch tiền tố/hậu tố dẫn dắt dài dòng).
        """
        rewritten = cls.rewrite_legal_query(query or "")
        if not rewritten:
            return ""

        # Loại bỏ phần hậu tố nối ngữ cảnh nội bộ nếu có để không làm nhiễu vector RAG
        clean = re.sub(r"\s*\(Ngữ cảnh câu hỏi trước:[\s\S]*?\)\s*$", "", rewritten, flags=re.IGNORECASE).strip()
        if not clean:
            clean = rewritten

        # Không trích xuất quote đơn lẻ nếu đây là bài tập tình huống có tên nhân vật & diễn biến
        if cls.is_case_study_narrative(clean):
            return clean

        lower_clean = clean.lower()
        has_eval_framing = any(
            kw in lower_clean
            for kw in [
                "nhận định", "khẳng định", "đánh giá", "đúng hay sai", "đúng/sai",
                "đúng, sai", "điều kiện nhất định", "giải thích", "nêu ví dụ",
                "ví dụ đối chiếu", "có đúng không", "bình luận"
            ]
        )
        if has_eval_framing:
            # Ưu tiên lấy đúng mệnh đề cốt lõi trong cặp ngoặc kép khớp nhau nếu đủ độ dài (>= 12 ký tự)
            quotes = []
            for q_pat in (r'"([^"\n]{12,260})"', r"“([^”\n]{12,260})”", r"'([^'\n]{12,260})'"):
                quotes.extend(re.findall(q_pat, clean))
            if len(quotes) == 1:
                extracted = quotes[0].strip().strip(".?! ")
                if extracted:
                    return extracted

        # Gọt sạch tiền tố & hậu tố dẫn dắt câu hỏi Đúng/Sai hoặc lý thuyết
        stripped = re.sub(
            r"^(?:câu\s*\d+\s*[:.)-]?\s*|bài\s*\d+\s*[:.)-]?\s*)?"
            r"(?:hãy\s+)?(?:cho\s+biết\s+|đánh\s+giá\s+|bình\s+luận\s+|phân\s+tích\s+)?"
            r"(?:các\s+)?(?:nhận\s*định|khẳng\s*định|ý\s*kiến)\s*(?:sau\s+đây|sau|này|dưới\s+đây)?\s*(?:có\s+)?(?:đúng\s+hay\s+sai|đúng/sai)?\s*[:\?\-–]*\s*",
            "",
            clean,
            flags=re.IGNORECASE,
        )
        stripped = re.sub(
            r"^(?:đúng\s+hay\s+sai|đúng/sai)\s*[:\?\-–]*\s*",
            "",
            stripped,
            flags=re.IGNORECASE,
        )
        stripped = re.sub(
            r"^(?:(?:hãy\s+)?(?:giải\s+thích(?:\s+vì\s+sao|\s+ngắn\s+gọn)?|vì\s+sao|tại\s+sao|làm\s+rõ|chứng\s+minh|nêu\s+(?:một\s+|1\s+)?ví\s+dụ)\s*[:\?\-–.]*\s*)+",
            "",
            stripped,
            flags=re.IGNORECASE,
        )
        stripped = re.sub(
            r"(?:[.\?!;]\s*|\s+)(?:nhận\s*định|khẳng\s*định|ý\s*kiến)\s*(?:này|trên|sau)?\s*"
            r"(?:là\s*)?(?:đúng\s*,\s*sai|đúng\s+hay\s+sai|đúng/sai|có\s+đúng\s+không|chỉ\s+đúng\s+trong\s+điều\s+kiện\s+nhất\s+định)[\s\S]*$",
            "",
            stripped,
            flags=re.IGNORECASE,
        )
        stripped = re.sub(
            r"(?:[.\?!;]\s*|\s+)(?:hãy\s+)?(?:giải\s+thích|làm\s+rõ|chứng\s+minh|nêu\s+(?:một\s+|1\s+)?ví\s+dụ)\b[\s\S]*$",
            "",
            stripped,
            flags=re.IGNORECASE,
        )
        stripped = re.sub(r"^[\"“”'\[]+|[\"“”'\].?\s]+$", "", stripped).strip()
        return stripped if len(stripped) >= 8 else clean

    @classmethod
    def generate_multi_query_variants(cls, query: str) -> list[str]:
        """
        Sinh các biến thể truy vấn (Multi-Query Expansion):
        Tăng khả năng tìm đúng (Recall) cho cả SQLite FTS5 và Dense Bi-Encoder.
        """
        rewritten = cls.rewrite_legal_query(query)
        if not rewritten:
            return []

        core_statement = cls.extract_core_proposition(query)

        variants: list[str] = [rewritten]
        if core_statement and core_statement != rewritten and len(core_statement) >= 10:
            variants.append(core_statement)

        # Mở rộng thuật ngữ liên quan
        expansions = []
        rewritten_lower = rewritten.lower()
        if any(k in rewritten_lower for k in ["tuân thủ", "thi hành", "sử dụng", "áp dụng"]):
            expansions.append(f"{rewritten} bốn hình thức thực hiện pháp luật hành vi hành động không hành động")
        elif "khách quan" in rewritten_lower and any(k in rewritten_lower for k in ["thiệt hại", "hậu quả"]):
            expansions.append(f"{rewritten} cấu thành hình thức vi phạm pháp luật mặt khách quan hành vi nguy hiểm")
        elif "mất năng lực hành vi" in rewritten_lower or "hạn chế năng lực" in rewritten_lower:
            expansions.append(f"{rewritten} điều 22 điều 24 bộ luật dân sự 2015 tâm thần ma túy")

        for exp in expansions:
            if exp not in variants:
                variants.append(exp)

        return variants


query_preprocessor = LegalQueryPreprocessor
