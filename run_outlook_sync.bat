@echo off
cd /d "%~dp0"

:: Use virtual environment Python if available, otherwise fallback to system Python
if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" outlook_po_sync.py
) else (
    python outlook_po_sync.py
)
