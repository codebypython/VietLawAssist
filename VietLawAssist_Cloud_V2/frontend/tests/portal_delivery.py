"""Verify one chat submission and parallel rendering asset loading in a local browser."""

import argparse
import secrets
import sys
import tempfile
from pathlib import Path
import json
from urllib.parse import urlsplit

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
        finally:
            browser.close()
