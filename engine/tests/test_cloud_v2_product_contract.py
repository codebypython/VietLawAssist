"""Product-facing contract tests without model, cloud, or shared databases."""
import ast
import importlib.util
import json
import re
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest


CLOUD = Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2"
MOCK = CLOUD / "frontend" / "tests" / "mock_api.py"


@pytest.fixture(scope="module")
def api():
    spec = importlib.util.spec_from_file_location("vietlaw_product_mock_api", MOCK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with module.create_server(port=0) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join(timeout=2)


def fetch(api, path, body=None, method=None):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    request = Request(api + path, data=data, headers={"Content-Type": "application/json"}, method=method)
    try:
        response = urlopen(request, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        assert response.headers["X-VietLaw-Mock"] == "1"
        return response.status, response.headers, response.read()


def json_body(api, path, body=None, method=None, status=200):
    code, headers, data = fetch(api, path, body, method)
    assert code == status
    assert headers["Content-Type"].startswith("application/json")
    return json.loads(data)


def parse_sse(raw):
    return [
        json.loads(line) if line != "[DONE]" else line
        for line in re.findall(r"^data: ([^\r\n]+)", raw.decode(), re.M)
    ]


def test_actual_backend_route_and_request_shape_remain_product_compatible():
    tree = ast.parse((CLOUD / "backend" / "app.py").read_text(encoding="utf-8"))
    routes = {
        (dec.func.attr, dec.args[0].value)
        for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        for dec in node.decorator_list if isinstance(dec, ast.Call)
        and isinstance(dec.func, ast.Attribute) and dec.args and isinstance(dec.args[0], ast.Constant)
    }
    routes_required = {
        ("get", "/health"), ("get", "/health/live"), ("get", "/health/ready"),
        ("post", "/api/v1/chat"), ("delete", "/api/v1/chat/session/{session_id}"),
        ("post", "/api/v1/feedback"), ("get", "/api/v1/model/status"), ("get", "/api/v1/telemetry"),
        ("get", "/api/v1/corpus/codes"), ("get", "/api/v1/corpus/articles"),
        ("get", "/api/v1/corpus/lookup"), ("get", "/api/v1/corpus/articles/{article_id}"),
        ("get", "/api/v1/curriculum/chapters"), ("get", "/api/v1/curriculum/search"),
        ("get", "/api/v1/search"), ("post", "/api/v1/search"),
        ("post", "/api/v1/verify/preprocess"), ("post", "/api/v1/verify/guardrail"),
        ("post", "/api/v1/verify/inheritance"), ("post", "/api/v1/verify/criminal-age"),
    }
    assert routes_required <= routes
    schema = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ChatRequest")
    fields = {node.target.id: node.value for node in schema.body if isinstance(node, ast.AnnAssign)}
    assert fields["query"] is None
    assert "messages" in fields
    defaults = {
        "stream": True, "archetype_mode": "AUTO", "model_type": "cloud-v2",
        "inheritance_case_action": "auto", "session_id": None,
    }
    assert {name: ast.literal_eval(fields[name]) for name in defaults} == defaults


@pytest.mark.parametrize(
    ("mode", "query", "heading", "resolved_mode"),
    [
        ("TRUE_FALSE", "Nhận định đúng hay sai?", "Kết luận", "TRUE_FALSE"),
        ("AUTO", "So sánh quy phạm và quan hệ pháp luật", "Bảng so sánh", "GENERAL_THEORY"),
        ("GENERAL_THEORY", "Giải thích pháp luật", "Khái niệm", "GENERAL_THEORY"),
        ("QHPL_STRUCTURE", "Phân tích quan hệ pháp luật", "Chủ thể", "QHPL_STRUCTURE"),
        ("VPPL_ELEMENTS", "Phân tích vi phạm pháp luật", "Cấu thành", "VPPL_ELEMENTS"),
        ("QPPL_STRUCTURE", "Phân tích cấu trúc điều luật", "Giả định", "QPPL_STRUCTURE"),
        ("CIVIL_INHERIT", "Chia di sản", "Di sản ròng", "CIVIL_INHERIT"),
        ("CRIMINAL_AGE", "Xác định tuổi chịu trách nhiệm hình sự", "Xác định tuổi", "CRIMINAL_AGE"),
    ],
)
def test_mock_sends_final_full_answer_and_provenance(api, mode, query, heading, resolved_mode):
    status, headers, data = fetch(api, "/api/v1/chat", {"query": query, "archetype_mode": mode})
    assert status == 200
    assert headers["Content-Type"].startswith("text/event-stream")
    assert headers["X-Accel-Buffering"] == "no"
    events = parse_sse(data)
    assert events[-1] == "[DONE]" and events.count("[DONE]") == 1
    assert [event["type"] for event in events[-3:-1]] == ["answer", "telemetry"]
    answer, telemetry = events[-3]["content"], events[-2]["data"]
    assert heading in answer and "minh họa" in answer
    assert telemetry["mode"] == resolved_mode
    assert telemetry["final_provenance"]["assistant_turn_id"] == telemetry["turn_id"]
    initial = next(event["data"] for event in events[:-1] if event["type"] == "provenance")
    assert initial["session_id"] == telemetry["final_provenance"]["session_id"]
    assert re.fullmatch(r"sess_[0-9a-f]{12}", initial["session_id"])
    if mode == "QPPL_STRUCTURE":
        assert events[0]["type"] == "symbolic_anchor"
    if mode == "CIVIL_INHERIT":
        assert "| Người hưởng |" in answer
        assert telemetry["final_provenance"]["verified_parts"]["symbolic_calculation"] == "complete"


def test_sessions_feedback_and_missing_data(api):
    base = {"query": "[missing] Chia di sản", "archetype_mode": "CIVIL_INHERIT", "stream": False}
    turn = json_body(api, "/api/v1/chat", base)
    sid = turn["session_id"]
    assert turn["telemetry"]["outcome"] == "clarification"
    assert turn["provenance"]["extraction_missing_fields"]
    again = json_body(api, "/api/v1/chat", {
        **base, "query": "Bổ sung dữ kiện", "session_id": sid, "inheritance_case_action": "continue",
        "messages": [{"role": "user", "content": base["query"]}],
    })
    assert again["session_id"] == sid and again["turn_id"] != turn["turn_id"]
    vote = {"query": base["query"], "session_id": sid, "turn_id": turn["turn_id"], "rating": 1}
    assert json_body(api, "/api/v1/feedback", vote)["status"] == "recorded"
    json_body(api, "/api/v1/feedback", {**vote, "rating": 0}, status=422)
    path = "/api/v1/chat/session/" + sid
    assert json_body(api, path, method="DELETE") == {"session_id": sid, "deleted": True}
    assert json_body(api, path, method="DELETE") == {"session_id": sid, "deleted": False}


@pytest.mark.parametrize(("prefix", "code"), [("409", 409), ("422", 422), ("429", 429), ("503", 503), ("expired", 410)])
def test_mock_http_failure(api, prefix, code):
    received, headers, _ = fetch(api, "/api/v1/chat", {"query": f"[{prefix}] Ví dụ"})
    assert received == code
    if code == 429:
        assert headers["Retry-After"] == "3"


def test_mock_readiness_corpus_curriculum_and_readonly_model(api):
    assert json_body(api, "/health")["version"] == "2.0.0"
    assert json_body(api, "/health/ready")["ready"] is True
    assert json_body(api, "/health/ready?offline=1", status=503)["ready"] is False
    assert json_body(api, "/api/v1/model/status")["deployment_tier"] == "mock"
    json_body(api, "/api/v1/model/wake", {}, status=404)
    article = json_body(api, "/api/v1/corpus/lookup?law_code=BLDS2015&article_number=651")
    by_id = json_body(api, "/api/v1/corpus/articles/" + article["article_id"])
    assert by_id["content"] == article["content"]
    assert json_body(api, "/api/v1/corpus/articles?law_code=BLDS2015&limit=1")["total"] > 1
    chapters = json_body(api, "/api/v1/curriculum/chapters")["chapters"]
    assert chapters[0]["theory_units"][0]["chunk_id"]
    assert json_body(api, "/api/v1/curriculum/search?q=ph%C3%A1p+lu%E1%BA%ADt")["results"]


def test_mock_verify_surfaces(api):
    path = "/api/v1/verify/"
    report = json_body(api, path + "preprocess", {"query": "Quy phạm pháp luật\nPhân tích hành vi"})
    assert report["sub_questions_count"] == len(report["sub_questions"]) == 2
    assert json_body(api, path + "inheritance", {"query": ""})["v2_result"]["conservation_verified"]
    assert "giả định" in json_body(api, path + "criminal-age", {"query": ""})["age_str"]
    report = json_body(api, path + "guardrail", {"text": "Mẫu"})
    assert [citation["verified"] for citation in report["guardrail"]["citations"]] == [True, False]


def test_mock_stream_failure_fixtures(api):
    chat = "/api/v1/chat"
    broken = parse_sse(fetch(api, chat, {"query": "[broken] Di sản"})[2])
    assert broken[-1]["type"] == "answer"
    assert "[DONE]" not in broken and all(event["type"] != "telemetry" for event in broken)
    invalid = fetch(api, chat, {"query": "[invalid] Di sản"})[2]
    assert b"data: {invalid json" in invalid
    error = parse_sse(fetch(api, chat, {"query": "[error] Di sản"})[2])
    assert [event["type"] for event in error[-4:-1]] == ["error", "answer", "telemetry"]
    assert error[-2]["data"]["outcome"] == "error" and error[-1] == "[DONE]"
    outside = parse_sse(fetch(api, chat, {"query": "[outside] Thời tiết"})[2])
    assert outside[-2]["data"]["final_provenance"]["abstain"]["should_abstain"]


def test_mock_reads_bounded_unknown_post_before_returning_404():
    # Leaving the upload unread can reset the local Windows socket before the
    # client sees the response. Assert ordering independently of TCP timing.
    from io import BytesIO

    spec = importlib.util.spec_from_file_location("product_mock_post", MOCK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for length, consumed in (("2", 2), ("1000001", 0), ("invalid", 0)):
        handler = object.__new__(module.FixtureHandler)
        handler.path = "/api/v1/model/wake"
        handler.headers = {"Content-Length": length}
        handler.rfile = BytesIO(b"{}")
        result = []
        handler.fail = lambda status: result.append((status, handler.rfile.tell()))
        handler.do_POST()
        assert result == [(404, consumed)]
