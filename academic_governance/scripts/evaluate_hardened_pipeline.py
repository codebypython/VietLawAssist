"""
VietLawAssist Unified — Hardened Pipeline Empirical Benchmark Harness
======================================================================
Đo kiểm thực chứng 5 ca đề thi ngoài tập dữ liệu (Out-of-Dataset) trên toàn bộ pipeline:
Kiểm tra khả năng giải đề, triệt tiêu ảo giác, chống tràn context và chuẩn mực Barem Điểm 10 DUT.
"""

import os
import sys
import json
import time
import asyncio
from pathlib import Path

# Force utf-8 stdout
sys.stdout.reconfigure(encoding='utf-8')

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT_DIR))

from engine.app.services.model_registry import model_registry, session_buffer

CASES = [
    {
        "id": "CASE_1_INHERIT_MATH",
        "name": "Thừa kế dân sự Điều 644 (3.6 tỷ, di chúc cho bạn thân)",
        "query": (
            "Ông Tuấn và bà Lan có tài sản chung là 3.6 tỷ đồng. "
            "Hai người có 3 người con chung: Hùng (16 tuổi), Mai (22 tuổi) và Phong (25 tuổi, bị mù bẩm sinh không có khả năng lao động). "
            "Ông Tuấn chết có để lại di chúc hợp pháp cho người bạn thân là ông Bình toàn bộ di sản của mình. "
            "Hãy chia di sản thừa kế của ông Tuấn theo quy định của pháp luật."
        )
    },
    {
        "id": "CASE_2_SITUATION_VPPL",
        "name": "Cấu thành Vi phạm pháp luật (Cố ý gây thương tích 25%)",
        "query": (
            "Anh Hoàng (28 tuổi, kỹ sư xây dựng) do mâu thuẫn cá nhân đã dùng gậy sắt đánh anh Tuấn gây thương tích 25%. "
            "Sau khi gây án, Hoàng chủ động đưa Tuấn đi cấp cứu và bồi thường toàn bộ viện phí. "
            "Hãy phân tích cấu thành vi phạm pháp luật của anh Hoàng và xác định trách nhiệm pháp lý tương ứng."
        )
    },
    {
        "id": "CASE_3_CRIMINAL_AGE",
        "name": "Độ tuổi chịu trách nhiệm hình sự (15 tuổi 11 tháng trộm cắp)",
        "query": (
            "Nguyễn Văn A sinh ngày 15/10/2008. Ngày 20/09/2024, A cùng bạn đột nhập vào một cửa hàng điện thoại và lấy trộm số tài sản trị giá 45 triệu đồng. "
            "Hỏi: A có phải chịu trách nhiệm hình sự về hành vi của mình không? Tại sao?"
        )
    },
    {
        "id": "CASE_4_TRUE_FALSE",
        "name": "Nhận định Đúng/Sai (Điều 644 BLDS 2015)",
        "query": (
            "Nhận định sau đây đúng hay sai: "
            "Người thừa kế theo di chúc luôn luôn được hưởng toàn bộ di sản theo ý nguyện của người để lại di chúc nếu di chúc đó hợp pháp."
        )
    },
    {
        "id": "CASE_5_THEORY_CONCEPT",
        "name": "Lý luận Nhà nước & Pháp luật (So sánh Lỗi Cố ý trực tiếp vs Gián tiếp)",
        "query": (
            "Phân biệt sự khác nhau giữa lỗi cố ý trực tiếp và lỗi cố ý gián tiếp trong vi phạm pháp luật. "
            "Cho ví dụ minh họa cụ thể cho từng loại lỗi."
        )
    }
]


async def run_benchmark():
    print("=" * 80)
    print("VIETLAWASSIST UNIFIED — HARDENED EMPIRICAL BENCHMARK (OUT-OF-DATASET)")
    print("=" * 80)

    is_healthy = await model_registry.is_server_healthy()
    print(f"[*] llama-server status at port 8088: {'ONLINE' if is_healthy else 'OFFLINE (Fallback)'}")

    results = []

    for idx, case in enumerate(CASES):
        cid = case["id"]
        cname = case["name"]
        q = case["query"]

        print(f"\n[{idx+1}/5] ĐANG CHẠY {cid}: {cname}...")
        session_id = f"benchmark_sess_{cid}"
        session_buffer.clear_session(session_id)

        start_t = time.perf_counter()
        res = await model_registry.generate_response(q, session_id=session_id)
        duration = round(time.perf_counter() - start_t, 2)

        arch = res["telemetry"]["archetype"]
        model_src = res["telemetry"]["model_source"]
        ans = res["answer"]
        think = res["think"]

        # Kiểm tra ký tự tiếng Trung
        has_hanzi = bool(__import__("re").search(r"[\u4e00-\u9fff]", ans))

        print(f"    - Archetype: {arch}")
        print(f"    - Source: {model_src}")
        print(f"    - Latency: {duration}s")
        print(f"    - Length: {len(ans)} chars")
        print(f"    - Hanzi detected: {has_hanzi}")

        results.append({
            "id": cid,
            "name": cname,
            "query": q,
            "archetype": arch,
            "latency_s": duration,
            "model_source": model_src,
            "has_chinese": has_hanzi,
            "think": think,
            "answer": ans,
            "telemetry": res["telemetry"]
        })

    # Lưu kết quả thô ra file json để phân tích
    out_file = ROOT_DIR / "academic_governance" / "hardened_benchmark_results.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 80)
    print(f"[*] ĐÃ LƯU KẾT QUẢ VÀO: {out_file}")
    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(run_benchmark())
