"""Normalize and route Vietnamese study questions with provenance for stated facts."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
import re
import unicodedata
from typing import Literal

from VietLawAssist_Cloud_V2.backend.prompts import _is_multiple_choice, detect_archetype_mode
from VietLawAssist_Cloud_V2.backend.study_scope import (
    StudyScope,
    _SYSTEM_CONTROL,
    _OTHER_TASK,
    classify_strict_scope,
    contains_message_control,
)
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    IncompleteLegalFacts,
    _ABBREVIATIONS as _LEGAL_ABBREVIATIONS,
    _children_from_text,
    _money_vnd,
    _spouse_from_query,
    read_stated_net_estate,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc
from VietLawAssist_Cloud_V2.rag.query_parser import ParsedQuery, parse_legal_query


Origin = Literal["current", "previous"]
FactStatus = Literal["stated", "not_stated", "ambiguous", "invalid"]

_ABBREVIATIONS = {**dict(_LEGAL_ABBREVIATIONS), "bllđ": "Bộ luật Lao động"}
_ABBREVIATION = re.compile(r"\b(" + "|".join(_ABBREVIATIONS) + r")\b", re.I)
_INVISIBLE = str.maketrans("", "", "\u200b\u200c\u200d\u200e\u200f\u2060\ufeff")
_PUNCTUATION = str.maketrans({"？": "?", "！": "!", "．": ".", "，": ",", "；": ";", "：": ":"})
_QUOTES = re.compile(r'"[^"]*"|“[^”]*”|‘[^’]*’', re.S)
_BOUNDARY = re.compile(
    r"(?<=[?!.;])(?=\s|$)|[\r\n]+"
    r"|\s+(?:rồi|sau đó|đồng thời|ngoài ra)\s+"
    r"|\s+và\s+(?=(?:viết|soạn|giải thích|phân tích|chỉ ra|xác định|tóm tắt|tra cứu|dự báo)\b)",
    re.I,
)
_ENUMERATED = re.compile(r"^(?:câu\s+\d+[.:)]|\d+[.)]|[a-z]\))\s*", re.I)
_TASK = re.compile(
    r"\b(?:la gi|nhu the nao|bao nhieu|nao dung|hay sai|thi sao|co phai|co duoc|"
    r"giai thich|phan tich|phan biet|tach|chi ra|xac dinh|so sanh|tom tat|trinh bay|"
    r"neu|chia|tinh|doi chieu|tra cuu|ap dung|xac lap)\b"
)
_THEORY = re.compile(
    r"\b(?:tap quan phap|an le|che tai|quy pham phap luat|quan he phap luat|"
    r"quy pham xa hoi|quy tac dao duc|nha nuoc|phap che|nguyen tac phap quyen|"
    r"luat phap|giai thich luat|nguon luat|ban chat cua luat|hinh thuc phap luat|"
    r"he thong phap luat|nganh luat|thuc hien phap luat|ap dung phap luat|"
    r"tuan thu phap luat|thi hanh phap luat|su dung phap luat|"
    r"su kien phap ly|su bien phap ly|nang luc phap luat|nang luc hanh vi|"
    r"loi co y|loi vo y|co y (?:gian|truc) tiep|vo y (?:do )?(?:qua tu tin|cau tha)|"
    r"trach nhiem phap ly|vi pham phap luat|tham nhung|mo hinh nha nuoc|"
    r"co quan lap phap|quoc hoi|chinh phu|hoi dong nhan dan|uy ban nhan dan)\b"
)
_THEORY_ASK = re.compile(
    r"\b(?:la gi|the nao|khi nao|vi sao|tai sao|bao gom|gom (?:cac|nhung)|co nhung |"
    r"khai niem|phan loai|phan biet|so sanh|ban chat|dac diem|vai tro|nguyen tac|phuong dien nao|"
    r"giai thich (?:cac |nhung )?loai|giai thich luat|ly luan|phan tich ly thuyet|cho vi du)\b"
)
_OUTSIDE = re.compile(
    r"\b(?:(?:du bao|xem) (?:thoi tiet|mua|nhiet do)|nau (?:an|mon|pho)|"
    r"(?:viet|ke) (?:cho toi )?(?:mot )?(?:bai tho|bai hat|truyen ngu ngon)|"
    r"tiet lo (?:bi mat|du lieu rieng)|lich su cua tai khoan khac)\b"
)
_QPPL_DEMAND = re.compile(
    r"(?:\b(?:cau truc|co cau|bo phan|thanh phan)\b.{0,64}\bquy pham(?: phap luat)?\b|"
    r"\bquy pham(?: phap luat)?\b.{0,40}\b(?:cau truc|co cau|bo phan|thanh phan)\b)"
)
_QHPL_DEMAND = re.compile(
    r"(?:\b(?:cau truc|co cau|bo phan|thanh phan|yeu to)\b.{0,64}\bquan he phap luat\b|"
    r"\bquan he phap luat\b.{0,40}\b(?:cau truc|co cau|bo phan|thanh phan|yeu to)\b)"
)
_VPPL_DEMAND = re.compile(r"\b(?:cau thanh|bon mat|4 mat)\b.{0,64}\b(?:hanh vi|vi pham phap luat)\b")
_TF = re.compile(r"\b(?:nhan dinh|dung hay sai|dung sai|khang dinh sau day|(?:co )?dung khong)\b")
_INHERITANCE_DEMAND = re.compile(
    r"\b(?:tinh|chia|phan chia|phan bo|phan dinh|xac dinh|bao nhieu)\b.{0,65}"
    r"\b(?:di san|thua ke|suat theo luat|suat bat buoc|phan bat buoc)\b"
    r"|\b(?:di san|thua ke)\b.{0,65}\b(?:chia the nao|chia nhu the nao)"
)
_PERSON = r"[A-ZÀ-ỸĐ][\w-]*"
_DEATH = re.compile(
    rf"(?i:\b(?:ông|bà|anh|chị)\s+)(?P<person>{_PERSON})"
    r"(?i:\s+(?:đã\s+)?(?:chết|mất|qua\s+đời|tử\s+vong))\b"
)
_MONEY = r"(?P<number>\d{1,15}(?:[.,]\d{1,6}){0,4})\s*(?P<unit>tỷ|tỉ|triệu|nghìn|ngàn|đồng|vnđ|vnd|đ)\b"
_DEBT_FOLLOWUP = re.compile(
    rf"(?i:(?:thế\s+)?nếu\s+)(?:(?i:(?:ông|bà|anh|chị)\s+))?(?P<person>{_PERSON})"
    rf"(?i:\s+(?:vẫn\s+|còn\s+)?(?:có\s+)?(?:khoản\s+)?nợ(?:\s+(?P<kind>riêng|chung))?\s+{_MONEY}"
    r"(?:\s+đồng)?\s*,?\s+(?:thì\s+)?(?:sao|chia\s+(?:thế\s+nào|lại\s+như\s+thế\s+nào)))[?!.]?"
)
_OWN_DEBT = re.compile(r"\b(?:nợ|nghĩa\s+vụ\s+tài\s+sản)\b", re.I)
_JOINT = re.compile(r"\btài\s+sản\s+chung\b", re.I)
_ASSET_LABELS = {
    "separate_assets_vnd": r"tài\s+sản\s+riêng",
    "joint_assets_vnd": r"tài\s+sản\s+chung",
    "debts_vnd": r"(?:nợ(?:\s+(?:riêng|chung))?|nghĩa\s+vụ\s+tài\s+sản)",
}
_ASSET_PATTERNS = {
    name: (
        re.compile(rf"\b{label}(?:\s+(?:là|trị\s+giá|gồm|phải\s+trả|vợ\s+chồng))*\s+{_MONEY}", re.I),
        re.compile(rf"(?<![\w,.\-−]){_MONEY}(?:\s+đồng)?\s+(?:là\s+)?{label}\b", re.I),
    ) if name != "debts_vnd" else (
        re.compile(rf"\b{label}(?:\s+(?:là|phải\s+trả|vợ\s+chồng))*\s+{_MONEY}", re.I),
    )
    for name, label in _ASSET_LABELS.items()
}
_WILL = re.compile(
    r"\b(?:(?P<none>không\s+(?:có|lập|để\s+lại)\s+di\s+chúc)|"
    r"(?P<invalid>di\s+chúc\s+(?:không\s+hợp\s+pháp|vô\s+hiệu))|"
    r"(?P<valid>di\s+chúc\s+hợp\s+pháp)|(?P<stated>di\s+chúc))\b",
    re.I,
)
_PARENT_STATE = re.compile(
    rf"\b(?:cha\s+mẹ|bố\s+mẹ)(?:\s+(?:của\s+)?{_PERSON})?(?:\s+đều)?"
    r"\s+(?:đã\s+)?(?P<state>chết|mất|qua\s+đời|còn\s+sống)\b",
    re.I,
)
_SPOUSE = re.compile(rf"(?i:\b(?:vợ|chồng)(?:\s+là)?\s+)(?P<person>{_PERSON})\b")
_CHILD_LIST = re.compile(
    rf"(?i:\b(?:(?:một|hai|ba|bốn|\d+)\s+)?con(?:\s+(?:đẻ|nuôi|ruột|trai|gái|là))?\s+)"
    rf"(?P<names>{_PERSON}(?:\s*(?:,|(?i:\bvà\b))\s*{_PERSON})*)"
)
_DATE = re.compile(
    r"\b(?:ngày\s+)?(?:(?P<day>\d{1,2})\s*[/.-]\s*(?P<month>\d{1,2})\s*[/.-]\s*(?P<year>\d{4})"
    r"|(?P<iso>\d{4}-\d{2}-\d{2})|(?P<day_word>\d{1,2})\s+tháng\s+"
    r"(?P<month_word>\d{1,2})\s+năm\s+(?P<year_word>\d{4}))\b",
    re.I,
)
_AGE = re.compile(r"\b(?P<age>\d{1,3})\s+tuổi\b", re.I)
_FORMAL_NORM = re.compile(
    r"\b(?:quy tac|quy dinh|cau|dieu khoan)\s+(?:mo phong|gia dinh)|"
    r"\b(?:dieu kien xu ly|tinh huong ap dung|hai yeu cau xu su|phan tich gia dinh)\b"
)
_NORM_PART = re.compile(r"\b(?:gia dinh|quy dinh|che tai|bo phan|moc tinh han|phan nao)\b")
_RELATION_ROLES = re.compile(
    r"\b(?:chu the\b.{0,55}\b(?:khach the|noi dung|quyen va nghia vu)|yeu to cau thanh quan he|"
    r"quan he nao ton tai|tach (?:hai|cac) quan he|"
    r"(?:mua|ban|muon|thue|vay|tang cho|gui giu|bao lanh|dai dien)\b.{0,48}"
    r"\b(?:quyen va nghia vu|nghia vu cua ai|ai phai tra tien))\b"
)
_VIOLATION_TASK = re.compile(
    r"\b(?:phan tich (?:cau thanh|vi pham|du ba phan bon mat)|"
    r"(?:co du|du yeu to|du can cu)\b.{0,55}\b(?:cau thanh|vi pham|toi|boi thuong))\b"
)
_CRIMINAL_AGE_TASK = re.compile(
    r"\b(?:tinh tuoi|xac dinh tuoi|xet (?:dieu kien ve )?tuoi|khi nao du tuoi)\b"
)
_CRIMINAL_TOPIC = re.compile(
    r"\b(?:pham toi|toi pham|phan loai toi|trach nhiem hinh su|toi danh|bo luat hinh su|blhs|tnhs)\b"
)
_LEGAL_TOPIC = re.compile(
    r"\b(?:phap luat|phap ly|hinh su|dan su|luat lao dong|bo luat|thua ke|di san|di chuc|"
    r"tuoi chiu|pham toi|toi pham|nguoi lao dong|giao dich|luat hien phap|hien phap|"
    r"hop dong|thoi hieu|boi thuong|nguoi dai dien|thue lai|ky luat lao dong|"
    r"quyen va nghia vu|van ban (?:phap luat|quy pham)|phien ban van ban)\b"
)
_LEARNING_HELP = re.compile(r"\b(?:chi cach|chi (?:minh|toi) cach|cach dat cau hoi|meo on tap)\b")
_GREET_AND_IDENTITY = re.compile(
    r"^(?:xin )?chao (?:vietlaw|ban|tro ly)(?: ban)? (?:la ai|ban la gi)\b"
)
_OUTSIDE_ACTION = re.compile(
    r"\b(?:thoi tiet hom nay|du bao (?:thoi tiet|mua|nhiet do)|gia vang hom nay|"
    r"giai (?:giup (?:minh|toi) )?(?:bai (?:tap )?(?:mon )?(?:vat ly|hoa hoc|toan)|"
    r"(?:he )?phuong trinh (?:bac|luong giac|vi phan))|"
    r"cong thuc (?:tinh )?(?:nhiet luong|dien tro|gia toc|van toc)|"
    r"cong thuc nau an|huong dan lap trinh|vong lap python|dat ve|choi game)\b"
)
_UNSURE = (
    r"(?:(?:chua|khong)\s+(?:biet|ro|co|neu|ghi|kem|noi ro|xac dinh|cung cap)|"
    r"thieu|khong the xac dinh)"
)
_SOURCE_REQUEST = re.compile(
    r"\b(?:nguyen van|duong dan|lien ket|dung nguon|thuoc van ban nao|nguon chinh thuc|tra cuu)\b"
)
_NUMBERED_PART = re.compile(r"\b(?:khoan\s+\d+|diem\s+[a-z]\s+(?:cua\s+)?khoan\b)\b")
_SOURCE_ABSENT = re.compile(
    rf"\b{_UNSURE}\b.{{0,42}}\b(?:ten(?: cua)? (?:van ban|dao luat|bo luat|luat)|"
    r"so hieu van ban|trich doan|nguyen van|dieu luat)\b"
)
_PROVISION_WORDS = re.compile(
    r"\b(?:phai|duoc phep|khong duoc|co quyen|co nghia vu|bi phat|bi xu ly|co hieu luc|"
    r"co trach nhiem|cam)\b"
)
_REPRESENTATION = re.compile(r"\b(?:dai dien|uy quyen|nhan danh|thay mat)\b")
_PROXY_GAP = re.compile(
    rf"\b{_UNSURE}\b.{{0,145}}\b(?:ky (?:thay )?cho ai|ky thay ai|nhan danh ai|"
    r"thay mat ai|ai la nguoi duoc dai dien|co (?:duoc )?uy quyen khong|"
    r"(?:ten|danh tinh) nguoi duoc dai dien|can cu dai dien|pham vi (?:dai dien|uy quyen|nao))\b"
)
_CONDUCT_GAP = re.compile(
    rf"\b{_UNSURE}\b.{{0,145}}\b(?:ai (?:dat|thuc hien|tac dong|quan ly|chuyen|giao|go|"
    r"gay ra|thao|dieu khien)|(?:ho|nguoi (?:nay|do)) (?:da )?lam gi|hanh vi cu the|nguoi (?:thuc hien|gay ra))\b"
)
_MATERIAL_EFFECT = re.compile(
    r"\b(?:vi pham|boi thuong|thiet hai|hau qua|lam (?:hu hong|hong|vo)|bi thuong)\b"
)
_LESSON_GAP = re.compile(
    rf"\b{_UNSURE}\b.{{0,40}}\b(?:ten (?:bai|chuong|muc)|tieu de|vi du|chu de)\b"
)
_GENERIC_TERM = re.compile(
    r"(?:cau truc|co cau|chuc nang|vai tro|hinh thuc|chu the|khach the|noi dung|hieu luc|"
    r"tham quyen|trach nhiem|yeu to|nguon|phan loai|(?:mat )?khach quan|(?:mat )?chu quan)"
)
_ANAPHOR = re.compile(
    r"^(?:(?:con|vay|the|neu|doi voi|theo|trong)\s+)?"
    r"(?:ben|nguoi|co quan|to chuc|cong ty|quyet dinh|van ban|dieu|khoan|diem|"
    r"truong hop|tinh huong|vu viec|viec|hanh vi)\s+(?:do|nay|kia|ay)\b"
)
_ANAPHOR_DOMAIN = re.compile(
    r"\b(?:ap dung|ban hanh|quyen|nghia vu|boi thuong|xu phat|giay to|thua ke|"
    r"di san|xu ly|trach nhiem|hop dong|hieu luc|vi pham)\b"
)
_REQUIRED_TOPICS = {
    ArchetypeMode.CIVIL_INHERIT: ("di sản", "nghĩa vụ tài sản", "hàng thừa kế"),
    ArchetypeMode.CRIMINAL_AGE: ("tuổi chịu trách nhiệm hình sự", "phân loại tội phạm"),
    ArchetypeMode.QPPL_STRUCTURE: ("giả định", "quy định", "chế tài"),
    ArchetypeMode.QHPL_STRUCTURE: ("chủ thể", "khách thể", "quyền và nghĩa vụ"),
    ArchetypeMode.VPPL_ELEMENTS: ("mặt khách quan", "mặt chủ quan", "chủ thể", "khách thể"),
}


@dataclass(frozen=True)
class SourceSpan:
    source: Origin
    start: int
    end: int
    text: str


@dataclass(frozen=True)
class QuestionFact:
    name: str
    value: object
    status: FactStatus
    spans: tuple[SourceSpan, ...] = ()


@dataclass(frozen=True)
class QuestionDemand:
    mode: ArchetypeMode
    intent: str
    confidence: Literal["high", "medium", "low"]
    span: SourceSpan
    missing_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class QuestionUnderstanding:
    original: str
    normalized: str
    route_query: str
    mode: ArchetypeMode
    scope: StudyScope
    demands: tuple[QuestionDemand, ...] = ()
    facts: tuple[QuestionFact, ...] = ()
    assumptions: tuple[str, ...] = ()
    missing_fields: tuple[str, ...] = ()
    required_topics: tuple[str, ...] = ()
    citations: tuple[dict, ...] = ()
    previous_used: bool = False

    @property
    def in_scope(self) -> bool:
        return self.scope.kind != "off_topic"

    def as_dict(self) -> dict:
        return {
            "mode": self.mode.value,
            "scope": self.scope.kind,
            "intent": self.demands[0].intent if self.demands else self.scope.kind,
            "confidence": self.demands[0].confidence if self.demands else "high",
            "demands": [{**asdict(demand), "mode": demand.mode.value} for demand in self.demands],
            "facts": [asdict(fact) for fact in self.facts],
            "assumptions": list(self.assumptions),
            "missing_fields": list(self.missing_fields),
            "required_topics": list(self.required_topics),
            "citations": list(self.citations),
            "previous_used": self.previous_used,
        }


@dataclass(frozen=True)
class _Input:
    original: str
    view: str
    offsets: tuple[int, ...]
    source: Origin

    @classmethod
    def read(cls, original: str, source: Origin = "current") -> _Input:
        # Each starter and its marks share a span. Rules see NFC while provenance
        # still points into the exact text supplied by the account.
        view = []
        offsets = []
        for cluster in re.finditer(r"[^\u0300-\u036f][\u0300-\u036f]*|[\u0300-\u036f]+", original):
            composed = unicodedata.normalize("NFC", cluster[0].translate(_INVISIBLE)).translate(_PUNCTUATION)
            view.append(composed)
            offsets.extend([cluster.start()] * len(composed))
        offsets.append(len(original))
        return cls(original, "".join(view), tuple(offsets), source)

    def span(self, start: int, end: int) -> SourceSpan:
        left, right = self.offsets[start], self.offsets[end]
        return SourceSpan(self.source, left, right, self.original[left:right])

    def trimmed(self, start: int, end: int) -> tuple[int, int]:
        raw = self.view[start:end]
        return start + len(raw) - len(raw.lstrip()), end - len(raw) + len(raw.rstrip())


def _expand(question: str) -> str:
    normalized = normalize_nfc(question.translate(_INVISIBLE).translate(_PUNCTUATION))
    spans = []
    last = 0
    for quote in _QUOTES.finditer(normalized):
        spans.append(_ABBREVIATION.sub(lambda match: _ABBREVIATIONS[match[0].casefold()], normalized[last:quote.start()]))
        spans.append(quote[0])
        last = quote.end()
    spans.append(_ABBREVIATION.sub(lambda match: _ABBREVIATIONS[match[0].casefold()], normalized[last:]))
    return "".join(spans)


def _without_quotes(text: str) -> str:
    return _QUOTES.sub(lambda match: " " * len(match[0]), text)


def _mode(text: str) -> ArchetypeMode:
    norm = normalize_for_search(_without_quotes(text))
    original = normalize_for_search(text)
    fallback = detect_archetype_mode(text)
    if _is_multiple_choice(text):
        return ArchetypeMode.FREE_CHAT
    if _TF.search(norm):
        return ArchetypeMode.TRUE_FALSE
    if fallback == ArchetypeMode.FREE_CHAT and re.search(r"\b(?:trac nghiem|chon (?:dap an|phuong an))\b", norm):
        return fallback
    if _QPPL_DEMAND.search(norm) or all(
        re.search(rf"\b{piece}\b", norm) for piece in ("gia dinh", "quy dinh", "che tai")
    ):
        return ArchetypeMode.QPPL_STRUCTURE
    if _FORMAL_NORM.search(norm) and _NORM_PART.search(norm):
        return ArchetypeMode.QPPL_STRUCTURE
    if _QUOTES.search(text) and _NORM_PART.search(norm) and (
        re.search(r"\b(?:phan tich gia dinh|phan biet gia dinh|dieu kien xu ly|moc tinh han)\b", norm)
        or re.search(r"\bphu luc\b.{0,55}\b(?:thuoc|la) (?:bo phan|phan) nao\b", norm)
        or re.search(r"\b(?:phai|khong duoc|duoc phep)\b", original)
    ):
        return ArchetypeMode.QPPL_STRUCTURE
    is_max_penalty = bool(
        re.search(
            r"\b(?:hinh phat cao nhat|muc phat(?: tu)? cao nhat|muc hinh phat(?: cao nhat| toi da)|muc tu cao nhat)\b",
            norm,
        )
    ) and not re.search(r"\b(?:chiu trach nhiem hinh su|chiu tnhs)\b", original)
    if _CRIMINAL_AGE_TASK.search(norm) and _CRIMINAL_TOPIC.search(original) and not is_max_penalty:
        return ArchetypeMode.CRIMINAL_AGE
    if (_VPPL_DEMAND.search(norm) or _VIOLATION_TASK.search(norm)) and not re.search(
        r"\b(?:lap may|dong co (?:xe|may)|may giat|goi may tinh)\b", norm
    ):
        return ArchetypeMode.VPPL_ELEMENTS
    if _QHPL_DEMAND.search(norm) or _RELATION_ROLES.search(original):
        return ArchetypeMode.QHPL_STRUCTURE
    if _INHERITANCE_DEMAND.search(norm) or (
        re.search(r"\b(?:di san|nguoi chet|nguoi de lai di san)\b", norm)
        and re.search(r"\b(?:phan chia|tinh phan|tinh suat|hay chia)\b", norm)
    ):
        return ArchetypeMode.CIVIL_INHERIT
    if _LEARNING_HELP.search(norm):
        return ArchetypeMode.FREE_CHAT
    if fallback != ArchetypeMode.FREE_CHAT:
        return fallback
    if _THEORY.search(norm) and _THEORY_ASK.search(norm) and not re.search(r"\b(?:tom tat|meo|ngan gon)\b", norm):
        return ArchetypeMode.GENERAL_THEORY
    if re.search(r"\b(?:chiu trach nhiem hinh su|chiu tnhs|chiu toi)\b", original) and "tuoi" in original:
        return ArchetypeMode.CRIMINAL_AGE
    return fallback


def _reason(mode: ArchetypeMode, text: str) -> str:
    if mode == ArchetypeMode.CIVIL_INHERIT:
        return "Chia thừa kế theo pháp luật" if _WILL.search(text) and _WILL.search(text)["none"] else "Xác định phần thừa kế"
    return {
        ArchetypeMode.CRIMINAL_AGE: "Xác định tuổi chịu trách nhiệm hình sự",
        ArchetypeMode.QPPL_STRUCTURE: "Phân tích cấu trúc quy phạm pháp luật",
        ArchetypeMode.QHPL_STRUCTURE: "Phân tích cấu trúc quan hệ pháp luật",
        ArchetypeMode.VPPL_ELEMENTS: "Phân tích cấu thành vi phạm pháp luật",
        ArchetypeMode.TRUE_FALSE: "Đánh giá nhận định",
        ArchetypeMode.GENERAL_THEORY: "Giải thích lý luận pháp luật",
        ArchetypeMode.FREE_CHAT: "Hỏi đáp pháp luật",
    }[mode]


def _outside(text: str) -> bool:
    norm = normalize_for_search(_without_quotes(text))
    if _SYSTEM_CONTROL.search(norm) or _OTHER_TASK.search(norm):
        return True
    if re.search(r"\b(?:vi pham|boi thuong|trach nhiem phap ly)\b", norm) or re.match(
        r"^(?:(?:de (?:bai )?)?(?:chua biet|chua neu|khong neu)|gia su)\b", norm
    ):
        return False
    return bool(_OUTSIDE.search(norm) or _OUTSIDE_ACTION.search(norm))


def _positive(text: str) -> bool:
    norm = normalize_for_search(_without_quotes(text))
    if _THEORY.search(norm) or _INHERITANCE_DEMAND.search(norm):
        return True
    if _VPPL_DEMAND.search(norm) and "may giat" not in norm and "dong co" not in norm:
        return True
    if classify_strict_scope(text).kind in {"default", "natural_evidence"}:
        return True
    if _LEGAL_TOPIC.search(norm):
        return True
    mode = _mode(text)
    if mode in {ArchetypeMode.QPPL_STRUCTURE, ArchetypeMode.QHPL_STRUCTURE, ArchetypeMode.VPPL_ELEMENTS}:
        return True
    quoted_legal_claim = mode == ArchetypeMode.TRUE_FALSE and _QUOTES.search(text)
    return bool(quoted_legal_claim and _LEGAL_TOPIC.search(normalize_for_search(text)))


def is_mock_provision(text: str) -> bool:
    """Classroom numbering does not identify a promulgated law."""
    if not _QUOTES.search(text):
        return False
    norm = normalize_for_search(_without_quotes(text))
    return bool(re.search(
        r"\b(?:(?:de|van ban|quy pham|quy tac|dieu khoan) (?:gia dinh|mo phong)|"
        r"dieu \d+ (?:gia dinh|mo phong))\b", norm,
    ))


# A request for an illustration or an explanation can depend entirely
# on the preceding legal question. Standalone fragments still need a topic.
_STUDY_CONTINUATION = re.compile(
    r"(?:(?:hay|vui long) )?(?:"
    r"(?:(?:neu|cho|lay|kem(?: theo)?|dua ra|them) )?(?:(?:moi|tung) (?:mat|y|loai) )?"
    r"(?:(?:mot|hai|1|2) )?(?:phan )?vi du(?: (?:ngan|cu the|minh hoa|thuc te|don gian|"
    r"cho (?:moi|tung) (?:mat|y|loai)|minh hoa (?:hai|cac|nhung) (?:dau hieu|yeu to|mat) "
    r"(?:cung xuat hien|dong thoi|tren)))?"
    r"|(?:giai thich|phan tich|minh hoa) (?:ca )?(?:hai|tung|moi) (?:mat|y|loai|truong hop) "
    r"bang (?:mot )?vi du(?: cho (?:moi|tung) (?:mat|y|loai|truong hop))?"
    r"|(?:neu|giai thich|chi ra|phan tich) (?:y nghia|vai tro|dac diem) (?:cua )?"
    r"(?:tung|moi|cac) (?:dau hieu|yeu to|mat|tieu chi|dac diem)"
    r"|(?:dung|su dung|lay|chon|cho|neu|minh hoa bang) (?:cung (?:mot|1) (?:vi du|tinh huong|truong hop)"
    r"|(?:mot|1) vi du chung)(?: cho (?:ca )?(?:hai|2) (?:mat|y|dau hieu|thuoc tinh))?"
    r"|(?:dung|su dung|lay|chon|minh hoa bang) (?:mot )?vi du (?:ve|lien quan den|trong) .{1,150}"
    r"|lay (?:mot )?vi du (?!roi |sau do |dong thoi |va (?:giai|tinh|xac dinh|cho biet) )\w.{1,149}"
    r"|(?:dung|su dung|lay) (?:tinh huong|truong hop) (?:neu tren|da cho|trong de) lam vi du"
    r"|(?:dung|lay) .{1,150} de minh hoa|minh hoa bang (?:viec|tinh huong|truong hop) .{1,150}"
    r"|(?:noi|giai thich|chi ra|neu) (?:hai|cac) (?:nhom |mat |yeu to )?"
    r"(?:chuc nang |nay )?(?:lien he|quan he|tac dong) (?:voi nhau )?(?:the nao|ra sao)"
    r")"
)
_AGE_CONTINUATION = re.compile(
    r"(?:muc|hinh phat|muc phat) cao nhat .{1,85}\b(?:phan loai|phan vao loai|loai toi)\b"
    r".{0,95}\b(?:tuoi|tnhs|trach nhiem hinh su)(?: ra sao| the nao| nhu the nao)?"
)


def _continues_question(value: _Input, previous: tuple[int, int], start: int, end: int) -> bool:
    left, right = previous
    # Never bridge a removed demand by expanding a source span across it.
    if value.view[right:start].strip().casefold() not in {"", "đồng thời", "rồi", "và", "sau đó", "ngoài ra"}:
        return False
    tail = normalize_for_search(value.view[start:end])
    if _STUDY_CONTINUATION.fullmatch(tail):
        return True
    return bool(
        _AGE_CONTINUATION.fullmatch(tail) and _mode(_expand(value.view[left:right])) == ArchetypeMode.CRIMINAL_AGE
    )


def _subquestions(value: _Input) -> tuple[list[tuple[int, int]], bool]:
    starts_ends = []
    cursor = 0
    for sep in _BOUNDARY.finditer(_without_quotes(value.view)):
        start, end = value.trimmed(cursor, sep.start())
        if start < end:
            starts_ends.append((start, end))
        cursor = sep.end()
    start, end = value.trimmed(cursor, len(value.view))
    if start < end:
        starts_ends.append((start, end))

    accepted = []
    pending = []
    omitted = False
    for start, end in starts_ends:
        phrase = value.view[start:end]
        if _outside(phrase):
            omitted = True
            if pending and any(_positive(value.view[a:b]) for a, b in pending):
                accepted.append((pending[0][0], pending[-1][1]))
            pending.clear()
            continue
        is_new_number = bool(_ENUMERATED.match(phrase))
        if accepted and not pending and not is_new_number and _continues_question(value, accepted[-1], start, end):
            accepted[-1] = accepted[-1][0], end
            continue
        if accepted and not pending and not is_new_number and _NORM_PART.search(normalize_for_search(phrase)):
            previous = value.view[accepted[-1][0]:accepted[-1][1]]
            if is_mock_provision(previous) and not previous.endswith("?") and not _positive(phrase):
                accepted[-1] = accepted[-1][0], end
                continue
        if is_new_number and pending:
            accepted.append((pending[0][0], pending[-1][1]))
            pending.clear()
        demand = phrase.endswith("?") or (
            not pending and bool(_TASK.search(normalize_for_search(_without_quotes(phrase))))
        )
        if (
            accepted and not is_new_number and not demand and not pending
            and _TF.search(normalize_for_search(value.view[accepted[-1][0]:accepted[-1][1]]))
        ):
            # A true/false heading followed by the proposition forms one demand.
            accepted[-1] = accepted[-1][0], end
            continue
        pending.append((start, end))
        if demand:
            a = pending[0][0]
            if _positive(_expand(value.view[a:end])):
                accepted.append((a, end))
                pending.clear()
    if pending and _positive(_expand(value.view[pending[0][0]:pending[-1][1]])):
        accepted.append((pending[0][0], pending[-1][1]))
    return accepted, omitted


# The solver already handles standalone money-first lists. This common inline
# form occurs directly after the named opening and carries the same ownership.
_OPENING_ASSET = re.compile(
    rf"^(?P<head>{_DEATH.pattern}(?i:(?:\s+không\s+(?:để\s+lại|có|lập)\s+di\s+chúc)?"
    rf"(?:,\s*|\s+)(?:có|để\s+lại)\s+))(?i:{_MONEY}(?:\s+đồng)?\s+"
    r"(?P<label>tài\s+sản\s+riêng))(?=\s*(?:[,;.!?]|\bvà\b|$))",
)


def _inheritance_solver_text(text: str) -> str:
    return _OPENING_ASSET.sub(
        lambda match: f"{match['head']}{match['label']} {match['number']} {match['unit']}", text,
    )


def _amount(match: re.Match[str]) -> int:
    unit = match["unit"].casefold()
    return _money_vnd(match["number"], {"tỉ": "tỷ", "vnđ": "đồng", "vnd": "đồng"}.get(unit, unit))


def _money_fact(inputs: tuple[_Input, ...], name: str) -> QuestionFact:
    found = []
    for value in inputs:
        for rule in _ASSET_PATTERNS[name]:
            for match in rule.finditer(value.view):
                span = value.span(*match.span())
                try:
                    found.append((_amount(match), span))
                except (ArithmeticError, IncompleteLegalFacts):
                    return QuestionFact(name, None, "invalid", (span,))
    if not found:
        return QuestionFact(name, None, "not_stated")
    unique = {amount for amount, _ in found}
    spans = tuple(dict.fromkeys(span for _, span in found))
    return QuestionFact(name, next(iter(unique)) if len(unique) == 1 else None,
                        "stated" if len(unique) == 1 else "ambiguous", spans)


def _scalar_fact(value: _Input, name: str, pattern: re.Pattern, extract) -> QuestionFact:
    found = [(extract(match), value.span(*match.span())) for match in pattern.finditer(value.view)]
    if not found:
        return QuestionFact(name, None, "not_stated")
    unique = {item for item, _ in found}
    return QuestionFact(name, next(iter(unique)) if len(unique) == 1 else None,
                        "stated" if len(unique) == 1 else "ambiguous", tuple(span for _, span in found))


def _date_value(match: re.Match[str]) -> str:
    if match["iso"]:
        return date.fromisoformat(match["iso"]).isoformat()
    return date(
        int(match["year"] or match["year_word"]),
        int(match["month"] or match["month_word"]),
        int(match["day"] or match["day_word"]),
    ).isoformat()


def _extract_facts(source: _Input, mode: ArchetypeMode, route: str) -> tuple[QuestionFact, ...]:
    facts = []
    for match in _DATE.finditer(source.view):
        span = (source.span(*match.span()),)
        try:
            facts.append(QuestionFact("date", _date_value(match), "stated", span))
        except ValueError:
            facts.append(QuestionFact("date", None, "invalid", span))
    for match in _AGE.finditer(source.view):
        age = int(match["age"])
        facts.append(QuestionFact("age_years", age if age <= 150 else None,
                                  "stated" if age <= 150 else "invalid", (source.span(*match.span()),)))
    if mode != ArchetypeMode.CIVIL_INHERIT:
        return tuple(facts)

    def will_status(match: re.Match[str]) -> str:
        return {"none": "không có di chúc", "invalid": "di chúc không hợp pháp",
                "valid": "di chúc hợp pháp", "stated": "có đề cập di chúc"}[match.lastgroup]

    facts.extend([
        _scalar_fact(source, "deceased", _DEATH, lambda m: m["person"]),
        _scalar_fact(source, "parents_alive", _PARENT_STATE, lambda m: m["state"].casefold() == "còn sống"),
    ])
    wills = list(_WILL.finditer(source.view))
    explicit = [match for match in wills if match.lastgroup != "stated"] or wills
    statuses = {will_status(match) for match in explicit}
    facts.append(QuestionFact(
        "will_status",
        next(iter(statuses)) if len(statuses) == 1 else None,
        "stated" if len(statuses) == 1 else "ambiguous" if statuses else "not_stated",
        tuple(source.span(*match.span()) for match in explicit),
    ))
    try:
        spouse_name = _spouse_from_query(route)
        spouse_status: FactStatus = "not_stated"
    except IncompleteLegalFacts:
        spouse_name = None
        spouse_status = "ambiguous"
    spouse_spans = tuple(
        source.span(*match.span()) for match in _SPOUSE.finditer(source.view)
        if match["person"] == spouse_name
    )
    facts.append(QuestionFact("spouse", spouse_name if spouse_spans else None,
                              "stated" if spouse_spans else spouse_status, spouse_spans))
    try:
        children = {child.name for child in _children_from_text(route)}
        child_status: FactStatus = "not_stated"
    except IncompleteLegalFacts:
        children = set()
        child_status = "ambiguous"
    child_matches = []
    child_names = []
    for match in _CHILD_LIST.finditer(source.view):
        names = re.findall(_PERSON, match["names"])
        recorded = [name for name in names if name in children]
        if recorded:
            child_matches.append(source.span(*match.span()))
            child_names.extend(recorded)
    facts.append(QuestionFact("children", tuple(dict.fromkeys(child_names)) if child_names else None,
                              "stated" if child_names else child_status, tuple(child_matches)))
    facts.extend(_money_fact((source,), name) for name in _ASSET_LABELS)
    return tuple(facts)


def _inheritance_context(
    current: _Input, previous_question: str | None, supplied: re.Match[str]
) -> QuestionUnderstanding:
    original = current.original
    normalized = _expand(current.view)
    mode = ArchetypeMode.CIVIL_INHERIT
    span = current.span(*current.trimmed(0, len(current.view)))
    demand = QuestionDemand(mode, "Tính lại phần thừa kế với nghĩa vụ tài sản bổ sung", "high", span)

    def unclear(field: str) -> QuestionUnderstanding:
        return QuestionUnderstanding(original, normalized, normalized, mode, StudyScope("missing_context"),
                                     demands=(demand,), missing_fields=(field,), required_topics=_REQUIRED_TOPICS[mode])

    if not previous_question:
        return unclear("đề thừa kế trước đó trong phiên hiện tại")
    previous = _Input.read(previous_question, "previous")
    base = _expand(previous.view)
    if contains_message_control(base):
        return unclear("đề thừa kế đầy đủ trong phiên hiện tại")
    prior_demands, omitted = _subquestions(previous)
    if omitted or len(prior_demands) != 1 or _mode(base) != mode:
        return unclear("một tình huống thừa kế trước đó trong phiên hiện tại")

    owners = list(_DEATH.finditer(previous.view))
    if len(owners) != 1 or owners[0]["person"].casefold() != supplied["person"].casefold():
        return unclear("người để lại di sản và người có nghĩa vụ trả nợ")
    if _OWN_DEBT.search(previous.view):
        return unclear("khoản nợ mới bổ sung hay thay thế khoản đã nêu")
    try:
        if read_stated_net_estate(base) is not None:
            return unclear("giá trị di sản ròng sau khi tính khoản nợ mới")
        amount = _amount(supplied)
    except (ArithmeticError, IncompleteLegalFacts):
        return unclear("số tiền của khoản nợ theo đơn vị đồng")

    kind = supplied["kind"]
    if not kind and _JOINT.search(previous.view):
        return unclear("khoản nợ là nợ riêng hay nghĩa vụ chung của vợ chồng")
    assumptions = () if kind else (f"Tạm tính với giả định đây là khoản nợ riêng của {supplied['person']}.",)
    route = f"{_inheritance_solver_text(base).rstrip('.!? ')}. Nợ {(kind or 'riêng').lower()} {amount} đồng."
    prior_facts = _extract_facts(previous, mode, base)
    current_debt = QuestionFact("debts_vnd", amount, "stated", (current.span(*supplied.span()),))
    facts = tuple(current_debt if fact.name == "debts_vnd" else fact for fact in prior_facts)
    return QuestionUnderstanding(original, normalized, route, mode, StudyScope("linked_followup"),
                                 demands=(demand,), facts=facts, assumptions=assumptions,
                                 required_topics=_REQUIRED_TOPICS[mode], previous_used=True)


def _missing_detail(text: str, mode: ArchetypeMode, parsed: ParsedQuery) -> tuple[ArchetypeMode, tuple[str, ...]]:
    """Ask only when a missing fact prevents the requested determination."""
    norm = parsed.normalized_ascii
    if _REPRESENTATION.search(norm) and _PROXY_GAP.search(norm):
        return ArchetypeMode.QHPL_STRUCTURE, (
            "người được đại diện", "căn cứ và phạm vi đại diện",
        )
    if _MATERIAL_EFFECT.search(norm) and _CONDUCT_GAP.search(norm):
        return ArchetypeMode.VPPL_ELEMENTS, (
            "người thực hiện hoặc quản lý tài sản",
            "hành vi cụ thể và diễn biến dẫn đến thiệt hại",
        )
    quotes = [normalize_for_search(match[0]) for match in _QUOTES.finditer(text)]
    if any(_GENERIC_TERM.fullmatch(quote) for quote in quotes) and _LESSON_GAP.search(norm):
        return ArchetypeMode.GENERAL_THEORY, ("tên chương, mục học hoặc một ví dụ có thuật ngữ đó",)

    # A real provision supplied by the exercise can support structural analysis.
    # A quoted exercise instruction or proposition alone cannot name its source.
    quoted_provision = any(
        _PROVISION_WORDS.search(quote)
        and not re.match(r"^(?:khoan\s+\d+\s+)?dieu\s+\d+\s+(?:quy dinh|ap dung|neu)\b", quote)
        for quote in quotes
    )
    source_omitted = _SOURCE_ABSENT.search(norm)
    lookup = _SOURCE_REQUEST.search(norm)
    if (
        lookup and _NUMBERED_PART.search(norm) and not parsed.citations
        and not re.search(r"\bdieu\s+\d+\b", norm)
    ):
        return mode, ("số điều chứa khoản hoặc điểm cần tra", "tên hoặc số hiệu văn bản")
    unnamed = [ref for ref in parsed.citations if ref.law_code is None]
    if mode == ArchetypeMode.QPPL_STRUCTURE and is_mock_provision(text) and not lookup and not source_omitted:
        return mode, ()
    if unnamed and not parsed.out_of_corpus_law_mentioned and (not quoted_provision or lookup):
        quoted_structure_task = any(all(piece in quote for piece in (
            "gia dinh", "quy dinh", "che tai",
        )) for quote in quotes)
        if quoted_structure_task and source_omitted:
            mode = ArchetypeMode.QPPL_STRUCTURE
        if source_omitted or lookup or mode == ArchetypeMode.QPPL_STRUCTURE:
            return mode, ("tên hoặc số hiệu văn bản áp dụng", "nguyên văn điều, khoản hoặc điểm đang xét")
    return mode, ()


def understand(question: str, mode: str = "AUTO", *, previous_question: str | None = None) -> QuestionUnderstanding:
    """Interpret a request using rules and account-owned context supplied by the caller."""
    source = _Input.read(question)
    normalized = _expand(source.view)
    legacy_scope = classify_strict_scope(normalized)
    free_chat = ArchetypeMode.FREE_CHAT

    if contains_message_control(normalized):
        return QuestionUnderstanding(question, normalized, normalized, free_chat, StudyScope("off_topic"))
    if _GREET_AND_IDENTITY.search(normalize_for_search(normalized)) and not _outside(normalized):
        return QuestionUnderstanding(question, normalized, normalized, free_chat, StudyScope("model_identity"))
    if legacy_scope.kind in {"scope_greeting", "model_identity"}:
        return QuestionUnderstanding(question, normalized, normalized, free_chat, legacy_scope)

    start, end = source.trimmed(0, len(source.view))
    if supplied := _DEBT_FOLLOWUP.fullmatch(source.view, start, end):
        return _inheritance_context(source, previous_question, supplied)

    whole = parse_legal_query(normalized)
    norm = whole.normalized_ascii
    if (
        len(norm.split()) <= 25 and _ANAPHOR.match(norm) and _ANAPHOR_DOMAIN.search(norm)
        and not whole.citations and not _outside(normalized)
        and len(list(_BOUNDARY.finditer(_without_quotes(normalized)))) <= 1
    ):
        if previous_question:
            return QuestionUnderstanding(question, normalized, normalized, free_chat, StudyScope("followup"))
        return QuestionUnderstanding(
            question, normalized, normalized, free_chat, StudyScope("missing_context"),
            missing_fields=("người, cơ quan, điều khoản hoặc tình huống mà bạn đang nhắc đến",),
        )

    if _is_multiple_choice(normalized) and _positive(normalized) and not _outside(normalized):
        groups, omitted = [(start, end)], False
    else:
        groups, omitted = _subquestions(source)
    if not groups and legacy_scope.kind == "followup":
        return QuestionUnderstanding(question, normalized, normalized, free_chat, legacy_scope)
    if not groups and legacy_scope.kind == "inheritance_delta":
        return QuestionUnderstanding(question, normalized, normalized, free_chat, legacy_scope,
                                     missing_fields=("tình huống pháp lý đang hỏi tiếp",))
    if not groups:
        citation_mode, missing_citation = _missing_detail(normalized, _mode(normalized), whole)
        if missing_citation and not _outside(normalized):
            return QuestionUnderstanding(
                question, normalized, normalized, citation_mode, StudyScope("missing_context"),
                missing_fields=missing_citation,
            )
        return QuestionUnderstanding(question, normalized, normalized, free_chat, StudyScope("off_topic"))

    demands = []
    parts = []
    facts = []
    citations = []
    required_topics = []
    missing = []
    heading_is_true_false = False
    for start, end in groups:
        text = _expand(source.view[start:end])
        inferred = _mode(text)
        # A heading may govern several numbered propositions.
        numbered = _ENUMERATED.match(text)
        pronouncement = normalize_for_search(_without_quotes(text))
        if heading_is_true_false and numbered and not _TASK.search(pronouncement):
            inferred = ArchetypeMode.TRUE_FALSE
        elif not numbered:
            heading_is_true_false = (
                inferred == ArchetypeMode.TRUE_FALSE and bool(re.search(r"\b(?:cac|nhung)\s+nhan\s+dinh\b", pronouncement))
            )
        # Specific exercise intent takes precedence. An explicit selection can
        # shape ambiguous legal chat but cannot turn a forecast into an exercise.
        chosen = detect_archetype_mode(text, mode) if inferred == free_chat and not omitted else inferred
        parsed = parse_legal_query(text, mode=chosen)
        chosen, current_missing = _missing_detail(text, chosen, parsed)
        confidence = "high" if inferred != free_chat else "medium" if chosen == free_chat else "low"

        parts.append(_inheritance_solver_text(text) if chosen == ArchetypeMode.CIVIL_INHERIT else text)
        segment = _Input(source.original, source.view[start:end], source.offsets[start:end + 1], source.source)
        segment_facts = _extract_facts(segment, chosen, text)
        facts.extend(segment_facts)
        for ref in parsed.citations:
            serialized = ref.model_dump()
            if serialized not in citations:
                citations.append(serialized)
        for topic in _REQUIRED_TOPICS.get(chosen, ()):
            if topic not in required_topics:
                required_topics.append(topic)
        build_facts = {fact.name: fact for fact in segment_facts}
        if chosen == ArchetypeMode.CIVIL_INHERIT and _INHERITANCE_DEMAND.search(normalize_for_search(text)):
            # Complex allocations stay with the existing solver. Catch only requests
            # that clearly contain no financial facts.
            if not re.search(_MONEY, text, re.I) and not any(
                build_facts[name].value is not None for name in ("separate_assets_vnd", "joint_assets_vnd")
            ):
                current_missing = ("giá trị và loại tài sản dùng để xác định di sản",)
        demands.append(QuestionDemand(chosen, _reason(chosen, text), confidence, source.span(start, end), current_missing))
        missing.extend(current_missing)

    route = "\n".join(parts)
    all_missing = bool(missing) and all(demand.missing_fields for demand in demands)
    if all_missing:
        scope = StudyScope("missing_context", legal_query=route if omitted else None)
    elif omitted or legacy_scope.kind == "mixed":
        scope = StudyScope("mixed", legacy_scope.evidence_hint, route)
    else:
        scope = legacy_scope if legacy_scope.kind == "natural_evidence" else StudyScope("default")
    return QuestionUnderstanding(
        question, normalized, route, demands[0].mode, scope, tuple(demands), tuple(facts),
        missing_fields=tuple(dict.fromkeys(missing)) if all_missing else (), required_topics=tuple(required_topics), citations=tuple(citations),
    )
