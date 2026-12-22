"""Bind each numbered proposition to its own checked source before composing one V2 turn."""
import asyncio
from dataclasses import dataclass
from functools import wraps
import hashlib
import re
import time
import unicodedata
import uuid

from . import distinctions, gazette, course_holidays, holiday_source
from .course_claims import fold, strip_prompt, HEADER
from .citation_lookup import inspect_reference, single, source_index

MARK = re.compile(
    r"(?:^[ \t]*|(?<=[.?!;:])[ \t]+)"
    r"(?:(?:câu|cau)\s+(\d{1,2})[.):]|(\d{1,2})[.)]|\((\d{1,2})\)|([a-t])\)|([-•])(?=\s))"
    r"(?!\d)[ \t]*", re.I | re.M)
GAP = "CHƯA ĐỦ CĂN CỨ."
LIMIT = 20


def sheet_header(label):
    return HEADER.fullmatch(label) or re.fullmatch(
        r"(?:hay )?(?:kiem tra|giai|cham) (?:ho|giup) (?:em|minh|toi)(?: cac nhan dinh sau)?",label)


class SheetError(ValueError):
    pass


def sheet_text(query):
    text = unicodedata.normalize("NFC", query.strip()).replace("\r\n", "\n").replace("\r","\n")
    # An introductory instruction and item 1 can share a line.
    prefix=re.match(r"^([^\n\d]{1,130}?)\s+(?=(?:1[.)]|\(1\)|a\))\s*[^\d])", text, re.I)
    if prefix and sheet_header(" ".join(re.findall(r"[a-z0-9]+",fold(prefix[1])))):
        return prefix[1]+"\n"+text[prefix.end():]
    return text


def split_statements(query):
    """Refuse bad numbering rather than reassign the student's question numbers."""
    text = sheet_text(query)
    marks = list(MARK.finditer(text))
    if len(marks) < 2:
        return None
    header = text[:marks[0].start()].strip()
    label = " ".join(re.findall(r"[a-z0-9]+", fold(header)))
    if header and not sheet_header(label):
        return None
    if len(marks) > LIMIT or len(text) > 20000:
        raise SheetError("Hãy chia đề thành các nhóm tối đa 20 nhận định, mỗi nhóm tối đa 20.000 ký tự.")
    result, kinds = [], set()
    for i,m in enumerate(marks, 1):
        number, plain, paren, letter, bullet = m.groups()
        kinds.add("bullet" if bullet else "letter" if letter else "number")
        ordinal = i if bullet else ord(letter.lower())-96 if letter else int(number or plain or paren)
        end = marks[i].start() if i < len(marks) else len(text)
        body = text[m.end():end].strip()
        if not body or ordinal != i or len(kinds) != 1:
            raise SheetError("Hãy đánh số liên tiếp từ 1 và ghi một nhận định sau mỗi số.")
        result.append(body)
    return tuple(result)


@dataclass(frozen=True)
class Item:
    label: str
    answer: str
    doc: object = None
    additional: tuple = ()
    publication: gazette.Record | None = None
    holiday: course_holidays.Reading | None = None

    @classmethod
    def unknown(cls, message):
        return cls(GAP, message)


def distinction_item(proof, text, store, backend, index):
    if proof.refs:
        docs=[store.get_doc_by_id(f"BLDS2015_D{n}","article") for n,_ in proof.refs]
    else:
        docs=[store.get_doc_by_id(proof.textbook_id,"textbook")]
    result=distinctions.render(proof,docs,index)
    if not result:
        return Item.unknown("Nguồn đối chiếu bị thiếu hoặc đã thay đổi. Hãy kiểm tra lại bản gốc.")
    label,body=result
    ids={d.doc_id for d in docs if d.doc_type=="article"}
    mode=backend.ArchetypeMode.TRUE_FALSE if label else backend.ArchetypeMode.GENERAL_THEORY
    guard=backend.audit_citations_against_corpus(
        (label+"\n\n"+body).strip(),store,allowed_doc_ids=ids,query=text,mode=mode)["guardrail"]
    cited={c["article_id"] for c in guard["citations"] if c.get("verified")}
    if (cited!=ids or guard["unverified_citations"] or guard.get("grounding_issue")
            or guard.get("claim_entailment")=="CONTRADICTED"):
        return Item.unknown("Chưa kiểm chứng được kết luận và căn cứ của câu này.")
    return Item(label,body,docs[0],tuple(docs[1:]))


def publication_item(response):
    if response.record is None:
        return Item.unknown(response.text)
    return Item(response.verdict,response.text,publication=response.record)


def original_snapshot(proof):
    from . import labor_history, labor_reading
    if proof.result and (labor_reading.parse(proof.raw)==proof or "111.2" in proof.units):
        return labor_history
    return holiday_source


def holiday_item(proof, home, *, standalone=False):
    if not home or not original_snapshot(proof).verified(home):
        return Item.unknown("Chưa đối chiếu được bản gốc. Hãy kiểm tra văn bản tại cơ sở dữ liệu quốc gia.")
    if not course_holidays.valid(proof):
        return Item.unknown(proof.body if proof.result==0 else "Không kiểm tra được toàn bộ nhận định.")
    if not standalone and not proof.label:
        return Item.unknown("Hãy gửi riêng câu hỏi tra cứu hoặc viết thành một nhận định.")
    return Item(proof.label,proof.body,holiday=proof)


def resolve(text, store, backend, index=None, *, definitions=False, record=None, home=None):
    from .course_inheritance import recognize, checked
    from .course_chat import course_proposition, civil_form
    if len(text) <= 2500 and (question := clarification(text)):
        return Item.unknown(question)
    if proof:=course_holidays.parse(text):
        return holiday_item(proof,home)
    if response:=gazette.answer(text,record):
        return publication_item(response)
    if len(text) <= 2500 and (ref := inspect_reference(text)):
        if ref.reason=="LOOKUP":
            return Item.unknown("Hãy gửi riêng yêu cầu tra văn bản hoặc ghi một nhận định để đánh giá.")
        return Item.unknown(ref.message())
    if proof:=distinctions.interpret(text):
        return distinction_item(proof,text,store,backend,index or {})
    inheritance = recognize(text)
    if len(text) > 2500 or not (inheritance or strip_prompt(text)):
        return Item.unknown("Hãy viết lại thành một nhận định rõ nghĩa, giữ nguyên từ phủ định.")
    rule = None if inheritance else course_proposition(text)
    legal = inheritance or (None if rule else civil_form(text))
    if not (rule or legal) and (hint:=distinctions.clarify(text)):
        return Item.unknown(hint)
    scope = backend.classify_strict_scope(text).kind
    if scope in backend.STRICT_SCOPE_KINDS and not (
            scope == "off_topic" and (rule or legal) or scope=="inheritance_delta" and legal):
        return Item.unknown("Hãy kiểm tra lại phạm vi môn học của câu này.")
    mode = backend.ArchetypeMode.TRUE_FALSE
    if rule:
        code, kind, verdict = rule.doc_id, "textbook", rule.verdict
    else:
        if not legal or (legal.verdict is None and not definitions):
            return Item.unknown("Chưa có quy tắc đối chiếu trọn câu này. Hãy tách câu hoặc nêu thêm căn cứ.")
        code, kind, verdict = legal.references[0], "article", legal.verdict
        rule = legal
    doc = store.get_doc_by_id(code, kind)
    if inheritance and not checked(inheritance,doc,index or {}):
        return Item.unknown("Chưa đối chiếu được bản gốc và vị trí quy định thừa kế.")
    if not doc or not (body := rule.render([doc])):
        return Item.unknown("Nguồn đối chiếu bị thiếu hoặc đã thay đổi. Cần kiểm tra lại bản gốc.")
    if verdict is None:
        mode = backend.ArchetypeMode.GENERAL_THEORY
    label = {True:"ĐÚNG.",False:"SAI.",None:""}[verdict]
    ids = {code} if kind == "article" else set()
    check = backend.audit_citations_against_corpus(
        body, store, allowed_doc_ids=ids, query=text, mode=mode)["guardrail"]
    cited = {c["article_id"] for c in check["citations"] if c.get("verified")}
    if ((label and not body.startswith(label+"\n")) or cited != ids or check["unverified_citations"]
            or check.get("grounding_issue") or check.get("claim_entailment") == "CONTRADICTED"):
        return Item.unknown("Chưa kiểm chứng được kết luận và căn cứ của câu này.")
    return Item(label, body[len(label):].strip(), doc)


def explanation(query):
    """Map a single theory question to a checked course section and proof."""
    from .course_claims import Claim, NATURE, FUNCTIONS
    from .course_catalog import CATALOG, Finding
    from .course_doctrine import Proof
    from .course_relations import compare
    from .course_chat import course_proposition

    raw = fold(query).strip().rstrip("?! .")
    if not raw or len(raw)>2500 or re.search(r"[^a-z0-9,\s]", raw):
        return None
    text = " ".join(raw.replace(",", " ").split())
    if comparison := compare(text):
        return comparison
    if re.fullmatch(r"(?:ban chat (?:cua )?nha nuoc la gi|(?:trinh bay|neu|phan tich) "
                    r"ban chat (?:cua )?nha nuoc|nha nuoc (?:mang|co) ban chat gi)", text):
        return Claim(NATURE,True,"giai cap",
                     "Quyền lực của Nhà nước gắn với lợi ích giai cấp, đồng thời được dùng để giải quyết "
                     "công việc chung. Hai mặt này không loại trừ nhau.")
    if re.fullmatch(r"(?:nha nuoc (?:co|thuc hien) (?:(?:may|bao nhieu) chuc nang|nhung chuc nang nao)"
                    r"|(?:cac )?chuc nang (?:cua )?nha nuoc la gi)",text):
        return Claim(FUNCTIONS,True,"doi noi",
                     "Có hai nhóm khi phân chia theo phạm vi hoạt động. Một vấn đề có thể cần cả hai nhóm.")
    m=re.fullmatch(r"(?:hay )?(?:giai thich (?:ngan gon )?)?(?:vi sao|tai sao) (?:noi (?:rang )?)?(.+)",text)
    if m:
        result=course_proposition(m[1])
        return result if isinstance(result,(Claim,Finding,Proof)) else None
    for concept in CATALOG:
        name,unit=fold(concept.name),fold(concept.unit)
        if re.fullmatch(rf"(?:{name} (?:co|gom|bao gom) (?:(?:may|bao nhieu) {unit}|nhung {unit} nao)"
                        rf"|co (?:may|bao nhieu) {unit} (?:cua )?{name})",text):
            return Finding(concept,True,"")
    return None


def explain_item(proof, store):
    doc=store.get_doc_by_id(proof.doc_id,"textbook")
    answer=proof.render([doc]) if doc else None
    if not answer or not answer.startswith(("ĐÚNG.\n\n","SAI.\n\n")):
        return Item.unknown("Chưa đối chiếu được mục học liệu này. Hãy kiểm tra bản gốc.")
    lead = "" if proof.verdict else "**Tiền đề của câu hỏi chưa đúng.**\n\n"
    return Item("", lead+answer.split("\n\n",1)[1].replace("**Giải thích.**  ","**Giải thích.** "), doc)


def compose(items, store, backend, make_hit, *, theory=False, standalone=False, distinction=False):
    docs, rows, sections, skipped = {}, [], [], []
    originals = []
    mode = backend.ArchetypeMode.GENERAL_THEORY if theory else backend.ArchetypeMode.TRUE_FALSE
    today = backend.vietnam_today()
    for i, item in enumerate(items, 1):
        if item.doc is not None:
            for doc in (item.doc,*item.additional):
                docs.setdefault(doc.doc_id,doc)
        elif not (item.publication or item.holiday):
            skipped.append(i)
        answer = item.answer if theory else f"### Câu {i} — {item.label}\n\n{item.answer}"
        if standalone:
            answer = (item.label+"\n\n"+item.answer).strip()
        sections.append(answer)
        rows.append(dict(number=i, verdict=item.label, source_id=item.doc.doc_id if item.doc else None,
                         source_type=item.doc.doc_type if item.doc else None,
                         answer_sha256=hashlib.sha256(answer.encode()).hexdigest()))
        if item.holiday:
            proof=item.holiday
            if (not course_holidays.valid(proof) or (item.label,item.answer)!=(proof.label,proof.body)
                    or item.doc or item.additional or item.publication):
                raise ValueError("original edition proof changed")
            rows[-1]["original_units"]=list(proof.units)
            originals.append(dict(statement=i, edition=holiday_source.DOCUMENT.number,
                                  url=holiday_source.DOCUMENT.url, units=list(proof.units),
                                  sha256=original_snapshot(proof).SNAPSHOT_SHA256, current_law=False,
                                  human_verified=False, answer_sha256=rows[-1]["answer_sha256"]))
        if item.publication:
            rows[-1]["metadata_id"]="30/2024/L-CTN"
        if item.additional:
            rows[-1]["source_ids"]=[d.doc_id for d in (item.doc,*item.additional)]
    answer = "\n\n".join(sections)
    statutes = [d for d in docs.values() if d.doc_type == "article"]
    books = [d for d in docs.values() if d.doc_type == "textbook"]
    law_ids = {d.doc_id for d in statutes}
    # Keep offsets stable for claim_links. Original-edition sections have their own
    # full-input proof above and must never resolve to the quarantined SQLite article.
    corpus_view = "\n\n".join(re.sub(r"[^\n]", " ", section) if item.holiday else section
                              for section,item in zip(sections,items)) if originals else answer
    guard = backend.audit_citations_against_corpus(
        corpus_view, store, allowed_doc_ids=law_ids, mode=mode)["guardrail"]
    verified = {c["article_id"] for c in guard["citations"] if c.get("verified")}
    if (guard.get("grounding_issue") or guard["unverified_citations"] or verified != law_ids
            or guard.get("claim_entailment") == "CONTRADICTED"):
        if docs:
            return compose([Item.unknown("Chưa đối chiếu được toàn bộ trích dẫn.") for _ in items],
                           store, backend, make_hit, theory=theory, standalone=standalone, distinction=distinction)
        raise ValueError("unverified reference in abstention")
    guard["audit_target"] = "final_answer"
    publication = next((item.publication for item in items if item.publication), None)
    if originals:
        guard.update(audit_target="corpus_and_original_sections", original_sources=originals)
    supported = bool(docs or publication or originals)
    outcome = "answer" if supported else "abstain"
    source = "evidence_rule" if supported else "retrieval_abstain"
    warnings = backend.review_warnings(
        outcome=outcome, source=source, source_ids=sorted(law_ids), docs=list(docs.values()), as_of=today,
        scope="default", guardrail=guard, missing_fields=[], calculation="none", verified_textbook=bool(books))
    if (publication or originals) and not docs:
        # Keep warnings unrelated to source availability.
        warnings = [w for w in warnings if not w.endswith(
            ". Chưa xác nhận được nguồn trực tiếp cho kết luận.")]
    if originals:
        warnings=["Lao động theo bản gốc năm 2019. Chưa kiểm tra hiệu lực hiện hành hoặc lịch từng năm.",
                  *warnings]
    if skipped and not (theory or standalone):
        warnings = ["Chưa đủ căn cứ cho câu " + ", ".join(map(str,skipped)) + "."] + list(warnings)
    decision = backend.AbstainDecision(
        should_abstain=not supported,
        reason=backend.AbstainReason.PASS_EVIDENCE if supported else backend.AbstainReason.ABSTAIN_LOW_CONFIDENCE,
        message_vi=(("Đã đối chiếu mục học liệu." if docs else "Chưa đối chiếu được học liệu.") if theory
                    else f"Đã đối chiếu {len(rows)-len(skipped)}/{len(rows)} nhận định.")
    ).model_dump(mode="json")
    temperature = backend.resolve_temperature(mode)
    prov = dict(mode=mode.value, temperature=temperature, corpus_sha256=store.corpus_sha256, as_of=today.isoformat(),
                abstain=decision, retrieval_decision=decision, missing_citations=[], answer_source=source,
                statutory_hits=[make_hit(d,i,today) for i,d in enumerate(statutes,1)],
                textbook_hits=[make_hit(d,i) for i,d in enumerate(books,len(statutes)+1)],
                verified_parts=dict(source_ids=sorted(law_ids), textbook_ids=[d.doc_id for d in books],
                                    symbolic_calculation="none"),
                claim_links=backend.claim_links(corpus_view, guard["citations"], statutes), warnings=warnings,
                statement_results=rows, extraction_missing_fields=[],
                retrieval_telemetry=dict(strategy="per_statement", final_count=len(docs),
                                         unanswered_numbers=skipped, statement_count=len(rows)))
    if theory:
        prov.pop("statement_results")
        prov["retrieval_telemetry"] = dict(strategy="course_explanation", final_count=len(docs))
    if standalone:
        prov.pop("statement_results",None)
        prov["retrieval_telemetry"] = dict(strategy=("distinction" if distinction else "inheritance_proof")
                                           if docs else "no_verified_match",
                                           final_count=len(docs))
        message = "Đã đối chiếu các dấu hiệu và căn cứ." if distinction else "Đã đối chiếu căn cứ thừa kế."
        decision["message_vi"] = message if docs else items[0].answer
    if publication:
        prov["publication_record"]=dict(metadata_id="30/2024/L-CTN",sha256=publication.digest,
                                          order=gazette.publication.ORDER_PAGE,index=gazette.publication.INDEX,
                                          legal_conclusion=False,
                                          statement_numbers=[i for i,v in enumerate(items,1) if v.publication],
                                          statement_bodies=[sections[i] for i,v in enumerate(items) if v.publication])
        if standalone:
            prov["retrieval_telemetry"]=dict(strategy="gazette_metadata", final_count=1)
            decision["message_vi"]="Đã đối chiếu ngày tháng trên lệnh công bố và mục lục Công báo."
    if originals:
        prov["original_sources"]=originals
        prov["retrieval_telemetry"]["final_count"]=len(docs)+1+int(bool(publication))
        if standalone:
            prov["retrieval_telemetry"]["strategy"]="original_edition"
            decision["message_vi"]="Đã đối chiếu bản gốc Bộ luật Lao động năm 2019."
    return answer, prov, guard, outcome


def clarification(query):
    """Ask only for the distinction that controls these incomplete claims."""
    text = strip_prompt(query)
    if re.fullmatch(r"ban chat (?:cua )?nha nuoc la tinh (?:giai cap|xa hoi)", text):
        return ("Bạn đang nêu một mặt hay muốn nói đó là toàn bộ bản chất của Nhà nước? "
                "Dùng “có” nếu nêu một mặt, “chỉ có” nếu loại trừ mặt còn lại.")
    if re.fullmatch(r"chuc nang (?:cua )?nha nuoc la chuc nang doi (?:noi|ngoai)", text):
        return "Bạn muốn nêu một chức năng hay khẳng định Nhà nước chỉ có chức năng này?"
    if re.fullmatch(r"(?:neu |khi )?con(?: cua nguoi de lai di san)? chet (?:truoc|cung thoi diem voi) "
                    r"nguoi de lai di san (?:thi )?chau du dieu kien (?:duoc |huong |duoc huong )?"
                    r"(?:thua ke )?the vi", text):
        return ("“Đủ điều kiện” là giả thiết của đề hay kết luận chỉ từ thứ tự qua đời? "
                "Hãy cho biết phần cha hoặc mẹ của cháu sẽ được hưởng nếu còn sống.")
    return None


def auto_sheet(query):
    """Do not reinterpret a numbered essay as a test just because it mentions law."""
    from .course_chat import course_proposition, civil_form
    text = sheet_text(query)
    marks = list(MARK.finditer(text))
    if len(marks) < 2:
        return False
    header = " ".join(re.findall(r"[a-z0-9]+", fold(text[:marks[0].start()])))
    if header:
        return bool(sheet_header(header))
    from .course_relations import in_scope_unresolved
    for i, marker in enumerate(marks[:LIMIT]):
        body = text[marker.end():marks[i+1].start() if i+1 < len(marks) else None].strip()
        quantified = re.match(r"^(?:khong phai )?(?:moi|tat ca|khong co|mot so|co nhung)\s",fold(body))
        if len(body) <= 2500 and (course_proposition(body) or gazette.applies(body) or course_holidays.parse(body)
                or inspect_reference(body)
                or distinctions.interpret(body) or distinctions.clarify(body)
                or (quantified and in_scope_unresolved(body)) or (
                (legal := civil_form(body)) and legal.verdict is not None)):
            return True
    return False


def attach(app, backend, make_hit, home):
    """Only the isolated app's chat endpoint is extended, preserving its middleware and request schema."""
    route, = [r for r in app.routes if r.path == "/api/v1/chat" and "POST" in r.methods]
    active, = [m.kwargs["active"] for m in app.user_middleware if m.cls is backend._TrackChat]
    original = route.dependant.call
    index = source_index(home)
    publication = gazette.card(home)

    @wraps(original)
    async def chat(req, response, request):
        selected = (req.archetype_mode or "AUTO").strip().upper()
        if req.inheritance_case_action != "auto":
            return await original(req, response, request)
        parts = None
        if selected == "TRUE_FALSE" or selected == "AUTO" and auto_sheet(req.query):
            try:
                parts = split_statements(req.query)
            except SheetError as exc:
                raise backend.HTTPException(422, str(exc)) from exc
        holiday = (course_holidays.parse(req.query) if not parts and selected in
                   ("AUTO","TRUE_FALSE","GENERAL_THEORY","FREE_CHAT") else None)
        query_record = None if parts or holiday else gazette.answer(req.query,publication)
        ref = None if parts or query_record or holiday else inspect_reference(req.query)
        if ref and ref.reason=="UNSUPPORTED" and selected not in (
                "TRUE_FALSE","FREE_CHAT","GENERAL_THEORY","AUTO"):
            ref = None
        eligible = not (ref or parts or query_record or holiday) and selected in ("AUTO","TRUE_FALSE","GENERAL_THEORY","FREE_CHAT")
        distinction = distinctions.interpret(req.query) if eligible else None
        hint = None
        theory = explanation(req.query) if not (ref or parts or distinction or holiday) and selected in (
            "AUTO","GENERAL_THEORY","FREE_CHAT") else None
        from .course_inheritance import recognize, unresolved
        inheritance = None
        unclear = False
        if not (parts or ref or theory or distinction or query_record or holiday):
            from .course_relations import in_scope_unresolved
            from .course_chat import course_proposition
            if selected in ("AUTO","TRUE_FALSE","GENERAL_THEORY","FREE_CHAT"):
                inheritance = recognize(req.query)
                if not inheritance and unresolved(req.query,selected):
                    inheritance = "unknown"
            unclear = (selected in ("AUTO","TRUE_FALSE","GENERAL_THEORY","FREE_CHAT")
                       and in_scope_unresolved(req.query) and not course_proposition(req.query))
            if eligible and not inheritance and distinctions.clarify(req.query):
                from .course_chat import civil_form
                if not (course_proposition(req.query) or civil_form(req.query)):
                    hint = distinctions.clarify(req.query)
            if not (unclear or inheritance or hint):
                return await original(req, response, request)

        started = time.perf_counter()
        session = (req.session_id or "").strip() or f"sess_{uuid.uuid4().hex[:12]}"
        request.scope["vietlaw.chat_session"] = session
        active[session] += 1
        store, history = app.state.corpus_store, app.state.session_store

        def solve():
            if not parts and (unclear or inheritance == "unknown") and (question := clarification(req.query)):
                return compose([Item.unknown(question)],store,backend,make_hit,standalone=True)
            if holiday:
                item=holiday_item(holiday,home,standalone=True)
                return compose([item],store,backend,make_hit,standalone=True,
                               theory=bool(item.holiday and not item.label))
            if query_record:
                return compose([publication_item(query_record)], store, backend, make_hit, standalone=True,
                               theory=bool(query_record.record and not query_record.verdict))
            if distinction or hint:
                item = (distinction_item(distinction,req.query,store,backend,index)
                        if distinction else Item.unknown(hint))
                return compose([item],store,backend,make_hit,
                               theory=bool(distinction and distinction.verdict is None),
                               standalone=True,distinction=True)
            if inheritance:
                if inheritance=="unknown":
                    item=Item.unknown("Chưa xác định được quy định phù hợp với toàn bộ nhận định thừa kế. "
                                      "Hãy tách từng ý, giữ nguyên điều kiện và tỷ lệ. "
                                      "Nếu cần tính phần của từng người, hãy chọn dạng Chia thừa kế.")
                    definition=False
                else:
                    item=resolve(req.query,store,backend,index,definitions=True)
                    definition=inheritance.verdict is None
                return compose([item],store,backend,make_hit,theory=definition,standalone=True)
            if unclear:
                missing = Item.unknown(GAP+"\n\nHãy gửi một nhận định trọn nghĩa. Giữ các từ như “mọi”, "
                    "“chỉ”, “không phải” và nêu riêng điều kiện cần phân tích. Chưa có căn cứ để kết luận cả câu.")
                return compose([missing],store,backend,make_hit,theory=True)
            if theory:
                return compose([explain_item(theory,store)], store, backend, make_hit, theory=True)
            if ref is not None:
                return single(ref,store,backend,make_hit,index,selected)
            return compose([resolve(text, store, backend, index,record=publication,home=home) for text in parts], store, backend, make_hit)

        answer, prov, guard, outcome = await asyncio.get_running_loop().run_in_executor(app.state.executor, solve)
        mode = prov["mode"]
        prov.update(session_id=session, preprocessing=backend.preprocess_query_report(req.query))
        elapsed = round((time.perf_counter()-started)*1000,2)
        tele = dict(mode=mode, answer_source=prov["answer_source"], outcome=outcome, total_ms=elapsed,
                    raw_llm_used=False, ttft_ms=None, first_answer_ms=elapsed, prompt_tokens=0,
                    completion_tokens=0, self_repair_attempted=False, self_repair_succeeded=False,
                    temperature=prov["temperature"], warnings=prov["warnings"], guardrail=guard,
                    as_of=prov["as_of"], abstain_short_circuited=outcome=="abstain",
                    expanded_citations_count=0, extraction_missing_fields=[], finish_reason=None)
        try:
            uid = history.append_turn(session, "user", req.query, mode=mode)
            prov["user_turn_id"] = uid
            aid = history.append_turn(session, "assistant", answer, mode=mode, provenance=prov,
                                      telemetry=tele, expected_tail_id=uid)
        except backend.SessionTurnConflict as exc:
            raise backend.HTTPException(409, "Phiên đã có lượt khác. Vui lòng gửi lại đề.") from exc
        prov["assistant_turn_id"] = aid
        tele.update(turn_id=aid, final_provenance=prov)
        app.state.metrics.record_chat(raw_llm_used=False, ttft_ms=None, abstained=outcome=="abstain")
        if not req.stream:
            return dict(mode=mode, session_id=session, turn_id=aid, provenance=prov, answer=answer,
                        symbolic_anchor=None, think="", telemetry=tele)

        async def frames():
            yield backend._sse_line(dict(type="provenance", data=prov))
            yield backend._sse_line(dict(type="answer", content=answer))
            yield backend._sse_line(dict(type="telemetry", data=tele))
            yield "data: [DONE]\n\n"

        return backend.StreamingResponse(frames(),media_type="text/event-stream",
                                         headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})

    route.dependant.call = chat
