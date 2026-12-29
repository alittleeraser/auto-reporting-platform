param(
    [string]$Python = $(if ($env:RPT_PYTHON) { $env:RPT_PYTHON } else { "python" })
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$env:PYTHONUTF8 = "1"
$localTemp = Join-Path $Root ".tmp"
New-Item -ItemType Directory -Force -Path $localTemp | Out-Null
$env:TEMP = $localTemp
$env:TMP = $localTemp

if (-not (Test-Path (Join-Path $Root ".env"))) {
    Copy-Item -LiteralPath (Join-Path $Root ".env.example") -Destination (Join-Path $Root ".env")
    Write-Host "已从 .env.example 生成本地 .env（已忽略，不会提交）。" -ForegroundColor DarkGray
}

Write-Host "[1/4] 安装后端依赖" -ForegroundColor Cyan
$requirements = if (Test-Path (Join-Path $Root "requirements.lock.txt")) { "requirements.lock.txt" } else { "requirements.txt" }
& $Python -m pip install -r $requirements
if ($LASTEXITCODE -ne 0) { throw "后端依赖安装失败" }

Write-Host "[2/4] 安装前端依赖" -ForegroundColor Cyan
Push-Location (Join-Path $Root "web")
try {
    npm ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw "前端依赖安装失败" }
    Write-Host "[3/4] 构建前端 HTML 资源" -ForegroundColor Cyan
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "前端构建失败" }
} finally {
    Pop-Location
}

Write-Host "[4/4] 初始化全合成演示数据库（不读取真实凭证、发票或资金表）" -ForegroundColor Cyan
# 只在本次初始化进程中启用演示模式；不会写入 .env 长期启用。
$env:RPT_DEMO_MODE = "true"
& $Python -m app.seed
if ($LASTEXITCODE -ne 0) { throw "合成演示环境初始化失败。请确认 SQL Server 服务已启动、ODBC Driver 17 已安装，且当前 Windows 账号有建库权限。" }

Write-Host ""
Write-Host "准备完成。运行 scripts/start.ps1 后打开 http://127.0.0.1:8000" -ForegroundColor Green
Write-Host "演示账号仅用于本地虚构演示：admin、editor02、viewer，口令均为 Demo@2026。请勿用于真实或公网环境。" -ForegroundColor DarkGray
