"""Ten real browser contexts against a disposable loopback portal, no Qwen or production data."""

import argparse
import asyncio
from contextvars import ContextVar
import secrets
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn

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

from model_measurement import (
    WATCH,
    MODEL,
    classify,
    parse_stream,
    read_display,
    check_saved,
    timing,
)


def mixed_questions():
    from portal_concepts import CASES

    return [
        *((q, (part, *[f"Điều {n}" for n in laws])) for q, laws, part, _ in CASES),
        (
            "Phân tích giả định, quy định và chế tài của Điều 274 BLDS 2015.",
            (
                "Giả định",
                "Quy định",
                "Chế tài",
                "Điều 274",
                "không nêu chế tài trực tiếp",
            ),
        ),
        (
            "A sinh ngày 01/02/2010. Ngày 01/03/2025, A thực hiện hành vi giả định được đối chiếu theo khoản 1 Điều 173 BLHS, mức cao nhất của khung hình phạt là 3 năm tù. Hãy phân loại tội phạm và xét điều kiện tuổi chịu trách nhiệm hình sự.",
            (
                "15 tuổi 1 tháng",
                "ít nghiêm trọng",
                "không đáp ứng điều kiện tuổi",
                "Điều 9",
                "Điều 12",
                "Điều 173",
            ),
        ),
        (
            "Ông An chết không để lại di chúc, có tài sản riêng 600 triệu đồng và nợ riêng 60 triệu đồng. Hàng thừa kế thứ nhất chỉ có hai con đã thành niên, đều đủ điều kiện nhận di sản. Hãy chia thừa kế theo pháp luật.",
            ("540,000,000", "270,000,000"),
        ),
    ]


def exercise(
    browser, root, *, mixed=False, outage=False, volume=False, book=None, fixture=False
):
    assert not (fixture and (mixed or outage))
    if fixture:
        from portal_sources import QUESTION, ANSWER

    # Tag the ten test POSTs outside Portal so attempts are counted per request
    # even under concurrency, without inspecting prompts or login credentials.
    slot = ContextVar("local_browser_slot")

    def identify(app):
        async def wrapped(scope, receive, send):
            if scope.get("method") != "POST" or scope.get("path") != "/api/v1/chat":
                return await app(scope, receive, send)
            index = int(dict(scope["headers"])[b"x-local-case"])
            assert 0 <= index < 10
            token = slot.set(index)
            try:
                return await app(scope, receive, send)
            finally:
                slot.reset(token)

        return wrapped

    questions = mixed_questions() if mixed else []
    if mixed:
        assert len(questions) == 10
    # Isolate the Windows test server from Proactor's socket shutdown errors
    # under parallel TLS. The Playwright subprocess keeps its default loop.
    loop = (
        "asyncio:SelectorEventLoop"
        if sys.platform == "win32" and hasattr(uvicorn.Config, "get_loop_factory")
        else "auto"
    )
    accounts = [(f"Study{i:02}", secrets.token_urlsafe(20)) for i in range(10)]
    admin = ("DeskAdmin", secrets.token_urlsafe(20))
    store = Backing()
    if volume:
        from portal_durable import TestMount
        from VietLawAssist_Cloud_V2.deploy.volume_snapshots import VolumeSnapshots

        mount = TestMount()

    def serve():
        # Reopen a fresh archive object across restarts. Reusing its in-memory
        # record map could hide a failed write or old data on disk.
        source = VolumeSnapshots(root / "volume", mount) if volume else store
        return local_server(
            root,
            source,
            admin,
            generate=worker,
            wrap=identify,
            loop=loop,
            student_web=outage or fixture,
            textbook298=book,
        )

    def check_accounts(site):
        if not volume:
            return
        staff = client(browser, site, admin)
        expect(staff.locator(".admin-row")).to_have_count(10)
        profile = staff.request.get(site + "/api/v1/me").json()
        assert profile["storage_backend"] == "volume" and profile["role"] == "admin"
        info = staff.request.get(site + "/api/v1/admin/overview").json()
        assert len(info["accounts"]) == 10 and info["reports"] == []
        assert info["stats"]["requests"] == 10
        assert staff.request.get(site + "/api/v1/conversations").status == 403
        staff.context.close()
        guest = browser.new_context(ignore_https_errors=True)
        page = guest.new_page()
        for path in ("/login", "/register"):
            page.goto(site + path)
            notice = page.locator("body").inner_text()
            assert "30 ngày" in notice and "7 ngày" not in notice
        guest.close()
        print(
            "PASS 10 students plus separate Admin, no unshared answers, correct Volume notices"
        )

    called = [0] * 10
    streams = []
    queue = []
    errors = []
    pages = []
    posts = [0] * 10
    results = []
    received = [0] * 10
    finished = [0] * 10
    responses = {}

    def completed(i, req):
        if req.method == "POST" and urlsplit(req.url).path == "/api/v1/chat":
            finished[i] += 1

    network_errors = []

    def response(i, r):
        path = urlsplit(r.url).path
        if path == "/api/v1/chat" and r.status == 200:
            received[i] += 1
            responses[i] = r
        if r.status >= 400 and (path, r.status) != ("/health/ready", 503):
            network_errors.append((path, r.status))

    def failed(r):
        network_errors.append((urlsplit(r.url).path, r.failure))

    def last_line(i):
        return f"Kết thúc ví dụ {i + 1}."

    async def worker(_):
        i = slot.get()
        called[i] += 1
        if fixture:
            await asyncio.sleep(0.5)
            yield ANSWER
            await asyncio.sleep(0.1)
            yield "\n\n**" + last_line(i) + "**"
            yield {"finish_reason": "stop"}
            return
        if outage:
            raise ConnectionError("Intentional outage in the disposable cohort")
        raise AssertionError("Unexpected inference")

    def sent(i, req):
        if req.method == "POST" and urlsplit(req.url).path == "/api/v1/chat":
            posts[i] += 1

    with serve() as site:
        for i, acct in enumerate(accounts):
            p = client(browser, site, acct, register=True)
            p.set_extra_http_headers({"x-local-case": str(i)})
            p.on("request", lambda req, i=i: sent(i, req))
            p.on("response", lambda r, i=i: response(i, r))
            p.on("requestfinished", lambda req, i=i: completed(i, req))
            p.on("requestfailed", failed)
            p.on("pageerror", lambda err: errors.append(type(err).__name__))
            expect(p.locator(".overview h1")).to_contain_text(acct[0])
            p.get_by_role("button", name="Giải đề mới").click()
            text = f"Ông An chết không để lại di chúc, có tài sản riêng {600 + 2 * i} triệu đồng và nợ riêng 60 triệu đồng. Hàng thừa kế thứ nhất chỉ có hai con đã thành niên, đều đủ điều kiện nhận di sản. Hãy chia thừa kế theo pháp luật."
            p.locator(".composer textarea").fill(
                QUESTION if fixture else questions[i][0] if mixed else text
            )
            expect(p.locator(".send")).to_be_enabled()
            p.evaluate(WATCH)
            pages.append(p)
        print("Ten accounts ready")
        guest = browser.new_context(ignore_https_errors=True)
        password = secrets.token_urlsafe(20)
        extra = guest.request.post(
            site + "/auth/register",
            form={"username": "ExtraGuest", "password": password, "confirm": password},
            headers={"Origin": site},
            max_redirects=0,
        )
        print("Registration 11", extra.status)
        assert extra.status == 409
        guest.close()
        start = int(time.time() * 1000) + 2000
        for p in pages:
            p.evaluate(
                "at=>{setTimeout(()=>document.querySelector('.send').click(),Math.max(0,at-Date.now()))}",
                start,
            )
        for i, p in enumerate(pages):
            p.wait_for_url("**/solve?review=*", timeout=35000)
            answer = p.locator(".answer-body .legal")
            expect(answer).to_have_count(1)
            if fixture:
                expect(answer).to_contain_text(last_line(i))
                assert answer.inner_text().rstrip().endswith(last_line(i))
            elif mixed:
                expect(p.locator(".scope-line")).to_be_visible()
                for fragment in questions[i][1]:
                    expect(answer).to_contain_text(fragment)
            else:
                expect(
                    answer.locator("td").get_by_text(f"{270 + i},000,000", exact=True)
                ).to_have_count(2)
            chat_response = responses[i]
            assert chat_response.headers["content-type"].startswith("text/event-stream")
            text, meta = parse_stream(chat_response.body().decode("utf-8"))
            streams.append((text, meta))
            rendered, watch = read_display(p, text)
            results.append((rendered, watch))
            if outage or fixture:
                kind = classify(meta, called[i])
                assert timing(kind, watch)["first_30s"]
                queue.append(meta["model_queue_ms"])
                origin = p.locator(".answer-origin")
                if fixture:
                    assert (
                        kind == "model"
                        and text == ANSWER + "\n\n**" + last_line(i) + "**"
                    )
                    expect(origin).to_have_text(MODEL[meta["answer_source"]])
                else:
                    assert (
                        kind == "fallback"
                        and meta["model_fallback_reason"] == "unavailable"
                    )
                    expect(origin).to_contain_text("Dự phòng")
        assert len({a for a, _ in results}) == 10
        assert not errors, errors
        assert finished == [1] * 10, finished
        assert called == [int(outage or fixture)] * 10
        assert posts == received == [1] * 10, (posts, received)
        print(
            "observed",
            sum(posts),
            "requests",
            sum(received),
            "HTTP 200 responses with completed SSE bodies and",
            len(network_errors),
            "unexpected network errors",
        )
        assert not network_errors, network_errors
        times = [t["complete"] for _, t in results]
        starts = [t["epoch"] for _, t in results]
        assert max(times) <= 30000 and min(times) >= 0
        assert max(starts) - min(starts) <= 1000
        print(
            "Local simulation. POST timing in ms, one per browser. Worker calls", called
        )
        for name, samples in (
            ("first visible", [t["visible"] for _, t in results]),
            ("complete DOM", times),
            ("Portal model queue", queue),
        ):
            if samples:
                print(
                    name,
                    [round(x, 2) for x in samples],
                    "median",
                    round(statistics.median(samples), 2),
                    "max",
                    round(max(samples), 2),
                )
        print("start spread ms", round(max(starts) - min(starts), 2))
        print("closing contexts after all responses finished")
        for p in pages:
            p.context.close()
        check_accounts(site)
        print("reopening from snapshots")

    with serve() as site:
        for i, acct in enumerate(accounts):
            p = client(browser, site, acct, mobile=(i % 2 == 1))
            expect(p.locator(".overview h1")).to_contain_text(acct[0])
            expect(p.locator(".recent button")).to_have_count(1)
            with p.expect_response("**/api/v1/conversations/*") as saved:
                p.locator(".recent button").click()
            assert saved.value.status == 200
            check_saved(saved.value.json(), *streams[i])
            answer = p.locator(".answer-body .legal")
            expect(answer).to_have_count(1)
            assert answer.inner_text() == results[i][0], i
            if fixture:
                expect(p.locator(".answer-origin")).to_have_text(
                    MODEL[streams[i][1]["answer_source"]]
                )
            if outage:
                expect(p.locator(".answer-origin")).to_contain_text("Dự phòng")
            p.context.close()
        check_accounts(site)
        if volume:
            assert mount.writes > 0 and (root / "volume" / "snapshots.zip").is_file()
            print("PASS local Volume snapshot. Number of commits", mount.writes)
    assert called == [int(outage or fixture)] * 10
    print(
        "PASS 10/10 histories after server restart, five mobile and five laptop contexts.",
        "Simulated upstream outage."
        if outage
        else "Simulated generator, no Qwen."
        if fixture
        else "No model.",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument(
        "--mixed",
        action="store_true",
        help="Four definitions, three comparisons, one legal norm, age and inheritance. Requires a backend with civil evidence rules.",
    )
    parser.add_argument(
        "--fixture",
        action="store_true",
        help="Ten simulated, delayed text generators using local examples. No Qwen.",
    )
    parser.add_argument(
        "--outage",
        action="store_true",
        help="Check model requests and labelled fallback during a simulated outage.",
    )
    parser.add_argument(
        "--volume",
        action="store_true",
        help="Use a fresh disk-backed VolumeSnapshots instance for each server. Only Modal commits are simulated.",
    )
    parser.add_argument(
        "--book",
        type=Path,
        help="Enable the isolated metadata catalog, no generation from book content.",
    )
    args = parser.parse_args()
    engine = args.engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    book = None
    if args.book:
        from VietLawAssist_Cloud_V2.backend.textbook298 import Textbook298

        book = Textbook298.open(args.book, enabled=True, mode="catalog")
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder,
        sync_playwright() as driver,
    ):
        root = Path(folder)
        prepare(root, engine)
        shutil.copyfile(args.corpus.resolve(strict=True), root / "civil.db")
        browser = launch(driver)
        try:
            exercise(
                browser,
                root,
                mixed=args.mixed,
                outage=args.outage,
                fixture=args.fixture,
                volume=args.volume,
                book=book,
            )
        finally:
            browser.close()
