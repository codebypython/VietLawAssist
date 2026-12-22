"""Conservative proposition checking for the age conditions of Article 12 BLHS."""
from dataclasses import dataclass
from enum import Enum
import re
import unicodedata

from VietLawAssist_Cloud_V2.contracts.solver_models import CrimeSeverity
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import meets_minor_art12_conditions


class Verdict(str, Enum):
    TRUE = "ĐÚNG"
    FALSE = "SAI"
    UNKNOWN = "CHƯA ĐỦ CĂN CỨ"


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    explanation: str
    cite_penal_code: bool = True


@dataclass(frozen=True)
class Scope:
    ages: range
    universal: bool
    says_eligible: bool
    levels: tuple[str, ...]
    catalog: tuple[bool, ...]
    recognizes_exception: bool
    denies_exception: bool


_CLAUSE2 = (
    "Khoản 2 Điều 12 BLHS áp dụng cho người từ đủ 14 đến dưới 16 tuổi, "
    "với tội phạm rất nghiêm trọng hoặc đặc biệt nghiêm trọng thuộc danh mục của khoản này."
)
_CLAUSE1 = (
    "Khoản 1 Điều 12 BLHS quy định từ đủ 16 tuổi trở lên về mọi tội phạm, "
    "trừ những tội phạm mà Bộ luật này có quy định khác."
)
_TF_INSTRUCTION_LABEL = re.compile(
    r"(?:(?:nhan dinh|menh de)(?: sau)?(?: (?:la )?(?:dung hay sai|dung sai))?"
    r"|dung hay sai|dung sai)"
    r"(?: (?:va )?(?:giai thich|neu ly do))?"
)
_AGE = re.compile(
    r"^(?:(?P<all>moi|tat ca) )?(?:mot )?nguoi (?:"
    r"tu (?:du )?(?P<first>\d+) (?:tuoi )?den duoi (?P<last>\d+) tuoi|"
    r"tu du (?P<floor>\d+) tuoi tro len|duoi (?P<under>\d+) tuoi|"
    r"(?:dung )?(?P<one>\d+) tuoi)\b"
)
_PREDICATE = re.compile(
    r"\b(?P<all>deu )?(?P<verb>khong phai |khong |phai )?"
    r"chiu trach nhiem hinh su\b"
)
_LEVELS = ("less", "serious", "very", "extreme")
_SEVERITY = dict(zip(_LEVELS, (CrimeSeverity.LESS_SERIOUS, CrimeSeverity.SERIOUS,
                             CrimeSeverity.VERY_SERIOUS, CrimeSeverity.EXTREMELY_SERIOUS)))
_LEVEL_TEXT = {
    "it nghiem trong": "less",
    "nghiem trong": "serious",
    "rat nghiem trong": "very",
    "dac biet nghiem trong": "extreme",
}
_CATALOG = r"(?P<where>thuoc|ngoai) danh muc khoan 2 dieu 12(?: blhs(?: 2015)?)?"
_EXCEPT = "tru nhung toi pham ma bo luat nay co quy dinh khac"
_INTENT_GLOSS = re.compile(
    r"khoan 2 dieu 12(?: blhs(?: 2015)?)? chi ap dung voi toi pham co y"
)


def _words(raw: str) -> str:
    text = unicodedata.normalize("NFD", raw.casefold().replace("đ", "d"))
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\b(?:chiu )?tnhs\b", "chiu trach nhiem hinh su", " ".join(text.split()))


def _scope(statement: str) -> Scope | None:
    subject = _AGE.match(statement)
    if not subject:
        return None
    g = subject.groupdict()
    if g["first"]:
        low, high = int(g["first"]), int(g["last"])
    elif g["floor"]:
        low, high = int(g["floor"]), 151
    elif g["under"]:
        low, high = 0, int(g["under"])
    else:
        low = int(g["one"])
        high = low + 1
    if not 0 <= low < high <= 151:
        return None

    tail = statement[subject.end():].strip()
    predicate = _PREDICATE.search(tail)
    if not predicate:
        return None
    ahead = tail[:predicate.start()].strip()
    after = tail[predicate.end():].strip()
    if ahead and after:
        return None
    detail = ahead or after
    detail = re.sub(r"^(?:neu )?(?:ve |pham )?", "", detail)
    recognizes = detail.endswith(_EXCEPT)
    denies = detail.endswith("khong co ngoai le")
    if recognizes:
        detail = detail[:-len(_EXCEPT)].strip()
    elif denies:
        detail = detail[:-len("khong co ngoai le")].strip()

    catalog = (False, True)
    condition = re.search(r"\b"+_CATALOG+r"$", detail)
    if condition:
        catalog = (condition["where"] == "thuoc",)
        detail = detail[:condition.start()].strip()

    levels = _LEVELS
    if detail not in ("", "toi pham", "moi toi pham"):
        options = re.split(r" (?:hoac|va) ", detail)
        names = [re.sub(r"^toi (?:pham )?", "", name) for name in options]
        if any(name not in _LEVEL_TEXT for name in names):
            return None
        levels = tuple(_LEVEL_TEXT[name] for name in names)

    says_eligible = not (predicate["verb"] or "").startswith("khong")
    if (recognizes or denies) and (low < 16 or detail != "moi toi pham" or not says_eligible):
        return None
    return Scope(range(low, high), bool(g["all"] or predicate["all"] or high-low>1),
                 says_eligible, levels, catalog, recognizes, denies)


def _eligible(age: int, level: str, catalog: bool, exception_acknowledged: bool) -> bool | None:
    if age < 14:
        return False
    if age < 16:
        return meets_minor_art12_conditions(_SEVERITY[level], catalog)
    # Without the statutory qualification, do not resolve a particular exceptional offence.
    return True if exception_acknowledged else None


def _decide_scope(scope: Scope) -> Decision:
    if scope.denies_exception and min(scope.ages) >= 16 and scope.says_eligible:
        return Decision(Verdict.FALSE, _CLAUSE1)
    points = [(age, level, catalog, _eligible(age, level, catalog, scope.recognizes_exception))
              for age in scope.ages for level in scope.levels for catalog in scope.catalog]
    universal = scope.universal
    decided = {eligible for _,_,_,eligible in points}
    if decided == {scope.says_eligible}:
        if max(scope.ages)<14:
            return Decision(Verdict.TRUE, "Chưa đủ 14 tuổi nên chưa đạt ngưỡng tuổi tại Điều 12 BLHS.")
        return Decision(Verdict.TRUE, _CLAUSE1 if min(scope.ages)>=16 else _CLAUSE2)
    if decided == {not scope.says_eligible}:
        if max(scope.ages)<14:
            return Decision(Verdict.FALSE, "Người dưới 14 tuổi chưa đạt ngưỡng tuổi tại Điều 12 BLHS.")
        return Decision(Verdict.FALSE, _CLAUSE2+" Mức độ tội phạm được phân loại theo Điều 9 BLHS.")
    if universal:
        opposites = [p for p in points if p[3] is not None and p[3]!=scope.says_eligible]
        if opposites:
            age,level,catalog,_ = min(opposites,key=lambda p:(abs(p[0]-15),p[0],p[1],p[2]))
            if age<14:
                example = f"Phản chứng: người {age} tuổi chưa đạt ngưỡng tuổi theo Điều 12."
            elif age<16:
                level_text = {"less": "ít nghiêm trọng", "serious": "nghiêm trọng",
                              "very": "rất nghiêm trọng", "extreme": "đặc biệt nghiêm trọng"}[level]
                catalog_text = "thuộc danh mục" if catalog else "ngoài danh mục"
                fit = "đáp ứng" if meets_minor_art12_conditions(_SEVERITY[level], catalog) else "không đáp ứng"
                example = (f"Phản chứng theo giả thiết: người {age} tuổi phạm tội {level_text}, "
                           f"{catalog_text}, {fit} điều kiện tuổi tại khoản 2.")
            else:
                example = ""
            if example:
                return Decision(Verdict.FALSE, _CLAUSE2+" "+example)
    return Decision(Verdict.UNKNOWN, _CLAUSE2+" "+_CLAUSE1+
                    " Cần làm rõ tuổi tại thời điểm thực hiện hành vi, mức độ, danh mục và ngoại lệ còn thiếu.")


def assess_age_tf(raw: str) -> Decision | None:
    # Match only an instruction label before the colon. Keep the proposition
    # verbatim so negation and semicolon-delimited scopes are assessed as written.
    label, separator, proposition = raw.partition(":")
    if separator and _TF_INSTRUCTION_LABEL.fullmatch(_words(label)):
        raw = proposition
    text = _words(raw)
    article_12 = re.search(r"\bdieu 12 (?:blhs|bo luat hinh su)\b", text)
    age_liability = "tuoi" in text and re.search(r"\b(?:trach nhiem hinh su|truy cuu hinh su)\b", text)
    if not (article_12 or age_liability or _INTENT_GLOSS.search(text)):
        return None
    non_penal = re.search(
        r"\bdieu 12 (?:cua |tai |thuoc )?(?!bo luat hinh su\b|blhs\b)"
        r"(?:hien phap|blds|bltths|blld|bo luat|luat|nghi dinh|nghi quyet|thong tu)\b", text
    )
    if non_penal:
        return Decision(Verdict.UNKNOWN,
                        "Cần làm rõ phạm vi viện dẫn. Điều 12 của văn bản đã nêu cần được xác định riêng "
                        "trước khi dùng làm căn cứ về tuổi chịu trách nhiệm hình sự.",
                        cite_penal_code=False)
    statement = re.sub(r"^(?:dung hay sai|dung sai|nhan dinh) ", "", text)
    if _INTENT_GLOSS.fullmatch(statement):
        return Decision(Verdict.FALSE,_CLAUSE2+
                        " Khoản này không đặt yếu tố lỗi cố ý làm điều kiện chung. Yếu tố lỗi của từng tội danh xét riêng.")
    clauses = [re.sub(r"^va\s+", "", _words(clause)) for clause in raw.split(";")]
    clauses[0] = re.sub(r"^(?:dung hay sai|dung sai|nhan dinh) ", "", clauses[0])
    outer_negation = bool(re.match(r"^khong phai (?=moi |tat ca )", clauses[0]))
    if outer_negation and len(clauses)==1:
        clauses[0] = clauses[0][len("khong phai "):]
    if outer_negation and len(clauses)>1:
        return Decision(Verdict.UNKNOWN, "Cần làm rõ phạm vi phủ định trước khi đối chiếu Điều 12 BLHS.")
    results=[]
    for clause in clauses:
        scope=_scope(clause)
        if scope is None:
            return Decision(Verdict.UNKNOWN, _CLAUSE2+" "+_CLAUSE1+
                            " Cần làm rõ phạm vi phủ định và dữ kiện tuổi, mức độ, danh mục còn thiếu.")
        results.append(_decide_scope(scope))
    verdict=(Verdict.FALSE if any(item.verdict==Verdict.FALSE for item in results) else
             Verdict.UNKNOWN if any(item.verdict==Verdict.UNKNOWN for item in results) else Verdict.TRUE)
    if outer_negation and verdict!=Verdict.UNKNOWN:
        verdict=Verdict.TRUE if verdict==Verdict.FALSE else Verdict.FALSE
    return Decision(verdict, "\n\n".join(item.explanation for item in results))
