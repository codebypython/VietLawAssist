import sys
import json
import time
import httpx

if sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

url = "http://127.0.0.1:8000/api/v1/chat"
q3 = """Bà A (50 tuổi) và bà B (48 tuổi), sinh sống tại huyện Hoà Vang, thành phố Đà Nẵng, là hàng xóm của nhau. Do không hợp tính, hai bà này thường hay xích mích, lời qua tiếng lại. Vì vậy, bà B thỉnh thoảng nói không hay về bà A với những người khác. Bà A có một người con là C, đang làm công nhân cho xí nghiệp X ở Đồng Nai. Một lần về thăm nhà, nghe kể chuyện bà B nói xấu mẹ mình, anh C tức giận, tìm đến nhà bà B, đập phá đồ đạc.
Từ tình huống pháp luật nêu trên, hãy:
1. Xác định có hay không vi phạm pháp luật của các chủ thể. 
2. Phân tích cấu thành vi phạm pháp luật của các chủ thể (nếu có) trong tình huống nêu trên."""

t0 = time.time()
print("Sending Q3...")
with httpx.Client(timeout=120.0) as client:
    with client.stream("POST", url, json={"query": q3, "stream": True}) as resp:
        for line in resp.iter_lines():
            if line.startswith("data: "):
                d = line[6:].strip()
                if d == "[DONE]":
                    print(f"[{time.time()-t0:.2f}s] [DONE]")
                    break
                try:
                    p = json.loads(d)
                    mtype = p.get("type")
                    if mtype in ("control", "correction", "telemetry"):
                        print(f"[{time.time()-t0:.2f}s] EVENT: {mtype} -> {list(p.keys())}")
                        if mtype == "telemetry":
                            print(f"   Model Source: {p.get('data', {}).get('model_source')}")
                    elif mtype in ("think", "answer"):
                        content = p.get("content", "")
                        print(f"[{time.time()-t0:.2f}s] {mtype}: {repr(content[:30])} (len {len(content)})")
                except Exception as ex:
                    print(f"Error parse: {ex}")
