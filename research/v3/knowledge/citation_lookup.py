"""Resolve explicit article requests in the CPU application, before inference or streaming.

The frozen V2 store supplies any displayed content. The 003 integrity metadata
and the 010 review queue can remove candidates, never authorize new material.
"""
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
from hashlib import sha256
import re
import unicodedata

from .course_claims import fold
from .course_civil import civil_form, split_reference
from .corrections import route
from .correction_audit import INPUT, authenticate
from .legal import parse_structure, verify_span
from .recovery import checked_path, digest, load_json, require

CIVIL = "BLDS2015"
PENAL = "BLHS2015"
RULES = "VBQPPL2025"
INDEX_PIN = "329c83ebbda1ec6e9c5ddc32ab00e23fb4664b94ad2d4924fcfe8d2003d96edf"
ARTICLE = re.compile(r"\bdieu\s*(\d{1,4})([a-z]?)\b")
LAW = {
    CIVIL:r"\b(?:blds|bo luat dan su)(?:\s*(?:nam\s*)?(\d{4}))?\b",
    PENAL:r"\b(?:blhs|bo luat hinh su)(?:\s*(?:nam\s*)?(\d{4}))?\b",
    RULES:r"\b(?:luat (?:ban hanh )?(?:van ban quy pham phap luat|vbqppl)|vbqppl)(?:\s*(?:nam\s*)?(\d{4}))?\b",
}
DATE = re.compile(r"\b(?:\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})\b")
REQUEST = re.compile(
    r"(?:(?:hay |vui long |cho toi |giup toi )?(?:tra cuu|tra|cho biet|trinh bay|neu|xem|doc|trich dan)"
    r"(?: noi dung)?(?: cua)? |noi dung (?:cua )?)?"
    r"(?:diem [a-z] )?(?:khoan \d+ )?dieu \d+ (?:cua )?(?:blds|bo luat dan su)"
    r"(?: (?:nam )?2015)?(?: (?:quy dinh (?:ve )?gi|quy dinh nhu the nao|noi ve gi|la gi|co noi dung gi))?"
)
TEXT = {
    "LAW_REQUIRED":"Bạn muốn tra văn bản nào? Hãy ghi tên luật và năm ban hành cùng số điều. "
                   "Nhiều văn bản có cùng số điều nhưng nội dung khác nhau.",
    "MULTIPLE":"Hãy tách các căn cứ thành từng câu, mỗi câu ghi rõ điều, khoản và tên văn bản.",
    "LABEL_MISMATCH":"Bạn ghi điểm đ ở khoản 1. Bản đối chiếu không có nhãn này tại khoản đó. "
                     "Kiểm tra lại chữ d và đ trong đề. Không thể lấy điểm đ của khoản 2 thay thế.",
    "REPEAL":"Vị trí này có ghi chú bãi bỏ trong bản đối chiếu. Hãy cung cấp thời điểm xảy ra sự việc "
             "và văn bản áp dụng để kiểm tra quy định chuyển tiếp.",
    "REVIEW":"Phần bạn hỏi đang được đối chiếu với văn bản gốc và các lần sửa đổi. "
             "Chưa thể dùng để kết luận. Hãy ghi rõ thời điểm sự việc và phiên bản cần tra.",
    "DATE_REQUIRED":"Bạn cần áp dụng quy định vào ngày nào và văn bản do cấp nào ban hành? "
                    "Mốc 01/07/2025 có thể làm thay đổi phần cần đối chiếu.",
    "DATE_INVALID":"Ngày áp dụng chưa hợp lệ. Hãy ghi một ngày theo dạng ngày/tháng/năm.",
    "TRANSITION":"Cần kiểm tra điều khoản chuyển tiếp. Hãy nêu cấp ban hành và thời điểm có văn bản "
                 "thay thế hoặc quy định khác của cơ quan có thẩm quyền, nếu có.",
    "MISSING_POINT":"Bản gốc tại mốc này không có điểm d ở khoản 2. Cần phân biệt với bản sửa đổi "
                    "từ ngày 01/07/2025.",
    "SUCCESSOR":"Mốc này cần kiểm tra văn bản kế tiếp và các trường hợp chuyển tiếp. "
                "Không thể dùng nguyên số điều của bản cũ.",
    "EDITION":"Chưa đối chiếu được phiên bản tại thời điểm bạn hỏi. Hãy kiểm tra tên văn bản, năm và ngày áp dụng.",
    "BAD_REFERENCE":"Không tìm thấy chính xác vị trí này. Kiểm tra số điều, khoản và chữ cái của điểm.",
    "CONFLICT":"Căn cứ bạn ghi không hỗ trợ nhận định này. Hãy kiểm tra lại bộ luật, điều và khoản "
               "hoặc gửi riêng nhận định để đối chiếu.",
    "UNSUPPORTED":"Chưa đối chiếu được toàn bộ nhận định với điều khoản bạn nêu. "
                  "Hãy tách phần tra văn bản và phần nhận định cần giải thích.",
    "SOURCE_CHANGED":"Bản lưu không khớp hồ sơ đối chiếu hoặc thiếu phần bạn hỏi. Cần kiểm tra lại nguồn gốc.",
}


@dataclass(frozen=True)
class Reference:
    reason: str
    law: str | None = None
    number: str | None = None
    clause: str | None = None
    point: str | None = None
    day: str | None = None
    guidance: str = ""

    def message(self):
        if self.reason == "CONFLICT" and self.guidance:
            return "Căn cứ bạn ghi chưa đủ để kết luận. " + self.guidance
        if self.reason == "REVIEW" and self.law==PENAL and (self.number,self.clause,self.point)==("174","1","d"):
            return "Đã nhận diện điểm d khoản 1. Nhãn điểm này còn chênh lệch giữa hai bản lưu. Cần kiểm tra bản gốc."
        if self.reason=="LAW_REQUIRED" and self.number=="174":
            return "Bạn muốn tra Bộ luật Dân sự hay Bộ luật Hình sự? Cả hai đều có số điều 174. Hãy ghi thêm tên luật và năm."
        return TEXT[self.reason]


def _day(text):
    matches = DATE.findall(text)
    if not matches:
        return None
    if len(matches)!=1:
        return "invalid"
    s=matches[0]
    try:
        if "/" in s:
            d,m,y=map(int,s.split("/"))
            return date(y,m,d).isoformat()
        return date.fromisoformat(s).isoformat()
    except ValueError:
        return "invalid"


def conflict_guidance(body, ref):
    """Point to the question to check, never turn a different citation into an answer."""
    from .course_claims import parse_state

    if parse_state(body):
        return ("Đây là nhận định lý luận về Nhà nước. Hãy bỏ phần dẫn điều luật và gửi "
                "riêng nhận định để đối chiếu với học liệu Chương 1.")
    if ref.law != CIVIL or ref.day:
        return ""
    rule = civil_form(body)
    if not rule:
        return ""
    if rule.article == 644 and rule.verdict is None and ref.number == "644":
        return ("Bạn hỏi về tất cả các nhóm người được hưởng. Hãy kiểm tra toàn bộ quy định "
                "và các trường hợp bị loại trừ. Một điểm hoặc một khoản chỉ cho biết một phần.")
    if ref.number == str(rule.article) and ref.clause and ref.clause != str(rule.clause):
        if rule.article == 611:
            return ("Khoản bạn nêu nói về thời điểm mở thừa kế. Để xác định địa điểm, "
                    "hãy kiểm tra quy định về nơi cư trú cuối cùng của người để lại di sản."
                    if rule.clause==2 and ref.clause=="1" else
                    "Hãy kiểm tra riêng thời điểm và địa điểm mở thừa kế. Hai nội dung nằm ở hai khoản khác nhau.")
        if rule.article == 620 and rule.clause == 2:
            return ("Bạn đang hỏi về hình thức từ chối nhận di sản. Hãy tra riêng yêu cầu về "
                    "việc lập văn bản và thông báo, tách khỏi điều kiện được từ chối.")
        if rule.article == 20 and rule.clause == 2:
            return ("Hãy tách mốc tuổi thành niên khỏi quy định về năng lực hành vi dân sự "
                    "đầy đủ. Khi kiểm tra từ “luôn”, cần xét cả ngoại lệ.")
    if rule.article == 644 and ref.number == "651":
        return ("Hãy tách hàng thừa kế theo pháp luật khỏi phạm vi người được hưởng di sản "
                "không phụ thuộc vào nội dung di chúc. Gửi riêng câu hỏi về nhóm thứ hai.")
    if rule.article == 612 and ref.number == "644":
        return ("Bạn hỏi về thành phần di sản. Hãy tra khái niệm di sản và phân biệt tài sản "
                "riêng với phần của người chết trong tài sản chung.")
    return ""


def inspect_reference(query):
    from .course_chat import course_proposition
    raw = unicodedata.normalize("NFC",query).lower()
    # Unicode folding collapses d/đ. Recover the point from the original characters.
    text = fold(raw)
    if (re.search(r"\b(?:dieu|khoan)\s*[-+−–.,:/]\s*\d|\b(?:dieu|khoan)\s*\d+[./]\d",text)
            or re.search(r"\bdieu\s*\d{5,}",text)):
        return Reference("BAD_REFERENCE")
    numbers = ARTICLE.findall(text)
    if not numbers:
        return None
    laws = [(key,m.group(1)) for key,rx in LAW.items() for m in re.finditer(rx,text)]
    if len(numbers)!=1 or len(laws)>1 or re.search(r"\bdieu\s*\d+\s*(?:va|,|den|-)\s*\d+\b",text):
        return Reference("MULTIPLE")
    n,suffix = numbers[0]
    if not laws:
        if re.search(r"\b(?:blld|hien phap|bo luat|luat|nghi dinh|thong tu|bltths|bllt|bld|bhxh)\b",text):
            return None
        return Reference("LAW_REQUIRED",number=n)
    code,year=laws[0]
    clauses=re.findall(r"\bkhoan\s*(\d+[a-z]?)\b",text)
    pts=re.findall(r"\b(?:điểm|diem|điem|diểm)\s*([a-zđ])\b",raw)
    if len(clauses)>1 or len(pts)>1:
        return Reference("MULTIPLE")
    clause=next(iter(clauses),None)
    point=next(iter(pts),None)
    day=_day(text)
    ref=Reference("REVIEW",code,n,clause,point,day)
    def issue(reason):
        return replace(ref,reason=reason)
    if (suffix or n.startswith("0") or (clause and not re.fullmatch("[1-9][0-9]{0,2}",clause))
            or (re.search(r"\bdiem\s",re.sub(r"\b(?:thoi|dia)\s+diem\b","",text)) and not point) or (point and not clause)):
        return issue("BAD_REFERENCE")
    if day=="invalid":
        return issue("DATE_INVALID")
    if year and year != ("2025" if code==RULES else "2015"):
        return issue("EDITION")
    body, explicit = split_reference(query)
    if explicit and (course_proposition(body) or civil_form(body)) and not civil_form(query):
        return replace(ref, reason="CONFLICT", guidance=conflict_guidance(body, ref))
    if code == RULES and n in {"54","55","57"}:
        if not day:
            return issue("DATE_REQUIRED")
        if day < "2025-04-01":
            return issue("EDITION")
        if day >= "2027-03-01":
            return issue("SUCCESSOR")
        if clause and route(code,n,clause,point,day)["decision"]=="NO_LOCATOR_IN_EDITION":
            return issue("MISSING_POINT")
        return issue("TRANSITION") if day >= "2025-07-01" else ref
    if code == PENAL and n in {"10","11","134","138","174","180","287","341"}:
        if day and day < ("2026-01-01" if n=="134" else "2018-01-01"):
            return issue("EDITION")
        if clause and n=="174":
            reason=route(code,n,clause,point,day or "2026-01-01")["decision"]
            if reason=="NO_LOCATOR_IN_EDITION":
                return issue("LABEL_MISMATCH")
            if reason=="REPEALED_MARKER":
                return issue("REPEAL")
        return ref
    if code!=CIVIL:
        if re.search(r"\b(?:thua ke|huong di san)\b",text) and "di chuc" in text:
            return issue("CONFLICT")
        # Explicit lookups outside the checked civil index must not use fuzzy holdings.
        if re.fullmatch(r"(?:(?:tra cuu|noi dung|trich dan|tra) )?(?:diem [a-z] )?(?:khoan \d+ )?"
                        r"dieu \d+ (?:cua )?(?:blhs|bo luat hinh su|(?:luat (?:ban hanh )?)?"
                        r"(?:van ban quy pham phap luat|vbqppl))(?: (?:nam )?\d{4})?"
                        r"(?: (?:quy dinh (?:ve )?gi|noi (?:ve )?gi|la gi|co noi dung gi))?",
                        " ".join(re.findall("[a-z]+|[0-9]+", text))):
            return ref
        return None
    if day or re.search(r"\b(?:nam |ngay |tai )?(?:19|20)\d\d\b",text.replace("2015","")):
        return issue("EDITION")
    if civil_form(query):
        return None
    request = re.sub(
        r"^(dieu\s*\d+\s+(?:cua )?(?:bo luat dan su|blds)(?: (?:nam )?2015)?)\s*,?\s+(khoan\s*\d+)\b",
        r"\2 \1", text.strip())
    words = " ".join(re.findall("[a-z]+|[0-9]+",request))
    if REQUEST.fullmatch(words) and not re.search(r"[^a-z0-9\s.,?!:]",text):
        return issue("LOOKUP")
    return issue("UNSUPPORTED")


def source_index(home):
    """Pin the old checked article blocks and subtract every disputed article."""
    def read(key,pin):
        file=checked_path(home,key)
        require(digest(file)==pin,"unexpected integrity metadata")
        return load_json(file)
    prev=read("evidence/source-units-003/audit.json",INPUT["source-units-003/audit.json"])
    queue=read("drafts/corrections-010/index.json",INDEX_PIN)
    authenticate(queue)
    blocked={(r["basis"]["code"],r["basis"]["article"]) for r in queue["rows"]}
    units=defaultdict(dict)
    for row in prev["rows"]:
        if row["law_code"]!=CIVIL:
            continue
        n=row["article"]
        if row["comparison"]!="MATCH_NFC_WHITESPACE" or not row["proof"]:
            blocked.add((CIVIL,n))
        key=(row["clause_label"],row["point_hint"])
        require(key not in units[n],"nonunique source unit")
        units[n][key]=row["proof"]
    return {n:(prev["locations"][CIVIL+":"+n]["block_text_sha256"],u)
            for n,u in units.items() if (CIVIL,n) not in blocked}


def _hash(text):
    return sha256(text.encode("utf-8")).hexdigest()


def excerpt(ref,store,index):
    """Look up the exact V2 article, then verify the source span and label before display."""
    n,k,p = ref.number,ref.clause,ref.point
    if ref.reason!="LOOKUP" or ref.law!=CIVIL or n not in index:
        return None,"REVIEW" if n in {str(i) for i in range(1,690)} else "BAD_REFERENCE"
    pin,rows=index[n]
    doc_id=f"{CIVIL}_D{n}"
    d=store.get_doc_by_id(doc_id,"article")
    if (not d or d.doc_id!=doc_id or d.doc_type!="article" or d.law_code!=CIVIL or d.article_number!=int(n)
            or not d.is_active or d.verification_status!="verified_official" or d.source_doc!="91/2015/QH13"
            or d.effective_date!="2017-01-01" or d.deprecation_warning or _hash(d.content)!=pin):
        return None,"SOURCE_CHANGED"
    raw = d.content
    text=raw
    if k:
        spans=parse_structure(raw)
        selected=[s for s in spans if s.kind==("point" if p else "clause") and s.clause==k and s.point==p]
        proof=rows.get((k,p))
        if len(selected)!=1 or not proof:
            return None,"BAD_REFERENCE"
        if not all(verify_span(raw,s) for s in spans):
            return None,"SOURCE_CHANGED"
        chosen=selected[0]
        for part in proof:
            a,b=part["start"],part["end"]
            parent = next((s for s in spans if s.kind=="clause" and s.clause==k),None)
            enclosing=parent if part["kind"]=="clause_lead" else chosen
            if not (enclosing and enclosing.start<=a<b<=enclosing.end and _hash(raw[a:b])==part["raw_sha256"]):
                return None,"SOURCE_CHANGED"
        text=raw[chosen.start:chosen.end].strip()
        if p:
            if len(proof)!=2 or proof[0]["kind"]!="clause_lead" or proof[1]["kind"]!="point":
                return None,"SOURCE_CHANGED"
            # The UI re-parses the numbered parent before resolving a point.
            # Keep its original marker and verify it inside the pinned source block.
            if not parent or not re.fullmatch(re.escape(k)+r"\.\s+",raw[parent.start:proof[0]["start"]]):
                return None,"SOURCE_CHANGED"
            text=raw[parent.start:proof[0]["end"]]+"\n"+text
    return d.model_copy(update={"content":text,"exact_match":True}),None

def single(ref,store,backend,make_hit,index,selected):
    """Send only the audited heading as a claim. Cross-references inside a verbatim
    excerpt are part of that source, never additional evidence for an assertion.
    """
    from .course_sheet import GAP
    mode=backend.ArchetypeMode.FREE_CHAT if selected=="AUTO" else backend.ArchetypeMode(selected)
    today=backend.vietnam_today()
    doc=None
    if ref.reason=="LOOKUP":
        doc,problem=excerpt(ref,store,index)
        if problem:
            ref=replace(ref,reason=problem)
    if doc:
        label = (f"Điểm {ref.point} " if ref.point else "")
        if ref.clause:
            label += ("khoản " if label else "Khoản ") + ref.clause+" "
        heading=f"{label}Điều {ref.number} Bộ luật Dân sự 2015"
        guard=backend.audit_citations_against_corpus(
            heading,store,allowed_doc_ids={doc.doc_id},allow_corpus_expansion=False,mode=mode)["guardrail"]
        verified={r["article_id"] for r in guard["citations"] if r.get("verified")}
        if (guard["unverified_citations"] or verified!={doc.doc_id} or guard.get("grounding_issue")
                or guard.get("claim_entailment")=="CONTRADICTED"):
            doc=None
            ref=replace(ref,reason="SOURCE_CHANGED")
    if doc:
        answer=(f"**{heading}**\n\n"+"\n".join("> "+line for line in doc.content.splitlines())
                +"\n\n*Trích từ bản lưu 91/2015/QH13 để học tập. Cần kiểm tra hiệu lực và ngoại lệ "
                 "trước khi áp dụng vào vụ việc.*")
        guard["audit_target"]="lookup_heading"
        guard["excerpt_sha256"]=_hash(doc.content)
    else:
        answer=GAP+"\n\n"+ref.message()
        guard=backend.audit_citations_against_corpus(
            "",store,allowed_doc_ids=set(),allow_corpus_expansion=False,mode=mode)["guardrail"]
        guard["audit_target"]="no_statutory_claim"
    ids=[doc.doc_id] if doc else []
    hits=[make_hit(doc,1,today)] if doc else []
    result="answer" if doc else "abstain"
    decision=backend.AbstainDecision(
        should_abstain=not doc,
        reason=backend.AbstainReason.PASS_EVIDENCE if doc else backend.AbstainReason.ABSTAIN_LOW_CONFIDENCE,
        message_vi="Đã kiểm tra văn bản và vị trí trích." if doc else ref.message()).model_dump(mode="json")
    prov=dict(mode=mode.value,temperature=backend.resolve_temperature(mode),
              corpus_sha256=store.corpus_sha256,as_of=today.isoformat(),abstain=decision,
              retrieval_decision=decision,missing_citations=[],textbook_hits=[],statutory_hits=hits,
              verified_parts=dict(source_ids=ids,textbook_ids=[],symbolic_calculation="none"),
              answer_source="evidence_rule" if doc else "retrieval_abstain",
              claim_links=backend.claim_links(heading,guard["citations"],[doc]) if doc else [],
              warnings=[],extraction_missing_fields=[],
              retrieval_telemetry=dict(strategy="exact_civil_excerpt" if doc else "reference_check",
                                       final_count=len(ids),reference_status=ref.reason,
                                       checked_clause=ref.clause,checked_point=ref.point,
                                       requested_date=ref.day))
    return answer,prov,guard,result
