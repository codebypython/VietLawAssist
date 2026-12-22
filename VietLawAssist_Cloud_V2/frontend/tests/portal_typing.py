"""Reproducible composer diagnostics with a synthetic ten-turn history, no model calls."""

import argparse
import math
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


def history():
    evidence = [
        {
            "article_id": f"TEST_{i}",
            "law_code": "TEST",
            "article_number": i,
            "law_name": "Văn bản mẫu",
            "title": f"Mục {i}",
            "content": "Minh họa trình bày.",
        }
        for i in range(1, 6)
    ]
    return {
        "id": 91,
        "session_id": "demo_typing",
        "title": "Đo ô soạn",
        "last_turn_id": 10,
        "turns": [
            {
                "query": f"Bài số {i}",
                "answer": "## Trình bày lời giải\n\n"
                + "Đoạn văn tiếng Việt. \n\n" * (250 if i == 1 else 4)
                + "| A | B |\n|---|---|\n|1|2|\n\n**Dòng cuối.**",
                "mode": "GENERAL_THEORY",
                "telemetry": {"turn_id": i, "outcome": "answer"},
                "provenance": {"statutory_hits": evidence},
                "symbolic_proof": {
                    "status": "VERIFIED",
                    "structured_table": [
                        {"name": str(n), "amount_vnd": n * 1000} for n in range(8)
                    ],
                },
            }
            for i in range(1, 11)
        ],
    }


def metrics(session):
    return {
        m["name"]: m["value"] for m in session.send("Performance.getMetrics")["metrics"]
    }


def check(browser, site, mobile):
    page = client(
        browser,
        site,
        ("TypeMobile" if mobile else "TypeLaptop", secrets.token_urlsafe(24)),
        register=True,
        mobile=mobile,
    )
    expect(page.locator(".overview")).to_be_visible()
    page.route("**/api/v1/conversations/91", lambda r: r.fulfill(json=history()))
    page.goto(site + "/solve?review=91")
    expect(page.locator(".answer-body .legal")).to_have_count(10)
    expect(page.locator(".sources .reference")).to_have_count(50)
    editor = page.locator(".composer textarea")
    editor.fill("Hỏi tiếp ")
    editor.focus()
    page.evaluate("document.fonts.ready")
    session = page.context.new_cdp_session(page)
    session.send("Performance.enable")
    session.send("Emulation.setCPUThrottlingRate", {"rate": 4})
    page.evaluate("""() => {
        window.timings=[];
        window.reads=0;
        const box=document.querySelector('.composer textarea');
        const read=Object.getOwnPropertyDescriptor(Element.prototype, 'scrollHeight').get;
        Object.defineProperty(box,'scrollHeight',{get(){window.reads++;return read.call(this)}});
        box.addEventListener('beforeinput',()=>{
            const start=performance.now();
            requestAnimationFrame(()=>window.timings.push(performance.now()-start));
        });
    }""")
    before = metrics(session)
    editor.press_sequentially("bo sung du kien " * 4, delay=22)
    page.wait_for_function("window.timings.length === 64")
    after = metrics(session)
    data = page.evaluate(
        "({times:timings,reads,native:CSS.supports('field-sizing: content')})"
    )
    session.send("Emulation.setCPUThrottlingRate", {"rate": 1})
    times = sorted(data["times"])
    print(
        "mobile" if mobile else "laptop",
        "native",
        data["native"],
        "scrollHeight",
        data["reads"],
        "p95 beforeinput to rAF ms",
        round(times[math.ceil(len(times) * 0.95) - 1], 1),
        "layout ms",
        round((after["LayoutDuration"] - before["LayoutDuration"]) * 1000, 1),
        "script ms",
        round((after["ScriptDuration"] - before["ScriptDuration"]) * 1000, 1),
    )
    expect(editor).to_have_value("Hỏi tiếp " + "bo sung du kien " * 4)
    editor.fill("")
    short = editor.bounding_box()["height"]
    editor.fill("Đoạn văn dài\n" * 50)
    height = editor.bounding_box()["height"]
    assert short < height <= page.viewport_size["height"] * 0.24 + 1
    editor.fill("Nêu thêm")
    editor.press("Shift+Enter")
    page.keyboard.insert_text("căn cứ pháp luật")
    expect(editor).to_have_value("Nêu thêm\ncăn cứ pháp luật")
    assert abs(editor.bounding_box()["height"] - short) < 2
    expect(page.locator(".answer-body .legal").last).to_contain_text("Dòng cuối.")
    assert not data["native"] or not data["reads"], (
        "native composer still forces synchronous layout"
    )
    page.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", required=True, type=Path)
    engine = parser.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as d,
        sync_playwright() as driver,
    ):
        root = Path(d)
        prepare(root, engine)
        with local_server(
            root,
            Backing(),
            ("AdminType", secrets.token_urlsafe(24)),
            student_web=True,
            loop="asyncio:SelectorEventLoop",
        ) as site:
            browser = launch(driver)
            failed = []
            try:
                for mobile in (False, True):
                    try:
                        check(browser, site, mobile)
                    except AssertionError as error:
                        failed.append(str(error)[:165])
                    finally:
                        for context in browser.contexts:
                            context.close()
            finally:
                browser.close()
            assert not failed, failed
