"""Verify chat delivery and parallel rendering asset loading in a local browser."""

import argparse
import asyncio
import json
import secrets
import sys
import tempfile
from pathlib import Path
from threading import Event
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import StreamingResponse

from portal_e2e import (
    FRONT,
    Backing,
    client,
    expect,
    launch,
    local_server,
    prepare,
    sync_playwright,
)


def exercise(browser, root):
    admin = ("DemoAdmin", secrets.token_urlsafe(20))
    pending = []

    def reply(route):
        sid = route.request.post_data_json["session_id"]
        content = (
            "## Bài kiểm tra hiển thị\n\n"
            + "Nội dung dài. " * 250
            + "\n\n**Kết thúc lượt thử.**"
        )
        frames = [
            {"type": "provenance", "data": {"session_id": sid}},
            {"type": "answer", "content": content},
            {
                "type": "telemetry",
                "data": {"turn_id": 2, "outcome": "answer", "answer_source": "llm"},
            },
        ]
        stream = "".join(
            "data: " + json.dumps(f, ensure_ascii=False) + "\n\n" for f in frames
        )
        route.fulfill(
            content_type="text/event-stream",
            body=(stream + "data: [DONE]\n\n").encode(),
        )

    # Exercise the same compressed asset path as the deployed student site.
    with local_server(
        root, Backing(), admin, student_web=True, loop="asyncio:SelectorEventLoop"
    ) as site:
        p = client(
            browser, site, ("BrowserTest", secrets.token_urlsafe(20)), register=True
        )
        p.route("**/api/v1/chat", lambda route: pending.append(route))
        scripts = []
        sent = []
        p.on(
            "request",
            lambda r: scripts.append(r.url)
            if "/LegalMarkdownBody-" in r.url and r.resource_type == "script"
            else None,
        )
        p.on(
            "request",
            lambda r: sent.append(1)
            if r.method == "POST" and urlsplit(r.url).path == "/api/v1/chat"
            else None,
        )
        expect(p.locator(".overview")).to_be_visible()
        p.get_by_role("button", name="Giải đề mới").click()
        editor = p.locator(".composer textarea")
        editor.fill(
            "Phân tích quan hệ pháp luật giữa bên gửi và bên giữ tài sản trong hợp đồng gửi giữ."
        )
        assert not scripts
        try:
            p.locator(".send").click()
            expect(p.locator(".waiting")).to_be_visible()
            p.wait_for_load_state("domcontentloaded")
            p.wait_for_function(
                "performance.getEntriesByType('resource').some(e=>e.name.includes('LegalMarkdownBody-') && e.name.includes('.js'))",
                timeout=3000,
            )
            assert len(scripts) == 1
            editor.fill("Giữ bản nháp này")
        finally:
            assert len(pending) == 1
            reply(pending[0])
        body = p.locator(".answer-body .legal")
        expect(body).to_contain_text("Kết thúc lượt thử.")
        expect(editor).to_have_value("Giữ bản nháp này")
        assert body.inner_text().count("Nội dung dài.") == 250
        assert len(sent) == 1
        assert len(scripts) == 1
        assert not p.locator("[data-document-pending]").count()
        assert body.inner_text().rstrip().endswith("Kết thúc lượt thử.")
        print(
            "PASS one POST, renderer loaded while waiting, complete 250 segments, next draft intact"
        )
        p.context.close()
        recover_without_terminal(browser, site)


def recover_without_terminal(browser, site):
    """The persisted turn may be complete even when the last frame is lost."""
    from model_measurement import check_saved, check_text, parse_stream

    page = client(
        browser, site, ("MissingEnd", secrets.token_urlsafe(20)), register=True
    )
    page.get_by_role("button", name="Giải đề mới").click()
    pending = []
    page.route("**/api/v1/chat", lambda route: pending.append(route))
    editor = page.locator(".composer textarea")
    editor.fill("VietLaw đang sử dụng mô hình nào?")
    with page.expect_request("**/api/v1/chat"):
        page.locator(".send").click()
    expect(page.locator(".waiting")).to_be_visible()
    editor.fill("Nội dung nháp chưa gửi")
    assert len(pending) == 1
    response = pending[0].fetch()
    assert response.status == 200
    stream = response.text()
    answer, meta = parse_stream(stream)
    assert "Qwen" in answer
    cut = stream.rsplit("data: [DONE]", 1)[0]
    assert "[DONE]" not in cut
    with page.expect_response("**/api/v1/conversations/*", timeout=12000) as detail:
        pending[0].fulfill(content_type="text/event-stream", body=cut.encode())
    assert detail.value.status == 200
    check_saved(detail.value.json(), answer, meta)
    body = page.locator(".answer-body .legal")
    expect(body).to_be_visible()
    check_text(answer, body.inner_text())
    expect(editor).to_have_value("Nội dung nháp chưa gửi")
    expect(page.locator(".turn")).to_have_count(1)
    assert len(pending) == 1
    page.context.close()
    print(
        "PASS missing terminal recovered from exact saved turn, one POST, draft intact"
    )


def exercise_delayed_terminal(browser, root):
    from model_measurement import WATCH, read_display

    allow_terminal = Event()
    tail = "Đã nhận đầy đủ phần kết luận."
    content = (
        "## Kiểm tra bài có bảng\n\n"
        "| Mục | Kết quả |\n| --- | --- |\n| A | Dữ liệu tự soạn |\n\n"
        r"Tỷ lệ $\frac{2}{3}$."
        "\n\n"
        f"**{tail}**"
    )

    def delay_terminal(app):
        async def wrapped(scope, receive, send):
            if scope.get("method") != "POST" or scope.get("path") != "/api/v1/chat":
                return await app(scope, receive, send)
            sid = (await Request(scope, receive).json())["session_id"]

            async def events():
                for frame in (
                    {"type": "provenance", "data": {"session_id": sid}},
                    {"type": "answer", "content": content},
                    {
                        "type": "telemetry",
                        "data": {
                            "turn_id": 2,
                            "outcome": "answer",
                            "answer_source": "llm",
                        },
                    },
                ):
                    yield f"data: {json.dumps(frame, ensure_ascii=False)}\n\n"
                if await asyncio.to_thread(allow_terminal.wait, 12):
                    yield "data: [DONE]\n\n"

            await StreamingResponse(events(), media_type="text/event-stream")(
                scope, receive, send
            )

        return wrapped

    with local_server(
        root,
        Backing(),
        ("TerminalAdmin", secrets.token_urlsafe(20)),
        student_web=True,
        loop="asyncio:SelectorEventLoop",
        wrap=delay_terminal,
    ) as site:
        page = client(
            browser, site, ("TerminalTest", secrets.token_urlsafe(20)), register=True
        )
        body = page.locator(".answer-body .legal")
        try:
            expect(page.locator(".overview")).to_be_visible()
            page.get_by_role("button", name="Giải đề mới").click()
            page.locator(".composer textarea").fill(
                "Giải thích một khái niệm pháp luật."
            )
            page.evaluate(WATCH)
            with page.expect_response("**/api/v1/chat") as response:
                page.locator(".send").click()
            assert response.value.status == 200
            expect(page.locator(".waiting")).to_contain_text("Đang nhận kết quả cuối")
            expect(body.locator("td")).to_have_count(0)
            assert page.evaluate("window.answerWatch.complete == null")
            release_ms = page.evaluate("performance.now() - window.answerWatch.start")
            allow_terminal.set()
            expect(body.locator("td").get_by_text("Dữ liệu tự soạn")).to_have_count(1)
            expect(body).to_contain_text(tail)
            assert body.inner_text().rstrip().endswith(tail)
            expect(page.locator(".waiting, [data-document-pending]")).to_have_count(0)
            expect(body.locator(".katex .katex-html")).to_be_visible()
            _, timing = read_display(page, content)
            assert timing["complete"] >= round(release_ms) - 1
            assert timing["complete"] >= timing["visible"]
            print(
                "PASS received table, formula and final paragraph after delayed SSE terminal"
            )
        finally:
            allow_terminal.set()
            page.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", required=True, type=Path)
    engine = parser.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with tempfile.TemporaryDirectory(dir=FRONT / "tests") as t, sync_playwright() as pw:
        root = Path(t)
        prepare(root, engine)
        browser = launch(pw)
        try:
            exercise(browser, root)
            exercise_delayed_terminal(browser, root)
        finally:
            browser.close()
