@echo off
if exist "C:\printingTool-main\" (
    cd /d "C:\printingTool-main\"
) else (
    cd /d "%~dp0"
)

:: Use virtual environment Python if available, otherwise fallback to system Python
if exist "C:\printingTool-main\venv\Scripts\python.exe" (
    "C:\printingTool-main\venv\Scripts\python.exe" outlook_po_sync.py
) else if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" outlook_po_sync.py
) else (
    python outlook_po_sync.py
)
