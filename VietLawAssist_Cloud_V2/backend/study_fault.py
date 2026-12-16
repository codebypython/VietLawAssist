"""Check stated facts and answer order in study exercises about mental fault."""
from __future__ import annotations

import re

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, normalize_nfc, strip_vietnamese_diacritics


_CARELESS = r"vo y (?:(?:vi|do|boi) )?cau tha"
_OVERCONFIDENT = r"vo y (?:(?:vi|do|boi) )?qua tu tin"
_INDIRECT = r"co y gian tiep"
_LABEL = re.compile(rf"\b(?P<kind>{_CARELESS}|{_OVERCONFIDENT}|{_INDIRECT}|co y truc tiep)\b")
_STUDY = re.compile(r"\b(?:phan biet|so sanh|hay nham|khac nhau|ly tri|y chi|tu phan loai)\b")
_TRY = re.compile(
    r"\b(?:tu (?:phan loai|xet|xac dinh|tra loi|lam|luyen)|thu (?:phan loai|xac dinh|suc)|"
    r"truoc khi (?:xem|doc|biet)(?: [a-z]+){0,4} (?:dap an|loi giai)|bai tap (?:tu luyen|tu lam))\b"
)
_NEW_EXAMPLE = re.compile(r"\b(?:tao|dat|dung|xay dung)(?: [a-z]+){0,4} (?:tinh huong|vi du)(?: moi)?\b"
                          r"|\b(?:tinh huong|vi du)(?: [a-z]+){0,2} tu tao\b")
_NO_KEY = re.compile(r"\b(?:dung|chua can|khong can|chua muon|khong muon|khong) "
                     r"(?:tiet lo|bat mi|neu|cho|dua ra|xem) (?:ngay )?(?:phan )?(?:dap an|loi giai)\b")
_CASE_HEADING = re.compile(
    r"(?m)^[ \t#>*_+\-]*(?:[0-9]+[.)][ \t]+)?(?:\*{1,2})?"
    r"(?P<label>(?:tinh huong|bai tap|vi du)(?: (?:tu luyen|tu lam|gia dinh|thuc hanh|moi|minh hoa))?)"
    r"(?=[ \t*_]*[:—–-]|[ \t*_]*$)[ \t*_]*[:—–-]?[ \t]*"
)
_KEY_HEADING = re.compile(
    r"(?m)^[ \t#>*_+\-]*(?:[0-9]+[.)][ \t]+)?(?:\*{1,2})?"
    r"(?:(?:dap an|loi giai|phan giai(?: thich)?|giai thich sau khi thu)"
    r"(?: (?:goi y|doi chieu|tham khao|sau khi (?:tu lam|thu)))?)(?:[ \t]*\([^)\n]+\))?"
    r"(?=[ \t*_]*[:—–-]|[ \t*_]*$)[ \t*_]*[:—–-]?[ \t]*"
)
_PROMPT_LINE = re.compile(
    r"(?m)^[ \t#>*_+\-]*(?:[0-9]+[.)][ \t]+)?(?:[ \t*_]*)"
    r"(?:em thu(?: truoc)?|tu phan loai|cau hoi(?: de tu luyen)?|"
    r"(?:hay |ban |em )?(?:tu |thu |tu minh )?(?:phan loai|xac dinh|tra loi)|"
    r"(?:ve )?(?:ly tri|y chi))\b"
    r"|(?m:^[^\n?]*\?)"
)
_AWARE_QUESTION = re.compile(
    r"\b(?:thay truoc|luong truoc|du lieu|nhan ra nguy co|biet nguy co)\b"
)
_WILL_QUESTION = re.compile(
    r"\b(?:tin|mong muon|de mac|chap nhan|thai do truoc|thai do cua)\b"
)
_CHALLENGE = re.compile(r"\b(?:phan loai|loai loi|dang loi|loi gi|thuoc loi|xac dinh loi)\b")
_MISSING = re.compile(
    r"\b(?:(?:chua|khong) (?:the|du(?: du kien| can cu| thong tin)?|co can cu)"
    r"(?: de)? (?:xac dinh|ket luan|phan loai|gan)|(?:can|nen) (?:hoi|lam ro|xac minh) them)\b"
)
_CONDITIONAL = re.compile(r"\b(?:neu|chi khi|lieu|hay khong|chua ro|chua xac dinh|khong biet lieu)\b")
_LATE = re.compile(r"\b(?:sau do|ve sau|chi sau|sau khi|luc do moi|moi biet|moi nhan ra)\b")
_REPORTED = re.compile(r"\b(?:theo loi khai|loi ke|noi rang|tu nhan rang|ke rang)\b")
_DENIED_FORESEEABILITY = re.compile(
    r"\b(?:khong (?:buoc )?phai|khong the|khong co kha nang) (?:thay truoc|luong truoc|du lieu)\b"
)
_DISCLAIMS = re.compile(
    r"\b(?:khong (?:phai|duoc|the)|chua (?:du|the)|sai khi|"
    r"bac (?:bo|nhan dinh)|vi sao|tai sao|co phai)\b"
)
_DEF = r"(?:la khi|khi|la truong hop|la khong|la thay|la da thay|la (?:co y thuc|chap nhan|biet)|thuong xay ra khi)"
_GENERIC_CONSEQUENCE = re.compile(r"\b(?:hau qua|nguy co (?:nay|do)|rui ro (?:nay|do)|viec do|dieu do|no)\b")
_CONSEQUENCE_EVENT = re.compile(r"\b(?:va cham|bi thuong|thuong tich|roi|do|vo|hong|chay|nga)\b")
_SUBJECT_INTRO = re.compile(r"\b(?:nhan vat|tinh huong|vi du|bai tap)(?: [a-z]+){0,3}[:—–-]\s*")
_CONCLUSION_PREFIX = re.compile(
    r"\b(?:la|thuoc(?: dang| loai)?|mac|co|ket luan(?: la)?|xac dinh(?: la)?) "
    r"(?:(?:mot|dang|loai|loi|dang loi|loai loi) )?$"
)
_OPTIONS = re.compile(r"(?m)^[ \t*_+>-]*[a-d][.)][ \t]+\S")
_CLAUSE = re.compile(r"[.!?;\n]+|,|(?<=\s)(?:nhung|tuy nhien|mac du|du|trong khi)(?=\s)")
_CUE = re.compile(
    r"\b(?P<cue>(?:(?:khong|chua|phai|co the|co kha nang|buoc phai) )?"
    r"(?:da )?(?:thay truoc|luong truoc|du lieu)|"
    r"(?:(?:khong|chua) )?(?:tin|cho rang)|"
    r"(?:(?:khong|chua) )?(?:mong muon|co y thuc de mac|de mac|chap nhan)|"
    r"(?:biet|nhan thuc)(?: ro)?(?= .{2,55}\b(?:nguy hiem|nguy co|rui ro)\b))\b"
)
_BELIEF = re.compile(r"\b(?:khong (?:the )?(?:xay ra|phat sinh|roi|do|chay|va cham)|"
                     r"(?:ngan(?: chan| ngua)?|tranh|kiem soat)(?: duoc)?\b)")
_DENIES_BELIEF = re.compile(r"\b(?:khong the (?:ngan|tranh|kiem soat)|van (?:xay ra|phat sinh))\b")
_PRONOUN = re.compile(r"(?:anh|co|chi|chu|cau|ho|nguoi nay|nguoi do|chu the|nhan vat)(?: ay| ta)?$")
_SUBJECT_PREFIX = re.compile(r"^(?:(?:va|van|dong thoi|tiep tuc|thuc te|luc do|khi do|"
                             r"gia su|gia dinh|chang han|cu the) )+")
_GIVEN = re.compile(r"(?im)(?:^|(?<=[.!?\n]))\s*(?:giu nguyen )?(?:tinh huong|vi du|du kien)"
                    r"(?: (?:cua (?:toi|minh|em)|da cho|sau|sau day))?\s*[:—–-]\s*")
_STUDY_DIRECTIVE = re.compile(
    r"(?m)(?:^|(?<=[.!?\n]))\s*(?:ban|hay|giup|chi|minh muon|em muon|toi muon|dua vao|phan biet|"
    r"phan tich|huong dan|tu phan loai)\b"
)

_CRITERIA = (
    "Phân biệt ba trường hợp theo dữ kiện. Vô ý vì cẩu thả khi thực tế không thấy trước hậu quả dù "
    "phải và có thể thấy trước. Vô ý vì quá tự tin khi đã thấy trước hậu quả nhưng tin rằng hậu quả "
    "sẽ không xảy ra hoặc có thể ngăn ngừa được. Cố ý gián tiếp khi nhận thức hành vi nguy hiểm, đã "
    "thấy trước hậu quả có thể xảy ra, không mong muốn nhưng có ý thức để mặc. Tách lý trí và ý chí "
    "đối với cùng một hậu quả, cùng một chủ thể và tại lúc thực hiện hành vi."
)
_ORDER = (
    "Cho một tình huống có dữ kiện rõ, rồi đặt câu hỏi tự luyện riêng về lý trí và ý chí. "
    "Giữ nguyên nhân vật và dữ kiện nếu người học đã cho tình huống. Nếu được yêu cầu tạo ví dụ mới, "
    "tự xây dựng tình huống và ghi rõ giả định. Cho người học thử phân loại trước phần đáp án."
)
_UNFOUNDED = (
    "Đối chiếu kết luận với dữ kiện đã nêu trong tình huống trước câu hỏi. "
    "Kinh nghiệm, tự tin vào kỹ năng hoặc quên thao tác chưa cho biết chủ thể có thấy trước hậu quả hay không. "
    "Nêu đủ dữ kiện về lý trí và ý chí trước khi tự phân loại tình huống giả định. "
    "Nếu tình huống do người học cung cấp còn thiếu dữ kiện, giải thích điều kiện phân loại và chỉ ra chỗ cần làm rõ."
)


def _study_query(question: str) -> str:
    plain = normalize_for_search(question)
    if re.search(_CARELESS, plain) and re.search(_OVERCONFIDENT, plain) and _STUDY.search(plain):
        return plain
    return ""


def _try_first(plain: str) -> bool:
    return bool(_TRY.search(plain) or _NO_KEY.search(plain))


def fault_guidance(question: str) -> str | None:
    """Give criteria only for study comparisons that name both negligence forms."""
    plain = _study_query(question)
    if not plain:
        return None
    guidance = _CRITERIA
    if _try_first(plain):
        guidance += " " + _ORDER
        if _NO_KEY.search(plain):
            guidance += " Đặt mục Tình huống, rồi dừng sau các câu hỏi tự luyện theo yêu cầu."
        else:
            guidance += " Đặt mục Tình huống, rồi đặt mục Đáp án sau toàn bộ câu hỏi và dùng đúng dữ kiện đã cho để giải thích."
    return guidance


def _classification(text: str) -> str | None:
    """Use explicit mental predicates attributable to the same actor at the time."""
    facts: dict[str, set[str]] = {}
    seen_events: set[str] = set()
    believed_events: set[str] = set()
    actor = ""
    folded = _SUBJECT_INTRO.sub("", strip_vietnamese_diacritics(text).lower())
    folded = re.sub(r"\b(theo (?:loi khai|loi ke))\s*,", r"\1 ", folded)
    for raw in _CLAUSE.split(folded):
        clause = normalize_for_search(raw)
        if not clause or _CONDITIONAL.search(clause) or _LATE.search(clause) or _REPORTED.search(clause):
            continue
        match = _CUE.search(clause)
        if match is None:
            # A new named subject before a later, pronoun-only cue is ambiguous.
            if actor and not clause.startswith(actor + " "):
                actor = ""
            continue
        prefix = _SUBJECT_PREFIX.sub("", clause[:match.start()].strip())
        if prefix and not _PRONOUN.fullmatch(prefix):
            actor = prefix
        if not actor:
            continue
        flags = facts.setdefault(actor, set())
        if _DENIED_FORESEEABILITY.search(clause):
            flags.add("no_foreseeability")
            continue
        for cue in _CUE.finditer(clause):
            word = cue["cue"]
            suffix = clause[cue.end():]
            if word.startswith(("khong tin", "chua tin", "khong cho rang", "chua cho rang")):
                flags.add("disbelief")
            elif word in {"tin", "cho rang"}:
                if re.search(r"\b(?:tu|co le|co the|chua ro co)\s*$", clause[:cue.start()]):
                    continue
                if _BELIEF.search(suffix) and not _DENIES_BELIEF.search(suffix):
                    flags.add("belief")
                    if not _GENERIC_CONSEQUENCE.search(suffix):
                        believed_events.update(_CONSEQUENCE_EVENT.findall(suffix))
                elif _DENIES_BELIEF.search(suffix):
                    flags.add("disbelief")
            elif word in {"khong mong muon", "chua mong muon"}:
                flags.add("no_desire")
            elif word == "mong muon":
                flags.add("desire")
            elif word in {"de mac", "chap nhan", "co y thuc de mac"}:
                flags.add("acceptance")
            elif word.startswith(("biet", "nhan thuc")):
                if "nguy hiem" in suffix and not re.search(r"\b(?:khong|chua|co the|phai)\s*$", clause[:cue.start()]):
                    flags.add("danger")
            elif word.startswith(("khong ", "chua ")):
                flags.add("unseen")
            elif word.startswith(("phai ", "buoc phai ")):
                flags.add("need")
            elif word.startswith(("co the ", "co kha nang ")):
                flags.add("could")
            else:
                # 'Phải và có thể thấy trước' carries both requirements.
                left = clause[:cue.start()]
                if re.search(r"\b(?:phai|co the|nen)\s*$", left):
                    continue
                if re.search(r"\b(?:tuong|nghi|co le|dinh|co the|co kha nang)\s*$", left):
                    continue
                flags.add("seen")
                if not _GENERIC_CONSEQUENCE.search(suffix):
                    seen_events.update(_CONSEQUENCE_EVENT.findall(suffix))
        if re.search(r"\b(?:phai va co the|co the va phai) (?:thay truoc|luong truoc|du lieu)\b", clause):
            flags.update(("need", "could"))
    kinds = set()
    if len(facts) != 1:
        return None
    flags = next(iter(facts.values()))
    if {"unseen", "need", "could"} <= flags and not ({"seen", "desire", "acceptance", "no_foreseeability"} & flags):
        kinds.add("careless")
    if {"seen", "belief"} <= flags and not ({"unseen", "disbelief", "acceptance", "desire"} & flags):
        if not (seen_events and believed_events and seen_events.isdisjoint(believed_events)):
            kinds.add("overconfident")
    if {"seen", "danger", "no_desire", "acceptance"} <= flags and not ({"unseen", "belief", "desire"} & flags):
        kinds.add("indirect")
    return next(iter(kinds)) if len(kinds) == 1 else None


def _kind(label: str) -> str:
    if label.startswith("co y"):
        return "indirect" if label.endswith("gian tiep") else "direct"
    return "overconfident" if label.endswith("qua tu tin") else "careless"


def _asserted_labels(text: str) -> list[str]:
    labels = []
    for line in text.splitlines():
        if _OPTIONS.match(strip_vietnamese_diacritics(line.strip()).lower()):
            continue
        for raw in re.split(r"(?<=[.!?])\s+|;", line):
            if "?" in raw:
                continue
            clause = normalize_for_search(raw)
            for match in _LABEL.finditer(clause):
                prefix = clause[:match.start()]
                tail = clause[match.end():].lstrip()
                if _DISCLAIMS.search(prefix) or _CONDITIONAL.search(prefix) or re.match(rf"\b{_DEF}\b", tail):
                    continue
                headings = ("ket luan ", "dap an ", "vi du ", "tinh huong ", "loi ")
                if _CONCLUSION_PREFIX.search(prefix) or not prefix.strip(" 0123456789") or prefix.endswith(headings):
                    labels.append(_kind(match["kind"]))
    return labels


def _given_text(question: str) -> str:
    folded = strip_vietnamese_diacritics(question).lower()
    if match := _GIVEN.search(folded):
        stop = _STUDY_DIRECTIVE.search(folded, match.end())
        return normalize_for_search(question[match.end():stop.start() if stop else len(question)])
    return ""


def _teaching_questions(text: str) -> bool:
    prompts = [normalize_for_search(item) for item in re.split(r"(?<=\?)|\n", text) if "?" in item]
    # A joined label does not demonstrate the two separate questions.
    awareness = {i for i, p in enumerate(prompts) if _AWARE_QUESTION.search(p)}
    volition = {i for i, p in enumerate(prompts) if _WILL_QUESTION.search(p)}
    return any(i != j for i in awareness for j in volition) and bool(_CHALLENGE.search(normalize_for_search(text)))


def fault_issue(question: str, answer: str) -> str | None:
    """Check a generated self-test before its example and verdict are returned."""
    plain = _study_query(question)
    if not plain:
        return None
    if not _try_first(plain):
        return None
    question, answer = normalize_nfc(question), normalize_nfc(answer)
    folded = strip_vietnamese_diacritics(answer).lower()
    case = _CASE_HEADING.search(folded)
    if not case:
        return _ORDER
    key = _KEY_HEADING.search(folded, case.end())
    end = key.start() if key else len(answer)
    questions = _PROMPT_LINE.search(folded, case.end(), end)
    if not questions:
        return _ORDER
    scenario = answer[case.end():questions.start()].strip()
    prompt = answer[questions.start():end]
    if len(normalize_for_search(scenario).split()) < 5 or not _teaching_questions(prompt):
        return _ORDER
    if _asserted_labels(scenario) or _asserted_labels(prompt):
        return _ORDER
    before_case = answer[:case.start()]
    if _KEY_HEADING.search(strip_vietnamese_diacritics(before_case).lower()) or _asserted_labels(before_case):
        return _ORDER
    given = _given_text(question) if not _NEW_EXAMPLE.search(plain) else ""
    if given and given not in normalize_for_search(scenario):
        return "Giữ nguyên tình huống do người học cung cấp và chỉ phân tích dựa trên dữ kiện ấy."
    expected = _classification(given or scenario)
    if _NO_KEY.search(plain):
        if key:
            return _ORDER
        return None if given or expected else _UNFOUNDED
    if not key:
        return _ORDER
    solution = answer[key.end():]
    labels = set(_asserted_labels(solution))
    if expected and labels != {expected}:
        return _UNFOUNDED
    if not expected and (not given or labels or not _MISSING.search(normalize_for_search(solution))):
        return _UNFOUNDED
    normalized_answer = normalize_for_search(answer)
    if not (re.search(_CARELESS, normalized_answer) and re.search(_OVERCONFIDENT, normalized_answer)):
        return _CRITERIA
    return None
