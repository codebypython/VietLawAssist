"""Loopback smoke for the demo proxy using a disposable OpenAI-compatible fixture."""

from argparse import ArgumentParser
from base64 import b64encode
from contextlib import contextmanager
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import ssl
from time import perf_counter, sleep
from urllib.parse import urlsplit


MODEL = "vietlaw-ops-fixture"
SESSION = "ops-fixture-session"
QUERY = "Giải thích Điều 644 BLDS 2015 về người thừa kế không phụ thuộc di chúc."
ANSWER = (
    "Theo Điều 644 Bộ luật Dân sự 2015, người thuộc diện thừa kế không phụ thuộc "
    "vào nội dung di chúc được hưởng hai phần ba suất của một người thừa kế theo "
    "pháp luật nếu họ không được cho hưởng hoặc chỉ được cho hưởng ít hơn mức đó."
)
DELAY_SEC = 1.6


class ModelFixture(BaseHTTPRequestHandler):
    def send_body(self, status, media_type, body, delay=0):
        self.send_response(status)
        self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        sleep(delay)
        self.wfile.write(body)

    def authenticated(self):
        if self.headers.get("Authorization") != f"Bearer {self.server.api_key}":
            self.send_body(401, "application/json", b"{}")
            return False
        return True

    def do_GET(self):
        if self.path != "/v1/models":
            self.send_body(404, "application/json", b"{}")
        elif self.authenticated():
            self.send_body(200, "application/json", json.dumps({"data": [{"id": MODEL}]}).encode())

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.send_body(404, "application/json", b"{}")
            return
        if not self.authenticated():
            return
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if request["model"] != MODEL or not request["stream"]:
            self.send_body(400, "application/json", b"{}")
            return
        chunk = {"choices": [{"delta": {"content": ANSWER}, "finish_reason": "stop"}]}
        body = f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode()
        self.send_body(200, "text/event-stream", body, DELAY_SEC)

    def log_message(self, *args):
        pass


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


class DemoClient:
    def __init__(self, url, ca_file, password_file):
        self.origin = url.rstrip("/")
        endpoint = urlsplit(self.origin)
        if endpoint.scheme != "https" or endpoint.hostname != "localhost" or endpoint.path:
            raise ValueError("Use the isolated https://localhost[:port] instance.")
        self.host = endpoint.hostname
        self.port = endpoint.port or 443
        self.context = ssl.create_default_context(cafile=str(ca_file))
        password = password_file.read_text(encoding="utf-8").strip()
        credentials = b64encode(f"ops-demo:{password}".encode()).decode()
        self.authorization = f"Basic {credentials}"

    @contextmanager
    def request(self, method, path, *, data=None, authenticated=True, origin=None):
        headers = {}
        if authenticated:
            headers["Authorization"] = self.authorization
        if origin is not None:
            headers["Origin"] = origin
        body = None
        if data is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(data).encode()
        conn = HTTPSConnection(self.host, self.port, context=self.context, timeout=12)
        try:
            conn.request(method, path, body, headers)
            yield conn.getresponse()
        finally:
            conn.close()

    def expect(self, method, path, status, **kwargs):
        with self.request(method, path, **kwargs) as response:
            body = response.read()
            print(f"{method} {path} HTTP {response.status}", flush=True)
            check(response.status == status, f"{path}: expected HTTP {status}, got {response.status}")
            return body


def probe(client, phase):
    client.expect("GET", "/health/live", 200)
    healthy = phase != "offline"
    ready = json.loads(client.expect("GET", "/health/ready", 200 if healthy else 503))
    check(ready["ready"] == healthy, "Readiness flag disagrees with status")
    check(ready["sessions_db"] == {"ok": True, "journal_mode": "wal"}, "Session WAL is unavailable")
    corpus = ready["corpus_db"]
    check(corpus["ok"] and corpus["mode"] == "ro" and len(corpus["corpus_sha256"]) == 64, "Corpus unavailable")
    model = ready["cloud_llm"]
    check(model["model"] == MODEL and model["ready"] == healthy, "Unexpected upstream readiness")
    print(f"corpus_sha256={corpus['corpus_sha256']} model={model['model']} phase={phase}", flush=True)

    if phase == "online":
        client.expect("GET", "/", 401, authenticated=False)
        html = client.expect("GET", "/", 200).decode()
        asset = re.search(r'src="(/assets/[^"]+\.js)"', html)
        check(asset is not None, "Frontend entry asset missing")
        client.expect("GET", asset.group(1), 200)
        client.expect("GET", "/docs", 404)
        client.expect("GET", "/api/v1/telemetry", 404)
        client.expect("POST", "/api/v1/model/wake", 404, data={}, origin=client.origin)
        client.expect("POST", "/api/v1/model/stop", 404, data={}, origin=client.origin)
        client.expect("POST", "/api/v1/model/switch", 404, data={}, origin=client.origin)
        client.expect("POST", "/api/v1/chat", 403, data={}, origin="https://example.invalid")

    articles = json.loads(client.expect("GET", "/api/v1/corpus/articles?law_code=BLDS2015&q=644", 200))
    check(any(article["article_number"] == 644 for article in articles["items"]), "Article 644 missing")
    request = {"query": QUERY, "session_id": SESSION, "stream": True}
    started = perf_counter()
    with client.request("POST", "/api/v1/chat", data=request, origin=client.origin) as response:
        check(response.status == 200, f"Chat HTTP {response.status}")
        check(response.getheader("Content-Type").startswith("text/event-stream"), "SSE content type missing")
        check(response.getheader("Cache-Control") == "no-store", "SSE cache control missing")
        elapsed = {}
        events = {}
        for line in response:
            if not line.startswith(b"data: "):
                continue
            value = line[6:].strip()
            if value == b"[DONE]":
                elapsed["done"] = perf_counter() - started
                break
            event = json.loads(value)
            kind = event["type"]
            events[kind] = event
            elapsed[kind] = perf_counter() - started

    check("provenance" in events and "done" in elapsed, "SSE did not complete")
    if healthy:
        check("error" not in events and "hai phần ba" in events["answer"]["content"], "Fixture answer missing")
        check(events["telemetry"]["data"]["answer_source"] == "llm", "Unexpected answer source")
        check(elapsed["answer"] - elapsed["provenance"] >= 1.0, "Provenance was buffered with the answer")
    else:
        check(events["error"]["code"] == "LLM_UNREACHABLE", "Expected upstream connection error")
    latency = " ".join(f"{kind}_ms={seconds * 1000:.0f}" for kind, seconds in elapsed.items())
    print(f"POST /api/v1/chat HTTP 200 text/event-stream {latency}", flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    fixture = modes.add_parser("fixture")
    fixture.add_argument("--bind", default="127.0.0.1")
    fixture.add_argument("--key-file", type=Path, required=True)
    client = modes.add_parser("probe")
    client.add_argument("--url", required=True)
    client.add_argument("--ca-file", type=Path, required=True)
    client.add_argument("--password-file", type=Path, required=True)
    client.add_argument("--phase", choices=("online", "offline", "recovered"), required=True)
    args = parser.parse_args()
    if args.mode == "fixture":
        with ThreadingHTTPServer((args.bind, 8000), ModelFixture) as server:
            server.api_key = args.key_file.read_text(encoding="utf-8").strip()
            server.serve_forever()
    else:
        probe(DemoClient(args.url, args.ca_file, args.password_file), args.phase)


if __name__ == "__main__":
    main()
