"""Simulate an unreachable model on local HTTPS. No public network or credentials."""

import argparse
import gc
import json
import re
import secrets
import sys
import tempfile
from pathlib import Path

import portal_e2e as p
from playwright.sync_api import expect

calls = []


async def down(*args, **kwargs):
    calls.append(True)
    raise ConnectionError("test fixture unavailable")
    yield ""


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-root", type=Path, required=True)
    engine = parser.parse_args().engine_root.resolve(strict=True)
    sys.path.insert(0, str(engine))
    with (
        tempfile.TemporaryDirectory(dir=p.FRONT / "tests") as t,
        p.sync_playwright() as d,
    ):
        root = Path(t)
        p.prepare(root, engine)
        b = p.launch(d)
        try:
            with p.local_server(
                root,
                p.Backing(),
                ("AdminDemo", secrets.token_urlsafe(20)),
                generate=down,
            ) as site:
                page = p.client(
                    b, site, ("StudyDemo", secrets.token_urlsafe(20)), register=True
                )
                faults = []
                page.on("pageerror", lambda e: faults.append(str(e)[:120]))
                wires = []

                def capture_body(route):
                    response = route.fetch()
                    wires.append(response.text())
                    route.fulfill(response=response)

                page.route("**/api/v1/chat", capture_body)
                for idx in [3]:
                    page.get_by_role("combobox", name="Bộ đề mẫu").select_option("general")
                    page.locator(".overview .example").nth(idx).click()
                    with page.expect_response("**/api/v1/chat") as capture:
                        page.locator(".send").click()
                    resp = capture.value
                    data = [
                        json.loads(s[5:])
                        for s in wires[-1].splitlines()
                        if s.startswith("data:") and "[DONE]" not in s
                    ]
                    codes = [s.get("code") for s in data if s.get("type") == "error"]
                    print("Sample", idx + 1, resp.status, codes, len(calls))
                    expect(page.locator(".turn .answer-body")).to_be_visible()
                    if codes:
                        assert codes == ["LLM_UNREACHABLE"], codes
                        expect(page.locator(".turn .review-note")).to_be_visible()
                        expect(page.locator(".turn [role=alert]")).to_be_visible()
                        print(
                            "Live error message",
                            page.locator(".turn [role=alert]").inner_text()[:205],
                        )
                        expect(page.locator(".turn .answer-body")).not_to_contain_text(
                            "test fixture"
                        )
                        expect(
                            page.get_by_role("button", name="Thử lại", exact=True)
                        ).to_be_disabled()
                        page.get_by_role(
                            "button", name="Kiểm tra lượt trên máy chủ"
                        ).click()
                        expect(
                            page.locator(".turn [role=alert] [role=status]")
                        ).to_contain_text(
                            re.compile(
                                "đã lưu phản hồi mới|Chưa thấy phản hồi mới|đã lưu câu hỏi"
                            )
                        )
                        page.get_by_role(
                            "button", name="Tổng quan", exact=True
                        ).first.click()
                        page.locator(".recent button").first.click()
                        expect(page.locator(".turn .review-note")).to_be_visible()
                        expect(page.locator(".turn [role=alert]")).to_be_visible()
                        assert not faults and len(calls) == 1
                        print(
                            "PASS real SSE error shown while streaming and after opening history. No automatic retry."
                        )
                        break
                    page.get_by_role(
                        "button", name="Tổng quan", exact=True
                    ).first.click()
                else:
                    raise AssertionError("No sample was routed to the test upstream")
                page.context.close()
        finally:
            b.close()
            gc.collect()
