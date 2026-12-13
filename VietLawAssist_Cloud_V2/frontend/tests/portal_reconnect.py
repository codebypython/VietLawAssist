"""Saved replies survive an offline interval without ever repeating the chat POST."""

import argparse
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

QUERY = "VietLaw đang sử dụng mô hình nào?"
DRAFT = "Bản nháp tiếp theo của sinh viên"


def exercise(browser, site, scenario):
    page = client(
        browser, site, ("Reader" + scenario, secrets.token_urlsafe(24)), register=True
    )
    expect(page.locator(".overview")).to_be_visible()
    page.get_by_role("button", name="Giải đề mới").click()
    editor = page.locator(".composer textarea")
    waiting = page.locator(".waiting")
    body = page.locator(".answer-body .legal")
    posts = []
    reads = []
    offline = scenario in ("resume", "stop", "background")

    def intercept(route):
        posts.append(route.request.post_data_json["query"])
        response = route.fetch()
        assert response.status == 200 and b"[DONE]" in response.body()
        if offline:
            page.context.set_offline(True)
            page.wait_for_function("navigator.onLine === false")
        if scenario == "gateway":
            route.fulfill(status=504, body="")
        else:
            route.abort("connectionreset")

    def lookup(route):
        url = route.request.url
        stage = (
            "status"
            if url.endswith("/status")
            else "list"
            if url.endswith("/conversations")
            else "detail"
        )
        reads.append(stage)
        assert route.request.method == "GET"
        if scenario == "transient" and reads.count(stage) == 1:
            if stage == "list":
                route.abort("connectionreset")
            else:
                route.fulfill(status=502, body="")
        elif scenario in ("denied", "expired") and stage == "status":
            route.fulfill(status=403 if scenario == "denied" else 401, body="")
        elif scenario == "mismatch" and stage == "detail":
            response = route.fetch()
            result = response.json()
            result["turns"][-1]["query"] = "Một lượt khác"
            route.fulfill(response=response, json=result)
        else:
            route.continue_()

    page.route("**/api/v1/chat", intercept)
    page.route("**/api/v1/chat/session/*/status", lookup)
    page.route("**/api/v1/conversations", lookup)
    page.route("**/api/v1/conversations/*", lookup)
    editor.fill(QUERY)
    page.locator(".send").click()

    if offline:
        expect(waiting).to_contain_text("Mất kết nối", timeout=3500)
        assert not reads
        if scenario == "stop":
            page.locator(".stop").click()
            expect(page.locator(".callout").first).to_contain_text("Đã ngắt nhận")
            expect(editor).to_have_value(QUERY)
        else:
            editor.fill(DRAFT)
        if scenario == "background":
            page.locator(".desktop .new").click()
            editor.fill("Câu hỏi ở bài mới")
            expect(
                page.locator(".desktop .session [aria-label='Đang nhận']")
            ).to_have_count(1)
        page.context.set_offline(False)
        page.wait_for_function("navigator.onLine === true")
        if scenario == "background":
            expect(
                page.locator(".desktop .session [aria-label='Đang nhận']")
            ).to_have_count(0, timeout=8000)
            expect(page.locator(".turn")).to_have_count(0)
            expect(editor).to_have_value("Câu hỏi ở bài mới")
            page.locator(".desktop .session").get_by_title(QUERY, exact=True).click()
        if scenario == "stop":
            page.wait_for_timeout(1150)
            assert not reads
            expect(body).to_have_count(0)
            expect(page.locator(".send")).to_be_disabled()
            page.get_by_role("button", name="Kiểm tra lượt trên máy chủ").click()

    if scenario in ("denied", "mismatch", "expired"):
        if scenario == "expired":
            expect(page.get_by_role("alert").first).to_contain_text("Phiên đã hết hạn")
        else:
            expect(page.locator(".callout").first).to_be_visible()
            expect(editor).to_have_value(QUERY)
            expect(page.locator(".send")).to_be_disabled()
        page.wait_for_timeout(1100)
        expect(body).to_have_count(0)
        assert reads == (
            ["status", "list", "detail"] if scenario == "mismatch" else ["status"]
        ), reads
    else:
        expect(body).to_contain_text("Qwen", timeout=9000)
        expect(page.locator(".question")).to_have_text(QUERY)
        expect(page.locator(".answer-actions")).to_have_count(1)
        expect(editor).to_have_value(
            DRAFT if scenario in ("resume", "background") else ""
        )
        page.wait_for_url("**/solve?review=*")
        assert reads == [
            s
            for s in ("status", "list", "detail")
            for _ in range(2 if scenario == "transient" else 1)
        ], reads
    assert posts == [QUERY]
    cache = page.evaluate("JSON.stringify([localStorage, sessionStorage])")
    assert QUERY not in cache and DRAFT not in cache
    print("PASS", scenario, "chat POST", len(posts), "recovery GET", len(reads))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    engine = parser.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder,
        sync_playwright() as driver,
    ):
        root = Path(folder)
        prepare(root, engine)
        with local_server(
            root,
            Backing(),
            ("DemoAdmin", secrets.token_urlsafe(24)),
            student_web=True,
            loop="asyncio:SelectorEventLoop",
        ) as site:
            browser = launch(driver)
            try:
                for scenario in (
                    "resume",
                    "background",
                    "transient",
                    "gateway",
                    "stop",
                    "mismatch",
                    "denied",
                    "expired",
                ):
                    try:
                        exercise(browser, site, scenario)
                    finally:
                        for context in browser.contexts:
                            context.close()
            finally:
                browser.close()
