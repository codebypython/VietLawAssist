"""Withhold the HTTP response after a real local Portal has already saved the reply."""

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

from portal_model import WATCH

QUESTION = "VietLaw đang sử dụng mô hình nào?"
DRAFT = "Nháp của lượt kế tiếp"


def exercise(browser, site, scenario):
    page = client(
        browser, site, ("Stall" + scenario, secrets.token_urlsafe(24)), register=True
    )
    expect(page.locator(".overview")).to_be_visible()
    page.get_by_role("button", name="Giải đề mới").click()
    editor = page.locator(".composer textarea")
    replies = page.locator(".answer-body .legal")
    after_reload = scenario in ("reopen", "old")
    if after_reload:
        editor.fill(QUESTION)
        page.locator(".send").click()
        expect(replies).to_have_count(1)
        page.wait_for_url("**/solve?review=*")
        page.reload()
        expect(replies).to_have_count(1)
        if scenario == "reopen":
            assert page.locator(".question").count() == 1
    held = []
    probes = []
    errors = []
    late = []
    page.on("pageerror", lambda err: errors.append(err.name))

    def slow(route):
        response = route.fetch()
        assert response.status == 200 and response.body().rstrip().endswith(
            b"data: [DONE]"
        )
        held.append((route, response))

    def probe(route):
        assert route.request.method == "GET"
        stage = (
            "detail"
            if "/conversations/" in route.request.url
            else ("status" if route.request.url.endswith("/status") else "list")
        )
        probes.append(stage)
        if scenario == "stop" and stage == "status":
            late.append(route)
            return
        if (
            scenario in ("pending", "live")
            and stage == "status"
            and probes.count("status") == 1
        ):
            route.fulfill(
                json={
                    "pending": True,
                    "state": "pending",
                    "last_turn_id": None,
                    "exists": True,
                }
            )
            return
        if scenario == "old" and stage == "detail" and probes.count("detail") == 1:
            response = route.fetch()
            data = response.json()
            assert len(data["turns"]) == 2
            data["turns"].pop()
            data["last_turn_id"] = data["turns"][0]["telemetry"]["turn_id"]
            route.fulfill(response=response, json=data)
            return
        route.continue_()

    page.route("**/api/v1/chat", slow)
    page.route("**/api/v1/chat/session/*/status", probe)
    page.route("**/api/v1/conversations", probe)
    page.route("**/api/v1/conversations/*", probe)
    editor.fill(QUESTION)
    page.evaluate(WATCH)
    with page.expect_request("**/api/v1/chat"):
        page.locator(".send").click()
    for _ in range(140):
        if held:
            break
        page.wait_for_timeout(50)
    assert len(held) == 1, "expected one response committed by Portal"
    expect(page.locator(".waiting")).to_be_visible()
    editor.fill(DRAFT)
    if scenario == "live":
        with page.expect_request("**/api/v1/chat/session/*/status", timeout=24000):
            pass
        expect(page.locator(".waiting")).to_be_visible()
        held[0][0].fulfill(response=held[0][1])
        expect(replies).to_have_count(1)
        expect(replies.last).to_contain_text("Qwen")
        page.wait_for_url("**/solve?review=*")
        assert probes.count("status") == 1 and "detail" not in probes
    elif scenario in ("stop", "fast"):
        if scenario == "stop":
            with page.expect_request("**/api/v1/chat/session/*/status", timeout=24000):
                pass
            page.locator(".stop").click()
            expect(page.locator(".callout").first).to_contain_text("Đã ngắt nhận")
            assert len(late) == 1
            late[0].abort()
            held[0][0].abort()
            expect(replies).to_have_count(0)
            assert probes == ["status"]
        else:
            page.get_by_text("Đang gửi đề", exact=False).first.wait_for(
                state="visible", timeout=4000
            )
            assert len(held) == 1
            held[0][0].fulfill(response=held[0][1])
            expect(replies).to_have_count(1)
            assert "status" not in probes
    else:
        expect(replies).to_have_count(2 if after_reload else 1, timeout=25500)
        expect(replies.last).to_contain_text("Qwen")
        expect(page.locator(".waiting")).to_have_count(0)
        assert "detail" in probes
        assert ("status" in probes) != after_reload
        if scenario == "pending":
            assert probes.count("status") >= 2
        if scenario == "old":
            assert probes.count("detail") >= 2
        page.wait_for_url("**/solve?review=*")
        held[0][0].abort()
        expect(page.locator(".send")).to_be_enabled()
        expect(page.locator(".turn")).to_have_count(2 if after_reload else 1)
    expect(editor).to_have_value(DRAFT)
    assert not errors and len(held) == 1
    elapsed = page.evaluate("window.answerWatch.visible")
    if scenario == "stop":
        assert elapsed is None
    else:
        assert elapsed is not None and elapsed < 25500
    print(
        "PASS",
        scenario,
        "chat POST",
        len(held),
        "account GET",
        probes,
        "visible ms",
        elapsed,
        flush=True,
    )
    page.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    parser.add_argument(
        "--scenario",
        choices=("first", "reopen", "pending", "old", "stop", "fast", "live"),
    )
    args = parser.parse_args()
    engine = args.engine_root.resolve(strict=True)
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
            ("StallDesk", secrets.token_urlsafe(24)),
            student_web=True,
            guest_login=True,
            loop="asyncio:SelectorEventLoop",
        ) as site:
            browser = launch(driver)
            try:
                for name in (
                    [args.scenario]
                    if args.scenario
                    else ["first", "reopen", "pending", "old", "stop", "fast", "live"]
                ):
                    exercise(browser, site, name)
            finally:
                browser.close()
                gc.collect()
