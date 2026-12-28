# Tài liệu Phân tích & Thiết kế Hệ thống VietLawAssist (OOAD — 5 Tầng)

> **Hệ thống:** VietLawAssist Cloud V2 — Trợ lý AI Ôn thi & Giải đề Pháp luật Đại cương Chuẩn Barem DUT  
> **Web Public:** `https://kien1152005--vietlaw.us-east.modal.run`  
> **Phạm vi tài liệu:** Đặc tả toàn bộ chức năng nghiệp vụ và luồng kỹ thuật theo hướng **từ ngoài vào trong, từ tổng quát tới chi tiết, từ nghiệp vụ tới kỹ thuật**, làm chuẩn đối chiếu cho kế hoạch tối ưu tốc độ và hoàn thiện sản phẩm.

---

## 1. Bản đồ Đọc Tài liệu (5 Tầng OOAD)

```mermaid
flowchart TD
    L1["Tầng 1: Ngữ cảnh & Tác nhân\n(01_BUSINESS_CONTEXT_USECASES.md)\n5 Tác nhân · 7 Miền nghiệp vụ · 28 Use Cases"]
    L2["Tầng 2: Luồng Hoạt động & Trạng thái\n(02_BUSINESS_FLOWS_AND_DOMAIN.md)\n6 Activity Diagrams · 3 State Machines"]
    L3["Tầng 3: Mô hình Miền & Lớp OOAD\n(02_BUSINESS_FLOWS_AND_DOMAIN.md)\nER Diagram · Backend/Frontend Class Diagram"]
    L4["Tầng 4: Tuần tự Kỹ thuật & Triển khai\n(03_TECHNICAL_SEQUENCES_AND_ARCH.md)\n4 Sequence Diagrams · Modal Serverless Topology"]
    L5["Tầng 5: Tốc độ Thực tế & Kế hoạch Nâng cấp\n(03_TECHNICAL_SEQUENCES_AND_ARCH.md + UPGRADE_IMPLEMENTATION_PLAN.md)\nĐo lường độ trễ thực tế · 4 Pha triển khai"]

    L1 --> L2 --> L3 --> L4 --> L5
```

| STT | Tài liệu | Nội dung chính | Đối tượng đọc |
| :---: | :--- | :--- | :--- |
| **01** | [01_BUSINESS_CONTEXT_USECASES.md](./01_BUSINESS_CONTEXT_USECASES.md) | Sơ đồ ngữ cảnh, 5 tác nhân, ma trận RBAC & 3 gói SaaS (`FREE/PLUS/PRO`), danh mục 7 miền nghiệp vụ (`BC-01..BC-07`), 28 Use Cases và ánh xạ đủ 42 API endpoints | PM, Hội đồng, BA, Dev |
| **02** | [02_BUSINESS_FLOWS_AND_DOMAIN.md](./02_BUSINESS_FLOWS_AND_DOMAIN.md) | 6 sơ đồ hoạt động nghiệp vụ (`Activity`), 3 máy trạng thái (`UpgradeOrder`, `GPUWorker`, `ChatTurn`), sơ đồ thực thể (`ER`) và sơ đồ lớp (`Class Diagram`) | Kiến trúc sư, Dev BE/FE |
| **03** | [03_TECHNICAL_SEQUENCES_AND_ARCH.md](./03_TECHNICAL_SEQUENCES_AND_ARCH.md) | 4 sơ đồ tuần tự kỹ thuật (`Chat SSE`, `Compare 2-4 SSE`, `Auth Token v2`, `Admin SSRF/Config`), kiến trúc triển khai Modal Cloud, bảng đo tốc độ & các nút cổ chai thực tế | Tech Lead, DevOps, Dev |
| **04** | [UPGRADE_IMPLEMENTATION_PLAN.md](./UPGRADE_IMPLEMENTATION_PLAN.md) | Kế hoạch nâng cấp 4 pha: Tối ưu tốc độ thực tế (`FTS5-fast`, HTTP/client cache, smart RAG routing, chunking), sửa dữ liệu & responsive, nâng tầm Auth/Billing/History/Follow-up, và PRO/Admin Model Showcase | Toàn nhóm triển khai |

---

## 2. Quy mô Hệ thống Hiện tại (Đã xác minh trên Code & Production)

- **Tác nhân (Actors):** 5 vai trò (`Guest`, `Student [FREE/PLUS/PRO]`, `Reviewer`, `Team Member`, `Super Admin`).
- **Miền chức năng nghiệp vụ:** 7 miền (`BC-01` Định danh/Bảo mật → `BC-07` Quản trị Vận hành & Hạ tầng).
- **Giao diện API:** 42 endpoints REST & SSE trên FastAPI + Pure ASGI `OpsGateMiddleware`.
- **Kho tri thức pháp lý:** 19 văn bản quy phạm pháp luật / **913 điều luật** + **77 mục giáo trình** thuộc 10 chương (`SQLite FTS5` + `BAAI/bge-m3` + `BAAI/bge-reranker-v2-m3`).
- **Mô hình AI phục vụ:** 4 mô hình chuẩn hóa tên (`VietLaw 3B - beta`, `VietLaw 7B - beta`, `VietLaw 7B - Tiêu chuẩn`, `VietLaw 14B - Chuyên sâu`) + chế độ So sánh song song 2–4 mô hình.
- **Độ phủ kiểm thử tự động:** **246 Pytest** (Backend, Symbolic, RAG, Auth/RBAC, Admin CRUD/SSRF) + **190 Frontend Unit Tests** + TypeScript strict (`tsc --noEmit`).
