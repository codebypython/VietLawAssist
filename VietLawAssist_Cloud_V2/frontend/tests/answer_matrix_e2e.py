"""Verify eight DUT answer layouts in a production build with ten open prompts each."""
from collections import Counter
from dataclasses import dataclass
import json

from playwright.sync_api import expect, sync_playwright
from answer_document_e2e import app
from browser_support import launch


@dataclass(frozen=True)
class Case:
    kind: str
    mode: str
    query: str
    title: str
    content: str
    nodes: tuple[str, ...]
    articles: tuple[int, ...] = ()
    missing: str = ""


def cases():
    statements = (
        "Mọi người có đủ năng lực hành vi dân sự ngay từ khi sinh ra",
        "Nơi cư trú luôn là nơi cá nhân đăng ký thường trú",
        "Mọi hợp đồng dân sự đều phải được công chứng",
        "Các bên không bao giờ được đơn phương chấm dứt hợp đồng",
        "Mọi di chúc bằng miệng luôn có hiệu lực",
        "Chỉ văn bản do Quốc hội ban hành mới chứa quy phạm pháp luật",
        "Không có lỗi thì trong mọi trường hợp đều không phải bồi thường",
        "Cá nhân đủ mười sáu tuổi luôn được ký mọi loại hợp đồng",
        "Hết thời hiệu thì tự động mất mọi quyền đối với tài sản",
        "Người đại diện luôn có quyền giao dịch với chính mình",
    )
    for i, statement in enumerate(statements, 1):
        yield Case("Đúng/Sai", "TRUE_FALSE", f"Đúng hay sai? «{statement}». Hãy nêu phản ví dụ.",
                   f"Nhận định {i}", f"**Kết luận minh họa**\n\n> {statement}.\n\n"
                   "1. Xét nhóm chủ thể.\n   - Khoanh điều kiện và ngoại lệ.\n2. Chọn phản ví dụ.",
                   ("strong", "blockquote", "ol ul li"))

    pairs = (
        ("Chiếm hữu có căn cứ pháp luật", "Chiếm hữu không có căn cứ pháp luật"),
        ("Hợp đồng vay tài sản", "Hợp đồng mượn tài sản"),
        ("Đại diện theo pháp luật", "Đại diện theo ủy quyền"),
        ("Hủy bỏ hợp đồng", "Đơn phương chấm dứt hợp đồng"),
        ("Pháp luật", "Tập quán"), ("Xử phạt hành chính", "Trách nhiệm dân sự"),
        ("Cầm cố", "Thế chấp"), ("Bảo lãnh", "Đặt cọc"),
        ("Lỗi cố ý trực tiếp", "Lỗi cố ý gián tiếp"),
        ("Thừa kế theo di chúc", "Thừa kế theo pháp luật"),
    )
    for first, second in pairs:
        yield Case("So sánh", "AUTO", f"So sánh {first.lower()} và {second.lower()} theo ba tiêu chí.",
                   f"Đối chiếu {first}", f"| Tiêu chí | {first} | {second} | Ghi chú |\n"
                   "| --- | --- | --- | --- |\n| Điều kiện | A | B | Phạm vi |\n"
                   "| Hậu quả | C | D | Ngoại lệ |\n| Minh họa | Ví dụ A | Ví dụ B | Tình tiết |",
                   ("table th:nth-child(4)", "table tbody tr:nth-child(3)"))

    topics = ("Năng lực pháp luật dân sự", "Năng lực hành vi dân sự", "Giao dịch dân sự",
              "Quyền sở hữu", "Quyền hưởng dụng", "Thời hiệu", "Đại diện",
              "Hình thức pháp luật", "Thực hiện pháp luật", "Trách nhiệm pháp lý")
    for topic in topics:
        yield Case("Lý thuyết", "GENERAL_THEORY", f"Trình bày đặc điểm và ví dụ về {topic.lower()}.",
                   f"Khái niệm {topic}", "**Định nghĩa minh họa** với phần *giải thích thuật ngữ*.\n\n"
                   "## Đặc điểm\n\n- Chủ thể.\n- Điều kiện và phạm vi.\n\n"
                   "## Ví dụ\n\n> Tình huống dùng để ôn giáo trình.", ("strong", "em", "ul li", "blockquote"))

    relations = ("Diệu đặt mua máy tính rồi nhận hàng", "Bình gửi xe đạp ở bãi thu phí",
                 "Hoa cho Giang mượn sách có ngày trả", "Công ty H thuê Bách dịch tài liệu",
                 "Nhã giao cho Khoa sửa đồng hồ", "Oanh gửi bưu kiện qua hãng vận chuyển",
                 "Phúc ủy quyền cho Thủy nhận tài liệu", "Quỳnh và Sơn góp tiền mua máy in",
                 "Tú nhận làm theo giờ trong kỳ nghỉ", "Uyên thuê đất trồng rau trong ba tháng")
    for i, event in enumerate(relations, 1):
        yield Case("Quan hệ pháp luật", "QHPL_STRUCTURE",
                   f"{event}. Xét chủ thể, khách thể, nội dung và sự kiện pháp lý.",
                   f"Quan hệ phát sinh {i}", f"> {event}.\n\n"
                   "1. **Chủ thể** và tư cách tham gia.\n2. **Khách thể**.\n"
                   "3. **Nội dung** gồm quyền và nghĩa vụ.\n4. **Sự kiện pháp lý**.\n",
                   ("ol li:nth-child(4)", "strong", "blockquote"))

    violations = ("người đi xe mở cửa làm người khác ngã", "người sửa nhà làm rơi ngói sang nhà bên",
                  "nhân viên làm thất lạc tài sản được giao giữ", "người thuê chuyển giao nhà thuê",
                  "doanh nghiệp giao hàng thiếu khối lượng", "người tham gia giao thông vượt đèn",
                  "người dùng máy khoan vào giờ nghỉ", "vận động viên làm hư thiết bị",
                  "người mua đăng dữ liệu được yêu cầu bảo mật", "người trông giữ trả nhầm tài sản")
    for i, event in enumerate(violations, 1):
        yield Case("Vi phạm pháp luật", "VPPL_ELEMENTS",
                   f"Khi {event}, cần phân tích bốn mặt cấu thành nào?",
                   f"Xác định vi phạm {i}", f"- Hành vi cần đối chiếu là {event}.\n"
                   "- Xét tính trái pháp luật, lỗi và năng lực.\n\n## Các mặt cấu thành\n\n"
                   "- **Khách quan** và hậu quả.\n- **Chủ quan**\n"
                   "  - *Lý trí* cần làm rõ.\n  - *Ý chí* cần làm rõ.\n"
                   "- **Chủ thể**.\n- **Khách thể**.\n\n"
                   "## Loại vi phạm\n\n> Kết luận phụ thuộc vào tình tiết.",
                   ("ul ul li:nth-child(2)", "em", "blockquote"), missing="hậu quả thực tế")

    for article in (16, 20, 33, 117, 119, 124, 158, 180, 274, 357):
        yield Case("Quy phạm pháp luật", "QPPL_STRUCTURE",
                   f"Phân tích giả định, quy định và chế tài của Điều {article} BLDS 2015.",
                   f"Cấu trúc quy phạm {article}", f"Đối chiếu Điều {article} Bộ luật Dân sự 2015.\n\n"
                   "| Thành phần | Nội dung cần tìm |\n| --- | --- |\n"
                   "| Giả định | Phạm vi và điều kiện |\n| Quy định | Cách xử sự |\n"
                   "| Chế tài | Hậu quả pháp lý có điều kiện |",
                   ("table tbody tr:nth-child(3)",), articles=(article,))

    for i, name in enumerate(("Ánh", "Bửu", "Cẩm", "Diệp", "Én", "Hạnh", "Khôi", "Lụa", "Mẫn", "Nghi"), 1):
        estate, debt = 420 + i * 31, 20 + i * 3
        yield Case("Chia thừa kế", "CIVIL_INHERIT",
                   f"{name} để lại {estate} triệu tài sản riêng và {debt} triệu nợ. "
                   f"Con và mẹ của {name} còn sống. Hãy xét hai trường hợp về di chúc.",
                   f"Di sản của {name}", f"Di sản ròng theo giả định là ${estate} - {debt} = {estate-debt}$ triệu.\n\n"
                   "## Suất theo luật\n\nĐối chiếu Điều 651 Bộ luật Dân sự 2015. Tỷ lệ " + r"\(\frac{2}{3}\)" + ".\n\n"
                   "## Kịch bản di chúc\n\n> Cần xác nhận người hưởng và hiệu lực di chúc.\n\n"
                   "| Người hưởng | Tư cách | Theo luật | Theo di chúc | Ghi chú |\n"
                   "| --- | --- | ---: | --- | --- |\n"
                   f"| Con của {name} | Hàng thứ nhất | {(estate-debt) / 2:g} triệu | Cần dữ kiện | Phần hưởng |\n"
                   f"| Mẹ của {name} | Hàng thứ nhất | {(estate-debt) / 2:g} triệu | Cần dữ kiện | Phần hưởng |",
                   ("table th:nth-child(5)", "math", "blockquote"), (651,), "hiệu lực di chúc")

    offenses = ("trộm cắp", "cướp giật", "cố ý gây thương tích", "hủy hoại tài sản", "lừa đảo",
                "bắt giữ người trái pháp luật", "xâm phạm chỗ ở", "đua xe trái phép",
                "gây rối trật tự công cộng", "chống người thi hành công vụ")
    for i, offense in enumerate(offenses, 1):
        age = 13 + i % 6
        yield Case("Tuổi chịu TNHS", "CRIMINAL_AGE",
                   f"Người đủ {age} tuổi bị cho là đã {offense}. Xét điều kiện tuổi khi thiếu khoản áp dụng.",
                   f"Điều kiện tuổi {i}", f"- Tuổi theo giả thiết là **{age} tuổi**.\n"
                   f"- Cần xác định tội danh từ hành vi *{offense}*.\n"
                   "- Phân loại theo Điều 9 Bộ luật Hình sự 2015.\n"
                   "- Đối chiếu tuổi theo Điều 12 Bộ luật Hình sự 2015.\n\n"
                   "> Cần biết khoản và mức cao nhất của khung hình phạt.",
                   ("ul li:nth-child(4)", "em", "blockquote"), (9, 12), "khoản áp dụng")


def stream(case, request, turn):
    law, code = ("Bộ luật Hình sự 2015", "BLHS2015") if case.mode == "CRIMINAL_AGE" else (
        "Bộ luật Dân sự 2015", "BLDS2015")
    evidence = [{
        "article_id": f"{code}_{n}", "doc_type": "article", "law_name": law,
        "law_code": code, "article_number": n, "title": f"Trích đoạn minh họa Điều {n}",
        "content": "Trích đoạn mô phỏng cho kiểm thử.",
    } for n in case.articles]
    provenance = {
        "session_id": request["session_id"] or f"sess_fixture_{turn}",
        "mode": case.mode, "statutory_hits": evidence,
        "extraction_missing_fields": [case.missing] if case.missing else [],
        "verified_parts": {"source_ids": [], "symbolic_calculation": "partial" if case.missing else "none"},
    }
    answer = f"## {case.title}\n\n{case.content}\n\n**Dữ liệu mô phỏng kiểm thử giao diện.**"
    events = [
        {"type": "provenance", "data": provenance},
        {"type": "answer", "content": answer},
        {"type": "telemetry", "data": {"outcome": "answer", "mode": case.mode, "turn_id": turn,
                                       "final_provenance": provenance}},
    ]
    return "".join("data: " + json.dumps(event, ensure_ascii=False) + "\n\n" for event in events) + "data: [DONE]\n\n"


def run(browser, url):
    examples = list(cases())
    by_query = {case.query: case for case in examples}
    assert len(examples) == len(by_query) == 80 and set(Counter(x.kind for x in examples).values()) == {10}
    ctx = browser.new_context(viewport={"width": 1366, "height": 768})
    page = ctx.new_page()
    page.set_default_timeout(4000)
    errors = []
    requested = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/health", lambda r: r.fulfill(json={"features": {"feedback": False, "session_status": False}}))
    page.route("**/health/ready", lambda r: r.fulfill(json={
        "ready": True, "corpus_db": {"ok": True}, "sessions_db": {"ok": True}, "cloud_llm": {"ready": True},
    }))

    def reply(route):
        payload = route.request.post_data_json
        case = by_query[payload["query"]]
        requested.append((case.query, payload["archetype_mode"], payload["messages"]))
        route.fulfill(body=stream(case, payload, len(requested)), content_type="text/event-stream")

    page.route("**/api/v1/chat", reply)
    page.goto(url, wait_until="domcontentloaded")
    seen = Counter()
    for i, case in enumerate(examples):
        if i:
            page.get_by_role("button", name="Bài mới", exact=True).click()
        page.get_by_label("Dạng bài", exact=True).select_option(case.mode)
        page.get_by_label("Đề bài hoặc câu hỏi", exact=True).fill(case.query)
        page.locator(".composer .send").click()
        response = page.locator(".answer-body .legal")
        expect(response).to_contain_text("Dữ liệu mô phỏng kiểm thử giao diện.")
        expect(response).to_contain_text(case.title)
        assert not any(marker in response.inner_text() for marker in ("**", "\\frac", "\uFFFD", "<script>")), case.query
        for selector in case.nodes:
            assert response.locator(selector).count(), (case.query, selector)
        if case.missing:
            expect(page.get_by_text("Câu trả lời có thể chưa chính xác", exact=True)).to_be_visible()
        if case.articles:
            assert response.locator("a[href^='#cite-']").count() == len(case.articles), case.query
        assert requested[-1] == (case.query, case.mode, []), requested[-1]
        assert not errors, errors

        page.set_viewport_size({"width": 390, "height": 844})
        page.emulate_media(color_scheme="dark")
        overflow = page.locator(".turn").evaluate("node => node.scrollWidth - node.clientWidth")
        assert overflow <= 1, (case.query, overflow)
        page.set_viewport_size({"width": 1366, "height": 768})
        page.emulate_media(color_scheme="light")

        seen[case.kind] += 1
        if seen[case.kind] == 10:
            print(f"PASS {case.kind} 10/10", flush=True)

    page.reload(wait_until="domcontentloaded")
    expect(page.locator(".answer-body .legal")).to_contain_text(examples[-1].title)
    expect(page.get_by_role("button", name="Tải Word", exact=True)).to_be_visible()
    expect(page.locator(".composer textarea")).to_have_attribute("placeholder", "Hỏi tiếp hoặc bổ sung dữ kiện cho bài này…")
    assert len(requested) == 80 and sum(seen.values()) == 80
    print("PASS 80/80 matrix, 1366px and 390px, reload and follow-up editor", flush=True)
    ctx.close()


if __name__ == "__main__":
    with app("index.html") as origin, sync_playwright() as playwright:
        browser = launch(playwright)
        try:
            run(browser, origin)
        finally:
            browser.close()
