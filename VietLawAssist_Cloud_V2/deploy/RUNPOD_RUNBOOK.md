# VietLawAssist Cloud V2 — RunPod Start/Stop Runbook & Failover Drill

**Mục tiêu vận hành:** Kiểm soát chi phí RunPod ở mức tối thiểu (`Stop = $0/giờ GPU`), bảo toàn dữ liệu `sessions.db`, và bảo đảm chuyển đổi dự phòng (`failover`) sang Kaggle T4x2 (`$0`) trong **dưới 5 phút**.

---

## 1. Kiến trúc Docker & Pinned Profiles

Tất cả image trong `VietLawAssist_Cloud_V2/deploy/docker-compose.yml` đều khóa phiên bản cố định (cấm `:latest`):

| Service | Profile | Image (Pinned) | Port | Ghi chú |
| :--- | :--- | :--- | :---: | :--- |
| `api` | Default | Multi-stage `node:20.18.1-alpine3.20` + `python:3.11.11-slim-bookworm` | `8012` | FastAPI `--workers 1`, mount `vietlaw_v2.db:ro` + volume `sessions_data` |
| `vllm` | `runpod-vllm` | `vllm/vllm-openai:v0.6.6.post1` | `8000` | `--quantization awq --enable-prefix-caching` (RTX 3090/4090/L4) |
| `llamacpp` | `kaggle-llamacpp` | `ghcr.io/ggerganov/llama.cpp:server-cuda-b4514` | `8000` | Dự phòng CUDA `Q5_K_M` cho Turing SM 7.5 (T4) |

---

## 2. Quy trình RunPod 3 Bước (Start -> Verify -> Stop = $0)

### Bước 1: START Pod & Khởi chạy Stack (`runpod-vllm`)
1. Trên RunPod Console, chọn GPU **RTX 3090 / RTX 4090 / L4 (24GB VRAM)**, mở cổng HTTP `8000` và `8012`.
2. Trên máy trạm hoặc SSH vào Pod, chạy:
   ```bash
   cd VietLawAssist_Cloud_V2/deploy
   export VLLM_MODEL="Qwen/Qwen2.5-7B-Instruct-AWQ"
   docker compose --profile runpod-vllm up -d --build
   ```

### Bước 2: VERIFY Sẵn sàng (Gate trước khi Eval / Demo)
Kiểm tra cả 2 cổng trả về HTTP `200` và `vllm_ready: true`:
```bash
curl -fsS http://127.0.0.1:8000/v1/models
curl -fsS http://127.0.0.1:8012/health/ready
```
Kỳ vọng:
- `/health/ready` trả về `"ready": true`, `"corpus_db": {"ok": true, "mode": "ro"}`, `"sessions_db": {"ok": true, "journal_mode": "wal"}`, và `"cloud_llm": {"ready": true}`.

### Bước 3: STOP = $0/giờ GPU (Bắt buộc ngay sau phiên làm việc)
1. Tắt container sạch sẽ để đóng WAL `sessions.db`:
   ```bash
   cd VietLawAssist_Cloud_V2/deploy
   docker compose --profile runpod-vllm down
   ```
2. Trên RunPod Console:
   - Nếu không cần giữ Container Disk: chọn **Terminate Pod** để đưa chi phí GPU và lưu trữ về **$0.00/giờ**.
   - Nếu chỉ nhấn **Stop Pod**: chi phí GPU về **$0/giờ**, nhưng lưu ý RunPod vẫn tính phí rất nhỏ cho Volume Disk đang giữ (khoảng `$0.10/GB/tháng`). Do đó, **Terminate Pod** sau khi sao lưu `sessions.db` là cách giữ chi phí bằng `$0` tuyệt đối.

---

## 3. Kịch bản Failover < 5 Phút sang Kaggle T4x2 ($0)

Sử dụng khi RunPod hết tín dụng, lỗi kết nối, hoặc cần trình diễn ở chế độ `$0`:

| Mốc thời gian | Thao tác thực hiện |
| :--- | :--- |
| **00:00 - 01:00** | Mở Kaggle Notebook (`Accelerator: GPU T4 x2`, `Internet: ON`), chọn `kaggle_llamacpp_tunnel.ipynb` (đã build sẵn hoặc chạy lại các cell). |
| **01:00 - 03:30** | Chạy cell khởi động `llama-server` (`CUDA_VISIBLE_DEVICES=0`, `Q5_K_M`) + `cloudflared` để nhận URL `https://<random>.trycloudflare.com/v1`. |
| **03:30 - 04:00** | Trên máy chạy Backend FastAPI (hoặc container `api`), cập nhật biến môi trường trỏ sang Kaggle Tunnel: |
| | `export VLLM_BASE_URL="https://<random>.trycloudflare.com/v1"` |
| | `export VLLM_MODEL="Qwen/Qwen2.5-7B-Instruct-Q5_K_M"` |
| **04:00 - 04:30** | Khởi động lại duy nhất service `api` (`docker compose up -d api` hoặc `uvicorn ... --workers 1`) và kiểm tra `curl -fsS http://127.0.0.1:8012/health/ready`. |

**Xác nhận hoàn tất Failover:** `/health/ready` hiển thị `"cloud_llm": {"ready": true}` và giao diện `SystemTelemetryOps` báo trạng thái Online.
