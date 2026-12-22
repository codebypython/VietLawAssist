"""Keep a complete saved answer recoverable if formatting assets fail during download."""

import argparse
import gc
import secrets
import sys
import tempfile
from pathlib import Path

from model_measurement import WATCH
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


def check(browser, site, scenario):
    page = client(
        browser, site, ("Student" + scenario, secrets.token_urlsafe(20)), register=True
    )
    expect(page.locator(".overview")).to_be_visible()
    page.get_by_role("button", name="Giải đề mới").click()
    pending = []
    failures = []
    stalled = []
    errors = []
    requests = []
    page.on("pageerror", lambda e: errors.append(e.name))
    page.on(
        "request",
        lambda r: requests.append(1)
        if r.method == "POST" and r.url.endswith("/api/v1/chat")
        else None,
    )
    page.route("**/api/v1/chat", lambda route: pending.append(route))
    blocked = True

    def assets(route):
        if scenario == "slow":
            stalled.append(route)
            return
        if blocked and (scenario in ("manual", "online") or len(failures) < 2):
            failures.append(1)
            route.abort("connectionreset")
        else:
            route.continue_()

    ext = "css" if scenario == "style" else "js"
    page.route("**/LegalMarkdownBody-*." + ext + "*", assets)
    query = "VietLaw đang sử dụng mô hình nào?"
    draft = "Nháp tiếp theo, không gửi lại đề."
    editor = page.locator(".composer textarea")
    editor.fill(query)
    page.evaluate(WATCH)
    with page.expect_request("**/api/v1/chat"):
        page.locator(".send").click()
    expect(page.locator(".waiting")).to_be_visible()
    editor.fill(draft)
    assert len(pending) == 1
    response = pending[0].fetch()
    assert response.status == 200 and response.body().rstrip().endswith(b"data: [DONE]")
    pending[0].fulfill(response=response)
    page.wait_for_url("**/solve?review=*")
    controls = page.locator(".answer-action-buttons button")
    if scenario == "slow":
        assert len(stalled) == 1
        try:
            expect(page.locator(".answer-body")).to_contain_text("Qwen", timeout=4500)
            expect(page.locator(".answer-body")).not_to_contain_text("#cite-")
            assert page.evaluate("window.answerWatch.complete == null")
            assert controls.count() == 4 and not controls.evaluate_all(
                "els=>els.some(el=>!el.disabled)"
            ), "export active before ready"
        finally:
            stalled[0].continue_()
    if scenario in ("manual", "online"):
        retry = page.get_by_role("button", name="Tải lại phần trình bày")
        expect(retry).to_be_visible(timeout=9000)
        expect(editor).to_have_value(draft)
        expect(page.locator(".document-body [data-document-pending]")).to_have_count(1)
        assert page.evaluate("window.answerWatch.complete == null")
        assert len(failures) <= 5
        blocked = False
        if scenario == "online":
            page.context.set_offline(True)
            page.wait_for_function("!navigator.onLine")
            page.context.set_offline(False)
        else:
            retry.click()
    body = page.locator(".answer-body .legal")
    expect(body).to_contain_text("Qwen", timeout=8000)
    expect(editor).to_have_value(draft)
    expect(page.locator(".answer-actions")).to_have_count(1)
    assert controls.count() == 4 and controls.evaluate_all(
        "els=>els.every(el=>!el.disabled)"
    )
    page.wait_for_function("Number.isFinite(window.answerWatch?.complete)")
    assert not errors, errors
    assert requests == [1] and not page.locator("[data-document-pending]").count()
    if scenario == "style":
        assert body.evaluate("""el=>{
            const table=document.createElement('div');
            table.className='legal-table';
            el.append(table);
            const overflow=getComputedStyle(table).overflowX;
            table.remove();
            return overflow==='auto';
        }"""), "Missing table style after recovery"
    elif scenario != "slow":
        assert len(failures) >= 2
    print(
        "PASS",
        scenario,
        "blocked requests",
        len(failures),
        "chat submissions",
        len(requests),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    engine = parser.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    failed = []
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder,
        sync_playwright() as driver,
    ):
        root = Path(folder)
        prepare(root, engine)
        with local_server(
            root,
            Backing(),
            ("StaffTest", secrets.token_urlsafe(20)),
            student_web=True,
            loop="asyncio:SelectorEventLoop",
        ) as site:
            browser = launch(driver)
            try:
                for scenario in ("slow", "online", "style", "repeat", "manual"):
                    try:
                        check(browser, site, scenario)
                    except AssertionError as err:
                        print("FAIL", scenario, str(err).splitlines()[0][:100])
                        failed.append(scenario)
                    finally:
                        for ctx in browser.contexts:
                            ctx.close()
            finally:
                browser.close()
                gc.collect()
    assert not failed, failed
