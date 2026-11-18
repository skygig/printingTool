#!/bin/bash
# Change directory to the workspace folder
cd "$(dirname "$0")"

echo "========================================="
echo " RMS ODM (Operational Data Management)   "
echo "========================================="
echo ""

# Check if venv is missing or invalid (e.g. copied from Windows)
if [ -d "venv" ] && [ ! -f "venv/bin/python3" ]; then
    echo "Detected incompatible virtual environment (e.g. from Windows). Rebuilding..."
    rm -rf venv
fi

if [ ! -d "venv" ]; then
    echo "Virtual environment (venv) not found. Initializing..."
    python3 -m venv venv
    if [ $? -ne 0 ]; then
        echo "Error: Failed to create virtual environment."
        read -p "Press Enter to exit..."
        exit 1
    fi
    ./venv/bin/python3 -m pip install --upgrade pip
fi

# Check and auto-install missing dependencies
./venv/bin/python3 -c "import flask, openpyxl, reportlab, docx, werkzeug, pymongo, dns, pypdf" 2>/dev/null
if [ $? -ne 0 ]; then
    echo "Missing dependencies detected. Installing required packages..."
    if [ -f "requirements.txt" ]; then
        ./venv/bin/python3 -m pip install -r requirements.txt
    else
        ./venv/bin/python3 -m pip install Flask openpyxl reportlab python-docx werkzeug pymongo dnspython pypdf
    fi
    if [ $? -ne 0 ]; then
        echo "Error: Failed to install dependencies."
        read -p "Press Enter to exit..."
        exit 1
    fi
fi

# Reuse an existing RMS window without terminating another process.
if ./venv/bin/python3 -c "import json,urllib.request,webbrowser; response=json.load(urllib.request.urlopen('http://127.0.0.1:5001/api/health', timeout=2)); assert response.get('application') == 'rms-odm'; webbrowser.open_new('http://localhost:5001')" 2>/dev/null; then
    exit 0
fi

echo "Starting Flask web server on port 5001..."
echo "This window will remain active. To stop the server, press Ctrl+C."
echo ""
./venv/bin/python3 app.py
if [ $? -ne 0 ]; then
    echo ""
    echo "Server process stopped with an error."
    read -p "Press Enter to exit..."
fi
