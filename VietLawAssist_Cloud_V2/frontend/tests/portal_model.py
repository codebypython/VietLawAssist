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
from model_measurement import MODEL, classify

# Ignore staging messages, article previews, already rendered turns and skeletons.
# Portal publishes a single checked answer atomically, so the first visible
# answer also marks the end of text delivery. This is not SDK token latency.
WATCH = """
() => {
  const known = new Set(document.querySelectorAll('.turn'));
  const state = window.answerWatch = {};
  const watch = new MutationObserver(() => {
    if (state.start == null) return;
    const turn = [...document.querySelectorAll('.turn')].find(t => !known.has(t));
    const prose = turn?.querySelector('.answer-body .legal');
    if (prose?.innerText?.trim() && prose.getClientRects().length) {
      state.visible = Math.round(performance.now() - state.start);
      watch.disconnect();
    }
  });
  watch.observe(document.body, {childList:true,subtree:true,characterData:true});
  document.querySelector('.send').addEventListener('click', () => {
    state.start = performance.now();
  }, {once:true, capture:true});
}
"""


def exercise(browser, root, generate, *, indices=range(8), simulated=False):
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
            p.wait_for_function(
                "() => window.answerWatch?.visible != null", timeout=120000
            )
            ms = p.evaluate("window.answerWatch.visible")
            payload = res.text()
            assert payload.rstrip().endswith("data: [DONE]")
            frames = [
                json.loads(s[5:])
                for s in payload.splitlines()
                if s.startswith("data: {")
            ]
            (meta,) = [f["data"] for f in frames if f["type"] == "telemetry"]
            calls = len(attempts) - before
            outcome = classify(meta, calls)
            row = {
                "case": i + 1,
                "simulated": simulated,
                "calls": calls,
                "result": outcome,
                "source": meta.get("answer_source"),
                "reason": meta.get("model_fallback_reason"),
                "queue_ms": meta.get("model_queue_ms"),
                "visible_ms": ms,
                "first_30s": ms <= 30000 and outcome != "unanswered",
                "complete_90s": ms <= 90000 and outcome != "unanswered",
            }
            print(json.dumps(row, ensure_ascii=False), flush=True)
            results.append(row)
            assert len(posts) == len(results) and not errors
            if outcome == "unanswered":
                expect(p.locator(".review-note, .callout").first).to_be_visible()
                continue
            p.wait_for_url("**/solve?review=*")
            origin = p.locator(".answer-origin")
            label = origin.inner_text()
            if outcome == "model":
                assert label == MODEL[row["source"]]
            else:
                assert label.startswith("Dự phòng") and "Mô hình soạn" not in label
            body = p.locator(".answer-body .legal")
            answer = body.inner_text()
            assert answer.strip() and "\ufffd" not in answer
            warning = p.locator(".review-note").all_inner_texts()
            with p.expect_response("**/api/v1/conversations/*") as saved:
                p.reload()
            restored = saved.value.json()["turns"][-1]["telemetry"]
            for key in (
                "answer_source",
                "model_attempted",
                "model_fallback",
                "model_fallback_reason",
            ):
                assert restored.get(key) == meta.get(key), (i, key)
            expect(origin).to_have_text(label)
            expect(body).to_be_visible()
            assert answer == body.inner_text()
            assert warning == p.locator(".review-note").all_inner_texts()
            check_width(p)
            if i == 6:
                expect(p.locator(".scope-line")).to_contain_text(
                    "Phép tính đã kiểm chứng"
                )
                expect(p.locator(".document-body")).to_contain_text("400,000,000")
                exports(p, [label.split(".")[0], "400,000,000"])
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
