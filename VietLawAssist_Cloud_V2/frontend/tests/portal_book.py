"""Browser acceptance for private catalog and, separately, synthetic citations."""

import argparse
import gc
import hashlib
import re
import secrets
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from portal_audit import audit, check_width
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
from portal_sources import exports

EXPECTED = "89c1b3a598aa4243989600525a2c3f1b4f85af6139305c1792bf0095494e3cd7"
ANSWER = "Nội dung đối chứng. Nhận định minh họa đối chứng."
SOURCE = dict(source_id="textbook_2023", source_sha256="1" * 64, corpus_sha256="2" * 64)
SUMMARY = dict(**SOURCE, mode="fixture", pages=298, chapters=7, chunks=70, pending=70)
SEARCH = "**/api/v1/curriculum/search?*"


def unit(i, j):
    doc = f"GT298_CH{i:02}_P{j:03}_L001"
    return dict(
        **SOURCE,
        chunk_id=doc,
        doc_id=doc,
        chapter_number=i,
        chapter_title=f"Chủ đề minh họa {i}",
        section_title=f"Mục {i}.{j}",
        sha256="3" * 64,
        is_current_law=False,
        page_verified=False,
        spans=[dict(pdf=j + 1, printed=j)],
        review="pending",
        content="",
    )


def mock_catalog(page):
    rows = [
        dict(
            chapter_number=i,
            chapter_title=f"Chủ đề minh họa {i}",
            theory_units=[unit(i, j) for j in range(1, 11)],
            barem_sections=[],
        )
        for i in range(1, 8)
    ]
    page.route(
        "**/api/v1/curriculum/chapters",
        lambda route: route.fulfill(json=dict(chapters=rows, textbook298=SUMMARY)),
    )
    page.route(SEARCH, lambda route: route.fulfill(json=dict(results=[unit(2, 4)])))


def trace():
    row = dict(**unit(2, 4), prompt_sha256="4" * 64)
    return dict(
        **SUMMARY,
        prompted=True,
        hits=[row],
        citations=[
            dict(
                **row,
                answer_start=ANSWER.index("Nhận"),
                answer_end=len(ANSWER),
                match_type="literal",
                match_sha256=hashlib.sha256(
                    ANSWER[ANSWER.index("Nhận") :].encode()
                ).hexdigest(),
            )
        ],
    )


def mock_chat(page):
    def deliver(route):
        sid = route.request.post_data_json["session_id"]
        p = dict(session_id=sid, textbook298=trace(), answer_source="llm")
        m = dict(final_provenance=p, outcome="answer", turn_id=1, answer_source="llm")
        records = [
            dict(type="provenance", data=p),
            dict(type="answer", content=ANSWER),
            dict(type="telemetry", data=m),
        ]
        import json

        stream = (
            "".join(
                "data: " + json.dumps(r, ensure_ascii=False) + "\n\n" for r in records
            )
            + "data: [DONE]\n\n"
        )
        route.fulfill(body=stream, content_type="text/event-stream")

    page.route("**/api/v1/chat", deliver)


def exercise(b, root, book, shots):
    admin = ("CatalogAdmin", secrets.token_urlsafe(20))
    student = ("CatalogGuest", secrets.token_urlsafe(20))
    with local_server(
        root,
        Backing(),
        admin,
        student_web=True,
        loop="asyncio:SelectorEventLoop",
        textbook298=book,
    ) as site:
        p = client(b, site, student, register=True)
        expect(p.locator(".overview")).to_be_visible()
        posts, errors = [], []
        p.on(
            "request",
            lambda r: posts.append(1)
            if r.method == "POST" and r.url.endswith("/api/v1/chat")
            else None,
        )
        p.on("pageerror", lambda e: errors.append(e.name))
        if book is None:
            mock_catalog(p)
        started = time.monotonic()
        with p.expect_response(
            "**/api/v1/curriculum/chapters", timeout=15000
        ) as response:
            p.locator(".quick-tools button").filter(has_text="Giáo trình").click()
        assert response.value.status == 200
        data = response.value.json()
        chapters = data["chapters"]
        items = [u for c in chapters for u in c["theory_units"]]
        assert len(chapters) == 7 and all(not u.get("content") for u in items)
        if book is not None:
            assert data["textbook298"]["mode"] == "catalog"
            guest = b.new_context(ignore_https_errors=True)
            assert guest.request.get(site + "/api/v1/curriculum/chapters").status == 401
            guest.close()
            assert p.request.get(site + "/api/v1/admin/overview").status == 403
        buttons = p.locator(".book-chapters button")
        expect(buttons).to_have_count(7)
        card = p.locator(".book-card")
        expect(card).to_be_visible()
        print(
            "catalog",
            len(items),
            "items",
            len(response.value.body()),
            "bytes, open ms",
            round((time.monotonic() - started) * 1000),
            flush=True,
        )
        for i in range(7):
            buttons.nth(i).click()
            expect(card).to_contain_text(
                "Đầu sách" if i == 0 and book is not None else "Chương " + str(i + 1)
            )
            assert 0 < p.locator(".book-list button").count() <= 8
        buttons.first.click()
        if p.get_by_role("button", name="Các mục sau").count():
            p.get_by_role("button", name="Các mục sau").click()
            p.get_by_role("button", name="Các mục trước").click()
        p.locator(".book-reader h1").scroll_into_view_if_needed()
        check_width(p)
        audit(p, "book desktop")
        if shots:
            p.screenshot(path=shots / "catalog.png")
        p.set_viewport_size({"width": 390, "height": 844})
        p.emulate_media(color_scheme="dark")
        box = p.get_by_label("Tìm giáo trình")
        box.fill("cố ý gián tiếp")
        with p.expect_response(SEARCH) as results:
            box.press("Enter")
        assert parse_qs(urlsplit(results.value.url).query)["source"] == [
            "textbook_2023"
        ]
        rows = results.value.json()["results"]
        assert rows and all(not u.get("content") for u in rows)
        expect(card).to_contain_text(rows[0]["section_title"])
        expect(card).to_contain_text("PDF " + str(rows[0]["spans"][0]["pdf"]))
        expect(card.locator("a")).to_have_count(0)
        check_width(p)
        audit(p, "book search mobile")
        if shots:
            p.screenshot(path=shots / "search.png")
        p.locator(".book-list button").first.click()
        expect(card).to_be_in_viewport()
        check_width(p)
        card.get_by_role("button", name="Hỏi về mục này").click()
        editor = p.locator(".composer textarea")
        expect(editor).to_have_value(re.compile("cố ý gián tiếp"))
        assert not posts and not errors
        if book is None:
            mock_chat(p)
            p.locator(".send").click()
            link = p.locator(".answer-body a[href^='#cite-']")
            expect(link).to_have_count(1)
            link.click()
            panel = p.get_by_role("dialog")
            expect(panel).to_contain_text("Trang in 4 · PDF 5")
            expect(panel.locator("mark")).to_have_text("Nhận định minh họa đối chứng.")
            expect(panel).to_contain_text("Trang chưa xác minh")
            check_width(p)
            if shots:
                p.screenshot(path=shots / "fixture-drawer.png")
            panel.get_by_role("button", name="Về nhận định").click()
            expect(link).to_be_focused()
            p.locator(".book-reference .backrefs button").click()
            expect(link).to_be_focused()
            exports(p, ["Nhận định minh họa", "Trang chưa xác minh"])
            assert len(posts) == 1 and not errors
            print("PASS synthetic source, focus, two-way and DOCX/PDF")

            # Replay only synthetic browser fixtures. Neither text nor mock identities
            # are read from the production Portal.
            def stored(route):
                row = dict(
                    query="Thử nguồn",
                    answer=ANSWER,
                    mode="GENERAL_THEORY",
                    telemetry=dict(turn_id=1, outcome="answer", answer_source="llm"),
                    provenance=dict(textbook298=trace()),
                )
                route.fulfill(
                    json=dict(
                        id=42,
                        session_id="sess_" + "5" * 64,
                        title="Kiểm tra",
                        last_turn_id=1,
                        turns=[row],
                    )
                )

            p.route("**/api/v1/conversations/42", stored)
            p.goto(site + "/solve?review=42")
            expect(link).to_have_count(1)
            expect(p.locator(".book-reference")).to_contain_text("Trang in 4")
            p.reload()
            expect(link).to_have_count(1)
            assert len(posts) == 1 and not errors
            print("PASS synthetic saved source after reload, no duplicate POST")
        p.context.close()
        # Only the student client above has mocked the catalog. The second
        # browser sees the real Admin API with or without the 2023 database.
        staff = client(b, site, admin)
        overview = staff.request.get(site + "/api/v1/admin/overview").json()
        assert staff.request.get(site + "/api/v1/conversations").status == 403
        metric = staff.locator(".measurements div").filter(
            has_text="Đoạn học liệu trong kho cơ sở"
        )
        expect(metric.locator("dd")).to_have_text(str(overview["stats"]["textbooks"]))
        source = staff.get_by_role("region", name="Nguồn giáo trình")
        staff.get_by_role("link", name="Giáo trình", exact=True).click()
        expect(source).to_be_in_viewport()
        expect(staff.locator(".study-list")).to_contain_text("Đã tích hợp")
        expect(staff.locator(".study-list")).not_to_contain_text("Đang chạy")
        if book is not None:
            assert overview["textbook298"]["mode"] == "catalog"
            for text in (
                "7 chương",
                "298 trang",
                "1.348 đoạn",
                "1.323 chờ rà",
                "Chưa bật giáo trình cho AI",
            ):
                expect(source).to_contain_text(text)
            source.locator("summary").click()
            expect(source).to_contain_text(EXPECTED)
        else:
            assert "textbook298" not in overview
            expect(source).to_contain_text(
                "Máy chủ chưa báo cáo trạng thái giáo trình 2023"
            )
            expect(source).not_to_contain_text("Chưa bật")
        check_width(staff)
        audit(staff, "catalog admin" if book else "legacy admin")
        if shots:
            staff.screenshot(path=shots / "staff.png")
        staff.set_viewport_size({"width": 390, "height": 844})
        staff.emulate_media(color_scheme="dark")
        check_width(staff)
        audit(staff, "admin dark mobile")
        if not book:
            # Synthetic shared report, with one exact match and one tampered
            # hash. Never inspect any real student's question or answer.
            report = dict(
                id=1,
                created_at="2026-12-13T12:00:00Z",
                message="Mẫu tự soạn",
                query="Câu mẫu",
                answer=ANSWER,
                textbook298=trace(),
            )
            invalid = trace()
            invalid["citations"][0]["match_sha256"] = "0" * 64

            def simulate(route):
                route.fulfill(
                    json=dict(
                        overview,
                        textbook298=dict(SUMMARY, pending=71),
                        reports=[
                            report,
                            dict(report, id=2, textbook298=invalid),
                            dict(
                                id=3,
                                created_at=report["created_at"],
                                message="Không kèm bài",
                            ),
                        ],
                    )
                )

            staff.route("**/api/v1/admin/overview", simulate)
            staff.get_by_role("button", name="Làm mới").click()
            expect(source).to_contain_text("Chưa thể xác nhận số liệu")
            expect(source).not_to_contain_text("71 chờ rà")
            reports = staff.locator(".report")
            expect(reports).to_have_count(3)
            for i in range(3):
                reports.nth(i).locator("summary").click()
            expect(reports.first).to_contain_text(
                "Đầu vào mô hình có 1 đoạn kèm mã đối chiếu"
            )
            expect(reports.first).to_contain_text("1 trích dẫn khớp")
            expect(reports.first).to_contain_text("Trang in 4 · PDF 5")
            expect(reports.first).to_contain_text("Chưa xác minh trang")
            expect(reports.nth(1)).to_contain_text("0 trích dẫn khớp")
            expect(reports.nth(1)).not_to_contain_text("Trang in")
            expect(reports.last).to_contain_text("Không chia sẻ nội dung bài")
            expect(reports.last).not_to_contain_text("Câu mẫu")
            check_width(staff)
            audit(staff, "synthetic reports")
        staff.context.close()
        print("PASS admin source separation and permissions")
        print(
            "PASS",
            "real catalog" if book is not None else "fixture",
            "seven chapters, mobile search, draft only",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    parser.add_argument("--book", type=Path)
    parser.add_argument("--shots", type=Path)
    args = parser.parse_args()
    engine = args.engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    book = None
    if args.book:
        assert hashlib.sha256(args.book.read_bytes()).hexdigest() == EXPECTED
        from VietLawAssist_Cloud_V2.backend.textbook298 import Textbook298

        book = Textbook298.open(args.book, enabled=True)
    if args.shots:
        args.shots.mkdir(exist_ok=True, parents=True)
    with (
        tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder,
        sync_playwright() as pw,
    ):
        root = Path(folder)
        prepare(root, engine)
        browser = launch(pw)
        try:
            exercise(browser, root, book, args.shots)
        finally:
            browser.close()
            gc.collect()
    if args.book:
        assert hashlib.sha256(args.book.read_bytes()).hexdigest() == EXPECTED
