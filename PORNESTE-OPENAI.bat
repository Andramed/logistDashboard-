@echo off
setlocal
cd /d "%~dp0Toyota-OCR" || goto fail
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv || python -m venv .venv || goto fail
)
if not exist ".env" copy ".env.example" ".env" >nul
.venv\Scripts\python.exe -B start_openai.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo Pornirea s-a oprit. Verifica Python 3.12 si mesajul de mai sus.
pause
exit /b 1
