"""Disambiguate public catalogue dates from legal effect and unsupported excerpts."""
from dataclasses import dataclass
from datetime import date
import re

from .course_claims import fold, strip_prompt
from . import publication


@dataclass(frozen=True)
class Record:
    order: str
    adopted: str
    gazette: str
    digest: str


@dataclass(frozen=True)
class Response:
    verdict: str
    text: str
    record: Record | None = None


def card(home):
    try:
        values = publication.verify(home)["dates"]
    except (KeyError, OSError, ValueError, TypeError):
        return None
    return Record(values["order_date"], values["adopted"], values["gazette_date"],
                  publication.REFERENCE_SHA)


LAW = r"luat (?:tu phap nguoi chua thanh nien|(?:so )?59 2024 qh 15)"
KIND = r"(thong qua|cong bo|dang cong bao)"
FIELDS = {"thong qua": "adopted", "cong bo": "order", "dang cong bao": "gazette"}
LABEL = {"thong qua": "thông qua", "cong bo": "công bố", "dang cong bao": "đăng Công báo"}
QUERY = r"(?:ngay nao|khi nao|vao ngay nao|vao thoi diem nao|la ngay nao)"
COMPARE = (r"phan biet ngay thong qua ngay cong bo va ngay co hieu luc cua luat|"
           r"ngay cong bo " + LAW + r" va ngay dang cong bao co trung nhau khong")
STAMP = r"(?:ngay )?([0-9]{1,2}) thang ([0-9]{1,2}) nam ([0-9]{4})"
NO_LAW = ("Mình có thể đối chiếu ngày thông qua, ngày công bố và ngày đăng Công báo của luật này. "
          "Để xét hiệu lực, cần kiểm tra điều khoản cụ thể, ngày xảy ra sự việc và quy định chuyển tiếp.")
PENAL = ("Bản lưu về chuẩn bị phạm tội có khác biệt ở phần ngoại lệ. "
         "Cần đối chiếu nguyên văn bản hợp nhất, tội danh và độ tuổi trước khi kết luận.")
LABOR = ("Bản lưu về nghỉ lễ có nhãn điểm bị lặp và thiếu hai khoản cuối. "
         "Cần đối chiếu toàn văn chính thức, loại ngày nghỉ và đối tượng lao động trước khi kết luận.")


def _classify(raw):
    """Only unambiguous bibliographic comparisons are answered from order metadata."""
    if len(raw) > 2500:
        return None
    text = " ".join(fold(raw).split())
    terms = " ".join(re.findall("[a-z0-9]+", text))
    if re.search(r"\b(?:blld|bo luat lao dong)\b", terms) and re.search(r"\bdieu 112\b", terms):
        return "labor"
    if re.search(r"\b(?:blhs|bo luat hinh su)\b", terms) and re.search(r"\bdieu 14\b", terms):
        return "penal"
    if re.search(r"\bnghi (?:le )?quoc khanh\b", terms):
        return "labor"
    if re.fullmatch(r"(?:nguoi )?chuan bi pham toi (?:luon|deu) phai chiu trach nhiem hinh su.*", terms):
        return "penal"
    if re.search(r"\b(?:tu phap nguoi chua thanh nien|59 2024 qh ?15|30 2024 l ctn)\b",terms):
        return "juvenile"
    if re.fullmatch(COMPARE, terms):
        return "general"
    return None


def applies(raw):
    return _classify(raw) is not None


def _normalize(raw):
    text = " ".join(fold(raw).split())
    text = re.sub(r"\b(dung|d)\s*/\s*(sai|s)\b", r"\1 \2", text)
    # Match a single date with the same separator in both positions.
    text = re.sub(r"\b([0-9]{1,2})([-/])([0-9]{1,2})\2([0-9]{4})\b",
                  r"\1 thang \3 nam \4", text)
    if re.search(r"[^a-z0-9\s/.,?!:]", text):
        return ""
    text = re.sub(r"\b59\s*/\s*2024\s*/\s*qh15\b", "59 2024 qh15", text)
    if "/" in text:
        return ""
    return strip_prompt(text)


def _format(value):
    return date.fromisoformat(value).strftime("%d/%m/%Y")


def answer(raw, record):
    category = _classify(raw)
    if not category:
        return None
    if category in ("labor", "penal"):
        return Response("", LABOR if category == "labor" else PENAL)
    if record is None:
        return Response("", "Không kiểm tra được hồ sơ công bố. Cần đối chiếu bản gốc.")
    text = _normalize(raw)
    verdict = ""
    if re.fullmatch(COMPARE, text):
        intro = ("Ngày công bố và ngày đăng Công báo là hai mốc khác nhau."
                 if category == "juvenile" else
                 "Ngày thông qua là ngày cơ quan lập pháp biểu quyết thông qua luật. Ngày công bố gắn "
                 "với lệnh công bố. Ngày có hiệu lực là mốc bắt đầu thi hành theo quy định liên quan.")
    else:
        verb = LAW + r" (?:duoc |da duoc )?" + KIND + " "
        noun = r"ngay " + KIND + " " + LAW + " "
        query = re.fullmatch(verb + QUERY, text) or re.fullmatch(noun + QUERY, text)
        claim = re.fullmatch(noun + r"(?:la )?" + STAMP, text) or re.fullmatch(
            verb + r"(?:vao )?" + STAMP, text)
        if not (query or claim):
            return Response("", NO_LAW)
        kind = (query or claim)[1]
        expected = getattr(record, FIELDS[kind])
        if claim:
            try:
                actual = date(int(claim[4]), int(claim[3]), int(claim[2]))
            except ValueError:
                return Response("", "Ngày nêu trong nhận định không hợp lệ. Hãy kiểm tra lại ngày, tháng và năm.")
            verdict = "ĐÚNG." if actual.isoformat() == expected else "SAI."
        intro = f"Ngày {LABEL[kind]} Luật Tư pháp người chưa thành niên là **{_format(expected)}**."
    body = (
        f"{intro}\n\n**Căn cứ.** [Lệnh công bố số 30/2024/L-CTN]({publication.ORDER_PAGE}) "
        f"và [Công báo số 1537 + 1538, trang 2–3]({publication.INDEX}).\n\n"
        f"**Giải thích.** Quốc hội thông qua Luật 59/2024/QH15 ngày {_format(record.adopted)}. "
        f"Lệnh công bố của Chủ tịch nước ghi ngày {_format(record.order)}. "
        f"Số Công báo đăng lệnh và phần đầu của luật ghi ngày {_format(record.gazette)}.\n\n"
        "**Ví dụ.** Nếu đề hỏi ngày công bố, hãy đọc ngày ghi trên lệnh. "
        "Ngày in ở đầu trang Công báo trả lời câu hỏi về ngày đăng. "
        "Các mốc này chưa xác định điều khoản nào áp dụng cho một vụ việc."
    )
    return Response(verdict, body, record)
