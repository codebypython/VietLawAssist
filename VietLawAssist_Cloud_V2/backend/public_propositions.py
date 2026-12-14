"""Resolve a narrow class of propositions from the supplied law and actual facts."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date
from typing import Sequence

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search
from VietLawAssist_Cloud_V2.rag.effective_text import vietnam_today
from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


# Revisions in the course corpus. A fingerprint identifies the excerpt only.
# The loader retains the original verification status, including for curated text.
_REVISIONS = {
    "HP2013_D2": ("2014-01-01", "00a4522311bdd7c0ef5a4fe604fe57d653863efe47d4a5a6af74a9b88bcc1dae"),
    "HP2013_D69": ("2014-01-01", "b89fd62474d395d39aced93ec49b8d8eb5230592e0f099389fe994b98589d39c"),
    "HP2013_D102": ("2014-01-01", "a4e3060c530ab355f4fcaa64e64413f70cd54b2a2e088c3750311807307f68ef"),
    "HP2013_D16": ("2014-01-01", "ef52be758d1be97501ec1ca14893dadfe07815c06e2bf04a999bd9e82e664c0d"),
    "XLVPHC2012_D3": ("2013-07-01", "db6977a8f46fadc96a4d26b18d522e7c8c59f7162548687a1c9e582b11eb4e86"),
    "XLVPHC2012_D21": ("2013-07-01", "9acb0a324a4a916cda7d91731666a4a4acb9187327d60e3082a7df071d8aec58"),
    "BLHS2015_D32": ("2018-01-01", "4de8e2997e01ec1e2cd2905468ad3ef809e706d5822e5db12f4285d2f43c3d0a"),
    "HP2013_D31": ("2014-01-01", "6804cc8e3edd1024bfc7e61536867fbb1ed31d5802d3c0f10eff58fb0d8ac033"),
    "HP2013_D27": ("2014-01-01", "b2a2b98ba5be365142892ea6e670a33162dcd877e9b2bc8548bb6fa94648703c"),
    "BLHS2015_D17": ("2018-01-01", "85e81420205b5df2e55106f6d711ad98e9d08976a4ee0443a512b433cd3e377a"),
}


@dataclass(frozen=True)
class Finding:
    references: tuple[str, ...]
    explanation: str

    dated_digests: dict[str, str] | None = None

    def render(self, evidence: Sequence[RetrievedDoc]) -> str | None:
        for doc_id in self.references:
            law, number = doc_id.split("_D")
            effective, digest = _REVISIONS[doc_id]
            matching = [d for d in evidence if d.doc_id == doc_id]
            if len(matching) != 1:
                return None
            doc = matching[0]
            if (not doc.is_active or doc.law_code != law or doc.doc_type != "article"
                    or doc.article_number != int(number) or doc.effective_date != effective
                    or doc.verification_status not in {"curated_unverified", "verified_official"}
                    or hashlib.sha256(" ".join(doc.content.split()).encode()).hexdigest() not in {digest, (self.dated_digests or {}).get(doc_id)}):
                return None
        return self.explanation


_TAIL = r"(?: dung hay sai| dung sai| dung khong)?(?: hay)?(?: giai thich(?: vi sao)?)?"
_TASK = r"(?:nhan dinh(?: sau(?: day)?)? )?(?:(?:dung hay sai|dung sai) )?"
_DATE = re.compile(r"^(?:ap dung phap luat viet nam )?(?:tai |vao )?ngay (\d{1,2}) (\d{1,2}) (\d{4}) ")
_INNOCENCE = (
    "Theo khoản 1 Điều 31 Hiến pháp 2013, người bị buộc tội được coi là không có tội cho đến khi "
    "được chứng minh theo trình tự luật định và có bản án kết tội của Tòa án đã có hiệu lực pháp luật. "
    "Cả hai điều kiện phải cùng được đáp ứng.\n\n"
    "Tuyên án và thời điểm bản án có hiệu lực có thể khác nhau. Ví dụ, bản án kết tội sơ thẩm "
    "đã được tuyên nhưng chưa có hiệu lực thì người bị buộc tội vẫn được suy đoán vô tội. "
    "Chỉ từ việc đã tuyên án chưa thể kết luận nguyên tắc này chấm dứt."
)
_INTENT = (
    "Theo khoản 1 Điều 17 BLHS 2015, đồng phạm là trường hợp có hai người trở lên cố ý cùng "
    "thực hiện một tội phạm. Số người và quan hệ nhân quả chưa chứng minh được ý chí cùng phạm tội.\n\n"
    "Ví dụ, hai người làm việc độc lập, cùng vô ý vi phạm quy tắc an toàn và cùng góp phần "
    "gây ra một hậu quả thì không phải là đồng phạm. Họ không cùng cố ý thực hiện một tội phạm. "
    "Trách nhiệm của từng người, nếu có, vẫn cần được xét riêng."
)
_FALSE_BASIS = re.compile(
    r"(?:(?:chi can )?(?:viec )?(?:co )?hai nguoi (?:cung )?(?:(?:gop phan )?dan den|gay ra) "
    r"(?:cung )?mot hau qua (?:la )?(?:da )?du de xac dinh (?:ho la )?dong pham"
    r"|hai nguoi (?:cung )?vo y gay (?:mot hau qua|thiet hai) la dong pham)"
)
_TRUE_BASIS = re.compile(
    r"(?:hai nguoi (?:cung )?vo y gay (?:mot hau qua|thiet hai) khong phai la dong pham"
    r"|dong pham doi hoi (?:co )?hai nguoi tro len co y cung thuc hien mot toi pham)"
)
_UNSUPPORTED_VERDICT = re.compile(
    r"chi can (?:toa an (?:da )?tuyen ban an ket toi thi nguyen tac suy doan vo toi "
    r"khong con ap dung(?: voi (?P<target>[a-z]+))?|co ban an so tham ket toi la co the coi nguoi bi buoc toi la co toi)"
)
_PRESUMED_INNOCENT = re.compile(
    r"(?:bi cao|nguoi bi buoc toi) van duoc suy doan vo toi khi ban an ket toi chua co hieu luc phap luat"
)
_AGE_STATE = r"(?:(?:da|chua|khong) )?(?:du tuoi|dat dieu kien (?:ve )?(?:do )?tuoi)"
_OFFICE = r"(?: dai bieu (?:quoc hoi|hoi dong nhan dan))?"
_AGE = re.compile(
    r"(?P<name>[a-z]{1,16}) la cong dan viet nam (?:(?:dung|du) )?(?P<age>[1-9][0-9]?) tuoi(?: tron)?"
    r"(?: (?P<asof>(?:vao |tinh den )?ngay \d{1,2} \d{1,2} \d{4}))?"
    r"(?: va dap ung cac dieu kien (?:khac|ngoai do tuoi)(?: de thuc hien quyen bau cu ung cu dai bieu quoc hoi)?)?"
    r" (?:nhan dinh|menh de) (?P=name) "
    rf"(?P<vote>{_AGE_STATE}) (?:de )?(?:bau cu|bo phieu bau){_OFFICE} "
    rf"(?:nhung|va)(?: cung)? (?P<stand>{_AGE_STATE}) (?:de )?ung cu{_OFFICE}"
    + _TAIL + r"(?: neu can cu(?: phap ly)?)?"
)
_NEGLIGENT_ACTS = re.compile(
    r"(?P<one>[a-z]+) va (?P<two>[a-z]+) (?:lam viec|tac nghiep|hanh dong) (?:doc lap|rieng(?: re)?) "
    r"(?:moi nguoi )?(?:deu )?vo y (?:vi pham quy tac an toan|bo sot (?:mot )?buoc an toan) "
    r"(?:va )?(?:moi (?:sai sot|thieu sot|hanh vi)|hanh vi cua moi nguoi) (?:deu )?"
    r"gop (?:vao|phan (?:gay ra|dan den)) (?:cung )?mot hau qua "
    r"(?:vi (?:co hau qua chung|hau qua co nguyen nhan tu ca hai nguoi) nen )?"
    r"(?:(?:bat buoc|phai|co the) (?:xem|coi) )?(?:ho|(?:ca )?hai nguoi) la dong pham"
    r"(?: ket luan (?:do|nay))?" + _TAIL
)


def _age_finding(query: str, voter: re.Match[str]) -> Finding | None:
    # Search normalization collapses Hà and Hạ. Compare the labels in the
    # original clauses before using the age of the person described.
    tokens = re.findall(r"[^\W_]+", query.casefold())
    words = [normalize_for_search(token) for token in tokens]
    subjects = [tokens[i] for i in range(len(tokens)) if words[i] == voter["name"] and (
        words[i+1:i+4] == ["la", "cong", "dan"] or words[i-2:i] in (["nhan", "dinh"], ["menh", "de"])
    )]
    if len(subjects) != 2 or subjects[0] != subjects[1]:
        return None
    if stamp := voter["asof"]:
        if not _valid_date(stamp.split()[-3:]):
            return None
        if _DATE.match(normalize_for_search(query)):
            return None
    age = int(voter["age"])
    assertions = tuple(not voter[key].startswith(("chua ", "khong ")) for key in ("vote", "stand"))
    conditions = age >= 18, age >= 21
    result = "ĐÚNG" if conditions == assertions else "SAI"
    vote, stand = ("đủ" if meets else "chưa đủ" for meets in conditions)
    checks = ["đúng" if actual == claim else "sai" for actual, claim in zip(conditions, assertions)]
    return Finding(("HP2013_D27",), (
        f"{result}.\n\nĐiều 27 Hiến pháp 2013 quy định công dân từ đủ 18 tuổi được bầu cử, "
        "từ đủ 21 tuổi được ứng cử vào Quốc hội, Hội đồng nhân dân. Việc thực hiện các quyền này do luật định.\n\n"
        f"Ở tuổi {age}, người này {vote} tuổi bầu cử (vế thứ nhất {checks[0]}) "
        f"và {stand} tuổi ứng cử (vế thứ hai {checks[1]}). Nhận định chỉ đúng khi cả hai vế cùng đúng. "
        "Ví dụ, công dân vừa đủ 18 tuổi đã đạt điều kiện tuổi bầu cử nhưng còn thiếu ba năm để đạt "
        "điều kiện tuổi ứng cử. Đạt ngưỡng tuổi không tự bảo đảm việc thực hiện quyền."
    ))


def _split(norm: str) -> tuple[str, str]:
    facts, _, claim = norm.partition(" nhan dinh ")
    if not claim:
        facts, claim = "", norm
    claim = re.sub("^" + _TASK, "", claim)
    return facts, re.sub(_TAIL + "$", "", claim)


def _valid_date(parts: Sequence[str]) -> bool:
    try:
        day, month, year = map(int, parts)
        return date(2018, 1, 1) <= date(year, month, day) <= vietnam_today()
    except ValueError:
        return False


def _undated(norm: str) -> str | None:
    if match := _DATE.match(norm):
        if not _valid_date(match.groups()):
            return None
        norm = norm[match.end():]
    return norm


def classify(query: str) -> Finding | None:
    """Keep compound, historical, foreign and ambiguous propositions in general analysis."""
    if len(query) > 1200 or re.search(r"[<>=≠¬+]", query):
        return None
    parsed = parse_legal_query(query)
    if parsed.citations or parsed.out_of_corpus_law_mentioned or parsed.historical_laws:
        return None
    norm = normalize_for_search(query)
    norm = _undated(norm)
    if not norm:
        return None
    if voter := _AGE.fullmatch(norm):
        return _age_finding(query, voter)
    if re.search(r"\b(?:19|20)\d{2}\b", norm):
        return None
    if acts := _NEGLIGENT_ACTS.fullmatch(norm):
        if acts["one"] == acts["two"]:
            return None
        return Finding(("BLHS2015_D17",), "SAI.\n\n" + _INTENT +
                       "\n\nTrong đề, mỗi người hành động độc lập và đều vô ý. "
                       "Hậu quả chung có nguyên nhân từ cả hai hành vi, nhưng thiếu yếu tố cùng cố ý.")
    facts, claim = _split(norm)
    judgment = re.fullmatch(
        r"toa an (?:cap )?so tham tuyen ban an ket toi (?P<party>[a-z]+) "
        r"(?:de bai xac dinh )?ban an chua co hieu luc phap luat", facts,
    )
    if not facts or judgment:
        if verdict := _UNSUPPORTED_VERDICT.fullmatch(claim):
            if verdict["target"] and (not judgment or verdict["target"] != judgment["party"]):
                return None
            return Finding(("HP2013_D31",), "SAI.\n\n" + _INNOCENCE)
        if _PRESUMED_INNOCENT.fullmatch(claim):
            return Finding(("HP2013_D31",), "ĐÚNG.\n\n" + _INNOCENCE)
    if not facts or re.fullmatch(
        r"[a-z]+ va [a-z]+ lam viec doc lap (?:moi nguoi deu )?vo y vi pham quy tac an toan "
        r"va (?:hanh vi cua moi nguoi deu )?gop phan dan den cung mot hau qua", facts,
    ):
        if _FALSE_BASIS.fullmatch(claim):
            return Finding(("BLHS2015_D17",), "SAI.\n\n" + _INTENT)
        if _TRUE_BASIS.fullmatch(claim):
            return Finding(("BLHS2015_D17",), "ĐÚNG.\n\n" + _INTENT)
    return None


_FINE = (
    "**Điểm chung.** Cả hai lĩnh vực đều cho phép phạt tiền đối với cá nhân khi có căn cứ luật định. "
    "Điểm khác là phạt tiền có thể giữ vai trò gì trong quyết định xử lý.\n\n"
    "| Tiêu chí | Xử phạt vi phạm hành chính | Hình phạt đối với người phạm tội |\n"
    "|---|---|---|\n"
    "| Căn cứ | Điểm b khoản 1 Điều 21 và khoản 2 Điều 21 Luật Xử lý vi phạm hành chính "
    "| Điểm b khoản 1 Điều 32 và điểm e khoản 2 Điều 32 BLHS 2015 |\n"
    "| Vai trò chính | Phạt tiền chỉ được quy định và áp dụng là hình thức xử phạt chính. "
    "| Phạt tiền có thể là hình phạt chính khi điều luật tương ứng cho phép. |\n"
    "| Vai trò bổ sung | Không được cộng thêm phạt tiền như một hình thức xử phạt bổ sung. "
    "| Có thể là hình phạt bổ sung nếu luật cho phép và chưa áp dụng phạt tiền làm hình phạt chính cho tội đó. |\n\n"
    "**Ví dụ.** Không thể vừa cảnh cáo vừa cộng phạt tiền như một biện pháp xử phạt bổ sung cho cùng "
    "một vi phạm hành chính. Trong vụ án hình sự, nếu điều luật cho phép, Tòa án có thể tuyên phạt tù "
    "là hình phạt chính và phạt tiền bổ sung. Nếu tiền đã là hình phạt chính thì không áp dụng lại "
    "phạt tiền bổ sung đối với cùng tội phạm."
)
_POWERS = (
    "**Việc giao Tòa án thực hiện quyền tư pháp phù hợp với nguyên tắc quyền lực nhà nước thống nhất.** "
    "Theo khoản 2 Điều 2 Hiến pháp 2013, tất cả quyền lực nhà nước thuộc về Nhân dân. "
    "Khoản 3 Điều 2 Hiến pháp 2013 xác định quyền lực nhà nước là thống nhất, có sự phân công, "
    "phối hợp, kiểm soát giữa các cơ quan nhà nước trong việc thực hiện các quyền lập pháp, hành pháp và tư pháp.\n\n"
    "Theo khoản 1 Điều 102 Hiến pháp 2013, Tòa án nhân dân là cơ quan xét xử, thực hiện quyền tư pháp. "
    "Đây là phân công chức năng trong cùng một hệ thống quyền lực. Thống nhất về nguồn gốc quyền lực "
    "không có nghĩa là một cơ quan làm thay tất cả các cơ quan khác.\n\n"
    "Ví dụ, khi xét xử một tranh chấp, Tòa án căn cứ vào luật để ra phán quyết. Việc thực hiện chức năng "
    "xét xử riêng không làm Tòa án trở thành một nguồn quyền lực tách khỏi Nhân dân."
)
_EQUAL = (
    "Theo khoản 1 Điều 16 Hiến pháp 2013, mọi người đều bình đẳng trước pháp luật. "
    "Khoản 2 Điều 16 Hiến pháp 2013 cấm phân biệt đối xử trong đời sống chính trị, dân sự, kinh tế, "
    "văn hóa, xã hội. Khi các điều kiện pháp lý như nhau, cơ quan áp dụng pháp luật phải dùng cùng "
    "tiêu chí hợp pháp, không được tùy tiện thiên vị hay loại trừ một người.\n\n"
    "**Ví dụ trong giáo dục.** Hai sinh viên cùng học một lớp, làm cùng một đề thi và được chấm "
    "theo cùng thang điểm. Người giải đúng nhiều câu hơn có thể đạt 9 điểm, người kia đạt 7 điểm. "
    "Sự chênh lệch phản ánh chất lượng bài làm. Nếu hai bài làm như nhau mà một sinh viên bị trừ điểm "
    "chỉ vì quê quán thì đó là đối xử phân biệt.\n\n"
    "Bình đẳng đòi hỏi áp dụng nhất quán các điều kiện và bảo vệ quyền của mỗi người. "
    "Không thể suy ra mọi người phải nhận kết quả như nhau."
)


def _administrative_parties(first: str, other: str) -> str:
    return (
        "Theo điểm d khoản 1 Điều 3 Luật Xử lý vi phạm hành chính, một hành vi vi phạm hành chính "
        "chỉ bị xử phạt một lần. Cũng tại điểm này, khi nhiều người cùng thực hiện một hành vi "
        "vi phạm hành chính thì mỗi người vi phạm đều bị xử phạt về hành vi đó.\n\n"
        f"Việc đã xử phạt {first} giải quyết trách nhiệm của {first}. Khi {other} cũng được xác định "
        f"là người vi phạm và có đủ căn cứ xử phạt, quyết định đối với {other} xử lý trách nhiệm "
        f"riêng của người này. Đó không phải là xử phạt {first} lần thứ hai.\n\n"
        f"Ngược lại, nếu lại xử phạt chính {first} về cùng hành vi đã bị xử phạt thì vi phạm "
        "nguyên tắc một lần. Chỉ có mặt tại nơi xảy ra sự việc chưa đủ để quy trách nhiệm."
    )


_FIRST_FINE = re.compile(
    r"(?:nguoi co tham quyen|co quan co tham quyen) da (?:quyet dinh )?(?:xu )?phat "
    r"(?P<subject>[a-z]+)(?: ve (?:mot )?(?:hanh vi )?vi pham hanh chinh)?"
)
_JOINT = re.compile(
    r"(?P<one>[a-z]+) va (?P<two>[a-z]+) (?:(?:deu )?duoc xac dinh )?"
    r"cung thuc hien (?:dung )?(?:mot hanh vi vi pham hanh chinh|hanh vi do)"
)
_ONE_RULE = r"(?:nguyen tac )?(?:chi )?(?:xu phat (?:mot|1) lan(?: cho moi hanh vi)?|moi hanh vi vi pham hanh chinh chi bi xu phat mot lan)"
_WHY_FINE = re.compile(
    r"(?:hay )?(?:giai thich )?(?:tai|vi) sao (?P<who>[a-z]+) (?:van )?(?:co the )?bi xu phat"
    rf"(?: ve hanh vi (?:do|nay))?(?: ma van bao dam {_ONE_RULE})?"
)
_SECOND_FINE = re.compile(
    r"(?:viec )?(?:ban hanh quyet dinh )?xu phat (?P<who>[a-z]+) co vi pham "
    rf"{_ONE_RULE} khong(?: giai thich(?: can cu)?)?"
)


def _participant_reasoning(query: str, text: str) -> str | None:
    """Resolve two co-participants, the person sanctioned and the person asked about."""
    joint = _JOINT.search(text)
    action = _FIRST_FINE.search(text)
    if not joint or not action:
        return None
    before, after = sorted((joint, action), key=lambda m: m.start())
    if before.start() or before.end()+1 != after.start():
        return None
    if (joint[0].endswith("hanh vi do") and "vi pham hanh chinh" not in action[0]):
        return None
    prompt = text[after.end():].strip()
    target = _SECOND_FINE.fullmatch(prompt)
    who = target or _WHY_FINE.fullmatch(prompt)
    parties = {joint["one"], joint["two"]}
    if (not who or len(parties) != 2 or {action["subject"], who["who"]} != parties):
        return None
    # Keep diacritics and reject ambiguous case-folding (e.g. Hà and Hạ).
    labels: dict[str, str] = {}
    for token in re.findall(r"[^\W\d_]+", query):
        word = normalize_for_search(token)
        if word in parties:
            if token != labels.setdefault(word, token):
                return None
    if labels.keys() != parties:
        return None
    conclusion = "**Không.** " if target else ""
    return conclusion + _administrative_parties(labels[action['subject']], labels[who['who']])


# Cover only requests about the placement of judicial power, not specific
# proceedings or another institution's power to change the outcome of a case.
_POWER_TERMS = re.compile(
    r"(?:quyen luc nha nuoc|quyen tu phap|chuc nang tu phap|toa an(?: nhan dan)?|"
    r"(?:tham quyen )?xet xu|phan cong|phoi hop|kiem soat|thong nhat|"
    r"thuoc ve nhan dan|nguyen tac|co che|duoc to chuc|duoc dat|"
    r"can cu hien dinh|hien phap(?: nam)? 2013|"
    r"giai thich|vi tri|tai sao|vi sao|thuc hien|the hien|nhu the nao|o dau|"
    r"trong|cua|voi|khi|hay|va|vay|la|do|theo|ve|quyen luc)\b"
)
_FINE_TERMS = re.compile(
    r"(?:phat tien|tien phat|tien|quyet dinh hinh phat|hinh (?:phat|thuc)|che tai|"
    r"(?:xu phat )?(?:vi pham )?hanh chinh|hinh su|ca nhan|nguoi pham toi|"
    r"doi chieu|so sanh|phan biet|ap dung|co the|chinh|bo sung|"
    r"dieu kien nao|khi nao|tung linh vuc|moi linh vuc|vai tro|tu cach|"
    r"doi voi|trong|voi|va|la|hay|hoac|o|duoc|khi|cua|ve)\b"
)


def _covers(text: str, legal_terms: re.Pattern[str], requirements: tuple[str, ...]) -> bool:
    if not all(re.search(rf"\b(?:{part})\b", text) for part in requirements):
        return False
    for word in legal_terms.finditer(text):
        if word.start() and text[word.start()-1] != " ":
            return False
    return not legal_terms.sub("", text).strip()


_CONSTITUTION = r"hien phap(?: nam)? 2013"
_CONSTITUTIONAL_BASIS = rf"(?:(?:khoan 3 )?dieu 2 )?{_CONSTITUTION}"
_POWER_ATTRIBUTION = (
    rf"(?:(?:(?:theo|can cu) )?{_CONSTITUTIONAL_BASIS}(?: quy dinh(?: rang)?)? )?"
)
_POWER_TASK = (
    r"(?: (?:hay )?(?:giai thich(?: vi sao)?|(?:neu|trinh bay) (?:can cu(?: phap ly)?"
    r"(?: va y nghia)?|y nghia)|(?:cho|lay|neu) (?:mot )?(?:phan )?vi du"
    r"|minh hoa(?: bang (?:mot )?vi du)?))*"
)
_POWER_SUBJECT = r"quyen luc nha nuoc"
_POWER_FIELD = r"(?:lap phap|hanh phap|tu phap)"
_POWER_FIELDS = rf"(?:quyen )?{_POWER_FIELD} (?:va )?(?:quyen )?{_POWER_FIELD} (?:va )?(?:quyen )?{_POWER_FIELD}"
_POWER_MECHANISM = r"(?:phan cong|phoi hop|kiem soat)"
_POWER_MECHANISMS = rf"{_POWER_MECHANISM} (?:va )?{_POWER_MECHANISM} (?:va )?{_POWER_MECHANISM}"
_POWER_SCOPE = rf"(?:khi|trong viec) thuc hien (?:cac )?(?P<fields>{_POWER_FIELDS})"
_POWER_UNITY = rf"{_POWER_SUBJECT} (?:la )?(?P<separate>khong )?thong nhat"
_POWER_CLAIM = re.compile(
    rf"{_POWER_UNITY}(?: (?:(?:va|dong thoi|nhung|song) )?"
    rf"(?P<no_mechanisms>khong )?co (?:su )?(?P<mechanisms>{_POWER_MECHANISMS}) "
    rf"giua cac co quan nha nuoc {_POWER_SCOPE})?"
)
_POWER_ABSOLUTE_SEPARATION = re.compile(
    rf"{_POWER_SUBJECT} (?:duoc )?(?:tach|chia|phan chia) thanh ba (?:quyen|nhanh quyen luc) "
    r"(?:hoan toan doc lap|doc lap tuyet doi)"
)
_POWER_SINGLE_ACTOR = re.compile(
    rf"(?:vi {_POWER_SUBJECT} (?:la )?thong nhat nen )?"
    rf"mot co quan nha nuoc (?:(?:duy nhat thuc hien(?: ca ba)?|thuc hien (?:ca|toan bo) ba) )"
    rf"(?P<fields>{_POWER_FIELDS})"
)
_POWER_FRAME = re.compile(
    rf"{_TASK}{_POWER_ATTRIBUTION}(?P<claim>.+?)(?: dung hay sai| dung sai)?{_POWER_TASK}"
)
_POWER_REFERENCE = (
    "Khoản 3 Điều 2 Hiến pháp 2013 quy định quyền lực nhà nước là thống nhất, có sự phân công, "
    "phối hợp và kiểm soát giữa các cơ quan nhà nước khi thực hiện các quyền lập pháp, hành pháp "
    "và tư pháp. Ba cơ chế này cùng tồn tại trong một hệ thống quyền lực nhà nước."
)
_POWER_GENERIC_EXAMPLE = (
    "Ví dụ, cơ quan lập pháp ban hành luật. Khi giải quyết tranh chấp, Tòa án căn cứ vào luật "
    "để xét xử. Việc thực hiện các chức năng khác nhau phù hợp với nguyên tắc quyền lực nhà "
    "nước thống nhất và minh họa sự phân công quyền lực."
)


# The dated official edition preserves a different placement of the grave
# accent in "hòa". Each full text is verified independently.
_POWER_EXAMPLE_DATED_DIGESTS = {
    "HP2013_D69": "d3e2531f2b3e0f0ad737e6c9f41c8592d551328de2079ae09b784fce9516a4a3",
    "HP2013_D102": "413ee674fff2c2b8bf7e06d97cfbd9e9e4d222971a345e804d9c4c305fd08f81",
}
_POWER_INSTITUTIONAL_EXAMPLE = Finding(
    ("HP2013_D69", "HP2013_D102"),
    "Ví dụ, Quốc hội thực hiện quyền lập hiến và quyền lập pháp theo Điều 69 Hiến pháp 2013. "
    "Tòa án nhân dân xét xử và thực hiện quyền tư pháp theo Điều 102 Hiến pháp 2013. "
    "Sự phân công này minh họa cách các cơ quan thực hiện những chức năng khác nhau "
    "trong một hệ thống quyền lực nhà nước thống nhất.",
)


def _institutional_example(evidence: Sequence[RetrievedDoc], as_of: date) -> Finding | None:
    example = _POWER_INSTITUTIONAL_EXAMPLE
    for article_id in example.references:
        articles = [doc for doc in evidence if doc.doc_id == article_id]
        if len(articles) != 1:
            return None
        doc = articles[0]
        effective, raw_digest = _REVISIONS[article_id]
        content_digest = hashlib.sha256(" ".join(doc.content.split()).encode()).hexdigest()
        if (doc.doc_type != "article" or doc.law_code != "HP2013"
                or f"HP2013_D{doc.article_number}" != article_id
                or not doc.is_active or doc.effective_date != effective
                or as_of < date.fromisoformat(effective)
                or doc.verification_status != "verified_official" or not doc.verification_source
                or content_digest not in {raw_digest, _POWER_EXAMPLE_DATED_DIGESTS[article_id]}):
            return None
    return example


def constitutional_powers(query: str, *, as_of: date, evidence: Sequence[RetrievedDoc] = ()) -> Finding | None:
    """Resolve an unqualified statement about the organisation of state power."""
    if not date(2014, 1, 1) <= as_of <= vietnam_today():
        return None
    if len(query) > 1200 or re.search(r"[<>=≠¬+]", query):
        return None
    parsed = parse_legal_query(query)
    if (parsed.out_of_corpus_law_mentioned or parsed.historical_laws
            or set(parsed.mentioned_laws) - {"HP2013"}
            or len(parsed.citations) > 1
            or any(ref.law_code != "HP2013" or ref.article_number != 2 or ref.clause_number not in {3, None}
                   for ref in parsed.citations)):
        return None
    frame = _POWER_FRAME.fullmatch(normalize_for_search(query))
    if not frame:
        return None
    claim = frame["claim"]
    reason = ""
    if match := _POWER_CLAIM.fullmatch(claim):
        if match["mechanisms"] and (
            len(set(re.findall(_POWER_MECHANISM, match["mechanisms"]))) != 3
            or len(set(re.findall(_POWER_FIELD, match["fields"]))) != 3
        ):
            return None
        if match["separate"]:
            reason = "Nhận định phủ nhận tính thống nhất của quyền lực nhà nước."
        elif match["no_mechanisms"]:
            reason = "Nhận định phủ nhận các cơ chế được Hiến pháp quy định."
    elif _POWER_ABSOLUTE_SEPARATION.fullmatch(claim):
        reason = "Phân công, phối hợp và kiểm soát loại trừ cách hiểu ba quyền độc lập tuyệt đối."
    elif (single_actor := _POWER_SINGLE_ACTOR.fullmatch(claim)) and (
        len(set(re.findall(_POWER_FIELD, single_actor["fields"]))) == 3
    ):
        reason = "Kết luận một cơ quan thực hiện toàn bộ ba quyền đi ngược nguyên tắc phân công."
    else:
        return None
    verdict = "SAI" if reason else "ĐÚNG"
    if reason:
        reason += "\n\n"
    reference = f"{verdict}.\n\n{reason}{_POWER_REFERENCE}\n\n"
    if example := _institutional_example(evidence, as_of):
        return Finding(("HP2013_D2", *example.references), reference + example.explanation, _POWER_EXAMPLE_DATED_DIGESTS)
    return Finding(("HP2013_D2",), reference + _POWER_GENERIC_EXAMPLE)



def explain(query: str) -> Finding | None:
    """Match whole requests and decline unsupported subquestions."""
    if len(query) > 1000:
        return None
    parsed = parse_legal_query(query)
    if parsed.citations or parsed.out_of_corpus_law_mentioned or parsed.historical_laws:
        return None
    text = _undated(normalize_for_search(query))
    if not text:
        return None
    if re.fullmatch(
        r"(?:hay )?(?:so sanh|phan biet) (?:kha nang ap dung )?phat tien "
        r"(?:voi tu cach (?:che tai|hinh phat) chinh (?:hoac|va) bo sung )?"
        r"trong (?:xu phat )?(?:vi pham )?hanh chinh (?:va|voi) (?:trong )?"
        r"(?:hinh su|(?:viec )?quyet dinh hinh phat) doi voi (?:ca nhan|nguoi pham toi)", text,
    ):
        return Finding(("BLHS2015_D32", "XLVPHC2012_D21"), _FINE)
    if re.fullmatch(
        r"(?:mot sinh vien cho rang vi toa an nhan dan thuc hien quyen tu phap nen nguyen tac "
        r"quyen luc nha nuoc la thong nhat khong the duoc duy tri )?"
        r"(?:hay )?(?:giai thich|tai sao|vi sao) "
        r"(?:cach hien phap dung hoa chuc nang tu phap cua toa an voi nguyen tac thong nhat quyen luc nha nuoc"
        r"|toa an(?: nhan dan)? thuc hien quyen tu phap ma quyen luc nha nuoc van thong nhat)"
        r"(?: theo hien phap(?: nam)? 2013)?", text,
    ):
        return Finding(("HP2013_D2", "HP2013_D102"), _POWERS)
    if re.fullmatch(
        r"(?:hay )?giai thich (?:y nghia (?:cua )?)?(?:nguyen tac )?(?:moi nguoi deu )?binh dang truoc phap luat"
        r"(?: theo hien phap(?: nam)? 2013)?(?: trong (?:linh vuc )?giao duc)?"
        r"(?: (?:cho|neu|lay) (?:mot )?vi du(?: trong (?:linh vuc )?giao duc)?)?"
        r"(?: phan biet voi viec moi nguoi deu nhan ket qua nhu nhau)?", text,
    ):
        return Finding(("HP2013_D16",), _EQUAL)
    if re.fullmatch(
        r"(?:hay )?giai thich vi sao nhieu nguoi cung thuc hien mot hanh vi vi pham hanh chinh "
        r"(?:lai )?(?:co the )?deu bi xu phat", text,
    ):
        return Finding(("XLVPHC2012_D3",), "Ví dụ hai người A và B cùng vi phạm.\n\n" + _administrative_parties("A", "B"))
    if not set(parsed.mentioned_laws) - {"XLVPHC2012"}:
        if explanation := _participant_reasoning(query, text):
            return Finding(("XLVPHC2012_D3",), explanation)
    if (not set(parsed.mentioned_laws) - {"HP2013"}
            and _covers(text, _POWER_TERMS, (
                "toa an", "quyen tu phap|chuc nang tu phap|xet xu", "quyen luc nha nuoc",
                "thong nhat|phan cong", "giai thich|tai sao|vi sao|the hien|o dau|nhu the nao",
            ))):
        return Finding(("HP2013_D2", "HP2013_D102"), _POWERS)
    if (not set(parsed.mentioned_laws) - {"XLVPHC2012", "BLHS2015"}
            and _covers(text, _FINE_TERMS, (
                "doi chieu|so sanh|phan biet", "phat tien", "hanh chinh", "hinh su",
                "ca nhan|nguoi pham toi", "chinh", "bo sung",
            ))):
        return Finding(("BLHS2015_D32", "XLVPHC2012_D21"), _FINE)
    return None
