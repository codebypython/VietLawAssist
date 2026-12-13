"""Round-trip claim links against a local Portal, real RAG and a stub text generator.

Pass an engine checkout and a read-only development corpus. The generator exercises
rendering and provenance. No deployed service, GPU, real accounts or exam data.
"""

import argparse
import secrets
import shutil
import sys
import tempfile
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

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
from pypdf import PdfReader

QUESTION = (
    "Hãy giải thích điểm a khoản 1 Điều 651 và khoản 2 Điều 651 Bộ luật Dân sự 2015."
)
ANSWER = (
    "Theo điểm a khoản 1 Điều 651 Bộ luật Dân sự 2015, con đẻ thuộc hàng thừa kế thứ nhất. "
    "Theo khoản 2 Điều 651 Bộ luật Dân sự 2015, những người thừa kế cùng hàng được hưởng phần di sản bằng nhau."
)


async def generate(_):
    yield ANSWER


def review(page, *, changed=False, offline=False):
    links = page.locator(".answer-body a[href^='#cite-']")
    back = page.locator(".backrefs button")
    expect(links).to_have_count(2)
    expect(back).to_have_count(2)
    dialog = page.get_by_role("dialog")
    for i, quote in enumerate(
        ["a) Hàng thừa kế thứ nhất", "2. Những người thừa kế cùng hàng"]
    ):
        links.nth(i).click()
        expect(dialog).to_contain_text("Bản lưu cùng lời giải")
        expect(dialog.locator("blockquote")).to_contain_text(quote)
        expect(dialog.locator("mark").first).to_contain_text(quote)
        if changed:
            expect(dialog.get_by_role("alert")).to_contain_text(
                "Văn bản trong kho đã thay đổi"
            )
            dialog.locator("summary").click()
            expect(dialog.locator("details")).to_contain_text("Bản thay đổi mô phỏng")
        elif offline:
            expect(dialog.get_by_role("button", name="Thử lại")).to_be_visible()
        else:
            expect(dialog.get_by_text("Đang tải…", exact=True)).to_have_count(0)
            expect(dialog.get_by_role("alert")).to_have_count(0)
        check_width(page)
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        back.nth(i).click()
        expect(links.nth(i)).to_be_focused()
    check_width(page)


def exports(page, checks=None):
    with page.expect_download() as result:
        page.get_by_role("button", name="Tải Word").click()
    with ZipFile(result.value.path()) as doc:
        body = doc.read("word/document.xml").decode("utf-8")
    page.evaluate(
        "window.sentToPrinter=false;window.print=()=>window.sentToPrinter=true"
    )
    page.get_by_role("button", name="In hoặc lưu PDF").click()
    page.wait_for_function("window.sentToPrinter")
    pdf = PdfReader(BytesIO(page.pdf(prefer_css_page_size=True)))
    printable = " ".join(" ".join(p.extract_text() for p in pdf.pages).split())
    for expected in checks or [
        "Hàng thừa kế thứ nhất",
        "được hưởng phần di sản bằng nhau",
        "Câu trả lời có thể chưa chính xác",
    ]:
        assert expected in body, ("Word", expected)
        assert expected in printable, ("PDF", expected)
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")


def archived_origins(page):
    """Replay snapshots for servers with and without model-first metadata."""
    path = "**/api/v1/conversations/*"
    expected = [
        ("llm", False, None, "Mô hình soạn lời giải"),
        ("llm_repaired", False, None, "Mô hình soạn và hiệu chỉnh lời giải"),
        ("evidence_rule", True, "rejected", "Bản nháp của mô hình không qua kiểm tra."),
        ("symbolic", True, "timeout", "Mô hình phản hồi quá thời gian cho phép."),
    ]

    def fixture(route):
        response = route.fetch()
        data = response.json()
        row = data["turns"][-1]
        meta = row["telemetry"]
        final = meta["final_provenance"]
        meta.update(raw_llm_used=reason != "timeout", outcome="answer")
        for target in (meta, final):
            target.update(
                answer_source=source,
                model_fallback=fallback,
                model_attempted=True,
                model_fallback_reason=reason,
            )
        route.fulfill(response=response, json=data)

    page.route(path, fixture)
    try:
        for source, fallback, reason, label in expected:
            page.reload()
            origin = page.locator(".answer-origin")
            expect(origin).to_contain_text(label)
            if fallback:
                expect(origin).to_contain_text("Dự phòng từ bộ giải theo quy tắc")
                expect(origin).not_to_contain_text("Mô hình soạn")
            details = page.locator("details.technical")
            details.locator("summary").click()
            expect(details).to_contain_text("Đã gửi")
            check_width(page)
            if source in ("llm", "evidence_rule"):
                exports(page, [label, "Điều 651"])
        print(
            "PASS simulated authorship, draft rejection and timeout on mobile, Word and PDF"
        )
    finally:
        page.unroute(path, fixture)
        page.reload()


def archived_requested_articles(page):
    """Compare an explicitly requested location with a different retrieved article."""
    path = "**/api/v1/conversations/*"
    mismatch = True
    calls = []

    def fixture(route):
        response = route.fetch()
        data = response.json()
        row = data["turns"][-1]
        row["query"] = (
            "Minh hỏi về khoản 1 Điều 119 BLDS 2015."
            if mismatch
            else "Đối chiếu các Điều 119 và 129 BLDS 2015."
        )
        row["answer"] = (
            "Theo Điều 129 BLDS 2015."
            if mismatch
            else "Theo các Điều 119, 129 BLDS 2015."
        )
        hits = [
            {
                "article_id": f"BLDS2015_D{n}",
                "law_code": "BLDS2015",
                "article_number": n,
                "doc_type": "article",
                "law_name": "Bộ luật Dân sự 2015",
                "verification_status": "verified_official",
                "verification_source": "https://vbpl.vn/",
                "effective_date": "2017-01-01",
                "as_of_status": "active_in_snapshot",
                "is_active": True,
                "content": f"1. Đoạn lưu mô phỏng của Điều {n}.",
            }
            for n in (129, 119)
        ]
        row["warnings"] = []
        row["telemetry"] = {
            "outcome": "answer",
            "mode": "TRUE_FALSE",
            "answer_source": "llm",
            "final_provenance": {
                "as_of": "2026-12-13",
                "statutory_hits": hits,
                "verified_parts": {"source_ids": [h["article_id"] for h in hits]},
            },
        }
        route.fulfill(response=response, json=data)

    def observe(r):
        if r.method == "POST" or "/corpus/lookup" in r.url:
            calls.append(r)

    page.on("request", observe)
    page.route(path, fixture)
    try:
        page.reload()
        note = page.locator(".review-note")
        expect(note).to_contain_text("Chưa thấy liên kết")
        expect(note).to_contain_text("Khoản 1 điều 119 BLDS 2015")
        expect(page.locator(".scope-line")).not_to_contain_text("Nguồn đã đối chiếu")
        expect(page.locator(".answer-body")).to_contain_text("Điều 129")
        assert not calls
        note.get_by_role("button", name="Khoản 1 điều 119 BLDS 2015").click()
        drawer = page.get_by_role("dialog")
        expect(drawer.locator("mark").first).to_contain_text("Giao dịch dân sự")
        assert len(calls) == 1 and calls[0].method == "GET"
        assert "Minh" not in calls[0].url
        page.keyboard.press("Escape")
        expect(note).to_be_visible()
        check_width(page)
        exports(
            page,
            [
                "Câu trả lời có thể chưa chính xác",
                "Khoản 1 điều 119 BLDS 2015",
                "Điều 129",
            ],
        )
        mismatch = False
        page.reload()
        anchors = page.locator(".answer-body a[href^='#cite-']")
        expect(anchors).to_have_count(2)
        expect(note).to_have_count(0)
        for i, n in enumerate((119, 129)):
            link = anchors.nth(i)
            expect(link).to_contain_text(f"Điều {n}")
            link.click()
            expect(drawer).to_contain_text(f"Đoạn lưu mô phỏng của Điều {n}")
            page.keyboard.press("Escape")
            page.locator(".reference").filter(has_text=f"Điều {n}").get_by_role(
                "button", name="Về nhận định 1"
            ).click()
            expect(link).to_be_focused()
        assert len(calls) == 1
        print(
            "PASS mismatched law, minimal GET, warning in PDF and DOCX, grouped forward and return links"
        )
    finally:
        page.unroute(path, fixture)
        page.remove_listener("request", observe)


def archived_clauses(page):
    """Exercise synthetic historical payloads without mutating the server or its corpus."""
    path = "**/api/v1/conversations/*"
    article = {
        "article_id": "BLDS2015_D651",
        "article_number": 651,
        "law_code": "BLDS2015",
        "doc_type": "article",
        "law_name": "Bộ luật Dân sự 2015",
        "verification_status": "verified_official",
        "verification_source": "https://vbpl.vn/",
        "effective_date": "2017-01-01",
        "as_of_status": "active_in_snapshot",
        "is_active": True,
        "content": "1. Trích đoạn mô phỏng thứ nhất.\n2. Trích đoạn mô phỏng thứ hai.",
    }
    conflict = False
    point_missing = True

    def fixture(route):
        res = route.fetch()
        data = res.json()
        row = data["turns"][-1]
        # This fixture exercises clauses, while the real question also names point a.
        # Keep both cases so that an omitted point cannot look verified.
        if not point_missing:
            row["query"] = "Đối chiếu khoản 1 và khoản 2 Điều 651 BLDS."
        row["answer"] = "Theo các khoản 2 và 1 Điều 651 BLDS."
        row["warnings"] = []
        row["telemetry"] = {
            "outcome": "answer",
            "mode": "FREE_CHAT",
            "answer_source": "llm",
            "warnings": ["Kiểm tra điều kiện giả định trong đề."],
            "guardrail": {
                "audit_target": "final_answer",
                "citations": [
                    {
                        "verified": True,
                        "article_id": article["article_id"],
                        "clause_number": 1,
                    }
                ],
            },
            "final_provenance": {
                "as_of": "2026-12-13",
                "statutory_hits": [article],
                "expanded_evidence": [
                    dict(article, is_active=False, effective_date="2030-01-01")
                ]
                if conflict
                else [],
                "verified_parts": {"source_ids": [article["article_id"]]},
            },
        }
        route.fulfill(response=res, json=data)

    page.route(path, fixture)
    try:
        page.reload()
        note = page.locator(".review-note")
        expect(note).to_contain_text("Chưa thấy liên kết")
        expect(page.locator(".scope-line")).not_to_contain_text("Nguồn đã đối chiếu")
        point_missing = False
        page.reload()
        expect(note).to_contain_text("Chưa đối chiếu đủ từng khoản")
        expect(note).to_contain_text("Kiểm tra điều kiện giả định trong đề.")
        expect(page.locator(".scope-line")).to_contain_text("ở cấp điều luật")
        links = page.locator(".answer-body a[href^='#cite-']")
        expect(links).to_have_count(2)
        for i, clause in enumerate([2, 1]):
            expect(links.nth(i)).to_contain_text(f"khoản {clause}")
            links.nth(i).click()
            expect(page.get_by_role("dialog").locator("mark").first).to_contain_text(
                f"{clause}. Trích đoạn"
            )
            page.keyboard.press("Escape")
            page.get_by_role("button", name=f"Về nhận định {i + 1}").click()
            expect(links.nth(i)).to_be_focused()
        conflict = True
        page.reload()
        expect(note).to_contain_text("nhiều phiên bản")
        expect(page.locator(".document-body")).not_to_contain_text("Còn hiệu lực")
        expect(page.locator(".document-body")).not_to_contain_text("Nguồn đã đối chiếu")
        links.first.click()
        dialog = page.get_by_role("dialog")
        expect(dialog).to_contain_text("nhiều phiên bản")
        expect(dialog).not_to_contain_text("Đã đối chiếu văn bản chính thức")
        expect(dialog).not_to_contain_text("Còn hiệu lực")
        page.keyboard.press("Escape")
        check_width(page)
        print(
            "PASS simulated stored clause groups, conflicting dates, warnings, backrefs and drawer"
        )
    finally:
        page.unroute(path, fixture)


def model_labels(browser, root):
    """Use the official corpus and a synthetic model callback. No live inference."""
    student = ("TestLabel", secrets.token_urlsafe(22))
    with local_server(
        root, Backing(), ("AdminTest", secrets.token_urlsafe(22)), generate=generate
    ) as origin:
        page = client(browser, origin, student, register=True)
        page.get_by_role("button", name="Giải đề mới").click()
        page.locator(".composer textarea").fill(QUESTION)
        page.locator(".send").click()
        page.wait_for_url("**/solve?review=*")
        expect(page.locator(".answer-body")).to_contain_text(
            "con đẻ thuộc hàng thừa kế"
        )
        expect(page.locator(".scope-line")).to_contain_text("Nguồn đã đối chiếu")
        expect(page.locator(".answer-origin")).to_have_text("Mô hình soạn lời giải")
        page.set_viewport_size({"width": 390, "height": 844})
        page.reload()
        expect(page.locator(".answer-origin")).to_have_text("Mô hình soạn lời giải")
        archived_origins(page)
        page.context.close()


def exercise(browser, root, *, verified=False):
    """Verify link navigation on the chosen corpus without changing source trust."""
    student = ("TestLaw01", secrets.token_urlsafe(22))
    admin = ("AdminTest", secrets.token_urlsafe(22))
    store = Backing()
    with local_server(
        root,
        store,
        admin,
        generate=generate,
        loop="asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto",
    ) as origin:
        page = client(browser, origin, student, register=True)
        page.get_by_role("button", name="Giải đề mới").click()
        page.locator(".composer textarea").fill(QUESTION)
        page.locator(".send").click()
        page.wait_for_url("**/solve?review=*")
        expect(page.locator(".answer-body")).to_contain_text(
            "con đẻ thuộc hàng thừa kế"
        )
        expect(page.locator(".review-note")).to_contain_text(
            "Câu trả lời có thể chưa chính xác"
        )
        scope = page.locator(".scope-line")
        if verified:
            expect(scope).to_contain_text("Nguồn đã đối chiếu ở cấp trích dẫn")
            expect(scope).to_contain_text("Kết luận cần xem xét")
        else:
            expect(scope).not_to_contain_text("Nguồn đã đối chiếu")
        review(page)
        expect(page.locator(".answer-origin")).to_have_text("Mô hình soạn lời giải")
        print(
            "PASS point and clause, exact return focus and caution",
            "verified citation" if verified else "unverified article",
        )
        page.context.close()
    with local_server(
        root,
        store,
        admin,
        generate=generate,
        loop="asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto",
    ) as origin:
        page = client(browser, origin, student, mobile=True)
        page.locator(".recent button").first.click()
        review(page)
        exports(page)
        print(
            "PASS reload after service restart, mobile, DOCX + PDF quotes and warning"
        )
        path = "**/api/v1/corpus/articles/*"

        def change(route):
            result = route.fetch()
            data = result.json()
            data["content"] = "Bản thay đổi mô phỏng"
            route.fulfill(response=result, json=data)

        page.route(path, change)
        review(page, changed=True)
        page.unroute(path)
        page.route(path, lambda r: r.fulfill(status=503, json={"detail": "Offline"}))
        review(page, offline=True)
        print(
            "PASS new content and unavailable article lookup preserve original excerpt"
        )
        page.unroute(path)
        if verified:
            archived_requested_articles(page)
        archived_clauses(page)
        page.context.close()


def run_solvers(browser, root, *, official=False, model_first=False):
    # Legacy engines bypass the generator. In campus mode verify one failed
    # attempt per answer, the fallback label and the original solver output.
    prompts = [
        "Phân tích giả định, quy định và chế tài của quy phạm về nghĩa vụ trả nợ khi vay tiền ở khoản 1 Điều 466 Bộ luật Dân sự. Giả sử khoản vay không có lãi.",
        "Ông An chết không để lại di chúc, có tài sản riêng 600 triệu đồng và nợ riêng 60 triệu đồng. Hàng thừa kế thứ nhất chỉ có hai con đã thành niên, đều đủ điều kiện nhận di sản. Hãy chia thừa kế theo pháp luật.",
        "A sinh ngày 01/02/2010. Ngày 01/03/2025, A thực hiện hành vi giả định được đối chiếu theo khoản 1 Điều 173 BLHS, mức cao nhất của khung hình phạt là 3 năm tù. Hãy phân loại tội phạm và xét điều kiện tuổi chịu trách nhiệm hình sự.",
    ]
    calls = []

    async def no_model(_):
        calls.append(True)
        if model_first:
            raise ConnectionError("Simulated model outage")
        raise AssertionError("The local evidence fixture requires no model")
        yield ""

    with local_server(
        root,
        Backing(),
        ("LocalAdmin", secrets.token_urlsafe(18)),
        generate=no_model,
        loop="asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto",
    ) as origin:
        p = client(
            browser, origin, ("LocalCase", secrets.token_urlsafe(21)), register=True
        )
        expect(p.locator(".overview")).to_be_visible()
        for i, query in enumerate(prompts):
            if official and i == 0:
                # 466 is present in this corpus and requires a model for the applied question.
                continue
            p.goto(origin + "/solve")
            p.locator(".composer textarea").fill(query)
            p.locator(".send").click()
            p.wait_for_url("**/solve?review=*")
            body = p.locator(".answer-body .legal")
            expect(body).to_be_visible()
            old = body.inner_text()
            if model_first:
                assert len(calls) == i, (i, len(calls))
                expect(p.locator(".answer-origin")).to_contain_text("Dự phòng")
            if i > 0:
                expect(p.locator(".sources blockquote").first).to_be_visible()
                assert "**" not in p.locator(".sources").inner_text(), (
                    "Raw Markdown in source list"
                )
            assert "ABSTAIN_" not in old and "�" not in old and "BLDS2015" not in old
            if i == 0:
                assert "466" in old and "Chưa đủ căn cứ" in old, old[:90]
            elif i == 1:
                assert "540,000,000" in old, old[:120]
                expect(
                    body.locator("td").get_by_text("270,000,000", exact=True)
                ).to_have_count(2)
                expect(p.locator(".scope-line")).to_contain_text(
                    "Phép tính đã kiểm chứng"
                )
            else:
                assert (
                    "ít nghiêm trọng" in old and "không đáp ứng điều kiện tuổi" in old
                )
                for number in [9, 12, 173]:
                    assert "Điều " + str(number) in old
                target = body.get_by_role("paragraph").filter(has_text="Căn cứ").last
                if official:
                    target.locator("a[href^='#cite-']").first.click()
                    dialog = p.get_by_role("dialog")
                    expect(dialog).to_contain_text("Điều 9")
                    expect(dialog.locator("a.inline-source")).to_have_attribute(
                        "href",
                        "https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/9/135-vbhn-vpqh.pdf#page=5",
                    )
                    p.keyboard.press("Escape")
                    expect(p.locator(".scope-line")).to_contain_text(
                        "Nguồn đã đối chiếu"
                    )
                link = target.locator("a[href^='#cite-']").nth(1)
                link.click()
                dialog = p.get_by_role("dialog")
                expect(dialog).to_contain_text("Điều 12")
                expect(dialog.locator("mark").first).to_contain_text(
                    "2. Người từ đủ 14 tuổi"
                )
                p.keyboard.press("Escape")
            check_width(p)
            p.reload()
            expect(body).to_be_visible()
            assert body.inner_text() == old, "Displayed answer changed after reload"
            if model_first:
                assert len(calls) == i
                expect(p.locator(".answer-origin")).to_contain_text("Dự phòng")
            if i > 0:
                expect(p.locator(".sources blockquote").first).to_be_visible()
                assert "**" not in p.locator(".sources").inner_text()
                if official and i == 2:
                    with p.expect_download() as result:
                        p.get_by_role("button", name="Tải Word").click()
                    with ZipFile(result.value.path()) as doc:
                        text = doc.read("word/document.xml").decode()
                        assert "**" not in text and "Điều 12" in text
                    p.evaluate("window.print=()=>window.sentToPrinter=true")
                    p.get_by_role("button", name="In hoặc lưu PDF").click()
                    p.wait_for_function("window.sentToPrinter")
                    pdf = PdfReader(BytesIO(p.pdf(prefer_css_page_size=True)))
                    text = " ".join(
                        " ".join(pg.extract_text() for pg in pdf.pages).split()
                    )
                    assert "**" not in text and "Điều 12" in text
                    p.evaluate("window.dispatchEvent(new Event('afterprint'))")
                    print("PASS no raw emphasis in saved source list, PDF or DOCX")
            p.set_viewport_size({"width": 390, "height": 844})
            p.emulate_media(color_scheme="dark")
            check_width(p)
            p.set_viewport_size({"width": 1366, "height": 768})
            p.emulate_media(color_scheme="light")
            print("PASS non-generative development case", i + 6, "saved and reopened")
        if official:
            # The older development database has no Article 119. Require the
            # real lookup and highlighted paragraph on the complete test corpus.
            p.set_viewport_size({"width": 390, "height": 844})
            archived_requested_articles(p)
        assert len(calls) == (2 if model_first else 0), len(calls)
        p.context.close()


def check_loan_followup(browser, root, *, legacy=False, model_first=False):
    """Keep the estate and debt from the first turn, then add only the missing fact."""
    query = "Bà Hoa mất không có di chúc, để lại 500 triệu đồng tài sản riêng, khoản nợ 50 triệu đồng. Hàng thừa kế thứ nhất chỉ có hai con đã thành niên đủ điều kiện hưởng. Hãy chia thừa kế theo pháp luật."
    student = ("DebtCase", secrets.token_urlsafe(22))
    admin = ("CaseAdmin", secrets.token_urlsafe(22))
    backing = Backing()
    calls = []

    async def offline(_):
        calls.append(True)
        if model_first:
            raise ConnectionError("Simulated model outage")
        raise AssertionError("Arithmetic case called LLM")
        yield ""

    with local_server(
        root,
        backing,
        admin,
        generate=offline,
        loop="asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto",
    ) as origin:
        page = client(browser, origin, student, register=True)
        page.get_by_role("button", name="Giải đề mới").click()
        draft = page.locator(".composer textarea")
        draft.fill(query)
        page.locator(".send").click()
        page.wait_for_url("**/solve?review=*")
        answer = page.locator(".answer-body .legal")
        expect(answer).to_have_count(1)
        print("FIRST", answer.inner_text()[:235])
        assert not calls, "Missing debt ownership must request clarification first"
        expect(answer).to_contain_text("nợ")
        expect(answer).not_to_contain_text("số tiền")
        page.reload()
        page.get_by_role("button", name="Bổ sung dữ kiện").click()
        expect(draft).to_be_focused()
        draft.fill("Khoản nợ này là nợ riêng của bà Hoa.")
        page.locator(".send").click()
        expect(answer).to_have_count(2)
        print("SECOND", answer.last.inner_text()[:235])
        if model_first:
            assert len(calls) == 1, len(calls)
            expect(
                page.locator(".turn").last.locator(".answer-origin")
            ).to_contain_text("Dự phòng")
        expect(answer.last).to_contain_text("450,000,000")
        expect(
            answer.last.locator("td").get_by_text("225,000,000", exact=True)
        ).to_have_count(2)
        proof = page.locator(".turn").last.locator(".proof")
        expect(proof).to_contain_text("Người con 1")
        expect(proof).not_to_contain_text("unnamed_child", timeout=1000)
        expect(
            proof.locator("td").get_by_text("225,000,000", exact=True)
        ).to_have_count(2)
        # Before the representation fix, even this two-child case cited 652
        # without giving the source. Its export must retain that warning.
        stored = answer.all_inner_texts()
        if legacy:
            assert "Điều 652" in stored[-1]
        else:
            assert "Điều 652" not in stored[-1]
            for n in [612, 615, 650, 651, 658, 660]:
                assert f"Điều {n}" in stored[-1]
        status = page.locator(".turn").last.locator(".scope-line")
        expect(status).to_contain_text("Phép tính đã kiểm chứng")
        if legacy:
            expect(status).not_to_contain_text("Nguồn đã đối chiếu")
        else:
            expect(status).to_contain_text("Nguồn đã đối chiếu")
        scope = status.locator("span").all_inner_texts()
        check_width(page)
        page.context.close()
    with local_server(
        root,
        backing,
        admin,
        generate=offline,
        loop="asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto",
    ) as origin:
        page = client(browser, origin, student, mobile=True)
        page.locator(".recent button").first.click()
        answer = page.locator(".answer-body .legal")
        expect(answer).to_have_count(2)
        assert answer.all_inner_texts() == stored
        expect(page.locator(".turn").last.locator(".scope-line span")).to_have_text(
            scope
        )
        proof = page.locator(".turn").last.locator(".proof")
        expect(proof).not_to_contain_text("unnamed_child")
        expect(proof).to_contain_text("Người con 2")
        with page.expect_download() as docx:
            page.get_by_role("button", name="Tải Word").last.click()
        with ZipFile(docx.value.path()) as doc:
            word = doc.read("word/document.xml").decode("utf-8")
        page.evaluate(
            "window.sentToPrinter=false;window.print=()=>window.sentToPrinter=true"
        )
        page.get_by_role("button", name="In hoặc lưu PDF").last.click()
        page.wait_for_function("window.sentToPrinter")
        pdf = PdfReader(BytesIO(page.pdf(prefer_css_page_size=True)))
        paper = " ".join(" ".join(pg.extract_text() for pg in pdf.pages).split())
        for text in [word, paper]:
            assert "unnamed_child" not in text
            assert (
                "225,000,000" in text
                and "Người con 1" in text
                and "Người con 2" in text
            )
            assert "Phép tính đã kiểm chứng" in text
            assert "Kết luận cần xem xét" in text
            if legacy:
                assert "Câu trả lời có thể chưa chính xác" in text
            else:
                assert "Nguồn đã đối chiếu" in text
                assert "Điều 651" in text and "Điều 652" not in text
                assert "Chỉ kiểm chứng được phép tính" not in text
        page.evaluate("window.dispatchEvent(new Event('afterprint'))")
        assert len(calls) == (1 if model_first else 0), len(calls)
        if model_first:
            expect(
                page.locator(".turn").last.locator(".answer-origin")
            ).to_contain_text("Dự phòng")
        check_width(page)
        print(
            "PASS two-turn debt clarification without repeating amounts, HTTPS restart and mobile"
        )
        page.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-labels", action="store_true")
    parser.add_argument(
        "--verified-links",
        action="store_true",
        help="Check two-way links using an officially verified Article 651 instead of a curated development article.",
    )
    parser.add_argument(
        "--legacy-652",
        action="store_true",
        help="With --check-followup, require the warning for pre-fix answers citing Article 652.",
    )
    parser.add_argument(
        "--check-followup",
        action="store_true",
        help="Check the two-turn inheritance example on the patched engine and the 714-article corpus.",
    )
    parser.add_argument(
        "--official-cases",
        action="store_true",
        help="Check model-free cases with official articles, including the signed BLHS source at page 5.",
    )
    parser.add_argument(
        "--development-cases",
        action="store_true",
        help="Also check the local development corpus with missing article 466, inheritance and criminal age.",
    )
    parser.add_argument("--engine-root", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument(
        "--model-first",
        action="store_true",
        help="Check the outage path for the campus model-first configuration.",
    )
    args = parser.parse_args()
    if args.model_first and (
        args.official_cases == args.check_followup
        or args.model_labels
        or args.legacy_652
    ):
        parser.error("Choose --official-cases or --check-followup with --model-first")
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
            if args.model_labels:
                model_labels(browser, root)
            elif args.check_followup:
                check_loan_followup(
                    browser, root, legacy=args.legacy_652, model_first=args.model_first
                )
            elif args.official_cases:
                run_solvers(browser, root, official=True, model_first=args.model_first)
            else:
                exercise(browser, root, verified=args.verified_links)
                if args.development_cases:
                    run_solvers(browser, root)
        finally:
            browser.close()
            # Windows requires outstanding SQLite handles to be released before cleanup.
            import gc

            gc.collect()
