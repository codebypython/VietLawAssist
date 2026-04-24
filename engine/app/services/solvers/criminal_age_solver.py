"""
VietLawAssist Unified — Criminal Age Liability Solver (criminal_age_solver.py)
==============================================================================
Giải quyết trọn gói bài toán Độ tuổi chịu trách nhiệm hình sự (CRIMINAL_AGE)
theo chuẩn Barem Điểm 10 của Khoa CNTT — Trường ĐH Bách Khoa (ĐH Đà Nẵng).

Căn cứ pháp lý:
- Điều 9: Phân loại tội phạm (Ít nghiêm trọng, Nghiêm trọng, Rất nghiêm trọng, Đặc biệt nghiêm trọng).
- Điều 12: Tuổi chịu trách nhiệm hình sự:
  + Dưới 14 tuổi: Không chịu TNHS về mọi tội phạm (Khoản 1).
  + Từ đủ 14 đến dưới 16 tuổi: Chỉ chịu TNHS về tội rất nghiêm trọng hoặc đặc biệt nghiêm trọng
    thuộc các tội danh liệt kê tại Khoản 2 Điều 12.
  + Từ đủ 16 tuổi trở lên: Chịu TNHS về mọi tội phạm (Khoản 1).
"""

import calendar
import re
from datetime import date
from typing import Optional, Dict, Any
from pydantic import BaseModel


class CriminalAgeResult(BaseModel):
    age_str: str
    age_years: int = 0
    age_months: int = 0
    is_liable: bool
    conclusion: str
    citation: str
    severity: str
    solution_text: str


class CriminalAgeSolver:
    """Bộ giải suy luận tất định cho bài toán độ tuổi chịu TNHS."""

    # Danh mục các tội danh được dẫn chiếu tại Khoản 2 Điều 12 BLHS 2015
    ART_12_CLAUSE_2_CATALOG = {
        123, 134, 141, 142, 143, 144, 150, 151,
        168, 169, 170, 171, 173, 174, 175, 178,
        248, 249, 250, 251, 252
    }

    @staticmethod
    def extract_dates(text: str) -> tuple[Optional[date], Optional[date]]:
        """Trích xuất ngày sinh và ngày gây án từ văn bản đề bài."""
        date_pattern = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
        matches = []
        for m in date_pattern.finditer(text):
            try:
                d = int(m.group(1))
                mo = int(m.group(2))
                y = int(m.group(3))
                matches.append(date(y, mo, d))
            except ValueError:
                pass

        dob = None
        crime_date = None

        dob_m = re.search(
            r"(?:sinh\s+ngày|ngày\s+sinh(?:\s+[^0-9.\n]{0,35}?)?\s*(?:là|:)?|\(\s*(?:có\s+)?(?:ngày\s+)?sinh(?:\s+là|:)?)\s*(\d{1,2}[/.-]\d{1,2}[/.-]\d{4})",
            text,
            re.IGNORECASE,
        )
        if dob_m:
            try:
                parts = re.split(r"[/.-]", dob_m.group(1))
                dob = date(int(parts[2]), int(parts[1]), int(parts[0]))
            except ValueError:
                pass

        crime_m = re.search(
            r"(?:(?:thực hiện|gây án|gây ra|phạm tội|vào ngày|tai nạn ngày|tài sản ngày|thương tích ngày|án ngày)\s+|(?:^|[.\n;]\s*)(?:vào\s+)?ngày\s+)(\d{1,2}[/.-]\d{1,2}[/.-]\d{4})",
            text,
            re.IGNORECASE,
        )
        if crime_m:
            try:
                parts = re.split(r"[/.-]", crime_m.group(1))
                cand_crime = date(int(parts[2]), int(parts[1]), int(parts[0]))
                if cand_crime != dob:
                    crime_date = cand_crime
            except ValueError:
                pass

        if not dob and matches:
            other_non_crime = [dt for dt in matches if dt != crime_date]
            dob = min(other_non_crime) if other_non_crime else matches[0]
        if not crime_date:
            other_dates = [dt for dt in matches if dt != dob]
            if other_dates:
                crime_date = max(other_dates)
            elif len(matches) > 1:
                crime_date = matches[1]
            else:
                year_m = re.search(r"(?:năm|vào\s+năm)\s+(\d{4})", text, re.IGNORECASE)
                if year_m and dob:
                    crime_date = date(int(year_m.group(1)), dob.month, dob.day)
                elif dob:
                    age_m = re.search(r"(\d{1,2})\s*tuổi", text)
                    if age_m:
                        target_age = int(age_m.group(1))
                        crime_date = date(dob.year + target_age, dob.month, dob.day)
                    else:
                        crime_date = date(2024, 6, 1)
                else:
                    crime_date = date(2024, 6, 1)

        if dob and crime_date and dob > crime_date:
            dob, crime_date = crime_date, dob

        return dob, crime_date

    @staticmethod
    def calculate_exact_age(dob: date, crime_date: date) -> tuple[int, int, str]:
        """Tính tuổi chính xác đến từng ngày theo luật hình sự."""
        years = crime_date.year - dob.year
        months = crime_date.month - dob.month
        days = crime_date.day - dob.day

        if days < 0:
            months -= 1
            prev_month = crime_date.month - 1 if crime_date.month > 1 else 12
            prev_year = crime_date.year if crime_date.month > 1 else crime_date.year - 1
            days += calendar.monthrange(prev_year, prev_month)[1]
        if months < 0:
            years -= 1
            months += 12

        day_part = f" {days} ngày" if days > 0 else ""
        if years < 14:
            exact_str = f"{years} tuổi {months} tháng{day_part} (chưa đủ 14 tuổi)"
        elif 14 <= years < 16:
            exact_str = f"{years} tuổi {months} tháng{day_part} (thuộc nhóm từ đủ 14 đến dưới 16 tuổi)"
        else:
            month_part = f" {months} tháng" if (months > 0 or days > 0) else ""
            exact_str = f"{years} tuổi{month_part}{day_part} (từ đủ 16 tuổi trở lên)"

        return years, months, exact_str

    @staticmethod
    def extract_subject_name(text: str) -> str:
        """Trích xuất họ tên hoặc định danh chủ thể trong đề bài (nếu có)."""
        vn_cap = "A-ZĐÁÀẢÃẠÂẤẦẨẪẬĂẮẰẲẴẶÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴ"
        vn_low = "a-zđáàảãạâấầẩẫậăắằẳẵặéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵ"
        cleaned = re.sub(
            r"^\s*(?:Câu\s*\d+[\.\):]?\s*)?(?:Tình\s+huống|Đề\s+bài)\s*:\s*",
            "",
            text or "",
            flags=re.IGNORECASE,
        )
        pat = re.compile(
            rf"(?:Đối\s+tượng\s+|Anh\s+|Chị\s+|Em\s+|Cháu\s+|Bạn\s+)?"
            rf"([{vn_cap}][{vn_low}]*(?:\s+[{vn_cap}][{vn_low}]*){{0,4}})"
            rf"\s*(?:,\s*)?(?:\(\s*(?:có\s+)?(?:ngày\s+)?sinh|\bsinh\s+ngày\b|\bcó\s+ngày\s+sinh\b|\bsinh\s+năm\b)"
        )
        banned = {
            "hỏi", "ngày", "tháng", "năm", "tình huống", "đề bài", "căn cứ", "tại",
            "vào", "điều", "khoản", "bộ", "luật", "hình sự", "đà nẵng", "hà nội",
        }
        m = pat.search(cleaned)
        if m:
            cand = m.group(1).strip()
            if cand.lower() not in banned:
                return cand

        # Dự phòng: Trích xuất tên riêng đứng trước động từ thực hiện hành vi
        act_pat = re.compile(
            rf"(?:Đối\s+tượng\s+|Anh\s+|Chị\s+|Em\s+|Cháu\s+|Bạn\s+)?"
            rf"([{vn_cap}][{vn_low}]*(?:\s+[{vn_cap}][{vn_low}]*){{0,3}})"
            rf"\s*(?:\([^)]*\))?\s*(?:đã\s+)?(?:thực\s+hiện\s+hành\s+vi|gây\s+án|phạm\s+tội|trộm\s+cắp|cướp|giết|cố\s+ý)"
        )
        m2 = act_pat.search(cleaned)
        if m2:
            cand2 = m2.group(1).strip()
            if cand2.lower() not in banned:
                return cand2
        return "Chủ thể"

    @classmethod
    def solve(cls, query: str) -> CriminalAgeResult:
        """Thực thi giải thuật 3 bước chuẩn Barem ĐHBK Đà Nẵng."""
        subj_label = cls.extract_subject_name(query)
        dob, crime_date = cls.extract_dates(query)
        if not dob:
            # Fallback nếu không có ngày cụ thể
            age_match = re.search(r"(\d+)\s*tuổi", query)
            age_years = int(age_match.group(1)) if age_match else 15
            dob = date(2024 - age_years, 1, 1)
            crime_date = date(2024, 6, 1)

        years, months, age_str = cls.calculate_exact_age(dob, crime_date)

        # Trích xuất điều luật và tính chất tội phạm
        # Loại trừ Điều 9 (phân loại tội phạm) và Điều 12 (tuổi chịu TNHS) vì đây là các điều luật quy tắc viện dẫn
        all_articles = [int(m) for m in re.findall(r"(?:Điều|điều)\s*(\d+)", query)]
        crime_articles = [a for a in all_articles if a not in (9, 12)]

        if crime_articles:
            article_num = crime_articles[0]
        else:
            q_tmp = query.lower()
            if "giết người" in q_tmp or "giết" in q_tmp:
                article_num = 123
            elif "cướp tài sản" in q_tmp or "cướp" in q_tmp:
                article_num = 168
            elif "cướp giật" in q_tmp:
                article_num = 171
            elif "cưỡng đoạt" in q_tmp:
                article_num = 170
            elif "hiếp dâm người dưới 16" in q_tmp:
                article_num = 142
            elif "hiếp dâm" in q_tmp:
                article_num = 141
            elif "bắt cóc" in q_tmp:
                article_num = 169
            elif "sản xuất trái phép chất ma túy" in q_tmp:
                article_num = 248
            elif "mua bán trái phép chất ma túy" in q_tmp:
                article_num = 251
            elif "cố ý gây thương tích" in q_tmp or "thương tích" in q_tmp:
                article_num = 134
            elif "hủy hoại tài sản" in q_tmp or "đập phá" in q_tmp:
                article_num = 178
            elif "trộm cắp" in q_tmp:
                article_num = 173
            elif "lừa đảo" in q_tmp:
                article_num = 174
            else:
                article_num = 173

        # Phân loại mức độ theo Điều 9 (kiểm tra 'ít nghiêm trọng' trước 'nghiêm trọng' tránh trùng chuỗi con)
        q_lower = query.lower()
        max_yr_m = re.search(r"(?:đến|tối\s+đa)\s+(\d{1,2})\s*năm", q_lower)
        max_yr_val = int(max_yr_m.group(1)) if max_yr_m else None
        if any(w in q_lower for w in ["tử hình", "chung thân", "đặc biệt nghiêm trọng", "trên 15 năm", "đến 20 năm"]) or (max_yr_val is not None and max_yr_val > 15):
            severity = "Tội phạm đặc biệt nghiêm trọng"
            is_severe = True
        elif any(w in q_lower for w in ["rất nghiêm trọng", "7 năm đến 15 năm", "từ 07 năm đến 15 năm"]) or (max_yr_val is not None and 7 < max_yr_val <= 15):
            severity = "Tội phạm rất nghiêm trọng"
            is_severe = True
        elif any(w in q_lower for w in ["ít nghiêm trọng", "tối đa 3 năm", "đến 3 năm", "đến 03 năm"]) or (max_yr_val is not None and max_yr_val <= 3 and "nghiêm trọng" not in q_lower):
            severity = "Tội phạm ít nghiêm trọng"
            is_severe = False
        elif any(w in q_lower for w in ["nghiêm trọng", "3 năm đến 7 năm", "từ 03 năm đến 07 năm"]) or (max_yr_val is not None and 3 < max_yr_val <= 7):
            severity = "Tội phạm nghiêm trọng"
            is_severe = False
        else:
            # Mặc định theo tính chất tội phạm và Khoản 2 Điều 12
            if "khoản 3" in q_lower or "khoản 4" in q_lower:
                severity = "Tội phạm rất nghiêm trọng"
                is_severe = True
            elif article_num in [123, 168]:
                severity = "Tội phạm đặc biệt nghiêm trọng"
                is_severe = True
            elif article_num in [141, 142, 169, 248, 251]:
                severity = "Tội phạm rất nghiêm trọng"
                is_severe = True
            else:
                severity = "Tội phạm ít nghiêm trọng"
                is_severe = False

        # Đối chiếu Điều 12
        if years < 14:
            is_liable = False
            conclusion = "KHÔNG PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ"
            citation = "Khoản 1 Điều 12 Bộ luật Hình sự 2015"
            reasoning = f"Chủ thể {age_str}. Theo Khoản 1 Điều 12 BLHS 2015, người chưa đủ 14 tuổi không phải chịu trách nhiệm hình sự về mọi tội phạm."
        elif 14 <= years < 16:
            in_catalog = article_num in cls.ART_12_CLAUSE_2_CATALOG
            if is_severe and in_catalog:
                is_liable = True
                conclusion = "PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ"
                citation = "Khoản 2 Điều 12 Bộ luật Hình sự 2015"
                reasoning = (
                    f"Chủ thể {age_str}. Hành vi cấu thành tội phạm thuộc Điều {article_num} BLHS 2015 "
                    f"(nằm trong danh mục dẫn chiếu tại Khoản 2 Điều 12) và có tính chất là {severity}. "
                    "Thỏa mãn đồng thời cả 2 điều kiện lập pháp, chủ thể phải chịu trách nhiệm hình sự."
                )
            else:
                is_liable = False
                conclusion = "KHÔNG PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ"
                citation = "Khoản 2 Điều 12 Bộ luật Hình sự 2015"
                if is_severe and not in_catalog:
                    reasoning = (
                        f"Chủ thể {age_str}. Căn cứ Khoản 2 Điều 12 BLHS 2015, người từ đủ 14 tuổi đến dưới 16 tuổi "
                        "chỉ phải chịu TNHS khi thỏa mãn đồng thời cả 2 điều kiện: (1) tội phạm thuộc loại rất nghiêm trọng hoặc đặc biệt nghiêm trọng, "
                        "VÀ (2) tội danh nằm trong danh mục điều luật liệt kê giới hạn tại Khoản 2 Điều 12. "
                        f"Mặc dù hành vi tại Điều {article_num} BLHS 2015 thuộc loại {severity}, nhưng Điều {article_num} KHÔNG nằm trong danh mục liệt kê tại Khoản 2 Điều 12 BLHS 2015 nên chủ thể không phải chịu TNHS."
                    )
                else:
                    reasoning = (
                        f"Chủ thể {age_str}. Căn cứ Khoản 2 Điều 12 BLHS 2015, người từ đủ 14 tuổi đến dưới 16 tuổi "
                        "chỉ phải chịu TNHS về tội rất nghiêm trọng hoặc đặc biệt nghiêm trọng thuộc danh mục luật định. "
                        f"Ở trường hợp này, hành vi của chủ thể chỉ thuộc loại {severity} (chưa đạt mức rất nghiêm trọng hoặc đặc biệt nghiêm trọng), không thỏa mãn điều kiện để truy cứu TNHS."
                    )
        else:
            is_liable = True
            conclusion = "PHẢI CHỊU TRÁCH NHIỆM HÌNH SỰ VỀ MỌI TỘI PHẠM"
            citation = "Khoản 1 Điều 12 Bộ luật Hình sự 2015"
            reasoning = (
                f"Chủ thể {age_str}. Theo Khoản 1 Điều 12 BLHS 2015, người từ đủ 16 tuổi trở lên phải chịu trách nhiệm hình sự "
                "về mọi tội phạm, trừ những tội phạm mà Bộ luật này có quy định khác."
            )

        solution = f"""I. CĂN CỨ PHÁP LÝ:
- Điều 9 Bộ luật Hình sự 2015, sửa đổi bổ sung 2017 (Phân loại tội phạm).
- Điều 12 Bộ luật Hình sự 2015, sửa đổi bổ sung 2017 (Tuổi chịu trách nhiệm hình sự).
- Điều {article_num} Bộ luật Hình sự 2015.

II. CÁC BƯỚC ĐỐI CHIẾU & PHÂN TÍCH THEO BAREM 3 BƯỚC ĐHBK ĐÀ NẴNG:
1. Bước 1: Xác định độ tuổi chính xác của chủ thể tại thời điểm phạm tội:
- Chủ thể thực hiện hành vi: {subj_label}
- Ngày sinh: {dob.strftime('%d/%m/%Y')}
- Ngày thực hiện hành vi: {crime_date.strftime('%d/%m/%Y')}
=> Độ tuổi chính xác: {age_str}.

2. Bước 2: Phân loại tính chất nguy hiểm của tội phạm (Theo Điều 9 BLHS 2015):
- Tội danh viện dẫn: Điều {article_num} BLHS 2015.
- Phân loại tính chất: **{severity}**.

3. Bước 3: Đối chiếu với quy tắc xác định tuổi chịu TNHS (Theo Điều 12 BLHS 2015):
- Căn cứ áp dụng: {citation}.
- Lập luận phân tích: {reasoning}

III. KẾT LUẬN CUỐI CÙNG:
**{conclusion}.**"""

        return CriminalAgeResult(
            age_str=age_str,
            age_years=years,
            age_months=months,
            is_liable=is_liable,
            conclusion=conclusion,
            citation=citation,
            severity=severity,
            solution_text=solution
        )


criminal_age_solver = CriminalAgeSolver()
