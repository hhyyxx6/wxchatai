@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ============================================
echo            WeChat Butler - One-Click Start
echo ============================================
echo.

REM ---------- 1) locate Python 3.11 ----------
set "PYCMD="
where py >nul 2>&1
if not errorlevel 1 (
    py -3.11 --version >nul 2>&1
    if not errorlevel 1 set "PYCMD=py -3.11"
)
if not defined PYCMD (
    where python >nul 2>&1
    if not errorlevel 1 set "PYCMD=python"
)
if not defined PYCMD (
    echo [ERROR] Python not found. Install Python 3.11 and add it to PATH.
    pause
    exit /b 1
)

REM ---------- 2) venv ----------
set "VENVPY=.venv\Scripts\python.exe"
if not exist "%VENVPY%" (
    echo [1/3] First run: creating venv ...
    %PYCMD% -m venv .venv
    if not exist "%VENVPY%" (
        echo [ERROR] Failed to create venv.
        pause
        exit /b 1
    )
    echo [2/3] Installing dependencies via mirror - may take a while ...
    "%VENVPY%" -m pip install --upgrade pip
    "%VENVPY%" -m pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com
    if errorlevel 1 (
        echo [INFO] mirror failed, retry with default index ...
        "%VENVPY%" -m pip install -r requirements.txt
    )
)

REM ---------- 3) deps check ----------
"%VENVPY%" -c "import wechatauto, openai" >nul 2>&1
if errorlevel 1 (
    echo [2/3] Dependencies missing, installing ...
    "%VENVPY%" -m pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com
    if errorlevel 1 "%VENVPY%" -m pip install -r requirements.txt
)

REM ---------- 4) runtime env ----------
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set WECHATAUTO_RHYTHM=off

REM ---------- 5) dry-run self check ----------
if "%BUTLER_DRYRUN%"=="1" (
    echo [dry-run] environment OK, skip launch. venv=%VENVPY%
    exit /b 0
)

REM ---------- 6) port check ----------
netstat -ano | findstr ":8123" | findstr "LISTENING" >nul 2>&1
if not errorlevel 1 (
    echo [INFO] Port 8123 already listening - open Web UI instead of starting again.
    start "" "http://127.0.0.1:8123/"
    timeout /t 3 >nul
    exit /b 0
)

REM ---------- 7) start Bot + WebUI ----------
echo.
echo [3/3] Starting WeChat Butler - Bot + Web UI ...
echo        Web:  http://127.0.0.1:8123/   - browser will open
echo        Stop: press Ctrl + C in this window
echo.
"%VENVPY%" scripts\run_all.py --config butler_config.json --port 8123

echo.
echo Butler exited.
pause
