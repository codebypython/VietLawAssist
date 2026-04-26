"""
VietLawAssist Unified — Standard Locust Performance Testing (locustfile.py)
=============================================================================
Hướng dẫn chạy:
    locust -f engine/load_tests/locustfile.py --headless -u 50 -r 10 --run-time 1m --host http://127.0.0.1:8000
"""

import random
from locust import HttpUser, task, between

SAMPLE_QUERIES = [
    "Ông An và bà Bình có tài sản chung 1.8 tỷ đồng. Ông An chết lập di chúc cho con C.",
    "Căn cứ Điều 644 Bộ luật Dân sự người thừa kế không phụ thuộc nội dung di chúc gồm ai?",
    "Phân tích cấu thành vi phạm pháp luật của hành vi cố ý gây thương tích.",
    "Nguyễn Văn A sinh ngày 15/05/2009 trộm cắp tài sản ngày 10/06/2024 có chịu TNHS không?",
    "Nhận định sau là Đúng hay Sai: Pháp luật chỉ mang tính giai cấp."
]


class StudentUser(HttpUser):
    wait_time = between(1, 3)

    @task(3)
    def check_health(self):
        self.client.get("/health", name="/health")

    @task(5)
    def search_law(self):
        q = random.choice(SAMPLE_QUERIES)
        self.client.post("/api/v1/search", json={"query": q, "top_k": 3}, name="/api/v1/search")

    @task(4)
    def chat_solution(self):
        q = random.choice(SAMPLE_QUERIES)
        session_id = f"locust_user_{random.randint(1000, 9999)}"
        self.client.post("/api/v1/chat", json={
            "query": q,
            "stream": False,
            "session_id": session_id
        }, name="/api/v1/chat")

    @task(1)
    def telemetry_status(self):
        self.client.get("/api/v1/telemetry", name="/api/v1/telemetry")
