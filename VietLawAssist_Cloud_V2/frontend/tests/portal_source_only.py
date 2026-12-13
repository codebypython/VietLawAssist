"""Check source-only delivery using the isolated Portal with a deliberately invalid stub."""

import argparse
import gc
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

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
from portal_sources import QUESTION, exports
from portal_audit import audit
from model_measurement import (
    WATCH,
    classify,
    parse_stream,
    read_display,
    check_saved,
    timing,
)

LABEL = "Chỉ có căn cứ tham khảo"
REJECTED = "Bản nháp mô phỏng theo Điều 9999 BLDS 2015."


def admin_summary(browser, site, admin):
    page = client(browser, site, admin)
    expect(page.locator(".admin-page .measurements")).to_be_visible()
    overview = page.request.get(site + "/api/v1/admin/overview").json()
    assert overview["stats"]["requests"] == 2 and not overview["reports"]
    assert QUESTION not in str(overview) and REJECTED not in str(overview)
    assert page.request.get(site + "/api/v1/conversations").status == 403
    counter = page.locator(".source-only-count")
    if "evidence_only" in overview["stats"]:
        assert overview["stats"]["evidence_only"] == 2
        expect(counter).to_have_text("2 lượt chỉ có căn cứ tham khảo")
        page.reload()
        expect(counter).to_have_text("2 lượt chỉ có căn cứ tham khảo")
        print("PASS live local Portal counters for two stored reference lists")
    else:
        expect(counter).to_have_count(0)
        print("PASS legacy Portal omits optional counter")
    check_width(page)
    audit(page, "reference count admin")
    page.set_viewport_size({"width": 390, "height": 844})
    page.emulate_media(color_scheme="dark")
    data = dict(overview, stats=dict(overview["stats"], requests=3, evidence_only=1))
    page.route("**/api/v1/admin/overview", lambda route: route.fulfill(json=data))
    refresh = page.get_by_role("button", name="Làm mới")
    refresh.click()
    expect(counter).to_have_text("1 lượt chỉ có căn cứ tham khảo")
    check_width(page)
    audit(page, "reference count mobile")
    data["stats"]["evidence_only"] = 0
    refresh.click()
    expect(counter).to_have_text("0 lượt chỉ có căn cứ tham khảo")
    data["stats"].update(requests=4, evidence_only=5)
    refresh.click()
    expect(
        page.locator(".measurements dt").get_by_text("Lượt hỏi", exact=True)
    ).to_be_visible()
    expect(page.locator(".measurements dd").first).to_have_text("4")
    expect(counter).to_have_count(0)
    page.context.close()
    print("PASS simulated optional counts, zero and inconsistent totals")


def exercise(browser, root, shots):
    admin = ("AdminDemo", secrets.token_urlsafe(22))
    attempts, posts, errors = [], [], []

    async def invalid(_):
        attempts.append(1)
        yield REJECTED

    with local_server(
        root,
        Backing(),
        admin,
        generate=invalid,
        loop="asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto",
    ) as site:
        page = client(
            browser, site, ("SourceDemo", secrets.token_urlsafe(22)), register=True
        )
        page.on("pageerror", lambda error: errors.append(error.name))
        page.on(
            "request",
            lambda req: posts.append(1)
            if req.method == "POST" and req.url.endswith("/api/v1/chat")
            else None,
        )
        page.get_by_role("button", name="Giải đề mới").click()
        draft = page.locator(".composer textarea")
        draft.fill(QUESTION)
        page.evaluate(WATCH)
        with page.expect_response("**/api/v1/chat") as response:
            page.locator(".send").click()
        stream = response.value.text()
        text, meta = parse_stream(stream)
        outcome = classify(meta, len(attempts))
        assert outcome == "evidence_only"
        rendered, watch = read_display(page, text)
        assert not timing(outcome, watch)["complete_90s"]
        print(
            "Simulated generator, Portal",
            {
                k: meta.get(k)
                for k in (
                    "answer_source",
                    "outcome",
                    "model_attempted",
                    "model_fallback",
                    "raw_llm_used",
                )
            },
            "calls",
            len(attempts),
        )
        assert (
            meta["answer_source"]
            == meta["final_provenance"]["answer_source"]
            == "evidence_only"
        )
        assert (
            meta["outcome"] == "fallback"
            and meta["model_attempted"]
            and not meta["model_fallback"]
        )
        assert meta["raw_llm_used"] and REJECTED not in stream
        page.wait_for_url("**/solve?review=*")
        for mobile in [False, True]:
            if mobile:
                page.set_viewport_size({"width": 390, "height": 844})
                page.emulate_media(color_scheme="dark")
                with page.expect_response("**/api/v1/conversations/*") as history:
                    page.reload()
                check_saved(history.value.json(), text, meta)
                body = page.locator(".answer-body .legal")
                expect(body).to_be_visible()
                assert body.inner_text() == rendered
            root_node = page.locator(".document-body")
            expect(root_node.locator(".answer-origin")).to_have_text(LABEL)
            expect(root_node).to_contain_text("Chưa có kết luận")
            expect(root_node).to_contain_text(
                "Chưa kiểm chứng được câu trả lời đầy đủ."
            )
            for phrase in [
                "Lời giải dự phòng",
                "Đã nhận lời giải",
                "Kết luận cần xem xét",
                "Mô hình soạn lời giải",
                REJECTED,
            ]:
                assert phrase not in root_node.text_content(), phrase
            expect(root_node.locator(".callout")).to_have_count(1)
            expect(root_node.locator(".review-note")).to_contain_text(
                "Câu trả lời có thể chưa chính xác"
            )
            audit(page, "references mobile" if mobile else "references desktop")
            if shots:
                shots.mkdir(exist_ok=True, parents=True)
                page.screenshot(
                    path=shots
                    / ("source-mobile.png" if mobile else "source-desktop.png")
                )
            root_node.get_by_role("button", name="Xem căn cứ").click()
            expect(root_node.locator(".sources h3")).to_be_focused()
            details = root_node.locator("details.technical")
            details.locator("summary").click()
            expect(details).to_contain_text("Đã gửi")
            expect(details).to_contain_text("Chưa có kết luận")
            details.locator("summary").click()
            source = root_node.locator(".source-row").filter(has_text="Điều 651").first
            source.click()
            expect(page.get_by_role("dialog")).to_contain_text("Hàng thừa kế thứ nhất")
            page.keyboard.press("Escape")
            expect(source).to_be_focused()
            check_width(page)
            exports(
                page,
                [
                    LABEL,
                    "Chưa có kết luận",
                    "Câu trả lời có thể chưa chính xác",
                    "Điều 651",
                ],
            )
            page.context.grant_permissions(
                ["clipboard-read", "clipboard-write"], origin=site
            )
            for action in ["Sao chép văn bản", "Sao chép có định dạng"]:
                page.evaluate("navigator.clipboard.writeText('')")
                page.get_by_role("button", name=action).click()
                page.wait_for_function(
                    "async label => (await navigator.clipboard.readText()).includes(label)",
                    arg=LABEL,
                )
                copied = page.evaluate("navigator.clipboard.readText()")
                assert "Chưa có kết luận" in copied and "Điều 651" in copied
                assert "Chỉnh lại câu hỏi" not in copied and REJECTED not in copied
            page.get_by_role("button", name="Chỉnh lại câu hỏi").click()
            expect(draft).to_be_focused()
            expect(draft).to_have_value(QUESTION)
            draft.fill("Bản nháp riêng của tôi")
            page.get_by_role("button", name="Tiếp tục soạn").click()
            expect(draft).to_be_focused()
            expect(draft).to_have_value("Bản nháp riêng của tôi")
            draft.fill("")
            assert len(posts) == 1 and not errors
        page.context.close()
        # The Portal commits before the browser loses its connection. Recover
        # that exact next turn through status and history, without another POST.
        page = client(
            browser, site, ("SourceRetry", secrets.token_urlsafe(22)), register=True
        )
        page.get_by_role("button", name="Giải đề mới").click()
        recovery_posts = []
        reads = []

        def disconnect(route):
            recovery_posts.append(1)
            response = route.fetch()
            assert response.status == 200 and b"[DONE]" in response.body()
            assert b"evidence_only" in response.body()
            page.context.set_offline(True)
            page.wait_for_function("navigator.onLine === false")
            route.abort("connectionreset")

        page.route("**/api/v1/chat", disconnect)
        page.route(
            "**/api/v1/conversations/*",
            lambda route: (reads.append(1), route.continue_()),
        )
        draft = page.locator(".composer textarea")
        draft.fill(QUESTION)
        page.locator(".send").click()
        expect(page.locator(".waiting")).to_contain_text("Mất kết nối")
        draft.fill("Nháp trong khi mất mạng")
        page.context.set_offline(False)
        expect(page.locator(".answer-origin")).to_have_text(LABEL, timeout=10000)
        expect(page.locator(".question")).to_have_text(QUESTION)
        expect(draft).to_have_value("Nháp trong khi mất mạng")
        expect(
            page.locator(".source-row").filter(has_text="Điều 651").first
        ).to_be_visible()
        assert len(recovery_posts) == len(reads) == 1
        page.context.close()
        print(
            "PASS source-only recovery, one POST and one history detail GET, draft intact"
        )
        admin_summary(browser, site, admin)
    print(
        "PASS source-only SSE, saved turn, 2 screen sizes, source focus, exports, draft, one POST"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--shots", type=Path)
    args = parser.parse_args()
    engine = args.engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder,
        sync_playwright() as driver,
    ):
        root = Path(folder)
        prepare(root, engine)
        shutil.copyfile(args.corpus.resolve(strict=True), root / "civil.db")
        browser = launch(driver)
        try:
            exercise(browser, root, args.shots)
        finally:
            browser.close()
            gc.collect()
