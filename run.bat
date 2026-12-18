@echo off
setlocal
if not exist "venv\Scripts\python.exe" (
    echo Virtual environment not found. Please run install.bat first.
    exit /b 1
)

if not exist ".env" (
    copy .env.example .env >nul
)

echo Starting GSTFlow at http://127.0.0.1:8000 ...
venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
endlocal
