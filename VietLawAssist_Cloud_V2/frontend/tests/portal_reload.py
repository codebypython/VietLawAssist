"""Reload the first chat after the Portal commits, before the browser sees it."""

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
from portal_stall import QUESTION


def exercise(browser, site, scenario):
    page = client(
        browser, site, ("Reload" + scenario, secrets.token_urlsafe(24)), register=True
    )
    ctx = page.context
    held, posts, errors, details = [], [], [], []
    page.on("pageerror", lambda e: errors.append(e.name))

    def chat(route):
        posts.append(route.request.post_data_json["session_id"])
        response = route.fetch()
        assert response.status == 200 and response.body().rstrip().endswith(
            b"data: [DONE]"
        )
        held.append(route)

    def observe(route):
        assert route.request.method == "GET"
        details.append(1)
        if scenario == "wrong":
            response = route.fetch()
            data = response.json()
            data["session_id"] = "sess_" + "f" * 64
            route.fulfill(response=response, json=data)
        else:
            route.continue_()

    try:
        expect(page.locator(".overview")).to_be_visible()
        page.get_by_role("button", name="Giải đề mới").click()
        page.route("**/api/v1/chat", chat)
        page.locator(".composer textarea").fill(QUESTION)
        page.locator(".send").click()
        for _ in range(120):
            if held:
                break
            page.wait_for_timeout(50)
        assert len(held) == 1
        expect(page.locator(".waiting")).to_be_visible()
        assert page.url == site + "/solve"
        state = page.evaluate(
            "JSON.stringify([history.state,localStorage,sessionStorage])"
        )
        assert QUESTION not in state and posts[0] not in state and "Qwen" not in state
        if scenario == "other":
            # Restore a stale navigation entry under another real account.
            marker = page.evaluate("history.state")
            assert marker and list(marker) == ["pendingVietLaw"]
            held[0].abort()
            page.locator("#account-strip form button").click()
            expect(page).to_have_url(site + "/login")
            page.goto(site + "/register")
            password = secrets.token_urlsafe(24)
            page.locator("input[name=username]").fill("DifferentLearner")
            page.locator("input[name=password]").fill(password)
            page.locator("input[name=confirm]").fill(password)
            page.locator("form button[type=submit]").first.click()
            expect(page.locator(".overview h1")).to_contain_text("DifferentLearner")
            page.get_by_role("button", name="Giải đề mới").click()
            expect(page.locator(".composer textarea")).to_be_visible()
            page.evaluate('data=>history.replaceState(data, "", "/solve")', marker)
        if scenario == "moved":
            page.get_by_role("button", name="Tổng quan", exact=True).first.click()
            page.get_by_role("button", name="Giải đề mới").click()
        if scenario in ("missing", "busy", "lag", "duplicate"):
            attempts = []

            def history(route):
                attempts.append(1)
                if scenario == "missing" or (scenario == "lag" and len(attempts) <= 2):
                    route.fulfill(json={"items": []})
                elif scenario == "duplicate":
                    # Refuse an ambiguous navigation marker even if a later
                    # response would offer just one of the two rows.
                    response = route.fetch()
                    row = response.json()["items"][0]
                    other = dict(
                        row,
                        id=999,
                        session_id="sess_" + "7" * 32 + row["session_id"][-32:],
                    )
                    route.fulfill(json={"items": [row, other]})
                elif len(attempts) == 1:
                    route.fulfill(status=409, json={})
                else:
                    route.continue_()

            page.route("**/api/v1/conversations", history)
        page.route("**/api/v1/conversations/*", observe)
        page.on("dialog", lambda dialog: dialog.accept())
        page.reload(wait_until="domcontentloaded")
        if scenario != "other":
            held[0].abort()
        answer = page.locator(".answer-body .legal")
        if scenario in ("first", "busy", "lag"):
            expect(answer).to_have_count(1, timeout=8500)
            expect(answer).to_contain_text("Qwen")
            page.wait_for_url("**/solve?review=*", timeout=3500)
            assert page.evaluate("history.state") is None
            if scenario in ("busy", "lag"):
                assert len(attempts) == (3 if scenario == "lag" else 2)
            assert len(details) == 1
        elif scenario == "moved":
            expect(page.locator(".composer textarea")).to_be_visible()
            expect(answer).to_have_count(0)
            assert not details
        else:
            expect(page.locator('[role="alert"]:visible').first).to_contain_text(
                "lượt", timeout=8000
            )
            expect(answer).to_have_count(0)
            assert len(details) == int(scenario == "wrong")
            if scenario == "duplicate":
                assert len(attempts) == 1
            if scenario == "missing":
                assert len(attempts) == 4
            assert QUESTION not in page.locator("body").text_content()
            if scenario in ("duplicate", "missing"):
                page.unroute("**/api/v1/conversations", history)
            page.get_by_role("button", name="Về Tổng quan", exact=True).first.click()
            expect(page.locator(".overview")).to_be_visible()
        assert len(posts) == 1 and not errors
        print(
            "PASS reload",
            scenario,
            "one chat POST, account details",
            len(details),
            flush=True,
        )
    finally:
        ctx.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    parser.add_argument(
        "--scenario",
        choices=[
            "first",
            "busy",
            "lag",
            "duplicate",
            "wrong",
            "missing",
            "moved",
            "other",
        ],
    )
    args = parser.parse_args()
    engine = args.engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder,
        sync_playwright() as pw,
    ):
        root = Path(folder)
        prepare(root, engine)
        with local_server(
            root,
            Backing(),
            ("ReloadStaff", secrets.token_urlsafe(24)),
            student_web=True,
            guest_login=True,
            loop="asyncio:SelectorEventLoop",
        ) as site:
            b = launch(pw)
            try:
                for name in (
                    [args.scenario]
                    if args.scenario
                    else [
                        "first",
                        "busy",
                        "lag",
                        "duplicate",
                        "wrong",
                        "missing",
                        "moved",
                        "other",
                    ]
                ):
                    exercise(b, site, name)
            finally:
                b.close()
                gc.collect()
