"""Bind each numbered proposition to its own checked source before composing one V2 turn."""
import asyncio
from dataclasses import dataclass
from functools import wraps
import hashlib
import re
import time
import unicodedata
import uuid

from .course_claims import fold, strip_prompt, HEADER

MARK = re.compile(
    r"(?:^[ \t]*|(?<=[.?!;:])[ \t]+)"
    r"(?:(?:câu|cau)\s+(\d{1,2})[.):]|(\d{1,2})[.)]|\((\d{1,2})\)|([a-t])\)|([-•])(?=\s))"
    r"(?!\d)[ \t]*", re.I | re.M)
GAP = "CHƯA ĐỦ CĂN CỨ."
LIMIT = 20


class SheetError(ValueError):
    pass


def split_statements(query):
    """Refuse bad numbering rather than reassign the student's question numbers."""
    text = unicodedata.normalize("NFC", query.strip()).replace("\r\n", "\n").replace("\r","\n")
    marks = list(MARK.finditer(text))
    if len(marks) < 2:
        return None
    header = text[:marks[0].start()].strip()
    label = " ".join(re.findall(r"[a-z0-9]+", fold(header)))
    if header and not HEADER.fullmatch(label):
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

    @classmethod
    def unknown(cls, message):
        return cls(GAP, message)


def resolve(text, store, backend):
    from .course_chat import course_proposition, civil_form
    if len(text) > 2500 or not strip_prompt(text):
        return Item.unknown("Hãy viết lại thành một nhận định rõ nghĩa, giữ nguyên từ phủ định.")
    rule = course_proposition(text)
    legal = None if rule else civil_form(text)
    scope = backend.classify_strict_scope(text).kind
    if scope in backend.STRICT_SCOPE_KINDS and not (scope == "off_topic" and (rule or legal)):
        return Item.unknown("Hãy kiểm tra lại phạm vi môn học của câu này.")
    mode = backend.ArchetypeMode.TRUE_FALSE
    if rule:
        code, kind, verdict = rule.doc_id, "textbook", rule.verdict
    else:
        if not legal or legal.verdict is None:
            return Item.unknown("Chưa có quy tắc đối chiếu trọn câu này. Hãy tách câu hoặc nêu thêm căn cứ.")
        code, kind, verdict = legal.references[0], "article", legal.verdict
        rule = legal
    doc = store.get_doc_by_id(code, kind)
    if not doc or not (body := rule.render([doc])):
        return Item.unknown("Nguồn đối chiếu bị thiếu hoặc đã thay đổi. Cần kiểm tra lại bản gốc.")
    label = "ĐÚNG." if verdict else "SAI."
    ids = {code} if kind == "article" else set()
    check = backend.audit_citations_against_corpus(
        body, store, allowed_doc_ids=ids, query=text, mode=mode)["guardrail"]
    cited = {c["article_id"] for c in check["citations"] if c.get("verified")}
    if (not body.startswith(label+"\n") or cited != ids or check["unverified_citations"]
            or check.get("grounding_issue") or check.get("claim_entailment") == "CONTRADICTED"):
        return Item.unknown("Chưa kiểm chứng được kết luận và căn cứ của câu này.")
    return Item(label, body[len(label):].strip(), doc)


def compose(items, store, backend, make_hit):
    docs, rows, sections, skipped = {}, [], [], []
    mode = backend.ArchetypeMode.TRUE_FALSE
    today = backend.vietnam_today()
    for i, item in enumerate(items, 1):
        if item.doc is not None:
            docs.setdefault(item.doc.doc_id, item.doc)
        else:
            skipped.append(i)
        answer = f"### Câu {i} — {item.label}\n\n{item.answer}"
        sections.append(answer)
        rows.append(dict(number=i, verdict=item.label, source_id=item.doc.doc_id if item.doc else None,
                         source_type=item.doc.doc_type if item.doc else None,
                         answer_sha256=hashlib.sha256(answer.encode()).hexdigest()))
    answer = "\n\n".join(sections)
    statutes = [d for d in docs.values() if d.doc_type == "article"]
    books = [d for d in docs.values() if d.doc_type == "textbook"]
    law_ids = {d.doc_id for d in statutes}
    guard = backend.audit_citations_against_corpus(
        answer, store, allowed_doc_ids=law_ids, mode=mode)["guardrail"]
    verified = {c["article_id"] for c in guard["citations"] if c.get("verified")}
    if (guard.get("grounding_issue") or guard["unverified_citations"] or verified != law_ids
            or guard.get("claim_entailment") == "CONTRADICTED"):
        if docs:
            return compose([Item.unknown("Chưa đối chiếu được toàn bộ trích dẫn.") for _ in items],
                           store, backend, make_hit)
        raise ValueError("unverified reference in abstention")
    guard["audit_target"] = "final_answer"
    outcome = "answer" if docs else "abstain"
    source = "evidence_rule" if docs else "retrieval_abstain"
    warnings = backend.review_warnings(
        outcome=outcome, source=source, source_ids=sorted(law_ids), docs=list(docs.values()), as_of=today,
        scope="default", guardrail=guard, missing_fields=[], calculation="none", verified_textbook=bool(books))
    if skipped:
        warnings = ["Chưa đủ căn cứ cho câu " + ", ".join(map(str,skipped)) + "."] + list(warnings)
    decision = backend.AbstainDecision(
        should_abstain=not docs,
        reason=backend.AbstainReason.PASS_EVIDENCE if docs else backend.AbstainReason.ABSTAIN_LOW_CONFIDENCE,
        message_vi=f"Đã đối chiếu {len(rows)-len(skipped)}/{len(rows)} nhận định."
    ).model_dump(mode="json")
    temperature = backend.resolve_temperature(mode)
    prov = dict(mode=mode.value, temperature=temperature, corpus_sha256=store.corpus_sha256, as_of=today.isoformat(),
                abstain=decision, retrieval_decision=decision, missing_citations=[], answer_source=source,
                statutory_hits=[make_hit(d,i,today) for i,d in enumerate(statutes,1)],
                textbook_hits=[make_hit(d,i) for i,d in enumerate(books,len(statutes)+1)],
                verified_parts=dict(source_ids=sorted(law_ids), textbook_ids=[d.doc_id for d in books],
                                    symbolic_calculation="none"),
                claim_links=backend.claim_links(answer, guard["citations"], statutes), warnings=warnings,
                statement_results=rows, extraction_missing_fields=[],
                retrieval_telemetry=dict(strategy="per_statement", final_count=len(docs),
                                         unanswered_numbers=skipped, statement_count=len(rows)))
    return answer, prov, guard, outcome


def auto_sheet(query):
    """Do not reinterpret a numbered essay as a test just because it mentions law."""
    from .course_chat import course_proposition, civil_form
    text = unicodedata.normalize("NFC", query.strip()).replace("\r", "\n")
    marks = list(MARK.finditer(text))
    if len(marks) < 2:
        return False
    header = " ".join(re.findall(r"[a-z0-9]+", fold(text[:marks[0].start()])))
    if header:
        return bool(HEADER.fullmatch(header))
    for i, marker in enumerate(marks[:LIMIT]):
        body = text[marker.end():marks[i+1].start() if i+1 < len(marks) else None].strip()
        if len(body) <= 2500 and (course_proposition(body) or (
                (legal := civil_form(body)) and legal.verdict is not None)):
            return True
    return False


def attach(app, backend, make_hit):
    """Only the isolated app's chat endpoint is extended, preserving its middleware and request schema."""
    route, = [r for r in app.routes if r.path == "/api/v1/chat" and "POST" in r.methods]
    active, = [m.kwargs["active"] for m in app.user_middleware if m.cls is backend._TrackChat]
    original = route.dependant.call

    @wraps(original)
    async def chat(req, response, request):
        selected = (req.archetype_mode or "AUTO").strip().upper()
        if selected not in ("AUTO", "TRUE_FALSE") or req.inheritance_case_action != "auto":
            return await original(req, response, request)
        if selected == "AUTO" and not auto_sheet(req.query):
            return await original(req, response, request)
        try:
            parts = split_statements(req.query)
        except SheetError as exc:
            raise backend.HTTPException(422, str(exc)) from exc
        if not parts:
            return await original(req, response, request)

        started = time.perf_counter()
        session = (req.session_id or "").strip() or f"sess_{uuid.uuid4().hex[:12]}"
        request.scope["vietlaw.chat_session"] = session
        active[session] += 1
        store, history = app.state.corpus_store, app.state.session_store

        def solve():
            return compose([resolve(text, store, backend) for text in parts], store, backend, make_hit)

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
