# setup_env.ps1 —— 一次性建好 Python 3.11 虚拟环境并装齐真实运行所需依赖。
#
# 文件作用：新机器 / 重装系统后的「第一步」。所有 .bat 和 scripts/*.py 都假定 .venv 已存在，
#           本脚本负责把它造出来，否则启动只会报"未找到虚拟环境 .venv"。
#
# 行为：
#   1. 若 .venv 不存在，优先用 `py -3.11` 创建（微信 UIA 依赖在 3.11 上最稳），没有 py 就退到 python；
#   2. 升级 pip；
#   3. 装 requirements.txt：先走阿里云镜像（国内快），失败自动回退官方源（保证装得完）；
#   4. 打印下一步该跑什么：先 preflight 自检，再 run_real 真实启动。
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File scripts\setup_env.ps1
#
# 与谁配合：requirements.txt 提供依赖清单；产出的 .venv 被 启动管家.bat / Run_Butler.bat /
#           launcher.py 使用；装完建议跑 butler.preflight 验证。
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "==> 检测 Python 3.11 ..."
$venvPython = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    # 优先 py -3.11
    $hasPy = Get-Command py -ErrorAction SilentlyContinue
    if ($hasPy) {
        & py -3.11 -m venv .venv
    } else {
        & python -m venv .venv
    }
}

Write-Host "==> 升级 pip ..."
& $venvPython -m pip install --upgrade pip

Write-Host "==> 安装依赖（优先阿里云镜像，失败回退官方源）..."
$args = @("-m", "pip", "install", "-r", "requirements.txt",
          "-i", "https://mirrors.aliyun.com/pypi/simple/", "--trusted-host", "mirrors.aliyun.com")
& $venvPython @args
if ($LASTEXITCODE -ne 0) {
    Write-Host "==> 镜像安装失败，改用官方源重试 ..."
    & $venvPython -m pip install -r requirements.txt
}

Write-Host ""
Write-Host "==> 环境就绪。运行自检："
Write-Host "    .venv\Scripts\python.exe -m butler.preflight --config butler_config.json --probe-chats --llm-ping"
Write-Host "==> 真实启动："
Write-Host "    .venv\Scripts\python.exe scripts\run_real.py --config butler_config.json"
