# 建立 Python 3.11 虚拟环境并安装依赖（真实微信联调用）
# 用法： powershell -ExecutionPolicy Bypass -File scripts\setup_env.ps1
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
