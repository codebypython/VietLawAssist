"""
VietLawAssist Unified — Citation Guardrail (guardrail.py)
========================================================
Kiểm toán và đối soát thực thể trích dẫn điều luật thời gian thực.
Hard Rule: No Hallucination — Mọi điều luật sinh ra phải tồn tại trong SQLite.
"""

import re
import sqlite3
from typing import Optional
from pydantic import BaseModel, Field
from engine.app.core.database import get_database_path, get_db_connection


class CitationItem(BaseModel):
    """Chi tiết một trích dẫn được bóc tách."""
    raw_text: str
    law_code: str
    article_number: int
    is_verified: bool = False
    article_id: Optional[str] = None
    title: Optional[str] = None
    citation_scope: str = "CORPUS"
    details: str = ""


class GuardrailResult(BaseModel):
    """Kết quả kiểm toán trích dẫn của Citation Guardrail."""
    status: str = Field(description="PASSED | WARNING | FAILED")
    total_citations: int = 0
    verified_count: int = 0
    unverified_count: int = 0
    precision: float = 1.0
    citations: list[CitationItem] = []
    message: str = ""


LAW_CODE_VARIANTS = {
    "dân sự": ["BLDS2015", "BLDS"],
    "blds": ["BLDS2015", "BLDS"],
    "hình sự": ["BLHS2015", "BLHS"],
    "blhs": ["BLHS2015", "BLHS"],
    "lao động": ["BLLD2019", "LLD2019", "BLLD", "LLD"],
    "bllđ": ["BLLD2019", "LLD2019", "BLLD", "LLD"],
    "blld": ["BLLD2019", "LLD2019", "BLLD", "LLD"],
    "hôn nhân": ["HNGD2014", "LHNGD2014", "HNGD"],
    "hngđ": ["HNGD2014", "LHNGD2014", "HNGD"],
    "hiến pháp": ["HP2013", "HP"],
    "hp": ["HP2013", "HP"],
    "hành chính": ["ND1442021", "ND144", "XLVPHC2012", "XLVPHC"],
    "nghị định 144": ["ND1442021", "ND144"],
    "nđ 144": ["ND1442021", "ND144"],
    "nđ144": ["ND1442021", "ND144"],
    "nd144": ["ND1442021", "ND144"],
    "xử lý vi phạm hành chính": ["XLVPHC2012", "XLVPHC"],
    "xlvphc": ["XLVPHC2012", "XLVPHC"],
    "đất đai": ["LDD2013", "LDD2024", "LDD"],
    "lđđ": ["LDD2013", "LDD2024", "LDD"],
    "vbqppl": ["VBQPPL2015", "VBQPPL"],
    "văn bản quy phạm pháp luật": ["VBQPPL2015", "VBQPPL"],
    "tham nhũng": ["PCTN2018", "PCTN"],
    "pctn": ["PCTN2018", "PCTN"],
    "phòng chống tham nhũng": ["PCTN2018", "PCTN"],
    "phòng, chống tham nhũng": ["PCTN2018", "PCTN"],
}


class CitationGuardrail:
    """Bộ kiểm soát và thẩm định trích dẫn pháp lý thời gian thực."""

    _ART_GROUP_RX = re.compile(
        r"Điều\s+\d+(?:\s*(?:,|và|hoặc|cùng)\s*(?:(?:Điểm\s+[a-zđ]\s+)?(?:Khoản\s+\d+\s+)?)?(?:Điều\s+)?\d+)*",
        re.IGNORECASE,
    )
    _LAW_TAIL_RX = re.compile(
        r"(?:\s*,\s*(?:Khoản\s+\d+|Điểm\s+[a-zđ]))*"
        r"(?:(?!\bĐiều\s+\d)[^,\.;\n()]){0,35}?"
        r"(?:(?:của\s+)?(?:Bộ\s+luật|Luật|Pháp\s+lệnh)\s+)?"
        r"(Nghị\s+định(?:\s+số)?\s*144(?:/\d{4}/(?:NĐ-CP|ND-CP))?"
        r"|NĐ(?:\s+số)?\s*144(?:/\d{4}/(?:NĐ-CP|ND-CP))?"
        r"|144/\d{4}/(?:NĐ-CP|ND-CP)"
        r"|(?:Nghị\s+định|NĐ)(?:\s+số)?\s*(?!144\b)\d+(?:/\d{4}/(?:NĐ-CP|ND-CP))?"
        r"|(?:Thông\s+tư|TT|Nghị\s+quyết|NQ|Quyết\s+định|QĐ)(?:\s+số)?\s*\d+(?:/\d{4}/[A-ZĐÀ-Ỹa-zđà-ỹ0-9-]+)?"
        r"|BLTTHS|BLTTDS|BLTTHC|LTTHS|LTTDS|LTTHC|BLHH"
        r"|Tố\s+tụng\s+(?:hình\s+sự|dân\s+sự|hành\s+chính)|Tổ\s+chức\s+(?:Tòa\s+án\s+nhân\s+dân|Viện\s+kiểm\s+sát\s+nhân\s+dân|Quốc\s+hội|Chính\s+phủ|chính\s+quyền\s+địa\s+phương)"
        r"|Giao\s+thông\s+đường\s+bộ|Trật\s+tự,?\s*an\s+toàn\s+giao\s+thông\s+đường\s+bộ"
        r"|Cán\s+bộ,?\s*công\s+chức|Viên\s+chức|Thi\s+hành\s+án\s+(?:hình\s+sự|dân\s+sự|tạm\s+giữ,\s*tạm\s+giam)"
        r"|Doanh\s+nghiệp|Thương\s+mại|Đầu\s+tư|Bảo\s+hiểm\s+(?:xã\s+hội|y\s+tế)|An\s+ninh\s+mạng|Cư\s+trú|Phòng\s+cháy\s+và\s+chữa\s+cháy|Quản\s+lý\s+thuế"
        r"|Ngân\s+sách\s+nhà\s+nước|Bảo\s+vệ\s+môi\s+trường|Giáo\s+dục(?:\s+đại\s+học)?|Nhà\s+ở|Xây\s+dựng|Kinh\s+doanh\s+bất\s+động\s+sản"
        r"|Nghĩa\s+vụ\s+quân\s+sự|Công\s+an\s+nhân\s+dân|Căn\s+cước(?:\s+công\s+dân)?|Hộ\s+tịch|Công\s+chứng|Luật\s+sư|Phá\s+sản|Cạnh\s+tranh|Đấu\s+thầu|Chứng\s+khoán|Công\s+đoàn|Trẻ\s+em|Hàng\s+hải"
        r"|Dân\s+sự|Hình\s+sự|Lao\s+động|Hôn\s+nhân\s+và\s+Gia\s+đình|HNGĐ|BLDS|BLHS|BLLĐ|BLLD"
        r"|Hiến\s+pháp|(?<!\w)HP(?!\w)|Xử\s+lý\s+vi\s+phạm\s+hành\s+chính|XLVPHC|Đất\s+đai|LĐĐ"
        r"|Ban\s+hành\s+văn\s+bản\s+quy\s+phạm\s+pháp\s+luật|VBQPPL|Văn\s+bản\s+quy\s+phạm\s+pháp\s+luật"
        r"|Hành\s+chính|Phòng,?\s*chống\s+tham\s+nhũng|PCTN|Tham\s+nhũng)"
        r"(?:\s+(?:năm\s+)?\d{4})?",
        re.IGNORECASE,
    )
    _EXTERNAL_NAMED_LAW_TAIL_RX = re.compile(
        r"(?:\s*,\s*(?:Khoản\s+\d+|Điểm\s+[a-zđ]))*"
        r"(?:(?!\bĐiều\s+\d)[^,\.;\n()]){0,35}?"
        r"(?:(?:của\s+)?(?:Bộ\s+luật|Luật|Pháp\s+lệnh)\s+)"
        r"(?!này\b|hiện\s+hành\b|trên\b|đó\b|cùng\b|nói\s+trên\b|mới\b|sửa\s+đổi\b)"
        r"([A-ZĐÀ-Ỹ][^\.\;\n()]{2,45}?)"
        r"(?=\s+(?:năm\s+)?\d{4}|\s*[,;\.\)\n]|\s+(?:và|về|theo|quy\s+định|nêu|chỉ\s+rõ)\b|$)",
    )
    _EXTERNAL_STATUTE_KEYWORDS = (
        "bltths", "blttds", "bltthc", "ltths", "lttds", "ltthc", "blhh",
        "tố tụng", "tổ chức tòa án", "tổ chức viện kiểm sát", "tổ chức quốc hội",
        "tổ chức chính phủ", "tổ chức chính quyền",
        "giao thông đường bộ", "doanh nghiệp", "thương mại", "đầu tư",
        "bảo hiểm", "an ninh mạng", "cư trú", "phòng cháy", "quản lý thuế",
        "cán bộ", "viên chức", "thi hành án", "ngân sách", "môi trường",
        "giáo dục", "nhà ở", "xây dựng", "bất động sản", "nghĩa vụ quân sự",
        "công an nhân dân", "căn cước", "hộ tịch", "công chứng", "luật sư",
        "phá sản", "cạnh tranh", "đấu thầu", "chứng khoán", "công đoàn",
        "trẻ em", "hàng hải",
    )
    _EXTERNAL_CONTEXT_RX = re.compile(
        r"\b(?:"
        r"(?:bộ\s+luật\s+dân\s+sự|blds)\s*(?:năm\s+)?(?:1995|2005)"
        r"|(?:bộ\s+luật\s+hình\s+sự|blhs)\s*(?:năm\s+)?(?:1985|1999)"
        r"|(?:hiến\s+pháp|hp)\s*(?:năm\s+)?(?:1946|1959|1980|1992)"
        r"|(?:bộ\s+luật\s+lao\s+động|bllđ|blld)\s*(?:năm\s+)?(?:1994|2012)"
        r"|(?:luật\s+hôn\s+nhân\s+và\s+gia\s+đình|hngđ)\s*(?:năm\s+)?(?:1959|1986|2000)"
        r"|(?:bộ\s+luật\s+)?tố\s+tụng\s+(?:hình\s+sự|dân\s+sự|hành\s+chính)"
        r"|bltths|blttds|bltthc|ltths|lttds|ltthc|blhh"
        r"|(?:luật\s+)?tổ\s+chức\s+(?:tòa\s+án\s+nhân\s+dân|viện\s+kiểm\s+sát\s+nhân\s+dân|quốc\s+hội|chính\s+phủ|chính\s+quyền\s+địa\s+phương)"
        r"|(?:luật\s+)?cán\s+bộ,?\s*công\s+chức"
        r"|(?:luật\s+)?viên\s+chức"
        r"|thi\s+hành\s+án\s+(?:hình\s+sự|dân\s+sự|tạm\s+giữ,\s*tạm\s+giam)"
        r"|(?:luật\s+)?(?:doanh\s+nghiệp|thương\s+mại|đầu\s+tư|giáo\s+dục|nhà\s+ở|xây\s+dựng|giao\s+thông\s+đường\s+bộ|an\s+ninh\s+mạng|cư\s+trú|quản\s+lý\s+thuế)"
        r"|(?:nghị\s+định|nđ)(?:\s+số)?\s*(?!144\b)\d+(?:/\d{4}/[^\s,;)]+)?"
        r"|(?:thông\s+tư|nghị\s+quyết|quyết\s+định)(?:\s+số)?\s*\d+(?:/\d{4}/[^\s,;)]+)?"
        r")(?:\s+(?:năm\s+)?\d{4})?\b",
        re.IGNORECASE,
    )
    _CONTRACT_FOLLOW_RX = re.compile(
        r"^\s*(?:trong\s+|của\s+)?(?:hợp\s+đồng|thỏa\s+thuận|biên\s+bản|điều\s+lệ|nội\s+quy)\b",
        re.IGNORECASE,
    )
    _PATTERN_SHORT_RX = re.compile(r"Điều\s+(\d+)(?!/\d{4}/)", re.IGNORECASE)
    _UNSUPPORTED_ND_RX = re.compile(r"^(?:nghị\s+định|nđ)(?:\s+số)?\s*(?!144\b)\d+")
    _UNSUPPORTED_DOC_RX = re.compile(r"^(?:thông\s+tư|tt|nghị\s+quyết|nq|quyết\s+định|qđ)\b")
    _HISTORICAL_STATUTE_RX = re.compile(
        r"(?:bộ\s+luật\s+dân\s+sự|blds)\s*(?:năm\s+)?(?:1995|2005)"
        r"|(?:bộ\s+luật\s+hình\s+sự|blhs)\s*(?:năm\s+)?(?:1985|1999)"
        r"|(?:hiến\s+pháp|hp)\s*(?:năm\s+)?(?:1946|1959|1980|1992)"
        r"|(?:bộ\s+luật\s+lao\s+động|bllđ|blld)\s*(?:năm\s+)?(?:1994|2012)"
        r"|(?:luật\s+hôn\s+nhân\s+và\s+gia\s+đình|hngđ)\s*(?:năm\s+)?(?:1959|1986|2000)",
        re.IGNORECASE,
    )
    _WHITESPACE_RX = re.compile(r"\s+")
    _DIGITS_RX = re.compile(r"\d+")
    _CLAUSE_STRIP_RX = re.compile(r"\bKhoản\s+\d+\b", re.IGNORECASE)

    def __init__(self, db_path: str = None):
        self.db_path = db_path or get_database_path()

    def extract_citations(self, text: str) -> list[tuple[str, int, str]]:
        """Trích xuất các bộ (raw_text, article_number, category) từ văn bản (hỗ trợ đa điều luật & không cắt cụt NĐ-CP)."""
        extracted = []
        matched_spans: list[tuple[int, int]] = []
        last_full_end = 0
        for art_match in self._ART_GROUP_RX.finditer(text):
            if art_match.start() < last_full_end:
                continue
            tail_match = self._LAW_TAIL_RX.match(text, art_match.end())
            if not tail_match:
                tail_match = self._EXTERNAL_NAMED_LAW_TAIL_RX.match(text, art_match.end())
            if not tail_match:
                continue

            full_end = tail_match.end()
            # Nếu còn năm ban hành ngay sau _EXTERNAL_NAMED_LAW_TAIL_RX (VD: 'Luật Cán bộ, công chức 2008'), nuốt luôn năm để raw_text tròn vẹn
            yr_m = re.match(r"\s+(?:năm\s+)?\d{4}\b", text[full_end:], re.IGNORECASE)
            if yr_m:
                full_end += yr_m.end()
            last_full_end = full_end
            full_slice = text[art_match.start():full_end]
            full_raw = self._WHITESPACE_RX.sub(" ", full_slice).strip()
            art_group_str = art_match.group(0)
            art_group_for_nums = self._CLAUSE_STRIP_RX.sub(" ", art_group_str)
            raw_nums: list[int] = []
            for nm in self._DIGITS_RX.finditer(art_group_for_nums):
                try:
                    val = int(nm.group(0))
                    if val > 0 and val not in raw_nums:
                        raw_nums.append(val)
                except (ValueError, OverflowError):
                    continue
            if not raw_nums:
                continue

            matched_spans.append((art_match.start(), full_end))
            law_raw_clean = self._WHITESPACE_RX.sub(" ", tail_match.group(1)).strip()
            law_keyword = law_raw_clean.lower()
            hist_match = self._HISTORICAL_STATUTE_RX.search(full_raw)
            category = "UNKNOWN"
            if hist_match:
                category = f"UNSUPPORTED_LAW:{hist_match.group(0).strip()}"
            elif (
                self._UNSUPPORTED_ND_RX.match(law_keyword)
                or self._UNSUPPORTED_DOC_RX.match(law_keyword)
                or any(ext_kw in law_keyword for ext_kw in self._EXTERNAL_STATUTE_KEYWORDS)
            ):
                category = f"UNSUPPORTED_LAW:{law_raw_clean}"
            elif "144" in law_keyword:
                category = "nghị định 144"
            elif "xlvphc" in law_keyword or "xử lý vi phạm hành chính" in law_keyword:
                category = "xlvphc"
            elif "đất đai" in law_keyword or "lđđ" in law_keyword:
                category = "đất đai"
            elif "vbqppl" in law_keyword or "văn bản quy phạm pháp luật" in law_keyword:
                category = "vbqppl"
            elif law_keyword.strip() == "hp" or "hiến pháp" in law_keyword:
                category = "hiến pháp"
            else:
                for k in LAW_CODE_VARIANTS.keys():
                    if k in law_keyword:
                        category = k
                        break
            if category == "UNKNOWN":
                category = f"UNSUPPORTED_LAW:{law_raw_clean}"

            if len(raw_nums) == 1:
                extracted.append((full_raw, raw_nums[0], category))
            else:
                tail_str = self._WHITESPACE_RX.sub(" ", full_slice[len(art_group_str):]).strip()
                for art_num in raw_nums:
                    single_raw = self._WHITESPACE_RX.sub(" ", f"Điều {art_num} {tail_str}").strip()
                    extracted.append((single_raw, art_num, category))

        found_nums = {item[1] for item in extracted}
        for match in self._PATTERN_SHORT_RX.finditer(text):
            if any(s <= match.start() < e for s, e in matched_spans):
                continue
            if self._CONTRACT_FOLLOW_RX.search(text[match.end(): match.end() + 45]):
                continue
            try:
                raw_num = int(match.group(1))
                if raw_num <= 0:
                    continue
                art_num = raw_num
            except (ValueError, OverflowError):
                continue

            if art_num not in found_nums:
                raw = match.group(0).strip()
                extracted.append((raw, art_num, "AUTO_DETECT"))
                found_nums.add(art_num)

        return extracted

    @classmethod
    def _infer_preferred_codes_from_context(cls, ctx_text: str) -> list[str]:
        # Loại bỏ tên các văn bản ngoài CSDL trước khi khớp từ khóa ngắn ('hình sự', 'dân sự', 'tòa án nhân dân'...)
        ctx_lower = cls._EXTERNAL_CONTEXT_RX.sub(" ", (ctx_text or "").lower())
        preferred_codes: list[str] = []
        if any(k in ctx_lower for k in ["144/2021", "nghị định 144", "nghị định số 144", "nđ 144", "nd144", "trật tự công cộng"]):
            preferred_codes.extend(["ND1442021", "ND144"])
        if any(k in ctx_lower for k in ["xử lý vi phạm hành chính", "xlvphc"]):
            preferred_codes.extend(["XLVPHC2012", "XLVPHC"])
        elif "vi phạm hành chính" in ctx_lower:
            preferred_codes.extend(["ND1442021", "XLVPHC2012"])
        if any(k in ctx_lower for k in ["hiến pháp", "quốc hội", "chủ tịch nước", "chính phủ", "tòa án nhân dân", "viện kiểm sát"]) or re.search(
            r"(?<!\w)hp(?:\s*2013)?(?!\w)", ctx_lower
        ):
            preferred_codes.extend(["HP2013", "HP"])
        if any(k in ctx_lower for k in ["hình sự", "blhs", "tội phạm", "phạt tù", "khởi tố"]):
            preferred_codes.extend(["BLHS2015", "BLHS"])
        if any(k in ctx_lower for k in ["dân sự", "blds", "thừa kế", "di sản", "giao dịch dân sự", "bồi thường"]):
            preferred_codes.extend(["BLDS2015", "BLDS"])
        if any(k in ctx_lower for k in ["lao động", "bllđ", "blld", "tiền lương", "thử việc"]):
            preferred_codes.extend(["BLLD2019", "LLD2019"])
        if any(k in ctx_lower for k in ["hôn nhân", "hngđ", "kết hôn", "ly hôn", "cấp dưỡng"]):
            preferred_codes.extend(["HNGD2014"])
        if any(k in ctx_lower for k in ["đất đai", "quyền sử dụng đất"]):
            preferred_codes.extend(["LDD2013", "LDD2024"])
        if any(k in ctx_lower for k in ["tham nhũng", "pctn"]):
            preferred_codes.extend(["PCTN2018"])
        if any(k in ctx_lower for k in ["văn bản quy phạm pháp luật", "vbqppl"]):
            preferred_codes.extend(["VBQPPL2015"])
        return list(dict.fromkeys(preferred_codes))

    def verify(self, text: str) -> GuardrailResult:
        """Kiểm toán toàn bộ trích dẫn trong văn bản đối sánh với CSDL SQLite."""
        raw_citations = self.extract_citations(text)
        if not raw_citations:
            return GuardrailResult(
                status="PASSED",
                total_citations=0,
                verified_count=0,
                unverified_count=0,
                precision=1.0,
                citations=[],
                message="Văn bản không chứa trích dẫn điều khoản cụ thể cần đối soát."
            )

        citation_items: list[CitationItem] = []
        verified_count = 0

        with get_db_connection(self.db_path) as conn:
            cursor = conn.cursor()

            for raw, art_num, category in raw_citations:
                display_cat = category.split(":", 1)[1] if category.startswith("UNSUPPORTED_LAW:") else category
                item = CitationItem(
                    raw_text=raw,
                    law_code=display_cat,
                    article_number=art_num,
                    is_verified=False,
                )

                doc = None
                # Chống Integer Overflow và truy vấn ngoài khoảng điều luật
                if 1 <= art_num <= 2500 and not category.startswith("UNSUPPORTED_LAW:"):
                    try:
                        if category in LAW_CODE_VARIANTS:
                            variants = LAW_CODE_VARIANTS[category]
                            placeholders = ",".join("?" for _ in variants)
                            sql = f"SELECT * FROM law_articles WHERE article_number = ? AND law_code IN ({placeholders}) LIMIT 1"
                            cursor.execute(sql, (art_num, *variants))
                            row = cursor.fetchone()
                            if row:
                                doc = dict(row)
                        else:
                            # 1. Ưu tiên ngữ cảnh cục bộ ngay quanh vị trí Điều <art_num>
                            local_m = re.search(rf"Điều\s+0*{art_num}(?!\d)", text, re.IGNORECASE)
                            local_codes: list[str] = []
                            local_win = ""
                            if local_m:
                                local_win = text[max(0, local_m.start() - 130): min(len(text), local_m.end() + 130)]
                                local_codes = self._infer_preferred_codes_from_context(local_win)
                            # Nếu ngữ cảnh cục bộ ngay quanh Điều luật chỉ định văn bản NGOÀI CSDL (vd 'Theo BLTTHS, Điều 173...') và không gọi tên đạo luật nội bộ
                            ext_local_m = self._EXTERNAL_CONTEXT_RX.search(local_win) if (local_win and not local_codes) else None
                            if ext_local_m:
                                category = f"UNSUPPORTED_LAW:{ext_local_m.group(0).strip()}"
                            else:
                                preferred_codes = local_codes or self._infer_preferred_codes_from_context(f"{text} {raw}")

                                if preferred_codes:
                                    placeholders = ",".join("?" for _ in preferred_codes)
                                    order_cases = " ".join(f"WHEN ? THEN {idx}" for idx in range(len(preferred_codes)))
                                    sql = (
                                        f"SELECT * FROM law_articles WHERE article_number = ? AND law_code IN ({placeholders}) "
                                        f"ORDER BY CASE law_code {order_cases} ELSE 999 END ASC LIMIT 1"
                                    )
                                    cursor.execute(sql, (art_num, *preferred_codes, *preferred_codes))
                                    row = cursor.fetchone()
                                    if row:
                                        doc = dict(row)
                                else:
                                    # Chỉ tra cứu không lọc mã luật khi văn bản hoàn toàn không nêu ngữ cảnh đạo luật cụ thể
                                    cursor.execute("SELECT * FROM law_articles WHERE article_number = ? LIMIT 1", (art_num,))
                                    row = cursor.fetchone()
                                    if row:
                                        doc = dict(row)
                    except (OverflowError, sqlite3.OperationalError, sqlite3.DatabaseError):
                        doc = None

                if doc:
                    item.is_verified = True
                    item.article_id = doc.get("article_id")
                    item.law_code = doc.get("law_code", "")
                    item.title = doc.get("title", "")
                    item.citation_scope = "CORPUS"
                    item.details = f"Xác thực thành công: {doc.get('law_name', '')} - {doc.get('title', '')}"
                elif category.startswith("UNSUPPORTED_LAW:"):
                    ext_name = category.split(":", 1)[1].strip()
                    item.is_verified = False
                    item.citation_scope = "EXTERNAL_STATUTE"
                    item.details = f"[NGOÀI PHẠM VI 10 ĐẠO LUẬT CSDL] Điều {art_num} ({ext_name}) nằm ngoài bộ pháp điển nội bộ."
                else:
                    item.is_verified = False
                    item.citation_scope = "UNVERIFIED_IN_CORPUS"
                    item.details = f"CẢNH BÁO ẢO GIÁC: Không tìm thấy Điều {art_num} trong CSDL!"

                citation_items.append(item)

        # Khử trùng lặp các trích dẫn lặp lại cùng một điều luật trong bài giải, ưu tiên giữ raw_text đầy đủ nhất
        dedup_map: dict[tuple, CitationItem] = {}
        dedup_order: list[tuple] = []
        for it in citation_items:
            if it.is_verified:
                key = ("VERIFIED", it.article_id or f"{it.law_code}:{it.article_number}")
            else:
                norm_cat = tuple(LAW_CODE_VARIANTS.get(it.law_code, [it.law_code]))
                key = ("UNVERIFIED", norm_cat, it.article_number)

            if key not in dedup_map:
                dedup_map[key] = it
                dedup_order.append(key)
            else:
                existing = dedup_map[key]
                if len(it.raw_text) > len(existing.raw_text):
                    dedup_map[key] = it

        citation_items = [dedup_map[k] for k in dedup_order]
        verified_count = sum(1 for it in citation_items if it.is_verified)
        total = len(citation_items)
        unverified_count = total - verified_count
        precision = round(verified_count / total, 4) if total > 0 else 1.0

        if precision >= 0.8:
            status = "PASSED"
            msg = f"Đạt chuẩn Guardrail: {verified_count}/{total} trích dẫn được xác thực ({precision*100:.1f}%)."
        elif precision >= 0.5:
            status = "WARNING"
            msg = f"Cảnh báo: {unverified_count}/{total} trích dẫn chưa được xác minh."
        else:
            status = "FAILED"
            msg = f"Nguy cơ ảo giác: Chỉ có {verified_count}/{total} trích dẫn hợp lệ."

        return GuardrailResult(
            status=status,
            total_citations=total,
            verified_count=verified_count,
            unverified_count=unverified_count,
            precision=precision,
            citations=citation_items,
            message=msg,
        )

    def _article_exists_in_db(self, law_code: str, article_number: int) -> bool:
        try:
            with get_db_connection(self.db_path) as conn:
                row = conn.execute(
                    "SELECT 1 FROM law_articles WHERE law_code = ? AND article_number = ? LIMIT 1",
                    (law_code, article_number),
                ).fetchone()
                return row is not None
        except Exception:
            return False

    def check_semantic_mismatch(self, answer_text: str, query: str = "") -> tuple[bool, str, str]:
        """
        Kiểm tra mâu thuẫn pháp lý ngữ nghĩa (Semantic Contradiction):
        1. Hành vi cố ý dùng hung khí làm chết người (tử vong) nhưng trích dẫn Điều 128 (Vô ý) -> Điều 123.
        2. Hành vi cố ý dùng hung khí gây thương tích/tổn thương cơ thể nhưng trích dẫn Điều 138 (Vô ý) -> Điều 134.
        Trả về: (has_mismatch, explanation, corrected_article_str)
        """
        combined = (answer_text + " " + query).lower()
        combined_clean = re.sub(r"tội\s+vô\s+ý\s+[^\n.;,)]+", " ", combined)
        combined_clean = re.sub(r"\b(?:không(?:\s+phải)?|chưa)\s+(?:là\s+)?(?:lỗi\s+)?cố\s+ý\b", " ", combined_clean)

        has_killing_action = any(w in combined for w in ["đâm", "chém", "bắn", "tử vong", "chết", "qua đời", "kim khâu lốp", "tước đoạt tính mạng"])
        has_intentional_fault = bool(re.search(r"\bcố\s+ý(?:\s+trực\s+tiếp|\s+gián\s+tiếp)?\b", combined_clean))
        has_d128 = bool(re.search(r"Điều\s+128\b", answer_text, re.IGNORECASE))

        if has_killing_action and (has_intentional_fault or "đâm" in combined) and has_d128:
            return (
                True,
                "Phát hiện mâu thuẫn pháp lý ngữ nghĩa: Hành vi nguy hiểm xâm phạm tính mạng con người thuộc nhóm Lỗi Cố ý, nhưng trích dẫn nhầm Điều 128 BLHS (Tội vô ý làm chết người). Guardrail đã tự động hiệu chỉnh về đúng Điều 123 BLHS 2015 (Tội giết người).",
                "Điều 123 Bộ luật Hình sự 2015 (Tội giết người)"
            )

        has_injury_action = any(
            w in combined
            for w in ["thương tích", "tổn thương cơ thể", "tỉ lệ tổn thương", "tỷ lệ tổn thương", "tổn hại sức khỏe"]
        )
        has_deliberate_harm = any(w in combined for w in ["đâm", "chém"]) or has_intentional_fault
        q_low = (query or "").lower()
        query_explicit_unintentional = (
            any(w in q_low for w in ["vô ý", "sơ suất", "cẩu thả", "quên gạc", "tai nạn"])
            and not any(w in q_low for w in ["đâm", "chém", "cố ý"])
        )
        has_d138 = bool(re.search(r"Điều\s+138\b", answer_text, re.IGNORECASE))

        if (
            has_injury_action
            and has_deliberate_harm
            and not query_explicit_unintentional
            and has_d138
            and self._article_exists_in_db("BLHS2015", 134)
        ):
            return (
                True,
                "Phát hiện mâu thuẫn pháp lý ngữ nghĩa: Hành vi cố ý dùng hung khí gây thương tích/tổn hại sức khỏe người khác thuộc nhóm Lỗi Cố ý, nhưng trích dẫn nhầm Điều 138 BLHS (Tội vô ý gây thương tích). Guardrail đã tự động hiệu chỉnh về đúng Điều 134 BLHS 2015 (Tội cố ý gây thương tích).",
                "Điều 134 Bộ luật Hình sự 2015 (Tội cố ý gây thương tích)"
            )

        return (False, "", "")

    def check_contextual_relevance(self, answer_text: str, query: str = "") -> list[str]:
        """
        Kiểm toán tính phù hợp ngữ cảnh pháp lý giữa đề bài và trích dẫn:
        Cảnh báo nếu đề bài về tài sản nhưng trích dẫn tội giết người, hoặc đề Đúng/Sai về năng lực hành vi.
        """
        warnings = []
        q_lower = query.lower()
        ans_lower = answer_text.lower()

        is_property_damage = any(w in q_lower for w in ["đập phá", "tài sản", "đồ đạc", "hủy hoại", "hư hỏng"])
        is_killing_crime = bool(re.search(r"Điều\s+123\b", answer_text, re.IGNORECASE))
        if is_property_damage and is_killing_crime and not any(w in q_lower for w in ["giết", "tử vong", "chết", "tính mạng"]):
            warnings.append("CẢNH BÁO LỆCH NGỮ CẢNH: Đề bài liên quan đến tài sản/đồ đạc nhưng trích dẫn Tội giết người (Điều 123 BLHS).")

        return warnings

    def auto_correct_and_assemble(self, answer_text: str, query: str = "", archetype: str = "") -> tuple[str, GuardrailResult, dict]:
        """
        Kiểm toán trích dẫn minh bạch & Kiểm tra ngữ cảnh (Transparent Auditor):
        1. Tự động phát hiện và hiệu chỉnh mâu thuẫn pháp lý ngữ nghĩa (Điều 128 -> Điều 123; Điều 138 -> Điều 134).
        2. Bổ sung chuẩn hóa theo Barem ĐHBK Đà Nẵng cho dạng SITUATION_VPPL.
        3. Xác thực tính tồn tại của các điều luật trong SQLite.
        """
        modified_text = answer_text
        corrections = []

        # 1. Hiệu chỉnh mâu thuẫn ngữ nghĩa (Điều 128 -> Điều 123; Điều 138 -> Điều 134)
        has_mismatch, reason, correct_cite = self.check_semantic_mismatch(modified_text, query)
        if has_mismatch:
            if "Điều 134" in correct_cite:
                modified_text = re.sub(
                    r"Điều\s+138(?:\s*,?\s*Khoản\s+\d+)?(?:\s+(?:của\s+)?(?:Bộ\s+luật\s+Hình\s+sự|BLHS)(?:\s+(?:năm\s+)?2015)?)?(?:\s*\([^)\n]*vô\s+ý[^)\n]*\))?",
                    "Điều 134 Bộ luật Hình sự 2015 (Tội cố ý gây thương tích)",
                    modified_text,
                    flags=re.IGNORECASE,
                )
                modified_text = re.sub(
                    r"\b[Tt]ội\s+vô\s+ý\s+gây\s+thương\s+tích(?:\s+hoặc\s+gây\s+tổn\s+hại\s+cho\s+sức\s+khỏe(?:\s+của\s+người\s+khác)?)?",
                    "Tội cố ý gây thương tích",
                    modified_text,
                )
            else:
                modified_text = re.sub(
                    r"Điều\s+128(?:\s+(?:Bộ\s+luật\s+Hình\s+sự|BLHS)(?:\s+2015)?)?",
                    "Điều 123 Bộ luật Hình sự 2015 (Tội giết người)",
                    modified_text,
                    flags=re.IGNORECASE,
                )
            corrections.append(reason)

        # 2. Bổ sung chuẩn hóa theo Barem ĐHBK Đà Nẵng cho dạng SITUATION_VPPL
        if archetype == "SITUATION_VPPL":
            # Bổ sung bóc tách Lý trí / Ý chí nếu chưa có
            if "lý trí" not in modified_text.lower() or "ý chí" not in modified_text.lower():
                if "mặt chủ quan:" in modified_text.lower():
                    # Phân biệt chính xác Cố ý vs Vô ý theo Phần 1 + Mặt chủ quan + đề bài (tránh bị tên tội danh hay câu phủ định lật sang Vô ý)
                    part1_and_mq = re.split(r"(?:^|\n)\s*3/", modified_text, maxsplit=1)[0]
                    fault_probe_raw = f"{part1_and_mq} {query}".lower()
                    fault_probe = re.sub(r"tội\s+(?:vô\s+ý|cố\s+ý)\s+[^\n.;,)]+", " ", fault_probe_raw)
                    fault_probe = re.sub(
                        r"\b(?:không(?:\s+phải)?|chưa)\s+(?:là\s+)?(?:lỗi\s+)?(?:cố\s+ý(?:\s+trực\s+tiếp|\s+gián\s+tiếp)?|vô\s+ý(?:\s+vì\s+quá\s+tự\s+tin|\s+do\s+cẩu\s+thả)?)\b",
                        " ",
                        fault_probe,
                    )
                    has_direct_intent = "cố ý trực tiếp" in fault_probe
                    has_indirect_intent = "cố ý gián tiếp" in fault_probe
                    has_intentional_cue = (
                        has_direct_intent
                        or has_indirect_intent
                        or bool(re.search(r"\b(?:lỗi\s+)?cố\s+ý\b", fault_probe))
                        or any(w in (query or "").lower() for w in ["đâm", "chém", "bắn", "cố tình", "cố ý"])
                    )
                    has_unintentional_cue = any(
                        w in fault_probe
                        for w in [
                            "lỗi vô ý", "vô ý vì quá tự tin", "vô ý quá tự tin",
                            "vô ý do cẩu thả", "vô ý cẩu thả", "vô ý",
                            "sơ suất", "cẩu thả", "quá tự tin", "quên gạc",
                        ]
                    ) or ("tai nạn" in (query or "").lower() and not has_intentional_cue)
                    is_unintentional = bool(has_unintentional_cue and not has_intentional_cue)
                    if is_unintentional:
                        fault_type = "Vô ý (do cẩu thả hoặc vì quá tự tin)"
                        sub_replacement = (
                            "* Mặt chủ quan:\n"
                            f"- Lỗi: {fault_type} (theo Điều 11 BLHS 2015).\n"
                            "  + Về lý trí: Chủ thể không thấy trước hành vi của mình có thể gây ra hậu quả nguy hại cho xã hội mặc dù phải thấy trước và có thể thấy trước; hoặc thấy trước nhưng cho rằng hậu quả sẽ không xảy ra hoặc có thể ngăn ngừa được.\n"
                            "  + Về ý chí: Chủ thể hoàn toàn không mong muốn và không để mặc cho hậu quả nguy hiểm xảy ra.\n"
                            "- Động cơ và Mục đích: Xuất phát từ sự cẩu thả, chủ quan hoặc thiếu cẩn trọng trong quá trình xử sự; không có mục đích hay động cơ vụ lợi cá nhân."
                        )
                    else:
                        if has_indirect_intent:
                            fault_type = "Cố ý gián tiếp"
                        elif has_direct_intent:
                            fault_type = "Cố ý trực tiếp"
                        else:
                            fault_type = "Cố ý"
                        sub_replacement = (
                            "* Mặt chủ quan:\n"
                            f"- Lỗi: {fault_type} (theo Điều 10 BLHS 2015).\n"
                            "  + Về lý trí: Chủ thể nhận thức rõ hành vi của mình là nguy hiểm cho xã hội, thấy trước hậu quả thiệt hại của hành vi đó.\n"
                            "  + Về ý chí: Chủ thể mong muốn hoặc có ý thức bỏ mặc cho hậu quả xảy ra.\n"
                            "- Động cơ và Mục đích: Thực hiện hành vi vi phạm trật tự an toàn xã hội và xâm phạm quan hệ xã hội được pháp luật bảo vệ."
                        )

                    # Khắc phục E8 & N1: Thay thế an toàn, xử lý triệt để ký tự bullet (*, -, +) tránh lỗi '* * Mặt chủ quan:'
                    start_mq_match = re.search(r"(?:[*\-+\s]*mặt\s+chủ\s+quan:)", modified_text, re.IGNORECASE)
                    next_section_match = re.search(r"(\*?\s*(?:Mặt\s+)?chủ thể:|\*?\s*(?:Mặt\s+)?khách thể:|\n\s*3\/)", modified_text, re.IGNORECASE)
                    if start_mq_match and next_section_match:
                        start_idx = start_mq_match.start()
                        end_idx = next_section_match.start()
                        if start_idx < end_idx:
                            prefix = modified_text[:start_idx]
                            if prefix and not prefix.endswith("\n"):
                                prefix += "\n"
                            suffix = modified_text[end_idx:]
                            modified_text = prefix + sub_replacement + "\n\n" + suffix

                    # Phòng vệ phụ: Chuẩn hóa bất kỳ bullet hoa thị kép nào còn sót lại (N1)
                    modified_text = re.sub(r"\*\s*\*\s*Mặt\s+", "* Mặt ", modified_text)
                    corrections.append("Bổ sung bóc tách độc lập hai thành tố 'Về lý trí' và 'Về ý chí' theo chuẩn Barem Điểm 10 ĐHBK Đà Nẵng.")

            # Bổ sung Mặt khách thể nếu chưa có
            if "khách thể" not in modified_text.lower():
                if any(w in (modified_text + " " + query).lower() for w in ["đập phá", "tài sản", "đồ đạc", "hư hỏng"]):
                    khach_the_block = (
                        "* Mặt khách thể:\n"
                        "- Xâm phạm trực tiếp đến quyền sở hữu tài sản hợp pháp của công dân và trật tự, an toàn xã hội được Hiến pháp 2013 và pháp luật bảo vệ."
                    )
                else:
                    khach_the_block = (
                        "* Mặt khách thể:\n"
                        "- Xâm phạm trực tiếp đến các quan hệ xã hội về quyền sống, tính mạng, sức khỏe hoặc quyền sở hữu tài sản được pháp luật bảo vệ tuyệt đối."
                    )
                
                # Chèn bảo toàn trước phần 3 hoặc nối vào cuối
                p3_match = re.search(r"\n\s*3\/", modified_text)
                if p3_match:
                    modified_text = modified_text[:p3_match.start()] + "\n\n" + khach_the_block + "\n\n" + modified_text[p3_match.start():]
                else:
                    modified_text += "\n\n" + khach_the_block
                corrections.append("Bổ sung bóc tách Mặt khách thể theo chuẩn Barem Điểm 10 ĐHBK Đà Nẵng.")

        # 3. Kiểm toán lệch ngữ cảnh
        warnings = self.check_contextual_relevance(modified_text, query)
        corrections.extend(warnings)

        # 4. Kiểm toán các trích dẫn đối sánh SQLite
        guardrail_res = self.verify(modified_text)

        # Nếu có cảnh báo lệch ngữ cảnh, cập nhật trạng thái Guardrail
        if warnings and guardrail_res.status == "PASSED":
            guardrail_res.status = "WARNING"
            guardrail_res.message += " " + "; ".join(warnings)

        meta = {
            "auto_corrected": len(corrections) > 0,
            "corrections": corrections,
            "contextual_warnings": warnings
        }
        return modified_text, guardrail_res, meta

    @staticmethod
    def classify_unverified_citations(guardrail_res: GuardrailResult) -> dict:
        """
        Phân tách trích dẫn chưa xác thực thành 2 nhóm độc lập:
        - `unverified_in_corpus`: Trích dẫn thuộc 10 đạo luật trong CSDL (hoặc chung chung) nhưng sai số điều luật.
        - `external_statutes`: Văn bản hợp pháp nằm ngoài 10 đạo luật nội bộ (NĐ 168/2024, Luật TTHS, Luật Tổ chức TAND...).
        """
        unverified_in_corpus: list[CitationItem] = []
        external_statutes: list[CitationItem] = []
        for it in getattr(guardrail_res, "citations", []) or []:
            if it.is_verified:
                continue
            scope = getattr(it, "citation_scope", "")
            law_str = str(getattr(it, "law_code", "") or "")
            if scope == "EXTERNAL_STATUTE" or law_str.startswith("UNSUPPORTED_LAW:"):
                external_statutes.append(it)
            else:
                unverified_in_corpus.append(it)
        return {
            "unverified_in_corpus": unverified_in_corpus,
            "external_statutes": external_statutes,
        }

    def annotate_non_destructive(self, answer_text: str, guardrail_res: GuardrailResult) -> tuple[str, list[str]]:
        """
        Đính chính KHÔNG PHÁ HỦY đối với bài giải của LLM:
        - Bảo toàn toàn bộ nội dung phân tích gốc của mô hình.
        - Chỉ gắn nhãn `[CHƯA XÁC THỰC TRONG CSDL]` cho điều luật nghi ảo giác trong 10 đạo luật nội bộ,
          hoặc ghi chú trung lập `[NGOÀI PHẠM VI 10 ĐẠO LUẬT CSDL]` đối với văn bản chuyên ngành ngoài bộ dữ liệu.
        """
        classified = self.classify_unverified_citations(guardrail_res)
        corpus_bad = classified["unverified_in_corpus"]
        ext_list = classified["external_statutes"]
        notes: list[str] = []
        blocks: list[str] = []

        if corpus_bad:
            labels = ", ".join(it.raw_text for it in corpus_bad[:6])
            msg = f"[CHƯA XÁC THỰC TRONG CSDL] Các trích dẫn sau không tồn tại trong 10 đạo luật của CSDL nội bộ: {labels}. Cần kiểm tra lại văn bản gốc."
            notes.append(msg)
            blocks.append(f"- **Cảnh báo trích dẫn [CHƯA XÁC THỰC TRONG CSDL]:** {labels} — không khớp điều luật trong SQLite nội bộ.")

        if ext_list:
            ext_labels = ", ".join(it.raw_text for it in ext_list[:6])
            notes.append(f"[NGOÀI PHẠM VI 10 ĐẠO LUẬT CSDL] Tham chiếu văn bản ngoài kho dữ liệu: {ext_labels}.")
            blocks.append(f"- **Ghi chú phạm vi dữ liệu:** {ext_labels} nằm ngoài 10 đạo luật pháp điển nội bộ (không phải lỗi bịa đặt tự động, cần đối chiếu bản gốc).")

        if not blocks:
            return answer_text, notes

        audit_footer = "\n\n---\n**[KIỂM TOÁN TRÍCH DẪN TẦNG 4]**\n" + "\n".join(blocks)
        if "**[KIỂM TOÁN TRÍCH DẪN TẦNG 4]**" in (answer_text or ""):
            return answer_text, notes
        return f"{(answer_text or '').rstrip()}{audit_footer}", notes


citation_guardrail = CitationGuardrail()
