@echo off
setlocal
cd /d "%~dp0"

echo ==========================================
echo   Mojing4 Mapper - Environment Setup
echo ==========================================
echo.

set "PY_CMD="
where python >nul 2>&1
if %errorlevel%==0 (
    python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
    if %errorlevel%==0 set "PY_CMD=python"
)

if "%PY_CMD%"=="" (
    where py >nul 2>&1
    if %errorlevel%==0 (
        py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
        if %errorlevel%==0 set "PY_CMD=py -3"
    )
)

if "%PY_CMD%"=="" (
    echo [ERROR] Python 3.9+ not found.
    echo Please install Python 3 from https://www.python.org/downloads/
    echo Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)

echo [OK] Found Python:
%PY_CMD% --version
echo.

echo [1/3] Checking pip...
%PY_CMD% -m ensurepip --upgrade >nul 2>&1
%PY_CMD% -m pip install --upgrade pip >nul 2>&1

echo [2/3] Installing dependencies from requirements.txt...
%PY_CMD% -m pip install -r requirements.txt
if not %errorlevel%==0 (
    echo [ERROR] Failed to install dependencies.
    pause
    exit /b 1
)

echo.
echo [3/3] Verifying installed modules...
%PY_CMD% -c "import bleak, pynput, pystray, PIL, tkinter; print('[OK] All dependencies verified!')"
if not %errorlevel%==0 (
    echo [ERROR] Dependency verification failed.
    pause
    exit /b 1
)

echo.
echo Setup complete! You can now run run.bat or main.pyw.
set /p "RUN_NOW=Launch Mojing4 Mapper now? (Y/N): "
if /i "%RUN_NOW%"=="Y" (
    start "" pythonw main.pyw
)
endlocal
