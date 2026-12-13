"""Check reading position across long answers and asynchronous delivery on loopback."""

import argparse
import gc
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
from portal_typing import history


def position(page, label):
    metrics = page.evaluate("""() => {
        const box=document.querySelector('.reading');
        const last=box.querySelector('.turn:last-child');
        const top=box.getBoundingClientRect().top;
        const relative=sel=>Math.round(last.querySelector(sel).getBoundingClientRect().top-top);
        return [box.clientHeight, Math.round(box.scrollTop),relative('.question'),relative('.reply-head'), relative('.answer-body')];
    }""")
    print(label, "height scroll question head body", metrics, flush=True)
    return metrics


def check(browser, site, mobile):
    page = client(
        browser,
        site,
        ("ScrollMobile" if mobile else "ScrollLaptop", secrets.token_urlsafe(24)),
        register=True,
        mobile=mobile,
    )
    expect(page.locator(".overview")).to_be_visible()
    page.route(
        "**/api/v1/conversations/91", lambda route: route.fulfill(json=history())
    )
    held = []
    page.route("**/LegalMarkdownBody-*.js*", lambda route: held.append(route))
    page.goto(site + "/solve?review=91", wait_until="domcontentloaded")
    expect(page.locator(".turn")).to_have_count(10)
    expect(page.locator(".turn .answer-body [data-document-pending]")).to_have_count(10)
    assert len(held) == 1
    preview = page.locator(".turn:last-child .answer-preview-toggle")
    expect(preview).to_be_visible()
    assert not preview.locator(".answer-preview").is_visible()
    preview.locator("summary").click()
    expect(preview.locator(".answer-preview")).to_be_visible()
    assert (
        preview.locator(".answer-preview").text_content()
        == history()["turns"][-1]["answer"]
    )
    expect(preview.locator("script, img, a, table")).to_have_count(0)
    held[0].continue_()
    expect(page.locator(".answer-body .legal")).to_have_count(10)
    page.evaluate("document.fonts.ready")
    page.evaluate(
        "new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))"
    )
    expect(page.locator(".answer-preview")).to_have_count(0)
    start = position(page, "history")
    submitted = []
    page.route("**/api/v1/chat", lambda route: submitted.append(route))
    editor = page.locator(".composer textarea")
    reading = page.locator(".reading")

    def send(query, scroll):
        editor.fill(query)
        with page.expect_request("**/api/v1/chat"):
            page.locator(".send").click()
        expect(page.locator(".waiting")).to_be_visible()
        if scroll:
            reading.evaluate("box=>box.scrollTop=100")
        route = submitted[-1]
        answer = (
            "## Căn cứ và giải thích\n\n"
            + ("Nội dung minh họa.\n\n" * 60)
            + "Dòng cuối của lượt."
        )
        frames = [
            {
                "type": "provenance",
                "data": {"session_id": route.request.post_data_json["session_id"]},
            },
            {"type": "answer", "content": answer},
            {
                "type": "telemetry",
                "data": {
                    "turn_id": 10 + len(submitted),
                    "outcome": "answer",
                    "answer_source": "llm",
                },
            },
        ]
        raw = (
            "".join(
                "data: " + json.dumps(row, ensure_ascii=False) + "\n\n"
                for row in frames
            )
            + "data: [DONE]\n\n"
        )
        route.fulfill(content_type="text/event-stream", body=raw.encode())
        expect(page.locator(".turn:last-child .answer-body .legal")).to_contain_text(
            "Dòng cuối của lượt."
        )
        page.evaluate(
            "new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))"
        )
        return position(page, "mobile" if mobile else "desktop")

    normal = send("Phân tích thêm tình huống này.", False)
    large = send("Đề bài rất dài, phân tích đầy đủ các trường hợp.\n" * 46, False)
    scrolled = send("Trong lúc chờ, xem lại phần đầu.", True)
    assert len(submitted) == 3
    for name, (_, _, _, head, _) in zip(
        ("history", "reply", "long prompt"), (start, normal, large)
    ):
        assert 0 <= head <= 165, f"{name} latest reply header at {head}px"
    for height, _, _, _, body in (start, normal, large):
        assert 0 <= body <= height - 68, "no room for the first lines of the answer"
    assert abs(scrolled[1] - 100) < 4, "unexpected movement while reading an older turn"
    print(
        "PASS",
        "mobile" if mobile else "laptop",
        "latest answer visible, earlier reading position preserved",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    engine = parser.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    failures = []
    with tempfile.TemporaryDirectory(dir=FRONT / "tests") as d, sync_playwright() as pw:
        root = Path(d)
        prepare(root, engine)
        with local_server(
            root,
            Backing(),
            ("StaffScroll", secrets.token_urlsafe(24)),
            student_web=True,
            loop="asyncio:SelectorEventLoop",
        ) as site:
            browser = launch(pw)
            try:
                for mobile in (False, True):
                    try:
                        check(browser, site, mobile)
                    except AssertionError as error:
                        failures.append(str(error)[:140])
                    finally:
                        for ctx in browser.contexts:
                            ctx.close()
                        gc.collect()
            finally:
                browser.close()
    assert not failures, failures
