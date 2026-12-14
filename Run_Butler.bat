@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [错误] 未找到虚拟环境 .venv
  echo 请先运行:  powershell -ExecutionPolicy Bypass -File scripts\setup_env.ps1
  pause
  exit /b 1
)
".venv\Scripts\python.exe" scripts\run_real.py --config butler_config.json
pause
