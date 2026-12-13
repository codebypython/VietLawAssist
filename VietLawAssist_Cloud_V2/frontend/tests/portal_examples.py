"""Use the actual portal examples with the worker disconnected. This measures only these examples."""

import argparse
import json
import re
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

import uvicorn
from portal_sources import exports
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

REQUIRED = [
    ("TRUE_FALSE", [119], ["Sai", "Giải thích", "bằng lời nói"]),
    ("GENERAL_THEORY", [463, 494], ["Điểm chung", "cùng loại", "chính tài sản"]),
    ("GENERAL_THEORY", [116], ["hợp đồng", "hành vi pháp lý đơn phương"]),
    (
        "QHPL_STRUCTURE",
        [554, 555, 557, 559],
        ["Lan", "Huy", "30.000", "Chủ thể", "quyền và nghĩa vụ", "Khách thể"],
    ),
    (
        "VPPL_ELEMENTS",
        [12, 173],
        [
            "Phần 1",
            "Phần 2",
            "Phần 3",
            "Khách quan",
            "Chủ quan",
            "Lý trí",
            "Ý chí",
            "Chủ thể",
            "Khách thể",
            "hình sự",
        ],
    ),
    (
        "QPPL_STRUCTURE",
        [180],
        ["Giả định", "Quy định", "Chế tài", "không nêu chế tài trực tiếp"],
    ),
    (
        "CIVIL_INHERIT",
        [615, 650, 651],
        ["Bước 1", "Bước 5", "800,000,000", "400,000,000"],
    ),
    (
        "CRIMINAL_AGE",
        [9, 12, 173],
        ["15 tuổi 1 tháng", "ít nghiêm trọng", "không đáp ứng điều kiện tuổi"],
    ),
]


def check_statements(page, site):
    """Contrast formal validity with the general rule on permissible forms."""
    prompts = [
        ("Mọi hợp đồng dân sự đều phải được công chứng", "SAI", {116, 119}),
        ("Hình thức là điều kiện có hiệu lực của mọi giao dịch dân sự", "SAI", {117}),
        ("Giao dịch dân sự có thể được thể hiện bằng lời nói", "ĐÚNG", {119}),
    ]

    for selected in ("AUTO", "TRUE_FALSE"):
        for statement, result, expected in prompts:
            page.goto(site + "/solve")
            page.locator(".composer textarea").fill(f"Đúng hay sai? {statement}.")
            page.get_by_label("Dạng bài", exact=True).select_option(selected)
            with page.expect_response("**/api/v1/chat") as response:
                page.locator(".send").click()
            assert response.value.status == 200, (
                statement,
                selected,
                response.value.status,
            )
            page.wait_for_url("**/solve?review=*")
            body = page.locator(".answer-body .legal")
            expect(body).to_be_visible()
            saved = body.inner_text()
            assert saved.startswith(result), (statement, saved)
            assert set(map(int, re.findall(r"Điều (\d+)", saved))) == expected
            for opened in (False, True):
                if opened:
                    page.reload()
                    expect(body).to_be_visible()
                    assert body.inner_text() == saved
                scope = page.locator(".scope-line")
                expect(scope).to_contain_text("Đã kiểm tra nhận định theo quy tắc")
                expect(scope).to_contain_text("Nguồn đã đối chiếu")
                expect(page.locator(".document-body")).not_to_contain_text("Phép tính")
                names = page.locator(".sources .source-main strong").all_inner_texts()
                assert len(names) == len(expected)
                assert (
                    set(map(int, re.findall(r"Điều (\d+)", " ".join(names))))
                    == expected
                )
            if selected == "TRUE_FALSE" and expected == {119}:
                exports(page, ["Đã kiểm tra nhận định theo quy tắc", "Điều 119"])
    print(
        "PASS 6 independent submissions in AUTO and TRUE_FALSE, sources, saved results and exports"
    )


def exercise(browser, root):
    calls = []
    sent = []
    errors = []

    async def offline(_):
        calls.append(True)
        raise ConnectionError("No model for this local exercise")
        yield ""

    loop = (
        "asyncio:SelectorEventLoop"
        if sys.platform == "win32" and hasattr(uvicorn.Config, "get_loop_factory")
        else "auto"
    )
    with local_server(
        root,
        Backing(),
        ("AdminQA", secrets.token_urlsafe(20)),
        generate=offline,
        loop=loop,
    ) as site:
        page = client(
            browser, site, ("Learner12", secrets.token_urlsafe(20)), register=True
        )
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.on(
            "request",
            lambda r: sent.append(r.post_data_json)
            if r.url.endswith("/api/v1/chat") and r.method == "POST"
            else None,
        )
        editor = page.locator(".composer textarea")
        cases = page.locator(".example:visible")
        select = page.get_by_role("combobox", name="Bộ đề mẫu", exact=True)
        expect(select).to_have_value("statute", timeout=3200)
        for i, (mode, numbers, parts) in enumerate(REQUIRED):
            if i:
                page.goto(site + ("/solve" if i % 2 else "/solve?overview=1"))
            expect(cases).to_have_count(8)
            expect(select).to_have_value("statute")
            if i == 0:
                expect(page.locator(".overview .recent")).to_contain_text(
                    "Bài đầu tiên"
                )
                page.evaluate("document.fonts.ready")
                last = cases.last.bounding_box()
                assert last["y"] + last["height"] <= 768
                for width in (360, 390):
                    page.set_viewport_size({"width": width, "height": 800})
                    expect(cases.locator(".sub:visible")).to_have_count(8)
                    check_width(page)
                page.set_viewport_size({"width": 1366, "height": 768})
            cases.nth(i).click()
            expect(editor).to_be_focused()
            question = editor.input_value()
            assert len(sent) == i and question.strip()
            selected = page.get_by_label("Dạng bài", exact=True).input_value()
            assert selected == ("AUTO" if i in (1, 5) else mode)
            with page.expect_response("**/api/v1/chat") as capture:
                page.locator(".send").click()
            res = capture.value
            assert res.status == 200 and res.body().rstrip().endswith(b"data: [DONE]")
            assert (
                len(sent) == i + 1
                and sent[-1]["query"] == question
                and sent[-1]["archetype_mode"] == selected
            )
            frames = [
                json.loads(s[5:])
                for s in res.text().splitlines()
                if s.startswith("data: {")
            ]
            telemetry = next(f["data"] for f in frames if f["type"] == "telemetry")
            print(
                i + 1,
                mode,
                telemetry["mode"],
                telemetry["outcome"],
                telemetry.get("answer_source"),
                "calls",
                len(calls),
            )
            assert (
                not calls
                and telemetry["outcome"] == "answer"
                and telemetry["mode"] == mode
            )
            page.wait_for_url("**/solve?review=*")
            body = page.locator(".answer-body .legal")
            expect(body).to_be_visible()
            original = body.inner_text()
            for part in parts:
                assert part.casefold() in original.casefold(), (part, original[:350])
            assert all(
                s not in original for s in ("**", "\ufffd", "BLDS2015", "BLHS2015")
            )
            if i in (1, 6):
                expect(body.locator("table")).to_be_visible()
            if i == 6:
                expect(body.locator("td").filter(has_text="400,000,000")).to_have_count(
                    2
                )
            note = page.locator(".review-note")
            assert not note.count() or "Chưa thấy liên kết" not in note.inner_text(), (
                note.inner_text()
            )
            if i == 6:
                assert "Điều 652" not in original
                expect(page.locator(".scope-line")).to_contain_text(
                    "Phép tính đã kiểm chứng"
                )
            expect(page.locator(".scope-line")).to_contain_text("Nguồn đã đối chiếu")
            warning = note.all_inner_texts()
            links = body.locator("a[href^='#cite-']")
            visited = set()
            for j in range(links.count()):
                link = links.nth(j)
                link.click()
                view = page.get_by_role("dialog")
                expect(view).to_contain_text("Bản lưu cùng lời giải")
                expect(view).to_contain_text("Đã đối chiếu văn bản chính thức")
                title = view.get_by_role("heading").first.inner_text()
                for n in numbers:
                    if f"Điều {n} ·" in title:
                        visited.add(n)
                page.keyboard.press("Escape")
                if set(numbers) == visited:
                    break
            assert set(numbers) == visited, (numbers, visited)
            page.reload()
            expect(body).to_be_visible()
            assert body.inner_text() == original
            assert note.all_inner_texts() == warning
            page.set_viewport_size({"width": 390, "height": 844})
            check_width(page)
            page.set_viewport_size({"width": 1366, "height": 768})
        page.goto(site + "/solve?overview=1")
        select.focus()
        select.press("End")
        expect(select).to_have_value("general")
        cases.nth(5).press("Enter")
        expect(editor).to_be_focused()
        assert "Điều 117" in editor.input_value()
        expect(select).to_have_value("general")
        editor.fill("Bài đang soạn")
        select.select_option("statute")
        expect(editor).to_have_value("Bài đang soạn")
        editor.fill("")
        select.select_option("general")
        cases.nth(5).click()
        assert "Điều 117" in editor.input_value()
        select.select_option("statute")
        assert "Điều 117" in editor.input_value()
        assert len(sent) == 8 and not calls and not errors, (sent, errors)
        print(
            "PASS 8 distinct example POSTs, answers, exact sources and mobile history, no worker calls, draft survives list changes"
        )
        page.context.close()
        # Keep the six scope checks independent from the eight-topic learner's rate limit.
        reviewer = client(
            browser, site, ("Review12", secrets.token_urlsafe(20)), register=True
        )
        expect(reviewer.locator(".overview")).to_be_visible()
        reviewer.on("pageerror", lambda err: errors.append(str(err)))
        reviewer.on(
            "request",
            lambda r: sent.append(r.post_data_json)
            if r.url.endswith("/api/v1/chat") and r.method == "POST"
            else None,
        )
        check_statements(reviewer, site)
        assert len(sent) == 14 and not calls and not errors
        reviewer.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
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
            exercise(browser, root)
        finally:
            browser.close()
