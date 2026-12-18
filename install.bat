@echo off
setlocal
echo === GSTFlow Windows Installation ===

if not exist "venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    python -m venv venv
    if errorlevel 1 (
        echo Failed to create virtual environment. Ensure Python 3.10+ is installed and on PATH.
        exit /b 1
    )
)

echo Upgrading pip and installing dependencies...
venv\Scripts\python.exe -m pip install --upgrade pip
venv\Scripts\pip.exe install -r requirements.txt
if errorlevel 1 (
    echo Dependency installation failed.
    exit /b 1
)

if not exist ".env" (
    echo Creating .env from .env.example...
    copy .env.example .env >nul
)

echo Initializing SQLite database and demo seed data...
venv\Scripts\python.exe scripts\init_db.py
if errorlevel 1 (
    echo Database initialization failed.
    exit /b 1
)

if not exist "sample_data\ground_truth.json" (
    echo Generating 160 synthetic sample invoices...
    venv\Scripts\python.exe scripts\generate_samples.py --count 160 --seed 42
)

echo Loading starter synthetic invoices into demo database...
venv\Scripts\python.exe scripts\seed_demo_invoices.py

echo.
echo GSTFlow installation complete.
echo Run run.bat to start the server at http://127.0.0.1:8000
endlocal
