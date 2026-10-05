@echo off
setlocal
cd /d "%~dp0"

echo =========================================
echo  RMS ODM (Operational Data Management)   
echo =========================================
echo.

:: 1. Check for conflicting process on port 5001
for /f "tokens=5" %%a in ('netstat -ano 2^>nul ^| findstr :5001 ^| findstr LISTENING') do (
    echo [INFO] Port 5001 is currently occupied by PID %%a. Freeing port...
    taskkill /f /pid %%a >nul 2>&1
    timeout /t 1 /nobreak >nul 2>&1
)

:: 2. Find available Python on the host system
set "PYTHON_CMD="
python -c "import sys" >nul 2>&1
if not errorlevel 1 (
    set "PYTHON_CMD=python"
) else (
    py -3 -c "import sys" >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_CMD=py -3"
    ) else (
        py -c "import sys" >nul 2>&1
        if not errorlevel 1 (
            set "PYTHON_CMD=py"
        )
    )
)

:: 3. Check if existing venv is valid for Windows
if exist "venv" (
    if not exist "venv\Scripts\python.exe" (
        echo [INFO] Detected incompatible virtual environment (e.g., from Mac/Linux or incomplete setup).
        echo [INFO] Re-initializing virtual environment for Windows...
        rmdir /s /q "venv"
    )
)

:: 4. Create venv if missing
if not exist "venv\Scripts\python.exe" (
    if "%PYTHON_CMD%"=="" goto :no_python_error
    echo [INFO] Virtual environment (venv) not found.
    echo [INFO] Initializing venv using %PYTHON_CMD%...
    %PYTHON_CMD% -m venv venv
    if errorlevel 1 goto :venv_error
    
    echo [INFO] Updating pip...
    call "venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
)

:: 5. Verify and install dependencies
echo [INFO] Checking required dependencies...
call "venv\Scripts\python.exe" -c "import flask, openpyxl, reportlab, docx, werkzeug, pymongo, dnspython, pypdf" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installing missing dependencies...
    if exist "requirements.txt" (
        call "venv\Scripts\python.exe" -m pip install -r requirements.txt
    ) else (
        call "venv\Scripts\python.exe" -m pip install Flask openpyxl reportlab python-docx werkzeug pymongo dnspython pypdf
    )
    if errorlevel 1 goto :install_error
)

:: 6. Launch the application
echo.
echo =========================================
echo  Starting Flask web server on port 5001...
echo  Browser will open automatically at:
echo  http://localhost:5001
echo.
echo  To stop the server, press Ctrl+C.
echo =========================================
echo.

call "venv\Scripts\python.exe" app.py

echo.
echo ========================================================
echo  Application server has stopped.
echo ========================================================
pause
goto :eof

:: Error Handlers
:no_python_error
echo.
echo ========================================================
echo ERROR: Python is not installed or not in your system PATH.
echo.
echo Please install Python (3.9 - 3.12 recommended) from:
echo   https://www.python.org/downloads/
echo.
echo IMPORTANT: During setup, check the box:
echo   [x] "Add Python to PATH"
echo ========================================================
echo.
pause
exit /b 1

:venv_error
echo.
echo ========================================================
echo ERROR: Failed to create the virtual environment.
echo Please check your Python installation and folder permissions.
echo ========================================================
echo.
pause
exit /b 1

:install_error
echo.
echo ========================================================
echo ERROR: Failed to install required packages.
echo Please check your internet connection and try running
echo start_tool.bat again.
echo ========================================================
echo.
pause
exit /b 1
