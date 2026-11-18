@echo off
setlocal
cd /d "%~dp0"

echo =========================================
echo  RMS ODM - Operational Data Management
echo =========================================
echo.

:: Reuse an existing RMS instance; never kill an unknown process on port 5001.

:: 2. Check existing venv
if not exist "venv" goto :detect_python
if exist "venv\Scripts\python.exe" goto :check_deps

echo [INFO] Incompatible or corrupted virtual environment detected.
echo [INFO] Removing old virtual environment to rebuild cleanly...
rmdir /s /q "venv"

:detect_python
set "PYTHON_CMD="
python -c "import sys" >nul 2>&1
if not errorlevel 1 (
    set "PYTHON_CMD=python"
    goto :create_venv
)

py -3 -c "import sys" >nul 2>&1
if not errorlevel 1 (
    set "PYTHON_CMD=py -3"
    goto :create_venv
)

py -c "import sys" >nul 2>&1
if not errorlevel 1 (
    set "PYTHON_CMD=py"
    goto :create_venv
)

goto :no_python_error

:create_venv
echo [INFO] Creating virtual environment using %PYTHON_CMD%...
%PYTHON_CMD% -m venv venv
if errorlevel 1 goto :venv_error

echo [INFO] Virtual environment created successfully.
echo [INFO] Upgrading pip...
call "venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1

:check_deps
echo [INFO] Checking required dependencies...
call "venv\Scripts\python.exe" -c "import flask, openpyxl, reportlab, docx, werkzeug, pymongo, dns, pypdf, win32com.client" >nul 2>&1
if not errorlevel 1 goto :start_server

echo [INFO] Installing required dependencies...
if exist "requirements.txt" goto :install_from_reqs
call "venv\Scripts\python.exe" -m pip install Flask openpyxl reportlab python-docx werkzeug pymongo dnspython pypdf
goto :check_install_result

:install_from_reqs
call "venv\Scripts\python.exe" -m pip install -r requirements.txt

:check_install_result
if errorlevel 1 goto :install_error

:start_server
call "venv\Scripts\python.exe" -c "import json,urllib.request,webbrowser; response=json.load(urllib.request.urlopen('http://127.0.0.1:5001/api/health', timeout=2)); assert response.get('application') == 'rms-odm'; webbrowser.open_new('http://localhost:5001')" >nul 2>&1
if not errorlevel 1 exit /b 0
echo.
echo =========================================
echo  Starting Flask web server on port 5001...
echo  Browser will open at: http://localhost:5001
echo  Press Ctrl+C to stop the server.
echo =========================================
echo.

call "venv\Scripts\python.exe" app.py

echo.
echo ========================================================
echo  Application server has stopped.
echo ========================================================
pause
goto :eof

:no_python_error
echo.
echo ========================================================
echo ERROR: Python is not installed or not in system PATH.
echo.
echo Please install Python 3.9 - 3.12 from:
echo   https://www.python.org/downloads/
echo.
echo IMPORTANT: During setup, make sure to check:
echo   [x] Add Python to PATH
echo ========================================================
echo.
pause
exit /b 1

:venv_error
echo.
echo ========================================================
echo ERROR: Failed to create the virtual environment.
echo Please check your Python installation permissions.
echo ========================================================
echo.
pause
exit /b 1

:install_error
echo.
echo ========================================================
echo ERROR: Failed to install required packages.
echo Please check your internet connection and try again.
echo ========================================================
echo.
pause
exit /b 1
