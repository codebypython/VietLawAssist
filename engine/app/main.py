"""
VietLawAssist Unified — FastAPI Master Backend Application (main.py)
===================================================================
Đồ án Chuyên ngành PBL6 — Khoa CNTT — Trường ĐH Bách Khoa (ĐH Đà Nẵng)
"""

import os
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, FileResponse
from engine.app.api.v1.router import api_router
from engine.app.services.daemon_manager import daemon_manager

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Quản lý vòng đời FastAPI:
    - Khi khởi động: Tự động kiểm tra và spawn daemon llama-server nếu cần.
    - Khi tắt: Dọn dẹp tiến trình an toàn.
    """
    auto_spawn = os.getenv("VIETLAW_AUTO_SPAWN_DAEMON", "1") == "1"
    if auto_spawn:
        daemon_manager.start_daemon(model_type="3b")
    yield
    daemon_manager.stop_daemon()


app = FastAPI(
    title="VietLawAssist Unified API",
    version="4.0.0",
    description="Trợ lý AI Hỗ trợ Học tập & Giải đề Pháp luật Đại cương Chuẩn Barem DUT",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)

# Cấu hình CORS chặt chẽ tuân thủ chuẩn W3C RFC 6454 (Khắc phục A1)
ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "http://localhost:8088",
    "http://127.0.0.1:8088",
]
env_origins = os.getenv("VIETLAW_ALLOWED_ORIGINS")
if env_origins:
    ALLOWED_ORIGINS.extend([o.strip() for o in env_origins.split(",") if o.strip()])

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "X-RateLimit-Limit",
        "X-RateLimit-Remaining",
        "X-RateLimit-Reset",
        "Retry-After",
    ],
)

# Gắn router API v1
app.include_router(api_router, prefix="/api/v1")


@app.get("/health", tags=["Health"])
async def health_check():
    """Kiểm tra tình trạng sức khỏe tổng thể của hệ thống Backend."""
    return {
        "status": "healthy",
        "service": "VietLawAssist Unified",
        "version": "4.0.0",
        "institution": "Khoa CNTT - ĐHBK Đà Nẵng",
        "docs": "/docs"
    }


# Phục vụ Frontend React SPA nếu đã được build
if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_react_app(full_path: str):
    # Tránh chặn các đường dẫn API và tài liệu OpenAPI
    if (
        full_path.startswith("api/")
        or full_path.startswith("docs")
        or full_path.startswith("redoc")
        or full_path.startswith("openapi.json")
    ):
        return JSONResponse(status_code=404, content={"detail": "Not Found"})
    if FRONTEND_DIST.exists():
        dist_root = FRONTEND_DIST.resolve()
        candidate = (dist_root / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(dist_root):
            return FileResponse(str(candidate))
        index_file = dist_root / "index.html"
        if index_file.exists():
            return FileResponse(str(index_file))
    return JSONResponse(status_code=404, content={"detail": "Frontend build index.html not found"})
