"""Browser checks for model-first Portal. The CLI never connects to a GPU.

The operator may inject the Portal's async generator into exercise(). Never
log prompt payloads, solution bodies, session IDs or rejected model drafts.
"""

import argparse
import gc
import json
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

import uvicorn
from portal_e2e import (
    FRONT,
    Backing,
    check_width,
    client,
    expect,
    launch,
    local_server,
    prepare,
    sync_playwright,
)
from portal_sources import exports
from model_measurement import (
    MODEL,
    WATCH,
    check_saved,
    classify,
    parse_stream,
    read_display,
    timing,
    worker_origin,
)


def exercise(browser, root, generate, *, indices=range(8), simulated=None):
    attempts = []
    results = []
    errors = []
    posts = []

    async def counted(payload):
        attempts.append(1)
        async for part in generate(payload):
            yield part

    loop = (
        "asyncio:SelectorEventLoop"
        if sys.platform == "win32" and hasattr(uvicorn.Config, "get_loop_factory")
        else "auto"
    )
    admin = ("AdminTest", secrets.token_urlsafe(20))
    student = ("ModelTest", secrets.token_urlsafe(20))
    with local_server(root, Backing(), admin, generate=counted, loop=loop) as site:
        p = client(browser, site, student, register=True)
        p.on("pageerror", lambda _: errors.append("pageerror"))
        p.on(
            "request",
            lambda r: posts.append(1)
            if r.method == "POST" and r.url.endswith("/api/v1/chat")
            else None,
        )
        expect(p.locator(".overview")).to_be_visible()
        for i in indices:
            before = len(attempts)
            p.goto(site + "/solve")
            p.get_by_role("combobox", name="Bộ đề mẫu").select_option("statute")
            p.locator(".example:visible").nth(i).click()
            expect(p.locator(".send")).to_be_enabled()
            p.evaluate(WATCH)
            with p.expect_response("**/api/v1/chat", timeout=120000) as response:
                p.locator(".send").click()
            res = response.value
            assert res.status == 200
            assert res.headers["content-type"].startswith("text/event-stream")
            text, meta = parse_stream(res.body().decode("utf-8"))
            calls = len(attempts) - before
            outcome = classify(meta, calls)
            if outcome == "unanswered":
                # Do not wait for an answer DOM that cannot exist.
                watch = {}
                expect(p.locator(".waiting")).to_have_count(0)
                if (
                    meta.get("outcome") in {"truncated", "error", "empty"}
                    or not text.strip()
                ):
                    expect(p.locator(".turn .callout[role=alert]")).to_be_visible()
                elif meta.get("outcome") in {"abstain", "clarification"}:
                    expect(p.locator(".turn .callout").first).to_be_visible()
                user_turn = meta["final_provenance"]["user_turn_id"]
                saved = p.request.get(f"{site}/api/v1/conversations/{user_turn}")
                assert saved.status == 200
                check_saved(saved.json(), text, meta)
            else:
                rendered, watch = read_display(p, text)
                p.wait_for_url("**/solve?review=*")
                origin = p.locator(".answer-origin")
                label = origin.inner_text()
                if outcome == "model":
                    assert label == MODEL[meta["answer_source"]]
                elif outcome == "fallback":
                    assert label.startswith("Dự phòng") and "Mô hình soạn" not in label
                elif outcome == "evidence_only":
                    assert label in {"Chỉ có căn cứ tham khảo", "Chưa có lời giải"}
                else:
                    assert label == "Bộ giải theo quy tắc"
                warning = p.locator(".review-note").all_inner_texts()
                with p.expect_response("**/api/v1/conversations/*") as history:
                    p.reload()
                assert history.value.status == 200
                check_saved(history.value.json(), text, meta)
                expect(origin).to_have_text(label)
                body = p.locator(".answer-body .legal")
                expect(body).to_be_visible()
                assert rendered == body.inner_text()
                assert warning == p.locator(".review-note").all_inner_texts()
                check_width(p)
                if i == 6 and outcome in {"model", "fallback", "rule"}:
                    expect(p.locator(".scope-line")).to_contain_text(
                        "Phép tính đã kiểm chứng"
                    )
                    expect(p.locator(".document-body")).to_contain_text("400,000,000")
                    exports(p, [label.split(".")[0], "400,000,000"])
            row = {
                "case": i + 1,
                "simulated": True if simulated is True else None,
                "worker": worker_origin(simulated),
                "calls": calls,
                "result": outcome,
                "source": meta["answer_source"],
                "reason": meta["model_fallback_reason"],
                "queue_ms": meta.get("model_queue_ms"),
                **timing(outcome, watch),
            }
            assert len(posts) == len(results) + 1 and not errors
            print(json.dumps(row, ensure_ascii=False), flush=True)
            results.append(row)
        p.context.close()
    assert len(posts) == len(results) and not errors
    return results


async def disconnected(_):
    raise ConnectionError("simulated unavailability")
    yield ""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Simulated outage only")
    parser.add_argument("--engine-root", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    args = parser.parse_args()
    engine = args.engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder,
        sync_playwright() as pw,
    ):
        root = Path(folder)
        prepare(root, engine)
        shutil.copyfile(args.corpus.resolve(strict=True), root / "civil.db")
        browser = launch(pw)
        try:
            rows = exercise(browser, root, disconnected, simulated=True)
            assert len(rows) == 8 and all(row["result"] == "fallback" for row in rows)
            print(
                "PASS 8 attempts with simulated outage, separate fallback labels and saved answers"
            )
        finally:
            browser.close()
            gc.collect()
