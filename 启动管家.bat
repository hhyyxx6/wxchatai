@echo off
REM ============================================================================
REM  启动管家.bat  —— 源码版「一键启动」（面向普通用户，Bot + 网页一起起）
REM
REM  文件作用：第一次用这个项目时双击它就够了。它会自己把环境备齐，不需要先懂 Python。
REM            打包成 exe 的用户不用这个，那个走 launcher.py。
REM
REM  它按顺序做 7 件事（每一步都在兜一种常见错）：
REM    1. 找 Python：优先 py -3.11，退到 python；都找不到就明确提示去装 3.11。
REM    2. 建 .venv：不存在才建，已存在直接复用（不会每次重装）。
REM    3. 装依赖：先走阿里云镜像（国内快），失败自动回退官方源。
REM    4. 补装检测：import wechatauto, openai 探一下，缺了就再装一次。
REM    5. 设环境变量：PYTHONUTF8 / PYTHONIOENCODING / WECHATAUTO_RHYTHM=off
REM       （关掉底层自带节奏，避免和本项目的拟人节奏打架）。
REM    6. 端口检查：8123 已在监听说明管家已开跑，只打开网页不再启第二个（防 UIA 双开）。
REM    7. 启动：run_all.py --config butler_config.json --port 8123
REM       —— Bot 实时收发 + 本地网页面板，两者共用一个微信连接。
REM
REM  自检开关：设 BUTLER_DRYRUN=1 只验证环境、不启动。
REM  退出方式：在这个窗口按 Ctrl+C。
REM
REM  和 Run_Butler.bat 的区别：那个只跑 Bot、面向开发者、不做环境准备；
REM                            这个 Bot+网页、自动装环境、面向普通用户。
REM ============================================================================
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
