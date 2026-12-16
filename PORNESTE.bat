@echo off
setlocal
cd /d "%~dp0Toyota-OCR" || goto fail
set "OPENAI_API_KEY="
set "OPENAI_PROJECT_ID="
node -v || goto fail
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv || python -m venv .venv || goto fail
)
if not exist ".env" copy ".env.example" ".env" >nul
.venv\Scripts\python.exe -B porneste.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo Verifica mesajul de mai sus, Python 3.12 si Node.js 24.
pause
exit /b 1
