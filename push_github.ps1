# ============================================================================
#  push_github.ps1 —— 把本项目推到 GitHub 的一键脚本
#
#  文件作用：省去手敲一串 git / gh 命令。首次用 -Login 走网页授权，之后直接跑即可。
#
#  参数：
#    -Repo <名字>   仓库名，默认 miaobutler（本仓库实际发布名是 wxchatai，按需传参）
#    -Private       建成私有仓库（默认公开）
#    -Login         强制走 gh 网页登录流程
#
#  行为：
#    1. -Login 时执行 gh auth login（https + 网页授权）；
#    2. 否则先检查 gh auth status 或 $env:GH_TOKEN，没登录则提示；
#    3. 远端还没建 → gh repo create --source . --remote origin --push 一步到位；
#       已建 → git push -u origin main；
#    4. 最后 gh repo view --web 打开浏览器确认。
#
#  必须注意的坑（本机实测）：
#    系统走 127.0.0.1:7897 代理，而 gh / git **不读 Windows 系统代理设置**，
#    不设代理时访问 GitHub 会直接超时。先执行：
#        $env:HTTPS_PROXY="http://127.0.0.1:7897"; $env:HTTP_PROXY="http://127.0.0.1:7897"
#    代理端口不同就改这里（本脚本在调用 gh 前已设好）。
#
#  用法：
#    1) 登录（任选其一）
#         .\push_github.ps1 -Login
#         或 $env:GH_TOKEN="ghp_xxx" 后再运行本脚本
#    2) 推送
#         .\push_github.ps1 -Repo my-butler
#         或 .\push_github.ps1 -Repo my-butler -Private
# ============================================================================
param(
  [string]$Repo = "miaobutler",
  [switch]$Private,
  [switch]$Login
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

if ($Login) {
  gh auth login --hostname github.com --git-protocol https --web
  gh auth status
  return
}

if (-not (gh auth status 2>&1 | Select-String -Quiet "Logged in")) {
  if (-not $env:GH_TOKEN) { throw "未登录 GitHub：先运行 .\push_github.ps1 -Login，或设置 `$env:GH_TOKEN" }
}

# 仓库已提交完成，这里只补 remote 并推送
$existing = git remote get-url origin 2>$null
if (-not $existing) {
  $vis = if ($Private) { "--private" } else { "--public" }
  gh repo create $Repo $vis --source . --remote origin --push
} else {
  git push -u origin main
}

gh repo view --web
