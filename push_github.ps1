# 一键推送到 GitHub（首次使用前先在浏览器里登录一次）
# 用法：
#   1) 登录（任选其一）
#        .\push_github.ps1 -Login
#        或 $env:GH_TOKEN="ghp_xxx" 后再运行本脚本
#   2) 推送
#        .\push_github.ps1 -Repo my-butler
#        或 .\push_github.ps1 -Repo my-butler -Private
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
