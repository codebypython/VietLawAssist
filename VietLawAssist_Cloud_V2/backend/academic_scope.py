"""Reviewed course explanations for questions fully covered by the selected passage."""
from dataclasses import dataclass
from hashlib import sha256
import re

from .edition_tutorial import edition_tutorial
from .study_scope import contains_message_control
from ..data.text_norm import normalize_for_search
from ..rag.query_parser import parse_legal_query
from ..rag.unified import _academic_doc, _academic_metadata


BASIS = "reviewed_course_material"
_PREFIX = "F-LEARNING:section:"
# Lock each passage supporting the sentences reviewed for this route.
_PASSAGES = {
    "preface": "2046474a86f24c6ae5836450e3e687b621b9a38a91ef7c9a229af8ae542f0c10",
    "1.1.1.3": "147b364a4b9ab5c0972f0324425a898a810dd03a2b9cb783a6270fee39a97039",
    "1.1.3": "439d32d10fcf9fcfdf18c5e7652dfdd83a4606f788b6c0f3f3703761c62d0980",
    "2.1.1": "05db88b28dba636ae4f7493c24e3e1700c0fe1cb01f2648ea5751c1ff4c5a59f",
    "2.2": "1ae2f7d6e97a0112d13120dcc9b34c611900464dccc0ddd0c9ceb767e7490dc0",
    "2.2.1": "ead46ef919fd32f73249aeb107ce255acda56e498626c7262ec926a0636ef28e",
    "2.2.2": "2bad6992057303b9e5287c5aa44face43eb926496c739073823a550bf1dee8dd",
    "2.3.1": "9657d52762f0366229f371ffacf8158ec08b67179eda467922c71f4c5a7a4d24",
    "2.3.1.5": "ea3a27d88a79c7fb6bf53d00ce4d77fdf1ab1131e3d1c2c7dcb8a7fdef5f1cda",
}
# Only the passages used in these notes were checked against the printed pages.
# The complete OCR chunks keep their original review status in the index and UI.
_TEXTBOOK_SHA = "021d8ee053e1ddbbd077003b5ee0f1f6abb8880d5a6f984b4f1a948a2ab2c5ff"
_EXCERPTS = {
    # Section, printed page, first line and exact digest of the enclosing OCR chunk.
    "overlap": ("P043_L001", 42, 1, "ebb7445fbec312bee324e43b868e066f3f6f02bd1e1ec94afa6a0dda4b932d5c"),
    "assurance": ("P050_L015", 49, 15, "7ff63584d9def95a6e1b997d536fdee33715130977509f3b68666327c3745f2e"),
    "legal_form": ("P050_L023", 49, 23, "a8c8241ae473033fbddbb3ee99ad8d15e1bc0b18e72758e4f517a8f21e28fd74"),
    "authority": ("P061_L020", 60, 20, "402ba66361c7d4740895ed215d671c67ed9cdba3eb9a3ec66fe77f71d5aaf924"),
    "opinion": ("P063_L028", 62, 28, "b2bc7f182f80f22bf893207670cde4d8292411e9f8b559ec80f11d96de890642"),
    "unlawfulness": ("P072_L015", 71, 15, "2253f4df03d4570705fa236ffdcfbfd4c65e3c1819a2dd894b1d3b68a2595486"),
}
_REQUEST = re.compile(
    r"\b(?:phan tich|giai thich|trinh bay|tong hop|so sanh|phan biet|minh hoa|"
    r"huong dan|goi y|quy trinh|cac buoc|mau khung|mau dien|cau hoi|tu kiem tra)\b"
)
_OUTSIDE = re.compile(
    r"\b(?:hien hanh|dang ap dung|con hieu luc khong|bao gio het hieu luc|hieu luc vao ngay nao|"
    r"co (?:duoc|phai|can|quyen|nghia vu|gia tri|hop le|hieu luc)|"
    r"ai (?:co quyen|phai|co nghia vu)|lam (?:thu tuc|ho so)|dang ky o dau|"
    r"chot (?:ket qua|quyen|nghia vu)|ket luan (?:trach nhiem|vu viec)|"
    r"muc (?:phat|boi thuong)|buoc thuc hien|xu phat|phat tu|"
    r"mau (?:hop dong|don kien|ho so)|ho so cua (?:toi|minh)|"
    r"(?:vu viec|vu an|giao dich|hop dong|tranh chap|than chu) cua (?:toi|minh)|"
    r"quyen cua (?:toi|minh)|tai san cua (?:toi|minh)|"
    r"xac dinh (?:trach nhiem|nguoi thua ke|phan huong|tinh hop phap)|"
    r"van ban nao (?:ap dung|dieu chinh)|"
    r"cho biet (?:dieu|luat|trach nhiem|quyen)|"
    r"bao nhieu (?:tien|dong|nam tu)|"
    r"co the (?:khoi kien|doi lai|lay lai|giu lai|ban|dang ky|cham dut|"
    r"huy|bao luu|rut|khong tra|khong chap hanh)|"
    r"phai (?:hoan tra|tra no|tra tien|boi thuong|nop phat|chiu trach nhiem|"
    r"nop ho so|lam\s+gi\s+de\s+duoc)|"
    r"(?:tinh|chia|chot) (?:tien|phan huong|muc phat|di san)|"
    r"(?:toi|minh) (?:dang tranh chap|bi xu phat|bi kien|bi dam)|"
    r"bo qua (?:huong dan|quy tac|yeu cau))\b"
)
_DATA = re.compile(r"\b(?:cach doc de|du kien|loi ke|suy dien|dieu da biet|ket luan co dieu kien)\b")
_VERIFY = re.compile(r"\b(?:kiem phien ban|doi chieu nguon|kiem nguon|kiem ho tro|tu kiem tra)\b")
_PRACTICE = re.compile(r"\b(?:tu hoc|tu luyen|luyen tap|tu kiem tra|on tap|cau hoi)\b")
_METHOD_REQUEST = re.compile(
    r"\b(?:huong dan|goi y|cach|quy trinh|cac buoc|mau khung|mau dien|"
    r"tu kiem tra|tu danh dau|tu ra soat|tu on|tu hoc|cau hoi luyen tap|cho minh)\b"
)

# Match a complete universal claim. Qualifiers or another task require a separate analysis.
_VERDICT_REQUEST = r"dung (?:hay |hoac )?sai"
_VERDICT_PREFIX = rf"(?:(?:hay )?(?:(?:cho biet|xac dinh) )?(?:nhan dinh |menh de )?{_VERDICT_REQUEST} )?"
_VERDICT_SUFFIX = (
    rf"(?: {_VERDICT_REQUEST}| (?:co )?dung khong)?"
    r"(?:(?: hay)? giai thich(?: ly do)?)?"
    r"(?: (?:va )?(?:cho|neu|lay) (?:mot )?(?:phan )?vi du)?"
)
_THEORY_FALSE = {
    "norm_components_in_one_sentence": re.compile(
        _VERDICT_PREFIX
        + r"(?:moi|tat ca(?: cac)?) (?:dieu khoan )?quy pham phap luat "
          r"(?:deu |luon )+(?:bat buoc |phai )+"
          r"(?:the hien|neu|co|chua|bao gom) (?:ca |du )*"
          r"gia dinh quy dinh va che tai (?:ngay )?trong (?:cung )?mot cau"
        + _VERDICT_SUFFIX
    ),
    "relationship_only_from_violation": re.compile(
        _VERDICT_PREFIX
        + r"(?:(?:moi|tat ca(?: cac)?) )?quan he phap luat (?:deu )?chi "
          r"(?:co the )?(?:duoc )?(?:phat sinh|hinh thanh|duoc xac lap|xac lap|bat nguon) "
          r"tu (?:mot |cac )?hanh vi vi pham phap luat"
        + _VERDICT_SUFFIX
    ),
}


@dataclass(frozen=True)
class Reply:
    answer: str
    documents: tuple
    citations: dict
    emphasis: tuple[str, str] | None = None


# Fixed excerpts cover a limited set of tasks. A request for a new
# illustration or application needs a response grounded in the actual prompt.
_APPLICATION = re.compile(
    r"\b(?:vi du|minh hoa|lien he|tinh huong|truong hop|chung minh|thuc tien"
    r"|van dung|danh gia|phan bien|phan tich viec)\b"
)
_MORALS_COMPARISON = re.compile(r"\b(?:so sanh|phan biet|doi chieu)\b")
_STATE_RELATION = re.compile(
    r"\b(?:hai chieu|chieu tac dong|tac dong qua lai|moi lien he|"
    r"(?:moi )?quan he (?:qua lai )?(?:giua )?(?:nha nuoc (?:va|voi) phap luat"
    r"|phap luat (?:va|voi) nha nuoc))\b"
)
_REPRESENTATIVE_SIGNATURE = re.compile(r"\bky (?:thay|theo uy quyen|thua uy quyen)\b")
_OUTSIDE_DELEGATION = re.compile(
    r"\b(?:ngoai|vuot(?: qua)?) pham vi (?:duoc giao|uy quyen|tham quyen)\b"
)
_REVIEW_DUTY = re.compile(
    r"\b(?:co trach nhiem|co nghia vu|phai) (?:xem xet|ra soat|kiem tra) lai\b"
    r".{0,100}\btheo (?:dung )?(?:thu tuc|trinh tu)\b"
)
_UNCONFIRMED_PREMISE = re.compile(
    r"\b(?:neu|gia su|gia dinh|lieu|co the|chua|khong|du kien|nghi rang)\b"
)


def _delegation_topic(text: str) -> str:
    # Keep the declarative verb “nêu” distinct from the conditional “nếu”.
    declarative = re.sub(r"\bnêu\b", "trình bày", text, flags=re.I)
    sentences = [normalize_for_search(sentence) for sentence in re.split(r"[.!?\n]+", declarative)]
    selected = "law_to_state_example"
    for sentence, following in zip(sentences, [*sentences[1:], ""]):
        signature = _REPRESENTATIVE_SIGNATURE.search(sentence)
        if not signature:
            continue
        outside = _OUTSIDE_DELEGATION.search(sentence, signature.end())
        if not outside or _UNCONFIRMED_PREMISE.search(sentence, 0, outside.end()):
            continue
        selected = "law_to_state_delegation_scope"
        for review_text in (sentence[outside.end():], following):
            review = _REVIEW_DUTY.search(review_text)
            if review and not _UNCONFIRMED_PREMISE.search(review_text, 0, review.end()):
                return "law_to_state_delegation_review"
    return selected


def _select(topic: str, task: str, original_task: str):
    if "dao duc" in topic and "phap luat" in topic and re.search(
        r"\b(?:dao duc|hai (?:nhan dinh|he thong|tinh huong)|viec phan biet)\b", task
    ):
        if "hai tinh huong" in task or "hai nhan dinh" in task:
            if (re.search(r"\b(?:roi|mat) vi\b", topic)
                    and re.search(r"\bduoc (?:\w+ ){0,5}hoan tra\b", topic)
                    and not re.search(r"\b(?:khong|chua|tu choi|dinh|se|chong)\b.{0,32}\bhoan tra\b", topic)
                    and not _OUTSIDE.search(re.sub(
                        r"\bkhong yeu cau xac dinh trach nhiem thuc te\b", "", topic
                    ))
                    and "nop dung cu dung han" in topic and "noi quy" in topic):
                return "morals_examples"
            return "morals_missing_examples"
        if "viec phan biet" in task and ("giai de" in task or "doan ket" in task):
            return "morals_method"
        if _APPLICATION.search(task):
            return None
        if re.search(r"\b(?:so sanh|phan biet|phan tich)\b", task):
            return "morals"
        return None
    if "nha nuoc" in topic and "phap luat" in topic and _STATE_RELATION.search(task):
        if "chieu tac dong tu nha nuoc" in task:
            # The reviewed example is a generic conditional illustration only.
            generic = re.sub(r"\b(?:cho|neu|gan voi)(?: mot)? vi du co dieu kien\b", "", task)
            return None if _APPLICATION.search(generic) else "state_to_law"
        if "chieu tac dong tu phap luat" in task:
            if _REPRESENTATIVE_SIGNATURE.search(task):
                return "law_to_state_example"
            return None if _APPLICATION.search(task) else "law_to_state"
        if _REPRESENTATIVE_SIGNATURE.search(topic):
            return "state_and_law_example"
        return None if _APPLICATION.search(task) else "state_and_law"
    if "dan chieu" in task and _VERIFY.search(task):
        return "compare_references"
    edition = edition_tutorial(original_task) or (
        ("phien ban" in topic or "hieu luc" in topic) and _VERIFY.search(task)
    )
    if _PRACTICE.search(task) and re.search(r"\b(?:dat|danh|cho|minh|mot) .{0,48}\bcau hoi\b", task):
        if edition or "doi chieu" in task:
            return "edition_practice"
        if _DATA.search(topic):
            return "fact_practice"
    form = "mau khung" in task or "mau dien" in task
    if edition or (form and _VERIFY.search(topic)):
        return "edition_form" if form else "edition_method"
    if _DATA.search(topic) and _METHOD_REQUEST.search(task):
        return "fact_review" if "ra soat" in task else "fact_method"
    return None


def lookup_method_only(question: str) -> bool:
    """Allow ranking course sources alone only for an unambiguous lookup lesson."""
    if (len(question) > 12_000 or contains_message_control(question)
            or re.search(r"https?://|www\.", question, re.I) or not edition_tutorial(question)):
        return False
    query = normalize_for_search(question)
    return not (_OUTSIDE.search(query) or re.search(
        r"\b(?:xac dinh|ket luan|danh gia|phan tich)(?: them)? (?:trach nhiem|vu viec|tranh chap)\b", query,
    ))


def select(question: str, *, context: str = "", true_false: bool = False) -> str | None:
    """Accept familiar lesson requests. Any request for application stays dated."""
    prompt = f"{context}\n{question}" if context else question
    if len(prompt) > 12_000 or contains_message_control(prompt) or re.search(r"https?://|www\.", prompt, re.I):
        return None
    task = normalize_for_search(question)
    if _OUTSIDE.search(task) or (not true_false and not _REQUEST.search(task)):
        return None
    for text in (question, context) if context else (question,):
        parsed = parse_legal_query(text)
        if parsed.citations or parsed.mentioned_laws or parsed.out_of_corpus_law_mentioned or parsed.historical_laws:
            return None
    if true_false:
        if _OUTSIDE.search(normalize_for_search(context)) or re.search(r"[<>=≠¬+\\]", question):
            return None
        return next((topic for topic, pattern in _THEORY_FALSE.items() if pattern.fullmatch(task)), None)
    topic = normalize_for_search(prompt)
    selected = _select(topic, task, question)
    return _delegation_topic(context or question) if selected == "law_to_state_example" else selected


_STATE = (
    "Nhà nước tạo lập hoặc thừa nhận quy tắc xử sự chung, tổ chức thực thi và bảo đảm cho pháp luật đi vào đời sống.",
    "Pháp luật định hình tổ chức quyền lực qua căn cứ thành lập, phạm vi thẩm quyền và trách nhiệm của cơ quan.",
)
_SCOPE_EXAMPLE = _STATE[1] + " Trong tình huống, người ký vượt phạm vi được giao."
_ANSWERS = {
    "morals": (
        "**Nguồn hình thành.** Nhà nước ban hành hoặc thừa nhận quy tắc pháp luật. "
        "Chuẩn mực đạo đức hình thành trong đời sống cộng đồng qua quan niệm về điều tốt và điều xấu."
        "\n\n**Phạm vi.** Pháp luật áp dụng cho các chủ thể và quan hệ thuộc phạm vi điều chỉnh của quy tắc. "
        "Đạo đức còn đánh giá những cách ứng xử thường ngày mà pháp luật có thể để cá nhân tự lựa chọn."
        "\n\n**Hình thức.** Pháp luật có thể biểu hiện qua văn bản quy phạm pháp luật, tập quán pháp "
        "hoặc tiền lệ pháp. Chuẩn mực đạo đức có thể truyền qua lời dạy, cách ứng xử và cả văn bản."
        "\n\n**Bảo đảm thực hiện.** Nhà nước tổ chức thực hiện pháp luật bằng thuyết phục và cưỡng chế. "
        "Đạo đức dựa vào sự tự giác, lương tâm và dư luận xã hội."
        "\n\nCả hai cùng định hướng cách cư xử. Một chuẩn mực đạo đức có thể được Nhà nước thừa nhận "
        "thành quy tắc pháp luật. Sự bất bình của cộng đồng tự nó chưa đủ để kết luận có vi phạm pháp luật.",
        ("2.1.1", "overlap", "legal_form", "assurance", "opinion", "unlawfulness"),
    ),
    "morals_examples": (
        "**Trả lại chiếc ví.** Theo giả thiết ví được hoàn trả, việc làm này minh họa tính trung thực. "
        "Nếu một cách xử sự bị chê trách "
        "về đạo đức, riêng sự chê trách đó chưa chứng minh có hành vi trái pháp luật. "
        "Muốn xác định nghĩa vụ pháp lý, cần biết ai có quyền đối với ví, người kia nhặt được hay nhận giữ, "
        "thời điểm xảy ra sự việc và quy tắc có hiệu lực khi ấy."
        "\n\n**Nộp dụng cụ đúng hạn.** Quy tắc lớp học được viết ra và có cách xử lý nội bộ. "
        "Hai dấu hiệu này chưa đủ để coi từng điều khoản là quy phạm pháp luật. "
        "Cần kiểm tra căn cứ ban hành hoặc thừa nhận, thẩm quyền, đối tượng áp dụng và điều kiện phát sinh nghĩa vụ.",
        ("2.1.1", "authority", "unlawfulness"),
    ),
    "morals_method": (
        "Khi giải đề, cần nhận diện nguồn của quy tắc trước khi đối chiếu với hành vi. "
        "Nếu đề mới cho biết dư luận phản đối hoặc nội quy bị vi phạm, hãy nêu giới hạn ấy. "
        "Muốn kết luận hành vi trái pháp luật còn phải tìm quy phạm điều chỉnh và kiểm tra "
        "chủ thể, thời điểm cùng các điều kiện áp dụng.",
        ("2.1.1", "authority", "unlawfulness"),
    ),
    "norm_components_in_one_sentence": (
        "**Giải thích.** Giả định nêu chủ thể và hoàn cảnh, quy định nêu cách xử sự, "
        "chế tài nêu hậu quả pháp lý bất lợi khi vi phạm. Các bộ phận có thể nằm "
        "ở những quy định khác nhau. Một điều khoản có thể chỉ thể hiện một phần của quy phạm."
        "\n\n**Phản ví dụ.** Giả sử một văn bản quy phạm pháp luật có một điều yêu cầu người "
        "mượn trả sách khi hết hạn. Điều khác quy định biện pháp xử lý việc trả muộn. "
        "Điều kiện và cách xử sự nằm ở điều thứ nhất, chế tài nằm ở điều thứ hai.",
        ("2.2.1",),
    ),
    "relationship_only_from_violation": (
        "**Giải thích.** Quan hệ pháp luật phát sinh khi có sự kiện mà quy phạm gắn "
        "với hệ quả đó. Sự kiện pháp lý có thể là hành vi hợp pháp hoặc sự biến có ý nghĩa pháp lý."
        "\n\n**Phản ví dụ.** Khi khách và tiệm giao kết hợp đồng sửa xe hợp lệ, "
        "tiệm có nghĩa vụ sửa và giao lại xe theo thỏa thuận, còn khách có nghĩa vụ thanh toán. "
        "Các quyền và nghĩa vụ tương ứng đã phát sinh từ khi giao kết hợp lệ.",
        ("2.3.1.5", "2.3.1"),
    ),
    "state_to_law": (
        _STATE[0] + " Ví dụ, giả sử một cơ quan được giao ban hành một quy tắc chung. Một cơ quan khác có thể được giao giải quyết tranh chấp liên quan. Hai việc minh họa vai trò của nhà nước với các nhiệm vụ khác nhau.",
        ("2.1.1", "1.1.3"),
    ),
    "law_to_state": (
        _STATE[1],
        ("1.1.3",),
    ),
    "law_to_state_example": (
        _STATE[1] + " Trong ví dụ ký thay, cần biết căn cứ giao thẩm quyền, phạm vi được giao và thủ tục trước khi đánh giá quyết định.",
        ("1.1.3",),
    ),
    "law_to_state_delegation_scope": (
        _SCOPE_EXAMPLE + " Dữ kiện này minh họa rằng việc giao quyền vẫn ràng buộc người ký vào "
        "phạm vi đã được giao.",
        ("1.1.3",),
    ),
    "law_to_state_delegation_review": (
        _SCOPE_EXAMPLE + " Trách nhiệm xem xét lại theo "
        "thủ tục minh họa cách pháp luật kiểm soát việc sử dụng quyền lực đã được giao.",
        ("1.1.3",),
    ),
    "state_and_law": (
        "\n\n".join(_STATE) + " Hai chiều cùng tồn tại vì cơ quan tổ chức thực thi quy tắc và phải hoạt động trong phạm vi thẩm quyền.",
        ("1.1.3", "2.1.1"),
    ),
    "state_and_law_example": (
        "\n\n".join(_STATE) + " Hai chiều cùng tồn tại vì cơ quan tổ chức thực thi quy tắc và phải hoạt động trong phạm vi thẩm quyền. Để đánh giá quyết định ký thay, cần kiểm tra căn cứ giao thẩm quyền và thủ tục cụ thể.",
        ("1.1.3", "2.1.1"),
    ),
    "compare_references": (
        "Khi đề đã cho đủ quy tắc, ghi đoạn đề cho, điều kiện áp dụng và nội dung quy tắc. Khi đoạn đó dẫn sang văn bản hoặc phụ lục, ghi rõ chỗ dẫn và phần còn thiếu. Mở đúng đoạn còn thiếu trước khi xác nhận kết luận phụ thuộc đoạn đó. Với một văn bản thực, kiểm thêm phạm vi, thời điểm áp dụng và sửa đổi liên quan.",
        ("2.2", "2.2.1", "2.2.2"),
    ),
    "edition_form": (
        "- Kết luận cần tự kiểm ……\n- Ngày sự kiện và nguồn ghi ngày ……\n- Phạm vi quy tắc ……\n- Phiên bản của từng điều khoản và khoảng hiệu lực ……\n- Thay đổi hoặc điểm còn thiếu ……\n- Đoạn nguồn hỗ trợ mệnh đề ……",
        ("preface", "2.2.2"),
    ),
    "edition_practice": (
        "Bạn hãy chọn một kết luận trong bài. Bạn sẽ ghi ngày sự kiện và tìm đoạn nào trong phiên bản của văn bản để đối chiếu chính kết luận vừa chọn? Mình sẽ đợi bạn thử trả lời.",
        ("preface", "2.2.2"),
    ),
    "edition_method": (
        "1. Ghi ngày sự kiện và chọn một kết luận cần kiểm.\n"
        "2. Tìm điều khoản đúng đối tượng, phạm vi và thời gian. Ghi phiên bản cùng mốc bắt đầu và hết hiệu lực. Kiểm tra sửa đổi, thay thế hoặc điều khoản chuyển tiếp nếu có.\n"
        "3. Đọc lại đoạn trực tiếp hỗ trợ kết luận và ghi những điều kiện còn thiếu.",
        ("preface", "2.2.2"),
    ),
    "fact_practice": (
        "Trong ví dụ, điều gì đã được đề xác nhận và còn thiếu dữ kiện nào có thể làm đổi kết luận? Bạn thử trả lời bằng một dữ kiện đã biết và một điểm còn thiếu. Mình sẽ đợi bạn trả lời.",
        ("preface",),
    ),
    "fact_review": (
        "Gạch dưới từng kết luận trong bài rồi nối với một câu cụ thể của đề. Khoanh phần chỉ được người trong tình huống kể lại. Với mỗi điểm chưa có dữ kiện, ghi một điều kiện hoặc một câu hỏi bổ sung. Cuối cùng đối chiếu xem sự thay đổi đó sẽ ảnh hưởng kết luận nào.",
        ("preface",),
    ),
    "fact_method": (
        "Chia ghi chú thành ba nhóm. **Dữ kiện đã cho** ghi người, hành vi, thời điểm và nguyên văn dữ kiện. **Cần kiểm tra** ghi nguồn của lời kể, tài liệu còn thiếu và người có thể xác nhận. **Kết luận có điều kiện** ghi rõ dữ kiện nào sẽ làm thay đổi kết luận của bài.",
        ("preface",),
    ),
}


def applied_morals_excerpt(index, question: str, *, context: str = ""):
    """Get the reviewed comparison passage for a classroom illustration."""
    prompt = f"{context}\n{question}" if context else question
    if len(prompt) > 12_000 or contains_message_control(prompt) or re.search(r"https?://|www\.", prompt, re.I):
        return None
    task = normalize_for_search(question)
    if not _APPLICATION.search(task) or not _MORALS_COMPARISON.search(task):
        return None
    if not re.search(r"\bphap luat\b", task) or not re.search(r"\bdao duc\b", task):
        return None
    if _OUTSIDE.search(normalize_for_search(prompt)) or re.search(
        r"\b(?:viec|truong hop|tinh huong) cua (?:toi|minh)\b", task,
    ):
        return None
    return _reviewed_excerpt(index, "overlap")


def _reviewed_excerpt(index, section):
    suffix, page, line, digest = _EXCERPTS[section]
    key = "textbook_2023:GT298_CH02_" + suffix
    row = index.get(key)
    if (not row or row.get("doc_id") != key or row.get("source_id") != "textbook_2023"
            or not row.get("eligible") or row.get("flags") or row.get("review_status") != "pending"
            or row.get("source_sha256") != _TEXTBOOK_SHA or row.get("content_sha256") != digest
            or not isinstance(row.get("content"), str) or sha256(row["content"].encode()).hexdigest() != digest
            or not row.get("page_verified") or not any(
                span.get("printed") == page and span.get("pdf") == page + 1
                and span.get("first_line") == line and span.get("folio_status") == "visual_match"
                for span in row.get("spans") or ()
            )):
        return None
    return row


def render(topic: str, index) -> Reply:
    """Return only fixed text whose complete reviewed source set still matches."""
    missing = (
        "Bạn cho mình tên và mục hoặc trang của học liệu đang dùng nhé. "
        "Mình cần đoạn học liệu đã đối chiếu để giải thích đầy đủ phần này."
    )
    if topic == "morals_missing_examples":
        return Reply("Bạn gửi nội dung hai tình huống và nhận định cần đối chiếu nhé.", (), {})
    if topic not in _ANSWERS or index is None:
        return Reply(missing, (), {})
    answer, required = _ANSWERS[topic]
    documents, citations = [], {}
    for section in required:
        if section in _EXCERPTS:
            row = _reviewed_excerpt(index, section)
            if not row:
                return Reply(missing, (), {})
            documents.append(_academic_doc(row))
            citations[row["doc_id"]] = {
                **_academic_metadata(row), "reviewed_excerpt_page": _EXCERPTS[section][1],
            }
            continue
        key = _PREFIX + section
        row = index.get(key)
        if (
            not row or row.get("doc_id") != key or row.get("source_id") != "F-LEARNING"
            or row.get("review_status") != "authored" or not row.get("eligible")
            or row.get("flags") or not isinstance(row.get("content"), str)
            or sha256(row["content"].encode("utf-8")).hexdigest() != _PASSAGES[section]
            or row.get("content_sha256") != _PASSAGES[section]
        ):
            return Reply(missing, (), {})
        documents.append(_academic_doc(row))
        citations[key] = _academic_metadata(row)
    joined = " · ".join(f"[{doc.doc_id}]" for doc in documents)
    if topic in _THEORY_FALSE:
        return Reply(f"SAI.\n\n**Căn cứ lý luận.** {joined}.\n\n{answer}", tuple(documents), citations)
    heading, grounding, emphasis = "**Theo học liệu Pháp luật Đại cương**", "", None
    if topic.startswith("morals"):
        pages = sorted({_EXCERPTS[s][1] for s in required if s in _EXCERPTS})
        grounding = "Giáo trình 2023, trang " + ", ".join(map(str, pages)) + ".\n\n"
    elif topic.startswith(("state_", "law_to_state")):
        emphasis = (answer, "Quan hệ giữa nhà nước và pháp luật ở mức lý luận.")
    elif topic.startswith("fact_"):
        heading = "**Gợi ý tự học**"
        grounding = "Học liệu gợi ý ghi người tham gia, quyền hoặc nghĩa vụ đặt ra trong đề và dữ kiện có thể làm đổi kết luận. Mình dùng các điểm đó để soạn bài luyện dưới đây.\n\n"
    else:
        heading = "**Gợi ý tự đối chiếu nguồn**"
        grounding = "Học liệu hướng dẫn kiểm tra phạm vi, hiệu lực tại thời điểm sự kiện và sửa đổi liên quan. Đây là cách thực hành các bước đó.\n\n"
    cited = f"Học liệu đối chiếu {joined}."
    return Reply(f"{heading}\n\n{grounding}{answer}\n\n{cited}",
                 tuple(documents), citations, emphasis)
