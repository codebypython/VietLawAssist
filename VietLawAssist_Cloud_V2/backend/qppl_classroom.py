"""Analyse explicit conduct and consequences in a classroom quotation."""

from __future__ import annotations

from dataclasses import dataclass, replace
import re

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


_QUOTE = re.compile(r'“([^”\r\n]+)”|"([^"\r\n]+)"|‘([^’\r\n]+)’')
_FRAME = re.compile(
    r"\b(?:de(?: bai)?|van ban|quy pham|quy tac|quy dinh|dieu khoan|(?:hai )?cau|dieu \d+) (?:gia dinh|mo phong)\b"
    r"|\bgia su (?:quy tac|quy dinh|dieu khoan|van ban) (?:ghi|viet|neu)\b"
)
_LITERAL_PARTS_TASK = re.compile(
    r"(?:hay )?(?:(?:tach|xac dinh|chi ra) (?:dieu kien|tinh huong)(?: ap dung)?"
    r"(?: moc tinh (?:thoi )?han)?(?: va)? (?:nghia vu|quy dinh|cach xu su)(?: va che tai)?"
    r"|phan nao neu (?:dieu kien|tinh huong)(?: ap dung)? va phan nao neu "
    r"(?:nghia vu|quy dinh|cach xu su))"
)
_TASK = re.compile(r"\b(?:gia dinh|quy dinh|che tai|bo phan|phan nao|cau truc|co cau)\b")
_OUTSIDE_SCOPE = re.compile(
    r"\b(?:tra(?: cuu)? (?:nguon|van ban|dieu luat)|nguyen van|so hieu van ban|thuoc van ban nao|nguon chinh thuc|"
    r"dang co hieu luc|hieu luc hien nay|so sanh|doi chieu|lien he|tinh huong|ap dung (?:vao|cho)|"
    r"vi du|minh hoa|gia su|gia du|bao nhieu|cho biet them|ngoai ra|thuc te)\b"
)
_MODALITY = (
    r"(?:không được|không phải|chỉ được|phải|có nghĩa vụ|có trách nhiệm|có quyền|"
    r"được phép|được quyền|được (?=ủy quyền\b|đề nghị\b|lựa chọn\b|đăng ký\b|nộp\b|sử dụng\b|tham gia\b))"
)
# This grammar is restricted to one actor phrase and one main verb.
_OPERATIVE = re.compile(
    rf"(?P<actor>[^,;.!?:]+?)\s+(?P<modal>{_MODALITY})\s*(?P<action>[^,;.!?:]+?)(?:\.)?\Z",
    re.IGNORECASE,
)
# Bare 'được' retains its whitespace for the look-ahead in _OPERATIVE.
_NESTED_SCOPE = re.compile(
    r"\b(?:không được|không phải|phải|có quyền|có thể|được phép|được quyền|"
    r"được (?:ủy quyền|đề nghị|lựa chọn|đăng ký|nộp|sử dụng|tham gia)|"
    r"nếu|trường hợp|thì|nhưng|tuy nhiên|bị (?:phạt|xử lý)|buộc|trừ)\b", re.IGNORECASE,
)
_LEADING_CONDITION = re.compile(
    r"Trường hợp (?P<condition>[^,;.!?:]+),\s*(?P<operative>[^,;.!?:]+\.?)\Z", re.I,
)
_CONDITION_QUALIFIER = re.compile(r"\b(?:chỉ khi|ngoại trừ|hoặc|nhưng)\b", re.I)
_REQUESTED_RECIPIENT = re.compile(r"\bcho người có yêu cầu\s*\Z", re.I)
_TIME_ORIGIN = re.compile(
    r"\btrong \d{1,3} (?:phút|giờ|ngày|tuần|tháng|năm) kể từ khi (?P<origin>[^,;.!?:]+)\Z", re.I,
)
_ACTOR = re.compile(r"^(?:người|cá nhân|cơ sở|cơ quan|tổ chức|đơn vị|doanh nghiệp|chủ thể|bên|nhân viên)\b", re.I)
_EXCEPTION = re.compile(r"^(?P<main>[^,]+),\s*trừ (?:trường hợp|khi)\s+(?P<excluded>[^,;.!?:]+?)\.?$", re.I)
_DELEGATION = re.compile(r"\b(?:uy quyen|giao quyen|giao cho|nho (?:nguoi|ben) khac)\b")
_DENIAL = re.compile(r"\b(?:khong thuoc|khong phai la|khong nam trong|khong tinh vao) (?:phan )?gia dinh\b")
_EXPLICIT_PERFORMER = re.compile(r"\b(?:nguoi|ben) .{1,70}\b(?:duoc phep|co quyen|co the)\b")
_EXCEPTION_REVERSED = (
    r"(?:quy tac(?: nay)? |quy dinh(?: nay)? |nghia vu(?: nay)? |"
    r"nghia vu .{1,64}? )?khong (?:duoc )?ap dung|khong (?:con )?bat buoc"
)


@dataclass(frozen=True)
class ClassroomClause:
    actor: str
    modal: str
    action: str
    excluded: str | None
    companions: tuple[tuple[str, str], ...] = ()
    consequence: ClassroomConsequence | None = None
    condition_prefix: str | None = None

    @property
    def hypothesis(self) -> str:
        if self.condition_prefix is None:
            return self.actor
        text = f"Trường hợp {self.condition_prefix}. Chủ thể là {self.actor}"
        if _REQUESTED_RECIPIENT.search(self.action):
            text += ". Người nhận là người có yêu cầu"
        return text

    @property
    def deadline_origin(self) -> str | None:
        matched = _TIME_ORIGIN.search(self.action)
        return matched["origin"] if matched else None

    @property
    def permission(self) -> bool:
        return normalize_for_search(self.modal) in {"duoc", "duoc phep", "duoc quyen", "co quyen", "chi duoc"}

    @property
    def delegation(self) -> bool:
        return self.permission and normalize_for_search(self.action).startswith("uy quyen ")

    def exception_issue(self, answer: str) -> str | None:
        """Reject explicit reapplication of the same conduct inside its exception."""
        if not self.excluded:
            return None

        # Match the named action, allowing a restatement without a time or recipient.
        # An unrelated duty in the same situation is not a contradiction.
        action = normalize_for_search(self.action)
        stem = re.split(r" (?:truoc khi|sau khi|cho nguoi|trong vong) ", action, maxsplit=1)[0]
        if len(stem.split()) < 2:
            stem = action
        activity = re.escape(stem)
        actor = normalize_for_search(self.actor)
        subject = "|".join(re.escape(s) for s in (actor, " ".join(actor.split()[:2])))
        modal = normalize_for_search(self.modal)
        duty = modal in {"phai", "co nghia vu", "co trach nhiem"}
        operator = r"(?:phai|co nghia vu|co trach nhiem|bat buoc phai)" if duty else re.escape(modal)
        restated = rf"(?:(?:{subject}) )?(?:van )?{operator} {activity}"
        applies = r"(?:quy tac|quy dinh|nghia vu|cach xu su) nay (?:van )?(?:duoc )?ap dung"
        if duty:
            applies += rf"|(?:viec )?(?:{re.escape(action)}|{activity}) (?:van )?(?:la )?bat buoc"
        predicate = rf"(?:{restated}|{applies})\b"
        context = (
            r"(?:khi|neu|luc|(?:trong )?truong hop) (?:co )?(?:tinh huong |truong hop )?"
            + re.escape(normalize_for_search(self.excluded))
        )
        # Keep the condition tied to its own predicate. In particular, “trừ khi”
        # introduces the ordinary rule, and “không phải” negates an obligation.
        leading = re.compile(rf"(?<!tru )\b{context} (?:thi )?{predicate}")
        trailing = re.compile(rf"\b{predicate} (?:ke ca|ngay ca|ca) {context}\b")
        for sentence in _pieces(answer.splitlines()):
            if leading.search(sentence) or any(
                not sentence[:match.start()].endswith(("khong ", "khong con ", "chua ", "khong the "))
                for match in trailing.finditer(sentence)
            ):
                return "Không áp lại cách xử sự của trường hợp thông thường cho chính ngoại lệ trong đề."
        return None

    def scope_issue(self, conditions: list[str], dispositions: list[str], sanctions: list[str]) -> str | None:
        if self.consequence:
            issue = self.consequence.grounding_issue(conditions, dispositions, sanctions)
            if issue or self.consequence.kind == "fine":
                return issue
        dispositions = [normalize_for_search(part) for part in dispositions]
        for _, action in self.companions:
            words = normalize_for_search(action).split()
            if any(normalize_for_search(action) in piece for piece in _pieces(conditions)):
                return "Đặt từng yêu cầu xử sự trong phần Quy định. Giả định nêu chủ thể và điều kiện áp dụng."
            # The first two content words are sufficient for this coverage
            # check. Leave nonliteral paraphrases to the model and the rubric.
            head = " ".join(words[:2])
            if not any(head in p for p in dispositions) and any(
                normalize_for_search(self.action) in p for p in dispositions
            ):
                return "Tách và trình bày đủ các yêu cầu xử sự trong phần Quy định."
        action = normalize_for_search(self.action)
        modal = normalize_for_search(self.modal)
        if self.delegation:
            operatives = r"(?:duoc(?: phep| quyen)?|co (?:the|quyen)) (?:uy quyen|giao quyen|nho)"
        else:
            operatives = re.escape(f"{modal} {action}")
        for condition in conditions:
            if any(
                re.search(rf"\b{operatives}\b", normalized) and not _DENIAL.search(normalized)
                for piece in re.split(r"[.!?;\n]+", condition)
                if (normalized := normalize_for_search(piece))
            ):
                return "Giữ phần Giả định ở chủ thể và điều kiện. Chuyển cách xử sự theo câu trích sang phần Quy định."
        if self.delegation and any(_EXPLICIT_PERFORMER.search(part) for part in dispositions) and not any(
            _DELEGATION.search(part) for part in dispositions
        ):
            return "Nêu quyền lựa chọn của người có thể ủy quyền. Việc người khác thực hiện thay là hành vi được giao."
        if self.excluded:
            exception = re.escape(normalize_for_search(self.excluded))
            if any(re.search(
                rf"\btru (?:truong hop|khi) {exception} (?:thi )?(?:{_EXCEPTION_REVERSED})\b", part
            ) for part in dispositions):
                return "Nêu cách xử sự áp dụng trong trường hợp thông thường. Chỉ loại đúng trường hợp ngoại lệ nêu trong câu."
        return None

_PARALLEL = re.compile(rf"(?P<head>.+?)\s+và\s+(?P<modal>{_MODALITY})\s*(?P<tail>[^,;.!?:]+)\.?\Z", re.I)
_PREDICATE = re.compile(r"^(?:trước|sau|kể từ|trong vòng|mỗi|định kỳ)\s+", re.I)
_EXPLICIT_REMEDY = re.compile(
    r"^(?:khôi phục|khắc phục|thu hồi|trả lại|hoàn trả|gỡ bỏ|dỡ bỏ|tiêu hủy|bồi thường)\b", re.I,
)
_REMEDY = re.compile(
    r"(?P<actor>.+?)\s+vi phạm\s+(?:khoản|điều|quy định|quy tắc)\s+trên\s+"
    r"(?P<effect>(?:phải|bị buộc|buộc phải) (?P<act>[^.,;!?]+))\.?\Z", re.I,
)
_REFERENCE = re.compile(
    r"(?P<actor>.+?)\s+không\s+(?P<breach>[^,;.!?]+?)\s+"
    r"(?P<effect>bị (?:xử lý|xử phạt) theo (?:điều|khoản) [^.,;!?]+)\.?\Z", re.I,
)
_FINE = re.compile(
    r"(?P<effect>Phạt tiền (?P<amount>\d+(?:[.,]\d+)*\s*(?:triệu\s+|nghìn\s+|ngàn\s+)?đồng))\s+đối với\s+"
    r"(?P<who>[^,;.!?]+?) sau thời hạn quy định\.?\Z", re.I,
)
_LATE_CONDUCT = re.compile(
    r"(?P<actor>.*?)\s+(?P<act>(?:trả|nộp|gửi|giao|hoàn thành|thực hiện)\s+[^,;.!?]+)\Z", re.I,
)
_PRESENCE = re.compile(
    r"\b(?:bi (?:xu (?:ly|phat)|phat|tuoc|buoc|tich thu)|"
    r"buoc (?:phai|thuc hien|tieu huy|go bo|khac phuc)|"
    r"phat (?:tien|tu|canh cao)|canh cao|tuoc (?:giay phep|quyen)|tich thu|dinh chi)\b"
)
_SANCTION_KIND = re.compile(r"\b(?:phat (?:tien|tu)|tuoc (?:giay phep|quyen)|tich thu|dinh chi|canh cao)\b")
_DENIED = re.compile(r"\b(?:khong|chua) (?:co|neu|ghi|quy dinh|ap dung|de cap|xac dinh|biet)\b")
_REMEDY_PARAPHRASE = re.compile(
    r"\b(?:loai bo|xoa bo|thu lai|nhan lai|tra ve|go xuong|do bo|huy bo|huy sach)\b"
)
_LATE_INVERTED = re.compile(r"\b(?:cam|khong (?:duoc|the))\b.{0,96}\b(?:trong|dung) (?:thoi )?han\b")
_ABSENCE = re.compile(
    r"^(?:khong|chua) (?:co|neu|quy dinh|the hien|xac dinh)(?: (?:mot|che tai|xu ly|hinh phat|truc tiep))*$"
)
_SPLIT_SENTENCE = re.compile(r"[!?;]+|\.(?!\d)")


@dataclass(frozen=True)
class ClassroomConsequence:
    condition: str
    effect: str
    kind: str
    remedy_action: str = ""
    implied_conduct: str = ""
    fine_amount: str = ""

    def render(self) -> str:
        text = f"Khi {self.condition}, {self.effect}."
        if self.kind == "reference":
            text += " Đoạn trích dẫn chiếu cách xử lý. Hình thức và mức xử lý cụ thể chưa được nêu."
        return text

    def grounding_issue(self, conditions: list[str], dispositions: list[str], sanctions: list[str]) -> str | None:
        cond = list(_pieces(conditions))
        disp = list(_pieces(dispositions))
        penalty = list(_pieces(sanctions))
        remedy = re.escape(normalize_for_search(self.remedy_action))
        embedded = re.compile(rf"\b(?:phai|buoc|buoc phai) {remedy}\b") if remedy else _PRESENCE
        if any(embedded.search(piece) and not _DENIED.search(piece) for piece in cond + disp):
            return "Đặt hậu quả phát sinh khi vi phạm trong phần Chế tài. Giữ Giả định và Quy định của yêu cầu ban đầu riêng."
        if not penalty or any(_ABSENCE.fullmatch(piece) for piece in penalty):
            return "Câu thứ hai hoặc phần sau của trích đoạn nêu hậu quả khi vi phạm. Trình bày hậu quả đó trong mục Chế tài."
        if self.kind in {"reference", "remedy"} and any(
            _SANCTION_KIND.search(piece) and not _DENIED.search(piece)
            and not re.search(r"\bmuc phat .{0,25}\b(?:chua|khong) (?:co|neu|duoc neu)\b", piece)
            for piece in penalty
        ):
            return "Giữ đúng hậu quả nêu trong đề. Chi tiết về hình thức xử lý hoặc tiền phạt cần có căn cứ trong đoạn trích."
        if self.kind == "reference" and not any(
            re.search(r"\b(?:xu ly|xu phat|che tai|hau qua)\b.+\b(?:theo|dan chieu|dieu khac)\b", p)
            or re.search(r"\bdan chieu\b.+\b(?:xu ly|xu phat|che tai|hau qua)\b", p)
            for p in penalty
        ):
            return "Xác định chế tài dưới dạng dẫn chiếu tới điều xử lý trong cùng văn bản."
        if self.kind == "remedy":
            head = " ".join(normalize_for_search(self.remedy_action).split()[:2])
            if not any(head in p or _REMEDY_PARAPHRASE.search(p) for p in penalty):
                return "Nêu biện pháp khắc phục cụ thể trong câu trích, thay vì chỉ nêu tên chung của chế tài."
        if self.kind == "fine" and any(_LATE_INVERTED.search(piece) for piece in disp):
            return "Khoản phạt gắn với việc quá hạn. Quy định được hàm ý là thực hiện đúng hạn."
        return None


def _pieces(texts: list[str]):
    for text in texts:
        for piece in _SPLIT_SENTENCE.split(text):
            if piece := normalize_for_search(piece):
                yield piece


def _consequence(clause: ClassroomClause, sentence: str) -> ClassroomConsequence | None:
    actor_type = _ACTOR.match(clause.actor)
    if actor_type is None or clause.excluded:
        return None
    if match := _REFERENCE.fullmatch(sentence):
        if normalize_for_search(match["actor"]) not in {
            normalize_for_search(actor_type[0]), normalize_for_search(clause.actor),
        }:
            return None
        if normalize_for_search(clause.modal) not in {"phai", "co nghia vu", "co trach nhiem"}:
            return None
        # Match the failed act to the main obligation. A lead verb describing
        # the organisation of the act does not make the act a separate duty.
        action = normalize_for_search(clause.action)
        action = re.sub(r"^(?:to chuc|tien hanh|thuc hien) ", "", action)
        if not (action == normalize_for_search(match["breach"])
                or action.startswith(normalize_for_search(match["breach"]) + " ")):
            return None
        if _NESTED_SCOPE.search(match["effect"].removeprefix("bị xử lý").removeprefix("bị xử phạt")):
            return None
        return ClassroomConsequence(f'{match["actor"]} không {match["breach"]}', match["effect"], "reference")
    if match := _REMEDY.fullmatch(sentence):
        if normalize_for_search(match["actor"]) not in {
            normalize_for_search(actor_type[0]), normalize_for_search(clause.actor),
        } or not _EXPLICIT_REMEDY.match(match["act"]) or _NESTED_SCOPE.search(match["act"]):
            return None
        if normalize_for_search(clause.modal) not in {"khong duoc", "phai", "co nghia vu", "co trach nhiem"}:
            return None
        return ClassroomConsequence(f'{match["actor"]} vi phạm yêu cầu nêu trên', match["effect"], "remedy", match["act"])
    return None


def _fine_clause(text: str) -> ClassroomClause | None:
    match = _FINE.fullmatch(text)
    late = _LATE_CONDUCT.fullmatch(match["who"]) if match else None
    if late is None or not _ACTOR.match(late["actor"]) or _NESTED_SCOPE.search(match["who"]):
        return None
    return ClassroomClause(
        late["actor"], "", "", None,
        consequence=ClassroomConsequence(
            match["who"] + " sau thời hạn quy định", match["effect"], "fine",
            implied_conduct=late["act"], fine_amount=match["amount"].lower(),
        ),
    )


def _conduct(text: str) -> ClassroomClause | None:
    if exception := _EXCEPTION.fullmatch(text):
        text, excluded = exception["main"], exception["excluded"]
    else:
        excluded = None
    parallel = _PARALLEL.fullmatch(text) if excluded is None else None
    match = _OPERATIVE.fullmatch(parallel["head"] if parallel else text)
    if match is None or not _ACTOR.match(match["actor"]):
        return None
    if match["modal"].casefold() == "không phải" and re.match(r"là\b", match["action"], re.I):
        return None
    if any(_NESTED_SCOPE.search(part) for part in (match["actor"], match["action"], excluded or "")):
        return None
    companions = ()
    if parallel:
        tail = parallel["tail"]
        if _NESTED_SCOPE.search(tail) or _ACTOR.match(tail.strip()) or _PREDICATE.match(tail):
            return None
        companions = ((parallel["modal"].strip(), tail.strip()),)
    return ClassroomClause(match["actor"], match["modal"].strip(), match["action"].strip(), excluded, companions)


def classroom_clause(query: str) -> ClassroomClause | None:
    quotes = list(_QUOTE.finditer(query))
    if len(quotes) not in (1, 2) or len(query) > 1600:
        return None
    frame = normalize_for_search(query[:quotes[0].start()])
    task = normalize_for_search(query[quotes[-1].end():])
    literal_parts = bool(_LITERAL_PARTS_TASK.fullmatch(task))
    if not _FRAME.search(frame) or not (literal_parts or _TASK.search(task)):
        return None
    # A full task asking to identify the elements of the quote can name an
    # application condition. Keep the scope check for any additional request.
    if _OUTSIDE_SCOPE.search(re.sub(r"^gia su ", "", frame)) or (
        not literal_parts and _OUTSIDE_SCOPE.search(task)
    ):
        return None
    if len(quotes) == 2 and not re.fullmatch(r"[\s,;:.]*", query[quotes[0].end():quotes[1].start()]):
        return None
    outside = query[:quotes[0].start()] + " " + query[quotes[-1].end():]
    if re.search(r"\bnếu\b", outside, re.IGNORECASE):
        return None
    parsed = parse_legal_query(outside)
    if parsed.out_of_corpus_law_mentioned or any(ref.law_code for ref in parsed.citations):
        return None
    text = " ".join(
        " ".join(next(value for value in quote.groups() if value).split()) for quote in quotes
    )
    if not text or len(text) > 650 or "..." in text or "…" in text:
        return None
    if fine := _fine_clause(text):
        return fine if len(quotes) == 1 else None
    sentences = re.split(r"(?<=[.])\s+(?=[A-ZÀ-Ỹ])", text)
    if len(sentences) == 1 and len(quotes) == 1:
        if len(text) > 360:
            return None
        condition = _LEADING_CONDITION.fullmatch(text)
        if condition or literal_parts:
            quoted = parse_legal_query(text)
            if quoted.out_of_corpus_law_mentioned or any(ref.law_code for ref in quoted.citations):
                return None
        if condition:
            premise = condition["condition"]
            if _NESTED_SCOPE.search(premise) or _CONDITION_QUALIFIER.search(premise):
                return None
            clause = _conduct(condition["operative"])
            if clause is None or clause.companions:
                return None
            return replace(clause, condition_prefix=premise)
        return _conduct(text)
    if len(sentences) != 2 or not (clause := _conduct(sentences[0])):
        return None
    consequence = _consequence(clause, sentences[1])
    return replace(clause, consequence=consequence) if consequence else None
