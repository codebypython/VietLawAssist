"""Exercise an interrupted client connection after the real local Portal has saved a turn."""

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


def check(browser, root):
    admin = ("DeskAdmin", secrets.token_urlsafe(20))
    student = ("LostAnswer", secrets.token_urlsafe(20))
    # The scenario resets sockets deliberately. Use the selector loop in
    # the HTTPS server thread so Windows Proactor does not log teardown errors.
    with local_server(
        root, Backing(), admin, student_web=True, loop="asyncio:SelectorEventLoop"
    ) as site:
        page = client(browser, site, student, register=True)
        expect(page.locator(".overview")).to_be_visible()
        page.get_by_role("button", name="Giải đề mới").click()
        posts = []
        saved = []

        def drop_tail(route):
            posts.append(route.request.post_data_json["query"])
            saved.append(route)

        def read_saved(route):
            response = route.fetch()
            assert response.status == 200
            body = response.body()
            assert body.rstrip().endswith(b"data: [DONE]")
            return body.split(b"data: [DONE]")[0]

        page.route("**/api/v1/chat", drop_tail)
        editor = page.locator(".composer textarea")
        query = "VietLaw đang sử dụng mô hình nào?"
        editor.fill(query)
        with page.expect_request("**/api/v1/chat"):
            page.locator(".send").click()
        expect(page.locator(".waiting")).to_be_visible()
        editor.fill("Giữ câu hỏi kế tiếp")
        assert len(saved) == 1
        route = saved.pop()
        cut = read_saved(route)
        route.fulfill(status=200, content_type="text/event-stream", body=cut)
        expect(page.locator(".answer-body .legal")).to_be_visible(timeout=8000)
        assert posts == [query]
        expect(page.locator(".question")).to_have_text(query)
        expect(page.locator(".send")).to_be_enabled()
        expect(editor).to_have_value("Giữ câu hỏi kế tiếp")
        original = page.locator(".answer-body .legal").inner_text()
        assert original
        editor.fill("")
        page.wait_for_url("**/solve?review=*")
        page.reload()
        expect(page.locator(".answer-body .legal")).to_have_text(
            original, use_inner_text=True
        )
        expect(page.locator(".reading")).not_to_contain_text("Lưu riêng đến")
        expect(page.locator(".reading")).to_contain_text("Dự kiến xóa")
        # Reload drops the in-memory session proof. A second (identical) question
        # must recover the second answer, not match the old answer by text.
        editor.fill(query)
        with page.expect_request("**/api/v1/chat"):
            page.locator(".send").click()
        expect(page.locator(".waiting")).to_be_visible()
        assert len(saved) == 1
        route = saved.pop()
        cut = read_saved(route)
        lookups = []

        def locked_history(route):
            lookups.append(route.request.method)
            if len(lookups) == 1:
                route.fulfill(status=409, body="")
                return
            if len(lookups) == 2:
                response = route.fetch()
                old = response.json()
                old["turns"].pop()
                old["last_turn_id"] = old["turns"][-1]["telemetry"]["turn_id"]
                route.fulfill(response=response, json=old)
                return
            route.continue_()

        page.route("**/api/v1/conversations/*", locked_history)
        route.abort("connectionreset")
        expect(page.locator(".answer-body .legal")).to_have_count(2, timeout=8000)
        assert posts == [query, query]
        assert lookups == ["GET"] * 3
        print("PASS stale history and busy storage after reload")
        page.unroute("**/api/v1/conversations/*", locked_history)
        expect(editor).to_have_value("")
        expect(page.locator(".send")).to_be_disabled()
        page.get_by_role("button", name="Tổng quan", exact=True).first.click()
        expect(page.locator(".overview")).to_contain_text("7 ngày")
        expect(page.locator(".overview")).not_to_contain_text("Lưu đến")
        # Hold health to check that the signed-in shell can start the profile
        # request in parallel, without enabling the editor early.
        held = []
        page.route("**/health", lambda route: held.append(route))

        def profile(route):
            real = route.fetch()
            route.fulfill(response=real, json={**real.json(), "idle_expiry_days": 5})

        page.route("**/api/v1/me", profile)
        try:
            with (
                page.expect_request("**/health"),
                page.expect_response("**/api/v1/me", timeout=5000),
            ):
                page.reload(wait_until="domcontentloaded")
            expect(page.locator(".send")).to_have_count(0)
            assert len(held) == 1
        finally:
            for route in held:
                route.continue_()
        expect(page.locator(".overview")).to_contain_text("5 ngày")
        assert posts == [query, query]
        print("PASS parallel account bootstrap and retention supplied by server")
        page.context.close()
        print(
            "PASS first and repeated question restored after a dropped stream, pending draft intact, no duplicate POST"
        )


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
        browser = launch(driver)
        try:
            check(browser, root)
        finally:
            browser.close()
