@echo off
chcp 65001 > nul
echo =======================================================================
echo   SYSTEM X-RAY // OBSERVABILITY CONSOLE (PORT 8099)
echo =======================================================================
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python -m observability.server --host 127.0.0.1 --port 8099
