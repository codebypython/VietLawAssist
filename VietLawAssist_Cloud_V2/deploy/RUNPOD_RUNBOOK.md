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

---

## 4. Kiến Trúc Hybrid 3 Lớp (Modal `$0` + RunPod On-Demand + Kaggle Dự Phòng)

| Lớp | Nền tảng | GPU & Vùng | Chi phí | Vai trò |
| :--- | :--- | :--- | :--- | :--- |
| **Lớp 1 (Hằng ngày)** | Modal Serverless (`modal_vllm.py`) | `L4 24GB`, `region="ap"` (`1.15x`) | `$0` trong hạn mức `$30/tháng` gói Starter (~35 giờ thực chạy/tháng) | Tự scale-to-zero khi rảnh, cache Volume HF/vLLM bền vững |
| **Lớp 2 (Bảo vệ Hội đồng)** | RunPod On-Demand (`runpod_ctl.py`) | `RTX 4090` / `L4` / `3090` | Theo giây (~`$0.34 - $0.89/giờ`, `Stop = $0.00/giờ`) | Không cold-start, khởi tạo/tắt 1 lệnh từ Windows PowerShell |
| **Lớp 3 (Dự phòng `$0`)** | Kaggle Notebook (`kaggle_llamacpp_tunnel.py`) | `T4 x2` (`llama-server Q5_K_M`) | `$0` (30 giờ/tuần) | Failover khẩn cấp khi hết credit hoặc sự cố mạng |

---

## 5. Lớp 1: Triển Khai Modal Serverless L4 (`modal_vllm.py`)

1. Cài Modal CLI vào `.venv` (khi bạn sẵn sàng deploy) và đăng nhập:
   ```powershell
   .\.venv\Scripts\python.exe -m pip install modal
   .\.venv\Scripts\python.exe -m modal setup
   ```
2. Tạo Secret (tuyệt đối không hardcode `VLLM_API_KEY`):
   ```powershell
   .\.venv\Scripts\python.exe -m modal secret create vietlaw-vllm-secret VLLM_API_KEY=<your-strong-key>
   # Nếu dùng HuggingFace Private Repo cho bản C4 AWQ, thêm: HF_TOKEN=hf_xxx
   ```
3. Kiểm tra cấu hình offline & deploy lên vùng `ap`:
   ```powershell
   .\.venv\Scripts\python.exe VietLawAssist_Cloud_V2\deploy\modal_vllm.py --dry-run
   .\.venv\Scripts\python.exe -m modal deploy VietLawAssist_Cloud_V2\deploy\modal_vllm.py
   ```
4. Nối Backend Cloud V2 vào URL `https://<workspace>--vietlaw-cloud-v2-vllm-serve-vllm.modal.run/v1`:
   ```powershell
   $env:VLLM_BASE_URL = "https://<modal-url>/v1"
   $env:VLLM_MODEL = "Qwen/Qwen2.5-7B-Instruct-AWQ"
   $env:VLLM_API_KEY = "<your-strong-key>"
   $env:VLLM_WAKE_TIMEOUT_SEC = "120"
   ```
   - Khi gọi `POST /api/v1/model/wake`, Backend sẽ tự động poll `/models` trong tối đa `VLLM_WAKE_TIMEOUT_SEC` để vượt qua giai đoạn cold-start của container Serverless.
   - **Chế độ bảo vệ không cold-start:** đặt `$env:MODAL_MIN_CONTAINERS="1"; $env:VLLM_ENFORCE_EAGER="0"` rồi chạy lại `modal deploy`; xong buổi bảo vệ đặt lại `"0"` và deploy lại.

---

## 6. Lớp 2: Điều Khiển RunPod Bằng 1 Lệnh PowerShell (`runpod_ctl.py`)

```powershell
$env:RUNPOD_API_KEY = "<your-runpod-api-key>"

# Kiểm tra payload tạo Pod (ẩn bí mật)
.\.venv\Scripts\python.exe VietLawAssist_Cloud_V2\deploy\runpod_ctl.py create --gpu-preset 4090 --dry-run

# Tạo Pod thật (tự sinh VLLM_API_KEY và in sẵn lệnh PowerShell)
.\.venv\Scripts\python.exe VietLawAssist_Cloud_V2\deploy\runpod_ctl.py create --gpu-preset 4090

# Theo dõi trạng thái & chi phí
.\.venv\Scripts\python.exe VietLawAssist_Cloud_V2\deploy\runpod_ctl.py status

# Dừng vĩnh viễn ngay sau phiên ($0.00/giờ)
.\.venv\Scripts\python.exe VietLawAssist_Cloud_V2\deploy\runpod_ctl.py terminate --pod-id <pod_id>
```

*Lưu ý tương thích phần cứng:* Cờ `--kv-cache-dtype fp8` chỉ bật trên `4090` / `L4` (Ada/Hopper+); mặc định dùng `auto` và bị chặn trên `3090` / `T4`.

---

## 7. Đo Hiệu Năng Thực Chiến (`bench_cloud_llm.py`)

```powershell
# Đo trực tiếp vLLM (TTFT p50/p95, Latency p50/p95, tok/s)
.\.venv\Scripts\python.exe VietLawAssist_Cloud_V2\deploy\bench_cloud_llm.py --target vllm --base-url $env:VLLM_BASE_URL --model $env:VLLM_MODEL --api-key $env:VLLM_API_KEY --runs 8 --concurrency 2

# Đo đầu-cuối qua Backend Cloud V2 SSE (8 events)
.\.venv\Scripts\python.exe VietLawAssist_Cloud_V2\deploy\bench_cloud_llm.py --target backend --base-url http://127.0.0.1:8012 --runs 4 --concurrency 1
```

---

## 8. Chuyển Sang Trọng Số Fine-Tune `C4` Tiếng Việt AWQ

Sau khi hoàn tất Phase 4B trên Kaggle (`C4`), xuất bản AWQ hiệu chuẩn trên 128 mẫu pháp lý tiếng Việt bằng công cụ sẵn có:
```powershell
python VietLawAssist_Cloud_V2/training/export_gguf_awq_v2.py --mode awq --tag c4 --push-to-hub <your-hf-user>/vietlaw-c4-awq-7b
```
Sau đó chỉ cần cập nhật `$env:VLLM_MODEL = "<your-hf-user>/vietlaw-c4-awq-7b"` (kèm `HF_TOKEN` trong Modal Secret hoặc RunPod env) mà không cần sửa bất kỳ dòng code backend hay RAG nào.
