@echo off
cd /d "%~dp0"
echo Stopping RMS ODM (Operational Data Management) on port 5001...
set "found="
powershell -NoProfile -Command "try { $health = Invoke-RestMethod 'http://127.0.0.1:5001/api/health' -TimeoutSec 2; if ($health.application -ne 'rms-odm') { exit 1 } } catch { exit 1 }" >nul 2>&1
if errorlevel 1 (
    echo RMS ODM is not running on port 5001.
    pause
    exit /b 0
)

for /f "tokens=5" %%a in ('netstat -ano ^| findstr /C:":5001 " ^| findstr LISTENING') do (
    taskkill /f /pid %%a
    set "found=1"
)

if defined found (
    echo Tool stopped successfully.
) else (
    echo Tool does not seem to be running on port 5001.
)
pause
