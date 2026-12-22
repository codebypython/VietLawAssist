"""Interrupted answer and renderer requests in a disposable local StudentWeb."""

import argparse
import gc
import secrets
import sys
import tempfile
from pathlib import Path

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


def check(browser, root, failure):
    admin = ("DemoAdmin", secrets.token_urlsafe(24))
    with local_server(
        root, Backing(), admin, student_web=True, loop="asyncio:SelectorEventLoop"
    ) as site:
        page = client(
            browser, site, ("ReaderTest", secrets.token_urlsafe(24)), register=True
        )
        expect(page.locator(".overview")).to_be_visible()
        page.evaluate("document.fonts.ready")
        metrics = page.evaluate("""() => {
            const resources = performance.getEntriesByType("resource");
            const fonts = resources.filter(e => e.name.includes(".woff"));
            return {
              requests: resources.length,
              bytes: resources.reduce((a, e) => a + e.encodedBodySize, 0),
              fonts: fonts.length,
              fontBytes: fonts.reduce((a, e) => a + e.encodedBodySize, 0)
            };
        }""")
        print("overview", metrics)
        assert metrics["fonts"] == 0, metrics
        page.get_by_role("button", name="Giải đề mới").click()
        query = "VietLaw đang sử dụng mô hình nào?"
        calls = []
        checks = []
        chunks = []

        def chat(route):
            calls.append(route.request.post_data_json["query"])
            if failure in ("pending", "stop"):
                # Only the status API is delayed. The real service receives one POST.
                response = route.fetch()
                assert response.status == 200 and b"[DONE]" in response.body()
                route.abort("connectionreset")
            else:
                route.continue_()

        def status(route):
            checks.append(1)
            if len(checks) == 1:
                route.fulfill(
                    json={
                        "exists": True,
                        "pending": True,
                        "state": "pending",
                        "last_turn_id": None,
                    }
                )
            else:
                route.continue_()

        def chunk(route):
            chunks.append(1)
            if len(chunks) == 1:
                route.abort("connectionreset")
            else:
                route.continue_()

        page.route("**/api/v1/chat", chat)
        if failure in ("pending", "stop"):
            page.route("**/api/v1/chat/session/*/status", status)
        if failure == "chunk":
            page.route("**/LegalMarkdownBody-*.js*", chunk)
        editor = page.locator(".composer textarea")
        editor.fill(query)
        page.locator(".send").click()
        body = page.locator(".answer-body .legal")
        if failure == "stop":
            expect(page.locator(".waiting")).to_contain_text("Đang tìm lại")
            page.locator(".stop").click()
            expect(page.locator(".callout").first).to_contain_text("Đã ngắt nhận")
            expect(editor).to_have_value(query)
            page.wait_for_timeout(1300)
            assert calls == [query] and len(checks) == 1
            expect(body).to_have_count(0)
            print("PASS abort cancels pending status checks and keeps draft")
            return
        try:
            expect(body).to_contain_text("Qwen", timeout=6000)
        finally:
            print(
                "test",
                failure,
                "POST",
                len(calls),
                "status",
                len(checks),
                "renderer",
                len(chunks),
                "answer",
                body.count(),
                "composer",
                editor.count(),
            )
        assert calls == [query]
        if failure in ("pending", "stop"):
            assert len(checks) == 2
        if failure == "chunk":
            assert len(chunks) == 2
        expect(page.locator(".answer-actions")).to_have_count(1)
        expect(editor).to_be_visible()
        page.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    args = parser.parse_args()
    engine = args.engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder,
        sync_playwright() as driver,
    ):
        browser = launch(driver)
        failed = []
        try:
            for scenario in ("pending", "chunk", "stop"):
                root = Path(folder) / scenario
                prepare(root, engine)
                try:
                    check(browser, root, scenario)
                except AssertionError:
                    failed.append(scenario)
                finally:
                    for context in browser.contexts:
                        context.close()
                    gc.collect()
        finally:
            browser.close()
            gc.collect()
        assert not failed, failed
        print("PASS pending then complete, asset retry, one POST each")
