"""Treat clearly hypothetical exam rules as source text local to the question."""

from __future__ import annotations

import json
import re

from .exam_plan import Part
from .prompts import encode_prompt_data
from .study_scope import contains_message_control, _SYSTEM_CONTROL
from ..data.text_norm import normalize_for_search
from ..rag.query_parser import parse_legal_query


_FRAME = re.compile(
    r"\b(?:quy phạm|quy tắc|quy định|điều khoản|văn bản|điều [1-9]\d{0,3})"
    r"(?: vận hành| nội bộ| học tập)?\s+(?:giả định|mô phỏng)\b"
    r"|\b(?:giả sử|giả dụ) (?:quy tắc|quy định|điều khoản|văn bản) (?:ghi|viết|nêu)\b"
    r"|\b(?:quy phạm|quy tắc|quy định)(?: .{1,45})? do (?:đề(?: thi)?|giáo viên) tự đặt\b",
    re.I,
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-ỸĐ“\"‘])")
_PARAGRAPH = re.compile(r"\r?\n[ \t]*\r?\n")
_REF_TEXT = r"(?:điều|khoản)\s+[1-9]\d{0,3}[a-zđ]?\b|phụ\s+lục\s+(?:[0-9]{1,4}|[a-z]|[ivxlcdm]{2,9})\b"
_REF = re.compile(_REF_TEXT, re.I)
_HEADER = re.compile(
    rf"^(?P<ref>{_REF_TEXT})(?:\s+của điều này)?"
    r"(?=\s+(?:quy định|nêu|ghi|cho phép|yêu cầu)\b|\s*[:.])",
    re.I,
)
_CONTINUATION = re.compile(
    r"^(?:(?:theo|trong) )?(?:văn bản|quy tắc|quy định|đoạn (?:này|trích))\b"
    r"|^[“\"‘]\s*|^(?:khi|nếu|trường hợp|người|bên|cơ sở|đơn vị|tổ chức|cá nhân)\b",
    re.I,
)
_TASK = re.compile(
    r"^(?:(?:hãy|em hãy|cô giáo yêu cầu) )?(?:tách|xác định|giải thích|cho biết|"
    r"lập bảng|chỉ ra|phân tích|phân biệt|trình bày)\b",
    re.I,
)
_MISSING = re.compile(
    r"\b(?:chưa|không) (?:được |có |hề )?(?:cung cấp|đính kèm|trích dẫn)\b"
    r"|\b(?:không có trong|nằm ngoài) (?:đoạn trích|đề bài)\b",
    re.I,
)
_OUTSIDE_ASK = re.compile(
    r"\b(?:tra cuu|trich dan|doi chieu|vien dan|theo) "
    r"(?:[a-z]+ ){0,4}(?:luat hien hanh|thuc te|van ban that|nguon chinh thuc)\b"
    r"|\b(?:muc phat thuc te|van ban nao dang co hieu luc|ap dung cho tinh huong)\b"
)
_NORMATIVE = re.compile(
    r"\b(?:không được|không phải|chỉ được|phải|có nghĩa vụ|có trách nhiệm|có quyền|"
    r"cho phép|được phép(?!\s+(?:phải|có nghĩa vụ|không được)\b)|được quyền|"
    r"nghiêm cấm|yêu cầu|thực hiện (?:qua|theo|bằng))\b",
    re.I,
)
_PENALTY = re.compile(
    r"\b(?:(?:bị |chịu )(?:(?:áp dụng |một )?(?:biện pháp xử lý|chế tài)|"
    r"phạt(?: tiền| tù)?|xử (?:lý|phạt)|tước|đình chỉ|tịch thu|cảnh cáo|buộc)|"
    r"phạt tiền(?: từ)?(?= \d))\b",
    re.I,
)
_DIRECT = re.compile(r"\b(?:đình chỉ|tước|tịch thu|cảnh cáo|phạt tù|phạt tiền)\b", re.I)
_EXCEPT = re.compile(r"\b(?:trừ(?: trường hợp| khi)|ngoại lệ(?: nếu)?|trừ)\b", re.I)
_CONDITION = re.compile(r"\b(?:khi|nếu|trường hợp)\b", re.I)
_LEADING_CONDITION = re.compile(r"^[“\"‘]?(?:khi|nếu|trường hợp)\s+[^,;]+[,;]\s*", re.I)
_BREACH = re.compile(
    r"\b(?:không|vi phạm|bỏ qua|bỏ trống|làm sai|đi sai|trái với|quá hạn|cố ý)\b",
    re.I,
)
_REFERRED = re.compile(r"\b(?:theo|tại|ở|dẫn chiếu(?: tới| đến)?)\b", re.I)
_PROCEDURE_REFERENCE = re.compile(
    rf"\btheo\s+(?:đúng\s+)?(?:trình tự|thủ tục|quy trình)\b[^.!?;]{{0,64}}?\b(?:{_REF_TEXT})",
    re.I,
)
_AMOUNT_ASK = re.compile(
    r"\b(?:thong tin nao (?:duoc xac dinh|con thieu)|thong tin can tra|"
    r"co the (?:khang|xac) dinh|muc (?:che tai|xu ly|phat) cu the|can tra them)\b"
)
_SANCTION_ASK = re.compile(r"\b(?:che tai|bien phap xu ly|hau qua|lap bien ban|muc phat)\b")
_EXCEPTION_ASK = re.compile(r"\b(?:ngoai le|gia han|tru truong hop|tru khi)\b")
_CONTRAST_ASK = re.compile(r"\b(?:phan biet|doi chieu|so sanh)\b")
_STRUCTURE_ASK = re.compile(
    r"\b(?:gia dinh|dieu kien ap dung|quy dinh|bo phan|cau truc|co cau|cach xu su)\b"
)
_REMOVE_PREFIX = re.compile(
    r"^(?:(?:(?:văn bản|quy tắc|đoạn trích) )?quy định(?: rằng)?|"
    r"ghi(?: rõ)?(?: rằng)?|nêu(?: rằng)?|rằng)\b[ \t:]*",
    re.I,
)
_ROLES = {
    "subject": "Giả định về chủ thể",
    "referenced_duty": "Nghĩa vụ được dẫn chiếu từ quy định trước",
    "condition": "Giả định về điều kiện áp dụng",
    "disposition": "Quy định về cách xử sự",
    "exception": "Điều kiện của ngoại lệ",
    "exception_disposition": "Quy định về ngoại lệ",
    "secondary_duty": "Nghĩa vụ phát sinh khi không tuân thủ",
    "sanction": "Chế tài nêu trực tiếp",
    "sanction_reference": "Chế tài dưới dạng dẫn chiếu",
    "procedure_reference": "Trình tự, thủ tục áp dụng được dẫn chiếu",
}
_TEACHER = (
    "Đề yêu cầu phân tích văn bản giả định do đề cung cấp. Dùng vai trò pháp lý đã đối chiếu "
    "trong fragments. Đối với các mục cần trả lời, sắp các trích đoạn theo trình tự tốt nhất "
    "để giải ý đang hỏi. Trả đúng một đối tượng JSON có khóa order và đủ các ID trong required; "
    "mỗi ID chỉ xuất hiện một lần. Không thêm nội dung, nguồn luật, số tiền hoặc kết luận khác."
)
_BAD_DRAFT = "Giữ đủ các đoạn nguồn đã chọn và chỉ trả đối tượng JSON có khóa order."
_MAX_TEXT = 12_000
_MAX_PASSAGES = 16


def _sentences(text: str):
    """Yield original offsets and keep literal paragraph and quotation contents."""
    beg = 0
    for boundary in _SENTENCE_END.finditer(text):
        left = text[beg:boundary.start()]
        if re.fullmatch(rf"\s*(?:{_REF_TEXT})[.]", left, re.I):
            continue
        yield beg, left
        beg = boundary.end()
    yield beg, text[beg:]


def _role_fragment(role, text):
    return {"role": role, "text": text.strip(" \t\r\n,;:.\"“”‘’")}


def _parts(text, *, continuation_exception=False):
    """Find text-supported roles. Leave unresolved role combinations to the existing path."""
    condition = _LEADING_CONDITION.match(text)
    operative_begin = condition.end() if condition else 0
    modal = _NORMATIVE.search(text, operative_begin)
    penalty = _PENALTY.search(text, operative_begin)
    if not (modal or penalty):
        return []
    leading = min(match.start() for match in (modal, penalty) if match)
    premise, tail = text[operative_begin:leading].strip(" ,;"), text[leading:]
    denial = penalty and bool(_BREACH.search(premise))
    fragments = []
    if condition:
        fragments.append(_role_fragment("condition", condition.group()))
    if premise:
        role = "condition" if _CONDITION.match(premise) or denial else "subject"
        if re.match(r"^(?:việc|nghĩa vụ|thủ tục)\s", premise, re.I) and _REF.search(premise):
            role = "referenced_duty"
        fragments.append(_role_fragment(role, premise))
    if penalty and penalty.start() > leading:
        duty = re.sub(r"(?:[,;]?\s*(?:và|đồng thời)\s*)$", "", text[leading:penalty.start()], flags=re.I)
        fragments.append(_role_fragment("secondary_duty" if denial else "disposition", duty))
        tail = text[penalty.start():]
    if penalty:
        procedure = _PROCEDURE_REFERENCE.search(tail)
        if procedure and _DIRECT.search(tail, 0, procedure.start()):
            fragments.append(_role_fragment("sanction", tail[:procedure.start()]))
            fragments.append(_role_fragment("procedure_reference", tail[procedure.start():]))
        else:
            role = "sanction_reference" if not _DIRECT.search(tail) and _REF.search(tail) else "sanction"
            fragments.append(_role_fragment(role, tail))
    else:
        exceptional = continuation_exception or bool(re.search(r"\b(?:gia hạn|nộp lại)\b", tail, re.I))
        exception = _EXCEPT.search(tail) or (_CONDITION.search(tail) if exceptional else None)
        role = "exception_disposition" if exceptional else "disposition"
        if exception:
            fragments.append(_role_fragment(role, tail[:exception.start()]))
            fragments.append(_role_fragment("exception", tail[exception.start():]))
        else:
            # An ordinary trailing 'nếu' limits the action rather than negating it.
            fragments.append(_role_fragment(role, tail))
    return [item for item in fragments if item["text"]]


def _extract(text: str, field: str):
    paragraphs = [0, *(boundary.end() for boundary in _PARAGRAPH.finditer(text)), len(text) + 1]
    passages = []
    missing = set()
    waiting = False
    for paragraph_start, paragraph_end in zip(paragraphs, paragraphs[1:]):
        paragraph = text[paragraph_start:paragraph_end]
        active = waiting
        waiting = False
        for offset, original in _sentences(paragraph):
            start = paragraph_start + offset + len(original) - len(original.lstrip())
            sentence = original.strip()
            if not sentence:
                continue
            frame = _FRAME.search(sentence)
            heading = _HEADER.match(sentence)
            if frame and not _TASK.match(sentence):
                active = True
            if not active:
                continue
            if _MISSING.search(sentence):
                missing.update(_label(ref.group()) for ref in _REF.finditer(sentence))
                continue
            if not (frame or heading or _CONTINUATION.match(sentence)):
                if passages or _TASK.match(sentence):
                    break
                continue
            body = sentence
            if heading:
                body = _REMOVE_PREFIX.sub("", body[heading.end():].lstrip(" :."))
            elif frame:
                body = _REMOVE_PREFIX.sub("", body[frame.end():].lstrip(" :."))
            if not body.strip(" .:"):
                waiting = True
                continue
            if "..." in body or "…" in body:
                continue
            fragments = _parts(_REMOVE_PREFIX.sub("", body), continuation_exception=bool(re.search(
                r"\b(?:gia hạn|ngoại lệ)\b", body, re.I,
            )))
            if not fragments:
                waiting = frame is not None
                continue
            waiting = False
            passages.append({
                "field": field, "start": start, "end": start + len(sentence),
                "text": sentence, "heading": _label(heading["ref"]) if heading else None,
                "fragments": fragments, "body": body,
            })
    return passages, missing


def _label(ref: str) -> str:
    head, key = " ".join(ref.split()).rsplit(maxsplit=1)
    return f"{head.casefold().capitalize()} {key.upper() if head.casefold().startswith('phụ') else key.lower()}"


def _focus(question: str) -> str:
    norm = normalize_for_search(question)
    if _AMOUNT_ASK.search(norm):
        return "limits"
    if _EXCEPTION_ASK.search(norm) and not re.search(r"\b(?:bo phan|cau truc|gia dinh)\b", norm):
        return "exception_contrast" if _CONTRAST_ASK.search(norm) else "exception"
    if _STRUCTURE_ASK.search(norm):
        return "structure"
    if _SANCTION_ASK.search(norm):
        return "sanction"
    return "structure"


def _matching_passages(passages: list[dict], focus: str, task: str) -> list[dict]:
    references = {_label(ref.group()) for ref in _REF.finditer(task)}
    if focus in {"exception", "exception_contrast"}:
        task_text = normalize_for_search(task)
        selected = [p for p in passages if any(f["role"].startswith("exception") for f in p["fragments"])]
        if focus == "exception_contrast":
            for passage in passages:
                if passage in selected:
                    continue
                condition = " ".join(f["text"] for f in passage["fragments"] if f["role"] == "condition")
                words = normalize_for_search(condition).split()
                if any(" ".join(words[i:i + 3]) in task_text for i in range(len(words) - 2)):
                    selected.append(passage)
    elif focus == "sanction":
        selected = [p for p in passages if any(f["role"].startswith("sanction") for f in p["fragments"])]
    elif focus == "structure" and references:
        selected = [p for p in passages if p["heading"] in references]
    else:
        selected = passages
    return selected or passages


def _reference_rows(passages: list[dict], all_passages: list[dict], missing: set[str], question: str):
    present = [p["heading"] for p in all_passages if p["heading"]]
    found = set()
    for passage in passages:
        text = passage["body"]
        for match in _REF.finditer(text):
            prefix = text[max(0, match.start() - 80):match.start()]
            if _REFERRED.search(prefix):
                found.add(_label(match.group()))
    if _focus(question) == "limits":
        found.update(_label(ref.group()) for ref in _REF.finditer(question))
    # With a supplied clause repeated under more than one article, an
    # unqualified local reference is still ambiguous.
    return [{
        "label": label,
        "status": ("not_provided" if label in missing or label not in present else
                   "provided" if present.count(label) == 1 else "ambiguous"),
    } for label in sorted(found)]


def prepare_classroom_part(part: Part) -> dict | None:
    """Build a bounded passage selection for one QPPL part and its shared context.

    Offsets are field-relative. Bare mock Điều/Khoản labels must stay separate
    from statutory provenance. A caller handles the normal legal path on None.
    """
    if part.mode != "QPPL_STRUCTURE":
        return None
    text = f"{part.context}\n\n{part.question}"
    normalized = normalize_for_search(text)
    if (len(text) > _MAX_TEXT or not _FRAME.search(text) or contains_message_control(text)
            or _SYSTEM_CONTROL.search(normalized)
            or _OUTSIDE_ASK.search(normalize_for_search(part.question))
            or re.search(r"https?://|www\.", text, re.I)):
        return None
    parsed = parse_legal_query(text)
    if parsed.mentioned_laws or parsed.out_of_corpus_law_mentioned:
        return None
    shared, shared_missing = _extract(part.context, "context")
    own, own_missing = _extract(part.question, "question")
    passages = shared + own
    if not passages or len(passages) > _MAX_PASSAGES:
        return None
    focus = _focus(part.question)
    for i, passage in enumerate(passages, 1):
        passage["id"] = f"p{i}"
    selected = _matching_passages(passages, focus, part.question)
    return {
        "basis": "provided_hypothetical_text",
        "question": part.question,
        "focus": focus,
        "show_table": normalize_for_search(part.question).startswith("lap bang"),
        "teacher": _TEACHER,
        "passages": passages,
        "references": _reference_rows(selected, passages, shared_missing | own_missing, part.question),
        "selection": [p["id"] for p in selected],
    }


def classroom_messages(plan: dict, *, repair: bool = False) -> list[dict]:
    selection = plan["selection"]
    data = {
        "question": plan["question"],
        "focus": plan["focus"],
        "passages": [p for p in plan["passages"] if p["id"] in selection],
        "references": plan["references"],
        "required": selection,
    }
    return [
        {"role": "system", "content": plan["teacher"] + (" " + _BAD_DRAFT if repair else "")},
        {"role": "user", "content": encode_prompt_data(data)},
    ]


def _ordered(plan: dict, draft: str) -> list[str] | None:
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate draft key")
        return obj

    if not isinstance(draft, str) or len(draft) > 1000:
        return None
    try:
        parsed = json.loads(draft, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        return None
    if not isinstance(parsed, dict) or set(parsed) != {"order"}:
        return None
    order = parsed["order"]
    if (not isinstance(order, list) or not all(isinstance(key, str) for key in order)
            or sorted(order) != sorted(plan["selection"])):
        return None
    return order


def check_classroom_draft(plan: dict, draft: str) -> str | None:
    """Return a repair instruction if coverage or the output contract failed."""
    return _BAD_DRAFT if _ordered(plan, draft) is None else None


def _escape(text: str) -> str:
    # Source words are original data. Escape Markdown including raw HTML.
    return re.sub(r"([\\\x60*_\[\]<>|#])", r"\\\1", " ".join(text.split()))


def missing_sanction(plan: dict) -> list[str]:
    """A missing penalty amount matters separately from a missing procedure."""
    if plan["focus"] != "limits" or plan["show_table"]:
        return []
    unknown = {r["label"] for r in plan["references"] if r["status"] != "provided"}
    return sorted({_label(ref.group()) for passage in plan["passages"] if passage["id"] in plan["selection"]
                   for fragment in passage["fragments"] if fragment["role"] == "sanction_reference"
                   for ref in _REF.finditer(fragment["text"]) if _label(ref.group()) in unknown})


def _render_limits_table(passages: list[tuple[str, list[dict]]], references: list[dict]) -> str:
    rows = ["| Phần văn bản | Đã xác định trong đề | Cần đối chiếu |", "| --- | --- | --- |"]
    procedure_refs = set()
    for title, fragments in passages:
        details = []
        for fragment in fragments:
            role, text = fragment["role"], fragment["text"]
            if role == "procedure_reference":
                procedure_refs.update(_label(ref.group()) for ref in _REF.finditer(text))
            else:
                details.append(f'{_ROLES[role]} — “{_escape(text)}”')
        if details:
            rows.append(f"| {title} | " + " · ".join(details) + " | |")
    for row in references:
        label, status = row["label"], row["status"]
        if label in procedure_refs:
            detail = {
                "not_provided": "Cần bổ sung trình tự, thủ tục áp dụng chế tài",
                "provided": "Trình tự, thủ tục áp dụng chế tài được cung cấp trong đề",
                "ambiguous": "Cần xác định điều khoản quy định trình tự, thủ tục áp dụng chế tài",
            }[status]
        else:
            detail = {
                "not_provided": "Cần bổ sung nguyên văn phần được dẫn chiếu",
                "provided": "Đã có đoạn tương ứng trong đề",
                "ambiguous": "Cần xác định chính xác điều khoản được dẫn chiếu",
            }[status]
        if status == "provided":
            rows.append(f"| {label} | {detail} | |")
        else:
            rows.append(f"| {label} | | {detail} |")
    return "\n".join(rows)


def render_classroom_answer(plan: dict, draft: str | None = None) -> str | None:
    """Render validated selected passages or a deterministic fallback."""
    order = plan["selection"] if draft is None else _ordered(plan, draft)
    if order is None:
        return None
    by_id = {p["id"]: p for p in plan["passages"]}
    groups = []
    passages = []
    role_filters = {
        "exception": {"subject", "condition", "exception", "exception_disposition"},
        "sanction": {"subject", "condition", "secondary_duty", "sanction", "sanction_reference",
                     "procedure_reference"},
    }
    focus = plan["focus"]
    if refs := missing_sanction(plan):
        groups.append("Chưa thể xác định mức chế tài cụ thể. Bạn có thể bổ sung nguyên văn "
                      + ", ".join(refs) + " quy định biện pháp xử lý không?")
    for key in order:
        passage = by_id[key]
        title = passage["heading"] or f'Đoạn {key[1:]}'
        fragments = [item for item in passage["fragments"]
                     if focus not in role_filters or item["role"] in role_filters[focus]]
        if not fragments:
            continue
        passages.append((title, fragments))
        if plan["show_table"]:
            continue
        lines = [f"**{title} trong đề.**"]
        for item in fragments:
            lines.append(f'- {_ROLES[item["role"]]} — “{_escape(item["text"])}”.')
            if item["role"] == "disposition" and _REF.search(item["text"]) and re.search(
                r"\b(?:thực hiện qua|thực hiện bằng)\b", item["text"], re.I,
            ):
                lines.append("- Phần dẫn chiếu bổ sung cách thực hiện nghĩa vụ.")
        groups.append("\n".join(lines))
    if not passages:
        return None
    if plan["show_table"]:
        groups.append(_render_limits_table(passages, plan["references"]))
    if focus == "exception_contrast":
        exceptions = [title for title, fragments in passages if any(f["role"] == "exception" for f in fragments)]
        sanctions = [title for title, fragments in passages
                     if any(f["role"] in {"sanction", "sanction_reference"} for f in fragments)]
        if exceptions and sanctions and set(exceptions).isdisjoint(sanctions):
            groups.append(f"Hành vi làm phát sinh chế tài ở {', '.join(sanctions)} tự nó chưa "
                          f"xác lập điều kiện ngoại lệ của {', '.join(exceptions)}.")
    if missing := [row["label"] for row in plan["references"] if row["status"] != "provided"]:
        groups.append(
            "Đoạn trích chưa đủ căn cứ để chốt phần nội dung được dẫn chiếu tại "
            + ", ".join(missing)
            + ". Cần đọc đúng phần này trong văn bản giả định trước khi kết luận về chi tiết."
        )
    return "Phân tích dựa trên văn bản giả định trong đề.\n\n" + "\n\n".join(groups)
