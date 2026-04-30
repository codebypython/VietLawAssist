@echo off
chcp 65001 > nul
echo =======================================================================
echo   VIETLAWASSIST UNIFIED - KHOI CHAY DONG THOI TOAN BO HE THONG (start_all)
echo =======================================================================
echo.

cd /d "%~dp0"

echo [1/3] Khoi dong AI Model Server (C++ AVX2 port 8088)...
start "VietLaw - GGUF AI Server" cmd /k "engine\serving\run_model_server.bat %*"

echo [2/3] Khoi dong FastAPI Backend (port 8000)...
start "VietLaw - FastAPI Backend" cmd /k "set VIETLAW_AUTO_SPAWN_DAEMON=0 && call .venv\Scripts\activate.bat && uvicorn engine.app.main:app --host 0.0.0.0 --port 8000 --reload"

echo [3/3] Khoi dong Frontend React SPA (port 5173)...
if exist "engine\frontend\package.json" (
    start "VietLaw - React Frontend" cmd /k "cd engine\frontend && npm run dev"
) else (
    echo     -^> Thu muc frontend chua co package.json.
)

echo.
echo =======================================================================
echo   HE THONG ENTERPRISE WEB-APP DA DUOC KHOI DONG!
echo   - Ban lam viec AI:    http://localhost:5173 (hoac http://localhost:8000)
echo   - Phap dien ^& RAG:    http://localhost:5173/corpus
echo   - Giao trinh ^& Barem: http://localhost:5173/curriculum
echo   - Phong kiem chung:   http://localhost:5173/verifiers
echo   - Telemetry / Demo:   http://localhost:5173/telemetry (hoac /demo)
echo   - Backend Swagger:    http://localhost:8000/docs
echo   - GGUF 3B Server:     http://localhost:8088/health
echo =======================================================================
