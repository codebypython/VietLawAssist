"""Saved replies survive an offline interval without ever repeating the chat POST."""

import argparse
import json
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
        if scenario == "lag" and stage == "list" and reads.count(stage) < 3:
            route.fulfill(json={"items": []})
        elif scenario == "transient" and reads.count(stage) == 1:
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
            for _ in range(
                3
                if scenario == "lag" and s == "list"
                else 2
                if scenario == "transient"
                else 1
            )
        ], reads
    assert posts == [QUERY]
    cache = page.evaluate("JSON.stringify([localStorage, sessionStorage])")
    assert QUERY not in cache and DRAFT not in cache
    print("PASS", scenario, "chat POST", len(posts), "recovery GET", len(reads))


def retry_followup(browser, site, reload_before, credentials):
    # A first follow-up never reached Portal. Its explicit retry was saved,
    # but the connection broke before the browser saw the final event.
    page = client(
        browser,
        site,
        credentials,
        register=not reload_before,
    )
    errors, posts, held, confirms = [], [], [], []
    page.on("pageerror", lambda e: errors.append(e.name))
    expect(page.locator(".overview")).to_be_visible()
    page.get_by_role("button", name="Giải đề mới").click()
    editor = page.locator(".composer textarea")
    answers = page.locator(".answer-body .legal")
    editor.fill(QUERY)
    page.locator(".send").click()
    page.wait_for_url("**/solve?review=*")
    if reload_before:
        page.reload()
    expect(answers).to_have_count(1)
    first = answers.first.inner_text()
    question = "Mô hình mà VietLaw đang sử dụng là gì?"

    def intercept(route):
        posts.append(route.request.post_data_json["query"])
        if len(posts) == 1:
            route.fulfill(status=429, json={})
        else:
            response = route.fetch()
            assert response.status == 200 and b"[DONE]" in response.body()
            events = [
                json.loads(line[5:])
                for line in response.text().splitlines()
                if line.startswith("data:") and line[5:].strip() != "[DONE]"
            ]
            (answer,) = [item["content"] for item in events if item["type"] == "answer"]
            assert answer.strip() and answer.strip() != first
            held.append((route, answer))

    def confirm(dialog):
        confirms.append(dialog.type)
        dialog.accept()

    page.on("dialog", confirm)
    page.route("**/api/v1/chat", intercept)
    editor.fill(question)
    page.locator(".send").click()
    retry = page.get_by_role("button", name="Thử lại", exact=True)
    expect(retry).to_be_visible()
    if not reload_before:
        expect(retry).to_be_disabled()
        page.get_by_role("button", name="Kiểm tra lượt trên máy chủ").click()
    expect(retry).to_be_enabled()
    retry.click()
    expect(page.locator(".waiting")).to_be_visible()
    editor.fill(DRAFT)
    for _ in range(150):
        if held:
            break
        page.wait_for_timeout(40)
    assert len(held) == 1 and confirms == ["confirm"]
    route, expected = held[0]
    route.abort("connectionreset")
    print(
        "Follow-up retry saved, browser interrupted, reloaded",
        reload_before,
        flush=True,
    )
    expect(answers).to_have_count(2, timeout=9000)
    expect(answers.first).to_have_text(first, use_inner_text=True)
    expect(answers.last).to_have_text(expected, use_inner_text=True)
    expect(page.locator(".question")).to_have_count(2)
    expect(page.locator(".question").last).to_have_text(question)
    expect(editor).to_have_value(DRAFT)
    expect(retry).to_have_count(0)
    assert posts == [question, question] and not errors
    print(
        "PASS recovered explicit retry, one saved follow-up, draft intact, no third POST",
        flush=True,
    )
    page.context.close()


def delayed_visibility(browser, site, scenario):
    """Keep real Portal writes, but hold back the newly committed turn on GET."""
    page = client(
        browser, site, ("Late" + scenario, secrets.token_urlsafe(24)), register=True
    )
    expect(page.locator(".overview")).to_be_visible()
    page.get_by_role("button", name="Giải đề mới").click()
    editor = page.locator(".composer textarea")
    answers = page.locator(".answer-body .legal")
    editor.fill(QUERY)
    page.locator(".send").click()
    page.wait_for_url("**/solve?review=*")
    if scenario in ("detail", "cancel"):
        page.reload()
    expect(answers).to_have_count(1)
    first = answers.first.inner_text()
    url = page.url
    record = url.split("review=")[-1]
    previous = page.request.get(site + "/api/v1/conversations/" + record).json()
    assert len(previous["turns"]) == 1
    question = "Mô hình mà VietLaw đang sử dụng là gì?"
    posts, reads, errors, expected = [], [], [], []
    page.on("pageerror", lambda error: errors.append(error.name))

    def cut(route):
        posts.append(route.request.post_data_json["query"])
        response = route.fetch()
        assert response.status == 200 and b"[DONE]" in response.body()
        for line in response.text().splitlines():
            if line.startswith("data:") and line[5:].strip() != "[DONE]":
                item = json.loads(line[5:])
                if item["type"] == "answer":
                    expected.append(item["content"])
        route.abort("connectionreset")

    def stale(route):
        assert route.request.method == "GET"
        stage = "status" if route.request.url.endswith("/status") else "detail"
        reads.append(stage)
        response = route.fetch()
        assert response.status == 200
        data = response.json()
        if stage == "detail":
            assert len(data["turns"]) == 2
            assert data["turns"][-1]["answer"] == expected[0]
            if scenario in ("detail", "cancel") and reads.count(stage) <= 4:
                data = previous
        elif reads.count(stage) <= 2:
            assert data["state"] == "complete"
            data["last_turn_id"] = previous["last_turn_id"]
        route.fulfill(response=response, json=data)

    page.route("**/api/v1/chat", cut)
    page.route("**/api/v1/chat/session/*/status", stale)
    page.route("**/api/v1/conversations/*", stale)
    editor.fill(question)
    page.locator(".send").click()
    expect(page.locator(".waiting")).to_be_visible()
    editor.fill(DRAFT)
    if scenario == "cancel":
        page.locator(".stop").click()
        expect(page.locator(".callout").last).to_contain_text("Đã ngắt nhận")
        count = len(reads)
        page.wait_for_timeout(1200)
        assert count == len(reads)
        expect(answers).to_have_count(1)
    else:
        expect(answers).to_have_count(2, timeout=10500)
        expect(answers.last).to_have_text(expected[0], use_inner_text=True)
        expect(page.locator(".question").last).to_have_text(question)
        assert reads == (["detail"] * 5 if scenario == "detail" else ["status"] * 3 + ["detail"])
    expect(answers.first).to_have_text(first, use_inner_text=True)
    expect(editor).to_have_value(DRAFT)
    assert len(expected) == 1 and posts == [question] and not errors and page.url == url
    print("PASS delayed", scenario, "one POST", reads, flush=True)
    page.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    parser.add_argument("--delayed", choices=("detail", "status", "cancel"))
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
            ("DemoAdmin", secrets.token_urlsafe(24)),
            student_web=True,
            loop="asyncio:SelectorEventLoop",
        ) as site:
            browser = launch(driver)
            try:
                if args.delayed:
                    delayed_visibility(browser, site, args.delayed)
                    sys.exit(0)
                credentials = ("RetryFollowup", secrets.token_urlsafe(24))
                for reload_before in (False, True):
                    retry_followup(browser, site, reload_before, credentials)
                for scenario in (
                    "resume",
                    "lag",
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
