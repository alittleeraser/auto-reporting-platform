param(
    [switch]$SkipBackend,
    [switch]$SkipFrontend,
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

if (-not $SkipBackend) {
    Write-Host "[backend] compileall" -ForegroundColor Cyan
    & $Python -m compileall -q app
    if ($LASTEXITCODE -ne 0) { throw "Python 编译检查失败" }
    Write-Host "[backend] 纯逻辑 pytest（不需要 SQL Server 或真实数据）" -ForegroundColor Cyan
    & $Python -m pytest -q tests
    if ($LASTEXITCODE -ne 0) { throw "后端纯逻辑测试失败" }
}

if (-not $SkipFrontend) {
    Write-Host "[frontend] 纯逻辑单元测试" -ForegroundColor Cyan
    npm --prefix web run test:unit
    if ($LASTEXITCODE -ne 0) { throw "前端单元测试失败" }
    Write-Host "[frontend] TypeScript / Vue 类型检查" -ForegroundColor Cyan
    npm --prefix web run typecheck
    if ($LASTEXITCODE -ne 0) { throw "前端类型检查失败" }
    Write-Host "[frontend] Vite 生产构建" -ForegroundColor Cyan
    npm --prefix web run build
    if ($LASTEXITCODE -ne 0) { throw "前端生产构建失败" }
}

Write-Host "公开版质量门禁通过。" -ForegroundColor Green
