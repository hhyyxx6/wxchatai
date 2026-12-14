@echo off
REM ============================================================================
REM  Run_Butler.bat  —— 开发者用的最小启动脚本：只跑 Bot，不开网页
REM
REM  文件作用：给已经配好 .venv 的人一个双击入口。相比 启动管家.bat，它不做
REM            环境检测、不装依赖、不起网页，出错就直接报错退出——调试时干扰最少。
REM
REM  它做什么：
REM    1. 切到本文件所在目录（保证相对路径都对）；
REM    2. 检查 .venv 是否存在，没有就提示该跑哪个脚本，然后退出；
REM    3. 用 .venv 的 python 执行 scripts\run_real.py --config butler_config.json。
REM       run_real.py 会从相邻的 wxchatai-master 借大模型配置（不打印密钥）。
REM
REM  什么时候用它：改完代码想看真实收发，且暂时不需要网页面板。
REM  需要网页面板时改用 启动管家.bat（它跑 run_all.py，Bot + 网页一起起）。
REM ============================================================================
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [错误] 未找到虚拟环境 .venv
  echo 请先运行:  powershell -ExecutionPolicy Bypass -File scripts\setup_env.ps1
  pause
  exit /b 1
)
".venv\Scripts\python.exe" scripts\run_real.py --config butler_config.json
pause
