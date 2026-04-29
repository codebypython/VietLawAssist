@echo off
chcp 65001 > nul
echo =======================================================================
echo   VIETLAWASSIST UNIFIED - HE THONG KHOI TAO TU DONG (1-CLICK SETUP)
echo =======================================================================
echo.

cd /d "%~dp0"

:: 1. Uu tien Python 3.11 chuan tren Windows thay vi MSYS2 / MinGW
set "PYTHON_EXE=python"
where py.exe >nul 2>nul
if %errorlevel% equ 0 (
    set "PYTHON_EXE=py -3.11"
)

echo [1/3] Kiem tra va khoi tao Virtual Environment...
if not exist ".venv\Scripts\activate.bat" (
    if exist ".venv" rd /s /q ".venv"
    echo     * Dang tao moi Virtual Environment [.venv] bang Python chuan...
    "%PYTHON_EXE%" -m venv .venv
    if not exist ".venv\Scripts\activate.bat" (
        echo [LOI] Khong the tao .venv hop le. Vui long kiem tra lai trinh thong dich Python!
        pause
        exit /b 1
    )
    echo     * Da tao moi thanh cong thu muc .venv chuan Windows.
) else (
    echo     * .venv da ton tai va hop le.
)

echo [2/3] Cai dat thu vien phu thuoc...
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -e ".[dev]"

echo [3/4] Kiem tra CSDL va llama-server C++ Runtime...
if not exist "engine\data\db\law_corpus.db" (
    echo     * [CANH BAO] CSDL chua co, vui long kiem tra hoac copy law_corpus.db vao engine\data\db\
) else (
    echo     * [OK] Tim thay CSDL Phap luat: engine\data\db\law_corpus.db
)

if not exist "engine\serving\bin\llama-server.exe" (
    echo     * [CANH BAO] Chua tim thay llama-server.exe trong engine\serving\bin\
    echo       - Backend van tu dong chay Fallback Statutory RAG Engine.
) else (
    echo     * [OK] Tim thay llama-server.exe AVX2 trong engine\serving\bin\
)

echo [4/4] Kiem tra Danh muc Mo hinh (Serving Models Inventory)...
if not exist "engine\serving\models\qwen2.5-3b-vietlaw-q4_k_m.gguf" (
    if exist "academic_governance\result-training\qwen2.5-3b-vietlaw-q4_k_m.gguf" (
        echo     * [PHUC HOI] Phat hien model tai academic_governance\result-training\, dang sao chep vao engine\serving\models\...
        copy "academic_governance\result-training\qwen2.5-3b-vietlaw-q4_k_m.gguf" "engine\serving\models\" >nul
    )
)

if exist "engine\serving\models\qwen2.5-3b-vietlaw-q4_k_m.gguf" (
    echo     * [OK] Tim thay Pre-merged Model 3B: engine\serving\models\qwen2.5-3b-vietlaw-q4_k_m.gguf
) else (
    echo     * [LUU Y] Chua co tệp Pre-merged 3B: engine\serving\models\qwen2.5-3b-vietlaw-q4_k_m.gguf
)

if exist "engine\serving\models\vietlaw_lora_3b.gguf" (
    echo     * [OK] Tim thay LoRA Adapter 3B: engine\serving\models\vietlaw_lora_3b.gguf
)

if exist "engine\serving\models\vietlaw_lora_7b.gguf" (
    echo     * [OK] Tim thay LoRA Adapter 7B: engine\serving\models\vietlaw_lora_7b.gguf
)

if exist "engine\serving\models\qwen2.5-7b-instruct-q4_k_m.gguf" (
    echo     * [OK] Tim thay Base Model 7B: engine\serving\models\qwen2.5-7b-instruct-q4_k_m.gguf
) else (
    echo     * [THONG BAO] De chay che do 7B Pro Native LoRA:
    echo       Chay: python academic_governance\scripts\download_base_gguf.py --model 7b
)

echo.
echo =======================================================================
echo   THIET LAP HOAN TAT!
echo   - Chay "start_all.bat" hoac "run_all.bat" de khoi dong toan bo he thong.
echo   - Chay "engine\serving\run_model_server.bat 3b" de test rieng Model Server.
echo =======================================================================
pause
