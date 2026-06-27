"""
VietLawAssist Unified — End-to-End Browser & API Exam Verification (test_browser_exam_e2e.py)
=============================================================================================
Mô phỏng trải nghiệm người dùng thực tế trên trình duyệt truy cập hệ thống qua Vite Proxy (port 5173):
Kiểm thử lần lượt 3 câu trong đề thi mẫu của Đại học Bách Khoa Đà Nẵng:
- Câu 1 (5 điểm): 5 nhận định Đúng/Sai
- Câu 2 (2 điểm): So sánh lỗi cố ý trực tiếp và gián tiếp + ví dụ
- Câu 3 (3 điểm): Tình huống VPPL Bà A, Bà B, Anh C đập phá đồ đạc
"""

import sys
import json
import httpx
import time

BASE_URL = "http://localhost:5173"


def send_chat_stream(query: str, session_id: str = "exam_session"):
    """Gửi yêu cầu giải đề qua SSE streaming và thu thập toàn bộ luồng token."""
    url = f"{BASE_URL}/api/v1/chat"
    payload = {
        "query": query,
        "session_id": session_id,
        "stream": True,
        "model_type": "3b"
    }

    think_chunks = []
    answer_chunks = []
    telemetry = None
    auto_corrected = False

    t0 = time.time()
    with httpx.Client(timeout=60.0) as client:
        with client.stream("POST", url, json=payload) as response:
            assert response.status_code == 200, f"HTTP Error {response.status_code}"

            sse_buffer = ""
            for chunk in response.iter_text():
                sse_buffer += chunk
                lines = sse_buffer.split("\n")
                sse_buffer = lines.pop()

                for line in lines:
                    line = line.strip()
                    if not line or not line.startswith("data: "):
                        continue
                    data_str = line[6:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        parsed = json.loads(data_str)
                        msg_type = parsed.get("type")
                        if msg_type == "think":
                            think_chunks.append(parsed.get("content", ""))
                        elif msg_type == "answer":
                            answer_chunks.append(parsed.get("content", ""))
                        elif msg_type == "correction":
                            answer_chunks = [parsed.get("answer", "")]
                            auto_corrected = True
                        elif msg_type == "telemetry":
                            telemetry = parsed.get("data")
                    except Exception:
                        pass

    elapsed = time.time() - t0
    full_think = "".join(think_chunks)
    full_answer = "".join(answer_chunks)

    return {
        "elapsed_sec": elapsed,
        "think": full_think,
        "answer": full_answer,
        "telemetry": telemetry,
        "auto_corrected": auto_corrected
    }


def test_exam_e2e():
    print("=" * 80)
    print(" 🏛️ VIETLAWASSIST UNIFIED -- BROWSER END-TO-END EXAM VALIDATION SUITE")
    print(" Standards: DUT Golden Barem 10/10 | Live Vite Proxy (port 5173) -> FastAPI (port 8000)")
    print("=" * 80)

    # 1. Kiểm tra trạng thái hệ thống
    status_resp = httpx.get(f"{BASE_URL}/api/v1/model/status", timeout=10.0)
    assert status_resp.status_code == 200
    st_data = status_resp.json()
    print(f"\n[SYSTEM STATUS] Active Model: {st_data['active_model']} | Server Online: {st_data['is_server_online']}")
    assert st_data["available_models"]["3b"]["status"] == "Ready"

    # =========================================================================
    # CÂU 1 (5 ĐIỂM): 5 NHẬN ĐỊNH ĐÚNG / SAI
    # =========================================================================
    q1 = """Câu 1. (5 điểm) Các nhận định sau đây đúng hay sai? Giải thích tại sao?
1. Thiệt hại thực tế xảy ra cho xã hội là dấu hiệu bắt buộc trong mặt khách quan của vi phạm pháp luật .
2. Hành vi tuân thủ pháp luật, thi hành pháp luật và sử dụng pháp luật đều được thực hiện dưới dạng không hành động.
3. Hình thức chính thể quân chủ là hình thức nhà nước mà ở đó quyền lực của người đứng đầu nhà nước là vô hạn.
4. Người mất năng lực hành vi dân sự là người nghiện các chất kích thích.
5. Các cơ quan ngang bộ thuộc hệ thống cơ quan quyền lực nhà nước ở trung ương."""

    print("\n" + "-" * 80)
    print(">>> ĐANG KIỂM ĐỊNH CÂU 1 (5 NHẬN ĐỊNH ĐÚNG/SAI)...")
    res1 = send_chat_stream(q1, "session_q1")
    ans1 = res1["answer"]
    print(f"Thời gian phản hồi: {res1['elapsed_sec']:.2f}s | Độ dài lời giải: {len(ans1)} ký tự")

    # Kiểm tra Barem 10/10 cho Câu 1:
    assert "NHẬN ĐỊNH 1" in ans1, "Thiếu nhận định 1"
    assert "NHẬN ĐỊNH 2" in ans1, "Thiếu nhận định 2"
    assert "NHẬN ĐỊNH 3" in ans1, "Thiếu nhận định 3"
    assert "NHẬN ĐỊNH 4" in ans1, "Thiếu nhận định 4"
    assert "NHẬN ĐỊNH 5" in ans1, "Thiếu nhận định 5"
    assert ans1.count("KẾT LUẬN: SAI.") == 5, f"Cả 5 nhận định phải là SAI. Thực tế: {ans1.count('KẾT LUẬN: SAI.')}"
    assert "Mặt khách quan" in ans1, "Thiếu lập luận Mặt khách quan"
    assert "Tuân thủ pháp luật" in ans1, "Thiếu lập luận 4 hình thức thực hiện"
    assert "quân chủ hạn chế" in ans1.lower() or "quân chủ lập hiến" in ans1.lower(), "Thiếu phân loại quân chủ hạn chế"
    assert "Điều 22" in ans1 and "Điều 24" in ans1, "Thiếu đối chiếu Điều 22 và Điều 24 BLDS"
    assert "cơ quan hành chính" in ans1.lower(), "Thiếu phân định cơ quan quyền lực vs hành chính"

    if res1["telemetry"] and res1["telemetry"].get("guardrail"):
        prec1 = res1["telemetry"]["guardrail"]["precision"]
        print(f"Guardrail Precision Câu 1: {prec1*100:.1f}%")
        assert prec1 >= 0.8, f"Guardrail precision thấp: {prec1}"

    print("✅ CÂU 1 ĐẠT CHUẨN ĐIỂM 10/10 BAREM BÁCH KHOA!")

    # =========================================================================
    # CÂU 2 (2 ĐIỂM): SO SÁNH LỖI CỐ Ý TRỰC TIẾP VÀ GIÁN TIẾP + VÍ DỤ
    # =========================================================================
    q2 = "Câu 2. (2 điểm)\nSo sánh lỗi cố ý trực tiếp và cố ý gián tiếp. Cho ví dụ minh hoạ."

    print("\n" + "-" * 80)
    print(">>> ĐANG KIỂM ĐỊNH CÂU 2 (SO SÁNH LỖI CỐ Ý TRỰC TIẾP VS GIÁN TIẾP)...")
    res2 = send_chat_stream(q2, "session_q2")
    ans2 = res2["answer"]
    print(f"Thời gian phản hồi: {res2['elapsed_sec']:.2f}s | Độ dài lời giải: {len(ans2)} ký tự")

    # Kiểm tra Barem 10/10 cho Câu 2:
    assert "Điều 10" in ans2 or "Điều 10 Bộ luật Hình sự" in ans2, "Thiếu căn cứ Điều 10 BLHS"
    assert "Điểm giống nhau" in ans2, "Thiếu phân tích điểm giống nhau"
    assert "Điểm khác nhau" in ans2, "Thiếu phân tích điểm khác nhau"
    assert "lý trí" in ans2.lower() and "ý chí" in ans2.lower(), "Thiếu bóc tách Lý trí và Ý chí"
    assert "MONG MUỐN" in ans2, "Thiếu từ khóa Ý chí Cố ý trực tiếp: MONG MUỐN"
    assert "ĐỂ MẶC" in ans2, "Thiếu từ khóa Ý chí Cố ý gián tiếp: ĐỂ MẶC"
    assert "VÍ DỤ" in ans2 or "Ví dụ" in ans2, "Thiếu ví dụ minh họa"

    if res2["telemetry"] and res2["telemetry"].get("guardrail"):
        prec2 = res2["telemetry"]["guardrail"]["precision"]
        print(f"Guardrail Precision Câu 2: {prec2*100:.1f}%")
        assert prec2 >= 0.8, f"Guardrail precision thấp: {prec2}"

    print("✅ CÂU 2 ĐẠT CHUẨN ĐIỂM 10/10 BAREM BÁCH KHOA!")

    # =========================================================================
    # CÂU 3 (3 ĐIỂM): TÌNH HUỐNG BÀ A, BÀ B, ANH C ĐẬP PHÁ ĐỒ ĐẠC
    # =========================================================================
    q3 = """Câu 3. (3 điểm) Bài tập tình huống
Bà A (50 tuổi) và bà B (48 tuổi), sinh sống tại huyện Hoà Vang, thành phố Đà Nẵng, là hàng xóm của nhau. Do không hợp tính, hai bà này thường hay xích mích, lời qua tiếng lại. Vì vậy, bà B thỉnh thoảng nói không hay về bà A với những người khác. Bà A có một người con là C, đang làm công nhân cho xí nghiệp X ở Đồng Nai. Một lần về thăm nhà, nghe kể chuyện bà B nói xấu mẹ mình, anh C tức giận, tìm đến nhà bà B, đập phá đồ đạc.
Từ tình huống pháp luật nêu trên, hãy:
1. Xác định có hay không  vi phạm pháp luật của các chủ thể. 
2. Phân tích cấu thành vi phạm pháp luật của các chủ thể (nếu có) trong tình huống nêu trên."""

    print("\n" + "-" * 80)
    print(">>> ĐANG KIỂM ĐỊNH CÂU 3 (TÌNH HUỐNG VPPL BÀ A, BÀ B, ANH C ĐẬP PHÁ ĐỒ ĐẠC)...")
    res3 = send_chat_stream(q3, "session_q3")
    ans3 = res3["answer"]
    print(f"Thời gian phản hồi: {res3['elapsed_sec']:.2f}s | Độ dài lời giải: {len(ans3)} ký tự")

    # Kiểm tra Barem 10/10 cho Câu 3:
    # 1. Các chủ thể
    assert "Bà A KHÔNG vi phạm" in ans3 or "Bà A không vi phạm" in ans3.lower(), "Bà A không vi phạm pháp luật"
    assert "Bà B" in ans3, "Thiếu đánh giá hành vi bà B"
    assert "Anh C CÓ VI PHẠM" in ans3 or "Anh C có vi phạm" in ans3.lower(), "Anh C vi phạm pháp luật"

    # 2. Cấu thành 4 mặt
    assert "Mặt khách quan" in ans3, "Thiếu Mặt khách quan"
    assert "Mặt chủ quan" in ans3, "Thiếu Mặt chủ quan"
    assert "lý trí" in ans3.lower() and "ý chí" in ans3.lower(), "Thiếu bóc tách Lý trí và Ý chí của Anh C"
    assert "Chủ thể" in ans3, "Thiếu phân tích Chủ thể"
    assert "khách thể" in ans3.lower(), "Thiếu phân tích Khách thể"

    # 3. Loại vi phạm & Điều luật
    assert "Nghị định 144" in ans3 or "144/2021" in ans3 or "Điều 15" in ans3, "Thiếu căn cứ VPHC Điều 15 NĐ 144"
    assert "Điều 178" in ans3, "Thiếu căn cứ Hình sự Điều 178 BLHS"
    assert "Điều 584" in ans3 or "Điều 589" in ans3, "Thiếu căn cứ Bồi thường dân sự Điều 584/589 BLDS"

    if res3["telemetry"] and res3["telemetry"].get("guardrail"):
        prec3 = res3["telemetry"]["guardrail"]["precision"]
        print(f"Guardrail Precision Câu 3: {prec3*100:.1f}%")
        assert prec3 >= 0.8, f"Guardrail precision thấp: {prec3}"

    print("✅ CÂU 3 ĐẠT CHUẨN ĐIỂM 10/10 BAREM BÁCH KHOA!")

    print("\n" + "=" * 80)
    print(" 🏆 TOÀN BỘ 3 CÂU TRONG ĐỀ THI MẪU ĐẠT ĐIỂM TỐI ĐA (10/10) TRÊN GIAO DIỆN HỆ THỐNG!")
    print("=" * 80)


if __name__ == "__main__":
    test_exam_e2e()
