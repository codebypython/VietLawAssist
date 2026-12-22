"""Local browser smoke through all V3 modes with verified sources and a synthetic writer."""

from __future__ import annotations

import argparse
import asyncio
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import shutil
import tempfile
import unicodedata
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import UUID
from xml.etree import ElementTree
from zipfile import ZipFile

from pypdf import PdfReader

from portal_e2e import Backing, client, expect, launch, local_server, prepare, sync_playwright
from VietLawAssist_Cloud_V2.backend.question_understanding import understand


@dataclass(frozen=True)
class Exercise:
    mode: str
    query: str
    draft: str
    expected: str
    origin: str = "llm"


EXERCISES = (
    Exercise(
        "TRUE_FALSE",
        "Đúng hay sai? Giao dịch dân sự bắt buộc lập bằng văn bản trong mọi trường hợp theo Điều 119 BLDS 2015. Giải thích và nêu ví dụ.",
        "Sai.\n\nĐiều 119 BLDS 2015 cho phép thể hiện giao dịch bằng lời nói, văn bản hoặc hành vi cụ thể. "
        "Tuân thủ hình thức bắt buộc nếu luật quy định riêng.\n\nVí dụ, mua một quyển vở bằng lời nói tại cửa hàng.",
        "mua một quyển vở",
    ),
    Exercise(
        "CIVIL_INHERIT",
        "Ông A chết không để lại di chúc, có 900 triệu tài sản riêng, vợ B và hai con C, D. "
        "Cha mẹ A đều đã mất. Hãy chia thừa kế.",
        "BẢN NHÁP SAI KIỂM THỬ. Vợ nhận 10 đồng.",
        "300,000,000",
        "symbolic",
    ),
    Exercise(
        "CRIMINAL_AGE",
        "Hà 15 tuổi tròn khi phạm tội cướp tài sản, đề giả định thuộc khoản 1 Điều 168 BLHS 2015. "
        "Phân loại tội và xét riêng điều kiện tuổi chịu trách nhiệm hình sự.",
        "BẢN NHÁP SAI KIỂM THỬ. Hà 27 tuổi và có tội.",
        "rất nghiêm trọng",
        "symbolic",
    ),
    Exercise(
        "VPPL_ELEMENTS",
        "Tuấn đã thành niên, nhận thức và làm chủ hành vi. Tuấn cố ý ném vỡ kính nhà Mai gây thiệt hại "
        "2 triệu đồng. Đề chỉ hỏi trách nhiệm dân sự theo Điều 584 BLDS 2015. Phân tích đủ bốn mặt cấu thành vi phạm pháp luật.",
        "### Phần 1. Xác định vi phạm\n\nTuấn chủ động ném vỡ kính nhà Mai, trái nghĩa vụ tôn trọng tài sản của người khác, "
        "có lỗi cố ý và có năng lực chịu trách nhiệm. Điều 584 BLDS 2015 điều chỉnh trách nhiệm bồi thường ngoài hợp đồng.\n\n"
        "### Phần 2. Phân tích cấu thành\n\nTheo học liệu [F-LEARNING:section:2.4.1.2], cần xét bốn mặt.\n\n"
        "- Khách quan: Ném vỡ kính gây thiệt hại 2 triệu đồng, với quan hệ nhân quả trực tiếp.\n"
        "- Chủ quan: Về lý trí, Tuấn biết ném làm vỡ kính. Về ý chí, Tuấn cố ý thực hiện hành vi.\n"
        "- Chủ thể: Tuấn là người thành niên có năng lực chịu trách nhiệm.\n"
        "- Khách thể: Quan hệ tài sản bị xâm phạm qua quyền sở hữu kính của Mai.\n\n"
        "### Phần 3. Loại vi phạm\n\nTrong phạm vi đề bài, đây là vi phạm dân sự. "
        "Cần bồi thường thiệt hại thực tế theo căn cứ tại Điều 584 BLDS 2015.",
        "quan hệ nhân quả trực tiếp",
    ),
    Exercise(
        "QPPL_STRUCTURE",
        "Cấu trúc của quy phạm pháp luật gồm những bộ phận nào? Giải thích giả định, quy định, chế tài trong một ví dụ giả định.",
        "### Giả định\n\nNêu chủ thể, điều kiện hoặc hoàn cảnh áp dụng, như người vào phòng đọc đang mở cửa.\n\n"
        "### Quy định\n\nNêu cách xử sự được phép, phải làm hoặc bị cấm, như phải giữ trật tự.\n\n"
        "### Chế tài\n\nNêu hậu quả pháp lý bất lợi khi vi phạm. Trong ví dụ giả định, người vi phạm sau khi đã được nhắc có thể bị yêu cầu rời phòng.\n\n"
        "Một quy phạm có thể được thể hiện qua nhiều điều, khoản.",
        "phòng đọc đang mở cửa",
    ),
    Exercise(
        "QHPL_STRUCTURE",
        "Vy cho An mượn xe đạp miễn phí một ngày theo Điều 494 BLDS 2015. Hãy phân tích chủ thể, khách thể và nội dung của quan hệ pháp luật.",
        "### Chủ thể\n\nVy là bên cho mượn xe, An là bên mượn xe.\n\n"
        "### Khách thể\n\nLợi ích sử dụng xe đạp miễn phí trong một ngày.\n\n"
        "### Nội dung\n\nVy giao xe và có quyền nhận lại khi đến hạn. An có quyền sử dụng xe theo thỏa thuận và có nghĩa vụ trả lại xe khi hết thời hạn mượn. "
        "Điều 494 BLDS 2015 xác định hợp đồng mượn tài sản và nghĩa vụ hoàn trả.",
        "sử dụng xe đạp miễn phí",
    ),
    Exercise(
        "GENERAL_THEORY",
        "Khi nào một phong tục được gọi là tập quán pháp?",
        "### Tập quán pháp\n\nPhong tục được coi là tập quán pháp khi Nhà nước thừa nhận và bảo đảm thực hiện để điều chỉnh những quan hệ xã hội. "
        "Phong tục được cộng đồng lặp lại có thể vẫn chỉ là một quy tắc xã hội nếu Nhà nước chưa thừa nhận.",
        "Nhà nước thừa nhận",
    ),
    Exercise(
        "FREE_CHAT",
        "Tóm tắt Điều 644 BLDS 2015 trong ba dòng.",
        "Điều 644 BLDS 2015 bảo vệ con chưa thành niên, cha, mẹ, vợ, chồng và con thành niên không có khả năng lao động.\n\n"
        "Họ được hưởng hai phần ba suất thừa kế theo pháp luật nếu di chúc không cho hưởng hoặc cho hưởng thấp hơn mức đó.\n\n"
        "Quy định này không áp dụng khi họ từ chối nhận di sản hoặc không có quyền hưởng di sản.",
        "hai phần ba suất thừa kế",
    ),
)


def digest(path):
    with path.open("rb") as stream:
        return sha256(stream.read()).hexdigest()


def canonical_text(value):
    value = unicodedata.normalize("NFC", value).replace("\N{NO-BREAK SPACE}", " ")
    return " ".join(value.split()).casefold()


def worker_for(calls):
    # Only the local inference transport is replaced. The browser receives the
    # real Portal and backend SSE after routing, retrieval, review and storage.
    routes = {canonical_text(understand(case.query).route_query).rstrip("?.!"): case for case in EXERCISES}

    async def generate(request):
        payload = json.loads(request["messages"][1]["content"])
        received = canonical_text(payload["cau_hoi"])
        case = routes.get(received.rstrip("?.!"))
        if case is None:
            print(f"No synthetic fixture for {received!r}", flush=True)
            raise AssertionError("Local synthetic fixture mismatch")
        calls.append(case.mode)
        yield case.draft
        yield {"finish_reason": "stop"}

    return generate


def events(response):
    contents = [line[6:] for line in response.text().splitlines() if line.startswith("data: ")]
    assert response.ok and "[DONE]" in contents, (response.status, contents[-3:])
    return [json.loads(line) for line in contents if line != "[DONE]"]


def assert_export(page, turn, case, destination):
    expected = canonical_text(case.expected)
    word = turn.get_by_role("button", name="Tải Word")
    expect(word).to_be_enabled()
    with page.expect_download() as result:
        word.click()
    download = result.value
    assert download.suggested_filename.endswith(".docx")
    word_path = destination / f"{case.mode}.docx"
    download.save_as(word_path)
    with ZipFile(word_path) as archive:
        assert archive.testzip() is None
        doc = ElementTree.fromstring(archive.read("word/document.xml"))
    namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs = [
        "".join(node.text or "" for node in paragraph.findall(".//w:t", namespace))
        for paragraph in doc.findall(".//w:p", namespace)
    ]
    word_text = canonical_text(" ".join(paragraphs))
    assert expected in word_text, word_text[:1200]
    if case.mode == "CIVIL_INHERIT":
        assert doc.find(".//w:tbl", namespace) is not None, "Distribution table lost from Word"

    turn.get_by_role("button", name="In hoặc lưu PDF").click()
    page.wait_for_function("window.vietlawPrintInvoked === true")
    pdf_path = destination / f"{case.mode}.pdf"
    page.pdf(path=pdf_path, prefer_css_page_size=True, print_background=True)
    with pdf_path.open("rb") as stream:
        reader = PdfReader(stream)
        pdf_text = canonical_text(" ".join(p.extract_text() for p in reader.pages))
        pages = len(reader.pages)
    assert expected in pdf_text, pdf_text[:1200]
    assert "bản nháp sai kiểm thử" not in word_text + pdf_text
    assert "tải word" not in word_text + pdf_text
    assert "giải đề mới" not in pdf_text
    page.evaluate("() => {window.dispatchEvent(new Event('afterprint')); window.vietlawPrintInvoked = false;}")
    expect(page.locator(".answer-print-sheet")).to_have_count(0)
    return {"word_sha256": digest(word_path), "pdf_sha256": digest(pdf_path), "pdf_pages": pages}


def run(browser, root, engine, legal, academic, tokenizer, destination):
    student = ("V3ModesStudent", secrets.token_urlsafe(20))
    foreign = ("V3SecondStudent", secrets.token_urlsafe(20))
    admin = ("V3ModesAdmin", secrets.token_urlsafe(20))
    backing, calls, checks = Backing(), [], []
    env = {
        "VIETLAW_V3_ENABLED": "1",
        "VIETLAW_V3_ACCOUNTS": "pilot1,pilot2",
        "VIETLAW_V3_LEGAL_DB": str(legal),
        "VIETLAW_V3_LEGAL_SHA256": digest(legal),
        "VIETLAW_V3_ACADEMIC_DB": str(academic),
        "VIETLAW_V3_ACADEMIC_SHA256": digest(academic),
        "VIETLAW_V3_TOKENIZER_PATH": str(tokenizer),
        "VIETLAW_V3_MODEL_REVISION": "synthetic-browser-writer",
    }
    new_server = lambda: local_server(
        root, backing, admin, generate=worker_for(calls),
        student_web=True, loop="asyncio",
    )
    with patch.dict(os.environ, env), new_server() as site:
        page = client(browser, site, student, register=True)
        try:
            page.add_init_script("window.print = () => { window.vietlawPrintInvoked = true; };")
            page.evaluate("window.print = () => { window.vietlawPrintInvoked = true; }")
            assert page.request.get(site + "/health").json()["features"]["request_replay"]
            console_errors = []
            page.on("pageerror", lambda error: console_errors.append(str(error)))
            for exercise in EXERCISES:
                try:
                    observation = solve(page, site, exercise, destination)
                except Exception:
                    page.screenshot(path=destination / f"{exercise.mode}-failure.png", full_page=True)
                    raise
                checks.append(observation)
                print(f"PASS {exercise.mode} · {observation['source']} · Word and PDF", flush=True)

            assert set(calls) == {exercise.mode for exercise in EXERCISES}, calls
            assert not console_errors, console_errors
            assert len({row["request_id"] for row in checks}) == len(checks)
            assert len({row["review_url"] for row in checks}) == len(checks)
            other = client(browser, site, foreign, register=True, mobile=True)
            try:
                expect(other.locator(".overview")).to_be_visible()
                assert not other.request.get(site + "/api/v1/conversations").json()["items"]
                foreign_review = checks[1]["review_url"]
                other.goto(site + foreign_review)
                record_id = foreign_review.split("review=", 1)[1]
                assert other.request.get(site + "/api/v1/conversations/" + record_id).status == 404
                expect(other.locator(".document-body")).to_have_count(0)
            finally:
                other.context.close()
            page.get_by_role("button", name="Đăng xuất").click()
            page.wait_for_url("**/login")
            assert page.request.get(site + "/api/v1/me").status == 401
        finally:
            page.context.close()
        # A second app will restore the entire account and history from Backing,
        # not from any SQLite files left by the first process.
    with patch.dict(os.environ, env), tempfile.TemporaryDirectory(dir=root.parent) as folder:
        restored_root = Path(folder)
        prepare(restored_root, engine)
        shutil.copyfile(legal, restored_root / "civil.db")
        with local_server(
            restored_root, backing, admin, generate=worker_for(calls),
            student_web=True, loop="asyncio",
        ) as restored:
            reopened = client(browser, restored, student, mobile=True)
            try:
                expect(reopened.locator(".overview")).to_be_visible()
                rows = reopened.request.get(restored + "/api/v1/conversations").json()["items"]
                assert len(rows) == len(checks), rows
                for item, case in zip(checks, EXERCISES, strict=True):
                    reopened.goto(restored + item["review_url"])
                    answer = reopened.locator(".answer-body")
                    expect(answer).to_be_visible()
                    expect(answer).to_contain_text(case.expected, timeout=15_000)
                    assert reopened.evaluate("document.documentElement.scrollWidth <= innerWidth")
                reopened.screenshot(path=destination / "history-reopened-mobile.png")
            finally:
                reopened.context.close()
    return {
        "acceptance_evidence": False,
        "verification": "local HTTPS portal, real V3 router/retrieval/review, synthetic writer",
        "inputs": {p.name: digest(p) for p in [legal, academic, tokenizer / "tokenizer.json"]},
        "cohort": "two synthetic accounts",
        "registration": True,
        "signed_in_after_restore": True,
        "logout_revoked_session": True,
        "cross_account_history_isolated": True,
        "reopened_saved_answers": len(checks),
        "inference_invocations": len(calls),
        "word_exports": len(checks),
        "pdf_exports": len(checks),
        "cases": checks,
    }


def solve(page, site, exercise, destination):
    page.goto(site + "/dashboard")
    expect(page.locator(".overview")).to_be_visible()
    page.get_by_role("button", name="Giải đề mới").click()
    page.locator(".composer textarea").fill(exercise.query)
    with page.expect_response("**/api/v1/chat", timeout=25_000) as result:
        page.locator(".send").click()
    response = result.value
    frames = events(response)
    assert any(event["type"] == "progress" for event in frames)
    final = [event["data"] for event in frames if event["type"] == "telemetry"]
    assert len(final) == 1
    telemetry = final[0]
    observed = {key: telemetry.get(key) for key in (
        "mode", "model_attempted", "outcome", "answer_source", "fallback_reason", "self_repair_attempted",
    )}
    assert telemetry["model_attempted"] and telemetry["outcome"] == "answer", observed
    assert telemetry["answer_source"] == exercise.origin, observed
    assert telemetry["mode"] == exercise.mode, observed
    request_id = response.request.post_data_json["request_id"]
    assert UUID(request_id).version == 4
    assert telemetry["request_id"] == request_id
    turn = page.locator(".turn")
    expect(turn).to_have_count(1)
    answer = turn.locator(".answer-body")
    expect(answer).to_be_visible()
    assert canonical_text(exercise.expected) in canonical_text(answer.inner_text()), answer.inner_text()[:1200]
    assert "BẢN NHÁP SAI KIỂM THỬ" not in turn.inner_text()
    expect(turn.get_by_text("Chương trình hiểu đề", exact=True)).to_be_visible()
    expect(turn.locator("summary").filter(has_text="Căn cứ sử dụng")).to_be_visible()
    expect(turn.get_by_text("Chi tiết xử lý", exact=True)).to_be_visible()
    if exercise.mode == "CIVIL_INHERIT":
        expect(answer.locator("table")).to_be_visible()
    page.wait_for_url("**/solve?review=*")
    review = urlsplit(page.url)
    return {
        "mode": exercise.mode,
        "source": telemetry["answer_source"],
        "request_id": request_id,
        "review_url": review.path + "?" + review.query,
        **assert_export(page, turn, exercise, destination),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("engine-root", "legal", "academic", "tokenizer", "out"):
        parser.add_argument("--" + field, type=Path, required=True)
    args = parser.parse_args()
    engine = args.engine_root.resolve(strict=True)
    legal = args.legal.resolve(strict=True)
    academic = args.academic.resolve(strict=True)
    tokenizer = args.tokenizer.resolve(strict=True)
    args.out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder) / "initial"
        root.mkdir()
        prepare(root, engine)
        shutil.copyfile(legal, root / "civil.db")
        with closing(launch(driver)) as browser:
            # Playwright's existing subprocess loop requires Proactor on
            # Windows. Only the newly started Uvicorn threads need Selector.
            policy = asyncio.get_event_loop_policy()
            try:
                if os.name == "nt":
                    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
                report = run(browser, root, engine, legal, academic, tokenizer, args.out)
            finally:
                asyncio.set_event_loop_policy(policy)
    (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(f"PASS {report['reopened_saved_answers']} saved answers restored from snapshot", flush=True)


if __name__ == "__main__":
    main()
