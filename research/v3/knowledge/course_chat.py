"""Run the real V2 chat service in a local, CPU-only knowledge workspace."""
import hashlib
import os
from pathlib import Path
import re
import sqlite3
from types import FunctionType

from .course_claims import strip_prompt, fold, parse_state
from .course_catalog import classify_structure
from .course_doctrine import doctrine
from .course_relations import assess
from .course_civil import civil_form, split_reference

DB_PIN = "601566a5d5e8fc59de02698ba79a405f86fcad2264e0d59423ffb64735ed151a"
HOST, PORT = "127.0.0.1", 18083


class LocalOnly:
    """No transport, no inference, no automatic wake."""
    calls = 0

    async def check_ready(self):
        return {"ready": False, "detail": "LLM tắt. Đang dùng học liệu và quy tắc cục bộ trên CPU."}

    async def stream_chat(self, **kwargs):
        self.calls += 1
        raise ConnectionError("No local model configured")
        yield  # async iterator expected by the V2 API


def course_proposition(query):
    from VietLawAssist_Cloud_V2.backend.tf_doctrine import course_proposition as original
    clean = strip_prompt(query)
    if not clean:
        return None
    return parse_state(query) or classify_structure(query) or doctrine(query) or assess(query) or original(clean)


def reference_conflict(query):
    """A named article need not support a proposition, even when the article exists."""
    body, ref = split_reference(query)
    return bool(ref and not civil_form(query) and (course_proposition(body) or civil_form(body)))


def configure_local():
    os.environ.update(CUDA_VISIBLE_DEVICES="-1", VIETLAW_AUTO_SPAWN_DAEMON="0",
                      HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      VIETLAW_LOAD_NEURAL_MODELS="0", VLLM_API_KEY="",
                      VLLM_BASE_URL="http://127.0.0.1:1/v1")


def create_local_app(home, sessions=None):
    configure_local()
    from VietLawAssist_Cloud_V2.backend import app as v2
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    from .recovery import no_links

    db = home / "evidence/P0.3/default-2-temp/v2_runtime_data0/vietlaw_v2.db"
    runtime = home / "runtime-007"
    from . import scope_web
    dist = scope_web.runtime(home)
    sessions = sessions or runtime / "chat/local.db"
    for p in (db, sessions, dist / "index.html"):
        no_links(p)
    if hashlib.sha256(db.read_bytes()).hexdigest() != DB_PIN:
        raise ValueError("Unexpected corpus revision")
    sessions.parent.mkdir(parents=True, exist_ok=True)

    from .academic_trace import cards, identify
    registry = cards(home)

    class FrozenStore(v2.CorpusStore):
        def __init__(self, db_path):
            self.db_path = db_path
            self._conn = sqlite3.connect(db_path.as_uri() + "?mode=ro&immutable=1",
                                         uri=True, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row

    mode_type = v2.ArchetypeMode

    def detect(query, requested_mode="AUTO"):
        if (requested_mode or "AUTO").strip().upper() == "AUTO" and (
                course_proposition(query) or reference_conflict(query)):
            return mode_type.TRUE_FALSE
        if (requested_mode or "AUTO").strip().upper() == "AUTO" and (law := civil_form(query)) and law.verdict is not None:
            return mode_type.TRUE_FALSE
        return v2.detect_archetype_mode(query, requested_mode)

    def study_scope(query):
        scope = v2.classify_strict_scope(query)
        if ((scope.kind == "off_topic" and course_proposition(query))
                or (scope.kind in ("off_topic", "inheritance_delta") and civil_form(query))):
            return v2.StudyScope("default")
        return scope

    def symbolic(mode, query, *, db_path=None, evidence=(), as_of=None):
        # Submit these statements to the same pinned public rule and citation audit
        # as the numbered route. The generic fallback can otherwise decide first.
        if mode == mode_type.TRUE_FALSE and (civil_form(query) or reference_conflict(query)):
            return None
        return v2.resolve_symbolic_reply(mode, query, db_path=db_path, evidence=evidence, as_of=as_of)

    class CourseRAG(v2.RAGPipelineV2):
        def retrieve(self, query, *, mode=mode_type.AUTO, top_k=None):
            if mode in (mode_type.AUTO, mode_type.TRUE_FALSE) and reference_conflict(query):
                return self.course_bundle(query, None).model_copy(update={
                    "abstain": v2.AbstainDecision(
                        should_abstain=True, reason=v2.AbstainReason.ABSTAIN_LOW_CONFIDENCE,
                        message_vi="Căn cứ bạn nêu không khớp với nhận định. "
                                   "Hãy kiểm tra lại văn bản, số điều và khoản hoặc gửi riêng nhận định.")})
            if mode == mode_type.AUTO:
                mode = detect(query)
            if mode in (mode_type.TRUE_FALSE, mode_type.FREE_CHAT, mode_type.GENERAL_THEORY) and (rule := civil_form(query)):
                doc = self.store.get_doc_by_id(rule.references[0], "article")
                if doc and rule.render([doc]):
                    return v2.EvidenceBundle(
                        query=query, mode=mode, corpus_sha256=self.store.corpus_sha256, evidence=[doc],
                        abstain=v2.AbstainDecision(should_abstain=False, reason=v2.AbstainReason.PASS_EVIDENCE,
                                                  message_vi="Đã đối chiếu quy định dân sự tương ứng."),
                        telemetry={"final_count": 1, "rubric_context_ids": [doc.doc_id]})
                return self.course_bundle(query, None).model_copy(update={"mode": mode})
            if mode == mode_type.TRUE_FALSE:
                claim = course_proposition(query)
                if claim:
                    doc = self.store.get_doc_by_id(claim.doc_id, "textbook")
                    if doc and claim.render([doc]):
                        return self.course_bundle(query, doc)
                    return self.course_bundle(query, None)
                # A lexical hit alone cannot validate a verdict. Keep genuine
                # legal queries on their native path and preserve missing citations.
                if re.search(r"\b(?:tinh (?:giai cap|xa hoi)|ban chat (?:cua )?nha nuoc|"
                             r"chuc nang (?:doi noi|doi ngoai))\b", fold(query)):
                    return self.course_bundle(query, None)
            bundle = super().retrieve(query, mode=mode, top_k=top_k)
            if mode == mode_type.TRUE_FALSE and not bundle.missing_citations:
                supports = set(bundle.telemetry.get("rubric_context_ids", []))
                docs = [d for d in bundle.evidence if d.doc_id in supports or d.exact_match]
                if not docs:
                    return self.course_bundle(query, None)
                return bundle.model_copy(update={
                    "evidence": docs, "formatted_context": self._format_context(docs),
                    "telemetry": {**bundle.telemetry, "final_count": len(docs)},
                })
            return bundle

        def course_bundle(self, query, doc):
            docs = [doc] if doc else []
            return v2.EvidenceBundle(
                query=query, mode=mode_type.TRUE_FALSE, corpus_sha256=self.store.corpus_sha256,
                evidence=docs, formatted_context="",
                abstain=v2.AbstainDecision(
                    should_abstain=not docs,
                    reason=(v2.AbstainReason.PASS_EVIDENCE if doc
                            else v2.AbstainReason.ABSTAIN_LOW_CONFIDENCE),
                    message_vi=("Đã đối chiếu mục học liệu phù hợp." if doc else
                                "Chưa đối chiếu được trọn nhận định với nguồn phù hợp. "
                                "Hãy giữ nguyên từ phủ định và đánh số riêng nếu có nhiều nhận định."),
                ),
                telemetry={"final_count": len(docs), "rubric_context_ids": [d.doc_id for d in docs],
                           "strategy": "local_course_rule" if docs else "no_verified_match"},
            )

    def visible_hit(doc, rank, as_of=None):
        hit = v2._doc_to_provenance_hit(doc, rank, as_of)
        if doc.doc_type == "textbook":
            loc = identify(doc, registry)
            hit["study_locator"] = loc
            hit["title"] = f"Học liệu V2 · Chương {loc['chapter']} · {doc.title}"
            hit["content"] = ("Học liệu đối chiếu cục bộ. Xem phần giải thích trong câu trả lời. "
                              "Chưa xác nhận trang sách hoặc phê duyệt chuyên môn.")
        return hit

    # V2 captures these dependencies as module globals, not factory parameters.
    # Give just this app its own bindings. Never patch a shared import or running service.
    base = v2.create_app
    bindings = dict(base.__globals__, CorpusStore=FrozenStore, course_proposition=course_proposition,
                    detect_archetype_mode=detect, classify_strict_scope=study_scope,
                    _doc_to_provenance_hit=visible_hit, resolve_symbolic_reply=symbolic,
                    public_proposition=lambda q: civil_form(q) or v2.public_proposition(q),
                    public_explanation=lambda q: civil_form(q) or v2.public_explanation(q),
                    _build_default_rag=lambda cfg, store: CourseRAG(store))
    factory = FunctionType(base.__code__, bindings, base.__name__, base.__defaults__, base.__closure__)
    factory.__kwdefaults__ = base.__kwdefaults__
    cfg = v2.CloudV2Settings(
        corpus_db_path=db, sessions_db_path=sessions, frontend_dist_dir=dist,
        strict_study_scope=True, load_neural_models=False, model_first=False,
        vllm_model="LLM tắt · CPU", allowed_origins=[f"http://{HOST}:{PORT}"],
    )
    app = factory(settings=cfg, llm_client=LocalOnly())
    from .course_sheet import attach
    attach(app, v2, visible_hit, home)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost", "testserver"])
    return app


if __name__ == "__main__":
    configure_local()
    import uvicorn
    home = Path.home()/".codex/vietlaw-v3/03-knowledge"
    if not (home/"runtime-030/dist/index.html").is_file():
        raise FileNotFoundError("Local React build is missing")
    uvicorn.run(create_local_app(home), host=HOST, port=PORT, access_log=False)
