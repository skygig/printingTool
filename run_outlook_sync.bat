@echo off
setlocal
cd /d "%~dp0"

if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" outlook_po_sync.py %* >> outlook_sync.log 2>&1
) else (
    python outlook_po_sync.py %* >> outlook_sync.log 2>&1
)
exit /b %errorlevel%
