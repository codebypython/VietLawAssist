"""Run the built client against the checked-out FastAPI app without model access."""
import json
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

import uvicorn
from browser_support import launch
from playwright.sync_api import sync_playwright, expect

HERE = Path(__file__).resolve().parent
CLOUD = HERE.parents[1]
sys.path.insert(0, str(CLOUD.parent))
from VietLawAssist_Cloud_V2.backend.app import create_app
from VietLawAssist_Cloud_V2.backend.config import CloudV2Settings


class FixtureUpstream:
    async def check_ready(self):
        return {"ready": True, "model": "fixture", "detail": "Test only"}

    async def stream_chat(self, **kwargs):
        yield {"type": "delta", "content": "Xin chào! Đây là phản hồi thử nghiệm."}
        yield {"type": "finish", "done": True, "finish_reason": "stop"}


def make_app(folder):
    db = folder / "fixture.db"
    with closing(sqlite3.connect(db)) as con:
        con.executescript((CLOUD / "contracts/corpus_schema.sql").read_text(encoding="utf-8"))
        con.execute("INSERT INTO corpus_metadata VALUES ('corpus_sha256', ?)", ("0"*64,))
        con.execute("""INSERT INTO articles
            (id, law_code, law_name, article_number, title, content, content_norm)
            VALUES ('FIX_1', 'FIX', 'Văn bản mô phỏng', 1, 'Điều minh họa', 'Dữ liệu thử nghiệm', 'du lieu')""")
        con.execute("""INSERT INTO textbook_chunks
            (chunk_id,chapter_number,chapter_title,section_title,content,content_norm)
            VALUES ('unit_1', 1, 'Mở đầu', 'Khái niệm', 'Đoạn giáo trình minh họa', 'giao trinh')""")
        con.commit()
    cfg = CloudV2Settings(corpus_db_path=db, sessions_db_path=folder / "sessions.db",
                          frontend_dist_dir=HERE.parent / "dist", load_neural_models=False,
                          vllm_api_key="", vllm_base_url="http://127.0.0.1:1/v1", vllm_model="fixture")
    return create_app(settings=cfg, llm_client=FixtureUpstream())


def browse(origin):
    with sync_playwright() as driver:
        browser = launch(driver)
        page = browser.new_page(viewport={"width":1366,"height":768})
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console",lambda msg:errors.append(msg.text) if msg.type=="error" else None)
        page.on("response", lambda r: errors.append((r.status,r.url)) if r.status>=400 else None)
        page.goto(origin)
        expect(page.locator(".mock")).to_have_count(0)
        expect(page.locator(".health small")).to_have_text("Sẵn sàng")
        page.evaluate("document.fonts.ready")
        timing=page.evaluate("""() => {
          const nav=performance.getEntriesByType("navigation")[0]
          const js=performance.getEntriesByType("resource").filter(r=>r.name.endsWith(".js"))
          return {dom_loaded_ms:Math.round(nav.domContentLoadedEventEnd),initial_js_bytes:js.reduce((s,r)=>s+r.decodedBodySize,0),
                  verifier_loaded:js.some(r=>r.name.includes("SymbolicVerifiersLab"))}
        }""")
        assert not timing["verifier_loaded"]
        print("Local Chromium baseline, cold production page",timing)
        page.locator("textarea").first.fill("Xin chào")
        with page.expect_response("**/api/v1/chat") as req:
            page.get_by_role("button",name="Gửi đề").click()
        assert req.value.ok and req.value.headers["content-type"].startswith("text/event-stream")
        expect(page.locator(".answer-body")).to_be_visible()
        assert not page.locator(".callout").count(), page.locator(".turn").inner_text()
        page.get_by_role("button",name="Hữu ích").click()
        expect(page.locator(".actions")).to_contain_text("Đã phản hồi")
        page.get_by_role("button",name="Tra cứu luật").click()
        page.locator(".source-row").first.click()
        expect(page.get_by_role("dialog")).to_contain_text("Dữ liệu thử nghiệm")
        page.keyboard.press("Escape")
        page.get_by_role("button",name="Giáo trình").click()
        expect(page.locator(".chapters article")).to_contain_text("Đoạn giáo trình minh họa")
        page.get_by_role("button",name="Giải đề",exact=True).click()
        page.reload()
        expect(page.locator(".answer-body")).to_be_visible()
        # Exercise two additional student questions and compare the full published response.
        bodies=[]
        def record(route):
            response=route.fetch()
            bodies.append(response.text())
            route.fulfill(response=response)
        page.route("**/api/v1/chat",record)
        for index,mode in enumerate(["CIVIL_INHERIT","CRIMINAL_AGE"]):
            page.get_by_role("button",name="Bài mới",exact=True).click()
            page.get_by_role("combobox",name="Bộ đề mẫu").select_option("general")
            page.locator(".example").nth(6+index).click()
            with page.expect_response("**/api/v1/chat") as trial:
                page.locator(".send").click()
            expect(page.locator(".answer-body")).to_be_visible()
            assert trial.value.ok
            frames=[json.loads(line[6:]) for line in bodies[-1].splitlines() if line.startswith("data: {")]
            metrics=next(f["data"] for f in frames if f["type"]=="telemetry")
            assert metrics["mode"]==mode
            answer=next(f["content"] for f in frames if f["type"]=="answer")
            published=page.evaluate("JSON.parse(localStorage.vietlaw_cloud_v2_sessions_v3).sessions[0].turns[0]")
            assert published["answer"]==answer and published["sessionId"]==metrics["final_provenance"]["session_id"]
            if metrics["outcome"] in ("clarification","abstain"):
                expect(page.locator(".turn .callout").first).to_be_visible()
            print("Verified FastAPI response",mode,metrics["outcome"],metrics["answer_source"])
            page.locator(".session.active .icon").click()
            page.get_by_role("button",name="Xóa bài",exact=True).click()
            page.get_by_role("button",name="Xác nhận xóa").click()
            expect(page.get_by_role("dialog")).to_have_count(0)
        page.get_by_role("button",name="Kiểm chứng").click()
        for tab,route in [("Thừa kế","inheritance"),("Độ tuổi TNHS","criminal-age"),("Trích dẫn","guardrail"),("Sửa OCR","preprocess")]:
            page.get_by_role("tab",name=tab,exact=True).click()
            with page.expect_response("**/verify/"+route) as api:
                page.locator(".lab form:visible button[type=submit]").first.click()
            assert api.value.ok, (route,api.value.status)
            obj=api.value.json()
            if route=="inheritance":
                expect(page.locator(".lab .legal")).to_be_visible()
                assert obj["solution_text"]
            if route=="criminal-age":
                expect(page.locator(".lab")).to_contain_text(obj["conclusion"][:25])
                assert obj["solution_text"]
            if route=="preprocess":
                expect(page.locator(".lab")).to_contain_text(obj["normalized_query"][:25])
            print("Verified built client",route,api.value.status)
        page.get_by_role("button",name="Về bài đang giải").click()
        page.locator(".session .icon").click()
        page.get_by_role("button",name="Xóa bài").click()
        page.get_by_role("button",name="Xác nhận xóa").click()
        expect(page.locator(".welcome")).to_be_visible()
        assert not errors, errors
        print("PASS production + real FastAPI, fixture corpus/upstream, WAL, SSE, feedback, article, curriculum, reload, DELETE")
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=HERE) as folder, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(make_app(Path(folder)),log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets":[sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            print("Isolated FastAPI port",port)
            browse(f"http://127.0.0.1:{port}")
        finally:
            server.should_exit=True
            thread.join(10)
