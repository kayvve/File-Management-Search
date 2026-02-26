@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

cd /d "%~dp0"

echo ================================================
echo File Search Tool
echo ================================================
echo.

echo Checking Python environment...
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python not found
    echo.
    echo Please install Python 3.8 or higher
    echo Download: https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
)

echo Python environment OK
echo.

echo Checking dependencies...
python -c "import PyQt5.QtCore" >nul 2>&1
if errorlevel 1 (
    echo ERROR: PyQt5 not installed
    echo.
    echo Installing PyQt5...
    echo.
    pip install PyQt5
    if errorlevel 1 (
        echo.
        echo ERROR: PyQt5 installation failed
        echo.
        pause
        exit /b 1
    )
    echo PyQt5 installed successfully
    echo.
)

echo Dependencies OK
echo.

echo Starting program...
echo.
python file_search_tool.py

if errorlevel 1 (
    echo.
    echo ERROR: Program failed to run
    echo.
    pause
    exit /b 1
)

endlocal
