"""Date-specific text for amended provisions on territorial scope, retroactivity and expiry."""
from datetime import date
from hashlib import sha256
import re

from VietLawAssist_Cloud_V2.rag.fts_search import RetrievedDoc

# Original text, Government publication of 64/2025/QH15, articles 54, 55 and 57.
# The indexed edition incorporates art. 1(20-22) of 87/2025/QH15 from July.
_ORIGINAL = {
    54: ("2351567d3b184a35b3eeec3b6da3ff866201b3ae3861d309b5248bfccbfb8223",
         "2. Văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân ở đơn vị hành chính nào thì "
         "có hiệu lực trong phạm vi đơn vị hành chính đó và phải được quy định cụ thể ngay trong văn bản "
         "đó. Trường hợp có sự thay đổi về địa giới đơn vị hành chính thì hiệu lực về không gian và đối "
         "tượng áp dụng của văn bản quy phạm pháp luật được xác định như sau:\na) Trường hợp một đơn vị "
         "hành chính được chia thành nhiều đơn vị hành chính mới cùng cấp, văn bản quy phạm pháp luật của "
         "Hội đồng nhân dân, Ủy ban nhân dân của đơn vị hành chính được chia vẫn có hiệu lực đối với các "
         "đơn vị hành chính mới cho đến khi Hội đồng nhân dân, Ủy ban nhân dân của đơn vị hành chính mới "
         "có quyết định khác;\nb) Trường hợp nhiều đơn vị hành chính được nhập thành một đơn vị hành chính "
         "mới cùng cấp thì Hội đồng nhân dân, Ủy ban nhân dân của đơn vị hành chính mới quyết định việc áp "
         "dụng văn bản quy phạm pháp luật của Hội đồng nhân dân, Ủy ban nhân dân của đơn vị hành chính "
         "được nhập hoặc ban hành văn bản quy phạm pháp luật mới;\nc) Trường hợp một phần địa giới của đơn "
         "vị hành chính được điều chỉnh về một đơn vị hành chính khác thì văn bản quy phạm pháp luật của "
         "Hội đồng nhân dân, Ủy ban nhân dân của đơn vị hành chính được mở rộng có hiệu lực đối với phần "
         "địa giới của đơn vị hành chính được điều chỉnh."),
    55: ("755bd198da44838bfcbbcfd33287088381addcb82f8483e94d59b021309b70db",
         "3. Văn bản quy phạm pháp luật của Hội đồng nhân dân cấp huyện, Ủy ban nhân dân cấp huyện "
         "không được quy định hiệu lực trở về trước."),
    57: ("1f0817c2290ae819f24fabec70c2b3db5330a0acb55592ece7b246ff1687e8c0",
         "2. Văn bản quy phạm pháp luật hết hiệu lực toàn bộ hoặc một phần do có văn bản quy phạm "
         "pháp luật khác thay thế hoặc sửa đổi, bổ sung thì văn bản quy định chi tiết, quy định biện pháp "
         "cụ thể để tổ chức, hướng dẫn thi hành văn bản đó tiếp tục có hiệu lực trong trường hợp không trái "
         "với văn bản quy phạm pháp luật thay thế hoặc sửa đổi, bổ sung, trừ trường hợp được công bố hết hiệu "
         "lực toàn bộ hoặc một phần. Văn bản công bố phải được đăng tải trên công báo điện tử, cơ sở dữ liệu "
         "quốc gia về pháp luật."),
}
_START = date(2025, 4, 1)
_AMENDED = date(2025, 7, 1)
_END = date(2027, 3, 1)
_AS_OF = re.compile(
    r"\b(?:(?:tai|vao|den|luc|ngay) )?(?:ngay )?(\d{1,2}) (?:thang )?(\d{1,2}) (?:nam )?(\d{4})\b"
)


def edition(text: str) -> date | None:
    """Resolve an unambiguous period only. Numbers in 64/2025/QH15 are not dates."""
    try:
        dates = [date(int(y), int(m), int(d)) for d, m, y in _AS_OF.findall(text)]
    except ValueError:
        return None
    # Publication years in references to other laws are not event dates.
    timeline = re.sub(r"\b(?:blhs|blds|blld|bo luat hinh su|bo luat dan su|hien phap) (?:nam )?\d{4}\b", "", text)
    if re.search(r"\b(?:19\d\d|20(?:[01]\d|2[0-4]|2[7-9]|[3-9]\d))\b", timeline):
        return None
    if not dates:
        if re.search(r"\b(?:dau nam 2025|truoc (?:ngay|thang))\b", text):
            return None
        dates = [date(2025, int(m), 1) for m in re.findall(r"\bthang (0?[1-9]|1[012]) (?:nam )?2025\b", text)]
    today = date.today()
    dates = dates or [today]
    if any(d < _START or d >= _END or d > today for d in dates):
        return None
    revisions = {_AMENDED if d >= _AMENDED else _START for d in dates}
    return revisions.pop() if len(revisions) == 1 else None


def bind_edition(doc: RetrievedDoc, revision: date | None) -> RetrievedDoc | None:
    if doc.law_code != "VBQPPL2025" or doc.article_number not in _ORIGINAL:
        return doc
    expected, original = _ORIGINAL[doc.article_number]
    if revision is None or sha256(" ".join(doc.content.split()).encode()).hexdigest() != expected:
        return None
    update = {"effective_date": revision.isoformat()}
    if revision == _START:
        prefix, marker, _ = doc.content.partition("\n" + original[:2] + " ")
        if not marker:
            return None
        update.update(
            content=prefix + "\n" + original,
            law_name="Luật Ban hành văn bản quy phạm pháp luật số 64/2025/QH15 (bản gốc)",
            verification_source="https://xaydungchinhsach.chinhphu.vn/toan-van-luat-so-64-2025-qh15-ban-hanh-van-ban-quy-pham-phap-luat-119250311155839688.htm",
            deprecation_warning="Bản gốc áp dụng từ 01/04/2025 đến hết 30/06/2025.",
        )
    return doc.model_copy(update=update)
