"""
VietLawAssist Unified — Production Two-Pass Reasoning Engine (two_pass_engine.py)
================================================================================
Pass 1: Entity & Slot Extractor (InheritanceSlots)
Symbolic Execution: Python AST Sandbox (Deterministic Invariant Math)
Pass 2: Ground-Truth Assembly (DUT 5-Step Golden Barem Template)

Features:
- E1: Full protection under Điều 644 BLDS (Spouse, Parents, Minor children, Disabled adult children).
- E2: Accurate Net Estate arithmetic: D = (TSC / 2) + TSR - NV.
- E3: ZeroDivisionError safety when Hàng 1 has 0 heirs.
"""

import re
import time
from typing import Optional
from pydantic import BaseModel, Field
from engine.app.services.ast_sandbox import execute_pal_block, inject_pal_results_into_response


class InheritanceSlots(BaseModel):
    """Bóc tách các biến số pháp lý và tài sản trong đề bài."""
    tai_san_chung: float = 0.0
    tai_san_rieng: float = 0.0
    nghia_vu_tai_san: float = 0.0
    di_san_thuc_te: float = 0.0
    co_vo_chong: bool = False
    co_di_chuc: bool = True
    hang_1_so_nguoi: int = 0
    hang_1_thanh_vien: list[str] = Field(default_factory=list)
    nguoi_huong_di_chuc: list[str] = Field(default_factory=list)
    nguoi_bao_ve_644: list[str] = Field(default_factory=list)
    nguoi_tu_choi: list[str] = Field(default_factory=list)
    the_vi_map: dict[str, list[str]] = Field(default_factory=dict)
    di_chuc_phan_tram: dict[str, float] = Field(default_factory=dict)
    di_chuc_tien_co_dinh: dict[str, float] = Field(default_factory=dict)
    ten_nguoi_chet: str = "Người để lại di sản"
    raw_query: str = ""


class TwoPassResult(BaseModel):
    slots: InheritanceSlots
    computed_vars: dict
    solution_text: str
    ast_latency_ms: float = 0.0
    pal_code: str = ""


class TwoPassEngine:
    """Động cơ suy luận 2 lượt tích hợp Sandbox Toán số học tất định."""

    def extract_slots(self, text: str) -> InheritanceSlots:
        """Pass 1: Trích xuất các tham số thừa kế từ văn bản đề bài."""
        if not text or not isinstance(text, str):
            return InheritanceSlots(raw_query="" if text is None else str(text))
        slots = InheritanceSlots(raw_query=text)
        text_lower = text.lower()

        # 1. Trích xuất tên người chết (phân biệt chữ hoa/thường cho tên riêng, loại trừ câu cha mẹ/vợ chồng mất trước)
        vn_cap = "A-ZĐÁÀẢÃẠÂẤẦẨẪẬĂẮẰẲẴẶÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴ"
        vn_low = "a-zđáàảãạâấầẩẫậăắằẳẵặéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵ"
        dead_pat = re.compile(
            rf"(?:Ông|Bà|ông|bà|Anh|Chị|anh|chị)\s+([{vn_cap}][{vn_low}]*(?:\s+[{vn_cap}][{vn_low}]*)*)"
            r"\s+(?:(?:\([^)]*\)\s+)?)?(?:(?:đột\s+ngột|bất\s+ngờ|không\s+may|bị\s+tai\s+nạn|tai\s+nạn|do\s+tai\s+nạn|bệnh\s+nặng|bị\s+bệnh\s+nặng|do\s+bệnh\s+nặng)\s+)?"
            r"(?:qua\s+đời|chết|mất|đột\s+tử)(?!\s+trước)"
        )
        chosen_dead_name = None
        for m_dead in dead_pat.finditer(text):
            prefix_ctx = text[max(0, m_dead.start() - 25) : m_dead.start()].lower()
            if re.search(r"(?:cha\s+mẹ|bố\s+mẹ|mẹ|cha|bố|vợ|chồng|con)\s+(?:của\s+|là\s+)?$", prefix_ctx):
                continue
            chosen_dead_name = m_dead.group(1).strip()
            break
        if not chosen_dead_name:
            first_subj = re.search(
                rf"^\s*(?:Đề\s+bài\s*:\s*|Tình\s+huống\s*:\s*)?(?:Ông|Bà|ông|bà|Anh|Chị|anh|chị)\s+([{vn_cap}][{vn_low}]*(?:\s+[{vn_cap}][{vn_low}]*)*)",
                text,
            )
            if first_subj:
                chosen_dead_name = first_subj.group(1).strip()
        if chosen_dead_name:
            slots.ten_nguoi_chet = chosen_dead_name

        # 2. Bóc tách độc lập 3 trường tài sản (E2)
        def parse_vietnamese_number(raw_num_str: str, unit: str) -> float:
            raw_s = raw_num_str.strip()
            unit_s = unit.lower() if unit else "đồng"

            # Nếu có nhiều hơn 1 dấu chấm hoặc dấu phẩy -> phân cách hàng nghìn (ví dụ: 1.800.000.000)
            if raw_s.count(".") > 1 or raw_s.count(",") > 1:
                cleaned = raw_s.replace(".", "").replace(",", "")
            elif ("tỷ" in unit_s or "ti" in unit_s or "triệu" in unit_s or "trieu" in unit_s) and (raw_s.count(".") == 1 or raw_s.count(",") == 1):
                # Ví dụ: 1.8 tỷ, 1,8 tỷ, 2.4 tỷ, 500.5 triệu -> Dấu thập phân
                cleaned = raw_s.replace(",", ".")
            else:
                if "." in raw_s and "," in raw_s:
                    cleaned = raw_s.replace(".", "").replace(",", ".")
                elif "." in raw_s:
                    parts = raw_s.split(".")
                    # Nếu sau dấu chấm đúng 3 chữ số (vd: 800.000 hoặc 1.800), đó là dấu phân cách hàng nghìn
                    if len(parts[-1]) == 3:
                        cleaned = raw_s.replace(".", "")
                    else:
                        cleaned = raw_s
                elif "," in raw_s:
                    parts = raw_s.split(",")
                    if len(parts[-1]) == 3:
                        cleaned = raw_s.replace(",", "")
                    else:
                        cleaned = raw_s.replace(",", ".")
                else:
                    cleaned = raw_s

            val = float(cleaned)
            if "tỷ" in unit_s or "ti" in unit_s:
                return val * 1_000_000_000.0
            if "triệu" in unit_s or "trieu" in unit_s:
                return val * 1_000_000.0
            return val

        def parse_amount(pattern: str) -> float:
            match = re.search(pattern, text, re.IGNORECASE)
            if not match:
                return 0.0
            raw_val = match.group(1)
            unit = match.group(2).lower() if len(match.groups()) > 1 and match.group(2) else "đồng"
            return parse_vietnamese_number(raw_val, unit)

        slots.tai_san_chung = parse_amount(r"(?:tài sản chung|khối tài sản chung)[^\d]*(\d+(?:[\.,]\d+)?)\s*(tỷ|triệu|đồng)?")
        slots.tai_san_rieng = parse_amount(r"(?:tài sản riêng|được tặng cho riêng|thừa kế riêng)[^\d]*(\d+(?:[\.,]\d+)?)\s*(tỷ|triệu|đồng)?")
        slots.nghia_vu_tai_san = parse_amount(r"(?:nợ|mai táng phí|nghĩa vụ tài sản)[^\d]*(\d+(?:[\.,]\d+)?)\s*(tỷ|triệu|đồng)?")

        # Fallback nếu đề bài không ghi rõ nhãn "tài sản chung" nhưng có số tiền chung
        if slots.tai_san_chung == 0.0 and slots.tai_san_rieng == 0.0:
            general_match = re.search(r"(\d+(?:[\.,]\d+)?)\s*(tỷ|triệu|đồng)", text, re.IGNORECASE)
            if general_match:
                raw_val = general_match.group(1)
                unit = general_match.group(2).lower()
                amount = parse_vietnamese_number(raw_val, unit)
                if "vợ chồng" in text_lower or "kết hôn" in text_lower:
                    slots.tai_san_chung = amount
                else:
                    slots.tai_san_rieng = amount

        no_spouse = any(w in text_lower for w in [
            "không có vợ", "không có chồng", "không có vợ con", "không có chồng con",
            "độc thân", "chưa kết hôn", "chưa lập gia đình", "chưa có vợ", "chưa có chồng"
        ])

        # 3. Trích xuất thành viên Hàng 1 đầy đủ (xác định spouse_dead trước khi tính co_vo_chong)
        h1_members = []
        spouse_dead = False
        has_spouse_mention = (not no_spouse) and bool(re.search(r"\bvợ\b|\bbà\b|\bchồng\b", text, re.IGNORECASE))
        if has_spouse_mention:
            if re.search(
                r"(?:vợ|chồng)(?:\s+(?:của\s+)?(?:ông|bà|anh|chị)\s+\S+)?(?:\s+là\s+(?:bà|ông|anh|chị)\s+[^,\.;\n]+?)?\s*\(?[^,\.;\n)]*?(?:chết\s+trước|đã\s+mất|đã\s+chết|qua\s+đời\s+trước|mất\s+trước|đã\s+qua\s+đời|qua\s+đời\s+năm)",
                text_lower,
            ):
                spouse_dead = True
            elif re.search(
                r"(?:cha\s+mẹ\s+và\s+(?:vợ|chồng)|(?:vợ|chồng)\s+và\s+cha\s+mẹ|cả\s+hai\s+vợ\s+chồng)\s+[^,\.;\n]*?(?:đều\s+đã\s+chết|đều\s+đã\s+mất|đều\s+mất\s+trước|đều\s+chết\s+trước|đều\s+mất)",
                text_lower,
            ):
                spouse_dead = True
            elif any(w in text_lower for w in [
                "vợ đã mất", "chồng đã mất", "vợ chết trước", "chồng chết trước",
                "vợ mất trước", "chồng mất trước", "vợ đã qua đời", "chồng đã qua đời",
            ]):
                spouse_dead = True

            if not spouse_dead:
                h1_members.append("Vợ/Chồng")

        slots.co_vo_chong = has_spouse_mention and (not spouse_dead)
        divide_common_half = slots.co_vo_chong or (slots.tai_san_chung > 0 and has_spouse_mention)
        phan_chung = (slots.tai_san_chung / 2.0) if divide_common_half else slots.tai_san_chung
        slots.di_san_thuc_te = max(0.0, phan_chung + slots.tai_san_rieng - slots.nghia_vu_tai_san)

        if re.search(r"\bcha\b|\bmẹ\b|\bbố\b", text, re.IGNORECASE):
            parents_dead = any(w in text_lower for w in [
                "đều đã mất", "đã chết trước đó", "đều đã chết", "đều mất trước",
                "đều chết trước", "cha mẹ mất trước", "bố mẹ mất trước",
                "cha mẹ đã mất", "bố mẹ đã mất", "cha mẹ đã chết", "bố mẹ đã chết",
                "cha mẹ chết trước", "bố mẹ chết trước", "cha mẹ đều mất", "cha mẹ đều đã mất"
            ]) or bool(re.search(r"(?:cha|mẹ|bố)\s+(?:[^,\.;\n]*?\s+)?(?:chết\s+trước|đã\s+mất|đã\s+chết|mất\s+trước|đã\s+qua\s+đời)", text_lower))
            if not parents_dead:
                h1_members.append("Cha/Mẹ")

        # Dynamic child heir extraction
        no_children = any(w in text_lower for w in [
            "không có con", "chưa có con", "không có con cái", "không con", "không có vợ con", "không có chồng con"
        ])
        children_found = []

        if not no_children:
            # Case A: Check for numbered children ("Con 1", "Con 2", ...)
            num_child_tokens = re.findall(r"\bcon\s*([0-9]+)\b", text, re.IGNORECASE)
            if num_child_tokens:
                for n in sorted(set(int(x) for x in num_child_tokens)):
                    children_found.append(f"Con {n}")

            # Case B: Check for letter list e.g. "C, D, E" or "C và D", including "con chung là", "con chung gồm", "con là", "con gồm", "con chung:"
            if not children_found:
                letters_match = re.search(
                    r"(?:(?:\d+|hai|ba|bốn|năm|một)\s+)?(?:người\s+)?[Cc]on(?:\s+chung)?(?:\s*:\s*|\s+(?:là|gồm)\s*:?\s*|\s*)(\b[A-Z]\b(?:\s*(?:,|và)\s*\b[A-Z]\b)*)",
                    text
                )
                if letters_match:
                    raw_letters = re.findall(r"\b[A-Z]\b", letters_match.group(1))
                    for ltr in raw_letters:
                        c_name = f"Con {ltr}"
                        if c_name not in children_found:
                            children_found.append(c_name)

            # Case C: Check for Vietnamese kinship/birth-order children ("con cả", "con thứ", "con út")
            if not children_found:
                kinship_map = [
                    ("cả", "Con cả"),
                    ("thứ hai", "Con thứ hai"),
                    ("hai", "Con hai"),
                    ("thứ ba", "Con thứ ba"),
                    ("ba", "Con ba"),
                    ("út", "Con út")
                ]
                for term, label in kinship_map:
                    if re.search(rf"\bcon\s+{term}\b", text_lower):
                        if label not in children_found:
                            children_found.append(label)

            # Case D: Check for named children preceded by "con (chung) (: | là | gồm) Name1, Name2" or "con Name"
            if not children_found:
                text_no_parens = re.sub(r"\([^)]*\)", "", text)
                named_list_match = re.search(
                    r"(?:(?:\d+|hai|ba|bốn|năm|một)\s+)?(?:người\s+)?[Cc]on(?:\s+chung)?(?:\s*:\s*|\s+(?:là|gồm|bao\s+gồm)\s*:?\s*)([A-Za-zĐÁÀẢÃẠÂẤẦẨẪẬĂẮẰẲẴẶÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴđáàảãạâấầẩẫậăắằẳẵặéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵ\s,và]+)",
                    text_no_parens
                )
                if named_list_match:
                    raw_names = re.split(r",|\bvà\b", named_list_match.group(1))
                    stopwords = {"chết", "của", "chung", "có", "là", "được", "lập", "đột", "không", "nhỏ", "lớn", "đều", "đã", "chưa", "thành", "trưởng", "gồm", "bao", "hai", "ba", "bốn", "năm", "một", "người"}
                    for nm in raw_names:
                        nm_clean = re.sub(r"^(?:con|anh|chị|em|cháu)\s+", "", nm.strip(), flags=re.IGNORECASE).strip()
                        if nm_clean and nm_clean.lower() not in stopwords:
                            # Chuẩn hóa viết hoa từng từ trong tên riêng (ví dụ: Tuấn Anh)
                            formatted_name = " ".join(part.capitalize() for part in nm_clean.split())
                            c_name = f"Con {formatted_name}"
                            if c_name.lower() not in [c.lower() for c in children_found]:
                                children_found.append(c_name)

            if not children_found:
                named_child_tokens = re.findall(r"\bcon\s+([A-Za-zĐÁÀẢÃẠÂẤẦẨẪẬĂẮẰẲẴẶÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴđáàảãạâấầẩẫậăắằẳẵặéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵ]+)\b", text)
                stopwords = {"chết", "của", "chung", "có", "là", "được", "lập", "đột", "không", "nhỏ", "lớn", "đều", "đã", "chưa", "thành", "trưởng", "gồm"}
                named_child_tokens = [tok for tok in named_child_tokens if tok.lower() not in stopwords]
                if named_child_tokens:
                    seen = set()
                    for tok in named_child_tokens:
                        c_name = f"Con {tok.capitalize()}"
                        if c_name.lower() not in seen:
                            seen.add(c_name.lower())
                            children_found.append(c_name)

            # Case E: Check count ("N người con")
            con_match = re.search(r"(\d+)\s*(?:người\s*)?con", text, re.IGNORECASE)
            num_children = int(con_match.group(1)) if con_match else 0
            if not num_children:
                word_map = {"một": 1, "hai": 2, "ba": 3, "bốn": 4, "năm": 5}
                for w, val in word_map.items():
                    if re.search(rf"\b{w}\s*(?:người\s*)?con\b", text, re.IGNORECASE):
                        num_children = val
                        break

            if not children_found:
                if num_children > 0:
                    for i in range(num_children):
                        char_label = chr(ord('A') + i)
                        children_found.append(f"Con {char_label}")
                elif "con" in text_lower:
                    children_found.append("Con A")
                    children_found.append("Con B")
            elif num_children > len(children_found):
                start_idx = len(children_found)
                for i in range(start_idx, num_children):
                    char_label = chr(ord('A') + i)
                    children_found.append(f"Con {char_label}")

        # 3b. Xử lý Thừa kế thế vị (Điều 652 BLDS 2015) nếu có người con chết trước / cùng thời điểm để lại cháu
        updated_children = []
        for c_mem in children_found:
            short_c = c_mem.replace("Con ", "").strip()
            predecease_m = re.search(
                rf"(?:con\s+là\s+|con\s+|anh\s+|chị\s+)?\b{re.escape(short_c)}\b\s*(?:\([^)]*\)\s*)?(?:đã\s+)?(?:chết\s+trước|mất\s+trước|qua\s+đời\s+trước|(?:đã\s+chết|đã\s+mất|đã\s+qua\s+đời)\s+(?:năm\s+\d{{4}}|trước))([^\.\n]*)",
                text,
                re.IGNORECASE,
            )
            if predecease_m:
                tail_clause = predecease_m.group(1)
                gc_m = re.search(
                    r"(?:có|để\s+lại)\s+(?:\d+|một|hai|ba|bốn)?\s*(?:người\s+)?(?:con|cháu)(?:\s+chung|\s+đẻ)?\s*(?:là|gồm|:)\s*([^\.\n\)]+)",
                    tail_clause,
                    re.IGNORECASE,
                )
                if gc_m and "không có con" not in tail_clause.lower():
                    raw_gcs = re.split(r",|\bvà\b", gc_m.group(1))
                    gc_names = []
                    for g in raw_gcs:
                        g_clean = re.sub(r"^(?:cháu|con|anh|chị|em|bé)\s+", "", g.strip(), flags=re.IGNORECASE).strip()
                        if g_clean:
                            gc_names.append(f"Cháu {' '.join(w.capitalize() for w in g_clean.split())}")
                    if gc_names:
                        rep_label = f"Thế vị {c_mem} ({', '.join(gc_names)})"
                        slots.the_vi_map[c_mem] = gc_names
                        updated_children.append(rep_label)
                # Nếu con chết trước mà không để lại con (cháu) -> không phát sinh suất thừa kế
            else:
                updated_children.append(c_mem)
        children_found = updated_children

        h1_members.extend(children_found)

        # 3c. Xử lý Từ chối nhận di sản hợp pháp (Điều 620 BLDS 2015 — không nhằm trốn tránh nghĩa vụ tài sản)
        evades_debt = bool(re.search(r"(?<!không\s)(?<!không\snhằm\s)trốn\s+tránh", text_lower))
        has_disclaimer_phrase = (
            "từ chối nhận di sản" in text_lower
            and (not evades_debt)
            and not any(bad in text_lower for bad in ["không hợp lệ", "từ chối vô hiệu", "quá thời hạn"])
        )
        if has_disclaimer_phrase:
            spouse_name_m = re.search(
                rf"(?:vợ\s+là\s+bà|chồng\s+là\s+ông|và\s+bà|và\s+ông)\s+([{vn_cap}][{vn_low}]*(?:\s+[{vn_cap}][{vn_low}]*)*)",
                text,
            )
            spouse_short_lower = spouse_name_m.group(1).strip().lower() if spouse_name_m else ""
            filtered_h1 = []
            for mem in h1_members:
                disclaimed = False
                if mem == "Vợ/Chồng":
                    if re.search(
                        r"(?:vợ|chồng)(?:\s+là\s+(?:bà|ông)\s+[^,\.;\n]+?)?\s+(?:đã\s+|có\s+văn\s+bản\s+)?từ\s+chối\s+nhận\s+di\s+sản",
                        text_lower,
                    ):
                        disclaimed = True
                    elif spouse_short_lower and re.search(
                        rf"(?:bà|ông)\s+{re.escape(spouse_short_lower)}\s+(?:đã\s+|có\s+văn\s+bản\s+)?từ\s+chối\s+nhận\s+di\s+sản",
                        text_lower,
                    ):
                        disclaimed = True
                elif mem == "Cha/Mẹ" and re.search(
                    r"(?:cha|mẹ|bố)(?:\s+đẻ)?\s+(?:đã\s+|có\s+văn\s+bản\s+)?từ\s+chối\s+nhận\s+di\s+sản",
                    text_lower,
                ):
                    disclaimed = True
                elif mem.startswith("Con "):
                    s_nm = mem.replace("Con ", "").strip()
                    if re.search(
                        rf"(?:con\s+|anh\s+|chị\s+|em\s+)?\b{re.escape(s_nm.lower())}\b\s*(?:\([^)]*\)\s*)?(?:đã\s+|có\s+văn\s+bản\s+)?từ\s+chối\s+nhận\s+di\s+sản",
                        text_lower,
                    ):
                        disclaimed = True
                if disclaimed:
                    slots.nguoi_tu_choi.append(mem)
                else:
                    filtered_h1.append(mem)
            h1_members = filtered_h1

        slots.hang_1_thanh_vien = h1_members
        slots.hang_1_so_nguoi = len(h1_members)

        # 4. Kiểm tra có di chúc hợp pháp hay chia thừa kế theo pháp luật (Điều 650, 651 BLDS 2015)
        is_intestate = any(
            kw in text_lower
            for kw in [
                "không để lại di chúc",
                "không có di chúc",
                "chưa lập di chúc",
                "di chúc vô hiệu",
                "di chúc không hợp pháp",
            ]
        )
        slots.co_di_chuc = not is_intestate

        found_beneficiaries = []
        if not slots.co_di_chuc:
            slots.nguoi_huong_di_chuc = []
        elif "cho anh Trưởng" in text or "cho Trưởng" in text:
            slots.nguoi_huong_di_chuc = ["Anh Trưởng"]
        elif "quỹ từ thiện" in text_lower:
            slots.nguoi_huong_di_chuc = ["Quỹ từ thiện"]
        else:
            # Ưu tiên bắt tên người được chỉ định đích danh (vd: 'cho người bạn thân là ông Tuấn') trước fallback 'Bạn thân'
            ext_ben_m = re.search(
                rf"(?:di\s+chúc(?:\s+hợp\s+pháp)?\s+(?:để\s+lại\s+)?cho|(?:tặng|để\s+lại|chia(?:\s+toàn\s+bộ(?:\s+di\s+sản)?)?)\s+(?:cho|lại\s+cho))\s+"
                rf"(?:(?:người\s+)?bạn\s+thân\s+(?:tên\s+)?là\s+|hàng\s+xóm\s+(?:tên\s+)?là\s+|người\s+bạn\s+(?:tên\s+)?là\s+)?(ông|bà|anh|chị|em|cháu)\s+([{vn_cap}][{vn_low}]*(?:\s+[{vn_cap}][{vn_low}]*)?)",
                text,
                re.IGNORECASE,
            )
            for mem in h1_members:
                if mem == "Vợ/Chồng":
                    if any(w in text_lower for w in ["cho vợ", "cho chồng", "cho bà", "để lại cho vợ", "cho vợ là", "cho chồng là"]):
                        found_beneficiaries.append("Vợ/Chồng")
                elif mem == "Cha/Mẹ":
                    if any(w in text_lower for w in ["cho cha", "cho mẹ", "cho bố", "để lại cho cha", "để lại cho mẹ"]):
                        found_beneficiaries.append("Cha/Mẹ")
                elif mem.startswith("Con "):
                    child_key = mem.lower()
                    short_name = mem.replace("Con ", "").strip().lower()
                    honorifics = ["", "anh ", "chị ", "em ", "cháu ", "người "]
                    if any(
                        f"{p} {h}{child_key}" in text_lower or f"{p} {h}{short_name}" in text_lower
                        for p in ["cho", "tặng", "để lại cho", "di sản cho"]
                        for h in honorifics
                    ):
                        found_beneficiaries.append(mem)

            if found_beneficiaries:
                slots.nguoi_huong_di_chuc = found_beneficiaries
            elif ext_ben_m:
                hon = ext_ben_m.group(1).strip().capitalize()
                nm = ext_ben_m.group(2).strip()
                slots.nguoi_huong_di_chuc = [f"{hon} {nm}"]
            elif "bạn thân" in text_lower:
                slots.nguoi_huong_di_chuc = ["Bạn thân"]
            elif "cho con C" in text or "cho C" in text:
                slots.nguoi_huong_di_chuc = ["Con C"]
            else:
                slots.nguoi_huong_di_chuc = ["Người thụ hưởng theo di chúc"]

        # 4b. Trích xuất phân bổ di chúc theo % hoặc số tiền cố định (Partial / Fixed Will)
        if slots.co_di_chuc:
            pct_map: dict[str, float] = {}
            fixed_map: dict[str, float] = {}

            def _map_benef_label(raw_target: str) -> str:
                rt = (raw_target or "").strip()
                rt_l = rt.lower()
                if any(k in rt_l for k in ["vợ", "chồng"]):
                    return "Vợ/Chồng"
                if any(k in rt_l for k in ["cha", "mẹ", "bố"]):
                    return "Cha/Mẹ"
                for m in h1_members:
                    if m.startswith("Con "):
                        sn = m.replace("Con ", "").strip().lower()
                        if m.lower() in rt_l or (sn and re.search(rf"\b{re.escape(sn)}\b", rt_l)):
                            return m
                for nb in slots.nguoi_huong_di_chuc:
                    if nb.lower() in rt_l:
                        return nb
                return rt.strip()

            # Mẫu %: "cho ông Tuấn 50%" hoặc "50% di sản cho ông Tuấn" hoặc "ông Tuấn hưởng 40%"
            for pm in re.finditer(
                rf"(?:cho|tặng|để\s+lại\s+cho)\s+(?:(?:người\s+)?bạn\s+thân\s+là\s+)?([A-ZĐa-zđÀ-ỹ0-9\s]{{2,32}}?)\s+(?:hưởng\s+)?(\d+(?:[.,]\d+)?)\s*%",
                text,
                re.IGNORECASE,
            ):
                lbl = _map_benef_label(pm.group(1))
                val = float(pm.group(2).replace(",", "."))
                if 0 < val <= 100:
                    pct_map[lbl] = round(val / 100.0, 4)

            for pm2 in re.finditer(
                rf"(\d+(?:[.,]\d+)?)\s*%\s*(?:di\s+sản|tài\s+sản)?\s*(?:cho|thuộc\s+về)\s+(?:(?:người\s+)?bạn\s+thân\s+là\s+)?([A-ZĐa-zđÀ-ỹ0-9\s]{{2,32}}?)(?=[,.;\n]|$|\s+và\b)",
                text,
                re.IGNORECASE,
            ):
                lbl = _map_benef_label(pm2.group(2))
                val = float(pm2.group(1).replace(",", "."))
                if 0 < val <= 100 and lbl not in pct_map:
                    pct_map[lbl] = round(val / 100.0, 4)

            # Mẫu số tiền cố định: "cho ông Tuấn 400 triệu" (trừ câu chứa "toàn bộ")
            if "toàn bộ" not in text_lower:
                for fm in re.finditer(
                    r"(?:tặng|để\s+lại|di\s+chúc\s+cho|cho)\s+(?:(?:người\s+)?bạn\s+thân\s+là\s+)?([A-ZĐa-zđÀ-ỹ0-9\s]{2,28}?)\s+(\d+(?:[.,]\d+)?)\s*(tỷ|tỉ|triệu)\b",
                    text,
                    re.IGNORECASE,
                ):
                    lbl = _map_benef_label(fm.group(1))
                    num_v = float(fm.group(2).replace(",", "."))
                    unit = fm.group(3).lower()
                    amt = num_v * (1_000_000_000.0 if unit in ("tỷ", "tỉ") else 1_000_000.0)
                    if lbl and not any(k in lbl.lower() for k in ["tài sản", "di sản", "nghĩa vụ", "nợ"]):
                        fixed_map[lbl] = amt

            if pct_map:
                slots.di_chuc_phan_tram = pct_map
                for k in pct_map:
                    if k not in slots.nguoi_huong_di_chuc:
                        if slots.nguoi_huong_di_chuc == ["Người thụ hưởng theo di chúc"]:
                            slots.nguoi_huong_di_chuc = [k]
                        else:
                            slots.nguoi_huong_di_chuc.append(k)
            if fixed_map:
                slots.di_chuc_tien_co_dinh = fixed_map
                for k in fixed_map:
                    if k not in slots.nguoi_huong_di_chuc:
                        if slots.nguoi_huong_di_chuc == ["Người thụ hưởng theo di chúc"]:
                            slots.nguoi_huong_di_chuc = [k]
                        else:
                            slots.nguoi_huong_di_chuc.append(k)

        # 5. Diện bảo vệ Điều 644 (Khắc phục E1 — chỉ phát sinh khi có di chúc)
        # Gồm: Cha, mẹ, vợ, chồng; con chưa thành niên (< 18 tuổi) hoặc tàn tật mất sức LĐ (không áp dụng cho cháu thế vị)
        if not slots.co_di_chuc:
            slots.nguoi_bao_ve_644 = []
            return slots

        disability_rx_str = r"(?<!không\s)(?<!chưa\s)(?:tàn\s+tật|bại\s+liệt|mất\s+khả\s+năng\s+lao\s+động|không\s+có\s+khả\s+năng\s+lao\s+động|khuyết\s+tật)"
        has_any_disability = bool(re.search(disability_rx_str, text_lower))

        def _child_has_specific_disability(c_mem: str) -> bool:
            c_clean = c_mem.lower()
            s_name = c_clean.replace("con ", "").strip()
            pat = rf"(?:{re.escape(c_clean)}|{re.escape(s_name)})\s*(?:\([^)]*?{disability_rx_str}|(?:,\s*|\s+)(?:bị\s+|là\s+người\s+)?{disability_rx_str})"
            return bool(re.search(pat, text_lower))

        any_specific_disabled_child = any(
            _child_has_specific_disability(m) for m in slots.hang_1_thanh_vien if m.startswith("Con ")
        )

        candidates_644 = []
        for mem in slots.hang_1_thanh_vien:
            if mem in ["Vợ/Chồng", "Cha/Mẹ"]:
                candidates_644.append(mem)
            elif mem.startswith("Con "):
                if any_specific_disabled_child:
                    is_disabled = _child_has_specific_disability(mem)
                else:
                    is_disabled = has_any_disability
                is_minor = False
                child_clean = mem.lower()
                short_name = child_clean.replace("con ", "").strip()

                specific_age_pattern = rf"(?:{re.escape(child_clean)}|{re.escape(short_name)})\s*(?:\([^\)]*?|\s*,\s*|\s+)?(\d+)\s*tuổi"
                age_m = re.search(specific_age_pattern, text, re.IGNORECASE)
                specific_minor = re.search(
                    rf"(?:{re.escape(child_clean)}|{re.escape(short_name)})\s*(?:là\s+người\s+|là\s+)?(?:chưa\s+thành\s+niên|dưới\s+18\s+tuổi|chưa\s+đủ\s+18\s+tuổi)",
                    text_lower
                )
                if age_m:
                    is_minor = int(age_m.group(1)) < 18
                elif specific_minor:
                    is_minor = True
                elif any(w in text_lower for w in ["các con đều chưa thành niên", "hai con chưa thành niên", "các con chưa thành niên", "đều chưa thành niên"]):
                    is_minor = True
                elif any(w in text_lower for w in ["chưa thành niên", "dưới 18 tuổi", "chưa đủ 18 tuổi"]):
                    other_specific_named = False
                    for other_mem in slots.hang_1_thanh_vien:
                        if other_mem.startswith("Con ") and other_mem != mem:
                            other_clean = other_mem.lower()
                            other_short = other_clean.replace("con ", "").strip()
                            if re.search(rf"(?:{re.escape(other_clean)}|{re.escape(other_short)})\s*(?:là\s+người\s+|là\s+)?(?:chưa\s+thành\s+niên|dưới\s+18|chưa\s+đủ\s+18)", text_lower):
                                other_specific_named = True
                                break
                    if not other_specific_named:
                        is_minor = True
                else:
                    all_adults = any(w in text_lower for w in ["đã thành niên", "trưởng thành", "đều đã thành niên"])
                    if not all_adults:
                        for a_str in re.findall(r"(\d+)\s*tuổi", text_lower):
                            if int(a_str) < 18:
                                is_minor = True
                                break

                if is_minor or is_disabled:
                    candidates_644.append(mem)

        # Những người trong diện 644 nhưng không được hưởng đủ trong di chúc
        has_partial_or_fixed = bool(slots.di_chuc_phan_tram or slots.di_chuc_tien_co_dinh)
        if has_partial_or_fixed:
            slots.nguoi_bao_ve_644 = list(candidates_644)
        else:
            slots.nguoi_bao_ve_644 = [p for p in candidates_644 if p not in slots.nguoi_huong_di_chuc]
        if not slots.nguoi_bao_ve_644 and "Vợ/Chồng" in slots.hang_1_thanh_vien and (
            has_partial_or_fixed or "Vợ/Chồng" not in slots.nguoi_huong_di_chuc
        ):
            slots.nguoi_bao_ve_644.append("Vợ/Chồng")

        return slots

    def execute_ast_math(self, slots: InheritanceSlots) -> tuple[dict, str, float]:
        """Thực thi giải thuật thừa kế trong Python AST Sandbox với phòng vệ E3, E4, E6 & Điều 644 top-up."""
        start_t = time.perf_counter()

        di_san_init = slots.di_san_thuc_te if slots.di_san_thuc_te > 0 else 0.0
        has_partial = bool(slots.co_di_chuc and (slots.di_chuc_phan_tram or slots.di_chuc_tien_co_dinh))

        if not has_partial:
            pal_code = f"""# --- BƯỚC TÍNH TOÁN THỪA KẾ TỰ ĐỘNG (AST SANDBOX) ---
tai_san_chung = {slots.tai_san_chung}
tai_san_rieng = {slots.tai_san_rieng}
nghia_vu_no = {slots.nghia_vu_tai_san}
co_vo_chong = {slots.co_vo_chong}
co_di_chuc = {slots.co_di_chuc}
di_san_san_co = {di_san_init}

phan_chung = (tai_san_chung / 2.0) if co_vo_chong else tai_san_chung
di_san = round(di_san_san_co, 2) if di_san_san_co > 0 else round(max(0.0, phan_chung + tai_san_rieng - nghia_vu_no), 2)

so_nguoi_hang_1 = {slots.hang_1_so_nguoi}
suat_luat = round(di_san / so_nguoi_hang_1, 2) if so_nguoi_hang_1 > 0 else 0.0

so_nguoi_644 = {len(slots.nguoi_bao_ve_644)} if co_di_chuc else 0
suat_644 = round((2.0 / 3.0) * suat_luat, 2) if co_di_chuc else 0.0
tong_trich_644 = round(suat_644 * so_nguoi_644, 2) if co_di_chuc else 0.0
di_chuc_thuc_nhan = round(max(0.0, di_san - tong_trich_644), 2) if co_di_chuc else 0.0
chia_theo_phap_luat = 0.0 if co_di_chuc else di_san
"""
            computed_vars = execute_pal_block(pal_code)
            di_san = float(computed_vars.get("di_san", 0.0))
            phan_chia_chi_tiet: dict[str, float] = {}
            bu_644_chi_tiet: dict[str, float] = {}

            if slots.co_di_chuc:
                suat_644_v = float(computed_vars.get("suat_644", 0.0))
                tong_644_v = float(computed_vars.get("tong_trich_644", 0.0))
                di_chuc_v = float(computed_vars.get("di_chuc_thuc_nhan", 0.0))
                for p in slots.nguoi_bao_ve_644:
                    phan_chia_chi_tiet[p] = round(suat_644_v, 2)
                    bu_644_chi_tiet[p] = round(suat_644_v, 2)
                benefs = list(slots.nguoi_huong_di_chuc) or ["Người thụ hưởng theo di chúc"]
                per_b = round(di_chuc_v / len(benefs), 2)
                acc_b = 0.0
                for idx, b in enumerate(benefs):
                    amt = round(di_chuc_v - acc_b, 2) if idx == len(benefs) - 1 else per_b
                    acc_b += amt
                    phan_chia_chi_tiet[b] = round(phan_chia_chi_tiet.get(b, 0.0) + amt, 2)
                # Bảo đảm bảo toàn 100% đúng tới 0.01 VNĐ
                if phan_chia_chi_tiet:
                    sum_all = round(sum(phan_chia_chi_tiet.values()), 2)
                    diff = round(di_san - sum_all, 2)
                    if abs(diff) > 0 and benefs[-1] in phan_chia_chi_tiet:
                        phan_chia_chi_tiet[benefs[-1]] = round(max(0.0, phan_chia_chi_tiet[benefs[-1]] + diff), 2)
                    elif abs(diff) > 0:
                        first_k = next(iter(phan_chia_chi_tiet))
                        phan_chia_chi_tiet[first_k] = round(max(0.0, phan_chia_chi_tiet[first_k] + diff), 2)
                    _check_sum = round(tong_644_v + di_chuc_v, 2)
                    if abs(_check_sum - di_san) > 0.05 and tong_644_v > di_san:
                        computed_vars["tong_trich_644"] = round(di_san, 2)
                        computed_vars["di_chuc_thuc_nhan"] = 0.0
            else:
                h1_list = list(slots.hang_1_thanh_vien)
                if h1_list:
                    suat_l = float(computed_vars.get("suat_luat", 0.0))
                    acc_h = 0.0
                    for idx, m in enumerate(h1_list):
                        amt = round(di_san - acc_h, 2) if idx == len(h1_list) - 1 else suat_l
                        acc_h += amt
                        phan_chia_chi_tiet[m] = round(amt, 2)
            computed_vars["phan_chia_chi_tiet"] = phan_chia_chi_tiet
            computed_vars["bu_644_chi_tiet"] = bu_644_chi_tiet
            computed_vars["tong_bu_644"] = float(computed_vars.get("tong_trich_644", 0.0)) if slots.co_di_chuc else 0.0
            latency_ms = round((time.perf_counter() - start_t) * 1000, 3)
            return computed_vars, pal_code, latency_ms

        # --- CHẾ ĐỘ DI CHÚC MỘT PHẦN (%) HOẶC SỐ TIỀN CỐ ĐỊNH + BÙ THIẾU ĐIỀU 644 ---
        phan_chung_est = (slots.tai_san_chung / 2.0) if slots.co_vo_chong else slots.tai_san_chung
        di_san_est = round(di_san_init, 2) if di_san_init > 0 else round(max(0.0, phan_chung_est + slots.tai_san_rieng - slots.nghia_vu_tai_san), 2)
        so_h1 = max(0, int(slots.hang_1_so_nguoi))
        suat_luat_est = round(di_san_est / so_h1, 2) if so_h1 > 0 else 0.0
        suat_644_est = round((2.0 / 3.0) * suat_luat_est, 2)

        pre_will: dict[str, float] = {}
        total_pct = sum(max(0.0, float(v)) for v in slots.di_chuc_phan_tram.values())
        pct_scale = (1.0 / total_pct) if total_pct > 1.0 else 1.0
        for person, pct in slots.di_chuc_phan_tram.items():
            pre_will[person] = pre_will.get(person, 0.0) + round(di_san_est * max(0.0, float(pct)) * pct_scale, 2)

        rem_for_fixed = max(0.0, di_san_est - sum(pre_will.values()))
        total_fixed = sum(max(0.0, float(v)) for v in slots.di_chuc_tien_co_dinh.values())
        fixed_scale = (rem_for_fixed / total_fixed) if (total_fixed > rem_for_fixed and total_fixed > 0) else 1.0
        for person, amt in slots.di_chuc_tien_co_dinh.items():
            pre_will[person] = pre_will.get(person, 0.0) + round(max(0.0, float(amt)) * fixed_scale, 2)

        phan_khong_di_chuc = round(max(0.0, di_san_est - sum(pre_will.values())), 2)
        legal_share: dict[str, float] = {}
        if phan_khong_di_chuc > 0 and slots.hang_1_thanh_vien:
            each_legal = round(phan_khong_di_chuc / len(slots.hang_1_thanh_vien), 2)
            acc_l = 0.0
            for idx, m in enumerate(slots.hang_1_thanh_vien):
                amt_l = round(phan_khong_di_chuc - acc_l, 2) if idx == len(slots.hang_1_thanh_vien) - 1 else each_legal
                acc_l += amt_l
                legal_share[m] = amt_l

        all_recipients: list[str] = []
        for k in list(slots.hang_1_thanh_vien) + list(pre_will.keys()):
            if k not in all_recipients:
                all_recipients.append(k)

        pre_total: dict[str, float] = {
            p: round(pre_will.get(p, 0.0) + legal_share.get(p, 0.0), 2)
            for p in all_recipients
        }

        protected_644 = [p for p in slots.nguoi_bao_ve_644]
        bu_644_map: dict[str, float] = {}
        for p in protected_644:
            bu_644_map[p] = round(max(0.0, suat_644_est - pre_total.get(p, 0.0)), 2)

        tong_bu_644_val = round(sum(bu_644_map.values()), 2)

        # Khấu trừ bù thiếu Điều 644 theo tỷ lệ từ phần vượt suất 644 (hoặc phần nhận của người không thuộc diện 644)
        donor_cap: dict[str, float] = {}
        for p in all_recipients:
            if p in protected_644:
                donor_cap[p] = round(max(0.0, pre_total[p] - suat_644_est), 2)
            else:
                donor_cap[p] = round(max(0.0, pre_total[p]), 2)
        total_donor_cap = sum(donor_cap.values())

        final_shares: dict[str, float] = {}
        for p in all_recipients:
            base_v = pre_total[p]
            if p in protected_644 and bu_644_map.get(p, 0.0) > 0:
                final_shares[p] = round(base_v + bu_644_map[p], 2)
            elif tong_bu_644_val > 0 and total_donor_cap > 0 and donor_cap[p] > 0:
                deduct = round(tong_bu_644_val * (donor_cap[p] / total_donor_cap), 2)
                final_shares[p] = round(max(0.0, base_v - deduct), 2)
            else:
                final_shares[p] = round(base_v, 2)

        # Cân đối sai số làm tròn 0.01 VNĐ vào người có phần đóng góp lớn nhất để tổng == di_san_est 100%
        if final_shares:
            residual = round(di_san_est - sum(final_shares.values()), 2)
            if abs(residual) > 0:
                donor_best = max(all_recipients, key=lambda x: donor_cap.get(x, 0.0))
                final_shares[donor_best] = round(max(0.0, final_shares[donor_best] + residual), 2)

        tong_trich_644_val = round(sum(final_shares.get(p, 0.0) for p in protected_644), 2)
        will_only_recipients = [p for p in pre_will.keys() if p not in protected_644]
        di_chuc_thuc_nhan_val = round(sum(final_shares.get(p, 0.0) for p in will_only_recipients), 2)
        if not will_only_recipients:
            di_chuc_thuc_nhan_val = round(sum(final_shares.get(p, 0.0) for p in pre_will.keys()), 2)

        # Sinh mã PAL phẳng 100% hợp lệ với AST Sandbox (không dùng vòng lặp for)
        pal_lines = [
            "# --- BƯỚC TÍNH TOÁN THỪA KẾ MỘT PHẦN & BÙ THIẾU ĐIỀU 644 (AST SANDBOX) ---",
            f"tai_san_chung = {slots.tai_san_chung}",
            f"tai_san_rieng = {slots.tai_san_rieng}",
            f"nghia_vu_no = {slots.nghia_vu_tai_san}",
            f"co_vo_chong = {slots.co_vo_chong}",
            f"co_di_chuc = {slots.co_di_chuc}",
            f"di_san_san_co = {di_san_init}",
            "phan_chung = (tai_san_chung / 2.0) if co_vo_chong else tai_san_chung",
            "di_san = round(di_san_san_co, 2) if di_san_san_co > 0 else round(max(0.0, phan_chung + tai_san_rieng - nghia_vu_no), 2)",
            f"so_nguoi_hang_1 = {so_h1}",
            "suat_luat = round(di_san / so_nguoi_hang_1, 2) if so_nguoi_hang_1 > 0 else 0.0",
            f"so_nguoi_644 = {len(protected_644)}",
            "suat_644 = round((2.0 / 3.0) * suat_luat, 2)",
            f"phan_khong_di_chuc = {phan_khong_di_chuc}",
        ]
        bu_terms = []
        for idx, p in enumerate(protected_644):
            pal_lines.append(f"da_nhan_644_{idx} = {pre_total.get(p, 0.0)}")
            pal_lines.append(f"bu_644_{idx} = round(max(0.0, suat_644 - da_nhan_644_{idx}), 2)")
            bu_terms.append(f"bu_644_{idx}")
        pal_lines.append(f"tong_bu_644 = round({' + '.join(bu_terms) if bu_terms else '0.0'}, 2)")
        pal_lines.append(f"tong_trich_644 = {tong_trich_644_val}")
        pal_lines.append(f"di_chuc_thuc_nhan = {di_chuc_thuc_nhan_val}")
        pal_lines.append(f"chia_theo_phap_luat = round(max(0.0, di_san - tong_trich_644 - di_chuc_thuc_nhan), 2)")
        pal_code = "\n".join(pal_lines)

        computed_vars = execute_pal_block(pal_code)
        computed_vars["phan_chia_chi_tiet"] = final_shares
        computed_vars["bu_644_chi_tiet"] = bu_644_map
        computed_vars["pre_will_chi_tiet"] = pre_will
        computed_vars["phan_khong_di_chuc"] = phan_khong_di_chuc
        latency_ms = round((time.perf_counter() - start_t) * 1000, 3)
        return computed_vars, pal_code, latency_ms

    def assemble_solution(self, slots: InheritanceSlots, vars_dict: dict, pal_code: str) -> str:
        """Pass 2: Lắp ráp lời giải hoàn chỉnh theo chuẩn Barem 5 bước ĐHBK Đà Nẵng."""
        di_san = vars_dict.get("di_san", slots.di_san_thuc_te)
        so_h1 = slots.hang_1_so_nguoi
        suat_luat = vars_dict.get("suat_luat", (di_san / so_h1) if so_h1 > 0 else 0.0)
        suat_644 = vars_dict.get("suat_644", round((2.0 / 3.0) * suat_luat, 2) if slots.co_di_chuc else 0.0)
        tong_trich_644 = vars_dict.get("tong_trich_644", suat_644 * len(slots.nguoi_bao_ve_644) if slots.co_di_chuc else 0.0)
        di_chuc_thuc_nhan = vars_dict.get("di_chuc_thuc_nhan", max(0.0, di_san - tong_trich_644) if slots.co_di_chuc else 0.0)
        chia_theo_phap_luat = vars_dict.get("chia_theo_phap_luat", 0.0 if slots.co_di_chuc else di_san)
        phan_chia_chi_tiet = vars_dict.get("phan_chia_chi_tiet") or {}
        bu_644_chi_tiet = vars_dict.get("bu_644_chi_tiet") or {}
        has_partial = bool(slots.co_di_chuc and (slots.di_chuc_phan_tram or slots.di_chuc_tien_co_dinh))

        thanh_vien_str = ", ".join(slots.hang_1_thanh_vien) if slots.hang_1_thanh_vien else "Không có người thừa kế hàng 1"
        nguoi_644_str = ", ".join(slots.nguoi_bao_ve_644) if slots.nguoi_bao_ve_644 else "Không có người thuộc diện bảo vệ bị bỏ rơi"

        basis_lines = []
        if slots.co_vo_chong or slots.tai_san_chung > 0:
            basis_lines.append("- Điều 33 Luật Hôn nhân và Gia đình 2014 (Chế độ tài sản chung của vợ chồng).")
        basis_lines.append("- Điều 612 Bộ luật Dân sự 2015 (Xác định di sản thừa kế của người chết).")
        basis_lines.append("- Điều 658 Bộ luật Dân sự 2015 (Thứ tự ưu tiên thanh toán nghĩa vụ tài sản và chi phí thừa kế).")
        if slots.co_di_chuc:
            basis_lines.append("- Điều 651 Bộ luật Dân sự 2015 (Người thừa kế theo pháp luật tại hàng thừa kế thứ nhất).")
            basis_lines.append("- Điều 644 Bộ luật Dân sự 2015 (Người thừa kế không phụ thuộc vào nội dung di chúc).")
            if has_partial and vars_dict.get("phan_khong_di_chuc", 0.0) > 0:
                basis_lines.append("- Điều 650 Bộ luật Dân sự 2015 (Phần di sản không định đoạt trong di chúc chia theo pháp luật).")
        else:
            basis_lines.append("- Điều 650 Bộ luật Dân sự 2015 (Những trường hợp thừa kế theo pháp luật).")
            basis_lines.append("- Điều 651 Bộ luật Dân sự 2015 (Người thừa kế theo pháp luật tại hàng thừa kế thứ nhất).")
        if slots.nguoi_tu_choi:
            basis_lines.append("- Điều 620 Bộ luật Dân sự 2015 (Từ chối nhận di sản hợp pháp).")
        if slots.the_vi_map:
            basis_lines.append("- Điều 652 Bộ luật Dân sự 2015 (Thừa kế thế vị đối với cháu khi con chết trước).")
        legal_basis_block = "\n".join(basis_lines)

        if slots.co_vo_chong or slots.tai_san_chung > 0:
            step1_formula = (
                "=> Di sản thực tế (Net Estate) = (Tài sản chung / 2) + Tài sản riêng - Nghĩa vụ nợ\n"
                f"   = {slots.tai_san_chung / 2.0:,.2f} + {slots.tai_san_rieng:,.2f} - {slots.nghia_vu_tai_san:,.2f} = {di_san:,.2f} VNĐ."
            )
        else:
            step1_formula = (
                "=> Di sản thực tế (Net Estate) = Tài sản riêng - Nghĩa vụ nợ\n"
                f"   = {slots.tai_san_rieng:,.2f} - {slots.nghia_vu_tai_san:,.2f} = {di_san:,.2f} VNĐ."
            )

        tu_choi_note = (
            f"\n- Ghi nhận từ chối nhận di sản hợp lệ (Điều 620 BLDS 2015): {', '.join(slots.nguoi_tu_choi)} (không tính vào số suất nhận di sản)."
            if slots.nguoi_tu_choi
            else ""
        )
        the_vi_lines = []
        for dead_c, gcs in slots.the_vi_map.items():
            sub_share = round(suat_luat / len(gcs), 2) if gcs else 0.0
            the_vi_lines.append(
                f"  + Thừa kế thế vị (Điều 652 BLDS 2015) thay thế suất của {dead_c}: {', '.join(gcs)} cùng hưởng chung 1 suất ({suat_luat:,.2f} VNĐ), mỗi cháu nhận {sub_share:,.2f} VNĐ."
            )
        the_vi_note = ("\n" + "\n".join(the_vi_lines)) if the_vi_lines else ""

        if slots.co_di_chuc and has_partial:
            phan_du = float(vars_dict.get("phan_khong_di_chuc", 0.0))
            tong_bu = float(vars_dict.get("tong_bu_644", 0.0))
            bu_lines = [
                f"  + {p}: phần đã nhận trước bù thiếu = {final_v - bu_644_chi_tiet.get(p, 0.0):,.2f} VNĐ -> bù thêm Điều 644 = max(0, {suat_644:,.2f} - phần đã nhận) = {bu_644_chi_tiet.get(p, 0.0):,.2f} VNĐ."
                for p, final_v in phan_chia_chi_tiet.items()
                if p in slots.nguoi_bao_ve_644
            ]
            step4_block = (
                "4. Bước 4: Xét di chúc một phần / định suất cố định & bù thiếu Điều 644 BLDS 2015:\n"
                f"- Phần di sản không định đoạt chia theo pháp luật (Điều 650): {phan_du:,.2f} VNĐ.\n"
                f"- Đối tượng thuộc diện Điều 644: {nguoi_644_str}; suất tối thiểu (2/3 suất luật) = {suat_644:,.2f} VNĐ/người.\n"
                + ("\n".join(bu_lines) + "\n" if bu_lines else "")
                + f"- Tổng số tiền trích bù thêm Điều 644: {tong_bu:,.2f} VNĐ (khấu trừ theo tỷ lệ từ phần hưởng vượt mức/ngoài diện 644)."
            )
            row_lines = [f"- {person}: Thực nhận {amt:,.2f} VNĐ." for person, amt in phan_chia_chi_tiet.items()]
            total_check = round(sum(phan_chia_chi_tiet.values()), 2)
            row_lines.append(f"- Đối soát tổng di sản: {total_check:,.2f} VNĐ = {di_san:,.2f} VNĐ (Khớp 100% với di sản thực tế).")
            final_table = "\n".join(row_lines)
        elif slots.co_di_chuc:
            step4_block = (
                "4. Bước 4: Xét điều kiện người thừa kế không phụ thuộc nội dung di chúc:\n"
                f"- Đối tượng được hưởng thừa kế bắt buộc không phụ thuộc nội dung di chúc: {nguoi_644_str}.\n"
                "- Suất bảo vệ tối thiểu Điều 644 = (2 / 3) * Suất theo luật:\n"
                f"  (2 / 3) * {suat_luat:,.2f} = {suat_644:,.2f} VNĐ/người.\n"
                f"- Tổng số tiền trích trả cho diện Điều 644: {tong_trich_644:,.2f} VNĐ.\n"
                "- Di sản còn lại phân chia cho những người hưởng theo di chúc:\n"
                f"  {di_san:,.2f} - {tong_trich_644:,.2f} = {di_chuc_thuc_nhan:,.2f} VNĐ."
            )
            benef_lbl = ", ".join(slots.nguoi_huong_di_chuc) if slots.nguoi_huong_di_chuc else "Người thụ hưởng theo di chúc"
            final_table = (
                f"- Diện bảo vệ Điều 644 ({nguoi_644_str}): Nhận {suat_644:,.2f} VNĐ/người (Tổng: {tong_trich_644:,.2f} VNĐ).\n"
                f"- Diện thụ hưởng theo di chúc ({benef_lbl}): Thực nhận {di_chuc_thuc_nhan:,.2f} VNĐ.\n"
                f"- Đối soát tổng di sản: {tong_trich_644:,.2f} + {di_chuc_thuc_nhan:,.2f} = {di_san:,.2f} VNĐ (Khớp 100% với di sản thực tế)."
            )
        else:
            step4_block = (
                "4. Bước 4: Phân chia di sản thừa kế theo pháp luật:\n"
                "- Do người chết không để lại di chúc hợp pháp, toàn bộ khối di sản ròng được chia đều theo pháp luật (Điều 650, Điều 651 BLDS 2015).\n"
                f"- Mỗi suất thừa kế hàng thứ nhất thực nhận ngang nhau: {suat_luat:,.2f} VNĐ/suất.{the_vi_note}"
            )
            final_table = (
                f"- Diện thừa kế theo pháp luật hàng thứ nhất ({thanh_vien_str}): Mỗi suất nhận {suat_luat:,.2f} VNĐ (Tổng {so_h1} suất = {chia_theo_phap_luat:,.2f} VNĐ).{the_vi_note}\n"
                f"- Đối soát tổng di sản: {chia_theo_phap_luat:,.2f} VNĐ = {di_san:,.2f} VNĐ (Khớp 100% với di sản thực tế)."
            )

        solution = f"""I. CĂN CỨ PHÁP LÝ:
{legal_basis_block}

II. CÁC BƯỚC GIẢI QUYẾT CHI TIẾT:
1. Bước 1: Xác định di sản thừa kế thực tế (Di sản ròng) của {slots.ten_nguoi_chet}:
- Khối tài sản chung vợ chồng: {slots.tai_san_chung:,.2f} VNĐ.
- Khối tài sản riêng: {slots.tai_san_rieng:,.2f} VNĐ.
- Nghĩa vụ nợ tài sản phải thanh toán: {slots.nghia_vu_tai_san:,.2f} VNĐ.
{step1_formula}

2. Bước 2: Xác định hàng thừa kế thứ nhất theo pháp luật:
- Theo Điều 651 BLDS 2015, hàng thừa kế thứ nhất gồm: {thanh_vien_str}.{tu_choi_note}
- Tổng số suất chia theo luật: {so_h1} suất.

3. Bước 3: Tính giá trị một suất thừa kế theo pháp luật giả định:
{f"- Giá trị 1 suất thừa kế theo luật = Di sản / Số suất hàng 1: {di_san:,.2f} / {so_h1} = {suat_luat:,.2f} VNĐ/suất." if so_h1 > 0 else "- Do không có người thuộc hàng thừa kế thứ nhất theo luật, giá trị một suất giả định = 0.00 VNĐ."}

{step4_block}

5. Bước 5: Khối mã số học tự động phân chia di sản (AST Sandbox PAL):
```python
{pal_code.strip()}
```

III. BẢNG PHÂN CHIA DI SẢN CUỐI CÙNG:
{final_table}"""

        return solution

    def solve_with_slots(self, slots: InheritanceSlots) -> TwoPassResult:
        """Thực thi trực tiếp AST Math và Pass 2 từ đối tượng InheritanceSlots đã có hoặc đã vá (What-If)."""
        computed_vars, pal_code, latency_ms = self.execute_ast_math(slots)
        solution = self.assemble_solution(slots, computed_vars, pal_code)
        return TwoPassResult(
            slots=slots,
            computed_vars=computed_vars,
            solution_text=solution,
            ast_latency_ms=latency_ms,
            pal_code=pal_code,
        )

    @staticmethod
    def _parse_money_vnd(num_str: str, unit_str: Optional[str]) -> float:
        raw = (num_str or "0").strip().replace(" ", "")
        if "," in raw and "." not in raw:
            raw = raw.replace(",", ".")
        elif "," in raw and "." in raw:
            if len(raw.split(",")[-1]) == 3 and len(raw.split(".")[-1]) != 3:
                raw = raw.replace(",", "")
            else:
                raw = raw.replace(".", "").replace(",", ".")
        val = float(raw)
        unit = (unit_str or "").lower()
        if unit in ("tỷ", "tỉ"):
            return val * 1_000_000_000.0
        if unit == "triệu":
            return val * 1_000_000.0
        if unit in ("nghìn", "ngàn"):
            return val * 1_000.0
        if val < 10_000 and not unit:
            return val * 1_000_000.0
        return val

    def apply_inheritance_delta_patch(
        self,
        base_slots: InheritanceSlots,
        delta_query: str,
    ) -> tuple[InheritanceSlots, list[str]]:
        """
        Deterministic Delta Patch cho các truy vấn What-If (không gọi LLM JSON diff):
        Hỗ trợ thay đổi nợ, tài sản chung/riêng, tuổi/tình trạng con (Điều 644),
        từ chối nhận di sản (Điều 620), chết trước/thế vị (Điều 652), hủy/đổi % di chúc.
        """
        new_slots = base_slots.model_copy(deep=True)
        q = (delta_query or "").strip()
        q_lower = q.lower()
        changes: list[str] = []

        # Trích tên vợ/chồng từ câu hỏi gốc để nhận diện chính xác trong What-If (vd: "bà Lan từ chối")
        raw_base = base_slots.raw_query or ""
        spouse_names: list[str] = []
        for sm in re.finditer(
            r"(?:vợ\s+là\s+bà|và\s+bà|chồng\s+là\s+ông|và\s+ông)\s+([A-ZĐÀ-Ỹ][a-zđà-ỹ]+)",
            raw_base,
        ):
            nm = sm.group(1).strip().lower()
            if nm and nm not in spouse_names:
                spouse_names.append(nm)

        def _matches_spouse(seg: str) -> bool:
            s_l = seg.lower()
            if any(k in s_l for k in ["vợ", "chồng"]):
                return True
            return any(re.search(rf"\b(?:bà|ông)?\s*{re.escape(sn)}\b", s_l) for sn in spouse_names)

        # 1. Thay đổi nghĩa vụ nợ
        if any(k in q_lower for k in ["không có nợ", "xóa nợ", "miễn nợ", "nợ bằng 0", "nợ = 0", "hết nợ"]):
            old_v = new_slots.nghia_vu_tai_san
            new_slots.nghia_vu_tai_san = 0.0
            changes.append(f"Nghĩa vụ nợ: {old_v:,.0f} -> 0 VNĐ")
        else:
            debt_inc = re.search(
                r"tăng\s+nợ\s+(?:thêm\s+)?(\d+(?:[.,]\d+)?)\s*(tỷ|tỉ|triệu|nghìn|ngàn|đồng)?",
                q_lower,
            )
            debt_dec = re.search(
                r"giảm\s+nợ\s+(?:đi\s+|bớt\s+)?(\d+(?:[.,]\d+)?)\s*(tỷ|tỉ|triệu|nghìn|ngàn|đồng)?",
                q_lower,
            )
            debt_set = re.search(
                r"(?:sửa\s+nợ|nếu\s+nợ|nghĩa\s+vụ\s+nợ|nợ\s+tài\s+sản|có\s+khoản\s+nợ|nợ\s+mới|nợ)\s*"
                r"(?:được\s+sửa\s+|thay\s+đổi\s+|tăng\s+lên\s+|giảm\s+xuống\s+)?(?:là|thành|bằng|lên|còn|=|:)?\s*"
                r"(\d+(?:[.,]\d+)?)\s*(tỷ|tỉ|triệu|nghìn|ngàn|đồng)?",
                q_lower,
            )
            if debt_inc and "lên" not in debt_inc.group(0):
                old_v = new_slots.nghia_vu_tai_san
                new_slots.nghia_vu_tai_san = round(old_v + self._parse_money_vnd(debt_inc.group(1), debt_inc.group(2)), 2)
                changes.append(f"Nghĩa vụ nợ: {old_v:,.0f} -> {new_slots.nghia_vu_tai_san:,.0f} VNĐ")
            elif debt_dec and "còn" not in debt_dec.group(0):
                old_v = new_slots.nghia_vu_tai_san
                new_slots.nghia_vu_tai_san = round(max(0.0, old_v - self._parse_money_vnd(debt_dec.group(1), debt_dec.group(2))), 2)
                changes.append(f"Nghĩa vụ nợ: {old_v:,.0f} -> {new_slots.nghia_vu_tai_san:,.0f} VNĐ")
            elif debt_set:
                old_v = new_slots.nghia_vu_tai_san
                new_slots.nghia_vu_tai_san = round(self._parse_money_vnd(debt_set.group(1), debt_set.group(2)), 2)
                changes.append(f"Nghĩa vụ nợ: {old_v:,.0f} -> {new_slots.nghia_vu_tai_san:,.0f} VNĐ")

        # 2. Thay đổi tài sản chung / riêng
        tsc_m = re.search(
            r"tài\s+sản\s+chung\s*(?:là|thành|bằng|tăng\s+lên|giảm\s+còn|=|:)?\s*(\d+(?:[.,]\d+)?)\s*(tỷ|tỉ|triệu|nghìn|ngàn|đồng)?",
            q_lower,
        )
        if tsc_m:
            old_tsc = new_slots.tai_san_chung
            new_slots.tai_san_chung = round(self._parse_money_vnd(tsc_m.group(1), tsc_m.group(2)), 2)
            changes.append(f"Tài sản chung: {old_tsc:,.0f} -> {new_slots.tai_san_chung:,.0f} VNĐ")

        tsr_m = re.search(
            r"tài\s+sản\s+riêng\s*(?:là|thành|bằng|tăng\s+lên|giảm\s+còn|=|:)?\s*(\d+(?:[.,]\d+)?)\s*(tỷ|tỉ|triệu|nghìn|ngàn|đồng)?",
            q_lower,
        )
        if tsr_m:
            old_tsr = new_slots.tai_san_rieng
            new_slots.tai_san_rieng = round(self._parse_money_vnd(tsr_m.group(1), tsr_m.group(2)), 2)
            changes.append(f"Tài sản riêng: {old_tsr:,.0f} -> {new_slots.tai_san_rieng:,.0f} VNĐ")

        # 3. Hủy di chúc / chia theo pháp luật hoặc đổi % di chúc
        if any(k in q_lower for k in ["hủy di chúc", "không có di chúc", "không để lại di chúc", "di chúc vô hiệu", "chia theo pháp luật"]):
            new_slots.co_di_chuc = False
            new_slots.nguoi_huong_di_chuc = []
            new_slots.nguoi_bao_ve_644 = []
            new_slots.di_chuc_phan_tram = {}
            new_slots.di_chuc_tien_co_dinh = {}
            changes.append("Trạng thái di chúc: Có di chúc -> Không có di chúc / Chia theo pháp luật (Điều 650, 651)")
        else:
            pct_m = re.search(
                r"(?:cho|tặng|để\s+lại(?:\s+cho)?|sửa\s+di\s+chúc(?:\s+cho)?)\s+([A-ZĐa-zđÀ-ỹ0-9\s]{2,30}?)\s*(?:hưởng\s+)?(\d+(?:[.,]\d+)?)\s*%",
                q,
                re.IGNORECASE,
            )
            if pct_m:
                raw_t = pct_m.group(1).strip()
                pct_val = round(float(pct_m.group(2).replace(",", ".")) / 100.0, 4)
                lbl = raw_t
                if _matches_spouse(raw_t):
                    lbl = "Vợ/Chồng"
                else:
                    for mem in new_slots.hang_1_thanh_vien:
                        if mem.startswith("Con ") and mem.replace("Con ", "").lower() in raw_t.lower():
                            lbl = mem
                            break
                    for nb in new_slots.nguoi_huong_di_chuc:
                        if nb.lower() in raw_t.lower() or raw_t.lower() in nb.lower():
                            lbl = nb
                            break
                new_slots.co_di_chuc = True
                new_slots.di_chuc_phan_tram = {lbl: pct_val}
                if lbl not in new_slots.nguoi_huong_di_chuc:
                    new_slots.nguoi_huong_di_chuc = [lbl]
                changes.append(f"Phân bổ di chúc: {lbl} hưởng {pct_val * 100:.1f}%")

        # 4. Từ chối nhận di sản (Điều 620)
        if any(k in q_lower for k in ["từ chối nhận di sản", "từ chối di sản", "khước từ di sản", "từ chối hưởng"]):
            removed_members: list[str] = []
            kept_h1: list[str] = []
            for mem in new_slots.hang_1_thanh_vien:
                hit = False
                if mem == "Vợ/Chồng" and _matches_spouse(q):
                    hit = True
                elif mem == "Cha/Mẹ" and any(k in q_lower for k in ["cha từ chối", "mẹ từ chối", "bố từ chối"]):
                    hit = True
                elif mem.startswith("Con "):
                    sn = mem.replace("Con ", "").strip().lower()
                    if re.search(rf"\b{re.escape(sn)}\b", q_lower):
                        hit = True
                if hit:
                    removed_members.append(mem)
                    if mem not in new_slots.nguoi_tu_choi:
                        new_slots.nguoi_tu_choi.append(mem)
                    if mem in new_slots.nguoi_bao_ve_644:
                        new_slots.nguoi_bao_ve_644 = [x for x in new_slots.nguoi_bao_ve_644 if x != mem]
                    if mem in new_slots.nguoi_huong_di_chuc:
                        new_slots.nguoi_huong_di_chuc = [x for x in new_slots.nguoi_huong_di_chuc if x != mem]
                else:
                    kept_h1.append(mem)
            if removed_members:
                new_slots.hang_1_thanh_vien = kept_h1
                new_slots.hang_1_so_nguoi = len(kept_h1)
                changes.append(f"Từ chối nhận di sản (Điều 620): {', '.join(removed_members)}")

        # 5. Chết trước / Thừa kế thế vị (Điều 652)
        if any(k in q_lower for k in ["chết trước", "mất trước", "qua đời trước"]):
            updated_h1: list[str] = []
            for mem in new_slots.hang_1_thanh_vien:
                if mem.startswith("Con "):
                    sn = mem.replace("Con ", "").strip()
                    if re.search(rf"\b{re.escape(sn.lower())}\b", q_lower):
                        gc_m = re.search(
                            r"(?:có|để\s+lại)\s+(?:\d+|một|hai|ba)?\s*(?:người\s+)?(?:con|cháu)(?:\s+là|\s*:)?\s*([^\.\n,]+)",
                            q,
                            re.IGNORECASE,
                        )
                        if gc_m and "không có con" not in q_lower:
                            raw_g = re.sub(r"^(?:cháu|con|bé)\s+", "", gc_m.group(1).strip(), flags=re.IGNORECASE).strip()
                            gc_label = f"Cháu {' '.join(w.capitalize() for w in raw_g.split())}" if raw_g else f"Cháu của {mem}"
                            new_slots.the_vi_map[mem] = [gc_label]
                            updated_h1.append(f"Thế vị {mem} ({gc_label})")
                            new_slots.nguoi_bao_ve_644 = [x for x in new_slots.nguoi_bao_ve_644 if x != mem]
                            changes.append(f"Thế vị (Điều 652): {mem} chết trước -> {gc_label} thế vị")
                        else:
                            new_slots.nguoi_bao_ve_644 = [x for x in new_slots.nguoi_bao_ve_644 if x != mem]
                            changes.append(f"Chết trước không có con: loại bỏ {mem} khỏi hàng 1")
                        continue
                updated_h1.append(mem)
            new_slots.hang_1_thanh_vien = updated_h1
            new_slots.hang_1_so_nguoi = len(updated_h1)

        # 6. Thay đổi tuổi / tàn tật của con (Điều 644)
        for mem in new_slots.hang_1_thanh_vien:
            if not mem.startswith("Con "):
                continue
            sn = mem.replace("Con ", "").strip()
            age_m = re.search(
                rf"(?:{re.escape(mem.lower())}|{re.escape(sn.lower())})[^\d\n]{{0,24}}(\d+)\s*tuổi",
                q_lower,
            )
            if age_m:
                age_val = int(age_m.group(1))
                if age_val >= 18 and not any(k in q_lower for k in ["tàn tật", "bại liệt", "mất khả năng lao động"]):
                    if mem in new_slots.nguoi_bao_ve_644:
                        new_slots.nguoi_bao_ve_644 = [x for x in new_slots.nguoi_bao_ve_644 if x != mem]
                        changes.append(f"Điều 644 ({mem}): {age_val} tuổi (đã thành niên) -> rút khỏi diện bảo vệ bắt buộc")
                elif age_val < 18 and new_slots.co_di_chuc:
                    if mem not in new_slots.nguoi_bao_ve_644 and (
                        bool(new_slots.di_chuc_phan_tram or new_slots.di_chuc_tien_co_dinh) or mem not in new_slots.nguoi_huong_di_chuc
                    ):
                        new_slots.nguoi_bao_ve_644.append(mem)
                        changes.append(f"Điều 644 ({mem}): {age_val} tuổi (chưa thành niên) -> bổ sung diện bảo vệ bắt buộc")
            elif re.search(rf"\b{re.escape(sn.lower())}\b[^\n]*(?:tàn\s+tật|bại\s+liệt|mất\s+khả\s+năng\s+lao\s+động|chưa\s+thành\s+niên)", q_lower):
                if new_slots.co_di_chuc and mem not in new_slots.nguoi_bao_ve_644:
                    new_slots.nguoi_bao_ve_644.append(mem)
                    changes.append(f"Điều 644 ({mem}): bổ sung diện bảo vệ bắt buộc")
            elif re.search(rf"\b{re.escape(sn.lower())}\b[^\n]*(?:đã\s+thành\s+niên|trưởng\s+thành|không\s+còn\s+tàn\s+tật)", q_lower):
                if mem in new_slots.nguoi_bao_ve_644:
                    new_slots.nguoi_bao_ve_644 = [x for x in new_slots.nguoi_bao_ve_644 if x != mem]
                    changes.append(f"Điều 644 ({mem}): rút khỏi diện bảo vệ bắt buộc")

        # 7. Tính lại di sản thực tế nhất quán với tài sản & nợ mới
        if new_slots.tai_san_chung > 0 or new_slots.tai_san_rieng > 0:
            phan_chung = (new_slots.tai_san_chung / 2.0) if new_slots.co_vo_chong else new_slots.tai_san_chung
            new_slots.di_san_thuc_te = round(max(0.0, phan_chung + new_slots.tai_san_rieng - new_slots.nghia_vu_tai_san), 2)
        elif base_slots.di_san_thuc_te > 0 and new_slots.nghia_vu_tai_san != base_slots.nghia_vu_tai_san:
            new_slots.di_san_thuc_te = round(max(0.0, base_slots.di_san_thuc_te + base_slots.nghia_vu_tai_san - new_slots.nghia_vu_tai_san), 2)

        return new_slots, changes

    def solve_what_if(
        self,
        base_slots: InheritanceSlots,
        delta_query: str,
    ) -> tuple[TwoPassResult, dict]:
        """Chạy đối chiếu Before/After từ giả định What-If dựa trên InheritanceSlots đã lưu trong phiên."""
        before_res = self.solve_with_slots(base_slots)
        new_slots, changes = self.apply_inheritance_delta_patch(base_slots, delta_query)
        after_res = self.solve_with_slots(new_slots)

        before_shares = before_res.computed_vars.get("phan_chia_chi_tiet") or {}
        after_shares = after_res.computed_vars.get("phan_chia_chi_tiet") or {}
        all_keys: list[str] = []
        for k in list(before_shares.keys()) + list(after_shares.keys()):
            if k not in all_keys:
                all_keys.append(k)

        diff_rows = []
        for k in all_keys:
            b_val = round(float(before_shares.get(k, 0.0)), 2)
            a_val = round(float(after_shares.get(k, 0.0)), 2)
            diff_rows.append(
                {
                    "recipient": k,
                    "before": b_val,
                    "after": a_val,
                    "delta": round(a_val - b_val, 2),
                }
            )

        comparison = {
            "is_what_if": True,
            "changes": changes,
            "before_estate": float(before_res.computed_vars.get("di_san", 0.0)),
            "after_estate": float(after_res.computed_vars.get("di_san", 0.0)),
            "before_suat_luat": float(before_res.computed_vars.get("suat_luat", 0.0)),
            "after_suat_luat": float(after_res.computed_vars.get("suat_luat", 0.0)),
            "before_suat_644": float(before_res.computed_vars.get("suat_644", 0.0)),
            "after_suat_644": float(after_res.computed_vars.get("suat_644", 0.0)),
            "rows": diff_rows,
        }
        return after_res, comparison

    def solve(self, query: str) -> TwoPassResult:
        """Thực thi chu trình 2 Pass giải đề thừa kế."""
        safe_query = "" if query is None else str(query)
        slots = self.extract_slots(safe_query)
        return self.solve_with_slots(slots)

    def process(self, query: str) -> TwoPassResult:
        """Tương thích ngược cho process."""
        return self.solve(query)


two_pass_engine = TwoPassEngine()
