"""Browser verification of a staged V3 response and same-key retry over local HTTPS."""

import argparse
import asyncio
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from starlette.requests import Request
from starlette.responses import StreamingResponse

from portal_e2e import FRONT, Backing, client, expect, launch, local_server, prepare, sync_playwright


def frame(body):
    return "data: " + json.dumps(body, ensure_ascii=False) + "\n\n"


def check(browser, root):
    posts = []

    def chat_fixture(app):
        async def wrapped(scope, receive, send):
            if scope.get("method") != "POST" or scope.get("path") != "/api/v1/chat":
                return await app(scope, receive, send)
            body = await Request(scope, receive).json()
            posts.append(body)
            first = len(posts) == 1
            request_id = body["request_id"]
            provenance = {
                "session_id": body["session_id"],
                "request_id": request_id,
                "mode": "CIVIL_INHERIT",
                "interpretation": {
                    "mode": "CIVIL_INHERIT",
                    "intent": "Xác định di sản ròng",
                    "facts": {"separate_assets_vnd": 0},
                    "assumptions": ["Các dữ kiện khác cần đối chiếu."],
                },
                "evidence_coverage": {"packed": 2, "total": 3, "available": 1, "required": 1},
                "as_of": "2026-12-14",
            }

            async def events():
                yield frame({
                    "type": "progress",
                    "data": {
                        "stage": "retrieval", "message": "Đang tìm căn cứ",
                        "elapsed_ms": 15, "request_id": request_id,
                    },
                })
                if first:
                    await asyncio.sleep(10)
                    return
                yield frame({"type": "provenance", "data": provenance})
                yield frame({"type": "answer", "content": "## Bài giải kiểm thử\n\nKết quả đã nhận."})
                yield frame({
                    "type": "telemetry",
                    "data": {
                        "outcome": "answer", "answer_source": "llm", "turn_id": len(posts),
                        "model_attempted": True, "repaired": False, "model_revision": "fixture-release",
                        "request_id": request_id, "stage_timings_ms": {"retrieval": 37},
                        "final_provenance": provenance,
                    },
                })
                yield "data: [DONE]\n\n"

            await StreamingResponse(events(), media_type="text/event-stream")(scope, receive, send)

        return wrapped

    with local_server(
        root, Backing(), ("V3Admin", secrets.token_urlsafe(20)),
        student_web=True, loop="asyncio:SelectorEventLoop", wrap=chat_fixture,
    ) as site:
        with browser.new_context(ignore_https_errors=True) as context:
            context.route("**/health", lambda route: advertise_replay(route, site))
            page = context.new_page()
            console_errors = []
            page.on("pageerror", lambda error: console_errors.append(str(error)))
            page.goto(site + "/register")
            register = page.locator('form[action="/auth/register"]')
            # Login / registration form choices remain defined by the actual account shell.
            if not register.count():
                register = page.locator("form").first
            register.locator('input[name="username"]').fill("V3Student")
            password = secrets.token_urlsafe(20)
            for control in register.locator('input[type="password"]').all():
                control.fill(password)
            register.locator('button[type="submit"], button:not([type])').last.click()
            expect(page.locator(".overview")).to_be_visible()
            page.get_by_role("button", name="Giải đề mới").click()
            editor = page.locator(".composer textarea")
            editor.fill("Tính phần di sản ròng trong giả định.")
            page.locator(".send").click()
            expect(page.locator(".waiting")).to_contain_text("Đang tìm căn cứ")
            expect(page.locator(".answer-body")).to_have_count(0)
            page.get_by_role("button", name="Ngắt nhận").click()
            page.get_by_role("button", name="Thử lại", exact=True).click()
            expect(page.locator(".answer-body")).to_contain_text("Kết quả đã nhận.")
            expect(page.locator(".waiting")).to_have_count(0)
            assert len(posts) == 2
            assert posts[0] == posts[1]
            assert UUID(posts[0]["request_id"]).version == 4
            expect(page.locator(".turn")).to_have_count(1)
            answer = page.locator(".turn").first
            answer.get_by_text("Chương trình hiểu đề", exact=True).click()
            expect(answer.get_by_text("Xác định di sản ròng", exact=True)).to_be_visible()
            expect(answer.locator(".interpreted-list li").filter(has_text="Tài sản riêng")).to_contain_text("0")
            answer.get_by_text("Căn cứ sử dụng", exact=True).click()
            expect(answer.get_by_text("Giữ được 1/1 căn cứ bắt buộc.")).to_be_visible()
            answer.get_by_text("Lời giải của AI", exact=True).click()
            expect(answer.locator(".answer-body")).to_be_hidden()
            answer.get_by_text("Lời giải của AI", exact=True).click()
            answer.get_by_text("Chi tiết xử lý", exact=True).click()
            expect(answer.get_by_text("fixture-release", exact=True)).to_be_visible()
            snapshot = page.evaluate(
                "() => document.querySelector('.document-body').cloneNode(true).textContent"
            )
            assert "Bài giải kiểm thử" in snapshot
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not console_errors, console_errors
            page.locator(".composer textarea").fill("Thêm câu hỏi độc lập.")
            page.locator(".send").click()
            expect(page.locator(".answer-body")).to_have_count(2)
            assert posts[2]["request_id"] != posts[0]["request_id"]
            print("PASS local HTTPS V3 progress, terminal response, UUID retry and new turn, four sections, mobile width")


def advertise_replay(route, site):
    if route.request.url != site + "/health":
        route.continue_()
        return
    response = route.fetch()
    payload = response.json()
    payload["features"]["chat_recovery"] = True
    route.fulfill(response=response, json=payload)


def check_actual_gateway(browser, root):
    from VietLawAssist_Cloud_V2.backend import evidence_packing

    with (
        patch.dict(os.environ, {"VIETLAW_V3_ENABLED": "1"}),
        patch.object(evidence_packing, "load_qwen_tokenizer", return_value=object()),
        local_server(root, Backing(), ("GatewayAdmin", secrets.token_urlsafe(20)),
                     student_web=True, loop="asyncio:SelectorEventLoop") as site,
    ):
        page = client(browser, site, ("GatewayStudent", secrets.token_urlsafe(20)), register=True)
        try:
            expect(page.locator(".overview")).to_be_visible()
            assert page.request.get(site + "/health").json()["features"]["request_replay"] is True
            page.get_by_role("button", name="Giải đề mới").click()
            page.locator(".composer textarea").fill("Bạn là ai?")
            with page.expect_response("**/api/v1/chat") as reply:
                page.locator(".send").click()
            response = reply.value
            assert response.ok
            events = [line[6:] for line in response.text().splitlines() if line.startswith("data: ")]
            assert events.pop() == "[DONE]"
            finished = [json.loads(value) for value in events]
            assert any(event["type"] == "progress" for event in finished)
            provenance = next(event["data"] for event in finished if event["type"] == "provenance")
            key = response.request.post_data_json["request_id"]
            assert provenance["request_id"] == key
            expect(page.locator(".answer-body")).to_be_visible()
            original = page.locator(".answer-body").inner_text()
            page.wait_for_url("**/solve?review=*")
            saved = page.request.get(site + "/api/v1/conversations").json()["items"]
            assert len(saved) == 1
            stored = page.request.get(site + "/api/v1/conversations/" + str(saved[0]["id"])).json()
            assert len(stored["turns"]) == 1
            assert stored["turns"][0]["telemetry"]["final_provenance"]["request_id"] == key
            page.reload()
            expect(page.locator(".answer-body")).to_have_text(original, use_inner_text=True)
            print("PASS real local V3 gateway progress, account journal request ID, saved history and reload")
        finally:
            page.context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", required=True, type=Path)
    engine = parser.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with tempfile.TemporaryDirectory(dir=FRONT / "tests") as folder, sync_playwright() as driver:
        root = Path(folder)
        prepare(root, engine)
        browser = launch(driver)
        try:
            check(browser, root)
            gateway = root / "gateway"
            gateway.mkdir()
            prepare(gateway, engine)
            check_actual_gateway(browser, gateway)
        finally:
            browser.close()
