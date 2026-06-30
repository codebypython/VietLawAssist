import sys
import json
import time
from fastapi.testclient import TestClient

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from engine.app.services.daemon_manager import daemon_manager
from engine.app.main import app

def run_e2e_verification():
    print("=" * 80)
    print("  VIETLAWASSIST UNIFIED — E2E LIVE MODEL SERVER INFERENCE VERIFICATION")
    print("=" * 80)

    print("\n>>> STEP 1: Starting 3B model server on port 8088...")
    ok = daemon_manager.start_daemon("3b")
    print(f"start_daemon result: {ok}")
    healthy = daemon_manager.is_healthy_sync()
    print(f"is_healthy_sync: {healthy}")
    assert ok and healthy, "Daemon failed to start or /health did not return 200"

    client = TestClient(app)

    print("\n>>> STEP 2: Testing /api/v1/model/status...")
    res_status = client.get("/api/v1/model/status")
    assert res_status.status_code == 200
    status_data = res_status.json()
    print(f"Server online: {status_data.get('is_server_online')}")
    print(f"Active model: {status_data.get('active_model')}")
    assert status_data["is_server_online"] is True
    assert status_data["active_model"] == "3b"

    print("\n>>> STEP 3: Testing live Non-Streaming /api/v1/chat...")
    t0 = time.time()
    res_chat = client.post("/api/v1/chat", json={
        "query": "Pháp luật là gì?",
        "stream": False,
        "model_type": "3b"
    })
    elapsed = time.time() - t0
    assert res_chat.status_code == 200
    chat_data = res_chat.json()
    print(f"Inference latency: {elapsed:.2f}s")
    print(f"Answer length: {len(chat_data['answer'])} chars")
    print(f"Answer snippet: {chat_data['answer'][:250]}...")
    print(f"Telemetry model source: {chat_data['telemetry']['model_source']}")
    print(f"Telemetry online status: {chat_data['telemetry']['is_server_online']}")
    assert chat_data["telemetry"]["is_server_online"] is True
    assert "Port 8088" in chat_data["telemetry"]["model_source"]
    assert "3B" in chat_data["telemetry"]["model_source"]

    print("\n>>> STEP 4: Testing live Streaming /api/v1/chat (SSE)...")
    t0 = time.time()
    with client.stream("POST", "/api/v1/chat", json={
        "query": "Khái niệm vi phạm pháp luật?",
        "stream": True,
        "model_type": "3b"
    }) as stream_res:
        assert stream_res.status_code == 200
        events = [line for line in stream_res.iter_lines() if line]
        elapsed = time.time() - t0
        print(f"Streaming total events: {len(events)} in {elapsed:.2f}s")
        answer_events = [e for e in events if '"type": "answer"' in e]
        print(f"Answer delta tokens received: {len(answer_events)}")
        telemetry_events = [e for e in events if '"type": "telemetry"' in e]
        assert len(telemetry_events) == 1
        t_data = json.loads(telemetry_events[0].replace("data: ", ""))["data"]
        print(f"Stream Telemetry model source: {t_data['model_source']}")
        assert t_data["is_server_online"] is True

    print("\n>>> STEP 5: Stopping daemon and testing clean shutdown...")
    daemon_manager.stop_daemon()
    time.sleep(0.5)
    assert not daemon_manager.is_healthy_sync()
    print("Daemon stopped cleanly. Port 8088 released.")

    print("\n>>> STEP 6: Testing Statutory RAG Fallback when offline...")
    res_fallback = client.post("/api/v1/chat", json={
        "query": "Bà A và bà B xích mích nói xấu nhau, anh C tức giận đập phá đồ đạc nhà bà B. Xác định VPPL và cấu thành.",
        "stream": False,
        "model_type": "3b"
    })
    assert res_fallback.status_code == 200
    fb_data = res_fallback.json()
    print(f"Fallback model source: {fb_data['telemetry']['model_source']}")
    print(f"Fallback online status: {fb_data['telemetry']['is_server_online']}")
    assert fb_data["telemetry"]["is_server_online"] is False
    assert "Statutory RAG Fallback" in fb_data["telemetry"]["model_source"]
    assert "178" in fb_data["answer"] or "tài sản" in fb_data["answer"].lower()

    print("\n========================================================================")
    print("  ALL 6 E2E LIVE INFERENCE & SERVING CHECKS PASSED PERFECTLY!")
    print("========================================================================")

if __name__ == "__main__":
    run_e2e_verification()
