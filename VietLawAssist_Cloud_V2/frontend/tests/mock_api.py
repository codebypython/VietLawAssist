"""Loopback HTTP fixtures for development and browser acceptance tests.

Run from frontend with py -3.11 tests/mock_api.py. All examples are synthetic
and all session state lives in memory until shutdown.
"""

import argparse
import itertools
import json
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit


CORPUS = "mock-product-fixtures"
API = "/api/v1"
MOCK_NOTE = "\n\n*Dữ liệu minh họa của chế độ mô phỏng.*"
SCENARIO = re.compile(r"^\[([a-z]+|\d{3})\]\s*", re.ASCII)
MODEL = "VietLaw · Mô phỏng"


def statute(code, name, number, title, summary, *, sample_verified=True):
    identifier = f"{code}_{number}"
    return {
        "id": identifier,
        "article_id": identifier,
        "doc_id": identifier,
        "doc_type": "article",
        "law_code": code,
        "law_name": name,
        "article_number": number,
        "title": title,
        "content": f"Tóm tắt minh họa · {summary}",
        "chapter": "",
        "is_active": 1,
        "effective_date": "2017-01-01" if code == "BLDS2015" else "2018-01-01",
        "source_doc": "Trích yếu minh họa",
        "verification_status": "verified_official" if sample_verified else "curated_unverified",
        "verification_source": "Giá trị trạng thái mô phỏng" if sample_verified else None,
    }


CIVIL = "Bộ luật Dân sự 2015"
PENAL = "Bộ luật Hình sự 2015"
ARTICLES = [
    statute("BLDS2015", CIVIL, 117, "Điều kiện có hiệu lực của giao dịch dân sự",
            "Xem xét năng lực chủ thể, sự tự nguyện, mục đích và nội dung của giao dịch."),
    statute("BLDS2015", CIVIL, 644, "Người thừa kế không phụ thuộc vào nội dung di chúc",
            "Những người thuộc diện luật định có thể được hưởng hai phần ba suất theo pháp luật."),
    statute("BLDS2015", CIVIL, 651, "Người thừa kế theo pháp luật",
            "Những người cùng hàng thừa kế được hưởng phần di sản bằng nhau."),
    statute("BLHS2015", PENAL, 9, "Phân loại tội phạm",
            "Xem xét mức cao nhất của khung hình phạt được quy định."),
    statute("BLHS2015", PENAL, 12, "Tuổi chịu trách nhiệm hình sự",
            "Đối chiếu độ tuổi, nhóm tội phạm và điều kiện luật định.",
            sample_verified=False),
]
BY_ID = {row["article_id"]: row for row in ARTICLES}
CHAPTERS = [
    {
        "chapter_number": 1,
        "chapter_title": "Những vấn đề chung về pháp luật",
        "theory_units": [
            {"chunk_id": "mock-theory-1", "section_title": "Quy phạm và quan hệ pháp luật",
             "content": "## Bài học minh họa\n\nQuy phạm pháp luật đặt ra quy tắc xử sự chung. "
                        "Quan hệ pháp luật có các chủ thể cụ thể với quyền và nghĩa vụ pháp lý.\n\n"
                        "- Nhận diện chủ thể\n- Xác định quyền và nghĩa vụ",
             "keywords": "pháp luật, quy phạm, quan hệ"},
        ],
        "barem_sections": [
            {"chunk_id": "mock-barem-1", "section_title": "Dàn ý Đúng/Sai",
             "content": "**Kết luận** → Căn cứ → Giải thích → Ví dụ.", "keywords": "đúng sai, giải thích"},
        ],
    },
    {
        "chapter_number": 2,
        "chapter_title": "Pháp luật dân sự",
        "theory_units": [
            {"chunk_id": "mock-theory-2", "section_title": "Thừa kế theo pháp luật",
             "content": "## Bài học minh họa\n\nXác định di sản và hàng thừa kế trước khi tính suất.",
             "keywords": "di sản, chia thừa kế, pháp luật dân sự"},
        ],
        "barem_sections": [],
    },
]

COMPARISON = """## Bảng so sánh

Cả hai đều thuộc đời sống pháp lý.

| Tiêu chí | Quy phạm pháp luật | Quan hệ pháp luật |
| --- | --- | --- |
| Bản chất | Quy tắc xử sự chung | Quan hệ xã hội được pháp luật điều chỉnh |
| Phạm vi | Nhóm chủ thể, áp dụng nhiều lần | Chủ thể và quyền, nghĩa vụ cụ thể |
| Minh họa | Quy định về hợp đồng | Quyền và nghĩa vụ giữa hai bên thuê nhà |"""

ANSWERS = {
    "TRUE_FALSE": ("""**Kết luận · Sai.**

### Căn cứ lý luận
Quan hệ pháp luật phát sinh trong những điều kiện xác định.

### Giải thích
Quan hệ xã hội có phạm vi rộng. Ví dụ, một nhóm bạn gặp nhau để trò chuyện có quan hệ xã hội.""", []),
    "GENERAL_THEORY": ("""## Khái niệm

Quy phạm pháp luật là quy tắc xử sự chung do Nhà nước ban hành hoặc thừa nhận và bảo đảm thực hiện.

### Ý nghĩa và ví dụ

Quy phạm hướng dẫn hành vi trong những điều kiện xác định. Chẳng hạn, pháp luật đặt điều kiện để giao dịch dân sự có hiệu lực.""", ["BLDS2015_117"]),
    "QHPL_STRUCTURE": ("""## Quan hệ pháp luật

1. **Chủ thể** · Bên thuê và bên cho thuê.
2. **Khách thể** · Lợi ích từ việc sử dụng nhà thuê.
3. **Nội dung** · Quyền sử dụng nhà của bên thuê và nghĩa vụ trả tiền thuê theo thỏa thuận.
4. **Sự kiện pháp lý** · Hai bên xác lập giao dịch trong tình huống minh họa.""", ["BLDS2015_117"]),
    "VPPL_ELEMENTS": ("""## 1. Xác định vi phạm pháp luật

- **Hành vi** · Xem xét việc gây thiệt hại nêu trong đề.
- **Điều kiện trái pháp luật** · Đối chiếu quy tắc áp dụng.
- **Lỗi** · Đánh giá nhận thức và ý chí.
- **Năng lực trách nhiệm pháp lý** · Cần biết thông tin về chủ thể.

## 2. Cấu thành

- **Khách quan** · Hành vi, hậu quả và quan hệ nhân quả.
- **Chủ quan** · **Lý trí** là nhận thức về hành vi, **ý chí** là thái độ đối với hậu quả.
- **Chủ thể** · Người thực hiện hành vi.
- **Khách thể** · Quan hệ xã hội được bảo vệ.

## 3. Loại vi phạm

Cần đủ tình tiết về hành vi và hậu quả để phân loại.""", []),
    "QPPL_STRUCTURE": ("""## Giả định

Chủ thể tham gia giao dịch dân sự.

## Quy định

Đối chiếu các điều kiện có hiệu lực của giao dịch tại Điều 117 Bộ luật Dân sự 2015.

## Chế tài

Điều 117 nêu điều kiện có hiệu lực. Cần xem quy định liên quan để xác định hậu quả pháp lý.""", ["BLDS2015_117"]),
    "CIVIL_INHERIT": ("""## 1. Di sản ròng

Giả thiết di sản riêng là **600.000.000 đồng** và nghĩa vụ tài sản là **60.000.000 đồng**.

> Di sản ròng = 600.000.000 − 60.000.000 = **540.000.000 đồng**.

## 2. Suất theo pháp luật

Hai người cùng hàng sẽ được **270.000.000 đồng** mỗi người theo Điều 651 Bộ luật Dân sự 2015.

## 3. Đối chiếu Điều 644

Tình huống giả định áp dụng thừa kế theo pháp luật.

## 4. Xử lý di chúc

Giả thiết người để lại di sản không lập di chúc.

## 5. Tổng kết

| Người hưởng | Căn cứ | Phần hưởng |
| --- | --- | ---: |
| Người thứ nhất | Cùng hàng | 270.000.000 đồng |
| Người thứ hai | Cùng hàng | 270.000.000 đồng |
| **Tổng** | | **540.000.000 đồng** |""", ["BLDS2015_651", "BLDS2015_644"]),
    "CRIMINAL_AGE": ("""## 1. Xác định tuổi

Đối chiếu ngày sinh và ngày thực hiện hành vi. Tình huống minh họa giả định chủ thể **đủ 16 tuổi**.

## 2. Phân loại tội phạm

Dựa trên mức cao nhất của khung hình phạt tại Điều 9 Bộ luật Hình sự 2015.

## 3. Kết luận về điều kiện tuổi

Đối chiếu Điều 12 Bộ luật Hình sự 2015. Kết luận về độ tuổi tách riêng với việc xác định tội danh.""", ["BLHS2015_9", "BLHS2015_12"]),
    "FREE_CHAT": ("Chọn một dạng bài hoặc bắt đầu từ giáo trình để ôn tập.", []),
}
ANCHORS = {
    "CIVIL_INHERIT": {
        "status": "VERIFIED", "verdict": "Đã đối chiếu số học theo dữ kiện giả định.",
        "citations": ["Điều 644 BLDS 2015", "Điều 651 BLDS 2015"],
        "structured_table": [
            {"Người hưởng": "Người thứ nhất", "Số tiền (đồng)": 270000000},
            {"Người hưởng": "Người thứ hai", "Số tiền (đồng)": 270000000},
        ],
    },
    "CRIMINAL_AGE": {
        "status": "CONDITIONAL", "verdict": "Điều kiện tuổi theo giả thiết.",
        "citations": ["Điều 9 BLHS 2015", "Điều 12 BLHS 2015"], "assumptions": ["Đủ 16 tuổi"],
    },
    "QPPL_STRUCTURE": {"status": "VERIFIED", "verdict": "Đã đối chiếu cấu trúc trong mẫu."},
}


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def get_mode(query, requested):
    if requested in ANSWERS:
        return requested
    summary = query.casefold()
    for term, mode in (
        ("thừa kế", "CIVIL_INHERIT"), ("di sản", "CIVIL_INHERIT"),
        ("đúng hay sai", "TRUE_FALSE"), ("đúng/sai", "TRUE_FALSE"),
        ("vi phạm", "VPPL_ELEMENTS"), ("tuổi", "CRIMINAL_AGE"),
        ("quan hệ pháp luật", "QHPL_STRUCTURE"), ("quy phạm", "QPPL_STRUCTURE"),
    ):
        if term in summary and "so sánh" not in summary:
            return mode
    return "GENERAL_THEORY"


def article_hits(ids):
    return [
        {**BY_ID[identifier], "rank": rank, "exact_match": True}
        for rank, identifier in enumerate(ids, start=1)
    ]


class FixtureServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, model_ready):
        super().__init__(address, FixtureHandler)
        self.model_ready = model_ready
        self.sessions = {}
        self.ids = itertools.count(1)
        self.lock = threading.Lock()

    def next_turns(self, session_id):
        with self.lock:
            user_id, turn_id = next(self.ids), next(self.ids)
            self.sessions.setdefault(session_id, set()).add(turn_id)
            return user_id, turn_id


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        # Queries and fixture data may be entered by users and need no access log.
        pass

    def end_headers(self):
        self.send_header("X-VietLaw-Mock", "1")
        super().end_headers()

    def json_response(self, payload, status=200, headers=None):
        raw = json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(raw)

    def fail(self, status, detail=None, headers=None):
        self.json_response({"detail": detail or "Phản hồi mô phỏng."}, status, headers)

    def read_json(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 1_000_000:
                raise ValueError
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError
        except (ValueError, UnicodeDecodeError):
            self.fail(422, "Cần một object JSON.")
            return None
        return payload

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == API + "/chat":
            if (body := self.read_json()) is not None:
                self.chat(body)
        elif path == API + "/feedback":
            if (body := self.read_json()) is not None:
                if type(body.get("rating")) is not int or body["rating"] not in {-1, 1} or not body.get("query"):
                    self.fail(422, "rating phải là 1 hoặc -1 và query phải có nội dung.")
                else:
                    with self.server.lock:
                        feedback_id = next(self.server.ids)
                    self.json_response({"status": "recorded", "feedback_id": feedback_id})
        elif path == API + "/search":
            if (body := self.read_json()) is not None:
                query, top_k = body.get("query"), body.get("top_k", 5)
                if not isinstance(query, str) or type(top_k) is not int or not 1 <= top_k <= 50:
                    self.fail(422)
                else:
                    self.search(query, top_k)
        elif path.startswith(API + "/verify/"):
            if (body := self.read_json()) is not None:
                self.verify(path.rsplit("/", 1)[-1], body)
        else:
            # Closing a socket with unread data can reset it on Windows before
            # the caller receives the 404. Never consume an unbounded upload.
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                size = 0
            if 0 < size <= 1_000_000:
                self.rfile.read(size)
            self.fail(404)

    def do_DELETE(self):
        prefix = API + "/chat/session/"
        path = urlsplit(self.path).path
        if not path.startswith(prefix) or not path[len(prefix):]:
            self.fail(404)
            return
        identifier = unquote(path[len(prefix):])
        with self.server.lock:
            deleted = self.server.sessions.pop(identifier, None) is not None
        self.json_response({"deleted": deleted, "session_id": identifier})

    def do_GET(self):
        parts = urlsplit(self.path)
        path = parts.path
        query = {k: v[0] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
        health = {"service": "VietLawAssist Cloud V2", "version": "2.0.0"}
        active = self.server.model_ready and query.get("offline") != "1"
        if path == "/health":
            self.json_response({**health, "status": "healthy", "corpus_sha256": CORPUS, "docs": "/docs"})
        elif path == "/health/live":
            self.json_response({**health, "status": "alive"})
        elif path == "/health/ready":
            self.json_response({
                "ready": active,
                "corpus_db": {"ok": True, "mode": "ro", "corpus_sha256": CORPUS},
                "sessions_db": {"ok": True, "journal_mode": "wal"},
                "cloud_llm": {"ready": active, "model": MODEL, "endpoint": "", "detail": "Dữ liệu mô phỏng"},
            }, 200 if active else 503)
        elif path == API + "/model/status":
            self.json_response({
                "active_model": MODEL, "is_server_online": active, "served_models": [MODEL] if active else [],
                "endpoint": "", "deployment_tier": "mock", "corpus_sha256": CORPUS, "detail": "Dữ liệu mô phỏng",
            })
        elif path == API + "/telemetry":
            with self.server.lock:
                turns = sum(map(len, self.server.sessions.values()))
            self.json_response({
                "version": "2.0.0", "vllm_ready": active, "vllm_model": MODEL,
                "corpus_sha256": CORPUS, "corpus_metadata": {},
                "total_chat_requests": turns, "total_search_requests": 0,
                "raw_llm_rate": 0, "ttft_p50_ms": 0, "abstain_rate": 0,
                "database": {"corpus_mode": "ro", "article_count": len(ARTICLES)},
            })
        elif path.startswith(API + "/corpus/"):
            self.corpus(path[len(API + "/corpus/"):], query)
        elif path.startswith(API + "/curriculum/"):
            self.curriculum(path.rsplit("/", 1)[-1], query)
        elif path == API + "/search":
            try:
                top_k = int(query.get("top_k", "5"))
                if not 1 <= top_k <= 50 or not query.get("q"):
                    raise ValueError
            except ValueError:
                self.fail(422)
            else:
                self.search(query["q"], top_k)
        else:
            self.fail(404)

    def chat(self, body):
        raw = body.get("query")
        sid = body.get("session_id")
        requested_mode = body.get("archetype_mode")
        action = body.get("inheritance_case_action", "auto")
        messages = body.get("messages", [])
        if (not isinstance(raw, str) or (sid is not None and not isinstance(sid, str))
                or (requested_mode is not None and not isinstance(requested_mode, str))
                or action not in ("auto", "continue", "new") or not isinstance(messages, list)
                or not all(isinstance(m, dict) and isinstance(m.get("role"), str)
                           and isinstance(m.get("content"), str) for m in messages)
                or type(body.get("stream", True)) is not bool):
            self.fail(422)
            return

        scenario_match = SCENARIO.match(raw)
        scenario = scenario_match.group(1) if scenario_match else ""
        query = raw[scenario_match.end():] if scenario_match else raw
        http_failures = {
            "409": (409, "Phiên đã có lượt mới."),
            "422": (422, [{"loc": ["body", "query"], "msg": "Lỗi kiểm thử", "type": "value_error"}]),
            "429": (429, "Quá nhiều yêu cầu."),
            "500": (500, "Lỗi hệ thống mô phỏng."),
            "503": (503, "Dịch vụ chưa sẵn sàng."),
            "expired": (410, "Phiên mô phỏng đã hết hạn."),
        }
        if scenario in http_failures:
            status, detail = http_failures[scenario]
            self.fail(status, detail, {"Retry-After": "3"} if status == 429 else None)
            return

        session_id = (sid or "").strip() or "sess_" + uuid.uuid4().hex[:12]
        mode = get_mode(query, requested_mode)
        answer, evidence = ANSWERS[mode]
        if "so sánh" in query.casefold() and requested_mode in {"AUTO", None}:
            answer, evidence = COMPARISON, []
        if scenario == "xss":
            # Synthetic content used solely to assert that the Markdown view skips raw HTML.
            answer += "\n\n<div id=\"mock-html-marker\">HTML mô phỏng</div>\n\n[Rời trang](javascript:void(0))"
        user_id, turn_id = self.server.next_turns(session_id)
        outcome, missing, error = "answer", [], None
        if scenario == "missing":
            outcome = "clarification"
            missing = ["Danh sách người thuộc hàng thừa kế thứ nhất"]
            answer = "Vui lòng bổ sung danh sách người thuộc hàng thừa kế thứ nhất và tuổi của từng người."
        elif scenario == "outside":
            outcome = "abstain"
            answer = "Câu hỏi này nằm ngoài phạm vi môn Pháp luật đại cương."
        elif scenario == "error":
            outcome = "error"
            answer = "Dịch vụ mô phỏng gián đoạn. Hãy kiểm tra kết nối trước khi thử lại."
            error = {"type": "error", "code": "LLM_INCOMPLETE_STREAM", "retryable": True,
                     "message": "Mô phỏng lỗi xử lý."}
        if outcome != "answer":
            evidence = []

        answer += MOCK_NOTE
        anchor = None
        if mode in ANCHORS and outcome == "answer":
            anchor = {"mode": mode, **ANCHORS[mode]}
        elif mode == "CIVIL_INHERIT" and missing:
            anchor = {"mode": mode, "status": "PARTIAL_EXTRACTION", "verdict": "Cần bổ sung dữ kiện"}
        source = {
            "answer": "symbolic" if anchor else "evidence_rule",
            "clarification": "clarification", "abstain": "retrieval_abstain", "error": "unavailable",
        }[outcome]
        provenance = {
            "session_id": session_id, "mode": mode, "corpus_sha256": CORPUS, "temperature": 0.05,
            "abstain": {"should_abstain": outcome == "abstain"}, "retrieval_decision": "mock",
            "missing_citations": [], "statutory_hits": article_hits(evidence),
            "textbook_hits": [{
                "rank": 1, "doc_id": "mock-theory-1", "doc_type": "textbook", "chapter_number": 1,
                "title": "Quy phạm và quan hệ pháp luật", "content": "Tóm tắt giáo trình minh họa.",
            }] if outcome == "answer" and not evidence else [],
            "extraction_missing_fields": missing, "answer_source": source,
        }
        final_provenance = {
            **provenance, "user_turn_id": user_id, "assistant_turn_id": turn_id,
            "verified_parts": {
                "source_ids": [i for i in evidence if BY_ID[i]["verification_status"] == "verified_official"],
                "symbolic_calculation": (
                    "complete" if anchor and mode == "CIVIL_INHERIT" and outcome == "answer"
                    else "partial" if anchor and mode == "CRIMINAL_AGE" else "none"
                ),
            },
        }
        telemetry = {
            "turn_id": turn_id, "mode": mode, "outcome": outcome, "answer_source": source,
            "raw_llm_used": False, "total_ms": 76, "finish_reason": "stop",
            "extraction_missing_fields": missing, "final_provenance": final_provenance,
        }
        if not body.get("stream", True):
            payload = {
                "session_id": session_id, "turn_id": turn_id, "mode": mode,
                "provenance": final_provenance, "symbolic_anchor": anchor,
                "think": "", "answer": answer, "telemetry": telemetry,
            }
            if error:
                payload.update(error=error, detail=error["message"])
            self.json_response(payload, 503 if error else 200)
            return

        events = [{"type": "provenance", "data": provenance}]
        if anchor:
            anchor_event = {"type": "symbolic_anchor", **anchor}
            if mode == "QPPL_STRUCTURE":
                events = [anchor_event, {"type": "provenance", "data": final_provenance}]
            else:
                events.append(anchor_event)
        self.stream(events, answer, telemetry, error, scenario)

    def stream(self, events, answer, telemetry, error, scenario):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        def write(data):
            self.wfile.write(data)
            self.wfile.flush()

        def emit(value):
            newline = b"\r\n\r\n" if scenario == "crlf" else b"\n\n"
            write(b"data: " + json_bytes(value) + newline)

        try:
            for event in events:
                emit(event)
            if scenario == "slow":
                time.sleep(2.0)
            if scenario == "timeout":
                time.sleep(30.0)
            if scenario == "invalid":
                write(b"data: {invalid json\n\n")
                return
            if error:
                emit(error)
            frame = {"type": "answer", "content": answer}
            if scenario == "split":
                encoded = b"data: " + json_bytes(frame) + b"\n\n"
                split = next((i + 1 for i, b in enumerate(encoded) if 0xC2 <= b <= 0xF4), len(encoded)//2)
                write(encoded[:split])
                time.sleep(0.05)
                write(encoded[split:])
            else:
                emit(frame)
            if scenario == "broken":
                return
            emit({"type": "telemetry", "data": telemetry})
            write(b"data: [DONE]\r\n\r\n" if scenario == "crlf" else b"data: [DONE]\n\n")
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # A browser may disconnect after the first event or while awaiting a reply.
            return

    def corpus(self, resource, query):
        if resource == "codes":
            codes = []
            for code in sorted({row["law_code"] for row in ARTICLES}):
                batch = [row for row in ARTICLES if row["law_code"] == code]
                numbers = [row["article_number"] for row in batch]
                codes.append({"law_code": code, "law_name": batch[0]["law_name"], "article_count": len(batch),
                              "min_article": min(numbers), "max_article": max(numbers)})
            self.json_response({"total_codes": len(codes), "total_articles": len(ARTICLES),
                                "corpus_sha256": CORPUS, "codes": codes})
            return
        if resource.startswith("articles/"):
            item = BY_ID.get(unquote(resource[len("articles/"):]))
            if item:
                self.json_response(item)
            else:
                self.fail(404)
            return
        code = query.get("law_code", "").strip().upper()
        matching = [item for item in ARTICLES if not code or code == item["law_code"]]
        try:
            if resource == "articles":
                limit, offset = int(query.get("limit", "40")), int(query.get("offset", "0"))
                if not 1 <= limit <= 250 or offset < 0:
                    raise ValueError
                q = query.get("q", "").strip().casefold()
                matching = [item for item in matching if q in " ".join(map(str, item.values())).casefold()]
                self.json_response({"total": len(matching), "limit": limit, "offset": offset,
                                    "items": matching[offset:offset+limit]})
                return
            if resource == "lookup":
                number = int(query.get("article_number", "0"))
                clause_number = int(query.get("clause_number", "1"))
                if not 1 <= number <= 2500 or clause_number < 1:
                    raise ValueError
                matching = [item for item in matching if item["article_number"] == number]
                if len(matching) > 1:
                    self.json_response({"article": None, "alternatives": matching})
                elif matching:
                    self.json_response(matching[0])
                else:
                    self.fail(404)
                return
        except ValueError:
            self.fail(422)
            return
        self.fail(404)

    def curriculum(self, resource, query):
        if resource == "chapters":
            self.json_response({
                "total_chapters": len(CHAPTERS), "chapters": CHAPTERS,
                "total_barem_sections": sum(len(ch["barem_sections"]) for ch in CHAPTERS),
            })
        elif resource == "search":
            try:
                limit, q = int(query.get("top_k", "5")), query.get("q", "").strip()
                if not 1 <= limit <= 30 or not q:
                    raise ValueError
            except ValueError:
                self.fail(422)
                return
            rows = [
                {**unit, "chapter_number": chapter["chapter_number"],
                 "chapter_title": chapter["chapter_title"], "fts_score": 1.0}
                for chapter in CHAPTERS
                for unit in chapter["theory_units"] + chapter["barem_sections"]
                if q.casefold() in " ".join((*unit.values(), chapter["chapter_title"])).casefold()
            ][:limit]
            self.json_response({"query": q, "total": len(rows), "results": rows})
        else:
            self.fail(404)

    def search(self, query, top_k):
        keywords = re.findall(r"\w+", query.casefold())
        matches = [
            article["article_id"] for article in ARTICLES
            if any(word in " ".join(map(str, article.values())).casefold() for word in keywords)
        ][:top_k]
        self.json_response({
            "query": query, "mode": "AUTO", "corpus_sha256": CORPUS,
            "results": article_hits(matches), "abstain": {"should_abstain": not matches},
            "missing_citations": [], "latency_ms": 0, "sparse_engine": "mock", "dense_engine": "off",
        })

    def verify(self, resource, body):
        query = body.get("query", "")
        if not isinstance(query, str):
            self.fail(422)
            return
        if resource == "preprocess":
            normalized = " ".join(query.split())
            questions = [
                {"index": index, "question": line.strip(), "archetype": get_mode(line, "AUTO")}
                for index, line in enumerate((line for line in query.splitlines() if line.strip()), 1)
            ]
            self.json_response({
                "raw_query": query, "normalized_query": normalized, "was_modified": normalized != query,
                "detected_archetype": get_mode(query, "AUTO"), "expanded_abbreviations": [],
                "quantifier_polarity_flags": {}, "sub_questions": questions,
                "sub_questions_count": len(questions),
            })
        elif resource == "inheritance":
            self.json_response({
                "solution_text": ANSWERS["CIVIL_INHERIT"][0] + MOCK_NOTE,
                "ast_latency_ms": 0,
                "computed_vars": {"di_san": 540000000, "suat_luat": 270000000},
                "estate_conservation": {"is_conserved": True},
                "v2_result": {
                    "net_estate_vnd": 540000000, "conservation_verified": True,
                    "art_644_applied": False, "intestate_order_used": 1,
                    "allocations": [{"heir_name": f"Người thứ {position}", "amount_vnd": 270000000,
                                     "exact_fraction": "1/2", "relation": "CHILD"}
                                    for position in ("nhất", "hai")],
                },
            })
        elif resource == "criminal-age":
            self.json_response({
                "citation": "Điều 9 và 12 BLHS 2015", "age_str": "16 tuổi (giả định)",
                "conclusion": "Kết quả minh họa theo dữ kiện mẫu.",
                "solution_text": ANSWERS["CRIMINAL_AGE"][0] + MOCK_NOTE,
            })
        elif resource == "guardrail":
            if not isinstance(body.get("text"), str):
                self.fail(422)
                return
            self.json_response({
                "audited_text": "Đã hiển thị kết quả mẫu dưới đây." + MOCK_NOTE,
                "guardrail": {
                    "status": "Dữ liệu mô phỏng", "verified_count": 1, "total_citations": 2, "precision": 0.5,
                    "citations": [
                        {"raw": "Điều 651 BLDS 2015", "verified": True, "article_id": "BLDS2015_651"},
                        {"raw": "Điều 999 BLDS 2015", "verified": False, "article_id": None},
                    ],
                },
            })
        else:
            self.fail(404)


def create_server(port=18012, *, model_ready=True):
    return FixtureServer(("127.0.0.1", port), model_ready)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18012)
    parser.add_argument("--backend-unready", action="store_true", help="Return 503 from /health/ready.")
    args = parser.parse_args()
    with create_server(args.port, model_ready=not args.backend_unready) as server:
        print(f"VietLaw mock HTTP · http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
