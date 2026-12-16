"""Check an explicit conduct-as-sanction claim in an open QPPL lesson."""

from __future__ import annotations

from collections.abc import Iterator
import re

from VietLawAssist_Cloud_V2.data.text_norm import normalize_for_search, strip_vietnamese_diacritics


_NORM = re.compile(r"\b(?:qppl|quy pham phap luat)\b")
_COMPONENTS = re.compile(r"\b(?:cau truc|co cau|bo phan|gia dinh|che tai|gach duoi|bang on)\b")
_SANCTION_COLUMN = re.compile(r"che tai(?: neu co)?")
_MARKDOWN = re.compile(r"[*_\x60]")
_LABEL_ONLY = re.compile(r"che tai(?: neu co)?(?: chinh la| la| gom)?")
_SENTENCE = re.compile(r"(?P<text>.*?)(?P<end>[.!?;](?=\s|$)|$)")
_CONTRAST = re.compile(r",\s*(?=(?:con|nhung|tuy nhien|nguoc lai)\s)")
_SANCTION_LABEL = re.compile(
    r"\bche tai(?:\s*\(\s*neu co\s*\)| neu co)?(?:\s*(?::|[–—]|->)|\s+[-=]\s+|"
    r"\s+(?:(?:chinh|thuong)\s+)?(?:la|gom|bao gom)\s+)\s*"
)
_REVERSE = re.compile(r"\b(?:la|duoc (?:coi|xem) la)\s+(?:mot\s+)?che tai\b")
_DENIED = re.compile(
    r"\b(?:khong|chua) (?:phai|the|nen|duoc) (?:la|goi|noi|cho rang|"
    r"coi|xem|gan|hieu|xac dinh|xep|viet|ket luan)\b"
)
_REJECTED = re.compile(
    r"\b(?:la|deu) sai(?: lam)?$|\b(?:la|deu) nham(?: lan)?$|"
    r"\b(?:la|deu) khong (?:dung|chinh xac)$"
)
_PLAIN_QUESTION = re.compile(r"^(?:co phai|lieu|tai sao|vi sao)\b|\b(?:hay khong|dung khong)$")
_TEACHING_HYPOTHESIS = re.compile(
    r"^(?:neu|gia su|gia du) (?:(?:noi|viet|goi|cho rang|coi|xem|gan) )?che tai\b"
)
_LEADING_ROLE = re.compile(
    r"^(?:nguoi|chu the|ca nhan|to chuc|hoc sinh|sinh vien|thi sinh|ben)\b(?: \w+){0,6}? "
    r"(?=(?:khong duoc|khong co quyen|phai|co quyen|duoc phep|cam|(?:bi )?nghiem cam)\b)"
)
_DISPOSITION = re.compile(
    r"^(?:lenh )?(?:khong duoc|khong co quyen|cam|(?:bi )?nghiem cam|phai|co quyen|duoc phep)\b"
)
_ABSENCE = re.compile(
    r"^(?:(?:khong|chua)(?: duoc)? (?:neu|quy dinh|de cap|xac dinh|the hien|ghi trong)"
    r"(?:$| truc tiep\b| rieng\b| trong\b| o\b)|khong the ket luan\b)"
)
_EXPRESS_SANCTION = re.compile(
    r"^phai (?:tu (?:minh )?)?(?:nop phat|boi thuong(?: thiet hai)?|"
    r"chiu (?:trach nhiem|muc phat|hinh phat)|khac phuc hau qua)\b"
)
_DEPRIVATION = re.compile(
    r"^(?:khong (?:duoc|co quyen)|cam|(?:bi )?nghiem cam) "
    r"(?:(?:tiep tuc|duoc phep) )?(?:hanh nghe|dam nhiem chuc vu|"
    r"ung cu|du thi|dang ky du thi|tham gia ky thi|huong (?:uu dai|tro cap)|"
    r"su dung (?:giay phep|chung chi))\b"
)
_ADVERSE_TRIGGER = re.compile(r"\b(?:vi pham|tai pham|gian lan|bi xu ly|bi xu phat|quyet dinh xu ly)\b")
_DEPRIVATION_PERIOD = re.compile(
    r"\b(?:trong )?\d+ (?:ngay|tuan|thang|nam)\b|"
    r"\b(?:trong thoi han|ke tu (?:ngay|luc|khi))\b"
)
_CONDITIONAL = re.compile(r"^(?:neu|khi|truong hop|trong truong hop) .+? thi (?P<effect>.+)")


def _norm_topic(question: str) -> bool:
    words = normalize_for_search(question)
    return bool(
        (_NORM.search(words) and _COMPONENTS.search(words))
        or all(re.search(rf"\b{part}\b", words) for part in ("gia dinh", "quy dinh", "che tai"))
    )


def norm_guidance(question: str) -> str | None:
    if _norm_topic(question):
        return (
            "Khi phân tích QPPL, tách đối tượng và điều kiện, cách xử sự, rồi đến hậu quả "
            "bất lợi khi vi phạm. Xếp lệnh cấm, cụm “không được”, quyền và nghĩa vụ vào "
            "phần quy định khi chúng nêu cách xử sự. Chỉ ghi chế tài cụ thể nếu văn bản "
            "hoặc giả định của ví dụ thực sự nêu hậu quả của vi phạm. Nếu chỉ có dẫn chiếu "
            "thì nêu dẫn chiếu. Nếu đoạn đang xét không nêu chế tài, ghi rõ điều đó."
        )
    return None


def _sanction_cells_and_sentences(answer: str) -> Iterator[tuple[str, bool]]:
    """Keep table columns and section labels local to the content they identify."""
    pending_label = False
    sanction_column = None
    for raw in strip_vietnamese_diacritics(answer).lower().splitlines():
        line = _MARKDOWN.sub("", raw).strip()
        if not line:
            continue
        if line.count("|") >= 2:
            cells = [part.strip() for part in line.strip("|").split("|")]
            names = [normalize_for_search(cell) for cell in cells]
            if names and _SANCTION_COLUMN.fullmatch(names[0]) and len(cells) == 2:
                yield cells[1], True
            elif any(_SANCTION_COLUMN.fullmatch(name) for name in names):
                sanction_column = next(i for i, name in enumerate(names) if _SANCTION_COLUMN.fullmatch(name))
            elif sanction_column is not None and sanction_column < len(cells):
                yield cells[sanction_column], True
            for cell in cells:
                yield cell, False
            pending_label = False
            continue
        sanction_column = None
        if _LABEL_ONLY.fullmatch(normalize_for_search(line.lstrip("-+> "))):
            pending_label = True
            continue
        for part in _SENTENCE.finditer(line):
            if part["end"] == "?" or not part["text"].strip():
                continue
            for phrase in _CONTRAST.split(part["text"]):
                yield phrase, pending_label
                pending_label = False


def _is_conduct(text: str, *, context: str = "") -> bool:
    norm = normalize_for_search(text)
    norm = norm.removeprefix("viec ")
    if conditional := _CONDITIONAL.match(norm):
        context = f"{context} {norm[:conditional.start('effect')]}"
        norm = conditional["effect"]
    # If "if" heads an entire quotation introducing the conduct, use the
    # consequence after "thì". An uncompleted conditional only gives facts.
    if not _DISPOSITION.match(norm):
        norm = _LEADING_ROLE.sub("", norm)
    if not _DISPOSITION.match(norm) or _ABSENCE.match(norm) or _EXPRESS_SANCTION.match(norm):
        return False
    adverse_trigger = _ADVERSE_TRIGGER.search(f"{context} {norm}")
    if adverse_trigger and re.match(r"^phai (?:hoan tra|tra lai|khoi phuc)\b", norm):
        return False
    has_duration = _DEPRIVATION_PERIOD.search(norm)
    if _DEPRIVATION.match(norm):
        return not (adverse_trigger or has_duration)
    # A temporary loss of a local privilege can also follow a violation.
    if norm.startswith(("khong duoc ", "khong co quyen ", "cam ", "nghiem cam ", "bi nghiem cam ")) and adverse_trigger and has_duration:
        return False
    return True


def norm_issue(question: str, answer: str) -> str | None:
    if not _norm_topic(question):
        return None
    for phrase, under_label in _sanction_cells_and_sentences(answer):
        norm = normalize_for_search(phrase)
        if _PLAIN_QUESTION.search(norm) or _TEACHING_HYPOTHESIS.match(norm) or _REJECTED.search(norm):
            continue
        if marker := _SANCTION_LABEL.search(phrase):
            before = normalize_for_search(phrase[:marker.start()])
            after = phrase[marker.end():]
        elif reverse := _REVERSE.search(norm):
            before = norm[:reverse.start()]
            if not before.rstrip().endswith("khong phai") and not _DENIED.search(before) and _is_conduct(before):
                break
            continue
        elif under_label:
            before, after = "", phrase
        else:
            continue
        if not _DENIED.search(before) and _is_conduct(after, context=before):
            break
    else:
        return None
    return (
        "Xếp lệnh cấm, quyền hoặc nghĩa vụ nêu cách xử sự vào phần Quy định. "
        "Chỉ ghi chế tài khi tình huống cho biết hậu quả pháp lý bất lợi do vi phạm. "
        "Nếu tình huống chỉ nêu điều kiện và cách xử sự thì ghi rõ chưa nêu chế tài. "
        "Giữ nguyên dữ kiện của đề và của ví dụ."
    )
