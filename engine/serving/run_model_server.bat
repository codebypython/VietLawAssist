@echo off
chcp 65001 >nul
echo ==============================================================================
echo   VietLawAssist Unified: Khoi Chay Local GGUF Model Server (Port 8088)
echo ==============================================================================

cd /d "%~dp0\..\.."

set "MODEL_TAG="
set "CUSTOM_LORA="
set "STANDALONE_MODE=0"
set "NATIVE_LORA_MODE=0"

:parse_args
if "%~1"=="" goto after_args
if /i "%~1"=="7b" (
    set "MODEL_TAG=7b"
) else if /i "%~1"=="3b" (
    set "MODEL_TAG=3b"
) else if /i "%~1"=="3b_lora" (
    set "MODEL_TAG=3b"
    set "NATIVE_LORA_MODE=1"
) else if /i "%~1"=="7b_lora" (
    set "MODEL_TAG=7b"
    set "NATIVE_LORA_MODE=1"
) else if /i "%~1"=="native_lora" (
    set "NATIVE_LORA_MODE=1"
) else if /i "%~1"=="lora" (
    set "NATIVE_LORA_MODE=1"
) else if /i "%~1"=="--standalone" (
    set "STANDALONE_MODE=1"
) else if /i "%~1"=="-s" (
    set "STANDALONE_MODE=1"
) else if /i "%~1"=="--lora" (
    if not "%~2"=="" (
        set "CUSTOM_LORA=%~2"
        shift
    )
)
shift
goto parse_args
:after_args

if "%MODEL_TAG%"=="" set "MODEL_TAG=3b"

set "SERVER_BIN=engine\serving\bin\llama-server.exe"

if not exist "%SERVER_BIN%" (
    where llama-server.exe >nul 2>nul
    if %errorlevel% equ 0 (
        set "SERVER_BIN=llama-server.exe"
    ) else (
        echo [THONG BAO] Chua tim thay llama-server.exe trong engine\serving\bin\ hoac PATH.
        echo He thong Backend co che do Tu dong Fallback (Symbolic ^& Pattern Engine),
        echo giup ban van demo day du tinh nang tren moi may tinh ma khong can GPU.
        echo.
        echo Neu muon chay GGUF cuc bo:
        echo 1. Tai llama.cpp release danh cho Windows tu GitHub.
        echo 2. Chep llama-server.exe vao engine\serving\bin\
        echo 3. Dat file model GGUF vao engine\serving\models\
        pause
        exit /b 0
    )
)

set "BASE_MODEL_NAME=qwen2.5-%MODEL_TAG%-instruct-q4_k_m.gguf"
set "MERGED_MODEL_NAME=qwen2.5-%MODEL_TAG%-vietlaw-q4_k_m.gguf"
set "LORA_NAME=vietlaw_lora_%MODEL_TAG%.gguf"

set "BASE_MODEL_PATH=engine\serving\models\%BASE_MODEL_NAME%"
set "MERGED_MODEL_PATH=engine\serving\models\%MERGED_MODEL_NAME%"

if not "%CUSTOM_LORA%"=="" (
    set "LORA_PATH=%CUSTOM_LORA%"
) else (
    set "LORA_PATH=engine\serving\models\%LORA_NAME%"
)

set "RUN_MODEL="
set "LORA_ARG="

if "%NATIVE_LORA_MODE%"=="1" (
    if exist "%BASE_MODEL_PATH%" (
        if exist "%LORA_PATH%" (
            set "RUN_MODEL=%BASE_MODEL_PATH%"
            set "LORA_ARG=--lora %LORA_PATH%"
            echo [OK] Che do Native LoRA Serving: Base=%BASE_MODEL_PATH% + LoRA=%LORA_PATH%
        ) else (
            echo [LOI] Che do Native LoRA yeu cau file adapter: %LORA_PATH%
        )
    ) else (
        echo [LOI] Che do Native LoRA yeu cau Base Model: %BASE_MODEL_PATH%
        echo       Chay: python academic_governance\scripts\download_base_gguf.py --model %MODEL_TAG%
    )
) else (
    if exist "%MERGED_MODEL_PATH%" (
        set "RUN_MODEL=%MERGED_MODEL_PATH%"
        echo [OK] Tim thay Pre-merged Model: %MERGED_MODEL_PATH%
        if not "%CUSTOM_LORA%"=="" (
            echo [OK] Kem theo Custom LoRA: %CUSTOM_LORA%
            set "LORA_ARG=--lora %CUSTOM_LORA%"
        )
    ) else if exist "%BASE_MODEL_PATH%" (
        set "RUN_MODEL=%BASE_MODEL_PATH%"
        if "%STANDALONE_MODE%"=="1" (
            echo [OK] Che do Standalone duoc bat: Chi chay Base Model [%MODEL_TAG%], bo qua LoRA.
        ) else if exist "%LORA_PATH%" (
            echo [OK] Tim thay Base Model: %BASE_MODEL_PATH%
            echo [OK] Phat hien Native LoRA Adapter: %LORA_PATH%
            set "LORA_ARG=--lora %LORA_PATH%"
        ) else (
            echo [LUU Y] Tim thay Base Model nhung chua co file LoRA: %LORA_PATH%
            echo He thong se khoi chay voi Base Model [%MODEL_TAG% Standalone].
        )
    )
)

if "%RUN_MODEL%"=="" (
    echo [CANH BAO] Khong tim thay file model hop le cho che do %MODEL_TAG% trong engine\serving\models\
    echo.
    if exist "%LORA_PATH%" (
        echo [OK] Da co san file LoRA Adapter: %LORA_PATH%
        echo -^> Ban chi can tai Base Model %MODEL_TAG%: %BASE_MODEL_NAME%
        echo    Chay: python academic_governance\scripts\download_base_gguf.py --model %MODEL_TAG%
    ) else (
        echo Vui long chuan bi cac file sau:
        echo 1. Base Model [%MODEL_TAG%]: %BASE_MODEL_NAME%
        echo    -^> Chay: python academic_governance\scripts\download_base_gguf.py --model %MODEL_TAG%
        echo 2. LoRA Adapter: %LORA_NAME%
        echo    -^> Dat vao: engine\serving\models\%LORA_NAME%
        echo [Hoac dat file Merged Model: %MERGED_MODEL_NAME%]
    )
    pause
    exit /b 1
)

set "TOTAL_CTX=16384"
set "NP_SLOTS=2"
if /i "%MODEL_TAG%"=="7b" (
    set "TOTAL_CTX=8192"
    set "NP_SLOTS=1"
)

set "NGL_ARG="
if exist "engine\serving\bin\ggml-cuda.dll" (
    nvidia-smi >nul 2>nul
    if %errorlevel% equ 0 (
        if /i "%MODEL_TAG%"=="7b" (
            set "NGL_ARG=-ngl 18"
        ) else (
            set "NGL_ARG=-ngl 36"
        )
    )
)

echo Dang khoi chay llama-server (%MODEL_TAG%) tai cong 8088 (Slot Context: 8192, Total KV: %TOTAL_CTX%, Parallel: %NP_SLOTS%, Threads: 6, GPU: %NGL_ARG%)...
if not "%LORA_ARG%"=="" (
    echo Command: "%SERVER_BIN%" -m "%RUN_MODEL%" %LORA_ARG% %NGL_ARG% --port 8088 -c %TOTAL_CTX% -np %NP_SLOTS% -t 6 --host 127.0.0.1
    "%SERVER_BIN%" -m "%RUN_MODEL%" %LORA_ARG% %NGL_ARG% --port 8088 -c %TOTAL_CTX% -np %NP_SLOTS% -t 6 --host 127.0.0.1
) else (
    echo Command: "%SERVER_BIN%" -m "%RUN_MODEL%" %NGL_ARG% --port 8088 -c %TOTAL_CTX% -np %NP_SLOTS% -t 6 --host 127.0.0.1
    "%SERVER_BIN%" -m "%RUN_MODEL%" %NGL_ARG% --port 8088 -c %TOTAL_CTX% -np %NP_SLOTS% -t 6 --host 127.0.0.1
)
pause
