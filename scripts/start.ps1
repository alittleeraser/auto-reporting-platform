param(
    [int]$Port = 8000,
    [string]$Python = $(if ($env:RPT_PYTHON) { $env:RPT_PYTHON } else { "python" })
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$env:PYTHONUTF8 = "1"

if (-not (Test-Path (Join-Path $Root "web\dist\index.html"))) {
    throw "未找到 web\dist。请先运行 scripts/setup.ps1，或在 web 目录执行 npm install 与 npm run build。"
}
if (-not (Test-Path (Join-Path $Root ".env"))) {
    Write-Host "提示：尚未检测到 .env，将使用环境变量或内置默认连接。" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "  自动填报平台 · 本地受控演示" -ForegroundColor Cyan
Write-Host "  浏览器打开  http://127.0.0.1:$Port"
Write-Host "  接口文档    http://127.0.0.1:$Port/docs"
Write-Host "  本地合成演示账号  admin / Demo@2026（管理员），viewer / Demo@2026（只读）"
Write-Host "  以上是虚构账号；请勿把演示口令用于生产环境。"
Write-Host "  按 Ctrl+C 停止服务"
Write-Host ""

Write-Host "  正在检查数据库迁移…" -ForegroundColor DarkGray
& $Python -m app.migrate
if ($LASTEXITCODE -ne 0) { throw "数据库迁移失败。请确认 SQL Server 可用，并确认 .env 中 RPT_SQL_SERVER、RPT_META_DB 和数据库权限。" }

& $Python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
