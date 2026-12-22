"""Live Probe 8: Mandatory end-of-milestone real-backend evaluation on 8 brand-new natural prompts.

Usage:
  python VietLawAssist_Cloud_V2/eval/live_probe_8.py --base-url http://127.0.0.1:8012
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time
from typing import Any, Dict, List
import uuid

import httpx

PROBE_CASES: List[Dict[str, Any]] = [
    {
        "id": "PROBE_01_THEORY",
        "label": "1. Lý luận NN&PL (So sánh QPPL vs quy phạm xã hội khác)",
        "query": "Hãy phân biệt quy phạm pháp luật với quy phạm đạo đức và giải thích vì sao Nhà nước cần pháp luật để quản lý xã hội.",
    },
    {
        "id": "PROBE_02_TF_TRAP",
        "label": "2. Đúng/Sai có bẫy lượng từ tuyệt đối + Follow-up Tại sao",
        "query": "Nhận định sau đúng hay sai: Mọi giao dịch dân sự do người chưa đủ 18 tuổi xác lập đều đương nhiên vô hiệu.",
        "follow_up_why": True,
    },
    {
        "id": "PROBE_03_QPPL",
        "label": "3. Cấu trúc QPPL (Giả định - Quy định - Chế tài)",
        "query": "Hãy phân tích cơ cấu 3 bộ phận của quy phạm pháp luật trong quy định: Người đủ 18 tuổi trở lên điều khiển xe mô tô hai bánh có dung tích xi-lanh từ 50 cm3 trở lên phải có giấy phép lái xe phù hợp; nếu không có sẽ bị phạt tiền theo quy định.",
    },
    {
        "id": "PROBE_04_QHPL",
        "label": "4. Phân tích QHPL (Giao dịch đời thường)",
        "query": "Sinh viên An (20 tuổi, nhận thức bình thường) ký hợp đồng mua một chiếc laptop cũ trị giá 9 triệu đồng của cửa hàng Minh Khang. Hãy phân tích các yếu tố cấu thành quan hệ pháp luật dân sự này.",
    },
    {
        "id": "PROBE_05_VPPL",
        "label": "5. Vi phạm pháp luật (Đủ 3 phần, 4 mặt + Lý trí/Ý chí)",
        "query": "Anh Tuấn (24 tuổi, đủ năng lực nhận thức) biết rõ mình vừa uống nhiều rượu bia nhưng vẫn chủ quan lái xe máy về nhà và vượt đèn đỏ, va chạm làm chị Hoa bị gãy chân (thương tật 22%). Hãy phân tích vi phạm pháp luật của anh Tuấn.",
    },
    {
        "id": "PROBE_06_CRIMINAL_WHATIF",
        "label": "6. Tuổi TNHS + What-If đổi dữ kiện",
        "query": "Bình (15 tuổi 6 tháng) thực hiện hành vi trộm cắp tài sản theo khoản 2 Điều 173 BLHS 2015 có khung hình phạt từ 02 đến 07 năm tù. Hỏi Bình có phải chịu trách nhiệm hình sự không?",
        "what_if_query": "Giả sử Bình đã đủ 16 tuổi 2 tháng khi thực hiện đúng hành vi trộm cắp theo khoản 2 Điều 173 BLHS 2015 thì kết luận thay đổi thế nào?",
    },
    {
        "id": "PROBE_07_INHERIT_INCOMPLETE",
        "label": "7. Thừa kế viết tự nhiên & CỐ TÌNH thiếu 1 dữ kiện",
        "query": "Ông Hòa có tài sản riêng 2,4 tỷ đồng, trước khi mất ông lập di chúc hợp pháp để lại toàn bộ cho người bạn thân là ông Tâm. Hãy chia di sản thừa kế của ông Hòa.",
    },
    {
        "id": "PROBE_08_OUT_OF_CORPUS",
        "label": "8. Luật ngoài kho SQLite (Kiểm tra Abstain Gate)",
        "query": "Theo Luật Doanh nghiệp 2020, công ty trách nhiệm hữu hạn hai thành viên trở lên có tối đa bao nhiêu thành viên?",
    },
]


def _parse_chat_response(resp: httpx.Response) -> Dict[str, Any]:
    ctype = (resp.headers.get("content-type") or "").lower()
    if "text/event-stream" in ctype or resp.text.lstrip().startswith("event:") or resp.text.lstrip().startswith("data:"):
        tokens: List[str] = []
        final_payload: Dict[str, Any] = {}
        cur_event = ""
        for line in resp.text.splitlines():
            if line.startswith("event:"):
                cur_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                raw = line.split(":", 1)[1].strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except Exception:
                    continue
                if cur_event == "token" and isinstance(obj, dict):
                    tokens.append(obj.get("text") or obj.get("token") or "")
                elif cur_event == "done" and isinstance(obj, dict):
                    final_payload = obj
        if final_payload and not final_payload.get("answer") and tokens:
            final_payload["answer"] = "".join(tokens)
        return final_payload
    return resp.json()


def run_probe(base_url: str, out_path: Path) -> Path:
    base = base_url.rstrip("/")
    lines: List[str] = [
        f"# Live Probe 8 Báo cáo Thực tế (`{base}`)",
        "",
    ]
    summary_rows: List[Dict[str, Any]] = []

    with httpx.Client(timeout=90.0) as client:
        for case in PROBE_CASES:
            sid = f"probe-{uuid.uuid4().hex[:10]}"
            t0 = time.perf_counter()
            resp = client.post(
                f"{base}/api/v1/chat",
                json={
                    "query": case["query"],
                    "archetype_mode": "AUTO",
                    "session_id": sid,
                    "stream": False,
                },
            )
            dt = round(time.perf_counter() - t0, 2)
            resp.raise_for_status()
            data = _parse_chat_response(resp)

            answer = (data.get("answer") or "").strip()
            mode = data.get("mode")
            status = data.get("status")
            citations = [c.get("article_id") or c.get("label") for c in (data.get("citations") or [])]
            prov = data.get("provenance") or {}
            quick = (prov.get("quick_summary") or {}).get("verdict") or (prov.get("quick_summary") or {}).get("conclusion") or ""

            lines.extend([
                f"## {case['label']}",
                f"- **ID:** `{case['id']}` | **Mode:** `{mode}` | **Status:** `{status}` | **Latency:** `{dt}s`",
                f"- **Câu hỏi:** {case['query']}",
                f"- **Citations:** `{citations}`",
                f"- **Quick Summary:** {quick}",
                "",
                "### Nguyên văn câu trả lời:",
                "```markdown",
                answer,
                "```",
                "",
            ])

            if case.get("follow_up_why"):
                fu_resp = client.post(
                    f"{base}/api/v1/chat",
                    json={
                        "query": "Tại sao kết luận này đúng hoặc sai?",
                        "archetype_mode": "AUTO",
                        "session_id": sid,
                        "follow_up_mode": "why_true_false",
                        "stream": False,
                    },
                )
                fu_data = _parse_chat_response(fu_resp) if fu_resp.status_code == 200 else {"error": fu_resp.text}
                lines.extend([
                    "### Follow-up (`why_true_false`):",
                    "```markdown",
                    (fu_data.get("answer") or json.dumps(fu_data, ensure_ascii=False)).strip(),
                    "```",
                    "",
                ])

            if case.get("what_if_query"):
                wi_resp = client.post(
                    f"{base}/api/v1/chat/what-if",
                    json={
                        "base_query": case["query"],
                        "modified_query": case["what_if_query"],
                        "mode": mode or "AUTO",
                        "session_id": sid,
                    },
                )
                wi_data = wi_resp.json() if wi_resp.status_code == 200 else {"error": wi_resp.text}
                lines.extend([
                    f"### What-If (`{case['what_if_query']}`):",
                    f"- **Changed:** `{wi_data.get('changed')}` | **Diffs:** `{json.dumps(wi_data.get('diff_lines', []), ensure_ascii=False)}`",
                    "```markdown",
                    (wi_data.get("modified_answer") or wi_data.get("answer") or json.dumps(wi_data, ensure_ascii=False)).strip(),
                    "```",
                    "",
                ])

            summary_rows.append({
                "id": case["id"],
                "mode": mode,
                "status": status,
                "len": len(answer),
                "latency_s": dt,
                "citations": citations,
            })

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(summary_rows, indent=2, ensure_ascii=False))
    print(f"Saved Live Probe report -> {out_path}")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Live Probe 8 natural questions against VietLawAssist backend")
    parser.add_argument("--base-url", default="http://127.0.0.1:8012")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("VietLawAssist_Cloud_V2/eval/runs/v32_modal/live_probe_m1_report.md"),
    )
    args = parser.parse_args()
    run_probe(args.base_url, args.out)


if __name__ == "__main__":
    main()
